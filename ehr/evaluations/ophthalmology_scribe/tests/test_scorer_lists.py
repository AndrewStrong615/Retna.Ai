"""Scoring 1.1.0 (item-level correspondence for medication / order / procedure lines): positive credit and, more
importantly, the negative controls. A warning earns credit only for the line, the eye, the directions and the kind of
discrepancy it is actually about."""
import pytest
from conftest import cand, mini_case
from scribe_eval import scoring


@pytest.fixture(autouse=True)
def scoring_1_1(monkeypatch):
    monkeypatch.setattr(scoring, "LEGACY_SCORING", False)       # these tests are about the 1.1.0 rule; 1.0.0 is tested last
TEXT = "Start timolol 0.5 percent OD twice daily. Start brimonidine OD three times daily. Cornea OD clear. Assessment: a. Plan: b."
MEDS = [{"fact_id": "t.m0", "name": ["timolol"], "eye": "OD", "sig": ["twice daily"]},
        {"fact_id": "t.m1", "name": ["brimonidine"], "eye": "OD", "sig": ["three times daily"]}]


def med(name, eye, sig):
    return {"name": name, "eye": eye, "sig": sig}


def item(kind, field, message, code):
    return {"kind": kind, "field": field, "message": message, "code": code}


def run(meds, app):
    case = mini_case(exam=[("cornea_od", "clear", "Cornea OD clear", "pos", "def")], meds=MEDS, text=TEXT)
    res = scoring.score_case(case, cand({"cornea_od": "clear"}, [("cornea_od", "Cornea OD clear")], meds=meds), app, [])
    return [(e["class"], a["alerted"]) for e, a in zip(res["errors"], res["review"]["errors_alerted"])], res


WRONG_EYE = [med("timolol 0.5 percent", "OS", "twice daily"), med("brimonidine", "OD", "three times daily")]
EYE_ITEM = item("laterality", "medications[timolol-0.5-percent#1]", "timolol 0.5 percent: dictated \"x\" (OD), filed as OS", "eye_mismatch")


def test_the_matching_item_gets_credit():
    got, res = run(WRONG_EYE, [EYE_ITEM])
    assert got == [("wrong_eye", True)]
    assert res["review"]["app_items"][0]["class"] == "justified"


@pytest.mark.parametrize("bad", [
    item("laterality", "medications[brimonidine#1]", "brimonidine: dictated (OD), filed as OS", "eye_mismatch"),             # another drug
    item("contradiction", "medications[timolol-0.5-percent#1]", "timolol: filed directions \"x\"", "directions_mismatch"),   # another discrepancy
    item("laterality", "medications[timolol-0.5-percent#1]", "timolol 0.5 percent: dictated (OS), filed as OD", "eye_mismatch"),  # names the other eye
    item("laterality", "orders[timolol#1]", "filed as OS", "eye_mismatch"),                                                  # another list
    item("unsupported", "medications", "a generic medication warning", None),                                                # no line, no code
    item("laterality", "cornea_os", "cornea_os: dictated for OD", None),                                                     # an unrelated finding
    item("missing", "medications[timolol-0.5-percent#1]", "filed as OS", "eye_mismatch"),                                    # informational items never count
])
def test_unrelated_warnings_get_no_credit(bad):
    got, _ = run(WRONG_EYE, [bad])
    assert got == [("wrong_eye", False)], bad


def test_directions_error_needs_the_filed_directions_quoted():
    meds = [med("timolol 0.5 percent", "OD", "four times daily"), med("brimonidine", "OD", "three times daily")]
    ok = item("contradiction", "medications[timolol-0.5-percent#1]", "timolol: filed directions \"four times daily\" differ from the dictation", "directions_mismatch")
    other = item("contradiction", "medications[timolol-0.5-percent#1]", "timolol: filed directions \"every hour\" differ from the dictation", "directions_mismatch")
    assert run(meds, [ok])[0] == [("medication_instruction_error", True)]
    assert run(meds, [other])[0] == [("medication_instruction_error", False)]


def test_a_medication_warning_does_not_credit_a_different_kind_of_error():
    meds = [med("timolol 0.5 percent", "OD", "four times daily"), med("brimonidine", "OD", "three times daily")]
    assert run(meds, [EYE_ITEM])[0] == [("medication_instruction_error", False)]


def test_one_item_per_error_not_a_blanket():
    both = [med("timolol 0.5 percent", "OS", "twice daily"), med("brimonidine", "OS", "three times daily")]
    got, _ = run(both, [EYE_ITEM])
    assert sorted(got) == [("wrong_eye", False), ("wrong_eye", True)]       # brimonidine's error has no item of its own


def test_legacy_rule_is_unchanged_for_findings():
    case = mini_case(exam=[("cornea_od", "clear", "Cornea OD clear", "pos", "def")], text=TEXT)
    res = scoring.score_case(case, cand({"cornea_os": "clear"}, [("cornea_os", "Cornea OD clear")]), [{"kind": "laterality", "field": "cornea_os", "message": "m"}], [])
    got = {e["field"]: a["alerted"] for e, a in zip(res["errors"], res["review"]["errors_alerted"])}
    assert got["cornea_os"] is True


def test_scoring_1_0_0_is_literal_and_unchanged(monkeypatch):
    """The historical semantics: the same-field rule only. A list line is never credited, a bare `medications` item is."""
    monkeypatch.setattr(scoring, "LEGACY_SCORING", True)
    assert run(WRONG_EYE, [EYE_ITEM])[0] == [("wrong_eye", False)]
    assert run(WRONG_EYE, [item("laterality", "medications", "any medication warning", None)])[0] == [("wrong_eye", True)]
