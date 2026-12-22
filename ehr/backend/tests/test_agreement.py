"""Does the signed note agree with itself (app/agreement.py)? Synthetic notes."""
import time

import pytest

from app import agreement, scribe, signing

ASK = [
    ("Corneal ulcer OS.", dict(cornea_os="clear")),
    ("Corneal ulcer left eye, sorry, right eye", dict(cornea_od="clear", cornea_os="2 mm infiltrate")),
    ("1. Dense cataract OS. 2. Dry eye.", dict(lens_os="clear", lens_od="clear")),
    ("Cataract OU", dict(lens_od="2+ NS", lens_os="clear")),
    ("Wet AMD left eye, active.", dict(macula_od="subretinal fluid", macula_os="flat and dry")),
    ("DME OS, center involving", dict(macula_os="flat")),
    ("Retinal detachment OD, macula on", dict(periphery_od="flat and attached 360")),
    ("Retinal detachment OD, macula on", dict(periphery_od="attached, no tears")),
    ("Acute iritis", dict(anterior_chamber_od="deep and quiet", anterior_chamber_os="deep and quiet")),
    ("Vitreous hemorrhage OD from PDR", dict(vitreous_od="clear")),
    ("Viral conjunctivitis left eye", dict(conjunctiva_od="2+ injection", conjunctiva_os="white and quiet")),
    ("Optic disc swelling OS", dict(optic_nerve_os="0.3, sharp and pink")),
    ("Narrow angle OD", dict(anterior_chamber_od="deep and quiet", anterior_chamber_os="shallow")),
    ("Visually significant cataract right eye", dict(lens_od="Clear")),
    ("Horseshoe tear left eye, laser today", dict(periphery_os="flat, no tears")),
    ("Hyphema OD after trauma", dict(anterior_chamber_od="deep and quiet")),
    # words about something else in the same sentence must not hide a swapped eye
    ("67 year old man with corneal ulcer OS", dict(cornea_os="clear")),
    ("Corneal ulcer OS, history of LASIK OU", dict(cornea_os="clear")),
    ("Corneal ulcer OS, likely bacterial, not resolved", dict(cornea_os="clear")),
    ("Wet AMD OS, prior cataract surgery OU, inject today", dict(macula_od="SRF", macula_os="flat")),
    ("Retinal detachment OS, repair scheduled", dict(periphery_os="attached x 360")),
    ("Cataract OS, risks of surgery reviewed, wants to proceed", dict(lens_od="3+ NS", lens_os="clear")),
    ("Optic nerve edema OD, suspect NAION", dict(optic_nerve_od="pink and sharp")),
    ("NAION left eye with disc edema", dict(optic_nerve_os="0.2 pink and sharp")),
    ("Cataract OD, left corneal ulcer", dict(lens_od="2+ NS", lens_os="2+ NS", cornea_os="clear and compact")),
    ("Iritis left eye", dict(anterior_chamber_od="2+ cell, no flare", anterior_chamber_os="D&Q")),
    # every usual way to dictate a normal finding
    ("Papilledema right eye. Follow up.", dict(optic_nerve_od="C/D 0.3, pink and sharp", optic_nerve_os="swollen")),
    ("Retinal tear OD", dict(periphery_od="no holes/tears/RD", periphery_os="horseshoe tear")),
    ("Corneal ulcer RE", dict(cornea_od="clear cornea, no SPK", cornea_os="2 mm infiltrate")),
    ("Central ulcer right cornea", dict(cornea_od="clear", cornea_os="2 mm infiltrate")),
    ("Epiretinal membrane OS", dict(macula_od="ERM with striae", macula_os="normal foveal contour")),
    ("No pain, but corneal ulcer left eye", dict(cornea_os="clear")),
    ("No iritis, corneal ulcer left eye", dict(cornea_os="clear")),
    ("No iritis or hypopyon, corneal ulcer left eye", dict(cornea_os="clear")),
    ("PCO right eye. YAG next week.", dict(lens_od="PCIOL, clear capsule", lens_os="PCIOL with 2+ posterior capsular opacification")),
    ("NAION left eye. Check ESR and CRP.", dict(optic_nerve_od="swollen with flame hemorrhages", optic_nerve_os="sharp, pink, 0.25")),
    # "removed" is not believed when the other eye is the one that shows it
    ("Corneal foreign body right eye, removed at slit lamp", dict(cornea_od="clear", cornea_os="metallic foreign body at 4 o'clock"))]

QUIET = [
    ("Corneal ulcer OS.", dict(cornea_os="2 mm infiltrate", cornea_od="clear")),
    ("No corneal ulcer OS", dict(cornea_os="clear")),
    ("Corneal abrasion OD, resolved", dict(cornea_od="clear")),
    ("Wet AMD OS, dry on Eylea", dict(macula_os="flat and dry", macula_od="drusen")),
    ("Wet AMD OS", dict(macula_os="dry", macula_od="flat")),
    ("Wet AMD OU", dict(macula_os="dry", macula_od="fluid")),
    ("s/p cataract surgery OD", dict(lens_od="clear")),
    ("Cataract OS", dict(lens_od="clear", lens_os="3+ NS")),
    ("Cataract", dict(lens_od="clear", lens_os="3+ NS")),
    ("PVD OS, retinal detachment precautions given", dict(periphery_os="flat and attached")),
    ("PVD OS. No retinal tear or detachment.", dict(periphery_os="flat")),
    ("Anterior uveitis OD, quiet on drops", dict(anterior_chamber_od="deep and quiet")),
    ("Possible papilledema", dict(optic_nerve_od="sharp", optic_nerve_os="sharp")),
    ("POAG OU", dict(optic_nerve_od="pink and sharp")),
    ("Diabetes without retinopathy or macular edema", dict(macula_od="flat", macula_os="flat")),
    ("Iritis OD", dict(anterior_chamber_od="deep")),
    ("Corneal abrasion OD", dict(cornea_od="clear, small epithelial defect")),
    ("Retinal detachment OD status post repair", dict(periphery_od="attached")),
    ("Mother has cataracts", dict(lens_od="clear", lens_os="clear")),
    ("Moderate NPDR OU, no DME", dict(macula_od="flat", macula_os="flat")),
    ("Rule out retinal detachment OD", dict(periphery_od="flat")),
    ("Pseudophakia OU, PCO OS", dict(lens_os="PCIOL", lens_od="PCIOL clear")),
    # the eye of a neighbouring problem is not this one's
    ("PDR OU with vitreous hemorrhage OS", dict(vitreous_od="clear", vitreous_os="dense heme")),
    ("OU NPDR, vitreous hemorrhage OS", dict(vitreous_od="clear", vitreous_os="dense heme")),
    ("Conjunctivitis OD with cataract OS", dict(conjunctiva_od="injected", conjunctiva_os="white and quiet", lens_od="clear", lens_os="2+ NS")),
    ("corneal abrasion right eye cataract left eye", dict(cornea_od="defect", cornea_os="clear", lens_od="clear", lens_os="2+ NS")),
    ("right eye cataract left eye corneal ulcer", dict(cornea_od="clear", cornea_os="ulcer", lens_od="2+ NS", lens_os="clear")),
    ("Cataract OD greater than left", dict(lens_od="2+ NS", lens_os="clear")),
    ("Wet AMD OD, active. Wet AMD OS, stable.", dict(macula_od="SRF", macula_os="flat")),
    # treated disease that the exam no longer shows
    ("Wet AMD OD. Continue Eylea every 8 weeks.", dict(macula_od="flat and dry", macula_os="drusen")),
    ("DME OS. Continue Eylea every 6 weeks.", dict(macula_od="flat", macula_os="flat")),
    ("Anterior uveitis OD, on Humira, no active inflammation", dict(anterior_chamber_od="deep and quiet")),
    ("Vitreous hemorrhage OD, cleared", dict(vitreous_od="clear")),
    ("PVD OS. Call for new floaters, flashes, retinal detachment.", dict(periphery_od="flat", periphery_os="flat")),
    ("Corneal ulcer OS. Healed. Stop vancomycin.", dict(cornea_os="clear")),
    ("Retinal detachment OD. Status post PPV 2021, attached.", dict(periphery_od="attached")),
    ("Retinal tear right eye, lasered in 2022, stable.", dict(periphery_od="flat")),
    ("Vitreous hemorrhage OS, now clear", dict(vitreous_os="clear")),
    ("New patient with wet AMD OD, on Eylea every 8 weeks elsewhere.", dict(macula_od="flat", macula_os="flat")),
    ("Wet AMD OD, no new fluid, previously active", dict(macula_od="flat", macula_os="drusen")),
    ("DME OD, center involving at baseline, now flat after 4 injections.", dict(macula_od="flat", macula_os="flat")),
    ("Told by optometrist she has cataracts, lenses are clear in both eyes.", dict(lens_od="clear", lens_os="clear")),
    # a denied list, and what consent talk names
    ("No evidence of retinal tear, detachment, or vitreous hemorrhage in the right eye.", dict(vitreous_od="clear", vitreous_os="clear", periphery_od="flat")),
    ("No diabetic retinopathy, macular hole or optic nerve edema.", dict(macula_od="flat", macula_os="flat", optic_nerve_od="sharp", optic_nerve_os="sharp")),
    ("Negative for retinal tear, detachment and vitreous hemorrhage.", dict(vitreous_od="clear", vitreous_os="clear")),
    ("Risks discussed: infection, corneal edema, retinal detachment.", dict(cornea_od="clear", cornea_os="clear", periphery_od="flat", periphery_os="flat")),
    ("Complications such as endophthalmitis were explained.", dict(anterior_chamber_od="deep and quiet", anterior_chamber_os="deep and quiet")),
    # not a normal finding
    ("Retinal detachment OS on B-scan", dict(periphery_os="no view")),
    ("White cataract OD", dict(lens_od="white")),
    ("Corneal ulcer OD", dict(cornea_od="no longer clear")),
    ("Retinal tear OS", dict(periphery_os="attached with no change in superior tear"))]


def conflicts(assessment, exam):
    return agreement.conflicts({"assessment_text": assessment, **exam})


@pytest.mark.parametrize("assessment, exam", ASK, ids=[a for a, _ in ASK])
def test_a_normal_finding_beside_a_disease_named_there_is_asked_about(assessment, exam):
    assert conflicts(assessment, exam)


@pytest.mark.parametrize("assessment, exam", QUIET, ids=[f"{a} {i}" for i, (a, _) in enumerate(QUIET)])
def test_an_ordinary_note_is_not_asked_about(assessment, exam):
    assert conflicts(assessment, exam) == []


SAID = "Macula with subretinal fluid OD. Macula flat OS. Assessment: wet AMD left eye."


def report(ai, acks=(), **edits):
    final = ai.findings.model_copy(update=edits)
    return signing.review_submission(ai, final, SAID, {}, list(acks), medications=ai.medications, orders=ai.orders,
                                     billing=ai.billing, follow_up=ai.follow_up)


def about(rep):
    return [i for i in rep["open_items"] if i.get("code") == agreement.CODE]


def test_the_swapped_eye_blocks_signing_until_one_side_is_corrected_or_confirmed(monkeypatch):
    monkeypatch.setenv("SCRIBE_PROVIDER", "mock")
    ai = scribe.structure(SAID, {})
    ai.review = scribe.review(ai, SAID, {})
    assert [i.field for i in ai.review if i.code == agreement.CODE] == ["macula_os"]        # already on the draft's screen
    assert [i["field"] for i in about(report(ai))] == ["macula_os"]
    assert not about(report(ai, assessment_text="wet AMD right eye"))                       # either side may be the wrong one
    assert not about(report(ai, macula_od="flat", macula_os="subretinal fluid"))
    assert not about(report(ai, acks=["contradiction:macula_os"]))


def test_a_disagreement_the_physicians_own_edit_makes_is_asked_about():
    ai = scribe.structure("Cornea clear OD. Cornea clear OS. Assessment: dry eye both eyes.", {})
    assert not about(report(ai))
    assert [i["field"] for i in about(report(ai, assessment_text="corneal ulcer right eye"))] == ["cornea_od"]


def test_the_question_quotes_every_sentence_so_a_later_one_needs_a_new_answer():
    one = conflicts("Corneal abrasion OS.", dict(cornea_os="clear"))
    two = conflicts("Corneal abrasion OS. Perforated corneal ulcer OS.", dict(cornea_os="clear"))
    assert len(two) == 1 and one != two and "abrasion" in two[0][2] and "Perforated" in two[0][2]
    long = "Corneal ulcer left eye " + "with some redness and tearing for a few days " * 20
    assert conflicts(long + "small and peripheral", dict(cornea_os="clear")) != conflicts(long + "now perforated", dict(cornea_os="clear"))


def test_a_very_long_assessment_is_judged_quickly():
    exam = {f"{f}_{e}": "normal" for f in ("cornea", "lens", "macula", "periphery", "vitreous") for e in ("od", "os")}
    start = time.perf_counter()
    conflicts("cataract, retinal tear, " * 1500, exam)
    assert time.perf_counter() - start < 5      # diagnoses._mentions stops after 200 mentions; before, the time grew with their square


def test_two_mismatches_on_one_field_are_one_question_that_says_both():
    ai = scribe.structure("Cornea clear OD. Cornea clear OS. Assessment: dry eye both eyes.", {})
    ai.review = [scribe.ReviewItem(kind="contradiction", field="cornea_od", message="cornea_od: said twice, differently")]
    rep = [i for i in report(ai, assessment_text="corneal ulcer right eye")["open_items"]
           if (i["kind"], i["field"]) == ("contradiction", "cornea_od")]
    assert len(rep) == 1 and "said twice" in rep[0]["message"] and "corneal ulcer right eye" in rep[0]["message"]
