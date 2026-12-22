"""An order or referral the physician wants today does not wait in line behind routine work."""
import datetime as dt

import pytest

from app.main import order_due, overlooked_after
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

D = dt.date(2026, 12, 22)


DET = "Refer to retina OD for detachment"
SOON = [   # title, plan, days
    ("Refer to retina OD today", None, 0), ("URGENT referral to retina", None, 0), ("Carotid ultrasound stat", None, 0),
    ("Same-day retina referral", None, 0), ("Send to the emergency room immediately", None, 0), ("Send to ER now", None, 0),
    ("Refer to retina as soon as possible", None, 0), ("Refer to retina this afternoon", None, 0), ("Refer to retina by end of day", None, 0),
    ("Refer to retina tomorrow", None, 1), ("Refer to retina within 24 hours", None, 0), ("Refer to retina within 24h", None, 0),
    ("Refer to retina within 24–48 hours", None, 0), ("Refer to retina within 48 hours", None, 1), ("Refer to retina in 1–2 days", None, 1),
    ("Refer to retina OD within three days", None, 3), ("Refer to retina in a couple of days", None, 2), ("Refer to retina in a day", None, 1),
    ("Retina referral OD", "Refer to retina today for a detachment. Return 4 weeks", 0),      # the title lost the words
    (DET, DET + ". Needs to be seen today", 0), ("Refer to retina OD", "Refer to retina OD. This is urgent", 0),
    ("Refer to retina OD", "Urgent. Refer to retina OD", 0), ("Refer to Dr", "Refer to Dr. Lee today for detachment OD", 0),
    ("Refer to retinal specialist OD", "Send to retina today", 0), ("VF OU", "VF 24-2 today", 0),
    ("Refer to retina OD", "Continue latanoprost OU. Urgent. Refer to retina OD", 0), ("Refer to retina OD", "Continue drops\nStat. Refer to retina OD", 0),
    ("Refer to retina OD", "Refer to retina OD. Same day.", 0), ("Refer to retina OD", "Refer to retina OD\nHe has to be seen today", 0),
    ("Refer to retina OD", "Refer to retina OD. It's urgent", 0), ("Send to ED for neuro workup", None, 0),
    ("Refer to retina within the next few days", None, 3), ("Refer to retina within the next couple of days", None, 2),
    ("Refer to retina in less than 24 hours", None, 0), ("Refer to retina within 1 business day", None, 1),
    ("Referral", "Refer to neuro today", 0), ("Order OCT OU", "OCT today. Refer to retina", 0)]
NO_HURRY = [   # a longer interval never becomes a due date: it would sort the task behind undated routine work
    (DET + ", return in 4 weeks", None), ("Refer to retina OD", DET + ". Return here after retina in 4 weeks"),
    ("Refer to retina OD", "Refer to retina OD, OCT in 6 months"), ("Refer to retina soon, see me in 6 months", None),
    ("OCT macula OU in 2 weeks", None), ("Refer to glaucoma within one week", None), ("Refer to retina in 9999 years", None),
    ("Repeat OCT macula in 6 months", "OCT macula today stable. Repeat OCT macula in 6 months"),
    ("Refer to retina OD", "Refer to retina. Go to the ER today if vision drops"), ("Refer to retina in ² days", None),
    ("Refer to retina OD", "Refer to retina OD. Refer to cornea OD today"), ("Order OCT OU", "Refer to retina today. Doctor to call her today"),
    ("Refer to retina OD", "Refer to retina for epiretinal membrane OD. Retinal detachment precautions: return immediately for flashes"),
    ("Refer to retina OD", "Refer to retina for lattice. Retinal tear symptoms discussed, call right away if flashes"),
    ("Refer to glaucoma specialist", "Refer to retina specialist OD today. Refer to glaucoma specialist OS"),
    ("Order visual field OU next visit", "Visual field today stable"), ("Refer to cornea OD", "Refer to cornea OD. Continue drops. Return 4 weeks"),
    ("Non-urgent referral to retina", None), ("Refer to retina, not urgent", None), ("Refer to retina, not an emergency", None),
    ("Order OCT macula OU", None), ("Statin level", None), ("Refer to retina, floaters for 2 days", None)]


@pytest.mark.parametrize("title,plan,days", SOON + [(*x, None) for x in NO_HURRY])
def test_when_the_physician_wants_it(title, plan, days):
    assert order_due(title, plan, D) == (None if days is None else D + dt.timedelta(days=days))


def referral(env, h, plan):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year. " + plan)
    return eid, pid, body


def queue(env, h, role, pids):
    return [t for t in env["client"].get("/tasks", headers=h[role]).json() if t["patient_id"] in pids and t["kind"] in ("referral", "clinical")]


def test_an_urgent_referral_is_first_until_it_is_closed(env, h):
    c = env["client"]
    ids = []
    for plan in ("Refer to cornea OD.", "Refer to retina OD tomorrow."):
        eid, pid, body = referral(env, h, plan)
        assert sign(c, h, eid, body).status_code == 200
        ids.append(pid)
    first, second = queue(env, h, "frontdesk", ids)
    assert (first["patient_id"], first["urgent"]) == (ids[1], True) and second["urgent"] is False and second["due_on"] is None
    act = lambda **b: c.post(f"/tasks/{first['task_id']}/done", headers=h["frontdesk"], json=b).status_code
    # waiting for an answer: still the first thing to look at
    assert act(outcome="waiting", resolution="Called, no slot yet", check_on=str(dt.date.today() + dt.timedelta(days=5))) == 200
    assert [t["urgent"] for t in queue(env, h, "frontdesk", ids)] == [True, False]
    [told] = queue(env, h, "provider", ids)
    assert told["title"].startswith("Still waiting: ") and told["urgent"] is True and "Called, no slot yet (put on hold until " in told["detail"]
    # and not for long: nothing is written, nobody is told
    before = queue(env, h, "frontdesk", ids)
    assert act(outcome="waiting", resolution="Next month", check_on=str(dt.date.today() + dt.timedelta(days=30))) == 422
    assert queue(env, h, "frontdesk", ids) == before and queue(env, h, "provider", ids) == [told]
    # on hold again: only the latest news stays in the physicians' queue, and none of it once the referral is closed
    assert act(outcome="waiting", resolution="Slot on Friday", check_on=str(dt.date.today() + dt.timedelta(days=2))) == 200
    [told] = queue(env, h, "provider", ids)
    assert "Slot on Friday" in told["detail"]
    # not done: just as urgent for the physicians
    assert act(outcome="not-done", resolution="Retina has no slot") == 200
    [t] = queue(env, h, "provider", ids)
    assert t["title"].startswith("No report") and t["urgent"] is True


def test_the_time_in_the_plan_counts_from_the_visit(env, h):
    c = env["client"]
    eid, pid, body = referral(env, h, "Refer to retina OD today.")
    assert body["findings"]["plan_text"].endswith("Refer to retina OD today")
    body["orders"][0]["title"] = "Refer to retina OD"          # the title lost the word; the signed plan still has it
    day = owner_rows(env, "UPDATE encounters SET date_of_service = current_date - 2 WHERE encounter_id = %s RETURNING date_of_service", eid)
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    [t] = queue(env, h, "frontdesk", [pid])
    assert t["urgent"] is True and t["due_on"] == str(day[0]["date_of_service"])


LIMITS = [   # title of an order without a date -> days of silence before a physician hears; unclear wording must never wait longer than 14
    ("Order OCT macula OU", 14), ("Repeat OCT macula OU in 6 months", 194), ("Repeat OCT macula OU in one month", 44), ("OCT RNFL OU in 3-4 months.", 134),
    ("Repeat HVF in 3 to 4 months", 134), ("OCT macula in 6 weeks", 56), ("Order CBC in 5 days", 10), ("Repeat visual field in a year", 379),
    ("Order MRI brain within 1 week", 7), ("MRI orbits within 5-7 days", 7), ("Order ESR this week", 7), ("Order ESR by Friday", 7), ("MRI within the next two weeks", 14),
    ("Order MRI brain before next visit", 14), ("Order ESR and CRP prior to next visit", 14), ("Order visual field OU next visit", 14),
    ("Order carotid ultrasound, amaurosis twice in last month", 14), ("Order ESR/CRP, headaches started in recent months", 14),
    ("MRI orbits, diplopia worse after 2 months", 14), ("Order HbA1c, none in 12 months", 14), ("Order HbA1c none in 12 months", 14),
    ("Order MRI at imaging center in Columbia MO", 14), ("MRI brain and return in 6 months", 14), ("MRI brain, see me in 6 months", 14),
    ("Carotid ultrasound for vision loss in 2 episodes in 3 months not explained", 14)]


@pytest.mark.parametrize("title,days", LIMITS)
def test_how_long_silence_is_not_news(title, days):
    t = {"kind": "order", "title": title, "urgent": False, "due_on": None}
    assert overlooked_after(t) == days
    assert overlooked_after({**t, "kind": "referral"}) == min(14, days)      # a referral never waits longer
    assert overlooked_after({**t, "due_on": D}) == 14 and overlooked_after({**t, "urgent": True}) == 0


def test_a_physician_hears_when_nobody_touches_it(env, h):
    c = env["client"]
    eid, pid, body = referral(env, h, "Refer to cornea OD. Refer to retina OD today. Order OCT macula OU. Order visual field OU. Start latanoprost OD qhs.")
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    assert len(owner_rows(env, "UPDATE tasks SET title = 'Repeat visual field OU in 6 months' WHERE patient_id = %s AND title ILIKE '%%visual field%%' RETURNING task_id", pid)) == 1
    seen = lambda: [t["title"] for t in c.get("/tasks/overlooked", headers=h["provider"]).json() if t["patient_id"] == pid]
    late = lambda days: owner_rows(env, "UPDATE tasks SET created_at = now() - %s * interval '1 day', due_on = CASE WHEN urgent THEN current_date - %s END "
                                        "WHERE patient_id = %s AND status = 'open' RETURNING task_id", days, days, pid)
    assert len(late(0)) == 5 and seen() == []                  # today is still in time
    late(1)
    assert [t for t in seen() if "retina" in t] == seen() != []
    late(3)
    assert len(seen()) == 2 and "latanoprost" in seen()[1]     # the urgent one stays first
    late(14)
    assert len(seen()) == 2
    late(15)
    assert len(seen()) == 4 and not any("6 months" in t for t in seen())
    late(194)
    assert len(seen()) == 4
    late(195)
    assert len(seen()) == 5
    # any word from the staff takes it off: on hold until a day, and back again once that day passes in silence
    [retina] = [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["patient_id"] == pid and t["urgent"]]
    r = c.post(f"/tasks/{retina['task_id']}/done", headers=h["frontdesk"], json={"outcome": "waiting", "resolution": "Called, slot tomorrow", "check_on": str(dt.date.today() + dt.timedelta(days=1))})
    assert r.status_code == 200 and not any("retina" in t for t in seen())
    owner_rows(env, "UPDATE tasks SET due_on = current_date - 1 WHERE task_id = %s RETURNING task_id", retina["task_id"])
    assert any("retina" in t for t in seen())
    assert c.post(f"/tasks/{retina['task_id']}/done", headers=h["frontdesk"], json={"outcome": "done", "resolution": "Dr. Lee: no tear"}).status_code == 200
    assert not any("retina" in t for t in seen())
