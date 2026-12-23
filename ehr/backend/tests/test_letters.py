"""Letters to other doctors, written from the signed note (app/letters.py, migration 039)."""
import json
import random
import threading
import uuid
from pathlib import Path

import pytest

from app import coverage, letters
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

VISITS = json.loads((Path(__file__).parent / "whole_visits.json").read_text())
CATARACT = "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, letter to primary care, return in 1 year."


@pytest.mark.parametrize("text, want", [
    ("good sugar control, letter to primary care, return in one year", ["primary care"]),
    ("A1c is nine, message to her primary care doctor.", ["primary care"]),
    ("Send a letter to the PCP.", ["primary care"]),
    ("Inform the P.C.P. of the A1c.", ["primary care"]),
    ("I will let her primary care doctor know.", ["primary care"]),
    ("Please send her primary care doctor a letter", ["primary care"]),
    ("Send findings to primary care physician Dr. Jones.", ["primary care"]),
    ("cc PCP", ["primary care"]),
    ("PCP letter.", ["primary care"]),
    ("Follow up with PCP, letter to PCP", ["primary care"]),
    ("Letter to PCP and endocrinologist.", ["primary care", "endocrinologist"]),
    ("Send note to referring doctor.", ["referring"]),
    ("Fax report to the referring optometrist.", ["referring"]),
    ("Letter to Dr. Lee.", ["dr. lee"]),
    ("Copy to Dr. Smith, letter to primary care.", ["dr. smith", "primary care"]),
    ("Write to her neurologist about the disc edema.", ["neurologist"]),
    ("Letter to Dr. John Smith.", ["dr. smith"]), ("Letter to Dr. J. Smith.", ["dr. smith"]), ("Letter to referring.", ["referring"]),
    ("Letters to PCP and referring OD.", ["primary care", "referring"]), ("Letter to both PCP and rheumatologist.", ["primary care", "rheumatologist"]),
    ("cc: Dr. Patel, Dr. Lee", ["dr. patel", "dr. lee"]), ("Report to Dr. Nguyen, rheumatology.", ["dr. nguyen"]),
    ("um and then let's send a letter to uh her primary care doctor", ["primary care"]), ("Send a letter to her doctor.", ["doctor"]),
    ("Letter to PCP. No letter needed for the optometrist.", ["primary care"]),
    ("Send letter to Dr. Lee, actually make that Dr. Kim.", ["dr. kim"]), ("Letter to endocrinologist, sorry, to primary care.", ["primary care"]),
    ("Discussed with the patient, will notify PCP.", ["primary care"]), ("Copy of OCT to PCP", ["primary care"]),
    # the sentence beside it is about something else
    *((t, ["primary care"]) for t in ("Letter to PCP. Return in May.", "Letter to PCP. Findings reviewed with patient. Return in 1 year.", "Letter to PCP. If vision drops call.", "Patient to see PCP. Notify PCP.",
        "Return in 1 year, sooner if flashes or floaters, letter to primary care.", "If vision drops call right away, letter to PCP.", "May need laser soon, letter to PCP.", "Return in May, letter to PCP.",
        "Letter to PCP when signed.", "Consider cataract surgery next year, letter to PCP.", "she has no retinopathy letter to PCP", "old hemorrhage left eye letter to PCP", "last a1c 9 letter to pcp",
        "letter to primary care return in may", "Patient has diabetes so letter to PCP.", "Does not need treatment today, letter to PCP.", "No letter was sent to PCP last visit. Letter to PCP today.",
        "No letter received from referring doctor. Letter to PCP.", "Letter to Dr. Patel, her PCP", "Letter to [PATIENT]'s PCP.", "I told the patient I will write to her PCP.", "Have the front desk fax the note to PCP.",
        "PCP to be notified of the findings.", "Primary care should get a letter.", "Make sure her primary care doctor gets a letter.", "Share findings with PCP.", "Keep PCP informed.", "Ltr to PCP", "Letter: PCP")),
    ("letter to dr lee recheck in june", ["dr. lee"]), ("Letter to dr ann lee.", ["dr. lee"]), ("Letter to PCP, cc endocrinologist.", ["primary care", "endocrinologist"]), ("Letter to doctors Smith and Jones", ["dr. smith", "dr. jones"]),
    ("Letter to Dr. Patel, the referring doctor.", ["referring"]), ("Letter to Dr. Lee. Sorry, Dr. Kim.", ["dr. kim"]), ("Letter to Dr. Lee. No, make that Dr. Kim.", ["dr. kim"]), ("Letter to Dr. Lee. Correction, letter to Dr. Kim.", ["dr. kim"]),
    ("Letter to the endocrinologist. No wait, to primary care.", ["primary care"]), ("The letter goes to Dr. Kim, not Dr. Lee.", ["dr. kim"]), ("I'm going to send a note to your doctor, okay?", ["doctor"])])
def test_wordings_that_ask_for_a_letter(text, want):
    assert [a["key"] for a in letters.asked(text) if not a["off"]] == want


@pytest.mark.parametrize("text", [
    "Follow up with primary care for blood pressure.", "Patient will tell her primary care doctor.", "Tell your PCP about the A1c.", "Refer to Dr. Lee.",
    "Send her to primary care.", "Refer to retina.", "No letter to primary care needed.", "Letter from primary care reviewed.", "Received letter from PCP.",
    "Letter to PCP already sent last visit.", "She was referred by Dr. Lee.", "Records from primary care requested", "Do not send letter to PCP.",
    "Continue drops per Dr. Lee.", "Return to Dr. Lee in 3 months.", "Send to retina, Dr. Shah.", "A1c per primary care note 9.", "Send to cornea specialist today",
    "Patient advised to inform her PCP.", "Instructed to tell her endocrinologist about the retinopathy.", "Have her tell her PCP.", "She'll let her PCP know.", "Patient knows to tell her PCP.",
    "Send today to Dr. Shah for retinal detachment.", "Send urgently to retina specialist.", "Send referral to endocrinologist for uncontrolled diabetes.", "Report to Dr. Lee immediately if flashes or floaters.",
    "We don't need to send a letter to the PCP.", "Letter to PCP, never mind.", "Letter to PCP, scratch that.", "Send letter to PCP, no wait, not needed.", "We sent a letter to her PCP in October.",
    "Her last eye doctor sent a letter to her PCP.", "Send prescription to Dr. Lee's pharmacy.", "Findings similar to Dr. Lee's exam.",
    "Patient to update her PCP", "last letter to PCP was in May", "No letters.",
    "Letter to primary care. Scratch that.", "Letter to PCP. Never mind.", "Patient does not want us to inform her PCP.", "She did not want a letter to her PCP.", "Did Dr. Lee send a letter to your primary care?",
    "Reads 5 letters on the chart.", "20/40 OD, missed one letter.", "Letter chart 20/20.", "Letter from Dr. Lee scanned."])
def test_wordings_that_do_not(text):
    assert letters.asked(text) == []


THIRD_REVIEW = {      # what is written ("?" = at most offered, "" = nothing)
    "dr. do": ["Letter to Dr. Do", "notify dr do about the pressure"],
    "dr. do,primary care": ["Copy to Dr. Do and PCP"],
    "primary care": ["Letter to PCP, no letter to the optometrist.", "No diabetic retinopathy, letter to PCP, no letter to endocrinologist.",
        "Letter to PCP, no neurology referral needed", "Letter to PCP, no cardiology referral needed.", "Letter to PCP, no Dr. Lee involvement.",
        "Reviewed findings with patient and will notify PCP.", "Discussed with her and will send a letter to PCP.",
        "Discussed blood sugar control with the patient and will send a letter to her PCP.", "Findings discussed with patient and will send report to PCP.",
        "Reassured patient and will send letter to PCP", "Letter to her primary care doctor Dr. Shah, not Dr. Lee.", "Send the letter to her new PCP, Dr. Shah.",
        "Patient reads no letters with the left eye. Letter to PCP.", "Letter to PCP, never mind the OCT.", "Make PCP aware", "Loop in the PCP", "Send PCP the OCT",
        "Send her PCP today's findings", "Give PCP an update", "Let the PCP's office know", "Letter to PCP. No surgery now.", "Letter to PCP. No change in drops.",
        "We will send a letter to PCP", "Will send letter to her PCP and also discussed sugar control", "Letter to PCP. Actually, return in 6 weeks.",
        "Letter to PCP. Make it a dilated exam next time.", "Patient counseled and will send letter to PCP", "Not needed: laser. Letter to PCP."],
    "dr. lee": ["Send letter to Dr. Lee, no letter to PCP needed.", "Letter to PCP, change that to Dr. Lee.", "Letter to PCP and Dr. Lee. No, just Dr. Lee.",
        "Letter to Dr. Lee Start timolol", "letter to dr lee observe"],
    "dr. hall": ["Letter to Dr. Hall, no primary care doctor on file"],
    "dr. patel": ["Spoke with the family and will update Dr. Patel."],
    "?": ["Patient stable will send letter to PCP", "She understands and will tell her PCP", "Patient understands and will let PCP know", "Letter to PCP next visit",
        "Letter to PCP can wait", "Letter to PCP on hold", "Letter to Dr. Lee, sorry, Li.", "Dr. Lee will send a letter to PCP", "Dr. Lee will notify PCP",
        "Retina will send a letter to PCP.", "Letter to PCP sent in March", "Letter to PCP sent 11/2", "Letter to PCP mailed 3/12", "Letter to PCP done",
        "Correction: our note to Dr. Hall in May should have said left eye.", "Contact PCP about the disc edema", "Call PCP about the disc edema", "Reach out to PCP",
        "I'll reach out to your PCP", "Coordinate with PCP about blood pressure"],
    "": ["We won't send a letter to PCP.", "I won't write to her PCP.", "Letter to PCP will not be sent.", "Letter to PCP isn't necessary.", "Letter to PCP won't be necessary.",
        "I don't think we need a letter to PCP.", "Don't bother sending a letter to PCP.", "Cancel the letter to PCP.", "Forget the letter to PCP.", "Disregard letter to PCP.",
        "Avoid sending letter to PCP.", "Letter to PCP. Actually, no letter.", "Letter to PCP. Actually don't send it.", "Letter to PCP, actually not needed.",
        "Letter to PCP, actually no.", "Letter to PCP. Strike that.", "Letter to PCP. On second thought, no.", "Letter to PCP. OCT today. Return 1 year. Cancel the letter.",
        "No letter to Dr. Lee, the patient declined.", "Do not send this letter.", "Please do not send the letter.", "Patient no longer wants a letter to primary care."],
    "dr. kim": ["The letter to primary care should go to Dr. Kim instead.", "Letter to PCP. No, wait, to Dr. Kim."],
    "dr. green": ["Letter to Dr. Brown, oops, Dr. Green.", "Letter to Dr. Brown, excuse me, Dr. Green.", "Letter to Dr. Brown, or rather Dr. Green.",
        "Letter to Dr. Brown, scratch that, Dr. Green."],
    "primary care,endocrinologist": ["Letter to PCP and also the endocrinologist.", "Letter to PCP and one to the endocrinologist.", "Letter to PCP plus endocrinologist",
        "Letter to PCP/endocrinologist"],
    "primary care,dr. shah": ["Letter to PCP. Also to Dr. Shah."],
    "dr. lee,dr. bob lee": ["Letter to Dr. Ann Lee and Dr. Bob Lee"],
}


@pytest.mark.parametrize("want", THIRD_REVIEW)
def test_whole_sentences_of_the_third_review(want):
    for text in THIRD_REVIEW[want]:
        found = letters.asked(text)
        assert all(a["off"] for a in found) if want == "?" else [(a["key"], a["off"]) for a in found] == [(k, False) for k in want.split(",") if k], text


def test_no_wording_stops_a_visit_from_being_signed():
    """`read` runs inside /sign: it must never raise. Do is a surname, and D.O. a degree."""
    words = " ".join(sum(THIRD_REVIEW.values(), [])).split() + ["Dr.", "Do", "do", "C.", "Pa", "Md", "\n", "[PATIENT]", "\u00e9", "O'", ",", "."]
    pick = random.Random(1)
    for _ in range(1500):
        s = " ".join(pick.choice(words) for _ in range(pick.randint(1, 25)))
        letters.read(s), letters.only_a_letter(s), letters.same_doctor(s, s[::-1])
    assert letters.same_doctor("Ann Do, D.O.", "Dr. Do") and letters.same_doctor("Ann Lee DO", "Dr. Lee")


@pytest.mark.parametrize("text", ["Letter to PCP if A1c is over 9.", "If pressure is still high next visit, letter to PCP.", "Consider letter to PCP next visit.", "Patient told to control her sugar and notify PCP.", "Letter to PCP was not sent last time, send it today."])
def test_a_condition_is_only_an_offer(text):
    assert [(a["key"], a["off"]) for a in letters.asked(text)] == [("primary care", True)]


@pytest.mark.parametrize("text, key", [("Patient to see PCP, will send letter.", "letter"), ("Letters to both of her doctors.", "letter"), ("Letter stating no diabetic retinopathy to PCP", "letter"), ("Letter to Dr. [PATIENT].", "letter"),
                                       ("Letter to the school.", "other letter"), ("Letter for the DMV.", "other letter"), ("Letter of medical necessity to insurance.", "other letter")])
def test_a_letter_nobody_understood_is_still_a_line(text, key):
    assert [(a["key"], a["off"]) for a in letters.asked(text)] == [(key, True)]


@pytest.mark.parametrize("a, b, want", [
    ("Dr. Ann Lee", "Dr. Lee", True), ("Dr. Ann Lee, MD", "ann lee", True), ("Dr. A. Lee", "Ann Lee MD", True), ("Dr. Ann Lee", "Dr. Ann Gomez", False), ("Dr. Lee", "Dr. Kathleen Smith", False),
    ("Dr. Ann Lee", "Dr. Bob Lee", False), (None, "Dr. Lee", False), ("Dr.", "Dr.", False), ("Ann Lee FNP", "Dr. Lee", True), ("Dr. Ann Lee - Vision Works", "Dr. Lee", True), ("Ann Lee Jr.", "Dr. Lee", True)])
def test_the_same_doctor(a, b, want):
    assert letters.same_doctor(a, b) is letters.same_doctor(b, a) is want


@pytest.mark.parametrize("title, want", [("Letter to primary care", True), ("Send letter to PCP and endocrinologist.", True), ("Notify PCP of findings", True), ("Copy of OCT to PCP", False), ("Letter to PCP with OCT report", False),
                                         ("Letter to PCP and order MRI brain", False), ("Refer to Dr. Lee, letter to PCP", False), ("MRI brain", False),
                                         ("Letter to primary care. MRI brain and orbits with contrast.", False), ("Notify Dr. Lee of cataract surgery and schedule biometry", False), ("Letter to Dr. Shah for vitrectomy evaluation", False),
                                         ("Letter to PCP with findings", True), ("Letter to PCP today", True), ("Letter to PCP re: A1c 9.2, hypertension", True), ("Letter to PCP re: carotid doppler, echocardiogram", False), ("Copy of fluorescein angiogram to Dr. Lee", False)])
def test_an_order_that_is_nothing_but_the_letter(title, want):
    assert letters.only_a_letter(title) is want


@pytest.mark.parametrize("title", ["A1c, letter to PCP", "A1c and blood pressure, copy to PCP", "Blood glucose and A1c with results to PCP", "Diabetic eye exam with letter to PCP", "Cataract exam both eyes and letter to Dr. Lee", "Letter to PCP, A1c"])
def test_a_test_named_beside_the_letter_stays_an_order(title):
    assert not letters.only_a_letter(title)


@pytest.mark.parametrize("text, want, refused", [
    ("Letter to Dr. Lee, retina.", [("dr. lee", "retina")], set()), ("Letter to Dr. Lee in rheumatology.", [("dr. lee", "rheumatology")], set()), ("Letter to Dr. Lee (rheumatology).", [("dr. lee", "rheumatology")], set()),
    ("Letter to Dr. Lee, retinal detachment repaired.", [("dr. lee", None)], set()), ("Send note to retina.", [("retina", None)], set()), ("Letter to retina and glaucoma.", [("retina", None), ("glaucoma", None)], set()), ("Letter to PCP and glaucoma follow-up in 3 months.", [("primary care", None)], set()), ("Letter to neuro-ophthalmology.", [("neuro-ophthalmology", None)], set()),
    ("Patient notes changes to retina.", [], set()), ("Send a letter to her PCP after all.", [("primary care", None)], set()), ("Letter to PCP later today.", [("primary care", None)], set()),
    ("The letter to primary care should have gone to Dr. Kim.", [("dr. kim", None)], {"primary care"}), ("The letter to primary care went to the wrong doctor, it should go to Dr. Kim.", [("dr. kim", None)], {"primary care"}),
    ("Letter to PCP, no other letters.", [("primary care", None)], set()), ("Letter to PCP. No other letters needed.", [("primary care", None)], set()), ("Letter to PCP, no further letters.", [("primary care", None)], set()),
    ("No further letters.", [], {"*"}), ("Cancel all letters.", [], {"*"}), ("Communicate results with primary care provider.", [("primary care", None)], set()), ("Findings to be communicated to PCP.", [("primary care", None)], set())])
def test_wordings_of_the_last_review(text, want, refused):
    got, no = letters.read(text)
    assert ([(a["key"], a["role"]) for a in got], no) == (want, refused) and not any(a["off"] for a in got)


@pytest.mark.parametrize("text", ["Letter to PCP should not be sent.", "Stop the letter to PCP.", "Withdraw the letter to PCP.", "Letter to PCP was a mistake.", "Letter to PCP was entered in error.", "The letter to PCP should not go out."])
def test_and_plain_ones_refuse_it(text):
    assert letters.read(text) == ([], {"primary care"})


@pytest.mark.parametrize("text", ["She has communicated with her PCP about blood pressure.", "Critical result communicated to Dr. Smith at 3 pm.", "Patient encouraged to communicate with PCP.", "Findings were communicated to Dr. Lee yesterday.",
                                  "Loses two letters to glaucoma.", "Update glaucoma OD to severe stage.", "Findings for cataract OD were entered under OS."])
def test_telling_somebody_is_no_letter(text):
    assert letters.asked(text) == []


CORRECTIONS = {"ask": [
    "Letter to PCP please.", "Also a letter to Dr. Kim.", "Please write a letter to cardiology.", "Letter to PCP and Dr. Kim.", "Letter to PCP.", "Letter to PCP after all.",
    "Letter to Dr. Kim too.",
], "hold": [
    "Should not be done.", "Don't forget the letter to PCP.", "Do not forget to send the letter to PCP.", "Send the letter to her new PCP, Dr. Shah.", "Stop timolol, letter to PCP.",
    "Letter to PCP, no other letters.", "Also send a letter to her primary care doctor about the new hemorrhage in the left eye.", "Copy the letter to Dr. Kim as well.",
    "Letter to PCP re: A1c 9.2.", "Notify PCP of findings.", "Send letter to Dr. Kim instead.", "Do not send the letter to PCP until the A1c is back.",
    "Do not send the letter until I have reviewed it.", "Do not send the letter to PCP yet.", "Hold the letter to PCP until the A1c is back.", "Do not fax the letter to PCP, mail it instead.",
    "Hold letter to PCP for now.", "No letter to PCP until after surgery.", "Letter to PCP should not go out until the A1c is back.", "Patient does not want her PCP to know.",
    "Patient does not want PCP involved.", "Patient does not want her PCP to see this.", "Patient does not want her PCP to have her records.", "Patient asked us not to involve her PCP.",
    "Dr. Lee is no longer her PCP.", "Patient has a new PCP, Dr. Kim.", "Patient changed PCP to Dr. Kim.", "Dr. Lee is no longer her doctor.", "Patient's new PCP is Dr. Kim.",
    "Patient objects to the letter to PCP.", "Patient changed her mind about the letter to PCP.", "Patient is against the letter to PCP.", "Patient does not want this shared with her PCP.",
    "PCP is Dr. Kim, not Dr. Lee.", "Letter to PCP. Do not send it yet.", "Patient withdrew consent to share with her PCP.", "Patient revoked permission to contact her PCP.",
    "Delay the letter to PCP.", "Send the letter to PCP only after the patient signs the release.", "The letter is not needed.", "Patient does not want her PCP informed.",
    "Do not cancel the letter to PCP.", "Do not hold the letter to PCP.", "Patient did not decline the letter to PCP.", "There is no letter to PCP in the plan, please add one.",
    "No letter to PCP has gone out, please send it.", "Do not send letter to PCP by fax.", "Do not send the letter to PCP without my signature.",
    "Do not send the letter to PCP to the old address.", "No letters except to PCP.", "Patient does not want us to discuss this with her PCP.", "Do not discuss this with her PCP.",
    "Keep this from her PCP.", "Patient transferred care from Dr. Lee to Dr. Kim.", "Patient now follows with Dr. Kim for primary care.", "Primary care is now with Dr. Kim.",
    "Patient is no longer with Dr. Lee.", "Do not send it.", "Do not send anything yet.", "Letter to PCP should be held.", "Letter to PCP held.", "Defer the letter to PCP.",
    "Discard the letter to PCP.", "Ignore the letter to PCP.", "Letter to PCP can be skipped.", "Letter to PCP pending labs.", "Send letter to PCP pending patient consent.",
    "Letter to PCP next month.", "I need to review the letter to PCP.", "Send nothing to PCP.", "Nothing to be sent to PCP.", "Patient does not want her doctor to know.",
    "PCP should be Dr. Kim.", "PCP: Dr. Kim.", "Patient now sees Dr. Kim for primary care.", "Patient switched to Dr. Kim.", "Dr. Lee has retired.", "No letter needed at the moment.",
    "Letter to PCP should not be sent.", "No letter needed.", "Patient declined the letter to PCP.", "The patient declined the letter.", "Cancel all letters.",
    "Patient told to follow up with PCP in 2 weeks, not 4 weeks.", "PCP told her to stop aspirin.", "Updated medication list per PCP: no metformin.",
    "Patient was told by Dr. Lee she has no glaucoma.", "Informed consent was obtained by Dr. Lee, not Dr. Kim.", "Patient was told to see her PCP for blood pressure, not cardiology.",
    "Cultures were not sent.", "Prescription was not sent.", "Do not send for MRI.", "Patient was instructed not to share eye drops.",
    "Cataract surgery with Dr. Lee is now scheduled for June, not May.", "PCP was informed by phone.", "Dr. Lee informed.", "The optic nerve was read by Dr. Lee as 0.6.",
    "Discussed with Dr. Lee, no change in plan.", "A1c was 7.2 per PCP, not 9.2.", "Follow-up is with Dr. Lee, not me.", "Refer to Dr. Kim instead of Dr. Lee.",
    "Timolol was stopped by her primary care doctor, not by us.", "Vision OS 20/40, missed 2 letters, not 20/40.", "Letter from PCP reviewed, no change.",
    "Patient declined referral to endocrinology.", "Do not send it out.", "Do not send this out yet.", "Do not send it at all.", "Do not send without my approval.", "Do not send my note.",
    "Patient does not want this sent.", "We will not send anything.", "It should not be sent.", "Do not send it today.", "Do not send it anymore.", "Do not send if she objects.",
    "Do not send any records.", "Do not share the diagnosis.", "Nothing should be sent out.", "Patient asked that nothing be sent.", "Cancel both letters.", "Cancel one of the letters.",
    "Only the letter to PCP.", "Neither PCP nor Dr. Kim should get a letter.", "Do not send the PCP letter to Dr. Kim.", "Dr. Kim does not need a letter, PCP does.",
    "Do not send letter to PCP today.", "No letter to PCP today.", "Do not send the letter to PCP now.", "Do not send the letter to PCP as written.", "Do not send the wrong letter to PCP.",
    "Do not send the letter to PCP, write another.", "Don't send a second letter to PCP.", "No letter to PCP? Please send.", "Letter to PCP?", "Remove the letter from the plan.",
    "She does not want Dr. Lee told.", "Send it to Dr. Shah rather than Dr. Lee.", "Patient does not want any letters sent.", "No correspondence with Dr. Lee please.",
    "Patient wants this visit kept confidential from her family doctor.", "Patient withdrew her consent.", "It must not go out.", "Do not release it.", "Hold off on sending.",
    "Replace Dr. Lee with Dr. Shah.", "Primary care is provided by Dr. Shah.", "Letter to the new PCP.", "No letter to her new PCP.", "No letter to PCP and Dr. Kim.",
    "This was dictated on the wrong patient.", "Do not give out any information about this visit.", "Patient requested a HIPAA restriction.", "Do not pass this on.",
    "Patient would like to keep this between us.", "Patient does not want this to get out.", "Patient opted out.", "Please do not finalize until I review.", "Draft only.",
    "This belongs to a different patient.", "Wrong visit.", "This whole visit was entered in error.", "It is no longer needed.", "Neither is needed.", "Remove item 3 from the plan.",
    "Nothing to cards please.", "Rheum does not need this.", "Do not mention her pregnancy.", "Do not include the HIV status.", "Not yet.", "Stop.", "Not Lee but Shah.",
    "Findings for glaucoma OD were entered under OS.", "Letter to PCP cancelled.", "Drop the one to Kim.", "Update glaucoma OD to severe stage.", "Family history of glaucoma in her mother.",
    "Return in 4 weeks, not 4 months.", "Assessment should read severe glaucoma OD.", "Stop latanoprost in the right eye.", "Return in 3 months, not 6.", "Kim does not need the OCT.",
    "Eye exam normal, no need to write to Kim.", "Follow-up with Shah, not Lee.", "Eye care is now with Kim.", "The assessment is not final.", "Assessment is wrong, will rewrite tomorrow.",
    "The OCT was from another patient.", "Eye exam above was dictated by mistake.", "Take HIV out of the assessment.", "Keep the glaucoma diagnosis between us.",
    "Her husband must not find out about the vision loss.", "Kim no longer follows her glaucoma.", "Not before the visual field is repeated.", "Assessment void.", "OS: stop.",
    "Primary open-angle glaucoma in both eyes, severe stage.", "Has a new primary.", "Not the OD.", "Not the VA.", "Drop retina.", "New primary.", "Has no primary.", "No cc primary.", "No cc.", "Drop the cc.", "Should not be cc.",
    "The correction is not done.", "Not primary.", "Has a new primary, White.",
], "refuse": [
    "No letter to PCP, the patient declined.", "Don't send a letter to Dr. Kim.", "No letter to PCP needed.", "No letter to PCP.", "Cancel the letter to PCP.", "Do not send the letter to PCP.",
    "Stop the letter to PCP.", "No letter to PCP please.", "Please cancel the letter to her primary care doctor.", "Don't send the letter to PCP.",
], "nothing": [
    "The pressure was 40, not 14.", "No injection was given.", "OS not OD.", "Epiretinal membrane OS is mild.", "Timolol OS twice a day, not once.", "Glaucoma OD is severe, not moderate.",
    "Timolol is twice a day, not once.", "IOP was 18 OD and 21 OS.", "The cataract is in the right eye.", "No injection was given.", "Cupping is 0.7, not 0.5.",
    "Right eye pressure was 18, not 28.", "No retinal detachment in the left eye.", "Injection was in the left eye, not the right.",
]}


@pytest.mark.parametrize("text, meant", [(t, k) for k, some in CORRECTIONS.items() for t in some])
def test_what_a_correction_does_to_a_waiting_letter(text, meant):
    """Unsure = held: a question to the physician is cheap, a letter to a doctor who was not to get it is not."""
    got = [letters._correction(s) for s in letters._sentences(text)]
    assert ("hold" if "hold" in got else next((g for g in got if g), "nothing")) == meant


def test_the_38_whole_visits_ask_for_exactly_two():
    assert [v["name"] for v in VISITS if letters.asked(coverage.physician_words(v["say"]))] == [v["name"] for v in VISITS if "primary care" in v["say"].lower()]
    assert sum("primary care" in v["say"].lower() for v in VISITS) == 2


# ---------- through the API ----------

def shown(c, h, eid, body):
    """What the signing window is told, and the fields it then sends."""
    r = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={
        "medications": body["medications"], "orders": body["orders"], "follow_up": body["follow_up"], **{k: body["findings"].get(k) for k in ("assessment_text", "plan_text")}})
    assert r.status_code == 200, r.text
    return r.json()["letters"]


def sign(c, h, eid, body, off=(), on=()):
    """As the signing window does it: what it showed, and what the physician left on, took off or put on."""
    seen = shown(c, h, eid, body)
    r = sign_confirming(c, h["provider"], eid, {**body, "letters": {"shown": [a["key"] for a in seen], "on": [a["key"] for a in seen if a["key"] not in off and (not a["off"] or a["key"] in on)]}})
    assert r.status_code == 200, r.text


def visit(c, h, text=CATARACT, off=(), patient=None):
    eid, pid, _, body = new_visit(c, h, text)
    if patient:
        assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json=patient).status_code == 200
    window = shown(c, h, eid, body)
    sign(c, h, eid, body, off)
    return eid, pid, window


def tasks(c, h, eid, role="frontdesk", kind="letter"):
    return [t for t in c.get("/tasks", headers=h[role]).json() if t["encounter_id"] == eid and t["kind"] == kind]


def of(c, h, eid):
    return c.get(f"/encounters/{eid}", headers=h["provider"]).json()["letters"]


def letter(c, h, lid):
    r = c.get(f"/letters/{lid}", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()


def send(c, h, lid, version, **kw):
    return c.post(f"/letters/{lid}/sent", headers=h["frontdesk"], json={"how": "mailed", "to_name": "Dr. Ann Lee", "to_contact": "1 Main St, Dallas", "version": version, **kw})


def text_of(x):
    return "\n".join(s["title"] + "\n" + "\n".join(s["lines"]) for s in x["content"]["sections"])


@pytest.mark.parametrize("v", [v for v in VISITS if "primary care" in v["say"].lower()], ids=lambda v: v["name"])
def test_both_whole_visits_end_with_a_finished_letter_and_one_task(env, h, v):
    c = env["client"]
    eid, pid, window = visit(c, h, v["say"])
    assert [a["key"] for a in window] == ["primary care"] and window[0]["name"] is None
    t, = tasks(c, h, eid)
    assert t["title"] == "Letter to primary care" and "primary care" in t["detail"] and "ask the patient" in t["detail"]
    x = letter(c, h, of(c, h, eid)[0]["letter_id"])
    note = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"][-1]["content"]["findings"]
    assert note["plan_text"] in text_of(x) and note["assessment_text"] in text_of(x)
    assert not c.get("/tasks", headers=h["provider"]).json() or not tasks(c, h, eid, "provider", "clinical")


def test_only_signed_words_and_the_clinic_and_patient_on_file(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, CATARACT, tech={"iop_od": 14, "iop_os": 15})
    sign(c, h, eid, body)
    x = letter(c, h, of(c, h, eid)[0]["letter_id"])
    e = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    note = e["notes"][-1]["content"]
    known = json.dumps(note, ensure_ascii=False) + "Eye pressure right eye left eye mmHg Lens"
    for s in x["content"]["sections"]:
        for line in s["lines"]:
            for w in line.replace(",", " ").replace(":", " ").replace(";", " ").split():
                assert w.strip(".") in known or w in ("Left", "Right"), (s["title"], w)
    assert x["content"]["patient"].startswith("Test Synth") and x["content"]["dob"] == "1960-01-01"
    assert "right eye 14 mmHg, left eye 15 mmHg" in text_of(x)
    assert "H25" not in text_of(x) and "920" not in text_of(x)              # no codes


def test_taken_off_writes_nothing(env, h):
    c = env["client"]
    eid, pid, window = visit(c, h, off=["primary care"])
    assert window and not of(c, h, eid) and not tasks(c, h, eid) and not tasks(c, h, eid, kind="referral")
    assert c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"][-1]["content"]["letters"] == []


def test_a_screen_that_shows_no_letters_still_gets_the_dictated_one_only(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, CATARACT)
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Dr. Ref Kim"})
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    assert [x["label"] for x in of(c, h, eid)] == ["primary care"]


def test_words_the_plan_lost_still_count_and_the_plan_wins(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, CATARACT)
    body["findings"]["plan_text"] = body["follow_up"] = "Monitor, return in 1 year."
    # the draft had it and the physician took it out: only offered. No quote: those words are not signed
    assert [(a["key"], a["off"], a["why"], a["said"]) for a in shown(c, h, eid, body)] == [("primary care", True, "dictation", None)]
    body["findings"]["plan_text"] = body["follow_up"] = "Monitor, letter to Dr. Li, return in 1 year."                      # a misheard name corrected
    assert [(a["key"], a["off"]) for a in shown(c, h, eid, body)] == [("dr. li", False), ("primary care", True)]
    for no in ("no letter to primary care", "no letters"):
        body["findings"]["plan_text"] = body["follow_up"] = f"Monitor, {no}, return in 1 year."
        assert shown(c, h, eid, body) == []


def test_a_letter_the_draft_lost_is_written_and_the_front_desk_sees_no_unsigned_words(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, CATARACT)
    owner_rows(env, "UPDATE notes SET content = jsonb_set(jsonb_set(content, '{findings,plan_text}', '\"Monitor, return in 1 year.\"'), '{follow_up}', '\"1 year\"') WHERE encounter_id = %s RETURNING 1", eid)
    body["findings"]["plan_text"], body["follow_up"] = "Monitor, return in 1 year.", "1 year"
    window, = shown(c, h, eid, body)
    assert (window["why"], window["off"], window["said"]) == ("dictation", False, None)
    sign(c, h, eid, body)
    assert tasks(c, h, eid)[0]["detail"].startswith("The physician asked for it when dictating the visit.")


def test_letters_that_changed_while_the_window_was_open(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, CATARACT)
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Dr. Ref Kim"})
    r = sign_confirming(c, h["provider"], eid, {**body, "letters": {"shown": ["primary care"], "on": ["primary care"]}})
    assert r.status_code == 409 and "letters for this note changed" in r.text


def test_an_amendment_can_ask_for_a_letter(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h, CATARACT.replace("letter to primary care, ", ""))
    amend = lambda: c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Also send a letter to her primary care doctor."}).status_code
    assert amend() == 201 and [t["title"] for t in tasks(c, h, eid)] == ["Letter to primary care"]
    assert amend() == 201 and len(tasks(c, h, eid)) == 1

def test_the_name_on_file_and_another_name_said(env, h):
    c = env["client"]
    file = {"primary_care_name": "Dr. Ann Lee", "primary_care_contact": "Fax 555-0101"}
    eid, pid, window = visit(c, h, patient=file)
    assert window[0]["name"] == "Dr. Ann Lee"
    assert tasks(c, h, eid)[0]["title"] == "Letter to primary care: Dr. Ann Lee"
    x = letter(c, h, of(c, h, eid)[0]["letter_id"])
    assert (x["to_name"], x["to_contact"]) == ("Dr. Ann Lee", "Fax 555-0101")
    eid, pid, window = visit(c, h, CATARACT.replace("primary care", "Dr. Lee"), patient=file)       # the same doctor, by name
    assert (window[0]["key"], window[0]["name"]) == ("primary care", "Dr. Ann Lee")
    eid, pid, window = visit(c, h, CATARACT.replace("primary care", "her primary care doctor Dr. Ann Gomez"), patient=file)
    assert (window[0]["key"], window[0]["name"]) == ("primary care", "Dr. Ann Gomez")
    x = letter(c, h, of(c, h, eid)[0]["letter_id"])
    assert (x["to_name"], x["to_contact"]) == ("Dr. Ann Gomez", None)                                # never the wrong doctor's address
    # the name on file changed while the letter waited: the new name comes with its own address, or none
    eid, pid, _ = visit(c, h, patient=file)
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"primary_care_name": "Dr. Zed", "primary_care_contact": None})
    x = letter(c, h, of(c, h, eid)[0]["letter_id"])
    assert (x["to_name"], x["to_contact"]) == ("Dr. Zed", None)


def test_a_corrected_letter_goes_where_the_first_one_went(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h, patient={"primary_care_name": "Dr. Ann Lee"})
    lid = of(c, h, eid)[0]["letter_id"]
    assert send(c, h, lid, letter(c, h, lid)["content"]["version"], to_name="Dr. New", to_contact="9 Elm St").status_code == 200
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Right eye."})
    x = letter(c, h, of(c, h, eid)[1]["letter_id"])
    assert (x["to_name"], x["to_contact"]) == ("Dr. New", "9 Elm St")


def test_a_new_referring_doctor_gets_one_letter_once(env, h):
    c = env["client"]
    plain = CATARACT.replace(", letter to primary care", "")
    eid, pid, window = visit(c, h, plain, patient={"referring_name": "Dr. Ref Kim"})
    assert [(a["key"], a["said"], a["name"]) for a in window] == [("referring", None, "Dr. Ref Kim")]
    assert tasks(c, h, eid)[0]["title"] == "Letter to the referring doctor: Dr. Ref Kim"

    def again():
        e2 = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
        note = c.post(f"/encounters/{e2}/process", headers=h["provider"], json={"transcript": plain}).json()
        return shown(c, h, e2, {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")})
    assert again() == []
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Dr. Other"})
    assert [a["name"] for a in again()] == ["Dr. Other"]
    # a window that did not come up shows nothing: the letter waits for the next visit. "Self" is nobody.
    e3, p3, _, body = new_visit(c, h, plain)
    c.patch(f"/patients/{p3}", headers=h["frontdesk"], json={"referring_name": "Dr. Ref Kim"})
    assert sign_confirming(c, h["provider"], e3, body).status_code == 200 and not of(c, h, e3)
    pid = p3
    assert [a["name"] for a in again()] == ["Dr. Ref Kim"]
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Self"})
    assert again() == []
    # taken off, or the plan says no: not offered again and again
    eid, pid, window = visit(c, h, plain, patient={"referring_name": "Dr. Ref Kim"}, off=["referring"])
    assert window and not of(c, h, eid) and again() == []
    assert visit(c, h, plain.replace("monitor", "monitor, no letter to the referring doctor"), patient={"referring_name": "Dr. Ref Kim"})[2] == []
    # one person who is both gets one letter
    assert len(visit(c, h, patient={"referring_name": "Dr. Ann Lee", "primary_care_name": "dr. ann lee"})[2]) == 1


def test_recorded_as_gone(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h)
    lid = of(c, h, eid)[0]["letter_id"]
    x, t = letter(c, h, lid), tasks(c, h, eid)[0]
    r = c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "done"})
    assert r.status_code == 409 and "open the letter" in r.text and tasks(c, h, eid)
    assert send(c, h, lid, x["content"]["version"], to_contact=" ").status_code == 422
    assert send(c, h, lid, x["content"]["version"], to_name=" ").status_code == 422
    assert send(c, h, lid, x["content"]["version"], how="e-mailed").status_code == 422
    assert send(c, h, lid, x["content"]["version"]).status_code == 200
    assert send(c, h, lid, x["content"]["version"]).status_code == 409
    assert not tasks(c, h, eid)
    done = owner_rows(env, "SELECT status, resolution FROM tasks WHERE task_id = %s", t["task_id"])[0]
    assert done == {"status": "done", "resolution": "Mailed: Dr. Ann Lee, 1 Main St, Dallas"}
    p = c.get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    p = p.get("patient", p)
    assert (p["primary_care_name"], p["primary_care_contact"]) == ("Dr. Ann Lee", "1 Main St, Dallas")      # next time it is on file
    assert of(c, h, eid)[0]["how"] == "mailed" and of(c, h, eid)[0]["to_name"] == "Dr. Ann Lee"
    log = owner_rows(env, "SELECT action FROM audit_logs WHERE table_name = 'letters' AND record_id = %s", lid)
    assert {"CREATE", "READ", "UPDATE"} <= {r["action"] for r in log}


def test_a_name_on_file_is_never_overwritten_from_a_letter(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h, patient={"primary_care_name": "Dr. Ann Lee"})
    lid = of(c, h, eid)[0]["letter_id"]
    assert send(c, h, lid, letter(c, h, lid)["content"]["version"], to_name="Dr. New").status_code == 200
    row, = owner_rows(env, "SELECT primary_care_name, primary_care_contact FROM patients WHERE patient_id = %s", pid)
    assert row == {"primary_care_name": "Dr. Ann Lee", "primary_care_contact": None}


def test_a_corrected_note(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h)
    lid = of(c, h, eid)[0]["letter_id"]
    old = letter(c, h, lid)["content"]["version"]
    amend = lambda text: c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": text})
    assert amend("The cataract is in the right eye.").status_code == 201
    r = send(c, h, lid, old)                                     # printed before the correction
    assert r.status_code == 409 and "print it again" in r.text
    x = letter(c, h, lid)
    assert "The cataract is in the right eye." in text_of(x) and len(tasks(c, h, eid)) == 1
    assert send(c, h, lid, x["content"]["version"]).status_code == 200
    # it has gone: a correction now needs a second letter, with the same address, and the first stays as it went
    amend("Vision is 20/25 in the left eye.")
    amend("And 20/20 in the right eye.")
    t, = tasks(c, h, eid)
    assert t["title"] == "Corrected letter to primary care: Dr. Ann Lee" and "send it the same way" in t["detail"]
    first, second = (letter(c, h, y["letter_id"]) for y in of(c, h, eid))
    assert "20/25" not in text_of(first) and first["content"] == x["content"]
    assert "20/25" in text_of(second) and "20/20" in text_of(second) and second["to_contact"] == "1 Main St, Dallas" and second["corrects_sent_on"]


def test_answers_about_billing_codes_stay_out(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h)
    lid = of(c, h, eid)[0]["letter_id"]
    before = letter(c, h, lid)["content"]
    owner_rows(env, "INSERT INTO notes (clinic_id, encounter_id, version, kind, content, created_by) SELECT clinic_id, encounter_id, version + 1, 'amendment', "
                    "'{\"text\": \"supported: 92014\", \"billing_codes\": [\"92014\"]}', created_by FROM notes WHERE encounter_id = %s AND kind = 'signed' RETURNING 1", eid)
    assert letter(c, h, lid)["content"] == before


def test_a_letter_that_cannot_go_reaches_the_physician(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h)
    lid, version = of(c, h, eid)[0]["letter_id"], None
    version = letter(c, h, lid)["content"]["version"]
    r = c.post(f"/tasks/{tasks(c, h, eid)[0]['task_id']}/done", headers=h["frontdesk"], json={"resolution": "patient has no primary care doctor", "outcome": "not-done"})
    assert r.status_code == 200
    t, = tasks(c, h, eid, "provider", "clinical")
    assert t["title"] == "Not done: Letter to primary care" and "no primary care doctor" in t["detail"]
    assert send(c, h, lid, version).status_code == 409


def test_a_letter_nobody_printed_is_on_the_physicians_list(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h)
    late = lambda: [t for t in c.get("/tasks/overlooked", headers=h["provider"]).json() if t["patient_id"] == pid and t["kind"] == "letter"]
    assert not late()
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '16 days' WHERE encounter_id = %s AND kind = 'letter' RETURNING 1", eid)
    assert len(late()) == 1


def test_correcting_and_sending_at_the_same_moment(env, h):
    """Whichever comes first: either the old print is refused, or a corrected letter is waiting. Never a letter that is out of date and nobody knows."""
    c = env["client"]
    for _ in range(8):
        eid, pid, _ = visit(c, h)
        lid = of(c, h, eid)[0]["letter_id"]
        version, got = letter(c, h, lid)["content"]["version"], {}
        go = threading.Barrier(2)

        def run(name, f):
            go.wait()
            got[name] = f().status_code
        both = [threading.Thread(target=run, args=a) for a in (("sent", lambda: send(c, h, lid, version)),
                                                               ("amend", lambda: c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Right eye."})))]
        [t.start() for t in both], [t.join() for t in both]
        assert got["amend"] == 201 and got["sent"] in (200, 409)
        rows = of(c, h, eid)
        assert len(rows) == (2 if got["sent"] == 200 else 1) and "Right eye." in text_of(letter(c, h, rows[-1]["letter_id"]))
        assert len(tasks(c, h, eid)) == 1


def test_a_wrong_treatment_taken_off_is_not_in_the_letter(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h, "Macula OD subretinal fluid. Injected faricimab OD today without complication. Assessment: wet AMD OD. Plan: letter to PCP, return 6 weeks.")
    lid = of(c, h, eid)[0]["letter_id"]
    assert "Treatment at this visit" in text_of(letter(c, h, lid))
    tid = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)[0]["treatment_id"]
    assert c.post(f"/treatments/{tid}/remove", headers=h["provider"], json={"reason": "not given"}).status_code == 200
    assert "Treatment at this visit" not in text_of(letter(c, h, lid))
    # the same after the letter had gone: the other doctor is told
    eid, pid, _ = visit(c, h, "Macula OD subretinal fluid. Injected faricimab OD today without complication. Assessment: wet AMD OD. Plan: letter to PCP, return 6 weeks.")
    lid = of(c, h, eid)[0]["letter_id"]
    assert send(c, h, lid, letter(c, h, lid)["content"]["version"]).status_code == 200
    tid = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)[0]["treatment_id"]
    assert c.post(f"/treatments/{tid}/remove", headers=h["provider"], json={"reason": "not given"}).status_code == 200
    assert [t["title"] for t in tasks(c, h, eid)] == ["Corrected letter to primary care: Dr. Ann Lee"]


def test_the_database_keeps_a_letter_that_has_gone(env, h):
    import psycopg
    c = env["client"]
    eid, pid, _ = visit(c, h)
    lid = of(c, h, eid)[0]["letter_id"]
    send(c, h, lid, letter(c, h, lid)["content"]["version"])
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "UPDATE letters SET to_name = 'x' WHERE letter_id = %s RETURNING 1", lid)
    assert c.get(f"/letters/{uuid.uuid4()}", headers=h["frontdesk"]).status_code == 404


def plan(text):
    return f"Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, {text}, return in 1 year."


def test_who_the_letter_is_for(env, h):
    c = env["client"]
    two = {"primary_care_name": "Dr. Ann Lee", "primary_care_contact": "Addr A", "referring_name": "Dr. Bob Lee", "referring_contact": "Addr B"}
    eid, pid, _, body = new_visit(c, h, plan("letter to Dr. Lee"))
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json=two)
    assert [(a["key"], a["name"]) for a in shown(c, h, eid, body)][0] == ("dr. lee", "Dr. Lee")                    # which of the two is not known: nobody's address
    sign(c, h, eid, body, off=("referring",))
    x = letter(c, h, of(c, h, eid)[0]["letter_id"])
    assert (x["to_name"], x["to_contact"]) == ("Dr. Lee", None)
    # the cardiologist Dr. Smith is not the primary care doctor Dr. Smith
    eid, pid, _, body = new_visit(c, h, plan("letter to Dr. Smith, her cardiologist"))
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"primary_care_name": "Dr. John Smith", "primary_care_contact": "Fax 555-0100"})
    assert [(a["key"], a["name"]) for a in shown(c, h, eid, body)] == [("dr. smith", "Dr. Smith")]
    # the referring doctor on file is corrected while the letter waits
    eid, pid, _, body = new_visit(c, h, plan("letter to the referring doctor"))
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Dr. Kim"})
    sign(c, h, eid, body)
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Dr. Ref Park", "referring_contact": "Addr B"})
    x = letter(c, h, of(c, h, eid)[0]["letter_id"])
    assert (x["to_name"], x["to_contact"]) == ("Dr. Ref Park", "Addr B")
    # "no letter to Dr. Kim" is about the doctor on file; a practice name is somebody
    eid, pid, _, body = new_visit(c, h, plan("no letter to Dr. Kim"))
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Dr. Ref Kim"})
    assert shown(c, h, eid, body) == []
    eid, pid, _, body = new_visit(c, h, plan("no drops"))
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"referring_name": "Family Eye Care"})
    assert [a["name"] for a in shown(c, h, eid, body)] == ["Family Eye Care"]


def test_a_letter_not_understood_and_one_that_is_not_for_a_doctor(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, plan("letters to both of her doctors"))
    assert [(a["key"], a["off"]) for a in shown(c, h, eid, body)] == [("letter", True)]
    sign(c, h, eid, body, on=("letter",))
    t, = tasks(c, h, eid)
    assert t["title"] == "Letter to another doctor" and "letters to both of her doctors" in t["detail"] and "No name on file" in t["detail"]
    eid, pid, _, body = new_visit(c, h, plan("letter to the school"))
    sign(c, h, eid, body, on=("other letter",))
    assert not of(c, h, eid)                                                                                     # the visit note is not written to a school, whatever is pressed


def test_an_order_beside_the_letter_is_never_lost(env, h):
    c = env["client"]
    for kind, title, kept in (("test", "Letter to primary care. MRI brain and orbits.", True), ("referral", "Letter to primary care", True), ("test", "Letter to primary care", False)):
        eid, pid, _, body = new_visit(c, h, CATARACT)
        body["orders"] = [{"kind": kind, "title": title, "eye": "NA"}]
        sign(c, h, eid, body)
        kinds = [t["kind"] for t in owner_rows(env, "SELECT kind FROM tasks WHERE encounter_id = %s ORDER BY kind", eid)]
        assert kinds == sorted(["letter"] + (["referral" if kind == "referral" else "order"] if kept else [])), title


LEE = {"primary_care_name": "Dr. Ann Lee", "primary_care_contact": "Fax 555-0101"}


def test_a_specialist_with_the_same_surname_never_gets_the_primary_care_address(env, h):
    c = env["client"]
    for said in ("letter to Dr. Lee, retina", "letter to Dr. Lee in rheumatology", "letter to PCP and Dr. Lee, her endocrinologist"):
        eid, _, window = visit(c, h, plan(said), patient=LEE)
        got = {x["recipient"]: x["to_contact"] for x in (letter(c, h, l["letter_id"]) for l in of(c, h, eid))}
        assert got == ({"primary care": "Fax 555-0101", "dr. lee": None} if "PCP" in said else {"dr. lee": None}), said
    eid, *_ = visit(c, h, CATARACT, patient=LEE)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Letter to Dr. Lee, retina."}).status_code == 201
    assert [(x["label"], x["task_status"]) for x in of(c, h, eid)] == [("primary care", "open"), ("Dr. Lee", "open")]


def test_a_correction_nobody_understood_holds_the_letter_and_the_front_desk_asks(env, h):
    c = env["client"]
    ASK, PCP = "Ask the physician first: ", "Letter to primary care: Dr. Ann Lee"
    amend = lambda text: c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": text}).status_code
    titles = lambda: sorted(t["title"] for t in tasks(c, h, eid))
    eid, *_ = visit(c, h, CATARACT, patient=LEE)
    assert amend("Patient does not want this shared with her PCP.") == amend("The letter is not needed.") == 201
    t, = tasks(c, h, eid)
    assert t["title"] == ASK + PCP and "The letter is not needed." in t["detail"]
    assert of(c, h, eid)[0]["ask"] and letter(c, h, t["letter_id"])["ask"]
    assert amend("Right eye pressure was 18, not 28.") == 201 and titles() == [ASK + PCP]                            # an ordinary correction lifts no hold
    assert amend("Letter to PCP after all.") == 201                                                                  # the physician decided
    assert titles() == [PCP] and not of(c, h, eid)[0]["ask"] and len(of(c, h, eid)) == 1
    assert amend("No letter to PCP needed.") == 201 and titles() == [] and amend("Right eye.") == 201 and titles() == []
    assert amend("Letter to PCP after all.") == 201 and titles() == [PCP]
    assert [x["task_status"] for x in of(c, h, eid)] == ["cancelled", "open"]

    eid, *_ = visit(c, h, CATARACT, patient=LEE)                                                                     # one that has gone: no second one behind the physician's back
    first = of(c, h, eid)[0]["letter_id"]
    assert send(c, h, first, letter(c, h, first)["content"]["version"]).status_code == 200
    CORRECTED = "Corrected letter to primary care: Dr. Ann Lee"
    assert amend("Do not send it again.") == 201 and titles() == [ASK + CORRECTED]
    t, = tasks(c, h, eid)                                                                                            # it was not to go: the next typo does not bring it back unasked
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"outcome": "not-done", "resolution": "The physician said no."}).status_code == 200
    assert amend("Right eye pressure was 18, not 28.") == 201 and titles() == [ASK + CORRECTED]
    assert amend("No letter to PCP.") == 201 and titles() == []
    assert amend("Letter to PCP after all.") == 201 and titles() == [CORRECTED]

    eid, *_ = visit(c, h, CATARACT.replace("letter to primary care, ", ""), patient=LEE)                               # and with no letter yet
    assert amend("Update glaucoma OD to severe stage.") == 201 and titles() == [] and amend("Letter to PCP Dr. Lee cancelled.") == 201 and all(x.startswith(ASK) for x in titles())

    for text in ("She now agrees to the letter to PCP.", "PCP should get it after all.", "Dr. Kim should have a copy too."):         # after all were taken back: nothing asked for is lost
        eid, *_ = visit(c, h, CATARACT, patient=LEE)
        assert amend("No letter to PCP, the patient declined.") == 201 and titles() == [] and amend(text) == 201 and len(titles()) == 1 and titles()[0].startswith(ASK), text

    eid, *_ = visit(c, h, plan("letter to Dr. Bob Lee"), patient=LEE)                                                # another Dr. Lee than the one on file
    assert amend("No letter to Dr. Bob Lee.") == 201 and titles() == [] and amend("Letter to Dr. Lee after all.") == 201 and titles() and all(x.startswith(ASK) for x in titles())
    for text in ("LETTER TO NP NOT NEEDED.", "LETTER TO PA CANCELLED.", "Letter to NP Jones Cancelled."):
        eid, *_ = visit(c, h, plan("letter to PCP and letter to her nurse practitioner"), patient=LEE)
        assert amend(text) == 201 and all(x.startswith(ASK) for x in titles()), text

    # the same words twice are no request: the odd letter the first one left behind makes no name known
    for asked, texts in (("letter to PCP and Dr. Kim", ("Letter to PCP and Dr. Kim cancelled.",) * 2), ("letter to PCP and Dr. Kim", ("Letter to Dr. Kim cancelled.", "Letter to PCP and Dr. Kim cancelled.")),
                         ("letter to PCP", ("Letter to Dr. Lee cancelled.",) * 2), ("letter to PCP", ("LETTER TO PCP AND NP SMITH CANCELLED.",) * 2)):
        for closed in (False, True):
            eid, *_ = visit(c, h, plan(asked), patient=LEE)
            assert amend(texts[0]) == 201
            for t in tasks(c, h, eid) if closed else []:
                if "cancelled" in t["title"].lower():
                    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"outcome": "not-done", "resolution": "no such doctor"}).status_code == 200
            assert amend(texts[1]) == 201 and ASK + PCP in titles() and all(x.startswith(ASK) for x in titles()), (texts, closed)
    eid, *_ = visit(c, h, plan("letter to PCP and Dr. Kim"), patient=LEE)                                            # a doctor of the signed note can still be asked for in plain words
    assert amend("Hold the letters.") == amend("Letter to Dr. Kim after all.") == 201 and titles() == [ASK + PCP, "Letter to Dr. Kim"]
    # an eye word that is also whom a letter of this visit is for
    for asked, text in (("letter to PCP and cornea", "Should be retina, not cornea."), ("letter to glaucoma", "Not glaucoma."), ("letter to PCP and the referring OD", "Not the OD."), ("letter to PCP and Dr. White", "Not White."), ("letter to PCP and Dr. Kim", "Drop both."),
                        ("letter to the retinal specialist", "Not retina."), ("letter to Dr. Kim, retina", "Should be glaucoma, not retina."), ("letter to her vitreoretinal surgeon", "Not retina."), ("letter to Dr. Kim in glaucoma clinic", "Not glaucoma.")):
        eid, *_ = visit(c, h, plan(asked), patient=LEE)
        assert titles() and amend(text) == 201 and all(x.startswith(ASK) for x in titles()), text
    eid, *_ = visit(c, h, plan("letter to PCP"), patient=LEE)
    assert amend("Glaucoma OD is severe, not moderate. Cornea OS is clear.") == 201 and titles() == [PCP]

    # whom it is for, how many, when, whether: all of it is asked, for every letter of the visit
    for text in ("No letter to Dr. Anne Lee.", "No letter to Dr. Bob Lee.", "No letter to her endocrinologist.", "Not Lee but Shah.", "Cancel both letters.", "Only the letter to PCP.", "Neither PCP nor Dr. Kim should get a letter.",
                 "Do not send the PCP letter to Dr. Kim.", "Do not send it out.", "Letter to PCP. No letter to PCP.", "Letter to PCP Dr. Shah.", "Letter to Dr. Anne Lee.", "Letter to her new PCP, Dr. Shah.", "No letter to PCP. Dr. Kim has retired."):
        eid, *_ = visit(c, h, plan("letter to PCP and Dr. Kim"), patient=LEE)
        assert amend(text) == 201 and {ASK + PCP, ASK + "Letter to Dr. Kim"} <= set(titles()) and all(x.startswith(ASK) for x in titles()), text
    eid, *_ = visit(c, h, plan("letter to PCP and Dr. Kim"), patient=LEE)                                            # the exact wordings touch only the one they name
    assert amend("No letter to Dr. Kim, the patient declined.") == 201 and titles() == [PCP]
    assert amend("Letter to cardiology too.") == amend("Glaucoma OD is severe, not moderate.") == 201 and titles() == ["Letter to cardiology", PCP]
    assert amend("Letter to nephrology if the A1c is abnormal.") == 201 and ASK + "Letter to nephrology" in titles()

    # the exact wordings count only when they are the whole correction, and only for a doctor who is known; two doctors with one surname are asked about
    for text in ("Letter to PCP. Not yet.", "Letter to PCP. Only if the A1c is above 9.", "No letter to PCP. Not until the A1c is back.", "Letter to Dr. Kim cancelled.", "Letter to Dr. Kim Cancelled.", "Letter to Dr. Lee deferred.", "Letter to PCP and Dr. Kim cancelled."):
        eid, *_ = visit(c, h, plan("letter to PCP and Dr. Kim"), patient=LEE)
        assert amend(text) == 201 and {ASK + PCP, ASK + "Letter to Dr. Kim"} <= set(titles()) and all(x.startswith(ASK) for x in titles()), text
    eid, *_ = visit(c, h, plan("letter to PCP and Dr. Bob Lee"), patient=LEE)
    assert titles() == ["Letter to Dr. Bob Lee", PCP] and amend("No letter to Dr. Lee.") == 201 and titles() == [ASK + "Letter to Dr. Bob Lee", ASK + PCP]
    eid, pid, _ = visit(c, h, CATARACT, patient=LEE)                                                                 # the primary care doctor changed after the letter had gone
    first = of(c, h, eid)[0]["letter_id"]
    assert send(c, h, first, letter(c, h, first)["content"]["version"]).status_code == 200
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"primary_care_name": "Dr. Maya Shah", "primary_care_contact": None})
    assert amend("Letter to PCP too.") == 201 and titles() == [ASK + CORRECTED, ASK + "Letter to primary care: Dr. Maya Shah"]


def test_amendments_after_a_letter_was_decided(env, h):
    c = env["client"]
    amend = lambda e, t: c.post(f"/encounters/{e}/amend", headers=h["provider"], json={"text": t}).status_code
    close = lambda t: c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "no doctor known", "outcome": "not-done"}).status_code
    go = lambda e: send(c, h, (x := of(c, h, e)[0]["letter_id"]), letter(c, h, x)["content"]["version"]).status_code
    # closed as not possible, then asked for again with a name
    eid, *_ = visit(c, h)
    assert close(tasks(c, h, eid)[0]) == 200 and amend(eid, "Please send the letter to primary care physician Dr. Gomez.") == 201
    assert [t["title"] for t in tasks(c, h, eid)] == ["Ask the physician first: Letter to primary care: Dr. Gomez"]
    # a corrected letter that never went does not stand in the way of the next correction
    eid, *_ = visit(c, h)
    assert go(eid) == 200 and amend(eid, "Right eye.") == 201 and close(tasks(c, h, eid)[0]) == 200 and amend(eid, "The pressure was 40, not 14.") == 201
    assert len(tasks(c, h, eid)) == 1
    # taken back: before it went it does not go, after it went the corrected one waits for an answer
    for gone in (False, True):
        eid, *_ = visit(c, h)
        assert not gone or go(eid) == 200
        assert amend(eid, "Do not send the letter to primary care, the patient declined.") == 201
        assert [t["title"][:24] for t in tasks(c, h, eid)] == (["Ask the physician first:"] if gone else [])
    file = {"primary_care_name": "Dr. Ann Lee", "primary_care_contact": "Addr A"}                                    # Dr. Lee is the primary care doctor on file
    eid, *_ = visit(c, h, patient=file)
    assert amend(eid, "No letter to Dr. Lee, the patient declined.") == 201 and tasks(c, h, eid) == []
    # the doctor was wrong: the new one has a letter, with nobody else's address, and both wait for an answer
    for text, title in (("Send the letter to her new PCP, Dr. Shah.", "Letter to primary care: Dr. Shah"), ("The letter should go to Dr. Kim instead.", "Letter to Dr. Kim"), ("The letter goes to Dr. Kim, not PCP.", "Letter to Dr. Kim")):
        eid, *_ = visit(c, h, patient=file)
        assert amend(eid, text) == 201
        got = {t["title"]: letter(c, h, t["letter_id"]) for t in tasks(c, h, eid)}
        assert set(got) == {"Ask the physician first: " + title, "Ask the physician first: Letter to primary care: Dr. Ann Lee"}, text
        x = got["Ask the physician first: " + title]
        assert x["to_contact"] is None and x["to_name"] in title, text


def test_a_correction_and_a_treatment_taken_off_at_the_same_moment(env, h):
    c = env["client"]
    for _ in range(4):
        eid, *_x = visit(c, h, "Macula OD subretinal fluid. Injected faricimab OD today without complication. Assessment: wet AMD OD. Plan: letter to PCP, return 6 weeks.")
        lid = of(c, h, eid)[0]["letter_id"]
        assert send(c, h, lid, letter(c, h, lid)["content"]["version"]).status_code == 200
        tid = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)[0]["treatment_id"]
        got, together = [], threading.Barrier(2)

        def run(url, body):
            together.wait()
            got.append(c.post(url, headers=h["provider"], json=body).status_code)
        both = [threading.Thread(target=run, args=a) for a in ((f"/treatments/{tid}/remove", {"reason": "not given"}), (f"/encounters/{eid}/amend", {"text": "No injection was given."}))]
        [t.start() for t in both]
        [t.join() for t in both]
        assert sorted(got) == [200, 201] and len(tasks(c, h, eid)) == 1


def test_an_address_on_file_is_never_erased(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h, patient={"primary_care_contact": "Fax 555-0199"})
    lid = of(c, h, eid)[0]["letter_id"]
    assert send(c, h, lid, letter(c, h, lid)["content"]["version"], how="given to the patient", to_contact=None).status_code == 200
    assert owner_rows(env, "SELECT primary_care_contact AS x FROM patients WHERE patient_id = %s", pid)[0]["x"] == "Fax 555-0199"
