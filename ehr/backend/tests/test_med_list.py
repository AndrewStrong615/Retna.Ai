"""The medication list after a signed visit: changed directions replace the old line, a stop is asked and carried out, nothing is silent (migration 035)."""
import uuid

import pytest

from app import med_list as ml
from app.scribe import MedDraft
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def row(name, eye="NA", sig=None, **more):
    return {"med_id": uuid.uuid4(), "name": name, "eye": eye, "sig": sig, "encounter_id": None, **more}


def M(name, eye="NA", sig="as directed"):
    return MedDraft(name=name, eye=eye, sig=sig)


def did(active, *meds):
    """[(new line, the line it replaces)], [lines asked about]"""
    plan = ml.changes(active, list(meds))
    return [(ml.label(c["line"]), c["old"] and ml.label(c["old"])) for c in plan], [ml.label(q["row"]) for q in ml.questions(active, plan, "", list(meds))]


@pytest.mark.parametrize("old,new", [
    (("latanoprost 0.005%", "OU", "1 drop qHS"), ("Latanoprost", "OU", "as directed")), (("latanoprost 0.005%", "OU", "1 drop qHS"), ("Xalatan", "OU", "at bedtime")),
    (("latanoprost", "OU", "nightly"), ("latanoprost", "OU", "one drop at bedtime")), (("Cosopt", "OU", "bid"), ("dorzolamide-timolol", "OU", "twice a day")),
    (("timolol 0.5%", "OU", "1 drop BID"), ("timolol maleate 0.5% ophthalmic solution", "OU", "continue")), (("timolol", "OU", "bid"), ("timolol", "NA", "twice daily")),
    (("albuterol inhaler", "NA", None), ("Albuterol inhaler", "NA", "as directed")), (("timolol", "OU", "once daily"), ("timolol", "OU", "1 drop in each eye per day")), (("Eylea 2 mg", "OD", "once"), ("Eylea 2 mg", "OD", "once"))])
def test_a_drug_that_continues_changes_nothing(old, new):
    assert did([row(*old)], M(*new)) == ([], [])


@pytest.mark.parametrize("old,new,line", [
    (("timolol 0.5%", "OU", "1 drop once daily"), ("timolol", "OU", "twice a day"), "timolol 0.5% OU twice a day"),     # the strength is the list's
    (("prednisolone", "OD", "tid for 2 weeks"), ("prednisolone", "OD", "tid"), "prednisolone OD tid"),
    (("timolol 0.5%", "OU", "1 drop BID"), ("timolol 0.5%", "OU", "one drop a day"), "timolol 0.5% OU one drop a day"), (("timolol", "OU", "daily"), ("timolol", "OU", "5 times a day"), "timolol OU 5 times a day"),
    (("acetazolamide 250 mg", "NA", "bid"), ("acetazolamide 500 mg", "NA", "bid"), "acetazolamide 500 mg bid")])
def test_new_directions_of_the_one_line_of_a_drug_replace_it(old, new, line):
    assert did([row(*old)], M(*new)) == ([(line, ml.label(row(*old)))], [])


@pytest.mark.parametrize("old,new", [                             # added as signed; the old line is the physician's to end
    (("latanoprost", "OU", "qhs"), ("Vyzulta", "OU", "qhs")), (("Restasis", "OU", "bid"), ("Cequa", "OU", "bid")), (("timolol", "OU", "bid"), ("Cosopt", "OU", "bid")),
    (("erythromycin ointment", "OU", "qhs"), ("erythromycin", "OU", "qhs")), (("prednisolone acetate 1%", "OD", "qid"), ("Pred Mild", "OD", "qid")),
    (("latanoprost", "OD", "qhs"), ("latanoprost", "OU", "qhs")), (("timolol", "OU", "daily"), ("timolol", "OD", "bid")), (("timolol", "OU", "daily"), ("timolol", "OD", "daily")),
    (("timolol", "OU", "daily"), ("timolol", "NA", "bid")), (("latanoprost", "NA", "qhs"), ("latanoprost", "OU", "qhs")), (("cyclosporine 100 mg", "NA", "bid"), ("cyclosporine", "NA", "bid")),
    (("timolol", "OU", "bid"), ("timolol XE", "OU", "daily")), (("timolol 0.25%", "OU", "bid"), ("timolol 0.5", "OU", "bid")), (("prednisolone acetate 0.12%", "OD", "qid"), ("Pred Forte", "OD", "q2h")),
    (("prednisolone", "OD", "qid for 1 week, then bid for 2 weeks"), ("prednisolone", "OD", "for 2 weeks, then stop")), (("timolol", "OD", "bid"), ("timolol", "NA", "bid left eye")),
    (("timolol", "NA", "right eye bid"), ("timolol", "NA", "left eye")), (("timolol", "OU", "bid"), ("timolol", "OU", "for 3 months")), (("timolol", "OU", "bid"), ("timolol", "OU", "refill")),
    (("cyclosporine 100 mg", "NA", "bid"), ("cyclosporine", "NA", "as directed")), (("vitamin B 12", "NA", "daily"), ("vitamin B 6", "NA", "bid")), (("Eylea", "OD", "once"), ("aflibercept 2 mg", "OD", "once")), (("dorzolamide", "OU", "tid"), ("dorzolamide timolol", "OU", "tid"))])
def test_when_in_doubt_nothing_is_dropped_and_the_old_line_is_asked_about(old, new):
    assert did([row(*old)], M(*new)) == ([(ml.label(M(*new)), None)], [ml.label(row(*old))])


@pytest.mark.parametrize("old,new", [
    (("cyclosporine 100 mg", "NA", "bid"), ("Restasis", "OU", "bid")), (("Restasis", "OU", "bid"), ("cyclosporine 100 mg", "NA", "bid")), (("diclofenac 75mg", "NA", "bid"), ("diclofenac", "OD", "qid")),
    (("ciprofloxacin 500 mg", "NA", "bid"), ("ciprofloxacin drops", "NA", "bid")), (("prednisone tablets", "NA", "daily"), ("prednisone", "OD", "daily")),
    (("timolol", "OD", "daily"), ("timolol", "OS", "daily")), (("timolol", "OU", "bid"), ("brimonidine", "OU", "bid"))])
def test_a_tablet_the_other_eye_and_another_drug_have_nothing_to_do_with_it(old, new):
    assert did([row(*old)], M(*new)) == ([(ml.label(M(*new)), None)], [])


def test_the_dose_is_as_signed():
    assert did([row("acetazolamide 250 mg", "NA", "bid")], M("acetazolamide", "NA", "500 mg bid"))[0][0][0] == "acetazolamide 500 mg bid"
    per_eye = [row("timolol 0.25%", "OD", "daily"), row("timolol 0.5%", "OS", "bid")]
    assert did(per_eye, M("timolol", "OU", "tid")) == ([("timolol OU tid", None)], ["timolol 0.25% OD daily", "timolol 0.5% OS bid"])
    assert did(per_eye, M("timolol", "OU", "as directed")) == ([], [])                                                    # continue both


def test_eyes_written_apart_and_together():
    both, two = row("timolol", "OU", "daily"), [row("timolol", "OD", "daily"), row("timolol", "OS", "daily")]
    assert did([both], M("timolol", "OD", "daily"), M("timolol", "OS", "daily")) == ([], [])
    assert did(two, M("timolol", "OU", "daily")) == ([], [])
    assert did([both], M("timolol", "OD", "bid"), M("timolol", "OS", "tid")) == ([("timolol OD bid", None), ("timolol OS tid", None)], ["timolol OU daily"])


@pytest.mark.parametrize("name,old,new", [("prednisolone", "qid for 1 week, then bid for 2 weeks", "qid for 2 weeks, then bid for 1 week"), ("timolol", "bid right eye, daily left eye", "daily right eye, bid left eye"),
                                          ("prednisone", "2 tablets in the morning, 1 tablet at night", "1 tablet in the morning, 2 tablets at night")])
def test_the_order_of_the_steps_counts(name, old, new):
    lines, asked = did([row(name, "OU", old)], M(name, "OU", new))
    assert lines[0][0] == f"{name} OU {new}" and (lines[0][1] or asked)


def test_a_line_the_plan_also_stops_is_asked_about_not_replaced():
    on, note = [row("timolol", "OU", "bid")], [M("timolol", "OU", "daily")]
    [c] = ml.changes(on, note, "Stop timolol.")
    assert c["old"] is None and len(ml.questions(on, [c], "Stop timolol.", note)) == 1


def test_a_taper_keeps_every_step():
    week = lambda f: M("Pred Forte", "OD", f"{f} for 1 week")
    first, second = row("Pred Forte", "OD", "qid for 1 week"), row("Pred Forte", "OD", "bid for 1 week")
    assert did([first], week("qid"), week("bid")) == ([("Pred Forte OD bid for 1 week", None)], [])
    assert did([first, second], week("bid"), week("daily")) == ([("Pred Forte OD daily for 1 week", None)], ["Pred Forte OD qid for 1 week"])
    assert did([row("prednisolone", "OD", "q2h")], week("qid"), week("bid")) == (
        [("Pred Forte OD qid for 1 week", None), ("Pred Forte OD bid for 1 week", None)], ["prednisolone OD q2h"])
    assert len(did([], M("timolol", "OU", "bid"), M("timolol", "OU", "bid"))[0]) == 1


LIST = [row("timolol 0.5%", "OU", "bid"), row("latanoprost", "OU", "qhs"), row("Cosopt", "OD", "bid"), row("prednisolone acetate 1%", "OD", "qid")]


@pytest.mark.parametrize("plan,want", [
    ("Stop timolol.", ["timolol"]), ("Discontinue timolol 0.5% and start brimonidine.", ["timolol"]), ("Timolol stopped.", ["timolol"]), ("d/c Xalatan.", ["latanoprost"]),
    ("Stop timolol and latanoprost.", ["timolol", "latanoprost"]), ("Hold prednisolone until Monday.", ["prednisolone"]), ("Taper off Pred Forte.", ["prednisolone"]),
    ("Switch timolol to brimonidine.", ["timolol"]), ("Change from latanoprost to Lumigan.", ["latanoprost"]), ("Replace timolol with latanoprost.", ["timolol"]),
    ("Start brimonidine instead of timolol.", ["timolol"]), ("Take her off the timolol.", ["timolol"]), ("Stop dorzolamide-timolol.", ["Cosopt"]), ("Stop dorzolamide timolol.", ["timolol", "Cosopt"]),
    ("Stop all drops.", ["timolol", "latanoprost", "Cosopt", "prednisolone"]), ("She no longer needs timolol.", ["timolol"]), ("Stop timolol, no, keep it.", ["timolol"]),   # asked, never assumed
    ("Timolol: stop.", ["timolol"]), ("Timolol - discontinue.", ["timolol"]), ("No more timolol.", ["timolol"]), ("IOP not controlled on timolol. Stop it and start Rhopressa.", ["timolol"]),
    ("Not tolerating timolol; discontinue.", ["timolol"]), ("Patient not tolerating timolol stop.", ["timolol"]), ("Timolol switched to Rocklatan.", ["timolol"]),
    ("Use Simbrinza in lieu of timolol.", ["timolol"]), ("Pause timolol.", ["timolol"]), ("Suspend timolol.", ["timolol"]), ("Withhold timolol.", ["timolol"]), ("Remove timolol.", ["timolol"]),
    ("Stop timolol and all other drops.", ["timolol", "latanoprost", "Cosopt", "prednisolone"]), ("Stop all glaucoma drops except latanoprost.", ["timolol", "Cosopt", "prednisolone"]),
    ("Stop timolol OD, continue latanoprost OS.", ["timolol"]), ("Stop timolol in the right eye and latanoprost in the left eye.", ["timolol", "latanoprost"]),
    ("Substitute brimonidine for timolol.", ["timolol"]), ("Continue timolol until Friday then stop.", ["timolol"]), ("Stop prednisolone in the left eye.", ["prednisolone"]),
    ("Continue timolol.", []), ("Don't stop the timolol.", []), ("Change timolol to twice a day.", []), ("Cut timolol to once daily.", []), ("Increase timolol to bid.", []),
    ("Stop smoking. Continue timolol.", []), ("Continue timolol. Stop smoking.", []), ("Continue timolol, stop brimonidine.", []), ("Switch from brimonidine to timolol.", []),
    ("Return 3 months.", []), ("", []), (None, []), ("Do not discontinue latanoprost.", [])])
def test_what_the_plan_may_stop(plan, want):
    assert [q["row"]["name"].split()[0] for q in ml.stops(LIST, plan)] == want


@pytest.mark.parametrize("plan,want", [
    ("Timolol was discontinued given her asthma.", ["timolol"]), ("Timolol discontinued secondary to bradycardia.", ["timolol"]), ("Timolol stopped 2 weeks ago.", ["timolol"]), ("Do not continue timolol.", ["timolol"]),
    ("She does not need timolol anymore.", ["timolol"]), ("Continue latanoprost but not timolol.", ["timolol"]), ("Timolol is no longer needed.", ["timolol"]), ("Switch to Lumigan from latanoprost.", ["latanoprost"]),
    ("Move from latanoprost to Rocklatan.", ["latanoprost"]), ("Exchange timolol for brimonidine.", ["timolol"]), ("Asthma flare on timolol. Discontinue today.", ["timolol"]), ("Drop timolol.", ["timolol"]),
    ("IOP low on timolol. RTC 3 mo. Stop it.", ["timolol"]), ("Stop timolol-maleate drops.", ["timolol"]), ("Stop the following:\ntimolol\nlatanoprost", ["timolol", "latanoprost"]),
    ("Stop timolol, continue all other drops.", ["timolol"]), ("IOP above target on latanoprost. Switch to Rocklatan.", ["latanoprost"]), ("New asthma, on timolol. Switch to dorzolamide.", ["timolol"]),
    ("Discontinue all but latanoprost.", ["timolol", "Cosopt", "prednisolone"]), ("Stop timolol, recheck in 1 month.", ["timolol"]), ("Stop timolol and latanoprost OU because of redness.", ["timolol", "latanoprost"]),
    ("Stop timolol and return in 2 weeks.", ["timolol"]), ("Stop everything except latanoprost OS.", ["timolol", "Cosopt", "prednisolone"])])
def test_more_ways_to_say_it(plan, want):
    assert ([q["row"]["name"].split()[0] for q in ml.stops(LIST, plan)], ml.unclear(LIST, plan)) == (want, [])


@pytest.mark.parametrize("plan", ["Stop the antibiotic drop, continue prednisolone.", "Discontinue antibiotic.", "Stop the steroid.", "Stop the beta blocker.", "Stop post-op drops.", "Stop glaucoma drops.",
                                  "Stop moxi.", "Stop Pataday.", "Stop moxi and timolol.", "Stop timolol, moxi.", "IOP above target. Switch to Rocklatan.", "Stop timolol and the antibiotic drop."])
def test_a_stop_without_a_line_is_never_silent(plan):
    assert ml.unclear(LIST, plan) == [plan.split('. ')[-1].rstrip(".")] and ml.unclear([], plan) == []


@pytest.mark.parametrize("plan,want", [("IOP high on latanoprost. Switch to Rocklatan and stop moxi.", "latanoprost"), ("Stop latanoprost and stop moxi.", "latanoprost"),
                                       ("Switch latanoprost to Rocklatan and stop moxi.", "latanoprost"), ("Discontinue the following: latanoprost, moxi.", "latanoprost")])
def test_a_line_found_never_hides_a_stop_of_another(plan, want):
    assert [q["row"]["name"] for q in ml.stops(LIST, plan)] == [want] and len(ml.unclear(LIST, plan)) == 1


@pytest.mark.parametrize("plan", ["Stop smoking, continue all drops.", "Hold contact lenses until all staining resolved.", "Finished all testing today, continue timolol.", "Continue timolol. Return 3 months.",
                                  "Don't stop timolol.", "Stop contact lens wear.", "Change timolol to bid.", "Change follow up to 3 months.", "IOP high on timolol. Change to bid.", "Switch to progressive glasses.", "Continue latanoprost, hold off on laser."])
def test_what_is_no_drug_asks_nothing(plan):
    assert (ml.stops(LIST, plan), ml.unclear(LIST, plan)) == ([], [])


@pytest.mark.parametrize("name,plan", [("erythromycin ointment", "Stop erythromycin."), ("prednisone 10 mg tablet", "Discontinue prednisone."), ("Lotemax gel", "Stop Lotemax."),
                                       ("Lotemax gel", "Stop loteprednol."), ("artificial tears", "Stop tears."), ("Cosopt", "Stop timolol.")])
def test_a_line_is_found_by_the_name_it_is_called(name, plan):
    assert len(ml.stops([row(name, "OU", "bid")], plan)) == 1


def test_a_stop_for_one_eye():
    two = [row("timolol", "OD", "bid"), row("timolol", "OS", "bid")]
    plan = "Stop timolol left eye. Continue timolol right eye."
    note = [M("timolol", "OD", "bid")]                             # prescribed for the one eye, stopped for the other
    assert [ml.label(q["row"]) for q in ml.questions(two, ml.changes(two, note), plan, note)] == ["timolol OS bid"]
    [q] = ml.stops(LIST, "Stop timolol right eye. RTC 1 month.")
    assert q["quote"] == "Stop timolol right eye"


# ---- through /sign, against Postgres
NOTE = "Lens OS 2+ NS. Assessment: cataract OS. Plan: {} Return 1 year."


def active(env, h, pid):
    return sorted(ml.label(m) for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"] if m["status"] == "active")


def put(env, h, pid, **m):
    return env["client"].post(f"/patients/{pid}/medications", headers=h["technician"], json=m).json()["med_id"]


def visit(env, h, plan, *meds, pid=None):
    eid, pid2, _, body = new_visit(env["client"], h, NOTE.format(plan))
    if pid:
        eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
        d = env["client"].post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": NOTE.format(plan)}).json()
        body = {**body, **{k: d[k] for k in body if k in d}}
    return eid, pid or pid2, {**body, "medications": list(meds)}


def preview(env, h, eid, body):
    r = env["client"].post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": body["medications"], "plan_text": body["findings"].get("plan_text")})
    assert r.status_code == 200, r.text
    return r.json()


def tasks(env, pid, kind):
    return owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND kind = %s ORDER BY created_at, title", pid, kind)


def signed(env, h, eid, body):
    from tests.review_util import sign_confirming
    r = sign_confirming(env["client"], h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]["medication_list"]


def test_a_changed_dose_reaches_the_list_and_the_pharmacy(env, h):
    eid, pid, body = visit(env, h, "timolol twice a day OU.", {"name": "timolol", "eye": "OU", "sig": "twice a day"})
    old = put(env, h, pid, name="timolol 0.5%", eye="OU", sig="once daily")
    p = preview(env, h, eid, body)
    assert p["changes"] == [{"from": "timolol 0.5% OU once daily", "to": "timolol 0.5% OU twice a day"}] and p["shown"] == [old] and not p["questions"]
    assert signed(env, h, eid, {**body, "medication_list": {"shown": p["shown"], "answers": []}})["changed"][0]["from"] == "timolol 0.5% OU once daily"
    assert active(env, h, pid) == ["timolol 0.5% OU twice a day"]
    [was] = owner_rows(env, "SELECT * FROM medications WHERE med_id = %s", old)
    assert was["sig"] == "once daily" and was["replaced_by"] and was["stopped_by"] and str(was["stopped_encounter"]) == eid
    [t] = tasks(env, pid, "rx")
    assert t["title"].endswith("timolol 0.5% OU twice a day") and "replaces: timolol 0.5% OU once daily" in t["detail"]

    # changed again before anyone called it in: only the newest prescription is left to send
    eid, _, body = visit(env, h, "timolol three times a day OU.", {"name": "timolol", "eye": "OU", "sig": "tid"}, pid=pid)
    signed(env, h, eid, {**body, "medication_list": {"shown": preview(env, h, eid, body)["shown"], "answers": []}})
    assert [(t["status"], t["title"][-3:]) for t in tasks(env, pid, "rx")] == [("cancelled", "day"), ("open", "tid")]


def test_a_stop_is_carried_out_only_when_answered(env, h):
    eid, pid, body = visit(env, h, "Stop timolol right eye. Stop latanoprost.")
    t_id, l_id = put(env, h, pid, name="timolol", eye="OU", sig="bid"), put(env, h, pid, name="latanoprost", eye="OU", sig="qhs")
    p = preview(env, h, eid, body)
    assert {(q["med_id"], q["eye"]) for q in p["questions"]} == {(t_id, "OU"), (l_id, "OU")}
    note = signed(env, h, eid, {**body, "medication_list": {"shown": p["shown"], "answers": [{"med_id": t_id, "stop": True, "eye": "OD"}, {"med_id": l_id, "stop": False}]}})
    assert note["stopped"] == [{"was": "timolol OU bid", "eye": "OD"}] and note["unanswered"] == []
    assert active(env, h, pid) == ["latanoprost OU qhs", "timolol OS bid"]
    assert not tasks(env, pid, "rx") and not tasks(env, pid, "clinical")                   # another clinic's prescriptions; everything answered


def test_the_window_asks_in_one_line_and_the_task_keeps_the_directions(env, h):
    eid, pid, body = visit(env, h, "Start Cosopt twice a day right eye. Stop latanoprost once this bottle is empty.", {"name": "dorzolamide-timolol", "eye": "OD", "sig": "twice a day"})
    put(env, h, pid, name="timolol 0.5%", eye="OD", sig="every morning"); put(env, h, pid, name="latanoprost", eye="OU", sig="qhs")
    why = {q["label"]: q["why"] for q in preview(env, h, eid, body)["questions"]}
    assert why["timolol 0.5% OD every morning"] == "Does the new dorzolamide-timolol OD replace it?"
    assert "once this bottle is empty" in why["latanoprost OU qhs"]                          # a condition the physician dictated is never shortened away
    signed(env, h, eid, body)
    assert any("Newly prescribed: dorzolamide-timolol OD twice a day" in t["detail"] for t in tasks(env, pid, "clinical"))


def test_a_line_prescribed_again_and_asked_about_is_still_shown(env, h):
    eid, pid, body = visit(env, h, "Start timolol 0.5% OU once daily. Stop timolol if short of breath.", {"name": "timolol 0.5%", "eye": "OU", "sig": "once daily"})
    put(env, h, pid, name="timolol 0.5%", eye="OU", sig="once daily")
    p = preview(env, h, eid, body)
    assert not p["changes"] and [q["label"] for q in p["questions"]] == p["same"] == ["timolol 0.5% OU once daily"]


def test_an_unanswered_stop_becomes_a_task(env, h):
    eid, pid, body = visit(env, h, "Stop timolol.")
    put(env, h, pid, name="timolol", eye="OU", sig="bid")
    assert signed(env, h, eid, body)["unanswered"] == ["timolol OU bid"]                   # a client that never showed the question
    assert active(env, h, pid) == ["timolol OU bid"]
    [t] = tasks(env, pid, "clinical")
    assert t["role"] == "technician" and "Stop timolol" in t["detail"] and t["title"].endswith("timolol OU bid")


def test_a_list_changed_meanwhile_is_shown_again_first(env, h):
    eid, pid, body = visit(env, h, "Stop timolol.")
    m = put(env, h, pid, name="timolol", eye="OU", sig="bid")
    seen = {"shown": [m], "answers": [{"med_id": m, "stop": True}]}
    put(env, h, pid, name="aspirin")
    r = sign(env["client"], h, eid, {**body, "medication_list": seen})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "medication_list_changed"
    assert active(env, h, pid) == ["aspirin", "timolol OU bid"]


def test_our_own_prescription_stopped_is_cancelled_at_the_pharmacy(env, h):
    eid, pid, body = visit(env, h, "start brimonidine OU.", {"name": "brimonidine", "eye": "OU", "sig": "tid"})
    signed(env, h, eid, body)
    [t] = tasks(env, pid, "rx")
    assert env["client"].post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"resolution": "called in to the pharmacy"}).status_code == 200
    eid, _, body = visit(env, h, "Stop brimonidine.", pid=pid)
    p = preview(env, h, eid, body)
    signed(env, h, eid, {**body, "medication_list": {"shown": p["shown"], "answers": [{"med_id": p["questions"][0]["med_id"], "stop": True}]}})
    assert active(env, h, pid) == [] and tasks(env, pid, "rx")[-1]["title"] == "Tell the pharmacy it is stopped: brimonidine"


def test_stopped_before_it_was_called_in_is_never_called_in(env, h):
    eid, pid, body = visit(env, h, "start brimonidine OU.", {"name": "brimonidine", "eye": "OU", "sig": "tid"})
    signed(env, h, eid, body)
    c, [m] = env["client"], [m for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"]]
    r = c.post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "burns, she quit"})
    assert r.status_code == 200 and r.json()["stopped_reason"] == "burns, she quit"
    [t] = tasks(env, pid, "rx")
    assert t["status"] == "cancelled" and "she quit" in t["resolution"]
    # the physician learns of it at the next visit
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    [s] = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["stopped_medications"]
    assert s["name"] == "brimonidine" and s["stopped_by_name"] and s["stopped_reason"] == "burns, she quit"
    with pytest.raises(Exception, match="was stopped"):
        owner_rows(env, "UPDATE medications SET status = 'active' WHERE med_id = %s RETURNING 1", m["med_id"])


def test_a_client_that_did_not_show_the_list_replaces_nothing(env, h):
    eid, pid, body = visit(env, h, "timolol twice a day OU.", {"name": "timolol", "eye": "OU", "sig": "bid"})
    put(env, h, pid, name="timolol", eye="OU", sig="daily")
    assert signed(env, h, eid, body)["unanswered"] == ["timolol OU daily"]
    assert active(env, h, pid) == ["timolol OU bid", "timolol OU daily"]
    assert "Newly prescribed: timolol OU bid" in tasks(env, pid, "clinical")[0]["detail"]


def test_stopping_one_drug_leaves_the_prescription_of_another_alone(env, h):
    eid, pid, body = visit(env, h, "drops.", {"name": "brimonidine-timolol", "eye": "OU", "sig": "bid"}, {"name": "timolol", "eye": "OU", "sig": "bid"})
    signed(env, h, eid, body)
    m = next(m for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"] if m["name"] == "timolol")
    env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["provider"], json={"reason": "double"})
    assert {t["title"].split(": ")[1]: t["status"] for t in tasks(env, pid, "rx")} == {"brimonidine-timolol OU bid": "open", "timolol OU bid": "cancelled"}


def test_an_unclear_stop_is_settled_in_the_dialog_or_becomes_a_task(env, h):
    for settled in (True, False):
        eid, pid, body = visit(env, h, "Stop the antibiotic drop.")
        m = put(env, h, pid, name="moxifloxacin", eye="OD", sig="qid")
        p = preview(env, h, eid, body)
        assert p["unclear"] == ["Stop the antibiotic drop"] and [o["med_id"] for o in p["others"]] == [m]
        signed(env, h, eid, {**body, "medication_list": {"shown": p["shown"], "answers": [{"med_id": m, "stop": True}] if settled else [], "unclear_settled": settled}})
        assert active(env, h, pid) == ([] if settled else ["moxifloxacin OD qid"])
        assert [t["title"] for t in tasks(env, pid, "clinical")] == ([] if settled else ["Medication list: which medication does the plan stop?"])


def test_one_eye_stopped_while_the_prescription_is_on_hold(env, h):
    eid, pid, body = visit(env, h, "start brimonidine OU.", {"name": "brimonidine", "eye": "OU", "sig": "tid"})
    signed(env, h, eid, body)
    [t] = tasks(env, pid, "rx")
    due = env["client"].post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"resolution": "pharmacy closed, not called in yet", "outcome": "waiting", "check_on": owner_rows(env, "SELECT (current_date + 1)::text AS d")[0]["d"]})
    assert due.status_code == 200, due.text
    eid, _, body = visit(env, h, "Stop brimonidine right eye.", pid=pid)
    p = preview(env, h, eid, body)
    signed(env, h, eid, {**body, "medication_list": {"shown": p["shown"], "answers": [{"med_id": p["questions"][0]["med_id"], "stop": True, "eye": "OD"}]}})
    old, new = tasks(env, pid, "rx")
    assert "NO LONGER WANTED" in old["detail"] and new["title"].endswith("brimonidine OS tid") and "was on hold" in new["detail"]


def test_a_stop_on_the_chart_also_tells_the_pharmacy(env, h):
    long = "one drop three times a day " + "with the bottle kept in the refrigerator " * 9
    eid, pid, body = visit(env, h, "drops.", {"name": "brimonidine", "eye": "OU", "sig": "tid"}, {"name": "timolol", "eye": "OU", "sig": long})
    signed(env, h, eid, body)
    t = next(t for t in tasks(env, pid, "rx") if "brimonidine" in t["title"])
    env["client"].post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"resolution": "called in"})
    for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"]:
        assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "burns"}).status_code == 200
    assert [(t["title"][:32], t["status"]) for t in tasks(env, pid, "rx") if t["status"] != "done"] == [
        ("Prescription not sent electronic", "cancelled"), ("Tell the pharmacy it is stopped:", "open")]


def test_only_the_visits_physician_sees_the_preview(env, h):
    eid, pid, body = visit(env, h, "Stop timolol.")
    for role, code in (("technician", 403), ("frontdesk", 403)):
        assert env["client"].post(f"/encounters/{eid}/medication-list", headers=h[role], json={"medications": []}).status_code == code


def test_an_allergy_recorded_after_the_drug_was_started_is_shown(env, h):
    c, (eid, pid, _) = env["client"], visit(env, h, "observe.")
    put(env, h, pid, name="Cosopt", eye="OU", sig="bid")
    warned = lambda: [a for a in c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["alerts"] if a["id"].startswith("chart:")]
    assert not warned()
    c.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "sulfa", "reaction": "rash"})
    c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": "Asthma", "code": "J45.909"})
    assert [a["severity"] for a in warned()] == ["warn", "warn"] and "On the medication list: Cosopt" in warned()[0]["message"]


# ---------- what the pharmacy is told, over several visits (test_calls.py: with refills by phone) ----------

TIM = "timolol 0.5%"


def _at(env, h, pid, plan, meds=(), stops=()):
    """A whole visit. stops: [(start of the line, eye or None)]"""
    eid, pid, body = visit(env, h, plan, *meds, pid=pid)
    p = preview(env, h, eid, body)
    answers = [{"med_id": next(x for x in [*p["questions"], *p["others"]] if x["label"].startswith(start))["med_id"], "stop": True, **({"eye": eye} if eye else {})} for start, eye in stops]
    signed(env, h, eid, {**body, "medication_list": {"shown": p["shown"], "answers": answers}})
    return pid


def _line_of(name, eye, sig):
    return {"name": name, "eye": eye, "sig": sig}


def _rx(env, h, pid):
    return [t for t in env["client"].get("/tasks", headers=h["technician"]).json() if t["patient_id"] == pid and t["kind"] == "rx"]


def _sent(env, h, pid, outcome="done"):
    for t in _rx(env, h, pid):
        assert env["client"].post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"outcome": outcome, "resolution": "CVS"}).status_code == 200


def _take_off(env, h, pid, start, source=None):
    m = next(m for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"]
             if m["status"] == "active" and ml.label(m).startswith(start) and source in (None, m["source"]))
    assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "no longer needed"}).status_code == 200


def test_one_eye_stopped_then_the_other_changed(env, h):
    """The pharmacy has it for both eyes: that the right one is stopped must still be said."""
    pid = _at(env, h, None, "timolol 0.5% twice a day OU.", [_line_of(TIM, "OU", "twice a day")])
    _sent(env, h, pid)
    _at(env, h, pid, "Stop timolol right eye.", stops=[(TIM, "OD")])
    _at(env, h, pid, "timolol 0.5% once a day OS.", [_line_of(TIM, "OS", "once a day")])
    first, new = sorted(_rx(env, h, pid), key=lambda t: t["title"], reverse=True)
    assert first["title"] == "Tell the pharmacy it is stopped: timolol 0.5% OD" and "Stopped: timolol 0.5% OU twice a day." in first["detail"]
    assert "it replaces: timolol 0.5% OS twice a day. Ask the pharmacy to cancel the old one." in new["detail"]


def test_one_step_of_a_taper(env, h):
    """One step for the left eye is over; the next one goes on, and so do the tasks about the right eye."""
    P = "prednisolone acetate 1%"
    pid = _at(env, h, None, f"{P} four times a day OU for 1 week, then {P} twice a day OU for 1 week.", [_line_of(P, "OU", "four times a day for 1 week"), _line_of(P, "OU", "then twice a day for 1 week")])
    _sent(env, h, pid)
    _at(env, h, pid, "Stop prednisolone right eye.", stops=[(P + " OU four", "OD"), (P + " OU then", "OD")])
    _take_off(env, h, pid, P + " OS four")
    rx = _rx(env, h, pid)
    assert len([t for t in rx if t["title"].endswith(" OD")]) == 2
    t, = [t for t in rx if not t["title"].endswith(" OD")]
    assert "Stopped: prednisolone acetate 1% OS four times a day for 1 week." in t["detail"] and t["detail"].endswith("What is still on the medication list goes on.")


@pytest.mark.parametrize("first,second,named", [
    ("done", "not-done", "twice a day"),      # what the pharmacy has is the one before
    ("done", None, "twice a day"),
    (None, None, None),                       # it never had any
    ("not-done", "not-done", "once a day"),   # not a task without need either, but "not done" is no proof
])
def test_changed_and_stopped(env, h, first, second, named):
    pid = _at(env, h, None, "timolol 0.5% twice a day OU.", [_line_of(TIM, "OU", "twice a day")])
    if first:
        _sent(env, h, pid, first)
    _at(env, h, pid, "timolol 0.5% once a day OU.", [_line_of(TIM, "OU", "once a day")])
    if second:
        _sent(env, h, pid, second)
    _take_off(env, h, pid, TIM)
    assert (not _rx(env, h, pid)) if named is None else named in _rx(env, h, pid)[0]["detail"]


@pytest.mark.parametrize("sent", [False, True])
@pytest.mark.parametrize("sig", ["twice a day", "BID"])
def test_a_signed_line_listed_twice(env, h, sent, sig):
    """The signed one is taken off as doubled: the medicine goes on, and its prescription with it, until the copy goes too."""
    pid = _at(env, h, None, "timolol 0.5% twice a day OU.", [_line_of(TIM, "OU", "twice a day")])
    if sent:
        _sent(env, h, pid)
    assert env["client"].post(f"/patients/{pid}/medications", headers=h["frontdesk"], json=_line_of(TIM, "OU", sig)).status_code == 201
    _take_off(env, h, pid, TIM, "signed visit")
    assert [t["title"] for t in _rx(env, h, pid)] == ([] if sent else ["Prescription not sent electronically: timolol 0.5% OU twice a day"])
    _take_off(env, h, pid, TIM)
    assert [t["title"] for t in _rx(env, h, pid)] == (["Tell the pharmacy it is stopped: timolol 0.5%"] if sent else [])


def test_a_drug_that_stays_plan_text_is_named_at_signing_and_holds_nothing_up(env, h):
    """It may be a sample or on the chart already: one line in the signing window, no question, and never a staff task to prescribe it."""
    eid, pid, body = visit(env, h, "Moxifloxacin every hour right eye.")
    body["medications"] = []
    got = preview(env, h, eid, body)
    assert [(x["words"], x["name"], x["eye"], x["sig"]) for x in got["not_prescribed"]] == [("Moxifloxacin every hour right eye", "moxifloxacin", "OD", "every hour")]
    assert preview(env, h, eid, {**body, "medications": [{"name": "moxifloxacin", "eye": "OD", "sig": "every hour"}]})["not_prescribed"] == []
    from tests.review_util import sign_confirming
    r = sign_confirming(env["client"], h["provider"], eid, body)
    assert r.status_code == 200, r.text
    assert not [t for t in owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s", pid) if "moxifloxacin" in t["title"].lower()]
