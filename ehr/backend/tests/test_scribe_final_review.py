"""The physician's final edits (signing.review_final + scribe_review.final_note_checks). No database, no network.

Wrong-eye edits, accidental numbers, assessment/plan clashes; and that a legitimate override is NOT treated as an error."""
from app import scribe, signing
from tests.test_scribe_review import draft


def final_review(ai, final_changes, text, on_file=None, ack=()):
    final = scribe.Exam(**{**ai.findings.model_dump(), **final_changes})
    return signing.review_final(ai, final, text, on_file or {}, list(ack))


def two_eye_draft():
    text = "Macula OD flat. Cornea OS clear. Assessment: normal. Plan: observe."
    return text, draft({"macula_od": "flat", "cornea_os": "clear"},
                       {"macula_od": "Macula OD flat.", "cornea_os": "Cornea OS clear."}, assessment="normal", plan="observe")


def test_unedited_note_has_nothing_open():
    text, ai = two_eye_draft()
    assert final_review(ai, {}, text)["open"] == []


def test_finding_moved_to_the_wrong_eye_is_open():
    text, ai = two_eye_draft()
    rep = final_review(ai, {"macula_od": None, "macula_os": "flat"}, text)
    assert any("macula_os" in m for m in rep["open"])
    # acknowledging it (the physician meant it) lets the note be signed, and the edit is recorded as the physician's
    rep2 = final_review(ai, {"macula_od": None, "macula_os": "flat"}, text, ack=["laterality:macula_os"])
    assert not any("macula_os" in m for m in rep2["open"]) and rep2["provenance"]["macula_os"]["source"] == "physician"


def test_note_text_naming_the_other_eye_is_open():
    text, ai = two_eye_draft()
    rep = final_review(ai, {"macula_od": "flat OS"}, text)
    assert any("macula_od" in m for m in rep["open"])


def test_new_wording_is_a_legitimate_override_not_an_error():
    text, ai = two_eye_draft()
    rep = final_review(ai, {"macula_od": "flat, foveal reflex present", "cornea_os": "clear and compact"}, text)
    assert rep["open"] == []
    assert {c["field"] for c in rep["corrections"]} == {"macula_od", "cornea_os"}


def test_physician_adds_a_finding_for_the_second_eye_that_was_dictated():
    text = "Macula OD flat. Macula OS flat. Plan: observe. Assessment: normal."
    ai = draft({"macula_od": "flat"}, {"macula_od": "Macula OD flat."}, assessment="normal")
    assert final_review(ai, {"macula_os": "flat"}, text)["open"] == []


def test_accidental_number_change_is_open_but_a_dictated_number_is_not():
    text = "Optic nerve OD cup to disc 0.4. Optic nerve OS cup to disc 0.5. Assessment: suspect. Plan: observe."
    ai = draft({"optic_nerve_od": "cup to disc 0.4", "optic_nerve_os": "cup to disc 0.5"},
               {"optic_nerve_od": "Optic nerve OD cup to disc 0.4.", "optic_nerve_os": "Optic nerve OS cup to disc 0.5."}, assessment="suspect")
    assert any("optic_nerve_od" in m for m in final_review(ai, {"optic_nerve_od": "cup to disc 0.9"}, text)["open"])
    assert final_review(ai, {"optic_nerve_od": "cup to disc 0.5"}, text)["open"] == []


def test_assessment_and_plan_about_different_eyes():
    text, ai = two_eye_draft()
    rep = final_review(ai, {"assessment_text": "wet AMD right eye", "plan_text": "inject left eye today"}, text)
    assert any("plan_text" in m or "assessment" in m for m in rep["open"])


def test_changed_technician_value_still_a_contradiction():
    text, ai = two_eye_draft()
    rep = final_review(ai, {"pupils_od": "sluggish"}, text, on_file={"pupils_od": "round and reactive"})
    assert any("pupils_od" in m for m in rep["open"])


def test_removing_a_finding_does_not_leave_its_warning():
    text = "Cornea OD clear. Assessment: normal. Plan: observe."
    ai = draft({"cornea_od": "clear", "iris_od": "normal"}, {"cornea_od": "Cornea OD clear."}, assessment="normal")
    assert any("iris_od" in m for m in final_review(ai, {}, text)["open"])
    assert final_review(ai, {"iris_od": None}, text)["open"] == []


