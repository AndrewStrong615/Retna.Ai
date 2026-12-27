"""Every line of the plan is accounted for (app/plan_lines.py): a drug, an order, a visit, a letter, advice, or one question with a task per line."""
import datetime as dt
import json
import re
from pathlib import Path

import pytest

from app import coverage, order_details, paper_words, plan_lines as pl, refraction, returns, review_protocol, scribe, scribe_review as sr

VISITS = json.loads((Path(__file__).parent / "whole_visits.json").read_text(encoding="utf-8"))
TODAY = dt.date(2026, 12, 24)


def dictate(plan, before="Assessment: dry eye both eyes. Plan: ", after=" Return in 2 months."):
    text = before + plan + after
    d = scribe.structure(text, {})
    d.review = scribe.review(d, text, {})
    return text, d


def evaluate(text, d, orders=None, plan=None, acks=()):
    f = d.findings if plan is None else d.findings.model_copy(update={"plan_text": plan})
    return review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=None, ai=d, masked=text, on_file={}, findings=f, billing=d.billing,
                                    orders=d.orders if orders is None else orders, medications=d.medications, follow_up=d.follow_up, stops=[], acks=list(acks))


def card(r):
    return next((i for i in r["open"] if i["code"] == pl.CODE), None)


def asked(plan, **kw):
    text, d = dictate(plan, **kw)
    c = card(evaluate(text, d))
    return [t["words"] for t in c["tasks"]] if c else []


# ---------- the 40 ordinary plan sentences of the audit: 25 were neither an order nor a question ----------

@pytest.mark.parametrize("plan,words,kind,who", [
    ("CT orbits without contrast.", "CT orbits without contrast", "imaging", "technician"), ("CT orbits now.", "CT orbits now", "imaging", "technician"),
    ("Chest CT.", "Chest CT", "imaging", "technician"), ("Acetylcholine receptor antibodies.", "Acetylcholine receptor antibodies", "test", "technician"),
    ("Lyme titer and syphilis serology.", "Lyme titer and syphilis serology", "test", "technician"),
    ("Genetic testing for retinitis pigmentosa.", "Genetic testing for retinitis pigmentosa", "test", "technician"), ("Sleep study.", "Sleep study", "test", "technician"),
    ("Pars plana vitrectomy left eye tomorrow.", "Pars plana vitrectomy left eye tomorrow", "procedure", "technician"),
    ("Upper lid blepharoplasty both eyes.", "Upper lid blepharoplasty both eyes", "procedure", "technician"),
    ("Trabeculectomy right eye next month.", "Trabeculectomy right eye next month", "procedure", "technician"),
    ("Strabismus surgery in the summer.", "Strabismus surgery in the summer", "procedure", "technician"),
    ("Dacryocystorhinostomy left side.", "Dacryocystorhinostomy left side", "procedure", "technician"),
    ("Send to the emergency room now.", "Send to the emergency room now", "referral", "front desk"), ("Admit to the hospital today.", "Admit to the hospital today", "referral", "front desk"),
    ("Postoperative visit the next day.", "Postoperative visit the next day", "referral", "front desk"),
    ("Call with the pathology result in one week.", "Call with the pathology result in one week", "referral", "front desk"),
    ("We will call her with the culture result on Friday.", "We will call her with the culture result on Friday", "referral", "front desk"),
    ("Obtain records from her retina doctor.", "Obtain records from her retina doctor", "referral", "front desk"),
    ("Call her primary doctor today about the blood pressure.", "Call her primary doctor today about the blood pressure", "referral", "front desk"),
    ("Low vision evaluation.", "Low vision evaluation", "referral", "front desk"), ("Physical therapy.", "Physical therapy", "referral", "front desk"),
    ("Blood pressure check with family doctor this week.", "Blood pressure check with family doctor this week", "referral", "front desk"),
])
def test_a_line_that_was_nobodys_is_asked_about_and_one_press_ends_it(plan, words, kind, who):
    text, d = dictate(plan)
    before = evaluate(text, d)
    c = card(before)
    assert c and [(t["words"], t["kind"], t["who"]) for t in c["tasks"]] == [(words, kind, who)]
    t = c["tasks"][0]
    after = evaluate(text, d, [*d.orders, scribe.Order(kind=t["kind"], title=t["words"], eye=t["eye"])])
    assert not card(after)
    assert {i["message"] for i in after["open"]} <= {i["message"] for i in before["open"]}, "the press must not raise another question"


@pytest.mark.parametrize("plan", ["MRI brain and orbits with contrast.", "Carotid ultrasound.", "Check hemoglobin A1c.", "Temporal artery biopsy within a week.", "Schedule cataract surgery right eye.",
                                  "Fluorescein angiography next visit.", "Visual field next visit.", "Send her to the hospital today for IV antibiotics."])
def test_what_another_question_asks_about_is_not_asked_twice(plan):
    text, d = dictate(plan)
    r = evaluate(text, d)
    assert r["open"] and not card(r)


def test_several_lines_are_one_question_and_only_the_answered_ones_leave_it():
    text, d = dictate("CT orbits now. Send to the emergency room now. Sleep study.")
    c = card(evaluate(text, d))
    assert [t["words"] for t in c["tasks"]] == ["CT orbits now", "Send to the emergency room now", "Sleep study"]
    t = c["tasks"][1]
    c2 = card(evaluate(text, d, [scribe.Order(kind=t["kind"], title=t["words"], eye=t["eye"])]))
    assert [t["words"] for t in c2["tasks"]] == ["CT orbits now", "Sleep study"]
    # "nobody needs to be told" is an answer to these lines, not to the ones that stood there before
    assert not card(evaluate(text, d, [scribe.Order(kind=t["kind"], title=t["words"], eye=t["eye"])], acks=[(c2["item_id"], c2["fingerprint"])]))
    assert card(evaluate(text, d, [scribe.Order(kind=t["kind"], title=t["words"], eye=t["eye"])], acks=[(c["item_id"], c["fingerprint"])]))


def test_the_plan_as_submitted_is_what_counts():
    text, d = dictate("CT orbits now.")
    assert card(evaluate(text, d, plan="Observe."))is None, "the physician took it out of the plan"
    text, d = dictate("Observe.")
    assert [t["words"] for t in card(evaluate(text, d, plan="Observe. CT orbits now."))["tasks"]] == ["CT orbits now"], "typed by hand is a plan too"


def test_a_line_the_draft_lost_is_asked_about():
    text, d = dictate("Send to the emergency room now.")
    d.findings.plan_text = "Return in 2 months."
    d.review = scribe.review(d, text, {})
    assert card(evaluate(text, d))["tasks"][0]["words"] == "Send to the emergency room now"


# ---------- the emergency room is never only words ----------

@pytest.mark.parametrize("words", ["Send to the emergency room", "Send to the ER", "Transfer to the hospital", "Admit for IV antibiotics", "Straight to the trauma center", "Send him directly to the ED"])
def test_a_hospital_is_urgent_without_the_word_now(words):
    assert asked(words + ".") == [words] or any(i["field"] == "orders[referral]" for i in evaluate(*dictate(words + "."))["open"])
    assert order_details.order_due(words, "", TODAY) == TODAY


def test_a_hospital_said_before_the_plan():
    assert asked("Observe.", before="Ruptured globe right eye. Send to the emergency room now. Assessment: open globe right eye. Plan: ") == ["Send to the emergency room now"]


def test_told_to_the_patient_is_no_task():
    for s in ("Go to the emergency room if the pain gets worse.", "Emergency room if trouble breathing.", "Call us right away for new floaters.", "Call if worse."):
        assert asked(s) == [], s


# ---------- advice, reasons and small talk ----------

@pytest.mark.parametrize("plan", [
    "Continue AREDS vitamins, Amsler grid daily.", "Warm compresses and lid hygiene twice a day.", "Keep the A1c under seven.", "Retinal detachment warnings given, call right away with more floaters or a curtain.",
    "Discussed laser trabeculoplasty if the pressure stays up.", "No heavy lifting for a week.", "She understands and agrees.", "Observe.", "No treatment needed today.", "Stop smoking.",
    "Discussed surgery, she would like to wait.", "Epiretinal membrane is mild, observe.", "If fluid recurs, inject.", "Wear the shield at night.", "Foreign body and rust ring removed at the slit lamp.",
    "Return in 3 weeks for a pressure check, then in 4 months with OCT nerve.", "New glasses prescription given.", "Avoid rubbing the eyes.", "No MRI needed.", "Sunglasses outdoors."])
def test_nothing_to_do_for_anybody(plan):
    assert asked(plan) == []


@pytest.mark.parametrize("x", VISITS, ids=[x["name"] for x in VISITS])
def test_the_correct_visits_are_not_asked(x):
    from tests.test_needless_questions import draft
    d = draft(x)
    items = [(i.kind, i.field, i.message) for i in scribe.review(d, x["say"], x["base"]) if i.code == pl.CODE]
    assert items == []


# ---------- taken today and sent away ----------

@pytest.mark.parametrize("said,title,eye", [
    ("Shave biopsy of the left lower lid done today.", "Result of the biopsy", "OS"), ("Corneal culture sent today, follow up on the result.", "Result of the corneal culture", "NA"),
    ("Cultures taken.", "Result of the culture", "NA"), ("Temporal artery biopsy performed today on the right side.", "Result of the temporal artery biopsy", "OD")])
def test_the_result_of_what_was_taken_is_on_the_list_by_itself(said, title, eye):
    text, d = dictate(said)
    assert [(o.title, o.eye) for o in d.orders if pl.RESULT.match(o.title)] == [(title, eye)]
    assert order_details.order_due(title, said, TODAY) is None, "today is the day it was taken"
    assert not [i for i in evaluate(text, d)["open"] if "Result of the" in i["message"]], "nothing to ask about it"


@pytest.mark.parametrize("said", ["Temporal artery biopsy next week.", "If it grows, biopsy.", "Cultures were negative.", "Biopsy done last year was benign.", "Culture not needed.", "Discussed biopsy.", "Biopsy was taken at the emergency room."])
def test_nothing_was_taken_today(said):
    assert not [o for o in dictate(said)[1].orders if pl.RESULT.match(o.title)]


# ---------- a phone call is no visit, an errand has no report ----------

def test_a_phone_call_books_no_visit():
    for s in ("Call with the pathology result in one week.", "We will call her with the culture result in 5 days."):
        assert returns.return_days(None, s) == [], s
        assert asked(s, after=""), s
    assert returns.return_days(None, "Call her in two weeks with the results. Return in 3 months.") == [90]
    for s, days in (("Call her in to be seen in one week.", 7), ("Return in 1 week, call if worse.", 7), ("Call us for problems, recheck in 2 weeks.", 14), ("Call with results and then every 3 months.", 90), ("Notify PCP and 6 months.", 180), ("Call with the results and fields in 3 months.", 90), ("Call mom to bring him in 3 weeks.", 21)):
        assert returns.return_days(None, s) == [days], s


def test_an_errand_brings_no_report():
    for t in ("Call her primary doctor today about the blood pressure", "Obtain records from her retina doctor", "Postoperative visit the next day"):
        assert pl.errand(t), t
    for t in ("Refer to retina", "Low vision evaluation", "Physical therapy", "Send to the emergency room now", "Refer to cornea, send records", "Neurology consult"):
        assert not pl.errand(t), t


# ---------- the small faults found beside it ----------

def test_a_date_is_no_pressure():
    assert sr.dictated_iop("Phacoemulsification with intraocular lens right eye on January 14.") == {"OD": [], "OS": []}
    assert sr.dictated_iop("Pressure right eye on January 14 was 22.")["OD"] == [22]
    assert sr.dictated_iop("Pressure may 19 right eye")["OD"] == [19]
    assert sr.dictated_iop("Pressure 14 right eye, 16 left eye.") == {"OD": [14], "OS": [16]}


def test_a_shot_in_the_arm_is_no_treatment_of_the_eye():
    for s in ("Tetanus shot given.", "Tetanus injection given today.", "Flu shot given today."):
        assert not [i for i in evaluate(*dictate(s))["open"] if "ntravitreal" in i["message"]], s
    for s in ("Avastin injection given today.", "Tetanus shot given. Avastin injected right eye today."):
        assert [i for i in evaluate(*dictate(s))["open"] if "ntravitreal" in i["message"]] or dictate(s)[1].billing.procedures, s


def test_how_far_an_eye_turns_is_no_lens():
    for s in ("Elevation limited minus 2 right eye.", "Abduction minus 3 left eye.", "Motility: elevation right eye minus 2, left eye minus 1."):
        assert refraction.questions(s, scribe.Exam(), {}) == [], s
    for s in ("Refraction right eye minus 2 sphere.", "Elevation limited minus 2 right eye. Refraction right eye minus 2.25 sphere, left eye minus 2.50."):
        assert refraction.questions(s, scribe.Exam(), {}), s


# ---------- cost ----------

def test_long_and_odd_input_is_quick():
    import time
    long = "Plan: " + "CT orbits now, call her doctor, warm compresses, xqzt foo and bar; " * 300
    t = time.perf_counter()
    for text in (long, "Plan: " + "a " * 20000, "Plan: " + "send " * 5000, "Plan:" + "," * 20000, "Plan: " + "biopsy taken " * 3000, "call her " * 4000):
        pl.lines(coverage.physician_words(text), text, text, [], scribe._mock("x").billing)
        pl.taken(text)
        returns.return_days(None, text)
    assert time.perf_counter() - t < 12


# ---------- what two reviewers found (2026-12-24) ----------
SENTENCES = json.loads((Path(__file__).parent / "plan_sentences.json").read_text(encoding="utf-8"))


def reviewed(plan):
    t = plan if re.search(r"ssessment|lan:", plan) else f"Assessment: dry eye both eyes. Plan: {plan}"
    d = scribe.structure(t, {})
    return t, d, scribe.review(d, t, {})


def test_what_somebody_has_to_do_is_never_only_words():
    silent = []
    for s in SENTENCES["staff"]:
        t, d, items = reviewed(s)
        if not (d.orders or d.medications or d.billing.procedures or returns.return_days(d.follow_up, d.findings.plan_text) or pl._letters(t) or paper_words.read(d.findings.plan_text or "", dt.date(2026, 12, 23)) or [i for i in items if i.kind in scribe.BLOCKING]):      # a note for work is a paper of its own (test_papers.py)
            silent.append(s)
    assert set(silent) <= set(SENTENCES["silent"])


def test_advice_reasons_and_remarks_are_not_asked_about():
    needless = [s for s in SENTENCES["nobody"] if any(i.code == pl.CODE for i in reviewed(s)[2])]
    assert set(needless) <= set(SENTENCES["needless"])


@pytest.mark.parametrize("plan,lines", [
    ("Pars plana vitrectomy, left eye, next month.", [("Pars plana vitrectomy, left eye, next month", "OS")]),      # its eye and time stay with it
    ("Once the infection clears, dacryocystorhinostomy left side.", [("Once the infection clears, dacryocystorhinostomy left side", "OS")]),      # and its condition
    ("Cataract surgery right eye. Cardiac clearance for cataract surgery.", [("Cardiac clearance for cataract surgery", "NA")]),
    ("No MRI, CT or lumbar puncture.", []), ("Discussed risks including bleeding, infection and need for more surgery.", []),
    ("Avoid spicy food, alcohol and hot drinks.", []), ("Trabeculectomy, if the drops fail.", []),
    ("Return in 6 months with OCT and visual field.", []), ("Return in 6 months with visual field and OCT.", []),
    ("Go to the emergency room for trouble breathing or swallowing.", []), ("Go to the emergency room with any weakness, numbness or trouble speaking.", []),
    ("If imaging cannot be done today, send her to the emergency room.", [("If imaging cannot be done today, send her to the emergency room", "NA")]),
])
def test_a_line_keeps_what_belongs_to_it(plan, lines):
    assert [(x["words"], x["eye"]) for i in reviewed(plan)[2] if i.code == pl.CODE for x in pl.tasks(i.message)] == lines


@pytest.mark.parametrize("said,titles", [
    ("Lesion excised right lower lid, sent to path.", ["Result of the pathology"]), ("Swabbed for HSV PCR right eye.", ["Result of the swab"]),
    ("Corneal cultures were done today and are pending.", ["Result of the corneal culture"]), ("Shave biopsy left lower lid performed with no complications.", ["Result of the biopsy"]),
    ("Biopsy done by dermatology.", []), ("Biopsy done at Mayo in October.", []), ("Biopsy form completed.", []), ("Consent obtained for biopsy.", []), ("Biopsy can be done next week.", []),
    ("Liver biopsy done, sarcoid.", []), ("Cultures were sent at the first visit, no growth so far.", []), ("She had a biopsy taken today by dermatology.", []), ("Blood cultures drawn.", []),
])
def test_only_what_was_taken_here_today(said, titles):
    d = scribe.structure(f"Assessment: lid lesion. Plan: {said}", {})
    assert [o.title for o in d.orders if o.title.startswith("Result")] == titles
    assert not [i for i in scribe.review(d, f"Assessment: lid lesion. Plan: {said}", {}) if "nothing like it" in i.message]


@pytest.mark.parametrize("title,entry,same", [
    ("Corneal cross-linking right eye", "CXL OD", True), ("Selective laser trabeculoplasty right eye", "SLT OD", True), ("Send to the ER now", "Emergency room transfer, immediate", True),
    ("Cardiac clearance for cataract surgery", "Cataract surgery right eye", False), ("Prior authorization for Eylea", "Eylea injection", False), ("Trabeculectomy right eye", "SLT OD", False),
    ("Ptosis repair left eye", "Ptosis visual field", False), ("Chest CT", "Chest x-ray", False),
])
def test_an_order_stands_only_for_the_same_thing(title, entry, same):
    assert pl._holds(entry, title) is same


# ---------- one act is asked about once ----------

def test_a_scraping_taken_today_is_not_ordered_again():
    ulcer = dict(before="Cornea right eye 2 mm central infiltrate. Assessment: bacterial corneal ulcer right eye. Plan: ", after=" Return tomorrow.")
    assert asked("Corneal scraping and culture taken from the right eye today.", **ulcer) == []
    assert asked("Repeat corneal scraping tomorrow.", **ulcer), "one still to be done is a task"
    for p in ("Corneal scraping and culture not taken today.", "Culture taken today. Corneal scraping tomorrow.", "Culture taken today. Corneal scraping both eyes."):
        assert any("scraping" in x for x in asked(p, **ulcer)), p


def test_the_day_a_culture_was_taken_is_not_the_day_to_call():
    plan = "Corneal scraping and culture taken today. Call her with the culture result in three days."
    assert order_details.order_due("Call her with the culture result in three days", plan, TODAY) == dt.date(2026, 12, 27)
    assert order_details.order_due("Call her with the culture result", "Culture taken, call today with the result.", TODAY) == TODAY
    assert order_details.order_due("Corneal culture", "Corneal culture today.", TODAY) == TODAY
    for plan in ("Urgent corneal culture taken today.", "Culture taken today, call me tonight with the result.", "Culture taken, result needed today."):
        assert order_details.order_due("Call her with the culture result", plan, TODAY) == TODAY, plan
