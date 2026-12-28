"""What was said about his medicines (app/told_meds.py) on its way through the rest of the record: the plan, refills, joined charts, the papers, the next visit. Each case is a fault its reviewer found."""
import pytest

from app import told as told_mod
from app import told_meds
from tests import test_calls, test_join_charts, test_papers, test_record_copy, test_same_again, test_summary
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_med_list import put, tasks
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.review_util import sign_confirming

NOTE = "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: {} Return in 2 months."
BURNED = "He stopped latanoprost himself two months ago because it burned"
LAT = {"name": "latanoprost 0.005%", "eye": "OU", "sig": "1 drop at bedtime"}


def use(env, h, med, kind="not using", words=BURNED, who="provider", **b):
    return env["client"].post(f"/medications/{med}/use", headers=h[who], json={"kind": kind, "words": words if kind else None, **b})


def line(env, med):
    return owner_rows(env, "SELECT * FROM medications WHERE med_id = %s", med)[0]


def said(env, h, eid, **b):
    r = env["client"].post(f"/encounters/{eid}/said-meds", headers=h["provider"], json=b)
    assert r.status_code == 200, r.text
    return r.json()["lines"]


def visit(env, h, plan="observe.", said_="", pid=None):
    eid, pid, _, body = new_visit(env["client"], h, f"{said_} {NOTE.format(plan)}".strip(), pid=pid)
    return eid, pid, body


def signed(env, h, eid, body, **more):
    r = sign_confirming(env["client"], h["provider"], eid, body | more)
    assert r.status_code == 200, r.text


def check_task(env, pid, title=told_meds.TASK):
    return [t for t in tasks(env, pid, "clinical") if t["title"] == title]


# ---------- he does not use it, and the plan goes on with it ----------

ON = [{"med_id": "1", **LAT, "use_kind": "not using", "use_words": BURNED, "use_on": "2026-12-20"}, {"med_id": "2", "name": "metoprolol 50 mg", "eye": "NA", "sig": "daily", "use_kind": "not using", "use_words": "He stopped metoprolol", "use_on": "2026-12-20"}]


@pytest.mark.parametrize("plan", ["Restart latanoprost.", "Continue latanoprost at bedtime both eyes.", "Continue current drops.", "Continue all glaucoma medications.", "No change to drops.", "Resume Xalatan at bedtime.", "Refill latanoprost."])
def test_the_plan_goes_on_with_a_drop_he_had_stopped(plan):
    rows = told_meds.compare([], ON, plan)
    assert [(r["kind"], r["med_id"], r["by"], r["said"]) for r in rows] == [("again", "1", "plan", plan)]


@pytest.mark.parametrize("plan", ["", "Stop latanoprost.", "Continue timolol.", "Do not restart latanoprost.", "Consider restarting latanoprost.", "Switch latanoprost to Vyzulta.", "Continue timolol instead of latanoprost.", "If the pressure is up, restart latanoprost.", "Continue lid hygiene."])
def test_or_it_does_not(plan):
    assert told_meds.compare([], ON, plan) == []


def test_a_prescription_of_today_answers_it():
    assert told_meds.compare([], ON, "Restart latanoprost.", ["latanoprost 0.005%"]) == []


def test_the_plan_that_goes_on_is_pressed_or_asked(env, h):
    eid, pid, body = visit(env, h, "Restart latanoprost.")
    lat = put(env, h, pid, **LAT)
    assert use(env, h, lat).status_code == 200
    row, = [r for r in said(env, h, eid, note=True, plan_text=body["findings"]["plan_text"]) if r["kind"] == "again"]
    assert row["by"] == "plan" and BURNED in row["why"]
    signed(env, h, eid, body)
    task, = check_task(env, pid)
    assert "The plan of this visit: “Restart latanoprost" in task["detail"] and BURNED in task["detail"]
    assert use(env, h, lat, kind=None, seen=BURNED).status_code == 200      # the line is right now, but nobody has asked him: a person closes it
    assert check_task(env, pid)[0]["status"] == "open"


def test_the_technician_reads_what_the_plan_says_about_it(env, h):
    eid, pid, body = visit(env, h, "Continue latanoprost at bedtime both eyes.", BURNED + ".")
    put(env, h, pid, **LAT)
    signed(env, h, eid, body)
    assert "The plan of this visit: “" in check_task(env, pid)[0]["detail"].split("\n")[1]


@pytest.mark.parametrize("words,why", [("She stopped the drops herself.", ""), ("He stopped latanoprost himself because it burned.", "On the list: latanoprost 0.005%, both eyes."), ("He has been out of latanoprost for two weeks.", "On the list: latanoprost 0.005%, both eyes.")])
def test_said_after_the_plan_it_is_quoted(words, why):
    """Behind the plan nothing gets a button, but what he plainly does already is not passed over."""
    row, = told_meds.compare(told_meds.read("Assessment: glaucoma. Plan: observe. " + words), [{"med_id": "1", **LAT, "use_kind": None}], "observe. " + words)
    assert (row["kind"], row["said"], row["why"], row["task"]) == ("named", words[:-1], why, True)


@pytest.mark.parametrize("words", ["He stops latanoprost on Friday.", "He no longer needs latanoprost.", "Stop latanoprost.", "He is off metoprolol.", "He uses latanoprost at bedtime."])
def test_an_instruction_or_nothing_new_is_not(words):
    assert told_meds.compare(told_meds.read("Assessment: glaucoma. Plan: observe. " + words), [{"med_id": "1", **LAT, "use_kind": None}], "observe. " + words) == []


def test_what_is_told_to_the_assistant_belongs_to_no_plan():
    """The told sentences stand behind the whole dictation: until 2026-12-28 they were read as a part of its plan, and most rows were lost once there was a note."""
    text = told_mod.said("Assessment: glaucoma. Plan: continue timolol. Return in 4 months.", [BURNED + ".", "He takes tamsulosin."])
    assert [(r["kind"], r["med_id"]) for r in told_meds.compare(told_meds.read(text), [{"med_id": "1", **LAT, "use_kind": None}], "continue timolol.")] == [("off", "1"), ("add", None)]
    assert [t["name"] for t in told_meds.taken(text, [])] == ["Tamsulosin"]
    assert told_meds.read(str(text)) != told_meds.read(text)      # the same letters, typed as one dictation


# ---------- the words on the line ----------

def test_nobody_writes_over_words_they_have_not_seen(env, h):
    eid, pid, _ = visit(env, h)
    lat = put(env, h, pid, **LAT)
    assert use(env, h, lat, words="He forgets it").status_code == 200
    assert use(env, h, lat, words="It burned").status_code == 409 and line(env, lat)["use_words"] == "He forgets it"
    assert use(env, h, lat, kind=None).status_code == 409
    assert use(env, h, lat, words="He forgets it").status_code == 200      # the same words, sent twice
    assert use(env, h, lat, words="It burned", seen="He forgets it").status_code == 200


def test_a_closed_visit_takes_no_more_words(env, h):
    eid, pid, body = visit(env, h)
    lat = put(env, h, pid, **LAT)
    signed(env, h, eid, body)
    assert use(env, h, lat, encounter_id=eid).status_code == 409 and use(env, h, lat).status_code == 200


def test_one_eye_is_stopped_and_the_words_stay_on_the_other(env, h):
    eid, pid, body = visit(env, h, "Stop latanoprost right eye.")
    lat = put(env, h, pid, **LAT)
    use(env, h, lat, kind="differently", words="He uses it only when he remembers")
    signed(env, h, eid, body, medication_list={"shown": [lat], "answers": [{"med_id": lat, "stop": True, "eye": "OD"}], "unclear_settled": True})
    left, = owner_rows(env, "SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", pid)
    assert (left["eye"], left["use_kind"], left["use_words"]) == ("OS", "differently", "He uses it only when he remembers") and left["use_on"] and left["use_by"]


def test_put_on_the_list_in_two_windows(env, h):
    eid, pid, _ = visit(env, h)
    go = lambda name, **b: env["client"].post(f"/patients/{pid}/medications", headers=h["provider"], json={"name": name, "eye": "NA", "unless_listed": True, **b}).status_code      # noqa: E731
    assert [go("Tamsulosin"), go("tamsulosin "), go("Metoprolol")] == [201, 409, 201]
    assert go("Tamsulosin", unless_listed=False) == 201      # typed on the chart: as before


# ---------- the technician's task ----------

def test_the_task_is_over_when_the_list_says_it(env, h):
    eid, pid, body = visit(env, h, said_=BURNED + ". He takes tamsulosin.")
    lat = put(env, h, pid, **LAT)
    signed(env, h, eid, body)
    put(env, h, pid, name="Tamsulosin 0.4 mg", eye="NA", sig="daily")
    assert check_task(env, pid)[0]["status"] == "open"
    assert env["client"].post(f"/medications/{lat}/stop", headers=h["technician"], json={"reason": "burned"}).status_code == 200
    task, = check_task(env, pid)
    assert (task["status"], task["resolution"]) == ("done", "the medication list says so now")


def test_what_a_person_has_to_settle_stays(env, h):
    eid, pid, body = visit(env, h, said_="He takes latanoprost twice a day. He takes tamsulosin.")
    put(env, h, pid, **LAT)
    signed(env, h, eid, body)
    put(env, h, pid, name="Tamsulosin", eye="NA")
    assert check_task(env, pid)[0]["status"] == "open"


def test_not_done_goes_to_the_physicians_with_the_words_and_still_counts(env, h):
    c = env["client"]
    eid, pid, body = visit(env, h, said_="He takes tamsulosin.")
    signed(env, h, eid, body)
    task, = check_task(env, pid)
    assert c.post(f"/tasks/{task['task_id']}/done", headers=h["technician"], json={"resolution": "he had left", "outcome": "not-done"}).status_code == 200
    again, = check_task(env, pid, told_meds.NOT_DONE)
    assert again["role"] == "provider" and "He takes tamsulosin" in again["detail"]
    new = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    assert "He takes tamsulosin" in str(c.post(f"/encounters/{new}/look-up", headers=h["provider"], json={"question": "Does he take tamsulosin?"}).json())


def test_said_last_time_counts_in_the_drug_check_of_the_next_visit(env, h):
    c = env["client"]
    eid, pid, body = visit(env, h, said_="He takes selegiline.")
    signed(env, h, eid, body)
    new = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    found = c.post(f"/encounters/{new}/check-meds", headers=h["provider"], json={"medications": [{"name": "brimonidine 0.2%", "eye": "OU", "sig": "twice a day"}]}).json()
    assert [a for a in found if "elegiline" in a["message"] and "not checked yet: he takes it" in a["message"]], found


def test_the_signing_window_asks_once(env, h):
    """The plan stops what he had stopped himself: the window's own question is the only one."""
    eid, pid, body = visit(env, h, "Stop latanoprost both eyes.", BURNED + ".")
    lat = put(env, h, pid, **LAT)
    f = body["findings"]
    r = env["client"].post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": [], "orders": [], "follow_up": body["follow_up"], "assessment_text": f["assessment_text"], "plan_text": f["plan_text"]}).json()
    assert [q["med_id"] for q in r["questions"]] == [lat] and r["check"] == []
    signed(env, h, eid, body)
    assert not check_task(env, pid)


def test_not_needed_stays_on_file(env, h):
    eid, pid, body = visit(env, h, said_="He takes tamsulosin.")
    row, = said(env, h, eid, note=True)
    signed(env, h, eid, body, meds_left=[row["id"]])
    kept = owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'SIGN' AND detail ? 'medicines_not_needed' AND record_id = %s", eid)
    assert not check_task(env, pid) and [x["detail"] for x in kept] == [{"medicines_not_needed": [{"kind": "add", "med_id": None}]}]


# ---------- refills ----------

def test_a_drop_he_does_not_use_is_not_ticked_for_a_refill():
    on = [{**m, "use_kind": "not using", "use_words": BURNED, "use_on": "2026-12-20"} if "atanoprost" in m["name"] else m for m in test_same_again.DROPS]
    rows = {r["med"]["name"]: r for r in test_same_again.card("Refill all drops.", active=on)["rows"]}
    assert rows["Timolol 0.5%"]["on"] and not rows["Latanoprost 0.005%"]["on"] and "does not use it now" in rows["Latanoprost 0.005%"]["why"]


def test_a_refill_on_the_phone_ends_it(env, h):
    c, who = env["client"], h
    pid = test_calls.new_patient(c, who["frontdesk"])
    lat, tim = put(env, h, pid, **LAT), put(env, h, pid, name="timolol 0.5%", eye="OU", sig="twice a day")
    use(env, h, lat)
    use(env, h, tim, kind="differently", words="only in the morning")
    cid = test_calls.call(c, who["frontdesk"], pid, "wants both drops again")["call_id"]
    meds = {str(m["med_id"]): {**m, "med_id": str(m["med_id"])} for m in owner_rows(env, "SELECT * FROM medications WHERE patient_id = %s", pid)}
    assert test_calls.answer(c, who["provider"], cid, "refill", refills=[test_calls.want(meds[lat]), test_calls.want(meds[tim])]).status_code == 201
    assert line(env, lat)["use_kind"] is None and line(env, tim)["use_words"] == "only in the morning"      # that one is still not what the list says


# ---------- two charts ----------

def test_the_newer_words_stand_and_the_others_are_named(env, h):
    a, b = test_join_charts.two(env, h)
    mine, theirs = put(env, h, a, **LAT), put(env, h, b, **LAT)
    use(env, h, mine, words="He forgets it", on="2026-01-05")
    use(env, h, theirs, on="2026-06-05")
    test_join_charts.joined(env, h, a, b)
    kept, = owner_rows(env, "SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", a)
    assert (kept["use_words"], str(kept["use_on"])) == (BURNED, "2026-06-05")
    task, = [t for t in tasks(env, a, "clinical") if t["title"].startswith("Two charts were joined: ask how")]
    assert "He forgets it" in task["detail"] and BURNED in task["detail"] and task["role"] == "technician"


def test_older_words_of_the_other_chart_do_not_win(env, h):
    a, b = test_join_charts.two(env, h)
    use(env, h, put(env, h, a, **LAT), words="He forgets it", on="2026-06-05")
    use(env, h, put(env, h, b, **LAT), on="2026-01-05")
    test_join_charts.joined(env, h, a, b)
    assert owner_rows(env, "SELECT use_words FROM medications WHERE patient_id = %s AND status = 'active'", a) == [{"use_words": "He forgets it"}]


def test_said_while_two_people_shared_the_chart(env, h):
    """At a visit opened then nobody knows who came: the words stay on the line, and both technicians ask."""
    a, b = test_join_charts.two(env, h)
    lat = put(env, h, a, **LAT)
    join = test_join_charts.joined(env, h, a, b)
    eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": a}).json()["encounter_id"]
    assert use(env, h, lat, encounter_id=eid).status_code == 200
    assert test_join_charts.separate(env, h, join).status_code == 200
    detail = "\n".join(t["detail"] for t in tasks(env, a, "clinical"))
    assert line(env, lat)["use_words"] == BURNED and "Ask whether this patient said so" in detail and "Said by the other person" not in detail


# ---------- papers ----------

def test_the_copy_of_the_record_says_what_is_not_checked(env, h):
    _, pid = test_record_copy.visit(env, h, "He takes tamsulosin. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: observe.")
    page = test_record_copy.words(test_record_copy.paper(env, h, pid))
    assert "the list was not checked with you since" in page and "“He takes tamsulosin”" in page
    assert any("not on the list yet" in x for x in test_record_copy.state(env, h, pid)["tell"])


def test_the_take_home_page(env, h):
    test_summary.OWNER["env"] = env
    c = env["client"]
    pid = test_calls.new_patient(c, h["frontdesk"])
    lat, tim = put(env, h, pid, **LAT), put(env, h, pid, name="timolol 0.5%", eye="OU", sig="twice a day")
    use(env, h, lat)
    use(env, h, tim, kind="differently", words="He uses timolol only in the morning")
    eid, _ = test_summary.visit(c, h, "He takes tamsulosin. " + test_summary.CATARACT, pid=pid)
    page = test_summary.page(c, h, eid)
    told, rows = " ".join(page["tell"]), test_summary.table(page)
    assert "He takes tamsulosin" in told and "only in the morning" in told and BURNED in told
    assert rows[("latanoprost 0.005%", "both eyes")]["status"] == "Ask us" and rows[("timolol 0.5%", "both eyes")]["status"] == "On your list"


def test_the_plan_goes_on_with_it_so_the_page_does_not_ask(env, h):
    test_summary.OWNER["env"] = env
    c = env["client"]
    pid = test_calls.new_patient(c, h["frontdesk"])
    use(env, h, put(env, h, pid, **LAT))
    eid, _ = test_summary.visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: continue latanoprost at bedtime both eyes. Return 1 year.", pid=pid)
    assert test_summary.table(test_summary.page(c, h, eid))[("latanoprost 0.005%", "both eyes")]["status"] == "On your list"


def test_the_insurer_reads_why_he_does_not_use_it(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Lens OD 2+ nuclear sclerosis. Assessment: cataract OD. Plan: do the prior auth for Vyzulta, right eye.")
    use(env, h, put(env, h, pid, **LAT))
    test_papers.sign(c, h, eid, body)
    sheet = test_papers.page(c, h, test_papers.desk(c, h, eid)[0])
    assert BURNED in str(sheet)


# ---------- third reviewer: what was dropped between the visit and the technician ----------

def check_meds(env, h, eid, **more):
    return [a["message"] for a in env["client"].post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": [{"name": "brimonidine 0.2%", "eye": "OU", "sig": "twice a day"}], **more}).json()]


def test_a_title_before_the_masked_name_hides_nothing(env, h):
    c = env["client"]
    pid = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Harold", "last_name": "Fieldstonexq", "dob": "1950-02-03", "insurance_payer_id": "DEMO1", "insurance_member_id": "M1"}).json()["patient_id"]
    eid, _, _, body = new_visit(c, h, "Mr. Fieldstonexq is here for a check. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: observe. Return in 2 months.", pid=pid)
    body["told"] = ["He takes selegiline 5 mg twice a day."]
    assert [r["kind"] for r in said(env, h, eid, note=True, told=body["told"], plan_text=body["findings"]["plan_text"])] == ["add"]
    assert any("Selegiline" in m for m in check_meds(env, h, eid, told=body["told"]))
    signed(env, h, eid, body)
    assert "selegiline 5 mg twice a day" in check_task(env, pid)[0]["detail"]


@pytest.mark.parametrize("plan, answer", [("Stop latanoprost both eyes.", {"stop": False}), ("Stop latanoprost right eye.", {"stop": True, "eye": "OD"})])
def test_a_stop_that_was_not_all_of_it_leaves_the_task(env, h, plan, answer):
    """The signing window answered "it stays", or stopped one eye: that he uses it in neither eye is still to be put right."""
    eid, pid, body = visit(env, h, plan, BURNED + ".")
    lat = put(env, h, pid, **LAT)
    signed(env, h, eid, body, medication_list={"shown": [lat], "answers": [{"med_id": lat, **answer}], "unclear_settled": True})
    assert BURNED in check_task(env, pid)[0]["detail"]


def test_a_stop_nobody_answered_is_one_task_with_his_words(env, h):
    eid, pid, body = visit(env, h, "Stop latanoprost both eyes.", BURNED + ".")
    put(env, h, pid, **LAT)
    signed(env, h, eid, body)
    [t] = tasks(env, pid, "clinical")
    assert t["title"].startswith("Medication list: is it stopped?") and BURNED in t["detail"]


def test_what_plan_and_patient_disagree_about_does_not_close_itself(env, h):
    eid, pid, body = visit(env, h, "Continue latanoprost at bedtime both eyes.", BURNED + ".")
    lat = put(env, h, pid, **LAT)
    signed(env, h, eid, body)
    assert use(env, h, lat, who="technician").status_code == 200
    assert [t["status"] for t in check_task(env, pid)] == ["open"]


def test_the_opposite_at_the_next_visit_stands_in_the_open_task(env, h):
    eid, pid, body = visit(env, h, "observe.", "He takes selegiline.")
    signed(env, h, eid, body)
    eid, pid, body = visit(env, h, "observe.", "He no longer takes selegiline.", pid=pid)
    assert not [m for m in check_meds(env, h, eid) if "elegiline" in m]
    signed(env, h, eid, body)
    [t] = check_task(env, pid)
    assert "“He takes selegiline”" in t["detail"] and "“He no longer takes selegiline”" in t["detail"]


def test_undo_opens_the_task_that_had_closed_itself(env, h):
    eid, pid, body = visit(env, h, "observe.", "He takes tamsulosin.")
    signed(env, h, eid, body)
    med = put(env, h, pid, name="Tamsulosin", eye="NA")
    assert [t["status"] for t in check_task(env, pid)] == ["done"]
    env["client"].post(f"/medications/{med}/stop", headers=h["technician"], json={"reason": "Entered by mistake at the visit", "mistake": True})
    assert [(t["status"], t["resolution"]) for t in check_task(env, pid)] == [("open", None)]


@pytest.mark.parametrize("words, listed, closes", [
    ("He takes Eliquis 5 mg twice a day", {"name": "Eliquis", "eye": "NA"}, False),              # the dose is missing
    ("He takes Eliquis 5 mg twice a day", {"name": "Eliquis 5 mg", "eye": "NA", "sig": "twice a day"}, True),
    ("He uses brimonidine twice a day in the left eye", {"name": "brimonidine", "eye": "NA", "sig": "twice a day"}, False),
    ("He uses brimonidine twice a day in the left eye", {"name": "brimonidine 0.2%", "eye": "OS", "sig": "twice a day"}, True)])
def test_only_a_list_that_says_all_of_it_closes_the_task(env, h, words, listed, closes):
    eid, pid, body = visit(env, h, "observe.", words + ".")
    signed(env, h, eid, body)
    put(env, h, pid, **listed)
    assert [t["status"] for t in check_task(env, pid)] == ["done" if closes else "open"]


def test_a_second_window_does_not_enter_it_twice(env, h):
    _, pid, _ = visit(env, h, "observe.", "He takes tamsulosin.")
    put(env, h, pid, name="tamsulosin 0.4 mg", eye="NA")
    r = env["client"].post(f"/patients/{pid}/medications", headers=h["provider"], json={"name": "Tamsulosin", "eye": "NA", "sig": "", "unless_listed": True})
    assert r.status_code == 409, r.text
