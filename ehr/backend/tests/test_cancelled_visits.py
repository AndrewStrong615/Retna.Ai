"""A visit opened by mistake can be cancelled with a reason (POST /encounters/{id}/cancel, migration 019): off every list,
kept in the chart, final, and nothing it holds is cancelled unseen."""
import datetime as dt
import threading

import psycopg
import pytest

from app import storage
from tests.test_imaging import PNG, png
from tests.test_integrity import TEXT, h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_unsigned_visits import backdate, unsigned


def cancel(c, h, eid, reason="Opened by mistake", seen=(), role="provider"):
    return c.post(f"/encounters/{eid}/cancel", headers=h[role], json={"reason": reason, "seen": list(seen)})


def empty_visit(c, h, last="Mistake"):
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"],
               json={"first_name": "Opened", "last_name": last, "dob": "1960-01-01"}).json()["patient_id"]
    return c.post("/encounters", headers=h["provider"], json={"patient_id": p}).json()["encounter_id"], p


def status(env, eid):
    return owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"]


def test_an_empty_visit_leaves_every_list_and_stays_in_the_chart(env, h):
    c = env["client"]
    eid, pid = empty_visit(c, h)
    backdate(env, eid, 2)
    assert eid in unsigned(c, h)
    assert cancel(c, h, eid, "  Duplicate visit ").json() == {"status": "cancelled", "appointment_reopened": False}
    assert eid not in unsigned(c, h)
    e = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    assert (e["status"], e["cancel_reason"]) == ("cancelled", "Duplicate visit") and e["cancelled_at"] and e["cancelled_by_name"]
    chart = c.get(f"/patients/{pid}", headers=h["provider"]).json()
    assert [x["status"] for x in chart["encounters"]] == ["cancelled"]
    log = owner_rows(env, "SELECT user_id FROM audit_logs WHERE table_name = 'encounters' AND action = 'UPDATE' AND record_id = %s", eid)
    assert log and log[-1]["user_id"]


def test_todays_list_drops_it(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    day = lambda: {x["encounter_id"] for x in c.get("/encounters", headers=h["provider"]).json()}
    assert eid in day()
    assert cancel(c, h, eid).status_code == 200
    assert eid not in day()


def test_what_it_holds_must_be_seen_first(env, h):
    c = env["client"]
    eid, pid = empty_visit(c, h)
    assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_od": 17}).status_code == 200
    r = cancel(c, h, eid)
    assert r.status_code == 409 and r.json()["detail"]["has"] == ["measurements"] and status(env, eid) == "in-progress"
    # something was added after the physician saw that list: asked again, with the new item
    assert c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": TEXT}).status_code == 200
    rx = {"kind": "contacts", "od": {"sph": -1, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1, "bc": 8.6, "dia": 14.2}}
    assert c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"], json=rx).status_code == 201
    r = cancel(c, h, eid, seen=["measurements"])
    has = r.json()["detail"]["has"]
    assert r.status_code == 409 and has == ["measurements", "a draft note", "a glasses or contact lens prescription"]
    assert cancel(c, h, eid, seen=has).status_code == 200
    e = c.get(f"/encounters/{eid}", headers=h["provider"]).json()      # nothing erased
    assert e["findings"]["iop_od"] == 17 and e["notes"][-1]["transcript"] == TEXT and len(e["prescriptions"]) == 1
    # but its prescription is not offered in the chart as a real one
    assert c.get(f"/patients/{pid}", headers=h["frontdesk"]).json()["prescriptions"] == []


def test_it_is_final(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, tech={"iop_od": 16})
    has = cancel(c, h, eid).json()["detail"]["has"]
    assert cancel(c, h, eid, seen=has).status_code == 200
    P, T = h["provider"], h["technician"]
    rx = {"kind": "contacts", "od": {"sph": -1, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1, "bc": 8.6, "dia": 14.2}}
    tries = [sign(c, h, eid, body), cancel(c, h, eid, seen=has),
             c.post(f"/encounters/{eid}/process", headers=P, json={"transcript": TEXT}),
             c.put(f"/encounters/{eid}/findings", headers=T, json={"iop_os": 12}),
             c.post(f"/encounters/{eid}/intake-done", headers=T),
             c.post(f"/encounters/{eid}/prescriptions", headers=P, json=rx),
             c.post(f"/encounters/{eid}/imaging", headers=T, json={"kind": "oct_macula", "eye": "OD"}),
             c.post(f"/patients/{pid}/imaging", headers=T, json={"kind": "oct_macula", "eye": "OD", "encounter_id": eid}),
             c.post(f"/encounters/{eid}/amend", headers=P, json={"text": "late words"})]
    assert [r.status_code for r in tries] == [409] * len(tries), [r.text for r in tries]
    assert not owner_rows(env, "SELECT 1 FROM billing_claims WHERE encounter_id = %s", eid)
    # and in the database itself, whatever the code does
    cid = owner_rows(env, "SELECT clinic_id FROM encounters WHERE encounter_id = %s", eid)[0]["clinic_id"]
    for q in ("UPDATE encounters SET status = 'queued', cancelled_at = NULL, cancelled_by = NULL, cancel_reason = NULL WHERE encounter_id = %s RETURNING 1",
              "UPDATE encounters SET cancel_reason = 'another' WHERE encounter_id = %s RETURNING 1",
              "UPDATE clinical_findings SET iop_od = 40 WHERE encounter_id = %s RETURNING 1",
              f"INSERT INTO notes (clinic_id, encounter_id, version, kind, content) VALUES ('{cid}', %s, 99, 'ai_draft', '{{}}') RETURNING 1"):
        with pytest.raises(psycopg.errors.CheckViolation, match="cancelled"):
            owner_rows(env, q, eid)


def test_a_signed_visit_cannot_be_cancelled_and_a_reason_is_needed(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    for bad in ("", "  ", "ab", "\u200b\u200b\u200b\u200b", "x" * 301):
        assert cancel(c, h, eid, bad).status_code == 422, repr(bad)
    assert sign(c, h, eid, body).status_code == 200
    assert cancel(c, h, eid, seen=["measurements", "a draft note"]).status_code == 409
    assert status(env, eid) == "signed"
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "UPDATE encounters SET status = 'cancelled', cancelled_at = now(), cancelled_by = provider_id, "
                        "cancel_reason = 'no way' WHERE encounter_id = %s RETURNING 1", eid)


def test_only_the_visits_own_physician(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    for role in ("technician", "frontdesk", "biller", "admin"):
        assert cancel(c, h, eid, role=role).status_code == 403, role
    other = owner_rows(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, "
                            "'other-' || gen_random_uuid(), 'Dr. Other', 'provider', 'x' FROM users "
                            "WHERE email = 'provider@demo.example' RETURNING user_id")[0]["user_id"]
    owner_rows(env, "UPDATE encounters SET provider_id = %s WHERE encounter_id = %s RETURNING 1", other, eid)
    assert cancel(c, h, eid).status_code == 403 and status(env, eid) == "queued"


def test_the_booking_goes_back_to_the_front_desk(env, h):
    c = env["client"]
    provider = owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"],
               json={"first_name": "Wrong", "last_name": "Checkin", "dob": "1960-01-01"}).json()["patient_id"]
    a = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": p, "provider_id": str(provider),
                                                              "starts_at": dt.datetime.now().isoformat()}).json()["appointment_id"]
    first = c.post(f"/appointments/{a}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    assert cancel(c, h, first).json()["appointment_reopened"] is True
    # not lost: a past one is asked about, and the patient can still be checked in when they do arrive
    owner_rows(env, "UPDATE appointments SET starts_at = now() - interval '1 day' WHERE appointment_id = %s RETURNING 1", a)
    assert a in {x["appointment_id"] for x in c.get("/appointments?unresolved=true", headers=h["frontdesk"]).json()}
    r = c.post(f"/appointments/{a}/check-in", headers=h["frontdesk"])
    assert r.status_code == 200 and r.json()["encounter"]["encounter_id"] != first


def test_a_measurement_saved_at_the_same_moment_is_never_cancelled_unseen(env, h):
    """A technician's save holds the visit; the cancellation waits for it, then sees the measurement."""
    c = env["client"]
    eid, _ = empty_visit(c, h)
    got = {}
    with psycopg.connect(env["owner"]) as tech:
        tech.execute("UPDATE encounters SET status = 'in-progress' WHERE encounter_id = %s", (eid,))
        tech.execute("INSERT INTO clinical_findings (encounter_id, clinic_id, iop_od) SELECT encounter_id, clinic_id, 30 "
                     "FROM encounters WHERE encounter_id = %s", (eid,))
        t = threading.Thread(target=lambda: got.update(r=cancel(c, h, eid)))
        t.start(); t.join(1)
        assert t.is_alive()                                  # waiting for the save
    t.join(10)
    assert got["r"].status_code == 409 and got["r"].json()["detail"]["has"] == ["measurements"]


def test_a_prescription_racing_the_cancellation_is_refused(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    got = {}
    rx = {"kind": "contacts", "od": {"sph": -1, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1, "bc": 8.6, "dia": 14.2}}
    with psycopg.connect(env["owner"]) as doc:
        doc.execute("UPDATE encounters SET status = 'cancelled', cancelled_at = now(), cancelled_by = provider_id, "
                    "cancel_reason = 'Duplicate' WHERE encounter_id = %s", (eid,))
        t = threading.Thread(target=lambda: got.update(r=c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"], json=rx)))
        t.start(); t.join(1)
        assert t.is_alive()
    t.join(10)
    assert got["r"].status_code == 409 and "cancelled" in got["r"].text
    assert not owner_rows(env, "SELECT 1 FROM prescriptions WHERE encounter_id = %s", eid)


def test_images_stay_with_the_patient(env, h, tmp_path):
    """A duplicate visit's photo is the patient's: it is filed without a visit and can still be read, added to or removed."""
    c = env["client"]
    storage.use(storage.LocalStorage(tmp_path))
    try:
        eid, pid = empty_visit(c, h)
        order = lambda: c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "fundus_photo", "eye": "OD"}).json()["study_id"]
        photo = lambda sid, data=PNG: c.post(f"/imaging/{sid}/instances?eye=OD", headers={**h["technician"], "Content-Type": "image/png"}, content=data)
        taken, never = order(), order()
        img = photo(taken)
        assert img.status_code == 201, img.text
        with pytest.raises(psycopg.errors.CheckViolation):           # on an open visit a study stays where it is
            owner_rows(env, "UPDATE imaging_studies SET encounter_id = NULL WHERE study_id = %s RETURNING 1", taken)
        has = cancel(c, h, eid).json()["detail"]["has"]
        assert has == ["an imaging order", "images"]
        assert cancel(c, h, eid, seen=has).status_code == 200
        got = {s["study_id"]: s for s in c.get(f"/patients/{pid}/imaging", headers=h["provider"]).json()["studies"]}
        assert got[taken]["encounter_id"] is None and got[taken]["provenance"]["cancelled_visit"] == eid
        assert got[never]["encounter_id"] == eid and photo(never).status_code == 409     # an order nobody carried out ends
        assert c.put(f"/imaging/{taken}", headers=h["provider"], json={"interpretation": "clear media", "image_revision": got[taken]["image_revision"]}).status_code == 200
        assert photo(taken, png(9)).status_code == 201
        iid = img.json()["instances"][0]["instance_id"]
        assert c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "wrong patient"}).status_code == 200
    finally:
        storage.use(None)


def test_a_recording_is_stopped_first_and_its_transcript_is_erased(env, h, monkeypatch):
    from tests.test_ambient_ehr import KEY, act, session, start
    monkeypatch.setenv("AMBIENT_ENABLED", "1"); monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    c = env["client"]
    eid, sid = session(c, h, stop=False)
    r = cancel(c, h, eid)
    assert r.status_code == 409 and "being recorded" in r.text
    assert act(c, h["provider"], sid, "stop").status_code == 200
    assert cancel(c, h, eid).json()["detail"]["has"] == ["a recorded conversation"]
    assert cancel(c, h, eid, seen=["a recorded conversation"]).status_code == 200
    row = owner_rows(env, "SELECT state, snapshot, end_reason FROM ambient_sessions WHERE session_id = %s", sid)[0]
    assert (row["state"], row["snapshot"], row["end_reason"]) == ("closed", None, "cancelled")
    assert start(c, h["provider"], eid).status_code == 409


@pytest.mark.parametrize("before", ["withdraw-consent", "discard", "expired", None])
def test_consent_withdrawn_after_the_cancellation_erases_the_draft(env, h, monkeypatch, before):
    from tests.test_ambient_ehr import KEY, act, finalize, session
    monkeypatch.setenv("AMBIENT_ENABLED", "1"); monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    c = env["client"]
    eid, sid = session(c, h)
    assert finalize(c, h["provider"], sid).status_code == 201
    if before == "expired":                              # the worker's nightly purge closed it
        with psycopg.connect(env["owner"]) as o:
            o.execute("ALTER TABLE ambient_sessions DISABLE TRIGGER ambient_session_rules")
            o.execute("UPDATE ambient_sessions SET created_at = created_at - interval '13 hours', expires_at = created_at - interval '1 hour' "
                      "WHERE session_id = %s", (sid,))
            o.execute("ALTER TABLE ambient_sessions ENABLE TRIGGER ambient_session_rules")
        assert owner_rows(env, "SELECT ambient_purge() AS n")[0]["n"] >= 1
    elif before:
        assert act(c, h["provider"], sid, before).status_code == 200
    note = lambda: owner_rows(env, "SELECT transcript, content FROM notes WHERE encounter_id = %s", eid)[0]
    assert bool(note()["transcript"]) is (before in (None, "expired"))
    assert cancel(c, h, eid, seen=cancel(c, h, eid).json()["detail"]["has"]).status_code == 200
    r = act(c, h["provider"], sid, "withdraw-consent")
    assert r.status_code == 200, r.text
    assert note()["transcript"] == "" and note()["content"]["redacted"] is True


def test_an_upload_and_a_cancellation_never_deadlock(env, h, tmp_path):
    """The upload holds the visit before the study, so a cancellation arriving in the middle waits and then sees the image."""
    from tests.test_imaging import dcm
    c = env["client"]
    storage.use(storage.LocalStorage(tmp_path))
    go, inside, key_for = threading.Event(), threading.Event(), storage.key_for
    try:
        eid, pid = empty_visit(c, h, "Deadlock")
        sid = c.post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "fundus_photo", "eye": "OD"}).json()["study_id"]
        assert c.post(f"/imaging/{sid}/instances?eye=OD", headers={**h["technician"], "Content-Type": "image/png"}, content=PNG).status_code == 201
        got, file = {}, dcm(name="Deadlock^Opened", dob="19600101")
        def slow(*a):                                    # after the study row was updated, before the image row is inserted
            inside.set(); go.wait(5); return key_for(*a)
        storage.key_for = slow
        up = threading.Thread(target=lambda: got.update(up=c.post(f"/imaging/{sid}/instances", headers={**h["technician"], "Content-Type": "application/dicom"}, content=file)))
        up.start(); assert inside.wait(5)
        no = threading.Thread(target=lambda: got.update(no=cancel(c, h, eid, seen=["an imaging order", "images"])))
        no.start(); no.join(1); assert no.is_alive()
        go.set(); up.join(10); no.join(10)
        assert (got["up"].status_code, got["no"].status_code) == (201, 200), (got["up"].text, got["no"].text)
    finally:
        storage.key_for = key_for; storage.use(None)
