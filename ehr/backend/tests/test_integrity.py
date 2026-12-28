"""PR 65 review, items 1 and 3-6: what a physician's /sign request can and cannot change, signed visits frozen in the
API and in the database, rollback and pooled connections, the audit trail of failed requests, the billing pipeline,
and production refusing simulated parts. Every test here was written for an issue found in the review."""
import datetime as dt
import json
import pathlib
import threading
import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app import clearinghouse, coding, config, db, main, scribe, storage, worker
from tests.review_util import sign_confirming  # noqa: E402
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_phase3 import FakeRedis

TEXT = "Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year."
FAR = (dt.datetime.now() + dt.timedelta(days=3)).isoformat()


@pytest.fixture(autouse=True)
def queue(monkeypatch):
    q = FakeRedis()
    monkeypatch.setattr(worker, "redis_client", lambda: q)
    return q


@pytest.fixture(scope="module")
def h(env):
    c = env["client"]
    return {r: login(c, f"{r}@demo.example") for r in ("provider", "technician", "frontdesk", "biller", "admin")}


def new_visit(c, h, text=TEXT, allergy=None, tech=None, pid=None):
    """A fresh synthetic patient per test (nothing shared), optionally an allergy and technician values, one draft.
    A long name: with six signs about one pair in 3,000 looked like one person's two charts (same birthday, a typing slip apart), and then the app says so instead of what was tested. No digits in it: a test that looks for "2024" or "333" on a page found them in a name now and then."""
    p = {"patient_id": pid} if pid else c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={
        "first_name": "Test", "last_name": "Synth" + uuid.uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop")), "dob": "1960-01-01",
        "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}).json()
    if allergy:
        c.post(f"/patients/{p['patient_id']}/allergies", headers=h["frontdesk"], json={"substance": allergy})
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    if tech:
        assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=tech).status_code == 200
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": text}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    return eid, p["patient_id"], note, body


def code(c, mods=()):
    return {"code": c, "description": "", "modifiers": list(mods)}


def sign(c, h, eid, body):
    return c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)


def owner_rows(env, q, *args):
    with psycopg.connect(env["owner"], row_factory=dict_row) as conn:
        return conn.execute(q, args).fetchall()


# ---------- 1. physician-submitted fields at /sign ----------

def test_malformed_billing_codes_are_refused(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    bad = [
        {"visit_code": code("99999")},                                         # not a visit code
        {"visit_code": code("9201~")},                                         # X12 separator in a code
        {"procedures": [code("67028")]},                                       # injection without a side
        {"procedures": [code("67028", ["RT", "LT"])]},                         # two sides
        {"procedures": [code("67028", ["R"])]},                                # not a modifier
        {"procedures": [code("67028", ["RT", "25", "59", "XS", "XU"])]},       # more than a claim line holds
        {"icd10_codes": [{"code": "BAD", "description": "", "eye": "OS"}]},
        {"icd10_codes": [{"code": f"H25.1{i % 3 + 1}", "description": "", "eye": "OS"} for i in range(13)]},
        {"icd10_codes": []},                                                   # nothing to bill against
    ]
    for change in bad:
        r = sign(c, h, eid, {**body, "billing": {**body["billing"], **change}})
        assert r.status_code == 422, (change, r.text)
    for extra in ({"billing": {**body["billing"], "approved": True}},               # unknown fields: refused, not
                  {"billing": {**body["billing"], "visit_code": {**code("92012"), "units": 9}}},   # silently dropped
                  {"claim_status": "accepted"}):
        assert sign(c, h, eid, {**body, **extra}).status_code == 422, extra
    assert owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"] != "signed"


def test_codes_changed_at_signing_go_to_the_biller(env, h, queue):
    c = env["client"]
    eid, _, note, body = new_visit(c, h)
    assert body["billing"]["visit_code"]["code"] == "92012" and not body["billing"]["procedures"]
    b = {**body["billing"], "visit_code": code("92014"),                         # upcoded visit
         "procedures": [code("67028", ["RT"])],                                  # injection, right eye
         "diagnostics": [code("92134"), code("92250")], "ncci_flags": []}       # an NCCI pair, flags removed
    r = sign_confirming(c, h["provider"], eid, {**body, "billing": b})
    assert r.status_code == 200, r.text
    reasons = " ".join(r.json()["claim_review"])
    assert "codes changed at signing" in reasons and "92014" in reasons and "92012" in reasons
    assert "67028-RT has no diagnosis for that eye" in reasons                  # only a left-eye cataract
    assert "NCCI" in reasons                                                    # re-added by the server
    assert r.json()["claim"]["clearinghouse_status"] == "review" and not queue.items   # not sent by itself
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert set(signed["changed_from_draft"]["codes"]["added"]) == {"92014", "67028", "92134", "92250"}
    assert signed["changed_from_draft"]["codes"]["removed"] == ["92012"]
    tasks = owner_rows(env, "SELECT role FROM tasks WHERE encounter_id = %s AND kind = 'claim-review'", eid)
    assert [t["role"] for t in tasks] == ["biller"]


def test_unchanged_draft_codes_stay_automatic(env, h, queue):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    r = sign(c, h, eid, body)
    assert r.status_code == 200 and r.json()["claim_review"] == [] and queue.items   # clean claim: queued


def test_medications_added_at_signing_meet_the_same_alerts(env, h):
    c = env["client"]
    eid, _, note, body = new_visit(c, h, allergy="sulfa")
    assert not note["medications"]
    med = {"name": "DORZOLAMIDE 2%", "eye": "OU", "sig": "TID"}               # added by the physician, sulfa class
    r = sign(c, h, eid, {**body, "medications": [med]})
    assert r.status_code == 422 and "documented allergy to sulfa" in r.text
    for ack in (["cds:allergy:timolol"], ["cds:allergy"], ["anything"]):      # someone else's id / a prefix: no
        assert sign(c, h, eid, {**body, "medications": [med], "acknowledged": ack}).status_code == 422
    for extra in ({"erx_status": "sent"}, {"controlled": True}):              # the client cannot claim it was sent
        assert sign(c, h, eid, {**body, "medications": [{**med, **extra}]}).status_code == 422
    r = sign_confirming(c, h["provider"], eid, {**body, "medications": [med]})
    assert r.status_code == 200, r.text
    m = owner_rows(env, "SELECT erx_status FROM medications WHERE encounter_id = %s", eid)
    assert [x["erx_status"] for x in m] == ["not-sent"]                       # never 'sent' without a network
    kinds = {t["kind"]: t["role"] for t in owner_rows(env, "SELECT kind, role FROM tasks WHERE encounter_id = %s", eid)}
    assert kinds["clinical"] == "technician" and kinds["rx"] == "technician"  # override and unsent Rx: owned
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert signed["changed_from_draft"]["medications"]["added"] == ["DORZOLAMIDE 2% OU"]
    assert any(a["id"].startswith("cds:allergy:dorzolamide 2%#1:") for a in signed["acknowledged"])


def test_orders_and_follow_up_from_the_physician(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    for bad in ({"orders": [{"kind": "surgery", "title": "x", "eye": "OD"}]},
                {"orders": [{"kind": "test", "title": "x", "eye": "OD", "priority": "stat"}]},
                {"follow_up": "x" * 501}):
        assert sign(c, h, eid, {**body, **bad}).status_code == 422, bad
    orders = [{"kind": "referral", "title": "Refer to retina", "eye": "OS"},
              {"kind": "imaging", "title": "OCT macula", "eye": "OU"}]
    r = sign_confirming(c, h["provider"], eid, {**body, "orders": orders, "follow_up": "return in 500 years",
                                                "findings": {**body["findings"], "plan_text": "observe"}})
    assert r.status_code == 200, r.text
    assert r.json()["recall_due"] is None                                     # not a date: a person checks it
    t = {(x["kind"], x["role"]) for x in owner_rows(env, "SELECT kind, role FROM tasks WHERE encounter_id = %s", eid)}
    assert {("referral", "frontdesk"), ("order", "technician"), ("follow-up", "frontdesk")} <= t
    assert not owner_rows(env, "SELECT 1 FROM recalls WHERE patient_id = %s AND status = 'due'", pid)
    eid, pid, _, body = new_visit(c, h)
    r = sign_confirming(c, h["provider"], eid, {**body, "follow_up": "RTC 2 weeks"})
    assert r.json()["recall_due"] == str(dt.date.today() + dt.timedelta(days=14))


def test_findings_outside_the_note_or_against_the_technician(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, tech={"iop_od": 14, "pupils_od": "round, reactive"})
    for bad in ({"iop_od": 40}, {"va_sc_od": "20/20"}, {"signed": True}):    # not note fields: refused, not ignored
        assert sign(c, h, eid, {**body, "findings": {**body["findings"], **bad}}).status_code == 422, bad
    f = {**body["findings"], "pupils_od": "APD", "macula_os": "flat"}          # contradicts the tech; added by doc
    r = sign(c, h, eid, {**body, "findings": f})
    assert r.status_code == 422 and "technician recorded" in r.text
    r = sign_confirming(c, h["provider"], eid, {**body, "findings": f})
    assert r.status_code == 200, r.text
    got = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["findings"]
    assert got["iop_od"] == 14 and got["pupils_od"] == "APD"                  # tech IOP kept; physician's read wins
    corr = {x["field"]: x["change"] for x in r.json()["corrections"]}
    assert corr["macula_os"] == "added" and corr["pupils_od"] == "added"


def test_telemetry_is_bounded(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    for t in ({"active_seconds": -1}, {"active_seconds": 10, "patient_name": "x"}, {"active_seconds": 10 ** 9}):
        assert sign(c, h, eid, {**body, "telemetry": t}).status_code == 422, t


# ---------- 4. a signed visit is frozen, in the API and in the database ----------

def test_signed_visit_cannot_change_through_the_api(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    study = c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "oct_macula", "eye": "OS"}).json()
    assert sign(c, h, eid, body).status_code == 200
    rx = {"kind": "contacts", "od": {"sph": -1.0, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1.0, "bc": 8.6, "dia": 14.2}}
    attempts = [
        ("PUT", f"/encounters/{eid}/findings", "provider", {"lens_os": "clear"}),
        ("PUT", f"/encounters/{eid}/findings", "technician", {"iop_od": 30}),
        ("PUT", f"/encounters/{eid}/findings?confirm=true", "technician", {"iop_od": 30}),
        ("POST", f"/encounters/{eid}/process", "provider", {"transcript": TEXT}),
        ("POST", f"/encounters/{eid}/process?provisional=true", "provider", {"transcript": TEXT}),
        ("POST", f"/encounters/{eid}/check-meds", "provider", {"medications": []}),
        ("POST", f"/encounters/{eid}/sign", "provider", body),
        ("POST", f"/encounters/{eid}/intake-done", "technician", {}),
        ("POST", f"/encounters/{eid}/prescriptions", "provider", rx),
        ("POST", f"/encounters/{eid}/imaging", "technician", {"kind": "oct_nerve", "eye": "OD"}),
        ("PUT", f"/imaging/{study['study_id']}", "provider", {"interpretation": "read after signing", "image_revision": 0}),
    ]
    before = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    for method, url, role, b in attempts:
        r = c.request(method, url, headers=h[role], json=b)
        assert r.status_code == 409, (method, url, role, r.status_code, r.text)
    after = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    for k in ("findings", "prescriptions", "imaging", "status", "signed_at", "chief_complaint"):
        assert after[k] == before[k], k
    assert len(after["notes"]) == len(before["notes"])
    r = c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "OS IOP rechecked: 15"})
    assert r.status_code == 201 and r.json()["kind"] == "amendment"            # the intended path


def test_imaging_read_is_never_overwritten(env, h):
    c = env["client"]
    eid, _, _, _ = new_visit(c, h)
    s = c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "oct_macula", "eye": "OS"}).json()
    assert c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "CME OS", "image_revision": 0}).status_code == 200
    r = c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "normal", "image_revision": 0})
    assert r.status_code == 409
    got = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["imaging"][0]
    assert got["interpretation"] == "CME OS"


def test_signed_visit_cannot_change_in_the_database(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    s = c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "oct_macula", "eye": "OS"}).json()
    c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"],
           json={"kind": "contacts", "od": {"sph": -1.0, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1.0, "bc": 8.6, "dia": 14.2}})
    claim = sign(c, h, eid, body).json()["claim"]
    clinic, user = claim["clinic_id"], c.get("/encounters/" + eid, headers=h["provider"]).json()["provider_id"]
    blocked = [
        "UPDATE clinical_findings SET lens_os = 'clear' WHERE encounter_id = %(e)s",
        "UPDATE encounters SET chief_complaint = 'edited' WHERE encounter_id = %(e)s",
        "UPDATE encounters SET status = 'in-progress' WHERE encounter_id = %(e)s",
        "UPDATE encounters SET telemetry = '{}' WHERE encounter_id = %(e)s",
        "INSERT INTO notes (clinic_id, encounter_id, version, kind, content) VALUES (%(c)s, %(e)s, 50, 'signed', '{}')",
        "INSERT INTO notes (clinic_id, encounter_id, version, kind, content) VALUES (%(c)s, %(e)s, 51, 'ai_draft', '{}')",
        "INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on) "
        "VALUES (%(c)s, %(e)s, 'glasses', '{}', '{}', current_date)",
        "UPDATE prescriptions SET notes = 'x' WHERE encounter_id = %(e)s",
        "INSERT INTO imaging_studies (clinic_id, encounter_id, kind, eye) VALUES (%(c)s, %(e)s, 'oct_nerve', 'OD')",
        "UPDATE imaging_studies SET interpretation = 'x' WHERE study_id = %(s)s",
        "UPDATE billing_claims SET cpt_codes = '[]' WHERE claim_id = %(b)s",
        "UPDATE billing_claims SET total_charges = 1 WHERE claim_id = %(b)s",
        "UPDATE billing_claims SET icd10_codes = '[]' WHERE claim_id = %(b)s",
        "UPDATE billing_claims SET review_reasons = '[\"cleared\"]' WHERE claim_id = %(b)s",
    ]
    args = {"e": eid, "c": clinic, "s": s["study_id"], "b": claim["claim_id"]}
    for url in (config.DATABASE_URL, env["owner"]):        # the API role, and even the table owner (triggers)
        for stmt in blocked:
            with psycopg.connect(url) as conn:
                conn.execute("SELECT set_config('app.clinic_id', %s, false), set_config('app.user_id', %s, false)",
                             (clinic, user))
                with pytest.raises(psycopg.errors.CheckViolation, match="signed|fixed at signing"):
                    conn.execute(stmt, args)
    with psycopg.connect(config.DATABASE_URL) as conn:      # no deletes for the API role at all
        conn.execute("SELECT set_config('app.clinic_id', %s, false)", (clinic,))
        for t in ("clinical_findings", "notes", "encounters", "billing_claims", "prescriptions", "imaging_studies"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"DELETE FROM {t} WHERE encounter_id = %s", (eid,))
            conn.rollback()
            conn.execute("SELECT set_config('app.clinic_id', %s, false)", (clinic,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE notes SET content = '{}' WHERE encounter_id = %s", (eid,))
    with psycopg.connect(config.DATABASE_URL) as conn:      # what may still move: claim status, signed -> billed
        conn.execute("SELECT set_config('app.clinic_id', %s, false)", (clinic,))
        conn.execute("UPDATE billing_claims SET clearinghouse_status = 'accepted' WHERE claim_id = %s", (claim["claim_id"],))
        conn.execute("UPDATE encounters SET status = 'billed' WHERE encounter_id = %s", (eid,))
        with pytest.raises(psycopg.errors.CheckViolation):  # and billed never goes back
            conn.execute("UPDATE encounters SET status = 'signed' WHERE encounter_id = %s", (eid,))
        conn.rollback()
    # a signed visit with no findings row cannot get one later (005 only locked UPDATE/DELETE)
    with psycopg.connect(env["owner"]) as conn:
        bare = conn.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, status) "
                            "VALUES (%s, %s, %s, 'signed') RETURNING encounter_id", (clinic, pid, user)).fetchone()[0]
    with psycopg.connect(config.DATABASE_URL) as conn:
        conn.execute("SELECT set_config('app.clinic_id', %s, false)", (clinic,))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO clinical_findings (encounter_id, clinic_id, lens_os) VALUES (%s, %s, 'x')",
                         (bare, clinic))
    with psycopg.connect(env["owner"]) as conn:             # and amendments need a signed visit
        open_ = conn.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id) VALUES (%s, %s, %s) "
                             "RETURNING encounter_id", (clinic, pid, user)).fetchone()[0]
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, content) "
                         "VALUES (%s, %s, 1, 'amendment', '{}')", (clinic, open_))


# ---------- 3. rollback, pooled connections, audit after failures ----------

def counts(env, eid):
    q = {"notes_signed": "SELECT count(*) AS n FROM notes WHERE encounter_id = %s AND kind = 'signed'",
         "claims": "SELECT count(*) AS n FROM billing_claims WHERE encounter_id = %s",
         "tasks": "SELECT count(*) AS n FROM tasks WHERE encounter_id = %s",
         "problems": "SELECT count(*) AS n FROM problems WHERE encounter_id = %s",
         "medications": "SELECT count(*) AS n FROM medications WHERE encounter_id = %s",
         "sign_audit": "SELECT count(*) AS n FROM audit_logs WHERE record_id = %s::text AND action = 'SIGN'"}
    out = {k: owner_rows(env, s, eid)[0]["n"] for k, s in q.items()}
    out["status"] = owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"]
    out["findings"] = owner_rows(env, "SELECT to_jsonb(f) - 'updated_at' AS f FROM clinical_findings f "
                                      "WHERE encounter_id = %s", eid)
    return out


def failed_rows(env, route, eid):
    return owner_rows(env, "SELECT * FROM audit_logs WHERE action = 'FAILED' AND record_id = %s "
                           "AND detail->'path_params'->>'encounter_id' = %s ORDER BY log_id", route, eid)


def test_failed_sign_writes_nothing_but_is_audited(env, h, monkeypatch):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, text=TEXT + " Start timolol 0.5% OU BID. Order OCT macula OU.")
    before = counts(env, eid)
    r = sign(c, h, eid, {**body, "findings": {**body["findings"], "assessment_text": ""}})   # refused: 422
    assert r.status_code == 422 and counts(env, eid) == before
    # a crash in the middle of signing (after findings, note, problems, medications and tasks were written)
    monkeypatch.setattr(main.charges, "settle", lambda *a: 1 / 0)
    crash = TestClient(main.app, raise_server_exceptions=False)
    r = crash.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert r.status_code == 500
    assert counts(env, eid) == before                                           # all of it rolled back
    rows = failed_rows(env, "/encounters/{encounter_id}/sign", eid)
    assert [x["detail"]["status"] for x in rows] == [422, 500] and all(x["user_id"] for x in rows)
    # the reads it made before failing are on record (patient, chart lists), in the caller's name
    for row in rows:
        reads = owner_rows(env, "SELECT table_name, user_id FROM audit_logs WHERE action = 'READ' AND record_id = %s "
                                "AND log_id BETWEEN %s AND %s", str(pid), row["log_id"] - 10, row["log_id"])
        assert "patients" in {x["table_name"] for x in reads} and all(x["user_id"] == row["user_id"] for x in reads)
    monkeypatch.undo()
    assert sign(c, h, eid, body).status_code == 200                            # and the visit is still signable


def test_ai_failure_is_audited_with_what_was_sent(env, h, monkeypatch):
    c = env["client"]
    eid, pid, _, _ = new_visit(c, h)

    def down(*a):
        raise scribe.ScribeError("timeout", "AI service did not answer", True)
    monkeypatch.setattr(scribe, "structure", down)
    n = len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid))
    r = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": TEXT})
    assert r.status_code == 503 and "nothing was saved" in r.text
    assert len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid)) == n
    row = failed_rows(env, "/encounters/{encounter_id}/process", eid)[-1]
    assert row["detail"]["scribe_error"] == "timeout" and row["detail"]["status"] == 503
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'patients' "
                           "AND record_id = %s AND log_id < %s AND log_id > %s", pid, row["log_id"], row["log_id"] - 5)


def test_pooled_connection_carries_nothing_to_the_next_request(env, h, monkeypatch):
    """One connection in the pool, so every request below reuses the same Postgres session."""
    db.close_all()
    one = ConnectionPool(config.DATABASE_URL, min_size=1, max_size=1, kwargs={"row_factory": dict_row}, open=True)
    db._pools[config.DATABASE_URL] = one
    try:
        c = env["client"]
        other = login(c, "provider@other.example")
        with one.connection() as conn:
            pid0 = conn.execute("SELECT pg_backend_pid() AS p").fetchone()["p"]
        assert len(c.post("/patients/search", headers=h["provider"], json={}).json()) >= 5
        eid, *_ = new_visit(c, h)
        monkeypatch.setattr(main, "chart_lists", lambda *a, **k: 1 / 0)       # fails mid-request
        crash = TestClient(main.app, raise_server_exceptions=False)
        assert crash.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": []}).status_code == 500
        assert c.get("/encounters/" + str(uuid.uuid4()), headers=h["provider"]).status_code == 404   # HTTP error
        monkeypatch.undo()
        theirs = c.post("/patients/search", headers=other, json={}).json()                     # same session, other clinic
        assert {p["last_name"] for p in theirs} == {"Dummyson", "Samplewood"}
        with one.connection() as conn:                                        # and nothing is left on it
            assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE   # no open transaction
            row = conn.execute("SELECT pg_backend_pid() AS p, current_setting('app.clinic_id', true) AS c, "
                               "current_setting('app.user_id', true) AS u").fetchone()
            assert row["p"] == pid0 and not row["c"] and not row["u"]
            assert conn.execute("SELECT count(*) AS n FROM patients").fetchone()["n"] == 0
        with pytest.raises(ZeroDivisionError):                                # an exception inside scoped()
            with db.scoped(theirs[0]["clinic_id"], "") as conn:
                conn.execute("UPDATE patients SET phone = 'x'")
                1 / 0
        with one.connection() as conn:
            assert conn.execute("SELECT count(*) AS n FROM patients WHERE phone = 'x'").fetchone()["n"] == 0
    finally:
        db.close_all()


# ---------- 5. billing pipeline ----------

class CountingHouse(clearinghouse.StubClearinghouse):
    def __init__(self, outbox, result=None, fail=False):
        super().__init__(outbox)
        self.calls, self.result, self.fail = [], result, fail

    def submit(self, claim_id, edi):
        self.calls.append(claim_id)
        if self.fail:
            raise TimeoutError("clearinghouse timed out")
        return self.result or super().submit(claim_id, edi)


def clean_claim(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    claim = sign(c, h, eid, body).json()["claim"]
    assert claim["clearinghouse_status"] == "pending"
    return eid, claim


def test_a_claim_is_submitted_once(env, h, tmp_path, queue):
    eid, claim = clean_claim(env, h)
    house = CountingHouse(tmp_path)
    jobs = [json.loads(v) for _, v in queue.items] * 2                        # the same job queued twice
    assert [worker.process(j["clinic_id"], j["claim_id"], house) for j in jobs] == ["accepted", None]
    assert house.calls == [claim["claim_id"]] and len(list(tmp_path.glob("*.837"))) == 1
    c = env["client"]
    for path in ("approve", "resubmit"):                                       # accepted: nothing to redo
        assert c.post(f"/claims/{claim['claim_id']}/{path}", headers=h["biller"]).status_code == 409
    assert c.post(f"/claims/{claim['claim_id']}/remit", headers=h["biller"]).status_code == 200
    assert c.post(f"/claims/{claim['claim_id']}/remit", headers=h["biller"]).status_code == 409   # posted once


def test_two_workers_cannot_both_submit(env, h, tmp_path):
    """Worker 2 waits on the row lock while worker 1 is mid-submission, then sees 'accepted' and stops."""
    eid, claim = clean_claim(env, h)
    clinic = claim["clinic_id"]
    house = CountingHouse(tmp_path)
    lock = psycopg.connect(config.DATABASE_URL)
    lock.execute("SELECT set_config('app.clinic_id', %s, false)", (clinic,))
    lock.execute("SELECT 1 FROM billing_claims WHERE claim_id = %s FOR UPDATE", (claim["claim_id"],))   # worker 1
    out = []
    t = threading.Thread(target=lambda: out.append(worker.process(clinic, claim["claim_id"], house)))
    t.start()
    time.sleep(0.5)
    assert t.is_alive() and not house.calls                                   # worker 2 is waiting
    lock.execute("UPDATE billing_claims SET clearinghouse_status = 'accepted' WHERE claim_id = %s", (claim["claim_id"],))
    lock.commit()
    t.join(10)
    lock.close()
    assert out == [None] and not house.calls


def test_clearinghouse_outcomes_are_reported_truthfully(env, h, tmp_path):
    c = env["client"]
    # 'submitted' (a real clearinghouse's first answer) is not a rejection and not a payment
    eid, claim = clean_claim(env, h)
    res = clearinghouse.Result("submitted", "REF-1", "received, awaiting acknowledgement")
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path, res)) == "submitted"
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND kind = 'claim-rejected'", eid)
    assert owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"] == "signed"
    # an error: one task for the biller, not retried by itself, resubmitted by a person, then sent once
    eid, claim = clean_claim(env, h)
    bad = CountingHouse(tmp_path, fail=True)
    assert worker.process(claim["clinic_id"], claim["claim_id"], bad) == "error"
    assert worker.process(claim["clinic_id"], claim["claim_id"], bad) is None      # a duplicate job: no resend
    row = owner_rows(env, "SELECT * FROM billing_claims WHERE claim_id = %s", claim["claim_id"])[0]
    assert row["submitted_at"] is None and "timed out" in row["status_detail"] and len(bad.calls) == 1
    t = owner_rows(env, "SELECT * FROM tasks WHERE encounter_id = %s AND kind = 'claim-rejected'", eid)
    assert len(t) == 1 and t[0]["role"] == "biller" and t[0]["status"] == "open"
    assert c.post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
    assert owner_rows(env, "SELECT status, resolution FROM tasks WHERE task_id = %s", t[0]["task_id"])[0] == \
        {"status": "done", "resolution": "claim resubmitted"}
    good = CountingHouse(tmp_path)
    assert worker.process(claim["clinic_id"], claim["claim_id"], good) == "accepted" and len(good.calls) == 1
    listed = next(x for x in c.get("/claims", headers=h["biller"]).json() if x["claim_id"] == claim["claim_id"])
    assert listed["environment"] == "test" and "not sent anywhere" in listed["status_detail"]


def test_a_claim_that_cannot_be_built_fails_once(env, h, tmp_path, monkeypatch):
    """A job that can never succeed (no coding set for its date) becomes the claim's error, not a crash loop."""
    eid, claim = clean_claim(env, h)

    def none(dos=None):
        raise LookupError(f"no coding resource covers date of service {dos}")
    monkeypatch.setattr(coding, "resource", none)
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "error"
    assert len(owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND kind = 'claim-rejected'", eid)) == 1
    for _ in range(3):   # the worker loop's own failures (e.g. database down) leave ONE open system task
        worker.system_task(claim["clinic_id"], f"Billing job for claim {claim['claim_id']} failed, retrying", "db down")
    assert len(owner_rows(env, "SELECT 1 FROM tasks WHERE kind = 'system' AND status = 'open' AND title LIKE %s",
                          f"%{claim['claim_id']}%")) == 1


# ---------- 6. production refuses simulated parts ----------

def ready_for_production(monkeypatch, tmp_path, authoritative=True):
    monkeypatch.setattr(config, "JWT_SECRET", "p" * 48)
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://ehr_app:from-a-secret-store@db/ehr")   # not the public dev password
    for k, v in {"APP_MODE": "production", "SCRIBE_PROVIDER": "anthropic", "AI_PHI_APPROVED": "1",
                 "CLEARINGHOUSE": "waystar", "CODING_RESOURCES": "clinic", "TRUSTED_PROXIES": "10.0.0.0/8",
                 "IMAGING_STORAGE": "s3", "IMAGING_S3_BUCKET": "clinic-imaging", "IMAGING_S3_REGION": "us-east-1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(storage, "_store", None)   # re-read the imaging store settings above
    data = json.loads((pathlib.Path(coding.__file__).parent / "coding_data" / "demo-2026.json").read_text())
    (tmp_path / "clinic-2026.json").write_text(json.dumps({**data, "version": "clinic-2026.1",
                                                           "authoritative": authoritative}))
    monkeypatch.setattr(coding, "DIR", tmp_path)
    coding._sets.cache_clear()


def test_production_starts_only_with_real_parts(monkeypatch, tmp_path):
    try:
        ready_for_production(monkeypatch, tmp_path)
        assert config.problems() == []
        with TestClient(main.app):                                            # lifespan runs: starts
            pass
        for k, v, word in (("SCRIBE_PROVIDER", "mock", "mock scribe"), ("SCRIBE_PROVIDER", "Mock", "SCRIBE_PROVIDER"),
                           ("CLEARINGHOUSE", "stub", "stub clearinghouse"), ("CLEARINGHOUSE", "waystr", "CLEARINGHOUSE"),
                           ("AI_PHI_APPROVED", "yes", "AI_PHI_APPROVED"), ("CODING_RESOURCES", "demo", "demo coding")):
            with monkeypatch.context() as m:
                m.setenv(k, v)
                coding._sets.cache_clear()
                assert word in " ".join(config.problems()), (k, v)
                with pytest.raises(RuntimeError, match="configuration refused"):
                    with TestClient(main.app):                                # refuses to start
                        pass
        coding._sets.cache_clear()
        ready_for_production(monkeypatch, tmp_path, authoritative=False)      # a renamed demo set: still refused
        assert "not authoritative" in " ".join(config.problems())
    finally:
        coding._sets.cache_clear()


def test_production_refuses_simulated_parts_even_if_startup_is_skipped(monkeypatch):
    """Second locks at the point of use, for a server started without the lifespan check."""
    monkeypatch.setenv("APP_MODE", "production")
    for k in ("SCRIBE_PROVIDER", "CLEARINGHOUSE", "CODING_RESOURCES"):
        monkeypatch.delenv(k, raising=False)
    coding._sets.cache_clear()
    with pytest.raises(scribe.ScribeError, match="refused in production"):
        scribe.structure("Lens OS clear.", {})
    with pytest.raises(RuntimeError, match="refused in production"):
        clearinghouse.get()
    with pytest.raises(LookupError, match="refused in production"):
        coding.resource()
    monkeypatch.setenv("APP_MODE", "staging")
    with pytest.raises(RuntimeError):
        config.mode()
    monkeypatch.setenv("APP_MODE", "development")                             # typos refused in every mode
    monkeypatch.setenv("SCRIBE_PROVIDER", "anthropc")
    assert "SCRIBE_PROVIDER" in " ".join(config.problems())


def test_only_the_encounters_provider_can_process_sign_or_amend(env, h):
    """A second provider of the same clinic (synthetic) cannot write into a colleague's visit."""
    c = env["client"]
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("INSERT INTO users (clinic_id, email, full_name, role, password_hash, npi) SELECT clinic_id, "
                     "'provider2@demo.example', 'Demo Provider Two', 'provider', password_hash, '1999999999' "
                     "FROM users WHERE email = 'provider@demo.example' ON CONFLICT DO NOTHING")
    two = login(c, "provider2@demo.example")
    eid, _, _, body = new_visit(c, h)
    for url, b in ((f"/encounters/{eid}/process", {"transcript": TEXT}), (f"/encounters/{eid}/sign", body),
                   (f"/encounters/{eid}/check-meds", {"medications": []})):
        assert c.post(url, headers=two, json=b).status_code == 403, url
    assert sign(c, h, eid, body).status_code == 200
    assert c.post(f"/encounters/{eid}/amend", headers=two, json={"text": "x"}).status_code == 409
