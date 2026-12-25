"""What has changed since the last pressure (app/pressure_change.py, audit C19.3): dated facts of the chart beside a pressure that is clearly up. Never a reason, never advice,
and nothing when the chart has nothing to say."""
import datetime as dt
import random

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


@pytest.mark.parametrize("name", ["Lumify", "Latisse", "Vuity", "Qlosi", "atenolol 25 mg", "metoprolol", "Pred Forte", "artificial tears"])
def test_drugs_that_are_taken_for_something_else(name):
    assert not pc.lowers(name)


@pytest.mark.parametrize("now, was, target, up", [(29, 16, None, True), (22, 16, None, True), (21, 16, None, False), (21, 16, 18, True), (18, 16, 18, False), (21, 21, 18, True), (21, 24, 18, False), (12, 6, 18, True), (16, 29, None, False)])
def test_clearly_up(now, was, target, up):
    assert pc.is_up(now, was, target) is up


# ---------- the plan of last time ----------

@pytest.mark.parametrize("text, words", [
    ("Pred Forte four times a day right eye. If the pressure is above 24 next visit, start timolol. Return in 5 weeks.", "If the pressure is above 24 next visit, start timolol."),
    ("Add dorzolamide if IOP still above 21.", "Add dorzolamide if IOP still above 21."),
    ("If IOP > 24 start timolol", "If IOP > 24 start timolol"),
    ("Continue drops. SLT if the pressure is not controlled.", "SLT if the pressure is not controlled."),
    ("If the pressure goes up, stop the Pred Forte. Sorry, taper it. Return in 2 weeks.", "If the pressure goes up, stop the Pred Forte. Sorry, taper it."),
    ("If pressure above 24, start timolol. Tears. Actually, make that 26.", "If pressure above 24, start timolol. Actually, make that 26."),
    ("Should the IOP rise, start brimonidine.", "Should the IOP rise, start brimonidine."),
])
def test_the_plan_is_quoted_word_for_word(text, words):
    assert pc.plan(text) == words


@pytest.mark.parametrize("text", ["Return in 5 weeks for pressure check.", "Continue latanoprost.", "If blood pressure is high, see your doctor.", "Call if pain or redness.", "IOP 16 today.", "If vision drops below 20/40, cataract surgery.", "", None])
def test_other_plans_are_not(text):
    assert pc.plan(text) is None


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
    assert s([med("Pred Forte", since=30, until=20), med("Pred Forte", since=20, until=10), med("prednisolone 1%", since=10)]) == [("prednisolone 1% (steroid) prescribed", 30, None)]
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
        on = lambda day, what: any(m["since"] <= D(day) and (m["until"] is None or D(day) <= m["until"]) and what in (pc.lowers(m["name"]) | pc.steroid(m["name"])) for m in mine)      # noqa: E731,B023
        steroids = {(x, y) for x in ("prednisolone", "dexamethasone") for y in range(since + 1) if on(y, x)}
        told = {(x, y) for f in pc._steroids(meds, eye, D(since)) for x in pc.steroid(f["text"].split(" (")[0]) for y in range(since + 1) if D(y) >= f["on"] and (f["until"] is None or D(y) <= f["until"])}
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


def seen(env, h, eid, role="provider"):
    return env["client"].get(f"/encounters/{eid}", headers=h[role]).json()["context"]["pressure_change"]


def facts(p, i=0):
    return [(f["text"], str(f["on"])) for f in p["eyes"][i]["facts"]]


def open_visit(env, h, pid, **tech):
    c = env["client"]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    if tech:
        assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=tech).status_code == 200
    return eid


def test_the_visit_of_the_audit(env, h):
    """29 after 16: Pred Forte was started five weeks ago, and the plan said what to do."""
    words = "If the pressure is above 24 next visit, start timolol."
    pid, last = visit(env, h, day=D(38), plan=f"Pred Forte four times a day right eye. {words} Return in 5 weeks.", iop_od=16, iop_os=15)
    listed(env, pid, "Pred Forte", "OD", 36, visit=last)                                     # signed two days late: the day of the visit counts
    eid = open_visit(env, h, pid, iop_od=29, iop_os=15)
    p = seen(env, h, eid)
    assert p["eyes"] == [{"eyes": ["OD"], "on": str(D(38)), "amended": False, "facts": [{"text": "Pred Forte (steroid) prescribed", "on": str(D(38)), "until": None}]}]
    assert p["plan"] == {"said": words, "on": str(D(38)), "amended": False} and p["ask"] == []
    assert "because" not in str(p).lower()
    # not clearly up, measured lower, or not measured: nothing at all
    for low in (21, 12):
        assert seen(env, h, open_visit(env, h, pid, iop_od=low, iop_os=15)) is None
    assert seen(env, h, open_visit(env, h, pid)) is None and seen(env, h, last) is None
    assert owner_rows(env, "SELECT 1 FROM audit_logs a JOIN medications m ON m.med_id::text = a.record_id WHERE m.patient_id = %s AND a.action = 'READ'", pid)


def test_nothing_on_the_chart_says_nothing(env, h):
    pid, _ = visit(env, h, day=D(38), iop_od=16, iop_os=15)
    p = seen(env, h, open_visit(env, h, pid, iop_od=29))
    assert p["eyes"] == [] and p["plan"] is None
    pid = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "First", "last_name": "Pressure", "dob": "1950-01-01"}).json()["patient_id"]
    listed(env, pid, "Pred Forte", "OD", 10)
    assert seen(env, h, open_visit(env, h, pid, iop_od=45)) is None                          # never measured before: nothing to compare with


def test_both_eyes_are_one_line_when_they_say_the_same(env, h):
    pid, _ = visit(env, h, day=D(60), iop_od=16, iop_os=15)
    listed(env, pid, "timolol 0.5%", "OU", 400, until=20)
    p = seen(env, h, open_visit(env, h, pid, iop_od=26, iop_os=25))
    assert [e["eyes"] for e in p["eyes"]] == [["OD", "OS"]] and facts(p) == [("timolol 0.5% taken off the list", str(D(20)))]
    assert [e["eyes"] for e in seen(env, h, open_visit(env, h, pid, iop_od=17, iop_os=25))["eyes"]] == [["OS"]]
    visit(env, h, pid, day=D(50), iop_od=16)                                                 # since different days: two lines
    assert [(e["eyes"], str(e["on"])) for e in seen(env, h, open_visit(env, h, pid, iop_od=26, iop_os=25))["eyes"]] == [(["OD"], str(D(50))), (["OS"], str(D(60)))]


def test_above_the_target_is_enough(env, h):
    pid, _ = visit(env, h, day=D(60), iop_od=16, iop_os=15)
    listed(env, pid, "timolol 0.5%", "OD", 400, until=20)
    assert seen(env, h, open_visit(env, h, pid, iop_od=20)) is None
    glaucoma(env, h, pid)
    assert set_target(env, h, pid, {"OD": 18}, NONE).status_code == 201
    assert facts(seen(env, h, open_visit(env, h, pid, iop_od=20))) == [("timolol 0.5% taken off the list", str(D(20)))]
    assert seen(env, h, open_visit(env, h, pid, iop_od=18)) is None


def test_what_does_not_count(env, h):
    pid, _ = visit(env, h, day=D(60), iop_od=16, iop_os=15)
    listed(env, pid, "Pred Forte", "OS", 20)
    listed(env, pid, "Durezol", "OD", 20, until=10, mistake=True)
    listed(env, pid, "Lotemax", "OD", 20, source="old system")
    assert seen(env, h, open_visit(env, h, pid, iop_od=29))["eyes"] == []


def test_steroid_given_into_the_eye(env, h):
    c = env["client"]
    pid, _ = visit(env, h, day=D(30), iop_od=16, iop_os=15)
    for drug, eye, days in (("Ozurdex", "OD", 50), ("Eylea", "OD", 20), ("triamcinolone", "OD", 400), ("Triesence", "OS", 10)):
        r = c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "drug": drug, "eye": eye, "done_on": str(D(days))})
        assert r.status_code == 201, r.text
    assert facts(seen(env, h, open_visit(env, h, pid, iop_od=29))) == [("Ozurdex (steroid, given into the eye)", str(D(50)))]


def book(env, h, pid, days, status):
    owner(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, status) SELECT p.clinic_id, p.patient_id, u.user_id, %s::date + time '10:00', 'check', %s "
          "FROM patients p, users u WHERE p.patient_id = %s AND u.email = 'provider@demo.example'", D(days), status, pid)


def test_a_missed_follow_up(env, h):
    pid, last = visit(env, h, day=D(120), iop_od=16, iop_os=15)
    owner(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason, created_at) SELECT clinic_id, patient_id, %s, %s, 'pressure', %s FROM patients WHERE patient_id = %s", last, D(80), D(120), pid)
    eid = open_visit(env, h, pid, iop_od=29)
    assert facts(seen(env, h, eid)) == [("Follow-up was due", str(D(80)))]
    book(env, h, pid, 85, "cancelled")
    book(env, h, pid, 130, "no-show")
    assert facts(seen(env, h, eid)) == [("Follow-up was due", str(D(80)))]
    book(env, h, pid, 79, "no-show")
    assert facts(seen(env, h, eid)) == [("Appointment missed", str(D(79)))]
    book(env, h, pid, 60, "no-show")
    assert facts(seen(env, h, eid)) == [("2 appointments missed, the last", str(D(60)))]


def test_a_follow_up_in_time_or_seen_by_somebody_is_not_missed(env, h):
    pid, last = visit(env, h, day=D(40), iop_od=16, iop_os=15)
    owner(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason, created_at) SELECT clinic_id, patient_id, %s, %s, 'pressure', %s FROM patients WHERE patient_id = %s", last, D(5), D(40), pid)
    assert seen(env, h, open_visit(env, h, pid, iop_od=29))["eyes"] == []                    # five days late after five weeks
    owner(env, "UPDATE recalls SET due_on = %s WHERE patient_id = %s", D(25), pid)
    assert facts(seen(env, h, open_visit(env, h, pid, iop_od=29))) == [("Follow-up was due", str(D(25)))]
    visit(env, h, pid, day=D(24))                                                            # they came, the pressure was not measured
    assert seen(env, h, open_visit(env, h, pid, iop_od=29))["eyes"] == []


def test_the_technician_asks_only_then(env, h):
    c = env["client"]
    pid, _ = visit(env, h, day=D(60), iop_od=16, iop_os=15)
    eid = open_visit(env, h, pid)
    ask = lambda **v: c.post(f"/encounters/{eid}/urgent-check", headers=h["technician"], json=v).json()["ask_drops"]      # noqa: E731
    assert ask(iop_od="29") == []                                                            # no drop against the pressure on the list: nothing to ask
    listed(env, pid, "latanoprost 0.005%", "OU", 400)
    listed(env, pid, "Cosopt", "OS", 400)
    listed(env, pid, "Lumify", "OU", 400)
    assert ask(iop_od="29") == ["latanoprost 0.005%"] and ask(iop_od="29", iop_os="30") == ["latanoprost 0.005%", "Cosopt"] and ask(iop_od="17") == [] and ask(iop_od="2x") == []
    put = lambda **v: c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=v)      # noqa: E731
    r = put(iop_od=29)
    assert r.json()["ask_drops"] == ["latanoprost 0.005%"] == seen(env, h, eid, "technician")["ask"]
    assert put(drops_last_used="  ran out two weeks ago ").json()["drops_last_used"] == "ran out two weeks ago"
    assert put(drops_last_used="last night").status_code == 409 and put(drops_last_used="last night", replaces={"drops_last_used": "ran out two weeks ago"}).status_code == 200
    assert put(drops_last_used="  ").status_code == 422 and put(drops_last_used="x" * 201).status_code == 422
    assert c.put(f"/encounters/{eid}/findings", headers=h["frontdesk"], json={"drops_last_used": "x"}).status_code == 403
    assert c.get(f"/encounters/{eid}", headers=h["provider"]).json()["findings"]["drops_last_used"] == "last night"


def test_the_signed_visit_stays_as_it_was(env, h):
    """What this visit itself changed, and everything later, is not among its reasons; the technician's answer is still there."""
    c = env["client"]
    pid, _ = visit(env, h, day=D(60), iop_od=16, iop_os=15)
    listed(env, pid, "latanoprost 0.005%", "OD", 400)
    listed(env, pid, "Pred Forte", "OD", 30)
    eid, _, note, body = new_visit(c, h, pid=pid, tech={"iop_od": 29, "drops_last_used": "three days ago"}, text="Cornea clear OU. Assessment: dry eye OU. Plan: tears.")
    before = seen(env, h, eid)
    med_id = str(owner_rows(env, "SELECT med_id FROM medications WHERE patient_id = %s AND name LIKE 'latano%%'", pid)[0]["med_id"])
    shown = [str(r["med_id"]) for r in owner_rows(env, "SELECT med_id FROM medications WHERE patient_id = %s", pid)]
    final = {**body, "medications": [{"name": "Durezol", "eye": "OD", "sig": "twice a day"}], "medication_list": {"shown": shown, "answers": [{"med_id": med_id, "stop": True}]}}
    asked = sign(c, h, eid, final).json()["detail"]["review"]["items"]                       # Durezol was not dictated: confirmed
    r = sign(c, h, eid, {**final, "acknowledgements": [{"item_id": i["item_id"], "fingerprint": i["fingerprint"], "decision": "confirm"} for i in asked]})
    assert r.status_code == 200, r.text
    assert owner_rows(env, "SELECT 1 FROM medications WHERE med_id = %s AND status = 'stopped'", med_id)
    assert seen(env, h, eid) == before and facts(before) == [("Pred Forte (steroid) added to the list", str(D(30)))]
    assert c.get(f"/encounters/{eid}", headers=h["provider"]).json()["findings"]["drops_last_used"] == "three days ago"
    # and at the next visit both are news
    later = open_visit(env, h, pid, iop_od=40)
    owner(env, "UPDATE encounters SET date_of_service = date_of_service + 1 WHERE encounter_id = %s", later)
    texts = [x for x, _ in facts(seen(env, h, later))]
    assert "latanoprost 0.005% stopped" in texts and "Durezol (steroid) prescribed" in texts


def test_an_amended_visit_says_so(env, h):
    pid, last = visit(env, h, day=D(38), plan="If the pressure is above 24, start timolol.", iop_od=16)
    assert env["client"].post(f"/encounters/{last}/amend", headers=h["provider"], json={"text": "Start dorzolamide, not timolol."}).status_code in (200, 201)
    assert seen(env, h, open_visit(env, h, pid, iop_od=29))["plan"]["amended"] is True
