"""app/left_out.py: something done to an eye today, or a drug with its own dosing, that is in no entry of the note and in no question.
The nets only ADD a question, never offer a code or a prescription for a name nobody knows, and stay quiet about what is no loss. All sentences are invented."""
import time

import pytest

from app import coverage, left_out, own_words, review_protocol, scribe, signing


def asked(text, ai=None):
    """{field: what is quoted} of every "not in the draft" question about a procedure, an order or a drug, whatever the offline draft made of the words."""
    ai = ai or scribe.structure(text, {})
    return {f: own_words.quoted(m) for _, f, m in coverage.unfiled(ai, text) if f.startswith(("procedures", "medications", "orders"))}


# ---------- the audit's examples: none of them raised anything ----------

@pytest.mark.parametrize("text, field, quote", [
    ("The foreign body was removed at the slit lamp with a needle and the rust ring with the burr.", "procedures[foreign body removal]",
     "The foreign body was removed at the slit lamp with a needle and the rust ring with the burr."),
    ("Assessment: glaucoma both eyes. I would normally add dorzolamide but because of the sulfa allergy we will add brimonidine twice a day both eyes.", "medications[brimonidine]",
     "I would normally add dorzolamide but because of the sulfa allergy we will add brimonidine twice a day both eyes."),
    ("Assessment, anterior uveitis left eye. Cyclopentolate twice a day left eye, labs, HLAB27, return in one week.", "medications[cyclopentolate]", "Cyclopentolate twice a day left eye, labs, HLAB27, return in one week."),
    ("Impression, acute angle closure right eye. Narrow angle, left eye, prednisolone, four times a day in the left eye for five days.", "medications[prednisolone acetate]",
     "Narrow angle, left eye, prednisolone, four times a day in the left eye for five days."),
    ("Wet macular degeneration left eye. Eilia given left eye today.", "procedures[treatment]", "Eilia given left eye today."),
    ("Retinal tear right eye, laizorectinopoxy performed right eye today, three rows around the tier.", "procedures[treatment]", "laizorectinopoxy performed right eye today"),
])
def test_the_audits_examples_are_asked_about(text, field, quote):
    got = asked(text)
    assert any(quote.rstrip(".") in q for q in got.get(field, [])), got
    assert "medications[dorzolamide]" not in got            # only thought about, and refused in the same breath


# ---------- 1. something was done ----------

@pytest.mark.parametrize("text", [
    "Chalazion right upper lid incised and drained today.", "Epilated four lashes left lower lid today without difficulty.", "I pulled out three lashes from the right lower lid.", "Amniotic membrane placed right eye today.",
    "Bandage contact lens placed right eye today.", "Corneal scraping done left eye today.", "Suture removed right eye today at 6 o'clock without difficulty.", "Sub-Tenon's Kenalog given right eye today.",
    "Bleb needling performed right eye with mitomycin, no complications.", "Cryotherapy to the retinal tear right eye done today.", "Left lower lid cyst opened and drained.", "We popped the blister on the right eye at the slit lamp.",
    "Diamox 500 mg given in the office.", "Zorblax implanted device inserted right eye today, tolerated well.", "Anterior chamber paracentesis right eye done today.", "Metal removed with a needle at the slit lamp. The rest of the anterior segment is normal.",
])
def test_what_was_done_is_asked_about(text):
    assert any(f.startswith("procedures") for f in asked(text)), text


@pytest.mark.parametrize("text", [
    # tests, papers, drops for the exam, talk
    "OCT macula done both eyes today.", "Dilated both eyes today without difficulty.", "Pressure check done today both eyes.", "Glasses prescription given today.", "Order for SLT left eye placed today.",
    "Samples of the drop given today.", "Refraction performed both eyes today.", "Gonioscopy performed both eyes today, open to ciliary body.", "Cyclopentolate given in the office both eyes.", "Dilating drops instilled both eyes today.",
    "Handout about lid hygiene given today.", "Schirmer test done both eyes today.", "Photos taken today both eyes.", "She tolerated the exam well today.", "Fluorescein applied both eyes.", "Contact lens removed from the right eye by the patient today.",
    # another day, somewhere else, not done, somebody else
    "Chalazion right upper lid drained last year.", "Cataract removed right eye in 2019.", "Foreign body removed at urgent care yesterday with a needle.", "The other clinic removed the suture right eye.", "Lashes epilated at the last visit.",
    "The suture will be removed today if loose.", "The foreign body could not be removed today.", "No injection given right eye today.", "Suture right eye not removed today.", "We can have the chalazion drained next week.", "She declined to have the lashes epilated today.",
    "Her son had a chalazion drained today.", "Conjunctiva right eye white, today injected.", "He is doing well today, right eye.", "She was treated for pink eye.", "Contact lenses placed on hold today both eyes.",
    "Tolerated well.", "Patient placed on the cancellation list today.", "Did the patient have the suture removed right eye today?",
])
def test_what_is_no_treatment_of_today_stays_quiet(text):
    assert not any(f.startswith("procedures") for f in asked(text)), asked(text)


def test_a_name_nobody_knows_can_be_neither_billed_nor_prescribed():
    """The field carries no name, so that the screen has no code for it (codeOf in web/lib/encounter/model.ts), and there is no prescription line."""
    for text in ("Eilia given left eye today.", "Assessment: AMD. Zorblaxin given right eye today, tolerated well."):
        ai = scribe.structure(text, {})
        items = [(f, m) for _, f, m in coverage.unfiled(ai, text) if "done today" in m]
        assert [f for f, _ in items] == ["procedures[treatment]"]
        assert "rx" not in own_words.extras(*items[0], text)


def bill(*codes):
    b = scribe.structure("", {}).billing
    b.procedures = list(codes)
    return b


def billed(code, description, *mods):
    return scribe.Code(code=code, description=description, modifiers=list(mods))


@pytest.mark.parametrize("text, codes, open_", [
    ("Wet AMD left eye. Eilia given left eye today.", [billed("67028", "Intravitreal injection", "LT")], False),                             # the misheard name is the injection that is billed for this eye
    ("Wet AMD left eye. Eilia given left eye today.", [billed("67028", "Intravitreal injection", "RT")], True),
    ("The foreign body right eye was removed at the slit lamp with a needle.", [billed("65222", "Removal of corneal foreign body with slit lamp", "RT")], False),
    ("Foreign body removed right eye today with a needle. Lashes epilated right lower lid today.", [billed("65222", "Removal of corneal foreign body with slit lamp", "RT")], True),      # one code does not answer for two treatments
    ("Avastin injected right eye today. Zorblax given left eye today.", [billed("67028", "Intravitreal injection", "RT")], True),
    ("Zorblax given both eyes today.", [billed("67028", "Intravitreal injection", "50")], False),
])
def test_a_code_answers_for_its_own_eye_and_treatment(text, codes, open_):
    got = left_out.treatments(text, [], bill(*codes), "", "", "", [])
    assert bool(got) == open_, got


# ---------- 2. a known drug with its own dosing ----------

@pytest.mark.parametrize("text, drug", [
    ("Assessment, iritis right eye. Plan, prednisolone acetate four times a day right eye, she has severe asthma, return in 4 days.", "prednisolone acetate"),
    ("Assessment: ulcer right eye. Plan: moxifloxacin every hour right eye. Fortified vancomycin every hour right eye. Return tomorrow.", "vancomycin"),
    ("Assessment: ulcer right eye. Plan: switch from moxifloxacin four times a day right eye to fortified vancomycin every hour right eye.", "vancomycin"),
    ("Impression: iritis. Pred forte q1h OD. Cyclogyl TID OD. See me Friday.", "cyclopentolate"),
    ("Assessment: glaucoma. Because the pressure is up we will start brimonidine three times a day left eye.", "brimonidine"),
    ("Assessment: cystoid macular edema right eye. Plan: ketorolac and prednisolone four times a day right eye, OCT in 6 weeks.", "ketorolac"),
    ("Assessment: dry eye. Since tears did not help we will add Restasis twice a day both eyes.", "cyclosporine"),
])
def test_a_drug_with_its_own_dosing_is_asked_about(text, drug):
    ai = scribe.structure(text, {})
    ai.medications = []
    assert f"medications[{drug}]" in asked(text, ai)


@pytest.mark.parametrize("text", [
    "Assessment: glaucoma both eyes, stable. Latanoprost at bedtime both eyes.", "Assessment: glaucoma. Timolol twice a day was too much for her asthma.", "Plan: latanoprost. DC timolol BID OU.", "Assessment: glaucoma. Her brother takes timolol twice a day.",
    "Letter from Dr. Lee, plan, latanoprost at bedtime both eyes. Return in 6 weeks.", "The ER doctor wrote, impression, corneal ulcer, plan, moxifloxacin every hour. Today cornea clear.", "Assessment: glaucoma. She declined timolol twice a day.",
    "Assessment: glaucoma. If the pressure is up we would add timolol twice a day.", "Assessment: glaucoma. Timolol twice a day both eyes was the other choice.", "Medications: latanoprost at bedtime. Timolol twice a day.",
])
def test_a_drug_that_is_no_instruction_stays_quiet(text):
    ai = scribe.structure(text, {})
    ai.medications = []
    assert not left_out.drugs(text, "", "", []), asked(text, ai)


# ---------- what the first separate reviewer found (2026-12-23) ----------

@pytest.mark.parametrize("text", [
    "The stitch from the May surgery was removed today, left eye.", "Consent obtained and lesion excised left lower lid today.", "Because she could not stop rubbing the lashes were epilated today, right eye.",
    "As she did not improve on drops the epithelium was scraped today right eye.", "IPL treatment number 3 completed today, both sides.", "Dysport today, 60 units, both sides.", "Since tears do not help we placed plugs today in both lower lids.",
    # an office treatment with its eye needs no "today"
    "Subtenon Kenalog 40 mg given superotemporally OD.", "EDTA chelation right eye performed for band keratopathy.", "Glue applied to the corneal perforation left eye with a bandage lens on top.", "Lid laceration repaired left upper lid with 6-0 plain gut in the office.",
])
def test_reviewer_treatments_that_were_silent(text):
    assert any(f.startswith("procedures") for f in asked(text)), text


def test_a_lost_referral_in_the_same_sentence_does_not_hide_the_treatment():
    text = "Corneal scraping done left eye today, refer to cornea."
    ai = scribe.structure(text, {})
    ai.orders = []
    assert {"procedures[treatment]", "orders[referral]"} <= set(asked(text, ai)), asked(text, ai)


@pytest.mark.parametrize("text", [
    "Patient was given an Amsler grid today for the left eye.", "The emergency room irrigated the left eye for thirty minutes.", "The right eye was patched for the test today.", "Two cataract surgeries done, both eyes without complications.",
    "Syringe delivered to the office today, for next week, left eye.", "A new bottle given to her today, both eyes.", "Tear film breakup done today, 4 seconds both eyes.", "She learned insertion today and removed the right lens without difficulty.",
])
def test_reviewer_what_is_no_treatment(text):
    assert not any(f.startswith("procedures") for f in asked(text)), asked(text)


@pytest.mark.parametrize("text, codes, open_", [
    ("Foreign body right eye removed today with a needle. Amniotic membrane placed right eye today.", [billed("65222", "Removal of corneal foreign body with slit lamp", "RT")], True),     # a second treatment beside a used code
    ("Both sutures left eye removed today.", [billed("15851", "Suture removal", "LT")], False),                                                 # two sutures, one eye
])
def test_reviewer_codes(text, codes, open_):
    assert bool(left_out.treatments(text, [], bill(*codes), "", "", "", [])) == open_


def test_a_billed_test_is_no_forgotten_treatment():
    b = bill()
    b.diagnostics = [billed("76514", "Corneal pachymetry", "50")]
    assert not left_out.treatments("Corneal pachymetry done both eyes today.", [], b, "", "", "", [])


@pytest.mark.parametrize("text, drug", [
    ("Assessment, iritis right eye, no hypopyon, prednisolone acetate four times a day right eye, return in one week.", "prednisolone acetate"),          # "no" belongs to the part in front
    ("Assessment, corneal abrasion left eye, no patch, polytrim four times a day left eye for five days, return as needed.", "polymyxin-trimethoprim"),
    ("Assessment: steroid response. Since the pressure is 32, combigan twice a day left eye.", "brimonidine-timolol"), ("Corneal ulcer right eye. Moxifloxacin every hour right eye. Return tomorrow.", "moxifloxacin"),
    ("Assessment: glaucoma. Let's put her on Rocklatan at bedtime both eyes.", "netarsudil-latanoprost"), ("Assessment: retinal vasculitis. Mycophenolate one gram twice a day.", "mycophenolate"),
    ("Plan: gentamicin fortified every hour alternating with vancomycin fortified every hour, left eye.", "vancomycin"),
])
def test_reviewer_drugs_that_were_silent(text, drug):
    ai = scribe.structure(text, {})
    ai.medications = []
    assert f"medications[{drug}]" in asked(text, ai), asked(text, ai)


@pytest.mark.parametrize("text", [
    "Assessment: ocular hypertension. Doing well with timolol once a day.", "Her care plan at the nursing home lists artificial tears four times a day.", "My impression last time was iritis. She took prednisolone four times a day right eye. Today quiet.",
    "Insurance plan changed, latanoprost at bedtime is no longer covered.", "Assessment: glaucoma. Good adherence, latanoprost nightly, brimonidine three times a day.", "Assessment: conjunctivitis. A week of ofloxacin four times a day made no difference.",
    "Assessment: dry eye. Restasis twice a day versus Xiidra twice a day, she wants to read about both.", "Assessment: herpetic scar. Prophylaxis with acyclovir 400 mg twice a day was offered.", "Assessment: neuritis. IV steroids then prednisone 60 mg daily were given at the hospital.",
    "Impression from the referring optometrist was uveitis, prednisolone four times a day right eye.",
])
def test_reviewer_drugs_that_are_no_instruction(text):
    assert not left_out.drugs(text, "", "", []), text


def test_a_drug_for_later_that_stands_in_the_plan_is_not_asked_about():
    text = "Assessment: erosion right eye. Muro ointment at bedtime later when it is healed."
    assert left_out.drugs(text, "", "", []) and not left_out.drugs(text, "", "", [], "Muro ointment later.")


# ---------- what the second separate reviewer found (2026-12-23) ----------
SHOT = "Intravitreal injection of a pharmacologic agent"


@pytest.mark.parametrize("text, codes, open_", [
    # both eyes on two lines of the bill
    ("Eylea injected both eyes today, tolerated well.", [billed("67028", SHOT, "RT"), billed("67028", SHOT, "LT")], False), ("Eylea injected both eyes today.", [billed("67028", SHOT, "RT")], True),
    ("Vabismo given both eyes today.", [billed("67028", SHOT, "RT"), billed("67028", SHOT, "LT")], False), ("Vabismo given both eyes today.", [billed("67028", SHOT, "RT")], True),
    ("Punctal plugs placed both lower lids today.", [billed("68761", "Closure of the lacrimal punctum; by plug, each", "E2"), billed("68761", "Closure of the lacrimal punctum; by plug, each", "E4")], False),
    # a laser that is billed does not answer for a misheard injection beside it
    ("PRP left eye today, 1200 spots. Eilia given left eye today.", [billed("67228", "Panretinal photocoagulation", "LT")], True), ("Laser for the capsule left eye. Loosentis given left eye today.", [billed("66821", "YAG capsulotomy", "LT")], True),
    ("Laizorectinopoxy performed right eye today.", [billed("67145", "Prophylaxis of retinal detachment", "RT")], False),
    # the code's official words name it differently
    ("PDT done left eye today.", [billed("67221", "Destruction of localized lesion of choroid; photodynamic therapy", "LT")], False), ("Pneumatic retinopexy done right eye today.", [billed("67110", "Repair of retinal detachment by injection of air or other gas", "RT")], False),
    ("Abscess left upper lid drained today.", [billed("67700", "Blepharotomy, drainage of abscess, eyelid", "E1")], False), ("Papilloma left lower lid shaved off today.", [billed("67840", "Excision of lesion of eyelid", "E2")], False),
    ("Canthotomy performed left eye today.", [billed("67715", "Canthotomy", "LT")], False),                                                     # a code this file does not know, for this eye
    # the steps of an injection or a laser are no second treatment
    ("Eylea injected right eye today, a cotton tip was placed, the eye was rinsed with saline, tolerated well.", [billed("67028", SHOT, "RT")], False), ("SLT performed right eye today, alphagan was given before and after.", [billed("65855", "Laser trabeculoplasty", "RT")], False),
    ("Eylea injected right eye today. The foreign body left eye was removed today.", [billed("67028", SHOT, "RT")], True),
])
def test_second_reviewer_codes(text, codes, open_):
    assert bool(left_out.treatments(text, [], bill(*codes), "", "", "", [])) == open_


@pytest.mark.parametrize("text, plan, open_", [
    ("One suture removed right eye today.", "Suture removal right eye.", False), ("Bandage contact lens placed right eye today.", "Bandage lens right eye.", False), ("Prokera placed left eye today.", "Prokera left eye.", False), ("BCL placed right eye today.", "Bandage lens OD.", False),
    ("Eilia given left eye today.", "Eylea given left eye today.", False),                                                                     # the physician corrected the misheard name
    # none of these says that it was done
    ("Suture removed right eye today.", "Suture removal right eye in 2 weeks.", True), ("Suture removed right eye today.", "Return for suture removal right eye.", True), ("Suture removed right eye today.", "Remove remaining sutures right eye.", True),
    ("Foreign body removed right eye today.", "Foreign body precautions right eye.", True), ("Eilia given left eye today.", "Eylea right eye done today.", True), ("Bandage lens placed right eye today.", "Remove bandage lens next week.", True),
    ("Eylea given left eye today.", "Eylea left eye.", True),                                                                                   # this one has a code and a treatment history: an order or done?
])
def test_second_reviewer_other_words_in_the_plan(text, plan, open_):
    assert bool(left_out.treatments(text, [], bill(), "", plan, "", [])) == open_


@pytest.mark.parametrize("text", [
    "After consent and betadine prep Vabismo was given right eye today.", "After consent a shave biopsy of the left lower lid lesion was performed today.", "After discussion of risks and benefits Eilia was given left eye today.", "Vabismo was given in the right eye.",
    "Vabismo 6 mg OD today.", "SLT right eye 360 degrees, 98 shots.", "LipiFlow both eyes today.", "Cross linking right eye today.", "iDose placed left eye in the office.", "Amniotic membrane was placed on the left eye.", "I took the broken suture out today.",
    "We performed cross-linking in the left eye.", "The eye was irrigated with a liter of saline until the pH was 7.",
])
def test_second_reviewer_treatments_that_were_silent(text):
    assert left_out.treatments(text, [], bill(), "", "", "", [])


@pytest.mark.parametrize("text", [
    "Bandage lens placed left eye today. Never mind, we did not do it.", "We cut the timolol today.", "We cut back on the prednisolone today, both eyes.", "Pinhole placed over the left eye today.", "A plus one lens was placed in front of the right eye today.",
    "Rigid lenses removed today for topography.", "Prior auth for Eylea completed today.", "InflammaDry performed today both eyes.", "New lenses inserted today, both eyes.", "If the pressure rises LPI is done today left eye.", "Ocular surface staining done today, both eyes grade 2.",
])
def test_second_reviewer_what_is_no_treatment(text):
    assert not left_out.treatments(text, [], bill(), "", "", "", [])


def test_a_corrected_eye_stands_in_the_question():
    (_, _, message), = left_out.treatments("Eilia given left eye today. Sorry, right eye.", [], bill(), "", "", "", [])
    assert '"Eilia given left eye today. Sorry, right eye."' in message


@pytest.mark.parametrize("dictated, filed", [
    ("Augmentin 875 mg twice a day for ten days", "amoxicillin/clavulanate 875 mg"), ("Bactrim DS twice a day for two weeks", "sulfamethoxazole-trimethoprim DS"), ("Muro 128 four times a day both eyes", "sodium chloride hypertonicity ointment 5%"),
    ("Cosopt twice a day both eyes", "dorzolamide/timolol"), ("Combigan twice a day both eyes", "timolol-brimonidine"), ("Maxitrol four times a day right eye", "neomycin/polymyxin B/dexamethasone"),
])
def test_a_drug_filed_under_its_other_name_is_not_asked_about(dictated, filed):
    assert left_out.drugs(f"Assessment: see above. Plan: {dictated}.", "", "", []) and not left_out.drugs(f"Assessment: see above. Plan: {dictated}.", filed, "", [])


# ---------- answering it ----------

def review(text, ai, final, orders=(), meds=()):
    got = signing.review_submission(ai, final, text, {}, [], medications=list(meds), orders=list(orders), billing=ai.billing, follow_up=ai.follow_up)
    return {i["field"] for i in got["open_items"]}


def test_the_question_ends_when_the_note_holds_the_words():
    text = "Retinal tear right eye. Laizorectinopoxy performed right eye today, three rows around the tier."
    ai = scribe.structure(text, {})
    ai.review = scribe.review(ai, text, {})
    field, final = "procedures[treatment]", ai.findings
    assert field in review(text, ai, final)
    assert field in review(text, ai, final.model_copy(update={"plan_text": "Return in 1 week."})), "no other edit answers it"
    words = "Laizorectinopoxy performed right eye today, three rows around the tier."
    assert field not in review(text, ai, final.model_copy(update={"plan_text": words}))
    assert field not in review(text, ai, final, orders=[scribe.Order(kind="procedure", title=words.rstrip("."), eye="OD")])


def test_the_drug_question_ends_with_the_prescription():
    text = "Assessment: glaucoma both eyes. I would normally add dorzolamide but because of the sulfa allergy we will add brimonidine twice a day both eyes."
    ai = scribe.structure(text, {})
    ai.review = scribe.review(ai, text, {})
    assert "medications[brimonidine]" in review(text, ai, ai.findings)
    assert "medications[brimonidine]" not in review(text, ai, ai.findings, meds=[scribe.MedDraft(name="brimonidine", eye="OU", sig="twice a day")])


def test_one_sentence_is_asked_about_once():
    """The nets come last: what any other question quotes is not asked about again."""
    for text in ("Eylea given right eye today without difficulty.", "YAG capsulotomy performed right eye today without complication.", "Punctal plugs placed both lower lids without problems.", "Foreign body removed from right cornea without incident today."):
        assert "procedures[treatment]" not in asked(text) and len(asked(text)) == 1, asked(text)


def test_long_and_odd_input_is_quick():
    for text in ("Eylea given right eye today 1, " * 1200, "prednisolone four times a day, " * 1300, "we removed, " * 3300, "with " * 8000 + "needle removed", "given " * 6600, "plan, prednisolone acetate four times a day right eye. " * 700):
        t0 = time.perf_counter()
        left_out.questions(text, [], bill(), "", "", "", "", [])
        assert time.perf_counter() - t0 < 6, text[:30]


def test_the_review_shows_it_as_an_open_question():
    text = "Wet macular degeneration left eye. Eilia given left eye today. Assessment: wet AMD left eye."
    ai = scribe.structure(text, {})
    ai.review = scribe.review(ai, text, {})
    got = review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=None, ai=ai, masked=text, on_file={}, findings=ai.findings, billing=ai.billing, orders=ai.orders,
                                   medications=ai.medications, follow_up=ai.follow_up, stops=[], acks=[])["open"]
    item = next(i for i in got if i["field"] == "procedures[treatment]")
    assert "Eilia given left eye today." in item["message"] and not item.get("rx")
