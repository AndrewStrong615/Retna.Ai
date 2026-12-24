"""Two eyes in one sentence, and an exam in one breath with something else. Before 2026-12-23 the offline note maker filed "Lens OD 3 plus nuclear
sclerosis, lens OS clear." whole into the right lens, and 38 of 316 findings of comma-only visits were in neither the note nor a question."""
import time

import pytest

from app import exam_details, review_protocol, said_findings, scribe, signing
from tests.test_integrity import h, new_visit  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def made(text):
    """What the note maker files in the exam, what one press files (structure, eye, words), and what is only quoted or stands in the question about test results."""
    d = scribe.structure(text, {})
    r = review_protocol.evaluate(encounter_id="x", source_version=1, working_revision=1, ai=d, masked=text, on_file={}, findings=d.findings, billing=d.billing, orders=d.orders,
                                 medications=d.medications, follow_up=d.follow_up, stops=[], acks=[])
    exam = [i for i in r["items"] if i["field"] == said_findings.FIELD]
    tests = [x["words"] for i in r["items"] for x in i.get("lines") or [] if x["structure"] == "test_results"]
    filed = {k: v for k, v in d.findings.model_dump().items() if v and k not in ("assessment_text", "plan_text", "test_results")}
    return filed, [(x["structure"], x["eye"], x["words"]) for i in exam for x in i["lines"]], " ".join([*(q for i in exam for q in i["rest"]), *tests])


@pytest.mark.parametrize("text, want", [
    ("Lens OD 3 plus nuclear sclerosis, lens OS clear.", {"lens_od": "3 plus nuclear sclerosis", "lens_os": "clear"}),
    ("Macula OD intraretinal fluid, worse, macula OS dry, no fluid.", {"macula_od": "intraretinal fluid, worse", "macula_os": "dry, no fluid"}),
    ("Cornea clear OD, hazy OS.", {"cornea_od": "clear", "cornea_os": "hazy"}),
    ("C/D 0.3 OD, 0.6 OS.", {"optic_nerve_od": "C/D 0.3", "optic_nerve_os": "0.6"}),
    ("Macula: OD flat, OS drusen. Periphery: OD tear, OS attached.", {"macula_od": "flat", "macula_os": "drusen", "periphery_od": "tear", "periphery_os": "attached"}),
    ("Optic nerve OD .7.", {"optic_nerve_od": ".7"}),
])
def test_each_eye_gets_its_own_words(text, want):
    assert made(text) == (want, [], "")


@pytest.mark.parametrize("text", [
    "Yesterday, cornea clear OD.", "Goal, macula dry OS.", "Baseline, optic nerve 0.5 OD.", "In January, optic nerve 0.5 OD, and today 0.7.", "Before surgery, cornea clear OU.",
    "Per the resident, macula flat OU.", "Triage nurse wrote, conjunctiva injected OS.", "Macula flat OU, cannot exclude CNV OS.", "Cornea clear OU, was hazy OS before.",
    "Periphery flat 360 with scleral depression OU.",      # nothing of the conjunctiva
])
def test_what_is_no_plain_finding_of_today_is_not_filed_whole(text):
    filed, lines, _ = made(text)
    assert not [k for k in filed if not k.startswith("periphery")] and not lines


@pytest.mark.parametrize("text, quoted", [      # filed whole into the first eye before; nobody understands them, so they are shown
    ("Lens NS2 C1 P0 OD, NS3 C1 P1 OS.", ["NS2 C1 P0 OD", "NS3 C1 P1 OS"]),
    ("Pupils 5 mm OD, 3 mm OS, no RAPD.", ["3 mm OS"]),
    ("Retina attached 360 OD under oil, OS flat.", ["under oil"]),
    ("Diabetic for 10 years, lens NS2 C1 P0 OD.", ["NS2 C1 P0"]),
    ("Optic nerve OD, .7, OS, .8.", [".7, OS, .8"]),
    ("Macula OD after epiretinal membrane peel, flat, macula OS normal.", ["Macula OD after epiretinal membrane peel, flat"]),
])
def test_what_nobody_understood_is_never_silent(text, quoted):
    _, lines, rest = made(text)
    assert not lines and all(q in rest for q in quoted), rest


@pytest.mark.parametrize("text, want", [
    ("Last A1c 7.1, macula OD microaneurysms, macula OS flat.", {("macula", "OD", "microaneurysms"), ("macula", "OS", "flat")}),
    ("Diabetic for 10 years, macula OD microaneurysms, macula OS flat.", {("macula", "OD", "microaneurysms"), ("macula", "OS", "flat")}),
    ("Pressure 24 on the right, 16 on the left, cornea clear both eyes, lens OD 2 plus nuclear sclerosis.", {("cornea", "OU", "clear"), ("lens", "OD", "2 plus nuclear sclerosis")}),
    ("Cornea clear both eyes, visual fields full, macula OD drusen.", {("cornea", "OU", "clear"), ("visual_fields", "OU", "full"), ("macula", "OD", "drusen")}),
    ("Gonioscopy open both eyes, cornea clear both eyes, optic nerve 0.6 both eyes.", {("cornea", "OU", "clear"), ("optic_nerve", "OU", "0.6")}),
    ("Visual field today shows a superior arcuate defect OD, full OS.", {("visual_fields", "OD", "superior arcuate defect"), ("visual_fields", "OS", "full")}),
    ("Cornea clear both eyes, macula normal both eyes, assessment, healthy eyes, return in one year.", {("cornea", "OU", "clear"), ("macula", "OU", "normal")}),
    ("Lattice degeneration OD, macular edema left.", {("periphery", "OD", "Lattice degeneration"), ("macula", "OS", "macular edema")}),
    ("Right eye: IOP 14, cornea clear, lens 2+ NS. Left eye: IOP 15, cornea hazy, lens 1+ NS.",
     {("cornea", "OD", "clear"), ("lens", "OD", "2+ NS"), ("cornea", "OS", "hazy"), ("lens", "OS", "1+ NS")}),
    ("Stopped timolol last month, cornea clear both eyes, optic nerve OD 0.8.", {("cornea", "OU", "clear"), ("optic_nerve", "OD", "0.8")}),
])
def test_something_else_in_the_same_breath_does_not_hide_the_exam(text, want):
    filed, lines, _ = made(text)
    assert not filed and set(lines) == want


@pytest.mark.parametrize("text, never", [
    ("Last injection five weeks ago, macula OD had fluid, macula OS dry, today the macula is dry.", "macula"),
    ("Started Pred Forte last week, cornea OD ulcer 3 mm, today 1 mm.", "cornea"),
    ("Mother has glaucoma, optic nerve 0.8 both eyes.", "optic_nerve"),
    ("Her brother has retinitis pigmentosa, periphery bone spicules both eyes, hers is flat.", "periphery"),
    ("At urgent care last week moxifloxacin was started, cornea OD infiltrate, today cornea clear.", "cornea"),
    ("Visual field stable.", "visual_fields_both"),                      # one machine field, and nobody said of which eye
    ("Vision is down on the left, the center looks gray. Macula flat both eyes.", "macula"),
])
def test_another_day_a_relative_or_an_unnamed_eye_is_never_chosen(text, never):
    assert not [x for x in made(text)[1] if x[1] and never.startswith(x[0])]


@pytest.mark.parametrize("field, value, said, asked", [
    ("lens_od", "3 plus nuclear sclerosis, lens clear", "Lens OD 3 plus nuclear sclerosis, lens OS clear.", '"clear"'),
    ("macula_od", "intraretinal fluid, worse, macula dry, no fluid", "Macula OD intraretinal fluid, worse, macula OS dry, no fluid.", '"dry, no fluid"'),
    ("cornea_od", "clear, ulcer", "Cornea clear right eye, ulcer left eye.", '"ulcer"'),
    ("lens_od", "3 plus nuclear sclerosis", "Lens OD 3 plus nuclear sclerosis, lens OS clear.", None),
    ("lens_os", "clear", "Lens OD 3 plus nuclear sclerosis, lens OS clear.", None),
    ("macula_od", "Drusen", "Macula OD drusen, OS drusen.", None),
    ("cornea_od", "clear", "Cornea clear both eyes.", None),
])
def test_a_field_that_holds_the_other_eyes_words_is_asked_about(field, value, said, asked):
    """Whoever wrote the draft."""
    got = [m for _, _, m in exam_details.differences({field: value}, [scribe.Evidence(field=field, quote=said)], said)]
    assert len(got) == bool(asked) and (not asked or "holds what was said of the other eye" in got[0] and asked in got[0])


@pytest.mark.parametrize("text, want", [      # an eye named only with its pressure or vision: the exam behind it is that eye's, never the other one's
    ("Right eye, cornea clear, lens clear, left eye vision 20/80, cornea scar, lens 2+ NS.", set()),
    ("OD: vision 20/20, cornea clear, OS: vision 20/80, cornea edema.", set()),
    ("Vision down in the left eye, vitreous hemorrhage, right eye, lens clear, disc pink.", set()),
    ("Eye pressure left 48, cornea edema, right eye, chamber deep, iris flat.", set()),
    ("The right eye pressure is up, disc cupped .8, left eye, disc .4", set()),
    ("Disc .5 right eye, pressure 15, .8 left eye, pressure 26.", {("optic_nerve", "OD", ".5"), ("optic_nerve", "OS", ".8")}),
    ("Pressure 15 right, disc .4, 25 left, macula flat both eyes.", {("macula", "OU", "flat")}),
    # what follows a test of another day or person may be of that day too
    ("Last visit gonioscopy was closed, cornea edema OD, chamber shallow OD.", set()),
    ("Two years ago gonioscopy open, disc .5 OD, .6 OS.", set()),
    ("In March the OCT was dry, cornea clear OU, disc pink OU.", set()),
    ("At the outside clinic gonioscopy open, cornea infiltrate OS, lens clear OS.", set()),
    ("The optometrist did a visual field with a defect, disc .8 OD, .7 OS.", set()),
    ("His brother's OCT showed a hole, vitreous clear OD, lens clear OD.", set()),
    ("Glaucoma suspect, mother has glaucoma, gonioscopy open both eyes, cornea clear both eyes, optic nerve 0.6 both eyes.", {("cornea", "OU", "clear"), ("optic_nerve", "OU", "0.6")}),
    # visual fields: both eyes, and the side of a field is not an eye
    ("Visual field OD inferior nasal step, OS superior arcuate defect.", {("visual_fields", "OD", "inferior nasal step"), ("visual_fields", "OS", "superior arcuate defect")}),
    ("Visual field today shows OD full, OS superior arcuate defect.", {("visual_fields", "OD", "full"), ("visual_fields", "OS", "superior arcuate defect")}),
    ("Visual field today right homonymous hemianopia, disc pink OU.", {("optic_nerve", "OU", "pink")}),
    ("Visual field today left superior quadrantanopia, disc pink OU.", {("optic_nerve", "OU", "pink")}),
])
def test_the_eye_and_the_day_of_what_stands_beside_a_test_or_a_number(text, want):
    _, lines, _ = made(text)
    assert {x for x in lines if x[1]} == want


@pytest.mark.parametrize("text, quoted", [
    ("Humphrey fields done today, OD dense superior altitudinal defect, OS superior nasal step.", ["OD dense superior altitudinal defect"]),
    ("Last A1c 7.2, retina OD detached superiorly, retina OS attached.", ["retina OD detached superiorly"]),
    ("MRI normal last week, optic nerve OD swollen, optic nerve OS normal.", ["optic nerve OD swollen"]),
    ("Cornea OS dendrite resolved, faint haze, cornea OD clear.", ["Cornea OS dendrite resolved, faint haze"]),
    ("Lids OD normal, OS 2 plus blepharitis.", ["OS 2 plus blepharitis"]),
    ("Periphery OD laser around the tear, OS flat.", ["Periphery OD laser around the tear"]),
    ("Cornea OD scar, scratch that, cornea OS scar.", ["cornea OS scar"]),
    ("Gonioscopy OD closed with synechiae, OS open.", ["Gonioscopy OD closed with synechiae"]),
])
def test_the_second_eye_is_never_lost(text, quoted):
    rest = made(text)[2]
    assert all(q in rest for q in quoted), rest


@pytest.mark.parametrize("text, field", [      # filed whole before
    ("Family history of glaucoma, brother cupped discs, disc pink OU.", "optic_nerve_od"),
    ("Urgent care said abrasion left eye, cornea OS intact, no staining.", "cornea_os"),
    ("She was told she has a hole in the right eye, macula flat OD.", "macula_od"),
    ("Wet AMD, last Eylea five weeks ago, macula fluid right eye at that visit, macula OD dry.", "macula_od"),
    ("Last time drusen OU, today macula flat OU.", "macula_od"),
    ("Fellow eye macula flat, macula OD hole.", "macula_od"),
    ("The son has nystagmus, extraocular movements full both eyes.", "eom"),
])
def test_what_somebody_else_saw_or_said_is_not_filed(text, field):
    assert field not in made(text)[0]


def test_eye_movements_take_only_their_own_part():
    assert made("Pupils equal, no APD, extraocular movements full.")[0] == {"pupils_od": "equal, no APD", "pupils_os": "equal, no APD", "eom": "full"}
    assert made("EOM full OD, limited abduction OS.")[0] == {"eom": "full OD, limited abduction OS"}


@pytest.mark.parametrize("text, want", [      # a test between the findings of an exam told eye by eye: the third reviewer's wrong eyes
    ("Right eye, OCT normal, cornea clear, macula drusen, left eye, OCT normal, cornea clear, macula flat.", {("cornea", "OU", "clear"), ("macula", "OD", "drusen"), ("macula", "OS", "flat")}),
    ("Gonioscopy open both eyes, right eye, cornea guttata, disc 0.8, left eye, cornea clear, disc 0.4.",
     {("cornea", "OD", "guttata"), ("optic_nerve", "OD", "0.8"), ("cornea", "OS", "clear"), ("optic_nerve", "OS", "0.4")}),
    ("OD, vision 20/40, pressure 18, OCT normal, disc 0.8, OS, vision 20/20, pressure 15, OCT normal, disc 0.4.", {("optic_nerve", "OD", "0.8"), ("optic_nerve", "OS", "0.4")}),
    ("OCT done, right eye, cornea clear, macula drusen, left eye, cornea clear, macula flat.", {("cornea", "OU", "clear"), ("macula", "OD", "drusen"), ("macula", "OS", "flat")}),
    ("VF OD superior arcuate, OS full.", {("visual_fields", "OD", "superior arcuate"), ("visual_fields", "OS", "full")}),
    ("VF 24-2 OD inferior nasal step, OS WNL.", {("visual_fields", "OD", "inferior nasal step"), ("visual_fields", "OS", "WNL")}),
    ("Humphrey visual field severely constricted OS, normal OD.", {("visual_fields", "OS", "severely constricted"), ("visual_fields", "OD", "normal")}),
    ("Today's visual field shows new central scotoma right eye.", {("visual_fields", "OD", "new central scotoma")}),
])
def test_a_test_between_the_eyes_moves_nothing(text, want):
    _, lines, _ = made(text)
    assert set(lines) == want


@pytest.mark.parametrize("text, quoted, never", [      # what is offered must not hide the finding beside it, and an earlier visit is never offered
    ("Right eye, OCT edema, cornea clear, macula drusen, left eye, cornea guttata.", ["Right eye, macula drusen", "left eye, cornea guttata"], ["macula", "cornea"]),
    ("Visual field done today, superior arcuate defect right eye, full left eye.", ["superior arcuate defect right eye"], []),
    ("Visual field 24-2 normal OD, constricted OS.", ["constricted OS"], []),
    ("HVF 24-2 OD superior arcuate defect MD -6.2, OS full MD -0.8.", ["OD superior arcuate defect MD -6.2", "OS full MD -0.8"], []),
    ("Previous fields were full, today arcuate defect left eye.", ["today arcuate defect left eye"], ["visual_fields"]),
    ("Prior field was full, now superior arcuate defect left eye.", ["now superior arcuate defect left eye"], ["visual_fields"]),
    ("Dr. Kim's visual field was full, optic nerve hemorrhage left eye, macula flat both eyes.", ["optic nerve hemorrhage left eye"], ["optic_nerve", "macula"]),
    ("Doctor Kim's gonioscopy was open, iris rubeosis left eye, chamber deep both eyes.", ["iris rubeosis left eye"], ["iris", "anterior_chamber"]),
    ("Cornea clear right eye, guttata left eye, gonioscopy open both eyes.", ["guttata left eye"], []),
    ("Topography irregular astigmatism right eye, cornea central scar right eye, lens clear both eyes.", ["cornea central scar right eye"], []),
    ("OCT macula cystoid edema right eye, epiretinal membrane left eye, cornea clear OU.", ["cystoid edema right eye", "epiretinal membrane left eye"], []),
])
def test_nothing_beside_a_test_is_lost(text, quoted, never):
    filed, lines, rest = made(text)
    assert not filed and all(q in rest for q in quoted) and not {x[0] for x in lines} & set(never)


@pytest.mark.parametrize("text", [      # a scan that is read out loud is no exam finding: its words stand beside the scan (scan_reads), and were asked about a second time
    "OCT macula left eye trace fluid, stable.", "OCT macula left eye trace fluid, much better.", "OCT macula OD dry, OS trace fluid.",
    "OCT macula both eyes dry, no fluid.", "OCT nerve OD normal, OS inferior thinning.", "OCT macula OS trace subretinal fluid, improved from last visit.",
    "OCT macula OD geographic atrophy, OS drusen.", "OCT macula right eye no fluid, OS dry, assessment, dry AMD both eyes, plan, return in 3 months.",
])
def test_a_scan_read_out_loud_is_not_asked_about_as_an_exam(text):
    text += "" if "assessment" in text else " Assessment: wet AMD OS. Plan: return in 4 weeks."
    d = scribe.structure(text, {})
    assert not said_findings.lost(text, d.findings) and not any(i.field == said_findings.FIELD for i in scribe.review(d, text, {}))


@pytest.mark.parametrize("text, quoted", [      # ... but an exam finding in the same breath is
    ("OCT macula OD dry, lens OS cloudy.", "lens OS cloudy"), ("OCT macula OD dry, OS 3 plus cell.", "OS 3 plus cell"),
    ("OCT dry both eyes, retina tear OS.", "retina tear OS"), ("OCT done, right eye drusen, left eye atrophy.", "left eye atrophy"),
    ("OCT macula OD dry, OS dry, disc pink OU.", "disc pink OU"), ("Macular OCT flat both eyes, macular exam shows drusen right eye.", "macular exam shows drusen right eye"),
    # a fifth reviewer's: a first version took all of these for the scan's own words
    ("OCT macula OD no fluid, 2 plus cell OS.", "2 plus cell OS"), ("OCT macula OD no fluid, OS abrasion.", "OS abrasion"), ("OCT macula OD no fluid, 3 plus nuclear sclerosis OS.", "3 plus nuclear sclerosis OS"),
    ("OCT macula OD dry, tear at 2 o'clock OS.", "tear at 2 o'clock OS"), ("OCT macula OD dry, OS lattice.", "OS lattice"), ("OCT macula OD dry, OS choroidal melanoma.", "OS choroidal melanoma"),
    ("OCT nerve OD normal, OS papilledema.", "OS papilledema"), ("OCT nerve OD normal, disc OS pale.", "disc OS pale"), ("OCT nerve OD full, disc OS 0.8.", "disc OS 0.8"),
])
def test_an_exam_finding_beside_a_scan_is(text, quoted):
    assert any(quoted.lower() in q.lower() for q in said_findings.lost(text, scribe.structure(text, {}).findings))


@pytest.mark.parametrize("text, quoted", [      # whose exam it is holds for both eyes: the fourth reviewer's; the first six were filed or offered for the second eye
    ("Dr. Patel's exam noted disc 0.7 right eye, left eye 0.4.", "disc 0.7 right eye"),
    ("Dr. Kim noted macula right eye epiretinal membrane, left eye edema.", "left eye edema"),
    ("Outside field right eye tunnel vision, left eye full.", "tunnel vision"),
    ("Dr. Patel's visual field right eye superior arcuate defect, left eye full.", "right eye superior arcuate defect"),
    ("Visual field from Dr. Kim right eye arcuate defect, left eye full.", "right eye arcuate defect"),
    ("Visual field from last year right eye arcuate defect, left eye full.", "right eye arcuate defect"),
    ("EOM limited abduction right eye per Dr. Kim, full today.", "limited abduction right eye"),
    ("Outside exam motility limited abduction right eye, today full both eyes.", "limited abduction right eye"),
])
def test_another_doctors_or_an_old_exam_is_only_quoted(text, quoted):
    filed, lines, rest = made(text)
    assert not filed and not lines and quoted in rest


def test_who_sent_the_patient_does_not_make_the_exam_his():
    assert {("cornea", "OU", "clear"), ("macula", "OS", "drusen")} <= set(made("Referred by Dr. Kim, cornea clear both eyes, macula OS drusen, macula OD flat.")[1])


@pytest.mark.parametrize("text", ["Visual field done today right eye superior arcuate, left eye full.", "HVF done today shows right eye superior arcuate, left eye full.",
                                  "Dilated exam done today macula drusen right eye, left eye flat.", "Right eye, disc pale, visual field tunnel vision, left eye, disc pink, visual field full.",
                                  "Right eye disc 0.8 with superior arcuate, left eye 0.4 with full field."])
def test_the_eye_with_the_finding_is_shown_beside_the_normal_one(text):
    filed, _, rest = made(text)
    assert any(w in rest for w in ("superior arcuate", "drusen right eye", "tunnel vision")) and "0.4" not in str(filed.get("visual_fields_os"))


@pytest.mark.parametrize("text, eom", [
    ("Exotropia 20 prism diopters at distance, motility full, macula flat both eyes.", "Exotropia 20 prism diopters at distance, motility full"),
    ("EOM full, esotropia 25, cornea clear OU.", "full, esotropia 25"),
    ("Motility, minus 3 abduction right eye, pupils equal.", "minus 3 abduction right eye"),
    ("Third nerve palsy left eye, pupil involved, motility minus 4 adduction.", "Third nerve palsy left eye, motility minus 4 adduction"),
    ("Right eye, lids normal, motility limited abduction, left eye, lids normal, motility full.", "Right eye: motility limited abduction, left eye: motility full"),
    ("Right eye, motility full, cornea clear, left eye, limited abduction, cornea clear.", "Right eye: motility full, left eye: limited abduction"),
    ("EOM full, pachymetry 520 and 530, disc 0.5 both eyes.", "full"),
    ("Motility full, 14, 16, cornea clear both eyes.", "full"),
])
def test_all_that_is_said_of_the_eye_movements_is_kept(text, eom):
    assert made(text)[0]["eom"] == eom


def test_long_and_odd_input_is_quick():
    t = time.perf_counter()
    for part in ("Last A1c 7.1, macula OD drusen, ", "Lens OD clear, lens OS 2+ NS, ", "gonioscopy open, cornea clear both eyes, ", "pressure 24 on the right, 16 on the left, "):
        said_findings.read((part * 2000)[:12000], True)
    said_findings.of_other_eye("lens_od", "clear, " * 5000, ["Lens OD clear, lens OS 2+ NS, " * 1500])
    assert time.perf_counter() - t < 6


def test_a_draft_that_mixes_the_eyes_is_asked_about_until_it_is_put_right():
    said = "Lens OD 3 plus nuclear sclerosis, lens OS clear. Assessment: cataract OD."
    ai = scribe.structure(said, {})
    ai.findings.lens_od = "3 plus nuclear sclerosis, lens clear"
    ai.review = scribe.review(ai, said, {})
    now = lambda value: [i["message"] for i in signing.review_final(ai, ai.findings.model_copy(update={"lens_od": value}), said, {}, [])["items"] if i["field"] == "lens_od"]      # noqa: E731
    assert any("said of the other eye" in m for m in now(ai.findings.lens_od)) and not now("3 plus nuclear sclerosis")


def test_in_the_running_ehr(env, h):  # noqa: F811
    c = env["client"]
    eid, _, note, body = new_visit(c, h, "Lens OD 3 plus nuclear sclerosis, lens OS clear. Assessment: cataract OD. Plan: observe. Return in one year.")
    assert (note["findings"]["lens_od"], note["findings"]["lens_os"]) == ("3 plus nuclear sclerosis", "clear")
    signed = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert signed.status_code == 200, signed.text
