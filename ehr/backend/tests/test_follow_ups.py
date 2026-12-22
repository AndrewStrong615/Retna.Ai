"""Follow-ups after signing cannot get lost (migration 018): a signed plan is traced through completion, a missed and a
cancelled appointment, a visit that did not complete it, a forgotten appointment and a closed follow-up. At every step it
is on the front desk's list (GET /recalls), booked, completed by a visit, or closed with a reason."""
import datetime as dt
import pathlib
import shutil
import tempfile
import threading

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main, migrate, seed
from tests.test_integrity import h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_migrations import fresh_db, privileges, schema
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

SOON = lambda days=7: (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).isoformat()


def desk_list(env, h, pid):
    return [r for r in env["client"].get("/recalls", headers=h["frontdesk"]).json() if r["patient_id"] == pid]


def signed_plan(env, h):
    """A visit signed with 'return 1 year' -> (patient, visit, its follow-up)."""
    eid, pid, _, body = new_visit(env["client"], h)
    assert sign(env["client"], h, eid, body).status_code == 200
    [r] = desk_list(env, h, pid)
    return pid, eid, r


def test_back_tomorrow_and_in_4_weeks_are_two_dated_follow_ups(env, h):
    """'Return tomorrow' has no number: it was a dateless 'No return interval' task, or was dropped beside the later visit."""
    c = env["client"]
    for plan, days in (("return tomorrow for pressure check", [1]), ("return tomorrow for pressure check, then return 4 weeks", [1, 28]),
                       ("return in 1 week for a pressure check, then in 6 months for a dilated exam", [7, 180])):
        eid, pid, _, body = new_visit(c, h, f"Lens OS 2+ NS. Assessment: cataract OS. Plan: {plan}.")
        r = sign(c, h, eid, body)
        assert r.status_code == 200, r.text
        want = [str(dt.date.today() + dt.timedelta(days=n)) for n in days]
        assert [x["due_on"] for x in desk_list(env, h, pid)] == want and r.json()["recall_due"] == want[0]
        assert not [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["patient_id"] == pid]


def test_next_month_counts_only_when_no_number_is_named(env, h):
    c = env["client"]
    for follow_up, plan, days in (("See you next month", "Continue drops.", 30),
                                  ("Recheck refraction next year", "Return in 3 months. Recheck refraction next year.", 90)):
        eid, pid, _, body = new_visit(c, h)
        body["follow_up"], body["findings"]["plan_text"] = follow_up, plan
        r = sign(c, h, eid, body)
        assert r.status_code == 200, r.text
        assert [x["due_on"] for x in desk_list(env, h, pid)] == [str(dt.date.today() + dt.timedelta(days=days))]


def book(env, h, rid, **body):
    r = env["client"].post(f"/recalls/{rid}/schedule", headers=h["frontdesk"], json=body or {"starts_at": SOON()})
    assert r.status_code == 201, r.text
    return r.json()


def status(env, h, appt, s):
    r = env["client"].post(f"/appointments/{appt['appointment_id']}/status", headers=h["frontdesk"], json={"status": s})
    assert r.status_code == 200, r.text
    return r.json()


def test_one_work_item_with_what_the_desk_needs(env, h):
    pid, eid, r = signed_plan(env, h)
    assert r["encounter_id"] == eid and r["status"] == "due" and "phone" in r and r["last_status"] is None
    # the follow-up is listed once: no second "Book follow-up" task that could be ticked off without booking
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND kind = 'follow-up'", pid)


@pytest.mark.parametrize("how", ["no-show", "cancelled"])
def test_missed_or_cancelled_booking_returns_to_the_list(env, h, how):
    pid, _, r = signed_plan(env, h)
    appt = book(env, h, r["recall_id"])
    assert desk_list(env, h, pid) == []
    status(env, h, appt, how)
    [back] = desk_list(env, h, pid)
    assert back["recall_id"] == r["recall_id"] and back["due_on"] == r["due_on"] and back["last_status"] == how
    book(env, h, r["recall_id"])                                                    # and can be booked again
    assert desk_list(env, h, pid) == []


def test_rebooking_keeps_the_doctor(env, h):
    """Without a named provider the follow-up goes to the doctor who signed the plan, not the first one by name."""
    pid, _, r = signed_plan(env, h)
    owner_rows(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, "
                    "gen_random_uuid() || '@demo.example', 'Aaa First By Name', 'provider', 'x' FROM patients "
                    "WHERE patient_id = %s RETURNING user_id", pid)
    appt = book(env, h, r["recall_id"])
    assert appt["provider_id"] == r["provider_id"]
    status(env, h, appt, "cancelled")
    # once that doctor has left the clinic, they are neither suggested nor bookable
    owner_rows(env, "UPDATE users SET disabled_at = now() WHERE user_id = %s RETURNING 1 AS x", r["provider_id"])
    try:
        assert desk_list(env, h, pid)[0]["provider_id"] is None
        url = f"/recalls/{r['recall_id']}/schedule"
        gone = env["client"].post(url, headers=h["frontdesk"], json={"starts_at": SOON(), "provider_id": r["provider_id"]})
        assert gone.status_code == 422 and len(desk_list(env, h, pid)) == 1
        assert book(env, h, r["recall_id"])["provider_id"] != r["provider_id"]
        # nor can a visit be opened under someone who can no longer sign it
        assert env["client"].post("/encounters", headers=h["technician"], json={
            "patient_id": pid, "provider_id": r["provider_id"]}).status_code == 422
    finally:
        owner_rows(env, "UPDATE users SET disabled_at = NULL WHERE user_id = %s RETURNING 1 AS x", r["provider_id"])
        env["client"].__dict__.pop("_ehr_tokens", None)
        h["provider"] = login(env["client"], "provider@demo.example", fresh=True)


def test_visit_that_left_the_follow_up_open_returns_it(env, h):
    c = env["client"]
    pid, _, r = signed_plan(env, h)
    appt = book(env, h, r["recall_id"])
    eid = c.post(f"/appointments/{appt['appointment_id']}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert desk_list(env, h, pid) == []                                             # booked and being seen
    assert sign(c, h, eid, body).status_code == 200                                 # the physician did not tick it
    rows = {x["recall_id"]: x for x in desk_list(env, h, pid)}
    assert rows[r["recall_id"]]["last_status"] == "checked-in" and len(rows) == 2   # plus the new visit's own


@pytest.mark.parametrize("how", ["no-show", "cancelled"])
def test_appointment_booked_without_a_follow_up_gets_one_when_missed(env, h, how):
    c = env["client"]
    _, pid, _, _ = new_visit(c, h)
    prov = c.get("/providers", headers=h["frontdesk"]).json()[0]["user_id"]
    appt = c.post("/appointments", headers=h["frontdesk"], json={
        "patient_id": pid, "provider_id": prov, "starts_at": SOON(1), "reason": "flashes OD"}).json()
    a = status(env, h, appt, how)
    [r] = desk_list(env, h, pid)
    assert (r["recall_id"], r["reason"], r["last_status"], r["provider_id"]) == (a["recall_id"], "flashes OD", how, prov)
    again = c.post(f"/appointments/{appt['appointment_id']}/status", headers=h["frontdesk"], json={"status": how})
    assert again.status_code == 409 and len(desk_list(env, h, pid)) == 1            # a double click adds nothing


def test_forgotten_appointments_are_listed_until_someone_says_what_happened(env, h):
    c = env["client"]
    pid, _, r = signed_plan(env, h)
    appt = book(env, h, r["recall_id"], starts_at=SOON(-2))
    today = book(env, h, signed_plan(env, h)[2]["recall_id"], starts_at=(
        dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)).isoformat())
    past = [a["appointment_id"] for a in c.get("/appointments?unresolved=true", headers=h["frontdesk"]).json()]
    assert appt["appointment_id"] in past and today["appointment_id"] not in past
    status(env, h, appt, "no-show")
    assert appt["appointment_id"] not in [a["appointment_id"] for a in
                                          c.get("/appointments?unresolved=true", headers=h["frontdesk"]).json()]
    assert len(desk_list(env, h, pid)) == 1


def check_in(env, h, appt):
    r = env["client"].post(f"/appointments/{appt['appointment_id']}/check-in", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()["encounter"]["encounter_id"]


def unresolved(env, h, appt):
    rows = env["client"].get("/appointments?unresolved=true", headers=h["frontdesk"]).json()
    return next((a for a in rows if a["appointment_id"] == appt["appointment_id"]), None)


def test_checked_in_but_never_signed_is_asked_about(env, h):
    """The patient left before the doctor came, or the note was never finished: a week later it is still on a list."""
    c = env["client"]
    age = lambda a: owner_rows(env, "UPDATE appointments SET starts_at = starts_at - interval '14 days' "
                                    "WHERE appointment_id = %s RETURNING 1 AS x", a["appointment_id"])
    pid, _, r = signed_plan(env, h)
    appt = book(env, h, r["recall_id"])
    url = f"/appointments/{appt['appointment_id']}/status"
    assert c.post(url, headers=h["frontdesk"], json={"status": "left"}).status_code == 409      # not checked in
    check_in(env, h, appt)
    assert unresolved(env, h, appt) is None
    age(appt)
    assert unresolved(env, h, appt)["note_started"] is False
    status(env, h, appt, "left")
    assert unresolved(env, h, appt) is None
    assert [(x["recall_id"], x["last_status"]) for x in desk_list(env, h, pid)] == [(r["recall_id"], "left")]
    # with a note started, only the doctor can end it; it stays listed until signed
    appt = book(env, h, r["recall_id"])
    eid = check_in(env, h, appt)
    age(appt)
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    assert unresolved(env, h, appt)["note_started"] is True
    assert c.post(f"/appointments/{appt['appointment_id']}/status", headers=h["frontdesk"],
                  json={"status": "left"}).status_code == 409
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert sign(c, h, eid, {**body, "fulfilled_recalls": [r["recall_id"]]}).status_code == 200
    assert unresolved(env, h, appt) is None


def test_a_physician_hears_when_nobody_books_the_return_visit(env, h):
    """GET /tasks/overlooked: an ordered return visit past its day with no appointment, whatever became of the earlier one."""
    c = env["client"]
    seen = lambda pid: [t for t in c.get("/tasks/overlooked", headers=h["provider"]).json() if t["patient_id"] == pid]
    def move(r, ago, days):   # the visit was `ago` days ago and the return was wanted `days` after it
        with psycopg.connect(env["owner"]) as o:
            o.execute("SET session_replication_role = replica")   # a signed visit cannot be changed otherwise
            o.execute("UPDATE encounters SET date_of_service = current_date - %s WHERE encounter_id = %s", (ago, r["encounter_id"]))
            o.execute("UPDATE recalls SET due_on = current_date - %s + %s WHERE recall_id = %s", (ago, days, r["recall_id"]))

    pid, _, r = signed_plan(env, h)
    for days, grace in ((1, 0), (7, 1), (28, 7), (90, 22), (365, 30)):
        move(r, days + grace, days)
        assert seen(pid) == [], days
        move(r, days + grace + 1, days)
        [t] = seen(pid)
        assert (t["kind"], t["recall_id"], t["urgent"]) == ("recall", r["recall_id"], days <= 3) and t["title"].startswith("Return visit not booked: ")
    # booked: off the list, also on the day itself; back on it when that day passed and nobody said what happened, or when it was missed
    appt = book(env, h, r["recall_id"], starts_at=dt.datetime.now(dt.timezone.utc).isoformat())
    assert seen(pid) == []
    owner_rows(env, "UPDATE appointments SET starts_at = starts_at - interval '1 day' WHERE appointment_id = %s RETURNING 1 AS x", appt["appointment_id"])
    assert len(seen(pid)) == 1
    status(env, h, appt, "no-show")
    assert len(seen(pid)) == 1
    # a visit that did not complete it: hidden while the patient is being seen, back once that visit is signed without it
    eid = check_in(env, h, book(env, h, r["recall_id"]))
    assert seen(pid) == []
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    assert sign(c, h, eid, {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}).status_code == 200
    assert [t["recall_id"] for t in seen(pid)] == [r["recall_id"]]
    # booked again after that visit: the old, signed visit must not hide a day that passed in silence
    appt = book(env, h, r["recall_id"])
    assert seen(pid) == []
    owner_rows(env, "UPDATE appointments SET starts_at = now() - interval '2 days' WHERE appointment_id = %s RETURNING 1 AS x", appt["appointment_id"])
    assert "has an appointment" not in seen(pid)[0]["detail"]
    status(env, h, appt, "no-show")
    # an appointment for something else does not hide it, but its date is shown
    other = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": pid, "provider_id": r["provider_id"], "starts_at": SOON(5), "reason": "glasses"})
    assert other.status_code == 201 and "has an appointment on " in seen(pid)[0]["detail"]
    assert c.post(f"/recalls/{r['recall_id']}/close", headers=h["frontdesk"], json={"reason": "moved away"}).status_code == 200
    assert seen(pid) == []
    # a missed appointment no plan asked for stays the front desk's
    owner_rows(env, "INSERT INTO recalls (clinic_id, patient_id, due_on, reason) SELECT clinic_id, patient_id, current_date - 90, 'missed' FROM patients WHERE patient_id = %s RETURNING 1 AS x", pid)
    assert seen(pid) == []


def test_booking_later_than_the_plan_can_wait_tells_the_physicians(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return tomorrow for pressure check, then return 4 weeks.")
    assert sign(c, h, eid, body).status_code == 200
    soon, later = desk_list(env, h, pid)
    day = lambda n: str(dt.date.today() + dt.timedelta(days=n))
    assert (soon["late_after"], later["late_after"]) == (day(1), day(35))
    told = lambda: [t for t in c.get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]
    def at(r, n, end="cancelled"):   # what the physicians have while it is booked for day n; nothing once that booking has ended
        appt = book(env, h, r["recall_id"], starts_at=f"{day(n)}T10:00:00+00:00")
        now = told()
        assert appt["late"] == any(day(n) in t["detail"] for t in now)
        status(env, h, appt, end)
        assert told() == []
        return now
    assert at(later, 35) == [] and at(soon, 1) == []                 # in time
    [t] = at(soon, 2, "no-show")
    assert t["urgent"] and t["title"].startswith(f"Return visit booked late (wanted {day(1)})")
    [t] = at(later, 36)
    assert not t["urgent"]
    # an appointment they already had is held to the same day; the other return of the same plan is its own news
    other = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": pid, "provider_id": soon["provider_id"], "starts_at": f"{day(20)}T10:00:00+00:00"}).json()
    assert book(env, h, soon["recall_id"], appointment_id=other["appointment_id"])["late"]
    appt = book(env, h, later["recall_id"], starts_at=f"{day(50)}T10:00:00+00:00")
    assert len(told()) == 2
    # a visit signed with it: that one is over, the other stays
    eid = check_in(env, h, appt)
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert sign(c, h, eid, {**body, "fulfilled_recalls": [later["recall_id"]]}).status_code == 200
    assert [t["title"].split(")")[0][-10:] for t in told()] == [day(1)]
    # a missed appointment no plan asked for has no such day
    appt = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": pid, "provider_id": soon["provider_id"], "starts_at": SOON(3), "reason": "glasses"}).json()
    status(env, h, appt, "no-show")
    r = next(x for x in desk_list(env, h, pid) if x["reason"] == "glasses")
    assert r["late_after"] is None
    assert book(env, h, r["recall_id"], starts_at=SOON(90))["late"] is False and len(told()) == 1


def test_moving_a_return_visit_too_late_tells_the_physicians(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 4 weeks.")
    assert sign(c, h, eid, body).status_code == 200
    [r] = desk_list(env, h, pid)
    appt = book(env, h, r["recall_id"], starts_at=SOON(28))
    told = lambda: [t["detail"][:21] for t in c.get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]
    move = lambda n: c.post(f"/appointments/{appt['appointment_id']}/move", headers=h["frontdesk"], json={"starts_at": SOON(n)}).json()["late"]
    assert told() == [] and move(60) and len(told()) == 1
    first = told()
    assert not move(60) and told() == first                          # the same day: nothing new to decide
    assert move(70) and len(told()) == 1 and told() != first         # one question, about the day it is booked for now
    assert not move(30) and told() == []
    # done at a walk-in meanwhile: the leftover appointment is no return visit any more
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: observe."}).json()
    body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert sign(c, h, eid, {**body, "fulfilled_recalls": [r["recall_id"]]}).status_code == 200
    before = told()
    assert not move(200) and told() == before


def test_a_physician_who_books_late_is_not_told_so(env, h):
    pid, _, r = signed_plan(env, h)
    assert env["client"].post(f"/recalls/{r['recall_id']}/schedule", headers=h["provider"], json={"starts_at": SOON(500)}).status_code == 201
    assert not [t for t in env["client"].get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]


def test_check_in_and_no_show_at_once_one_wins(env, h):
    for _ in range(4):
        pid, _, r = signed_plan(env, h)
        appt, out = book(env, h, r["recall_id"]), []

        def go(path, body):
            with TestClient(main.app) as tc:
                out.append(tc.post(f"/appointments/{appt['appointment_id']}/{path}", headers=h["frontdesk"], json=body).status_code)
        ts = [threading.Thread(target=go, args=a) for a in (("check-in", {}), ("status", {"status": "no-show"}))]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        assert sorted(out) == [200, 409], out
        st = owner_rows(env, "SELECT a.status, r.status AS recall FROM appointments a JOIN recalls r USING (recall_id) "
                             "WHERE appointment_id = %s", appt["appointment_id"])[0]
        assert (st["status"], st["recall"]) in (("checked-in", "scheduled"), ("no-show", "due"))


def test_appointment_outliving_its_follow_up(env, h):
    """A walk-in visit completes the follow-up while its appointment is still booked: the appointment can carry the next
    follow-up, and if it is missed instead, that is still noticed."""
    c = env["client"]
    pid, _, r = signed_plan(env, h)
    appt = book(env, h, r["recall_id"])
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert sign(c, h, eid, {**body, "fulfilled_recalls": [r["recall_id"]]}).status_code == 200
    [new] = desk_list(env, h, pid)
    assert new["other_appointment_id"] == appt["appointment_id"]
    status(env, h, appt, "no-show")
    assert len(desk_list(env, h, pid)) == 2


def test_closed_meanwhile_does_not_block_the_signature(env, h):
    c = env["client"]
    pid, _, r = signed_plan(env, h)
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert c.post(f"/recalls/{r['recall_id']}/close", headers=h["frontdesk"], json={"reason": "declined"}).status_code == 200
    s = sign(c, h, eid, {**body, "fulfilled_recalls": [r["recall_id"]]})
    assert s.status_code == 200 and s.json()["recalls_fulfilled"] == []
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]
    assert signed["content"]["recalls_fulfilled"] == []


def test_use_an_appointment_the_patient_already_has(env, h):
    c = env["client"]
    pid, _, r = signed_plan(env, h)
    other_pid, _, other = signed_plan(env, h)
    mk = lambda p, days: c.post("/appointments", headers=h["provider"], json={"patient_id": p, "starts_at": SOON(days)}).json()
    appt, past, theirs = mk(pid, 5), mk(pid, -5), mk(other_pid, 5)
    assert desk_list(env, h, pid)[0]["other_appointment_id"] == appt["appointment_id"]
    url = f"/recalls/{r['recall_id']}/schedule"
    for bad in (theirs, past):
        assert c.post(url, headers=h["frontdesk"], json={"appointment_id": bad["appointment_id"]}).status_code == 409
        assert len(desk_list(env, h, pid)) == 1                                     # refused: still on the list
    for bad in ({}, {"appointment_id": appt["appointment_id"], "starts_at": SOON()}):
        assert c.post(url, headers=h["frontdesk"], json=bad).status_code == 422
    assert book(env, h, r["recall_id"], appointment_id=appt["appointment_id"])["recall_id"] == r["recall_id"]
    assert desk_list(env, h, pid) == []
    status(env, h, appt, "cancelled")
    assert [x["recall_id"] for x in desk_list(env, h, pid)] == [r["recall_id"]]      # the same one, not a second


def test_closing_needs_a_reason_and_reaches_the_physicians(env, h):
    c = env["client"]
    pid, eid, r = signed_plan(env, h)
    url = f"/recalls/{r['recall_id']}/close"
    for bad in ({}, {"reason": "  "}, {"reason": "​ x"}):
        assert c.post(url, headers=h["frontdesk"], json=bad).status_code == 422
    book_ = book(env, h, r["recall_id"])
    assert c.post(url, headers=h["frontdesk"], json={"reason": "moved away"}).status_code == 409   # booked: cancel first
    status(env, h, book_, "cancelled")
    assert c.post(url, headers=h["frontdesk"], json={"reason": " moved away "}).status_code == 200
    assert desk_list(env, h, pid) == []
    row = owner_rows(env, "SELECT * FROM recalls WHERE recall_id = %s", r["recall_id"])[0]
    assert row["status"] == "closed" and row["closed_reason"] == "moved away" and row["done_by"] and row["done_at"]
    mine = [t for t in c.get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]
    assert len(mine) == 1 and "moved away" in mine[0]["title"] and mine[0]["encounter_id"] == eid
    assert c.post(url, headers=h["frontdesk"], json={"reason": "moved away"}).status_code == 409
    for q in ("UPDATE recalls SET status = 'due' WHERE recall_id = %s", "DELETE FROM recalls WHERE recall_id = %s"):
        with pytest.raises(psycopg.errors.CheckViolation):
            owner_rows(env, q, r["recall_id"])                                      # history, in the database too
    open_ = signed_plan(env, h)[2]["recall_id"]
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "UPDATE recalls SET status = 'closed' WHERE recall_id = %s", open_)


def test_two_people_booking_and_closing_at_once(env, h):
    pid, _, r = signed_plan(env, h)
    out = []

    def go(path, body):
        with TestClient(main.app) as tc:
            out.append(tc.post(f"/recalls/{r['recall_id']}/{path}", headers=h["frontdesk"], json=body).status_code)
    ts = [threading.Thread(target=go, args=a) for a in (("schedule", {"starts_at": SOON()}),) * 2 + (("close", {"reason": "declined"}),)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert sorted(x // 100 for x in out) == [2, 4, 4], out
    n = owner_rows(env, "SELECT count(*) AS n FROM appointments WHERE recall_id = %s", r["recall_id"])[0]["n"]
    st = owner_rows(env, "SELECT status FROM recalls WHERE recall_id = %s", r["recall_id"])[0]["status"]
    assert (st, n) in (("scheduled", 1), ("closed", 0))


def test_upgrade_brings_lost_follow_ups_back(env):
    url = fresh_db("ehr_fu_upgrade")
    with tempfile.TemporaryDirectory() as d:
        for f in sorted(migrate.DIR.glob("*.sql")):
            if f.name < "018":
                shutil.copy(f, pathlib.Path(d) / f.name)
        real, migrate.DIR = migrate.DIR, pathlib.Path(d)
        try:
            migrate.migrate(url)
        finally:
            migrate.DIR = real
    seed.seed(url)
    with psycopg.connect(url) as c:
        pid, clinic, prov = c.execute("SELECT p.patient_id, p.clinic_id, u.user_id FROM patients p JOIN users u "
                                      "USING (clinic_id) WHERE u.role = 'provider' LIMIT 1").fetchone()
        def recall(reason, appt=None, enc=None):
            rid = c.execute("INSERT INTO recalls (clinic_id, patient_id, due_on, reason, status) VALUES (%s, %s, current_date, "
                            "%s, 'scheduled') RETURNING recall_id", (clinic, pid, reason)).fetchone()[0]
            e = enc and c.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, status) VALUES (%s, %s, %s, %s) "
                                  "RETURNING encounter_id", (clinic, pid, prov, enc)).fetchone()[0]
            if appt:
                c.execute("INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, status, recall_id, "
                          "encounter_id) VALUES (%s, %s, %s, now(), %s, %s, %s)", (clinic, pid, prov, appt, rid, e))
        recall("missed", "no-show"), recall("seen", "checked-in", "signed"), recall("nothing booked")
        recall("booked", "scheduled"), recall("in clinic", "checked-in", "in-progress")
        src, other = (c.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id) VALUES (%s, %s, %s) "
                                "RETURNING encounter_id", (clinic, pid, prov)).fetchone()[0] for _ in range(2))
        # its recall is open (same transaction, so the same created_at); another visit's, same due date, whose recall is
        # no longer open; not about a recall
        for title, enc, days, ago in (("Book follow-up by X: listed", src, 0, 0), ("Book follow-up by X: recall gone", other, 0, 1),
                                      ("No return interval in the signed plan", other, None, 1)):
            c.execute("INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, due_on, created_at) VALUES "
                      "(%s, %s, %s, 'follow-up', %s, 'frontdesk', current_date + %s::int, now() - %s * interval '1 day')",
                      (clinic, pid, enc, title, days, ago))
    migrate.migrate(url)
    with psycopg.connect(url) as c:
        assert dict(c.execute("SELECT reason, status FROM recalls").fetchall()) == {
            "missed": "due", "seen": "due", "nothing booked": "due", "booked": "scheduled", "in clinic": "scheduled"}
        assert dict(c.execute("SELECT title, status FROM tasks WHERE kind = 'follow-up'").fetchall()) == {
            "Book follow-up by X: listed": "cancelled", "Book follow-up by X: recall gone": "open",
            "No return interval in the signed plan": "open"}
        assert c.execute("SELECT DISTINCT encounter_id FROM recalls").fetchall() == [(src,)]   # who ordered it is known
    fresh = fresh_db("ehr_fu_fresh")
    migrate.migrate(fresh)
    assert schema(url) == schema(fresh) and privileges(url) == privileges(fresh)
    with psycopg.connect(env["owner"].replace("/ehr_test", "/postgres"), autocommit=True) as c:
        for db_ in ("ehr_fu_upgrade", "ehr_fu_fresh"):
            c.execute(f"DROP DATABASE IF EXISTS {db_} WITH (FORCE)")
