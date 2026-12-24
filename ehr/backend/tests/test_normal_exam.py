"""normal_exam.py: "Exam normal both eyes except 2+ nuclear sclerosis right eye" fills the exam it covers, keeps the exception, and asks when
anything about it is not certain. Before 2026-12-22 the exam stayed empty and the exception was lost without a question."""
import json
import pathlib
import time

import pytest

from app import coverage, normal_exam, scribe, scribe_review, signing
from app.normal_exam import BACK, FRONT, WHOLE
from tests.test_integrity import h, new_visit, sign  # noqa: F401
from tests.test_needless_questions import ASKED, VISITS, draft
from tests.test_phase1 import env, pytestmark  # noqa: F401

ANTERIOR, FUNDUS = FRONT[1:], BACK[1:]


def empty(**exam) -> scribe.ScribeResult:
    return scribe.ScribeResult(findings=scribe.Exam(**exam), billing=scribe.Billing(visit_code=scribe.Code(code="92014", description="visit", modifiers=[]),
                               procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[]))


def filled(text, d=None):
    d = d or empty()
    normal_exam.fill(d, text, scribe.Evidence)
    return d, {k: v for k, v in d.findings.model_dump().items() if v}


def asked(d, text):
    return [i for i in scribe.review(d, text, {}) if i.kind in scribe.BLOCKING]


def both(fams, *less):
    return {f"{f}_{e}": "normal" for f in fams for e in ("od", "os") if f"{f}_{e}" not in less}


@pytest.mark.parametrize("text,want", [
    ("Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye.", {**both(FRONT), "lens_od": "2+ nuclear sclerosis"}),
    ("Exam is normal except for a trace posterior capsule haze in the left eye.", {**both(WHOLE), "lens_os": "trace posterior capsule haze"}),
    ("Everything looks normal apart from drusen in the right macula.", {**both(WHOLE), "macula_od": "drusen"}),
    ("Dilated exam normal except cotton wool spot left eye.", {**both(BACK), "vessels_os": "cotton wool spot"}),
    ("Slit lamp normal, but mild punctate staining right cornea.", {**both(FRONT), "cornea_od": "mild punctate staining"}),
    ("Dilated exam shows no diabetic retinopathy, no macular edema, otherwise normal both eyes.", both(BACK)), ("Slit lamp: OD normal, OS normal.", both(FRONT)),
    ("Dilated exam normal both eyes except peripheral drusen and pavingstone degeneration both eyes.",
     {**both(BACK), "periphery_od": "peripheral drusen and pavingstone degeneration", "periphery_os": "peripheral drusen and pavingstone degeneration"}),
    # healthy words beside it, an exception first, and speech without a pause
    ("Slit lamp exam normal both eyes, unchanged, white and quiet.", both(FRONT)), ("Dilated exam normal both eyes with healthy rims. Discs sharp, maculas flat.", both(BACK)),
    ("Other than drusen in the left macula the dilated exam is normal.", {**both(BACK), "macula_os": "drusen"}),
    ("annual exam vision twenty twenty both eyes slit lamp exam normal both eyes dilated exam normal both eyes except drusen left macula assessment dry amd", {**both(WHOLE), "macula_os": "drusen"}),
    ("Mother has glaucoma. Slit lamp exam normal both eyes.", both(FRONT)), ("Exam normal both eyes. Family history of glaucoma, macular degeneration, and cataracts.", both(WHOLE)),
    ("Exam normal both eyes. Myopia both eyes.", both(WHOLE)), ("Slit lamp normal both eyes. Deep and quiet chambers.", both(FRONT)),
    ("Rest of the exam is normal.", both(WHOLE)), ("Fundus exam normal both eyes.", both(FUNDUS)), ("Anterior segment is unremarkable in both eyes.", both(ANTERIOR)),
    ("Exam normal OU.", both(WHOLE)), ("SLE WNL OU. DFE WNL OU.", both(WHOLE)), ("Exam: normal.", both(WHOLE)), ("Dilated exam both eyes: no abnormalities.", both(BACK)),
    ("Slit lamp exam normal right eye.", {k: v for k, v in both(FRONT).items() if k.endswith("od")}),
    ("Slit lamp exam normal both eyes except two plus nuclear sclerosis right eye and one plus nuclear sclerosis left eye.",
     {**both(FRONT), "lens_od": "two plus nuclear sclerosis", "lens_os": "one plus nuclear sclerosis"}),
    ("Slit lamp exam normal both eyes, except the right cornea has a small scar and the left lens has a trace cataract.", {**both(FRONT), "cornea_od": "small scar", "lens_os": "trace cataract"}),
    ("Exam normal both eyes except blepharitis both eyes, drusen in both maculas, and a small PVD in the left eye.",
     {**both(WHOLE), "lids_od": "blepharitis", "lids_os": "blepharitis", "macula_od": "drusen", "macula_os": "drusen", "vitreous_os": "small PVD"}),
    ("Other than trace SPK in the right eye, the slit lamp exam is normal.", {**both(FRONT), "cornea_od": "trace SPK"}),
    ("Slit lamp exam normal both eyes. Except 2+ nuclear sclerosis right eye.", {**both(FRONT), "lens_od": "2+ nuclear sclerosis"}),
    ("Slit lamp exam normal both eyes except PCIOL both eyes. Dilated exam normal both eyes except C/D 0.6 OS.", {**both(WHOLE), "lens_od": "PCIOL", "lens_os": "PCIOL", "optic_nerve_os": "C/D 0.6"}),
    ("Exam normal both eyes but she still has floaters.", both(WHOLE)), ("Exam normal both eyes, no prior surgery.", both(WHOLE)),
    ("She wears contact lenses. Artificial tears help. Exam normal both eyes.", both(WHOLE)), ("Family history of glaucoma. Exam normal both eyes.", both(WHOLE)),
    # one eye at the end of two findings belongs to both
    ("Slit lamp exam normal both eyes except corneal ulcer and hypopyon right eye.", {**both(FRONT), "cornea_od": "corneal ulcer", "anterior_chamber_od": "hypopyon"}),
    ("Dilated exam normal both eyes except macular scar and retinal detachment left eye.", {**both(BACK), "macula_os": "macular scar", "periphery_os": "retinal detachment"}),
    ("Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye 3+ nuclear sclerosis left eye.", None),
    ("Pupils, motility and slit lamp exam normal both eyes except trace cell right eye.", {**both(FRONT), "anterior_chamber_od": "trace cell"}),
    ("Slit lamp exam normal both eyes with no cell or flare.", both(FRONT)), ("Dilated exam normal both eyes, no holes or tears.", both(BACK)),
    ("Slit lamp exam normal both eyes. Plan: preservative free tears.", both(FRONT)),
    ("Child with esotropia. Slit lamp exam normal both eyes. Patch right eye two hours a day.", both(FRONT)),
    ("Uh so exam today, slit lamp's all normal, dilated exam's all normal.", both(WHOLE)), ("Rest of the exam normal including red reflex.", both(WHOLE)),
    ("Metal removed with a needle at the slit lamp. The rest of the anterior segment is normal.", both(ANTERIOR)),
    ("Diabetic for ten years, no retinopathy. Dilated exam normal both eyes.", both(BACK)), ("Slit lamp exam normal both eyes, dilated exam deferred.", both(FRONT)),
])
def test_one_sentence_fills_what_it_covers(text, want):
    d, got = filled(text)
    if want is None:                                        # two eyes, no pause between them: asked about
        assert not got.get("lens_od") and not got.get("lens_os") and asked(d, text)
        return
    assert got == want
    # "Metal removed with a needle at the slit lamp." is a treatment of today that the note lacks: that question (left_out.py) is right, and not about the exam
    assert not [i for i in asked(d, text) if i.field != "procedures[treatment]" or "removed" not in text], "and nothing is asked about it"
    for e in d.evidence:                                    # each value shows its own words, which really were dictated
        assert e.quote in text or e.quote.rstrip(".") in text
    assert all(any(e.field == k for e in d.evidence) for k in got)


@pytest.mark.parametrize("text,od,os,filed", [
    # what must stay empty in each eye (a tuple of structures), and what is filed beside "normal"; every line is asked about
    ("Slit lamp normal both eyes except nuclear sclerosis both eyes, 2+ right and 3+ left.", BACK + ("lens",), BACK + ("lens",), {}),      # the grades are not lost
    ("Slit lamp normal both eyes except cell both eyes, 3+ right, trace left.", BACK + ("anterior_chamber",), BACK + ("anterior_chamber",), {}),
    ("Slit lamp normal both eyes except trace flare left eye, right eye as well.", BACK + ("anterior_chamber",), BACK, {"anterior_chamber_os": "trace flare"}),
    ("Slit lamp normal both eyes. The corneal abrasion has not healed.", BACK + ("cornea",), BACK + ("cornea",), {}),
    ("Exam normal both eyes. There is no lens on the left.", (), ("lens",), {}),
    ("Slit lamp normal both eyes. Right eye red.", BACK + ("conjunctiva",), BACK, {}),
    ("Slit lamp normal both eyes except cataract right eye. Oops, left.", WHOLE, WHOLE, {}),                                               # corrected in the next breath
    ("Slit lamp normal both eyes. Well, not quite.", WHOLE, WHOLE, {}), ("Exam is not normal both eyes.", WHOLE, WHOLE, {}),
    ("Exam normal both eyes left macula has a hole", (), WHOLE, {}),                                                                        # no pause between two sentences
    ("Raised mass left eye. Rest of the exam normal.", (), WHOLE, {}),
    ("Dilated exam normal right eye. Left eye drusen.", FRONT, WHOLE, {}),                                                                  # the eye the sentence is not about
    ("Dilated exam normal both eyes. No view of the left retina.", FRONT, WHOLE, {}),                                                       # not seen is not normal
    ("Only the right eye was dilated. Dilated exam normal.", FRONT, WHOLE, {}), ("She's monocular, lost the left eye as a child. Exam normal.", (), WHOLE, {}),
    # a relative's disease does not hide what is said of the patient afterwards
    ("Family history of glaucoma. Slit lamp exam normal both eyes. Trace cell right eye.", BACK + ("anterior_chamber",), BACK, {}),
    ("Father had glaucoma. Dilated exam normal both eyes. Cups are 0.8 both eyes.", FRONT + ("optic_nerve",), FRONT + ("optic_nerve",), {}),
    ("Exam normal both eyes. Family history of cataracts, trace nuclear sclerosis in both eyes.", ("lens",), ("lens",), {}),
    ("exam normal both eyes grandmother had glaucoma nerves are cupped", ("optic_nerve",), ("optic_nerve",), {}),
    ("Mom has cataracts and so does she. Slit lamp exam normal both eyes.", BACK + ("lens",), BACK + ("lens",), {}),
    ("drusen left macula rest of the exam normal both eyes", (), ("macula",), {}),
    # healthy in one structure, not in another
    ("slit lamp normal both eyes chamber flat left eye", BACK, BACK + ("anterior_chamber",), {}), ("Dilated exam normal both eyes. Deep cup right eye.", FRONT + ("optic_nerve",), FRONT, {}),
    ("Dilated exam normal both eyes. Disc margins sharp right, blurred left.", FRONT, FRONT + ("optic_nerve",), {}),
    ("Dilated exam normal both eyes. No interval change in the epiretinal membrane left eye.", FRONT, FRONT + ("macula",), {}),
    ("Dilated exam normal both eyes. No holes on the right. One small one on the left.", FRONT, FRONT + ("periphery",), {}),
    # the second eye, or the exception to "no", named by its value only
    ("Slit lamp exam normal both eyes. No cell on the right, two plus on the left.", BACK, BACK + ("anterior_chamber",), {}),
    ("Dilated exam normal both eyes. No hemorrhages except one on the left.", FRONT, WHOLE, {}),
    ("Slit lamp exam normal both eyes. No infiltrate but still a two millimeter defect.", BACK + ("cornea",), BACK + ("cornea",), {}),
    ("Slit lamp exam normal both eyes. No increase in the guttata.", BACK + ("cornea",), BACK + ("cornea",), {}),
    ("Dilated exam normal both eyes. He would not let me see the left one.", FRONT, WHOLE, {}),
    ("Slit lamp exam normal both eyes. Left pupil bound down at three spots.", BACK, BACK + ("iris",), {}),
    ("Dilated exam normal both eyes except hemorrhages left eye.", FRONT, WHOLE, {}),                                                       # where in the eye? could be anywhere
])
def test_normal_is_not_written_over_what_else_was_said(text, od, os, filed):
    d, got = filled(text)
    assert got == {**{f"{f}_{e}": "normal" for e, less in (("od", od), ("os", os)) for f in WHOLE if f not in less}, **filed}
    assert asked(d, text)


@pytest.mark.parametrize("text,field,value,other", [
    ("Dilated exam normal both eyes. C/D 0.3 OD, 0.9 OS.", "optic_nerve_od", "C/D 0.3", "optic_nerve_os"),
    ("Slit lamp exam normal both eyes. Trace cell on the right, more on the left.", "anterior_chamber_od", "trace cell", "anterior_chamber_os"),
    ("Slit lamp exam normal both eyes. She has guttata.", "cornea_od", "guttata", "cornea_os"),
    ("Slit lamp exam normal both eyes. Guttata, worse on the left.", "cornea_os", "guttata", "cornea_od"),
])
def test_one_eye_filed_does_not_make_the_other_eye_normal(text, field, value, other):
    d, got = filled(text, empty(**{field: value}))
    assert got[field] == value and other not in got and asked(d, text)


def test_a_finding_in_the_part_nobody_called_normal_is_asked_about():
    text = "Normal anterior segment, dilated exam shows a retinal hole left eye."
    d, got = filled(text)
    assert got == both(ANTERIOR) and [i for i in asked(d, text) if "retinal hole left eye" in i.message]
    d.findings.periphery_os = "retinal hole"
    assert not normal_exam.questions(text, d.findings), "answered once the note holds it"


@pytest.mark.parametrize("text", [
    "Exam fairly normal.", "Exam appears normal both eyes.", "Exam not normal.", "Seen in the ER yesterday. Slit lamp exam normal both eyes.", "Slit lamp exam normal both eyes. Sorry, right eye has an ulcer.",
    "Lens 2+ nuclear sclerosis both eyes, otherwise normal.", "Right eye: 2+ nuclear sclerosis. Exam otherwise normal. Left eye: clear lens.",
    "Exam unchanged from last visit except the cataract in the left eye is denser.", "Exam stable both eyes.", "Exam normal both eyes. Ignore that.", "Exam normal both eyes. That was from an old note.", "Slit lamp quiet both eyes.",
    "Undilated fundus view normal."])
def test_an_unclear_sentence_fills_nothing_and_is_asked_about(text):
    d, got = filled(text)
    assert not got and any(i.field in ("findings[normal exam]", "findings[unchanged]") and i.code == coverage.CODE for i in asked(d, text))      # "unchanged" has a question of its own since 2026-12-24


@pytest.mark.parametrize("text", ["Exam was normal last visit.", "Last visit, exam was normal.", "Neuro exam normal.", "If the dilated exam is normal we will see her in a year.", "Return in one year for a dilated exam.",
                                  "Is the exam normal?", "Mother's eye exam was normal.", "Cornea normal both eyes.", "Physical exam normal.", "Slit lamp exam was normal both eyes last year.", "Her brother had a normal slit lamp exam both eyes.", "Motility exam normal both eyes."])
def test_a_sentence_about_something_else_fills_nothing(text):
    assert not filled(text)[1]


def test_an_old_exam_is_never_copied():
    d, got = filled("Exam unchanged from last visit.")
    assert not got and "Nothing is copied" in asked(d, "Exam unchanged from last visit.")[0].message


@pytest.mark.parametrize("text,blank", [
    ("Exam normal both eyes. Assessment: cataract left eye.", {"lens_os"}), ("Exam normal both eyes. Assessment: dry AMD both eyes, stable.", {"macula_od", "macula_os"}),
    ("Exam normal both eyes. Assessment: glaucoma suspect.", {"optic_nerve_od", "optic_nerve_os"}), ("Macula right eye drusen. Everything else normal.", {"macula_od"}),
    ("Cataract surgery both eyes 2020. Slit lamp exam normal both eyes.", {"lens_od", "lens_os"}), ("Exam normal both eyes, C/D 0.3 both eyes.", {"optic_nerve_od", "optic_nerve_os"}),
    ("Mother had glaucoma, patient has macular degeneration both eyes. Dilated exam normal both eyes.", {"macula_od", "macula_os"}), ("Dilated exam normal both eyes. Right eye has a freckle by the arcade.", {"vessels_od"}),
    # what nobody saw stays empty, in that eye and that part only
    ("Only the right eye was dilated. Exam normal both eyes.", {f"{f}_os" for f in BACK}), ("Prosthetic left eye. Exam normal.", {f"{f}_os" for f in WHOLE}),
    ("I could not see the back of the left eye. Exam normal both eyes.", {f"{f}_os" for f in FUNDUS}), ("She's monocular, lost the left eye as a child. Exam normal.", {f"{f}_os" for f in WHOLE}),
    ("Exam normal both eyes. Left fundus shows something odd.", {f"{f}_os" for f in FUNDUS}),
    ("Exam normal both eyes. Patient declined dilation.", {f"{f}_{e}" for f in BACK for e in ("od", "os")}),
])
def test_other_words_about_a_structure_keep_it_empty_and_are_shown(text, blank):
    d, got = filled(text)
    assert not blank & set(got) and got
    assert any(i.field == "findings[normal exam]" and "Left empty" in i.message for i in asked(d, text))
    d, _ = filled(text, empty(**{k: "2+ something" for k in blank}))       # the draft holds it: nothing is left to ask
    assert not any(i.field == "findings[normal exam]" for i in asked(d, text))


@pytest.mark.parametrize("text,names", [
    ("Exam normal both eyes except cataract.", {"cataract"}),                                                     # which eye?
    ("Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye, 1+ on the left.", {"nuclear sclerosis"}),
    ("Exam normal both eyes except a weird spot left eye.", {"exception"}),
    ("Normal slit lamp exam and normal dilated exam except for a few drusen on the right.", {"drusen"}),
    ("Exam normal both eyes except for dry eyes.", {"dry eye"}), ("Slit lamp exam normal both eyes except the cornea.", {"exception"}),
    ("Slit lamp exam normal both eyes except 2+ nuclear sclerosis right uh left eye.", {"nuclear sclerosis"}),
    # the exception of a sentence that fills nothing is not lost with it
    ("Impression: slit lamp exam normal both eyes except 3+ cell right eye.", {"cell"}),
    # the other eye, beside "normal": before, nothing anywhere asked about it
    ("Slit lamp exam normal right eye, left eye has 2+ injection.", {"other eye"}), ("Slit lamp exam normal right eye. Left eye shows 2+ cell and flare.", {"other eye"}),
    ("Right eye slit lamp exam normal. Left eye same except pterygium.", {"other eye", "normal exam"}),
])
def test_an_exception_that_cannot_be_placed_is_asked_about(text, names):
    d, _ = filled(text)
    assert {i.field for i in asked(d, text)} == {f"findings[{n}]" for n in names}


def test_a_draft_that_lost_the_exception_is_asked_about_until_the_note_holds_it():
    """Whoever made the draft: a provider that called the lens normal itself."""
    text = "Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye."
    d = empty(**both(FRONT))
    d.evidence = [scribe.Evidence(field=k, quote=text) for k in both(FRONT)]
    normal_exam.fill(d, text, scribe.Evidence)
    d.review = scribe.review(d, text, {})
    assert "findings[nuclear sclerosis]" in {i.field for i in d.review if i.kind in scribe.BLOCKING}

    def left(**change):
        r = signing.review_submission(d, d.findings.model_copy(update=change), text, {}, [], medications=[], orders=[], billing=d.billing, follow_up=None)
        return {i["field"] for i in r["open_items"]}
    assert "findings[nuclear sclerosis]" in left(plan_text="Return in a year.")
    assert "findings[nuclear sclerosis]" in left(lens_os="2+ NS"), "the other eye"
    assert not left(lens_od="2+ NS")


def test_a_provider_that_filled_everything_itself_is_not_questioned():
    text = "Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye."
    want = {**both(FRONT), "lens_od": "2+ nuclear sclerosis"}
    d = empty(**want)
    d.evidence = [scribe.Evidence(field=k, quote=text) for k in want]
    normal_exam.fill(d, text, scribe.Evidence)
    assert not asked(d, text) and next(e.quote for e in d.evidence if e.field == "cornea_od") == "Slit lamp exam normal both eyes"


def test_what_the_provider_filed_is_never_overwritten():
    d, got = filled("Exam normal both eyes except drusen right macula.", empty(macula_od="few soft drusen", cornea_os="clear"))
    assert got["macula_od"] == "few soft drusen" and got["cornea_os"] == "clear" and got["lens_od"] == "normal"


def test_a_doubt_in_the_exception_is_about_the_exception_only():
    text = "Slit lamp normal both eyes except possible early cataract right eye."
    d, got = filled(text)
    assert got["lens_od"] == "possible early cataract" and {i.field for i in asked(d, text)} == {"lens_od"}


def test_pupils_movements_and_fields_are_never_called_normal():
    assert not [k for k in filled("Exam normal both eyes.")[1] if k.startswith(("pupils", "eom", "visual"))]


# Whole visits with a correct draft, and one more sentence for everything they do not name. Left: the disease of a structure nobody described.
REST = {"SLT", "diabetic, mild NPDR", "BRVO injection", "two returns, natural", "combined day, laser and injection"}


@pytest.mark.parametrize("name", VISITS)
@pytest.mark.parametrize("add", ["Rest of the exam is normal both eyes.", "Exam normal both eyes except as noted."])
def test_the_rest_is_normal_in_a_whole_visit(name, add):
    x = VISITS[name]
    at = min((i for w in ("Assessment", "Plan") if (i := x["say"].find(w)) >= 0), default=len(x["say"]))
    text, d = f"{x['say'][:at].rstrip()} {add} {x['say'][at:]}", draft(x)
    before = {k: v for k, v in d.findings.model_dump().items() if v}
    normal_exam.fill(d, text, scribe.Evidence)
    now = {k: v for k, v in d.findings.model_dump().items() if v}
    assert before.items() <= now.items() and set(now) > set(before) and all(v == "normal" for k, v in now.items() if k not in before)
    assert any(i.field == "findings[normal exam]" for i in asked(d, text)) == (name in REST)


def test_a_diagnosis_code_keeps_its_structure_from_being_called_normal():
    """The draft's codes know diseases no word list here has."""
    d = empty()
    d.billing.icd10_codes = [scribe.Diagnosis(code="H35.52", description="Pigmentary retinal dystrophy", eye="OU")]
    text = "Exam normal both eyes. Assessment: rod cone problem."
    got = filled(text, d)[1]
    assert "macula_od" not in got and got["cornea_od"] == "normal" and any("Pigmentary" in i.message for i in asked(d, text))


def test_the_physician_may_type_normal_where_the_sentence_covers_it():
    """The check of the physician's own edits must not say "the dictation has nothing for OS"."""
    said = "Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye."
    typed = lambda text, ai, final: scribe_review.final_note_checks(ai, final, text, {})  # noqa: E731
    assert not typed(said, {"cornea_od": "normal"}, {"cornea_od": "normal", "cornea_os": "normal"})
    assert typed("Slit lamp exam normal both eyes. Lens 2+ NS right eye.", {"lens_od": "2+ NS"}, {"lens_od": "2+ NS", "lens_os": "2+ NS"}), "the finding of the other eye is still a slip"
    assert typed("Cornea clear right eye.", {"cornea_od": "clear"}, {"cornea_od": "clear", "cornea_os": "clear"})


def test_the_offline_parser_keeps_the_orders_beside_it():
    d = scribe.structure("Slit lamp exam normal both eyes, order OCT macula both eyes. Assessment: cataract OD.", {})
    assert d.findings.cornea_od == "normal" and any("OCT" in str(o) for o in d.orders)


def test_the_offline_parser_does_the_same():
    d = scribe.structure("Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye. Assessment: cataract right eye. Plan: return in one year.", {})
    assert d.findings.lens_od == "2+ nuclear sclerosis" and d.findings.lens_os == d.findings.cornea_od == "normal" and d.findings.macula_od is None


def test_long_and_odd_input_is_quick():
    visits = " ".join(x["say"] for x in VISITS.values())
    for text in (visits + " Exam normal both eyes except drusen right macula.", "exam normal both eyes except drusen " * 1500, "Exam normal both eyes. " + "few drusen right eye, " * 2000,
                 "exam normal " + "but trace edema " * 2000, "exam normal" + " " * 20000 + "x", "Exam normal both eyes except drusen right eye. " * 500):
        t = time.perf_counter()
        normal_exam.read(text)
        assert time.perf_counter() - t < 3, text[:60]


def test_in_the_running_ehr(env, h):  # noqa: F811
    c = env["client"]
    said = "Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye. Assessment: cataract OD. Plan: observe. Return in one year."
    eid, _, note, body = new_visit(c, h, said)
    want = {"lens_od": "2+ nuclear sclerosis", "lens_os": "normal", "cornea_od": "normal", "cornea_os": "normal", "macula_od": None}
    assert {k: note["findings"][k] for k in want} == want
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert r.status_code == 200, r.text
    signed = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    assert '"lens_od": "2+ nuclear sclerosis"' in json.dumps(signed)
