"""Aetheris EHR API, phase 1: auth, patients, encounters, technician/provider findings.

Run: uvicorn app.main:app (see ../README.md). Every route that touches clinical data
uses db.scoped(), so Postgres RLS limits it to the caller's clinic, writes are audited
by triggers, and reads are audited by audit.read().
"""
import datetime as dt
from typing import Literal
from uuid import UUID

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

import re

from . import audit, auth, clearinghouse, db, deid, scribe, worker, x12

app = FastAPI(title="Aetheris EHR", version="0.1.0")
CLINICAL = ("provider", "technician", "admin")


def _conn(user=Depends(auth.current_user)):
    # Commit (or roll back on any error, HTTPException included) BEFORE the response
    # is sent, so a 2xx always means the write and its audit rows are stored.
    with db.scoped(user["clinic"], user["sub"]) as conn:
        yield conn


conn_for = Depends(_conn, scope="function")


# ---------- auth ----------

class Login(BaseModel):
    email: str
    password: str


class Code(BaseModel):
    code: str = Field(pattern=r"^\d{6}$")


@app.post("/auth/login")
def login(body: Login):
    with db.connect() as conn:
        u = conn.execute("SELECT * FROM auth_lookup(%s)", (body.email,)).fetchone()
    if not auth.check_password(u and u["password_hash"], body.password):
        raise HTTPException(401, "wrong email or password")
    return {"pending_token": auth.issue(u, "mfa_pending"), "mfa_enrolled": u["mfa_enabled"]}


@app.post("/auth/mfa/enroll")
def mfa_enroll(claims=Depends(auth.pending_user)):
    """First login only: create a TOTP secret. Refused once MFA is on, so a stolen
    password alone can never replace the authenticator."""
    with db.scoped(claims["clinic"], claims["sub"]) as conn:
        u = conn.execute("SELECT email, mfa_enabled FROM users WHERE user_id = %s",
                         (claims["sub"],)).fetchone()
        if u["mfa_enabled"]:
            raise HTTPException(409, "MFA already enrolled")
        secret = auth.new_totp_secret()
        conn.execute("UPDATE users SET mfa_secret = %s WHERE user_id = %s", (secret, claims["sub"]))
    return {"secret": secret, "otpauth_uri": auth.totp_uri(secret, u["email"])}


@app.post("/auth/mfa/verify")
def mfa_verify(body: Code, claims=Depends(auth.pending_user)):
    with db.scoped(claims["clinic"], claims["sub"]) as conn:
        u = conn.execute("SELECT user_id, clinic_id, role, mfa_secret, mfa_enabled FROM users "
                         "WHERE user_id = %s", (claims["sub"],)).fetchone()
        if not auth.totp_ok(u["mfa_secret"], body.code):
            raise HTTPException(401, "wrong code")
        if not u["mfa_enabled"]:
            conn.execute("UPDATE users SET mfa_enabled = true WHERE user_id = %s", (claims["sub"],))
    return {"access_token": auth.issue(u, "access"), "token_type": "bearer"}


@app.get("/providers", dependencies=[Depends(auth.require_role(*CLINICAL))])
def providers(conn=conn_for):
    """Who a technician can queue a visit for (names only, no PHI)."""
    return conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider' "
                        "ORDER BY full_name").fetchall()


# ---------- patients ----------

class PatientIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_name: str = Field(min_length=1)
    last_name: str = Field(min_length=1)
    dob: dt.date
    insurance_payer_id: str | None = None
    insurance_member_id: str | None = None


@app.post("/patients", status_code=201, dependencies=[Depends(auth.require_role(*CLINICAL))])
def create_patient(body: PatientIn, conn=conn_for):
    return conn.execute(
        "INSERT INTO patients (clinic_id, first_name, last_name, dob, insurance_payer_id, "
        "insurance_member_id) VALUES (current_clinic(), %(first_name)s, %(last_name)s, %(dob)s, "
        "%(insurance_payer_id)s, %(insurance_member_id)s) RETURNING *", body.model_dump()).fetchone()


@app.get("/patients", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def list_patients(q: str = "", conn=conn_for):
    rows = conn.execute("SELECT * FROM patients WHERE last_name ILIKE %s || '%%' "
                        "ORDER BY last_name, first_name LIMIT 100", (q,)).fetchall()
    return audit.read(conn, "patients", rows, "patient_id")


@app.get("/patients/{patient_id}", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def get_patient(patient_id: UUID, conn=conn_for):
    p = conn.execute("SELECT * FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")   # also what another clinic's id gives
    enc = conn.execute("SELECT * FROM encounters WHERE patient_id = %s "
                       "ORDER BY date_of_service DESC", (patient_id,)).fetchall()
    audit.read(conn, "patients", [p], "patient_id")
    q = lambda s: conn.execute(s, (patient_id,)).fetchall()
    return {**p, "encounters": audit.read(conn, "encounters", enc, "encounter_id"),
            "appointments": audit.read(conn, "appointments", q(
                "SELECT * FROM appointments WHERE patient_id = %s ORDER BY starts_at DESC"), "appointment_id"),
            "eligibility": audit.read(conn, "eligibility_checks", q(
                "SELECT * FROM eligibility_checks WHERE patient_id = %s ORDER BY checked_at DESC LIMIT 5"), "check_id"),
            "prior_auths": audit.read(conn, "prior_auths", q(
                "SELECT * FROM prior_auths WHERE patient_id = %s ORDER BY created_at DESC"), "auth_id"),
            "prescriptions": audit.read(conn, "prescriptions", q(
                "SELECT r.* FROM prescriptions r JOIN encounters e USING (encounter_id, clinic_id) "
                "WHERE e.patient_id = %s ORDER BY r.created_at DESC"), "rx_id"),
            "imaging": audit.read(conn, "imaging_studies", q(
                "SELECT i.* FROM imaging_studies i JOIN encounters e USING (encounter_id, clinic_id) "
                "WHERE e.patient_id = %s ORDER BY i.created_at DESC"), "study_id"),
            "recalls": audit.read(conn, "recalls", q(
                "SELECT * FROM recalls WHERE patient_id = %s ORDER BY due_on"), "recall_id")}


# ---------- encounters + findings ----------

class EncounterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    provider_id: UUID | None = None   # defaults to the caller if they are a provider
    date_of_service: dt.date | None = None
    chief_complaint: str | None = None


VA = r"^(20/\d{2,3}|CF|HM|LP|NLP)$"
VITALS = {"va_sc_od", "va_sc_os", "iop_od", "iop_os", "dilation_time"}


class FindingsIn(BaseModel):
    """Partial update: only the fields sent are written. null clears a field."""
    model_config = ConfigDict(extra="forbid")
    va_sc_od: str | None = Field(None, pattern=VA)
    va_sc_os: str | None = Field(None, pattern=VA)
    iop_od: int | None = Field(None, ge=0, le=80)
    iop_os: int | None = Field(None, ge=0, le=80)
    dilation_time: dt.datetime | None = None
    lids_od: str | None = None
    lids_os: str | None = None
    conjunctiva_od: str | None = None
    conjunctiva_os: str | None = None
    cornea_od: str | None = None
    cornea_os: str | None = None
    anterior_chamber_od: str | None = None
    anterior_chamber_os: str | None = None
    lens_od: str | None = None
    lens_os: str | None = None
    macula_od: str | None = None
    macula_os: str | None = None
    optic_nerve_od: str | None = None
    optic_nerve_os: str | None = None
    periphery_od: str | None = None
    periphery_os: str | None = None
    assessment_text: str | None = None
    plan_text: str | None = None


@app.post("/encounters", status_code=201)
def create_encounter(body: EncounterIn, user=Depends(auth.require_role(*CLINICAL)),
                     conn=conn_for):
    provider = body.provider_id or (user["sub"] if user["role"] == "provider" else None)
    ok = provider and conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider'",
                                   (provider,)).fetchone()
    if not ok:
        raise HTTPException(422, "provider_id must be a provider of this clinic")
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (body.patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    return conn.execute(
        "INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, chief_complaint) "
        "VALUES (current_clinic(), %s, %s, coalesce(%s, current_date), %s) RETURNING *",
        (body.patient_id, provider, body.date_of_service, body.chief_complaint)).fetchone()


@app.get("/encounters", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def list_encounters(day: dt.date | None = None, conn=conn_for):
    """Worklist: one day's encounters (default today) with patient names."""
    rows = conn.execute("SELECT e.*, p.first_name, p.last_name, p.dob FROM encounters e "
                        "JOIN patients p USING (patient_id, clinic_id) "
                        "WHERE e.date_of_service = coalesce(%s, current_date) ORDER BY e.created_at",
                        (day,)).fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "encounters", rows, "encounter_id")


@app.get("/encounters/{encounter_id}", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def get_encounter(encounter_id: UUID, conn=conn_for):
    e = conn.execute("SELECT e.*, p.first_name, p.last_name, p.dob FROM encounters e "
                     "JOIN patients p USING (patient_id, clinic_id) WHERE encounter_id = %s",
                     (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    audit.read(conn, "patients", [e], "patient_id")
    f = conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s",
                     (encounter_id,)).fetchone()
    audit.read(conn, "encounters", [e], "encounter_id")
    audit.read(conn, "clinical_findings", [f] if f else [], "encounter_id")
    rx = conn.execute("SELECT * FROM prescriptions WHERE encounter_id = %s ORDER BY created_at", (encounter_id,)).fetchall()
    im = conn.execute("SELECT * FROM imaging_studies WHERE encounter_id = %s ORDER BY created_at", (encounter_id,)).fetchall()
    return {**e, "findings": f, "prescriptions": audit.read(conn, "prescriptions", rx, "rx_id"),
            "imaging": audit.read(conn, "imaging_studies", im, "study_id")}


@app.put("/encounters/{encounter_id}/findings")
def put_findings(encounter_id: UUID, body: FindingsIn,
                 user=Depends(auth.require_role("provider", "technician")), conn=conn_for):
    data = body.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(422, "no fields")
    if user["role"] == "technician" and set(data) - VITALS:
        raise HTTPException(403, "technicians enter vitals only: " + ", ".join(sorted(VITALS)))
    e = conn.execute("UPDATE encounters SET status = 'in-progress' WHERE encounter_id = %s "
                     "AND status IN ('queued', 'in-progress') RETURNING encounter_id",
                     (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(409, "encounter not found or already signed")
    cols = [sql.Identifier(k) for k in data]
    q = sql.SQL("INSERT INTO clinical_findings (encounter_id, clinic_id, {cols}) "
                "VALUES (%(eid)s, current_clinic(), {vals}) ON CONFLICT (encounter_id) "
                "DO UPDATE SET {sets}, updated_at = now() RETURNING *").format(
        cols=sql.SQL(", ").join(cols),
        vals=sql.SQL(", ").join(sql.Placeholder(k) for k in data),
        sets=sql.SQL(", ").join(sql.SQL("{c} = EXCLUDED.{c}").format(c=c) for c in cols))
    return conn.execute(q, {**data, "eid": encounter_id}).fetchone()


# ---------- the 45-second visit: process dictation, review, sign ----------

class Dictation(BaseModel):
    transcript: str = Field(min_length=1, max_length=20000)


def _own_open_encounter(conn, encounter_id, user):
    e = conn.execute("SELECT e.*, p.first_name, p.last_name, p.dob FROM encounters e "
                     "JOIN patients p USING (patient_id, clinic_id) WHERE encounter_id = %s",
                     (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    if str(e["provider_id"]) != user["sub"]:
        raise HTTPException(403, "only the encounter's provider can process or sign it")
    if e["status"] not in ("queued", "in-progress"):
        raise HTTPException(409, "encounter already signed")
    return e


@app.post("/encounters/{encounter_id}/process")
def process(encounter_id: UUID, body: Dictation, user=Depends(auth.require_role("provider")),
            conn=conn_for):
    """Edge transcript + tech baseline -> de-identify -> LLM -> structured note and codes.
    Nothing is saved here; the provider reviews and then calls /sign."""
    e = _own_open_encounter(conn, encounter_id, user)
    audit.read(conn, "patients", [e], "patient_id")   # name/DOB read to mask them
    f = conn.execute("SELECT va_sc_od, va_sc_os, iop_od, iop_os FROM clinical_findings "
                     "WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    masked = deid.mask(body.transcript, e["first_name"], e["last_name"], e["dob"])
    baseline = {k: v for k, v in f.items() if v is not None}
    if e["chief_complaint"]:
        baseline["chief_complaint"] = deid.mask(e["chief_complaint"], e["first_name"], e["last_name"], e["dob"])
    try:
        result = scribe.structure(masked, baseline)
    except Exception as exc:  # provider down, refusal, bad output: tell the UI, save nothing
        raise HTTPException(502, f"scribe failed: {exc}")
    problems = scribe.check(result.billing)
    return {"sent_to_llm": masked, "baseline": baseline, **result.model_dump(),
            "problems": problems, "total_charges": scribe.total_charges(result.billing)}


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: scribe.Exam
    billing: scribe.Billing


@app.post("/encounters/{encounter_id}/sign")
def sign(encounter_id: UUID, body: SignIn, background: BackgroundTasks,
         user=Depends(auth.require_role("provider")), conn=conn_for):
    """Provider signs the reviewed note: findings saved, claim created, encounter locked.
    The claim is queued for the billing worker after the response (i.e. after the commit)."""
    _own_open_encounter(conn, encounter_id, user)
    problems = scribe.check(body.billing)
    if problems:
        raise HTTPException(422, {"problems": problems})
    data = body.findings.model_dump()
    cols = [sql.Identifier(k) for k in data]
    conn.execute(sql.SQL("INSERT INTO clinical_findings (encounter_id, clinic_id, {cols}) "
                         "VALUES (%(eid)s, current_clinic(), {vals}) ON CONFLICT (encounter_id) "
                         "DO UPDATE SET {sets}, updated_at = now()").format(
        cols=sql.SQL(", ").join(cols),
        vals=sql.SQL(", ").join(sql.Placeholder(k) for k in data),
        sets=sql.SQL(", ").join(sql.SQL("{c} = EXCLUDED.{c}").format(c=c) for c in cols)),
        {**data, "eid": encounter_id})
    b = body.billing
    lines = [b.visit_code] + b.procedures + b.diagnostics
    claim = conn.execute(
        "INSERT INTO billing_claims (clinic_id, encounter_id, cpt_codes, icd10_codes, modifiers, "
        "total_charges) VALUES (current_clinic(), %s, %s, %s, %s, %s) RETURNING *",
        (encounter_id, Jsonb([c.model_dump() for c in lines]),
         Jsonb([d.model_dump() for d in b.icd10_codes]),
         Jsonb(sorted({m for c in lines for m in c.modifiers})), scribe.total_charges(b))).fetchone()
    conn.execute("UPDATE encounters SET status = 'signed' WHERE encounter_id = %s", (encounter_id,))
    due = recall_due(body.findings.plan_text)
    if due:
        conn.execute("INSERT INTO recalls (clinic_id, patient_id, due_on, reason) SELECT current_clinic(), "
                     "patient_id, %s, %s FROM encounters WHERE encounter_id = %s",
                     (due, (body.findings.assessment_text or "follow-up")[:200], encounter_id))
    background.add_task(worker.enqueue, user["clinic"], claim["claim_id"])
    return {"status": "signed", "claim": claim, "ncci_flags": b.ncci_flags}


# ---------- audit ----------

@app.get("/audit", dependencies=[Depends(auth.require_role("admin"))])
def audit_log(limit: int = 200, conn=conn_for):
    return conn.execute("SELECT * FROM audit_logs ORDER BY log_id DESC LIMIT %s",
                        (min(limit, 1000),)).fetchall()


@app.get("/claims", dependencies=[Depends(auth.require_role("biller", "admin", "provider"))])
def claims(conn=conn_for):
    """Billing worklist: recent claims and where each one is with the clearinghouse."""
    rows = conn.execute("SELECT b.claim_id, b.encounter_id, b.cpt_codes, b.total_charges, b.clearinghouse_status, "
                        "b.clearinghouse_ref, b.status_detail, b.submitted_at, b.paid_amount, "
                        "b.patient_responsibility, b.adjustment, b.denial_code, b.posted_at, e.date_of_service, "
                        "p.first_name, p.last_name FROM billing_claims b "
                        "JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id) "
                        "ORDER BY b.created_at DESC LIMIT 200").fetchall()
    return audit.read(conn, "billing_claims", rows, "claim_id")



# ---------- phase 4: the rest of the patient's trip ----------
# schedule -> check-in (eligibility) -> visit (+ Rx, imaging) -> prior auth -> claim -> 835 payment/denial -> recall

def recall_due(plan: str | None, today: dt.date | None = None) -> dt.date | None:
    """'return 4 weeks' / 'RTC 6 months' / 'follow up in 1 year' -> the due date; None if the plan names none."""
    m = re.search(r"(\d+)\s*(day|week|wk|month|mo|year|yr)s?\b", plan or "", re.IGNORECASE)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    days = n * {"day": 1, "week": 7, "wk": 7, "month": 30, "mo": 30, "year": 365, "yr": 365}[unit]
    return (today or dt.date.today()) + dt.timedelta(days=days)


def check_eligibility(conn, patient_id) -> dict:
    """270 out, 271 back (stub), stored so the front desk sees copay and coverage at check-in."""
    p = conn.execute("SELECT p.*, c.name AS clinic_name, c.npi AS clinic_npi FROM patients p "
                     "JOIN clinics c USING (clinic_id) WHERE patient_id = %s", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    control = conn.execute("SELECT nextval('x12_control_seq')").fetchone()["nextval"]
    try:
        r = clearinghouse.get().eligibility(str(patient_id), x12.build_270(p, control), p["insurance_member_id"])
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    return conn.execute(
        "INSERT INTO eligibility_checks (clinic_id, patient_id, payer_id, member_id, active, plan_name, copay, "
        "deductible_remaining, detail) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (patient_id, p["insurance_payer_id"], p["insurance_member_id"], r.active, r.plan_name, r.copay,
         r.deductible_remaining, r.detail)).fetchone()


@app.post("/patients/{patient_id}/eligibility", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def eligibility(patient_id: UUID, conn=conn_for):
    return check_eligibility(conn, patient_id)


class AppointmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    starts_at: dt.datetime
    provider_id: UUID | None = None
    reason: str | None = Field(None, max_length=200)


def _provider(conn, user, provider_id):
    pid = provider_id or (user["sub"] if user["role"] == "provider" else None)
    if not pid or not conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider'", (pid,)).fetchone():
        raise HTTPException(422, "provider_id must be a provider of this clinic")
    return pid


@app.post("/appointments", status_code=201)
def create_appointment(body: AppointmentIn, user=Depends(auth.require_role(*CLINICAL, "biller")), conn=conn_for):
    return conn.execute(
        "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) "
        "VALUES (current_clinic(), %s, %s, %s, %s) RETURNING *",
        (body.patient_id, _provider(conn, user, body.provider_id), body.starts_at, body.reason)).fetchone()


@app.get("/appointments", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def list_appointments(day: dt.date | None = None, conn=conn_for):
    """The day's schedule with each patient's latest insurance check (today's, if any)."""
    rows = conn.execute(
        "SELECT a.*, p.first_name, p.last_name, p.dob, el.active AS insurance_active, el.copay "
        "FROM appointments a JOIN patients p USING (patient_id, clinic_id) "
        "LEFT JOIN LATERAL (SELECT active, copay FROM eligibility_checks x WHERE x.patient_id = a.patient_id "
        "  AND x.checked_at::date = current_date ORDER BY checked_at DESC LIMIT 1) el ON true "
        "WHERE a.starts_at::date = coalesce(%s, current_date) ORDER BY a.starts_at", (day,)).fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "appointments", rows, "appointment_id")


@app.post("/appointments/{appointment_id}/check-in", dependencies=[Depends(auth.require_role(*CLINICAL))])
def check_in(appointment_id: UUID, conn=conn_for):
    """Front desk: verify insurance, open the visit, hand it to the technician."""
    a = conn.execute("SELECT * FROM appointments WHERE appointment_id = %s", (appointment_id,)).fetchone()
    if not a:
        raise HTTPException(404, "appointment not found")
    if a["status"] != "scheduled":
        raise HTTPException(409, f"appointment is {a['status']}")
    elig = check_eligibility(conn, a["patient_id"])
    enc = conn.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, chief_complaint) "
                       "VALUES (current_clinic(), %s, %s, %s) RETURNING *",
                       (a["patient_id"], a["provider_id"], a["reason"])).fetchone()
    conn.execute("UPDATE appointments SET status = 'checked-in', encounter_id = %s WHERE appointment_id = %s",
                 (enc["encounter_id"], appointment_id))
    return {"encounter": enc, "eligibility": elig}


class AppointmentStatus(BaseModel):
    status: Literal["no-show", "cancelled"]


@app.post("/appointments/{appointment_id}/status", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def appointment_status(appointment_id: UUID, body: AppointmentStatus, conn=conn_for):
    a = conn.execute("UPDATE appointments SET status = %s WHERE appointment_id = %s AND status = 'scheduled' "
                     "RETURNING *", (body.status, appointment_id)).fetchone()
    if not a:
        raise HTTPException(409, "only a scheduled appointment can be marked no-show or cancelled")
    return a


class PriorAuthIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cpt_code: str = Field(pattern=r"^\d{5}$")
    drug: str | None = Field(None, max_length=80)
    eye: Literal["OD", "OS", "OU"] | None = None


@app.post("/patients/{patient_id}/prior-auths", status_code=201,
          dependencies=[Depends(auth.require_role("provider", "biller", "admin"))])
def request_prior_auth(patient_id: UUID, body: PriorAuthIn, conn=conn_for):
    """Ask the payer before the injection/procedure (stub payer answers at once; real ones take days)."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    try:
        status, number = clearinghouse.get().prior_auth(body.cpt_code, body.drug)
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    return conn.execute(
        "INSERT INTO prior_auths (clinic_id, patient_id, cpt_code, drug, eye, status, auth_number, valid_until) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (patient_id, body.cpt_code, body.drug, body.eye, status, number,
         dt.date.today() + dt.timedelta(days=180) if status == "approved" else None)).fetchone()


class RxEye(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sph: float = Field(ge=-30, le=30, multiple_of=0.25)
    cyl: float = Field(0, ge=-10, le=0, multiple_of=0.25)      # minus-cylinder convention
    axis: int | None = Field(None, ge=1, le=180)
    add: float | None = Field(None, ge=0.75, le=3.5, multiple_of=0.25)
    bc: float | None = Field(None, ge=7, le=10)                # contacts: base curve (mm)
    dia: float | None = Field(None, ge=12, le=16)              # contacts: diameter (mm)
    brand: str | None = Field(None, max_length=60)


class RxIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["glasses", "contacts"]
    od: RxEye
    os: RxEye
    pd_mm: float | None = Field(None, ge=40, le=80)
    notes: str | None = Field(None, max_length=300)


@app.post("/encounters/{encounter_id}/prescriptions", status_code=201)
def prescribe(encounter_id: UUID, body: RxIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    for side, eye in (("OD", body.od), ("OS", body.os)):
        if eye.cyl and not eye.axis:
            raise HTTPException(422, f"{side}: a cylinder needs an axis (1-180)")
        if body.kind == "contacts" and not (eye.bc and eye.dia):
            raise HTTPException(422, f"{side}: contact lenses need base curve and diameter")
    if not conn.execute("SELECT 1 FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone():
        raise HTTPException(404, "encounter not found")
    expires = dt.date.today() + dt.timedelta(days=365)   # 1 year for both here; many states allow 2 for glasses
    return conn.execute(
        "INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, pd_mm, notes, expires_on) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (encounter_id, body.kind, Jsonb(body.od.model_dump(exclude_none=True)),
         Jsonb(body.os.model_dump(exclude_none=True)), body.pd_mm, body.notes, expires)).fetchone()


class ImagingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["oct_macula", "oct_nerve", "fundus_photo", "visual_field"]
    eye: Literal["OD", "OS", "OU"]


@app.post("/encounters/{encounter_id}/imaging", status_code=201,
          dependencies=[Depends(auth.require_role("provider", "technician"))])
def order_imaging(encounter_id: UUID, body: ImagingIn, conn=conn_for):
    if not conn.execute("SELECT 1 FROM encounters WHERE encounter_id = %s", (encounter_id,)).fetchone():
        raise HTTPException(404, "encounter not found")
    return conn.execute("INSERT INTO imaging_studies (clinic_id, encounter_id, kind, eye) "
                        "VALUES (current_clinic(), %s, %s, %s) RETURNING *",
                        (encounter_id, body.kind, body.eye)).fetchone()


class ReadIn(BaseModel):
    interpretation: str = Field(min_length=1, max_length=2000)


@app.put("/imaging/{study_id}")
def interpret_imaging(study_id: UUID, body: ReadIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The provider's read of the study (needed to bill 92134/92133/92250)."""
    s = conn.execute("UPDATE imaging_studies SET interpretation = %s, reviewed_by = %s, reviewed_at = now() "
                     "WHERE study_id = %s RETURNING *", (body.interpretation, user["sub"], study_id)).fetchone()
    if not s:
        raise HTTPException(404, "study not found")
    return s


@app.get("/recalls", dependencies=[Depends(auth.require_role(*CLINICAL, "biller"))])
def list_recalls(status: str = "due", conn=conn_for):
    rows = conn.execute("SELECT r.*, p.first_name, p.last_name FROM recalls r JOIN patients p USING (patient_id, clinic_id) "
                        "WHERE r.status = %s ORDER BY r.due_on", (status,)).fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "recalls", rows, "recall_id")


class ScheduleRecall(BaseModel):
    starts_at: dt.datetime
    provider_id: UUID | None = None


@app.post("/recalls/{recall_id}/schedule", status_code=201)
def schedule_recall(recall_id: UUID, body: ScheduleRecall, user=Depends(auth.require_role(*CLINICAL, "biller")),
                    conn=conn_for):
    r = conn.execute("UPDATE recalls SET status = 'scheduled' WHERE recall_id = %s AND status = 'due' RETURNING *",
                     (recall_id,)).fetchone()
    if not r:
        raise HTTPException(409, "recall not found or already scheduled")
    pid = body.provider_id or (user["sub"] if user["role"] == "provider" else conn.execute(
        "SELECT user_id FROM users WHERE role = 'provider' ORDER BY full_name LIMIT 1").fetchone()["user_id"])
    return conn.execute("INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) "
                        "VALUES (current_clinic(), %s, %s, %s, %s) RETURNING *",
                        (r["patient_id"], _provider(conn, user, pid), body.starts_at, r["reason"])).fetchone()


@app.post("/claims/{claim_id}/remit", dependencies=[Depends(auth.require_role("biller", "admin"))])
def post_remittance(claim_id: UUID, conn=conn_for):
    """Read the payer's 835 for this claim (stub) and post payment, or record the denial reason."""
    c = conn.execute("SELECT b.*, e.patient_id FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) "
                     "WHERE claim_id = %s", (claim_id,)).fetchone()
    if not c or c["clearinghouse_status"] != "accepted":
        raise HTTPException(409, "only an accepted claim can be paid or denied")
    auths = conn.execute("SELECT cpt_code FROM prior_auths WHERE patient_id = %s AND status = 'approved' "
                         "AND valid_until >= current_date", (c["patient_id"],)).fetchall()
    copay = conn.execute("SELECT copay FROM eligibility_checks WHERE patient_id = %s ORDER BY checked_at DESC LIMIT 1",
                         (c["patient_id"],)).fetchone()
    try:
        r = clearinghouse.get().remit({**c, "authorized_cpts": {a["cpt_code"] for a in auths},
                                       "copay": copay and copay["copay"]})
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    return conn.execute(
        "UPDATE billing_claims SET clearinghouse_status = %s, paid_amount = %s, patient_responsibility = %s, "
        "adjustment = %s, denial_code = %s, status_detail = %s, posted_at = now() WHERE claim_id = %s RETURNING *",
        (r.status, r.paid_amount, r.patient_responsibility, r.adjustment, r.denial_code, r.detail, claim_id)).fetchone()


@app.post("/claims/{claim_id}/resubmit")
def resubmit(claim_id: UUID, background: BackgroundTasks, user=Depends(auth.require_role("biller", "admin")),
             conn=conn_for):
    """After fixing a denial (e.g. getting the prior auth), send the claim again."""
    c = conn.execute("UPDATE billing_claims SET clearinghouse_status = 'pending', denial_code = NULL, posted_at = NULL "
                     "WHERE claim_id = %s AND clearinghouse_status IN ('denied', 'rejected') RETURNING *",
                     (claim_id,)).fetchone()
    if not c:
        raise HTTPException(409, "only a denied or rejected claim can be resubmitted")
    background.add_task(worker.enqueue, user["clinic"], claim_id)
    return c
