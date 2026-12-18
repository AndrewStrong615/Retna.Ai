"""Regression tests for the sixth review of PR 78 (2026-12-18): negated eyes, historical and wrong-patient corrections,
contradictory imaging, conflicting prescriptions, bilateral retractions. Rule extractor and fake provider; one segment,
sentence segments, incremental drafts, restore; positive controls. Synthetic data only; no paid call; simulated results show
mechanics, not clinical accuracy.
"""
from .test_review_regressions import claude_session
from .test_review_round3 import S, billed, draft
from .test_review_round5 import INJ, active, blocking, meaning, plan, provider, scripted, stream  # noqa: F401

P = "physician"
INJ_OS = "I also injected Eylea OS today."
INJ_FACT = ("injected Eylea OD today", "procedure", dict(value="intravitreal injection (Eylea)", eye="OD", temporality="completed"))
INJ_OS_FACT = ("injected Eylea OS today", "procedure", dict(value="intravitreal injection (Eylea)", eye="OS", temporality="completed"))


def held(d):
    return [f for f in d.facts if f.status == "contradicted"]


def dx(d):
    return [c.code for c in d.scribe_result.billing.diagnostics]


def meds(d):
    return d.scribe_result.medications


# ============================================================================== 1. negated eye

def test_not_the_left_eye_is_never_taken_as_the_target():
    d = draft((P, INJ), (P, "Sorry, not the left eye."))
    assert ("67028", ["LT"]) not in billed(d) and billed(d) == [] and blocking(d)


def test_not_the_right_eye_is_never_taken_as_the_target():
    d = draft((P, INJ), (P, "Sorry, not the right eye."))
    assert ("67028", ["LT"]) not in billed(d) and billed(d) == [] and blocking(d)


def test_negated_eye_same_segment_and_paraphrases():
    for tail in ("Sorry, not the left eye.", "Sorry, it was not OS.", "Wait, not the left one, sorry.", "No, I did not mean the left eye."):
        d = draft((P, INJ + " " + tail))
        assert ("67028", ["LT"]) not in billed(d), tail
        assert billed(d) == [] and blocking(d), tail


def test_negated_eye_keeps_evidence_of_both_statements():
    d = draft((P, INJ), (P, "Sorry, not the left eye."))
    f = held(d)
    assert f and any("not the left" in e.quote for x in f for e in x.evidence) and any("injected" in e.quote for x in f for e in x.evidence)


def test_not_left_but_right_names_the_right_eye():
    d = draft((P, "I injected Eylea OS today."), (P, "Sorry, not the left eye, the right eye."))
    assert billed(d) == [("67028", ["RT"])]


def test_provider_negated_eye():
    d = provider({INJ: [INJ_FACT]}, INJ, "Sorry, not the left eye.")
    assert billed(d) == [] and blocking(d)


def test_provider_that_signals_the_negated_eye_as_the_correction_is_not_believed():
    from app.ambient import claude
    from .test_review_regressions import FakeClient, pfact

    def script(text):
        target = text.split("TARGET:")[1]
        r = [x.split(" ", 1)[0] for x in target.strip().splitlines()]
        if "injected" in target:
            return claude.PBatch(facts=[pfact(r[0], *INJ_FACT[:2], **INJ_FACT[2])], signals=[])
        return claude.PBatch(facts=[], signals=[claude.PSignal(ref=r[0], focus_eye=None, eye_correction="OS", corrects_previous=False, question_symptoms=[], answer=None)])
    s = claude_session(FakeClient(script))
    s.ingest([S(0, P, INJ)])
    s.ingest([S(1, P, "Sorry, not the left eye.")])
    d = s.draft()
    assert ("67028", ["LT"]) not in billed(d) and blocking(d)


# ============================================================================== 2. historical corrections

def test_that_injection_was_last_week_is_not_billed_today():
    d = draft((P, INJ), (P, "Actually, that injection was last week."))
    assert billed(d) == [] and not [f for f in active(d, "procedure")]
    old = [f for f in d.facts if f.category == "procedure"]
    assert old and old[0].status == "superseded"
    assert [f.temporality for f in d.facts if f.status == "active" and f.field == "intravitreal injection"] == ["historical"]


def test_historical_correction_paraphrases_and_same_segment():
    for tail in ("Actually, that injection was last week.", "Wait, that Eylea injection was two weeks ago.",
                 "Sorry, it was a week ago.", "Correction, that was from last month."):
        for d in (draft((P, INJ + " " + tail)), draft((P, INJ), (P, tail))):
            assert billed(d) == [], tail
            assert not active(d, "procedure"), tail


def test_historical_correction_leaves_other_events_alone():
    d = draft((P, "Right macula has drusen."), (P, INJ), (P, "Actually, that injection was last week."))
    assert billed(d) == [] and d.scribe_result.findings.macula_od == "drusen"


def test_historical_statement_with_nothing_to_correct_stays_history():
    d = draft((P, "That injection was last week."))
    assert billed(d) == [] and [f.category for f in d.facts if f.status == "active"] == ["ocular_history"]


def test_historical_correction_names_the_eye_it_corrects():
    d = draft((P, INJ), (P, INJ_OS), (P, "Actually, the right eye injection was last week."))
    assert billed(d) == [("67028", ["LT"])]


def test_provider_historical_correction():
    d = provider({INJ: [INJ_FACT]}, INJ, "Actually, that injection was last week.")
    assert billed(d) == []


# ============================================================================== 3. wrong patient

def test_wrong_patient_quarantines_the_procedure_and_asks():
    d = draft((P, INJ), (P, "Sorry, wrong patient."))
    assert billed(d) == [] and not active(d, "procedure") and blocking(d)
    assert "Eylea" not in plan(d) and "injected" not in plan(d)
    assert any("patient" in i.message.lower() for i in blocking(d))
    ev = [e.quote for f in held(d) for e in f.evidence]
    assert any("injected" in q for q in ev) and any("wrong patient" in q for q in ev)


def test_wrong_patient_same_segment_and_paraphrases():
    for tail in ("Sorry, wrong patient.", "Oops, that was for a different patient.", "Wait, this is the wrong chart.",
                 "I mixed up the patients."):
        for d in (draft((P, INJ + " " + tail)), draft((P, INJ), (P, tail))):
            assert billed(d) == [] and blocking(d), tail
            assert not active(d, "procedure"), tail


def test_wrong_patient_with_nothing_before_it_still_blocks_signing():
    d = draft((P, "Sorry, wrong patient."))
    assert blocking(d)


def test_wrong_patient_holds_billing_events_and_never_moves_data():
    d = draft((P, "We did an OCT today. It shows fluid OD."), (P, INJ), (P, "Sorry, wrong patient."))
    assert billed(d) == [] and dx(d) == [] and blocking(d)
    assert all(f.status != "active" for f in d.facts if f.category in ("procedure", "imaging_interpretation"))


def test_provider_wrong_patient():
    d = provider({INJ: [INJ_FACT]}, INJ, "Sorry, wrong patient.")
    assert billed(d) == [] and blocking(d)


def test_a_phrase_like_patient_is_fine_is_not_a_retraction():
    d = draft((P, INJ), (P, "The patient tolerated it well."))
    assert billed(d) == [("67028", ["RT"])] and not blocking(d)


# ============================================================================== 4. contradictory imaging

OCT_FLUID = "Today's OCT shows fluid OD."
OCT_DRY = "Today's OCT shows no fluid OD."


def test_contradictory_oct_is_held_and_not_billed():
    d = draft((P, OCT_FLUID), (P, OCT_DRY))
    assert dx(d) == [] and blocking(d)
    assert len([f for f in d.facts if f.category == "imaging_interpretation" and f.status == "contradicted"]) == 2
    assert any(i.kind == "contradiction" for i in blocking(d))


def test_contradictory_oct_paraphrases_and_order():
    for a, b in ((OCT_DRY, OCT_FLUID), (OCT_FLUID, "Today's OCT shows no fluid in the right eye."),
                 (OCT_FLUID, "Today's OCT of the right eye is dry without any fluid.")):
        d = draft((P, a), (P, b))
        assert dx(d) == [], (a, b)


def test_contradictory_oct_same_segment():
    d = draft((P, OCT_FLUID + " " + OCT_DRY))
    assert dx(d) == [] and blocking(d)


def test_contradiction_with_a_correction_cue_is_a_replacement():
    d = draft((P, OCT_FLUID), (P, "Actually, today's OCT shows no fluid OD."))
    assert dx(d) == ["92134"] and not blocking(d)
    assert [f.status for f in d.facts if f.category == "imaging_interpretation"] == ["superseded", "active"]


def test_repeated_oct_statement_is_still_one_event():
    d = draft((P, OCT_FLUID), (P, OCT_FLUID))
    assert dx(d) == ["92134"] and len(active(d, "imaging_interpretation")) == 1 and not blocking(d)


def test_two_different_findings_on_the_same_oct_are_kept():
    d = draft((P, OCT_FLUID), (P, "Today's OCT shows thinning OD."))
    assert dx(d) == ["92134"] and len(active(d, "imaging_interpretation")) == 2


def test_oct_with_different_results_in_each_eye_is_not_a_conflict():
    d = draft((P, OCT_FLUID), (P, "Today's OCT shows no fluid OS."))
    assert dx(d) == ["92134"] and not blocking(d)


def test_provider_contradictory_imaging():
    a = ("Today's OCT shows fluid OD", "imaging_interpretation", dict(structure="oct", value="fluid", eye="OD"))
    b = ("Today's OCT shows no fluid OD", "imaging_interpretation", dict(structure="oct", value="no fluid", eye="OD"))
    d = provider({OCT_FLUID: [a], OCT_DRY: [b]}, OCT_FLUID, OCT_DRY)
    assert dx(d) == [] and blocking(d)


# ============================================================================== 5. conflicting prescriptions

def test_conflicting_frequencies_block_the_prescription():
    d = draft((P, "Start latanoprost OD nightly."), (P, "Start latanoprost OD twice daily."))
    assert meds(d) == [] and blocking(d) and "latanoprost" not in plan(d).lower()
    assert len([f for f in d.facts if f.category == "prescription" and f.status == "contradicted"]) == 2


def test_conflict_paraphrases_and_same_segment():
    for a, b in (("Start latanoprost OD nightly.", "Start latanoprost OD twice daily."),
                 ("Start latanoprost OD at bedtime.", "Start latanoprost OD in the morning."),
                 ("Start latanoprost OD once daily.", "Start latanoprost OD three times a day.")):
        for d in (draft((P, a), (P, b)), draft((P, a + " " + b))):
            assert meds(d) == [] and blocking(d), (a, b)


def test_same_instruction_in_other_words_is_one_prescription():
    d = draft((P, "Start latanoprost OD nightly."), (P, "Start latanoprost OD at bedtime."))
    assert len(meds(d)) == 1 and not blocking(d)


def test_identical_prescription_twice_is_one():
    d = draft((P, "Start latanoprost OD nightly."), (P, "Start latanoprost OD nightly."))
    assert len(meds(d)) == 1 and not blocking(d)


def test_spoken_correction_replaces_the_instruction():
    d = draft((P, "Start latanoprost OD nightly."), (P, "Actually, start latanoprost OD twice daily."))
    assert [m.sig for m in meds(d)] == ["twice daily"] and not blocking(d)


def test_other_eye_prescription_is_not_a_conflict_or_a_replacement():
    d = draft((P, "Start latanoprost OD nightly."), (P, "Actually, start latanoprost OS twice daily."))
    assert sorted((m.eye, m.sig) for m in meds(d)) == [("OD", "nightly"), ("OS", "twice daily")]


def test_different_eyes_different_frequency_both_kept():
    d = draft((P, "Start latanoprost OD nightly."), (P, "Start latanoprost OS twice daily."))
    assert len(meds(d)) == 2 and not blocking(d)


def test_detail_added_later_is_kept_not_a_conflict():
    d = draft((P, "Start latanoprost OD."), (P, "Start latanoprost OD nightly."))
    assert [m.sig for m in meds(d)] == ["nightly"] and not blocking(d)


def test_start_then_stop_without_a_cue_is_a_conflict():
    d = draft((P, "Start latanoprost OD nightly."), (P, "Stop latanoprost OD."))
    assert meds(d) == [] and blocking(d)


def test_provider_conflicting_prescriptions():
    def rx(sig):
        return ("latanoprost", "prescription", dict(med_name="latanoprost", med_action="start", med_sig=sig, eye="OD",
                                                    value="latanoprost", temporality="planned"))
    a, b = "Start latanoprost OD nightly.", "Start latanoprost OD twice daily."
    qa = ("Start latanoprost OD nightly", rx("nightly")[1], rx("nightly")[2])
    qb = ("Start latanoprost OD twice daily", rx("twice daily")[1], rx("twice daily")[2])
    d = provider({a: [qa], b: [qb]}, a, b)
    assert meds(d) == [] and blocking(d)


# ============================================================================== 6. bilateral retractions

RIGHT_NO = "Wait, we did not inject the right eye today."


def test_retracting_one_eye_keeps_the_other_eyes_injection():
    d = draft((P, INJ), (P, INJ_OS), (P, RIGHT_NO))
    assert billed(d) == [("67028", ["LT"])]
    assert [f.eye for f in active(d, "procedure") if f.certainty == "asserted"] == ["OS"]
    assert "right eye today" not in plan(d)


def test_retracting_the_left_keeps_the_right():
    d = draft((P, INJ), (P, INJ_OS), (P, "Wait, we did not inject the left eye today."))
    assert billed(d) == [("67028", ["RT"])]


def test_bilateral_retraction_paraphrases_and_same_segment():
    for tail in (RIGHT_NO, "Scratch that, no injection OD today.", "Sorry, we never injected the right eye."):
        for d in (draft((P, INJ + " " + INJ_OS + " " + tail)), draft((P, INJ), (P, INJ_OS), (P, tail))):
            assert billed(d) == [("67028", ["LT"])], tail


def test_retraction_without_an_eye_hits_the_event_named_only():
    d = draft((P, INJ), (P, INJ_OS), (P, "Wait, we did not do an injection today."))
    assert billed(d) == [] and blocking(d)


def test_retraction_of_both_eyes_removes_both():
    d = draft((P, INJ), (P, INJ_OS), (P, "Wait, we did not inject either eye today."))
    assert billed(d) == []


def test_provider_bilateral_retraction():
    neg = ("we did not inject the right eye today", "procedure", dict(value="intravitreal injection", eye="OD",
                                                                      certainty="negated", temporality="current"))
    d = provider({INJ: [INJ_FACT], INJ_OS: [INJ_OS_FACT], RIGHT_NO: [neg]}, INJ, INJ_OS, RIGHT_NO)
    assert billed(d) == [("67028", ["LT"])]


# ============================================================================== 7. segmentation, restore, incremental

def test_new_cases_mean_the_same_in_every_segmentation():
    cases = [[INJ, "Sorry, not the left eye."], [INJ, "Actually, that injection was last week."], [INJ, "Sorry, wrong patient."],
             [OCT_FLUID, OCT_DRY], ["Start latanoprost OD nightly.", "Start latanoprost OD twice daily."],
             [INJ, INJ_OS, RIGHT_NO]]
    for texts in cases:
        one = draft((P, " ".join(texts)))
        many = draft(*[(P, t) for t in texts])
        live = stream(texts, draft_each=True)
        restored = stream(texts, draft_each=True, restore_at=len(texts) - 2)
        assert meaning(one) == meaning(many) == meaning(live) == meaning(restored), texts


# ============================================================================== 8. never resolved by itself

def test_a_held_event_is_not_released_by_a_later_vague_statement():
    d = draft((P, INJ), (P, "Sorry, not the left eye."), (P, "It was the right eye."))
    assert billed(d) == [] and blocking(d)


def test_wrong_patient_is_not_undone_by_a_later_remark():
    d = draft((P, INJ), (P, "Sorry, wrong patient."), (P, "Never mind, it is fine."))
    assert billed(d) == [] and blocking(d)


def test_positive_control_confirming_the_eye_changes_nothing():
    d = draft((P, INJ), (P, "Yes, the right eye."))
    assert billed(d) == [("67028", ["RT"])] and not blocking(d)


def test_positive_control_a_negated_eye_in_an_exam_statement_is_not_a_correction():
    d = draft((P, INJ), (P, "No flashes in the left eye."))
    assert billed(d) == [("67028", ["RT"])] and not blocking(d)
