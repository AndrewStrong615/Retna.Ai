"""PR 65 review, item 2: every endpoint, every role, other clinics, and row-level security in the database itself.

The expected policy is written out here by hand (not read from the code), so a route whose roles change, or a new
route nobody added to POLICY, fails this file.
"""
import base64
import datetime as dt
import uuid

import psycopg
import pytest

from app import config, main, worker
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_phase3 import FakeRedis
from tests.test_imaging import PNG

ROLES = ("provider", "technician", "frontdesk", "biller", "admin")
ALL = set(ROLES)
FRONT = {"frontdesk", "provider", "technician", "admin"}
CLIN = {"provider", "technician", "admin"}

# (method, path): roles that get past the role check. Everything else must answer 403.
POLICY = {
    ("GET", "/status"): ALL,
    ("GET", "/providers"): FRONT,
    ("POST", "/patients"): FRONT,
    ("PATCH", "/patients/{patient_id}"): FRONT,
    ("POST", "/patients/{patient_id}/correct"): FRONT,                    # test_patients
    ("GET", "/chart-doubles"): {"frontdesk", "admin"},                    # two charts of one person: test_join_charts
    ("POST", "/patients/{patient_id}/apart"): {"frontdesk", "admin"},
    ("GET", "/patients/{patient_id}/join/{other}"): {"frontdesk", "admin"},
    ("POST", "/patients/{patient_id}/join"): {"frontdesk", "admin"},
    ("POST", "/chart-joins/{join_id}/separate"): {"frontdesk", "admin"},
    ("POST", "/patients/search"): FRONT | {"biller"},
    ("GET", "/patients/{patient_id}"): FRONT | {"biller"},
    ("POST", "/patients/{patient_id}/allergies"): FRONT,
    ("POST", "/patients/{patient_id}/medications"): FRONT,
    ("POST", "/patients/{patient_id}/asked"): FRONT,
    ("POST", "/allergies/{allergy_id}/remove"): CLIN,
    ("POST", "/problems/{problem_id}/end"): CLIN,
    ("POST", "/medications/{med_id}/stop"): CLIN,
    ("POST", "/medications/{med_id}/use"): CLIN,                              # tested in test_told_meds
    ("POST", "/patients/{patient_id}/problems"): CLIN,
    ("POST", "/patients/{patient_id}/treatments"): CLIN,             # injections and lasers: test_treatments
    ("POST", "/treatments/{treatment_id}/fill"): CLIN,
    ("POST", "/patients/{patient_id}/iop-target"): {"provider"},             # the target pressure: test_pressure
    ("GET", "/letters/{letter_id}"): FRONT,                       # the front desk prints it: test_letters
    ("POST", "/letters/{letter_id}/sent"): FRONT,
    ("GET", "/papers/{paper_id}"): FRONT,                         # a note for work, or the facts for the insurer: test_papers
    ("POST", "/papers/{paper_id}/told"): FRONT,
    ("POST", "/papers/{paper_id}/given"): FRONT,
    ("GET", "/encounters/{encounter_id}/summary"): FRONT,         # the page the patient takes home: test_summary
    ("POST", "/encounters/{encounter_id}/summary/printed"): FRONT,
    ("GET", "/patients/{patient_id}/record-copies"): FRONT,       # a copy of the record for the patient: test_record_copy
    ("POST", "/patients/{patient_id}/record-copies"): FRONT,
    ("POST", "/record-copies/{copy_id}/given"): FRONT,
    ("POST", "/saves/{number}/settle"): {"provider", "technician", "frontdesk", "biller", "admin"},   # only one's own saves: test_saves
    ("GET", "/statements"): {"frontdesk", "biller", "admin"},       # bills and receipts on paper: test_statements
    ("POST", "/statements"): {"frontdesk", "biller", "admin"},
    ("GET", "/patients/{patient_id}/statement"): {"frontdesk", "biller", "admin"},
    ("POST", "/patients/{patient_id}/statement"): {"frontdesk", "biller", "admin"},
    ("GET", "/payments/{payment_id}/receipt"): {"frontdesk", "biller", "admin"},
    ("POST", "/encounters/{encounter_id}/glasses"): {"provider"},    # a correction, only by who signed: test_glasses
    ("GET", "/calls"): FRONT,                                        # a patient's phone call: test_calls
    ("POST", "/patients/{patient_id}/calls"): FRONT - {"provider"},
    ("POST", "/patients/{patient_id}/calls/check"): FRONT - {"provider"},
    ("POST", "/calls/{call_id}/answer"): {"provider"},
    ("POST", "/calls/{call_id}/refills/{med_id}/take-back"): {"provider"},
    ("POST", "/calls/{call_id}/mistake"): FRONT,
    ("POST", "/bring-over/look"): {"admin"},                         # patients of an old system: test_bring_over
    ("POST", "/bring-over"): {"admin"},
    ("GET", "/bring-over"): {"admin"},
    ("POST", "/bring-over/{bring_id}/take-back"): {"admin"},
    ("GET", "/clinic/details"): FRONT | {"biller"},
    ("PATCH", "/clinic/details"): {"admin"},
    ("GET", "/clinic/hours"): FRONT,                                # opening hours, closed days: test_hours
    ("PUT", "/clinic/hours"): {"admin"},
    ("POST", "/clinic/closures"): {"admin"},
    ("POST", "/clinic/closures/{closure_id}/remove"): {"admin"},
    ("GET", "/appointments/to-move"): FRONT,
    ("POST", "/appointments/{appointment_id}/keep"): FRONT,
    ("POST", "/treatments/{treatment_id}/remove"): CLIN,             # one of a signed note: provider only
    ("POST", "/encounters"): CLIN,
    ("POST", "/encounters/{encounter_id}/intake-done"): {"technician", "provider"},
    ("GET", "/encounters"): CLIN,
    ("GET", "/encounters/unsigned"): {"provider"},
    ("GET", "/encounters/{encounter_id}"): CLIN,
    ("PUT", "/encounters/{encounter_id}/findings"): {"provider", "technician"},
    ("POST", "/encounters/{encounter_id}/urgent-check"): {"provider", "technician"},   # both tested in test_urgent
    ("POST", "/encounters/{encounter_id}/urgent-noted"): {"provider"},
    ("POST", "/encounters/{encounter_id}/process"): {"provider"},
    ("POST", "/encounters/{encounter_id}/add-words"): {"provider"},        # tested in test_additions
    ("POST", "/encounters/{encounter_id}/check-meds"): {"provider"},
    ("POST", "/encounters/{encounter_id}/fact"): {"provider"},             # tested in test_told_facts
    ("POST", "/encounters/{encounter_id}/told"): {"provider"},             # tested in test_told
    ("POST", "/encounters/{encounter_id}/whose"): {"provider"},            # these three: tested in test_wrong_chart
    ("POST", "/encounters/{encounter_id}/move-words"): {"provider"},
    ("POST", "/encounters/{encounter_id}/move"): {"provider"},
    ("GET", "/own-plans"): {"provider"},                                    # these six: tested in test_own_plans
    ("POST", "/own-plans"): {"provider"},
    ("POST", "/own-plans/{plan_id}/rename"): {"provider"},
    ("POST", "/own-plans/{plan_id}/remove"): {"provider"},
    ("POST", "/encounters/{encounter_id}/keep-plan"): {"provider"},
    ("POST", "/encounters/{encounter_id}/use-plan"): {"provider"},
    ("POST", "/encounters/{encounter_id}/correct"): {"provider"},          # tested in test_corrections
    ("POST", "/diagnosis-codes"): {"provider"},                             # these two: test_diagnosis_search
    ("GET", "/billing-codes"): {"provider"},
    ("POST", "/encounters/{encounter_id}/medication-list"): {"provider"},
    ("GET", "/encounters/{encounter_id}/recap"): {"provider"},           # tested in test_recap
    ("POST", "/encounters/{encounter_id}/listen"): {"provider"},           # tested in test_listen
    ("POST", "/encounters/{encounter_id}/said-meds"): {"provider"},        # tested in test_told_meds
    ("GET", "/encounters/{encounter_id}/over-time"): {"provider"},         # tested in test_over_time
    ("POST", "/encounters/{encounter_id}/look-up"): {"provider"},          # tested in test_look_up
    ("GET", "/encounters/{encounter_id}/physician-draft"): {"provider"},   # tested in test_physician_drafts
    ("PUT", "/encounters/{encounter_id}/physician-draft"): {"provider"},
    ("GET", "/encounters/{encounter_id}/spoken-words"): {"provider"},   # tested in test_spoken_words
    ("PUT", "/encounters/{encounter_id}/spoken-words"): {"provider"},
    ("POST", "/encounters/{encounter_id}/next-time"): {"provider"},   # both: tested in test_next_time
    ("POST", "/next-time/{next_id}"): CLIN,
    ("GET", "/encounters/{encounter_id}/assistant-kept"): {"provider"},   # these five: tested in test_assistant_kept
    ("PUT", "/encounters/{encounter_id}/assistant-kept"): {"provider"},
    ("GET", "/patients/{patient_id}/ask"): {"provider"},
    ("POST", "/patients/{patient_id}/look-up"): {"provider"},
    ("GET", "/patients/{patient_id}/over-time"): {"provider"},
    ("POST", "/encounters/{encounter_id}/sign"): {"provider"},
    ("POST", "/encounters/{encounter_id}/cancel"): {"provider"},   # tested in test_cancelled_visits
    ("POST", "/encounters/{encounter_id}/amend"): {"provider"},
    ("GET", "/tasks"): ALL,                       # own queue only: tested in test_rbac
    ("POST", "/tasks/{task_id}/done"): ALL,       # own queue only: tested in test_rbac
    ("POST", "/claims/{claim_id}/approve"): {"biller", "admin"},
    ("GET", "/reports/metrics"): {"admin"},
    ("GET", "/audit"): {"admin"},
    ("GET", "/claims"): {"biller", "admin", "provider"},
    ("GET", "/claims/count"): {"biller", "admin"},
    ("POST", "/patients/{patient_id}/eligibility"): FRONT | {"biller"},
    ("POST", "/appointments"): FRONT,
    ("GET", "/appointments"): FRONT,
    ("POST", "/appointments/{appointment_id}/check-in"): FRONT,
    ("POST", "/appointments/{appointment_id}/status"): FRONT,
    ("POST", "/appointments/{appointment_id}/move"): FRONT,
    ("POST", "/patients/{patient_id}/prior-auths"): {"provider", "biller", "admin"},
    ("POST", "/encounters/{encounter_id}/prescriptions"): {"provider"},
    ("POST", "/encounters/{encounter_id}/imaging"): {"provider", "technician"},
    ("PUT", "/imaging/{study_id}"): {"provider"},
    ("POST", "/imaging/{study_id}/resolve-no-images"): {"provider"},
    ("GET", "/patients/{patient_id}/imaging"): CLIN,                 # Imaging Center (Phase 2A, app/imaging.py)
    ("POST", "/patients/{patient_id}/imaging"): {"provider", "technician"},
    ("GET", "/imaging/{study_id}"): CLIN,
    ("GET", "/imaging/unread"): {"provider"},
    ("GET", "/ask-all"): {"provider"},
    ("GET", "/encounters/{encounter_id}/scan-words"): {"provider"},  # dictated words offered as the read (app/scan_reads.py)
    ("GET", "/tasks/overlooked"): {"provider"},
    ("POST", "/imaging/{study_id}/instances"): {"provider", "technician"},
    ("POST", "/tasks/{task_id}/report"): {"frontdesk", "technician", "admin"},     # what came back for a referral or an order
    ("POST", "/imaging/instances/{instance_id}/links"): CLIN,
    ("POST", "/imaging/instances/{instance_id}/remove"): {"provider", "admin"},
    ("GET", "/imaging/storage/cleanup"): {"admin"},                  # storage deletion queue (PR 72 review)
    ("POST", "/imaging/storage/cleanup/retry"): {"admin"},
    ("GET", "/recalls"): FRONT,
    ("POST", "/recalls/{recall_id}/schedule"): FRONT,
    ("POST", "/recalls/{recall_id}/close"): FRONT,
    ("POST", "/claims/{claim_id}/remit"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/resubmit"): {"biller", "admin"},
    ("GET", "/claims/{claim_id}"): {"biller", "admin", "provider"},   # corrections (app/claims.py): test_claim_corrections
    ("POST", "/claims/{claim_id}/correct"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/answer"): {"provider"},
    ("POST", "/claims/{claim_id}/still-waiting"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/close"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/void"): {"biller", "admin"},
    ("GET", "/second-claims"): {"biller", "admin"},                  # these five: test_second_insurer
    ("POST", "/claims/{claim_id}/second"): {"biller", "admin"},
    ("POST", "/second-claims/{second_id}/send"): {"biller", "admin"},
    ("POST", "/second-claims/{second_id}/remit"): {"biller", "admin"},
    ("POST", "/second-claims/{second_id}/close"): {"biller", "admin"},
    ("GET", "/balances"): {"frontdesk", "biller", "admin"},          # tested in test_patient_payments
    ("GET", "/patients/{patient_id}/access"): {"admin"},
    ("GET", "/patients/{patient_id}/account"): {"frontdesk", "biller", "admin"},
    ("POST", "/patients/{patient_id}/payments"): {"frontdesk", "biller", "admin"},
    ("POST", "/payments/{payment_id}/void"): {"frontdesk", "biller", "admin"},
    ("POST", "/patients/{patient_id}/write-offs"): {"biller", "admin"},      # these four: test_writeoffs_self_pay
    ("POST", "/claims/{claim_id}/bill-patient"): {"biller", "admin"},
    ("GET", "/clinic/billing-rules"): {"frontdesk", "biller", "admin"},
    ("PUT", "/clinic/billing-rules"): {"admin"},
    ("GET", "/clinic/prices"): {"biller", "admin"},   # app/charges.py: test_clean_claims
    ("PUT", "/clinic/prices"): {"admin"},
    ("POST", "/claims/{claim_id}/drug"): {"biller", "admin"},
    ("POST", "/claims/{claim_id}/exam-separate"): {"biller", "admin"},
    ("GET", "/users"): {"admin"},                                 # these four: tested in test_staff
    ("POST", "/users"): {"admin"},
    ("PATCH", "/users/{user_id}"): {"admin"},
    ("POST", "/users/{user_id}/reset"): {"admin"},
    ("POST", "/users/{user_id}/unlock"): {"admin"},
    ("POST", "/users/{user_id}/disabled"): {"admin"},
    ("POST", "/users/{user_id}/role"): {"admin"},                 # own clinic, never oneself: tested in test_roles
    ("GET", "/auth/me"): ALL,
    ("POST", "/auth/password"): ALL,                              # one's own: these two tested in test_staff
    ("POST", "/auth/confirm"): ALL,
    ("GET", "/auth/sessions"): ALL,                               # own sessions only: tested in test_sessions
    ("POST", "/auth/sessions/{session_id}/revoke"): ALL,          # own sessions only: tested in test_sessions
}
PUBLIC = {("POST", "/auth/login"), ("POST", "/auth/setup")}          # setup: needs a one-time code, tested in test_staff
# Session routes outside the role loop (calling them would end the shared test sessions); tested in test_sessions:
# refresh and logout take the refresh cookie (no role), logout-all any signed-in user.
SESSION = {("POST", "/auth/refresh"), ("POST", "/auth/logout"), ("POST", "/auth/logout-all")}
PENDING = {("POST", "/auth/mfa/enroll"), ("POST", "/auth/mfa/verify"), ("POST", "/auth/setup/finish")}
# Image bytes: no bearer token (an <img> cannot send one); the signed link itself is checked. Tested in test_imaging.
LINK = {("GET", "/imaging/content/{token}")}


def routes():
    out = set()
    for r in main.app.routes:
        if hasattr(r, "methods") and not r.path.startswith(("/docs", "/redoc", "/openapi")):
            out |= {(m, r.path) for m in r.methods if m != "HEAD"}
    return out


def url(path):
    """Fill every path id with a random UUID: the role check must answer before any lookup."""
    return path.format(**{k: uuid.uuid4() for k in
                          ("patient_id", "allergy_id", "med_id", "encounter_id", "task_id", "claim_id", "appointment_id",
                           "study_id", "recall_id", "problem_id", "user_id", "session_id", "instance_id", "payment_id", "treatment_id", "letter_id", "paper_id", "other", "join_id", "call_id", "closure_id", "second_id", "copy_id", "bring_id", "plan_id", "number", "next_id")})


@pytest.fixture(scope="module")
def heads(env):
    c = env["client"]
    return {f"{r}@{clinic}": login(c, f"{r}@{clinic}.example") for r in ROLES for clinic in ("demo", "other")}


def test_policy_covers_every_route():
    assert routes() == set(POLICY) | PUBLIC | PENDING | SESSION | LINK


def test_every_route_every_role(env, heads):
    c = env["client"]
    for (method, path), allowed in POLICY.items():
        u = url(path)
        assert c.request(method, u, json={}).status_code == 401, (method, path)                 # no token
        for role in ROLES:
            r = c.request(method, u, headers=heads[f"{role}@demo"], json={})
            assert (r.status_code == 403) == (role not in allowed), (method, path, role, r.status_code, r.text)


def test_password_alone_reaches_nothing(env):
    """A token from the password step (MFA not done) opens only the MFA routes."""
    c = env["client"]
    r = c.post("/auth/login", json={"email": "admin@demo.example", "password": __import__("app.seed").seed.DEMO_PASSWORD})
    pending = {"Authorization": "Bearer " + r.json()["pending_token"]}
    for method, path in POLICY:
        assert c.request(method, url(path), headers=pending, json={}).status_code == 401, (method, path)


@pytest.fixture(scope="module")
def other(env, heads):
    """The other clinic's records: one signed visit (claim, tasks, recall, Rx, imaging), one open visit,
    an appointment, a chart medication."""
    import app.worker as w
    w_redis, w.redis_client = w.redis_client, lambda: FakeRedis()
    c, h = env["client"], {r: heads[f"{r}@other"] for r in ROLES}
    pid = c.post("/patients/search", headers=h["provider"], json={"q": "Dummyson"}).json()[0]["patient_id"]
    med = c.post(f"/patients/{pid}/medications", headers=h["frontdesk"], json={"name": "artificial tears"}).json()
    allergy = c.post(f"/patients/{pid}/allergies", headers=h["frontdesk"], json={"substance": "latex"}).json()
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    study = c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "oct_macula", "eye": "OS"}).json()
    closure = c.post("/clinic/closures", headers=h["admin"], json=[{"from_day": "2099-12-25"}]).json()["closures"][0]
    photo_study = c.post(f"/patients/{pid}/imaging", headers=h["technician"],
                         json={"kind": "fundus_photo", "eye": "OD"}).json()
    img = c.post(f"/imaging/{photo_study['study_id']}/instances?eye=OD", headers={**h["technician"],
                 "Content-Type": "image/png"}, content=PNG).json()["instances"][0]
    rx = c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"],
                json={"kind": "contacts", "od": {"sph": -1.0, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1.0, "bc": 8.6, "dia": 14.2}}).json()
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year, letter to primary care. Work note for two days. Order visual field OU."}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    s = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert s.status_code == 200, s.text
    payment = c.post(f"/patients/{pid}/payments", headers=h["biller"],
                     json={"payment_id": str(uuid.uuid4()), "amount": 5, "method": "cash"}).json()
    open_eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    appt = c.post("/appointments", headers=h["provider"], json={
        "patient_id": pid, "starts_at": (dt.datetime.now() + dt.timedelta(days=1)).isoformat()}).json()
    next_id = c.post(f"/encounters/{open_eid}/next-time", headers=h["provider"], json={"next_id": str(uuid.uuid4()), "words": "check the angle"}).json()["next_time"][0]["next_id"]
    recall = c.get("/recalls", headers=h["frontdesk"]).json()[0]
    task = c.get("/tasks", headers=h["technician"]).json()[0]
    w.redis_client = w_redis
    problem = c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": "Asthma"}).json()
    treatment = c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": "2025-03-01"}).json()[0]
    twice = [c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Twice", "last_name": "Registered", "dob": "1950-01-01"}).json()["patient_id"] for _ in range(2)]
    shown = c.get(f"/patients/{twice[0]}/join/{twice[1]}", headers=h["frontdesk"]).json()["shown"]
    join = c.post(f"/patients/{twice[0]}/join", headers=h["frontdesk"], json={"other": twice[1], "reason": "registered twice", "shown": shown}).json()
    with psycopg.connect(env["owner"]) as conn:
        second = str(conn.execute("INSERT INTO second_claims (clinic_id, encounter_id, claim_id, payer_id, status) SELECT clinic_id, encounter_id, claim_id, 'PLAN-B', 'review' FROM billing_claims WHERE claim_id = %s RETURNING second_id",
                                  (s.json()["claim"]["claim_id"],)).fetchone()[0])
    old = {"files": [{"name": "p.csv", "data": base64.b64encode(b"First Name,Last Name,DOB\nBrought,Over,1951-02-03\n").decode()}]}
    brought = c.post("/bring-over", headers=h["admin"], json={**old, "state": c.post("/bring-over/look", headers=h["admin"], json=old).json()["state"]}).json()
    return {"bring_id": brought["bring_id"], "second_id": second, "patient_id": pid, "allergy_id": allergy["allergy_id"], "problem_id": problem["problem_id"], "med_id": med["med_id"], "encounter_id": eid, "open": open_eid,
            "study_id": study["study_id"], "rx": rx["rx_id"], "claim_id": s.json()["claim"]["claim_id"],
            "appointment_id": appt["appointment_id"], "recall_id": recall["recall_id"], "task_id": task["task_id"],
            "clinic": s.json()["claim"]["clinic_id"], "user_id": owner_user(env, "provider@other.example"),
            "session_id": jwt_claims(h["provider"])["sid"], "instance_id": img["instance_id"],
            "payment_id": payment["payment_id"], "closure_id": closure["closure_id"], "other": twice[0], "join_id": join["join_id"], "treatment_id": treatment["treatment_id"],
            "letter_id": c.get(f"/encounters/{eid}", headers=h["provider"]).json()["letters"][0]["letter_id"],
            "paper_id": c.get(f"/encounters/{eid}", headers=h["provider"]).json()["papers"][0]["paper_id"],
            "call_id": c.post(f"/patients/{pid}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "eye pain"}).json()["call_id"],
            "next_id": next_id, "number": "none",      # a save number is looked for among one's own saves only (test_saves)
            "plan_id": c.post("/own-plans", headers=h["provider"], json={"encounter_id": open_eid, "name": "theirs", "rows": [{"list": "plan", "text": "Lid scrubs."}]}).json()["plan_id"],
            "copy_id": c.post(f"/patients/{pid}/record-copies", headers=h["frontdesk"], json={"form": "paper"}).text[-39:-3]}


def jwt_claims(heads):
    """The claims of a test access token (signature checked)."""
    from app import auth
    return auth.decode(heads["Authorization"].split()[1])


def owner_user(env, email):
    with psycopg.connect(env["owner"]) as conn:
        return str(conn.execute("SELECT user_id FROM users WHERE email = %s", (email,)).fetchone()[0])


def snapshot(owner_url, clinic):
    """Every row of one clinic, in every table but the audit log, as text: to prove nothing changed."""
    with psycopg.connect(owner_url) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' AND column_name = "
            "'clinic_id' AND table_name NOT IN ('audit_logs') ORDER BY 1")]
        return {t: conn.execute(f"SELECT coalesce(string_agg(to_jsonb(x)::text, '|' ORDER BY to_jsonb(x)::text), '') "
                                f"FROM {t} x WHERE clinic_id = %s", (clinic,)).fetchone()[0] for t in tables}


def test_other_clinic_ids_get_nothing_anywhere(env, heads, other):
    """Every route that takes an id, called by every allowed role of the demo clinic with the other clinic's ids and
    a valid body: never 2xx, never their data in the answer, and nothing of theirs changes."""
    c = env["client"]
    when = (dt.datetime.now() + dt.timedelta(days=2)).isoformat()
    bodies = {
        ("PATCH", "/patients/{patient_id}"): {"phone": "555-0100"},
        ("POST", "/patients/{patient_id}/allergies"): {"substance": "sulfa"},
        ("POST", "/patients/{patient_id}/medications"): {"name": "timolol"},
        ("POST", "/patients/{patient_id}/asked"): {"list": "allergies", "shown": []},
        ("POST", "/patients/{patient_id}/problems"): {"description": "x"},
        ("POST", "/patients/{patient_id}/treatments"): {"name": "Intravitreal injection", "eye": "OD", "done_on": "2025-01-02"},
        ("POST", "/treatments/{treatment_id}/fill"): {"drug": "faricimab"},
        ("POST", "/patients/{patient_id}/iop-target"): {"targets": {"OD": 18}, "was": {}},
        ("POST", "/treatments/{treatment_id}/remove"): {"reason": "entered in error"},
        ("POST", "/patients/{patient_id}/calls"): {"call_id": str(uuid.uuid4()), "said": "eye pain"},
        ("POST", "/patients/{patient_id}/calls/check"): {"said": "eye pain"},
        ("POST", "/calls/{call_id}/answer"): {"answer": "today"},
        ("POST", "/calls/{call_id}/mistake"): {"reason": "wrong chart"},
        ("POST", "/next-time/{next_id}"): {"do": "done"},
        ("POST", "/letters/{letter_id}/sent"): {"how": "mailed", "to_name": "Dr. Lee", "to_contact": "1 Main St", "version": "x"},
        ("POST", "/papers/{paper_id}/told"): {"days": "visit only"},
        ("POST", "/papers/{paper_id}/given"): {"how": "mailed", "version": "x"},
        ("POST", "/encounters/{encounter_id}/summary/printed"): {"version": "x"},
        ("POST", "/patients/{patient_id}/record-copies"): {"form": "paper"},
        ("POST", "/bring-over/{bring_id}/take-back"): {"reason": "the wrong file"},
        ("POST", "/record-copies/{copy_id}/given"): {"to": "Rosa Marchetti"},
        ("POST", "/patients/{patient_id}/statement"): {"statement_id": str(uuid.uuid4()), "version": "x", "last": None},
        ("POST", "/encounters/{encounter_id}/glasses"): {"withdrawn": True, "reason": "x x x", "was": None, "note_version": 1},
        ("PUT", "/encounters/{encounter_id}/findings"): {"iop_od": 12},
        ("POST", "/encounters/{encounter_id}/urgent-check"): {"iop_od": 12},
        ("POST", "/encounters/{encounter_id}/urgent-noted"): {"seen": ["pressure 58 right eye"]},
        ("POST", "/encounters/{encounter_id}/process"): {"transcript": "Lens OS clear."},
        ("POST", "/encounters/{encounter_id}/add-words"): {"transcript": "Lens OS clear.", "draft_version": 1, "working_revision": 1},
        ("PUT", "/encounters/{encounter_id}/spoken-words"): {"words": "x"},
        ("POST", "/encounters/{encounter_id}/next-time"): {"next_id": "00000000-0000-4000-8000-000000000059", "words": "check the angle"},
        ("PUT", "/encounters/{encounter_id}/assistant-kept"): {"kind": "seen", "item": "0123456789abcdef"},
        ("POST", "/patients/{patient_id}/look-up"): {"question": "timolol?"},
        ("POST", "/encounters/{encounter_id}/check-meds"): {"medications": []},
        ("POST", "/encounters/{encounter_id}/fact"): {"words": "He is allergic to sulfa."},
        ("POST", "/encounters/{encounter_id}/said-meds"): {"transcript": "He takes tamsulosin."},
        ("POST", "/medications/{med_id}/use"): {"kind": "not using", "words": "it burned"},
        ("POST", "/encounters/{encounter_id}/told"): {"words": "Refer to retina."},
        ("POST", "/encounters/{encounter_id}/whose"): {"text": "This is Mrs. Garcia here for her check."},
        ("POST", "/encounters/{encounter_id}/move-words"): {"text": "This is Mrs. Garcia here for her check."},
        ("POST", "/encounters/{encounter_id}/move"): {"text": "Lens OS clear.", "to": "00000000-0000-4000-8000-000000000001"},
        ("POST", "/encounters/{encounter_id}/keep-plan"): {"plan_text": "Lid scrubs."},
        ("POST", "/encounters/{encounter_id}/use-plan"): {"plan_id": str(uuid.uuid4())},
        ("POST", "/own-plans"): {"encounter_id": str(uuid.uuid4()), "name": "lids", "rows": [{"list": "plan", "text": "Lid scrubs."}]},
        ("POST", "/own-plans/{plan_id}/rename"): {"name": "lids"},
        ("POST", "/encounters/{encounter_id}/correct"): {"words": "Cancel the OCT.", "note": {"findings": {}, "billing": {"visit_code": {"code": "99213", "description": "", "modifiers": []}, "procedures": [], "diagnostics": [], "icd10_codes": [], "ncci_flags": []}}},
        ("POST", "/encounters/{encounter_id}/medication-list"): {"medications": []},
        ("POST", "/encounters/{encounter_id}/look-up"): {"question": "timolol?"},
        ("PUT", "/encounters/{encounter_id}/physician-draft"): {
            "source_draft_version": 1, "expected_revision": 0, "request_id": "00000000-0000-4000-8000-000000000001",
            "content": {"findings": {"assessment_text": "x"}, "billing": {
                "visit_code": {"code": "92012", "description": "", "modifiers": []}, "procedures": [],
                "diagnostics": [], "icd10_codes": [], "ncci_flags": []}}},
        ("POST", "/encounters/{encounter_id}/cancel"): {"reason": "opened by mistake"},
        ("POST", "/encounters/{encounter_id}/amend"): {"text": "x"},
        ("POST", "/tasks/{task_id}/done"): {"resolution": "ok"},
        ("POST", "/appointments/{appointment_id}/status"): {"status": "cancelled"},
        ("POST", "/appointments/{appointment_id}/move"): {"starts_at": when},
        ("POST", "/appointments/{appointment_id}/keep"): {"keys": ["weekday"], "starts_at": "2030-01-05T09:00:00Z", "provider_id": str(uuid.uuid4())},
        ("POST", "/patients/{patient_id}/prior-auths"): {"cpt_code": "67028"},
        ("POST", "/encounters/{encounter_id}/prescriptions"): {"kind": "contacts", "od": {"sph": 0, "bc": 8.6, "dia": 14.2}, "os": {"sph": 0, "bc": 8.6, "dia": 14.2}},
        ("POST", "/encounters/{encounter_id}/imaging"): {"kind": "oct_macula", "eye": "OD"},
        ("PUT", "/imaging/{study_id}"): {"interpretation": "x", "image_revision": 0},
        ("POST", "/imaging/{study_id}/resolve-no-images"): {"reason": "no images left", "image_revision": 0},
        ("POST", "/patients/{patient_id}/imaging"): {"kind": "fundus_photo", "eye": "OD"},
        ("POST", "/imaging/instances/{instance_id}/remove"): {"reason": "entered in error"},
        ("POST", "/recalls/{recall_id}/schedule"): {"starts_at": when},
        ("POST", "/claims/{claim_id}/still-waiting"): {"note": "in process", "check_on": str(dt.date.today() + dt.timedelta(days=5))},
        ("POST", "/claims/{claim_id}/close"): {"reason": "denial is right"},
        ("POST", "/second-claims/{second_id}/close"): {"reason": "not covered"},
        ("POST", "/claims/{claim_id}/drug"): {"drug": ["00000000-0000-4000-8000-000000000001"], "not_billed": "a sample"},
        ("POST", "/claims/{claim_id}/void"): {"reason": "wrong patient"},
        ("POST", "/claims/{claim_id}/answer"): {"supported": True, "codes": ["67028-RT"], "text": "yes"},
        ("POST", "/claims/{claim_id}/correct"): {"reason": "wrong code", "icd10_codes": [{"code": "H25.12", "description": "", "eye": "OS"}],
                                                 "cpt_codes": [{"code": "92012", "description": "", "modifiers": []}]},
        ("POST", "/patients/{patient_id}/correct"): {**{"first_name": "Any", "last_name": "Body", "dob": "1960-01-01", "sex": "U"}, "was": {"first_name": "Any", "last_name": "Body", "dob": "1960-01-01", "sex": "U"}, "reason": "misspelled"},
        ("POST", "/patients/{patient_id}/apart"): {"other": "00000000-0000-4000-8000-000000000006"},
        ("POST", "/patients/{patient_id}/join"): {"other": "00000000-0000-4000-8000-000000000006", "reason": "twice", "shown": "x"},
        ("POST", "/chart-joins/{join_id}/separate"): {"reason": "two people"},
        ("POST", "/allergies/{allergy_id}/remove"): {"reason": "entered in error"},
        ("POST", "/problems/{problem_id}/end"): {"outcome": "mistake", "reason": "entered in error"},
        ("POST", "/recalls/{recall_id}/close"): {"reason": "moved away"},
        ("POST", "/patients/{patient_id}/payments"): {"payment_id": "00000000-0000-4000-8000-000000000002", "amount": 5, "method": "cash"},
        ("POST", "/patients/{patient_id}/write-offs"): {"payment_id": "00000000-0000-4000-8000-000000000004", "amount": 5, "reason": "not mine", "claim_id": "00000000-0000-4000-8000-000000000005"},
        ("POST", "/claims/{claim_id}/bill-patient"): {"reason": "no insurance", "amount": 100, "not_insured": True},
        ("PATCH", "/users/{user_id}"): {"full_name": "Not Theirs", "email": "not.theirs@demo.example"},
        ("POST", "/users/{user_id}/role"): {"role": "admin"},
        ("POST", "/users/{user_id}/disabled"): {"disabled": True},
        ("POST", "/payments/{payment_id}/void"): {"payment_id": "00000000-0000-4000-8000-000000000003", "reason": "not mine"},
    }
    sign = c.post(f"/encounters/{other['encounter_id']}/process", headers=heads["provider@other"],
                  json={"transcript": "x"})   # their encounter is signed: 409 even for them
    assert sign.status_code == 409
    before = snapshot(env["owner"], other["clinic"])
    names = ("Dummyson", "Samplewood", "Finn", "Gia")
    tried = 0
    for (method, path), allowed in POLICY.items():
        if "{" not in path:
            continue
        for eid_key in (("encounter_id", "open") if "{encounter_id}" in path else (None,)):
            ids = {**other, **({"encounter_id": other[eid_key]} if eid_key else {})}
            u = path.format(**ids)
            body = bodies.get((method, path), {})
            if path.endswith("/sign"):
                body = {"draft_version": 1, "findings": {"assessment_text": "x"}, "billing": {
                    "visit_code": {"code": "92012", "description": "", "modifiers": []}, "procedures": [],
                    "diagnostics": [], "icd10_codes": [{"code": "H25.12", "description": "", "eye": "OS"}],
                    "ncci_flags": []}}
            for role in allowed:
                if path.endswith(("/instances", "/report")):   # an upload is a raw file body, not JSON
                    r = c.post(u + "?eye=OD", headers={**heads[f"{role}@demo"], "Content-Type": "image/png"},
                               content=PNG)
                else:
                    r = c.request(method, u, headers=heads[f"{role}@demo"], json=body)
                tried += 1
                assert r.status_code in (404, 409, 422), (method, u, role, r.status_code, r.text)
                assert not any(n in r.text for n in names), (method, path, role)
    assert tried > 60
    # list endpoints never show them either
    for role, path in (("admin", "/encounters"), ("frontdesk", "/appointments"), ("frontdesk", "/recalls"),
                       ("biller", "/claims"), ("biller", "/second-claims"), ("biller", "/patients/search"), ("biller", "/balances")):
        r = c.post(path, headers=heads[f"{role}@demo"], json={}) if path.endswith("/search") else c.get(path, headers=heads[f"{role}@demo"])
        assert r.status_code == 200, path
        text = r.text
        assert not any(str(other[k]) in text for k in ("patient_id", "encounter_id", "claim_id", "second_id", "appointment_id",
                                                       "recall_id")), path
    # the audit log holds only the demo clinic's rows: no READ of theirs, and each refused attempt as FAILED
    log = c.get("/audit?limit=1000", headers=heads["admin@demo"]).json()
    theirs = {str(other[k]) for k in ("patient_id", "encounter_id", "open", "claim_id", "study_id", "task_id",
                                      "instance_id", "letter_id", "paper_id", "call_id")}
    assert all(l["clinic_id"] != other["clinic"] for l in log)
    assert not [l for l in log if l["action"] == "READ" and l["record_id"] in theirs]
    failed = [l for l in log if l["action"] == "FAILED" and set(map(str, l["detail"]["path_params"].values())) & theirs]
    assert len(failed) >= 40 and all(l["user_id"] and l["detail"]["status"] in (404, 409, 422) for l in failed)
    for role in ("technician", "frontdesk", "biller"):
        text = c.get(f"/tasks?role={role}", headers=heads["admin@demo"]).text
        assert other["task_id"] not in text and not any(n in text for n in names)
    assert snapshot(env["owner"], other["clinic"]) == before


# ---------- the database itself ----------

def test_every_table_the_api_can_read_has_row_level_security(env):
    with psycopg.connect(env["owner"]) as conn:
        rows = conn.execute(
            "SELECT c.relname, c.relrowsecurity, has_table_privilege('ehr_app', c.oid, 'SELECT') FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'").fetchall()
        readable = {t for t, _, sel in rows if sel}
        assert readable and all(rls for t, rls, sel in rows if sel), [t for t, rls, sel in rows if sel and not rls]
        assert "clinics" in readable and "schema_migrations" not in readable
        # every policy filters by the request's clinic
        pol = conn.execute("SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies "
                           "WHERE schemaname = 'public'").fetchall()
        assert {t for t, *_ in pol} == readable
        for t, name, cmd, qual, check in pol:
            assert "current_clinic()" in ((qual or "") + (check or "")), (t, name)
        role = conn.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'ehr_app'").fetchone()
        assert role == (False, False)
        owners = conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner = 'ehr_app'")
        assert owners.fetchone()[0] == 0
        # no deletes anywhere; notes and the audit log are insert-only; users: MFA columns only
        for t in readable:
            assert not conn.execute("SELECT has_table_privilege('ehr_app', %s, 'DELETE') OR "
                                    "has_table_privilege('ehr_app', %s, 'TRUNCATE')", (t, t)).fetchone()[0], t
        for t in ("notes", "audit_logs", "clinics", "chart_reviews"):
            assert not conn.execute("SELECT has_table_privilege('ehr_app', %s, 'UPDATE')", (t,)).fetchone()[0], t
        cols = {r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'users' "
            "AND has_column_privilege('ehr_app', 'users', column_name, 'UPDATE')")}
        assert cols == {"mfa_secret", "mfa_enabled"}


def test_rls_blocks_reads_writes_and_forged_rows(env, other):
    with psycopg.connect(env["owner"]) as owner:
        demo, demo_user = owner.execute("SELECT c.clinic_id, u.user_id FROM clinics c JOIN users u USING (clinic_id) "
                                        "WHERE c.name = 'Demo Eye Clinic' AND u.role = 'provider'").fetchone()
        tables = [r[0] for r in owner.execute(
            "SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
            "AND column_name = 'clinic_id'")]
        # the sign-in counters (migration 010), the sessions (011) and the one-time codes (042) are not readable by the API role at all, not even
        # its own clinic's rows
        hidden = {t for t in tables if not owner.execute("SELECT has_table_privilege('ehr_app', %s, 'SELECT')",
                                                         (t,)).fetchone()[0]}
        assert hidden == {"auth_attempts", "auth_sessions", "signin_codes"}
        tables = [t for t in tables if t not in hidden]
        theirs = {t: owner.execute(f"SELECT count(*) FROM {t} WHERE clinic_id = %s", (other["clinic"],)).fetchone()[0]
                  for t in tables}
    assert theirs["patients"] and theirs["billing_claims"] and theirs["notes"] and theirs["clinics"] == 1

    def scoped():
        conn = psycopg.connect(config.DATABASE_URL)
        conn.execute("SELECT set_config('app.clinic_id', %s, false), set_config('app.user_id', %s, false)",
                     (str(demo), str(demo_user)))
        return conn

    with scoped() as conn:
        for t in tables:   # the demo clinic sees none of the other clinic's rows, in any table
            assert conn.execute(f"SELECT count(*) FROM {t} WHERE clinic_id = %s", (other["clinic"],)).fetchone()[0] == 0, t
        for t in ("patients", "encounters", "billing_claims", "tasks", "medications", "appointments", "recalls"):
            n = conn.execute(f"UPDATE {t} SET clinic_id = clinic_id WHERE clinic_id = %s", (other["clinic"],)).rowcount
            assert n == 0, t
        conn.rollback()
    writes = [   # rows claiming the other clinic, or another user in the audit log: refused by the policies
        ("INSERT INTO patients (clinic_id, first_name, last_name, dob) VALUES (%(o)s, 'X', 'Y', '2000-01-01')", {}),
        ("INSERT INTO tasks (clinic_id, patient_id, kind, title, role) VALUES (%(o)s, %(p)s, 'order', 'x', 'admin')", {}),
        ("INSERT INTO notes (clinic_id, encounter_id, version, kind, content) VALUES (%(o)s, %(e)s, 99, 'amendment', '{}')", {}),
        ("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
         "VALUES (%(o)s, %(u)s, 'READ', 'patients', 'x')", {}),
        ("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
         "VALUES (%(d)s, gen_random_uuid(), 'READ', 'patients', 'forged')", {}),   # own clinic, someone else's name
    ]
    for stmt, _ in writes:
        with scoped() as conn:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(stmt, {"o": other["clinic"], "p": other["patient_id"], "e": other["encounter_id"],
                                    "u": str(demo_user), "d": str(demo)})
    with scoped() as conn:   # but its own audit rows in its own name still work
        conn.execute("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
                     "VALUES (%s, %s, 'READ', 'patients', 'own')", (demo, demo_user))
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):   # role and password are not the API's to change
            conn.execute("UPDATE users SET role = 'admin' WHERE user_id = %s", (demo_user,))
