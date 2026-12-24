"""Patients' phone calls to the doctor and back (app/calls.py, call_words.py, migration 051, audit C14.1)."""
import datetime as dt
import json
import pathlib
import time
import uuid

import pytest

from app import call_words, med_list
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

# ---------- the words ----------

FIRST = [
    "Right eye very painful and red since last night, cannot see, had shot 2 days ago", "eye hurts", "Lost vision in the left eye this morning", "He can't see out of his right eye", "cant see", "she cannot see well",
    "Everything went black for ten minutes", "blind in one eye since breakfast", "Seeing flashes", "New floaters, lots of them", "Big black spot in the middle", "like a curtain coming down", "shadow on the side", "dark veil",
    "seeing double", "sees two of everything", "lines look wavy", "Eye is blood red", "bloodshot since injection", "pus coming out", "eye swollen shut", "eyelid is swollen", "light bothers him a lot", "halos around lights and nausea",
    "bleach splashed in eye", "Got poked in the eye by a branch", "something in her eye since yesterday", "metal in eye", "contact lens stuck", "slept in contacts, eye red", "one pupil bigger than the other", "eyelid drooping since today",
    "surgery last week and it is getting worse", "vision blurry since the shot", "blurry", "vision is worse", "had cataract surgery Monday, eye watering", "headache and jaw pain", "drops not helping", "rash after the new drops", "allergic reaction to drops",
    "No pain, but cannot see", "No pain, vision loss since yesterday", "no pain relief from the drops", "no, pain is worse", "wants refill, also eye is sore", "Everything looks foggy", "cobwebs", "says it is an emergency", "trouble seeing",
    "Reading is hard, trouble reading", "pressure behind the eye", "vision went grey", "missing part of vision on the left", "she fell and hit her eye", "stitch is sticking out after surgery", "seing flotaers", "very painfull", "blury", "swolen eye", "curtian",
    "infecton?", "discharge from left eye", "lost sight OD", "lights in his eyes", "PAIN", "eye pain 8/10", "Kopfschmerz headache", "eye feels like sand in it", "contact ripped in eye", "sun hurts his eyes", "numb face", "her vision",
]
LATER = [
    "I need more of my drops", "Refill latanoprost please", "Out of timolol, uses CVS on Main", "Wants to reschedule Friday", "When is my next appointment?", "Glasses are not ready yet?", "Needs copy of records for new doctor", "Vision insurance changed to VSP",
    "Question about bill", "Blood pressure medicine, which one?", "No pain, no redness. Needs refill of drops.", "Denies flashes or floaters. Wants her appointment moved.", "Wants to see the doctor sooner", "Can't see the doctor on Tuesday, wants Thursday", "had cataract surgery last year, wants glasses", "when can she drive after surgery",
    "letter for school", "Lost the bottle, needs a new one", "itchy, wants to know which tears to buy",
]


@pytest.mark.parametrize("said", FIRST)
def test_worrying_words_go_first(said):
    assert call_words.worrying(said), said


@pytest.mark.parametrize("said", LATER)
def test_ordinary_words_do_not(said):
    assert not call_words.worrying(said), said


@pytest.mark.parametrize("reason,first", [
    ("Sudden loss of vision", True), ("new floaters OD", True), ("eye pain", True), ("flashes and floaters", True), ("red eye", True), ("blurry vision since yesterday", True), ("vision worse", True), ("chemical splash", True),
    ("new patient: blurry near vision", False) , ("glaucoma follow-up", False), ("wet AMD injection visit", False), ("cataract evaluation, glare driving at night", False), ("diabetic eye exam", False), ("post-op day 1", False),
    ("vision check for glasses", False), ("annual eye exam", False), ("visual field review", False), (None, False), ("", False)])
def test_the_reason_of_a_booking(reason, first):
    if reason and reason.startswith("new patient"):       # "new" is a word of haste: in doubt it goes first
        first = True
    assert bool(call_words.worrying(reason, booked=True)) is first


SENTENCES = json.loads((pathlib.Path(__file__).parent / "call_sentences.json").read_text())      # two reviewers' notes of a front desk, written to break the lists


def test_the_words_know_most_of_it():
    """Floors: the bad words may only find more of the urgent calls, and only fewer of the ordinary ones. What they miss is what the front desk is there for (they press "Eye problem")."""
    assert sum(bool(call_words.worrying(x)) for x in SENTENCES["ordinary"]) <= 17      # of 436
    assert sum(bool(call_words.worrying(x)) for x in SENTENCES["first"]) >= 700      # of 1032
    assert sum(bool(call_words.worrying(x)) for x in SENTENCES["natural"]) >= 167      # of 251; they look like a real front desk's notes
    assert sum(bool(call_words.worrying(x)) for x in SENTENCES["third"]) >= 197      # of 199; the lists have seen these: with fresh ones expect one in three to be missed
    assert [x for x in SENTENCES["swallowed"] if not call_words.worrying(x)] == []      # a harmless expression hid the alarm in each of them


def test_the_reasons_of_bookings():
    assert sum(not call_words.worrying(x, booked=True) for x in SENTENCES["booking_first"]) <= 2      # of 188
    assert sum(bool(call_words.worrying(x, booked=True)) for x in SENTENCES["booking_routine"]) <= 3      # of 152


@pytest.mark.parametrize("said", ["cannot see today", "can't see tomorrow's date on the calendar", "needs dr asap", "visual field is going", "broken glasses in the fall", "ER f/u, still cant see", "cannot read", "20/40 last month, 20/400 today", "one is dilated, the other is not",
                                  "vitreous heme", "eye popping out", "sees half", "grey area in vision", "orbital fx"])
def test_a_harmless_expression_does_not_swallow_an_alarm(said):
    assert call_words.worrying(said), said
    assert call_words.worrying(said, booked=True), said


@pytest.mark.parametrize("said", ["no pain or problems, refill", "no eye pain or vision changes just needs refill", "pain is gone, needs refill", "no more floaters, wants appt", "new phone number is 555 0199", "red cap drops refill", "double booked, needs to change",
                                  "had cataract surgery last year, needs refill", "glaucoma is stable, needs refill", "portal password not working"])
def test_everyday_expressions(said):
    assert not call_words.worrying(said), said


def test_odd_input_is_quick():
    import time
    t = time.time()
    for x in ("no pain, " * 60, "see " * 130, "a" * 500, "lost " * 100, "😀" * 200, "after " * 90, "'" * 500):
        call_words.worrying(x)
    assert time.time() - t < 2


# ---------- the way of a call ----------

def new_patient(c, heads, last="Caller", **more):
    r = c.post("/patients?confirm_new=true", headers=heads, json={"first_name": f"T{uuid.uuid4().hex[:6]}", "last_name": last, "dob": "1950-02-03", "phone": "555-0142", **more})
    assert r.status_code == 201, r.text
    return r.json()["patient_id"]


def call(c, heads, pid, said, **more):
    r = c.post(f"/patients/{pid}/calls", headers=heads, json={"call_id": str(uuid.uuid4()), "said": said, **more})
    assert r.status_code == 201, r.text
    return r.json()


def answer(c, heads, cid, what, **more):
    return c.post(f"/calls/{cid}/answer", headers=heads, json={"answer": what, **more})


def listed(c, heads, cid):
    return next((x for x in c.get("/calls", headers=heads).json() if x["call_id"] == cid), None)


def listed_any(c, heads, pid):
    return c.get(f"/patients/{pid}", headers=heads).json()["calls"][0]


def desk_tasks(c, heads, pid, kind="call"):
    return [t for t in c.get("/tasks", headers=heads).json() if t["patient_id"] == pid and t["kind"] == kind]


def soon(hours=1):
    """A time today that can be booked (the demo clinic's day is UTC)."""
    now = dt.datetime.now(dt.timezone.utc)
    return min(now + dt.timedelta(hours=hours), now.replace(hour=23, minute=59, second=0)).isoformat()


@pytest.fixture(scope="module")
def who(h):       # noqa: F811
    return h


def test_from_the_desk_to_the_doctor_and_back(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    c.post(f"/patients/{pid}/treatments", headers=who["technician"], json={"name": "Intravitreal injection", "drug": "aflibercept (Eylea)", "eye": "OD", "done_on": str(dt.date.today() - dt.timedelta(days=2))})
    c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"})
    c.post(f"/patients/{pid}/allergies", headers=desk, json={"substance": "sulfa"})
    said = "Right eye very painful and red since last night, cannot see"
    assert c.post(f"/patients/{pid}/calls/check", headers=desk, json={"said": said}).json() == {"first": ["pain", "loss of vision", "red or bleeding"], "treated": "treated 2 days ago"}
    assert not [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]          # typing saves nothing
    cid = call(c, desk, pid, said)["call_id"]
    row = c.get("/calls", headers=doc).json()[0]
    assert row["words"] == ["pain", "loss of vision", "red or bleeding", "treated 2 days ago"]
    assert (row["call_id"], row["first"], row["state"], row["said"], row["call_back"], row["taken_by_name"]) == (cid, True, "waiting", said, "555-0142", row["taken_by_name"])
    b = row["beside"]
    assert [(t["name"], t["drug"], t["eye"], t["ago"]) for t in b["treatments"]] == [("Intravitreal injection", "aflibercept (Eylea)", "OD", "2 days ago")]
    assert [m["line"] for m in b["medicines"]] == ["latanoprost 0.005% OU at bedtime"] and b["allergies"] == ["sulfa"] and b["visit"] is None
    assert "beside" not in listed(c, desk, cid)                                    # the desk sees the call and its age, not the chart
    assert "beside" not in c.get("/calls?brief=true", headers=doc).json()[0]
    r = answer(c, doc, cid, "today", words="Do not use any drops before.")
    assert r.status_code == 201, r.text
    assert listed(c, doc, cid) is None and listed(c, desk, cid) is None
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Call the patient: come today" and t["urgent"] and t["due_on"] == str(dt.date.today())
    assert said in t["detail"] and "Do not use any drops before." in t["detail"] and "555-0142" in t["detail"]
    # nobody booked: it cannot be closed as done, or nobody would notice that the patient never came
    r = c.post(f"/tasks/{t['task_id']}/done", headers=desk, json={"resolution": "Patient told"})
    assert r.status_code == 409 and "no appointment" in r.json()["detail"]
    provider = c.get("/providers", headers=desk).json()[0]["user_id"]
    assert c.post("/appointments", headers=desk, json={"patient_id": pid, "provider_id": provider, "starts_at": soon(), "reason": "eye pain after injection"}).status_code == 201
    assert not [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]          # the doctor knows: the booking is no second call
    assert c.post(f"/tasks/{t['task_id']}/done", headers=desk, json={"resolution": "Patient told"}).status_code == 200
    for role in (desk, doc):
        k, = c.get(f"/patients/{pid}", headers=role).json()["calls"]                # all of it stays on the chart
        assert k["said"] == said and k["answers"][0]["answer"] == "today" and k["desk_said"] == "Patient told" and k["state"] == "answered"
    assert "calls" not in c.get(f"/patients/{pid}", headers=who["biller"]).json()


def test_who_may(env, who):
    c = env["client"]
    pid = new_patient(c, who["frontdesk"])
    body = lambda: {"call_id": str(uuid.uuid4()), "said": "eye hurts"}      # noqa: E731
    assert [c.post(f"/patients/{pid}/calls", headers=who[r], json=body()).status_code for r in ("technician", "admin", "provider", "biller")] == [201, 201, 403, 403]
    cid = call(c, who["frontdesk"], pid, "eye hurts")["call_id"]
    assert [answer(c, who[r], cid, "today").status_code for r in ("frontdesk", "technician", "admin", "biller")] == [403] * 4


def test_sent_twice_is_one_call(env, who):
    c, desk = env["client"], who["frontdesk"]
    pid = new_patient(c, desk)
    body = {"call_id": str(uuid.uuid4()), "said": "  Refill   latanoprost ", "phone": " 555-9999 "}
    a, b = (c.post(f"/patients/{pid}/calls", headers=desk, json=body) for _ in range(2))
    assert (a.status_code, b.status_code) == (201, 201) and a.json() == b.json() and a.json()["said"] == "Refill latanoprost"
    assert len(c.get(f"/patients/{pid}", headers=desk).json()["calls"]) == 1 and listed(c, desk, body["call_id"])["call_back"] == "555-9999"
    assert c.post(f"/patients/{pid}/calls", headers=desk, json={**body, "said": "eye hurts"}).status_code == 409
    for bad in ("", "  ", "x", "a" * 501, "a\0bcd"):
        assert c.post(f"/patients/{pid}/calls", headers=desk, json={"call_id": str(uuid.uuid4()), "said": bad}).status_code == 422


def test_the_desk_says_whether_it_can_wait(env, who):
    """Two buttons. Nothing pressed (an older page) = first. Words that are known to be bad count more than "Can wait"."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    waits = call(c, desk, pid, "Needs more drops", can_wait=True)
    eye = call(c, desk, pid, "Something about the left one")
    words = call(c, desk, pid, "new floaters", can_wait=True)
    assert (waits["urgent"], waits["words"], eye["urgent"], eye["words"], words["urgent"], words["words"]) == (False, [], True, [], True, ["floaters"])
    order = [x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]
    assert order == [eye["call_id"], words["call_id"], waits["call_id"]]
    assert c.post(f"/patients/{pid}/calls", headers=desk, json={"call_id": waits["call_id"], "said": "Needs more drops"}).status_code == 409      # the same call, now as urgent: say so, do not swallow it
    # a call that was answered "come today" an hour ago and not told yet stands behind one that nobody has answered
    answer(c, doc, eye["call_id"], "today")
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '61 minutes' WHERE call_id = %s RETURNING 1", eye["call_id"])
    order = [(x["call_id"], x["state"]) for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]
    assert order == [(words["call_id"], "waiting"), (eye["call_id"], "told"), (waits["call_id"], "waiting")]


def test_a_treatment_lately_stands_beside_the_call(env, who):
    c, desk = env["client"], who["frontdesk"]
    pid = new_patient(c, desk)
    check = lambda said: c.post(f"/patients/{pid}/calls/check", headers=desk, json={"said": said}).json()      # noqa: E731
    assert check("My eyelid twitches") == {"first": [], "treated": None} == check("   ")
    c.post(f"/patients/{pid}/treatments", headers=who["technician"], json={"name": "Cataract surgery", "eye": "OD", "done_on": str(dt.date.today() - dt.timedelta(days=10))})
    assert check("My eyelid twitches") == {"first": [], "treated": "treated 10 days ago"}
    assert call(c, desk, pid, "My eyelid twitches")["words"] == ["treated 10 days ago"]
    assert call(c, desk, pid, "wants the bill", can_wait=True)["words"] == []
    # so do the words of a booking
    provider = c.get("/providers", headers=desk).json()[0]["user_id"]
    c.post("/appointments", headers=desk, json={"patient_id": pid, "provider_id": provider, "starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=10)).isoformat(), "reason": "cloudy vision"})
    row = next(x for x in c.get("/calls", headers=who["provider"]).json() if x["patient_id"] == pid and x["appointment_id"])
    assert row["first"] and row["words"] == ["vision", "treated 10 days ago"]


def test_i_will_call_keeps_it_open(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "flashes since noon")["call_id"]
    first = answer(c, doc, cid, "callback").json()["answer_id"]
    row = listed(c, desk, cid)
    assert row["state"] == "callback" and not row["first"] and row["doctor"] and not desk_tasks(c, desk, pid)
    owner_rows(env, "UPDATE call_answers SET answered_at = now() - interval '61 minutes' WHERE call_id = %s RETURNING 1", cid)
    assert listed(c, doc, cid)["first"]                                            # an hour later it is news again
    assert answer(c, doc, cid, "spoke").status_code == 409                          # a page from before
    assert answer(c, doc, cid, "spoke", words="Old floater, no change. Knows what to watch for.", was=first).status_code == 201
    assert listed(c, doc, cid) is None and not desk_tasks(c, desk, pid)
    assert [a["answer"] for a in c.get(f"/patients/{pid}", headers=doc).json()["calls"][0]["answers"]] == ["callback", "spoke"]


def test_a_patient_nobody_reached_comes_back_to_the_doctor(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "sudden vision loss")["call_id"]
    answer(c, doc, cid, "today")
    assert listed(c, doc, cid) is None
    t, = desk_tasks(c, desk, pid)
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '61 minutes' WHERE task_id = %s RETURNING 1", t["task_id"])
    row = listed(c, doc, cid)
    assert row["state"] == "told" and row["first"]                                  # still nobody has told the patient
    assert c.post(f"/tasks/{t['task_id']}/done", headers=desk, json={"outcome": "not-done", "resolution": "called 3 times, no answer"}).status_code == 200
    row = listed(c, doc, cid)                                                       # the same call, asked again, with what the desk said
    assert row["state"] == "waiting" and row["first"] and row["answer"] == "again" and "no answer" in row["answer_words"] and not desk_tasks(c, doc, pid, "clinical")
    assert answer(c, doc, cid, "today", was=row["answer_id"]).status_code == 201
    t, = desk_tasks(c, desk, pid)
    # "try again later" is later today, and on the same list
    later = lambda days: c.post(f"/tasks/{t['task_id']}/done", headers=desk, json={"outcome": "waiting", "resolution": "left a message", "check_on": str(dt.date.today() + dt.timedelta(days=days))}).status_code      # noqa: E731
    assert later(1) == 422 and later(0) == 200
    assert len(desk_tasks(c, desk, pid)) == 1 and not desk_tasks(c, doc, pid, "clinical")
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '61 minutes' WHERE task_id = %s RETURNING 1", t["task_id"])
    assert listed(c, doc, cid)["state"] == "told"


@pytest.mark.parametrize("what,days,told", [("today", 1, True), ("week", 3, False), ("week", 9, True)])
def test_booked_later_than_asked(env, who, what, days, told):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye is a bit red")["call_id"]
    answer(c, doc, cid, what)
    c.post("/appointments", headers=desk, json={"patient_id": pid, "provider_id": c.get("/providers", headers=desk).json()[0]["user_id"], "starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).isoformat()})
    t, = desk_tasks(c, desk, pid)
    assert c.post(f"/tasks/{t['task_id']}/done", headers=desk, json={"resolution": "Patient told"}).status_code == 200
    row = listed(c, doc, cid)
    assert bool(row) is told and (not told or row["first"] == row["urgent"] and "Is that soon enough?" in row["answer_words"])
    if told:
        assert answer(c, doc, cid, "booked", was=row["answer_id"]).status_code == 201 and listed(c, doc, cid) is None and not desk_tasks(c, desk, pid)


def want(med):
    return {"med_id": med["med_id"], "line": med_list.label(med)}


def with_drops(c, desk):
    pid = new_patient(c, desk)
    return pid, c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()


def _book(c, heads, pid, at, reason=None):
    return c.post("/appointments?confirm_second=true", headers=heads, json={"patient_id": pid, "provider_id": c.get("/providers", headers=heads).json()[0]["user_id"], "starts_at": at, "reason": reason}).json()


def titled(c, heads, pid, title, kind="call"):
    return next(t for t in desk_tasks(c, heads, pid, kind) if t["title"].startswith(title))


def _close(c, heads, t, **more):
    return c.post(f"/tasks/{t['task_id']}/done", headers=heads, json={"resolution": "Patient told", **more}).status_code


def test_come_today_needs_a_booking_that_is_still_ahead(env, who):
    """Not the visit of this morning, not a booking nobody came to, not one the patient left."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    morning = _book(c, desk, pid, soon(0))
    eid = c.post(f"/appointments/{morning['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now(), created_at = now() - interval '3 hours' WHERE encounter_id = %s RETURNING 1", eid)
    cid = call(c, desk, pid, "left the office this morning, now sudden vision loss")["call_id"]
    answer(c, doc, cid, "today")
    t, = desk_tasks(c, desk, pid)
    assert _close(c, desk, t) == 409
    old = _book(c, desk, pid, soon(1))
    owner_rows(env, "UPDATE appointments SET starts_at = now() - interval '2 hours' WHERE appointment_id = %s RETURNING 1", old["appointment_id"])
    assert _close(c, desk, t) == 409
    assert c.post(f"/appointments/{old['appointment_id']}/status", headers=desk, json={"status": "no-show"}).status_code == 200
    assert listed(c, doc, cid) is None and len(desk_tasks(c, desk, pid)) == 1          # the desk is still at it: not asked again yet
    here = _book(c, desk, pid, soon(0))
    assert c.post(f"/appointments/{here['appointment_id']}/check-in", headers=desk).status_code == 200
    assert c.post(f"/appointments/{here['appointment_id']}/status", headers=desk, json={"status": "left"}).status_code == 200
    assert _close(c, desk, t) == 409
    _book(c, desk, pid, soon(0.1))
    assert _close(c, desk, t) == 200 and listed(c, doc, cid) is None


@pytest.mark.parametrize("what", ["today", "booked"])
@pytest.mark.parametrize("end", ["no-show", "cancelled", "left", "move"])
def test_the_booking_an_answer_rested_on_is_over(env, who, what, end):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a = _book(c, desk, pid, soon(0.2), "sudden loss of vision")
    cid = next(x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
    assert answer(c, doc, cid, what).status_code == 201
    if what == "today":
        t, = desk_tasks(c, desk, pid)
        assert _close(c, desk, t) == 200
    assert listed(c, doc, cid) is None
    if end == "move":
        assert c.post(f"/appointments/{a['appointment_id']}/move", headers=desk, json={"starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=60)).isoformat()}).status_code == 200
    else:
        if end == "left":
            c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk)
        assert c.post(f"/appointments/{a['appointment_id']}/status", headers=desk, json={"status": end}).status_code == 200
    row = listed(c, doc, cid)
    assert row["first"] and row["answer"] == "again" and {"no-show": "did not come", "cancelled": "Cancelled", "left": "left without", "move": "was moved"}[end] in row["answer_words"]


def test_another_booking_as_early_is_enough(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a, _ = _book(c, desk, pid, soon(2), "sudden loss of vision"), _book(c, desk, pid, soon(1))
    cid = next(x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
    answer(c, doc, cid, "booked")
    c.post(f"/appointments/{a['appointment_id']}/status", headers=desk, json={"status": "cancelled"})
    assert listed(c, doc, cid) is None


def test_told_an_hour_ago_but_the_patient_is_here(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "sudden vision loss")["call_id"]
    answer(c, doc, cid, "today")
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '61 minutes' WHERE call_id = %s RETURNING 1", cid)
    assert listed(c, doc, cid)["state"] == "told"
    _book(c, desk, pid, soon(0.2))
    assert listed(c, doc, cid) is None


def test_answered_again(env, who):
    """A new answer replaces what the desk was to say. The refill stands until the doctor takes it back."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med = with_drops(c, desk)
    cid = call(c, desk, pid, "eye red, out of drops")["call_id"]
    one = answer(c, doc, cid, "refill", refills=[want(med)]).json()
    assert one["ordered"] == [{"med_id": med["med_id"], "line": med_list.label(med), "sent": False}]
    two = answer(c, doc, cid, "today", was=one["answer_id"]).json()
    assert len(desk_tasks(c, tech, pid, "rx")) == 1 and two["ordered"] == one["ordered"]
    today, news = titled(c, desk, pid, "Call the patient: come today"), titled(c, desk, pid, "Tell the patient: the refill is ordered")
    assert "Refill ordered: timolol" in news["detail"] and "earlier answer" not in today["detail"]      # nobody had told them
    # the page of the desk was from before: it says so
    three = answer(c, doc, cid, "week", was=two["answer_id"]).json()
    r = c.post(f"/tasks/{today['task_id']}/done", headers=desk, json={"resolution": "Patient told"})
    assert r.status_code == 409 and "not the answer any more" in r.json()["detail"]
    assert answer(c, doc, cid, "spoke", was=three["answer_id"]).status_code == 201
    assert not desk_tasks(c, desk, pid) and len(desk_tasks(c, tech, pid, "rx")) == 1      # the doctor has told them


def test_booking_is_fine_after_the_patient_was_told_to_come(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye itches")["call_id"]
    one = answer(c, doc, cid, "today").json()
    _book(c, desk, pid, soon(0.2))
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 200
    assert answer(c, doc, cid, "booked", was=one["answer_id"]).status_code == 201
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: keep the booking as it is" and not t["urgent"] and "earlier answer" in t["detail"]


def test_a_refill_stands_until_it_is_taken_back(env, who):
    """Not reached, asked again, answered again: the drops still come. Only the doctor's own press takes them back."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med = with_drops(c, desk)
    cid = call(c, desk, pid, "eye itches, out of drops")["call_id"]
    answer(c, doc, cid, "week", refills=[want(med)])
    assert _close(c, desk, titled(c, desk, pid, "Call the patient"), outcome="not-done", resolution="no answer") == 200
    row = listed(c, doc, cid)
    assert row["answer"] == "again" and row["ordered"][0]["med_id"] == med["med_id"]
    last = answer(c, doc, cid, "callback", was=row["answer_id"]).json()["answer_id"]
    assert len(desk_tasks(c, tech, pid, "rx")) == 1 and [t["title"] for t in desk_tasks(c, desk, pid)] == ["Tell the patient: the refill is ordered"]
    back = lambda: c.post(f"/calls/{cid}/refills/{med['med_id']}/take-back", headers=doc)      # noqa: E731
    assert c.post(f"/calls/{cid}/refills/{med['med_id']}/take-back", headers=desk).status_code == 403
    assert back().json()["ordered"] == [] and not desk_tasks(c, tech, pid, "rx")
    t, = desk_tasks(c, desk, pid)      # they called because they are out of drops: nobody else would tell them
    assert t["title"] == "Tell the patient: the refill does not come" and "was told that it is ordered" not in t["detail"]
    assert back().status_code == 200 and listed(c, doc, cid)["answer_id"] == last


def test_a_patient_who_was_told_hears_that_the_refill_does_not_come(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med = with_drops(c, desk)
    cid = call(c, desk, pid, "out of drops", can_wait=True)["call_id"]
    one = answer(c, doc, cid, "refill", refills=[want(med)]).json()
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 200
    c.post(f"/calls/{cid}/refills/{med['med_id']}/take-back", headers=doc)
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill does not come" and "taken it back" in t["detail"] and "was told that it is ordered" in t["detail"] and t["urgent"]
    two = answer(c, doc, cid, "line", was=one["answer_id"], words="Use the other drops.").json()
    assert [t["title"] for t in desk_tasks(c, desk, pid)].count("Tell the patient: the refill does not come") == 1      # another answer does not swallow it
    answer(c, doc, cid, "refill", was=two["answer_id"], refills=[want(med)])
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill is ordered" and len(desk_tasks(c, tech, pid, "rx")) == 1


@pytest.mark.parametrize("told", [False, True])
@pytest.mark.parametrize("how", ["stopped", "not-done"])
def test_every_end_of_a_refill_reaches_the_front_desk(env, who, how, told):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med = with_drops(c, desk)
    two = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"}).json()
    answer(c, doc, call(c, desk, pid, "out of drops")["call_id"], "refill", refills=[want(med), want(two)])
    if told:
        _close(c, desk, desk_tasks(c, desk, pid)[0])
    if how == "stopped":
        assert c.post(f"/medications/{med['med_id']}/stop", headers=doc, json={"reason": "asthma"}).status_code == 200
    else:
        rx = next(t for t in desk_tasks(c, tech, pid, "rx") if "timolol" in t["title"])
        assert _close(c, tech, rx, outcome="not-done", resolution="pharmacy says too early") == 200
        assert any("Not done: Refill" in t["title"] for t in desk_tasks(c, doc, pid, "clinical"))
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == ("Tell the patient: the refill does not come" if told else "Tell the patient: one refill does not come")
    assert "The refill of timolol 0.5% OU twice a day does not come" in t["detail"] and "Refill ordered: timolol" not in t["detail"]
    assert told or "Refill ordered: latanoprost" in t["detail"]


def test_one_order_for_two_calls(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med = with_drops(c, desk)
    a, b = (call(c, desk, pid, x, can_wait=True)["call_id"] for x in ("out of drops", "called again about the drops"))
    answer(c, doc, a, "refill", refills=[want(med)])
    assert listed(c, doc, b)["ordered"][0]["line"] == med_list.label(med)
    answer(c, doc, b, "refill", refills=[want(med)])
    rx, = desk_tasks(c, tech, pid, "rx")
    _close(c, tech, rx, resolution="called in")
    third = call(c, desk, pid, "lost the bottle", can_wait=True)["call_id"]
    assert listed(c, doc, third)["ordered"] == []
    answer(c, doc, third, "refill", refills=[want(med)])
    assert len(desk_tasks(c, tech, pid, "rx")) == 1      # a new bottle


@pytest.mark.parametrize("change", ["directions", "one eye"])
def test_a_visit_changes_the_drops_that_were_being_refilled(env, who, change):
    """The desk must not say that nothing comes, and the eye that goes on needs its drops."""
    from app import med_list as ml
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med = with_drops(c, desk)
    answer(c, doc, call(c, desk, pid, "out of drops", can_wait=True)["call_id"], "refill", refills=[want(med)])
    row = owner_rows(env, "SELECT m.*, (SELECT user_id FROM users WHERE role = 'provider' AND clinic_id = m.clinic_id LIMIT 1) AS doctor FROM medications m WHERE med_id = %s", med["med_id"])[0]
    from app import db
    from app.main import _task
    user = {"sub": str(row["doctor"]), "clinic": str(row["clinic_id"]), "role": "provider"}
    with db.scoped(user["clinic"], user["sub"]) as conn:
        plan = [{"old": row, "line": {"name": row["name"], "eye": "OU", "sig": "once a day"}}] if change == "directions" else []
        ml.apply(conn, user, pid, None, plan, [] if plan else [(row, "OD")], lambda line: "not-sent", lambda kind, title, eye, role, detail: _task(conn, pid, None, kind, title, eye, role, detail=detail))
    t, = desk_tasks(c, desk, pid)
    comes = "timolol 0.5% OU once a day" if plan else "timolol 0.5% OS twice a day"
    assert t["title"] == "Tell the patient: the prescription has changed" and f"Instead comes: {comes}" in t["detail"]
    assert [x["title"] for x in desk_tasks(c, tech, pid, "rx")] == [f"Prescription not sent electronically: {comes}"]


@pytest.mark.parametrize("mine", [True, False])
def test_a_correction_after_a_lost_reply(env, who, mine):
    """The page got no reply, the doctor changes the answer: the first one had arrived. Anybody else's answer in between still counts."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid, lost = call(c, desk, pid, "eye itches")["call_id"], str(uuid.uuid4())
    answer(c, doc, cid, "week", answer_id=lost if mine else str(uuid.uuid4()))
    r = answer(c, doc, cid, "today", lost=[str(uuid.uuid4()), lost])
    assert r.status_code == (201 if mine else 409) and (mine or "You have answered this call meanwhile in another window" in r.json()["detail"])


def test_one_answer_id_for_two_calls(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, aid = new_patient(c, desk), str(uuid.uuid4())
    a, b = (call(c, desk, pid, "eye itches")["call_id"] for _ in range(2))
    assert [answer(c, doc, x, "today", answer_id=aid).status_code for x in (a, b)] == [201, 409]


def test_the_same_press_twice_is_one_answer(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid, aid = call(c, desk, pid, "eye pain")["call_id"], str(uuid.uuid4())
    assert [answer(c, doc, cid, "today", answer_id=aid).status_code for _ in range(2)] == [201, 201]      # sent again after a lost answer
    assert len(desk_tasks(c, desk, pid)) == 1


@pytest.mark.parametrize("state", ["open", "held", "done"])
def test_a_refill_ordered_again_or_not_wanted_any_more(env, who, state):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med = with_drops(c, desk)
    cid = call(c, desk, pid, "out of drops")["call_id"]
    last = answer(c, doc, cid, "refill", refills=[want(med)]).json()["answer_id"]
    rx = lambda: desk_tasks(c, tech, pid, "rx")      # noqa: E731
    if state == "held":
        assert _close(c, tech, rx()[0], outcome="waiting", check_on=str(dt.date.today() + dt.timedelta(days=2))) == 200
    if state == "done":
        assert _close(c, tech, rx()[0], resolution="called in, CVS") == 200
    last = answer(c, doc, cid, "week", was=last, refills=[want(med)]).json()["answer_id"]
    assert len(rx()) == (state != "done")      # one order, not two
    assert c.post(f"/calls/{cid}/refills/{med['med_id']}/take-back", headers=doc).json()["ordered"] == []
    # open: gone. On hold it may be at the pharmacy, closed it is there: that is a task of its own, never undone by a new order
    assert [t["title"][:36] for t in rx()] == ([] if state == "open" else ["Tell the pharmacy it is not wanted: "])
    r = answer(c, doc, cid, "refill", was=last, refills=[want(med)]).json()
    new = titled(c, tech, pid, "Refill", "rx")
    assert len(rx()) == (1 if state == "open" else 2) and ("still to be cancelled at the pharmacy. This one is wanted" in new["detail"]) is (state != "open")
    assert [x["sent"] for x in r["ordered"]] == [False]


def test_a_stopped_line_whose_refill_was_ordered(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    for sent in (False, True):
        pid = new_patient(c, desk)
        med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
        cid = call(c, desk, pid, "out of drops")["call_id"]
        answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": med_list.label(med)}])
        if sent:
            _close(c, tech, desk_tasks(c, tech, pid, "rx")[0], resolution="called in, CVS")
        assert c.post(f"/medications/{med['med_id']}/stop", headers=doc, json={"reason": "asthma attack"}).status_code == 200
        assert [t["title"][:36] for t in desk_tasks(c, tech, pid, "rx")] == (["Tell the pharmacy it is not wanted: "] if sent else [])
        if not sent:
            t, = desk_tasks(c, desk, pid)
            assert t["title"] == "Tell the patient: the refill does not come" and "the medicine was stopped" in t["detail"] and "asthma" not in t["detail"]


def test_what_the_patient_says_counts_in_the_drug_check(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
    cid = call(c, desk, pid, "Refill timolol. I was diagnosed with asthma last month.")["call_id"]
    assert [a["severity"] for a in listed(c, doc, cid)["beside"]["medicines"][0]["alerts"]] == ["stop"]
    assert answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": med_list.label(med)}]).status_code == 409

# ---------- refills ----------

def test_a_refill_is_the_line_on_the_list(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"}).json()
    cid = call(c, desk, pid, "I need more of my drops", can_wait=True)["call_id"]
    line = listed(c, doc, cid)["beside"]["medicines"][0]["line"]
    assert answer(c, doc, cid, "refill").status_code == 422
    assert answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": "latanoprost 0.005% OD at bedtime"}]).status_code == 409
    assert answer(c, doc, cid, "refill", refills=[{"med_id": str(uuid.uuid4()), "line": line}]).status_code == 409
    assert not c.get(f"/patients/{pid}", headers=doc).json()["calls"][0]["answers"]
    assert answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": line}]).status_code == 201
    rx, = desk_tasks(c, tech, pid, "rx")
    assert rx["title"] == "Refill not sent electronically: latanoprost 0.005% OU at bedtime" and "REFILL ordered by" in rx["detail"]
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill is ordered" and line in t["detail"] and not t["urgent"]
    assert [m["name"] for m in c.get(f"/patients/{pid}", headers=doc).json()["medications"]] == ["latanoprost 0.005%"]       # the list itself does not change
    # the line is stopped before anybody called it in: it must not go out
    assert c.post(f"/medications/{med['med_id']}/stop", headers=doc, json={"reason": "switched"}).status_code == 200
    assert not desk_tasks(c, tech, pid, "rx")


def test_a_refill_is_checked_like_every_prescription(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
    cid = call(c, desk, pid, "refill timolol")["call_id"]
    line = med_list.label(med)
    assert not [a for a in listed(c, doc, cid)["beside"]["medicines"][0]["alerts"] if a["severity"] == "stop"]
    c.post(f"/patients/{pid}/problems", headers=tech, json={"description": "Asthma", "code": "J45.909"})          # after the screen was drawn
    r = answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": line}])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "drug_alert" and "Asthma" in r.json()["detail"]["message"]
    assert not desk_tasks(c, tech, pid, "rx")
    shown = [a["message"] for a in listed(c, doc, cid)["beside"]["medicines"][0]["alerts"] if a["severity"] == "stop"]
    assert shown == r.json()["detail"]["alerts"]
    assert answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": line, "despite": shown}]).status_code == 201
    rx, = desk_tasks(c, tech, pid, "rx")
    assert "Ordered in spite of: " + shown[0] in rx["detail"]
    assert "Asthma" not in str(c.get(f"/patients/{pid}", headers=desk).json()["calls"])      # the front desk does not see diseases
    _close(c, desk, desk_tasks(c, desk, pid)[0], outcome="not-done")
    assert "Asthma" not in str(listed(c, desk, cid)) and listed(c, desk, cid)["ordered"]


def test_come_this_week_and_the_refill_until_then(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"}).json()
    cid = call(c, desk, pid, "out of drops")["call_id"]
    assert answer(c, doc, cid, "week", refills=[{"med_id": med["med_id"], "line": med_list.label(med)}]).status_code == 201
    assert len(desk_tasks(c, who["technician"], pid, "rx")) == 1 and "Refill ordered: latanoprost" in titled(c, desk, pid, "Tell the patient: the refill")["detail"] and "tell them both in one call" in titled(c, desk, pid, "Call the patient")["detail"]


# ---------- bookings ----------

def test_a_worrying_reason_reaches_the_doctor(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    provider = c.get("/providers", headers=desk).json()[0]["user_id"]
    pid = new_patient(c, desk)
    book = lambda heads, reason, days: c.post("/appointments?confirm_second=true", headers=heads, json={"patient_id": pid, "provider_id": provider, "starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).isoformat(), "reason": reason})      # noqa: E731
    mine = lambda: [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]      # noqa: E731
    assert book(desk, "glaucoma follow-up", 30).status_code == 201 and not mine()
    assert book(doc, "sudden loss of vision", 1).status_code == 201 and not mine()          # the doctor booked it: they know
    a = book(desk, "sudden loss of vision", 3).json()
    row, = mine()
    assert row["first"] and row["said"] == "sudden loss of vision" and row["starts_at"][:10] == a["starts_at"][:10] and row["booking"] == "scheduled"
    book(desk, "sudden loss of vision", 4)
    assert len(mine()) == 1                                                        # the same words again are not a second call
    book(desk, "chemical in eye", 4)
    assert len(mine()) == 2                                                        # other words are
    assert answer(c, doc, row["call_id"], "booked").status_code == 201 and not desk_tasks(c, desk, pid)
    other, = mine()
    c.post(f"/appointments/{other['appointment_id']}/status", headers=desk, json={"status": "cancelled"})
    rows = {x["call_id"]: x for x in mine()}
    assert rows[other["call_id"]]["booking"] == "cancelled"                        # cancelled is no answer
    for x in owner_rows(env, "SELECT appointment_id FROM appointments WHERE patient_id = %s AND status = 'scheduled'", pid):
        c.post(f"/appointments/{x['appointment_id']}/status", headers=desk, json={"status": "cancelled"})
    assert answer(c, doc, other["call_id"], "booked").status_code == 409


def test_a_call_from_a_booking_is_over_with_its_signed_visit(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a = c.post("/appointments", headers=desk, json={"patient_id": pid, "provider_id": c.get("/providers", headers=desk).json()[0]["user_id"], "starts_at": soon(), "reason": "new floaters"}).json()
    cid = next(x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    assert listed(c, doc, cid) is None                                             # here: the visit has its own place on the lists
    assert listed_any(c, doc, pid)["state"] == "answered" and not listed_any(c, doc, pid)["seen_at_visit"]
    mark = lambda status: c.post(f"/appointments/{a['appointment_id']}/status", headers=desk, json={"status": status}).status_code      # noqa: E731
    assert mark("left") == 200 and listed(c, doc, cid)["first"]                    # gone unseen: nobody has answered them
    assert mark("checked-in") == 200 and listed(c, doc, cid) is None
    assert c.post(f"/encounters/{eid}/cancel", headers=doc, json={"reason": "wrong patient"}).status_code == 200 and listed(c, doc, cid)["first"]
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    assert listed(c, doc, cid) is None
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    assert listed(c, doc, cid) is None and c.get(f"/patients/{pid}", headers=doc).json()["calls"][0]["state"] == "answered"


def _reason(c, heads, pid, reason, days=0.0, **more):
    """Booked from the form of the schedule."""
    at = soon(1) if not days else (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).isoformat()
    return c.post("/appointments?confirm_second=true", headers=heads, json={"patient_id": pid, "provider_id": c.get("/providers", headers=heads).json()[0]["user_id"], "starts_at": at, "reason": reason, **more})


def test_what_is_asked_anew_during_or_after_the_visit_is_not_covered_by_it(env, who):
    """The visit answers the words of the booking. That the desk could not tell a refill afterwards is new: the doctors see it."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    for signed in (False, True):
        pid, med = with_drops(c, desk)
        a = _reason(c, desk, pid, "new floaters").json()
        cid = next(x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
        assert answer(c, doc, cid, "refill", refills=[want(med)]).status_code == 201
        eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
        if signed:
            owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
        assert listed(c, doc, cid) is None
        assert _close(c, desk, desk_tasks(c, desk, pid)[0], outcome="not-done", resolution="nobody answers") == 200
        x = listed(c, doc, cid)
        assert x["state"] == "waiting" and x["answer"] == "again" and "nobody answers" in x["answer_words"]
        assert answer(c, doc, cid, "spoke", was=x["answer_id"]).status_code == 201 and listed(c, doc, cid) is None


def test_i_will_call_keeps_what_was_asked_anew_open(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med = with_drops(c, desk)
    a = _reason(c, desk, pid, "new floaters").json()
    cid = next(x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
    answer(c, doc, cid, "refill", refills=[want(med)])
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    assert _close(c, desk, desk_tasks(c, desk, pid)[0], outcome="not-done", resolution="nobody answers") == 200
    assert answer(c, doc, cid, "callback", was=listed(c, doc, cid)["answer_id"]).status_code == 201
    assert listed(c, doc, cid)["state"] == "callback"
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    assert listed(c, doc, cid)["state"] == "callback"                              # the signature does not answer it either


@pytest.mark.parametrize("ago,begun,back", [("50 minutes", False, False), ("70 minutes", False, True), ("70 minutes", True, False), ("1 day", True, True)])
def test_who_went_home_unseen_comes_back_without_a_press(env, who, ago, begun, back):
    """Nobody pressed "Left": after an hour without a beginning, or the next day, the call stands on the lists again, below who is on the phone."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "sudden loss of vision left eye").json()
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    owner_rows(env, "UPDATE encounters SET created_at = created_at - %s::interval, date_of_service = date_of_service - (%s = '1 day')::int, status = CASE WHEN %s THEN 'in-progress' ELSE status END WHERE encounter_id = %s RETURNING 1", ago, ago, begun, eid)
    x = listed_any(c, doc, pid)
    assert (x["state"] == "waiting") is back and x["first"] is back


def test_a_call_nobody_sees_swallows_no_later_booking(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "eye pain").json()
    assert a["called"] is True
    c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk)
    assert _reason(c, desk, pid, "eye pain, getting worse", 4).json()["called"] is True      # went home, and phones again
    assert [x["said"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid] == ["eye pain, getting worse"]
    assert _reason(c, desk, pid, "eye pain", 5).json()["called"] is False                    # that one stands on the lists


def test_checked_in_to_an_open_visit_keeps_both_reasons(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, me = new_patient(c, desk), c.get("/providers", headers=desk).json()[0]["user_id"]
    a = _reason(c, desk, pid, "sudden loss of vision left eye").json()
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid, "provider_id": me, "chief_complaint": "glasses check"}).json()["encounter_id"]
    assert c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["joined"]
    assert owner_rows(env, "SELECT chief_complaint AS x FROM encounters WHERE encounter_id = %s", eid)[0]["x"] == "glasses check; booked for: sudden loss of vision left eye"


def test_whoever_is_on_the_phone_comes_first(env, who):
    """Before patients with a booking today and before those who have come in since; a booking on a later day, or one that was cancelled, is no better than a call."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    today, later, gone, here = (new_patient(c, desk) for _ in range(4))
    _reason(c, desk, today, "new floaters")
    _reason(c, desk, later, "new floaters", 3)
    x = _reason(c, desk, gone, "new floaters").json()
    c.post(f"/appointments/{x['appointment_id']}/status", headers=desk, json={"status": "cancelled"})
    call(c, desk, here, "eye pain")
    c.post("/encounters", headers=doc, json={"patient_id": here})
    phone = new_patient(c, desk)
    call(c, desk, phone, "half of what I see is gone on the side of my nose")
    names = {today: "today", later: "later", gone: "gone", here: "here", phone: "phone"}
    rows = [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] in names]
    assert [names[x["patient_id"]] for x in rows] == ["later", "gone", "phone", "today", "here"] and all(x["first"] for x in rows)
    assert [x["came"] for x in rows] == [False] * 4 + [True]
    call(c, desk, here, "home again, the pain is worse")                           # called after they came: on the phone like everybody else
    assert [x["came"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == here] == [False, True]


@pytest.mark.parametrize("reason,ask", [("half of what I see is gone on the side of my nose", True), ("something in the way when I look left", True), ("right eye", True), ("right eye 2 days", True), ("new patient", False), ("cannot check my drops", True), ("glaucoma", False),
                                        ("glaucoma follow-up", False), ("Eylea injection OD", False), ("annual eye exam, diabetic", False), ("corneal ulcer f/u", False), ("OCT and VF 24-2", False), ("6 mo pressure check", False), ("post op day 1", False), ("check right eye", True), ("Eylea 2 days, check", True), ("new cataract left eye", True), ("", False)])
def test_a_reason_nobody_has_a_word_for_is_asked_about(env, who, reason, ask):
    c, desk = env["client"], who["frontdesk"]
    r = c.post(f"/patients/{new_patient(c, desk)}/calls/check", headers=desk, json={"said": reason, "booked": True}).json()
    assert (r["first"], r["ask"]) == ([], ask)


def test_no_urgent_sentence_counts_as_an_ordinary_reason():
    """What the known words miss is asked about, all of it: these are the reviewers' urgent calls, typed as the reason of a booking."""
    missed = [x for k in ("first", "natural", "third", "swallowed", "booking_first") for x in SENTENCES[k] if not call_words.worrying(x, booked=True)]
    assert len(missed) > 400 and [x for x in missed if call_words.ordinary(x)] == []
    assert sum(call_words.ordinary(x) for x in SENTENCES["booking_routine"]) >= 83      # of 152: the rest costs a look, no press more
    # a third reviewer's reasons: complaints, terse ones made of our own words only, and errands
    silent = lambda k: [x for x in SENTENCES[k] if not call_words.worrying(x, booked=True) and call_words.ordinary(x)]      # noqa: E731
    assert silent("booking_complaints") == [] and len(silent("booking_terse")) <= 3 and len(silent("booking_errands")) >= 162      # of 208, 104, 194
    assert not call_words.ordinary("Eylea injection OD", treated=True) and call_words.ordinary("post op day 1", treated=True)


@pytest.mark.parametrize("text", ["eye exam " * 55 + "x", "new glasses " * 40, "3 " * 250, "a scan " * 70, "dr. " * 120])
def test_a_long_reason_is_quick(text):
    t = time.perf_counter()
    call_words.ordinary(text[:500])
    assert time.perf_counter() - t < 0.1


def test_eye_problem_pressed_beside_a_booking(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, words = new_patient(c, desk), "half of what I see is gone"
    mine = lambda: [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]      # noqa: E731
    assert _reason(c, desk, pid, words).status_code == 201 and not mine()          # "Can wait"
    call(c, desk, pid, "left eye pain")
    assert _reason(c, desk, pid, words, eye_problem=True).status_code == 201
    new = next(x for x in mine() if x["said"] == words)                            # the call that waits already says something else
    assert new["first"] and new["words"] == [] and new["booking"] == "scheduled"
    _reason(c, desk, pid, words.upper(), 2, eye_problem=True)
    assert len(mine()) == 2                                                        # the same sentence is no news
    _reason(c, desk, pid, None, eye_problem=True), _reason(c, desk, pid, "  ", eye_problem=True)
    assert len(mine()) == 2


@pytest.mark.parametrize("what,days,asked", [("today", 0, False), ("today", 1, True), ("week", 0, False), ("week", 5, False), ("week", 12, True)])
def test_booking_from_the_task_ends_it(env, who, what, days, asked):
    """The patient was told on the phone. Later than the doctor asked: the doctors are asked whether that is soon enough."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "half of what I see is gone")["call_id"]
    answer(c, doc, cid, what)
    t, = desk_tasks(c, desk, pid)
    r = _reason(c, desk, pid, "half of what I see is gone", days, call_task=t["task_id"])
    assert r.status_code == 201 and r.json()["late"] is asked and not desk_tasks(c, desk, pid)
    rows = [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]
    assert [(x["call_id"], x["answer"]) for x in rows] == ([(cid, "again")] if asked else [])      # and never a second call
    done, = owner_rows(env, "SELECT status, resolution FROM tasks WHERE task_id = %s", t["task_id"])
    assert done["status"] == "done" and done["resolution"].startswith("Booked on the phone for ")
    c.post(f"/appointments/{r.json()['appointment_id']}/status", headers=desk, json={"status": "cancelled"})
    assert listed(c, doc, cid)["answer"] == "again"                                # the booking is over: asked again, as before


def test_booking_from_a_task_that_is_over_books_nothing(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, other = new_patient(c, desk), new_patient(c, desk)
    cid = call(c, desk, pid, "eye pain")["call_id"]
    one = answer(c, doc, cid, "today").json()
    t, = desk_tasks(c, desk, pid)
    count = lambda: len(owner_rows(env, "SELECT 1 FROM appointments WHERE patient_id = ANY(%s)", [pid, other]))      # noqa: E731
    assert _reason(c, desk, other, "eye pain", call_task=t["task_id"]).status_code == 409      # another patient's
    assert _reason(c, who["technician"], pid, "eye pain", call_task=t["task_id"]).status_code == 409      # not theirs
    late = c.post("/appointments", headers=desk, json={"patient_id": pid, "provider_id": c.get("/providers", headers=desk).json()[0]["user_id"], "starts_at": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=40)).isoformat(), "call_task": t["task_id"]})
    assert late.status_code == 409 and "time has passed" in late.json()["detail"]
    answer(c, doc, cid, "line", was=one["answer_id"], words="Stop the drops, keep Thursday.")
    r = _reason(c, desk, pid, "eye pain", call_task=t["task_id"])
    assert r.status_code == 409 and "Nothing was booked. This is not the answer any more" in r.json()["detail"] and count() == 0


def test_what_is_new_in_the_reason_reaches_the_doctor(env, who):
    """Booked from the task, and the desk typed something else into the reason."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    answer(c, doc, call(c, desk, pid, "left eye pain")["call_id"], "today")
    assert _reason(c, desk, pid, "right eye pain since noon", call_task=desk_tasks(c, desk, pid)[0]["task_id"]).status_code == 201
    assert [x["said"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid] == ["right eye pain since noon"]
    for more, eye, news in (("left eye: half of what I see is gone now", True, True), ("left eye pain, now cannot see at all, vomiting", False, True), ("left eye pain, bad", False, False)):
        pid = new_patient(c, desk)
        answer(c, doc, call(c, desk, pid, "left eye pain")["call_id"], "today")
        r = _reason(c, desk, pid, more, call_task=desk_tasks(c, desk, pid)[0]["task_id"], eye_problem=eye)
        assert r.status_code == 201 and r.json()["called"] is news                 # the page says what the server did
        assert [x["said"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid] == [more] * news


def test_the_same_worry_after_a_signed_visit_is_news(env, who):
    """The call of the first booking had no answer; it was over with the visit."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a = _book(c, desk, pid, soon(0), "new floaters")
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    assert listed_any(c, doc, pid)["state"] == "answered"
    _book(c, desk, pid, soon(2), "new floaters")
    assert [x["said"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid] == ["new floaters"]


@pytest.mark.parametrize("before", ["seen", "answered", "waiting"])
def test_the_same_complaint_again(env, who, before):
    """Known only while it is on the list, or answered with "come" and the patient has not been here since."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye pain and red")["call_id"]
    if before != "waiting":
        answer(c, doc, cid, "week")
    if before == "seen":
        a = _book(c, desk, pid, soon(0))
        eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
        owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    mine = lambda: [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]      # noqa: E731
    n = len(mine())
    _book(c, desk, pid, (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=14)).isoformat(), "eye pain and red")
    assert len(mine()) - n == (before == "seen")
    _book(c, desk, pid, (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=14)).isoformat(), "eye pain and red, getting worse")
    assert len(mine()) - n == {"seen": 1, "answered": 1, "waiting": 0}[before]


def test_only_the_same_complaint_is_known(env, who):
    """A refill call that waits, or a call about the other eye, must not swallow "can't see" typed into a booking."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    mine = lambda pid: len([x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid])      # noqa: E731
    at = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=14)).isoformat()
    for said, more, reason, new in (("needs drops", {"can_wait": True}, "ER f/u, getting worse", True), ("eye problem of some sort", {}, "urgent, scared", True), ("left eye pain", {}, "right eye pain", True),
                                    ("eye pain", {}, "right eye pain", False), ("left eye pain", {}, "left eye pain, worse", False)):
        pid = new_patient(c, desk)
        call(c, desk, pid, said, **more)
        _book(c, desk, pid, at, reason)
        assert mine(pid) == 1 + new, (said, reason)


def test_the_visit_of_the_morning_is_not_the_answer(env, who):
    """Not signed yet, but the patient had left when they called: come today needs a booking of its own."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    morning = _book(c, desk, pid, soon(0))
    c.post(f"/appointments/{morning['appointment_id']}/check-in", headers=desk)
    cid = call(c, desk, pid, "home again, sudden vision loss")["call_id"]
    answer(c, doc, cid, "today")
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 409
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "sudden vision loss")["call_id"]                          # called from the car, walked in, answered then
    here = _book(c, desk, pid, soon(0))
    c.post(f"/appointments/{here['appointment_id']}/check-in", headers=desk)
    answer(c, doc, cid, "today")
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 200


def test_a_cancelled_walk_in_visit_brings_the_call_back(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "sudden vision loss")["call_id"]
    answer(c, doc, cid, "today")
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 200 and listed(c, doc, cid) is None
    r = c.post(f"/encounters/{eid}/cancel", headers=doc, json={"reason": "opened for the wrong patient"})
    assert r.status_code == 200, r.text
    row = listed(c, doc, cid)
    assert row["answer"] == "again" and "was cancelled: opened for the wrong patient" in row["answer_words"]


def test_a_visit_before_the_answer_does_not_hide_a_missed_booking(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye itches")["call_id"]
    a = _book(c, desk, pid, soon(0))
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    answer(c, doc, cid, "week")
    b = _book(c, desk, pid, soon(0.5))
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 200
    c.post(f"/appointments/{b['appointment_id']}/status", headers=desk, json={"status": "cancelled"})
    assert listed(c, doc, cid)["answer"] == "again"


def test_a_quiet_task_of_the_desk_does_not_hide_a_cancelled_booking(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye itches")["call_id"]
    one = answer(c, doc, cid, "today").json()
    a = _book(c, desk, pid, soon(0.2))
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    answer(c, doc, cid, "booked", was=one["answer_id"])
    assert len(desk_tasks(c, desk, pid)) == 1
    c.post(f"/appointments/{a['appointment_id']}/status", headers=desk, json={"status": "cancelled"})
    assert listed(c, doc, cid)["answer"] == "again" and not desk_tasks(c, desk, pid)


def test_a_booking_far_away_is_not_come_today(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "sudden vision loss")["call_id"]
    answer(c, doc, cid, "today")
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '61 minutes' WHERE call_id = %s RETURNING 1", cid)
    _book(c, desk, pid, (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=30)).isoformat())
    assert listed(c, doc, cid)["state"] == "told"


def test_come_this_week_cannot_be_put_off_for_ever(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye itches")["call_id"]
    answer(c, doc, cid, "week")
    later = lambda days: _close(c, desk, desk_tasks(c, desk, pid)[0], outcome="waiting", resolution="no answer", check_on=str(dt.date.today() + dt.timedelta(days=days)))      # noqa: E731
    assert [later(4), later(3)] == [422, 200]
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '5 days' WHERE call_id = %s RETURNING 1", cid)
    assert [later(3), later(2)] == [422, 200]
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '9 days', due_on = current_date WHERE call_id = %s RETURNING 1", cid)
    assert [later(1), later(0)] == [422, 422]
    assert listed(c, doc, cid)["state"] == "told"      # and after a week without anybody reaching them the doctors see it, whatever the desk did


def test_come_this_week_that_nobody_touched(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye itches", can_wait=True)["call_id"]
    answer(c, doc, cid, "week")
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '8 days' WHERE call_id = %s RETURNING 1", cid)
    owner_rows(env, "UPDATE patient_calls SET taken_at = now() - interval '8 days' WHERE call_id = %s RETURNING 1", cid)
    row = listed(c, doc, cid)
    assert row["state"] == "told" and row["answer"] == "week" and not row["first"]
    _book(c, desk, pid, soon(2))
    assert listed(c, doc, cid) is None


@pytest.mark.parametrize("told", [False, True])
def test_a_doctor_said_today_so_it_goes_first(env, who, told):
    """Also when the desk had pressed "Can wait"."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "my eye feels a bit odd to me", can_wait=True)["call_id"]
    answer(c, doc, cid, "today")
    if told:
        owner_rows(env, "UPDATE tasks SET created_at = now() - interval '61 minutes' WHERE call_id = %s RETURNING 1", cid)
    else:
        assert _close(c, desk, desk_tasks(c, desk, pid)[0], outcome="not-done") == 200
    assert listed(c, doc, cid)["first"]


def test_came_and_left_unseen_is_not_told(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "sudden vision loss")["call_id"]
    answer(c, doc, cid, "today")
    a = _book(c, desk, pid, soon(0))
    c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk)
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '61 minutes' WHERE call_id = %s RETURNING 1", cid)
    assert listed(c, doc, cid) is None
    assert c.post(f"/appointments/{a['appointment_id']}/status", headers=desk, json={"status": "left"}).status_code == 200
    assert listed(c, doc, cid)["state"] == "told"


def test_done_while_the_booking_is_being_cancelled(env, who):
    """Both at the same moment: a cancelled booking never leaves a closed "come today" behind."""
    from concurrent.futures import ThreadPoolExecutor
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    for _ in range(6):
        pid = new_patient(c, desk)
        cid = call(c, desk, pid, "sudden vision loss")["call_id"]
        answer(c, doc, cid, "today")
        a, (t,) = _book(c, desk, pid, soon(0.2)), desk_tasks(c, desk, pid)
        with ThreadPoolExecutor(2) as pool:
            x = pool.submit(_close, c, desk, t)
            y = pool.submit(lambda: c.post(f"/appointments/{a['appointment_id']}/status", headers=desk, json={"status": "cancelled"}).status_code)
            assert y.result() == 200 and x.result() in (200, 409)
        assert x.result() == 409 and desk_tasks(c, desk, pid) or listed(c, doc, cid)["answer"] == "again"


def test_a_booking_with_words_reaches_the_patient(env, who):
    """"The booking is fine" alone is nothing to say; with a line it is."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    _book(c, desk, pid, soon(0.2), "sudden loss of vision")
    cid = next(x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
    assert answer(c, doc, cid, "booked", words="Stop the drops until then.").status_code == 201
    t, = desk_tasks(c, desk, pid)
    assert "Stop the drops until then." in t["detail"] and t["title"] == "Tell the patient: keep the booking as it is"


# ---------- refills that change on their way ----------

def order(c, who, words="out of drops", **more):
    desk = who["frontdesk"]
    pid, med = with_drops(c, desk)
    cid = call(c, desk, pid, words, can_wait=True)["call_id"]
    return pid, med, cid, answer(c, who["provider"], cid, "refill", refills=[want(med)], **more).json()["answer_id"]


def _back(c, who, cid, med):
    r = c.post(f"/calls/{cid}/refills/{med['med_id']}/take-back", headers=who["provider"])
    assert r.status_code == 200, r.text
    return r.json()


def test_called_in_and_told_then_stopped(env, who):
    """The patient believes that the drops come."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    assert c.post(f"/medications/{med['med_id']}/stop", headers=doc, json={"reason": "asthma"}).status_code == 200
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill does not come" and "asthma" not in t["detail"]
    assert c.get(f"/patients/{pid}", headers=doc).json()["calls"][0]["ordered"] == []
    assert _close(c, desk, t) == 200 and not desk_tasks(c, desk, pid)
    c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"})
    assert not desk_tasks(c, desk, pid)      # said once


def test_an_outdated_text_cannot_be_closed_as_told(env, who):
    """The screen still said "is ordered" when the desk pressed Done."""
    c, desk = env["client"], who["frontdesk"]
    pid, med, cid, _ = order(c, who)
    old, = desk_tasks(c, desk, pid)
    _back(c, who, cid, med)
    assert _close(c, desk, old) == 409
    assert [t["title"] for t in desk_tasks(c, desk, pid)] == ["Tell the patient: the refill does not come"]


@pytest.mark.parametrize("then", ["line", "callback", "not reached"])
def test_the_refill_does_not_come_is_never_lost(env, who, then):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med, cid, last = order(c, who)
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    _back(c, who, cid, med)
    if then == "not reached":
        assert _close(c, desk, desk_tasks(c, desk, pid)[0], outcome="not-done") == 200
        row = listed(c, doc, cid)
        assert "The patient does not know yet: The refill of timolol" in row["answer_words"]
        answer(c, doc, cid, "line", was=row["answer_id"], words="Come and get a sample.")
    else:
        answer(c, doc, cid, then, was=last, words="Use the other drops." if then == "line" else None)
    assert [t["title"] for t in desk_tasks(c, desk, pid)].count("Tell the patient: the refill does not come") == 1


def test_a_note_in_capitals_is_no_order(env, who):
    """What the patient says stands in the same task: it decides nothing."""
    c, tech = env["client"], who["technician"]
    pid, med, cid, _ = order(c, who, "PHARMACY SAYS TIMOLOL IS NO LONGER WANTED, NOT TRUE, SEND IT")
    assert listed_any(c, who["provider"], pid)["ordered"] and titled(c, tech, pid, "Refill", "rx")
    assert _back(c, who, cid, med)["ordered"] == []


@pytest.mark.parametrize("again", [False, True])
@pytest.mark.parametrize("held", [False, True])
def test_the_pharmacy_was_on_the_phone_meanwhile(env, who, held, again):
    """Taken back while the technician called it in: what they did is not refused, and the pharmacy hears of it. Ordered again by then: it was that one."""
    c, tech, doc = env["client"], who["technician"], who["provider"]
    pid, med, cid, last = order(c, who)
    rx, = desk_tasks(c, tech, pid, "rx")
    if held:
        assert _close(c, tech, rx, outcome="waiting", check_on=str(dt.date.today() + dt.timedelta(days=1))) == 200
    _back(c, who, cid, med)
    if again:
        answer(c, doc, cid, "refill", was=last, refills=[want(med)])
    done = lambda **k: c.post(f"/tasks/{rx['task_id']}/done", headers=tech, json={"resolution": "called in, CVS", **k})      # noqa: E731
    assert done(outcome="not-done").status_code == 409 and "not wanted any more" in done(outcome="not-done").json()["detail"]
    r = done()
    assert r.status_code == 200 and ("counts as sent" if again else "tell the pharmacy") in r.json()["note"]
    assert done().status_code == 409
    left = [t["title"][:36] for t in desk_tasks(c, tech, pid, "rx")]
    assert left == (["Tell the pharmacy it is not wanted: "] if held or not again else [])
    assert [x["sent"] for x in listed_any(c, doc, pid)["ordered"]] == ([True] if again else [])


def test_one_task_for_the_refills_of_two_calls(env, who):
    """Call A's refill is taken back, call B orders it: the desk hears one thing, not two."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med, a, _ = order(c, who)
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    _back(c, who, a, med)
    b = call(c, desk, pid, "called again about the drops", can_wait=True)["call_id"]
    answer(c, doc, b, "refill", refills=[want(med)])
    assert [t["title"] for t in desk_tasks(c, desk, pid)] == ["Tell the patient: the refill is ordered"]


def test_the_pharmacy_hears_which_bottle_is_wanted(env, who):
    """Called in, taken back, ordered again and called in: the task still open says that the second one is wanted. Taken back as well: both are to be cancelled."""
    c, tech, doc = env["client"], who["technician"], who["provider"]
    pid, med, cid, last = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    _back(c, who, cid, med)
    pharmacy = lambda: titled(c, tech, pid, "Tell the pharmacy it is not wanted", "rx")["detail"]      # noqa: E731
    assert "WANTED" not in pharmacy()
    answer(c, doc, cid, "refill", was=last, refills=[want(med)])
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in again, CVS")
    assert pharmacy().count("- ordered on") == 1 and "(called in, CVS)" in pharmacy() and pharmacy().count("Still WANTED, do not cancel it: ordered on") == 1
    _back(c, who, cid, med)
    assert pharmacy().count("- ordered on") == 2 and "closed as sent (called in again, CVS)" in pharmacy() and "WANTED" not in pharmacy()


def test_not_called_in_the_second_time(env, who):
    c, tech, doc = env["client"], who["technician"], who["provider"]
    pid, med, cid, last = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    _back(c, who, cid, med)
    answer(c, doc, cid, "refill", was=last, refills=[want(med)])
    _back(c, who, cid, med)
    t, = desk_tasks(c, tech, pid, "rx")
    assert t["title"].startswith("Tell the pharmacy it is not wanted") and t["detail"].count("- ordered on") == 1 and "WANTED" not in t["detail"]      # nothing of this line is wanted, and only one bottle is there


def test_done_late_after_the_second_was_sent(env, who):
    """Ann has called the second one in; Bob closes the first, taken back, as sent."""
    c, tech, doc = env["client"], who["technician"], who["provider"]
    pid, med, cid, last = order(c, who)
    first = titled(c, tech, pid, "Refill", "rx")
    _back(c, who, cid, med)
    answer(c, doc, cid, "refill", was=last, refills=[want(med)])
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in by Ann")
    owner_rows(env, "UPDATE tasks SET done_by = (SELECT user_id FROM users u WHERE u.clinic_id = tasks.clinic_id AND role = 'provider' LIMIT 1) WHERE task_id = %s RETURNING 1", first["task_id"])
    assert _close(c, tech, first, resolution="called in by Bob") == 200
    told = titled(c, tech, pid, "Tell the pharmacy", "rx")["detail"]
    assert "called in by Bob" in told and "by Ann" not in told and told.count("Still WANTED, do not cancel it") == 1


def at_a_visit(env, pid, med, sig=None, eye=None):
    """What /sign does with the medication list: the directions change, or one eye is stopped."""
    from app import db
    from app.main import _task
    row = owner_rows(env, "SELECT m.*, (SELECT user_id FROM users WHERE role = 'provider' AND clinic_id = m.clinic_id AND disabled_at IS NULL LIMIT 1) AS doctor FROM medications m WHERE med_id = %s", med["med_id"])[0]
    user = {"sub": str(row["doctor"]), "clinic": str(row["clinic_id"]), "role": "provider"}
    eid = owner_rows(env, "INSERT INTO encounters (clinic_id, patient_id, provider_id) VALUES (%s, %s, %s) RETURNING encounter_id", row["clinic_id"], pid, row["doctor"])[0]["encounter_id"]
    with db.scoped(user["clinic"], user["sub"]) as conn:
        plan = [{"old": row, "line": {"name": row["name"], "eye": row["eye"], "sig": sig}}] if sig else []
        med_list.apply(conn, user, pid, eid, plan, [] if plan else [(row, eye)], lambda line: "not-sent", lambda kind, title, side, role, detail: _task(conn, pid, eid, kind, title, side, role, detail=detail))


def _active(c, who, pid):
    return [m for m in c.get(f"/patients/{pid}", headers=who["provider"]).json()["medications"] if m["status"] == "active"]


def _stop(c, who, med, why="asthma"):
    assert c.post(f"/medications/{med['med_id']}/stop", headers=who["provider"], json={"reason": why}).status_code == 200


@pytest.mark.parametrize("twice", [False, True])
def test_changed_and_then_stopped_before_the_new_one_was_sent(env, who, twice):
    """The bottle called in is what the pharmacy has. The new prescription, whose task said "cancel the old one", never goes out."""
    c, tech = env["client"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    at_a_visit(env, pid, med, sig="once a day")
    if twice:
        at_a_visit(env, pid, _active(c, who, pid)[0], sig="three times a day")
        assert "it replaces: timolol 0.5% OU once a day (not sent), and before that: timolol 0.5% OU twice a day. Ask the pharmacy to cancel the old one." in titled(c, tech, pid, "Prescription", "rx")["detail"]
    _stop(c, who, _active(c, who, pid)[0])
    t = titled(c, tech, pid, "Tell the pharmacy it is not wanted", "rx")
    assert t["title"].endswith("twice a day") and "(called in, CVS)" in t["detail"] and "the medicine was stopped" in t["detail"]
    assert "and before that: timolol 0.5% OU" in titled(c, tech, pid, "Tell the pharmacy it is stopped", "rx")["detail"]      # and what earlier visits had sent


@pytest.mark.parametrize("more", [False, True])
def test_one_eye_and_then_the_other(env, who, more):
    """ "The other eye goes on, do not cancel" is not so any more."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    if more:
        answer(c, doc, call(c, desk, pid, "lost it", can_wait=True)["call_id"], "refill", refills=[want(med)])
    at_a_visit(env, pid, med, eye="OD")
    assert "do not cancel the refills for OS as long as OS is on the medication list" in titled(c, tech, pid, "Tell the pharmacy it is stopped", "rx")["detail"]
    _stop(c, who, _active(c, who, pid)[0])
    rx = desk_tasks(c, tech, pid, "rx")
    assert not [t for t in rx if "WANTED" in t["detail"]]
    assert "(called in, CVS)" in titled(c, tech, pid, "Tell the pharmacy it is not wanted", "rx")["detail"]
    assert any("as one prescription for both eyes" in t["detail"] for t in rx if t["title"] == "Tell the pharmacy it is stopped: timolol 0.5%")


@pytest.mark.parametrize("sent", [False, True])
def test_a_line_listed_twice(env, who, sent):
    """The copy, or the one the refill was ordered on, is taken off: the medicine goes on, and so does the refill."""
    c, desk, tech = env["client"], who["frontdesk"], who["technician"]
    for first in (False, True):
        pid, med, cid, _ = order(c, who)
        copy = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
        assert med_list.label(copy) == want(med)["line"]
        if sent:
            _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
        _stop(c, who, med if first else copy, "listed twice")
        assert [t["title"] for t in desk_tasks(c, desk, pid)] == ["Tell the patient: the refill is ordered"]
        assert not [t for t in desk_tasks(c, tech, pid, "rx") if t["title"].startswith("Tell the pharmacy")] and bool([t for t in desk_tasks(c, tech, pid, "rx")]) != sent
        _stop(c, who, copy if first else med)      # the last one: now it is over
        assert [t["title"] for t in desk_tasks(c, desk, pid)] == ["Tell the patient: the refill does not come"]


def test_called_in_past_a_warning(env, who):
    """The asthma was written down while the technician was on the phone: what they did counts, and the doctors hear of it at once."""
    c, tech = env["client"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _asthma(c, who, pid)
    t = titled(c, tech, pid, "Refill", "rx")
    r = c.post(f"/tasks/{t['task_id']}/done", headers=tech, json={"resolution": "called in, CVS"})
    assert r.status_code == 200 and r.json()["status"] == "done" and "the doctors have been told" in r.json()["note"]
    t = titled(c, who["provider"], pid, "Called in, but the chart speaks against it: timolol", "clinical")
    assert t["urgent"] and "bronchospasm" in t["detail"] and "called in, CVS" in t["detail"]


@pytest.mark.parametrize("end", ["not-done", "stopped", "back"])
def test_a_refill_on_back_order(env, who, end):
    """Told that it comes, on hold for two weeks and more, and then it does not: they hear of it. The two weeks count from the day it was called in."""
    c, desk, tech = env["client"], who["frontdesk"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    owner_rows(env, "UPDATE tasks SET created_at = created_at - interval '16 days', done_at = done_at - interval '16 days' WHERE patient_id = %s RETURNING 1", pid)
    if end == "not-done":
        _close(c, tech, titled(c, tech, pid, "Refill", "rx"), outcome="not-done", resolution="cannot get it")
    elif end == "stopped":
        _stop(c, who, med)
    else:
        _back(c, who, cid, med)
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill does not come"


def test_what_the_technician_wrote_stays_with_the_doctors(env, who):
    c, desk, tech = env["client"], who["frontdesk"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), outcome="not-done", resolution="Dr. says no, she is HIV positive")
    assert "HIV" not in str(c.get("/tasks", headers=desk).json()) + str(c.get(f"/patients/{pid}", headers=desk).json()) + str(c.get("/calls", headers=desk).json())
    assert "HIV positive" in titled(c, who["provider"], pid, "Not done", "clinical")["detail"]


@pytest.mark.parametrize("stopped", [False, True])
def test_two_technicians_and_one_refill(env, who, stopped):
    """Ann: "CVS is closed". Bob, on the phone at that moment, had it taken by Walgreens: it is sent. Stopped since: it is not wanted."""
    c, desk, tech = env["client"], who["frontdesk"], who["technician"]
    pid, med, cid, _ = order(c, who)
    t = titled(c, tech, pid, "Refill", "rx")
    _close(c, tech, t, outcome="not-done", resolution="CVS closed")
    if stopped:
        _stop(c, who, med)
    owner_rows(env, "UPDATE tasks SET done_at = done_at - interval '3 days', done_by = (SELECT user_id FROM users u WHERE u.clinic_id = tasks.clinic_id AND role = 'provider' LIMIT 1) WHERE task_id = %s RETURNING 1", t["task_id"])      # after a weekend
    assert _close(c, tech, t, resolution="called in at Walgreens") == 200
    assert bool(listed_any(c, who["provider"], pid)["ordered"]) != stopped
    assert [x["title"][:36] for x in desk_tasks(c, tech, pid, "rx")] == (["Tell the pharmacy it is not wanted: "] if stopped else [])
    assert [x["title"] for x in desk_tasks(c, desk, pid)] == [f"Tell the patient: the refill {'does not come' if stopped else 'is ordered'}"]
    assert bool([x for x in desk_tasks(c, who["provider"], pid, "clinical") if x["title"].startswith("Not done")]) == stopped


def test_changed_at_a_visit_and_then_stopped(env, who):
    """ "Instead comes: once a day" must not stand there any more when that one is stopped too."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med, cid, _ = order(c, who)
    at_a_visit(env, pid, med, sig="once a day")
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the prescription has changed" and "Instead comes: timolol 0.5% OU once a day" in t["detail"]
    new = next(m for m in c.get(f"/patients/{pid}", headers=doc).json()["medications"] if m["status"] == "active")
    assert c.post(f"/medications/{new['med_id']}/stop", headers=doc, json={"reason": "asthma"}).status_code == 200
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill does not come" and "Instead" not in t["detail"]


def test_one_eye_stopped_after_it_was_called_in(env, who):
    """The bottle is at the pharmacy: "does not come" would be untrue."""
    c, desk, tech = env["client"], who["frontdesk"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    at_a_visit(env, pid, med, eye="OD")
    t, = desk_tasks(c, desk, pid)
    assert "is at the pharmacy, but from now on it is only for: timolol 0.5% OS" in t["detail"] and "does not come" not in t["title"] + t["detail"]


def test_news_does_not_get_too_old(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), outcome="not-done", resolution="no refills left")
    owner_rows(env, "UPDATE tasks SET created_at = created_at - interval '15 days', done_at = done_at - interval '15 days' WHERE patient_id = %s RETURNING 1", pid)
    answer(c, doc, call(c, desk, pid, "about the glasses", can_wait=True)["call_id"], "spoke")
    assert titled(c, desk, pid, "Tell the patient: the refill does not come")


def test_the_same_line_comes_and_does_not_come(env, who):
    """The first bottle was called in and nobody has told them; a second order of it fails: one line, not two that contradict each other."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, cid, _ = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    answer(c, doc, call(c, desk, pid, "lost the bottle", can_wait=True)["call_id"], "refill", refills=[want(med)])
    assert desk_tasks(c, desk, pid)[0]["detail"].count("Refill ordered") == 1
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), outcome="not-done", resolution="too early")
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill is ordered" and "does not come" not in t["detail"]


def test_asked_again_about_drops_that_are_ordered(env, who):
    """They were told that the drops are ordered and call again: the answer still reaches them."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med, cid, _ = order(c, who)
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    assert answer(c, doc, call(c, desk, pid, "where are my drops", can_wait=True)["call_id"], "refill", refills=[want(med)]).status_code == 201
    t, = desk_tasks(c, desk, pid)
    assert "The refill was ordered already, and the patient has heard so: timolol 0.5% OU" in t["detail"]


@pytest.mark.parametrize("what", ["allergy", "problem"])
def test_ruled_out_before_it_was_called_in(env, who, what):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, cid, _ = order(c, who)
    calm = {"allergies": {"substance": "penicillin"}, "problems": {"description": "Dry eye", "code": "H04.123"}}
    for path, body in calm.items():
        c.post(f"/patients/{pid}/{path}", headers=tech, json=body)
    wait = lambda: titled(c, tech, pid, "Refill", "rx")["wait"]      # noqa: E731
    assert wait() is None
    path, body = ("allergies", {"substance": "timolol", "reaction": "wheezing"}) if what == "allergy" else ("problems", {"description": "Asthma", "code": "J45.909"})
    assert c.post(f"/patients/{pid}/{path}", headers=tech, json=body).status_code == 201
    assert ("allergy to timolol" if what == "allergy" else "with Asthma") in wait()
    assert any(a["severity"] == "stop" for a in c.get("/calls", params={"call_id": cid}, headers=doc).json()[0]["beside"]["medicines"][0]["alerts"])      # the doctor sees it too
    c.post(f"/medications/{med['med_id']}/stop", headers=doc, json={"reason": "asthma"})
    assert not [t for t in desk_tasks(c, tech, pid, "rx") if t["title"].startswith("Refill")]


def _wait(c, who, pid):
    return titled(c, who["technician"], pid, "Refill", "rx")["wait"]


def _asthma(c, who, pid, words="Asthma", code="J45.909"):
    assert c.post(f"/patients/{pid}/problems", headers=who["technician"], json={"description": words, "code": code}).status_code == 201


def test_the_warning_stays_when_one_eye_is_stopped(env, who):
    c = env["client"]
    pid, med, cid, _ = order(c, who)
    _asthma(c, who, pid)
    at_a_visit(env, pid, med, eye="OD")      # the refill of both eyes is over; nothing may go out as if nothing were wrong
    assert not [t for t in desk_tasks(c, who["technician"], pid, "rx") if t["title"].startswith("Refill")]
    new = next(m for m in c.get(f"/patients/{pid}", headers=who["provider"]).json()["medications"] if m["status"] == "active")
    b = call(c, who["frontdesk"], pid, "more drops", can_wait=True)["call_id"]
    assert answer(c, who["provider"], b, "refill", refills=[want(new)]).status_code == 409      # asked, not ordered


@pytest.mark.parametrize("said", ["out of drops", "out of drops, she has asthma"])
def test_no_false_alarm_for_what_the_doctor_has_seen(env, who, said):
    """Ordered in spite of the asthma on the chart, or told on the phone: writing it down (again) is no news. Another reason is."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med = with_drops(c, desk)
    if said == "out of drops":
        _asthma(c, who, pid)
    cid = call(c, desk, pid, said, can_wait=True)["call_id"]
    stops = [a["message"] for a in listed(c, doc, cid)["beside"]["medicines"][0]["alerts"] if a["severity"] == "stop"]
    assert stops and answer(c, doc, cid, "refill", refills=[{**want(med), "despite": stops}]).status_code == 201
    assert _wait(c, who, pid) is None
    _asthma(c, who, pid, "Asthma, mild", "J45.20")
    assert _wait(c, who, pid) is None
    assert c.post(f"/patients/{pid}/allergies", headers=who["technician"], json={"substance": "timolol"}).status_code == 201
    assert "allergy to timolol" in _wait(c, who, pid) and "Asthma" not in _wait(c, who, pid)


def test_the_warning_goes_when_its_reason_goes(env, who):
    c = env["client"]
    pid, med, cid, _ = order(c, who)
    a = c.post(f"/patients/{pid}/allergies", headers=who["technician"], json={"substance": "timolol"}).json()
    assert _wait(c, who, pid)
    assert c.post(f"/allergies/{a['allergy_id']}/remove", headers=who["provider"], json={"reason": "another patient's"}).status_code == 200
    assert _wait(c, who, pid) is None and not [t for t in desk_tasks(c, who["provider"], pid, "clinical")]


def test_the_warning_comes_with_a_joined_chart(env, who):
    c, desk = env["client"], who["frontdesk"]
    pid, med, cid, _ = order(c, who)
    o = new_patient(c, desk)
    c.post(f"/patients/{o}/allergies", headers=desk, json={"substance": "timolol"})
    side = c.get(f"/patients/{pid}/join/{o}", headers=desk).json()
    r = c.post(f"/patients/{pid}/join", headers=desk, json={"other": o, "reason": "registered twice", "shown": side["shown"], "confirmed": [q["code"] for q in side["questions"]]})
    assert r.status_code in (200, 201), r.text
    assert "allergy to timolol" in _wait(c, who, pid)


def test_who_reads_the_warning(env, who):
    """It names a disease: the technician's list has it, the front desk's and the patient's page for the front desk do not."""
    c, desk = env["client"], who["frontdesk"]
    pid, med, cid, _ = order(c, who)
    _asthma(c, who, pid)
    assert "asthma" not in str(c.get("/tasks", headers=desk).json()).lower() + str(c.get(f"/patients/{pid}", headers=desk).json()).lower()


def test_the_same_refill_seen_from_two_calls(env, who):
    """Two calls about one line, one order. Called in, both still show it, and either can take it back."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, a, _ = order(c, who)
    b = call(c, desk, pid, "called again about the drops", can_wait=True)["call_id"]
    answer(c, doc, b, "refill", refills=[want(med)])
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    of = lambda cid: c.get("/calls", params={"call_id": cid}, headers=doc).json()[0]["ordered"]      # noqa: E731
    assert [x["sent"] for x in of(a)] == [x["sent"] for x in of(b)] == [True]
    later = call(c, desk, pid, "lost the bottle", can_wait=True)["call_id"]
    assert of(later) == []      # a refill asked for now is a new bottle
    assert _back(c, who, b, med)["ordered"] == [] and of(a) == []
    assert len([t for t in desk_tasks(c, tech, pid, "rx") if t["title"].startswith("Tell the pharmacy it is not wanted")]) == 1


def test_an_earlier_bottle_stands(env, who):
    """Bottle one was fetched or waits at the pharmacy; the second is taken back: cancel only that one, and the patient is not told that nothing comes."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, a, _ = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in FIRST")
    b = call(c, desk, pid, "lost the bottle", can_wait=True)["call_id"]
    answer(c, doc, b, "refill", refills=[want(med)])
    _close(c, desk, desk_tasks(c, desk, pid)[0])      # they have heard of both
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in SECOND")
    _back(c, who, b, med)
    told = titled(c, tech, pid, "Tell the pharmacy", "rx")["detail"]
    assert "SECOND" in told and "FIRST" not in told and told.count("Still WANTED, do not cancel it") == 1
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: one refill does not come" and "An earlier one, ordered on" in t["detail"]
    # a third one, never called in, taken back: nothing new for the pharmacy, and still not "nothing is wanted"
    d = call(c, desk, pid, "again", can_wait=True)["call_id"]
    answer(c, doc, d, "refill", refills=[want(med)])
    _back(c, who, d, med)
    assert titled(c, tech, pid, "Tell the pharmacy", "rx")["detail"] == told


def test_wanted_no_more_when_the_medicine_is_stopped(env, who):
    c, doc, tech = env["client"], who["provider"], who["technician"]
    pid, med, cid, last = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    _back(c, who, cid, med)
    answer(c, doc, cid, "refill", was=last, refills=[want(med)])
    assert "Still WANTED" in titled(c, tech, pid, "Tell the pharmacy it is not", "rx")["detail"]
    c.post(f"/medications/{med['med_id']}/stop", headers=doc, json={"reason": "asthma"})
    assert "WANTED" not in titled(c, tech, pid, "Tell the pharmacy it is not", "rx")["detail"]


def test_what_the_pharmacy_has_heard_is_not_said_again(env, who):
    """Closed, that bottle is done with; the note of a technician who tried stays when the task is worked out anew."""
    c, doc, tech = env["client"], who["provider"], who["technician"]
    pid, med, cid, last = order(c, who)
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in FIRST")
    _back(c, who, cid, med)
    _close(c, tech, titled(c, tech, pid, "Tell the pharmacy", "rx"), outcome="waiting", check_on=str(dt.date.today() + dt.timedelta(days=1)), resolution="line was busy")
    answer(c, doc, cid, "refill", was=last, refills=[want(med)])
    t = titled(c, tech, pid, "Tell the pharmacy", "rx")
    assert "line was busy" in t["detail"] and "Still WANTED" in t["detail"]
    assert _close(c, tech, t, resolution="cancelled there") == 200
    _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in SECOND")
    _back(c, who, cid, med)
    t = titled(c, tech, pid, "Tell the pharmacy", "rx")
    assert "SECOND" in t["detail"] and "FIRST" not in t["detail"] and "busy" not in t["detail"]


@pytest.mark.parametrize("sent", [False, True])
def test_told_that_it_has_changed_and_then_it_is_stopped(env, who, sent):
    """They were told "instead comes ..." (or "it is only for the left eye now"): when that ends too, they hear of it."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid, med, cid, _ = order(c, who)
    if sent:
        _close(c, tech, titled(c, tech, pid, "Refill", "rx"), resolution="called in, CVS")
    at_a_visit(env, pid, med, **({"eye": "OD"} if sent else {"sig": "once a day"}))
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the prescription has changed"
    assert _close(c, desk, t) == 200
    new = next(m for m in c.get(f"/patients/{pid}", headers=doc).json()["medications"] if m["status"] == "active")
    assert desk_tasks(c, desk, pid) == []
    c.post(f"/medications/{new['med_id']}/stop", headers=doc, json={"reason": "asthma"})
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Tell the patient: the refill does not come" and "the medicine was stopped" in t["detail"]


def test_a_question_about_one_drug_while_another_is_news(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med, cid, _ = order(c, who)
    _close(c, desk, desk_tasks(c, desk, pid)[0])
    other = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost", "eye": "OU", "sig": "at bedtime"}).json()
    answer(c, doc, call(c, desk, pid, "latanoprost is empty", can_wait=True)["call_id"], "refill", refills=[want(other)])
    answer(c, doc, call(c, desk, pid, "where is my timolol", can_wait=True)["call_id"], "refill", refills=[want(med)])
    assert "The refill was ordered already, and the patient has heard so: timolol 0.5% OU" in titled(c, desk, pid, "Tell the patient the doctor's answer")["detail"]


def test_two_lines_that_begin_alike(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a, b = (c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "prednisolone 1%", "eye": "OD", "sig": x}).json() for x in ("daily", "daily and at night"))
    cid = call(c, desk, pid, "out of drops", can_wait=True)["call_id"]
    answer(c, doc, cid, "refill", refills=[want(a), want(b)])
    _back(c, who, cid, a)
    t, = desk_tasks(c, desk, pid)
    assert "Refill ordered: prednisolone 1% OD daily and at night\nThe refill of prednisolone 1% OD daily does not come" in t["detail"]


def test_a_refill_needs_somebody_who_tells_them(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, med = with_drops(c, desk)
    cid = call(c, desk, pid, "out of drops")["call_id"]
    assert [answer(c, doc, cid, x, refills=[want(med)]).status_code for x in ("spoke", "callback", "booked")] == [422, 422, 409]


def test_the_booking_is_fine_while_it_is_being_cancelled(env, who):
    """Both at the same moment: whichever comes second knows of the first."""
    from concurrent.futures import ThreadPoolExecutor
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    for _ in range(6):
        pid = new_patient(c, desk)
        a = _book(c, desk, pid, soon(0.2), "sudden loss of vision")
        cid = next(x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
        with ThreadPoolExecutor(2) as pool:
            x = pool.submit(lambda: answer(c, doc, cid, "booked").status_code)
            y = pool.submit(lambda: c.post(f"/appointments/{a['appointment_id']}/status", headers=desk, json={"status": "cancelled"}).status_code)
            assert y.result() == 200 and x.result() in (201, 409)
        assert listed(c, doc, cid)["state"] == "waiting"


# ---------- mistakes, joined charts, other clinics, races ----------

def test_on_the_wrong_chart(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye pain")["call_id"]
    assert c.post(f"/calls/{cid}/mistake", headers=desk, json={"reason": " "}).status_code == 422
    assert c.post(f"/calls/{cid}/mistake", headers=desk, json={"reason": "it was the other Ms. Caller"}).status_code == 201
    assert listed(c, doc, cid) is None
    k = c.get(f"/patients/{pid}", headers=doc).json()["calls"][0]
    assert k["answers"][0]["words"] == "it was the other Ms. Caller"
    assert answer(c, doc, cid, "today", was=k["answer_id"]).status_code == 409
    two = call(c, desk, pid, "eye pain")["call_id"]
    answer(c, doc, two, "today")
    assert c.post(f"/calls/{two}/mistake", headers=desk, json={"reason": "changed my mind"}).status_code == 409


def test_nothing_on_file_changes(env, who):
    """Neither the call nor an answer can be changed or deleted by the app's own database role."""
    import psycopg
    from app import config
    with psycopg.connect(config.DATABASE_URL) as conn:
        for sql in ("UPDATE patient_calls SET said = 'x y z'", "DELETE FROM patient_calls", "UPDATE call_answers SET answer = 'spoke'", "DELETE FROM call_answers"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()


def test_two_doctors_at_once(env, who):
    """Both press at the same moment: one answer counts, the other doctor is told."""
    from concurrent.futures import ThreadPoolExecutor
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    for _ in range(3):
        cid = call(c, desk, pid, "eye pain")["call_id"]
        with ThreadPoolExecutor(4) as pool:
            codes = sorted(r.status_code for r in pool.map(lambda w: answer(c, doc, cid, w), ["today", "week", "today", "week"]))
        assert codes == [201, 409, 409, 409]
    assert len(desk_tasks(c, desk, pid)) == 3


def test_joined_and_separated(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    a, b = new_patient(c, desk, "Joining"), new_patient(c, desk, "Joining")
    cid = call(c, desk, b, "eye pain")["call_id"]
    side = c.get(f"/patients/{a}/join/{b}", headers=desk).json()
    j = c.post(f"/patients/{a}/join", headers=desk, json={"other": b, "reason": "registered twice", "shown": side["shown"], "confirmed": [q["code"] for q in side["questions"]]})
    assert j.status_code == 200, j.text
    assert listed(c, doc, cid)["patient_id"] == a
    assert c.post(f"/patients/{b}/calls", headers=desk, json={"call_id": str(uuid.uuid4()), "said": "eye pain"}).status_code == 409          # the old number leads to the kept chart
    between = call(c, desk, a, "needs drops")["call_id"]
    r = c.post(f"/chart-joins/{j.json()['join_id']}/separate", headers=desk, json={"reason": "two people"})
    assert r.status_code == 200, r.text
    assert listed(c, doc, cid)["patient_id"] == b and listed(c, doc, between)["patient_id"] == a
    assert any("Phone call of" in x and "needs drops" in x for x in r.json()["stayed"])


@pytest.mark.parametrize("newest", ["week", "callback", "again"])
@pytest.mark.parametrize("sent", [False, True])
def test_answered_while_two_people_shared_a_chart(env, who, sent, newest):
    """The other person may have been told, or given the refill: it is taken back and the doctor answers again, on the right chart."""
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    a, b = new_patient(c, desk, "Joining"), new_patient(c, desk, "Joining")
    med = c.post(f"/patients/{b}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
    cid = call(c, desk, b, "eye pain, out of drops")["call_id"]
    side = c.get(f"/patients/{a}/join/{b}", headers=desk).json()
    j = c.post(f"/patients/{a}/join", headers=desk, json={"other": b, "reason": "registered twice", "shown": side["shown"], "confirmed": [q["code"] for q in side["questions"]]}).json()
    assert answer(c, doc, cid, "week", refills=[{"med_id": med["med_id"], "line": med_list.label(med)}]).status_code == 201
    if sent:
        _close(c, tech, desk_tasks(c, tech, a, "rx")[0], resolution="called in, CVS")
    if newest == "callback":
        answer(c, doc, cid, "callback", was=listed_any(c, doc, a)["answer_id"])
    if newest == "again":
        _close(c, desk, desk_tasks(c, desk, a)[0], outcome="not-done")
    _book(c, desk, a, soon(), "new floaters")                                        # a booking of the kept chart: its call stays there
    r = c.post(f"/chart-joins/{j['join_id']}/separate", headers=desk, json={"reason": "two people"})
    assert r.status_code == 200, r.text
    row = listed(c, doc, cid)
    assert row["patient_id"] == b and row["answer"] == "again" and "joined by mistake" in row["answer_words"]
    assert not desk_tasks(c, desk, a) and not desk_tasks(c, desk, b) and not desk_tasks(c, tech, a, "rx")
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND call_id = %s", a, cid)      # no word of it on the other person's chart
    assert [x["said"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == a] == ["new floaters"]
    assert [t["title"][:12] for t in desk_tasks(c, tech, b, "rx")] == (["Tell the pha"] if sent else [])


def test_one_call_as_it_stands_now(env, who):
    """The page asks for one call: before an answered one is changed, and to find out whether an answer without a reply had arrived."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"})
    cid, other, mine = call(c, desk, pid, "eye pain")["call_id"], call(c, desk, pid, "flashes")["call_id"], str(uuid.uuid4())
    one = lambda heads, x=cid: c.get(f"/calls?call_id={x}", headers=heads).json()  # noqa: E731
    assert [(r["call_id"], r["state"]) for r in one(doc)] == [(cid, "waiting")]
    assert answer(c, doc, cid, "line", words="Use tears.", answer_id=mine).status_code == 201
    assert listed(c, doc, cid) is None                         # off every list
    r = one(doc)[0]
    assert (r["state"], r["answer"], r["answer_words"], r["answer_id"]) == ("answered", "line", "Use tears.", mine) and r["beside"]["medicines"][0]["line"].startswith("latanoprost")
    assert r["given"] == [mine] and one(desk)[0]["given"] == []      # the reader's own answers
    assert {x["call_id"] for x in c.get(f"/calls?call_id={cid}&call_id={other}", headers=doc).json()} == {cid, other}
    assert "beside" not in one(desk)[0]                         # the front desk sees no diseases here either
    assert one(doc, other)[0]["state"] == "waiting" and one(doc, uuid.uuid4()) == []
    assert c.get(f"/calls?call_id={cid}", headers=who["biller"]).status_code == 403


def test_whose_patient(env, who):
    """The doctor of the last signed visit; nobody's (or a doctor's who left) = every doctor's."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    eid, pid = new_visit(c, who)[:2]
    cid = call(c, desk, pid, "needs drops")["call_id"]
    assert listed(c, doc, cid)["whose"] is None and listed(c, doc, cid)["mine"]
    me = owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING provider_id, clinic_id", eid)[0]
    row = listed(c, doc, cid)
    assert row["whose"] and row["mine"] and row["beside"]["visit"]["days"] == 0
    other = owner_rows(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash) VALUES (%s, %s, 'Dr. Other', 'provider', 'x') RETURNING user_id", me["clinic_id"], f"o{uuid.uuid4().hex[:6]}@demo.example")[0]["user_id"]
    owner_rows(env, "INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, status, signed_at) VALUES (%s, %s, %s, current_date, 'signed', now()) RETURNING 1", me["clinic_id"], pid, other)
    row = listed(c, doc, cid)
    assert row["whose"] == "Dr. Other" and not row["mine"]
    owner_rows(env, "UPDATE users SET disabled_at = now() WHERE user_id = %s RETURNING 1", other)
    assert listed(c, doc, cid)["mine"]


@pytest.mark.parametrize("how", ["stop", "one eye"])
@pytest.mark.parametrize("cancelled", [False, True])
def test_stopped_for_somebody_else(env, who, how, cancelled):
    """Two charts joined by mistake: the other person's visit stops the drops. Separated, they are on the list again, and the bottle called in before is wanted; unless the pharmacy has cancelled it."""
    from tests.test_med_list import preview, signed, visit
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    a, b = new_patient(c, desk, "Joining"), new_patient(c, desk, "Joining")
    med = c.post(f"/patients/{a}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
    eid, b, body = visit(env, who, "Stop timolol.", pid=b)
    cid = call(c, desk, a, "out of drops", can_wait=True)["call_id"]
    answer(c, doc, cid, "refill", refills=[want(med)])
    _close(c, tech, titled(c, tech, a, "Refill", "rx"), resolution="called in, CVS")
    _close(c, desk, desk_tasks(c, desk, a)[0])
    side = c.get(f"/patients/{a}/join/{b}", headers=desk).json()
    j = c.post(f"/patients/{a}/join", headers=desk, json={"other": b, "reason": "registered twice", "shown": side["shown"], "confirmed": [q["code"] for q in side["questions"]]}).json()
    shown = preview(env, who, eid, body)["shown"]
    signed(env, who, eid, {**body, "medication_list": {"shown": shown, "answers": [{"med_id": med["med_id"], "stop": True, **({"eye": "OD"} if how == "one eye" else {})}]}})
    gone = cancelled and how == "stop"
    if gone:
        _close(c, tech, titled(c, tech, a, "Tell the pharmacy it is not wanted", "rx"), resolution="cancelled at CVS")
    assert c.post(f"/chart-joins/{j['join_id']}/separate", headers=desk, json={"reason": "two people"}).status_code == 200
    assert [m["name"] + m["eye"] for m in _active(c, who, a)] == ["timolol 0.5%OU"]
    assert not [t for t in desk_tasks(c, tech, a, "rx") if "not wanted" in t["title"]]
    assert ([t["title"] for t in desk_tasks(c, desk, a) if t["kind"] == "call" and "refill" in t["title"]] == ["Tell the patient: the refill does not come"]) == gone
    assert ("tell them that it goes on" in str(desk_tasks(c, tech, a, "clinical"))) == gone or not gone


def test_a_warning_already_overridden_stays_so(env, who):
    """Ordered in spite of the asthma, and then the copy it was ordered on is taken off as doubled."""
    c, desk, tech = env["client"], who["frontdesk"], who["technician"]
    pid = new_patient(c, desk, "Calling")
    _asthma(c, who, pid)
    med, copy = (c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json() for _ in range(2))
    cid = call(c, desk, pid, "out of drops", can_wait=True)["call_id"]
    despite = [x["message"] for m in c.get("/calls", headers=who["provider"]).json() if m["call_id"] == cid for x in m["beside"]["medicines"][0]["alerts"]]
    assert despite and answer(c, who["provider"], cid, "refill", refills=[{**want(med), "despite": despite}]).status_code == 201
    _stop(c, who, med, "listed twice")
    assert not titled(c, tech, pid, "Refill", "rx").get("wait")


# ---------- a booking checked in to a visit that was there before; what the second reviewer found ----------

def _joined(c, desk, doc, pid, opened, reason):
    """The doctor has a visit open (its reason: opened), the desk books with `reason` and checks in to that visit."""
    me = c.get("/providers", headers=desk).json()[0]["user_id"]
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid, "provider_id": me, "chief_complaint": opened}).json()["encounter_id"]
    return eid, _reason(c, desk, pid, reason).json()


def test_checked_in_to_an_open_visit_the_doctor_is_asked(env, who):
    """They may have the visit on the screen, without the words. The call stays until somebody answers, below whoever is on the phone, and can be answered with the patient in the room."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, other = new_patient(c, desk), new_patient(c, desk)
    eid, a = _joined(c, desk, doc, pid, "glasses", "sudden loss of vision OD")
    assert a["called"]
    r = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk)
    assert r.status_code == 200 and r.json()["joined"]
    mine, = [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]
    assert mine["state"] == "waiting" and mine["first"] and mine["came"] and "Look at them before you sign" in mine["answer_words"]
    phone = call(c, desk, other, "sudden loss of vision")["call_id"]
    assert [x["patient_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] in (pid, other)] == [other, pid]
    answer(c, doc, mine["call_id"], "today", was=mine["answer_id"])
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 200          # they are here: nothing to book
    assert not listed(c, doc, mine["call_id"]) and listed(c, doc, phone)


@pytest.mark.parametrize("opened,reason,after", [
    ("IOP check, no eye pain", "eye pain", "IOP check, no eye pain; booked for: eye pain"), ("denies flashes", "flashes", "denies flashes; booked for: flashes"),
    ("Eye pain", "eye pain", "Eye pain"), (None, None, None), ("glasses", None, "glasses"), (None, "eye pain", "eye pain")])
def test_the_reasons_of_a_joined_visit(env, who, opened, reason, after):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    eid, a = _joined(c, desk, doc, new_patient(c, desk), opened, reason)
    assert c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["joined"]
    assert owner_rows(env, "SELECT chief_complaint AS x FROM encounters WHERE encounter_id = %s", eid)[0]["x"] == after


def test_a_long_joined_reason_can_be_saved(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    eid, a = _joined(c, desk, doc, new_patient(c, desk), "glasses " * 37, "eye pain " * 22)
    c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk)
    was = owner_rows(env, "SELECT chief_complaint AS x FROM encounters WHERE encounter_id = %s", eid)[0]["x"]
    r = c.put(f"/encounters/{eid}/findings", headers=tech, json={"chief_complaint": was + ", OD", "replaces": {"chief_complaint": was}, "iop_od": 14})
    assert len(was) > 300 and r.status_code == 200, r.text


def test_nobody_began_yesterday(env, who):
    """Checked in, never touched, never "Left": the next day nobody may read "has come in since", and it stands where it stood."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "sudden loss of vision").json()
    c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk)
    owner_rows(env, "UPDATE encounters SET date_of_service = date_of_service - 1, created_at = created_at - interval '1 day' WHERE patient_id = %s RETURNING 1 AS x", pid)
    owner_rows(env, "UPDATE patient_calls SET taken_at = taken_at - interval '2 days' WHERE patient_id = %s RETURNING 1 AS x", pid)
    row, = [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]
    assert row["first"] and row["state"] == "waiting" and not row["came"]


def test_another_booking_does_not_answer_for_this_one(env, who):
    """Glasses today, and "come today" for the eye pain is booked in five days: the doctors are asked."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    _reason(c, desk, pid, "glasses fitting")
    cid = call(c, desk, pid, "eye pain")["call_id"]
    answer(c, doc, cid, "today")
    r = _reason(c, desk, pid, "eye pain", 5, call_task=desk_tasks(c, desk, pid)[0]["task_id"]).json()
    assert r["late"] and listed(c, doc, cid)["answer"] == "again"


@pytest.mark.parametrize("reason", ["RD", "FB", "VH"])
def test_two_letters_are_enough(env, who, reason):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    assert c.post(f"/patients/{pid}/calls/check", headers=desk, json={"said": reason, "booked": True}).json()["first"]
    assert _reason(c, desk, pid, reason).json()["called"] and reason in next(x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)["said"]


@pytest.mark.parametrize("reason,called", [("eye pain recheck", True), ("eye pain again since this morning, wants recheck", True), ("10/10 pain, follow up", True), ("eye pain f/u, bleach in eye", True), ("follow up", False)])
def test_booked_again_while_the_visit_is_not_signed(env, who, reason, called):
    """They may have gone home and phone again: a rule that kept "recheck" quiet here swallowed new pain and bleach in the eye."""
    c, desk, tech = env["client"], who["frontdesk"], who["technician"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "eye pain").json()
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_od": 14}).status_code == 200
    assert _reason(c, desk, pid, reason, 7).json()["called"] is called


def test_reasons_of_the_second_reviewer():
    errands = ["comp exam", "CEE", "NPE", "MRx", "rx check", "glasses pick up", "glasses remake", "new patient comprehensive", "checkup", "check up", "6 months", "1 yr", "CL refit", "BRVO injection", "eye exam"]
    assert [x for x in errands if call_words.worrying(x, booked=True) or not call_words.ordinary(x)] == []
    asked = ["glaucoma, pressure right eye", "left eye pressure, glaucoma patient", "needs eye exam today", "macular degeneration, needs exam today", "dry amd, needs injection today", "ERM left eye today", "checkup, left eye",
             "OD", "hm", "2 weeks"]
    assert [x for x in asked if not call_words.worrying(x, booked=True) and call_words.ordinary(x)] == []


def test_checked_in_to_a_visit_that_is_signed(env, who):
    """The desk says that visit was this booking. The words never stood on it: the doctor is asked."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    eid, a = _joined(c, desk, doc, pid, "glasses", "eye pain")
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now(), signed_by = provider_id WHERE encounter_id = %s RETURNING 1 AS x", eid)
    assert c.post(f"/appointments/{a['appointment_id']}/check-in?seen=true", headers=desk).status_code == 200
    row, = [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]
    assert row["state"] == "waiting" and "signed before the desk" in row["answer_words"]


@pytest.mark.parametrize("phoned", [True, False])
def test_come_today_for_somebody_who_is_here_can_be_closed(env, who, phoned):
    """Answered while they are in a visit that was open before the words came, and signed before the desk gets to its task."""
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid, me = new_patient(c, desk), c.get("/providers", headers=desk).json()[0]["user_id"]
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid, "provider_id": me, "chief_complaint": "glasses"}).json()["encounter_id"]
    cid = phoned and call(c, desk, pid, "eye pain")["call_id"]
    a = _reason(c, desk, pid, "eye pain").json()
    c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk)
    row = next(x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid)
    assert row["came"] and (not phoned or row["call_id"] == cid)
    answer(c, doc, row["call_id"], "today", was=row["answer_id"])
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now(), signed_by = provider_id WHERE encounter_id = %s RETURNING 1 AS x", eid)
    assert _close(c, desk, desk_tasks(c, desk, pid)[0]) == 200
