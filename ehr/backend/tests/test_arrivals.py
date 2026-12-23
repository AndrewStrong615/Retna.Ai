"""One arrival, one visit: booking, moving and checking in never leave a second appointment or chart behind."""
import datetime as dt
import re
import uuid

import psycopg
import pytest

from tests.test_phase1 import ADMIN, env, login  # noqa: F401  (env: a fresh database for this module)

pytestmark = pytest.mark.skipif(not ADMIN, reason="set EHR_TEST_ADMIN_URL")
NOON = dt.datetime.now(dt.timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)   # the demo clinic is on UTC


@pytest.fixture()
def h(env):
    return {r: login(env["client"], f"{r}@demo.example") for r in ("provider", "technician", "frontdesk")}


@pytest.fixture()
def pid(env, h):
    return env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={
        "first_name": "Ari", "last_name": "Val" + uuid.uuid4().hex[:6], "dob": "1950-01-01"}).json()["patient_id"]


def book(c, h, pid, days=0, reason="AMD follow-up", ok=201, **q):
    r = c.post("/appointments", headers=h["frontdesk"], params=q, json={"patient_id": pid, "reason": reason,
        "provider_id": c.get("/providers", headers=h["frontdesk"]).json()[0]["user_id"], "starts_at": (NOON + dt.timedelta(days=days)).isoformat()})
    assert r.status_code == ok, r.text
    return r.json()


def today(c, h, pid):
    return [e for e in c.get("/encounters", headers=h["provider"]).json() if e["patient_id"] == pid]


def test_check_in_joins_the_visit_the_doctor_already_opened(env, h, pid):
    c, a = env["client"], None
    a = book(c, h, pid)
    e = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()
    c.put(f"/encounters/{e['encounter_id']}/findings", headers=h["technician"], json={"iop_od": 17})
    r = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()
    assert r["joined"] and r["encounter"]["encounter_id"] == e["encounter_id"] and r["eligibility"]
    [v] = today(c, h, pid)
    assert v["chief_complaint"] == "AMD follow-up"
    # a visit that already belongs to an arrival is never taken by a second appointment
    b = book(c, h, pid, confirm_second=True)
    r = c.post(f"/appointments/{b['appointment_id']}/check-in", headers=h["frontdesk"]).json()
    assert not r["joined"] and len(today(c, h, pid)) == 2


def follow_up(c, h, pid):
    """A recall of the patient, and today's appointment booked from it."""
    a = book(c, h, pid)
    c.post(f"/appointments/{a['appointment_id']}/status", headers=h["frontdesk"], json={"status": "cancelled"})
    [r] = [r for r in c.get("/recalls", headers=h["frontdesk"]).json() if r["patient_id"] == pid]
    return r["recall_id"], c.post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": NOON.isoformat()}).json()


@pytest.mark.parametrize("ticked", [True, False])
def test_check_in_after_the_doctor_has_signed(env, h, pid, ticked):
    c = env["client"]
    rid, a = follow_up(c, h, pid)
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    [r] = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["recalls"]
    assert r["booked_for_this_visit"]              # so the visit screen ticks it although nobody has checked in yet
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"],
               json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: observe."}).json()
    body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    s = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "fulfilled_recalls": [rid] * ticked})
    assert s.status_code == 200, s.text
    url = f"/appointments/{a['appointment_id']}/check-in"
    assert c.post(url, headers=h["frontdesk"]).json()["detail"]["seen_by"] and len(today(c, h, pid)) == 1    # asks which it was
    r = c.post(url + "?seen=true", headers=h["frontdesk"]).json()
    assert r["joined"] and r["encounter"]["encounter_id"] == eid and len(today(c, h, pid)) == 1
    [r] = [r for st in ("due", "scheduled", "done") for r in c.get(f"/recalls?status={st}", headers=h["frontdesk"]).json() if r["recall_id"] == rid]
    assert r["status"] == ("done" if ticked else "due")
    b = book(c, h, pid, confirm_second=True)       # booked after that visit: a new arrival
    assert not c.post(f"/appointments/{b['appointment_id']}/check-in", headers=h["frontdesk"]).json()["joined"]


def test_two_bookings_today_are_kept_apart(env, h, pid):
    c = env["client"]
    rid, a = follow_up(c, h, pid)
    b = book(c, h, pid, reason="injection", confirm_second=True)
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    booked = lambda: [r["booked_for_this_visit"] for r in c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["recalls"]]
    assert booked() == [False]                     # which of the two this visit is, nobody has said yet
    assert c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()["joined"] and booked() == [True]
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"],
               json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: observe."}).json()
    body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body).status_code == 200
    assert not c.post(f"/appointments/{b['appointment_id']}/check-in", headers=h["frontdesk"]).json()["joined"]


def test_a_doctor_who_left_gets_no_visit(env, h, pid):
    c = env["client"]
    with psycopg.connect(re.sub(r"/[^/]*$", "/ehr_test", ADMIN), autocommit=True) as owner:
        gone = owner.execute("INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, %s, 'Dr. Gone', role, "
                             "password_hash FROM users WHERE email = 'provider@demo.example' RETURNING user_id", (uuid.uuid4().hex + "@x.example",)).fetchone()[0]
        a = book(c, h, pid)
        assert c.post(f"/appointments/{a['appointment_id']}/move", headers=h["frontdesk"],
                      json={"starts_at": a["starts_at"], "provider_id": str(gone)}).status_code == 200
        owner.execute("UPDATE users SET disabled_at = now() WHERE user_id = %s", (gone,))      # the account is closed after the booking
    r = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"])
    assert r.status_code == 409 and r.json()["detail"]["doctor_left"] and today(c, h, pid) == []


def test_a_late_yes_opens_no_visit(env, h, pid):
    c, a = env["client"], book(env["client"], h, pid)       # the visit it was asked about has gone to another booking
    assert c.post(f"/appointments/{a['appointment_id']}/check-in?seen=true", headers=h["frontdesk"]).status_code == 409
    assert today(c, h, pid) == []


def test_seen_this_morning_and_here_again(env, h, pid):
    c, b = env["client"], book(env["client"], h, pid, reason="injection")
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"],
               json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: observe."}).json()
    body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body).status_code == 200
    r = c.post(f"/appointments/{b['appointment_id']}/check-in?seen=false", headers=h["frontdesk"]).json()
    assert not r["joined"] and r["encounter"]["status"] == "queued" and len(today(c, h, pid)) == 2


def test_check_in_does_not_join_a_cancelled_or_older_visit(env, h, pid):
    c, a = env["client"], book(env["client"], h, pid)
    e = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    assert c.post(f"/encounters/{e}/cancel", headers=h["provider"], json={"reason": "opened by mistake"}).status_code == 200
    c.post("/encounters", headers=h["provider"], json={"patient_id": pid, "date_of_service": str((NOON - dt.timedelta(days=1)).date())})
    assert not c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()["joined"]


def test_a_second_booking_on_one_day_asks(env, h, pid):
    c, a = env["client"], book(env["client"], h, pid, 3)
    d = book(c, h, pid, 3, ok=409)["detail"]
    assert [x["appointment_id"] for x in d["already_booked"]] == [a["appointment_id"]] and d["already_booked"][0]["provider"]
    book(c, h, pid, 4)                             # another day is no question
    book(c, h, pid, 3, confirm_second=True)        # and the front desk decides


def test_moving_keeps_the_reason_and_the_follow_up(env, h, pid):
    c, a = env["client"], book(env["client"], h, pid, 2)
    url = f"/appointments/{a['appointment_id']}"
    due = lambda: [r for r in c.get("/recalls", headers=h["frontdesk"]).json() if r["patient_id"] == pid]
    move = lambda url, days: c.post(url + "/move", headers=h["frontdesk"], json={"starts_at": (NOON + dt.timedelta(days=days)).isoformat()})
    m = move(url, 9).json()
    assert (m["reason"], m["provider_id"], m["status"], due()) == ("AMD follow-up", a["provider_id"], "scheduled", [])
    assert dt.datetime.fromisoformat(m["starts_at"]) == NOON + dt.timedelta(days=9)
    assert move(url, -1).status_code == 422
    # booked from a follow-up: still that follow-up's appointment
    c.post(url + "/status", headers=h["frontdesk"], json={"status": "cancelled"})
    assert move(url, 5).status_code == 409         # cancelled is over
    [r] = due()
    b = c.post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": (NOON + dt.timedelta(days=4)).isoformat()}).json()
    assert move(f"/appointments/{b['appointment_id']}", 0).json()["recall_id"] == r["recall_id"] and due() == []
    # a missed day is never moved away: it has to be answered first
    old = book(c, h, pid, -3)
    assert move(f"/appointments/{old['appointment_id']}", 3).status_code == 409


def test_language_and_interpreter_reach_everyone_who_meets_the_patient(env, h):
    c = env["client"]
    reg = lambda **b: c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Luz", "last_name": "Idioma", "dob": "1960-01-01", **b})
    assert reg().json()["needs_interpreter"] is None                                   # not asked is not "no"
    assert reg(language="  ").status_code == 422 and reg(language="x" * 61).status_code == 422
    p = reg(language=" Spanish ", needs_interpreter=True).json()
    has = lambda row: (row["language"], row["needs_interpreter"]) == ("Spanish", True)
    assert has(p)
    mine = lambda rows: next(r for r in rows if r["patient_id"] == p["patient_id"])
    a = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": p["patient_id"], "provider_id": c.get("/providers", headers=h["frontdesk"]).json()[0]["user_id"],
                                                              "starts_at": dt.datetime.now(dt.timezone.utc).isoformat()}).json()
    assert has(mine(c.get("/appointments", headers=h["frontdesk"]).json()))
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    assert has(mine(c.get("/encounters", headers=h["technician"]).json())) and has(c.get(f"/encounters/{eid}", headers=h["provider"]).json())
    c.post(f"/appointments/{a['appointment_id']}/status", headers=h["frontdesk"], json={"status": "left"})
    assert has(mine(c.get("/recalls", headers=h["frontdesk"]).json()))                 # whoever phones them knows first
    assert c.patch(f"/patients/{p['patient_id']}", headers=h["technician"], json={"needs_interpreter": False}).json()["language"] == "Spanish"
    dup = c.post("/patients", headers=h["frontdesk"], json={"first_name": "Luz", "last_name": "Idioma", "dob": "1960-01-01"}).json()["detail"]["possible_duplicates"]
    assert "Spanish" in [d["language"] for d in dup]
    gone = c.patch(f"/patients/{p['patient_id']}", headers=h["technician"], json={"language": None, "needs_interpreter": None}).json()
    assert gone["language"] is None and gone["needs_interpreter"] is None              # back to "not asked"
