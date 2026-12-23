"""Orders and the next visit: late only after that visit, closed by the scan that answers them and by nothing else (app/scan_orders.py)."""
import datetime as dt

import psycopg
import pytest

from app import scan_orders
from app.returns import return_days
from tests.test_imaging import png, store, study, up  # noqa: F401
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_task_outcomes import close

PLAN = "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 4 months. Order OCT macula OU."
FIELD = "Visual field at next visit"


@pytest.fixture(autouse=True)
def files(store):  # noqa: F811
    pass


def ordered(env, h, title=FIELD, eye="OU", ago=30, plan=PLAN, **task):
    """A visit signed `ago` days ago with one order: (patient, visit, order, its return visit)."""
    eid, pid, _, body = new_visit(env["client"], h, plan)
    r = sign(env["client"], h, eid, body)
    assert r.status_code == 200, r.text
    with psycopg.connect(env["owner"]) as o:
        o.execute("SET session_replication_role = replica")   # a signed visit cannot be changed otherwise
        o.execute("UPDATE encounters SET date_of_service = date_of_service - %s WHERE encounter_id = %s", (ago, eid))
        o.execute("UPDATE recalls SET due_on = due_on - %s WHERE encounter_id = %s", (ago, eid))
        o.execute("UPDATE tasks SET created_at = created_at - make_interval(days => %s) WHERE encounter_id = %s", (ago, eid))
        for k, v in {"title": title, "eye": eye, **task}.items():   # the title as another draft might have written it
            o.execute(f"UPDATE tasks SET {k} = %s WHERE encounter_id = %s AND kind = 'order'", (v, eid))
    [t] = owner_rows(env, "SELECT * FROM tasks WHERE encounter_id = %s AND kind = 'order'", eid)
    return pid, eid, t, (owner_rows(env, "SELECT * FROM recalls WHERE encounter_id = %s ORDER BY due_on", eid) or [None])[0]


def visit(env, h, pid, ago=0):
    eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    if ago:
        owner_rows(env, "UPDATE encounters SET date_of_service = date_of_service - %s WHERE encounter_id = %s RETURNING 1", ago, eid)
    return eid


def late(env, h, pid):
    return [t["title"] for t in env["client"].get("/tasks/overlooked", headers=h["provider"]).json() if t["patient_id"] == pid]


def now(env, t):
    return owner_rows(env, "SELECT * FROM tasks WHERE task_id = %s", t["task_id"])[0]


def to_read(env, h, pid):
    return [t["title"] for t in env["client"].get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]


def scan(env, h, pid, eyes=("OU",), study_eye="OU", seed=1, **kw):
    s = study(env["client"], h, pid, kind="visual_field", eye=study_eye, **kw) if "kind" not in kw else study(env["client"], h, pid, eye=study_eye, **kw)
    out = []
    for i, eye in enumerate(eyes):
        r = up(env["client"], h, s["study_id"], png(seed + i), "image/png", eye=eye)
        assert r.status_code == 201, r.text
        out += [x["instance_id"] for x in r.json()["instances"] if x["instance_id"] not in out]
    return s["study_id"], out


# ---------- late only after the next visit ----------

def test_an_order_for_the_next_visit_is_not_late_before_it(env, h):
    pid, _, t, recall = ordered(env, h)
    assert late(env, h, pid) == []                                   # 30 days on, the return is in 4 months
    visit(env, h, pid)
    assert late(env, h, pid) == []                                   # the visit is today
    visit(env, h, pid, ago=1)
    assert late(env, h, pid) == [FIELD]                              # that visit has passed and nobody did it


def test_a_next_visit_nobody_books_still_brings_it_up(env, h):
    pid, eid, t, recall = ordered(env, h, ago=120 + 30)
    assert late(env, h, pid) == []                                   # a quarter of the interval past the day: still time to book
    owner_rows(env, "UPDATE recalls SET due_on = due_on - 1 WHERE recall_id = %s RETURNING 1", recall["recall_id"])
    assert sorted(late(env, h, pid)) == ["Return visit not booked: cataract OS", FIELD]
    assert env["client"].post(f"/recalls/{recall['recall_id']}/close", headers=h["provider"], json={"reason": "moved away"}).status_code == 200
    assert late(env, h, pid) == [FIELD]                              # nobody is coming back: the order is all that is left


def test_booked_means_not_late_until_the_appointment_is_missed(env, h):
    pid, _, t, recall = ordered(env, h, ago=170)
    assert FIELD in late(env, h, pid)
    a = env["client"].post(f"/recalls/{recall['recall_id']}/schedule", headers=h["frontdesk"],
                           json={"starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3)).isoformat()}).json()
    assert late(env, h, pid) == []
    owner_rows(env, "UPDATE appointments SET starts_at = starts_at - interval '4 days' WHERE appointment_id = %s RETURNING 1", a["appointment_id"])
    assert FIELD in late(env, h, pid)


@pytest.mark.parametrize("case", ["no return in the plan", "cancelled visit", "put off", "blood test", "plain order"])
def test_when_in_doubt_it_is_asked_about_as_before(env, h, case):
    title = {"blood test": "ESR at next visit", "plain order": "OCT macula"}.get(case, FIELD)
    pid, _, t, recall = ordered(env, h, title=title, plan=PLAN.replace("return 4 months", "observe") if case == "no return in the plan" else PLAN,
                                **({"due_on": dt.date.today() - dt.timedelta(days=15)} if case == "put off" else {}))
    if case == "cancelled visit":                                    # a visit that did not take place is not the next visit
        assert env["client"].post(f"/encounters/{visit(env, h, pid, ago=1)}/cancel", headers=h["provider"], json={"reason": "opened by mistake"}).status_code == 200
        assert late(env, h, pid) == []
    else:
        assert late(env, h, pid) == [title]


# ---------- the scan closes its order ----------

def test_the_scan_closes_its_order_and_is_the_one_thing_to_read(env, h):
    pid, _, t, _ = ordered(env, h)
    eid = visit(env, h, pid)
    _, [iid] = scan(env, h, pid, encounter_id=eid)
    done = now(env, t)
    assert done["status"] == "done" and done["resolution"] == f"Closed by the system, scan filed: Visual field OU of {dt.date.today()}" and done["done_by"]
    assert to_read(env, h, pid) == []                                # the scan stands in the visit; no second task about it
    context = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]
    assert not [x for x in context["open_tasks"] if x["title"] == FIELD]
    # the wrong patient's scan: off the chart, and the order is open again
    assert env["client"].post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "another patient's"}).status_code == 200
    again = now(env, t)
    assert (again["status"], again["resolution"], again["done_at"], again["due_on"]) == ("open", None, None, dt.date.today()) and "take it again" in again["detail"]


def test_one_eye_does_not_close_an_order_for_both(env, h):
    pid, _, t, _ = ordered(env, h)
    eid = visit(env, h, pid)
    _, [right] = scan(env, h, pid, ["OD"], "OU", encounter_id=eid)   # a study "of both eyes" that holds one picture
    assert now(env, t)["status"] == "open"
    scan(env, h, pid, ["OS"], "OS", seed=5, encounter_id=eid)        # the other eye, filed as a study of its own
    assert now(env, t)["status"] == "done"
    env["client"].post(f"/imaging/instances/{right}/remove", headers=h["provider"], json={"reason": "unusable"})
    assert now(env, t)["status"] == "open"


def test_an_order_closed_by_a_person_is_never_opened_by_the_system(env, h):
    pid, _, t, _ = ordered(env, h)
    assert close(env, h, "technician", t, resolution="Done, unreliable").status_code == 200
    _, [iid] = scan(env, h, pid, encounter_id=visit(env, h, pid))
    env["client"].post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "unusable"})
    assert (now(env, t)["status"], now(env, t)["resolution"]) == ("done", "Done, unreliable")


def test_still_waiting_ends_with_the_scan(env, h):
    pid, _, t, _ = ordered(env, h, ago=100)
    assert close(env, h, "technician", t, outcome="waiting", resolution="machine down", check_on=str(dt.date.today() + dt.timedelta(days=5))).status_code == 200
    assert to_read(env, h, pid) == [f"Still waiting: {FIELD}"]
    scan(env, h, pid, encounter_id=visit(env, h, pid))
    assert to_read(env, h, pid) == [] and now(env, t)["status"] == "done"


@pytest.mark.parametrize("why,order,filed", [
    ("another test", {}, {"kind": "oct_nerve"}),
    ("another eye", {"eye": "OD"}, {"eyes": ["OS"], "study_eye": "OS"}),
    ("eye not known", {}, {"eyes": ["unknown"], "study_eye": "unknown"}),
    ("no eye ordered", {"eye": "NA"}, {}),
    ("eye in the title is another one", {"title": "Visual field left eye", "eye": "OD"}, {"eyes": ["OD"], "study_eye": "OD"}),
    ("two tests", {"title": "Visual field and OCT macula at next visit"}, {}),
    ("a special field", {"title": "Visual field 10-2 at next visit"}, {}),
    ("a condition", {"title": "Visual field at next visit if pressure is up"}, {}),
    ("much too early", {"title": "Visual field in 6 months"}, {}),
    ("urgent", {"urgent": True}, {}),
    ("the day it was ordered", {"ago": 0}, {}),
    ("an old field sent in", {}, {"study_at": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=300)).isoformat()}),
    ("no date and no visit", {}, {"no_visit": True}),
])
def test_when_unsure_the_order_stays_open(env, h, why, order, filed):
    pid, _, t, _ = ordered(env, h, **order)
    filed = dict(filed)
    if not filed.pop("no_visit", False):
        filed["encounter_id"] = visit(env, h, pid)
    scan(env, h, pid, **filed)
    assert now(env, t)["status"] == "open", why


def test_an_order_for_a_later_time_is_met_near_that_time(env, h):
    pid, _, t, _ = ordered(env, h, title="Repeat visual field in 4 weeks", ago=25)
    scan(env, h, pid, encounter_id=visit(env, h, pid))
    assert now(env, t)["status"] == "done"


@pytest.mark.parametrize("title,eye,kind", [
    ("Visual field both eyes", "OU", "visual_field"), ("HVF 24-2, both eyes, at the next visit", "OU", "visual_field"), ("OCT nerve both eyes", "OU", "oct_nerve"),
    ("Order OCT of the optic nerve OD", "OD", "oct_nerve"), ("OCT macula left eye.", "OS", "oct_macula"), ("Repeat OCT macula in six months", "OU", "oct_macula"),
    ("Fundus photos next visit", "OU", "fundus_photo"), ("OCT", "OU", None), ("OCT angiography macula", "OU", None), ("Confrontation visual field", "OU", None),
    ("Compare visual field at next visit", "OU", None), ("No visual field at next visit", "OU", None), ("OCT anterior segment", "OU", None), ("Visual field right or left eye", "OD", None)])
def test_which_scan_an_order_means(title, eye, kind):
    found = scan_orders.scan_of(title, eye)
    assert (found and found[0]) == kind


@pytest.mark.parametrize("title,yes", [
    ("Visual field at next visit", True), ("OCT macula and visual field at the next visit", True), ("Dilated exam next visit", True), ("Visual field OU at her next follow-up visit.", True),
    ("Visual field before next visit", False), ("MRI at next visit", False), ("Visual field", False), ("Visual field today, OCT at next visit", False),
    ("Visual field at next visit if IOP is up", False), ("Next visit", False), ("Visual field after next visit", False), ("Visual field in 2 weeks, before next visit", False),
    ("OCT macula, visual field next visit", False), ("Repeat pressure check, OCT next visit", False), ("HVF 24-2, both eyes, at the next visit", True)])
def test_which_orders_wait_for_the_next_visit(title, yes):
    assert scan_orders.at_next_visit(title) is yes


# ---------- a condition books nothing ----------

@pytest.mark.parametrize("follow_up,plan,days", [
    ("tomorrow", "Return tomorrow. Refer to cornea if not better in two days.", [1]),
    ("tomorrow", "Refer to cornea if not better in 2 days", [1]),
    (None, "Return tomorrow. Refer to cornea if it is not better in two weeks.", [1]),
    ("Return tomorrow. Refer to cornea if not better in 2 days", "", [1]),
    (None, "Return in 1 week. Refer to retina if not improved within 2 weeks.", [7]),
    # nobody would see the patient by then: the day stays
    (None, "Refer to cornea if not better in two days.", [2]),
    (None, "Refer to cornea if not better in 3 days. Return in 2 weeks.", [3, 14]),
    # what happens at that day happens here: a visit
    (None, "If macular edema persists in 4 weeks, repeat the injection. Annual exam in 1 year.", [28, 365]),
    (None, "Return tomorrow. If not healed in 2 days, replace the lens.", [1, 2]),
    (None, "If the field is not getting worse in 4 months, continue. Annual exam in 1 year.", [120, 365]),
    (None, "Come in if not better in 1 week. Annual exam in 1 year.", [7, 365]),
    (None, "Call if worse in 6 months return for dilated exam", [180]),
    (None, "If worse in 1 week return, otherwise 3 months", [7]),
    ("2 days", "Refer to cornea if not better in two days.", [2]),
    # the patient is seen here before anybody refers them
    ("Recheck and refer to retina if not improved in 6 weeks.", "Return in 1 week. Recheck and refer to retina if not improved in 6 weeks.", [42]),
    (None, "Return tomorrow for pressure check. I will see him again and refer to glaucoma if not better in 2 weeks.", [1, 14]),
    (None, "Return tomorrow. Repeat the OCT here and refer to retina if not improved in 4 weeks.", [1, 28]),
    (None, "Return tomorrow. Refer to retina and repeat the OCT if not improved in 4 weeks.", [1, 28]),
    (None, "Return tomorrow. Do not refer if not better in 2 weeks.", [1, 14]),
    # an interval that is no visit does not stand in for one
    (None, "Refer to cornea if not better in 2 weeks. Out of work for 2 days.", [14]),
    (None, "Refer to cornea if not better in 2 weeks. Symptoms began 2 days ago.", [14]),
    (None, "Refer to cornea if not better in 2 weeks. Moxifloxacin four times a day for 1 week.", [14])])
def test_a_condition_books_no_visit(follow_up, plan, days):
    assert return_days(follow_up, plan) == days


# ---------- found by the first review ----------

def test_an_order_repeated_today_is_not_met_by_an_older_scan(env, h):
    pid, _, t, _ = ordered(env, h, title="Visual field", ago=60, detail=f"Ordered again on {dt.date.today()}.")
    scan(env, h, pid, study_at=(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30)).isoformat())
    assert now(env, t)["status"] == "open"


def test_a_nearer_return_closed_without_a_visit_does_not_hide_the_order(env, h):
    pid, _, t, recall = ordered(env, h, ago=40, plan=PLAN.replace("return 4 months", "return 2 months, then 1 year"))
    assert late(env, h, pid) == []
    assert env["client"].post(f"/recalls/{recall['recall_id']}/close", headers=h["provider"], json={"reason": "declined"}).status_code == 200
    assert late(env, h, pid) == [FIELD]


def test_a_cancelled_visit_keeps_its_scan_and_the_order_closed(env, h):
    pid, _, t, _ = ordered(env, h)
    eid = visit(env, h, pid)
    _, [iid] = scan(env, h, pid, encounter_id=eid)
    r = env["client"].post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "opened by mistake", "seen": ["images", "an imaging order"]})
    assert r.status_code == 200, r.text
    scan(env, h, pid, ["OD"], "OD", seed=9, kind="fundus_photo")
    assert now(env, t)["status"] == "done"                            # the field is still on the chart


def test_one_late_scan_does_not_close_two_orders_for_two_times(env, h):
    pid, eid, t, _ = ordered(env, h, title="Visual field in 4 weeks", ago=70)
    [t2] = owner_rows(env, "INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, eye, role) SELECT clinic_id, patient_id, encounter_id, kind, "
                      "'Visual field in 3 months', eye, role FROM tasks WHERE task_id = %s RETURNING *", t["task_id"])
    scan(env, h, pid, encounter_id=visit(env, h, pid))
    assert (now(env, t)["status"], now(env, t2)["status"]) == ("done", "open")


def test_an_absurd_time_never_stops_an_upload(env, h):
    pid, _, t, _ = ordered(env, h, title="Visual field in 20000 years")
    scan(env, h, pid)
    assert now(env, t)["status"] == "open"


def test_signing_and_an_upload_lock_orders_in_one_order():
    assert scan_orders.lock_key("Visual field.", "OD") == scan_orders.lock_key("visual field", "OD") < scan_orders.lock_key("visual field", "OS")
    assert scan_orders.lock_key("hvf", None) < scan_orders.lock_key("HVF", "OD")


def test_a_scan_from_before_a_late_signature_does_not_close_the_order(env, h):
    pid, eid, t, _ = ordered(env, h, title="Visual field", ago=3)
    owner_rows(env, "UPDATE tasks SET created_at = now() WHERE task_id = %s RETURNING 1", t["task_id"])      # signed today
    scan(env, h, pid, study_at=(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).isoformat())
    assert now(env, t)["status"] == "open"
