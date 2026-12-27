"""Ambient encounter sessions in the EHR (app/ambient_ehr.py, migration 016) against a real PostgreSQL: RLS, triggers, row
locks and grants are what is tested, so nothing here is mocked except the extractor in the failure tests.

EHR_TEST_ADMIN_URL=postgresql://postgres:postgres@localhost/postgres python -m pytest -q tests/test_ambient_ehr.py

Synthetic patients and speech only. The default extractor is the simulated keyword one (not AI): these tests show the
integration's mechanics and safety rules, not clinical accuracy.
"""
import os
import threading
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import ambient_ehr, config, db, main, worker
from app.ambient.privacy import AmbientError
from tests.review_util import confirm_items, sign_confirming
from tests.test_integrity import TEXT, h, owner_rows  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

KEY = "synthetic-ambient-key-" + "z" * 24
ROUTINE = ["Both maculas are flat without edema.",
           "There are scattered dot blot hemorrhages in the periphery of both eyes.",
           "You have mild non-proliferative diabetic retinopathy in both eyes.",
           "Follow up in 6 months."]
WRONG = "Sorry, wrong patient."
SECRET_WORD = "Zyxwvutsonian"          # a word that must never reach the audit log


@pytest.fixture(autouse=True)
def ambient_on(monkeypatch):
    monkeypatch.setenv("AMBIENT_ENABLED", "1")
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    monkeypatch.delenv("AMBIENT_PROVIDER", raising=False)
    ambient_ehr._CACHE.clear()
    yield


# ------------------------------------------------------------------------------------------------ helpers

def new_encounter(c, h, tech=None):
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={
        "first_name": "Test", "last_name": "Synth" + uuid.uuid4().hex, "dob": "1960-01-01",
        "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}).json()
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    if tech:
        assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=tech).status_code == 200
    return eid


def start(c, hd, eid, req=None):
    return c.post(f"/ambient/v1/encounters/{eid}/sessions", headers=hd,
                  json={"request_id": req or str(uuid.uuid4()), "consent": {"given_by": "patient", "method": "verbal"}})


def seg(i, text, speaker="physician", **kw):
    return {"id": f"s{i}", "speaker": speaker, "text": text, "start_ms": i * 3000, "end_ms": i * 3000 + 2500, "final": True, **kw}


def feed(c, hd, sid, texts, first=0):
    r = c.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd,
               json={"segments": [seg(first + i, t) for i, t in enumerate(texts)]})
    assert r.status_code == 200, r.text
    return r.json()


def act(c, hd, sid, action):
    return c.post(f"/ambient/v1/sessions/{sid}/{action}", headers=hd, json={})


def finalize(c, hd, sid, expected=0, working=None, req=None):
    return c.post(f"/ambient/v1/sessions/{sid}/finalize", headers=hd, json={
        "request_id": req or str(uuid.uuid4()), "expected_draft_version": expected, "expected_working_revision": working})


def session(c, h, texts=ROUTINE, stop=True, tech=None):
    eid = new_encounter(c, h, tech)
    r = start(c, h["provider"], eid)
    assert r.status_code == 201, r.text
    sid = r.json()["session_id"]
    if texts:
        feed(c, h["provider"], sid, texts)
    if stop:
        assert act(c, h["provider"], sid, "stop").status_code == 200
    return eid, sid


def sign_body(note):
    return {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}


def draft(c, hd, sid):
    r = c.get(f"/ambient/v1/sessions/{sid}/draft", headers=hd)
    assert r.status_code == 200, r.text
    return r.json()["draft"]


def resolve(c, hd, sid, hold, action="confirm_right_patient", req=None, **kw):
    return c.post(f"/ambient/v1/sessions/{sid}/identity-resolutions", headers=hd, json={
        "request_id": req or str(uuid.uuid4()), "hold_id": hold, "action": action, "attest": True, **kw})


def parallel(*calls):
    out, gate = [None] * len(calls), threading.Barrier(len(calls))

    def go(i, fn):
        with TestClient(main.app) as tc:
            gate.wait(10)
            out[i] = fn(tc)
    ts = [threading.Thread(target=go, args=(i, f)) for i, f in enumerate(calls)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not any(t.is_alive() for t in ts), "a request hung (deadlock?)"
    return out


def count(env, table, eid):
    return owner_rows(env, f"SELECT count(*) AS n FROM {table} WHERE encounter_id = %s", eid)[0]["n"]


def ai_versions(env, eid):
    return [r["version"] for r in owner_rows(env, "SELECT version FROM notes WHERE encounter_id = %s AND kind = 'ai_draft' "
                                                  "ORDER BY version", eid)]


def status(env, eid):
    return owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"]


def second_provider(env, c):
    """Another provider in the SAME clinic (a colleague): created by the owner with the seeded demo password."""
    email = "provider2@demo.example"
    if not owner_rows(env, "SELECT 1 FROM users WHERE email = %s", email):
        with psycopg.connect(env["owner"]) as o:
            o.execute("INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, %s, 'Demo Provider 2', "
                      "'provider', password_hash FROM users WHERE email = 'provider@demo.example'", (email,))
    return login(c, email)


# ================================================================================ 1. feature flag off

def test_flag_off_every_route_is_a_plain_404_before_authentication(env, h, monkeypatch):
    c = env["client"]
    eid, sid = session(c, h)
    monkeypatch.setenv("AMBIENT_ENABLED", "0")
    before = owner_rows(env, "SELECT count(*) AS n FROM ambient_sessions")[0]["n"]
    calls = [("get", "/ambient/v1/capabilities"), ("post", f"/ambient/v1/encounters/{eid}/sessions"),
             ("get", f"/ambient/v1/encounters/{eid}/sessions"), ("get", f"/ambient/v1/sessions/{sid}"),
             ("post", f"/ambient/v1/sessions/{sid}/segments"), ("post", f"/ambient/v1/sessions/{sid}/finalize"),
             ("post", f"/ambient/v1/sessions/{sid}/identity-resolutions"), ("get", f"/ambient/v1/sessions/{sid}/draft")]
    for method, path in calls:
        for headers in ({}, h["provider"]):
            r = getattr(c, method)(path, headers=headers, **({"json": {}} if method == "post" else {}))
            assert r.status_code == 404 and r.json() == {"detail": "Not Found"}, (path, r.text)
    assert owner_rows(env, "SELECT count(*) AS n FROM ambient_sessions")[0]["n"] == before


def test_flag_off_the_classic_visit_is_unchanged(env, h, monkeypatch):
    """Dictation -> /process -> physician-draft -> /sign with the flag off: no ambient review item, no ambient row,
    signs as before. (The whole pre-existing suite also runs with the flag off: see the PR's test report.)"""
    monkeypatch.setenv("AMBIENT_ENABLED", "0")
    c = env["client"]
    eid = new_encounter(c, h)
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": TEXT}).json()
    got = c.get(f"/encounters/{eid}/physician-draft", headers=h["provider"]).json()
    assert got["working"] is None
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=sign_body(note))
    if r.status_code == 422:
        assert not any(i["category"] == "ambient" for i in r.json()["detail"]["review"]["items"])
        r = sign_confirming(c, h["provider"], eid, sign_body(note))
    assert r.status_code == 200, r.text
    assert count(env, "ambient_sessions", eid) == 0


def test_production_refuses_the_flag(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    assert any("AMBIENT_ENABLED" in p for p in config.problems())
    monkeypatch.setenv("APP_MODE", "test")
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", "short")
    assert any("AMBIENT_SNAPSHOT_KEY" in p for p in config.problems())
    monkeypatch.setenv("AMBIENT_ENABLED", "0")
    assert not any("AMBIENT" in p for p in config.problems())


# ================================================================================ 2. ownership and isolation

def test_cross_tenant_and_wrong_provider_are_refused(env, h):
    c = env["client"]
    eid, sid = session(c, h, stop=False)
    other_clinic = login(c, "provider@other.example")
    colleague = second_provider(env, c)
    for hd, want in ((other_clinic, 404), (colleague, 403), (h["technician"], 403), (h["admin"], 403), (h["biller"], 403)):
        assert c.get(f"/ambient/v1/sessions/{sid}", headers=hd).status_code == want
        assert c.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd, json={"segments": [seg(9, SECRET_WORD)]}).status_code == want
        assert act(c, hd, sid, "discard").status_code == want
        assert act(c, hd, sid, "withdraw-consent").status_code == want
        assert c.get(f"/ambient/v1/sessions/{sid}/draft", headers=hd).status_code == want
        assert finalize(c, hd, sid).status_code == want
        assert start(c, hd, eid).status_code == want
        assert c.get(f"/ambient/v1/encounters/{eid}/sessions", headers=hd).status_code == want
    assert c.get(f"/ambient/v1/sessions/{sid}", headers=h["provider"]).json()["state"] == "recording"
    assert c.get(f"/ambient/v1/sessions/{sid}", headers=h["provider"]).json()["segments"] == len(ROUTINE)
    # database level: the app role sees nothing of another clinic, and cannot attach a session to another clinic's visit
    with psycopg.connect(env["owner"], row_factory=dict_row) as o:
        other = o.execute("SELECT clinic_id, user_id FROM users WHERE email = 'provider@other.example'").fetchone()
    with db.scoped(other["clinic_id"], other["user_id"]) as conn:
        assert conn.execute("SELECT count(*) AS n FROM ambient_sessions").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM ambient_identity_holds").fetchone()["n"] == 0
        assert conn.execute("INSERT INTO ambient_sessions (clinic_id, encounter_id, patient_id, provider_id, state, consent_given_by, "
                         "consent_method, consent_recorded_by, request_id, provider_kind, expires_at) SELECT current_clinic(), "
                         "encounter_id, patient_id, provider_id, 'recording', 'patient', 'verbal', provider_id, gen_random_uuid(), "
                         "'simulated', now() + interval '1 hour' FROM encounters WHERE encounter_id = %s", (eid,)).rowcount == 0   # invisible


def test_the_client_cannot_name_the_patient_clinic_or_actor(env, h):
    c = env["client"]
    eid, sid = session(c, h, texts=[*ROUTINE, WRONG])
    hold = draft(c, h["provider"], sid)["identity"]["holds"][0]["id"]
    for extra in ({"patient_id": str(uuid.uuid4())}, {"encounter_id": str(uuid.uuid4())}, {"resolved_by": {"user_id": "x"}},
                  {"clinic_id": str(uuid.uuid4())}):
        assert resolve(c, h["provider"], sid, hold, **extra).status_code == 422
    r = c.post(f"/ambient/v1/encounters/{eid}/sessions", headers=h["provider"], json={
        "request_id": str(uuid.uuid4()), "consent": {"given_by": "patient", "method": "verbal"}, "patient_id": str(uuid.uuid4())})
    assert r.status_code == 422


def test_database_refuses_a_session_for_another_provider_or_patient(env, h):
    c = env["client"]
    eid = new_encounter(c, h)
    with psycopg.connect(env["owner"], row_factory=dict_row) as o:
        e = o.execute("SELECT * FROM encounters WHERE encounter_id = %s", (eid,)).fetchone()
        other_patient = o.execute("SELECT patient_id FROM patients WHERE clinic_id = %s AND patient_id <> %s LIMIT 1",
                                  (e["clinic_id"], e["patient_id"])).fetchone()["patient_id"]
        for patient in (other_patient,):
            with pytest.raises(psycopg.errors.CheckViolation):
                o.execute("INSERT INTO ambient_sessions (clinic_id, encounter_id, patient_id, provider_id, state, consent_given_by, "
                          "consent_method, consent_recorded_by, request_id, provider_kind, expires_at) VALUES (%s, %s, %s, %s, "
                          "'recording', 'patient', 'verbal', %s, gen_random_uuid(), 'simulated', now() + interval '1 hour')",
                          (e["clinic_id"], eid, patient, e["provider_id"], e["provider_id"]))
            o.rollback()


# ================================================================================ 3. lifecycle, consent, idempotency

def test_full_lifecycle_and_safe_retries(env, h):
    c = env["client"]
    hd = h["provider"]
    eid = new_encounter(c, h)
    req = str(uuid.uuid4())
    a, b = start(c, hd, eid, req), start(c, hd, eid, req)
    assert (a.status_code, b.status_code) == (201, 200) and b.json()["replayed"] and a.json()["session_id"] == b.json()["session_id"]
    sid = a.json()["session_id"]
    assert start(c, hd, eid).json()["detail"]["code"] == "active_session_exists"
    feed(c, hd, sid, ROUTINE[:2])
    again = feed(c, hd, sid, ROUTINE[:2])                       # network retry of the same batch
    assert again["counts"]["duplicate"] == 2 and again["session"]["segments"] == 2
    assert act(c, hd, sid, "pause").json()["state"] == "paused"
    assert act(c, hd, sid, "pause").status_code == 200          # retry: no-op
    r = c.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd, json={"segments": [seg(7, "Lens is clear in both eyes.")]})
    assert r.json()["counts"]["rejected"] == 1 and r.json()["session"]["segments"] == 2   # new speech while paused: not stored
    assert act(c, hd, sid, "resume").json()["state"] == "recording"
    feed(c, hd, sid, ROUTINE[2:], first=2)
    assert act(c, hd, sid, "stop").json()["state"] == "stopped"
    assert act(c, hd, sid, "resume").status_code == 409         # stopped is not resumable
    events = [r["detail"]["event"] for r in owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'AMBIENT' AND "
                                                            "record_id = %s ORDER BY log_id", sid)]
    assert events == ["consent_given", "paused", "resumed", "stopped"]
    listed = c.get(f"/ambient/v1/encounters/{eid}/sessions", headers=hd).json()["sessions"]
    assert [s["session_id"] for s in listed] == [sid]


def test_consent_withdrawal_erases_transcript_and_unsigned_draft_and_blocks_signing(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=[*ROUTINE, f"The patient's cat is called {SECRET_WORD}."])
    note = finalize(c, hd, sid).json()
    assert owner_rows(env, "SELECT transcript FROM notes WHERE encounter_id = %s AND version = 1", eid)[0]["transcript"]
    r = act(c, hd, sid, "withdraw-consent")
    assert r.status_code == 200 and r.json()["state"] == "withdrawn"
    row = owner_rows(env, "SELECT snapshot, end_reason FROM ambient_sessions WHERE session_id = %s", sid)[0]
    assert row["snapshot"] is None and row["end_reason"] == "withdrawn"
    n = owner_rows(env, "SELECT transcript, content FROM notes WHERE encounter_id = %s AND version = 1", eid)[0]
    assert n["transcript"] == "" and n["content"]["redacted"] is True and SECRET_WORD not in str(n["content"])
    assert act(c, hd, sid, "withdraw-consent").status_code == 200          # retry: no-op
    assert c.get(f"/ambient/v1/sessions/{sid}/draft", headers=hd).status_code == 409
    assert c.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd, json={"segments": [seg(20, "x")]}).status_code == 409
    assert finalize(c, hd, sid, expected=1).status_code == 409
    r = sign_confirming(c, hd, eid, sign_body(note))
    assert r.status_code == 409 and "withdrawn" in r.text and status(env, eid) not in ("signed", "billed")
    # a new dictated draft is the way forward; the withdrawn draft is no longer the latest
    note2 = c.post(f"/encounters/{eid}/process", headers=hd, json={"transcript": TEXT}).json()
    assert sign_confirming(c, hd, eid, sign_body(note2)).status_code == 200
    assert SECRET_WORD not in str(owner_rows(env, "SELECT detail FROM audit_logs"))


def test_a_withdrawn_conversation_does_not_come_back_with_the_physicians_copy(env, h):
    """The physician's saved copy of a note from a recording still holds what was said there. "Make the note again" keeps a physician's copy, but never that one."""
    c, hd = env["client"], h["provider"]
    eid, sid = session(c, h, texts=ROUTINE)
    note = finalize(c, hd, sid).json()
    x = {k: note[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}
    x["findings"]["cornea_od"] = f"clear, {SECRET_WORD}"
    r = c.put(f"/encounters/{eid}/physician-draft", headers=hd, json={"source_draft_version": note["draft_version"], "expected_revision": 0, "request_id": str(uuid.uuid4()), "content": x, "review_decisions": []})
    assert r.status_code == 200, r.text
    assert act(c, hd, sid, "withdraw-consent").status_code == 200
    r = c.post(f"/encounters/{eid}/process", headers=hd, json={"transcript": TEXT, "working_revision": 1})
    assert r.status_code == 200 and "kept" not in r.json() and SECRET_WORD not in r.text


def test_discard_after_finalize_is_the_same_wipe(env, h):
    c = env["client"]
    eid, sid = session(c, h)
    note = finalize(c, h["provider"], sid).json()
    assert act(c, h["provider"], sid, "discard").json()["state"] == "discarded"
    assert act(c, h["provider"], sid, "withdraw-consent").json()["state"] == "withdrawn"     # recorded after a discard
    assert sign_confirming(c, h["provider"], eid, sign_body(note)).status_code == 409


# ================================================================================ 4. into the AI draft pipeline

def test_finalize_creates_one_ai_draft_and_nothing_else(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h)
    req = str(uuid.uuid4())
    a = finalize(c, hd, sid, req=req)
    assert a.status_code == 201 and a.json()["draft_version"] == 1 and a.json()["source"] == "ambient" and a.json()["simulated"]
    b = finalize(c, hd, sid, req=req)                            # retry of the same request
    assert b.status_code == 200 and b.json()["replayed"] and b.json()["draft_version"] == 1
    d = finalize(c, hd, sid, expected=1)                         # a new request for the same transcript: deduplicated
    assert d.status_code == 200 and d.json()["replayed"] and d.json()["draft_version"] == 1
    assert ai_versions(env, eid) == [1]
    for table in ("billing_claims", "medications", "tasks", "problems", "physician_drafts", "prescriptions"):
        try:
            assert count(env, table, eid) == 0, table
        except psycopg.errors.UndefinedColumn:
            pass
    assert status(env, eid) in ("queued", "in-progress")
    # the stored dictation is the speaker-labelled transcript, and the workspace's existing draft API reads it
    assert owner_rows(env, "SELECT transcript FROM notes WHERE encounter_id = %s", eid)[0]["transcript"].startswith("Physician: ")
    got = c.get(f"/encounters/{eid}/physician-draft", headers=hd).json()
    assert got["latest_source_draft_version"] == 1


def test_physician_edits_are_never_pushed_aside_silently(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, stop=False)
    note = finalize(c, hd, sid).json()
    content = {**sign_body(note), "fulfilled_recalls": []}
    content.pop("draft_version")
    content["findings"] = {**content["findings"], "lens_os": "3+ NS"}          # the physician types a finding
    r = c.put(f"/encounters/{eid}/physician-draft", headers=hd, json={
        "source_draft_version": 1, "expected_revision": 0, "request_id": str(uuid.uuid4()), "content": content})
    assert r.status_code == 200, r.text
    feed(c, hd, sid, ["The lens of the left eye has 1+ nuclear sclerosis."], first=10)
    assert finalize(c, hd, sid, expected=1).json()["detail"]["code"] == "working_draft_exists"
    assert finalize(c, hd, sid, expected=0, working=1).json()["detail"]["code"] == "draft_version_changed"
    r = finalize(c, hd, sid, expected=1, working=1)
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["findings"]["lens_os"] == "3+ NS"                                # typed value kept, never overwritten
    assert new["ambient"]["draft"]["physician_entered_kept"]                    # and the spoken difference is flagged
    got = c.get(f"/encounters/{eid}/physician-draft", headers=hd).json()
    assert got["stale_source"] is True and got["working"]["content"]["findings"]["lens_os"] == "3+ NS"   # edits kept as history


def test_ambient_blocking_issues_are_carried_into_value_bound_review(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=[*ROUTINE, "Pressure is 18 in the right eye.", "Pressure is 24 in the right eye."])
    note = finalize(c, hd, sid).json()
    carried = note["ambient"]["review_items"]
    assert carried and all(i["item_id"].startswith("ambient:") for i in carried)
    r = c.post(f"/encounters/{eid}/sign", headers=hd, json=sign_body(note))
    assert r.status_code == 422
    items = r.json()["detail"]["review"]["items"]
    amb = [i for i in items if i["category"] == "ambient"]
    assert {i["item_id"] for i in amb} == {i["item_id"] for i in carried} and all(i["actions"] == ["confirm"] for i in amb)
    bare = c.post(f"/encounters/{eid}/sign", headers=hd, json={**sign_body(note), "acknowledged": [i["item_id"] for i in amb]})
    assert bare.status_code == 422                                              # bare ids never confirm
    forged = [{"item_id": i["item_id"], "fingerprint": "0" * 16} for i in amb]
    assert c.post(f"/encounters/{eid}/sign", headers=hd, json={**sign_body(note), "acknowledgements": forged}).status_code == 422
    r = c.post(f"/encounters/{eid}/sign", headers=hd, json={**sign_body(note), "acknowledgements": confirm_items(items)})
    assert r.status_code == 200, r.text
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert {a["id"] for a in signed["acknowledged"]} >= {i["item_id"] for i in amb}


# ================================================================================ 5. identity holds

def test_wrong_patient_hold_blocks_signing_until_resolved_and_refinalized(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=[*ROUTINE, WRONG])
    note = finalize(c, hd, sid).json()
    holds = note["ambient"]["draft"]["identity"]["holds"]
    assert len(holds) == 1 and note["ambient"]["draft"]["identity"]["signing_blocked"]
    hid = holds[0]["id"]
    idents = [i for i in note["ambient"]["review_items"] if i["item_id"] == f"ambient:identity:{hid}"]
    assert idents and idents[0]["confirmable"] is False
    # no acknowledgement of any kind signs it: the review item is not confirmable and the database refuses anyway
    r = c.post(f"/encounters/{eid}/sign", headers=hd, json=sign_body(note))
    items = r.json()["detail"]["review"]["items"]
    assert next(i for i in items if i["item_id"] == f"ambient:identity:{hid}")["actions"] == []
    forced = [{"item_id": i["item_id"], "fingerprint": i["fingerprint"]} for i in items]
    assert c.post(f"/encounters/{eid}/sign", headers=hd, json={**sign_body(note), "acknowledgements": forced}).status_code in (409, 422)
    assert status(env, eid) not in ("signed", "billed")
    assert owner_rows(env, "SELECT status FROM ambient_identity_holds WHERE session_id = %s", sid)[0]["status"] == "open"
    # the explicit action, bound to the encounter's patient and the signed-in provider
    assert resolve(c, hd, sid, "idh_0000000000000000").json()["detail"]["code"] == "identity_refused"
    assert resolve(c, hd, sid, hid, expected_identity_version=0).json()["detail"]["code"] == "identity_conflict"
    req = str(uuid.uuid4())
    r = resolve(c, hd, sid, hid, req=req, reason="checked name and date of birth")
    assert r.status_code == 200 and r.json()["result"] == "released"
    assert resolve(c, hd, sid, hid, req=req, reason="checked name and date of birth").json()["result"] == "already_resolved"
    assert resolve(c, hd, sid, hid, action="confirm_wrong_patient", req=req).json()["detail"]["code"] == "request_id_reused"
    row = owner_rows(env, "SELECT * FROM ambient_identity_holds WHERE session_id = %s", sid)[0]
    assert row["status"] == "resolved" and str(row["resolved_by"]) == owner_rows(
        env, "SELECT provider_id FROM encounters WHERE encounter_id = %s", eid)[0]["provider_id"].__str__()
    # the old draft was made while the hold was open: the database refuses it (session moved on); finalize again
    assert sign_confirming(c, hd, eid, sign_body(note)).status_code in (409, 422)
    note2 = finalize(c, hd, sid, expected=1)
    assert note2.status_code == 201 and not note2.json()["ambient"]["draft"]["identity"]["signing_blocked"]
    r = sign_confirming(c, hd, eid, sign_body(note2.json()))
    assert r.status_code == 200, r.text


def test_confirmed_wrong_patient_can_never_be_signed_from_that_session(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=[*ROUTINE, WRONG])
    hid = draft(c, hd, sid)["identity"]["holds"][0]["id"]
    assert resolve(c, hd, sid, hid, action="confirm_wrong_patient").json()["result"] == "confirmed_wrong"
    assert resolve(c, hd, sid, hid).json()["detail"]["code"] == "identity_refused"        # cannot be reversed
    with psycopg.connect(env["owner"]) as o:                                              # not even by the database owner
        with pytest.raises(psycopg.errors.CheckViolation):
            o.execute("UPDATE ambient_identity_holds SET status = 'resolved' WHERE session_id = %s", (sid,))
        o.rollback()
        with pytest.raises(psycopg.errors.CheckViolation):
            o.execute("DELETE FROM ambient_identity_holds WHERE session_id = %s", (sid,))
    note = finalize(c, hd, sid).json()
    assert sign_confirming(c, hd, eid, sign_body(note)).status_code in (409, 422) and status(env, eid) not in ("signed", "billed")


def test_identity_hold_survives_restart_reconnect_and_transcript_revision(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=[*ROUTINE, WRONG], stop=False)
    hid = owner_rows(env, "SELECT hold_id FROM ambient_identity_holds WHERE session_id = %s", sid)[0]["hold_id"]
    # "restart": every pooled connection and the process-local cache are gone; a new client continues the same session
    db.close_all()
    ambient_ehr._CACHE.clear()
    with TestClient(main.app) as fresh:
        # the transcriber revises the warning away (higher revision of the same segment): the hold must stay open
        r = fresh.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd, json={
            "segments": [seg(len(ROUTINE), "Sorry, the lens is clear.", revision=5)]})
        assert r.status_code == 200 and r.json()["counts"]["replaced"] == 1, r.text
        d = draft(fresh, hd, sid)
        assert [x["id"] for x in d["identity"]["holds"]] == [hid] and d["identity"]["holds"][0]["status"] == "open"
        assert d["identity"]["holds"][0]["warning_in_transcript"] is False and d["identity"]["signing_blocked"]
        assert fresh.get(f"/ambient/v1/sessions/{sid}", headers=hd).json()["identity"]["holds"] == [{"hold_id": hid, "status": "open"}]
        assert act(fresh, hd, sid, "stop").status_code == 200
        note = finalize(fresh, hd, sid).json()
        assert sign_confirming(fresh, hd, eid, sign_body(note)).status_code in (409, 422)


def test_restart_recovery_keeps_transcript_consent_and_state(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=ROUTINE[:2], stop=False)
    assert act(c, hd, sid, "pause").status_code == 200
    db.close_all()
    ambient_ehr._CACHE.clear()
    with TestClient(main.app) as fresh:
        s = fresh.get(f"/ambient/v1/sessions/{sid}", headers=hd).json()
        assert s["state"] == "paused" and s["segments"] == 2 and s["consent"]["given_by"] == "patient"
        assert act(fresh, hd, sid, "resume").json()["state"] == "recording"
        feed(fresh, hd, sid, ROUTINE[2:], first=2)
        assert act(fresh, hd, sid, "stop").status_code == 200
        note = finalize(fresh, hd, sid).json()
        assert note["findings"]["assessment_text"] and note["findings"]["macula_od"]
    # the stored state is encrypted: the transcript words are not readable in the table
    raw = owner_rows(env, "SELECT snapshot FROM ambient_sessions WHERE session_id = %s", sid)[0]["snapshot"]
    assert b"maculas" not in bytes(raw) and b"consent_log" not in bytes(raw)


# ================================================================================ 6. concurrency and signing races

def test_concurrent_segment_batches_lose_nothing(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=None, stop=False)
    batches = [[seg(10 * k + i, f"Note {k}-{i}: the cornea is clear in the right eye.") for i in range(3)] for k in range(6)]
    res = parallel(*[(lambda tc, b=b: tc.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd, json={"segments": b}))
                     for b in batches])
    assert all(r.status_code == 200 for r in res), [r.text for r in res]
    s = c.get(f"/ambient/v1/sessions/{sid}", headers=hd).json()
    assert s["segments"] == 18 and s["row_version"] == 1 + 6


def test_concurrent_finalize_makes_exactly_one_draft(env, h):
    for _ in range(4):
        c = env["client"]
        hd = h["provider"]
        eid, sid = session(c, h)
        same = str(uuid.uuid4())
        res = parallel(*[(lambda tc, r=r: finalize(tc, hd, sid, req=r)) for r in (same, same, None, None)])
        codes = sorted(r.status_code for r in res)
        assert codes.count(201) == 1 and all(x in (200, 201, 409) for x in codes), [r.text for r in res]
        for r in res:
            if r.status_code == 409:
                assert r.json()["detail"]["code"] == "draft_version_changed"
        assert ai_versions(env, eid) == [1] and count(env, "ambient_finalizations", eid) == 1


def test_finalize_racing_the_signature(env, h):
    """A dictated draft exists; ambient finalize and /sign of the dictated draft run at once. Exactly one decides."""
    outcomes = set()
    for _ in range(5):
        c = env["client"]
        hd = h["provider"]
        eid, sid = session(c, h)
        note = c.post(f"/encounters/{eid}/process", headers=hd, json={"transcript": TEXT}).json()
        body = sign_body(note)                     # TEXT signs without review items, so the race is on the lock alone
        f, s = parallel(lambda tc: finalize(tc, hd, sid, expected=1),
                        lambda tc: tc.post(f"/encounters/{eid}/sign", headers=hd, json=body))
        if s.status_code == 200:
            assert f.status_code == 409 and f.json()["detail"]["code"] == "encounter_signed" and ai_versions(env, eid) == [1]
            assert owner_rows(env, "SELECT state, snapshot FROM ambient_sessions WHERE session_id = %s", sid)[0] == {
                "state": "closed", "snapshot": None}
            outcomes.add("sign")
        else:
            assert f.status_code == 201 and s.status_code == 409, (f.text[:300], s.text[:300])
            assert status(env, eid) not in ("signed", "billed")
            assert ai_versions(env, eid) == [1, 2]
            outcomes.add("finalize")
    print("finalize/sign race outcomes:", sorted(outcomes))
    assert outcomes            # either order is correct; what matters is that each round has exactly one winner


def test_signing_waits_for_the_recording_to_stop(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, stop=False)
    note = finalize(c, hd, sid).json()
    r = sign_confirming(c, hd, eid, sign_body(note))
    assert r.status_code == 409 and "still running" in r.text
    assert act(c, hd, sid, "stop").status_code == 200
    assert sign_confirming(c, hd, eid, sign_body(note)).status_code == 200
    s = c.get(f"/ambient/v1/sessions/{sid}", headers=hd).json()
    assert s["state"] == "closed" and s["end_reason"] == "signed"
    assert owner_rows(env, "SELECT snapshot FROM ambient_sessions WHERE session_id = %s", sid)[0]["snapshot"] is None
    assert finalize(c, hd, sid, expected=1).json()["detail"]["code"] == "encounter_signed"
    assert start(c, hd, eid).json()["detail"]["code"] == "encounter_signed"


def test_a_stale_ambient_draft_cannot_be_signed(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, stop=False)
    note = finalize(c, hd, sid).json()
    feed(c, hd, sid, ["The lens of the right eye has 2+ nuclear sclerosis."], first=20)
    assert act(c, hd, sid, "stop").status_code == 200
    r = sign_confirming(c, hd, eid, sign_body(note))
    assert r.status_code == 409 and "finalize it again" in r.text
    note2 = finalize(c, hd, sid, expected=1).json()
    assert note2["draft_version"] == 2
    assert sign_confirming(c, hd, eid, sign_body(note)).status_code == 409            # draft 1 is no longer the latest
    assert sign_confirming(c, hd, eid, sign_body(note2)).status_code == 200


def test_resolution_racing_the_signature(env, h):
    for _ in range(3):
        c = env["client"]
        hd = h["provider"]
        eid, sid = session(c, h, texts=[*ROUTINE, WRONG])
        note = finalize(c, hd, sid).json()
        hid = note["ambient"]["draft"]["identity"]["holds"][0]["id"]
        r, s = parallel(lambda tc: resolve(tc, hd, sid, hid),
                        lambda tc: sign_confirming(tc, hd, eid, sign_body(note)))
        assert r.status_code == 200 and s.status_code in (409, 422) and status(env, eid) not in ("signed", "billed")


# ================================================================================ 7. partial failures and retention

class Boom:
    """An extractor whose provider fails (timeout) on every call: nothing may be stored."""
    name, simulated, needs_deid, model, version, prompt_version = "simulated", True, False, "boom", "x", None

    def extract_many(self, todo, all_utts, usage, should_stop=None):
        raise AmbientError("timeout", "the provider did not answer in time", True)


def test_engine_failure_during_finalize_stores_nothing(env, h, monkeypatch):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h)
    before = owner_rows(env, "SELECT row_version FROM ambient_sessions WHERE session_id = %s", sid)[0]
    monkeypatch.setattr(ambient_ehr.extractors, "default_extractor", lambda: Boom())
    r = finalize(c, hd, sid)
    assert r.status_code == 503 and r.json()["detail"]["retryable"] and r.json()["detail"]["code"] == "ambient_timeout"
    assert ai_versions(env, eid) == [] and count(env, "ambient_finalizations", eid) == 0
    assert owner_rows(env, "SELECT row_version FROM ambient_sessions WHERE session_id = %s", sid)[0] == before
    monkeypatch.undo()
    monkeypatch.setenv("AMBIENT_ENABLED", "1")
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    assert finalize(c, hd, sid).status_code == 201                                     # the retry works


def test_database_failure_mid_request_rolls_back_everything(env, h, monkeypatch):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=ROUTINE[:1], stop=False)
    before = owner_rows(env, "SELECT row_version, segments FROM ambient_sessions WHERE session_id = %s", sid)[0]

    def broken(conn, row, s):
        conn.execute("SELECT 1/0")
    monkeypatch.setattr(ambient_ehr, "_sync_holds", broken)
    with pytest.raises(Exception):
        c.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd, json={"segments": [seg(5, WRONG)]})
    assert owner_rows(env, "SELECT row_version, segments FROM ambient_sessions WHERE session_id = %s", sid)[0] == before
    monkeypatch.undo()
    monkeypatch.setenv("AMBIENT_ENABLED", "1")
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    feed(c, hd, sid, [WRONG], first=5)                                                 # the retry stores it, with its hold
    assert owner_rows(env, "SELECT status FROM ambient_identity_holds WHERE session_id = %s", sid)[0]["status"] == "open"


def test_a_wrong_key_reads_nothing(env, h, monkeypatch):
    c = env["client"]
    eid, sid = session(c, h, stop=False)
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", "another-key-" + "q" * 30)
    with pytest.raises(Exception):
        c.get(f"/ambient/v1/sessions/{sid}/draft", headers=h["provider"])
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    assert c.get(f"/ambient/v1/sessions/{sid}/draft", headers=h["provider"]).status_code == 200


def test_retention_limit_and_worker_purge(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, stop=False)
    with psycopg.connect(env["owner"]) as o:     # pretend 12 hours passed (the trigger forbids moving expiry: bypass it here)
        o.execute("SET session_replication_role = replica")
        o.execute("UPDATE ambient_sessions SET created_at = created_at - interval '13 hours', expires_at = created_at - interval '1 hour' "
                  "WHERE session_id = %s", (sid,))
    assert c.get(f"/ambient/v1/sessions/{sid}/draft", headers=hd).json()["detail"]["code"] == "session_expired"
    assert c.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd, json={"segments": [seg(30, "x")]}).status_code == 410
    assert worker.purge_ambient(config.WORKER_DATABASE_URL) >= 1
    row = owner_rows(env, "SELECT state, snapshot, end_reason FROM ambient_sessions WHERE session_id = %s", sid)[0]
    assert row == {"state": "closed", "snapshot": None, "end_reason": "expired"}
    assert start(c, hd, eid).status_code == 201                                       # a new session can begin


def test_sessions_and_finalizations_are_permanent_records(env, h):
    c = env["client"]
    eid, sid = session(c, h)
    finalize(c, h["provider"], sid)
    with psycopg.connect(env["owner"]) as o:
        for q in ("DELETE FROM ambient_sessions WHERE session_id = %s", "DELETE FROM ambient_finalizations WHERE session_id = %s",
                  "UPDATE ambient_finalizations SET transcript_revision = 0 WHERE session_id = %s",
                  "UPDATE ambient_sessions SET patient_id = gen_random_uuid(), row_version = row_version + 1 WHERE session_id = %s"):
            with pytest.raises(psycopg.Error):
                o.execute(q, (sid,))
            o.rollback()
    with psycopg.connect(config.DATABASE_URL) as app_role:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app_role.execute("UPDATE notes SET transcript = '' WHERE encounter_id = %s", (eid,))


def test_audit_trail_has_events_and_no_words(env, h):
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=[*ROUTINE, f"{SECRET_WORD} is the patient's village.", WRONG])
    hid = draft(c, hd, sid)["identity"]["holds"][0]["id"]
    resolve(c, hd, sid, hid)
    finalize(c, hd, sid)
    rows = owner_rows(env, "SELECT action, table_name, detail FROM audit_logs WHERE record_id = %s", sid)
    events = {r["detail"].get("event") for r in rows if r["action"] == "AMBIENT"}
    assert {"consent_given", "stopped", "identity_resolved", "finalized"} <= events
    assert {"ambient_sessions", "ambient_identity_holds", "ambient_finalizations"} <= {r["table_name"] for r in rows}
    assert SECRET_WORD not in str(owner_rows(env, "SELECT * FROM audit_logs"))


def test_the_database_itself_refuses_signing_with_an_open_hold_or_a_live_recording(env, h):
    """Even a code path that skipped every API check cannot sign: the trigger on encounters decides (as the API role)."""
    c = env["client"]
    hd = h["provider"]
    eid, sid = session(c, h, texts=[*ROUTINE, WRONG])
    finalize(c, hd, sid)
    e = owner_rows(env, "SELECT clinic_id, provider_id FROM encounters WHERE encounter_id = %s", eid)[0]
    with pytest.raises(psycopg.errors.CheckViolation, match="identity hold"):
        with db.scoped(e["clinic_id"], e["provider_id"]) as conn:
            conn.execute("UPDATE encounters SET status = 'signed' WHERE encounter_id = %s", (eid,))
    eid2, sid2 = session(c, h, stop=False)
    with pytest.raises(psycopg.errors.CheckViolation, match="still running"):
        with db.scoped(e["clinic_id"], e["provider_id"]) as conn:
            conn.execute("UPDATE encounters SET status = 'signed' WHERE encounter_id = %s", (eid2,))
    assert status(env, eid) not in ("signed", "billed") and status(env, eid2) not in ("signed", "billed")


def test_working_draft_save_racing_finalize(env, h):
    seen = set()
    for _ in range(6):
        c = env["client"]
        hd = h["provider"]
        eid, sid = session(c, h, stop=False)
        note = finalize(c, hd, sid).json()
        feed_more = c.post(f"/ambient/v1/sessions/{sid}/segments", headers=hd,
                           json={"segments": [seg(40, "Lens is clear in both eyes.", revision=1)]})
        assert feed_more.status_code == 200
        content = {**sign_body(note), "fulfilled_recalls": []}
        content.pop("draft_version")
        put = lambda tc: tc.put(f"/encounters/{eid}/physician-draft", headers=hd, json={
            "source_draft_version": 1, "expected_revision": 0, "request_id": str(uuid.uuid4()), "content": content})
        p, f = parallel(put, lambda tc: finalize(tc, hd, sid, expected=1, working=None))
        seen.add(p.status_code)
        if p.status_code == 200:      # the save landed first: finalize must not push it aside
            assert f.status_code == 409 and f.json()["detail"]["code"] == "working_draft_exists" and ai_versions(env, eid) == [1]
        else:                         # finalize landed first: the save is refused, nothing silently lost
            assert f.status_code == 201 and p.status_code == 409 and p.json()["detail"]["code"] == "source_draft_changed"
    print("save/finalize race outcomes (200 = save first, 409 = finalize first):", sorted(seen))
