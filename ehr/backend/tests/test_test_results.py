"""What tests measured (app/test_results.py, audit C13.2). 19 of 35 dictated results were neither in the note nor in a question: now each one is asked about, one press
puts the exact words into the note, and nothing is written down without that press. A doubt about the disease does not reach back into the exam. First the reader alone, then the visit on a real PostgreSQL. Synthetic patients only."""
import itertools
import json
import pathlib
import re
import time

import psycopg
import pytest

from app import scribe, scribe_review, test_results as T
from tests.test_additions import add
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_physician_drafts import save
from tests.review_util import confirm_items

REST = " Assessment: glaucoma both eyes. Plan: continue latanoprost at bedtime both eyes. Return in 6 months."


def pressed(lines):
    """What the button puts into the box (model.fileLines)."""
    return " ".join((x["words"][0].upper() + x["words"][1:]).rstrip(" .,;") + "." for x in lines) or None


def read(text):
    """(what one press puts into the note, what stands beside it on the card, the tests offered for the claim)."""
    r = scribe.structure(text, {})
    items = scribe.review(r, text, {})
    assert sum(i.code == T.CODE for i in items) < 2 and r.findings.test_results is None      # one question, and nothing is written down without the press
    lines, rest = T.lines(text, r.findings)
    assert bool(lines or rest) == any(i.code == T.CODE for i in items)
    if lines and not any(x.get("eyes") for x in lines) and not rest:
        assert not [q for q in T.questions(text, r.findings.model_copy(update={"test_results": pressed(lines)})) if q[0] != "contradiction"], "one press answers it"      # an impossible or a second value is still asked about
    return pressed(lines), rest, [i.field[6:-1] for i in items if i.code == T.OFFER]


# ---------- into the note, word for word ----------

@pytest.mark.parametrize("said", [
    "Pachymetry 510 right, 515 left.", "Gonioscopy open to scleral spur both eyes.", "CCT 540 OD, 545 OS.", "Schirmer 4 millimeters right eye, 6 left eye.", "Angles open.",
    "Pachymetry five hundred ten right, five hundred fifteen left.", "Pachymetry 510 right, 515 left. Gonioscopy open to scleral spur both eyes.", "Pachymetry right eye 510. Left eye 515.",
    "B scan right eye shows vitreous hemorrhage, retina attached.", "Gonioscopy open both eyes, trace pigment, a few iris processes.", "Near point of convergence 14 centimeters.", "Pachymetry:\nOD 510\nOS 515.",
])
def test_one_press_puts_the_result_into_the_note_as_it_was_said(said):
    note, rest, _ = read("Cornea clear both eyes. " + said + REST)
    assert (note.replace(". OS", " OS").replace(": OD", " OD"), rest) == (said.replace(":\n", " ").replace("\n", " ").rstrip(".") + ".", []), (note, rest)


@pytest.mark.parametrize("said", [
    "Pachymetry 510 right, 515.", "Pachymetry 510.", "Pachymetry 18 right.", "Schirmer 4, 6.", "Pachymetry 510 to 515 right eye.",      # which eye, or impossible
    "Pachymetry 510 right eye, sorry, left eye.", "Pachymetry 510 right eye. Sorry, 540.", "Pachymetry 510 right, 515 left. Swap the eyes.",   # corrected
    "Pachymetry 510 right eye. Cornea clear. Pachymetry 540 right eye.",                                                                        # twice
    "Her mother's pachymetry was 510 right, 515 left.", "Pachymetry 510 right and 515 left per Dr. Lee.", "Outside records. Pachymetry 510 right, 515 left.",
    "Gonioscopy shows a funny looking cleft right eye.", "Gonioscopy possibly narrow right eye.",                                               # a word that is not known
])
def test_whatever_is_not_certain_is_the_same_question(said):
    note, rest, _ = read("Cornea clear both eyes. " + said + REST)
    assert note and all(w.rstrip(".") in said for w in note.split(". ")), (note, rest)


@pytest.mark.parametrize("said", ["Order pachymetry.", "Return in 6 months for gonioscopy.", "Discussed gonioscopy with the patient.", "If the angle narrows, laser.", "Open angle glaucoma both eyes.", "Angle closure warning signs reviewed.", "Repeat topography next visit."])
def test_a_plan_or_talk_is_no_result(said):
    assert read("Cornea clear both eyes. " + said + REST)[:2] == (None, [])


def test_the_press_files_the_line_and_answers_the_question():
    said = "Cornea clear both eyes. Pachymetry 510." + REST
    r = scribe.structure(said, {})
    line, = T.lines(said, r.findings)[0]
    assert line == {"structure": "test_results", "eye": None, "eyes": ["OD", "OS"], "words": "Pachymetry 510."} or line["words"] == "Pachymetry 510" and line["eye"] is None
    assert not T.questions(said, r.findings.model_copy(update={"test_results": "Pachymetry 510, right eye."}))      # as the page writes it (model.fileLines)
    assert T.questions(said, r.findings.model_copy(update={"test_results": "Gonioscopy open."}))                     # another test does not answer it


def test_the_model_never_writes_the_box():
    r = scribe.structure("Pachymetry 510 right, 515 left." + REST, {})
    r.findings.test_results = "Pachymetry 600 both eyes."
    T.clear(r)
    assert r.findings.test_results is None


def test_a_reading_fault_becomes_a_question_never_a_lost_result(monkeypatch):
    monkeypatch.setattr(T, "_cut", lambda s: 1 / 0)
    T.pieces.cache_clear()
    text = "Pachymetry 511 right, 516 left." + REST
    r = scribe.structure(text, {})
    assert r.findings.test_results is None and any(i.code == T.CODE for i in scribe.review(r, text, {}))


# ---------- the claim ----------

@pytest.mark.parametrize("said, codes", [
    ("Gonioscopy done today, open both eyes.", ["92020"]),
    ("Pachymetry today 510 right, 515 left.", ["76514"]),
    ("Humphrey visual field done today both eyes.", ["92083"]),
    ("Pachymetry 510 right, 515 left.", []),                                           # when, nobody said
    ("Pachymetry done last year 510 right, 515 left.", []),
    ("Pachymetry done today at Dr. Lee's office 510 right, 515 left.", []),
    ("Pachymetry not done today.", []), ("Order pachymetry today.", []), ("Humphrey visual field today cancelled.", []),
    ("Humphrey visual field done today both eyes. She could not finish it.", []),
])
def test_only_a_test_done_here_today_is_offered(said, codes):
    assert read("Cornea clear both eyes. " + said + REST)[2] == codes


@pytest.mark.parametrize("said", ["OCT done last month by Dr. Lee shows no fluid both eyes.", "She brought an OCT from her retina doctor, no fluid both eyes."])
def test_a_test_from_elsewhere_is_not_billed(said):
    r = scribe.structure("Cornea clear both eyes. " + said + REST, {})
    assert not r.billing.diagnostics
    r = scribe.structure("Cornea clear both eyes. OCT macula both eyes no fluid." + REST, {})
    assert [c.code for c in r.billing.diagnostics] == ["92134"]                           # our own still is


# ---------- a doubt about the disease ----------

EXAM = "Referred by her optometrist for suspicious nerves, no headaches, Cornea clear both eyes, Macula flat both eyes, assessment: possible normal tension glaucoma, right eye worse than left."


@pytest.mark.parametrize("text, quote, doubt", [
    (EXAM, "Macula flat both eyes", False),
    ("Macula flat both eyes, assessment: questionable.", "Macula flat both eyes", True),
    ("Cornea hazy right eye, not sure, assessment: possible glaucoma.", "Cornea hazy right eye", True),
    ("Optic nerve cupped right eye, assessment: possible glaucoma of the optic nerve.", "Optic nerve cupped right eye", True),
    ("Macula flat both eyes, possible edema.", "Macula flat both eyes", True),
    ("Macula edema right eye, impression, possible diabetic macular edema right eye.", "Macula edema right eye", True),
    ("Macula flat right eye, assessment, possible glaucoma, plan, OCT, I think macula is thick.", "Macula flat right eye", True),
])
def test_a_doubt_reaches_back_only_when_it_may_mean_the_finding(text, quote, doubt):
    assert bool(scribe_review.hedged(text, quote, "OD")) is doubt


# ---------- the visit ----------

SAID = "Cornea clear both eyes. Pachymetry 510 right, 515 left. Gonioscopy open to scleral spur both eyes. Schirmer 4. Topography done today, regular both eyes." + REST


def _review(d):
    return {i["code"]: i for i in d["review"]["items"] if i.get("code") in (T.CODE, T.OFFER)}


def test_from_the_dictation_to_the_question_and_back(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=SAID)
    assert body["findings"]["test_results"] is None
    s = save(c, h, eid, body)
    assert s.status_code == 200, s.text
    q = _review(s.json())
    assert q[T.CODE]["blocking"] and [x["words"].rstrip(".") for x in q[T.CODE]["lines"]] == ["Pachymetry 510 right, 515 left", "Gonioscopy open to scleral spur both eyes", "Schirmer 4", "Topography done today, regular both eyes"]
    assert [x.get("eyes") for x in q[T.CODE]["lines"]] == [None, None, ["OD", "OS"], None]
    assert q[T.OFFER]["test"] == {"code": "92025", "description": "Corneal topography"}
    # both presses, as the page makes them
    body["findings"]["test_results"] = "Pachymetry 510 right, 515 left. Gonioscopy open to scleral spur both eyes. Schirmer 4, right eye. Topography done today, regular both eyes."
    body["billing"]["diagnostics"].append({**q[T.OFFER]["test"], "modifiers": []})
    s = save(c, h, eid, body, expected=1)
    assert s.status_code == 200 and not _review(s.json()), s.text


def test_a_result_taken_out_is_asked_about_and_a_signed_one_stands_at_the_next_visit(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, text="Cornea clear both eyes. Pachymetry 510 right, 515 left." + REST)
    body["billing"]["icd10_codes"] = [{"code": "H40.9", "description": "Unspecified glaucoma", "eye": "OU"}]
    r = sign(c, h, eid, {**body, "findings": {**body["findings"], "test_results": None}})
    assert r.status_code == 422 and "Pachymetry 510 right" in r.text
    body["findings"]["test_results"] = "Pachymetry 510 right, 515 left."
    r = sign(c, h, eid, body)
    if r.status_code == 422:
        items = r.json()["detail"]["review"]["items"]
        assert not [i for i in items if i.get("code") == T.CODE]
        r = sign(c, h, eid, {**body, "acknowledgements": confirm_items(items)})
    assert r.status_code == 200, r.text
    assert owner_rows(env, "SELECT test_results FROM clinical_findings WHERE encounter_id = %s", eid)[0]["test_results"] == "Pachymetry 510 right, 515 left."
    p = c.get(f"/patients/{pid}", headers=h["provider"]).json()
    assert [t["said"] for t in p["pressure"]["tests"]] == ["Pachymetry 510 right, 515 left."]      # corneal thickness, beside the target pressure


def _kept(*visits):
    return [(x["said"], x["on"]) for x in T.of_the_eye((words, {"on": on}, [(c, {"on": late}) for c, late in more]) for words, on, *more in visits)]


def test_the_newest_words_of_each_test_and_eye_stand_at_the_next_visits():
    assert _kept(("Pachymetry 520 right.", 3), ("Pachymetry 510 right, 515 left. Schirmer 4 right eye.", 2), ("Pachymetry 500 both eyes. Gonioscopy open both eyes.", 1), (None, 0)) \
        == [("Pachymetry 520 right.", 3), ("Pachymetry 510 right, 515 left.", 2), ("Gonioscopy open both eyes.", 1)]


def test_the_second_eye_said_in_a_sentence_of_its_own_stays():
    assert _kept(("Pachymetry right eye 540. Left eye 545.", 2), ("Pachymetry 500 right, 505 left.", 1)) == [("Pachymetry right eye 540. Left eye 545.", 2)]


@pytest.mark.parametrize("late", ["Correction: gonioscopy was open, not narrow.", "The pachymetry values for the two eyes were swapped."])
def test_a_correction_stands_beside_the_words_and_never_in_their_place(late):
    got = _kept(("Gonioscopy narrow both eyes, occludable.", 2, (late, 9)), ("Gonioscopy open both eyes.", 1))
    assert got == [("Gonioscopy narrow both eyes, occludable.", 2), (late, 9)]


@pytest.mark.parametrize("late", ["That was the left eye.", "Right and left were switched.", "The corneal measurements belong to another person.", "Left 551, not 515.", "Left eye is closed inferiorly.", "Eyes were swapped in this note.",
                                  "Laterality error, reverse the eyes.", "Please disregard the tests, they were done on her husband.", "Entered in error.", "CCT should be 5 fifty.", "Wrong eye."])
def test_every_wording_of_a_correction_stands_at_the_next_visits(late):
    first, second = "Pachymetry 510 right, 515 left.", "Gonioscopy open right eye, narrow left eye."
    assert _kept((f"{first} {second}", 2, (late, 9))) == [(first, 2), (second, 2), (late, 9)]


@pytest.mark.parametrize("new, old", [("Gonioscopy open right eye. Left eye not seen.", "Gonioscopy closed left eye."), ("Gonioscopy open.", "Gonioscopy closed left eye."), ("Pachymetry 545.", "Pachymetry 480 right, 485 left."), ("Gonioscopy no synechiae both eyes.", "Gonioscopy narrow both eyes."),
                                      ("Outside pachymetry 540 right, 545 left.", "Pachymetry 480 right, 482 left."), ("OCT angle narrow both eyes.", "Gonioscopy open both eyes.")])
def test_an_unsure_or_partial_later_result_does_not_hide_the_earlier_one(new, old):
    assert (old, 1) in _kept((new, 2), (old, 1))


@pytest.mark.parametrize("new", ["Gonioscopy in 2015 was open both eyes.", "Gonioscopy last year open both eyes.", "Last gonioscopy showed open angles both eyes.", "Gonioscopy open both eyes by history.", "Pachymetry measured in 2015 was 560 both eyes.", "Previous pachymetry 560 both eyes."])
def test_an_old_value_told_today_does_not_hide_the_measured_one(new):
    old = "Gonioscopy narrow both eyes." if "onio" in new else "Pachymetry 480 both eyes."
    assert _kept((new, 2), (old, 1)) == [(new, 2), (old, 1)]


@pytest.mark.parametrize("new", ["Gonioscopy left eye angle closure.", "Gonioscopy appositional closure right eye.", "NVA left eye.", "Gonioscopy shows neovascularization left eye.", "Gonioscopy left eye is now occluded.", "Gonioscopy plateau iris both eyes.", "Gonioscopy blood in the angle left eye."])
def test_whatever_is_new_in_the_angle_stands_at_the_next_visits(new):
    assert _kept((new, 2), ("Gonioscopy open both eyes.", 1))[0] == (new, 2)


@pytest.mark.parametrize("late", ["Schedule LPI left eye, angle is narrow there.", "Return in 2 weeks instead since the left angle is closed.", "Order LPI, the left angle was closed on gonioscopy.", "Repeat pachymetry next visit, 520 was measured through a scar."])
def test_a_plan_in_a_correction_does_not_hide_what_it_says(late):
    assert (late, 9) in _kept(("Gonioscopy open both eyes. Pachymetry 520 both eyes.", 2, (late, 9)))


@pytest.mark.parametrize("late, shown", [("Last visit's pachymetry was wrong, it belonged to another patient.", True), ("The old gonioscopy is wrong, angles are narrow.", True), ("Angles are narrow, not open.", True), ("Gonioscopy next visit.", False), ("Yes, gonioscopy was performed.", False)])
def test_a_correction_written_at_a_later_visit_without_a_result(late, shown):
    assert ((late, 9) in _kept((None, 2, (late, 9)), ("Gonioscopy open both eyes. Pachymetry 520 both eyes.", 1))) == shown


def test_a_late_correction_of_an_old_visit_does_not_hide_a_newer_measurement():
    assert _kept(("Pachymetry 540 both eyes.", 3), ("Pachymetry 500 both eyes.", 2, ("Pachymetry was 505 both eyes.", 9))) == [("Pachymetry 540 both eyes.", 3)]
    assert _kept((None, 3, ("Pachymetry was 505 both eyes.", 9)), ("Pachymetry 500 both eyes.", 2)) == [("Pachymetry was 505 both eyes.", 9), ("Pachymetry 500 both eyes.", 2)]


def test_the_next_visit_shows_a_correction_beside_the_words_it_corrects(env, h):
    """Through the API: the answer about a bill is no word about the angle, and a real correction stands beside what was signed."""
    from tests.test_pressure import glaucoma, today, visit
    c = env["client"]
    pid, eid = visit(env, h)
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("ALTER TABLE clinical_findings DISABLE TRIGGER USER")
        conn.execute("UPDATE clinical_findings SET test_results = 'Gonioscopy narrow both eyes, occludable.' WHERE encounter_id = %s", (eid,))
        conn.execute("ALTER TABLE clinical_findings ENABLE TRIGGER USER")
    glaucoma(env, h, pid)
    seen = lambda: [x["said"] for x in today(env, h, pid)[1]["tests"]]      # noqa: E731
    assert seen() == ["Gonioscopy narrow both eyes, occludable."]
    r = c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Correction: gonioscopy was open on the left."}); assert r.status_code in (200, 201), r.text
    assert seen() == ["Gonioscopy narrow both eyes, occludable.", "Correction: gonioscopy was open on the left."]


# ---------- words said later ----------

def test_a_result_said_later_is_the_same_question():
    base = "Cornea clear both eyes. Pachymetry 510 right, 515 left." + REST
    _, mine, _, asked = add("Gonioscopy open to scleral spur both eyes.", base=base)
    assert mine.findings.test_results is None and "Pachymetry 510 right" in str(asked) and "Gonioscopy open to scleral spur" in str(asked)


def test_long_and_odd_input_is_quick():
    for text in ("Pachymetry 510 right, 515 left. " * 1300, "gonioscopy open " * 2500, "angle, " * 6000, "pachymetry " * 3600, "oct " * 10000, "a" * 40000, "Pachymetry " + "5" * 30000, "schirmer, " + "4, right, " * 4000):
        T.pieces.cache_clear(); T._spoken.cache_clear()
        t = time.perf_counter()
        r = scribe.ScribeResult.model_validate(scribe.structure("x", {}).model_dump())
        T.lines(text[:40000], r.findings); T.questions(text[:40000], r.findings); T.offers(text[:40000], r.billing)
        assert time.perf_counter() - t < 2, text[:30]


@pytest.mark.parametrize("said", ["Gonioscopy open to scleral spur both eyes.", "Gonioscopy was normal both eyes.", "Narrow angles.", "Schirmer 4."])
def test_a_plain_result_does_not_empty_the_exam(said):
    """ "Cornea clear both eyes." was neither filed nor offered as soon as the angle was mentioned in another sentence."""
    f = scribe.structure(f"Cornea clear both eyes. Anterior chamber deep both eyes. {said}", {}).findings
    assert (f.cornea_od, f.cornea_os, f.anterior_chamber_od, f.anterior_chamber_os) == ("clear", "clear", "deep", "deep")


def test_floaters_in_the_vitreous_are_asked_about():
    """Behind an OCT sentence they were part of its question; now they are one of their own."""
    def asked(text):
        return [i.message for i in scribe.review(scribe.structure(text, {}), text, {}) if "loaters" in i.message]
    assert asked("OCT of the macula right eye subretinal fluid, vitreous right eye floaters.")
    assert not asked("Vitreous clear both eyes. She has floaters.")


# ---------- what two reviewers got past the first version ----------

RESULT = "Pachymetry 510 right, 515 left"


@pytest.mark.parametrize("said", [f"{RESULT}, {x}." for x in ("done at Dr. Lee's office", "from her previous doctor's records", "per last year's chart", "that was in March", "from the prior visit", "I think", "I guess", "not certain", "strike that",
                                                              "ignore that", "belongs to the next patient", "wrong patient", "reversed", "although I could not measure well", "on [DATE]")]
                         + [f"{x}, {RESULT[0].lower()}{RESULT[1:]}." for x in ("The referral letter lists the following", "Two years ago we did several measurements in this patient", "Records show", "Her chart says", "Before LASIK", "Expected", "Her son's results", "On [DATE]")]
                         + [f"{RESULT}. {x}" for x in ("Left is 525.", "Left 525.", "525 on the left.", "Repeat 540 right.", "Ignore that.", "Never mind.", "Strike that last line.", "Omit that.", "Cancel that.", "Please take out the thickness.", "Done last year.",
                                                       "Per Dr. Lee.", "Per outside notes.", "From March.", "Done at her old clinic.", "Dr. Lee did this in March.", "Taken from the referral.", "I am not sure about the left.")]
                         + [f"{RESULT}. Cornea clear both eyes. {x}" for x in ("Make that 540 on the right.", "Actually the thickness on the right is 540.", "I misread the left, it is 525.", "Sorry, I read the thickness from the wrong chart.", "Wait, this is the wrong patient.",
                                                                               "Delete everything so far.", "Start over.", "All testing was from her outside doctor.", "The testing was done by Dr. Lee in March.", "The machine was not calibrated.",
                                                                               "Everything above was from the outside clinic.")]
                         + [f"{x} Gonioscopy open both eyes. {RESULT}." for x in ("Records reviewed from Dr. Smith.", "Previous exam:", "March 2022:", "From the old records:", "Prior testing:", "These are the preoperative measurements.", "Reviewing the note from March.",
                                                                                  "She had testing in Boston.", "Her brother was tested here.", "In March 2023 she was seen by me.")])
def test_what_speaks_against_a_result_stands_beside_it(said):
    note, rest, _ = read(said)
    shown = T._flat(" ".join([note or "", *rest]))
    assert RESULT.lower() in (note or "").lower() and all(T._flat(x) in shown for x in said.split(". ")  if not re.match(r"(?:gonioscopy open|cornea clear) both eyes", x, re.I)), (note, rest)


@pytest.mark.parametrize("said, exam", [("Pachymetry 510 right 515 left retina detached left eye.", "retina detached"), ("Topography regular both eyes, drusen right eye.", "drusen"), ("Gonioscopy open both eyes, 2 plus nuclear sclerosis right eye.", "nuclear sclerosis"),
                                        ("Schirmer 5 right, 6 left, 3 plus staining right.", "staining"), ("pachymetry five ten right five fifteen left cornea clear both eyes lens clear both eyes", "cornea clear")])
def test_the_exam_said_behind_a_test_keeps_its_own_question(said, exam):
    r = scribe.structure(said, {})
    assert any(exam in i.message and i.code != T.CODE for i in scribe.review(r, said, {}))
    assert not any(exam in x["words"] for x in T.lines(said, r.findings)[0])


@pytest.mark.parametrize("said", ["Schirmer 5. Assessment: dry eye. Plan: artificial tears for 5 weeks.", "Schirmer 4 and 6. Plan: tears 4 times a day, return in 6 weeks.", "Lens OS 2 plus nuclear sclerosis. Schirmer 2.",
                                  "Right eye. Gonioscopy open. Cornea clear. Left eye. Cornea hazy.", "Left eye: cornea clear, chamber deep. Angle open.", "Pachymetry, right eye, 510, left eye, 515.", "Pachymetry 510, right, 515, left.",
                                  "Angles are narrow and may close with dilation right eye.", "B scan left eye shows retinal detachment if I read it right."])
def test_a_result_that_is_not_certain_never_vanishes(said):
    assert read(said)[0], read(said)


@pytest.mark.parametrize("said", ["Cornea clear both eyes. Assessment: narrow angles both eyes. Plan: observe.", "Assessment: color vision defect both eyes.", "She has a history of an abnormal topography.", "Carotid ultrasound normal.",
                                  "Renal ultrasound normal both sides."])
def test_a_diagnosis_or_the_history_is_no_result(said):
    assert read(said)[:2] == (None, [])


def test_narrow_angles_stay_when_the_assessment_says_them_too():
    assert read("Gonioscopy narrow both eyes. Assessment: anatomical narrow angles both eyes.")[0] == "Gonioscopy narrow both eyes."


@pytest.mark.parametrize("said", ["No visual field today.", "No pachymetry today.", "No gonioscopy performed.", "Visual field done last month, reviewed today.", "Pachymetry done last visit, not repeated today.", "Previous visual field reviewed today.",
                                  "Topography reviewed today.", "Seen in March. Visual field done, gonioscopy done.", "Chamber deep, angles open today.", "For her husband, visual field done today.", "Gonioscopy done today. No charge.",
                                  "On [DATE], gonioscopy was performed, open both eyes.", "Pachymetry was performed 510 both eyes, on [DATE]."])
def test_what_was_not_done_here_today_is_not_offered(said):
    assert read(said)[2] == []


@pytest.mark.parametrize("said", ["OCT macula today no fluid both eyes, copy to referring doctor.", "OCT macula done here at the clinic today.", "OCT macula today, requested by Dr. Lee.", "Referred by her optometrist, OCT macula shows subretinal fluid left eye.",
                                  "Brought in by her daughter, OCT macula both eyes no fluid."])
def test_our_own_oct_stays_on_the_claim(said):
    assert [c.code for c in scribe.structure(said, {}).billing.diagnostics] == ["92134"]


def test_two_values_or_an_impossible_one_in_the_box_are_asked_about():
    f = scribe.structure("x", {}).findings
    for box, asks in ((f"{RESULT}. Pachymetry 540 right.", True), ("Pachymetry 5400 right, 515 left.", True), (f"{RESULT}.", False), ("Pachymetry right 510, left 515. Schirmer 4 right, 6 left.", False), ("Pachymetry 510 right, was 540 right in 2024.", False)):
        f.test_results = box
        assert any(k == "contradiction" for k, *_ in T.questions("", f)) == asks, box


SENTENCES = json.loads((pathlib.Path(__file__).parent / "test_result_sentences.json").read_text())


@pytest.mark.parametrize("said, line", [
    ("schirmer, 4, right, 9, left, cornea, staining both eyes", "schirmer, 4, right, 9, left"), ("gonioscopy, open, right, closed, left, assessment, angle closure left eye", "gonioscopy, open, right, closed, left"),
    ("pachymetry, 555, right eye, 470, left eye, assessment, glaucoma suspect", "pachymetry, 555, right eye, 470, left eye"), ("pachymetry, right eye, 510, left eye, 515, cornea clear", "pachymetry, right eye, 510, left eye, 515"),
    ("Pachymetry. Right eye. 545. Left eye. 550.", "Pachymetry. Right eye 545. Left eye 550."), ("gonioscopy open both eyes plan return in a year", "gonioscopy open both eyes")])
def test_speech_with_commas_only_keeps_both_eyes(said, line):
    (x,), _ = T.lines(said, scribe.structure(said, {}).findings)
    assert (x["eye"], x["words"]) == ("OU", line)


@pytest.mark.parametrize("said, line", [
    ("Pain left eye, gonioscopy closed 360, right eye open 360.", "left eye, gonioscopy closed 360, right eye open 360."), ("Blunt trauma right eye, B scan retina detached, left eye normal.", "right eye, B scan retina detached, left eye normal."),
    ("Left eye red, pachymetry 610, right eye 540.", "Left eye red, pachymetry 610, right eye 540."), ("Vision loss left eye, color plates 2 of 14, right eye 14 of 14.", "left eye, color plates 2 of 14, right eye 14 of 14."),
    ("Dry right eye, Schirmer 3, left eye 12.", "right eye, Schirmer 3, left eye 12."), ("Decreased vision left eye, FA macular leakage, right eye normal.", "left eye, FA macular leakage, right eye normal.")])
def test_an_eye_named_in_front_of_the_test_stays_with_the_first_value(said, line):
    """The line said "right eye" beside the left eye's closed angle."""
    (x,), _ = T.lines(said, scribe.structure(said, {}).findings)
    assert (x["eye"], x["words"]) == ("OU", line)


@pytest.mark.parametrize("said", ["Trauma left eye. Pachymetry 610, right eye 540.", "cornea clear right eye, pachymetry 530, left eye clear, pachymetry 520", "Pressure 18 right eye, gonioscopy open, left eye 42, gonioscopy closed", "Pachymetry 610, right eye 540."])
def test_a_value_whose_eye_is_not_sure_is_left_to_the_physician(said):
    found, also = T.lines(said, scribe.structure(said, {}).findings)
    assert found and all(x["eye"] is None for x in found) and (also or said == found[0]["words"])


@pytest.mark.parametrize("said", ["Gonioscopy. Right open. Left closed.", "Gonioscopy right. Open. Left. Closed.", "Seidel. Right negative. Left positive.", "B scan both eyes. Right attached. Left detached.", "FA. Right no leakage. Left leakage.", "Gonioscopy both eyes. Right open. Left closed."])
def test_two_eyes_in_telegram_style_are_one_line(said):
    (x,), _ = T.lines(said, scribe.structure(said, {}).findings)
    assert (x["eye"], x["words"]) == ("OU", said)


def test_the_second_eye_is_never_lost_and_no_line_has_the_wrong_eye():
    """2,376 dictations put together from parts whose truth is known: what was said first, how the sentences are cut, where the eye stands. (A past day in front of the test lost the second eye in 360 of them.)"""
    first = ["LPI {} last month", "Cataract surgery {} last year", "Trauma {} yesterday", "Pain {} since yesterday", "Pain {} for 3 days", "Seen last month", "Last visit pressure 30", "Trabeculectomy {} in 2019", "Cornea clear {}", "Pressure 32 {}", "Here for follow up"]
    values = [("gonioscopy", "open", "narrow"), ("gonioscopy", "closed 360", "open"), ("pachymetry", "510", "545"), ("Schirmer", "5", "12"), ("angles", "open", "narrow"), ("Hertel", "18", "21")]
    big = lambda t: t[:1].upper() + t[1:]      # noqa: E731
    for f, e, sep, (t, v, w), (a, b), order in itertools.product(first, ["right eye", "left eye"], [", ", ". "], values, [("right eye", "left eye"), ("left", "right"), ("OD", "OS")], range(3)):
        said = [f"{t} {v} {a}. {big(w)} {b}.", f"{t} {a} {v}. {big(b)} {w}.", f"{t} {v} {a}, {w} {b}."][order]
        text = f.format(e) + sep + (said if sep == ", " else big(said))
        found, also = T.lines(text, scribe.structure(text, {}).findings)
        second = T._flat(f"{b} {w}" if order == 1 else f"{w} {b}")
        assert second in T._flat(" | ".join([*(x["words"] for x in found), *also])), text
        for x in found:      # both values stand in the line, or it is not labelled with the eye of the value it lacks
            assert second in T._flat(x["words"]) or x["eye"] in (None, "OU") or x["eye"] == ("OD" if a in ("right eye", "right", "OD") else "OS"), text


@pytest.mark.parametrize("said, eye", [("LPI right eye last month, gonioscopy open.", None), ("Trauma left yesterday, pachymetry 498.", None), ("Gonioscopy open 360, glaucoma worse right eye.", None), ("Schirmer 5, dry eye worse left.", None), ("Trauma right yesterday, pachymetry 562, right eye 545.", None),
                                       ("Seen last month, pachymetry 510 right. 545 left.", "OU"), ("Trabeculectomy left eye in 2019, axial length 23.5 OD. 24.1 OS.", "OU")])
def test_the_eye_of_a_complaint_or_an_operation_is_not_the_eye_of_the_test(said, eye):
    (x,), _ = T.lines(said, scribe.structure(said, {}).findings)
    assert x["eye"] == eye


@pytest.mark.parametrize("said, eom", [("Hertel 19 right, 24 left, motility full both eyes.", "full both eyes"), ("Cover test shows 20 esotropia, motility full both eyes.", "full both eyes"), ("Forced ductions free, motility limited upgaze left eye.", "limited upgaze left eye")])
def test_a_test_is_not_written_into_the_eye_movements(said, eom):
    f = scribe.structure(said, {}).findings
    assert f.eom == eom and T.lines(said, f)[0]


@pytest.mark.parametrize("new, old", [("Pre-LASIK pachymetry 545 both eyes.", "Pachymetry 440 both eyes."), ("Original pachymetry 540 both eyes.", "Pachymetry 450 both eyes."), ("Pachymetry on file 540 both eyes.", "Pachymetry 450 both eyes."), ("Pachymetry 540 both eyes, doubtful.", "Pachymetry 450 both eyes."),
                                      ("Gonioscopy was open both eyes before the attack.", "Gonioscopy closed left eye."), ("Gonioscopy open both eyes on her first visit.", "Gonioscopy closed left eye."), ("Gonioscopy not done, was open both eyes.", "Gonioscopy closed left eye."),
                                      ("Gonioscopy probably open both eyes, poor view.", "Gonioscopy narrow both eyes."), ("Pachymetry 530, left eye clear.", "Pachymetry 480 left."), ("Pachymetry 545 right, 1 year ago 500 left.", "Pachymetry 505 left."),
                                      ("Gonioscopy closed 360, right eye open 360.", "Gonioscopy open left eye."), ("Gonioscopy narrow right eye, LPI open left eye.", "Gonioscopy closed left eye."), ("Gonioscopy open right eye, plan LPI left eye for narrow angle.", "Gonioscopy closed left eye."),
                                      ("Pachymetry 545 right eye, 550 left eye in 2019.", "Pachymetry 480 right eye."), ("Gonioscopy cannot tell if open right eye.", "Gonioscopy closed right eye.")])
def test_an_old_or_doubtful_value_does_not_hide_the_current_one(new, old):
    assert _kept((new, 2), (old, 1)) == [(new, 2), (old, 1)]


def test_an_eye_that_may_belong_to_the_next_words_is_left_to_the_physician():
    (x,), rest = T.lines("pachymetry 540, right eye, cornea clear", scribe.structure("x", {}).findings)
    assert x["eye"] is None and x["eyes"] == ["OD", "OS"] and rest


@pytest.mark.parametrize("said", ["Anterior chamber right eye shallow with narrow angles. Gonioscopy left eye narrow.", "Chamber right eye shallow with narrow angle. Gonioscopy narrow both eyes.", "Chamber right eye deep, angle open. Gonioscopy shows left eye open."])
def test_the_box_of_one_eye_does_not_answer_for_the_other(said):
    assert read(said)[0]


@pytest.mark.parametrize("said, exam", [("FA not repeated today, retina flat both eyes.", "retina flat"), ("Ultrasound of the left eye shows no mass. Right eye nevus flat, 2 disc diameters.", "nevus flat"), ("B scan flat right eye. Left eye retinal tear at 2 o'clock.", "retinal tear"),
                                        ("FA shows leakage right eye. Left eye retina detached inferiorly.", "retina detached"), ("Pachymetry 520 both eyes, corneal scar left eye.", "corneal scar"), ("Schirmer 5 right eye. Left eye corneal abrasion.", "corneal abrasion")])
def test_the_exam_of_the_other_eye_said_beside_a_test_keeps_its_question(said, exam):
    assert any(exam in i.message and i.code != T.CODE for i in scribe.review(scribe.structure(said, {}), said, {}))


def test_a_plan_said_behind_a_result_is_no_part_of_it():
    assert read(f"{RESULT}, so if the pressure rises we treat.")[:2] == (RESULT + ".", [])


def test_no_dictated_result_of_the_reviewers_is_lost_or_written_down_alone():
    """2,600 dictations of five reviewers. Nothing stands in the note without a press, and no result is dropped in silence."""
    lost = []
    for text in SENTENCES["results"]:
        r = scribe.structure(text, {})
        assert r.findings.test_results is None
        if not any(i.code == T.CODE for i in scribe.review(r, text, {})):
            lost.append(text)
    assert len(lost) <= SENTENCES["may_be_lost"], lost


def test_what_the_reviewers_said_against_a_result_is_shown_beside_it():
    hidden = [(text, against) for text, against in SENTENCES["against"] if T._flat(against) not in T._flat(" ".join([read(text)[0] or "", *read(text)[1]]))]
    assert not hidden, hidden


def test_only_what_was_done_here_today_is_on_the_claim():
    wrong = []
    for text, ours in SENTENCES["offers"]:
        r = scribe.structure(text, {})
        if bool(r.billing.diagnostics or [i for i in scribe.review(r, text, {}) if i.code == T.OFFER]) != ours:
            wrong.append(text)
    assert len(wrong) <= SENTENCES["may_be_wrong"], wrong


def test_a_test_named_with_something_odd_is_asked_about_but_not_an_injected_dye():
    def asks(text):
        r = scribe.structure(text, {})
        return any(i.field == "findings[tests]" or "Tests:" in i.message for i in scribe.review(r, text, {}))
    assert asks("Gonioscopy right eye looks odd.")
    for text in ("Fluorescein injected in the right arm today for the angiogram of the left eye.",
                 "Patient was given an Amsler grid today for the left eye.",
                 "Phaco with goniotomy left eye done today."):
        assert not asks(text), text


@pytest.mark.parametrize("said, asked", [
    ("OCT macula left eye trace fluid, less than last time.", False), ("OCT macula OS less fluid than last visit.", False),
    ("OCT macula OS subretinal fluid improved from last visit.", False), ("OCT macula OD central thickness 310, down from 380 last month.", False),
    ("OCT macula OS from last visit shows fluid.", True), ("OCT macula OS showed more fluid last visit.", True),
    ("OCT from the retina clinic OS less fluid than last time.", True), ("OCT macula OS worse from the retina clinic.", True)])
def test_todays_oct_compared_with_the_last_one_is_not_asked_about(said, asked):
    """Today's own OCT is read beside the scan, also when it is compared with an earlier one; an OCT of another day or place is asked about."""
    text = said + " Assessment: wet AMD OS. Plan: return in 4 weeks."
    assert any(r.field == "findings[tests]" for r in scribe.review(scribe._mock(text), text, {})) == asked
