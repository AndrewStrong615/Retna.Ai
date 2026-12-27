"""What the lists say for the doctor's questions about their own day (web/lib/assistant/clinic.ts): the time of the drops, and whether a return visit comes from an injection."""
import datetime as dt

from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def _return_after(env, h, code, removed=False):
    """A signed visit of 60 days ago that ordered a return and gave one treatment, straight into the tables: which code decides."""
    e = new_visit(env["client"], h)[0]
    row = owner_rows(env, "SELECT clinic_id, patient_id, provider_id FROM encounters WHERE encounter_id = %s", e)[0]
    rid = owner_rows(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) VALUES (%s, %s, %s, current_date - 9, 'recheck') RETURNING recall_id", row["clinic_id"], row["patient_id"], e)[0]["recall_id"]
    owner_rows(env, "INSERT INTO treatments (clinic_id, patient_id, encounter_id, code, name, eye, done_on, source, recorded_by, removed_at, removed_by, removed_reason) "
               "VALUES (%s, %s, %s, %s, 'x', 'OD', current_date, 'signed visit', %s, CASE WHEN %s THEN now() END, CASE WHEN %s THEN %s::uuid END, CASE WHEN %s THEN 'wrong patient' END) RETURNING treatment_id",
               row["clinic_id"], row["patient_id"], e, code, row["provider_id"], removed, removed, row["provider_id"], removed)
    return str(rid)


def test_which_returns_come_from_an_injection(env, h):
    c = env["client"]
    want = {_return_after(env, h, "67028"): True, _return_after(env, h, "67028", removed=True): False, _return_after(env, h, "65855"): False}
    got = {r["recall_id"]: r["injected"] for r in c.get("/recalls", headers=h["provider"]).json() if r["recall_id"] in want}
    assert got == want
    shot = next(k for k, v in want.items() if v)
    when = (dt.datetime.now(dt.UTC) + dt.timedelta(days=2)).replace(microsecond=0)
    a = c.post(f"/recalls/{shot}/schedule", headers=h["frontdesk"], json={"starts_at": when.isoformat()})
    assert a.status_code in (200, 201), a.text
    day = c.get(f"/appointments?day={when.date()}", headers=h["provider"]).json()
    assert [x["injected"] for x in day if x["recall_id"] == shot] == [True]
    # The front desk's chart holds no treatments, so its lists do not say it either
    for path in ("/recalls", f"/appointments?day={when.date()}"):
        rows = c.get(path, headers=h["frontdesk"]).json()
        assert rows and not any("injected" in r for r in rows), path


def test_the_days_list_says_when_the_drops_were_given_and_whether_a_note_is_begun(env, h):
    e, at = new_visit(env["client"], h)[0], dt.datetime.now(dt.UTC).replace(microsecond=0)
    r = env["client"].put(f"/encounters/{e}/findings", headers=h["technician"], json={"iop_od": 14, "dilation_time": at.isoformat()})
    assert r.status_code == 200, r.text
    row = next(x for x in env["client"].get("/encounters", headers=h["provider"]).json() if x["encounter_id"] == e)
    assert dt.datetime.fromisoformat(row["dilation_time"]) == at
    assert row["note_started"] is True      # new_visit makes a note
    pid = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Measured", "last_name": "Only" + e.replace("-", ""), "dob": "1961-02-03"}).json()["patient_id"]
    v = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    assert env["client"].put(f"/encounters/{v}/findings", headers=h["technician"], json={"iop_od": 14}).status_code == 200
    row = next(x for x in env["client"].get("/encounters", headers=h["provider"]).json() if x["encounter_id"] == v)
    assert (row["status"], row["note_started"], row["dilation_time"]) == ("in-progress", False, None)      # measured is not written


def test_a_booking_whose_visit_began_without_the_front_desk_says_so(env, h):
    """The doctor saw the patient and the desk never checked them in: not a missed appointment. The same rule as at check-in."""
    def booking(booked, signed=None, linked=False, days=0):
        e = new_visit(env["client"], h)[0]
        v = owner_rows(env, "UPDATE encounters SET date_of_service = date_of_service - 2 WHERE encounter_id = %s RETURNING *", e)[0]
        at = dt.datetime.combine(v["date_of_service"], dt.time(10), dt.UTC)
        if signed:
            owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = %s WHERE encounter_id = %s RETURNING encounter_id", at + dt.timedelta(hours=signed), e)
        sql = ("INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, created_at, reason, status, encounter_id) VALUES (%s, %s, %s, %s, %s, 'Eylea OD', %s, %s) RETURNING appointment_id")
        if linked:      # another booking of that day was checked in to this visit
            owner_rows(env, sql, v["clinic_id"], v["patient_id"], v["provider_id"], at, at, "checked-in", e)
        return str(owner_rows(env, sql, v["clinic_id"], v["patient_id"], v["provider_id"], at - dt.timedelta(days=days), at + dt.timedelta(hours=booked), "scheduled", None)[0]["appointment_id"])

    want = {booking(-24): True, booking(-24, signed=1): True, booking(2, signed=1): False, booking(-24, linked=True): False, booking(-48, days=1): False}
    rows = env["client"].get("/appointments?unresolved=true", headers=h["provider"]).json()
    assert {r["appointment_id"]: r["visit_begun"] for r in rows if r["appointment_id"] in want} == want
