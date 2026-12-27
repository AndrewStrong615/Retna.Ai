"""Who opened or changed a patient's chart (GET /patients/{id}/access), and screens left open that do not flood the record."""
import time

import psycopg
import pytest

from app import audit
from tests.test_phase1 import env, login  # noqa: F401  (env is a fixture)

BACKGROUND = {"X-Aetheris-Background": "1"}


@pytest.fixture(autouse=True)
def fresh():
    audit._shown.clear()


def owner(env, sql, args=()):  # noqa: F811
    with psycopg.connect(env["owner"]) as conn:
        cur = conn.execute(sql, args)
        return cur.fetchall() if cur.description else None


def heads(env, *roles):  # noqa: F811
    return [login(env["client"], f"{r}@demo.example") for r in roles]


def patient(env, name):  # noqa: F811
    return str(owner(env, "SELECT patient_id FROM patients WHERE first_name = %s", (name,))[0][0])


def report(env, pid, days=90):  # noqa: F811
    r = env["client"].get(f"/patients/{pid}/access?days={days}", headers=heads(env, "admin")[0])
    assert r.status_code == 200, r.text
    return {x["role"]: x for x in r.json()}


def visit(env, pid):  # noqa: F811
    doc = owner(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0][0]
    r = env["client"].post("/encounters", headers=heads(env, "technician")[0], json={"patient_id": pid, "provider_id": str(doc)})
    assert r.status_code in (200, 201), r.text
    return r.json()["encounter_id"]


def test_the_report_tells_opened_from_listed_and_names_changes(env):  # noqa: F811
    c, pid = env["client"], patient(env, "Ada")
    doc, tech, desk, biller = heads(env, "provider", "technician", "frontdesk", "biller")
    c.post("/patients/search", headers=biller, json={"q": "Synthetic"})                       # only on a list
    assert c.get(f"/patients/{pid}", headers=desk).status_code == 200                         # opened
    eid = visit(env, pid)   # changed
    assert c.get(f"/encounters/{eid}", headers=doc).status_code == 200                        # opened through the visit
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_od": 15}).status_code == 200
    got = report(env, pid)
    assert (got["biller"]["listed"], got["biller"]["opened"], got["biller"]["changed"]) == (1, 0, [])
    assert got["frontdesk"]["opened"] >= 1 and got["frontdesk"]["full_name"] == "Demo Frontdesk"
    assert got["provider"]["opened"] >= 1 and got["provider"]["changed"] == []
    assert {"encounters", "clinical_findings"} <= set(got["technician"]["changed"])
    assert all(x["unknown"] == 0 for x in got.values())
    # another patient's report does not mention any of it, apart from the search
    other = report(env, patient(env, "Cleo"))
    assert "frontdesk" not in other and "technician" not in other


def test_looking_at_the_report_is_logged_and_it_stays_in_the_clinic(env):  # noqa: F811
    c, pid = env["client"], patient(env, "Ben")
    report(env, pid)
    assert owner(env, "SELECT detail->>'report' FROM audit_logs WHERE action = 'ADMIN' AND record_id = %s", (pid,)) == [("chart access",)]
    assert c.get(f"/patients/{pid}/access", headers=login(c, "admin@other.example")).status_code == 404
    assert c.get(f"/patients/{pid}/access?days=0", headers=heads(env, "admin")[0]).status_code == 422


def test_entries_from_before_are_not_guessed(env):  # noqa: F811
    pid = patient(env, "Dev")
    uid = owner(env, "SELECT user_id, clinic_id FROM users WHERE email = 'biller@demo.example'")[0]
    owner(env, "INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, timestamp) VALUES (%s, %s, 'READ', 'patients', %s, now() - interval '40 days')",
          (uid[1], uid[0], pid))
    assert (report(env, pid)["biller"]["unknown"], report(env, pid)["biller"]["opened"]) == (1, 0)
    assert report(env, pid, days=30).get("biller", {}).get("unknown", 0) == 0


def rows_of(env, pid):  # noqa: F811
    return owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'patients' AND record_id = %s", (pid,))[0][0]


def test_a_screen_left_open_is_logged_once_and_nothing_else_is_left_out(env, monkeypatch):  # noqa: F811
    c, pid = env["client"], patient(env, "Eve")
    desk, tech = heads(env, "frontdesk", "technician")
    eid = visit(env, pid)
    n = rows_of(env, pid)
    poll = lambda h: c.get("/encounters", headers={**h, **BACKGROUND})
    for _ in range(4):
        assert any(e["encounter_id"] == eid for e in poll(tech).json())
    assert rows_of(env, pid) == n + 1
    c.get("/encounters", headers=tech)                                   # the person asks: always
    c.get("/encounters", headers=tech)
    assert rows_of(env, pid) == n + 3
    c.get(f"/encounters/{eid}", headers={**tech, **BACKGROUND})          # another route: the chart was shown, not the list
    assert rows_of(env, pid) == n + 4
    c.get(f"/patients/{pid}", headers={**desk, **BACKGROUND})            # another person
    assert rows_of(env, pid) == n + 5
    c.get(f"/patients/{pid}", headers={**desk, **BACKGROUND})            # not a route that repeats itself: always
    n += 1
    assert rows_of(env, pid) == n + 5
    got = report(env, pid)
    assert (got["frontdesk"]["opened"], got["frontdesk"]["shown"] > 0) == (0, True)   # nobody clicked: not called "opened"
    # someone new on the list is logged at once, the others not again
    new = patient(env, "Dev")
    visit(env, new)
    m = rows_of(env, new)
    poll(tech)
    assert rows_of(env, new) == m + 1 and rows_of(env, pid) == n + 5
    # and after half an hour the open screen is logged again
    now = time.monotonic()
    monkeypatch.setattr(audit.time, "monotonic", lambda: now + audit.REPEAT_SECONDS + 1)
    poll(tech)
    assert rows_of(env, pid) == n + 6


def test_a_read_that_was_rolled_back_does_not_count_as_shown(env, monkeypatch):  # noqa: F811
    from app import main
    c, pid = env["client"], patient(env, "Ben")
    tech = heads(env, "technician")[0]
    visit(env, pid)
    n = rows_of(env, pid)
    real = audit.read

    def breaks(conn, table, rows, key):
        real(conn, table, rows, key)
        if table == "encounters":
            raise main.HTTPException(409, "stop")
        return rows
    monkeypatch.setattr(audit, "read", breaks)
    assert c.get("/encounters", headers={**tech, **BACKGROUND}).status_code == 409
    monkeypatch.setattr(audit, "read", real)
    assert rows_of(env, pid) == n + 1          # failed() logged it
    c.get("/encounters", headers={**tech, **BACKGROUND})
    assert rows_of(env, pid) == n + 2


def test_no_audited_table_of_a_patient_is_forgotten(env):  # noqa: F811
    """A new table with an audit trigger must be in audit.CHART, or its changes would be missing from the report."""
    tables = owner(env, "SELECT c.relname, encode(t.tgargs, 'escape') FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_proc p ON p.oid = t.tgfoid "
                        "WHERE p.proname = 'audit_write'")
    not_a_patients = {"users", "imaging_object_cleanup", "clinic_prices", "closures", "bring_overs", "own_plans"}
    assert {t: k.removesuffix("\\000") for t, k in tables if t not in not_a_patients} == {t: k for t, (k, _) in audit.CHART.items()}


def test_every_route_of_the_lists_exists(env):  # noqa: F811
    from tests.test_authz import routes
    assert set(audit.LISTS) <= {path for _, path in routes()}


def test_new_content_on_an_open_screen_is_logged(env):  # noqa: F811
    c, pid = env["client"], patient(env, "Cleo")
    doc, tech = heads(env, "provider", "technician")
    eid = visit(env, pid)
    seen = lambda: owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'clinical_findings' AND record_id = %s", (eid,))[0][0]
    look = lambda: c.get(f"/encounters/{eid}", headers={**doc, **BACKGROUND}).json()["findings"]
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_od": 15}).status_code == 200
    look(), look()
    n = seen()
    look()
    assert seen() == n
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_os": 44}).status_code == 200
    n = seen()
    assert float(look()["iop_os"]) == 44 and seen() == n + 1


def test_refused_imaging_requests_leave_a_trace_and_uploads_are_not_older_entries(env, tmp_path):  # noqa: F811
    from app import storage
    from tests.test_imaging import png, study, up
    c, pid, h = env["client"], patient(env, "Cleo"), dict(zip(("technician", "provider"), heads(env, "technician", "provider")))
    storage.use(storage.LocalStorage(tmp_path))
    try:
        sid = study(c, h, pid)["study_id"]
        failed = lambda: owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'FAILED'")[0][0]
        n = failed()
        assert up(c, h, sid, b"no picture", "text/plain", eye="OD").status_code == 415
        assert c.post(f"/imaging/instances/{pid}/remove", headers=h["provider"], json={"reason": "wrong patient"}).status_code == 404
        assert c.post(f"/tasks/{pid}/report", headers={**h["technician"], "Content-Type": "image/png"}, content=png(1)).status_code == 409
        assert failed() == n + 3
        assert up(c, h, sid, png(1), "image/png", eye="OD").status_code == 201
        assert all(x["unknown"] == 0 for x in report(env, pid).values())
    finally:
        storage.use(None)
