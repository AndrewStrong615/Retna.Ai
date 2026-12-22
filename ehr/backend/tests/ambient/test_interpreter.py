"""What a patient or an interpreter says is a complaint, not an examination; the physician's own assessment is kept under its heading."""
from app import scribe
from app.ambient.contracts import Segment
from app.ambient.extractors import RuleExtractor
from app.ambient.session import AmbientSession


def visit(*said):
    s = AmbientSession("x", RuleExtractor())
    s.give_consent("patient", "verbal")
    for i, (who, words) in enumerate(said):
        s.ingest([Segment(id=str(i), speaker=who, text=words, start_ms=i * 3000, final=True)])
    r = s.draft().scribe_result
    return r, scribe.review(r, "\n".join(f"{w.capitalize()}: {t}" for w, t in said), {})


def test_interpreted_floaters_are_not_a_vitreous_finding():
    r, items = visit(("interpreter", "She says she has new floaters in the right eye since Monday."),
                     ("physician", "Vitreous OD clear. Macula OD flat. Assessment: floaters OD. Plan: return in 4 weeks."))
    assert (r.findings.vitreous_od, r.findings.assessment_text) == ("clear", "floaters OD")
    assert not [i for i in items if i.field == "vitreous_od"]


def test_a_finding_under_the_wrong_speaker_is_still_asked_about():
    _, items = visit(("patient", "Cornea OD has an ulcer. Vitreous OD hemorrhage with floaters."), ("physician", "Assessment: ulcer OD."))
    assert {"cornea_od", "vitreous_od"} <= {i.field for i in items}


def test_a_hedged_assessment_under_its_heading_still_asks():
    r, items = visit(("physician", "Macula OS flat. Assessment: possible floaters OS."))
    assert r.findings.assessment_text == "possible floaters OS" and any(i.kind == "uncertain" for i in items)


def test_history_and_negation_under_the_heading_get_no_code():
    for said in ("history of glaucoma OD", "no diabetes", "no exudative changes OD", "mother has diabetes", "wet AMD OS resolved last year", "he used to have glaucoma OD"):
        r, _ = visit(("physician", f"Cornea OD clear. Macula OU flat. Assessment: {said}."))
        assert r.billing.icd10_codes == [], said


def test_a_finding_the_patient_is_said_to_assess_is_asked_about():
    _, items = visit(("patient", "Assessment: cornea OD ulcer."), ("physician", "Macula OU flat. Assessment: ulcer OD."))
    assert "cornea_od" in {i.field for i in items}


def test_a_numbered_list_is_not_filed_as_one():
    r, _ = visit(("physician", "Macula OU flat. Assessment: 1. chalazion OD. 2. Floaters OS."))
    assert r.findings.assessment_text != "1"
