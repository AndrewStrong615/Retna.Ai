"""Wordings that used to vanish: dictated, dropped by the draft, and not asked about. Every sentence is invented; the draft is empty."""
import re

import pytest

from app import coverage, diagnoses, scribe, scribe_review


def lost(text):
    return {f for _, f, _ in coverage.unfiled(scribe._mock(""), text)}


@pytest.mark.parametrize("said, fields", [
    ("Instead of latanoprost start bimatoprost at bedtime both eyes.", {"medications[bimatoprost]", "medications[latanoprost]"}),
    ("Start brimonidine twice a day instead of timolol.", {"medications[brimonidine]", "medications[timolol]"}),
    ("Swap timolol for brimonidine twice a day both eyes.", {"medications[brimonidine]", "medications[timolol]"}),
    ("Switch from timolol to latanoprost at bedtime both eyes.", {"medications[latanoprost]", "medications[timolol]"}),
    ("Start prednisolone four times a day without taper.", {"medications[prednisolone acetate]"}),
    ("Rx prednisolone four times a day right eye.", {"medications[prednisolone acetate]"}),
    ("Refill latanoprost both eyes.", {"medications[latanoprost]"}),
    ("Continue the prednisolone. Moxifloxacin and ketorolac four times a day in the left eye.", {"medications[prednisolone acetate]", "medications[moxifloxacin]", "medications[ketorolac]"}),
    ("Plan: moxifloxacin and ketorolac four times a day in the left eye.", {"medications[moxifloxacin]", "medications[ketorolac]"}),
    ("Assessment, bacterial keratitis right eye. Moxifloxacin every hour right eye.", {"medications[moxifloxacin]"}),
    ("Contact lens wearer. Moxifloxacin every hour right eye around the clock.", {"medications[moxifloxacin]"}),
    ("She takes latanoprost at night. Assessment: ocular hypertension. Timolol 0.5% twice a day both eyes.", {"medications[timolol]"}),
    ("Let's try Restasis twice a day.", {"medications[cyclosporine]"}),
    ("Plan: stop contact lenses. Moxifloxacin every hour left eye. OCT macula.", {"medications[moxifloxacin]", "orders[oct]"}),
    ("YAG capsulotomy performed right eye today without complication.", {"procedures[YAG capsulotomy]"}),
    ("Eylea given right eye today without difficulty.", {"procedures[intravitreal injection]"}),
    ("Punctal plugs placed both lower lids without problems.", {"procedures[punctal plugs]"}),
    ("Foreign body removed from right cornea without incident today.", {"procedures[foreign body removal]"}),
    ("Visual field next visit.", {"orders[visual field]"}),
    ("OCT macula both eyes in 3 months.", {"orders[oct]"}),
    ("Return in 4 months with visual field and OCT.", {"orders[visual field]", "orders[oct]", "follow_up"}),
    ("IOL Master both eyes today.", {"orders[biometry]"}),
    ("Needs OCT of the nerve.", {"orders[oct]"}),
    ("Check hemoglobin A1c.", {"orders[a1c]"}),
    ("MRI of the orbits, urgent.", {"orders[mri]"}),
    ("Retina consult.", {"orders[referral]"}),
    ("Needs to see neuro-ophthalmology.", {"orders[referral]"}),
])
def test_it_is_asked_about(said, fields):
    assert lost(said) == fields


@pytest.mark.parametrize("said", [
    # what the patient takes already, told before anything is judged or prescribed
    "Glaucoma follow-up. Latanoprost at bedtime both eyes. IOP 14 both eyes.", "On timolol twice a day both eyes.", "Diabetic exam. Metformin twice daily.", "Hydroxychloroquine 200 mg twice a day for eight years.",
    "Medications: lisinopril. Metoprolol. Latanoprost nightly.", "Assessment: glaucoma. Timolol 0.5% twice a day both eyes, stopped in March because of bradycardia.", "Assessment: uveitis. Prednisone 10 mg daily from the rheumatologist.",
    "Assessment: glaucoma both eyes, stable. Latanoprost at bedtime both eyes.", "Assessment: glaucoma. Latanoprost nightly both eyes, same as before.", "Seen in urgent care. Erythromycin ointment four times a day for five days.",
    "Latanoprost at bedtime is working well.", "Medications: latanoprost at bedtime. Timolol twice a day.", "She uses latanoprost at night. Timolol twice a day.",
    "OCT today is stable.", "OCT macula both eyes. No fluid.", "Visual field today reliable and full.", "No need for a visual field.",
    "She has not had a visual field in 2 years.", "Visual field deferred to next visit.", "She will do well with an OCT later.",
    "We decided against YAG capsulotomy without better reasons.", "YAG capsulotomy was done last year without complication.",
    "Patient had no problems with the last Eylea injection.", "No injection today.", "Do not use prednisolone instead of the antibiotic.",
    "He takes brimonidine instead of timolol.", "Pressure is 14 on latanoprost instead of 22.", "No refills needed on timolol.",
    "Patient tried timolol and did not tolerate it.", "Medications: latanoprost at bedtime both eyes. Timolol twice a day.",
    "Cultures were negative.", "She sees retina for her injections.",
])
def test_talk_about_it_stays_quiet(said):
    assert lost(said) == set()


def test_a_filed_switch_is_not_asked_about():
    d = scribe._mock("Start bimatoprost OU at bedtime.")
    d.findings.plan_text = "Stop latanoprost, start bimatoprost at bedtime both eyes"
    assert not coverage.unfiled(d, "Instead of latanoprost start bimatoprost at bedtime both eyes.")


@pytest.mark.parametrize("said, asked", [
    ("Type 2 diabetes. Mild nonproliferative diabetic retinopathy both eyes.", True), ("Type 2 diabetes with PDR right eye.", True),
    ("Type 2 diabetes. DME left eye.", True), ("Type 2 diabetes, no diabetic retinopathy.", False), ("Type 2 diabetes without NPDR or DME.", False),
    ("Type 2 diabetes. Diabetic retinopathy can develop, so keep your sugars down.", False), ("Type 2 diabetes. Come yearly for your diabetic retinopathy check.", False),
    ("Type 2 diabetes. Hypertensive retinopathy both eyes.", False), ("Type 2 diabetes. Possible diabetic retinopathy left eye.", False),
])
def test_diabetes_without_complications_beside_a_named_complication(said, asked):
    d = scribe.Diagnosis(code="E11.9", description="Type 2 diabetes without complications", eye="NA")
    assert ("complication_dictated" in {i["code"] for i in diagnoses.issues([d], said)}) == asked


def test_a_contact_lens_wearer_has_no_lens_finding():
    t = "Contact lens wearer, pain left eye."
    assert not [i for i in scribe.review(scribe._mock(t), t, {}) if i.field == "lens_os"]


# ---------------------------------------------------------------- found by the independent review of this change

@pytest.mark.parametrize("said, field", [
    ("Continue latanoprost at bedtime. She does not need a refill of latanoprost.", "medications[latanoprost]"),
    ("Continue latanoprost at bedtime. No need to refill the latanoprost.", "medications[latanoprost]"),
    ("Continue timolol twice a day. You don't need a refill on the timolol.", "medications[timolol]"),
    ("Continue timolol twice a day. I won't refill the timolol until you run out.", "medications[timolol]"),
    ("Stop timolol. Do not try timolol again.", "medications[timolol]"),
    ("Continue latanoprost at bedtime. We will not swap latanoprost for anything else.", "medications[latanoprost]"),
    ("Continue latanoprost at bedtime. Don't replace the latanoprost with anything.", "medications[latanoprost]"),
    ("Plan: continue timolol twice a day. She does not always get the timolol in twice a day.", "medications[timolol]"),
])
def test_a_later_no_about_something_else_takes_nothing_back(said, field):
    assert field in lost(said)


@pytest.mark.parametrize("said, stopped", [
    ("Stop timolol instead of latanoprost.", {"timolol"}), ("Stop the brimonidine rather than the timolol.", {"brimonidine"}),
    ("Rather than switching from latanoprost, add timolol twice a day.", set()), ("Rather than switching from latanoprost, continue it.", set()),
    ("Swap timolol for brimonidine.", {"timolol"}), ("Swap brimonidine and timolol for Combigan twice a day.", {"brimonidine", "timolol"}),
    ("Start Combigan twice a day instead of brimonidine and timolol.", {"brimonidine", "timolol"}),
    ("Continue latanoprost instead of switching to timolol.", set()), ("Start brimonidine instead of timolol.", {"timolol"}),
])
def test_the_right_drug_is_called_stopped(said, stopped):
    assert {f[12:-1] for _, f, m in coverage.unfiled(scribe._mock(""), said) if re.search("a stopped medication|to be replaced", m)} == stopped


@pytest.mark.parametrize("said", [
    "Plan: observe. She takes metformin twice a day.", "Plan: observe. She has been using artificial tears four times a day.",
    "Plan: observe. Current medications: latanoprost at bedtime.", "Plan: observe. Meds: latanoprost at bedtime.",
    "Here to do his visual field.", "She came in today to have her visual field.", "We were unable to do an OCT.",
    "She needs a visual field but she declined.", "Her primary care doctor will do an A1c next month.",
    "She will have an MRI next week already ordered by neurology.", "We will have the OCT results shortly.",
    "She will see retina next week as already arranged.", "She was supposed to see retina last month and missed it.",
    "Foreign body was removed yesterday at urgent care.", "He will try to remember his latanoprost.",
    "The bump on the lid is smaller on doxycycline.", "My other doctor wants me to have an MRI next week.",
])
def test_reports_and_other_peoples_plans_stay_quiet(said):
    assert lost(said) == set()


@pytest.mark.parametrize("code, name, said", [
    ("92134", "Scanning computerized ophthalmic diagnostic imaging, posterior segment; retina", "OCT macula today."),
    ("92083", "Extended perimetry", "Visual field today."),
])
def test_a_billed_test_is_filed_whatever_its_official_name(code, name, said):
    d = scribe._mock("")
    assert coverage.unfiled(d, said)
    d.billing.diagnostics = [scribe.Code(code=code, description=name, modifiers=[])]
    assert not coverage.unfiled(d, said)


def test_done_without_complication_is_done():
    d = scribe._mock("")
    d.billing.procedures = [scribe.Code(code="66821", description="YAG laser capsulotomy", modifiers=["LT"])]
    codes = lambda said: {i["code"] for i in scribe_review.procedure_issues(d.billing, said)}
    assert "not_done_today" not in codes("YAG capsulotomy left eye performed today without complication.")
    for said in ("We did not do the YAG capsulotomy left eye.", "YAG capsulotomy went well with no issues, but not today.", "She wants YAG capsulotomy without problems.",
                 "YAG capsulotomy left eye can be done without complications.", "I explained that YAG capsulotomy has no complications.",
                 "YAG capsulotomy performed in 2019 left eye without complications.", "YAG capsulotomy left eye given in June without complication. None today."):
        assert "not_done_today" in codes(said), said


# ---------------------------------------------------------------- second review: the weaker wordings may only add questions

def _draft(orders=(), plan=""):
    d = scribe._mock("")
    d.findings.plan_text = plan
    d.orders = [type(d).model_fields["orders"].annotation.__args__[0](kind="imaging", title=t, eye="OD") for t in orders]
    return d


@pytest.mark.parametrize("said, orders, field", [
    ("Order an OCT of both eyes. OCT today.", ["OCT right eye"], "orders[oct]"),
    ("Order a visual field of both eyes. She needs the visual field before surgery.", ["Visual field right eye"], "orders[visual field]"),
    ("Refer to retina for both eyes. She should see retina soon.", ["Refer to retina right eye"], "orders[referral]"),
])
def test_a_later_mention_does_not_answer_for_the_missing_eye(said, orders, field):
    assert field in {f for _, f, _ in coverage.unfiled(_draft(orders=orders), said)}


@pytest.mark.parametrize("said", ["OCT macula today is dry. Order an OCT before surgery.", "Order an OCT of the optic nerve."])
def test_a_billed_test_does_not_answer_for_an_order(said):
    d = scribe._mock("")
    d.billing.diagnostics = [scribe.Code(code="92134", description="Scanning computerized ophthalmic diagnostic imaging; retina", modifiers=[])]
    assert "orders[oct]" in {f for _, f, _ in coverage.unfiled(d, said)}


@pytest.mark.parametrize("said", [
    "Continue latanoprost at bedtime. Replace the latanoprost bottle every six weeks.",
    "Continue latanoprost at bedtime. The pharmacy will replace latanoprost with a generic.",
    "Continue latanoprost at bedtime. She asked about replacing latanoprost with laser.",
])
def test_talk_about_replacing_is_no_stop(said):
    d = coverage.unfiled(scribe._mock(""), said)
    assert [f for _, f, _ in d] == ["medications[latanoprost]"] and "stopped" not in d[0][2] and "replaced" not in d[0][2]


@pytest.mark.parametrize("said, field", [
    ("Hold timolol today and use brimonidine twice a day rather than latanoprost.", "medications[latanoprost]"),
    ("Start moxifloxacin four times a day. Sorry, foreign body removed at the slit lamp, right eye.", "medications[moxifloxacin]"),
    ("Refer to cornea. Actually, the foreign body was removed cleanly.", "orders[referral]"),
    ("Start prednisolone four times a day. Call before you quit prednisolone.", "medications[prednisolone acetate]"),
])
def test_an_earlier_question_is_never_lost(said, field):
    assert field in lost(said)


@pytest.mark.parametrize("said", [
    "Able to see retina for 360 degrees.", "She came to see cornea today.", "He is scheduled to see retina in two weeks.", "I want to show you your OCT.",
    "Her A1c needs to come down.", "A1c 7.2 today.", "She forgot to refill her latanoprost.", "She got her latanoprost refill yesterday.",
    "She needs a CT scan per her neurologist.", "Foreign body was removed at the hospital.", "The patient quit latanoprost on her own.", "Plan: no change. Latanoprost at bedtime is working well.",
    "Cataract surgery was performed elsewhere without complications.", "Some doctors use bimatoprost instead of latanoprost.",
    "Foreign body removed Monday at work.", "He wants the foreign body removed.", "Replace the cap on the timolol.", "Replace your old bottle of timolol with a fresh one.",
    "Glaucoma evaluation today.", "New patient, glaucoma evaluation for high pressure.", "Cataract surgery was done in March without complications.",
    "YAG performed without complication right eye last fall.", "Never use contact lens solution instead of artificial tears.",
])
def test_more_talk_stays_quiet(said):
    assert lost(said) == set()


def _billed(code, description, *modifiers):
    return scribe._mock("").billing.model_copy(update={"procedures": [scribe.Code(code=code, description=description, modifiers=list(modifiers))]})


@pytest.mark.parametrize("code, name, said", [
    ("66984", "Cataract surgery", "Consent signed today for cataract surgery right eye."),
    ("66984", "Cataract surgery", "Cataract surgery right eye done yesterday, vision 20/40 today."),
    ("66984", "Cataract surgery", "Biometry done today for cataract surgery right eye."),
    ("66821", "YAG capsulotomy", "YAG capsulotomy right eye approved today by insurance."),
    ("67028", "Intravitreal injection", "Avastin right eye today cancelled because of the conjunctivitis."),
    ("67028", "Intravitreal injection", "Holding Eylea today right eye."),
])
def test_talk_papers_and_other_days_bill_no_procedure(code, name, said):
    assert [i["code"] for i in scribe_review.procedure_issues(_billed(code, name, "RT"), said)] == ["not_done_today"]


@pytest.mark.parametrize("said", ["Risks and benefits discussed, Eylea injected right eye today.", "Consent obtained and Avastin injected right eye today.", "Avastin right eye today.",
    "Preop Avastin injected right eye today for vitrectomy next week.", "Eylea injection right eye today as recommended.", "Eylea injection right eye today and return precautions discussed.", "Eylea injection right eye today with informed consent.",
    "Eylea right eye today and counseled on endophthalmitis signs.", "Vision dropped yesterday so Avastin injected right eye today.", "Eylea approved and given right eye today.", "Eylea injected right eye today since she cancelled last time."])
def test_a_treatment_done_today_is_not_questioned(said):
    assert not scribe_review.procedure_issues(_billed("67028", "Intravitreal injection", "RT"), said)


def test_an_order_without_its_heading_still_belongs_to_the_plan():
    """The web app files "Plan: cataract surgery right eye." without "Plan:": the earlier sentence about the other eye must not answer for it."""
    said, order = "Cataract surgery left eye went well. Plan: cataract surgery right eye.", lambda title, eye: scribe.Order(kind="procedure", title=title, eye=eye)
    for title in ("cataract surgery right eye", "Plan: cataract surgery right eye."):
        assert not scribe_review.order_issues([order(title, "OD")], said)
        assert [i["code"] for i in scribe_review.order_issues([order(title, "OS")], said)] == ["eye_mismatch"]


@pytest.mark.parametrize("said, title, kind, code", [
    ("Dense cataract right eye, she wants cataract surgery right eye. Assessment: cataract right eye. Plan: cataract surgery left eye.", "cataract surgery left eye", "procedure", "eye_mismatch"),
    ("She agrees to SLT in the right eye. Assessment: glaucoma. Plan: SLT left eye.", "SLT left eye", "procedure", "eye_mismatch"),
    ("I want an OCT macula of the right eye next visit. Assessment: edema. Plan: OCT macula left eye.", "OCT macula left eye", "imaging", "eye_mismatch"),
    ("OCT macula left eye was done earlier today. Plan: OCT macula left eye.", "OCT macula left eye", "imaging", "already_done"),
])
def test_a_line_of_the_plan_does_not_silence_an_earlier_request(said, title, kind, code):
    assert code in [i["code"] for i in scribe_review.order_issues([scribe.Order(kind=kind, title=title, eye="OS")], said)]


@pytest.mark.parametrize("stop", ["Come off timolol because of her asthma.", "She should come off the timolol.", "Quit the timolol, it makes the eyes red."])
def test_a_dose_does_not_hide_that_the_drug_is_stopped(stop):
    said = f"Assessment: glaucoma above target. Timolol twice a day both eyes. {stop} Start latanoprost at bedtime both eyes."
    asked = [m for _, f, m in coverage.unfiled(scribe._mock(""), said) if f == "medications[timolol]"]
    assert len(asked) == 1 and stop in asked[0] and "stopped" in asked[0]


@pytest.mark.parametrize("said, title, kind", [
    ("Retinal tear left eye, refer to retina today for the left eye. Assessment: retinal tear. Plan: refer to retina.", "refer to retina", "referral"),
    ("She needs OCT macula left eye. Assessment: macular edema. Plan: OCT macula.", "OCT macula", "imaging"),
])
def test_a_bare_line_of_the_plan_does_not_answer_for_the_eye_said_before(said, title, kind):
    assert "eye_mismatch" in [i["code"] for i in scribe_review.order_issues([scribe.Order(kind=kind, title=title, eye="OD")], said)]
