"""said_findings.py: "Cornea clear both eyes. Lens 3+ nuclear sclerosis right eye." When the provider leaves a finding out, a plain one goes into its
own empty field and anything less certain is one question. Before 2026-12-23 49 of 60 abnormal findings could vanish unnoticed."""
import json
import re
import time

import pytest

from app import coverage, said_findings, scribe, scribe_review, signing, test_results
from tests.test_integrity import h, new_visit  # noqa: F401
from tests.test_needless_questions import VISITS, draft
from tests.test_normal_exam import empty
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_physician_drafts import save


def filled(text, d=None):
    d = d or empty()
    said_findings.fill(d, text, scribe.Evidence)
    return d, {k: v for k, v in d.findings.model_dump().items() if v}


def question(d, text):
    return [i for i in scribe.review(d, text, {}) if i.field == said_findings.FIELD]


def both(**exam):
    return {f"{k}_{e}": v for k, v in exam.items() for e in ("od", "os")}


@pytest.mark.parametrize("text,want", [
    ("Cornea clear both eyes. Lens 3+ nuclear sclerosis right eye, 2+ nuclear sclerosis left eye.",
     {**both(cornea="clear"), "lens_od": "3+ nuclear sclerosis", "lens_os": "2+ nuclear sclerosis"}),
    ("Horseshoe tear in the superotemporal periphery of the right eye.", {"periphery_od": "Horseshoe tear in the superotemporal periphery"}),
    ("Small scar on the central cornea right eye. Drusen in the macula left eye.", {"cornea_od": "Small scar on the central cornea", "macula_os": "Drusen"}),
    ("Lids and lashes clean OU. Conjunctiva white and quiet OU. Anterior chamber deep and quiet OU.",
     both(lids="clean", conjunctiva="white and quiet", anterior_chamber="deep and quiet")),
    ("OD: cornea clear, chamber deep and quiet, lens 2+ NS. OS: cornea clear, chamber deep and quiet, lens 1+ NS.",
     {**both(cornea="clear", anterior_chamber="deep and quiet"), "lens_od": "2+ NS", "lens_os": "1+ NS"}),
    ("Right eye: cornea clear, macula flat.", {"cornea_od": "clear", "macula_od": "flat"}),
    ("cornea clear chamber deep and quiet lens clear both eyes", both(cornea="clear", anterior_chamber="deep and quiet", lens="clear")),
    ("Optic nerve 0.5 right eye. Left eye 0.7.", {"optic_nerve_od": "0.5", "optic_nerve_os": "0.7"}),
    ("Extraocular movements full both eyes.", {"eom": "full"}),
])
def test_a_plain_finding_is_filed_in_its_own_words(text, want):
    d, got = filled(text)
    assert got == want and not question(d, text)
    assert {e.field for e in d.evidence} == set(want) and all(e.quote in text for e in d.evidence)


@pytest.mark.parametrize("text", [
    "Cornea clear right eye, sorry, left eye.", "Lens 2+ nuclear sclerosis right eye. No, left eye.", "Cornea scar right eye. Scratch that.",          # taken back
    "Lens 2+ nuclear sclerosis right eye. I meant 3+.", "Possible retinal tear in the periphery right eye.", "Rule out macular hole left eye.",           # not certain
    "Cornea had an ulcer last year in the right eye.", "History of retinal detachment right eye.", "Mother has drusen in both maculas.",                 # not today, not theirs
    "Assessment: macular hole right eye.", "Plan: watch the retinal tear in the periphery right eye.", "OCT macula shows subretinal fluid left eye.",     # not the exam
    "If the cornea is not clear in the right eye, call us.", "Is the lens clear in the right eye?", "Lens clear.", "Macula not flat right eye.",
    "Cornea unchanged both eyes.", "Cup to disc ratio 0.7 right 0.8 left.", "The nerves are pink, the left one a little pale.", "Trace flurbs of the cornea right eye.",
])
def test_nothing_is_filed_unless_it_is_certain(text):
    assert not filled(text)[1]


@pytest.mark.parametrize("text,field,value", [
    ("Cornea clear both eyes. Punctate staining of the right cornea.", "cornea_od", None),       # two things about one field: a person decides
    ("Macula flat right eye. Macula has drusen right eye.", "macula_od", None),
    ("Cornea clear both eyes. Punctate staining of the right cornea.", "cornea_os", "clear"),
])
def test_normal_is_never_written_over_something_abnormal(text, field, value):
    d, got = filled(text)
    assert got.get(field) == value and question(d, text)


@pytest.mark.parametrize("text,want", [      # each was filed for the wrong eye, or with half of its words, when two reviewers tried to break it
    ("Periphery flat OD, tear and detachment OS.", {"periphery_od": "flat", "periphery_os": "tear and detachment"}),
    ("Anterior chamber 2+ cell right eye, deep and quiet left eye.", {"anterior_chamber_od": "2+ cell", "anterior_chamber_os": "deep and quiet"}),
    ("Lens 2+ NS OD, 3+ NS and 1+ PSC OS.", {"lens_od": "2+ NS", "lens_os": "3+ NS and 1+ PSC"}),
    ("Right eye, cornea clear, macula flat, left eye, cornea clear, macula hole.", {**both(cornea="clear"), "macula_od": "flat", "macula_os": "hole"}),
    ("OD, chamber quiet, OS, chamber 2+ cell.", {"anterior_chamber_od": "quiet", "anterior_chamber_os": "2+ cell"}),
    ("Cornea clear, both eyes, lens 1+ NS, both eyes.", both(cornea="clear", lens="1+ NS")),
    ("Macula drusen on the right and on the left dry.", {"macula_od": "drusen", "macula_os": "dry"}),
    ("Exudates temporal to the macula on the right.", {"macula_od": "Exudates temporal to the macula"}),
    ("Macula and periphery flat OD.", {"macula_od": "flat", "periphery_od": "flat"}),
    ("C/D .4 OU.", both(optic_nerve="C/D .4")),
    # nothing certain about whose they are: asked about
    ("Periphery flat OD, tear at 2, detachment inferiorly OS.", {}), ("Large cups in both eyes, 0.8 and 0.9.", {}), ("Red and swollen conjunctiva on the left.", {}),
    ("Right eye: 20/20. Left eye: 20/40. Cornea clear. Macula flat.", {}),
    ("Right eye: macula flat. Left eye: macula dry. Back to the right. Periphery attached.", {"macula_od": "flat", "macula_os": "dry"}),
    # shorthand without commas: an eye between two structures belongs to the one it is said behind, everywhere in the dictation
    ("Lids clean OU cornea ulcer OS chamber hypopyon OS lens clear OU", {"lids_od": "clean", "lids_os": "clean", "cornea_os": "ulcer", "anterior_chamber_os": "hypopyon", "lens_od": "clear", "lens_os": "clear"}),
    ("macula flat OD optic nerve pale OS vessels normal OU", {"macula_od": "flat", "optic_nerve_os": "pale", "vessels_od": "normal", "vessels_os": "normal"}),
    ("macula drusen right macula flat left", {"macula_od": "drusen", "macula_os": "flat"}),
    ("right macula drusen left macula flat", {"macula_od": "drusen", "macula_os": "flat"}),
    ("Right eye cornea scar lens 2+ NS left eye cornea clear lens clear", {"cornea_od": "scar", "lens_od": "2+ NS", "cornea_os": "clear", "lens_os": "clear"}),
    ("Right eye vitreous clear, macula flat, periphery with a tear at 10 and left eye vitreous clear, macula flat.", {**both(vitreous="clear", macula="flat"), "periphery_od": "tear at 10"}),
    ("vitreous clear right eye macula flat left eye macula hole", {}), ("Macula flat OD lattice OS periphery", {}),
])
def test_two_eyes_in_one_sentence(text, want):
    d, got = filled(text)
    assert got == want and (want or [i for i in scribe.review(d, text, {}) if i.kind in scribe.BLOCKING])


@pytest.mark.parametrize("after", [
    "Patient told about the fluid in the left macula.", "Edema left eye getting worse since last month.", "Oh there's a bleed in the left one.", "Hmm, the left one is a little thick.",
    "There are soft drusen.", "Discussed the hole in the left eye.", "OCT shows a macular hole in the left eye.", "Could not see the left one well.", "View poor in the left eye due to the cataract.",
    "Did not dilate the left eye.", "Fundus exam deferred OS.", "Left eye is prosthetic.", "I had the eyes mixed up.", "Oh that is the last patient's.", "Well, not quite flat.", "He has edema.",
    "The left one has wet macular degeneration.", "Crystals around the fovea.", "Something in the left one centrally.", "I take that back.", "I could only see the right.", "Cornea clear both eyes. The left one looks thick centrally.",
])
def test_normal_is_not_filed_beside_a_doubt_said_anywhere(after):
    for text in (f"Macula flat both eyes. {after}", *([f"{after} Macula flat both eyes."] if re.search("view|see|dilate|deferred|prosthetic|mixed", after, re.I) else [])):
        d, got = filled(text)
        assert "macula_os" not in got and question(d, text), text


@pytest.mark.parametrize("before", ["Goal, ", "Next time, ", "Baseline, ", "In 2019, ", "Yesterday, ", "According to Dr. Smith, ", "Reviewing the last note. ", "Her exam from June. ", "In her sister, ", "Cirrus, ",
                                    "Father is a glaucoma patient of mine, ", "Off steroids, ", "Treat and extend while ", "On 3/14 ",
                                    "Last visit. ", "Last visit: cornea clear both eyes. ", "Two weeks ago. ", "She was examined by her optometrist last week. ", "Dr. Patel's exam. ", "Her mother's exam. ", "Goals. ", "Look for drusen, "])
def test_words_before_it_that_make_it_another_days_or_another_persons(before):
    assert not filled(before + "macula dry both eyes.")[1]


def test_what_the_note_holds_is_never_touched():
    d, got = filled("Cornea clear both eyes.", empty(cornea_od="old scar", cornea_os="clear"))
    assert (got["cornea_od"], got["cornea_os"]) == ("old scar", "clear") and not d.evidence


def test_a_finding_under_another_structure_of_that_eye_is_not_lost_but_the_other_eye_is():
    text = "Drusen in the right macula."
    assert not question(empty(periphery_od="drusen"), text) and question(empty(macula_os="drusen"), text)


@pytest.mark.parametrize("text,held", [
    ("Cornea edema right eye. Macular edema right eye.", {"cornea_od": "edema"}), ("Vitreous hemorrhage left eye. Subretinal hemorrhage in the left macula.", {"vitreous_os": "hemorrhage"}),
    ("1+ cell in the anterior vitreous right eye. 3+ cell in the right chamber.", {"vitreous_od": "1+ cell"}), ("The cornea is not clear in the right eye.", {"cornea_od": "clear"}),
    ("Corneal scar left eye. Oops, right eye.", {"cornea_os": "scar"}), ("Drusen in the right macula. I mean left.", {"macula_od": "drusen"}), ("Discs are swollen.", {"optic_nerve_od": "swollen"}),
    ("The left disc is mildly swollen with blurred margins.", {}), ("On the right I see a choroidal nevus.", {}), ("Lattice at 6 o'clock left eye, laser scars around it.", {}),
    ("Macula shows more fluid than last visit in the right eye.", {}), ("Left lens has 3+ nuclear sclerosis, she complains of glare.", {}), ("The left eye does not abduct.", {}),
    ("Now the right eye. The macula has a hole.", {"macula_os": "hole"}), ("On the right the lens is clear. The macula has drusen.", {}), ("The cornea is hazy.", {}), ("He has 3+ cell.", {}),
    ("Optic nerve OS notch inferiorly, will refer.", {}), ("Macula OD drusen, discussed AREDS.", {}), ("Cornea OS scar from a prior surgery.", {}), ("Drusen in the left macula, was dry last visit.", {}),
    ("Cornea on the right is cloudy.", {"cornea_od": "clear"}), ("Cup to disc 0.7 right 0.8 left.", {"optic_nerve_od": "0.7", "optic_nerve_os": "0.3"}),
    ("OCT shows macular edema right eye. Corneal edema right eye.", {"macula_od": "edema"}), ("Limited abduction left eye.", {"eom": "full"}), ("Right homonymous hemianopia on confrontation.", {}),
    ("Trace injection left eye.", {"conjunctiva_os": "white"}), ("Full thickness hole 400 microns right macula.", {}), ("Chamber 20 cells per field OD.", {}),
    ("Fundus photos taken today. Choroidal nevus left eye.", {}), ("Macular hole left eye. Scratch that, right eye.", {}),
])
def test_what_the_note_lacks_is_asked_about(text, held):
    d = empty(**held)
    assert question(d, text) or filled(text, empty(**held))[1] != held


@pytest.mark.parametrize("text,held", [
    ("There is an afferent defect in the left eye.", {"pupils_os": "2+ RAPD"}), ("Full thickness hole in the right macula.", {"macula_od": "FTMH"}), ("Corneal scar left eye. Oops, right eye.", {"cornea_od": "scar"}),
    ("Sectoral redness nasal right eye.", {"conjunctiva_od": "nasal sectoral injection"}), ("Pupil round, no APD.", {"pupils_od": "round, no APD"}),
    ("The lens is clear. Follow the light, please.", {}), ("We talked about the cataract in the right eye and he wants to wait.", {}), ("Her optometrist saw drusen in the right eye.", {}),
    ("Superficial punctate keratitis both eyes.", both(cornea="SPK")), ("Transillumination defects both eyes.", both(iris="TIDs")), ("Map dot fingerprint dystrophy both eyes.", both(cornea="ABMD")),
    ("Narrow angles both eyes.", both(anterior_chamber="narrow")), ("AC OD vitreous strand to the wound.", {"anterior_chamber_od": "vitreous strand to wound"}), ("Fields full to confrontation both eyes.", both(visual_fields="full")),
    ("The nerves are healthy, point three in each eye.", both(optic_nerve="0.3, healthy")), ("Drusen are little deposits under the retina.", {}), ("Warm compresses for the chalazion.", {}),
    ("Pupils dilated at 10:15.", {}), ("Bump on the left upper lid for three weeks.", {}), ("Child with esotropia.", {}),
])
def test_no_needless_question(text, held):
    assert not question(empty(**held), text)


@pytest.mark.parametrize("text,first,rest", [
    ("Disc hemorrhage and an inferior notch in the left eye.", {"optic_nerve_os": "disc hemorrhage"}, {"optic_nerve_os": "disc hemorrhage, inferior notch"}),
    ("Macular hole with epiretinal membrane left eye.", {"macula_os": "macular hole"}, {"macula_os": "macular hole with ERM"}),
    ("The left eye has a corneal ulcer, 2+ cell, and a posterior subcapsular cataract.", {"cornea_os": "ulcer"}, {"cornea_os": "ulcer", "anterior_chamber_os": "2+ cell", "lens_os": "PSC"}),
])
def test_the_rest_of_a_sentence_does_not_vanish_with_the_question_about_its_first_half(text, first, rest):
    d = empty(assessment_text="x")
    d.review = scribe.review(d, text, {})

    def open_(exam):
        return signing.review_submission(d, scribe.Exam(assessment_text="x", **exam), text, {}, [], medications=[], orders=[], billing=d.billing, follow_up="")["open"]

    assert open_({}) and open_(first) and not open_(rest)


def test_a_quote_mark_in_the_dictation_does_not_close_the_question():
    text = '"Horseshoe" tear at 10 right eye, sorry, left eye.'
    d = empty(assessment_text="x")
    d.review = scribe.review(d, text, {})
    assert signing.review_submission(d, scribe.Exam(assessment_text="x"), text, {}, [], medications=[], orders=[], billing=d.billing, follow_up="")["open"]


def test_the_eye_named_before_holds_until_the_next_one():
    d, got = filled("Let's look at the right eye. The cornea is clear. The lens has a cataract, 3+ nuclear. The macula has drusen. Now the left eye. The cornea is clear. The lens is clear. The macula is flat.")
    assert got == {**both(cornea="clear"), "lens_od": "cataract, 3+ nuclear", "lens_os": "clear", "macula_od": "drusen", "macula_os": "flat"}


@pytest.mark.parametrize("text,want", [
    ("Right eye shows a cup to disc of 0.5 and a swollen macula.", {"optic_nerve_od": "cup to disc of 0.5", "macula_od": "swollen"}),
    ("Left eye has a white conjunctiva and an ulcerated cornea.", {"conjunctiva_os": "white", "cornea_os": "ulcerated"}),
    ("Right eye has a flat macula and a cup of 0.4.", {"macula_od": "flat", "optic_nerve_od": "cup of 0.4"}),
    ("Right eye cornea has a scar chamber is quiet left eye cornea clear chamber quiet.",
     {"cornea_od": "scar", "anterior_chamber_od": "quiet", "cornea_os": "clear", "anterior_chamber_os": "quiet"}),
    ("Dilated: vitreous clear, macula flat OU.", both(vitreous="clear", macula="flat")),
    ("Right disc pink and a pale left disc.", {"optic_nerve_od": "pink", "optic_nerve_os": "pale"}),
    ("Left eye macula with a hole vitreous with a hemorrhage.", {"macula_os": "hole", "vitreous_os": "hemorrhage"}),
    ("Right eye chamber 2+ cell and flare lens clear left eye chamber quiet lens clear.",
     {"anterior_chamber_od": "2+ cell and flare", "lens_od": "clear", "anterior_chamber_os": "quiet", "lens_os": "clear"}),
    ("Fundus exam right eye: macula hole.", {"macula_od": "hole"}),
    ("Right eye. Macula hole. Left eye. Macula flat.", {"macula_od": "hole", "macula_os": "flat"}),
])
def test_words_in_front_of_their_structure(text, want):
    assert filled(text)[1] == want


@pytest.mark.parametrize("text", [
    "Quiet conjunctiva clear cornea deep chamber flat iris clear lens OU.",           # was filed one structure too early: "chamber flat"
    "0.3 cup flat macula normal vessels attached periphery OU.",
    "C/D of 0.4 and flat macula both eyes.", "Cornea clear with deep and quiet chamber OU.", "Lens 2+ NS and 0.4 cup OS.",
    "Chamber deep with trace vitreous cell OD.", "Left eye has a scar and an implant.", "Left eye has a nevus and a clear lens.",
    "Nerve 0.4 and drusen OS.", "Vessels normal and drusen OS.", "Left eye has a scar lens clear.", "Right and left upper lid ptosis.",
    "Disc pink swollen macula vessels normal OD.", "Right eye: disc pink swollen macula vessels normal.",      # was macula "normal"
    "Left eye cornea clear white lens vitreous clear.", "Vitreous clear swollen nerve vessels normal OS.", "Cornea clear with cloudy lens and macula flat OD.",
    "Macula flat inferior retinal detachment OS.", "Vessels normal detached retina OS.", "Left eye has an open angle and a flat iris.",
    "Trace corneal edema right eye after cataract surgery.", "Right upper and left lower lid chalazia.",
])
def test_asked_when_it_is_open_which_structure_the_words_belong_to(text):
    d, got = filled(text)
    assert not got and [i for i in scribe.review(d, text, {}) if "is not in the draft" in i.message]


@pytest.mark.parametrize("text,field", [
    ("Macula flat OU. CME OD.", "macula_od"), ("Vitreous clear OU. VH OS.", "vitreous_os"), ("Periphery flat OU. RD OD.", "periphery_od"),
    ("Conjunctiva white and quiet OU. SCH OS.", "conjunctiva_os"),
])
def test_an_abbreviation_is_a_finding(text, field):
    d, got = filled(text)
    assert field not in got and question(d, text)
    d, _ = filled(text, empty(**{field: "flat"}))
    assert question(d, text)


@pytest.mark.parametrize("text,right,missing", [
    ("Lens 2+ NS OD. Same OS.", {"lens_od": "2+ NS"}, 1), ("Lens 2+ NS OD. The left one too.", {"lens_od": "2+ NS"}, 1),
    ("Macula drusen OD. Same in both eyes.", {"macula_od": "drusen"}, 1), ("Macula drusen OD. Same finding in the fellow eye.", {"macula_od": "drusen"}, 1),
    ("Right eye: Macula hole. Periphery lattice. Left eye: same.", {"macula_od": "hole", "periphery_od": "lattice"}, 2),
    ("Right eye: lens 2+ NS. Left eye: same except posterior subcapsular cataract.", {"lens_od": "2+ NS"}, 2),
])
def test_the_same_in_the_other_eye(text, right, missing):
    d, got = filled(text)
    assert got == right and len(said_findings.quoted(question(d, text)[0].message)) == missing


@pytest.mark.parametrize("text", ["Macula flat OD. Same drops OS.", "Angles open. VH 4 OU.", "Macula flat OD. Same OCT as last time OS."])
def test_what_is_no_finding_of_the_other_eye(text):
    assert not question(filled(text)[0], text)


def test_a_finding_in_front_of_a_test_that_was_done():
    assert question(empty(), "CME OS, OCT done.") and not question(empty(), "OCT macula: CME OS.")


@pytest.mark.parametrize("text", [
    "Left eye: chamber 1+ cell, vitreous clear, nerve 0.4, macula drusen, vessels normal, periphery lattice.",
    "OD: cornea inferior SPK, AC deep, lens 2+ NS.",
])
def test_a_filed_finding_is_not_blamed_for_its_neighbours_words(text):
    d, _ = filled(text)
    assert not [i for i in scribe.review(d, text, {}) if i.field.startswith(("findings", "macula", "optic", "cornea", "anterior", "periphery"))]


@pytest.mark.parametrize("text,field", [                       # "left" = still there, "right" = exactly or yes
    ("Right eye post op week one. Trace cell left in the anterior chamber.", "anterior_chamber_os"), ("No fluid left in the macula.", "macula_os"),
    ("Vitreous few cells left.", "vitreous_os"), ("Horseshoe tear right at 12 in the periphery.", "periphery_od"), ("Hemorrhage right on the disc.", "optic_nerve_od"),
    ("Right, the macula is flat.", "macula_od"), ("All right cornea clear.", "cornea_od"), ("Macula flat all right.", "macula_od"),
])
def test_left_and_right_that_are_no_eye(text, field):
    assert field not in filled(text)[1]


@pytest.mark.parametrize("text,field", [
    ("Chamber quiet both eyes. The right eye still has a little inflammation, continue the drops.", "anterior_chamber_od"),
    ("Lens clear both eyes. The left one is cloudy, vision 20/50.", "lens_os"), ("Macula flat both eyes. The wrinkle in the left eye explains the vision.", "macula_os"),
    ("Macula dry both eyes. Discs pink both eyes. The right eye is leaking again, plan Vabysmo.", "macula_od"),
    ("Lens clear both eyes. Macula flat both eyes. The right eye looks swollen centrally and the vision went down, so injection today.", "macula_od"),
    ("Macula dry both eyes. The left looks wet again, follow up in 4 weeks.", "macula_os"), ("Chamber deep both eyes. The left is shallower, plan laser iridotomy.", "anterior_chamber_os"),
    ("Iris round both eyes. The left is stuck down from the surgery.", "iris_os"), ("Left retina looks thick, vision 20/50. Macula flat both eyes.", "macula_os"),
    ("Lens clear both eyes. The posterior capsule is hazy.", "lens_os"), ("Macula flat both eyes. The foveal reflex is lost.", "macula_os"),
    ("Cornea clear both eyes. Lens clear both eyes. Endothelium has folds.", "cornea_os"), ("Lens 2+ NS both eyes. Macula flat both eyes. The left is more like 3+.", "lens_os"),
    ("Lens clear both eyes. Discs pink both eyes. A few spokes nasally.", "lens_os"),
])
def test_normal_is_not_filed_beside_a_remark_with_a_plan_or_vision(text, field):
    d, got = filled(text)
    assert field not in got and question(d, text)


@pytest.mark.parametrize("rest", ["Vision 20/40 left eye. Pressure 15 right eye, 16 left eye.", "She had cataract surgery in the left eye last year.", "The left eye is 20/40. The right eye is comfortable.",
                                  "Start timolol in the left eye. Return in 4 weeks.", "SLT performed left eye today, 100 spots, no complications."])
def test_what_says_nothing_about_the_exam_casts_no_doubt(rest):
    assert filled("Cornea clear both eyes. " + rest)[1] == both(cornea="clear")


def test_one_question_for_all_of_them_until_the_note_holds_every_one():
    text = "Lens 2+ nuclear sclerosis right eye, sorry, left eye. The nerves are pink, the left one a little pale."
    d = empty(assessment_text="cataract")
    (item,) = question(d, text)
    assert item.kind in scribe.BLOCKING and "nuclear sclerosis" in item.message and "left one a little pale" in item.message
    d.review = scribe.review(d, text, {})

    def still(**exam):
        rep = signing.review_submission(d, scribe.Exam(assessment_text="cataract", **exam), text, {}, [], medications=[], orders=[], billing=d.billing, follow_up="")
        return [i for i in rep["items"] if i["field"] == said_findings.FIELD]

    assert still() and still(lens_os="2+ nuclear sclerosis") and still(cornea_od="clear", cornea_os="clear")
    assert not still(lens_os="2+ nuclear sclerosis", optic_nerve_od="pink", optic_nerve_os="a little pale")


def test_no_finding_of_38_correct_visits_can_vanish_unnoticed():
    """Take one finding out of a correct note at a time: either it comes back by itself, word for word where it belongs, or somebody is asked."""
    healthy = re.compile(r"\b(clear|quiet|flat|normal|deep|attached|sharp|round|reactive|white|healthy|open|full|pink|intact|dry|no)\b", re.I)
    silent, tried = [], 0
    for name, v in VISITS.items():
        before = {(i.field, i.message) for i in scribe.review(draft(v), v["say"], {})}
        for field, value in draft(v).findings.model_dump().items():
            if not value or healthy.search(str(value)) or field.startswith(("iop", "va", "assessment", "plan")) or field == "test_results" and all(p.ours for p in test_results.pieces(v["say"])):      # today's OCT stands beside the scan
                continue
            d = draft(v)
            setattr(d.findings, field, None)
            d.evidence = [e for e in d.evidence if e.field != field]
            tried += 1
            asked = {(i.field, i.message) for i in scribe.review(d, v["say"], {})} - before
            if not asked and field not in filled(v["say"], d)[1]:
                silent.append((name, field, value))
    # shortcut: what a perimetry test showed is not read as an exam finding
    assert tried > 40 and {f[:-3] for _, f, _ in silent} <= {"visual_fields"} and len(silent) <= 1, silent


@pytest.mark.parametrize("name", list(VISITS))
def test_an_exam_the_provider_left_empty_is_filled_with_nothing_extra(name):
    v, want = VISITS[name], draft(VISITS[name]).findings.model_dump()
    _, got = filled(v["say"])
    assert not [(k, got[k]) for k in got if not want.get(k)]


@pytest.mark.parametrize("text", ["Right eye and left eye antireure chamber deep and quiet. Lens clear both eyes.", "Left eye and right eye antireure chamber deep and quiet. Lens clear both eyes."])
def test_a_misheard_finding_between_two_eyes_is_still_quoted(text):
    assert "antireure chamber deep and quiet" in " ".join(said_findings.lost(text, filled(text)[0].findings))


# ---- what one press may file --------------------------------------------------------------------------------------------------------
def offered(text, **have):
    d, _ = filled(text)
    for k, v in have.items():
        setattr(d.findings, k, v)
    got, rest = said_findings.lines(text, d.findings, said_findings.lost(text, d.findings))
    return {(x["structure"], x["eye"] or "?" + "/".join(x["eyes"]), x["words"]) for x in got}, rest


@pytest.mark.parametrize("text, want", [
    ("Macular right eye intermediate drusen, no fluid.", {("macula", "OD", "intermediate drusen, no fluid")}),
    ("Anterior chamber's deep and quiet, both eyes.", {("anterior_chamber", "OU", "deep and quiet")}),
    ("Pterygium nasal.", {("conjunctiva", "?OD/OS", "Pterygium nasal")}),
    ("Antireure chamber deep and quiet both eyes.", {("anterior_chamber", "OU", "deep and quiet")}),      # a strange word before it, but "both eyes" was said
])
def test_a_spoken_line_is_offered(text, want):
    assert filled(text)[1] == {}, "nothing is filed without the press"
    assert offered(text)[0] == want


@pytest.mark.parametrize("text, never", [
    ("Macular right eye flat. She says the right one is blurry, scar there.", "flat"),                         # normal beside something abnormal
    ("In January macular right eye flat.", "flat"), ("Before surgery macular right eye edema.", "edema"),       # another day
    ("Mother's macular right eye drusen.", "drusen"), ("Macular right eye possible drusen.", "possible drusen"),
    ("Vitelliform lesion right eye.", "lesion"), ("Macular right eye flat, same OS.", "same"),
    ("Assessment: macular right eye edema.", "edema"), ("We discussed it, assessment, macular right eye edema.", "edema"),
])
def test_what_is_not_offered(text, never):
    assert not [x for x in offered(text)[0] if never in x[2] and not x[1].startswith("?")], offered(text)


# from the review: speech runs two eyes into one sentence
@pytest.mark.parametrize("said, eye, never", [
    ("right eye, conjunctiva quiet, cornea clear, lens 2 plus nuclear sclerosis, then left eye, conjunctiva injected, cornea ulcer, lens clear", "OD", ("injected", "ulcer")),
    ("Right eye, nerve pink, macula flat, periphery attached, then the left eye, nerve pink, macula flat, periphery horseshoe tear at 2 o'clock", "OD", ("tear",)),
    ("right eye, cornea clear, lens 2 plus NS, macula edema left eye, cornea scar, lens 1 plus NS, macula flat", "OS", ("edema",)),
    ("right eye, cornea clear, lens 2 plus NS, macula edema left eye, cornea scar, lens 1 plus NS, macula flat", "OD", ("scar", "1 plus")),
    ("OD, cornea clear, macular flat, OS the same but with macular drusen", "OD", ("drusen",)),
    ("Right eye, macula flat, periphery attached, and now the left eye, macula off, periphery detachment superotemporal", "OD", ("detachment", "off")),
    ("right eye, cornea clear, macula flat, okay lefty, cornea scar, macula edema", "OD", ("scar", "edema")),
    ("anterior chamber deep and quiet, right eye trace flare, left lens clear, right eye lens PC IOL, left", "OD", ("PC IOL",)),
    ("Right, cornea scar, macula edema left eye, cornea clear, macula flat", "OS", ("edema",)),
])
def test_the_eye_changes_in_the_middle_of_a_sentence(said, eye, never):
    text = said + ". Assessment, disease. Plan, observe."
    d, filed = filled(text)
    assert not [k for k, v in filed.items() if k.endswith(eye.lower()) and any(w in v for w in never)], filed
    got, rest = offered(text)
    assert not [x for x in got if x[1] in (eye, "OU") and any(w in x[2] for w in never)], got


@pytest.mark.parametrize("text", [
    "Macular right eye cysts, assessment, DME. That should be left eye. Plan, eylea.", "Macular right eye edema. Assessment, DME. Sorry, I meant the left eye.",
    "Macular right eye edema. Assessment, DME. No, not right, left.", "Lens's 3 plus NS right eye. Assessment, cataract. No, 2 plus.", "Optic nerve's 0.8 right eye. Assessment, glaucoma. That cup should be 0.6.",
    "Macular drusen right eye. Lens clear both eyes. The drusen are on the left actually.", "Macular drusen right eye. Assessment, AMD. I got the eyes reversed.",
    "Chamber's 2 plus cell right eye. Now quiet.", "Macular edema right eye. Dry today.", "Corneal ulcer right eye. Healed now.",
    "macular right eye flat. The swelling has been there for three weeks.", "cornea's clear right eye. It has been cloudy for two weeks.",
    "Macular right eye drusen. Seen on OCT.", "Macular right eye drusen. According to the referral."])
def test_what_is_said_later_takes_the_line_back(text):
    assert not filled(text)[1] or "lens_od" in filled(text)[1], filled(text)[1]
    assert not [x for x in offered(text)[0] if x[0] != "lens" or "3" in x[2]], offered(text)


def test_the_place_stays_in_the_words():
    assert offered("superior disc hemorrhage left eye, assessment, glaucoma, plan, latanoprost")[0] <= {("optic_nerve", "OS", "superior disc hemorrhage"), ("optic_nerve", "?OD/OS", "superior disc hemorrhage")}
    assert "Inferior" in str(filled("Inferior nerve notch left eye.")[1])


@pytest.mark.parametrize("text, words", [
    ("Slit lamp assessment, cornea's scarred right eye, lens 2 plus NS both eyes. Assessment, scar.", "scarred"),
    ("posterior segment assessment, macular hole right eye, periphery flat, assessment, hole", "macular hole right eye"),
    ("vision 20/20 both eyes, cornea's clear both eyes, macular flat both eyes. Assessment, healthy.", "clear"),
])
def test_nothing_of_the_exam_is_silent(text, words):
    d, filed = filled(text)
    assert words in str(filed) + str(said_findings.lost(text, d.findings))


def test_words_nobody_filed_stay_asked_when_their_field_was_filled_with_others():
    text = "Cornea right eye shows a strange swirl. Corneal scar right eye. Assessment: scar."
    d, _ = filled(text)
    d.findings.cornea_od = "Corneal scar"
    assert "Cornea right eye shows a strange swirl" in str(said_findings.lost(text, d.findings))


def test_an_unplaced_finding_is_quoted_beside_the_lines():
    got, rest = offered("Macular right eye intermediate drusen. Optic nerve, 0.3 pink and shark both eyes.")
    assert got == {("macula", "OD", "intermediate drusen")} and rest == ["Optic nerve, 0.3 pink and shark both eyes"]


def test_a_full_field_is_never_offered():
    # one eye taken: the other alone is not offered for words without an eye, they were most likely about the first
    assert offered("Pterygium nasal.", conjunctiva_od="white") == (set(), ["Pterygium nasal"])
    assert offered("Lens's right eye 2 plus nuclear sclerosis. Posterior capsule hazy.")[0] == {("lens", "OD", "2 plus nuclear sclerosis")}
    assert offered("Antireure chamber deep and quiet both eyes.", anterior_chamber_od="1+ cell")[0] == {("anterior_chamber", "OS", "deep and quiet")}
    assert offered("Pterygium nasal.", conjunctiva_od="white", conjunctiva_os="white")[0] == set()
    assert not [x for x in offered("Macular right eye intermediate drusen.", macula_od="flat")[0]]


@pytest.mark.parametrize("name", list(VISITS))
def test_pressing_the_lines_of_a_correct_visit_writes_nothing_extra(name):
    """Every exam field emptied: what is offered with an eye goes only where the correct note has something too."""
    v, want = VISITS[name], draft(VISITS[name]).findings.model_dump()
    got, _ = said_findings.lines(v["say"], empty().findings, said_findings.lost(v["say"], empty().findings))
    for x in got:
        for e in {"OU": ("od", "os"), None: ()}.get(x["eye"], ((x["eye"] or "").lower(),)):
            assert want.get("eom" if x["structure"] == "eom" else f"{x['structure']}_{e}"), x


def test_long_and_odd_input_is_quick():
    for text in ["cornea clear " * 3000, "Cornea clear both eyes. " * 1500, "and " * 8000, "2+ cell, " * 2500, "Lens " + " " * 20000 + "x", "cornea clear lens clear " * 1500, "x" * 30000, "no scar " * 4000, "All the same OS. Lens 2+ NS OD. " * 600,
                 "".join(f"Vitreous {i}+ cell right eye. Chamber {i}+ cell right eye. " for i in range(600))]:
        t = time.time()
        said_findings.read(text)
        assert time.time() - t < 10, text[:30]


def eyed(text, **have):
    got, rest = offered(text, **have)
    return [x for x in got if x[1][0] != "?"], rest


@pytest.mark.parametrize("text", [
    "No cell, flare, or KP right eye.", "Both eyes, chamber deep and quiet, no cell, flare, or KP, iris normal.", "No breaks, holes, or lattice both eyes.", "No tears, holes or lattice right eye.",
    "There are no retinal tears, vitreous cells, or disc edema right eye.", "No corneal KP, lid blepharitis, or iris nodules both eyes.", "No evidence of macular edema, retinal detachment, or vitreous hemorrhage right eye.",
    "Left eye has no corneal scar, cataract, or macular drusen.", "Chamber deep and quiet right eye, no cell, KP, or flare."])
def test_a_no_is_for_the_whole_list(text):
    r = filled(text)[1]
    assert not any(re.search(r"KP|flare|holes|edema|nodules|hemorrhage|drusen|cataract", v) and not re.search(r"\bno\b", v, re.I) for v in r.values()), r
    got, rest = offered(text)
    assert not [x for x in got if re.search(r"KP|flare|holes|edema|nodules|hemorrhage|drusen|cataract", x[2]) and not re.search(r"\bno\b", x[2], re.I)], got


@pytest.mark.parametrize("text, line", [
    ("Macula right eye drusen, no fluid, macula left eye fluid.", ("macula", "OS", "fluid")), ("No corneal staining right eye, corneal staining left eye two plus.", ("cornea", "OS", "corneal staining two plus")),
    ("No tear right eye, lattice right eye.", ("periphery", "OD", "lattice"))])
def test_and_ends_where_something_new_begins(text, line):
    assert line in eyed(text)[0] or filled(text)[1].get(f"{line[0]}_{line[1].lower()}") == line[2]


@pytest.mark.parametrize("text, never", [
    ("Past ocular history, amblyopia left eye, corneal abrasion right eye, chalazion left upper lid. Cornea clear both eyes.", "abrasion|chalazion"),
    ("Last month he had iritis left eye, posterior synechiae left eye, trace cell left eye. Today chamber quiet both eyes.", "synechiae|cell"),
    ("Post op, last week cornea two plus edema right eye, chamber two plus cell right eye, this week cornea clear right eye, chamber trace cell right eye.", "two plus"),
    ("On Monday cornea abrasion right eye, chamber trace cell right eye.", "."), ("In January cornea clear right eye, macula edema right eye, nerve 0.4 right eye.", "."),
    ("Return precautions for retinal detachment left eye, vitreous hemorrhage left eye.", "."), ("Goal, cornea clear right eye, macula dry right eye.", "."), ("We want cornea clear right eye, macula dry right eye.", "."),
    ("The optometrist reported macula drusen left eye, disc 0.8 left eye.", ".")])
def test_another_day_or_a_goal_is_so_for_the_whole_sentence(text, never):
    r, (got, _) = filled(text)[1], eyed(text)
    assert not [v for v in [*r.values(), *(x[2] for x in got)] if re.search(never, v)], (r, got)


def test_the_words_annual_exam_are_no_other_day():
    assert ("lids", "OU", "normal") in eyed("Annual diabetic eye exam, no complaints, lids and lashes normal both eyes, cornea clear both eyes.")[0]


@pytest.mark.parametrize("text", [
    "Right eye, cornea scar, lens 2 plus NS, opposite eye, cornea clear, lens PCIOL.", "Right eye, cornea scar, macula drusen, second eye, lens PCIOL, periphery lattice.", "Right eye, cornea scar, lens 2 plus NS, contralateral, lens PCIOL."])
def test_the_opposite_eye_is_not_the_first_one(text):
    r, (got, _) = filled(text)[1], eyed(text)
    assert "PCIOL" not in str(r.get("lens_od", "")) and not [x for x in got if x[1] == "OD" and "PCIOL" in x[2]], (r, got)


@pytest.mark.parametrize("fix", [
    "Excuse me, left eye.", "Wrong side, it is the left.", "Or rather the left eye.", "I should have said left.", "Let me fix that, left eye.", "Please change right to left.", "Switch the right and the left.", "Delete the edema.", "Disregard."])
def test_a_late_correction_in_other_words(fix):
    text = "Macula edema right eye. Assessment DME. " + fix
    assert not filled(text)[1].get("macula_od") and not eyed(text)[0]


def test_a_plan_about_the_eye_is_no_correction():
    for plan in ("Switch the left eye to latanoprost.", "Call the retina clinic about the right eye.", "Change to one drop at night."):
        assert filled("Macula edema right eye. Assessment DME right eye. Plan observe. " + plan)[1]["macula_od"] == "edema"


def test_angle_words_are_never_the_vitreous():
    assert not [x for x in offered("Angle open four plus pigment both eyes.")[0] if x[0] == "vitreous"]


def asked(text):
    """What the review shows for a dictation the note holds nothing of: the exam question's lines, its unplaced quotes, and the fields of the other questions."""
    items = coverage.unfiled(empty(assessment_text="x"), text)
    words = [q for _, f, m in items if f == said_findings.FIELD for q in said_findings.quoted(m)]
    got, rest = said_findings.lines(text, empty().findings, words)
    return [(x["structure"], x["eye"] or "?", x["words"]) for x in got], rest, {f for _, f, _ in items} - {said_findings.FIELD}


@pytest.mark.parametrize("text, want", [
    ("Diabetic retinopathy follow up, macula OD center involving edema with hard exudates, macula OS microaneurysms, no edema. Periphery both eyes scattered dot blot hemorrhages, no neovascularization.",
     [("macula", "OD", "center involving edema with hard exudates"), ("macula", "OS", "microaneurysms, no edema"), ("periphery", "OU", "scattered dot blot hemorrhages, no neovascularization")]),
    ("Macula OS trace subretinal fluid, less than last time. Macula OD dry, few drusen.", [("macula", "OS", "trace subretinal fluid, less than last time"), ("macula", "OD", "dry, few drusen")]),
    ("Referred for suspicious nerves. Optic nerve OD 0.7 with a disc hemorrhage at 7 o'clock, optic nerve OS 0.6.", [("optic_nerve", "OD", "0.7 with a disc hemorrhage at 7 o'clock"), ("optic_nerve", "OS", "0.6")])])
def test_a_lesion_is_shown_as_a_line_of_its_eye(text, want):
    got, rest, others = asked(text)
    assert got == want and not rest and not others


@pytest.mark.parametrize("text, line", [
    ("Antirior, chamber quiet, both eyes.", ("anterior_chamber", "OU", "quiet")), ("Lids mild, meibomian, gland dysfunction both eyes.", ("lids", "OU", "mild, meibomian gland dysfunction")),
    ("Macula flat both eyes, nurse healthy, 0.3 both eyes.", ("macula", "OU", "flat")), ("Cornea trace inferior staining both eyes, tear breakup time 5 seconds.", ("cornea", "OU", "trace inferior staining")),
    ("Pressure 14 right, 15 left, cornea clear OU, lens 1 plus and SOU, macula, flat OU, OCT-nerf today is stable.", ("macula", "OU", "flat"))])
def test_both_eyes_that_were_said_are_not_asked_for(text, line):
    assert line in eyed(text)[0] and not [x for x in offered(text)[0] if x[1][0] == "?" and x[0] == line[0]]


@pytest.mark.parametrize("text", [
    "Chambr quiet right eye, chambr trace cell left eye.", "Macula right eye drusen, sorry, left eye.", "Lens clear right eye, 2 plus NS other eye.", "Macula drusen right eye left eye.",
    "Left eye, lens clear, periphery horseshoe tear at 2 for the OD, lens clear, periphery attached."])
def test_two_eyes_that_compete_are_never_chosen(text):
    assert not [x for x in asked(text)[0] if x[1] != "?" and re.search("drusen|tear|cell|NS", x[2]) and x[1] != {"Chambr": "OS"}.get(text.split()[0])]


@pytest.mark.parametrize("text", [
    "Rule out, macula hole right eye, retinal tear right eye.", "Negative for corneal edema right eye, macular edema right eye.", "Risks. Retinal detachment right eye.", "Warning signs. New floaters. Retinal tear right eye.",
    "At the March visit, cornea clear right eye, macula edema right eye, periphery lattice right eye.", "In the hospital, chamber hyphema right eye, vitreous hemorrhage right eye.", "Problem list: lattice both eyes. Macular hole right eye.",
    "Call for signs of infection, corneal ulcer right eye, hypopyon right eye.", "He wants to know about corneal scar left eye, macular hole right eye.", "Lens 2 plus NS right eye no 3 plus right eye."])
def test_a_lesion_nobody_saw_today_is_quoted_not_offered(text):
    got, rest, others = asked(text)
    assert not got and (rest or others)


@pytest.mark.parametrize("text, words, other", [
    ("Macular edema right eye, Avastin injected in the right eye today.", "Macular edema right eye", "procedures[intravitreal injection]"),
    ("Horseshoe tear at 10 OD, refer to retina.", "Horseshoe tear at 10 OD", "orders[referral]")])
def test_an_instruction_in_the_same_sentence_does_not_hide_the_finding(text, words, other):
    got, rest, others = asked(text)
    assert other in others and (got or any(words in q for q in rest))


def test_a_misheard_structure_is_held_by_its_words_only():
    text = "Macula flat both eyes, nurse healthy, 0.3 both eyes."
    flat = both(macula="flat")
    assert said_findings.lost(text, empty(**flat).findings) and not said_findings.lost(text, empty(**flat, **both(optic_nerve="healthy, 0.3")).findings)


@pytest.mark.parametrize("text", [
    "Corneal ulcer left eye, I don't see it.", "Corneal infiltrate right eye, I do not see one.", "Vitreous hemorrhage left eye, not that I can see.", "Macular edema left eye, OCT shows none.", "Macular edema left eye, but OCT is dry.",
    "Retinal tear left eye. No retinal tear left eye.", "Retinal tear left eye. No tear today.", "Macular edema left eye. OCT shows none today.", "Macular hole right eye. Hole closed on OCT.", "Corneal ulcer left eye. Today the left cornea is clear.",
    "Macular edema both eyes, the left one resolved.", "Retinal tear both eyes, left eye old and lasered.", "Macular hole left eye, says the optometrist.", "Retinal detachment right eye, status post scleral buckle, attached.",
    "Corneal ulcer right eye. It is the left eye that has the ulcer.", "Corneal ulcer right eye. My mistake, left eye.", "Macular edema, not the left eye.", "Macula hemorrhage left eye. I don't see any.", "In the past, corneal ulcer left eye.",
    "At age twelve, corneal ulcer left eye.", "His wife, macular hole left eye.", "Vitrectomy next week for vitreous hemorrhage."])
def test_a_finding_taken_back_in_the_next_words_is_not_offered(text):
    got, rest, others = asked(text)
    assert not got and (rest or others) and not [v for v in filled(text)[1].values() if re.search("ulcer|edema|tear|hole|hemorrhage|detachment", v)]


@pytest.mark.parametrize("text", [
    "Disc edema left eye, MRI brain and orbits.", "Vitreous hemorrhage left eye, B scan ordered.", "Macular edema left eye, inject Eylea.", "Stop aspirin, hyphema right eye.", "Corneal ulcer right eye, blepharitis both eyes."])
def test_an_instruction_nobody_else_asks_about_stays_in_the_question(text):
    assert any(text in m for _, _, m in coverage.unfiled(empty(assessment_text="x"), text))


@pytest.mark.parametrize("text", ["Right so macular edema.", "Right there is a macular hole.", "Right we have corneal edema.", "Right so cornea scar.", "Retinal tear, lattice both eyes.", "Macular edema, ERM both eyes.", "Pressure 32 right eye, corneal edema, left eye fine."])
def test_an_eye_nobody_said_is_not_chosen(text):
    assert not [x for x in asked(text)[0] if x[1] != "?"] and not filled(text)[1]


@pytest.mark.parametrize("text", [
    "Right eye and left eye corneal edema.", "Right eye, left eye, macular edema.", "Left and right eye macular edema.", "In the right eye and in the left eye there is macular edema.", "Vitreous hemorrhage, right eye and left corneal ulcer.",
    "Lens clear, in the right eye and left hypopyon."])
def test_two_eyes_before_one_finding_are_asked_about(text):
    assert {x[1] for x in asked(text)[0]} == {"?"} and not filled(text)[1]


@pytest.mark.parametrize("text", [
    "Right eye corneal edema, hypopyon, right eye, macular hole, left eye.", "Left eye corneal scar, lens clear, both eyes, macular hole, right eye."])
def test_an_eye_said_after_the_finding_wins_over_the_one_at_the_beginning(text):
    assert ("macula", "?", "macular hole") in asked(text)[0]


@pytest.mark.parametrize("after", ["B scan shows no detachment.", "We are not going to inject today.", "The pain resolved.", "Symptoms are gone."])
def test_a_denial_of_something_else_leaves_the_finding(after):
    assert filled("Vitreous hemorrhage right eye. " + after)[1] == {"vitreous_od": "hemorrhage"}


def test_a_finding_beside_an_eye_called_normal_is_never_lost():
    """Several questions had the same field, and scribe.review keeps one of them: the detachment was gone without a word."""
    said = ["Disc is swollen right eye", "Retinal detachment inferiorly right eye", "Diffuse hemorrhages in all four quadrants right eye", "Macula has cystoid edema right eye"]
    text = ". ".join(said) + ". The left fundus is normal."
    r = empty(assessment_text="x")
    items = scribe.review(r, text, {})
    assert all(any(q in i.message for i in items) for q in said), items


ULCER = ("Contact lens wearer, slept in lenses, painful right eye since yesterday, lidsod mild swelling, conjunctiva OD 3 plus injection, cornea OD 2, by 2 millimeter central infiltrate with overlying epithelial defect, "
         "cornea OS clear, acod1 plus cell, No hypopyon. Assessment: corneal ulcer right eye.")
UVEITIS = ("Red painful left eye with light sensitivity for four days. She had one episode two years ago in the right eye, conjunctiva, OS 2 plus ciliary flush, cornea, OS fine, keratic precipitates, anterior chamber, OS 3 plus cell, "
           "1 plus flare, No hypopyon, anterior chamber OD quiped, irisOSNoSinechi, assessment, acute anterior uvades, left eye.")


@pytest.mark.parametrize("text, want", [      # the first two as the speech engine wrote them
    (ULCER, [("conjunctiva", "OD", "3 plus injection"), ("cornea", "OD", "2, by 2 millimeter central infiltrate with overlying epithelial defect"), ("cornea", "OS", "clear")]),
    (UVEITIS, [("conjunctiva", "OS", "2 plus ciliary flush"), ("cornea", "OS", "fine, keratic precipitates"), ("anterior_chamber", "OS", "3 plus cell, 1 plus flare, No hypopyon")]),
    ("Red right eye since Monday, vision 20/40 right, 20/20 left, conjunctiva OD 2 plus flush, cornea OU clear.", [("conjunctiva", "OD", "2 plus flush"), ("cornea", "OU", "clear")]),
    ("Something hit the left eye yesterday while grinding metal, conjunctiva OS injected, cornea OS metallic foreign body, chamber OS quiet.", [("conjunctiva", "OS", "injected"), ("cornea", "OS", "metallic foreign body"), ("anterior_chamber", "OS", "quiet")]),
    ("Cataract surgery right eye two weeks ago, no pain, cornea OD clear, chamber OD trace cell, macula OU flat.", [("cornea", "OD", "clear"), ("anterior_chamber", "OD", "trace cell"), ("macula", "OU", "flat")])])
def test_the_history_in_the_same_breath_does_not_take_the_lines(text, want):
    """Commas instead of full stops: the pain is from yesterday, the exam is not. Offered, never filed without a press."""
    assert sorted(eyed(text)[0]) == sorted(want) and not filled(text)[1]


@pytest.mark.parametrize("text", [
    "She had one episode two years ago in the left eye, conjunctiva OS injected, cornea OS keratic precipitates, chamber OS 3 plus cell, iris OS synechiae.",
    "She had an attack last year, chamber OD 3 plus cell, cornea OD KP, iris OD synechiae.", "One attack last year in the right eye, chamber OS 3 plus cell, cornea OS KP, iris OS synechiae, treated with prednisolone.",
    "Two weeks ago painful right eye, cornea OD ulcer, chamber OD hypopyon.", "On Monday she had pain in the right eye, conjunctiva injected right eye, chamber trace cell right eye.",
    "Painful right eye since yesterday, went to the ER, conjunctiva OD injected, chamber OD hypopyon.", "Red eye since last week, seen elsewhere, conjunctiva OD injected, cornea OD infiltrate.",
    "Red eye since yesterday like her mother, conjunctiva OD injected.", "Her daughter has a red eye since yesterday, conjunctiva OD injected, cornea OD clear.", "Last visit red right eye, conjunctiva OD injected, cornea OD infiltrate.",
    "Pain in the right eye since surgery last week, cornea OD edema, chamber OD 2 plus cell yesterday, today clear.", "Painful left eye last year, cornea OS infiltrate, chamber OS 2 plus cell, iris OS synechiae, today quiet.",
    "Cataract surgery two weeks ago right eye, cornea OD edema, chamber OD 2 plus cell, lens OD centered, at that time."])
def test_an_exam_of_another_day_in_the_same_breath_is_only_quoted(text):
    got, rest = eyed(text)
    assert not got and rest and not filled(text)[1]


# found by a reviewer: an old exam, or the first days of this one, told in the same breath as the complaint
@pytest.mark.parametrize("text", [
    "Red painful left eye since Monday, chamber OS 1 plus cell, pred forte started, chamber OS trace cell.", "Painful left eye since Monday, cornea OS ulcer, cornea OS clear.",
    "Red left eye since Monday, chamber OS 2 plus cell. Slit lamp, chamber OS quiet.",
    "Painful left eye since Monday, cornea OS abrasion at onset, conjunctiva OS injected.", "Painful left eye since Monday, cornea OS abrasion at first, conjunctiva OS injected.",
    "Painful left eye since Monday, cornea OS abrasion, she recovered, conjunctiva OS white.", "Iritis started two years ago in the left eye, chamber OS 2 plus cell, iris OS synechiae, cornea OS KP.",
    "Red right eye since Sunday, urgent care, conjunctiva OD injected, cornea OD abrasion.", "Red right eye since Sunday, conjunctiva OD injected, cornea OD abrasion by the ER.",
    "Red right eye since Sunday, conjunctiva OD injected, cornea OD abrasion, that was on Monday.", "Red right eye since Sunday, at presentation cornea OD ulcer, chamber OD hypopyon.",
    "Two attacks last year, one in the right eye, chamber OD 2 plus cell, iris OD synechiae, cornea OD KP.", "Hit in the right eye last year, chamber OD hyphema, iris OD tear, periphery OD flat.",
    "Hit in the right eye last week, chamber OD hyphema, cornea OD clear, lens OD clear, macula OD flat. Hyphema gone.", "Her boy has a red right eye since Sunday, conjunctiva OD injected, cornea OD clear.",
    "Red right eye since Sunday, cornea OD ulcer can happen, conjunctiva OD injected."])
def test_an_earlier_exam_gives_itself_away(text):
    got, rest = eyed(text)
    assert not got and rest and not filled(text)[1]


# found by a second reviewer
@pytest.mark.parametrize("text, want", [
    ("Pain left eye since Monday, left eye, conjunctiva injected, cornea ulcer, chamber cell, right eye, all quiet.", [("conjunctiva", "OS", "injected"), ("cornea", "OS", "ulcer"), ("anterior_chamber", "OS", "cell")]),
    ("Flashes right eye since Sunday, right eye, vitreous PVD, periphery horseshoe tear at 2, left eye, attached.", [("vitreous", "OD", "PVD"), ("periphery", "OD", "horseshoe tear at 2")]),
    ("Pain left eye since Monday, left eye, cornea ulcer, right eye, scar.", [("cornea", "OS", "ulcer")]),
    ("Painful left eye since Monday. Conjunctiva injected, cornea ulcer, chamber cell, right eye, all quiet.", []),
    ("Pain left eye since Monday, slit lamp shows cornea OS ulcer, chamber OS quiet.", [("cornea", "OS", "ulcer"), ("anterior_chamber", "OS", "quiet")])])
def test_the_eye_said_next_does_not_take_the_finding(text, want):
    assert sorted(eyed(text)[0]) == sorted(want)


@pytest.mark.parametrize("text, lost", [
    ("Flashes right eye since Monday, the right macula is flat, there is a tear in the periphery.", "tear"), ("Pain right eye since Monday, the right cornea is clear, there is 2 plus cell in the chamber.", "cell"),
    ("The right cornea is clear, there is cell in the chamber.", "cell"), ("Red left eye since Sunday, the left cornea is clear, there are follicles, there is discharge.", "follicles")])
def test_there_is_a_finding_in_an_exam_is_no_small_talk(text, lost):
    d = filled(text)[0]
    assert [i for i in question(d, text) if lost in i.message]


@pytest.mark.parametrize("text", [
    "Red painful right eye for a week last month, cornea OD dendrite, conjunctiva OD injected.", "Red right eye for ten days last year, conjunctiva OD ciliary flush, chamber OD 2 plus cell, iris OD synechiae.",
    "Pain and photophobia left eye for two weeks two years ago, cornea OS KP, chamber OS 2 plus cell, iris OS synechiae.", "Fell on Friday three years ago, chamber OD hyphema, iris OD tear, conjunctiva OD injected.",
    "Cataract surgery right eye last month, lens OD 3 plus nuclear sclerosis, macula OD flat.", "Pain left eye since Monday, cornea OS ulcer on her initial exam, chamber OS quiet.",
    *(f"Painful right eye since Monday, contact lens wearer, conjunctiva OD 3 plus injection, cornea OD 2 mm ulcer. {later}" for later in (
        "Exam today: quiet eye.", "On my exam the eye is white and quiet.", "Today vision 20/20, eye white and quiet, patient happy.", "Recheck today, epithelium healed.", "Day four of moxifloxacin, eye white.",
        "Only a faint scar remains.", "We used moxifloxacin and it went away.", "My partner saw her.", "Here for recheck.", "Finished antibiotics, here for final check."))])
def test_an_exam_that_is_over_is_only_quoted(text):
    got, rest = eyed(text)
    assert not got and rest


def test_a_plan_without_its_heading_leaves_the_lines():
    said = "Painful right eye since Monday, contact lens wearer, conjunctiva OD 3 plus injection, cornea OD 2 mm ulcer. "
    for plan in ("Start moxifloxacin hourly today. Recheck tomorrow.", "Culture taken today. Return in two days.", "Corneal scraping and cultures sent.", "Vision 20/80 right eye. Assessment: corneal ulcer right eye. Plan: better hygiene, exam tomorrow."):
        assert ("cornea", "OD", "2 mm ulcer") in eyed(said + plan)[0], plan


# found by a third reviewer
@pytest.mark.parametrize("text, want", [
    ("Painful right eye since yesterday, contact lens wearer, conjunctiva OD 3 plus injection, cornea OD 2 mm ulcer, chamber OD trace cell, culture sent, moxifloxacin hourly.", [("conjunctiva", "OD", "3 plus injection"), ("cornea", "OD", "2 mm ulcer"), ("anterior_chamber", "OD", "trace cell")]),
    ("Doing well. Chamber left eye 1 plus cell, start prednisolone four times a day, return tomorrow.", [("anterior_chamber", "OS", "1 plus cell")]),
    ("Painful right eye since yesterday, cornea OD 2 mm ulcer, moxifloxacin hourly since yesterday, chamber OD trace cell.", []), ("Painful right eye since yesterday, cornea OD 2 mm ulcer, moxifloxacin hourly for a week, now 1 mm.", []),
    ("Scratched left eye yesterday, cornea OS 4 mm epithelial defect. No staining.", []), ("Scratched left eye yesterday, cornea OS 4 mm abrasion. Abrasion down to 1 mm.", []),
    ("Scratched left eye yesterday, cornea OS 4 mm epithelial defect. No infiltrate.", [("cornea", "OS", "4 mm epithelial defect")]), ("Red since Monday, right eye, left eye, conjunctiva injected, cornea clear.", [])])
def test_treatment_at_the_end_and_a_short_later_check(text, want):
    assert sorted(eyed(text)[0]) == sorted(want)


def test_the_edge_of_the_cornea_is_no_retina():
    for text in ("The left cornea is clear centrally, there is a small infiltrate in the periphery.", "Red left eye since yesterday, cornea OS clear, 1 mm infiltrate in the temporal periphery, chamber OS quiet."):
        got, rest = offered(text)
        assert not [x for x in got if x[0] == "periphery"] and [x for x in rest if "infiltrate" in x], text
    assert ("periphery", "?", "tear") in [(a, b[0] if b[0] == "?" else b, c) for a, b, c in offered("The right cornea is clear, there is a tear in the periphery.")[0]]


def test_a_foreign_body_taken_out_today_was_there():
    text = "Metal in the right eye since this morning, cornea OD foreign body at 5 o'clock, foreign body removed at the slit lamp, chamber OD quiet, moxifloxacin four times a day."
    assert [x for x in offered(text)[0] if x[0] == "cornea" and x[2] == "foreign body at 5 o'clock"]
    assert not [x for x in offered("Cornea OD foreign body at 5 o'clock, removed yesterday in the ER, chamber OD quiet.")[0] if x[0] == "cornea"]


# found by a fourth reviewer: what follows the orders, or stands in them, can tell that the exam was an earlier one, or go on with it
@pytest.mark.parametrize("text", [
    "Red left eye since Friday, cornea OS ulcer, chamber OS 2+ cell, moxifloxacin hourly at urgent care, return tomorrow.", "Red left eye since Friday, cornea OS 3 mm ulcer, chamber OS 2+ cell, moxifloxacin hourly worked well.",
    "Red left eye since Friday, cornea OS 3 mm ulcer, chamber OS 2+ cell, moxifloxacin every hour. Scar, no stain.", "Painful left eye since Monday, chamber OS 3+ cell, prednisolone hourly. White.",
    "Chamber OD 3+ cell, prednisolone every hour in March.", "Macula OD edema, back in January.", "Cornea OD infiltrate, chamber OD 1+ cell, switch that to the left eye.", "Lens OD cataract, removed with phaco last year.",
    "Cornea OD foreign body, removed with a burr last week.", "Conjunctiva OD pterygium, removed with autograft in 2020.", "Lens OD cataract, removed today."])
def test_what_stands_in_the_orders_counts(text):
    assert not eyed(text)[0]


def test_what_is_added_to_the_exam_is_no_order():
    got, rest = offered("Cornea OD ulcer 2 mm, add feathery edges, start natamycin hourly.")
    assert "feathery edges" in str((got, rest))


def test_the_exam_named_as_such_is_todays():
    got, rest = eyed("Red painful left eye since Monday, cornea OS ulcer, chamber OS hypopyon. Exam: cornea OS scar.")
    assert got == [("cornea", "OS", "scar")] and [x for x in rest if "ulcer" in x] and [x for x in rest if "hypopyon" in x]


def test_what_is_said_of_today_after_a_past_exam_does_not_reach_back():
    text = "Yesterday cornea abrasion right eye, chamber trace cell right eye, today healed."
    assert not filled(text)[1] and not eyed(text)[0]
    got = eyed("Last year iritis left eye, chamber OS 2 plus cell, iris OS synechiae, now conjunctiva OS white, cornea OS clear.")[0]
    assert ("conjunctiva", "OS", "white") in got and not [x for x in got if re.search("cell|synechiae", x[2])]


def test_flush_is_redness_of_the_eye_and_no_rinsing():
    assert filled("Conjunctiva OS 2 plus flush.")[1] == {"conjunctiva_os": "2 plus flush"} and filled("Conjunctiva OU no flush.")[1]["conjunctiva_od"] == "no flush"
    for text in ("Conjunctiva OD flush with saline.", "Conjunctiva OD flush until neutral.", "Conjunctiva OD flush twice.", "Lens OD flush.", "Punctal plug OD flush.", "Wound flush OD, cornea."):
        assert not filled(text)[1] and not [x for x in eyed(text)[0] if "flush" in x[2]], text


def test_in_the_running_ehr(env, h):  # noqa: F811
    c = env["client"]
    said = "Cornea clear chamber deep and quiet both eyes. Horseshoe tear in the superotemporal periphery of the right eye. Assessment: retinal tear OD. Plan: observe. Return in one week."
    eid, _, note, body = new_visit(c, h, said)
    assert note["findings"]["periphery_od"] == "Horseshoe tear in the superotemporal periphery" and note["findings"]["cornea_os"] == "clear"
    assert not [i for i in note["review"] if i["field"] == said_findings.FIELD]
    # what one press may file comes with the question; after it the question holds only what is left, and its answer still counts
    eid, _, note, body = new_visit(c, h, "Macular right eye intermediate drusen. Optic nerve, 0.3 pink and shark both eyes. Assessment: dry AMD OD. Plan: observe. Return in one year.")
    asked = lambda r: next(i for i in r.json()["review"]["items"] if i["field"] == said_findings.FIELD)      # noqa: E731
    first = asked(save(c, h, eid, body))
    assert first["lines"] == [{"structure": "macula", "eye": "OD", "words": "intermediate drusen"}] and len(first["rest"]) == 1
    then = asked(save(c, h, eid, body, expected=1, edit={"macula_od": "intermediate drusen"}))
    assert (then["lines"], then["rest"], then["item_id"]) == ([], first["rest"], first["item_id"])
    left_out = save(c, h, eid, body, expected=2, edit={"macula_od": "intermediate drusen"}, decisions=[{"item_id": then["item_id"], "fingerprint": then["fingerprint"], "decision": "confirm"}])
    assert left_out.status_code == 200 and not left_out.json()["review"]["open_items"], left_out.text
    # one that could not be placed holds the signature until the physician has looked at it
    eid, _, note, body = new_visit(c, h, "Lens 2+ nuclear sclerosis right eye, sorry, left eye. Assessment: cataract OS. Plan: observe. Return in one year.")
    refused = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert refused.status_code == 422 and "nuclear sclerosis" in json.dumps(refused.json()), refused.text
    body["findings"]["lens_os"] = "2+ nuclear sclerosis"
    signed = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert signed.status_code == 200, signed.text
