"""What the patient really takes, said at the visit (app/told_meds.py, audit C25.1): "He stopped latanoprost himself two months ago. He takes tamsulosin."
Before, the list, the checks and the next visit's answers knew nothing of it. Two dangers: a medicine that still vanishes, and a line that nobody meant (a relative's, a question, an order)."""
import datetime as dt
import json
from pathlib import Path

import pytest

from app import drug_check, told, told_meds
from app.scribe import MedDraft
from tests import test_short_answer
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_med_list import put, tasks
from tests.test_phase1 import env, pytestmark  # noqa: F401

LIST = [{"med_id": "1", "name": "latanoprost 0.005%", "eye": "OU", "sig": "1 drop at bedtime"}, {"med_id": "2", "name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}]
DAY = "Dec 28, 2026"


def rows(text, active=LIST, plan="", prescribed=(), sure=True, sex=None):
    return told_meds.compare(told_meds.read(text, sex), active, plan, prescribed, sure, DAY)


def short(text, **k):
    return [(r["kind"], r["label"], r["eye"], r["sig"]) for r in rows(text, **k)]


LAT, TIM = "Latanoprost 0.005%, both eyes", "Timolol 0.5%, both eyes"
CASES = json.loads((Path(__file__).parent / "told_meds_sentences.json").read_text())


@pytest.mark.parametrize("text, kinds", CASES["rows"].items())
def test_the_sentences_of_the_audit_and_the_reviewers(text, kinds):
    """Every one is a line: [kind, medicine] each."""
    assert [[r["kind"], r["label"]] for r in rows(text)] == kinds, short(text)


@pytest.mark.parametrize("text", CASES["none"])
def test_no_button_for_what_the_patient_does_not_take(text):
    """A relative's medicine, a question, "if", the past, an order: never a line that could be pressed."""
    assert not [r for r in rows(text) if r["kind"] != "named"], short(text)


def test_off_says_who_stopped_it_and_why():
    r = rows("He stopped latanoprost himself two months ago because it burned.")[0]
    assert r["take_off"] and r["med_id"] == "1" and r["said"] == "He stopped latanoprost himself two months ago because it burned"


@pytest.mark.parametrize("plan", ["Restart latanoprost.", "Continue latanoprost at bedtime.", "Go back on latanoprost both eyes.", "Resume his drops."])
def test_what_the_plan_goes_on_with_is_not_offered_to_be_taken_off(plan):
    assert not any(r["take_off"] for r in rows("He stopped latanoprost two months ago.", plan=plan))


def test_a_line_that_cannot_be_told_is_named_not_chosen():
    two = [*LIST, {"med_id": "3", "name": "Xalatan", "eye": "OD", "sig": "at bedtime"}]
    r = rows("He stopped latanoprost.", active=two)
    assert [x["kind"] for x in r] == ["named"] and "latanoprost" in r[0]["why"].lower() and not r[0]["med_id"]


def test_brands_and_kinds_are_the_medicine_that_is_listed():
    assert rows("He takes Xalatan.") == [] and rows("He uses Timoptic twice a day.") == []
    assert rows("He is on a blood thinner.", active=[{"med_id": "9", "name": "Eliquis 5 mg", "eye": "NA", "sig": "twice a day"}]) == []


def test_a_chart_two_people_may_share_gets_no_button():
    assert {r["kind"] for r in rows("He stopped latanoprost. He takes tamsulosin.", sure=False)} == {"named"}


def test_of_another_sex_is_somebody_else():
    assert rows("She takes tamsulosin.", sex="M") == [] and rows("He takes tamsulosin.", sex="M")


# ---------- the checks of the visit ----------
def check(said, active=LIST, meds=(), plan=""):
    lists = {"allergies": [], "problems": [], "medications": [{**m, "status": "active"} for m in active]}
    return drug_check.visit(lists, said, [MedDraft(name=n, eye="OU", sig="twice a day") for n in meds], [], [], [], plan, dt.date(1950, 1, 1), dt.date(2026, 12, 28))


def test_a_medicine_he_takes_counts_in_the_drug_check():
    """Brimonidine with an MAO inhibitor: only the words of today know of the second one."""
    hit = lambda text: [a for a in check(text, meds=["brimonidine 0.2%"]) if "rule them out together" in a["message"]]      # noqa: E731
    assert hit("He takes phenelzine. Plan: start brimonidine twice a day both eyes.") and hit("He takes an MAO inhibitor.")
    assert not hit("His wife takes phenelzine.") and not hit("He used to take phenelzine.")
    assert "said" in json.dumps(hit("He takes phenelzine."), default=str)


def test_one_quiet_line_about_the_iris_before_cataract_surgery():
    hit = lambda said, plan, active=LIST: [a for a in check(said, active, plan=plan) if "iris" in a["message"].lower()]      # noqa: E731
    flomax = [{"med_id": "7", "name": "Flomax 0.4 mg", "eye": "NA", "sig": "daily"}]
    for a in (hit("He takes tamsulosin.", "Cataract surgery right eye."), hit("", "Schedule phaco with IOL, left eye.", flomax)):
        assert len(a) == 1 and a[0]["severity"] == "info"
    assert not hit("He takes tamsulosin.", "Return in 2 months.") and not hit("", "Cataract surgery right eye.") and not hit("He takes tamsulosin.", "No cataract surgery for now.")


# ---------- the routes ----------
SPOKEN = "He stopped latanoprost himself two months ago because it burned. He takes tamsulosin and metoprolol. "
TEXT = SPOKEN + "Cornea clear both eyes. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: return in 2 months."


@pytest.fixture
def his(env, h):
    """A visit with both drops on the list and the sentences dictated."""
    c = env["client"]
    eid, pid, note, body = new_visit(c, h, TEXT)
    lat = put(env, h, pid, name="latanoprost 0.005%", eye="OU", sig="1 drop at bedtime")
    tim = put(env, h, pid, name="timolol 0.5%", eye="OU", sig="twice a day")
    return c, eid, pid, body, lat, tim


def said(c, h, eid, **body):
    r = c.post(f"/encounters/{eid}/said-meds", headers=h["provider"], json=body)
    assert r.status_code == 200, r.text
    return r.json()["lines"]


def test_the_box_before_and_after_the_note(his, h):
    c, eid, pid, body, lat, tim = his
    for lines in (said(c, h, eid, transcript=TEXT), said(c, h, eid, note=True)):
        assert [(r["kind"], r["label"]) for r in lines] == [("off", LAT), ("add", "Tamsulosin"), ("add", "Metoprolol")]
        assert lines[0]["med_id"] == lat and lines[0]["take_off"]


def test_nothing_changes_without_a_press(env, his, h):
    c, eid, pid, *_ = his
    said(c, h, eid, note=True)
    assert [m["name"] for m in owner_rows(env, "SELECT name FROM medications WHERE patient_id = %s AND status = 'active' ORDER BY recorded_at", pid)] == ["latanoprost 0.005%", "timolol 0.5%"]


def test_he_is_not_using_it_now_stands_on_the_line(env, his, h):
    c, eid, pid, body, lat, tim = his
    words = "He stopped latanoprost himself two months ago because it burned"
    r = c.post(f"/medications/{lat}/use", headers=h["provider"], json={"kind": "not using", "words": words, "encounter_id": eid})
    assert r.status_code == 200, r.text
    line = next(m for m in c.get(f"/patients/{pid}", headers=h["provider"]).json()["medications"] if m["med_id"] == lat)
    assert (line["use_kind"], line["use_words"], line["status"]) == ("not using", words, "active")
    assert not [r for r in said(c, h, eid, note=True) if r["kind"] == "off"]                       # known: nothing left to press
    assert not tasks(env, pid, "rx")                                                               # the pharmacy hears nothing
    assert c.post(f"/medications/{lat}/use", headers=h["provider"], json={"kind": None, "seen": words}).status_code == 200
    assert owner_rows(env, "SELECT use_kind, use_words, use_on, use_by, use_encounter FROM medications WHERE med_id = %s", lat)[0] == dict.fromkeys(("use_kind", "use_words", "use_on", "use_by", "use_encounter"))


def test_what_the_use_route_refuses(env, his, h):
    c, eid, pid, body, lat, tim = his
    go = lambda who="provider", med=lat, **b: c.post(f"/medications/{med}/use", headers=h[who], json=b).status_code      # noqa: E731
    assert go(kind="not using") == 422 and go(words="abc") == 422 and go(kind="gone", words="abc") == 422
    assert go(kind="not using", words="  ") == 422 and go(kind="not using", words="abc", on="2999-01-01") == 422
    assert go("frontdesk", kind="not using", words="abc") == 403
    other, *_ = new_visit(c, h, "Assessment: dry eye. Plan: tears.")
    assert go(kind="not using", words="abc", encounter_id=other) == 422
    assert c.post(f"/medications/{lat}/stop", headers=h["provider"], json={"reason": "burned"}).status_code == 200
    assert go(kind="not using", words="abc") == 409


def test_unpressed_is_one_task_of_the_technician(env, his, h):
    c, eid, pid, body, *_ = his
    assert sign(c, h, eid, body).status_code == 200
    t = [t for t in tasks(env, pid, "clinical") if t["title"] == told_meds.TASK]
    assert len(t) == 1 and t[0]["role"] == "technician"
    assert "He stopped latanoprost himself two months ago because it burned" in t[0]["detail"] and "Tamsulosin" in t[0]["detail"] and "Metoprolol" in t[0]["detail"]


def test_pressed_or_waved_off_makes_no_task(env, his, h):
    c, eid, pid, body, lat, tim = his
    lines = said(c, h, eid, note=True)
    c.post(f"/medications/{lat}/stop", headers=h["provider"], json={"reason": lines[0]["said"]})
    put(env, h, pid, name="Tamsulosin", eye="NA")
    assert [r["name"] for r in said(c, h, eid, note=True)] == ["Metoprolol"]
    assert sign(c, h, eid, {**body, "meds_left": [lines[2]["id"]]}).status_code == 200
    assert not [t for t in tasks(env, pid, "clinical") if t["title"] == told_meds.TASK]


def test_the_next_visit_knows(env, his, h):
    """Evidence d of the audit: "Is he using latanoprost?" said "On the list now" and nothing else."""
    c, eid, pid, body, *_ = his
    assert sign(c, h, eid, body).status_code == 200
    new = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    ask = lambda q: c.post(f"/encounters/{new}/look-up", headers=h["provider"], json={"question": q}).json()      # noqa: E731
    for q, words in (("Is he using latanoprost?", "He stopped latanoprost himself"), ("Does he take tamsulosin?", "He takes tamsulosin and metoprolol")):
        lines = " ".join(ask(q)["short"]["lines"])
        assert words in lines and "not checked yet" in lines, lines


def test_the_words_on_the_line_are_in_the_answer():
    chart = test_short_answer.walter()
    m = next(m for m in chart["medications"] if m["name"].startswith("latanoprost"))
    m |= {"use_kind": "not using", "use_words": "It burned, so he stopped", "use_on": dt.date(2026, 12, 20)}
    assert "Does not use it now, said Dec 20, 2026: “It burned, so he stopped”" in test_short_answer.ask("Is he using latanoprost?", chart)


def test_a_prescription_of_today_ends_what_was_said_before(env, h):
    c = env["client"]
    eid, pid, note, body = new_visit(c, h, "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: latanoprost 0.005% 1 drop at bedtime both eyes.")
    lat = put(env, h, pid, name="latanoprost 0.005%", eye="OU", sig="1 drop at bedtime")
    c.post(f"/medications/{lat}/use", headers=h["provider"], json={"kind": "not using", "words": "stopped in June", "encounter_id": eid})
    body["medications"] = [{"name": "latanoprost 0.005%", "eye": "OU", "sig": "1 drop at bedtime"}]
    from tests.review_util import sign_confirming
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    assert owner_rows(env, "SELECT use_kind FROM medications WHERE med_id = %s", lat)[0]["use_kind"] is None


def test_what_contradicts_itself_is_one_line_in_the_order_it_was_said():
    text = "He stopped the latanoprost himself. He takes tamsulosin. He uses latanoprost at bedtime."
    rows = [r for r in told_meds.compare(told_meds.read(text, "M"), [{"med_id": "1", "name": "Latanoprost", "eye": "OU", "sig": "at bedtime", "use_kind": None}]) if r["label"] == "Latanoprost"]
    assert [(r["kind"], r["said"]) for r in rows] == [("named", "He stopped the latanoprost himself. He uses latanoprost at bedtime")]


def test_the_reviewers_sentences_read_as_they_were_accepted():
    """About 2,700 sentences and visits of four separate reviewers. A changed answer is read by eye before told_meds_reviewed.json is changed: a wrong button is worse than a missed one, silence is worse than a quote."""
    file, changed = json.loads((Path(__file__).parent / "told_meds_reviewed.json").read_text()), []
    for name, sex, dictated, pressed, plan, lines, counted in file["cases"]:
        active, text = file["lists"][name], told.said(dictated, pressed)
        now = [f"{r['kind']} {r['label']}" + ("" if r["eye"] in (None, "NA") else f" {r['eye']}") + (f" {r['sig']}" if r["sig"] else "") + (", take off" if r["take_off"] else "") + ("" if r["task"] else ", no task")
               for r in told_meds.compare(told_meds.read(text, sex or None), active, plan)]
        if (now, [t["name"] for t in told_meds.taken(text, active, sex or None)]) != (lines, counted):
            changed.append(f"{name}: {dictated[-160:]} || {pressed}\n  was {lines} {counted}\n  now {now}")
    assert not changed, "\n".join(changed)


def test_long_and_odd_input_is_quick():
    import time
    t = time.perf_counter()
    for s in ("he takes timolol and " * 2000, "he stopped " * 4000, "a" * 50000, "latanoprost " * 4000, "He takes tamsulosin. " * 1500, "Medications: " * 2000, "is on a blood thinner, " * 1500, "“İ̇" * 5000):
        told_meds.compare(told_meds.read(s), LIST, s)
        told_meds.taken(s, LIST)
        told_meds.ever(s)
    assert time.perf_counter() - t < 8


@pytest.mark.parametrize("said, rows, counted", [
    ("He stopped latanaprost two months ago.", ["Latanoprost"], []), ("He takes brimonadine twice a day.", ["Brimonidine"], ["Brimonidine"]), ("He takes latanaprost.", [], []),
    ("Father takes timalol.", [], []), ("He is allergic to timalol.", [], []), ("He stopped smoking.", [], []), ("If he takes timalol, call me.", [], []), ("Plan: stop timalol.", [], [])])
def test_a_misspelled_name_is_quoted_and_never_a_button(said, rows, counted):
    listed = [{"med_id": "1", "name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"}]
    lines = told_meds.compare(told_meds.read(said), listed, "")
    assert [(r["kind"], r["label"], r["said"]) for r in lines] == [("named", x, said.rstrip(".")) for x in rows]
    assert [t["name"] for t in told_meds.taken(said, listed)] == counted


def test_steroids_for_an_iritis_are_the_listed_drops():
    """Clinic day 2026-12-28, "steroid responder": the technician was asked about "steroids" although his prednisolone drops stood on the list."""
    drops = [{"med_id": "1", "name": "prednisolone acetate 1%", "eye": "OD", "sig": "four times a day", "status": "active"}]
    rows = lambda text, lines: told_meds.compare(told_meds.read(text), lines)      # noqa: E731
    assert rows("Two weeks on steroids for iritis in the right eye.", drops) == []
    assert [r["label"] for r in rows("Two weeks on steroids for iritis in the right eye.", [])] == ["Steroids"]
    assert [r["label"] for r in rows("Two weeks on steroids for iritis in the left eye.", drops)] == ["Steroids"]
    for text in ("He is on oral steroids for iritis.", "He is on steroids for asthma.", "He is on steroids for his lungs."):
        assert [r["label"] for r in rows(text, drops)] == ["Steroids"], text
