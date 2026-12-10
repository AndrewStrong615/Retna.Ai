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

from . import audit, auth, db, deid, scribe, worker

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
    return {**p, "encounters": audit.read(conn, "encounters", enc, "encounter_id")}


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
    return {**e, "findings": f}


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
                        "b.clearinghouse_ref, b.status_detail, b.submitted_at, e.date_of_service, "
                        "p.first_name, p.last_name FROM billing_claims b "
                        "JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id) "
                        "ORDER BY b.created_at DESC LIMIT 200").fetchall()
    return audit.read(conn, "billing_claims", rows, "claim_id")
