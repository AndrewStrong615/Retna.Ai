"""The page a patient takes home, written from the signed note (app/summary.py, migration 044)."""
import datetime as dt
import json
import threading
from pathlib import Path

import psycopg
import pytest

from app import med_list, summary
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

VISITS = json.loads((Path(__file__).parent / "whole_visits.json").read_text())
PRED = "prednisolone acetate 1%"
CATARACT = "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year."


@pytest.mark.parametrize("text, want", [
    ("1 gtt qid x 7 days", "1 drop four times a day for 7 days"), ("BID", "twice a day"), ("t.i.d.", "three times a day"), ("1 drop q4h", "1 drop every 4 hours"),
    ("q 2 hours while awake", "every 2 hours while awake"), ("q1h", "every hour"), ("q4-6h prn", "every 4 to 6 hours as needed"), ("qhs", "at bedtime"), ("hs", "at bedtime"),
    ("250 mg po bid", "250 mg by mouth twice a day"), ("qid x 1 week, then bid x 2 wks", "four times a day for 1 week, then twice a day for 2 weeks"), ("qod", "every other day"),
    ("four times a day for a week, then stop", "four times a day for a week, then stop"), ("1 drop OD qAM", "1 drop OD every morning"), ("2 gtts daily", "2 drops daily"), (None, ""), ("", "")])
def test_directions_in_words(text, want):
    assert summary.plain(text, True) == want


def test_a_plan_keeps_what_can_mean_something_else():
    assert summary.plain("HS keratitis OS, treat bid. PO box on file.") == "HS keratitis OS, treat twice a day. PO box on file."


@pytest.mark.parametrize("sig, eye, left", [
    ("1 drop ac", True, ["ac"]), ("1 drop q4", True, ["q4"]), ("ut dict", True, ["ut", "dict"]), ("every hour WA", True, ["wa"]), ("1 tab OD", False, ["od"]), ("1 tab bid ud", False, ["ud"]), ("taper as directed", True, ["directed"]),
    ("1 gtt OD bid", True, []), ("1 drop twice a day in the right eye", True, []), ("250 mg po every 12 hrs", False, []), ("qid x 1w, then bid x 2 weeks, then stop", True, []), ("1/2 inch ribbon qhs", True, [])])
def test_what_a_patient_may_not_understand_is_found(sig, eye, left):
    assert summary._odd(summary.plain(sig, True), eye) == left


@pytest.mark.parametrize("sig, want", [("1 drop p.r.n. u.d.", "1 drop as needed u.d."), ("b.i.d. Stop on Friday", "twice a day. Stop on Friday"), ("bid for HS keratitis", "twice a day for HS keratitis"), ("1gtt qid", "1 drop four times a day")])
def test_dots_and_letters_that_mean_two_things(sig, want):
    assert summary.plain(sig, True) == want


def on(name, eye="OU", sig="bid"):
    return {"name": name, "eye": eye, "sig": sig}


@pytest.mark.parametrize("sentence, line", [
    ("Continue latanoprost at bedtime both eyes.", on("latanoprost", sig="qhs")), ("Continue latanoprost.", on("latanoprost 0.005%")), ("Continue latanoprost and timolol twice a day.", on("timolol")), ("Refill Xalatan.", on("latanoprost")),
    ("She will continue timolol as before.", on("timolol")), ("Continue timolol right eye.", on("timolol", "OD")), ("Continue latanoprost, timolol, and dorzolamide.", on("dorzolamide", sig="tid")), ("Continue AREDS 2.", on("AREDS 2", "NA")),
    ("Continue PF.", on("PF", "OD", "qid")), ("Continue latanoprost, start timolol.", on("latanoprost", sig="qhs")),
    ("Continue latanoprost nightly both eyes, recheck in 3 months.", on("latanoprost", sig="qhs")), ("IOP at goal, continue latanoprost.", on("latanoprost", sig="qhs")), ("Continue Pred Forte.", on("Pred Forte", "OS", "qid")),
    ("Timolol twice a day.", on("timolol")), ("Continue timolol q12h.", on("timolol"))])
def test_a_plan_that_goes_on_with_a_medicine(sentence, line):
    assert summary._goes_on(sentence, line)


@pytest.mark.parametrize("sentence, line", [
    ("Continue latanoprost and timolol twice a day.", on("latanoprost", sig="qhs")), ("Continue timolol unless she wheezes.", on("timolol")), ("Continue timolol right eye.", on("timolol")), ("Continue timolol 0.5%.", on("timolol 0.25%")),
    ("Cut PF to bid.", on("PF", "OD", "qid")), ("Do not continue timolol.", on("timolol")), ("Continue timolol three times a day.", on("timolol")), ("Continue timolol until the surgery.", on("timolol")), ("Continue to hold timolol.", on("timolol")),
    ("Continue off timolol.", on("timolol")), ("Continue without timolol.", on("timolol")), ("Continue latanoprost, stop timolol.", on("timolol")), ("Continue timolol, start timolol left eye.", on("timolol", "OD")), ("No timolol for now.", on("timolol")),
    ("Continue timolol taper.", on("timolol")), ("Timolol three times a day.", on("timolol"))])
def test_a_plan_that_may_change_it(sentence, line):
    assert not summary._goes_on(sentence, line)


@pytest.mark.parametrize("sig, days", [("qid x 1 week, then bid x 1 week, then stop", 14), ("bid", None), ("bid for 2-3 weeks", 21), ("once a day for a month", 31), ("for 10 days then as needed", None), ("qid for the next two weeks", 14), ("for 1 week, then once a day", None)])
def test_how_long_directions_last(sig, days):
    assert summary._days(sig) == days


@pytest.mark.parametrize("sig, days", [("qid 7 days", 7), ("qid \u00d7 7 days", 7), ("hourly for 48 hours", 2), ("bid for twenty one days", 21), ("bid for 5 more days", 5), ("tid x 2 wks", 14), ("qid until gone", 30),
                                       ("every 3 days", None), ("3 times a week", None), ("bid, recheck in 2 weeks", None)])
def test_how_long_other_wordings_last(sig, days):
    assert summary._days(sig) == days


@pytest.mark.parametrize("sentence", [
    "Continue prednisolone four times a day, starting Friday twice a day.", "Continue prednisolone, begin a slow taper next week.", "Continue prednisolone, add a fifth drop at night.", "Continue prednisolone, start the left eye as well.",
    "Continue prednisolone, start brimonidine, both three times a day.", "Continue prednisolone, start latanoprost and stop the other drop in two weeks.", "Continue prednisolone, start prednisolone left eye."])
def test_a_start_that_is_about_the_same_drop(sentence):
    assert not summary._goes_on(sentence, on(PRED, "OD", "qid"))


@pytest.mark.parametrize("sentence", ["Cut back to once a day.", "Taper to twice a day for one week.", "Skip the evening dose.", "Last dose is Friday.", "Hold it before surgery.", "Only in the right eye from now on.", "Cut PF to twice a day.",
                                      "Increase brim to three times a day.", "Use the yellow cap once a day now.", "Stop the drops.", "Stop them on Monday.",
                                      "Not in the left eye.", "Do not use anything in the right eye until Friday.", "Nothing else in the eye for 3 days.", "Do not use in the left eye.", "Do not put in the right eye.", "Nothing more in the left eye.", "Dilated with drops today, cut the steroid drop to twice a day."])
def test_words_about_a_medicine_without_its_name(sentence):
    assert summary._loose(sentence)


@pytest.mark.parametrize("sentence", ["Continue current drops.", "Same drops.", "No change in drops.", "Warm compresses twice a day.", "Lid scrubs daily.", "Amsler grid once a day.", "Return in 1 month.", "Pressure at goal, continue present drops, recheck in 3 months.", "Doing well, continue drops.", "Visual field at next visit.", "Shield at night.",
                                      "Foreign body removed at the slit lamp.", "Dilated with drops today.", "Not much change in the right eye.",
                                      "Cataract not visually significant in the right eye.", "Do not get water in the eye.", "Injection not needed today in the left eye.", "Dilated with drops today, vision will be blurry."])
def test_words_that_are_about_no_medicine_in_doubt(sentence):
    assert not summary._loose(sentence)


# ---------- through the API ----------

def visit(c, h, text=CATARACT, meds=(), rx=(), plan=None, answers=None, pid=None, **over):
    """A signed visit. `meds`: on the list before; `rx`: prescribed (name, eye, sig); `answers`: {name: the eye that is stopped, "all", or False = it stays}."""
    if pid is None:
        pid = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Test", "last_name": "Home" + str(dt.datetime.now().timestamp())[-9:].replace(".", ""), "dob": "1960-01-01",
                                                                                 "insurance_payer_id": "D1", "insurance_member_id": "M1"}).json()["patient_id"]
    for name, eye, sig in meds:
        assert c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": name, "eye": eye, "sig": sig}).status_code == 201
    eid, pid, _, body = new_visit(c, h, text, pid=pid)
    body = {**body, **over, "medications": [dict(zip(("name", "eye", "sig"), m)) for m in rx]}
    if plan is not None:
        body["findings"] = {**body["findings"], "plan_text": plan}
    if answers is not None:
        w = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={
            "medications": body["medications"], "orders": body["orders"], "follow_up": body["follow_up"], **{k: body["findings"].get(k) for k in ("assessment_text", "plan_text")}}).json()
        rows = {m["name"]: m["med_id"] for m in on_list(env_owner(c), pid)}
        body["medication_list"] = {"shown": w["shown"] if "shown" in w else [], "answers": [{"med_id": str(rows[n]), "stop": bool(e), "eye": e if e in ("OD", "OS") else None} for n, e in answers.items()],
                                   "unclear_settled": True}
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, pid


OWNER = {}


def env_owner(c):
    return OWNER["env"]


@pytest.fixture(autouse=True)
def _owner(env):
    OWNER["env"] = env


def on_list(env, pid):
    return owner_rows(env, "SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", pid)


def page(c, h, eid, who="frontdesk"):
    r = c.get(f"/encounters/{eid}/summary", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def table(s):
    return {(m["name"], m["eye"]): m for m in s["content"]["medicines"]}


def printed(c, h, eid, version=None):
    return c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": version or page(c, h, eid)["content"]["version"]})


def told(c, h, eid):
    """One task for the patient, whichever of their pages it is."""
    pid = owner_rows(env_owner(c), "SELECT patient_id FROM encounters WHERE encounter_id = %s", eid)[0]["patient_id"]
    return [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["patient_id"] == str(pid) and t["title"] == summary.OUT_OF_DATE]


def days_ago(env, pid, days):
    """Everything on this chart happened so many days earlier (signed visits are locked, so without the triggers)."""
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        for table, column in (("medications", "recorded_at"), ("medications", "stopped_at"), ("encounters", "date_of_service"), ("encounters", "signed_at"), ("notes", "created_at"), ("tasks", "created_at"), ("visit_summaries", "made_at")):
            conn.execute(f"UPDATE {table} SET {column} = {column} - {'%s' if column == 'date_of_service' else 'make_interval(days => %s)'} WHERE "
                         + ("encounter_id IN (SELECT encounter_id FROM encounters WHERE patient_id = %s)" if table == "notes" else "patient_id = %s"), (days, pid))


def test_what_was_prescribed_and_what_goes_on(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("latanoprost", "OU", "qhs"), ("metformin", "NA", "500 mg bid"), ("brimonidine", "OD", "bid")], rx=[("timolol 0.5%", "OS", "1 gtt qam")],
                     plan="Start timolol 0.5% every morning left eye. Continue latanoprost at bedtime. Return in 1 year.")
    s = page(c, h, eid)
    t = table(s)
    assert t["timolol 0.5%", "left eye"] == {"name": "timolol 0.5%", "eye": "left eye", "status": "New", "was": None, "how": "1 drop every morning", "corrected": False}
    assert t["latanoprost", "both eyes"]["status"] == "On your list" and t["latanoprost", "both eyes"]["how"] == "at bedtime"
    assert t["brimonidine", "right eye"]["status"] == "On your list"                      # nobody mentioned it: it is still on the list
    assert s["content"]["other_medicines"] == ["metformin"] and len(t) == 3
    assert s["content"]["medicines"][0]["name"] == "timolol 0.5%"
    assert any("Not at the pharmacy yet: timolol 0.5% OS 1 gtt qam" in x for x in s["tell"])
    assert s["content"]["diagnoses"] == ["Age-related nuclear cataract, left eye"]
    assert "H25" not in json.dumps(s["content"]) and "920" not in json.dumps({**s["content"], "version": "", "patient": ""})      # no codes (the version and the made-up name hold random digits)


def test_changed_shows_what_it_was(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("prednisolone acetate 1%", "OD", "qid")], rx=[("prednisolone acetate 1%", "OD", "twice a day for a week, then stop")], plan="Taper. Return in 1 week.", answers={})
    (m,), rows = page(c, h, eid)["content"]["medicines"], on_list(env, pid)
    assert m == {"name": "prednisolone acetate 1%", "eye": "right eye", "status": "Changed", "was": "before: four times a day", "how": "twice a day for a week, then stop", "corrected": False} and len(rows) == 1


def test_stopped_in_one_eye_and_altogether(env, h):
    c = env["client"]
    eid, _ = visit(c, h, meds=[("timolol", "OU", "bid"), ("ketorolac", "OS", "qid")], plan="Stop timolol right eye. Stop ketorolac. Return in 1 year.", answers={"timolol": "OD", "ketorolac": "all"})
    t = table(page(c, h, eid))
    assert t["timolol", "right eye"]["status"] == "Stop" and t["timolol", "right eye"]["how"] == ""
    assert t["timolol", "left eye"]["status"] == "Changed" and t["timolol", "left eye"]["how"] == "twice a day" and t["timolol", "left eye"]["was"] == "before: both eyes, twice a day"
    assert t["ketorolac", "left eye"]["status"] == "Stop" and len(t) == 3


def test_a_question_nobody_answered_is_not_an_instruction(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol. Return in 1 year.")
    s = page(c, h, eid)
    assert table(s)["timolol", "both eyes"]["status"] == "Ask us" and "twice" not in table(s)["timolol", "both eyes"]["how"]
    assert any("Nobody has said yet whether this is stopped: timolol OU bid" in x for x in s["tell"])
    assert printed(c, h, eid).status_code == 201
    # the technician finds out: it is stopped. The patient at home has a page that says "ask us"
    assert c.post(f"/medications/{on_list(env, pid)[0]['med_id']}/stop", headers=h["technician"], json={"reason": "the physician says so"}).status_code == 200
    # typed by the technician, so the desk reads who said what and tells the patient; the page itself says "Stop" only after a physician
    s = page(c, h, eid)
    assert table(s)["timolol", "both eyes"]["status"] == "Ask us" and any("taken off the list by the staff (\u201cthe physician says so\u201d)" in x for x in s["tell"])
    assert len(told(c, h, eid)) == 1


@pytest.mark.parametrize("outcome, words", [("done", "The answer is known now"), ("not-done", "Ask us before you leave")])
def test_a_question_that_was_closed_while_the_line_still_stands(env, h, outcome, words):
    """"Yes, it is stopped" typed into the task and not into the list, or nobody was reached: neither makes "no change" of it."""
    c = env["client"]
    eid, _ = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol. Return in 1 year.")
    printed(c, h, eid)
    t = next(t for t in c.get("/tasks", headers=h["technician"]).json() if t["encounter_id"] == eid and t["title"].startswith("Medication list"))
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"resolution": "Dr says yes, it is stopped", "outcome": outcome}).status_code == 200
    s = page(c, h, eid)
    m = table(s)["timolol", "both eyes"]
    assert m["status"] == "Ask us" and words in m["how"] and len(told(c, h, eid)) == (outcome == "done")
    assert any("closed with \u201cDr says yes, it is stopped\u201d" in x for x in s["tell"]) == (outcome == "done")


ASKED = None


@pytest.mark.parametrize("meds, rx, plan, answers, want", [
    # the plan speaks of a medicine and nobody changed the list: the doctor's words, never "no change"
    ([("timolol", "OU", "bid")], [], "Increase timolol to three times a day.", {}, {("timolol", ""): "Read this"}),
    ([("timolol", "OU", "bid")], [], "No timolol until she sees her cardiologist.", {}, {("timolol", ""): "Read this"}),
    ([("latanoprost", "OD", "qhs")], [], "Use latanoprost in both eyes from now on.", {}, {("latanoprost", ""): "Read this"}),
    ([("ketorolac", "OS", "qid")], [], "Stop ketorolac in two weeks.", {"ketorolac": False}, {("ketorolac", ""): "Read this"}),
    ([(PRED, "OD", "qid")], [(PRED, "OD", "as directed")], "Taper prednisolone to three times a day.", {}, {(PRED, ""): "Read this"}),
    ([("PF", "OD", "qid")], [], "Cut PF to twice a day.", {}, {("PF", ""): "Read this"}),
    # by its class only: which one is meant, the page cannot say
    ([(PRED, "OD", "qid")], [], "Cut the steroid drop to twice a day.", {}, {(PRED, "right eye"): "On your list"}),
    ([("latanoprost", "OU", "qhs")], [], "Start the antibiotic drop four times a day.", {}, {("latanoprost", "both eyes"): "On your list"}),
    ([("latanoprost", "OU", "qhs")], [], "Start preservative free tears four times a day.", {}, {("latanoprost", "both eyes"): "On your list"}),
    ([("latanoprost", "OU", "qhs")], [], "Continue current drops.", {}, {("latanoprost", "both eyes"): "On your list"}),
    # a stop beside a line that goes on
    ([("timolol", "OU", "bid")], [("timolol", "OS", "qd")], "Timolol once a day left eye.", {"timolol": "OD"}, {("timolol", "left eye"): "Ask us", ("timolol", "right eye"): "Stop"}),
    ([(PRED, "OD", "qid")], [(PRED, "OD", "3-2-1 weekly taper")], "Taper prednisolone 3-2-1.", {PRED: "all"}, {(PRED, "right eye"): "Changed"}),
    ([("timolol 0.25%", "OU", "bid")], [("timolol 0.5%", "OU", "bid")], "Increase timolol to 0.5%.", {}, {("timolol 0.5%", "both eyes"): "Changed"}),
    ([("timolol", "OU", "bid")], [("brimonidine", "OU", "bid")], "Replace timolol with brimonidine.", ASKED, {("timolol", "both eyes"): "Ask us", ("brimonidine", "both eyes"): "Prescribed today"}),
    ([("timolol 0.5%", "OU", "bid"), ("dorzolamide 2%", "OU", "tid")], [("Cosopt", "OU", "bid")], "Switch timolol and dorzolamide to Cosopt twice a day.", {"timolol 0.5%": "all", "dorzolamide 2%": "all"},
     {("Cosopt", "both eyes"): "Prescribed today", ("timolol 0.5%", "both eyes"): "Stop", ("dorzolamide 2%", "both eyes"): "Stop"}),
    # the eye
    ([("latanoprost", "NA", "qhs")], [], "Pressure fine.", {}, {("latanoprost", "which eye? ask us before you leave"): "On your list"}),
    ([("latanoprost", "NA", "1 drop right eye qhs")], [], "Pressure fine.", {}, {("latanoprost", "right eye"): "On your list"}),
    ([("timolol", "OD", "1 gtt OS bid")], [], "Pressure fine.", {}, {("timolol", "which eye? ask us before you leave"): "On your list"}),
])
def test_what_the_table_says(env, h, meds, rx, plan, answers, want):
    s = page(env["client"], h, visit(env["client"], h, meds=meds, rx=rx, plan=f"{plan} Return in 1 month.", answers=answers)[0])
    got = {k: m["status"] for k, m in table(s).items()}
    assert got == want, s["content"]["medicines"]
    for m in s["content"]["medicines"]:
        if m["status"] == "Read this":
            assert plan in m["how"] and m["was"].startswith("until now:") and any(plan in x and "Ask the physician" in x for x in s["tell"])
    assert (s["content"]["more_in_plan"] == [plan]) == ("steroid" in plan or "antibiotic" in plan or "tears" in plan)


def test_the_strength_that_changed_is_named(env, h):
    m, = page(env["client"], h, visit(env["client"], h, meds=[("timolol 0.25%", "OU", "bid")], rx=[("timolol 0.5%", "OU", "bid")], plan="Increase timolol to 0.5%. Return in 1 month.", answers={})[0])["content"]["medicines"]
    assert m["was"] == "before: timolol 0.25%, twice a day"


def test_continue_with_nothing_on_file_is_no_direction(env, h):
    s = page(env["client"], h, visit(env["client"], h, rx=[("latanoprost", "OU", "continue")], plan="Continue latanoprost. Return in 1 month.")[0])
    assert "ask us" in s["content"]["medicines"][0]["how"] and any("no directions are written down" in x for x in s["tell"])


def stop(c, h, env, pid, name, eye=None, who="provider"):
    m = next(m for m in on_list(env, pid) if m["name"] == name and eye in (None, m["eye"]))
    assert c.post(f"/medications/{m['med_id']}/stop", headers=h[who], json={"reason": "by phone"}).status_code == 200


def add(c, h, pid, *m):
    assert c.post(f"/patients/{pid}/medications", headers=h["technician"], json=dict(zip(("name", "eye", "sig"), m))).status_code == 201


def test_a_line_that_stood_there_twice(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("latanoprost", "OU", "qhs"), ("latanoprost", "OU", "qhs")], plan="Pressure fine. Return in 1 year.")
    assert [m["status"] for m in page(c, h, eid)["content"]["medicines"]] == ["On your list"]
    printed(c, h, eid)
    stop(c, h, env, pid, "latanoprost")                                              # entered twice by mistake: the patient still uses it
    assert [m["status"] for m in page(c, h, eid)["content"]["medicines"]] == ["On your list"] and not told(c, h, eid)


def test_two_lines_that_do_not_agree(env, h):
    c = env["client"]
    s = page(c, h, visit(c, h, meds=[("timolol", "OU", "bid"), ("timolol", "OU", "qd")], plan="Pressure fine. Return in 1 year.")[0])
    assert [m["status"] for m in s["content"]["medicines"]] == ["Ask us", "Ask us"] and any("more than once for the same eye" in x for x in s["tell"])


def test_a_course_that_is_over(env, h):
    c = env["client"]
    _, pid = visit(c, h, rx=[("moxifloxacin", "OD", "qid for 1 week, then stop"), ("prednisolone acetate 1%", "OD", "qid x 1 week, then bid x 6 weeks")], plan="Moxifloxacin and prednisolone. Return in 4 weeks.")
    days_ago(env, pid, 35)
    t = {m["name"]: m["status"] for m in page(c, h, visit(c, h, plan="Doing well. Return in 1 year.", pid=pid)[0])["content"]["medicines"]}
    assert t == {"moxifloxacin": "Ask us", "prednisolone acetate 1%": "On your list"}


def test_long_directions_do_not_hide_the_question(env, h):
    c = env["client"]
    _, pid = visit(c, h, rx=[("prednisolone acetate 1%", "OD", "four times a day for one week, then three times a day for one week, then twice a day for one week, " + "keeping the eye closed for two minutes each time, " * 5)], plan="Prednisolone. Return in 1 week.")
    m, = page(c, h, visit(c, h, plan="Stop prednisolone, pressure 38. Return in 1 week.", pid=pid)[0])["content"]["medicines"]
    assert m["status"] == "Ask us"


def test_a_question_from_the_visit_before_is_still_open(env, h):
    c = env["client"]
    _, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol. Return in 1 week.")
    m, = page(c, h, visit(c, h, plan="Pressure fine. Return in 1 year.", pid=pid)[0])["content"]["medicines"]
    assert m["status"] == "Ask us"


def test_a_medicine_that_came_after_the_visit(env, h):
    c = env["client"]
    eid, pid = visit(c, h, rx=[("timolol", "OD", "bid")], plan="Start timolol twice a day right eye. Return in 1 year.")
    printed(c, h, eid)
    stop(c, h, env, pid, "timolol")
    add(c, h, pid, "timolol", "OS", "bid")
    assert {k[1]: m["status"] for k, m in table(page(c, h, eid)).items()} == {"left eye": "Added later", "right eye": "Stop"} and len(told(c, h, eid)) == 1


def test_a_patient_who_is_here_again_gets_a_new_page_anyway(env, h):
    c = env["client"]
    eid, pid = visit(c, h)
    printed(c, h, eid)
    new_visit(c, h, CATARACT, pid=pid)                                                # today's visit, not signed yet: the technician goes through the list
    add(c, h, pid, "latanoprost", "OU", "qhs")
    assert not told(c, h, eid)


def test_one_eye_at_the_visit_and_the_other_later(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol right eye. Return in 1 year.", answers={"timolol": "OD"})
    printed(c, h, eid)
    stop(c, h, env, pid, "timolol")
    assert {k[1]: m["status"] for k, m in table(page(c, h, eid)).items()} == {"left eye": "Stop", "right eye": "Stop"} and len(told(c, h, eid)) == 1


def test_an_earlier_visit_that_is_signed_last(env, h):
    c = env["client"]
    a, pid, _, body = new_visit(c, h, CATARACT)
    b, _ = visit(c, h, pid=pid)
    printed(c, h, b)
    owner_rows(env, "UPDATE encounters SET date_of_service = date_of_service - 1 WHERE encounter_id = %s RETURNING 1", a)
    assert sign_confirming(c, h["provider"], a, {**body, "medications": [{"name": "timolol", "eye": "OD", "sig": "bid"}]}).status_code == 200
    assert len(told(c, h, a)) == 1


def test_a_stop_reaches_the_patient_who_has_only_the_older_page(env, h):
    c = env["client"]
    a, pid = visit(c, h, rx=[("timolol", "OD", "bid"), ("moxifloxacin", "OD", "qid")], plan="Start timolol and moxifloxacin right eye. Return in 1 week.")
    printed(c, h, a)
    b, _ = visit(c, h, plan="Pressure fine. Return in 1 year.", pid=pid)                # nobody printed this one
    add(c, h, pid, "aspirin", "NA", "81 mg qd")
    assert not told(c, h, b)
    stop(c, h, env, pid, "timolol")
    stop(c, h, env, pid, "moxifloxacin")
    assert len(told(c, h, b)) == 1


def test_a_correction_of_the_visit_before_stands_on_the_newest_page(env, h):
    c = env["client"]
    a, pid = visit(c, h, rx=[("timolol", "OD", "bid")], plan="Start timolol twice a day right eye. Return in 1 week.")
    b, _ = visit(c, h, plan="Pressure fine. Return in 1 year.", pid=pid)
    printed(c, h, b)
    c.post(f"/encounters/{a}/amend", headers=h["provider"], json={"text": "Timolol is for the left eye."})
    s = page(c, h, b)["content"]
    assert "about your visit on" in s["corrections"][0]["day"] and s["medicines"][0]["corrected"] and len(told(c, h, b)) == 1
    # the desk has told them; nothing new since
    t, = told(c, h, b)
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "phoned"}).status_code == 200
    add(c, h, pid, "metformin", "NA", "500 mg bid")
    assert not told(c, h, b)
    s = page(c, h, b)
    assert any("Read it before you hand this over" in x for x in s["tell"])


def test_a_diagnosis_that_was_a_mistake_leaves_every_page(env, h):
    c = env["client"]
    both = []
    pid = None
    for _ in range(2):
        eid, pid, _, body = new_visit(c, h, CATARACT, pid=pid)
        assert sign_confirming(c, h["provider"], eid, body).status_code == 200
        printed(c, h, eid)
        both.append(eid)
    prob = owner_rows(env, "SELECT problem_id FROM problems WHERE patient_id = %s", pid)[0]["problem_id"]
    assert c.post(f"/problems/{prob}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "never had it"}).status_code == 200
    assert all(page(c, h, e)["content"]["diagnoses"] == [] and len(told(c, h, e)) == 1 for e in both)


def test_a_treatment_entered_again_is_on_the_page(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, CATARACT)
    body["billing"] = {**body["billing"], "procedures": [{"code": "67028", "description": "Intravitreal injection", "modifiers": ["RT"]}]}
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    t = owner_rows(env, "SELECT * FROM treatments WHERE encounter_id = %s", eid)[0]
    assert c.post(f"/treatments/{t['treatment_id']}/remove", headers=h["provider"], json={"reason": "other eye"}).status_code == 200
    r = c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"done_on": str(dt.date.today()), "eye": "OS", "name": t["name"]})
    assert r.status_code == 201, r.text
    assert [d["name"] for d in page(c, h, eid)["content"]["done"]] == ["Intravitreal injection, left eye"]


def test_missing_directions_and_eyes_are_said(env, h):
    c = env["client"]
    eid, _ = visit(c, h, meds=[("brimonidine 0.2% drops", "NA", ""), ("dorzolamide", "OD", "as directed")], rx=[("moxifloxacin", "NA", "ac tid")], plan="Moxifloxacin. Return in 1 year.")
    s = page(c, h, eid)
    t = {m["name"]: m for m in s["content"]["medicines"]}
    assert "ask us" in t["brimonidine 0.2% drops"]["eye"] and "ask us" in t["brimonidine 0.2% drops"]["how"] and "ask us" in t["dorzolamide"]["how"]
    said = " ".join(s["tell"])
    assert "brimonidine 0.2% drops: no directions" in said and "moxifloxacin: the eye is not written down" in said and "\u201cac\u201d in the directions may not be clear" in said


@pytest.mark.parametrize("plan, also", [
    ("Start timolol 0.5% twice a day right eye. Continue latanoprost. Return in 1 year.", ["timolol"]), ("Begin Cosopt. Return in 1 year.", ["dorzolamide", "timolol"]),
    ("Dexamethasone drops four times a day. Return in 1 year.", ["dexamethasone"]), ("Avastin right eye today. Return in 4 weeks.", []), ("Continue Xalatan at bedtime. Return in 1 year.", [])])
def test_a_drug_that_only_the_plan_names(env, h, plan, also):
    """"Add to plan text only": the page must not say that nothing was prescribed."""
    s = page(env["client"], h, visit(env["client"], h, meds=[("latanoprost", "OU", "qhs")], plan=plan)[0])
    assert s["content"]["also_named"] == also and any(f"speaks of {', '.join(also)}, but" in x for x in s["tell"]) == bool(also)


def test_a_line_that_a_correction_is_about_says_so(env, h):
    c = env["client"]
    eid, _ = visit(c, h, rx=[("Cosopt", "OD", "bid"), ("moxifloxacin", "OD", "qid")], plan="Start Cosopt twice a day and moxifloxacin four times a day right eye. Return in 1 year.")
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The timolol dorzolamide drop is for the left eye. Start prednisolone too."})
    s = page(c, h, eid)["content"]
    assert {m["name"]: m["corrected"] for m in s["medicines"]} == {"Cosopt": True, "moxifloxacin": False} and s["also_named"] == ["prednisolone"]


def test_treatments_diagnosis_orders_and_visits(env, h):
    c = env["client"]
    text = "Assessment: wet macular degeneration right eye with active choroidal neovascularization. Plan: intravitreal injection right eye today. Order visual field OU. Return in 4 weeks."
    eid, pid, _, body = new_visit(c, h, text)
    body["billing"] = {**body["billing"], "procedures": [{"code": "67028", "description": "Intravitreal injection", "modifiers": ["RT"]}], "diagnostics": [],
                       "icd10_codes": [{"code": "H35.3211", "description": "wet AMD", "eye": "OD"}, {"code": "H25.12", "description": "cataract", "eye": "OS"}]}
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    s = page(c, h, eid)
    p = s["content"]
    assert p["done"] == [{"name": "Intravitreal injection, right eye", "drug": None}]
    assert p["diagnoses"][0] == "Exudative age-related macular degeneration, right eye, with active choroidal neovascularization"
    assert any("isual field" in o and "both eyes" in o or "OU" in o for o in p["orders"])
    due = dt.date.today() + dt.timedelta(days=28)
    assert p["visits"] == [] and p["to_book"] == [f"Not booked yet: please book a visit for about {summary._day(due)}."] and any("Book it first" in x for x in s["tell"])
    r = next(r for r in c.get("/recalls", headers=h["frontdesk"]).json() if r["patient_id"] == pid)
    assert c.post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": f"{due}T14:30:00"}).status_code in (200, 201)
    p2 = page(c, h, eid)["content"]
    assert len(p2["visits"]) == 1 and summary._day(due) in p2["visits"][0] and "2:30 PM, with Demo Provider" in p2["visits"][0] and not p2["to_book"]
    # the drug that is filled in later stands on the page; a visit or a drug name is no reason to call the patient
    printed(c, h, eid)
    tid = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)[0]["treatment_id"]
    assert c.post(f"/treatments/{tid}/fill", headers=h["technician"], json={"drug": "faricimab"}).status_code == 200
    assert page(c, h, eid)["content"]["done"][0]["drug"] == "faricimab" and not told(c, h, eid) and page(c, h, eid)["printed"]["out_of_date"] is False
    # a treatment or a diagnosis that was a mistake is
    assert c.post(f"/treatments/{tid}/remove", headers=h["provider"], json={"reason": "not given"}).status_code == 200
    assert page(c, h, eid)["content"]["done"] == [] and len(told(c, h, eid)) == 1
    prob = owner_rows(env, "SELECT problem_id FROM problems WHERE patient_id = %s AND code = 'H25.12'", pid)[0]["problem_id"]
    assert c.post(f"/problems/{prob}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "wrong patient"}).status_code == 200
    assert len(page(c, h, eid)["content"]["diagnoses"]) == 1
    (t,) = told(c, h, eid)
    assert "Changed again on" in t["detail"]


def test_a_correction_stands_first_and_the_desk_hears_of_it(env, h):
    c = env["client"]
    eid, _ = visit(c, h, rx=[("timolol", "OD", "bid")], plan="Start timolol twice a day right eye. Return in 1 year.")
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Before anybody printed: fine."})
    assert not told(c, h, eid)
    old = page(c, h, eid)["content"]["version"]
    assert printed(c, h, eid).status_code == 201
    assert page(c, h, eid)["printed"] == {"on": summary._day(dt.date.today()), "by": "Demo Frontdesk", "out_of_date": False}
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Timolol is for the left eye."})
    s = page(c, h, eid)
    assert s["content"]["corrections"][-1]["text"] == "Timolol is for the left eye." and s["printed"]["out_of_date"] and len(told(c, h, eid)) == 1
    assert printed(c, h, eid, old).status_code == 409                                  # the page that was on the screen is not printed any more
    assert printed(c, h, eid).status_code == 201 and not page(c, h, eid)["printed"]["out_of_date"]
    assert len(told(c, h, eid)) == 1                                                  # printed is not told: the desk closes it with how
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "And stronger."})
    assert len(told(c, h, eid)) == 1


def test_a_correction_about_a_letter_is_no_news_for_the_patient(env, h):
    c = env["client"]
    eid, _ = visit(c, h)
    printed(c, h, eid)
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Letter to PCP too."})
    assert page(c, h, eid)["content"]["corrections"] == [] and not told(c, h, eid)
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Letter to PCP too. Stop timolol."})
    assert len(page(c, h, eid)["content"]["corrections"]) == 1 and len(told(c, h, eid)) == 1


def test_a_medicine_stopped_later(env, h):
    c = env["client"]
    eid, pid = visit(c, h, rx=[("timolol", "OU", "bid")], plan="Start timolol twice a day both eyes. Return in 1 year.")
    printed(c, h, eid)
    assert c.post(f"/medications/{on_list(env, pid)[0]['med_id']}/stop", headers=h["provider"], json={"reason": "wheezing"}).status_code == 200
    m, = page(c, h, eid)["content"]["medicines"]
    assert m["status"] == "Stop" and "after this visit" in m["was"] and m["how"] == "" and "wheezing" not in json.dumps(page(c, h, eid)["content"])
    assert len(told(c, h, eid)) == 1


def test_the_page_of_an_earlier_visit_sends_to_the_newest(env, h):
    c = env["client"]
    a, pid = visit(c, h, rx=[("timolol", "OU", "bid")], plan="Start timolol twice a day both eyes. Return in 1 year.")
    printed(c, h, a)
    b, _ = visit(c, h, rx=[("brimonidine", "OU", "bid")], plan="Start brimonidine twice a day both eyes. Return in 1 year.", pid=pid)
    s = page(c, h, a)
    assert s["content"]["newer_visit"] and s["content"]["medicines"] == [] and "newer signed visit" in s["tell"][0] and not s["printed"]["out_of_date"]
    assert {m["name"]: m["status"] for m in page(c, h, b)["content"]["medicines"]} == {"brimonidine": "New", "timolol": "Prescribed today"}     # both visits are today's
    # a stop counts for the newest page only, a correction for the page of its own visit
    printed(c, h, b)
    c.post(f"/medications/{next(m['med_id'] for m in on_list(env, pid) if m['name'] == 'timolol')}/stop", headers=h["technician"], json={"reason": "wheezing"})
    assert [t["encounter_id"] for t in told(c, h, b)] == [b]
    c.post(f"/encounters/{a}/amend", headers=h["provider"], json={"text": "The cataract is in the right eye."})
    assert len(told(c, h, a)) == 1


def test_interpreter_and_clinic_without_a_phone(env, h):
    c = env["client"]
    eid, pid = visit(c, h)
    assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"language": "Spanish", "needs_interpreter": True}).status_code == 200
    s = page(c, h, eid)
    assert s["content"]["interpreter"] == "Spanish" and any("interpreter (Spanish)" in x for x in s["tell"])
    assert s["content"]["phone"] == "(214) 555-0100" and s["content"]["address"] == "1 Demo Way, Dallas, TX 75201"


def test_only_signed_visits_and_only_who_may(env, h):
    c = env["client"]
    eid, pid, _, _ = new_visit(c, h, CATARACT)
    assert c.get(f"/encounters/{eid}/summary", headers=h["frontdesk"]).status_code == 409
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": "x"}).status_code == 409
    eid, _ = visit(c, h)
    assert c.get(f"/encounters/{eid}/summary", headers=h["biller"]).status_code == 403
    for who in ("provider", "technician", "admin"):
        page(c, h, eid, who)
    # what was printed cannot be changed or removed by the API's role
    printed(c, h, eid)
    import psycopg
    from app import db
    clinic, user = owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'admin@demo.example'")[0].values()
    for q in ("UPDATE visit_summaries SET made_at = now()", "DELETE FROM visit_summaries"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.scoped(clinic, user) as conn:
            conn.execute(q)
    assert owner_rows(env, "SELECT count(*) AS n FROM audit_logs WHERE table_name = 'visit_summaries' AND action = 'CREATE'")[0]["n"] >= 1


# ---------- more than one visit ----------

@pytest.mark.parametrize("today, status", [("Pressure fine. Return in 1 year.", "Read this"), ("Continue timolol twice a day. Return in 1 year.", "On your list")])
def test_what_the_visit_before_left_open(env, h, today, status):
    """"Increase timolol" in the last plan, and the list was never changed: open until a visit says something about it."""
    c = env["client"]
    _, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Increase timolol to three times a day. Begin pilocarpine. Return in 1 month.")
    days_ago(env, pid, 30)
    s = page(c, h, visit(c, h, plan=today, pid=pid)[0])
    m, = s["content"]["medicines"]
    assert m["status"] == status and ("Increase timolol to three times a day" in m["how"]) == (status == "Read this") and s["content"]["also_named"] == ["pilocarpine"]


def test_a_correction_of_the_visit_before_counts_until_a_visit_settles_it(env, h):
    c = env["client"]
    a, pid = visit(c, h, rx=[("timolol", "OD", "bid")], plan="Start timolol twice a day right eye. Return in 1 week.")
    assert c.post(f"/encounters/{a}/amend", headers=h["provider"], json={"text": "Timolol is for the left eye."}).status_code == 201
    m, = page(c, h, visit(c, h, plan="Pressure fine. Return in 1 year.", pid=pid)[0])["content"]["medicines"]
    assert m["status"] == "Read this" and "Timolol is for the left eye." in m["how"]


def test_two_visits_on_one_day(env, h):
    """The second doctor's page is the only one with the list: it has what the first one stopped, started and wrote."""
    c = env["client"]
    a, pid = visit(c, h, meds=[("timolol", "OU", "bid"), ("brimonidine", "OU", "bid")], rx=[("dorzolamide 2%", "OU", "tid")], answers={"timolol": "all"},
                   plan="Stop timolol. Increase brimonidine to three times a day. Start dorzolamide three times a day. Return in 1 month.")
    b, _ = visit(c, h, plan="Cataract, observe. Return in 1 year.", pid=pid)
    assert {m["name"]: m["status"] for m in page(c, h, b)["content"]["medicines"]} == {"dorzolamide 2%": "Prescribed today", "brimonidine": "Read this", "timolol": "Stop"} and page(c, h, a)["content"]["newer_visit"]


def test_stopped_on_the_chart_before_the_visit_was_signed(env, h):
    c = env["client"]
    a, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Pressure fine. Return in 1 month.")
    days_ago(env, pid, 30)
    b, _, _, body = new_visit(c, h, CATARACT, pid=pid)
    stop(c, h, env, pid, "timolol")
    assert sign_confirming(c, h["provider"], b, {**body, "medications": []}).status_code == 200
    assert [m["status"] for m in page(c, h, b)["content"]["medicines"]] == ["Stop"]


def test_a_course_that_still_runs_says_since_when(env, h):
    c = env["client"]
    _, pid = visit(c, h, rx=[(PRED, "OD", "qid for 1 week, then bid for 2 weeks, then stop")], plan="Prednisolone. Return in 10 days.")
    days_ago(env, pid, 10)
    m, = page(c, h, visit(c, h, plan="Better. Return in 2 weeks.", pid=pid)[0])["content"]["medicines"]
    assert m["status"] == "On your list" and m["was"] == f"started on {summary._day(dt.date.today() - dt.timedelta(days=10))}"


@pytest.mark.parametrize("stopped, stays", [("timolol 0.5%", "timolol 0.25%"), ("TobraDex ointment", "TobraDex drops")])
def test_a_stop_of_one_strength_or_form_is_said(env, h, stopped, stays):
    c = env["client"]
    eid, pid = visit(c, h, meds=[(stopped, "OD", "bid"), (stays, "OD", "qd")], plan="Doing well. Return in 1 year.")
    stop(c, h, env, pid, stopped)
    assert {m["name"]: m["status"] for m in page(c, h, eid)["content"]["medicines"]} == {stopped: "Stop", stays: "On your list"}


def test_eyes_are_not_read_out_of_other_words(env, h):
    c = env["client"]
    s = page(c, h, visit(c, h, meds=[("latanoprost", "OS", "1 drop right before bed"), ("timolol", "NA", "twice a day, wait between both drops"), ("brimonidine", "OU", "twice a day OD, once a day OS")], plan="Pressure fine. Return in 1 year.")[0])
    assert {m["name"]: m["eye"] for m in s["content"]["medicines"]} == {"latanoprost": "left eye", "timolol": f"which eye? {summary.ASK}", "brimonidine": "both eyes"}


def test_which_medicine_is_stopped_was_answered_in_words_only(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop the purple drop. Return in 1 week.")
    t = next(t for t in c.get("/tasks", headers=h["technician"]).json() if t["encounter_id"] == eid and "which medication does the plan stop" in t["title"])
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"resolution": "it is timolol", "outcome": "done"}).status_code == 200
    s = page(c, h, eid)
    assert s["content"]["which_stops"] and any("closed with \u201cit is timolol\u201d" in x for x in s["tell"])
    stop(c, h, env, pid, "timolol")
    assert not page(c, h, eid)["content"]["which_stops"]


def test_a_visit_that_was_cancelled_gives_no_new_page(env, h):
    """While the patient is here nobody has to call them. They leave without a visit: then they do."""
    c = env["client"]
    eid, pid = visit(c, h)
    printed(c, h, eid)
    b, _, _, _ = new_visit(c, h, CATARACT, pid=pid)
    add(c, h, pid, "latanoprost", "OU", "qhs")
    assert not told(c, h, eid)
    r = c.post(f"/encounters/{b}/cancel", headers=h["provider"], json={"reason": "opened by mistake", "seen": ["a draft note"]})
    assert r.status_code == 200, r.text
    assert len(told(c, h, eid)) == 1


def test_a_correction_of_a_page_nobody_printed_reaches_who_has_the_older_one(env, h):
    c = env["client"]
    a, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Pressure fine. Return in 1 month.")
    printed(c, h, a)
    days_ago(env, pid, 30)
    b, _ = visit(c, h, plan="Pressure fine. Return in 1 year.", pid=pid)
    assert not told(c, h, b)
    c.post(f"/encounters/{b}/amend", headers=h["provider"], json={"text": "Stop timolol today, it makes her wheeze."})
    assert len(told(c, h, b)) == 1


# ---------- a list that the staff tidy up is no word of the physician ----------

@pytest.mark.parametrize("sentence, line, against", [
    ("Start timolol twice daily right eye.", on("timolol", "OD", "once a day"), True), ("Start timolol once a day right eye.", on("timolol", "OD", "twice daily"), True), ("Start timolol OS.", on("timolol", "OD", "bid"), True),
    ("Increase timolol to three times a day.", on("timolol", "OD", "bid"), True), ("Start timolol hourly right eye.", on("timolol", "OD", "bid"), True),
    ("Start timolol four times a day right eye for 1 week, then stop.", on("timolol", "OS", "qid"), True), ("Start timolol twice a day in the left eye only.", on("timolol", "OU", "bid"), True), ("Taper timolol OD.", on("timolol", "OD", "bid"), False),
    ("Start timolol right eye, the left eye had laser.", on("timolol", "OD", "bid"), False), ("Start timolol, not in the left eye.", on("timolol", "OD", "bid"), False), ("Start timolol right eye and latanoprost left eye.", on("timolol", "OS", "bid"), False),
    ("Start timolol OD 1 drop 4x daily for a week.", on("timolol", "OD", "qid"), False), ("Start timolol 6 times a day.", on("timolol", "OD", "six times a day"), False), ("Start timolol 4-6 times a day both eyes.", on("timolol", "OU", "qid"), False),
    ("Start timolol every 12 hours both eyes.", on("timolol", "OU", "bid"), False), ("Start timolol at bedtime OD.", on("timolol", "OD", "once a day"), False), ("Start timolol twice a week.", on("timolol", "OD", "bid"), False),
    ("Start timolol twice a day right eye, check the pressure of both eyes in 1 month.", on("timolol", "OD", "bid"), False), ("Stop timolol left eye.", on("timolol", "OD", "bid"), False), ("Start timolol twice a day, then once a day.", on("timolol", "OD", "qd"), False),
    ("Stop Cosopt twice a day, start timolol every morning.", on("timolol", "OU", "qam"), False), ("Do not use timolol in the left eye.", on("timolol", "OD", "bid"), False), ("Start timolol twice daily both eyes.", on("timolol", "OU", "every morning and evening"), False), ("Start timolol twice daily.", on("timolol", "OU", "qam and qpm"), False),
    ("Start timolol twice a day in the right and left eyes.", on("timolol", "OU", "bid"), False), ("Start timolol four times a day.", on("timolol", "OU", "every 4 hours while awake"), False), ("Timolol twice a day makes her tired.", on("timolol", "OD", "qd"), False),
    # the sixth review: no verb, "while awake", parts of the day; and what is said of another eye beside it
    ("Prednisolone acetate 1% four times a day right eye.", on(PRED, "OS", "qid"), True), ("Timolol hourly OD.", on("timolol", "OD", "qid"), True), ("Continue timolol twice a day right eye.", on("timolol", "OS", "bid"), True),
    ("Change timolol to twice a day.", on("timolol", "OU", "qd"), True), ("Acetazolamide 250 mg four times a day.", on("acetazolamide 250 mg", "NA", "bid"), True), ("Start timolol twice a day right eye.", on("timolol", "OD", "every hour while awake"), True),
    ("Start timolol every hour right eye.", on("timolol", "OD", "qid while awake"), True), ("Start timolol nightly at bedtime.", on("timolol", "OU", "bid"), True), ("Start timolol twice a day with meals.", on("timolol", "OU", "qd"), True),
    ("Start timolol every morning and evening.", on("timolol", "OU", "qid"), True), ("Start timolol twice a day, morning and evening.", on("timolol", "OU", "bid"), False), ("Start timolol three times a day and at bedtime.", on("timolol", "OU", "qid"), False),
    ("Start timolol 0.5% twice a day, recheck pressure right eye in 4 weeks.", on("timolol 0.5%", "OS", "bid"), False), ("Start timolol for amblyopia of the right eye.", on("timolol", "OS", "qd"), False),
    ("Start timolol twice a day both eyes, then SLT right eye.", on("timolol", "OU", "bid"), False), ("Start timolol twice a day, see retina for the right eye.", on("timolol", "OU", "bid"), False),
    ("Start timolol twice a day both eyes, only the right eye was high.", on("timolol", "OU", "bid"), False), ("Start timolol four times a day, right eye, then taper slowly.", on("timolol", "OS", "qid"), True)])
def test_a_plan_that_says_something_else_than_the_prescription(sentence, line, against):
    assert summary._against(sentence, line) == against


@pytest.mark.parametrize("plan", ["Continue timolol, no changes.", "Do not stop timolol.", "Pressure fine.", "Can we stop timolol?", "Stop timolol right."])
def test_words_near_a_medicine_the_staff_took_off(env, h, plan):
    """Only what a physician did makes it "Stop": no reading of the plan (each list of such words was broken by the next review)."""
    c = env["client"]
    a, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol before surgery only. Return in 1 week.", answers={"timolol": False})
    days_ago(env, pid, 30)
    b, _ = visit(c, h, plan=f"{plan} Return in 1 month.", pid=pid)
    stop(c, h, env, pid, "timolol", who="technician")
    m, = page(c, h, b)["content"]["medicines"]
    assert m["status"] == "Ask us" and "taken off your list" in m["was"]


def test_each_eye_with_its_own_directions(env, h):
    s = page(env["client"], h, visit(env["client"], h, rx=[("prednisolone acetate 1%", "OD", "qid"), ("prednisolone acetate 1%", "OS", "bid")],
                                     plan="Start prednisolone four times a day right eye. Start prednisolone twice a day left eye. Return in 1 month.")[0])
    assert [(m["eye"], m["status"], m["how"]) for m in s["content"]["medicines"]] == [("right eye", "New", "four times a day"), ("left eye", "New", "twice a day")] and not any("which one is right" in x for x in s["tell"])


@pytest.mark.parametrize("print_b, typed", [(True, ()), (False, ()), (False, [("Acetazolamide 250 mg", "NA", "four times a day")])])
def test_a_tablet_prescribed_here_and_taken_off_by_phone(env, h, print_b, typed):
    """Also when the technician had typed it in before it was prescribed again."""
    c = env["client"]
    a, pid = visit(c, h, meds=typed, rx=[("acetazolamide 250 mg", "NA", "four times a day")], plan="Start acetazolamide 250 mg four times a day. Return in 1 week.")
    printed(c, h, a)
    days_ago(env, pid, 7)
    b, _ = visit(c, h, plan="Pressure fine. Return in 1 year.", pid=pid)
    if print_b:
        printed(c, h, b)
    stop(c, h, env, pid, on_list(env, pid)[0]["name"], who="technician")
    assert len(told(c, h, b)) == 1 and page(c, h, b)["content"]["medicines"][0]["status"] == "Ask us"


def test_a_medicine_the_staff_took_off_is_not_stopped(env, h):
    c = env["client"]
    a, pid = visit(c, h, meds=[("Systane", "OU", "qid"), ("timolol", "OU", "bid"), ("Zestril 10 mg", "NA", "daily")], plan="Pressure fine. Return in 1 month.")
    days_ago(env, pid, 30)
    b, _, _, body = new_visit(c, h, CATARACT, pid=pid)
    add(c, h, pid, "Genvoya", "NA", "daily")                                          # the wrong chart
    for name in ("Systane", "timolol", "Zestril 10 mg", "Genvoya"):
        stop(c, h, env, pid, name, who="technician")
    add(c, h, pid, "artificial tears", "OU", "qid")
    add(c, h, pid, "timolol", "OD", "bid")                                           # one eye only
    add(c, h, pid, "lisinopril 10 mg", "NA", "daily")
    assert sign_confirming(c, h["provider"], b, {**body, "medications": []}).status_code == 200
    s = page(c, h, b)
    assert {(m["name"], m["eye"]): m["status"] for m in s["content"]["medicines"]} == {("Systane", "both eyes"): "Ask us", ("timolol", "left eye"): "Ask us", ("timolol", "right eye"): "On your list", ("artificial tears", "both eyes"): "On your list"}
    assert s["content"]["other_medicines"] == ["lisinopril 10 mg"] and sum("taken off the list by the staff" in x for x in s["tell"]) == 3 and "Genvoya" not in json.dumps(s)
    # and later: a tablet is no reason to call the patient, a drop is
    printed(c, h, b)
    stop(c, h, env, pid, "lisinopril 10 mg", who="technician")
    assert not told(c, h, b)
    stop(c, h, env, pid, "timolol", who="technician")
    assert len(told(c, h, b)) == 1


def test_the_same_prescription_again_after_the_list_was_cleared(env, h):
    c = env["client"]
    b, pid, _, body = new_visit(c, h, CATARACT)
    add(c, h, pid, "timolol", "OU", "bid")
    stop(c, h, env, pid, "timolol", who="technician")
    assert sign_confirming(c, h["provider"], b, {**body, "medications": [{"name": "timolol", "eye": "OU", "sig": "bid"}]}).status_code == 200
    m, = page(c, h, b)["content"]["medicines"]
    assert m["status"] in ("New", "Prescribed today") and m["was"] is None


@pytest.mark.parametrize("plan, eye, sig, status", [
    ("Start timolol 0.5% once a day left eye.", "OD", "bid", "Read this"), ("Start timolol twice a day left eye.", "OD", "bid", "Read this"), ("Start timolol three times a day right eye.", "OD", "bid", "Read this"),
    ("Start timolol right eye.", "OU", "bid", "Read this"), ("Start timolol twice a day right eye.", "OD", "bid", "New"), ("Start timolol every morning right eye.", "OD", "qd", "New"), ("Start timolol q12h OD.", "OD", "bid", "New"),
    ("Start timolol for the pressure.", "OD", "bid", "New"), ("Start timolol right eye and brimonidine left eye.", "OD", "bid", "New")])
def test_a_plan_and_a_prescription_that_disagree(env, h, plan, eye, sig, status):
    s = page(env["client"], h, visit(env["client"], h, rx=[("timolol 0.5%", eye, sig)], plan=f"{plan} Return in 1 month.")[0])
    m = next(m for m in s["content"]["medicines"] if m["name"] == "timolol 0.5%")
    assert m["status"] == status and any("which one is right" in x for x in s["tell"]) == (status == "Read this")


def test_a_correction_written_after_the_visit_that_followed(env, h):
    """Visit A, visit B, then A is corrected, then visit C: the list still has the wrong eye."""
    c = env["client"]
    a, pid = visit(c, h, rx=[("timolol", "OD", "bid")], plan="Start timolol twice a day right eye. Return in 1 week.")
    days_ago(env, pid, 30)
    visit(c, h, plan="Pressure fine. Return in 1 month.", pid=pid)
    assert c.post(f"/encounters/{a}/amend", headers=h["provider"], json={"text": "Timolol is for the left eye, not the right."}).status_code == 201
    days_ago(env, pid, 20)
    m, = page(c, h, visit(c, h, plan="Doing well. Return in 1 year.", pid=pid)[0])["content"]["medicines"]
    assert m["status"] == "Read this" and "for the left eye" in m["how"]


@pytest.mark.parametrize("how", ["prescribed again", "goes on", "asked while signing"])
def test_an_old_question_that_the_physician_has_settled(env, h, how):
    c = env["client"]
    _, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol. Return in 1 week.")
    days_ago(env, pid, 7)
    e, _ = visit(c, h, pid=pid, **{"prescribed again": {"plan": "Pressure up again. Return in 1 month.", "rx": [("timolol", "OU", "bid")]}, "goes on": {"plan": "Continue timolol twice a day both eyes. Return in 1 month."},
                                   "asked while signing": {"plan": "Stop timolol before the surgery only. Return in 1 month.", "answers": {"timolol": False}}}[how])
    m, = page(c, h, e)["content"]["medicines"]
    assert m["status"] == ("Read this" if how == "asked while signing" else "On your list")


def test_a_diagnosis_entered_twice_and_one_taken_off(env, h):
    c = env["client"]
    eid, pid = visit(c, h)
    printed(c, h, eid)
    assert c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"code": "H25.12", "description": "cataract", "eye": "OS"}).status_code == 201
    prob = owner_rows(env, "SELECT problem_id FROM problems WHERE patient_id = %s ORDER BY recorded_at DESC LIMIT 1", pid)[0]["problem_id"]
    assert c.post(f"/problems/{prob}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "entered twice"}).status_code == 200
    assert page(c, h, eid)["content"]["diagnoses"] and not told(c, h, eid)


def test_only_the_older_page_was_printed_and_it_is_corrected(env, h):
    c = env["client"]
    a, pid = visit(c, h, rx=[("timolol", "OD", "bid")], plan="Start timolol twice a day right eye. Return in 1 week.")
    b, _ = visit(c, h, plan="Pressure fine. Return in 1 year.", pid=pid)
    assert "your later visit that day" in page(c, h, a)["content"]["newer_visit"]
    printed(c, h, a)
    c.post(f"/encounters/{a}/amend", headers=h["provider"], json={"text": "Timolol is for the left eye."})
    assert len(told(c, h, a)) == 1


def test_a_drop_that_is_added_reaches_who_has_only_the_older_page(env, h):
    c = env["client"]
    a, pid = visit(c, h)
    printed(c, h, a)
    days_ago(env, pid, 10)
    b, _ = visit(c, h, pid=pid)                                                       # nobody printed this one
    add(c, h, pid, "timolol", "OU", "bid")
    t, = told(c, h, b)
    assert t["encounter_id"] == b


# ---------- never in the way of the physician ----------

def test_a_fault_of_the_page_never_undoes_a_correction(env, h, monkeypatch):
    c = env["client"]
    eid, pid = visit(c, h)
    printed(c, h, eid)
    monkeypatch.setattr(summary, "compose", lambda *a, **k: 1 / 0)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The cataract is in the right eye."}).status_code == 201
    assert owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s AND kind = 'amendment'", eid)
    t, = told(c, h, eid)
    assert "could not be checked" in t["detail"]


def test_letters_and_days_that_nobody_expects(env, h, monkeypatch):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("dorzolamide", "OU", "1 drop b\u0131d")], plan="Artificial tears q\u0131d. Return in 1 year.")
    assert page(c, h, eid)["content"]["medicines"]
    monkeypatch.setattr(summary.coding, "icd10", lambda day: (_ for _ in ()).throw(LookupError("no list")))
    assert page(c, h, eid)["content"]["diagnoses"]


def test_looking_at_the_page_is_logged_and_checking_it_is_not(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol. Return in 1 year.")
    reads = lambda since: {r["table_name"] for r in owner_rows(env, "SELECT table_name FROM audit_logs WHERE action = 'READ' AND log_id > %s", since)}
    last = lambda: owner_rows(env, "SELECT max(log_id) AS n FROM audit_logs")[0]["n"]
    n = last()
    assert printed(c, h, eid).status_code == 201 and {"notes", "medications", "tasks"} <= reads(n)
    n = last()
    add(c, h, pid, "latanoprost", "OU", "qhs")
    assert len(told(c, h, eid)) == 1 and "notes" not in reads(n) and "medications" not in reads(n)


def test_a_treatment_taken_off_while_another_is_added(env, h):
    """Two people on one chart at the same moment: both are saved."""
    c = env["client"]
    eid, pid = visit(c, h)
    printed(c, h, eid)
    today = str(dt.date.today())
    for _ in range(6):
        t = c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"done_on": today, "eye": "OS", "name": "Intravitreal injection"}).json()[0]["treatment_id"]
        got = []
        jobs = [threading.Thread(target=lambda: got.append(c.post(f"/treatments/{t}/remove", headers=h["provider"], json={"reason": "wrong eye"}).status_code)),
                threading.Thread(target=lambda: got.append(c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"done_on": today, "eye": "OD", "name": "Laser"}).status_code)),
                threading.Thread(target=lambda: got.append(c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The cataract is in the right eye."}).status_code))]
        for j in jobs:
            j.start()
        for j in jobs:
            j.join()
        assert not [x for x in got if x >= 500], got
    assert len(told(c, h, eid)) == 1


def test_printed_and_corrected_at_the_same_moment(env, h):
    """Whichever is first: the print is refused, or the desk hears that the page the patient has is out of date."""
    c = env["client"]
    for i in range(6):
        eid, _ = visit(c, h)
        v, got = page(c, h, eid)["content"]["version"], {}
        jobs = [threading.Thread(target=lambda: got.update(p=printed(c, h, eid, v).status_code)),
                threading.Thread(target=lambda: got.update(a=c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The cataract is in the right eye."}).status_code))]
        for j in jobs if i % 2 else jobs[::-1]:
            j.start()
        for j in jobs:
            j.join()
        assert got["a"] == 201 and (got["p"], len(told(c, h, eid))) in ((201, 1), (409, 0)), got


@pytest.mark.parametrize("v", VISITS, ids=lambda v: v["name"])
def test_the_38_whole_visits(env, h, v):
    """Every medicine the physician signed is on the page with its eye and directions, and every sentence of the plan."""
    c = env["client"]
    pid = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Test", "last_name": f"Whole{VISITS.index(v)}", "dob": "1960-01-01", "insurance_payer_id": "D", "insurance_member_id": "M"}).json()["patient_id"]
    for name, eye, sig in v["chart"].get("medications", []):
        c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": name, "eye": eye, "sig": sig})
    eid, _, _, body = new_visit(c, h, v["say"], pid=pid)
    body["findings"].update(assessment_text=v["a"], plan_text=v["p"])
    body["billing"].update(icd10_codes=[dict(zip(("code", "description", "eye"), d)) for d in v["dx"]], diagnostics=[],
                           procedures=[{"code": x[0], "description": x[1], "modifiers": [x[2]]} for x in v["proc"]])
    body.update(medications=[dict(zip(("name", "eye", "sig"), m)) for m in v["meds"]], orders=[dict(zip(("kind", "title", "eye"), o)) for o in v["orders"]], follow_up=v["fu"])
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    p = page(c, h, eid)["content"]
    assert p["plan"] == v["p"] and p["diagnoses"] and len(p["done"]) == sum(2 if x[2] == "50" else 1 for x in v["proc"])
    for name, eye, sig in v["meds"]:
        assert any(med_list.drugs(m["name"]) == med_list.drugs(name) and m["eye"] in (summary.EYES.get(eye, ""), *(["which eye? " + summary.ASK] if eye == "NA" else [])) and (sig in m["how"] or sig == "continue" and summary.ASK in m["how"]) for m in p["medicines"]), (name, p["medicines"])
    assert all(any(o[1] in x for x in p["orders"]) for o in v["orders"])


# ---------- the clinic's own details ----------

GOOD = {"name": "Demo Eye Clinic", "address_line": "1 Demo Way", "city": "Dallas", "state": "TX", "zip": "75201", "phone": "(214) 555-0100"}


def test_an_administrator_enters_the_clinic(env, h):
    c = env["client"]
    eid, _ = visit(c, h)
    r = c.patch("/clinic/details", headers=h["admin"], json={**GOOD, "name": "  North Eye  ", "state": "tx", "phone": "214.555.0199 x12"})
    assert r.status_code == 200 and r.json() == {**GOOD, "name": "North Eye", "phone": "(214) 555-0199 ext. 12"}
    p = page(c, h, eid)["content"]
    assert p["clinic"] == "North Eye" and p["phone"] == "(214) 555-0199 ext. 12"
    for who in ("provider", "technician", "frontdesk", "biller"):
        assert c.patch("/clinic/details", headers=h[who], json=GOOD).status_code == 403
        assert c.get("/clinic/details", headers=h[who]).json()["name"] == "North Eye"
    assert owner_rows(env, "SELECT name FROM clinics WHERE name = 'Other Eye Clinic'")               # nobody else's
    assert owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'ADMIN' AND table_name = 'clinics' ORDER BY log_id DESC LIMIT 1")[0]["detail"]["name"] == ["Demo Eye Clinic", "North Eye"]
    assert c.patch("/clinic/details", headers=h["admin"], json=GOOD).status_code == 200


@pytest.mark.parametrize("wrong", [{"phone": "555-0100"}, {"phone": "call us"}, {"state": "Texas"}, {"state": "T1"}, {"zip": "7520"}, {"zip": "\u0667\u0665\u0662\u0660\u0661"}, {"name": " "}, {"address_line": ""},
                                   {"city": "D\0"}, {"tax_id": "1"}, {"name": "x" * 61}, {"name": "Clinique \u00c9toile"}, {"city": "A*B"}, {"name": "..."}])
def test_details_that_cannot_be_right(env, h, wrong):
    assert env["client"].patch("/clinic/details", headers=h["admin"], json={**GOOD, **wrong}).status_code == 422


def test_two_administrators_do_not_undo_each_other(env, h):
    c = env["client"]
    assert c.patch("/clinic/details", headers=h["admin"], json={"phone": "2145550177"}).status_code == 200
    assert c.patch("/clinic/details", headers=h["admin"], json={"name": "O\u2019Neil Eye"}).json() == {**GOOD, "phone": "(214) 555-0177", "name": "O'Neil Eye"}
    assert c.patch("/clinic/details", headers=h["admin"], json={}).status_code == 422
    assert c.patch("/clinic/details", headers=h["admin"], json={"phone": None}).status_code == 422
    assert c.patch("/clinic/details", headers=h["admin"], json=GOOD).status_code == 200


def test_a_medicine_that_was_never_this_patients_is_not_stopped(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol", "OU", "bid"), ("dorzolamide", "OD", "tid")], plan="Return in 1 year.")
    line = {m["name"]: m["med_id"] for m in on_list(env, pid)}
    off = lambda name, who: c.post(f"/medications/{line[name]}/stop", headers=h[who], json={"reason": "another patient's", "mistake": True}).status_code      # noqa: E731
    assert off("timolol", "provider") == 200
    s = page(c, h, eid)
    assert "timolol" not in json.dumps(s)                            # no paper names it: nobody needs to hear of it
    assert printed(c, h, eid).status_code == 201 and off("dorzolamide", "technician") == 200
    s = page(c, h, eid)
    assert table(s)["dorzolamide", "right eye"] | {"was": ""} == {**table(s)["dorzolamide", "right eye"], "status": "Ask us", "was": "", "how": "This medicine was on your list by mistake. If you use it, ask us."}
    assert any("by mistake" in x for x in s["tell"]) and not any("taken off the list by the staff" in x for x in s["tell"]) and len(told(c, h, eid)) == 1


def test_a_medicine_the_patient_was_told_about_by_phone_was_a_mistake(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Return in 1 year.")
    assert printed(c, h, eid).status_code == 201
    m = c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": "dorzolamide", "eye": "OU", "sig": "tid"}).json()
    [t] = told(c, h, eid)
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "told the patient by phone"}).status_code == 200
    assert c.post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "another patient's", "mistake": True}).status_code == 200
    s = page(c, h, eid)
    assert "by mistake" in table(s)["dorzolamide", "both eyes"]["how"] and any("by mistake" in x for x in s["tell"]) and len(told(c, h, eid)) == 1
