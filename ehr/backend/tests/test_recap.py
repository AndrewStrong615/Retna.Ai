"""What is different since the last visit (app/recap.py) and what the chart holds beside a pressure that is clearly up (app/pressure_change.py): dated facts, never a reason, never advice,
and nothing when there is nothing to say."""
import datetime as dt
import random
import uuid

import psycopg
import pytest

from app import pressure_change as pc
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_pressure import NONE, glaucoma, set_target, visit

T = dt.date.today()
D = lambda n: T - dt.timedelta(days=n)      # noqa: E731


# ---------- which drugs ----------

@pytest.mark.parametrize("name", ["Pred Forte", "prednisolone acetate 1%", "Durezol", "Lotemax SM 0.38%", "FML", "TobraDex", "Maxitrol", "Zylet", "dexamethasone 0.1%", "prednisone 40 mg", "Medrol dose pack"])
def test_steroids(name):
    assert pc.steroid(name) and not pc.lowers(name)


@pytest.mark.parametrize("name", ["Flonase", "budesonide inhaler", "hydrocortisone cream 1%", "ketorolac", "moxifloxacin", "Restasis", "artificial tears", "Ozurdex", "Triesence"])
def test_not_a_steroid_drop(name):      # what is given into the eye stands with the treatments
    assert not pc.steroid(name)


@pytest.mark.parametrize("name, n", [("Xalatan", 1), ("latanoprost 0.005%", 1), ("timolol 0.5%", 1), ("Cosopt PF", 2), ("Combigan", 2), ("Rocklatan", 2), ("Rhopressa", 1), ("Vyzulta", 1), ("Diamox 250 mg", 1), ("pilocarpine 1%", 1), ("Omlonti", 1)])
def test_drugs_that_lower_the_pressure(name, n):
    assert len(pc.lowers(name)) == n and not pc.steroid(name)


@pytest.mark.parametrize("name", ["Lumify", "brimonidine 0.025%", "Mirvaso", "Latisse", "Vuity", "Qlosi", "pilocarpine 5 mg tablet", "Salagen", "atenolol 25 mg", "metoprolol", "Pred Forte", "artificial tears"])
def test_drugs_that_are_taken_for_something_else(name):
    assert not pc.lowers(name)


@pytest.mark.parametrize("now, was, target, up", [(29, 16, None, True), (22, 16, None, True), (21, 16, None, False), (21, 16, 18, True), (18, 16, 18, False), (21, 21, 18, True), (21, 24, 18, False), (12, 6, 18, True), (12, 4, None, False), (24, 4, None, True), (19, 4, 18, True), (13, 6, None, True), (16, 29, None, False)])
def test_clearly_up(now, was, target, up):
    assert pc.is_up(now, was, target) is up


# ---------- the list of medications, against a second account kept day by day ----------

def med(name, eye="OD", since=30, until=None, by="signed visit", sig="", stopped_encounter=None):
    return {"name": name, "eye": eye, "sig": sig, "since": D(since), "until": None if until is None else D(until), "source": by, "encounter_id": "e" if by == "signed visit" else None, "stopped_encounter": stopped_encounter}


def say(facts):
    return [(f["text"], (T - f["on"]).days, f["until"] and (T - f["until"]).days) for f in facts]


def test_a_steroid_and_since_when():
    s = lambda meds, eye="OD", since=38: say(pc._steroids(sorted(meds, key=lambda m: m["since"]), eye, D(since)))      # noqa: E731
    assert s([med("Pred Forte", since=38)]) == [("Pred Forte (steroid) prescribed", 38, None)]
    assert s([med("Pred Forte", since=38)], "OS") == []
    assert s([med("Pred Forte", since=60)]) == [("Pred Forte (steroid) on the list since", 60, None)]      # it was running before: steroids take weeks
    assert s([med("Pred Forte", since=60, until=39)]) == [] and s([med("Pred Forte", since=60, until=20)]) == [("Pred Forte (steroid) on the list since", 60, 20)]
    assert s([med("Pred Forte", since=10, by="technician")]) == [("Pred Forte (steroid) added to the list", 10, None)]
    assert s([med("Pred Forte", since=10, by="old system")]) == []
    assert s([med("Pred Forte", since=10, eye="NA")]) == [("Pred Forte (steroid, no eye named) prescribed", 10, None)]
    assert s([med("prednisone 20 mg", since=10, eye="NA")]) == [("prednisone 20 mg (steroid tablet) prescribed", 10, None)]
    # a taper is one steroid, and so is what is left of a line for both eyes
    assert s([med("Pred Forte", since=30, until=20), med("Pred Forte", since=20, until=10), med("Pred Forte", since=10)]) == [("Pred Forte (steroid) prescribed", 30, None)]
    # another name is another line: the day, the end and the eye of one are never said of the other
    assert s([med("TobraDex", since=60), med("Maxitrol", since=30, until=20)]) == [("TobraDex (steroid) on the list since", 60, None), ("Maxitrol (steroid) prescribed", 30, 20)]
    assert s([med("Pred Forte", since=38), med("Pred Mild", since=10)]) == [("Pred Forte (steroid) prescribed", 38, None), ("Pred Mild (steroid) prescribed", 10, None)]
    assert s([med("Pred Forte", "OU", since=20), med("Pred Forte", "NA", since=10)]) == [("Pred Forte (steroid) prescribed", 20, None)]
    assert s([med("Dextenza 0.4 mg", "OD", since=10)]) == [("Dextenza 0.4 mg (steroid) prescribed", 10, None)]
    assert s([med("prednisolone 1% (10 mg per mL)", "NA", since=10)]) == [("prednisolone 1% (10 mg per mL) (steroid, no eye named) prescribed", 10, None)]
    assert s([med("Pred Forte", "OU", since=30, until=20), med("Pred Forte", "OS", since=20)], "OS") == [("Pred Forte (steroid) prescribed", 30, None)]
    assert s([med("Pred Forte", "OU", since=30, until=20), med("Pred Forte", "OS", since=20)], "OD") == [("Pred Forte (steroid) prescribed", 30, 20)]


def test_a_stopped_pressure_drop():
    s = lambda meds, eye="OD", since=38: [(*x[:2], f["note"]) for f in pc._stopped(meds, eye, D(since)) for x in say([f])]      # noqa: E731
    assert s([med("timolol 0.5%", since=90, until=20, stopped_encounter="e")]) == [("timolol 0.5% stopped", 20, None)]
    assert s([med("timolol 0.5%", since=90, until=20)]) == [("timolol 0.5% taken off the list", 20, None)]
    assert s([med("timolol 0.5%", since=90, until=39)]) == [] and s([med("timolol 0.5%", "OS", since=90, until=20)]) == []
    assert s([med("timolol 0.5%", since=90, until=20), med("timolol 0.25%", since=20)]) == []                                   # still taken
    assert s([med("timolol 0.5%", since=90, until=20), med("Cosopt", since=20)]) == []
    assert s([med("Cosopt", since=90, until=20), med("timolol 0.5%", since=20)]) == [("Cosopt taken off the list", 20, "timolol 0.5% started that day")]
    assert s([med("Xalatan", since=90, until=20), med("Vyzulta", since=20)]) == [("Xalatan taken off the list", 20, "Vyzulta started that day")]
    split = [med("timolol 0.5%", "OU", since=90, until=20, stopped_encounter="e"), med("timolol 0.5%", "OS", since=20)]
    assert s(split) == [("timolol 0.5% stopped", 20, None)] and s(split, "OS") == []


def test_random_lists_against_an_account_kept_day_by_day():
    r = random.Random(193)
    names = ["timolol 0.5%", "Cosopt", "Combigan", "latanoprost", "Pred Forte", "prednisolone 1%", "TobraDex", "tears"]
    for _ in range(4000):
        meds = []
        for _ in range(r.randint(1, 6)):
            a = r.randint(1, 100)
            meds.append(med(r.choice(names), r.choice(["OD", "OS", "OU", "NA"]), a, r.choice([None, r.randint(0, a)])))
        meds.sort(key=lambda m: m["since"])
        since, eye = r.randint(1, 100), r.choice(["OD", "OS"])
        mine = [m for m in meds if m["eye"] in (eye, "OU", "NA")]
        on = lambda day, what: any(m["since"] <= D(day) and (m["until"] is None or D(day) <= m["until"]) and (what == m["name"] or what in pc.lowers(m["name"])) for m in mine)      # noqa: E731,B023
        steroids = {(x, y) for x in ("Pred Forte", "prednisolone 1%", "TobraDex") for y in range(since + 1) if on(y, x)}
        told = {(x, y) for f in pc._steroids(meds, eye, D(since)) for x in [f["text"].split(" (")[0]] for y in range(since + 1) if D(y) >= f["on"] and (f["until"] is None or D(y) <= f["until"])}
        assert steroids == told, (meds, since, eye)
        gone = {x for x in ("timolol", "dorzolamide", "brimonidine", "latanoprost") if any(on(y, x) for y in range(since + 1)) and not any(m["until"] is None and x in pc.lowers(m["name"]) for m in mine)}
        stopped = set().union(*(pc.lowers(f["rows"][0]["name"]) for f in pc._stopped(meds, eye, D(since)))) if any(True for _ in pc._stopped(meds, eye, D(since))) else set()
        assert gone <= stopped, (meds, since, eye)
        for f in pc._stopped(meds, eye, D(since)):
            assert pc.lowers(f["rows"][0]["name"]) & gone, (meds, since, eye)


# ---------- through the server ----------

def owner(env, q, *a):
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute(q, a)


def listed(env, pid, name, eye, since, until=None, visit=None, source="signed visit", **more):
    """A line of the medication list that was there from one day on."""
    owner(env, "INSERT INTO medications (clinic_id, patient_id, encounter_id, name, eye, sig, erx_status, source, recorded_at, status, stopped_at, stopped_reason, mistake) "
          "SELECT clinic_id, patient_id, %s, %s, %s, '1 drop', 'n/a', %s, %s, %s, %s, %s, %s FROM patients WHERE patient_id = %s",
          visit, name, eye, source, D(since), "stopped" if until is not None else "active", None if until is None else D(until), None if until is None else "x", more.get("mistake", False), pid)


def open_visit(env, h, pid, **tech):
    c = env["client"]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    if tech:
        assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=tech).status_code == 200
    return eid


def lines(env, h, eid, kind=None):
    r = env["client"].get(f"/encounters/{eid}/recap", headers=h["provider"])
    assert r.status_code == 200, r.text
    return [(x["eye"], x["text"], x["quote"]) for x in r.json()["lines"] if kind in (None, x["kind"])]


def at(n):
    return "today" if n == 0 else f"{D(n):%b} {D(n).day}, {D(n).year}"


def signed_back_then(env, eid, n, began="09:00", signed="12:00"):
    """visit() signs now; this one was signed on its own day."""
    owner(env, "ALTER TABLE encounters DISABLE TRIGGER USER")
    owner(env, "UPDATE encounters SET signed_at = %s::date + %s::time, created_at = %s::date + %s::time WHERE encounter_id = %s", D(n), signed, D(n), began, eid)
    owner(env, "ALTER TABLE encounters ENABLE TRIGGER USER")


def back(env, h, n, pid=None, **kw):
    pid, eid = visit(env, h, pid, day=D(n), **kw)
    signed_back_then(env, eid, n)
    return pid, eid


def test_the_visit_of_the_audit(env, h):
    """29 after 16: Pred Forte was started five weeks ago, and the plan said what to do."""
    words = "If the pressure is above 24 next visit, start timolol."
    pid, last = back(env, h, 38, plan=f"Pred Forte four times a day right eye. {words} Return in 5 weeks.", iop_od=16, iop_os=15)
    listed(env, pid, "Pred Forte", "OD", 36, visit=last)                                     # signed two days late: the day of the visit counts
    eid = open_visit(env, h, pid, iop_od=29, iop_os=15)
    assert lines(env, h, eid) == [("OD", f"Pressure 29, was 16 on {at(38)}. On the chart: Pred Forte (steroid) prescribed {at(38)}", None)]
    # not clearly up, measured lower, or not measured: nothing at all
    for v in ({"iop_od": 21, "iop_os": 15}, {"iop_od": 12, "iop_os": 15}, {}):
        assert lines(env, h, open_visit(env, h, pid, **v)) == []
    assert owner_rows(env, "SELECT 1 FROM audit_logs a JOIN medications m ON m.med_id::text = a.record_id WHERE m.patient_id = %s AND a.action = 'READ' AND a.detail->>'route' LIKE '%%recap'", pid)


def test_a_first_visit_has_none(env, h):
    pid = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "First", "last_name": "Recap", "dob": "1950-01-01"}).json()["patient_id"]
    listed(env, pid, "Pred Forte", "OD", 10, source="staff")
    r = env["client"].get(f"/encounters/{open_visit(env, h, pid, iop_od=45, va_cc_od='20/200')}/recap", headers=h["provider"]).json()
    assert r == {"since": None, "lines": []}


def test_a_pressure_with_nothing_beside_it_is_left_to_the_page_and_each_eye_for_itself(env, h):
    pid, _ = back(env, h, 60, iop_od=16, iop_os=15)
    assert lines(env, h, open_visit(env, h, pid, iop_od=26, iop_os=25, va_cc_od="20/60")) == []
    listed(env, pid, "timolol 0.5%", "OS", 400, until=20)
    assert lines(env, h, open_visit(env, h, pid, iop_od=17, iop_os=25)) == [("OS", f"Pressure 25, was 15 on {at(60)}. On the chart: timolol 0.5% taken off the list {at(20)}", None)]


def test_above_the_target_is_enough(env, h):
    pid, _ = back(env, h, 60, iop_od=16, iop_os=15)
    listed(env, pid, "Durezol", "OD", 20)
    assert lines(env, h, open_visit(env, h, pid, iop_od=20), "pressure") == []
    glaucoma(env, h, pid)
    assert set_target(env, h, pid, {"OD": 18}, NONE).status_code == 201
    assert [x[0] for x in lines(env, h, open_visit(env, h, pid, iop_od=20), "pressure")] == ["OD"]
    assert ", target 18. On the chart" in lines(env, h, open_visit(env, h, pid, iop_od=20), "pressure")[0][1]
    assert lines(env, h, open_visit(env, h, pid, iop_od=18), "pressure") == []


def test_steroid_given_into_the_eye_and_what_does_not_count(env, h):
    c = env["client"]
    pid, _ = back(env, h, 30, iop_od=16, iop_os=15)
    for drug, eye, days in (("Ozurdex", "OD", 50), ("Eylea", "OD", 20), ("triamcinolone", "OD", 400), ("Triesence", "OS", 10)):
        r = c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "drug": drug, "eye": eye, "done_on": str(D(days))})
        assert r.status_code == 201, r.text
    listed(env, pid, "Pred Forte", "OS", 20)
    listed(env, pid, "Durezol", "OD", 20, until=10, mistake=True)
    listed(env, pid, "Lotemax", "OD", 20, source="old system")
    assert lines(env, h, open_visit(env, h, pid, iop_od=29), "pressure") == [("OD", f"Pressure 29, was 16 on {at(30)}. On the chart: Ozurdex (steroid, given into the eye) {at(50)}", None)]


def test_an_amended_visit_says_so(env, h):
    pid, last = back(env, h, 38, plan="If the pressure is above 24, start timolol.", iop_od=16)
    listed(env, pid, "Durezol", "OD", 20)
    assert env["client"].post(f"/encounters/{last}/amend", headers=h["provider"], json={"text": "Start dorzolamide, not timolol."}).status_code in (200, 201)
    assert [t for _, t, _ in lines(env, h, open_visit(env, h, pid, iop_od=29))] == [f"Pressure 29, was 16 on {at(38)} (note corrected later). On the chart: Durezol (steroid) added to the list {at(20)}"]


def test_only_what_was_added_for_the_other_eye_is_said_again(env, h):
    pid, _ = back(env, h, 60, iop_od=16, iop_os=15)
    listed(env, pid, "timolol 0.5%", "OD", 400, until=20)
    listed(env, pid, "timolol", "OS", 15, source="staff")
    listed(env, pid, "Pred Forte", "OD", 20, source="staff")
    listed(env, pid, "Pred Forte", "OS", 3, source="staff")
    said = lines(env, h, open_visit(env, h, pid, iop_od=29, iop_os=15))
    assert [x[0] for x in said] == ["OD", None] and "Pred Forte (steroid) added to the list" in said[0][1]
    assert said[1][1] == f"Added to the medication list: Pred Forte, left eye ({at(3)}); timolol, left eye ({at(15)})"


def test_a_steroid_raised_at_the_last_visit_though_its_first_line_came_from_the_old_system(env, h):
    pid, last = back(env, h, 38, iop_od=16)
    listed(env, pid, "Pred Forte", "OD", 200, until=38, source="old system")
    listed(env, pid, "Pred Forte", "OD", 38, visit=last)
    assert lines(env, h, open_visit(env, h, pid, iop_od=29)) == [("OD", f"Pressure 29, was 16 on {at(38)}. On the chart: Pred Forte (steroid) prescribed {at(38)}", None)]


def test_an_implant_that_lasts_for_years(env, h):
    pid, _ = back(env, h, 60, iop_od=16)
    for drug, days in (("Iluvien", 800), ("Ozurdex", 400)):
        assert env["client"].post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal implant", "drug": drug, "eye": "OD", "done_on": str(D(days))}).status_code == 201
    assert lines(env, h, open_visit(env, h, pid, iop_od=29)) == [("OD", f"Pressure 29, was 16 on {at(60)}. On the chart: Iluvien (steroid, given into the eye) {at(800)}", None)]


def test_injections_beside_the_eye_are_named_as_what_they_were(env, h):
    pid, _ = back(env, h, 60, iop_od=16)
    assert env["client"].post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Chalazion injection", "drug": "Kenalog", "eye": "OD", "done_on": str(D(20))}).status_code == 201
    assert lines(env, h, open_visit(env, h, pid, iop_od=29)) == [("OD", f"Pressure 29, was 16 on {at(60)}. On the chart: Kenalog (steroid, chalazion injection) {at(20)}", None)]


def test_an_open_visit_of_yesterday_is_read_today(env, h):
    pid, _ = back(env, h, 60, iop_od=16)
    listed(env, pid, "Pred Forte", "OD", 30, until=0)
    eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": pid, "date_of_service": str(D(1))}).json()["encounter_id"]
    assert env["client"].put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_od": 29}).status_code == 200
    assert lines(env, h, eid)[0][1].endswith(f"added to the list {at(30)}, stopped today") or lines(env, h, eid)[0][1].endswith(f"{at(30)}, stopped today")


def book(env, pid, days, status):
    owner(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, status) SELECT p.clinic_id, p.patient_id, u.user_id, %s::date + time '10:00', 'check', %s "
          "FROM patients p, users u WHERE p.patient_id = %s AND u.email = 'provider@demo.example'", D(days), status, pid)


def test_missed_appointments(env, h):
    pid, _ = back(env, h, 120)
    eid = open_visit(env, h, pid)
    book(env, pid, 85, "cancelled")
    book(env, pid, 130, "no-show")                       # before that visit
    assert lines(env, h, eid) == []
    book(env, pid, 79, "no-show")
    assert lines(env, h, eid) == [(None, f"Appointment missed {at(79)}", None)]
    book(env, pid, 60, "no-show")
    assert lines(env, h, eid) == [(None, f"2 appointments missed, the last {at(60)}", None)]
    book(env, pid, 50, "left")
    assert lines(env, h, eid)[1] == (None, f"Left without being seen {at(50)}", None)


def test_what_was_added_to_the_lists(env, h):
    c = env["client"]
    pid, last = back(env, h, 90)
    listed(env, pid, "atropine", "OD", 90, visit=last)                                       # by that visit
    listed(env, pid, "metformin", "NA", 200, source="staff")                                 # known then
    listed(env, pid, "lisinopril", "NA", 40, source="old system")
    listed(env, pid, "prednisone 20 mg", "NA", 30, source="staff")
    listed(env, pid, "ketorolac", "OS", 20, source="staff")
    listed(env, pid, "aspirin", "NA", 15, until=10, source="staff")                          # stopped again: stands with the stopped ones
    a = c.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "sulfa"}).json()
    assert c.post(f"/patients/{pid}/problems", headers=h["provider"], json={"description": "asthma"}).status_code == 201
    eid = open_visit(env, h, pid)
    assert lines(env, h, eid) == [(None, "Added to the allergies: sulfa (today)", None), (None, "Added to the problem list: asthma (today)", None),
                                  (None, f"Added to the medication list: ketorolac, left eye ({at(20)}); prednisone 20 mg ({at(30)})", None)]
    assert c.post(f"/allergies/{a['allergy_id']}/remove", headers=h["technician"], json={"reason": "typed on the wrong chart"}).status_code == 200
    assert "sulfa" not in str(lines(env, h, eid))
    for n in range(5):
        listed(env, pid, f"vitamin {n}", "NA", 5, source="staff")
    assert lines(env, h, eid, "added")[-1][1].endswith("; and 3 more")


def call(env, h, pid, said, days, answer=None, words=None, **more):
    cid = str(uuid.uuid4())
    r = env["client"].post(f"/patients/{pid}/calls", headers=h["frontdesk"], json={"call_id": cid, "said": said, **more})
    assert r.status_code in (200, 201), r.text
    if answer:
        owner(env, "INSERT INTO call_answers (clinic_id, call_id, answer, words, answered_by) SELECT c.clinic_id, c.call_id, %s, %s, c.taken_by FROM patient_calls c WHERE c.call_id = %s", answer, words, cid)
    owner(env, "ALTER TABLE patient_calls DISABLE TRIGGER USER")
    owner(env, "UPDATE patient_calls SET taken_at = %s::date + time '11:00' WHERE call_id = %s", D(days), cid)
    owner(env, "ALTER TABLE patient_calls ENABLE TRIGGER USER")
    return cid


def test_worrying_calls(env, h):
    pid, _ = back(env, h, 90)
    call(env, h, pid, "right eye very painful since last night", 100)                        # before that visit
    call(env, h, pid, "needs a copy of the glasses prescription", 50, can_wait=True)                        # an errand
    call(env, h, pid, "severe pain left eye", 45, "mistake", "another patient")
    eid = open_visit(env, h, pid)
    assert lines(env, h, eid) == []
    call(env, h, pid, "new floaters right eye", 40, "line", "use the drops, come if worse")
    call(env, h, pid, "right eye is red and painful", 30, "week")
    assert lines(env, h, eid) == [(None, f"Called {at(30)} (a doctor said: come this week):", "right eye is red and painful"), (None, f"Called {at(40)} (use the drops, come if worse):", "new floaters right eye")]


def test_the_worst_calls_first_and_how_many_more(env, h):
    pid, _ = back(env, h, 90)
    call(env, h, pid, "sudden vision loss left eye", 60, "today", "go to the ER now")
    call(env, h, pid, "severe pain right eye", 50)
    call(env, h, pid, "new glasses not comfortable", 40)
    eid = open_visit(env, h, pid)
    assert [(t, q) for _, t, q in lines(env, h, eid)] == [(f"Called {at(50)} (not answered yet):", "severe pain right eye"), (f"Called {at(60)} (a doctor said: come today: go to the ER now):", "sudden vision loss left eye"), ("and 1 more on the chart", None)]
    # the reason of today hides only the very same words
    owner(env, "UPDATE encounters SET chief_complaint = 'glaucoma follow-up, no severe pain right eye' WHERE encounter_id = %s", eid)
    assert len(lines(env, h, eid)) == 3
    owner(env, "UPDATE encounters SET chief_complaint = 'Severe pain right eye' WHERE encounter_id = %s", eid)
    assert len(lines(env, h, eid)) == 3                                                       # said seven weeks ago, and again today: that is worth knowing
    call(env, h, pid, "severe pain right eye", 3)
    owner(env, "UPDATE encounters SET created_at = now() WHERE encounter_id = %s", eid)
    assert at(3) not in str(lines(env, h, eid))


def test_a_refill_does_not_hide_come_today(env, h):
    pid, _ = back(env, h, 90)
    cid = call(env, h, pid, "severe pain right eye, out of latanoprost", 20, "today", "come now")
    owner(env, "INSERT INTO call_answers (clinic_id, call_id, answer, refills, answered_by) SELECT clinic_id, call_id, 'refill', jsonb_build_array(jsonb_build_object('line', 'latanoprost')), taken_by FROM patient_calls WHERE call_id = %s", cid)
    assert lines(env, h, open_visit(env, h, pid))[0][1] == f"Called {at(20)} (a doctor said: come today: come now):"


def test_the_reason_of_the_last_visit_is_no_news_and_the_apps_own_words_stay_out(env, h):
    pid, last = back(env, h, 30)
    cid = call(env, h, pid, "severe pain right eye since last night", 20, "again", "Look at them before you sign it.")
    eid = open_visit(env, h, pid)
    assert lines(env, h, eid) == [(None, f"Called {at(20)} (not answered yet):", "severe pain right eye since last night")]
    owner(env, "ALTER TABLE patient_calls DISABLE TRIGGER USER")
    owner(env, "WITH a AS (INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, status, encounter_id) SELECT clinic_id, patient_id, provider_id, created_at, 'pain', 'checked-in', encounter_id "
               "FROM encounters WHERE encounter_id = %s RETURNING appointment_id) UPDATE patient_calls SET appointment_id = (SELECT appointment_id FROM a) WHERE call_id = %s", last, cid)
    owner(env, "ALTER TABLE patient_calls ENABLE TRIGGER USER")
    assert lines(env, h, eid) == []


def test_a_call_before_the_last_visit_was_typed_in(env, h):
    pid, last = back(env, h, 40)
    call(env, h, pid, "severe pain right eye", 38)
    owner(env, "ALTER TABLE encounters DISABLE TRIGGER USER")
    owner(env, "UPDATE encounters SET created_at = %s, signed_at = %s WHERE encounter_id = %s", D(35), D(35), last)
    owner(env, "ALTER TABLE encounters ENABLE TRIGGER USER")
    assert len(lines(env, h, open_visit(env, h, pid))) == 1


def test_a_call_on_the_day_of_the_last_visit_after_it_began(env, h):
    pid, last = back(env, h, 40)
    call(env, h, pid, "severe pain right eye after the injection", 40)            # 11:00; the visit began at 9:00
    signed_back_then(env, last, 40, signed="18:00")
    eid = open_visit(env, h, pid)
    assert len(lines(env, h, eid)) == 1
    signed_back_then(env, last, 40, began="12:00", signed="18:00")
    assert lines(env, h, eid) == []


def test_what_is_opened_is_logged(env, h):
    pid, _ = back(env, h, 90)
    call(env, h, pid, "severe pain right eye", 50, "line", "come if worse")
    assert lines(env, h, open_visit(env, h, pid))
    assert len(owner_rows(env, "SELECT 1 FROM audit_logs l JOIN call_answers a ON a.answer_id::text = l.record_id JOIN patient_calls c USING (call_id) WHERE c.patient_id = %s AND l.detail->>'route' LIKE '%%recap'", pid)) == 1


def test_the_same_day_and_the_same_entry_twice(env, h):
    pid, last = back(env, h, 0, iop_od=16)
    listed(env, pid, "Pred Forte", "OD", 0)
    signed_back_then(env, last, 0, "00:00", "00:00")
    assert "was 16 earlier today" in lines(env, h, open_visit(env, h, pid, iop_od=29))[0][1]
    for _ in range(2):
        env["client"].post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "sulfa"})
    assert "Added to the allergies: sulfa (today)" in [t for _, t, _ in lines(env, h, open_visit(env, h, pid))]


def test_a_call_that_stands_at_the_top_already_is_not_said_twice(env, h):
    pid, _ = back(env, h, 90)
    call(env, h, pid, "sudden loss of vision right eye", 0)
    eid = open_visit(env, h, pid)
    owner(env, "UPDATE patient_calls SET taken_at = now() - interval '2 hours' WHERE patient_id = %s", pid)
    u = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["urgent"]
    assert "sudden loss of vision" in str(u) and lines(env, h, eid) == []


def test_who_may_and_when(env, h):
    c = env["client"]
    pid, old = back(env, h, 30)
    eid = open_visit(env, h, pid)
    for who in ("technician", "frontdesk", "biller", "admin"):
        assert c.get(f"/encounters/{eid}/recap", headers=h[who]).status_code == 403
    assert c.get(f"/encounters/{old}/recap", headers=h["provider"]).status_code == 409 and c.get(f"/encounters/{uuid.uuid4()}/recap", headers=h["provider"]).status_code == 404


def test_nothing_from_a_chart_two_people_shared(env, h, monkeypatch):
    from app import join_charts
    pid, _ = back(env, h, 30, iop_od=16)
    listed(env, pid, "Durezol", "OD", 20)
    eid = open_visit(env, h, pid, iop_od=29)
    assert lines(env, h, eid)
    monkeypatch.setattr(join_charts, "mixed_up", lambda *a: ["x"])
    assert lines(env, h, eid) == []


def test_it_never_gives_a_reason_or_advice():
    import inspect

    from app import recap
    code = inspect.getsource(recap).split('"""', 2)[2] + inspect.getsource(pc).split('"""', 2)[2]
    assert not [w for w in ("because", "due to", "caused", "should", "consider ", "recommend") if f'"{w}' in code or f" {w} " in " ".join(x for x in code.split('"')[1::2] if "SELECT" not in x and "\\b" not in x)]
