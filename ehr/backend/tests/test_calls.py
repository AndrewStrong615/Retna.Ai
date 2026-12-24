"""Patients' phone calls to the doctor and back (app/calls.py, call_words.py, migration 051, audit C14.1)."""
import datetime as dt
import json
import pathlib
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
    "Question about bill", "Blood pressure medicine, which one?", "No pain, no redness. Needs refill of drops.", "Denies flashes or floaters. Wants her appointment moved.", "Wants to see the doctor sooner", "Can't see the doctor on Tuesday, wants Thursday",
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


def test_no_urgent_call_is_taken_for_an_ordinary_one():
    """What no bad word says is "not clear" and goes first all the same. Only a call of known harmless words is ordinary: none of these may be."""
    assert not [x for x in SENTENCES["first"] if not call_words.worrying(x) and call_words.only_office(x, True)]
    assert not [x for x in SENTENCES["first"] if call_words.only_office(x)]


def test_ordinary_calls_do_not_wear_the_doctor_out():
    """Floors: the first may only fall, the second only rise."""
    said = SENTENCES["ordinary"]
    assert sum(bool(call_words.worrying(x)) for x in said) <= 16
    assert sum(not call_words.worrying(x) and call_words.only_office(x, True) for x in said) >= 144      # of 187
    assert sum(bool(call_words.worrying(x)) for x in SENTENCES["first"]) >= 440      # of 670: the desk reads why


def test_the_reasons_of_bookings():
    assert sum(not call_words.worrying(x, booked=True) for x in SENTENCES["booking_first"]) <= 2      # of 82
    assert sum(bool(call_words.worrying(x, booked=True)) for x in SENTENCES["booking_routine"]) <= 3      # of 53


@pytest.mark.parametrize("said", ["she is not doing well today", "drops do not work for her", "it came back today", "visual changes", "can not drive at night", "she took too many drops", "her eye is out", "no pain just lost vision", "no pain medicine helps",
                                  "dr kim, eye feels odd", "moved to the left", "it changed again today", "ran out of the room and hit her head"])
def test_harmless_words_that_say_something_else_together(said):
    assert call_words.worrying(said) or not call_words.only_office(said, True)


@pytest.mark.parametrize("said", ["no pain or problems, refill", "no eye pain or vision changes just needs refill", "pain is gone, needs refill", "no more floaters, wants appt", "new phone number is 555 0199", "red cap drops refill", "double booked, needs to change", "had cataract surgery last year, needs refill"])
def test_everyday_expressions(said):
    assert not call_words.worrying(said) and call_words.only_office(said, True), said


def test_odd_input_is_quick():
    import time
    t = time.time()
    for x in ("no pain, " * 60, "see " * 130, "a" * 500, "lost " * 100, "😀" * 200, "after " * 90, "'" * 500):
        call_words.worrying(x)
        call_words.only_office(x)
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
    assert c.post(f"/patients/{pid}/calls/check", headers=desk, json={"said": said}).json()["first"] == ["pain", "loss of vision", "red or bleeding", "treated 2 days ago"]
    assert not [x for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]          # typing saves nothing
    cid = call(c, desk, pid, said)["call_id"]
    row = c.get("/calls", headers=doc).json()[0]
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


def test_order_and_first_by_hand(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    plain = call(c, desk, pid, "Needs more drops")
    by_hand = call(c, desk, pid, "Says it feels strange", first=True)
    words = call(c, desk, pid, "new floaters")
    vague = call(c, desk, pid, "something about the left one")
    waits = call(c, desk, pid, "wants the brochure", can_wait=True)
    assert vague["urgent"] and vague["words"] == [call_words.UNCLEAR] and not waits["urgent"] and waits["words"] == []      # nobody here knows these words: first, unless the desk has read them again
    assert call(c, desk, pid, "eye pain", can_wait=True)["urgent"]                                                         # what is known to be bad cannot be put back
    owner_rows(env, "DELETE FROM patient_calls WHERE patient_id = %s AND said = 'eye pain' RETURNING 1", pid)
    assert not plain["urgent"] and by_hand["urgent"] and by_hand["words"] == [] and words["words"] == ["floaters"]
    order = [x["call_id"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == pid]
    assert order == [by_hand["call_id"], words["call_id"], vague["call_id"], plain["call_id"], waits["call_id"]]


def test_after_a_treatment_only_office_words_are_ordinary(env, who):
    c, desk = env["client"], who["frontdesk"]
    pid = new_patient(c, desk)
    check = lambda said: c.post(f"/patients/{pid}/calls/check", headers=desk, json={"said": said}).json()["first"]      # noqa: E731
    assert check("My eye is watering a lot") == ["not clear"] and check("question about cataract surgery") == []
    c.post(f"/patients/{pid}/treatments", headers=who["technician"], json={"name": "Cataract surgery", "eye": "OD", "done_on": str(dt.date.today() - dt.timedelta(days=10))})
    assert check("My eye is watering a lot") == ["treated 10 days ago"]
    assert check("Refill of the drops, please call back about the appointment on Friday") == [] and check("   ") == []
    assert check("question about cataract surgery") == ["treated 10 days ago"] == check("something about the left one")
    # so do the words of a booking
    provider = c.get("/providers", headers=desk).json()[0]["user_id"]
    c.post("/appointments", headers=desk, json={"patient_id": pid, "provider_id": provider, "starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=10)).isoformat(), "reason": "cloudy vision"})
    row, = [x for x in c.get("/calls", headers=who["provider"]).json() if x["patient_id"] == pid]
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


def _book(c, heads, pid, at, reason=None):
    return c.post("/appointments?confirm_second=true", headers=heads, json={"patient_id": pid, "provider_id": c.get("/providers", headers=heads).json()[0]["user_id"], "starts_at": at, "reason": reason}).json()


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
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
    cid = call(c, desk, pid, "eye red, out of drops")["call_id"]
    one = answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": med_list.label(med)}]).json()
    assert len(desk_tasks(c, who["technician"], pid, "rx")) == 1
    assert answer(c, doc, cid, "today", was=one["answer_id"]).status_code == 201
    assert not desk_tasks(c, who["technician"], pid, "rx")                          # not ordered any more
    t, = desk_tasks(c, desk, pid)
    assert t["title"] == "Call the patient: come today" and "replaces an earlier answer" in t["detail"]
    # "I will call" in between does not make the desk's task a second one: spoken = the desk hears that it is not wanted any more
    two = answer(c, doc, cid, "callback", was=listed_any(c, doc, pid)["answer_id"]).json()
    assert answer(c, doc, cid, "spoke", was=two["answer_id"]).status_code == 201
    t, = desk_tasks(c, desk, pid)
    assert t["title"].startswith("The doctor changed the answer")


def test_i_will_call_takes_the_orders_before_it_back(env, who):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
    cid = call(c, desk, pid, "out of drops")["call_id"]
    one = answer(c, doc, cid, "refill", refills=[{"med_id": med["med_id"], "line": med_list.label(med)}]).json()
    assert answer(c, doc, cid, "callback", was=one["answer_id"]).status_code == 201
    assert not desk_tasks(c, desk, pid) and not desk_tasks(c, tech, pid, "rx")


def test_the_same_press_twice_is_one_answer(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    cid, aid = call(c, desk, pid, "eye pain")["call_id"], str(uuid.uuid4())
    assert [answer(c, doc, cid, "today", answer_id=aid).status_code for _ in range(2)] == [201, 201]      # sent again after a lost answer
    assert len(desk_tasks(c, desk, pid)) == 1


@pytest.mark.parametrize("state", ["open", "held", "done"])
def test_a_refill_ordered_again_or_not_wanted_any_more(env, who, state):
    c, desk, doc, tech = env["client"], who["frontdesk"], who["provider"], who["technician"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}).json()
    want = [{"med_id": med["med_id"], "line": med_list.label(med)}]
    cid = call(c, desk, pid, "out of drops")["call_id"]
    last = answer(c, doc, cid, "refill", refills=want).json()["answer_id"]
    rx = lambda: desk_tasks(c, tech, pid, "rx")      # noqa: E731
    if state == "held":
        assert _close(c, tech, rx()[0], outcome="waiting", check_on=str(dt.date.today() + dt.timedelta(days=2))) == 200
    if state == "done":
        assert _close(c, tech, rx()[0], resolution="called in, CVS") == 200
    last = answer(c, doc, cid, "week", was=last, refills=want).json()["answer_id"]
    assert len(rx()) == (state != "done") and (state != "held" or "NO LONGER WANTED" not in rx()[0]["detail"])      # one order, not two
    last = answer(c, doc, cid, "line", was=last, words="Do not use timolol any more.").json()["answer_id"]
    now = rx()
    assert {"open": not now, "held": now and "NO LONGER WANTED" in now[0]["detail"], "done": now and now[0]["title"].startswith("Tell the pharmacy it is not wanted: timolol")}[state]
    answer(c, doc, cid, "refill", was=last, refills=want)
    assert len(rx()) == (state != "done") and (state != "held" or med_list.not_wanted(rx()[0]) is False)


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
        assert [t["title"][:36] for t in desk_tasks(c, tech, pid, "rx")] == (["Tell the pharmacy it is stopped: tim"] if sent else [])
        if not sent:
            t, = desk_tasks(c, desk, pid)
            assert t["title"] == "Tell the patient: the refill does not come" and "NOT ANY MORE" in t["detail"]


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
    cid = call(c, desk, pid, "I need more of my drops")["call_id"]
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


def test_come_this_week_and_the_refill_until_then(env, who):
    c, desk, doc = env["client"], who["frontdesk"], who["provider"]
    pid = new_patient(c, desk)
    med = c.post(f"/patients/{pid}/medications", headers=desk, json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"}).json()
    cid = call(c, desk, pid, "out of drops")["call_id"]
    assert answer(c, doc, cid, "week", refills=[{"med_id": med["med_id"], "line": med_list.label(med)}]).status_code == 201
    assert len(desk_tasks(c, who["technician"], pid, "rx")) == 1 and "Refill ordered: latanoprost" in desk_tasks(c, desk, pid)[0]["detail"]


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
    assert listed(c, doc, cid)["booking"] == "checked-in"
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    assert listed(c, doc, cid) is None and c.get(f"/patients/{pid}", headers=doc).json()["calls"][0]["state"] == "answered"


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


@pytest.mark.parametrize("sent", [False, True])
def test_answered_while_two_people_shared_a_chart(env, who, sent):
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
    _book(c, desk, a, soon(), "new floaters")                                        # a booking of the kept chart: its call stays there
    r = c.post(f"/chart-joins/{j['join_id']}/separate", headers=desk, json={"reason": "two people"})
    assert r.status_code == 200, r.text
    row = listed(c, doc, cid)
    assert row["patient_id"] == b and row["answer"] == "again" and "joined by mistake" in row["answer_words"]
    assert not desk_tasks(c, desk, a) and not desk_tasks(c, desk, b) and not desk_tasks(c, tech, a, "rx")
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND call_id = %s", a, cid)      # no word of it on the other person's chart
    assert [x["said"] for x in c.get("/calls", headers=doc).json() if x["patient_id"] == a] == ["new floaters"]
    assert [t["title"][:12] for t in desk_tasks(c, tech, b, "rx")] == (["Tell the pha"] if sent else [])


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
