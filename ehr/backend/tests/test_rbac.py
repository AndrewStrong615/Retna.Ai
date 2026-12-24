"""Roles and tenants (the brief's priority two): every role gets only its own work, and no clinic sees another's."""
import psycopg
import pytest

from app import config, worker
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_phase3 import FakeRedis
from tests.test_signing import TEXT, visit

ROLES = ("provider", "technician", "frontdesk", "biller", "admin")


@pytest.fixture
def day(env, monkeypatch):
    """One signed visit in the demo clinic with imaging, a contact lens Rx, a claim and tasks."""
    monkeypatch.setattr(worker, "redis_client", lambda: FakeRedis())
    c = env["client"]
    h = {r: login(c, f"{r}@demo.example") for r in ROLES}
    eid, note, body = visit(c, h["provider"], TEXT + " Order visual field OU.")
    study = c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "oct_macula", "eye": "OS"}).json()
    rx = c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"],
                json={"kind": "contacts", "od": {"sph": -1.0, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1.25, "bc": 8.6, "dia": 14.2}}).json()
    s = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body).json()
    pid = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    return {"c": c, "h": h, "eid": eid, "pid": pid, "study": study["study_id"], "rx": rx["rx_id"],
            "claim": s["claim"]["claim_id"]}


# (method, path, roles allowed). Paths use {eid}, {pid}, {cid}. 403 for every other role.
MATRIX = [
    ("GET", "/encounters", {"provider", "technician", "admin"}),
    ("GET", "/encounters/{eid}", {"provider", "technician", "admin"}),
    ("GET", "/appointments", {"provider", "technician", "frontdesk", "admin"}),
    ("GET", "/recalls", {"provider", "technician", "frontdesk", "admin"}),
    ("GET", "/claims", {"provider", "biller", "admin"}),
    ("GET", "/audit", {"admin"}),
    ("GET", "/reports/metrics", {"admin"}),
    ("GET", "/providers", {"provider", "technician", "frontdesk", "admin"}),
    ("POST", "/patients/{pid}/problems", {"provider", "technician", "admin"}),
    ("POST", "/encounters/{eid}/imaging", {"provider", "technician"}),
    ("POST", "/claims/{cid}/approve", {"biller", "admin"}),
    ("POST", "/encounters/{eid}/amend", {"provider"}),
]


def test_role_matrix(day):
    c, h = day["c"], day["h"]
    for method, path, allowed in MATRIX:
        url = path.format(eid=day["eid"], pid=day["pid"], cid=day["claim"])
        for role in ROLES:
            r = c.request(method, url, headers=h[role], json={})
            assert (r.status_code == 403) == (role not in allowed), (method, path, role, r.status_code)


def test_chart_is_shaped_by_role(day):
    c, h, pid = day["c"], day["h"], day["pid"]
    full = c.get(f"/patients/{pid}", headers=h["provider"]).json()
    assert {"notes", "problems", "imaging", "claims"} <= set(full)
    bill = c.get(f"/patients/{pid}", headers=h["biller"]).json()
    assert not {"notes", "problems", "imaging", "medications", "allergies", "prescriptions"} & set(bill)
    assert {"claims", "eligibility", "prior_auths"} <= set(bill)
    assert all("chief_complaint" not in e for e in bill["encounters"])
    assert all(t["role"] == "biller" for t in bill["tasks"])
    desk = c.get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    assert not {"notes", "problems", "imaging", "claims"} & set(desk)
    assert all(t["role"] == "frontdesk" for t in desk["tasks"])


def test_task_queue_comes_from_identity(day):
    c, h = day["c"], day["h"]
    assert c.get("/tasks?role=technician", headers=h["biller"]).status_code == 403   # URL cannot pick another queue
    assert c.get("/tasks?role=biller", headers=h["frontdesk"]).status_code == 403
    assert all(t["role"] == "frontdesk" for t in c.get("/tasks", headers=h["frontdesk"]).json())
    tech = c.get("/tasks?role=technician", headers=h["admin"]).json()             # admin may rebalance
    assert tech and all(t["role"] == "technician" for t in tech)
    tid = tech[0]["task_id"]
    assert c.post(f"/tasks/{tid}/done", headers=h["frontdesk"], json={"resolution": "ok"}).status_code == 409   # not theirs
    done = c.post(f"/tasks/{tid}/done", headers=h["technician"], json={"resolution": "VF booked for Tuesday"}).json()
    assert done["status"] == "done" and done["resolution"] == "VF booked for Tuesday" and done["done_by"]
    assert c.get("/tasks?status=done", headers=h["technician"]).json()                 # kept, never deleted


def test_other_clinic_sees_nothing(day):
    c = day["c"]
    o = {r: login(c, f"{r}@other.example") for r in ROLES}
    eid, pid, cid = day["eid"], day["pid"], day["claim"]
    assert c.get(f"/patients/{pid}", headers=o["provider"]).status_code == 404
    assert c.get(f"/encounters/{eid}", headers=o["provider"]).status_code == 404          # notes, findings, imaging
    assert c.put(f"/imaging/{day['study']}", headers=o["provider"], json={"interpretation": "x", "image_revision": 0}).status_code == 404
    assert c.post(f"/encounters/{eid}/prescriptions", headers=o["provider"],
                  json={"kind": "contacts", "od": {"sph": 0, "bc": 8.6, "dia": 14.2}, "os": {"sph": 0, "bc": 8.6, "dia": 14.2}}).status_code == 404
    assert c.post(f"/encounters/{eid}/amend", headers=o["provider"], json={"text": "x"}).status_code == 404
    assert all(x["claim_id"] != cid for x in c.get("/claims", headers=o["biller"]).json())
    assert c.post(f"/claims/{cid}/approve", headers=o["biller"]).status_code == 409
    mine = {t["task_id"] for r in ("technician", "frontdesk", "biller")
            for t in c.get(f"/tasks?role={r}", headers=day["h"]["admin"]).json()}
    theirs = {t["task_id"] for r in ("technician", "frontdesk", "biller")
              for t in c.get(f"/tasks?role={r}", headers=o["admin"]).json()}
    assert mine and not mine & theirs
    assert all(c.post(f"/tasks/{t}/done", headers=o["admin"], json={"resolution": "ok"}).status_code == 409 for t in mine)
    assert all(l["record_id"] not in (eid, pid) for l in c.get("/audit?limit=1000", headers=o["admin"]).json())


def test_database_isolation_per_table(day, env):
    """Same check below the API: the app role scoped to the other clinic reads none of these rows."""
    with psycopg.connect(env["owner"]) as owner:
        other = owner.execute("SELECT clinic_id FROM clinics WHERE name = 'Other Eye Clinic'").fetchone()[0]
    tables = {"patients": f"patient_id = '{day['pid']}'", "encounters": f"encounter_id = '{day['eid']}'",
              "clinical_findings": f"encounter_id = '{day['eid']}'", "notes": f"encounter_id = '{day['eid']}'",
              "imaging_studies": f"study_id = '{day['study']}'", "prescriptions": f"rx_id = '{day['rx']}'",
              "billing_claims": f"claim_id = '{day['claim']}'", "tasks": f"patient_id = '{day['pid']}'",
              "audit_logs": f"record_id = '{day['eid']}'"}
    with psycopg.connect(config.DATABASE_URL) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.clinic_id', %s, true)", (str(other),))
        for t, where in tables.items():
            assert conn.execute(f"SELECT count(*) FROM {t} WHERE {where}").fetchone()[0] == 0, t
    with psycopg.connect(env["owner"]) as owner:   # and the rows do exist
        assert all(owner.execute(f"SELECT count(*) FROM {t} WHERE {w}").fetchone()[0] for t, w in tables.items())
