"""One press on an instruction to the visit assistant finishes it (app/told.py): the row it shows is the row that is filed, nobody asks about it again, and
whatever is not sure takes the old way. First the sentences alone, then the routes on a real PostgreSQL. Synthetic patients only."""
import json
import pathlib

import pytest

from app import main, scribe, told  # noqa: F401   (main first: it imports the rest in the right order)
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_drafts import save, url

BASE = "Cornea clear both eyes. Lens 1+ NS both eyes. Macula flat both eyes. Assessment: dry eye both eyes. Plan: warm compresses."
O, M = scribe.Order, scribe.MedDraft


def labels(words, **note):
    return [("there: " if r["there"] else "") + r["label"] for r in told.look(told.Told(words=words, **note))["rows"]]


# The instructions of the audit (2026-12-26) as the page writes them. 26 of the 31 are one row or two; the other five change what the patient takes already and go the old way.
@pytest.mark.parametrize("words, rows", [
    ("Order an OCT macula right eye.", ["Order: OCT macula, right eye"]),
    ("Get a visual field both eyes next visit.", ["Order: Visual field next visit, both eyes"]),
    ("Get OCT of the nerve OU today.", ["Order: OCT of the nerve today, both eyes"]),
    ("Order fluorescein angiogram right eye.", ["Order: Fluorescein angiogram, right eye"]),
    ("Order a B-scan left eye stat.", ["Order: B-scan stat, left eye"]),
    ("Schedule cataract surgery left eye.", ["Order: Cataract surgery, left eye"]),
    ("Schedule her for SLT right eye.", ["Order: SLT, right eye"]),
    ("Book an injection in 4 weeks right eye.", ["Order: Injection in 4 weeks, right eye"]),
    ("See him in 6 months with a field and OCT.", ["See him in 6 months with a field and OCT"]),
    ("Return in 3 months for pressure check.", ["Return in 3 months for pressure check"]),
    ("RTC 4 weeks.", ["RTC 4 weeks"]),
    ("Follow up in 1 week.", ["Follow up in 1 week"]),
    ("Start timolol twice a day right eye.", ["Prescribe timolol, right eye: twice a day"]),
    ("Start her on Cosopt BID both eyes.", ["Prescribe Cosopt, both eyes: BID"]),
    ("Add dorzolamide three times a day right eye.", ["Prescribe dorzolamide, right eye: three times a day"]),
    ("Stop the brimonidine.", []), ("Switch latanoprost to Lumigan, right eye.", []), ("Change timolol to once a day, right eye.", []),
    ("Refill latanoprost for 3 months, right eye.", []), ("Taper the prednisolone by one drop a week, right eye.", []),
    ("Renew his Eylea authorization.", ["Task for the front desk: renew his Eylea authorization"]),
    ("Refer to retina.", ["Refer to retina"]),
    ("Refer him to Dr. Kim for the macular hole, right eye.", ["Refer him to Dr. Kim for the macular hole, right eye"]),
    ("Get an MRI of the brain and orbits.", ["Order: MRI of the brain and orbits"]),
    ("Order an A1c.", ["Order: A1c"]),
    ("Letter to his PCP.", ["Letter to his PCP"]),
    ("Tell the front desk to call his daughter.", ["Task for the front desk: call his daughter"]),
    ("Ask the technician to dilate him.", ["Task for the technician: dilate him"]),
    ("Have the tech repeat the pressure right eye.", ["Task for the technician: repeat the pressure right eye"]),
    ("Repeat OCT and field in 6 months, both eyes.", ["Repeat OCT in 6 months, both eyes", "Repeat field in 6 months, both eyes"]),
    ("Order an OCT macula right eye and see her in 4 weeks.", ["Order: OCT macula, right eye", "See her in 4 weeks"]),
    # said in other common ways
    ("Give her erythromycin ointment at night both eyes.", ["Prescribe erythromycin ointment, both eyes: at night"]),
    ("Put him on latanoprost at bedtime, both eyes.", ["Prescribe latanoprost, both eyes: at bedtime"]),
    ("Start artificial tears four times a day, both eyes.", ["Prescribe artificial tears, both eyes: four times a day"]),
    ("Start acetazolamide 250 mg by mouth four times a day.", ["Prescribe acetazolamide 250 mg: by mouth four times a day"]),
    ("Set her up for SLT right eye.", ["Order: SLT, right eye"]),
    ("Bring him back Monday.", ["Task for the front desk: book the visit: bring him back Monday"]),
    ("Get a neuro consult.", ["Get a neuro consult"]),
    ("Dilate him.", ["Task for the technician: dilate him"]),
    ("Letter to his endocrinologist.", ["Letter to his endocrinologist"]),
    ("Return tomorrow.", ["Return tomorrow"]),
])
def test_one_sentence_is_the_rows_it_says(words, rows):
    assert labels(words) == rows


@pytest.mark.parametrize("words", [
    "Order an OCT.", "Start timolol twice a day.",                                                             # no eye
    "Order OCT macula right eye and visual field left eye.", "Schedule cataract surgery right eye, then left eye.", "Order an OCT right eye left eye.",      # two
    "Order an OCT of the left one.", "Order an OCT of the other eye.", "Order an OCT of the right lower lid.", "Order fundus photos of the left disc.",
    "Order an OCT right eye, sorry, left eye.", "Order an OCT right eye, no, left eye.", "Order an OCT right eye, actually both eyes.",
    "Order an OCT if vision drops, right eye.", "Order an OCT right eye unless it is stable.", "Do not order an OCT right eye.", "Order an OCT right eye but not today.",
    "Start timolol, right eye.", "Start Vigamox and Pred Forte four times a day, right eye.", "Start her on something for the pressure right eye.",
    "Start timolol twice a day right eye if the pressure is high.", "Return in 1 week and in 6 months.", "Return if worse.", "Book her with Dr. Lee.",
    "Order an OCT right eye?", "", "Order glasses.", "x" * 501])
def test_what_is_not_sure_gives_no_row(words):
    assert told.rows(words) is None


@pytest.mark.parametrize("words, note, rows", [
    ("Order an OCT macula right eye.", {"orders": [O(kind="imaging", title="OCT macula", eye="OD")]}, ["there: Order: OCT macula, right eye"]),
    ("Order an OCT macula right eye.", {"orders": [O(kind="imaging", title="OCT macula", eye="OS")]}, ["Order: OCT macula, right eye"]),
    ("Order an OCT macula right eye.", {"orders": [O(kind="imaging", title="OCT macula", eye="OU")]}, []),
    ("Order an OCT macula right eye.", {"orders": [O(kind="imaging", title="Get an OCT", eye="NA")]}, []),
    ("Start timolol twice a day right eye.", {"medications": [M(name="timolol", eye="OD", sig="twice a day")]}, ["there: Prescribe timolol, right eye: twice a day"]),
    ("Start timolol twice a day right eye.", {"medications": [M(name="timolol", eye="OD", sig="once a day")]}, []),
    ("Start timolol twice a day right eye.", {"medications": [M(name="Timoptic 0.5%", eye="OS", sig="once a day")]}, []),
    ("Return in 4 weeks.", {"follow_up": "1 month"}, ["there: Return in 4 weeks"]),
    ("Return in 4 weeks.", {"follow_up": "6 months"}, []),
    ("Return in 4 weeks.", {"plan_text": "Observe, return in 3 months."}, []),
    ("Letter to his PCP.", {"plan_text": "Send a letter to PCP."}, ["there: Letter to his PCP"]),
    ("Tell the front desk to call his daughter.", {"orders": [O(kind="referral", title="Call his daughter", eye="NA")]}, []),
])
def test_nothing_is_filed_twice_and_a_difference_goes_the_old_way(words, note, rows):
    assert labels(words, **note) == rows


# ---------- what the first reviewer found (863 instructions, 190 corrections, 69 pairs) ----------
@pytest.mark.parametrize("words, want", [
    ("Refer to cornea for the ulcer right eye, start Vigamox every hour right eye.", ["Refer to cornea for the ulcer, right eye", "Prescribe Vigamox, right eye: every hour"]),
    ("Order an MRI of the brain, refer to neurology, return in 2 weeks.", ["Order: MRI of the brain", "Refer to neurology", "Return in 2 weeks"]),
    ("Order an A1c, tell her PCP.", []), ("Order an oct macula, start timolol twice a day, right eye.", []), ("Refer to retina and increase timolol to twice a day right eye.", []),
    ("Tell the front desk to schedule an OCT macula right eye and start timolol twice a day right eye.", []),
    # directions that lost a word, or hold one that is none
    ("Start timolol twice a day right eye the day of surgery.", []), ("Start timolol twice a day right eye the same.", []), ("Start timolol twice a day right eye for one month then recheck.", []),
    ("Start timolol twice a day right eye, punctal occlusion.", []), ("Start TobraDex four times a day both lids.", []), ("Start atropine 1% once a day right eye.", ["Prescribe atropine 1%, right eye: once a day"]),
    # a drug handed to the staff would miss the drug check
    ("Ask the nurse to give her Diamox 500 mg now.", []), ("Have the tech start timolol twice a day right eye.", []), ("Tell the front desk to call in timolol twice a day right eye.", []),
    # a visit that is no visit here, or two of them
    ("Get him an MRI in 2 weeks.", []), ("Get her labs in 2 weeks.", []), ("Follow up with retina in 2 weeks.", []), ("Return to work in 2 weeks.", []), ("Return to retina in 4 weeks.", []),
    ("Follow up in 4 weeks, retina in 2 weeks.", []), ("Have him return the monitor in 1 week.", []), ("Tell the front desk to book her in 4 weeks.", []), ("Order an OCT macula right eye today and in 3 months.", []),
    ("Order UBM left eye.", ["Order: UBM, left eye"]), ("Order an OCT macula right eye ahead of cataract surgery.", []), ("Get medical clearance for cataract surgery right eye.", []),
    *[(f"Order an OCT macula right eye {x}.", []) for x in ("whenever insurance approves", "provided insurance covers it", "assuming vision worsens", "in case of new floaters", "as needed", "depending on the exam", "pending the labs", "she declined it", ", patient refuses")],
    ("Refer to Dr. Wright for left eye strabismus.", []), ("Refer to retina, right eye worse.", []),
])
def test_every_word_of_an_instruction_must_be_understood(words, want):
    assert labels(words) == want


@pytest.mark.parametrize("first, second", [
    ("Schedule an Eylea injection right eye in 4 weeks.", "Schedule an injection right eye in 4 weeks."), ("Schedule cataract surgery right eye.", "Book her for surgery right eye."), ("Schedule LPI right eye.", "Schedule a laser right eye."),
    ("Start erythromycin ointment at bedtime right eye.", "Start Ilotycin at bedtime right eye."), ("Start doxycycline 100 mg twice a day.", "Start Vibramycin 100 mg twice a day."), ("Refer to neurology.", "Get a neuro consult."),
    ("Refer to Dr. Kim.", "Refer to Dr. Kim at retina."), ("Bring him back Monday.", "See him Monday."), ("Dilate him.", "Ask the tech to put dilating drops in."), ("Tell the front desk to call his daughter.", "Ask the front desk to phone the daughter.")])
def test_the_same_in_other_words_is_not_filed_beside_it(first, second):
    one = told.rows(first)
    lists = {k: [told._Line(r) for r in one if r["list"] == k] for k in ("orders", "medications")}
    assert set(told.place(told.rows(second), **lists)) == {"unsure"}


def test_two_different_things_are_both_filed():
    son = told.rows("Tell the front desk to call his son.")
    assert told.place(son, orders=[told._Line(r) for r in told.rows("Tell the front desk to call his daughter.")]) == ["new"]
    assert told.place(told.rows("Refer to retina."), orders=[told._Line(r) for r in told.rows("Refer to neurology.")]) == ["new"]


@pytest.mark.parametrize("said, after", [(s, a) for s, more in {
    "Start timolol twice a day right eye.": ("Make it once a day.", "She declined the drop.", "Once a day.", "Once a day is enough.", "0.25%.", "For two weeks.", "She cannot use beta blockers.", "Start it next week.", "After the laser.",
                                             "Observe without treatment.", "She prefers a tablet.", "Then stop latanoprost.", "In place of brimonidine.", "Stop the timolol."),
    "Order an OCT macula right eye.": ("On second thought, no.", "She declined the OCT.", "She refused all tests today.", "Let's hold that.", "Leave that out.", "Of the optic nerve.", "We did that already.", "In 3 months.", "Macular hole left eye.",
                                       "The left macula has the hole.", "The epiretinal membrane is in the left eye."),
    "Schedule cataract surgery right eye.": ("She declined surgery.", "She wants to think about it.", "Lens PCIOL right eye."),
    "Tell the front desk to call his daughter.": ("His son.",), "Refer to retina.": ("She declined the referral.", "Urgently."), "Return in 4 weeks.": ("Six is better.",)}.items() for a in more])
def test_whatever_is_said_right_behind_it_opens_it_unless_it_is_surely_something_else(said, after):
    assert told.take(f"{BASE} {said} {after}", [said])[1] == []


@pytest.mark.parametrize("said, after", [(s, a) for s, more in {
    "Order an OCT macula right eye.": ("Make it both eyes.", "Do the left too.", "She declined the OCT.", "Take that off.", "In 3 months.", "She does not want that.", "We did that already.", "My mistake, the left.", "Left.", "O.S.", "Both.", "The right one is fine.",
                                       "Ditto left.", "It was the left eye I wanted scanned.", "I said right but it is left.", "The order should be for the left eye.", "Change the order to left.", "Disregard everything I told the assistant.", "Repeat the OCT next year."),
    "Start timolol twice a day right eye.": ("Use the 0.25 percent.", "Left eye too.", "Both eyes.", "She cannot use beta blockers.", "Start it next week.", "In place of brimonidine.", "Once a day.", "Observe for now.", "She refuses drops."),
    "Return in 4 weeks.": ("Six weeks.", "Make it 6 weeks.", "Sooner if worse.", "Follow up 2 weeks.", "No follow up needed.", "Dilate next time."),
    "Schedule cataract surgery right eye.": ("Left eye first.", "She wants to think about it.", "She is not ready.", "She wants the left eye done."),
    "Refer to retina.": ("Urgently.", "She does not want to go.", "I will treat it here.")}.items() for a in more])
def test_a_correction_said_much_later_opens_it_too(said, after):
    assert told.take(f"{BASE} {said} Here for her yearly exam. Cornea clear both eyes. {after}", [said])[1] == []


# ---------- what the second reviewer found (600 instructions, 420 sentences said behind them) ----------
@pytest.mark.parametrize("words, want", [
    ("Refer back to Dr. Smith, OD.", []), ("Refer to optometrist OD.", []), ("Start doxycycline 100 mg od for one month.", []), ("Start prednisone 40 mg daily od.", []), ("Start timolol once a day OD.", ["Prescribe timolol, right eye: once a day"]),
    ("Letter to Dr. Kim start timolol twice a day right eye.", []), ("Letter to PCP return in 4 weeks.", []), ("Tell the front desk to call him order an OCT macula right eye.", []),
    ("Tell the front desk to call her to schedule the surgery.", ["Task for the front desk: call her to schedule the surgery"]),
    ("Start timolol twice a day four times a day right eye.", []), ("Start timolol at night twice a day right eye.", []), ("Start Vigamox 3 to 4 times a day right eye.", []), ("Start timolol right eye.", []),
    ("Start timolol every morning and at bedtime right eye.", ["Prescribe timolol, right eye: every morning and at bedtime"]), ("Start latanoprost once a day at bedtime both eyes.", ["Prescribe latanoprost, both eyes: once a day at bedtime"]),
    ("Start Pred Forte q2h right eye.", ["Prescribe Pred Forte, right eye: q2h"]), ("Refer to retina completed.", []), ("Order an A1c completed today.", []), ("Order FAF and photos and OCT right eye.", []),
    ("Return in 4 weeks for Eylea.", ["Return in 4 weeks for Eylea"]), ("Order a visual field 24-2 both eyes.", ["Order: Visual field 24-2, both eyes"])])
def test_eyes_that_are_none_and_directions_that_do_not_fit(words, want):
    assert labels(words) == want


@pytest.mark.parametrize("said, after", [(s, a) for s, more in {
    "Order an OCT macula right eye.": ("If vision drops.", "Nerve, not macula.", "It should be the optic nerve.", "Once the hemorrhage clears.", "Vision is too poor for the scan.", "Of the nerve, that is."),
    "Start timolol twice a day right eye.": ("If the pain persists.", "She is allergic.", "She gets headaches from beta blockers.", "He prefers laser.", "She stopped that last year because of burning.", "He is allergic to that."),
    "Schedule cataract surgery right eye.": ("Unless vision improves.", "She is happy with her vision.", "Get the diabetes under control first.", "Dry eye first.", "Pain first, let's sort out the ulcer."),
    "Schedule Eylea injection right eye in 4 weeks.": ("The macula is dry so we can extend.", "Vision is 20/20, we can pause."), "Refer to retina.": ("Vision is stable, I will follow her here.", "Cornea too.", "Glaucoma."),
    "Return in 4 weeks.": ("Sooner if the pain comes back.",), "Ask the technician to dilate him.": ("Narrow angles.",)}.items() for a in more])
def test_conditions_and_preferences_open_it_whatever_disease_they_name(said, after):
    assert told.take(f"{BASE} {said} {after}", [said])[1] == [] == told.take(f"{BASE} {said} Assessment: dry eye. {after}", [said])[1]


@pytest.mark.parametrize("before, said", [
    ("Plan: start timolol twice a day left eye.", "Start timolol twice a day right eye."), ("Plan: start timolol once a day right eye.", "Start timolol twice a day right eye."), ("Plan: stop timolol.", "Start timolol twice a day right eye."),
    ("Plan: schedule cataract surgery right eye.", "Schedule cataract surgery left eye.")])
def test_a_pressed_drug_or_operation_never_answers_for_another_one_that_was_dictated(env, h, before, said):
    assert told.take(f"{BASE} {before} {said}", [said])[1] == []
    c = env["client"]
    eid, _, note = make(c, h, f"{before} {said}", [said])
    assert not note.get("told") and asked(c, h, eid, note)
    assert told.look(told.Told(words=said, plan_text=before))["rows"] == []


@pytest.mark.parametrize("first, second", [("Letter to his PCP.", "Tell the front desk to send a letter to his PCP."), ("Return in 4 weeks.", "Tell the front desk to book her for next month."), ("Have the tech repeat the pressures.", "Ask the tech to recheck the pressure both eyes.")])
def test_the_same_wish_to_the_staff_and_in_the_note_is_not_filed_twice(first, second):
    for a, b in ((first, second), (second, first)):
        if not (one := told.rows(a)) or not (two := told.rows(b)):
            continue
        lists = {k: [told._Line(r) for r in one if r["list"] == k] for k in ("orders", "medications")}
        text = {"follow_up": next((r["text"] for r in one if r["list"] == "follow_up"), None), "plan": next((r["text"] for r in one if r["list"] == "plan"), None)}
        assert told.place(two, **lists, **text) == ["unsure"], (a, b)


@pytest.mark.parametrize("said, least", [("Order topography right eye.", 19), ("Tell the front desk to call his daughter.", 19), ("Letter to his PCP.", 19), ("Order an OCT macula both eyes.", 14), ("Start doxycycline 50 mg twice a day.", 14), ("Refer to neurology.", 20)])
def test_an_instruction_pressed_first_stays_finished_through_an_ordinary_dictation(said, least):
    """Pressed before anything was dictated: a whole visit comes behind it, and most of them say nothing about it."""
    visits = json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text())
    assert sum(told.take(f"{said} {v['say']}", [said])[1] == [said] for v in visits) >= least


SAID = "Order an OCT macula right eye."


@pytest.mark.parametrize("after, stays", [
    ("Sorry, left eye.", False), ("Left eye.", False), ("Actually both eyes.", False), ("Cancel that.", False), ("No OCT needed.", False), ("Skip the OCT.", False), ("Same for the left.", False),
    ("And the left eye.", False), ("Get an OCT left eye too.", False), ("Never mind.", False), ("I mean the left.", False), ("Not today.", False), ("That is for the other eye.", False),
    ("", True), ("Lens 2+ NS left eye.", False), ("Assessment: cataract left eye.", False), ("Start latanoprost at bedtime left eye.", True), ("Right eye pressure 18, left eye 22.", True), ("She has dry eyes.", True),
    ("Macula flat both eyes.", True), ("Macula drusen left eye.", False), ("Macula both eyes.", False), ("Actually macula left eye.", False), ("Macula flat both eyes instead.", False), ("Macula edema left eye, so do that one.", False)])
def test_words_said_behind_it_that_may_change_it_open_it_again(after, stays):
    text = f"{BASE} {SAID} {after}".strip()
    left, kept = told.take(text, [SAID])
    assert (kept, left) == (([SAID], f"{BASE} {after}".strip()) if stays else ([], text)) or (stays and left.split() == f"{BASE} {after}".split())


def test_only_a_sentence_that_stands_by_itself_and_once_is_taken_out():
    for text in (f"{BASE} He said: {SAID}", f"{BASE} {SAID} {SAID}", f"{BASE} Never {SAID}", BASE, SAID):
        assert told.take(text, [SAID]) == (text, [])


# ---------- the routes ----------
def make(c, h, words, told_=(), allergy=None, base=BASE):
    eid, pid, _, _ = new_visit(c, h, allergy=allergy)
    r = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": f"{base} {words}".strip(), "told": list(told_)})
    assert r.status_code == 200, r.text
    return eid, pid, r.json()


def asked(c, h, eid, note, revision=0, **more):
    """The open questions of the saved working copy."""
    r = save(c, h, eid, note, expected=revision) if not more else c.put(url(eid), headers=h["provider"], json={
        "source_draft_version": note["draft_version"], "expected_revision": revision, "request_id": "00000000-0000-4000-8000-0000000000%02d" % (revision + 1), "review_decisions": [],
        "content": {**{k: note[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, **more}})
    assert r.status_code == 200, r.text
    return {i["message"] for i in r.json()["review"]["open_items"]}


PRESSED = ["Order an OCT macula right eye.", "Start timolol twice a day right eye.", "Tell the front desk to call his daughter.", "Letter to his PCP.", "Return in 4 weeks."]


def test_pressed_before_the_note_stands_in_it_and_is_signed_without_a_question(env, h):
    c = env["client"]
    eid0, _, plain = make(c, h, "")
    usual = asked(c, h, eid0, plain)
    eid, pid, note = make(c, h, " ".join(PRESSED), PRESSED)
    assert note["told"] == PRESSED and not any(s in note["transcript"] for s in PRESSED)
    assert [(o["kind"], o["title"], o["eye"]) for o in note["orders"]] == [("imaging", "OCT macula", "OD"), ("referral", "Tell the front desk to call his daughter", "NA")]
    assert [(m["name"], m["eye"], m["sig"]) for m in note["medications"]] == [("timolol", "OD", "twice a day")]
    assert note["follow_up"] == "Return in 4 weeks" and note["findings"]["plan_text"].endswith("Letter to his PCP.")
    note["billing"]["icd10_codes"] = [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}]
    assert asked(c, h, eid, note) == usual
    r = sign_confirming(c, h["provider"], eid, {"working_revision": 1, **{k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}})
    assert r.status_code == 200, r.text
    tasks = owner_rows(env, "SELECT kind, title, eye, role FROM tasks WHERE patient_id = %s", pid)
    assert ("order", "OCT macula", "OD", "technician") in [(t["kind"], t["title"], t["eye"], t["role"]) for t in tasks]
    assert ("clinical", "frontdesk") in [(t["kind"], t["role"]) for t in tasks if "daughter" in t["title"]]
    assert len(owner_rows(env, "SELECT 1 FROM recalls WHERE patient_id = %s", pid)) == 1
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert signed["told"] == PRESSED                                                     # what was pressed stays on file, in its words


def test_pressed_after_the_note_goes_in_as_shown_and_asks_nothing(env, h):
    c = env["client"]
    eid, _, note = make(c, h, "")
    usual = asked(c, h, eid, note)
    for s in PRESSED:
        r = c.post(f"/encounters/{eid}/told", headers=h["provider"], json={"words": s, "orders": note["orders"], "medications": note["medications"], "follow_up": note["follow_up"],
                                                                           "plan_text": note["findings"]["plan_text"]})
        assert r.status_code == 200, r.text
        for row in r.json()["rows"]:
            assert not row["there"]
            if row["list"] == "follow_up":
                note["follow_up"] = row["text"]
            elif row["list"] == "plan":
                note["findings"]["plan_text"] = f"{note['findings']['plan_text'].rstrip('.')}. {row['text']}"
            else:
                note[row["list"]].append({k: row[k] for k in (("kind", "title", "eye") if row["list"] == "orders" else ("name", "eye", "sig"))})
    assert asked(c, h, eid, note, 1, told=PRESSED) == usual
    assert asked(c, h, eid, note, 2) - usual                                              # without the press nobody said it, and the review says so as before
    note["orders"][0]["eye"] = "OS"                                                       # changed by hand: no pressed row any more
    assert any("OCT macula" in m for m in asked(c, h, eid, note, 3, told=PRESSED) - usual)


def test_a_drug_the_patient_is_allergic_to_still_stops_the_signature(env, h):
    c = env["client"]
    s = "Start acetazolamide 250 mg by mouth four times a day."
    eid, _, note = make(c, h, s, [s], allergy="sulfa")
    assert sign(c, h, eid, {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}).status_code == 422
    assert note["told"] == [s] and any(a["severity"] == "stop" for a in note["alerts"])
    assert any("sulfa" in m.lower() for m in asked(c, h, eid, note))


@pytest.mark.parametrize("said, rx, stop", [
    ("Tell the front desk that she has asthma.", "Start timolol twice a day right eye.", "asthma"), ("Letter to her PCP about the severe asthma.", "Start timolol twice a day right eye.", "asthma"),
    ("Tell the front desk she is allergic to sulfa.", "Start Diamox 250 mg by mouth four times a day.", "sulfa")])
def test_a_disease_or_allergy_named_in_a_pressed_sentence_counts_in_the_drug_check(env, h, said, rx, stop):
    c = env["client"]
    body = lambda note: {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}      # noqa: E731
    eid, _, note = make(c, h, f"{said} {rx}", [said, rx])                                # both before the note
    assert note["told"] == [said, rx] and any(a["severity"] == "stop" and stop in a["message"].lower() for a in note["alerts"])
    assert sign(c, h, eid, body(note)).status_code == 422
    eid, _, note = make(c, h, "")                                                        # both after it
    row = c.post(f"/encounters/{eid}/told", headers=h["provider"], json={"words": rx}).json()["rows"][0]
    note["medications"].append({k: row[k] for k in ("name", "eye", "sig")})
    assert any(stop in m.lower() for m in asked(c, h, eid, note, told=[said, rx]))
    assert any(stop in a["message"].lower() for a in c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": note["medications"], "told": [said, rx]}).json())
    assert sign(c, h, eid, {**body(note), "told": [said, rx], "working_revision": 1}).status_code == 422


def test_an_allergy_named_in_a_pressed_sentence_is_recorded_like_a_dictated_one(env, h):
    c, s = env["client"], "Tell the front desk she is allergic to sulfa."
    eid, pid, note = make(c, h, s, [s])
    note["billing"]["icd10_codes"] = [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}]
    asked(c, h, eid, note)
    r = sign_confirming(c, h["provider"], eid, {"working_revision": 1, **{k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}})
    assert r.status_code == 200, r.text
    assert [t for t in owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND role = 'technician'", pid) if "sulfa" in t["title"].lower()]


def test_the_other_eye_than_the_assessment_is_asked_about(env, h):
    c = env["client"]
    base = "Cornea clear both eyes. Macula OS subretinal fluid. Assessment: exudative AMD left eye. Plan: observe."
    eid, _, note = make(c, h, SAID, [SAID], base=base)
    assert note["told"] == [SAID] and any("assessment is about the left eye" in m for m in asked(c, h, eid, note))
    s = SAID.replace("right", "left")
    eid, _, note = make(c, h, s, [s], base=base)
    assert not any("OCT" in m for m in asked(c, h, eid, note))


def test_a_correction_said_later_opens_it_again(env, h):
    c = env["client"]
    eid, _, note = make(c, h, f"{SAID} Sorry, left eye.", [SAID])                         # before the note: read together with the correction, as ever
    assert not note.get("told") and "Sorry, left eye." in owner_rows(env, "SELECT transcript FROM notes WHERE encounter_id = %s ORDER BY version DESC LIMIT 1", eid)[0]["transcript"]
    eid, _, note = make(c, h, SAID, [SAID])                                              # after it
    before = asked(c, h, eid, note)
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": note["transcript"] + "\nSorry, left eye.", "draft_version": note["draft_version"], "working_revision": 1})
    assert r.status_code == 200, r.text
    assert any("Sorry, left eye" in i["message"] for i in r.json()["review"]["open_items"]) and not before
    assert r.json()["draft"]["told"] == [SAID]


def test_words_added_later_do_not_ask_about_the_pressed_rows(env, h):
    c = env["client"]
    eid, _, note = make(c, h, " ".join(PRESSED), PRESSED)
    before = asked(c, h, eid, note)
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": note["transcript"] + "\nVitreous clear both eyes.", "draft_version": note["draft_version"], "working_revision": 1})
    assert r.status_code == 200, r.text
    assert {i["message"] for i in r.json()["review"]["open_items"]} == before
    assert len(r.json()["working"]["content"]["orders"]) == 2 and len(r.json()["working"]["content"]["medications"]) == 1


def test_the_note_made_again_keeps_what_was_pressed(env, h):
    """The pressed sentences stand in no dictation, so the server puts them back: also for the old screen, which knows nothing of them."""
    c = env["client"]
    make_again = lambda eid, words: c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": words}).json()      # noqa: E731
    eid, _, note = make(c, h, " ".join(PRESSED), PRESSED)
    new = make_again(eid, note["transcript"] + " Vitreous clear both eyes.")
    assert new["told"] == PRESSED and new["orders"] == note["orders"] and new["medications"] == note["medications"] and not any(s in new["transcript"] for s in PRESSED)
    asked(c, h, eid, new)                                                                 # pressed once there is a note: it stands in the working copy only
    more = {**new, "orders": [*new["orders"], {"kind": "referral", "title": "Refer to retina", "eye": "NA"}]}
    asked(c, h, eid, more, 1, told=["Refer to retina."])
    assert "Refer to retina" in [o["title"] for o in make_again(eid, new["transcript"])["orders"]]


def test_the_note_made_again_brings_back_nothing_that_was_taken_out_or_corrected(env, h):
    c = env["client"]
    make_again = lambda eid, words: c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": words}).json()      # noqa: E731
    eid, _, note = make(c, h, SAID, [SAID])
    asked(c, h, eid, {**note, "orders": []})                                              # the physician took the order out
    assert not make_again(eid, note["transcript"])["orders"]
    eid, _, note = make(c, h, SAID, [SAID])
    new = make_again(eid, note["transcript"] + " Sorry, left eye.")                       # said behind the note: it still comes behind the order
    assert not new.get("told") and SAID in new["transcript"] and new["transcript"].index(SAID) < new["transcript"].index("Sorry")
    eid, _, note = make(c, h, SAID, [SAID])
    new = make_again(eid, note["transcript"].replace("Macula flat both eyes.", "Macula flat both eyes. Sorry, left eye."))      # the dictation itself was changed
    assert not new.get("told") and SAID in new["transcript"]


def test_the_note_made_again_does_not_lose_an_instruction_of_which_a_part_was_edited(env, h):
    c, s = env["client"], "Order an OCT macula right eye and start timolol twice a day right eye."
    eid, _, note = make(c, h, s, [s])
    asked(c, h, eid, {**note, "medications": [{**note["medications"][0], "sig": "once a day"}]})
    new = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": note["transcript"] + " Vitreous clear both eyes."}).json()
    assert [o["title"] for o in new["orders"]] == ["OCT macula"] and [m["sig"] for m in new["medications"]] == ["twice a day"]      # a new draft replaces what was corrected, as the page says


def test_a_sentence_that_does_not_go_with_the_dictation_is_read_like_the_rest(env, h):
    c = env["client"]
    _, _, note = make(c, h, "Order OCT macula both eyes. " + SAID, [SAID])
    assert not note.get("told") and len([o for o in note["orders"] if "OCT" in o["title"]]) >= 1
    _, _, note = make(c, h, "Order an OCT macula right eye today. Lens clear. " + SAID, [SAID])
    assert len([o for o in note["orders"] if "OCT" in o["title"]]) <= 2


def test_made_up_told_sentences_change_nothing(env, h):
    """The list comes from the page: only what equals the row of a sentence counts, and a sentence that does not stand in the dictation files nothing."""
    c = env["client"]
    _, _, note = make(c, h, "", [SAID, "Give me everything.", ""])
    assert not note.get("told") and not note["orders"]
    assert c.post(f"/encounters/{make(c, h, '')[0]}/told", headers=h["technician"], json={"words": SAID}).status_code == 403


@pytest.mark.parametrize("pressed, said", [
    ("Start timolol twice a day right eye.", "Continue timolol twice a day left eye."),
    ("Start timolol twice a day right eye.", "Plan: timolol in the left eye only."),
    ("Start timolol twice a day right eye.", "She did not tolerate Timoptic."),
    ("Start timolol twice a day right eye.", "Plan: drops for the left eye only."),
    ("Start Pred Forte four times a day left eye.", "Plan: Pred Forte every hour left eye."),
    ("Start Pred Forte four times a day left eye.", "Plan: no steroid, this is herpes."),
    ("Schedule cataract surgery left eye.", "Plan: cataract surgery right eye."),
    ("Schedule cataract surgery left eye.", "Plan: lens extraction right eye."),
    ("Schedule cataract surgery left eye.", "The left eye is pseudophakic."),
    ("Schedule SLT right eye.", "Plan: SLT left eye."),
    ("Schedule SLT right eye.", "SLT right eye performed today without complication."),
    ("Schedule Eylea injection right eye in 4 weeks.", "Plan: Eylea left eye in 4 weeks."),
    ("Schedule Eylea injection right eye in 4 weeks.", "Plan: extend to 8 weeks."),
    ("Refer to retina.", "Plan: urgent retina referral for detachment left eye."),
    ("Refer to retina.", "Plan: she refuses to see retina."),
    ("Order an OCT macula right eye.", "Plan: skip the OCT."),
    ("Tell the front desk to call his daughter.", "Plan: call his son."),
    ("Tell the front desk to call his daughter.", "Plan: do not call the family."),
    ("Letter to his PCP.", "Plan: he does not want his PCP informed."),
    ("Ask the technician to dilate him.", "Anterior chamber shallow both eyes, narrow angles."),
    ("Order an MRI of the brain and orbits.", "Plan: CT of the head, he has a pacemaker."),
])
def test_a_wish_about_the_same_thing_dictated_before_the_press_is_never_answered_by_it(pressed, said):
    """Third reviewer: "Plan: cataract surgery right eye.", then the left eye is pressed: the right eye was lost without a question (99 of 109 stayed filed, now 10)."""
    assert told.take(f"Cornea clear both eyes. {said} {pressed}", [pressed])[1] == []


@pytest.mark.parametrize("pressed, least", [("Order topography right eye.", 36), ("Tell the front desk to call his daughter.", 36), ("Start doxycycline 50 mg twice a day.", 34), ("Refer to neurology.", 33),
                                            ("Ask the technician to dilate him.", 36), ("Schedule SLT right eye.", 24), ("Start timolol twice a day right eye.", 30)])
def test_pressed_behind_an_ordinary_dictation_it_stays_finished(pressed, least):
    """The usual moment to press. What opens it there is a wish of the same kind, or narrow angles."""
    visits = json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text())
    kept = sum(bool(told.take(f"{v['say']} {pressed}", [pressed])[1]) for v in visits)
    assert kept >= least, kept


@pytest.mark.parametrize("pressed, said", [
    ("Refer to retina.", "The macula is still on, so today."),
    ("Refer to retina.", "Assessment: macula on retinal detachment right eye. Plan: to be seen today."),
    ("Refer to retina.", "The macula is threatened, tonight."),
    ("Return in 4 weeks.", "Assessment: hyphema right eye. Plan: daily pressure checks."),
    ("Return in 4 weeks.", "The pressure is too high to go that long."),
    ("Schedule Eylea injection right eye in 4 weeks.", "Assessment: wet AMD right eye. Plan: Vabysmo in four weeks."),
    ("Schedule Eylea injection right eye in 4 weeks.", "Fluid came back at six weeks, so five."),
    ("Schedule Eylea injection right eye in 4 weeks.", "Fluid is worse, let me get her in at three."),
    ("Start latanoprost at bedtime both eyes.", "Uveitis is active, so a prostaglandin is a bad idea."),
    ("Start timolol twice a day right eye.", "Laser is a better option for her."),
    ("Start timolol twice a day right eye.", "Glaucoma service said to leave her on nothing until they see her."),
    ("Schedule cataract surgery left eye.", "Assessment: cataract both eyes, mild. Plan: new glasses."),
    ("Schedule cataract surgery left eye.", "The left eye is pseudophakic."),
    ("Order an OCT macula right eye.", "Optic nerve is what I need to see."),
    ("Order an OCT macula right eye.", "Vitreous hemorrhage is too dense to see through."),
    ("Start Pred Forte four times a day left eye.", "Iritis is on the right."),
    ("Ask the technician to dilate him.", "Anterior chamber is very shallow."),
    ("Order an MRI of the brain and orbits.", "Medical history of a metal fragment in the orbit."),
])
def test_what_speaks_against_it_after_another_topic_opens_it(pressed, said):
    assert told.take(f"{pressed} Here for her yearly exam. Cornea clear both eyes. {said}", [pressed])[1] == []


@pytest.mark.parametrize("words", ["Tell the front desk to tell him to double his glaucoma drops.", "Have the tech put a steroid drop in the left eye.", "Start timolol 0.5 twice a day left eye.",
                                   "Order an MRI brain to rule out a mass, CT head.", "Ask the tech to check the right eye, not the left."])
def test_a_drug_without_a_name_a_bare_strength_and_a_second_scan_make_no_row(words):
    assert told.rows(words) is None


def test_an_ear_is_no_eye():
    assert told.rows("Let the front desk know that she is deaf in her left ear.")[0]["eye"] == "NA"
