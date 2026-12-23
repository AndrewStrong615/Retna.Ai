"""ICD-10 codes by words (app/diagnosis_search.py): the right code stands among the first five for today's assessment, nothing the assessment denies is
offered, and a code taken from the list, a changed visit code and an added procedure all sign and reach the claim, held for the biller."""
import json
import pathlib
import re
import time

import pytest

from app import coding, scribe
from app import diagnosis_search as ds
from app.scribe import ICD
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_needless_questions import VISITS
from tests.test_phase1 import env, pytestmark  # noqa: F401

codes = lambda rows: [r.code for r in rows]  # noqa: E731
# invented assessments | any of these codes is right
FRESH = [
    ("Central serous chorioretinopathy left eye", "H35.712"),
    ("Central retinal artery occlusion right eye, sudden.", "H34.11"),
    ("Macular hole right eye, full thickness, stage 3.", "H35.341"),
    ("Pterygium, nasal, left eye, encroaching on visual axis.", "H11.002 H11.022 H11.052"),
    ("Pinguecula both eyes, not inflamed.", "H11.153"),
    ("Bilateral dermatochalasis, upper lids.", "H02.831 H02.834"),
    ("Ptosis left upper lid, involutional.", "H02.402 H02.422 H02.432 H02.412"),
    ("Graves disease with proptosis both eyes.", "H05.833"),
    ("Herpes zoster ophthalmicus left side with keratitis.", "B02.33"),
    ("Herpes simplex keratitis, dendritic, right eye.", "B00.52"),
    ("Optic neuritis left eye, likely demyelinating.", "H46.12 H46.8 H46.02"),
    ("Papilledema both eyes.", "H47.10 H47.11"),
    ("Central retinal vein occlusion right eye with cystoid macular edema.", "H34.8110"),
    ("Recurrent corneal erosion, left eye.", "H18.832"),
    ("Fuchs dystrophy both eyes, mild.", "H18.513"),
    ("Rhegmatogenous retinal detachment right eye, macula on.", "H33.001 H33.011 H33.051 H33.031 H33.041"),
    ("Vitreous hemorrhage left eye.", "H43.12"),
    ("Pseudophakia both eyes, stable.", "Z96.1"),
    ("Pigment dispersion syndrome both eyes. Ocular hypertension both eyes.", "H40.053 H21.233"),
    ("Pseudoexfoliation glaucoma, right eye, moderate.", "H40.1412"),
    ("Low tension glaucoma both eyes, mild.", "H40.1231"),
    ("Viral conjunctivitis right eye.", "B30.9 B30.1"),
    ("Bacterial conjunctivitis left eye.", "H10.022 H10.32"),
    ("Corneal abrasion right eye.", "S05.01XA"),
    ("Entropion, right lower lid.", "H02.002 H02.032 H02.012"),
    ("Ectropion left lower lid.", "H02.105 H02.135 H02.115"),
    ("Nasolacrimal duct obstruction left eye.", "H04.552 H04.532"),
    ("Convergence insufficiency.", "H51.11"),
    ("Sixth nerve palsy, left.", "H49.22"),
    ("Amblyopia right eye, strabismic.", "H53.031"),
    ("Presbyopia.", "H52.4"),
    ("Regular astigmatism both eyes, presbyopia.", "H52.223 H52.4"),
    ("Hydroxychloroquine use, no evidence of toxicity.", "Z79.899"),
    ("Plaquenil screening, no maculopathy.", "Z79.899"),
    ("Choroidal nevus right eye.", "D31.31"),
    ("Endophthalmitis left eye after injection.", "H44.002 H44.19 H44.012"),
    ("Scleritis right eye.", "H15.001 H15.091"),
    ("Episcleritis left eye.", "H15.102"),
    ("Hyphema right eye, traumatic.", "H21.01"),
    ("Dry AMD: early right, geographic atrophy left with subfoveal involvement.", "H35.3111 H35.3124"),
    ("Geographic atrophy left eye not involving the fovea.", "H35.3123"),
    ("Proliferative diabetic retinopathy left eye, stable. Moderate NPDR right eye with DME.", "E11.3552 E11.3592 E11.3311"),
    ("Severe NPDR, both eyes, no DME.", "E11.3493"),
    ("Type 1 diabetes, mild nonproliferative retinopathy, both eyes, no macular edema.", "E10.3293"),
    ("Neovascular glaucoma right eye, severe.", "H40.841"),
    ("Macular edema after cataract surgery left eye.", "H59.032"),
    ("Cystoid macular edema right eye.", "H35.351"),
    ("Drusen of the optic disc both eyes.", "H47.323"),
    ("Hordeolum right upper lid.", "H00.011 H00.021"),
    ("Trichiasis, left lower lid.", "H02.055"),
    ("Blurred vision right eye.", "H53.8"),
    ("Floaters left eye.", "H43.392"),
    ("Vitreomacular traction right eye.", "H43.821"),
    ("Vitreomacular adhesion left eye", "H43.822"),
    ("Combined cataract left eye, cortical and nuclear.", "H25.812"),
    ("Posterior subcapsular cataract right eye.", "H25.041"),
    ("Cortical cataracts both eyes.", "H25.013"),
    ("Mature cataract left eye", "H25.22 H25.812 H25.12 H25.89"),
    ("No glaucoma. Cataract, right eye.", "H25.11"),
    ("Rule out retinal detachment. Posterior vitreous detachment right eye.", "H43.811"),
    ("Mother with glaucoma. Suspect, both eyes, high risk.", "H40.023"),
    ("Hypertensive retinopathy both eyes.", "H35.033"),
    ("Retinitis pigmentosa.", "H35.52"),
    ("Giant cell arteritis suspected. Anterior ischemic optic neuropathy right eye.", "H47.011"),
    ("Migraine with aura", "G43.109"),
    ("Ocular rosacea both eyes", "L71.8"),
    ("Acute iritis both eyes", "H20.013"),
    ("Steroid induced glaucoma left eye, mild", "H40.62X1"),
    ("Esotropia", "H50.00"),
    ("Exotropia, intermittent, alternating", "H50.34"),
    ("Primary open angle glaucoma, severe right, mild left.", "H40.1113 H40.1121"),
    ("POAG OU mild", "H40.1131"),
    ("Wet AMD OS, active", "H35.3221"),
    ("Contact lens keratitis left eye.", "H16.042 H18.822 H16.8 H16.002"),
    ("Stye left upper eyelid", "H00.014"),
    ("Retinal hemorrhage right eye", "H35.61"),
    ("Diabetic macular edema right eye", "E11.311 E11.3511 E11.3311"),
    ("Diabetes with no retinopathy and cataracts both eyes", "E11.9 H25.13"),
    ("Left eye retinal tear, treated with laser. Right eye normal.", "H33.312 H33.302"),
    ("Preglaucoma left", "H40.002"),
    ("Primary angle closure suspect both eyes", "H40.033"),
    ("Chronic angle closure glaucoma, left, moderate", "H40.2222"),
]
# what must never be offered: denied, only possible, a relative's, the other eye, over, or no disease at all
NEVER = [
    ("No diabetic retinopathy.", "E1"), ("Diabetes. No diabetic retinopathy either eye.", "E11.3"), ("No glaucoma. Cataract, right eye.", "H40"), ("Rule out retinal detachment. Dry eye.", "H33"),
    ("Father had macular degeneration. Dry eye.", "H35"), ("Mother with glaucoma. Dry eye both eyes.", "H40"), ("Cataract left eye, not right.", "H25.11"), ("Cataract left eye, not right.", "H25.13"),
    ("Right eye, sorry, left eye chalazion.", "H00.11"), ("Cornea clear. Vision good. Stable, continue drops.", ""), ("Doing well.", ""), ("", ""), ("Macula flat, optic nerve healthy, retina attached.", ""),
    ("Moderate NPDR both eyes, macular edema right eye only.", "E11.3312"),
]


def test_the_right_code_is_among_the_first_five_on_whole_visits():
    top5 = [n for n, v in VISITS.items() if not v["dx"] or set(codes(ds.for_assessment(v["a"])[0][:5])) & {c for c, *_ in v["dx"]}]
    assert set(VISITS) - set(top5) <= {"blepharitis"}, set(VISITS) - set(top5)     # there H01.00A (both lids of the eye) is offered, the hand-written draft names the upper lid


@pytest.mark.parametrize("said, right", FRESH, ids=[t for t, _ in FRESH])
def test_fresh_assessments(said, right):
    assert set(codes(ds.for_assessment(said)[0][:5])) & set(right.split())


@pytest.mark.parametrize("said, never", NEVER, ids=[f"{t} {c}" for t, c in NEVER])
def test_what_is_not_there_is_not_offered(said, never):
    assert not [c for c in codes(ds.for_assessment(said)[0]) if c.startswith(never)]


@pytest.mark.parametrize("said, first", [
    ("POAG right eye mild, left eye moderate.", ["H40.1111", "H40.1122"]), ("Wet AMD OD active, dry AMD OS intermediate.", ["H35.3211", "H35.3122"]),
    ("NPDR moderate OU with DME OD.", ["E11.3311", "E11.3392"]), ("PCO OD, s/p CE/IOL OU.", ["H26.491", "Z96.1"])])
def test_each_eye_gets_its_own_code_in_the_order_said(said, first):
    rows, named = ds.for_assessment(said)
    assert codes(rows)[:len(first)] == first and named >= len(first)


def test_no_eye_named_offers_each_eye_and_guesses_none():
    assert {r.eye for r in ds.for_assessment("Dry eye syndrome.")[0]} == {"OD", "OS", "OU"}


@pytest.mark.parametrize("q, right", [("posterior vitreous", "H43.813"), ("pvd left", "H43.812"), ("H43.8", "H43.811"), ("h401131", "H40.1131"), ("chalaz", "H00.11"), ("cataract left", "H25.12"),
    ("wet amd active right", "H35.3211"), ("e11.9", "E11.9"), ("zoster", "B02.33"), ("H25.10", "H25.10"), ("h25.11 cataract", "H25.11")])
def test_typed_words_or_the_start_of_a_code(q, right):
    assert right in codes(ds.for_words(q))


def test_the_eye_of_todays_assessment_is_used_when_none_is_typed():
    assert codes(ds.for_words("pvd", "Doing well, left eye."))[0] == "H43.812"


@pytest.mark.parametrize("q", ["", " ", "xyzzy", "o", "<script>", "'; drop table", "%", "\\", "(((", "a" * 200, "\ue000 \uefff", "ü"])
def test_odd_input_is_no_error(q):
    ds.for_words(q), ds.for_assessment(q)


def test_every_code_is_well_formed_and_names_its_own_eye():
    names, families, *_ = ds._list()
    assert len(names) > 3500 and all(ICD.match(c) and n == " ".join(n.split()) for c, n in names.items())
    ours = coding.resource()["icd10"]
    assert [c for c in ours if c not in names] == ["J45.909"]            # asthma is no eye clinic code
    for f in families:
        for eye, (code, name) in f.codes.items():
            assert eye == ds.eye_of(name)


def test_long_input_is_quick():
    ds.for_assessment("Dry eye.")                         # the list is read once
    t = time.perf_counter()
    ds.for_assessment("Primary open angle glaucoma right eye, mild, and cataract left eye. " * 400)
    assert time.perf_counter() - t < 3


def test_pick_sign_and_claim(env, h):  # noqa: F811
    c = env["client"]
    eid, _, note, body = new_visit(c, h, "Vision stable. Assessment: dry eye syndrome both eyes. Plan: artificial tears.")
    got = c.post("/diagnosis-codes", headers=h["provider"], json={"assessment": "Dry eye syndrome both eyes."}).json()
    assert got["codes"][0]["code"] == "H04.123" and got["codes"][0]["eye"] == "OU" and got["named"] == 1
    can = c.get("/billing-codes", headers=h["provider"]).json()
    assert {"92012", "99213", "99024"} <= {x["code"] for x in can["visit"]} and {x["code"] for x in can["tests"]} == {"92134", "92133", "92250"}
    laser = next(x for x in can["procedures"] if x["code"] == "66821")
    r = coding.resource()
    assert {x["code"] for x in can["visit"]} == set(r["visit_codes"]) and {x["code"] for x in can["procedures"]} == set(r["lateral_procedures"])       # every one of them must ask for its eye
    other = next(x for x in can["visit"] if x["code"] not in (note["billing"]["visit_code"]["code"], "99024"))
    body["billing"] |= {"visit_code": {**other, "modifiers": []}, "procedures": [{**laser, "modifiers": ["LT"]}], "icd10_codes": [got["codes"][0]]}
    out = sign(c, h, eid, body)
    assert out.status_code == 422 and [i["code"] or i["message"] for i in out.json()["detail"]["review"]["items"]] == ["66821 YAG capsulotomy: not mentioned in the dictation"]
    body["acknowledgements"] = [{k: i[k] for k in ("item_id", "fingerprint")} for i in out.json()["detail"]["review"]["items"]]              # one question, one answer
    out = sign(c, h, eid, body)
    assert out.status_code == 200, out.text
    claim = owner_rows(env, "SELECT clearinghouse_status, cpt_codes, icd10_codes FROM billing_claims WHERE encounter_id = %s", eid)[0]
    assert claim["clearinghouse_status"] == "review" and [x["code"] for x in claim["icd10_codes"]] == ["H04.123"]
    assert {x["code"] for x in claim["cpt_codes"]} >= {other["code"], "66821"}


def test_an_unknown_field_or_a_huge_question_is_refused(env, h):  # noqa: F811
    c = env["client"]
    assert c.post("/diagnosis-codes", headers=h["provider"], json={"q": "x" * 201}).status_code == 422
    assert c.post("/diagnosis-codes", headers=h["provider"], json={"patient": "x"}).status_code == 422


# 1139 assessments two reviewers wrote to break the search, with the beginnings of the codes they know to be right ("~" = any one character). The numbers may only get better.
SENTENCES = json.loads((pathlib.Path(__file__).parent / "diagnosis_sentences.json").read_text(encoding="utf-8"))


def test_the_reviewers_sentences():
    first, five, wrongly = 0, 0, []
    for v in SENTENCES:
        rows, named = ds.for_assessment(v["a"])
        got = codes(rows)
        rx = [re.compile("|".join(re.escape(c).replace(r"\~", ".").replace("~", ".") for c in g)) for g in v["right"]]
        fine = [re.compile(re.escape(c).replace(r"\~", ".").replace("~", ".")) for c in v["fine"]]
        first += bool(got) and any(x.match(got[0]) for x in rx + fine)
        five += bool(rx) and all(any(x.match(c) for c in got[:5]) for x in rx)
        wrongly += [(v["a"], c) for c in got[:named] if v["never"] and c.startswith(tuple(v["never"]))]
    assert first >= 1016 and five >= 1031 and not wrongly, (first, five, wrongly)


@pytest.mark.parametrize("said, codes_", [
    ("POAG severe OD mild OS", ["H40.1113", "H40.1121"]), ("OD cataract OS PVD", ["H25.11", "H43.812"]), ("1) Cataract OD 2) PVD OS", ["H25.11", "H43.812"]), ("POAG right eye moderate left eye severe", ["H40.1112", "H40.1123"]),
    ("Chalazion LUL", ["H00.14"]), ("Mod NPDR OD", ["E11.3391"]), ("PDR OD, severe NPDR OS with macular edema in both eyes", ["E11.3511", "E11.3412"]), ("Moderate NPDR OD. DME OD.", ["E11.3311"]),
    ("Pseudophakia right eye. Pseudophakia left eye with PCO.", ["Z96.1", "H26.492"]), ("Cataract right eye. Sorry, that should be left eye.", ["H25.12"]), ("PVD OS (not OD)", ["H43.812"]), ("Mild NPDR OD, none OS", ["E11.3291"])])
def test_first_and_in_this_order(said, codes_):
    rows, named = ds.for_assessment(said)
    assert codes(rows)[:len(codes_)] == codes_ and named == len(codes_)


def test_the_same_code_for_each_eye_is_one_for_both():
    assert [(r.code, r.eye) for r in ds.for_assessment("Pseudophakia right eye. Pseudophakia left eye.")[0]][:1] == [("Z96.1", "OU")]


def test_what_nobody_said_is_offered_not_claimed():
    for said in ("Sickle cell retinopathy", "Macular edema right eye", "CRVO right eye", "Chalazion right eye", "Dry AMD left eye, excuse me, wet AMD left eye"):
        rows, named = ds.for_assessment(said)
        assert rows and not named, said


@pytest.mark.parametrize("said, rows", [
    ("Wet AMD right eye, active. Fellow eye dry AMD, intermediate.", ["H35.3211 OD", "H35.3122 OS"]), ("Fellow eye has lattice degeneration. PVD right eye.", ["H35.412 OS", "H43.811 OD"]),
    ("Patching left eye for amblyopia right eye", ["H53.001 OD"]), ("Dry eye, worse in the left eye, both eyes affected", ["H04.123 OU"]), ("Scheduled for cataract surgery right eye", ["H25.11 OD"]),
    ("Cataract surgery right eye went well", []), ("Scleral buckle right eye, retina flat", []), ("Bleb left eye healthy", []), ("Corneal ulcer left eye, healed", []), ("Corneal ulcer left eye, not healed", ["H16.002 OS"]),
    ("Pterygium left eye, excised last year", []), ("Chalazion left upper lid, excised today", ["H00.14 OS"]), ("Wet AMD right eye, inactive CNV", ["H35.3212 OD"]), ("Macular dystrophy Stargardt", ["H35.53 NA"]),
    ("Diabetes with macular edema right eye", ["E11.311 NA"])])
def test_the_third_reviewers_findings(said, rows):
    got, named = ds.for_assessment(said)
    assert [f"{r.code} {r.eye}" for r in got[:named]] == rows


def test_a_glaucoma_without_its_kind_still_offers_its_stage():
    assert "H40.1123" in codes(ds.for_assessment("Severe glaucoma left eye")[0])


def test_a_typed_code_that_names_no_eye_takes_the_eye_of_the_assessment():
    assert [(r.code, r.eye) for r in ds.for_words("Z96.1", "Cataract right eye. Pseudophakia left eye.")] == [("Z96.1", "OS")]
    assert ds.for_words("Z96.1", "Dry eye.")[0].eye == "NA"


@pytest.mark.parametrize("q, right", [("T2DM", "E11.9"), ("T1DM", "E10.9"), ("catarct", "H25"), ("glaucma left", "H40"), ("chalazion lll", "H00.15"), ("epiret", "H35.37"), ("H25.11 cataract", "H25.11"), ("bleph", "H01.0")])
def test_typed(q, right):
    assert ds.for_words(q)[0].code.startswith(right)


def test_a_very_long_assessment_answers_in_time():
    t = time.perf_counter()
    ds.for_assessment("poag, " * 3300)
    assert time.perf_counter() - t < 5


@pytest.mark.parametrize("said, offered", [
    ("POAG both eyes. Drops twice a day.", False), ("Cataract left eye, post-op day 1.", False), ("YAG capsulotomy performed left eye to day, tolerated well. Posterior capsular opacification left eye.", False),
    ("Glaucoma both eyes, latanoprost at night.", False), ("Corneal abrasion right eye. Patch for one day, ointment every night.", False),
    ("Day blindness both eyes.", True), ("Poor vision at night, both eyes.", True), ("Night blindness both eyes.", True), ("Cataract both eyes, glare and halos at night.", True), ("Trouble at night both eyes, early cataract.", True),
    ("Blind at night both eyes.", True), ("Day-time blindness both eyes.", True),
    ("Poor vision both eyes, worse at night.", True), ("Trouble seeing with both eyes. Worse at night.", True), ("Retinitis pigmentosa both eyes, she stumbles at night.", True), ("Blindness both eyes, only at night.", True)])
def test_a_time_of_day_is_no_diagnosis(said, offered):
    rows, _ = ds.for_assessment(said)
    assert any(r.code.startswith(("H53.11", "H53.6")) for r in rows) is offered, codes(rows)
    assert "H53.11" in codes(ds.for_words("day"))                       # typed, it is still found


def test_blindness_at_night_is_not_blindness():
    for said in ("Blindness at night both eyes.", "Night-time blindness both eyes.", "Retinitis pigmentosa both eyes, blindness at night."):
        found = codes(ds.for_assessment(said)[0])
        assert any(c.startswith("H53.6") for c in found) and not any(c.startswith("H54") for c in found[:3]), found
