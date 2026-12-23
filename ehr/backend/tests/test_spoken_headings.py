"""An empty assessment or plan is filled from the words behind its own spoken heading (app/spoken_headings.py)."""
import json
import time
from pathlib import Path

import pytest

from app import coverage, returns, scribe, spoken_headings as sh

SPOKEN = json.loads((Path(__file__).parent / "spoken_visits.json").read_text())


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("SCRIBE_PROVIDER", "mock")


def test_spoken_visits_get_what_was_said_behind_the_heading():
    """14 visits spoken by a computer voice, as the speech engine wrote them (audit of 2026-12-23): 7 of them had an assessment before."""
    for v in SPOKEN:
        d = scribe.structure(v["say"], {})
        assert ((d.findings.assessment_text, d.findings.plan_text) == (v["assessment"], v["plan"])), v["name"]


def test_words_are_the_physicians_own():
    for v in SPOKEN:
        for said in sh.read(v["say"]).values():
            assert said in v["say"]


@pytest.mark.parametrize("said, want", [
    ("Macula flat OU, assessment, cataract OD, plan, observe, return in 6 months.", ("cataract OD", "observe, return in 6 months")),
    ("Lens clear both eyes assessment, dry eye.", ("dry eye", None)),
    ("Optic nerve OD.7, OS.7 Assessment, glaucoma.", ("glaucoma", None)),
    ("Assessment is mild dry eye. The plan is to continue tears.", ("mild dry eye", "continue tears")),
    ("Assessment: dry AMD. Stable. Plan: AREDS.", ("dry AMD. Stable", "AREDS")),
    ("Assessment: 1. Glaucoma OD. 2. Cataract OS. Plan: observe.", ("1. Glaucoma OD. 2. Cataract OS", "observe")),
    ("Assessment and plan: glaucoma OU. Continue latanoprost. Return in 4 months.", ("glaucoma OU", "Continue latanoprost. Return in 4 months")),
    ("Assessment right eye: wet AMD. Assessment left eye: dry AMD.", ("Assessment right eye: wet AMD\nAssessment left eye: dry AMD", None)),
    ("Assessment, glaucoma, at target, clam, continue latanoprost.", ("glaucoma, at target", "continue latanoprost")),
    ("Stable since last visit, assessment, glaucoma, plan, observe.", ("glaucoma", "observe")),
    ("Assessment: dry eye. Exam: cornea clear both eyes. Plan: tears.", ("dry eye", "tears")),
    # what is ordered ends an assessment without a "plan"; it is not moved there
    ("Assessment, wet AMD left eye. We injected Eylea today. Return in 6 weeks.", ("wet AMD left eye. We injected Eylea today", None)),
])
def test_read(said, want):
    got = sh.read(said)
    assert (got.get("assessment_text"), got.get("plan_text")) == want


@pytest.mark.parametrize("said", [
    "Cornea clear both eyes. Continue latanoprost. Return in 4 months.",                 # no heading at all
    "We went over the findings, assessment, plan, and risks. Return in 6 months.",       # talk about them
    "The assessment, plan, risks and benefits were discussed with her.",
    "Assessment and plan were reviewed with the patient.",
    "Here for glaucoma assessment, pressure 14 both eyes.",
    "No change in plan, return in 3 months.", "She understands the plan, return in 4 weeks.",
    "Assessment of the angle was difficult.", "Impression of a small tear temporally.", "Plan B is surgery.",
    "Her plan is to move to Florida.", "Dr. Smith's assessment: cataract.",              # somebody else's
    "Last visit. Assessment: cataract. Plan: observe.", "Last visit, assessment, ocular hypertension, plan, observe.",
    "Assessment: cataract. Actually, assessment, dry eye both eyes.",                    # said again: which one stands is not known
    "If the pressure is up, plan, laser.",
    "Pressure fine, clam, continue latanoprost.",                                        # no assessment before it
    "Assessment.", "",
])
def test_nothing_without_a_sure_heading(said):
    assert sh.read(said) == {}


def _draft(**text):
    d = scribe._mock("")
    for k, v in text.items():
        setattr(d.findings, k, v)
    return d


def test_what_stands_there_is_never_touched():
    d = _draft(assessment_text="typed by the model")
    sh.fill(d, "OU, assessment, dry eye, plan, tears.")
    assert (d.findings.assessment_text, d.findings.plan_text) == ("typed by the model", "tears")


def test_another_speakers_heading_does_not_count():
    d = _draft()
    sh.fill(d, "patient: Assessment, I need glasses.\nphysician: Assessment, dry eye.")
    assert d.findings.assessment_text == "dry eye"


def test_an_exam_finding_said_later_stays_in_the_exam():
    d = scribe.structure("Assessment: cataract OD. Macula OU flat. Plan: observe.", {})
    assert (d.findings.macula_od, d.findings.assessment_text) == ("flat", "cataract OD")


@pytest.mark.parametrize("follow_up, plan, want", [
    ("continue AREDS, return in six months", "continue AREDS, return in six months", "return in six months"),
    ("dry eye both eyes, plan, tears, return in 3 weeks for pressure, then in 4 months", "tears, return in 3 weeks for pressure, then in 4 months", "return in 3 weeks for pressure, then in 4 months"),
    ("continue AREDS, return in six months", None, "continue AREDS, return in six months"),            # the plan does not hold the rest
    ("continue AREDS, tears, return in six months", "continue AREDS, return in six months", "continue AREDS, tears, return in six months"),
    ("pressure check in 1 week, return in 6 months", "pressure check in 1 week, return in 6 months", "pressure check in 1 week, return in 6 months"),      # two visits
    ("no need to return in 6 months", "no need to return in 6 months", "no need to return in 6 months"),
])
def test_follow_up_holds_the_return_visit(follow_up, plan, want):
    d = _draft(plan_text=plan)
    d.follow_up = follow_up
    sh.fill(d, "")
    assert d.follow_up == want
    assert returns.return_days(want, plan) == returns.return_days(follow_up, plan)


def test_a_lost_prescription_is_still_asked_about():
    """The plan holds the words now; that is no prescription, so the question stays."""
    said = "Macula flat OU, assessment, dry eye both eyes, plan, start cyclosporine twice a day both eyes, order OCT macula both eyes, return in 3 months."
    d = scribe.structure(said, {})
    d.medications, d.orders, d.follow_up = [], [], None
    assert "start cyclosporine" in d.findings.plan_text
    assert {"medications[cyclosporine]", "orders[oct]"} <= {f for _, f, _ in coverage.unfiled(d, said)}


def test_a_correction_inside_the_assessment_is_asked_about():
    said = "Macula flat OU, assessment, cataract right eye, sorry, left eye."
    d = scribe.structure(said, {})
    assert any(i.field == "assessment_text" and i.kind in scribe.BLOCKING for i in scribe.review(d, said, {}))


def test_long_and_odd_input_is_quick():
    for unit in ("eyes, assessment, dry eye, plan, tears, ", "plan plan ", "Assessment, plan. ", "- ", "return in 2 weeks, plan, ", ", the the and "):
        text = unit * (20000 // len(unit))
        t0 = time.perf_counter()
        sh.read(text)
        sh._return_only(text, text, text)
        assert time.perf_counter() - t0 < 2, unit


# ---------- what two reviewers found on 2026-12-23 (about 825 dictations of their own) ----------
@pytest.mark.parametrize("said, want", [
    # a problem list goes on after an order; nothing behind the heading is lost
    ("Pressure 24 OU, assessment, number one, glaucoma both eyes. Continue latanoprost. Number two, wet AMD left eye. Return in 4 weeks.",
     ("number one, glaucoma both eyes. Continue latanoprost. Number two, wet AMD left eye", None)),
    ("Assessment, cataract both eyes. Follow up on that later. Also a choroidal nevus right eye. Plan, photos.",
     ("cataract both eyes. Follow up on that later. Also a choroidal nevus right eye", "photos")),
    ("A/P:\n1. POAG OU, stable. Continue latanoprost.\n2. ERM OD. Observe.", ("1. POAG OU, stable. 2. ERM OD", "Continue latanoprost. Observe")),
    # one heading, however it is written
    ("Assessment & Plan: POAG OU, stable. Continue latanoprost.", ("POAG OU, stable", "Continue latanoprost")),
    ("Assessment/Plan: POAG OU. Continue latanoprost.", ("POAG OU", "Continue latanoprost")),
    ("Assessment slash plan, glaucoma both eyes. Continue latanoprost.", ("glaucoma both eyes", "Continue latanoprost")),
    ("My assessment is dry eye both eyes and my plan is tears four times a day.", ("dry eye both eyes", "tears four times a day")),
    # somebody else's or another day's is left out, today's is kept
    ("Per the ER note, assessment, retinal detachment. Periphery attached OU. Assessment, vitreous detachment right eye. Plan, observe.", ("vitreous detachment right eye", "observe")),
    ("Note from Dr. Lee: Assessment: glaucoma OU. Plan: timolol. Cornea clear OU. Assessment: dry eye OU. Plan: tears.", ("dry eye OU", "tears")),
    ("Last visit: Assessment: iritis OD. Plan: prednisolone. Today: quiet. Assessment: iritis OD resolved. Plan: stop prednisolone.", ("iritis OD resolved", "stop prednisolone")),
    ("OCT macula today, impression, subretinal fluid left eye. Assessment, central serous left eye.", ("central serous left eye", None)),
    ("Assessment, dry eye. Plan, tears. Next patient. Mr. Jones, assessment, glaucoma, plan, latanoprost.", ("dry eye", "tears")),
    # words that only look like it
    ("Assessment: diabetes, no retinopathy. Letter sent to her PCP. Plan: return 1 year.", ("diabetes, no retinopathy. Letter sent to her PCP", "return 1 year")),
    ("Assessment: glaucoma. Changed to Zioptan last visit. Plan: continue.", ("glaucoma. Changed to Zioptan last visit", "continue")),
    ("Her insurance plan changed, cornea clear OU, assessment, dry eye, plan, tears.", ("dry eye", "tears")),
    # a list of drugs is no assessment; a sentence of the plan stays whatever it begins with
    ("Assessment, dry eye. Medications, metformin, lisinopril. Plan, tears.", ("dry eye", "tears")),
    ("Assessment, cataract OD, plan, continue drops. Lens OD surgery next week.", ("cataract OD", "continue drops. Lens OD surgery next week")),
    ("Okay, assessment, dry eye. Okay, plan, tears until then.", ("dry eye", "tears until then")),
    ("Assessment, glaucoma. Start again. Assessment, ocular hypertension. Plan, observe.", (None, None)),
])
def test_read_after_review(said, want):
    got = sh.read(said)
    assert (got.get("assessment_text"), got.get("plan_text")) == want


@pytest.mark.parametrize("said", [
    "I read the referral letter. Assessment, papilledema both eyes. Plan, MRI. Today both nerves are sharp.",
    "Resident note, assessment, corneal ulcer, plan, moxifloxacin hourly. I disagree, it is only an abrasion.",
    "In March, assessment, mild cataract, plan, observe. Today lens 3+ both eyes, she wants surgery.",
    "Two weeks ago, assessment, corneal ulcer, plan, moxifloxacin. Today healed.", "MRI report. Impression, normal.",
    "Her husband is also my patient, assessment, glaucoma, plan, latanoprost.", "Family history, assessment, glaucoma in mother.",
    "Plan, surgery right eye. She changed her mind. Plan, observe for now.",
    "Patient, site, plan, all confirmed. Avastin injected OD.", "40 minutes spent on exam, assessment, planning and counseling.",
    "She changed her insurance, plan, Blue Cross.", "Assessment and plan as above.", "Assessment unchanged.",
    "We discussed the diagnosis, plan, alternatives, and she agrees.",
])
def test_nothing_after_review(said):
    assert sh.read(said) == {}


def test_one_corrected_word_does_not_make_the_plan_the_physicians_own():
    """The lost drug, order and referral stay open when a misheard word of the filled plan is corrected."""
    said = "Macula flat OU, assessment, glaucoma right eye, plan, start dorzolamide twice a day right eye, order OCT nerve both eyes, refer to cornea, disgust surgery."
    d = scribe.structure(said, {})
    d.medications, d.orders = [], []
    want = {"medications[dorzolamide]", "orders[oct]", "orders[referral]"}
    note = d.findings.model_copy(update={"plan_text": d.findings.plan_text.replace("disgust", "discuss")})
    assert want <= {f for _, f, _ in coverage.unfiled(d, said, findings=note)}
    own = d.findings.model_copy(update={"plan_text": d.findings.plan_text + ". Order OCT nerve both eyes, refer to cornea"})      # added by the physician: theirs
    assert not {"orders[oct]", "orders[referral]"} & {f for _, f, _ in coverage.unfiled(d, said, findings=own)}


@pytest.mark.parametrize("plan", ["lid scrubs, erythromycin ointment at bedtime for two weeks", "no heavy lifting for 1 week",
                                  "prednisolone four times a day for one week, then twice a day for one week, then stop"])
def test_a_plan_with_only_a_drug_course_is_kept_word_for_word(plan):
    d = scribe.structure(f"Lids crusted OU, assessment, blepharitis both eyes, plan, {plan}.", {})
    assert d.findings.plan_text == plan


@pytest.mark.parametrize("said", ["come in tomorrow for a pressure check, then return in 3 months", "tears, if no better, return in 2 weeks", "unless the pain stops, return in 2 days"])
def test_a_condition_or_another_visit_stays_in_the_follow_up(said):
    d = _draft(plan_text=said)
    d.follow_up = said
    sh.fill(d, "")
    assert d.follow_up == said


def test_waiting_for_surgery_is_no_correction():
    said = "Lens OU 2+ NS. Assessment: cataract OU. She wants to wait. Plan: recheck 6 months."
    d = scribe.structure(said, {})
    assert "She wants to wait" in d.findings.assessment_text
    assert not [i for i in scribe.review(d, said, {}) if "self-correction" in i.message]


def test_the_patients_words_are_no_assessment():
    d = scribe.structure("physician: Assessment: dry eye.\npatient: I stopped timolol, it burns.", {})
    assert d.findings.assessment_text == "dry eye"


# ---------- what the third reviewer found (272 whole visits): guards that dropped a clear plan ----------
@pytest.mark.parametrize("said, want", [
    ("Assessment: cataract both eyes. Plan: discussed surgery, she would like to wait, return in 6 months.", ("cataract both eyes", "discussed surgery, she would like to wait, return in 6 months")),
    ("Assessment, cataract right eye, surgery discussed, plan, observe for now.", ("cataract right eye, surgery discussed", "observe for now")),
    ("Lens clear OU, assessment, dry eye, plan, as before, return in 4 months.", ("dry eye", "as before, return in 4 months")),
    ("Assessment: macular scar left eye, old. Plan: Amsler grid.", ("macular scar left eye, old", "Amsler grid")),
    ("Assessment: diabetes, followed by her PCP. Plan: return 1 year.", ("diabetes, followed by her PCP", "return 1 year")),
    # a mention of somebody else in the sentence before does not make today's assessment theirs
    ("MRI normal. Assessment, optic neuritis resolved. Plan, observe.", ("optic neuritis resolved", "observe")),
    ("Referred by Dr. Patel. Assessment: cataract OD.", ("cataract OD", None)),
    ("Pressure was 22 last visit, 15 today. Assessment: glaucoma.", ("glaucoma", None)),
    ("Hit in the eye yesterday. Assessment: hyphema OD.", ("hyphema OD", None)),
    # what looks like an order stays when a plan follows, or when it states something
    ("Assessment: glaucoma. Repeat field was worse. Plan: SLT left eye.", ("glaucoma. Repeat field was worse", "SLT left eye")),
    ("Assessment: wet AMD left eye. Return of fluid when extended to 10 weeks.", ("wet AMD left eye. Return of fluid when extended to 10 weeks", None)),
    ("Assessment: abrasion healed, vision okay. Plan: return if things are not okay.", ("abrasion healed, vision okay", "return if things are not okay")),
    # which eye a line means must not get lost
    ("Right eye: Assessment: corneal ulcer. Plan: moxifloxacin. Left eye: Assessment: abrasion. Plan: erythromycin.", (None, None)),
])
def test_read_keeps_a_clear_plan(said, want):
    got = sh.read(said)
    assert (got.get("assessment_text"), got.get("plan_text")) == want


@pytest.mark.parametrize("plan, drug", [
    ("prednisolone four times a day, stop moxifloxacin", "prednisolone acetate"), ("stop brimonidine, timolol twice a day both eyes", "timolol"),
    ("Restasis twice a day both eyes, stop smoking", "cyclosporine"), ("moxifloxacin every hour right eye, hold contact lenses", "moxifloxacin")])
def test_a_new_drug_beside_another_ones_stop_is_still_asked_about(plan, drug):
    said = f"Cornea clear OU, assessment, uveitis right eye, plan, {plan}, return in 1 week."
    d = scribe.structure(said, {})
    d.medications = []
    assert f"medications[{drug}]" in {f for _, f, _ in coverage.unfiled(d, said)}


# ---------- what the fourth reviewer found: every list of ways to retell an old visit has holes, so the order decides ----------
@pytest.mark.parametrize("said, want", [
    ("She went to urgent care Saturday, assessment, conjunctivitis right eye, plan, moxifloxacin. Today cornea dendrite right eye, assessment, herpes keratitis right eye, plan, valacyclovir.", {}),
    ("The letter from Dr. Patel dated November 3 says that she had flashes, assessment, retinal tear, plan, laser. Macula flat. Assessment, vitreous detachment. Plan, observe.", {}),
    ("She saw Dr. Patel on Monday. Assessment: retinal tear right eye. Plan: laser. Today vision 20/25, macula flat both eyes.", {}),
    ("Previous assessment: ocular hypertension. Plan: observe. Pressure 28 both eyes. Assessment: glaucoma both eyes. Plan: start latanoprost.",
     {"assessment_text": "glaucoma both eyes", "plan_text": "start latanoprost"}),
    ("ER note reviewed, assessment, corneal ulcer, plan, moxifloxacin. Today cornea clear both eyes, assessment, dry eye both eyes, plan, tears.",
     {"assessment_text": "dry eye both eyes", "plan_text": "tears"}),
    # never the assessment alone when a plan was said after it
    ("Cornea clear both eyes, assessment, papilledema both eyes, CT, impression, normal, plan, refer to neurology today.", {}),
    ("Cornea clear OU, assessment, chalazion, plan, steroid injection. Cancel that. Plan, compresses.", {}),
    ("Cornea clear OU, assessment, dry eye, plan, and I discussed this with her, tears.", {"assessment_text": "dry eye", "plan_text": "and I discussed this with her, tears"}),
    # numbers in a plan or an assessment are no exam
    ("Lens clear OU, assessment, angle closure, plan, pressure 30 after one hour, laser today, pressure in 6 months.", {"assessment_text": "angle closure", "plan_text": "pressure 30 after one hour, laser today, pressure in 6 months"}),
])
def test_todays_exam_comes_before_todays_assessment(said, want):
    assert sh.read(said) == want
