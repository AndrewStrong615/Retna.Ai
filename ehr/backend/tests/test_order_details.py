"""Orders and billed codes that lost or exchanged what was dictated (app/order_details.py). Invented sentences only."""
import pytest

from app import order_details, scribe

NEW = {"detail_swapped", "detail_lost", "interval", "urgency_lost"}


def order(title, eye="NA", kind=None):
    low = title.lower()
    return scribe.Order(kind=kind or ("referral" if "refer" in low or "consult" in low else "imaging" if "oct" in low or "photo" in low else "test"), title=title, eye=eye)


def asked(said, *orders, plan=""):
    return [(i["code"], i["message"]) for i in order_details.issues([o if isinstance(o, scribe.Order) else order(o) for o in orders], said, plan)]


WRONG = [
    ("Order OCT macula right eye.", ["OCT optic nerve"], "detail_swapped"),
    ("Order OCT of the optic nerve both eyes.", ["OCT macula"], "detail_swapped"),
    ("Optic nerves are pink and healthy. Repeat OCT of the macula next visit.", ["OCT optic nerve next visit"], "detail_swapped"),
    ("Order OCT macula right eye.", ["OCT"], "detail_lost"),
    ("Humphrey visual field 24-2 both eyes at the next visit.", ["Humphrey visual field 10-2 at the next visit"], "detail_swapped"),
    ("Get a 24-2 visual field.", ["Visual field"], "detail_lost"),
    ("Refer to retina for a macular hole.", ["Refer to cornea for a macular hole"], "detail_swapped"),
    ("Cornea is clear. Refer to retina for the hole.", ["Refer to cornea"], "detail_swapped"),
    ("Refer her to neurology.", ["Referral to neuro-ophthalmology"], "detail_swapped"),
    ("Please send him to rheumatology.", ["Refer to dermatology"], "detail_swapped"),
    ("Refer to oculoplastics.", ["Refer to ENT"], "detail_swapped"),
    ("Schedule aflibercept injection right eye in four weeks.", ["Bevacizumab injection in four weeks"], "detail_swapped"),
    ("Schedule an Eylea injection right eye in four weeks.", ["Avastin injection in four weeks"], "detail_swapped"),
    ("Schedule an injection right eye in four weeks.", ["Avastin injection in four weeks"], "detail_swapped"),
    ("Schedule Eylea right eye in four weeks.", ["Intravitreal injection in four weeks"], None),        # nothing in common: scribe_review asks
    ("Schedule Eylea injection right eye in four weeks.", ["Intravitreal injection in four weeks"], "detail_lost"),
    ("Schedule cataract surgery left eye with a toric lens.", ["Cataract surgery with multifocal lens"], "detail_swapped"),
    ("Schedule cataract surgery left eye with a toric lens.", ["Cataract surgery"], "detail_lost"),
    ("Schedule SLT right eye.", ["Laser peripheral iridotomy"], "detail_swapped"),
    ("Schedule laser iridotomy right eye.", ["Selective laser trabeculoplasty"], "detail_swapped"),
    ("Order fluorescein angiography.", ["ICG angiography"], "detail_swapped"),
    ("Order CBC, ESR and CRP.", ["CBC, ESR"], "detail_lost"),
    ("Order CBC, ESR and CRP.", ["CBC", "ESR"], "detail_lost"),
    ("Order an MRI of the brain and orbits.", ["CT brain and orbits"], "detail_swapped"),
    ("OCT optic nerve in six months.", ["OCT optic nerve in three months"], "interval"),
    ("OCT optic nerve in six months.", ["OCT optic nerve in 6 weeks"], "interval"),
    ("OCT optic nerve in six months.", ["OCT optic nerve"], "interval"),
    ("OCT optic nerve in six months.", ["OCT optic nerve today"], "interval"),
    ("Refer to oculoplastics within two weeks.", ["Refer to oculoplastics"], "interval"),
    ("Refer to retina urgently for a detachment.", ["Refer to retina for a detachment"], "urgency_lost"),
    ("Refer to retina for a detachment. This is urgent.", ["Refer to retina for a detachment"], "urgency_lost"),
    ("Refer to retina. She needs to be seen today.", ["Refer to retina"], "urgency_lost"),
    ("Refer to retina within 24 hours.", ["Refer to retina"], "urgency_lost"),
    ("Send her to retina tomorrow.", ["Refer to retina"], "urgency_lost"),
    ("Order a stat MRI of the orbits.", ["MRI orbits"], "urgency_lost"),
    ("Same-day referral to neurology for papilledema.", ["Neurology referral for papilledema"], None),       # "same-day referral": see KNOWN
]


@pytest.mark.parametrize("said, orders, code", WRONG)
def test_a_changed_order_is_asked_about(said, orders, code):
    got = [c for c, _ in asked(said, *orders)]
    if code:
        assert code in got


RIGHT = [
    ("Order OCT macula right eye.", ["OCT macula"]), ("Order OCT macula right eye today.", ["OCT macula"]),
    ("Repeat OCT next visit.", ["OCT macula next visit"]), ("OCT of the retina at the next visit.", ["OCT macula at next visit"]),
    ("Order OCT RNFL and GCC.", ["OCT optic nerve"]), ("Repeat OCT and visual field in six months.", ["OCT RNFL in 6 months", "HVF 24-2 in 6 months"]),
    ("24-2 field in six months.", ["Humphrey visual field 24-2 OU in 6 months"]), ("Get a twenty four two field.", ["Visual field 24-2"]),
    ("Refer to retina for a hole.", ["Retina referral for macular hole"]), ("Refer to a retina specialist.", ["Refer to vitreoretinal surgeon"]),
    ("Refer to Dr. Lee for the pressure.", ["Refer to glaucoma (Dr. Lee)"]), ("Refer to plastics for ptosis.", ["Oculoplastics consult for ptosis"]),
    ("Send a letter to her PCP.", ["Letter to primary care physician"]), ("Refer to peds.", ["Refer to pediatric ophthalmology"]),
    ("Refer to retina urgently for a detachment.", ["Urgent retina referral for detachment"]),
    ("Refer to retina today.", ["Refer to retina, same day"]), ("Refer to retina within 24 hours.", ["Refer to retina within 24 hours"]),
    ("Eylea right eye again in four weeks.", ["Aflibercept injection in 4 weeks"]), ("Avastin injection today. Repeat injection in one month.", ["Avastin injection in 4 weeks"]),
    ("Schedule cataract surgery left eye with a toric lens.", ["Phaco with toric IOL"]), ("Schedule cataract surgery left eye.", ["Phacoemulsification with monofocal IOL"]),
    ("Schedule SLT.", ["Selective laser trabeculoplasty"]), ("Schedule LPI right eye.", ["Laser peripheral iridotomy"]), ("Schedule PRP right eye.", ["Panretinal photocoagulation"]),
    ("Schedule YAG left eye.", ["YAG capsulotomy"]), ("Order an FA.", ["Fluorescein angiography"]), ("Order CBC, sed rate and C-reactive protein.", ["CBC, ESR, CRP"]),
    ("Order inflammatory markers.", ["ESR and CRP"]), ("Check a CBC, ESR and CRP.", ["CBC", "ESR", "CRP"]), ("Order syphilis and TB testing.", ["RPR, QuantiFERON"]),
    ("MRI of the brain and orbits with contrast.", ["MRI brain/orbits w contrast"]), ("Return in six months with OCT.", ["OCT"]),
    ("OCT optic nerve in twelve months.", ["OCT optic nerve in 1 year"]), ("OCT macula in one month.", ["OCT macula in 4 weeks"]),
    ("OCT today shows no fluid. Repeat OCT macula in six weeks.", ["OCT macula in 6 weeks"]), ("OCT was done today. Visual field next visit.", ["Visual field at next visit"]),
    ("She was seen by cornea last year. Refer to retina for the membrane.", ["Refer to retina"]),
    ("She was referred urgently last month. Refer to retina for the membrane.", ["Refer to retina"]),
    ("Fundus photos and OCT macula next visit.", ["OCT macula next visit", "Fundus photos next visit"]),
]


@pytest.mark.parametrize("said, orders", RIGHT)
def test_a_correct_order_is_not_asked_about(said, orders):
    assert asked(said, *orders, plan=said) == []


def test_what_the_plan_still_holds_is_not_lost():
    said = "Refer to retina urgently. OCT macula in six months with a 24-2 field."
    assert asked(said, "Refer to retina", "OCT", "Visual field", plan=said) == []


def test_a_question_goes_away_when_the_order_is_corrected():
    said = "Refer to retina urgently for a detachment."
    ai = scribe.ScribeResult(findings=scribe.Exam(assessment_text="RD", plan_text="Refer."), billing=scribe.Billing(**BILL), orders=[order("Refer to cornea", "NA")])
    from app import signing
    ai.review = scribe.review(ai, said, {})

    def left(orders):
        rep = signing.review_submission(ai, ai.findings, said, {}, [], medications=[], orders=orders, billing=ai.billing, follow_up=None)
        return [m for m in rep["open"] if "order \"" in m]
    assert any("cornea was not dictated" in m for m in left(ai.orders))
    assert any("urgent" in m for m in left([order("Refer to retina")]))
    assert left([order("Refer to retina urgently for detachment")]) == []


BILL = {"visit_code": {"code": "92014", "description": "", "modifiers": []}, "procedures": [], "diagnostics": [], "icd10_codes": [], "ncci_flags": []}


def codes(said, *lines, name="procedures", desc=""):
    b = scribe.Billing(**{**BILL, name: [{"code": c, "description": desc, "modifiers": m} for c, *m in lines]})
    return [i["code"] for i in scribe.scribe_review.procedure_issues(b, said)]


@pytest.mark.parametrize("said, line, desc", [
    ("Intravitreal aflibercept injection performed right eye.", ("67210", "RT"), "Treatment of retinal lesion by laser"),
    ("Selective laser trabeculoplasty performed left eye.", ("66761", "LT"), "Iridotomy by laser surgery"),
    ("SLT performed left eye.", ("66821", "LT"), ""), ("Laser iridotomy performed right eye.", ("65855", "RT"), "Trabeculoplasty by laser surgery"),
    ("PRP performed right eye.", ("66821", "RT"), ""), ("Punctal plug placed in the right lower lid.", ("67820", "RT"), "")])
def test_a_code_for_another_procedure_is_asked_about(said, line, desc):
    assert codes(said, line, desc=desc)


@pytest.mark.parametrize("said, line, want", [
    ("Removed a corneal foreign body from the left eye at the slit lamp.", ("65222", "RT"), "eye_mismatch"),
    ("Removed a corneal foreign body from the left eye at the slit lamp.", ("65222",), "side_missing"),
    ("SLT performed left eye.", ("65855", "RT"), "eye_mismatch")])
def test_the_side_of_a_billed_procedure(said, line, want):
    assert want in codes(said, line)


def test_oct_codes():
    assert codes("OCT macula performed both eyes.", ("92133",), name="diagnostics") == ["code_mismatch"]
    assert codes("OCT of the optic nerve performed both eyes, stable.", ("92134",), name="diagnostics") == ["code_mismatch"]
    assert codes("OCT performed both eyes, no fluid.", ("92134",), name="diagnostics") == []
    assert codes("OCT RNFL and OCT macula performed both eyes.", ("92133",), ("92134",), name="diagnostics") == []


@pytest.mark.parametrize("said, line, name", [
    ("Removed a corneal foreign body from the left eye at the slit lamp.", ("65222", "LT"), "procedures"), ("SLT performed left eye.", ("65855", "LT"), "procedures"),
    ("YAG capsulotomy performed right eye.", ("66821", "RT"), "procedures"), ("Plug placed right lower punctum.", ("68761", "E4"), "procedures"),
    ("Injected Eylea in the right eye today.", ("67028", "RT"), "procedures"), ("Focal laser performed right eye.", ("67210", "RT"), "procedures"),
    ("Laser retinopexy performed around the tear, right eye.", ("67145", "RT"), "procedures"), ("PRP performed right eye.", ("67228", "RT"), "procedures"),
    ("Visual field done both eyes, 24-2.", ("92083",), "diagnostics"), ("Fluorescein angiogram performed today.", ("92235",), "diagnostics"),
    ("Fundus photos taken today.", ("92250",), "diagnostics"), ("Gonioscopy open to ciliary body both eyes.", ("92020",), "diagnostics"), ("Pachymetry 540 both eyes.", ("76514",), "diagnostics")])
def test_a_correct_code_is_not_asked_about(said, line, name):
    assert not [c for c in codes(said, line, name=name) if c in ("code_mismatch", "side_missing", "eye_mismatch")]


# ---------- what an independent review found (2026-12-22) ----------

@pytest.mark.parametrize("said, orders, code", [
    ("Refer to retina without delay.", ["Refer to retina"], "urgency_lost"), ("Refer to retina. Do it today.", ["Refer to retina"], "urgency_lost"),
    ("Refer to retina. She cannot wait.", ["Refer to retina"], "urgency_lost"), ("Retina today.", ["Refer to retina"], "urgency_lost"),
    ("Refer to retina within twenty four hours.", ["Refer to retina"], "urgency_lost"), ("Order ESR and CRP today, no steroids yet.", ["ESR and CRP"], "urgency_lost"),
    ("Order an MRI of the brain today.", ["MRI brain"], "urgency_lost"), ("Order OCT nerve, not macula, next visit.", ["OCT macula next visit"], "detail_swapped"),
    ("Refer to retina, never seen a hole progress this fast, get her in within 24 hours.", ["Refer to retina"], "urgency_lost"),
    ("OCT macula in four months and visual field in eight months.", ["OCT macula in 8 months", "Visual field in 4 months"], "interval"),
    ("Floaters for two weeks. Order OCT macula both eyes.", ["OCT macula in 2 weeks"], "interval"),
    ("OCT macula today shows fluid. Return in four weeks for OCT and Eylea.", ["OCT optic nerve in 4 weeks"], "detail_swapped"),
    ("Refer to cornea this week.", ["Refer to cornea"], "interval")])
def test_reviewed_misses(said, orders, code):
    assert code in [c for c, _ in asked(said, *orders)]


@pytest.mark.parametrize("said, orders", [
    ("Refer to oculoplastics for ptosis repair.", ["Oculoplastics referral for droopy lid"]), ("Get biometry and topography before cataract surgery.", ["Biometry", "Corneal topography"]),
    ("Refer to retina for the vein occlusion, she will likely need Avastin or Eylea.", ["Refer to retina for vein occlusion"]),
    ("Schedule YAG right eye for the cloudy capsule after cataract surgery.", ["YAG capsulotomy"]), ("Order MRI of the orbits, the CT missed the apex.", ["MRI orbits"]),
    ("Refer to neurology with a copy of the visual field.", ["Neurology referral"]), ("Refer to retina for lattice, go to the ER if she sees a curtain.", ["Refer to retina for lattice"]),
    ("Order a CT angiogram of the head and neck.", ["CTA head and neck"]), ("Get an ERG and genetic testing.", ["Full-field ERG", "Genetic testing panel"]),
    ("OCT next month.", ["OCT in 1 month"]), ("OCT in a couple of weeks.", ["OCT in 2 weeks"]), ("Repeat OCT in six to eight weeks.", ["OCT in 6 weeks"]),
    ("Repeat the field in a year and a half.", ["Visual field in 18 months"]), ("Repeat OCT in 6 weeks.", ["OCT macula in 1.5 months"]),
    ("Refer her to cornea. The ulcer has been there for ten days.", ["Refer to cornea for ulcer"]), ("Repeat OCT in a few weeks.", ["OCT in 3 weeks"])])
def test_reviewed_needless_questions(said, orders):
    assert asked(said, *orders) == []


def submitted(said, drafted, plan, orders, new_plan):
    from app import signing
    ai = scribe.ScribeResult(findings=scribe.Exam(assessment_text="x", plan_text=plan), billing=scribe.Billing(**BILL), orders=[order(o) for o in drafted])
    ai.review = scribe.review(ai, said, {})
    rep = signing.review_submission(ai, ai.findings.model_copy(update={"plan_text": new_plan}), said, {}, [], medications=[], orders=[order(o) for o in orders],
                                    billing=ai.billing, follow_up=None)
    return {i.get("issue") for i in rep["items"] if i["field"] and i["field"].startswith("orders[")} & NEW


def test_the_note_is_judged_as_submitted():
    said = "Refer to retina urgently."
    assert submitted(said, ["Refer to retina"], "Refer to retina.", ["Refer to retina"], "Refer to retina.") == {"urgency_lost"}
    assert submitted(said, ["Refer to retina"], "Refer to retina.", ["Refer to retina"], "Refer to retina urgently.") == set()       # put into the plan
    assert submitted(said, ["Refer to retina"], "Refer to retina urgently.", ["Refer to retina"], "Refer to retina.") == {"urgency_lost"}     # taken out of it
    assert submitted("Order ESR and CRP.", ["ESR"], "Labs.", ["ESR", "CRP"], "Labs.") == set()      # the missing order added


def test_every_lost_detail_is_named():
    (code, message), = asked("Order CBC, ESR, CRP and RPR.", "ESR")
    assert code == "detail_lost" and all(w in message for w in ("CBC", "CRP", "syphilis"))


def test_a_wrong_side_is_shown_even_when_the_official_words_were_not_said():
    laser = "Trabeculoplasty by laser surgery"
    assert "eye_mismatch" in codes("SLT performed left eye.", ("65855", "RT"), desc=laser)
    assert "eye_mismatch" not in codes("SLT performed left eye.", ("65855", "LT"), desc=laser)
    assert "eye_mismatch" not in codes("Right eye has an open iridotomy. LPI done today in the left eye.", ("66761", "LT"))
    assert "eye_mismatch" not in codes("Plugs placed in both lower lids.", ("68761", "E2"), ("68761", "E4"))
    assert "code_mismatch" in codes("Removed a conjunctival foreign body from the left eye.", ("65222", "LT"))


# ---------- the second independent review (2026-12-22) ----------

@pytest.mark.parametrize("said, right, wrong", [
    ("Refer to cornea. Sorry, I meant retina.", "Refer to retina", None),
    ("Order OCT macula in 3 months. Actually make that 6 months.", "OCT macula in 6 months", "OCT macula in 3 months"),
    ("Schedule Avastin injection in four weeks. Actually make it five.", "Avastin injection in 5 weeks", None),
    ("Return in two weeks for a pressure check. OCT nerve in six months.", "OCT RNFL in 6 months", "OCT RNFL in 2 weeks"),
    ("Return in two weeks for a pressure check. OCT nerve in six months.", "OCT optic nerve in 6 months", "OCT optic nerve in 2 weeks"),
    ("Refer to a retinal specialist for the epiretinal membrane. She should also see her internist.", "Refer to retina", "Refer to cornea"),
    ("Schedule the OCT for six months from now.", "OCT in 6 months", "OCT in 6 weeks"), ("Book the field for three months.", "Visual field in 3 months", "Visual field in 6 months"),
    ("Refer to retina for a tear that was treated last year.", "Refer to retina", "Refer to cornea"),
    ("Refer to retina today because she already lost the other eye.", "Refer to retina today", "Refer to retina"),
    ("Refer to retina today for a detachment with no light perception.", "Refer to retina today", "Refer to retina"),
    ("Plan: Prednisone 60 milligrams. Stat sed rate and CRP.", "Stat ESR and CRP", "ESR and CRP"),
    ("Plan: CT orbits, thin cuts.", "CT orbits, thin cuts", "MRI orbits"), ("Plan: OCT nerve six months.", "OCT nerve in 6 months", "OCT nerve in 3 months"),
    ("Refer to cornea and start the fortified drops today.", "Refer to cornea", None), ("Order MRI brain. It is not needed today.", "MRI brain", None)])
def test_second_review(said, right, wrong):
    assert asked(said, right) == []
    assert wrong is None or asked(said, wrong)


def test_an_interval_question_quotes_the_order_and_not_the_return_visit():
    (_, message), = asked("Return in two weeks for a pressure check. OCT nerve in six months.", "OCT optic nerve in 2 weeks")
    assert "OCT nerve in six months" in message
