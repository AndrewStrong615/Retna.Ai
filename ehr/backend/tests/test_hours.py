"""Opening hours, closed days and days away (app/hours.py, migration 052): what is said about a time, who is listed to be moved, who may enter it.
The rules themselves stand in hours_cases.json, which web/e2e/hours_unit.mjs holds the booking form to as well."""
import datetime as dt
import json
import pathlib
import random
import threading

import psycopg
import pytest

from app import hours
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

CASES = json.loads((pathlib.Path(__file__).parent / "hours_cases.json").read_text())
WEEK = [None, *[["09:00", "17:00"]] * 5, None]


def known(name):
    c = CASES["clinics"][name]
    return {**c, "closures": [{**x, "from_day": dt.date.fromisoformat(x["from_day"]), "to_day": dt.date.fromisoformat(x["to_day"])} for x in c["closures"]],
            "holidays": [{**x, "day": dt.date.fromisoformat(x["day"])} for x in c.get("holidays", [])]}


@pytest.mark.parametrize("clinic,at,who,want", CASES["odd"])
def test_what_is_said_about_a_time(clinic, at, who, want):
    assert hours.odd(known(clinic), dt.datetime.fromisoformat(at), who)[1] == want


def test_us_holidays():
    want = {2026: "01-01 01-19 02-16 05-25 06-19 07-04 07-03 09-07 10-12 11-11 11-26 11-27 12-25", 2027: "01-01 01-18 02-15 05-31 06-19 06-18 07-04 07-05 09-06 10-11 11-11 11-25 11-26 12-25 12-24"}
    for year, days in want.items():
        assert [d.strftime("%m-%d") for d, _ in hours.holidays(year)] == days.split(), year


# ---------- through the API ----------

@pytest.fixture
def clinic(env, h):
    """A clinic with nothing entered and nobody booked, and the same again afterwards."""
    def clean():
        owner_rows(env, "UPDATE clinics SET hours = NULL RETURNING 1")
        owner_rows(env, "DELETE FROM closures RETURNING 1")
        owner_rows(env, "UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled' RETURNING 1")
    clean()
    yield env["client"]
    clean()


def monday(weeks=2):
    d = dt.datetime.now(dt.timezone.utc).date()
    return d - dt.timedelta(days=d.weekday()) + dt.timedelta(weeks=weeks)


def patient(c, h, last):
    return c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Hora", "last_name": last, "dob": "1950-02-03", "phone": "214-555-0100"}).json()["patient_id"]


def doctor(env):
    return str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"])


def book(c, h, pid, doc, day, t="09:00", who="frontdesk"):
    r = c.post("/appointments?confirm_second=true", headers=h[who], json={"patient_id": pid, "provider_id": doc, "starts_at": f"{day}T{t}:00Z"})
    assert r.status_code == 201, r.text
    return r.json()


def put(c, h, was=None, **new):
    return c.put("/clinic/hours", headers=h["admin"], json={"hours": {"days": WEEK, **new}, "was": was})


def close(c, h, *rows):
    return c.post("/clinic/closures", headers=h["admin"], json=[{**r, **{k: str(r[k]) for k in ("from_day", "to_day") if k in r}} for r in rows])


def listed(c, h):
    r = c.get("/appointments/to-move", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return {a["appointment_id"]: a for a in r.json()}


def keeps(row):
    """What the page sends when "Keep this time" is pressed beside this row."""
    return {"starts_at": row["starts_at"], "provider_id": row["provider_id"], "keys": row["why_keys"]}


def test_nothing_entered_changes_nothing(env, h, clinic):
    c, doc, pid = clinic, doctor(env), patient(clinic, h, "Unset")
    x = c.get("/clinic/hours", headers=h["frontdesk"]).json()
    assert x["hours"] is None and x["closures"] == [] and "Thanksgiving Day" in {d["name"] for d in x["holidays"]}      # named beside the time until hours are entered
    assert book(c, h, pid, doc, monday())["unusual"] is None
    a = book(c, h, pid, doc, monday() + dt.timedelta(days=5), "03:00")      # Saturday, 3 AM: said, and booked
    assert "outside Monday to Friday" in a["unusual"]
    assert listed(c, h) == {}
    owner_rows(env, "UPDATE appointments SET closed_ok = '{}' RETURNING 1")
    assert listed(c, h) == {}      # hours nobody has entered move nobody


def test_a_doctors_day_away_lists_the_patients_booked_on_it(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    before = book(c, h, patient(c, h, "Before"), doc, day)
    kept = book(c, h, patient(c, h, "Kept"), doc, day, "10:00")
    other_day = book(c, h, patient(c, h, "Otherday"), doc, day + dt.timedelta(days=1))
    r = close(c, h, {"from_day": day, "provider_id": doc, "label": "surgery"})
    assert r.status_code == 201, r.text
    assert r.json()["booked"] == 2
    assert r.json()["closures"][0]["label"] is None      # why a doctor is away is never kept
    rows = listed(c, h)
    assert set(rows) == {before["appointment_id"], kept["appointment_id"]}
    a = rows[before["appointment_id"]]
    assert a["why"] == f"{a['provider']} is away that day." and a["phone"] == "214-555-0100" and a["last_name"] == "Before"
    # booked on it knowingly: said once, never listed
    late = book(c, h, patient(c, h, "Knowing"), doc, day, "11:00")
    assert late["unusual"] == a["why"] and late["appointment_id"] not in listed(c, h)
    # one keeps the time, one is moved
    k = c.post(f"/appointments/{kept['appointment_id']}/keep", headers=h["frontdesk"], json=keeps(rows[kept["appointment_id"]]))
    assert k.status_code == 200, k.text
    m = c.post(f"/appointments/{before['appointment_id']}/move", headers=h["frontdesk"], json={"starts_at": f"{day + dt.timedelta(days=1)}T10:00:00Z"})
    assert m.status_code == 200 and m.json()["unusual"] is None
    assert listed(c, h) == {}
    # then the whole clinic closes that week: a new reason, so everybody is asked about again, also the one who was kept
    assert close(c, h, {"from_day": day, "to_day": day + dt.timedelta(days=4), "label": "Moving house"}).json()["booked"] == 4
    assert set(listed(c, h)) == {x["appointment_id"] for x in (before, kept, other_day, late)}
    # taken off again: only the doctor's day is left, which those two were booked or kept with; both have the newer answer or none
    cid = next(x["closure_id"] for x in c.get("/clinic/hours", headers=h["admin"]).json()["closures"] if x["label"])
    assert c.post(f"/clinic/closures/{cid}/remove", headers=h["admin"], json={}).status_code == 200
    assert listed(c, h) == {}
    assert c.post(f"/clinic/closures/{cid}/remove", headers=h["admin"], json={}).status_code == 404
    assert owner_rows(env, "SELECT removed_at FROM closures WHERE closure_id = %s", cid)[0]["removed_at"]      # stays on file


def test_a_holiday_is_named_until_it_is_entered(env, h, clinic):
    """Saving the hours without the holidays must not let Christmas Day pass as a day like any other."""
    c, doc = clinic, doctor(env)
    day = lambda name: next((x["day"] for x in c.get("/clinic/hours", headers=h["frontdesk"]).json()["holidays"] if x["name"] == name), None)
    thanks, words = day("Thanksgiving Day"), "This is Thanksgiving Day, and the clinic is not marked as closed."
    assert book(c, h, patient(c, h, "Turkey"), doc, thanks)["unusual"] == words
    put(c, h)
    assert day("Thanksgiving Day") == thanks and book(c, h, patient(c, h, "Goose"), doc, thanks)["unusual"] == words
    assert listed(c, h) == {}
    close(c, h, {"from_day": thanks, "label": "Thanksgiving Day"})
    assert day("Thanksgiving Day") > thanks and len(listed(c, h)) == 2      # they heard that it is a holiday, not that the clinic is closed


def test_every_reason_is_told_and_kept_apart(env, h, clinic):
    """One reason must never hide another: a patient who comes although the clinic is closed still has to hear that the doctor is away as well."""
    c, doc, day = clinic, doctor(env), monday()
    a = book(c, h, patient(c, h, "Both"), doc, day)["appointment_id"]
    keep = lambda: c.post(f"/appointments/{a}/keep", headers=h["frontdesk"], json=keeps(listed(c, h)[a]))
    close(c, h, {"from_day": day, "label": "Staff day"})
    assert keep().status_code == 200 and listed(c, h) == {}
    assert close(c, h, {"from_day": day, "provider_id": doc}).json()["booked"] == 1
    why = listed(c, h)[a]["why"]
    assert "closed that day (Staff day)." in why and "is away that day." in why
    assert keep().status_code == 200 and listed(c, h) == {}
    assert close(c, h, {"from_day": day, "to_day": day + dt.timedelta(days=1)}).json()["booked"] == 1      # one more entry for the same day
    # the other way round: a person who books hears both
    assert book(c, h, patient(c, h, "Later"), doc, day)["unusual"] == why


def test_a_guess_is_no_answer(env, h, clinic):
    """Whoever booked a Saturday or an early hour while no hours were entered has not been told that the clinic is closed then."""
    c, doc, day = clinic, doctor(env), monday()
    sat, early = book(c, h, patient(c, h, "Saturday"), doc, day + dt.timedelta(days=5)), book(c, h, patient(c, h, "Early"), doc, day, "07:30")
    assert sat["unusual"] and early["unusual"] and listed(c, h) == {}
    assert put(c, h).json()["booked"] == 2
    rows = listed(c, h)
    assert set(rows) == {sat["appointment_id"], early["appointment_id"]}
    for i, r in rows.items():
        assert c.post(f"/appointments/{i}/keep", headers=h["frontdesk"], json=keeps(r)).status_code == 200
    assert listed(c, h) == {}
    # agreed for a clinic that opens at 9; now it opens at 11 that day
    now = c.get("/clinic/hours", headers=h["admin"]).json()["hours"]
    assert put(c, h, was=now, days=[None, ["11:00", "17:00"], *WEEK[2:]]).json()["booked"] == 1
    assert set(listed(c, h)) == {early["appointment_id"]}


def test_only_what_was_said_counts_as_told(env, h, clinic):
    """Booked at 7 AM on a closed day: whoever booked heard of the closed day, not that the clinic opens at 9. When it is opened after all, somebody must call."""
    c, doc, day = clinic, doctor(env), monday()
    put(c, h)
    shut = lambda: next(x["closure_id"] for x in close(c, h, {"from_day": day, "label": "Staff day"}).json()["closures"])
    remove = lambda i: c.post(f"/clinic/closures/{i}/remove", headers=h["admin"], json={})
    i = shut()
    a = book(c, h, patient(c, h, "Seven"), doc, day, "07:00")
    assert a["unusual"] == "The clinic is closed that day (Staff day)." and listed(c, h) == {}
    remove(i)
    assert "open 9:00 AM" in listed(c, h)[a["appointment_id"]]["why"]
    # the same with "Keep this time"
    shut()
    r = listed(c, h)[a["appointment_id"]]
    assert "open 9:00 AM" not in r["why"]
    assert c.post(f"/appointments/{a['appointment_id']}/keep", headers=h["frontdesk"], json=keeps(r)).status_code == 200 and listed(c, h) == {}
    # told when booking, kept through a closed day, opened again: nothing new
    b = book(c, h, patient(c, h, "Eight"), doc, day + dt.timedelta(days=1), "08:00")
    i = next(x["closure_id"] for x in close(c, h, {"from_day": day + dt.timedelta(days=1)}).json()["closures"] if x["from_day"] == str(day + dt.timedelta(days=1)))
    assert c.post(f"/appointments/{b['appointment_id']}/keep", headers=h["frontdesk"], json=keeps(listed(c, h)[b["appointment_id"]])).status_code == 200
    remove(i)
    assert listed(c, h) == {}


def test_keep_means_the_time_that_stood_on_the_screen(env, h, clinic):
    """While one desk phones the patient, another moves the booking: the first one's yes must not fall on the new time."""
    c, doc, day = clinic, doctor(env), monday()
    i = book(c, h, patient(c, h, "Stale"), doc, day)["appointment_id"]
    close(c, h, {"from_day": day})
    old = listed(c, h)[i]
    wed = day + dt.timedelta(days=2)
    assert c.post(f"/appointments/{i}/move", headers=h["frontdesk"], json={"starts_at": f"{wed}T09:00:00Z"}).status_code == 200
    r = c.post(f"/appointments/{i}/keep", headers=h["frontdesk"], json=keeps(old))
    assert r.status_code == 409 and "moved meanwhile to" in r.json()["detail"] and "9:00 AM" in r.json()["detail"]
    assert close(c, h, {"from_day": wed}).json()["booked"] == 1 and set(listed(c, h)) == {i}


def test_the_count_is_what_the_change_caused(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    book(c, h, patient(c, h, "Old"), doc, day)
    assert close(c, h, {"from_day": day}).json()["booked"] == 1
    one = put(c, h).json()
    assert one["booked"] == 0 and len(listed(c, h)) == 1      # still on the list, but not because of the hours
    book(c, h, patient(c, h, "Tuesday"), doc, day + dt.timedelta(days=1))
    assert put(c, h, was=one["hours"], days=[None, None, None, *WEEK[3:]]).json()["booked"] == 1      # Tuesday's; Monday's is on the list already


def test_new_opening_hours_list_who_no_longer_fits(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    early, noon, late = (book(c, h, patient(c, h, n), doc, day, t) for n, t in (("Early", "09:00"), ("Noon", "12:15"), ("Late", "16:40")))
    r = put(c, h, days=[None, ["10:00", "17:00"], *[["09:00", "17:00"]] * 3, None, None], lunch=["12:00", "13:00"], minutes={doc: 30})
    assert r.status_code == 200, r.text
    assert r.json()["booked"] == 1
    assert set(listed(c, h)) == {early["appointment_id"]}      # a lunch break moves nobody
    assert "10:00 AM to 5:00 PM" in listed(c, h)[early["appointment_id"]]["why"]
    a = book(c, h, patient(c, h, "Lunch"), doc, day, "12:30")
    assert a["unusual"] == "Lunch is 12:00 PM to 1:00 PM."
    assert {x["last_name"] for x in a["also_then"]} == {"Noon"}
    assert {x["last_name"] for x in book(c, h, patient(c, h, "Overlap"), doc, day, "16:15")["also_then"]} == {"Late"}      # 25 minutes apart, visits of 30
    # the same follow-up form
    assert book(c, h, patient(c, h, "Friday"), doc, day + dt.timedelta(days=4))["unusual"] == "The clinic is closed on Fridays."


def test_hours_are_checked_and_never_written_over(env, h, clinic):
    c, doc = clinic, doctor(env)
    bad = [{"days": [None] * 7}, {"days": WEEK[:6]}, {"days": [["17:00", "09:00"], *WEEK[1:]]}, {"days": [["9:00", "17:00"], *WEEK[1:]]}, {"days": [["09:00", "24:00"], *WEEK[1:]]},
           {"lunch": ["13:00", "12:00"]}, {"lunch": ["12:00"]}, {"minutes": {doc: 0}}, {"minutes": {doc: 500}}, {"minutes": {"x": 20}}, {"open": True},
           {"days": [None, ["09:00", "10:00"], *[None] * 5], "minutes": {doc: 90}}, {"days": [None, ["09:00", "13:00"], *[None] * 5], "lunch": ["11:00", "12:00"], "minutes": {doc: 121}},
           {"days": [None, ["09:00", "13:00"], *[None] * 5], "lunch": ["10:00", "12:00"], "minutes": {doc: 90}}]
    for b in bad:
        assert put(c, h, **b).status_code == 422, b
    assert c.get("/clinic/hours", headers=h["admin"]).json()["hours"] is None
    one = put(c, h, minutes={doc: 30})
    assert one.status_code == 200, one.text
    stands = one.json()["hours"]
    assert put(c, h, minutes={doc: 40}).status_code == 409            # an older page
    assert put(c, h, was=stands, minutes={doc: 40}).status_code == 200
    # a doctor of another clinic is not taken over
    stranger = str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@other.example'")[0]["user_id"])
    now = c.get("/clinic/hours", headers=h["admin"]).json()["hours"]
    assert put(c, h, was=now, minutes={stranger: 40}).json()["hours"]["minutes"] == {}
    log = owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'ADMIN' AND table_name = 'clinics' AND detail ? 'hours' ORDER BY timestamp DESC LIMIT 1")
    assert log[0]["detail"]["hours"][0]["minutes"] == {doc: 40}


def test_closed_days_are_checked(env, h, clinic):
    c, day = clinic, monday()
    stranger = str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@other.example'")[0]["user_id"])
    tech = str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'technician@demo.example'")[0]["user_id"])
    yesterday = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=2)
    for r in ({"from_day": day, "to_day": day - dt.timedelta(days=1)}, {"from_day": yesterday}, {"from_day": day, "to_day": day + dt.timedelta(days=400)},
              {"from_day": day, "provider_id": stranger}, {"from_day": day, "provider_id": tech}, {"from_day": day, "label": "x" * 61}, {"from_day": day, "label": " "}, {"from_day": "2026-02-30"}):
        assert close(c, h, {"from_day": day}, r).status_code == 422, r
    assert c.get("/clinic/hours", headers=h["admin"]).json()["closures"] == []      # all or none
    assert close(c, h, {"from_day": day}).status_code == 201
    assert close(c, h, {"from_day": day}).status_code == 409                         # pressed twice
    r = close(c, h, {"from_day": day}, {"from_day": day + dt.timedelta(days=1)})      # several holidays ticked, one entered by somebody else meanwhile
    assert r.status_code == 201 and len(r.json()["closures"]) == 2


def test_holidays_are_offered_until_entered(env, h, clinic):
    c = clinic
    off = c.get("/clinic/hours", headers=h["admin"]).json()["holidays"]
    names = {x["name"] for x in off}
    assert max(x["day"] for x in off) > str(dt.date.today() + dt.timedelta(days=730))      # a return visit in two years is kept off them as well
    assert {"Thanksgiving Day", "Memorial Day", "Labor Day"} <= names and all(dt.date.fromisoformat(x["day"]).weekday() < 5 for x in off)
    pick = next(x for x in off if x["name"] == "Thanksgiving Day")
    r = close(c, h, {"from_day": pick["day"], "label": pick["name"]})
    assert pick in off and pick not in r.json()["holidays"]
    assert r.json()["closures"][0]["label"] == "Thanksgiving Day"


def test_another_clinic_sees_nothing_of_it(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    a = book(c, h, patient(c, h, "Ours"), doc, day)
    close(c, h, {"from_day": day})
    put(c, h)
    them = {r: login(c, f"{r}@other.example") for r in ("admin", "frontdesk")}
    x = c.get("/clinic/hours", headers=them["admin"]).json()
    assert x["hours"] is None and x["closures"] == []
    assert a["appointment_id"] not in {r["appointment_id"] for r in c.get("/appointments/to-move", headers=them["frontdesk"]).json()}
    row = listed(c, h)[a["appointment_id"]]
    assert c.post(f"/appointments/{a['appointment_id']}/keep", headers=them["frontdesk"], json=keeps(row)).status_code == 404
    assert c.post(f"/clinic/closures/{row['why_keys'][0]}/remove", headers=them["admin"], json={}).status_code == 404


def test_the_list_is_on_record_as_a_list(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    pid = patient(c, h, "Record")
    book(c, h, pid, doc, day)
    close(c, h, {"from_day": day})
    listed(c, h)
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'patients' AND record_id = %s AND detail->>'route' = '/appointments/to-move'", pid)


def test_a_follow_up_booked_on_a_closed_day_says_so(env, h, clinic):
    c, day = clinic, monday(5)
    eid, _, _, body = new_visit(c, h)
    assert sign(c, h, eid, body).status_code == 200
    r = next(x for x in c.get("/recalls", headers=h["frontdesk"]).json() if x["encounter_id"] == eid)
    close(c, h, {"from_day": day, "label": "Staff day"})
    a = c.post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": f"{day}T09:00:00Z"})
    assert a.status_code == 201 and a.json()["unusual"] == "The clinic is closed that day (Staff day)."
    assert listed(c, h) == {}


def test_a_follow_up_knows_how_long_it_can_wait(env, h, clinic):
    """The last day the doctor's return visit can wait goes with it: into the signing window, onto the day's list and onto "call and move"."""
    c, doc = clinic, doctor(env)
    eid, pid, _, body = new_visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return tomorrow for pressure check, then return 4 weeks.")
    asked = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": [], "plan_text": body["findings"]["plan_text"], "follow_up": body["follow_up"]}).json()
    assert sign(c, h, eid, body).status_code == 200
    mine = [r for r in c.get("/recalls", headers=h["frontdesk"]).json() if r["encounter_id"] == eid]
    assert len(mine) == 2 and asked["returns"] == [{k: r[k] for k in ("due_on", "late_after")} for r in mine]      # the window says what signing then does
    soon = mine[0]
    at = lambda n: (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=n)).strftime("%Y-%m-%dT10:00:00Z")
    a = c.post(f"/recalls/{soon['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": at(1)}).json()
    other = book(c, h, patient(c, h, "Plain"), doc, at(1)[:10], "11:00")
    day = {x["appointment_id"]: x["late_after"] for x in c.get(f"/appointments?day={at(1)[:10]}", headers=h["frontdesk"]).json()}
    assert day[a["appointment_id"]] == soon["late_after"] == soon["due_on"] and day[other["appointment_id"]] is None      # nobody ordered that one
    close(c, h, {"from_day": at(1)[:10], "label": "Water damage"})
    row = listed(c, h)
    assert [row[a["appointment_id"]][k] for k in ("due_on", "late_after")] == [soon["due_on"], soon["late_after"]] and row[other["appointment_id"]]["late_after"] is None


@pytest.mark.parametrize("closed,said", [
    (lambda doc, d: [{"from_day": d(0), "to_day": d(9), "provider_id": doc}], 10),
    (lambda doc, d: [{"from_day": d(1), "to_day": d(4), "provider_id": doc}, {"from_day": d(5), "to_day": d(9), "provider_id": doc}, {"from_day": d(10)}], 11),   # two absences and a closed day in a row are one
    (lambda doc, d: [{"from_day": d(2), "to_day": d(9), "provider_id": doc}], None),      # leaves later: still here to decide
    (lambda doc, d: [{"from_day": d(0), "to_day": d(2), "label": "Water damage"}], None)])  # the clinic, not the doctor
def test_a_late_booking_says_when_its_doctor_is_away(env, h, clinic, closed, said):
    c, doc = clinic, doctor(env)
    d = lambda n: dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=n)
    eid, pid, _, body = new_visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return tomorrow for pressure check.")
    assert sign(c, h, eid, body).status_code == 200
    [r] = [r for r in c.get("/recalls", headers=h["frontdesk"]).json() if r["encounter_id"] == eid]
    put(c, h, days=[["08:00", "18:00"]] * 7)      # weekends too: today can be any day of the week
    assert close(c, h, *closed(doc, d)).status_code in (200, 201)
    assert c.post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": f"{d(3)}T10:00:00Z"}).json()["late"]
    [t] = [t for t in c.get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]
    assert t["urgent"] and ("is away" in t["detail"]) == bool(said) and (not said or f"who ordered it, is away until {d(said)}: a doctor who is here must decide." in t["detail"])


@pytest.mark.parametrize("zone,utc", [("America/Chicago", "03:00"), ("Pacific/Kiritimati", "23:00")])
def test_the_clinics_own_clock_counts(env, h, clinic, zone, utc):
    """Tuesday 3:00 UTC is Monday evening in Chicago, and Monday 23:00 UTC is Tuesday in Kiritimati."""
    c, doc, day = clinic, doctor(env), monday()
    owner_rows(env, "UPDATE clinics SET time_zone = %s WHERE name = 'Demo Eye Clinic' RETURNING 1", zone)
    try:
        shut, booked = (day, day + dt.timedelta(days=1)) if utc == "03:00" else (day + dt.timedelta(days=1), day)
        close(c, h, {"from_day": shut, "label": "Closed"})
        assert book(c, h, patient(c, h, "Clock"), doc, booked, utc)["unusual"] == "The clinic is closed that day (Closed)."
    finally:
        owner_rows(env, "UPDATE clinics SET time_zone = 'UTC' WHERE name = 'Demo Eye Clinic' RETURNING 1")


def test_two_administrators_at_once(env, h, clinic):
    c, day, got = clinic, monday(), []
    threads = [threading.Thread(target=lambda: got.append(close(c, h, {"from_day": day}).status_code)) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(got) == [201] + [409] * 5


@pytest.mark.parametrize("seed", range(6))
def test_nobody_is_forgotten_whatever_the_order(env, h, clinic, seed):
    """Random clinics: after every step the list is compared with a second, separate account of who was told what."""
    c, rnd, doc, first = clinic, random.Random(seed), doctor(env), monday()
    two = str(owner_rows(env, "INSERT INTO users (clinic_id, email, password_hash, role, full_name) SELECT clinic_id, %s, 'x', 'provider', 'Dr. Second' FROM clinics "
                              "WHERE name = 'Demo Eye Clinic' RETURNING user_id", f"second{seed}-{rnd.random()}@demo.example")[0]["user_id"])
    pid, week, shut, mine = patient(c, h, "Random"), None, {}, {}      # shut: id -> (first, last, doctor); mine: id -> [day, time, doctor, told]

    def reasons(day, t, who):
        out = {i for i, (a, b, d) in shut.items() if a <= day <= b and d in (None, who)}
        if week is not None and not any(shut[i][2] is None for i in out):      # on a closed day nobody hears about the hours
            span = week[(day.weekday() + 1) % 7]
            if not span:
                out.add("no weekday")
            elif not span[0] <= t < span[1]:
                out.add(tuple(span))
        return out

    try:
        for _ in range(60):
            day, t, who = first + dt.timedelta(days=rnd.randrange(8)), rnd.choice(["07:00", "09:00", "11:00", "16:45", "18:00"]), rnd.choice([doc, two])
            do = rnd.choice(["book", "book", "move", "keep", "keep", "close", "close", "open", "hours"])
            if do == "book":
                a = book(c, h, pid, who, day, t)
                mine[a["appointment_id"]] = [day, t, who, reasons(day, t, who)]
                assert bool(a["unusual"]) >= bool(mine[a["appointment_id"]][3]) and ("is open" in (a["unusual"] or "")) == any(isinstance(x, tuple) for x in mine[a["appointment_id"]][3])
            elif do == "move" and mine:
                i = rnd.choice(list(mine))
                assert c.post(f"/appointments/{i}/move?confirm_second=true", headers=h["frontdesk"], json={"starts_at": f"{day}T{t}:00Z", "provider_id": who}).status_code == 200
                mine[i] = [day, t, who, reasons(day, t, who)]
            elif do == "keep" and (rows := listed(c, h)):
                i = rnd.choice(list(rows))
                assert c.post(f"/appointments/{i}/keep", headers=h["frontdesk"], json=keeps(rows[i])).status_code == 200
                mine[i][3] |= reasons(*mine[i][:3])
            elif do == "close":
                last, d = day + dt.timedelta(days=rnd.randrange(3)), rnd.choice([None, doc, two])
                r = close(c, h, {"from_day": day, "to_day": last, "provider_id": d})
                assert r.status_code in (201, 409)
                shut = {x["closure_id"]: (dt.date.fromisoformat(x["from_day"]), dt.date.fromisoformat(x["to_day"]), x["provider_id"]) for x in c.get("/clinic/hours", headers=h["admin"]).json()["closures"]}
                assert (day, last, d) in shut.values()
            elif do == "open" and shut:
                i = rnd.choice(list(shut))
                assert c.post(f"/clinic/closures/{i}/remove", headers=h["admin"], json={}).status_code == 200
                del shut[i]
            elif do == "hours":
                was, new = c.get("/clinic/hours", headers=h["admin"]).json()["hours"], [rnd.choice([None, ["09:00", "17:00"], ["08:00", "12:00"], ["10:00", "17:00"]]) for _ in range(6)] + [["09:00", "17:00"]]
                assert put(c, h, was=was, days=new).status_code == 200
                week = new
            assert set(listed(c, h)) == {i for i, (d, tt, w, said) in mine.items() if reasons(d, tt, w) - said}, do
    finally:
        owner_rows(env, "UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled' RETURNING 1")
        owner_rows(env, "UPDATE users SET disabled_at = now() WHERE user_id = %s RETURNING 1", two)
