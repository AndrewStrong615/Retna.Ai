"""exam_details.py: an exam finding that lost or swapped part of the words it cites is asked about."""
import pytest

from app import exam_details, scribe, signing

# (field, dictated, filed): something was lost or exchanged
WRONG = [
    ("lens_od", "Right lens two plus nuclear sclerosis and one plus cortical.", "1+ nuclear sclerosis, 2+ cortical"),
    ("lens_od", "Right lens two plus nuclear sclerosis and one plus cortical.", "2+ nuclear sclerosis"),
    ("lens_od", "Right lens two plus nuclear sclerosis and one plus cortical.", "nuclear sclerosis and cortical"),
    ("lens_od", "Right lens two plus nuclear sclerosis and one plus cortical.", "clear"),
    ("lens_od", "Lens 2+ NS OD, 1+ NS OS", "1+ NS"),
    ("optic_nerve_os", "Left optic nerve cup to disc 0.7 with inferior notching and a disc hemorrhage.", "C/D 0.7 with superior notching and a disc hemorrhage"),
    ("optic_nerve_os", "Left optic nerve cup to disc 0.7 with inferior notching and a disc hemorrhage.", "inferior notching and a disc hemorrhage"),
    ("optic_nerve_os", "Left optic nerve cup to disc 0.7 with inferior notching.", "C/D 0.7"),
    ("cornea_os", "Left cornea two millimeter central ulcer with stromal infiltrate.", "2 mm peripheral ulcer with stromal infiltrate"),
    ("cornea_os", "Left cornea central ulcer.", "clear"),
    ("anterior_chamber_od", "Right anterior chamber one plus cell and two plus flare.", "2+ cell, 1+ flare"),
    ("anterior_chamber_od", "Right anterior chamber one plus cell and two plus flare.", "1+ cell"),
    ("anterior_chamber_od", "Right anterior chamber one plus cell and two plus flare.", "deep and quiet"),
    ("macula_od", "Right macula subretinal fluid with a small hemorrhage temporal to the fovea.", "intraretinal fluid with a small hemorrhage temporal to the fovea"),
    ("macula_od", "Right macula subretinal fluid with a small hemorrhage temporal to the fovea.", "subretinal fluid with a small hemorrhage nasal to the fovea"),
    ("pupils_od", "Right pupil has a two plus afferent defect.", "round and reactive"),
    ("pupils_od", "Right pupil has a two plus afferent defect.", "afferent defect"),
    # the other eye's grade, said without repeating the finding
    ("lens_os", "Two plus nuclear sclerosis right eye, one plus on the left.", "2+ NS"),
    ("lens_od", "One plus NS on the left and two plus on the right.", "1+ NS"),
    ("lens_os", "2+ NS OD, 1+ OS", "2+ NS"),
    ("anterior_chamber_os", "Three plus cell right eye, trace on the left.", "3+ cell"),
    ("optic_nerve_os", "Cup to disc 0.4 right, 0.8 left.", "C/D 0.4"),
    ("cornea_od", "Right cornea Seidel positive.", "Seidel negative"),
    ("eom", "Minus two abduction deficit in the right eye.", "full"),
    ("macula_od", "Geographic atrophy involving the fovea right eye.", "GA sparing the fovea"),
    ("macula_od", "Full thickness macular hole right eye.", "lamellar macular hole"),
    ("anterior_chamber_od", "Microhyphema right eye with one plus cell.", "1+ cell"),
    # abbreviated lids and quadrants
    ("lids_od", "Chalazion of the right lower lid.", "RUL chalazion"), ("lids_os", "Left upper lid ectropion.", "LLL ectropion"), ("periphery_os", "Lattice inferonasally left eye.", "ST lattice"),
    # the earlier visit's value
    ("optic_nerve_od", "Cup to disc went from 0.5 last year to 0.6 today right eye.", "C/D 0.5"), ("optic_nerve_od", "Right cup to disc 0.8, was 0.6 before.", "C/D 0.6"),
    ("anterior_chamber_od", "Cell was two plus, now trace, right eye.", "2+ cell"), ("cornea_od", "Right cornea has had trace SPK, now three plus SPK.", "trace SPK"),
    ("periphery_od", "Three millimeter choroidal nevus superotemporally right eye, elevated with orange pigment.", "choroidal nevus 3 mm superotemporal"),
    ("vitreous_od", "Right vitreous with PVD, cells, and pigment.", "PVD, cells"), ("cornea_od", "No edema, SPK inferiorly right eye.", "no edema"), ("cornea_od", "No infiltrate, central scar right eye.", "no infiltrate"),
]
CORRECT = [
    # another word for it, with its grade
    ("conjunctiva_od", "Trace injection right eye.", "trace hyperemia"), ("anterior_chamber_od", "Two plus cell right eye.", "2+ WBC"),
    ("lens_od", "Two plus nuclear and one plus cortical, right eye.", "2+ NS, 1+ CC"), ("lens_od", "Lens two plus nuclear sclerosis right eye.", "NS +2"), ("lens_od", "Lens two plus nuclear sclerosis right eye.", "NS2+"),
    ("cornea_od", "Cornea has two plus edema and punctate staining right eye.", "SPK, 2+ edema"), ("lens_od", "Two plus nuclear sclerosis and mild cortical change right eye.", "mild cortical change, 2+ NS"),
    ("cornea_od", "Right cornea trace edema and guttata.", "guttata, trace edema"),
    # it is not there
    ("anterior_chamber_od", "There aren't any cells today right eye.", "deep and quiet"), ("anterior_chamber_od", "Zero cell, zero flare right eye.", "deep and quiet"), ("cornea_od", "I don't see any abrasion right eye.", "clear"),
    ("optic_nerve_od", "The right disc isn't pale or swollen.", "pink, sharp"), ("macula_od", "The right macula lacks drusen.", "flat"), ("cornea_od", "Right cornea, the abrasion has closed.", "clear, abrasion healed"),
    # another scale, another structure, no finding at all
    ("anterior_chamber_od", "Shallow chamber right eye, van Herick grade two.", "shallow, Van Herick 2"), ("optic_nerve_od", "Right disc edema, Frisen grade two.", "disc edema, Frisen 2"),
    ("anterior_chamber_od", "Right eye AC deep and quiet, one plus vitreous cells.", "deep and quiet"), ("vitreous_od", "Right eye AC two plus cell, vitreous clear.", "clear"), ("conjunctiva_od", "Right eye injection site looks fine.", "white and quiet"),
    ("periphery_od", "No holes, tears or detachment, right eye.", "flat"), ("optic_nerve_od", "Cup to disc 0.9 right eye, rim 0.1.", "C/D 0.9"), ("lids_od", "Chalazion of the right lower lid.", "RLL chalazion"),
    # it changed
    ("optic_nerve_od", "Cup to disc went from 0.5 last year to 0.6 today right eye.", "C/D 0.6"), ("anterior_chamber_od", "Cell was two plus and flare was one plus right eye.", "2+ cell, 1+ flare"),
    ("anterior_chamber_od", "Went from three plus cell to one plus cell right eye.", "1+ cell"), ("anterior_chamber_od", "Cell was two plus, now one plus, right eye.", "1+ cell"),
    ("anterior_chamber_od", "Improved from two plus to one plus cell right eye.", "1+ cell"), ("anterior_chamber_od", "Zero to one plus cell right eye.", "0-1+ cell"),
    ("lens_od", "Lens right eye two to three plus nuclear sclerosis, trace posterior subcapsular.", "2-3+ NS, tr PSC"),
    ("lens_od", "Lens right eye 2+ cataract.", "2+ NS"),
    ("lens_od", "Two plus nuclear cataract in the right eye.", "2+ NSC"),
    ("lens_od", "Right eye posterior chamber lens in good position, no posterior capsular opacity.", "PCIOL in good position"),
    ("lens_od", "Both lenses with one plus nuclear sclerosis.", "1+ NS"),
    ("lens_os", "Lenses show mild nuclear sclerosis right, moderate left.", "moderate nuclear sclerosis"),
    ("lens_od", "Lens 2+ NS OD, 1+ NS OS", "2+ NS"),
    ("lens_os", "Lens 2+ NS OD, 1+ NS OS", "1+ NS"),
    ("lens_os", "Right lens two plus NS, one plus cortical. Left lens one plus NS, trace cortical", "1+ NS, trace cortical"),
    ("lens_od", "pseudophakic in both eyes", "PCIOL, clear and centered"),
    ("lens_od", "Early nuclear sclerosis both eyes", "Early NS"),
    ("lens_od", "2+ nuclear sclerotic cataract OU", "2+ nuclear sclerotic cataract"),
    ("lens_od", "Right eye lens nuclear sclerosis two plus, cortical one plus", "2+ NS, 1+ cortical"),
    ("lens_od", "dense brunescent cataract right eye", "dense brunescent cataract"),
    ("anterior_chamber_od", "Right anterior chamber one plus cell and flare.", "1+ cell and flare"),
    ("anterior_chamber_od", "AC deep and quiet, no cell or flare, both eyes.", "deep and quiet"),
    ("anterior_chamber_od", "No cell, no flare right eye.", "deep and quiet"),
    ("anterior_chamber_od", "AC cell 1+, flare 2+ OD", "1+ cell, 2+ flare"),
    ("anterior_chamber_od", "trace cell OD, no flare", "trace cell"),
    ("anterior_chamber_od", "half plus cell in the right anterior chamber", "0.5+ cell"),
    ("anterior_chamber_os", "Left AC is quiet, the right had 1+ cell last visit", "quiet"),
    ("anterior_chamber_os", "right AC 2+ cell, left AC deep and quiet", "deep and quiet"),
    ("anterior_chamber_od", "AC with 1 plus cell, trace flare and no hypopyon right eye", "1+ cell, trace flare, no hypopyon"),
    ("cornea_od", "Cornea right eye shows inferior punctate epithelial erosions.", "inferior PEE"),
    ("cornea_od", "Right cornea clear, no keratic precipitates, no edema.", "clear"),
    ("cornea_od", "one plus SPK inferiorly right eye", "1+ SPK inferiorly"),
    ("cornea_od", "Corneas are clear bilaterally", "clear"),
    ("cornea_od", "2+ guttata centrally both eyes", "2+ guttata centrally"),
    ("cornea_od", "well-healed corneal scar temporal right eye from the clear corneal incision", "well healed temporal scar"),
    ("cornea_od", "small foreign body at four o'clock right cornea with a rust ring", "FB at 4:00 with rust ring"),
    ("macula_od", "Right macula flat and dry, no drusen.", "flat and dry"),
    ("macula_od", "Macula with few small hard drusen both eyes", "few small hard drusen"),
    ("macula_od", "cystoid macular edema right eye", "CME"),
    ("macula_od", "OCT shows intraretinal fluid in the right macula with cysts", "IRF"),
    ("macula_od", "Right macula: mild epiretinal membrane, no edema", "mild ERM"),
    ("macula_od", "soft drusen with RPE mottling OU, no fluid or hemorrhage", "soft drusen, RPE changes"),
    ("macula_od", "Macula scattered microaneurysms and exudates temporal to the fovea OD", "scattered MAs and exudates temporal to fovea"),
    ("macula_os", "right macula with subretinal fluid, left macula dry with drusen", "dry, drusen"),
    ("macula_od", "geographic atrophy right eye sparing the fovea", "GA, foveal sparing"),
    ("optic_nerve_od", "Right optic nerve pink and sharp, cup to disc 0.3", "pink, sharp, C/D 0.3"),
    ("optic_nerve_od", "Cup to disc ratio point seven right eye with inferior thinning", "C/D 0.7 with inferior thinning"),
    ("optic_nerve_od", "Nerves pink and healthy, no pallor, no edema, 0.4 both eyes", "healthy, 0.4"),
    ("optic_nerve_od", "0.6 cupping OD, no notch", "C/D 0.6"),
    ("optic_nerve_os", "C/D 0.5 OD, 0.8 OS with superior notch OS", "0.8 with superior notch"),
    ("optic_nerve_od", "temporal pallor OD", "temporal pallor"),
    ("vessels_od", "mild arteriolar attenuation OU", "mild attenuation"),
    ("vessels_od", "AV nicking, no neovascularization right eye", "AV nicking"),
    ("vessels_od", "Vessels normal", "normal"),
    ("periphery_od", "Right periphery flat 360, no holes, tears or detachment.", "flat 360"),
    ("periphery_od", "Lattice degeneration inferotemporally right eye, no breaks", "inferotemporal lattice"),
    ("periphery_od", "Scattered PRP scars 360 OD", "PRP scars 360"),
    ("periphery_od", "chorioretinal scar superonasal OD", "superonasal CR scar"),
    ("periphery_od", "operculated hole at two o'clock with laser scars around it OD", "operculated hole at 2:00 surrounded by laser"),
    ("vitreous_od", "PVD with a Weiss ring right eye, no tobacco dust", "PVD with Weiss ring"),
    ("vitreous_od", "vitreous syneresis OU", "syneresis"),
    ("vitreous_od", "no cell in the vitreous OD", "clear"),
    ("pupils_od", "Pupils equal, round and reactive, no afferent defect.", "PERRL, no APD"),
    ("pupils_od", "no APD", "round and reactive"),
    ("pupils_os", "Left pupil two plus RAPD", "2+ APD"),
    ("pupils_od", "Right pupil round and reactive, left has a one plus APD", "round and reactive"),
    ("lids_od", "mild meibomian gland dysfunction OU", "MGD"),
    ("lids_od", "lids 1+ blepharitis both eyes", "1+ blepharitis"),
    ("lids_od", "right upper lid chalazion", "upper lid chalazion"),
    ("lids_od", "collarettes both eyes", "blepharitis with collarettes"),
    ("conjunctiva_od", "one plus injection right eye", "1+ injection"),
    ("conjunctiva_od", "conjunctiva white and quiet, no injection", "white and quiet"),
    ("conjunctiva_od", "nasal pterygium OD", "nasal pterygium"),
    ("conjunctiva_od", "trace hyperemia OU", "trace hyperemia"),
    ("iris_od", "no rubeosis, iris flat OU", "flat"),
    ("iris_od", "posterior synechiae at 6 o'clock right eye", "posterior synechiae at 6:00"),
    ("visual_fields_od", "fields full to confrontation both eyes", "full"),
    ("visual_fields_od", "superior arcuate defect right eye", "superior arcuate defect"),
    ("cornea_od", "There was an epithelial defect, now healed, right cornea.", "clear"),
    ("macula_od", "hemorrhage resolved OD, macula flat", "flat"),
    ("anterior_chamber_od", "1+ cell, down from 3+ last visit, right eye", "1+ cell"),
    ("anterior_chamber_od", "1+ cell OD, was 2+ a week ago", "1+ cell"),
    ("lens_od", "1 plus nuclear sclerosis OD and 2 plus OS", "1+ NS"),
    ("lens_os", "1 plus nuclear sclerosis OD and 2 plus OS", "2+ NS"),
    ("cornea_od", "2+ edema with descemet folds OD", "2+ edema, folds"),
    ("macula_od", "Central subfield thickness 310 microns right eye", "CST 310"),
    ("conjunctiva_od", "2+ papillae upper lid OD", "2+ papillae"),
    ("anterior_chamber_od", "deep, one to two cells per high power field right eye", "deep, 1-2 cells/hpf"),
    ("lens_od", "trace to one plus nuclear sclerosis OD", "trace-1+ NS"),
    ("lens_od", "NS 1-2+ OU", "1-2+ nuclear sclerosis"),
]


def ask(field, said, filed):
    return exam_details.differences({field: filed}, [scribe.Evidence(field=field, quote=said)], said)


@pytest.mark.parametrize("field,said,filed", WRONG)
def test_a_finding_that_lost_or_swapped_something_is_asked_about(field, said, filed):
    (kind, where, message), = ask(field, said, filed)
    assert (kind, where) == ("contradiction", field) and said in message and filed in message


@pytest.mark.parametrize("field,said,filed", CORRECT)
def test_a_correct_finding_is_not_asked_about(field, said, filed):
    assert not ask(field, said, filed)


SAID = "Right anterior chamber one plus cell and two plus flare. Assessment: iritis right eye. Plan: come back in one week."


def draft(**findings):
    code = {"code": "92014", "description": "exam", "modifiers": []}
    return scribe.ScribeResult(findings=scribe.Exam(assessment_text="iritis right eye", plan_text="come back in one week", **findings), follow_up="one week",
                               billing=scribe.Billing(visit_code=code, procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[]),
                               evidence=[scribe.Evidence(field=k, quote="Right anterior chamber one plus cell and two plus flare") for k in findings])


def asked(ai, acks=(), **edits):
    rep = signing.review_final(ai, ai.findings.model_copy(update=edits), SAID, {}, list(acks))
    return [m for m in rep["open"] if "anterior_chamber_od" in m]


def test_it_blocks_signing_until_the_finding_is_corrected_removed_or_confirmed():
    ai = draft(anterior_chamber_od="deep and quiet")
    assert any(i.code == exam_details.CODE and i.kind in scribe.BLOCKING for i in scribe.review(ai, SAID, {}))
    assert asked(ai)
    assert not asked(ai, anterior_chamber_od="1+ cell, 2+ flare")
    assert asked(ai, anterior_chamber_od="1+ cell")                    # half corrected
    assert not asked(ai, anterior_chamber_od=None)
    assert not asked(ai, ["contradiction:anterior_chamber_od"])


def test_the_physicians_own_wording_of_a_correct_finding_is_not_judged():
    assert not asked(draft(anterior_chamber_od="1+ cell, 2+ flare"), anterior_chamber_od="improving")


def test_one_question_holds_every_message_about_a_finding():
    ai = draft(anterior_chamber_od="deep and quiet")
    rep = signing.review_final(ai, ai.findings.model_copy(update={"assessment_text": "hypopyon uveitis right eye"}), SAID, {}, [])
    about = [i for i in rep["items"] if i["field"] == "anterior_chamber_od" and i["kind"] == "contradiction"]
    assert len(about) == 1 and "leaves out" in about[0]["message"] and "assessment says" in about[0]["message"]


def test_a_finding_held_under_another_structure_of_the_same_eye_is_filed():
    said = "Right macula drusen and exudates."
    ev = [scribe.Evidence(field="macula_od", quote=said)]
    assert exam_details.differences({"macula_od": "drusen", "vessels_od": None}, ev, said)
    assert not exam_details.differences({"macula_od": "drusen", "vessels_od": "exudates"}, ev, said)
    assert exam_details.differences({"macula_od": "drusen", "vessels_os": "exudates"}, ev, said)


def test_a_stored_question_is_judged_again_and_never_repeated():
    """The draft is stored with its questions and reviewed again at signing. What was joined to another question must not stay in it."""
    said = "Right anterior chamber one plus cell and two plus flare. Correction, one plus cell and trace flare. Assessment: iritis right eye."
    ai = draft(anterior_chamber_od="2+ cell, 1+ flare")
    ai.review = scribe.review(ai, said, {})
    first = [i.message for i in ai.review if i.field == "anterior_chamber_od" and i.kind == "contradiction"]
    assert len(first) == 1 and first[0].count("dictated 1+") == 1 and "corrects this" in first[0]

    def now(**edits):
        rep = signing.review_final(ai, ai.findings.model_copy(update=edits), said, {}, [])
        return " ".join(i["message"] for i in rep["items"] if i["field"] == "anterior_chamber_od")

    assert now().count("dictated 1+") == 1
    fixed = now(anterior_chamber_od="1+ cell, 2+ flare")
    assert "dictated 1+" not in fixed and "corrects this" in fixed          # the other question stands


def test_long_and_odd_input_is_quick():
    import time
    t = time.perf_counter()
    for value, said in (("clear", "Right lens two plus nuclear sclerosis, " * 3000), ("2+ NS, " * 3000, "Right lens two plus nuclear sclerosis"), ("\u200b", "\u0000"), (" ", " ")):
        ask("lens_od", said, value)
    assert time.perf_counter() - t < 3


@pytest.mark.parametrize("field,said,filed,other", [
    ("cornea_od", "Right cornea hazy.", "clear", {"lens_od": "PCIOL with PCO haze"}),
    ("optic_nerve_od", "Right disc is pale, 0.4.", "C/D 0.4", {"macula_od": "geographic atrophy"}),
    ("macula_od", "Right macula has a disciform scar and drusen.", "flat, drusen", {"periphery_od": "PRP scars"}),
])
def test_a_like_word_in_another_structure_does_not_hide_the_loss(field, said, filed, other):
    assert exam_details.differences({field: filed, **other}, [scribe.Evidence(field=field, quote=said)], said)


def test_the_models_own_question_is_never_taken_for_one_of_ours(monkeypatch):
    ai = draft(anterior_chamber_od="1+ cell, 2+ flare")
    ai.review = [scribe.ReviewItem(kind="uncertain", field="lens_od", message="lens unclear", code="exam_detail")]
    answer = type("R", (), {"stop_reason": "end_turn", "parsed_output": ai, "model": "m"})
    monkeypatch.setattr(scribe, "_call", lambda *a: answer)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    out = scribe._claude(SAID, {})
    assert any(i.message == "lens unclear" for i in scribe.review(out, SAID, {}))
