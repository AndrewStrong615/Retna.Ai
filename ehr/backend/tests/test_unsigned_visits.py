"""A visit left unsigned overnight stays on its physician's worklist until it is signed (GET /encounters/unsigned)."""
import datetime as dt

import pytest

from tests.test_integrity import TEXT, h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401


def backdate(env, eid, days):
    return owner_rows(env, "UPDATE encounters SET date_of_service = current_date - %s WHERE encounter_id = %s "
                           "RETURNING date_of_service", days, eid)[0]["date_of_service"]


def unsigned(c, h):
    r = c.get("/encounters/unsigned", headers=h["provider"])
    assert r.status_code == 200, r.text
    return {e["encounter_id"]: e for e in r.json()}


def test_a_visit_left_open_overnight_stays_listed_until_signed(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    assert eid not in unsigned(c, h)                       # today's visit is on today's list only
    dos = backdate(env, eid, 2)
    assert eid not in {e["encounter_id"] for e in c.get("/encounters", headers=h["provider"]).json()}   # the gap
    row = unsigned(c, h)[eid]
    assert row["patient_id"] == pid and row["note_started"] is True and row["last_name"]
    # the names shown are in the audit trail, like every other list
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'encounters' AND action = 'READ' AND record_id = %s", eid)
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    assert eid not in unsigned(c, h)
    # "return 1 year" counts from the visit, not from the late signature
    assert r.json()["recall_due"] == str(dos + dt.timedelta(days=365))


def test_a_walk_in_without_a_note_is_listed_oldest_first(env, h):
    c = env["client"]
    made = []
    for days in (3, 9):
        p = c.post("/patients?confirm_new=true", headers=h["frontdesk"],
                   json={"first_name": "Walk", "last_name": f"In{days}", "dob": "1960-01-01"}).json()
        made.append(c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"])
        backdate(env, made[-1], days)
    got = unsigned(c, h)
    assert [e for e in got if e in made] == made[::-1] and not any(got[e]["note_started"] for e in made)


def test_only_the_physicians_own_visits(env, h):
    c = env["client"]
    eid, *_ = new_visit(c, h)
    backdate(env, eid, 1)
    other = owner_rows(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, "
                            "'other-' || gen_random_uuid(), 'Dr. Other', 'provider', 'x' FROM users "
                            "WHERE email = 'provider@demo.example' RETURNING user_id")[0]["user_id"]
    owner_rows(env, "UPDATE encounters SET provider_id = %s WHERE encounter_id = %s RETURNING 1", other, eid)
    assert eid not in unsigned(c, h)
    for role in ("technician", "frontdesk", "biller", "admin"):
        assert c.get("/encounters/unsigned", headers=h[role]).status_code == 403, role


def test_left_without_being_seen_is_hidden_only_while_there_is_no_note(env, h):
    c = env["client"]
    provider = owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"],
               json={"first_name": "Left", "last_name": "Early", "dob": "1960-01-01"}).json()
    a = c.post("/appointments", headers=h["frontdesk"], json={
        "patient_id": p["patient_id"], "provider_id": str(provider), "starts_at": dt.datetime.now().isoformat()}).json()
    path = f"/appointments/{a['appointment_id']}"
    assert c.post(path + "/check-in", headers=h["frontdesk"]).status_code == 200
    assert c.post(path + "/status", headers=h["frontdesk"], json={"status": "left"}).status_code == 200
    eid = str(owner_rows(env, "SELECT encounter_id FROM appointments WHERE appointment_id = %s", a["appointment_id"])[0]["encounter_id"])
    today = lambda: [e["encounter_id"] for e in c.get("/encounters", headers=h["technician"]).json()]
    assert eid not in today()                                                    # nobody waits for them any more
    backdate(env, eid, 1)
    assert eid not in unsigned(c, h)
    assert c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": TEXT}).status_code == 200   # came back
    assert eid in unsigned(c, h)


def test_left_by_mistake_or_already_measured(env, h):
    """The wrong row was clicked, or the patient left after the technician had measured: neither may drop off every list."""
    c = env["client"]
    provider = owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Still", "last_name": "Here", "dob": "1960-01-01"}).json()
    a = c.post("/appointments", headers=h["frontdesk"], json={
        "patient_id": p["patient_id"], "provider_id": str(provider), "starts_at": dt.datetime.now(dt.timezone.utc).isoformat()}).json()
    path = f"/appointments/{a['appointment_id']}"
    eid = c.post(path + "/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    say = lambda s: c.post(path + "/status", headers=h["frontdesk"], json={"status": s}).status_code
    listed = lambda: [e["left_unseen"] for e in c.get("/encounters", headers=h["provider"]).json() if e["encounter_id"] == eid]
    due = lambda: [r["patient_id"] for r in c.get("/recalls", headers=h["frontdesk"]).json()].count(p["patient_id"])
    assert say("checked-in") == 409                                              # has not left
    assert say("left") == 200 and listed() == [] and due() == 1
    assert say("checked-in") == 200 and listed() == [False] and due() == 0       # still here
    c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_od": 48})
    assert say("left") == 200 and listed() == [True] and due() == 1              # a pressure of 48: the doctor has to see it
    backdate(env, eid, 1)
    assert eid in unsigned(c, h)


@pytest.mark.parametrize("change", ["disabled_at = now()", "role = 'admin'"])
def test_a_visit_of_a_physician_who_left_reaches_the_others(env, h, change):
    c = env["client"]
    eid, *_ , body = new_visit(c, h)
    backdate(env, eid, 1)
    gone = owner_rows(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, 'gone-' || gen_random_uuid(), "
                           "'Dr. Gone', 'provider', 'x' FROM users WHERE email = 'provider@demo.example' RETURNING user_id")[0]["user_id"]
    owner_rows(env, "UPDATE encounters SET provider_id = %s WHERE encounter_id = %s RETURNING 1", gone, eid)
    cancel = lambda seen=(): c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "Dr. Gone left; seen again today", "seen": list(seen)})
    assert eid not in unsigned(c, h) and cancel().status_code == 403      # they can still sign: nobody else's business
    owner_rows(env, f"UPDATE users SET {change} WHERE user_id = %s RETURNING 1", gone)
    assert unsigned(c, h)[eid]["physician_gone"] == "Dr. Gone"
    assert sign(c, h, eid, body).status_code == 403                       # never signed in their place
    r = cancel()
    assert r.status_code == 409 and r.json()["detail"]["code"] == "has_content"
    assert cancel(r.json()["detail"]["has"]).status_code == 200 and eid not in unsigned(c, h)


def test_my_own_visit_has_no_such_mark(env, h):
    c = env["client"]
    eid, *_ = new_visit(c, h)
    backdate(env, eid, 1)
    assert unsigned(c, h)[eid]["physician_gone"] is None


def test_the_technician_writes_the_reason(env, h):
    """A walk-in has no reason until someone asks; the physician used to open it as "no reason given"."""
    c = env["client"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Walk", "last_name": "Reason", "dob": "1960-01-01"}).json()
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    put = lambda who="technician", **b: c.put(f"/encounters/{eid}/findings", headers=h[who], json=b)
    seen = lambda: c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    assert put(chief_complaint="  Flashes OS ").status_code == 200
    assert seen()["chief_complaint"] == "Flashes OS" and not seen()["findings"]                        # nothing measured by that
    r = put(chief_complaint="Floaters", iop_od=15)
    assert r.status_code == 409 and r.json()["detail"]["conflicts"]["chief_complaint"]["on_file"] == "Flashes OS" and not seen()["findings"]
    assert put(chief_complaint="Floaters", iop_od=15, replaces={"chief_complaint": "Flashes OS"}).status_code == 200
    assert seen()["chief_complaint"] == "Floaters" and seen()["findings"]["iop_od"] == 15
    assert put(chief_complaint=" ").status_code == 422 and put(chief_complaint="x" * 1001).status_code == 422
    assert put("frontdesk", chief_complaint="x").status_code == 403
    assert put(dilation_time="2026-12-22T15:07:22.123Z").status_code == 200
    assert put(dilation_time="2026-12-22T09:07:22.123-06:00").status_code == 200                       # the same moment is no conflict
    assert put(dilation_time="2026-12-22T09:08:22.123-06:00").status_code == 409


def test_check_in_does_not_show_the_desk_the_clinical_reason(env, h):
    c = env["client"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Desk", "last_name": "Reason", "dob": "1960-01-01"}).json()
    e = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"], "chief_complaint": "told to the doctor"}).json()
    a = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": p["patient_id"], "provider_id": e["provider_id"], "reason": " follow-up ",
                                                              "starts_at": dt.datetime.now(dt.timezone.utc).isoformat()}).json()
    r = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()
    assert r["joined"] and "told to the doctor" not in str(r)
