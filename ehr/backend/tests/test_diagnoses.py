"""Every drafted diagnosis is compared with the physician's own words (app/diagnoses.py). Synthetic sentences."""
import pytest

from app import diagnoses, scribe, signing


def d(code, text, eye):
    return scribe.Diagnosis(code=code, description=text, eye=eye)


def WET(e):
    return d({"OD": "H35.3211", "OS": "H35.3221", "OU": "H35.3231"}[e], "Exudative AMD with active CNV", e)


def CAT(e):
    return d({"OD": "H25.11", "OS": "H25.12", "OU": "H25.13"}[e], "Age-related nuclear cataract", e)


def GL(e):
    return d({"OD": "H40.1110", "OS": "H40.1120", "OU": "H40.1130"}[e], "POAG", e)


DRY = d("H04.123", "Dry eye syndrome", "OU")
T2 = d("E11.9", "Type 2 diabetes without complications", "NA")
NP = d("E11.3291", "Type 2 diabetes mellitus with mild nonproliferative diabetic retinopathy without macular edema, right eye", "OD")
NPE = d("E11.3211", "Type 2 diabetes mellitus with mild nonproliferative diabetic retinopathy with macular edema, right eye", "OD")
PDR = d("E11.3592", "Type 2 diabetes with proliferative diabetic retinopathy without macular edema, left eye", "OS")
SUS = d("H40.003", "Preglaucoma, unspecified, bilateral", "OU")
CONJ = d("H10.33", "Unspecified acute conjunctivitis, bilateral", "OU")
PVD = d("H43.812", "Vitreous degeneration, left eye", "OS")
ERM = d("H35.371", "Puckering of macula, right eye", "OD")
QUIET = [(WET("OD"), "Wet AMD OD, active."),
         (WET("OD"), "Assessment: neovascular AMD right eye. Injected Eylea OD."),
         (WET("OS"), "Wet AMD left eye appears stable."),
         (WET("OS"), "Findings: subretinal fluid OS. Wet macular degeneration left eye, possibly some new fluid."),
         (CAT("OU"), "Cataract OD 2+, OS 3+."),
         (CAT("OS"), "Lens 3+ NS OS."),
         (CAT("OS"), "Cataract right eye, sorry, left eye."),
         (CAT("OS"), "Cataract right eye. Sorry, left eye."),
         (GL("OU"), "Glaucoma both eyes, no progression. Continue latanoprost."),
         (GL("OU"), "No change in his glaucoma, both eyes."),
         (DRY, "Dry eyes, both. Artificial tears."),
         (T2, "Type 2 diabetes, no diabetic retinopathy."),
         (NP, "Mild NPDR right eye, no macular edema."),
         (NPE, "Mild NPDR with DME right eye."),
         (PDR, "PDR left eye, no DME."),
         (SUS, "Glaucoma suspect both eyes."),
         (CONJ, "Viral conjunctivitis both eyes."),
         (PVD, "New PVD left eye, no tears."),
         (ERM, "Mild ERM right eye."),
         (CAT("OS"), "Visually significant cataract OS. Will schedule cataract surgery."),
         (GL("OS"), "Mother has glaucoma. Glaucoma OS, IOP 24."),
         (CAT("OU"), "2+ nuclear sclerosis in both eyes."),
         (WET("OD"), "Wet AMD OD. Cataract OS."),
         (CAT("OD"), "Physician: Cataract right eye.\nPatient: Could it be glaucoma?"),
         (GL("OD"), "POAG OD, severe. OS normal."),
         (CAT("OD"), "In the right eye there is a dense cataract."),
         (d("H16.001", "Unspecified corneal ulcer, right eye", "OD"), "Corneal ulcer right eye."),
         (d("H52.13", "Myopia, bilateral", "OU"), "Myopia both eyes."),
         (T2, "Diabetic for ten years, A1c 7."),
         (DRY, "Eyes are dry on both sides."),
         (d("H34.8310", "Tributary (branch) retinal vein occlusion, right eye, with macular edema", "OD"), "BRVO right eye with macular edema."),
         (d("H20.011", "Primary iridocyclitis, right eye", "OD"), "Acute iritis right eye."),
         (d("H00.011", "Hordeolum externum right upper eyelid", "OD"), "Stye right upper lid."),
         (d("Z96.1", "Presence of intraocular lens", "OU"), "Pseudophakia both eyes."),
         (d("H53.2", "Diplopia", "NA"), "Double vision for a week.")]
ASK = [(WET("OD"), "Possible wet AMD OD."),
         (WET("OD"), "Assessment: rule out wet AMD OD."),
         (WET("OD"), "Assessment: wet AMD OD?"),
         (GL("OS"), "No glaucoma OS."),
         (GL("OU"), "Family history of glaucoma."),
         (GL("OU"), "Her mother has glaucoma."),
         (CAT("OS"), "Status post cataract surgery OS."),
         (CAT("OD"), "Cataract surgery right eye two years ago."),
         (CAT("OD"), "Cataract right eye, sorry, left eye."),
         (CAT("OD"), "Cataract right eye. Sorry, left eye."),
         (CAT("OS"), "Wet AMD OD, cataract OD."),
         (WET("OS"), "Wet AMD OD, cataract OS."),
         (WET("OS"), "Dry AMD OS."),
         (WET("OS"), "Wet AMD, correction, dry AMD OS."),
         (NPE, "Mild NPDR right eye, no macular edema."),
         (NPE, "Mild NPDR right eye, possible macular edema."),
         (PDR, "Moderate NPDR left eye."),
         (T2, "No diabetes."),
         (T2, "Cornea clear both eyes."),
         (GL("OS"), "Glaucoma suspected OS."),
         (GL("OS"), "Findings consistent with glaucoma OS."),
         (CAT("OU"), "Cataract OD."),
         (CONJ, "Conjunctiva quiet both eyes."),
         (WET("OD"), "Dry AMD OD versus wet AMD."),
         (GL("OD"), "OCT to evaluate for glaucoma OD."),
         (WET("OD"), "Physician: Drusen right eye.\nPatient: My friend has wet AMD."),
         (GL("OU"), "Glaucoma both eyes. Scratch that."),
         (GL("OD"), "High risk for glaucoma OD.")]

@pytest.mark.parametrize("dx, said", QUIET, ids=[t for _, t in QUIET])
def test_a_plainly_dictated_diagnosis_is_not_asked_about(dx, said):
    assert diagnoses.issues([dx], said) == []


@pytest.mark.parametrize("dx, said", ASK, ids=[f"{d.code} {t}" for d, t in ASK])
def test_a_doubtful_absent_or_wrong_eye_diagnosis_is_asked_about(dx, said):
    assert diagnoses.issues([dx], said)


RD = d("H33.001", "Unspecified retinal detachment with retinal break, right eye", "OD")
IRITIS = d("H20.011", "Primary iridocyclitis, right eye", "OD")
CME = d("E11.3312", "Type 2 diabetes mellitus with moderate nonproliferative diabetic retinopathy with macular edema, left eye", "OS")
ULCER = d("H16.012", "Central corneal ulcer, left eye", "OS")
PCO = d("H26.492", "Other secondary cataract, left eye", "OS")


# wordings the first independent review found (2026-12-22)
@pytest.mark.parametrize("dx, said", [
    (GL("OU"), "It isn't glaucoma. The nerves look good in both eyes."), (GL("OU"), "Pt doesn't have glaucoma, both eyes healthy."),
    (GL("OS"), "Glaucoma can't be excluded left eye."), (GL("OS"), "Glaucoma suspect, left eye."), (GL("OS"), "Pre-glaucoma changes left eye."),
    (SUS, "Not a glaucoma suspect."), (SUS, "Mother is a glaucoma suspect. IOP 14."),
    (WET("OD"), "Wet AMD left eye and dry AMD right eye."), (WET("OS"), "OD wet AMD. OS dry AMD."), (CME, "Moderate NPDR left eye. DME right eye."),
    (CAT("OU"), "Cataracts removed both eyes in 2016."), (IRITIS, "History of iritis right eye, quiet today."), (RD, "RD right eye repaired in 2015, attached now."),
    (RD, "PVD right eye. Discussed signs and symptoms of retinal detachment with the patient."), (RD, "Vitreous detachment right eye. No retinal detachment."),
    (ULCER, "Cornea clear, no ulcer left eye."), (ULCER, "Central corneal thickness 545 left eye."), (CAT("OU"), "Cataract: none."),
    (GL("OU"), "CC: glaucoma both eyes per optometrist. Assessment: physiologic cupping, no glaucoma."),
    (WET("OD"), "Differential includes central serous and wet AMD in the right eye."), (T2, "Type 2 diabetes runs in the family, his own A1c is 5.4."),
    (WET("OD"), "Wet AMD right eye. I misspoke, left eye."), (T2, "Prediabetes, A1c 6.0."), (WET("OS"), "Choroidal nevus left eye. Dry AMD left eye.")])
def test_reviewed_wordings_are_asked_about(dx, said):
    assert diagnoses.issues([dx], said)


@pytest.mark.parametrize("dx, said", [
    (PCO, "PCO left eye. Plan YAG."), (CAT("OU"), "72 year old with cataracts both eyes."), (GL("OD"), "POAG, moderate right eye, severe left eye."),
    (GL("OS"), "POAG, moderate right eye, severe left eye."), (d("Z83.511", "Family history of glaucoma", "NA"), "Family history of glaucoma in his father."),
    (d("H40.212", "Acute angle-closure glaucoma, left eye", "OS"), "Acute angle closure left eye."),
    (d("H33.312", "Horseshoe tear of retina without detachment, left eye", "OS"), "Retinal tear left eye, laser today."),
    (d("H43.22", "Crystalline deposits in vitreous body, left eye", "OS"), "Asteroid hyalosis left eye."),
    (CAT("OD"), "Compared to the prior visit the cataract in the right eye is worse."), (CAT("OU"), "Her main concern is the cataract, both eyes."), (d("H35.711", "Central serous chorioretinopathy, right eye", "OD"), "Central serous right eye, observe."),
    (d("Z79.899", "Other long term drug therapy", "NA"), "Hydroxychloroquine screening."), (d("H52.4", "Presbyopia", "OU"), "Needs readers."),
    (GL("OU"), "Glaucoma both eyes. Not on drops for her glaucoma."), (CAT("OS"), "Daughter present, cataract left eye explained."),
    (CAT("OU"), "Cataracts are worse in the left eye but present in both."), (GL("OU"), "Monitoring for progression of glaucoma both eyes."),
    (CAT("OD"), "Cataract right eye. No cataract left eye."), (T2, "Type 2 diabetes, no evidence of diabetic retinopathy.")])
def test_reviewed_wordings_are_not_asked_about(dx, said):
    assert diagnoses.issues([dx], said) == []


SAID = "Lens OU 1+ NS. No glaucoma OS. Assessment: cataract OU. Plan: return 1 year."


def _review(acks=(), codes=None):
    ai = scribe._mock(SAID)
    bill = ai.billing if codes is None else ai.billing.model_copy(update={"icd10_codes": codes})
    return signing.review_submission(ai, ai.findings, SAID, {}, list(acks), medications=ai.medications, orders=ai.orders,
                                     billing=bill, follow_up=ai.follow_up)


def test_signing_waits_until_the_code_is_removed_or_kept_on_purpose():
    rep = _review()
    mine = [i for i in rep["open_items"] if i["field"].startswith("diagnoses[")]
    assert [i["code"] for i in mine] == ["diagnosis_not_certain"] and mine[0]["message"].startswith("H40.1120: ")
    assert not [i for i in _review([mine[0]["id"]])["open_items"] if i["field"].startswith("diagnoses[")]
    kept = [d for d in scribe._mock(SAID).billing.icd10_codes if d.code != "H40.1120"]
    assert not [i for i in _review(codes=kept)["open_items"] if i["field"].startswith("diagnoses[")]


def test_the_same_code_for_another_eye_is_judged_again():
    moved = [x.model_copy(update={"eye": "OU"}) if x.code == "H40.1120" else x for x in scribe._mock(SAID).billing.icd10_codes]
    assert [i["edited"] for i in _review(codes=moved)["open_items"] if i["field"].startswith("diagnoses[")] == [True]


def test_a_diagnosis_the_physician_adds_is_theirs():
    mine = d("H52.13", "Myopia, bilateral", "OU")
    assert not [i for i in _review(codes=[*scribe._mock(SAID).billing.icd10_codes, mine])["items"] if "h52.13" in (i["field"] or "")]


def test_what_the_patient_says_is_no_support():
    assert diagnoses.issues([GL("OD")], "Physician: Pressure 24 right eye.\nPatient: I have glaucoma in the right eye.")
