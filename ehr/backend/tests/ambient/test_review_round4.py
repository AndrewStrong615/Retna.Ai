"""Regression tests for the fourth review of PR 78 (2026-12-18): conservative billing eligibility.

One policy (reconcile._eligibility) decides every code: the event happened, at THIS encounter, by the right provider, not
hearsay, not counterfactual, not later canceled or corrected, laterality stated, no unresolved review item. These tests
cover the independently reported cases, other ways to say the same things, mixed events, and positive controls so that
valid work is not suppressed. Synthetic data only; provider tests use a FAKE client (no network, no paid call).
"""
import pytest

from app.ambient import claude

from .test_review_regressions import FakeClient, claude_session, pfact, refs
from .test_review_round3 import S, billed, draft, issues, procs


def dx_codes(d):
    return [c.code for c in d.scribe_result.billing.diagnostics]


def imaging(d):
    return [f for f in d.facts if f.category == "imaging_interpretation"]


def withheld_note(d):
    return [i for i in d.uncertainties if i.message.startswith("Not suggested for billing")]


# ================================================================================================ 1. the six reproductions

REPORTED_CASES = [
    ("The OCT from 2022 shows fluid OD.", "imaging_2022"),
    ("The OCT from the outside clinic shows fluid OD.", "imaging_outside_clinic"),
    ("I wish we had injected Eylea OD today.", "counterfactual_wish"),
    ("The patient thinks I injected Eylea OD today.", "patient_belief"),
    ("The injection was performed OD today by Dr. Smith at another practice.", "other_practice"),
]


@pytest.mark.parametrize("text,case", REPORTED_CASES, ids=[c for _, c in REPORTED_CASES])
def test_reported_cases_are_not_billed(text, case):
    d = draft(("physician", text))
    assert billed(d) == [] and dx_codes(d) == [], (case, d.scribe_result.billing)


def test_reported_imaging_cases_keep_the_result_as_history():
    for text in ("The OCT from 2022 shows fluid OD.", "The OCT from the outside clinic shows fluid OD."):
        f = imaging(draft(("physician", text)))
        assert [(x.temporality, x.eye) for x in f] == [("historical", "OD")], text
        assert any("not billed" in n for n in f[0].notes)


def test_belief_is_kept_for_review_not_dropped():
    f = procs(draft(("physician", "The patient thinks I injected Eylea OD today.")))
    assert [(x.certainty, x.temporality, x.eye) for x in f] == [("uncertain", "completed", "OD")]


def test_other_practice_with_an_abbreviation_in_the_sentence():
    """Root cause of case 5: "Dr." ended the sentence, so "at another practice" was read as a separate sentence."""
    d = draft(("physician", "The injection was performed OD today by Dr. Smith at another practice."))
    assert [(f.category, f.temporality) for f in procs(d)] == [("ocular_history", "historical")]


def test_cancellation_after_a_completed_statement_same_utterance():
    d = draft(("physician", "We just injected Eylea OD today. Wait, no, the injection was canceled."))
    assert billed(d) == []
    first = [f for f in d.facts if f.category == "procedure" and f.temporality == "completed"][0]
    assert first.status == "superseded"                      # a spoken correction replaces it


def test_cancellation_without_a_correction_cue_is_a_blocking_contradiction():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "The injection was canceled."))
    assert billed(d) == []
    assert [c.kind for c in d.contradictions if c.blocking] == ["contradiction"]
    assert any(r.kind == "contradiction" for r in d.scribe_result.review)


def test_cancellation_across_utterances_with_a_cue():
    d = draft(("physician", "We injected the right eye today."), ("nurse", "Okay."),
              ("physician", "Scratch that, we did not inject the right eye."))
    assert billed(d) == []


def test_cancellation_of_another_eye_does_not_remove_billing():
    d = draft(("physician", "We injected the right eye today."), ("physician", "The injection in the left eye was canceled."))
    assert billed(d) == [("67028", ["RT"])]


def test_later_correct_after_cancel_is_billed():
    d = draft(("physician", "We did not inject the right eye."), ("physician", "Actually we injected the right eye today."))
    assert billed(d) == [("67028", ["RT"])]


# ================================================================================================ 2. more cases per condition

# event did not occur / counterfactual / hearsay / other provider / earlier: one family each
NOT_BILLED = [
    ("We should have injected Eylea OD today.", "should_have"),
    ("If only we had injected Eylea OD today.", "if_only"),
    ("I hope to inject Eylea OD today.", "hope"),
    ("The patient believes the injection OD was done today.", "belief_passive"),
    ("The patient said the injection went well.", "patient_says_went_well"),
    ("According to the patient, I injected Eylea OD today.", "according_to"),
    ("The nurse injected Eylea OD today.", "staff_performer"),
    ("Dr. Patel injected Eylea OD today.", "named_colleague_today"),
    ("The injection was performed OD today by Dr. Smith.", "by_named_doctor"),
    ("Eylea was injected OD at the hospital yesterday.", "hospital_yesterday"),
    ("She had laser OS at another clinic last year.", "other_clinic_laser"),
    ("The right eye was injected in March.", "month"),
    ("The patient thinks SLT was performed in the left eye today.", "belief_laser"),
]


@pytest.mark.parametrize("text,case", NOT_BILLED, ids=[c for _, c in NOT_BILLED])
def test_procedure_conditions_withhold_the_code(text, case):
    d = draft(("physician", text))
    assert billed(d) == [], case
    assert procs(d) or case in ("hope",), f"information must be kept for review: {case}"


def test_performer_unclear_is_blocking_review():
    d = draft(("physician", "Dr. Patel injected Eylea OD today."))
    assert any(i.kind == "uncertain" and i.blocking for i in d.uncertainties)
    assert any("someone other than the physician" in n for f in procs(d) for n in f.notes)


def test_performed_by_me_is_billed():
    assert billed(draft(("physician", "The injection was performed OD today by me."))) == [("67028", ["RT"])]


def test_patient_feedback_after_a_done_procedure_does_not_hide_it():
    """"patient reports no pain" used to send the whole sentence down the hearsay path and drop the injection."""
    d = draft(("physician", "Eylea was injected OD today, patient reports no pain."))
    assert billed(d) == [("67028", ["RT"])]
    assert [f.field for f in d.facts if f.category == "symptom"] == ["eye pain"]


# ================================================================================================ 3. imaging

IMAGING_NOT_BILLED = [
    ("The OCT from 2022 shows fluid OD.", "historical", "year"),
    ("Last year the OCT showed fluid in the left eye.", "historical", "last_year"),
    ("The OCT from last month shows fluid OD.", "historical", "last_month"),
    ("Her OCT in 2021 showed thinning of the RNFL in the right eye.", "historical", "year_past_tense"),
    ("The OCT showed fluid OD.", "historical", "past_tense_no_date"),
    ("The OCT from the outside clinic shows fluid OD.", "historical", "outside_clinic"),
    ("The OCT report from Dr. Lee's office shows fluid OD.", "historical", "outside_office"),
    ("The outside OCT shows fluid OD.", "historical", "outside_adjective"),
    ("The patient says the OCT shows fluid OD.", "current", "hearsay"),
]


@pytest.mark.parametrize("text,temporality,case", IMAGING_NOT_BILLED, ids=[c for _, _, c in IMAGING_NOT_BILLED])
def test_historical_outside_or_reported_imaging_is_kept_but_not_billed(text, temporality, case):
    d = draft(("physician", text))
    assert dx_codes(d) == [], case
    f = imaging(d)
    assert f and f[0].temporality == temporality, case
    if temporality == "current":
        assert f[0].certainty == "uncertain"          # hearsay needs the physician's confirmation


IMAGING_BILLED = [
    ("Today's OCT of the left eye shows subretinal fluid.", "92134"),
    ("The OCT shows fluid OD.", "92134"),                                                   # present tense = read now
    ("The OCT today shows fluid OD, improved from last visit.", "92134"),
    ("Today's OCT shows less fluid OD than in 2022.", "92134"),
    ("Today's OCT of the left eye shows subretinal fluid compared to the outside study from March.", "92134"),
    ("The visual field today is stable compared with last year.", "92083"),
    ("Today the OCT shows new fluid OS compared to the 2022 scan.", "92134"),
    ("The OCT of the optic nerve shows thinning of the RNFL in the right eye.", "92133"),
]


@pytest.mark.parametrize("text,code", IMAGING_BILLED)
def test_current_interpretation_with_a_comparison_to_an_old_study_is_still_billed(text, code):
    d = draft(("physician", text))
    assert dx_codes(d) == [code], text
    assert imaging(d)[0].temporality == "current"


def test_comparison_is_noted_on_the_fact():
    f = imaging(draft(("physician", "Today's OCT shows less fluid OD than in 2022.")))[0]
    assert "comparison with an earlier study" in f.notes


def test_current_and_historical_study_in_one_sentence():
    d = draft(("physician", "Today's OCT shows fluid OD, but the OCT from 2022 showed none."))
    assert dx_codes(d) == ["92134"]
    assert sorted(f.temporality for f in imaging(d)) == ["current", "historical"]


def test_planned_conditional_and_not_done_imaging_extract_nothing():
    for text in ("We will repeat the OCT next visit.", "If the OCT shows fluid, we will inject.",
                 "We did not get an OCT today.", "Let's get an OCT of the right eye."):
        d = draft(("physician", text))
        assert dx_codes(d) == [] and not [f for f in imaging(d) if f.temporality == "current"], text


def test_counterfactual_imaging_is_not_a_result():
    assert imaging(draft(("physician", "I wish the OCT showed fluid OD."))) == []


# ================================================================================================ 4. diagnoses

def test_assessment_stated_by_the_physician_still_coded():
    d = draft(("physician", "This is wet macular degeneration in the right eye."))
    assert [c.code for c in d.scribe_result.billing.icd10_codes] == ["H35.3211"]


@pytest.mark.parametrize("text", [
    "The patient was told she has wet macular degeneration in the right eye.",
    "The outside doctor said wet macular degeneration in the right eye.",
    "I wish this were wet macular degeneration in the right eye.",
])
def test_diagnosis_from_hearsay_elsewhere_or_counterfactual_is_not_coded(text):
    d = draft(("physician", text))
    assert d.scribe_result.billing.icd10_codes == []
    assert withheld_note(d), "the withheld code is explained"


# ================================================================================================ 5. speaker vs performer

def test_nurse_hearsay_about_the_physician_is_not_billed():
    d = draft(("nurse", "The doctor injected Eylea OD today."))
    assert billed(d) == [] and d.sections.reported_for_confirmation


def test_patient_saying_i_was_injected_today_is_not_billed():
    d = draft(("patient", "You injected my right eye today."))
    assert billed(d) == []


def test_physician_confirming_after_the_patient_is_billed_once():
    d = draft(("patient", "I think you injected my right eye."), ("physician", "Yes, I injected the right eye today."))
    assert billed(d) == [("67028", ["RT"])]


def test_physician_repeating_a_patient_belief_then_denying_it():
    d = draft(("physician", "The patient thinks I injected Eylea OD today."), ("physician", "I did not inject today."))
    assert billed(d) == []


# ================================================================================================ 6. mixed events and eyes

def test_mixed_eyes_one_done_one_considered_one_elsewhere():
    d = draft(("physician", "We injected Eylea OD today. The left eye was injected at another clinic in 2022."),
              ("physician", "Maybe we will inject the left eye next month."))
    assert billed(d) == [("67028", ["RT"])]
    assert ("historical", "OS") in [(f.temporality, f.eye) for f in procs(d)]


def test_two_procedures_different_eyes_both_today():
    d = draft(("physician", "We injected Eylea OD today and performed SLT in the left eye today."))
    assert sorted(billed(d)) == [("65855", ["LT"]), ("67028", ["RT"])]


def test_done_today_then_corrected_to_other_eye_is_not_billed_on_either():
    d = draft(("physician", "I injected the left eye today, sorry, the right eye."))
    assert billed(d) == []


def test_historical_and_current_procedures_in_separate_utterances():
    d = draft(("physician", "The right eye was injected in 2022."), ("physician", "Today we injected the left eye."))
    assert billed(d) == [("67028", ["LT"])]
    assert ("historical", "OD") in [(f.temporality, f.eye) for f in procs(d)]


def test_abbreviations_do_not_split_a_sentence():
    d = draft(("physician", "Mrs. Jones tolerated it; Dr. Smith watched while I injected Eylea OD today."))
    assert billed(d) == [("67028", ["RT"])]


# ================================================================================================ 7. withheld codes are explained

def test_a_withheld_code_names_its_reason_once():
    d = draft(("physician", "The patient thinks I injected Eylea OD today."))
    notes = [i for i in issues(d) if i.kind == "uncertain"]
    assert notes and all(n.blocking for n in notes)          # the review item already explains it: no duplicate note


def test_undated_completion_gets_a_non_blocking_billing_note():
    d = draft(("physician", "Eylea was injected OD."))
    assert billed(d) == [] and withheld_note(d)


# ================================================================================================ 8. provider (AI) output checks

def _provider(line, category, speaker="physician", **fact):
    q = fact.pop("quote")

    def script(text):
        r = refs(text)
        return claude.PBatch(facts=[pfact(r[0], q, category, **fact)], signals=[])
    s = claude_session(FakeClient(script))
    s.ingest([S(1, speaker, line)])
    return s.draft()


PROVIDER_BAD = [
    ("The patient thinks I injected Eylea OD today.", "thinks I injected Eylea OD today"),
    ("I wish we had injected Eylea OD today.", "wish we had injected Eylea OD today"),
    ("The injection was performed OD today by Dr. Smith at another practice.",
     "injection was performed OD today by Dr. Smith at another practice"),
    ("The OCT from 2022 shows fluid OD.", None),
]


@pytest.mark.parametrize("line,quote", PROVIDER_BAD[:3])
def test_provider_completed_label_for_hearsay_counterfactual_or_other_practice_is_quarantined(line, quote):
    d = _provider(line, "procedure", quote=quote, value="intravitreal injection (Eylea)", eye="OD", temporality="completed")
    assert billed(d) == [] and d.quarantined_facts


@pytest.mark.parametrize("line,quote", [
    ("The OCT from 2022 shows fluid OD.", "The OCT from 2022 shows fluid OD"),
    ("The OCT from the outside clinic shows fluid OD.", "OCT from the outside clinic shows fluid OD"),
    ("The patient says the OCT shows fluid OD.", "the OCT shows fluid OD"),
])
def test_provider_current_label_for_old_outside_or_reported_study_is_quarantined(line, quote):
    d = _provider(line, "imaging_interpretation", quote=quote, value="OCT shows fluid", eye="OD", temporality="current")
    assert dx_codes(d) == [] and d.quarantined_facts


def test_provider_historical_label_for_a_study_read_today_is_quarantined():
    d = _provider("Today's OCT shows fluid OD.", "imaging_interpretation", quote="Today's OCT shows fluid OD",
                  value="OCT shows fluid", eye="OD", temporality="historical")
    assert d.quarantined_facts and dx_codes(d) == []


def test_provider_cancellation_after_completion_is_not_billed():
    lines = [("physician", "We just injected Eylea OD today."), ("physician", "Wait, no, the injection was canceled.")]

    def script(text):
        r = refs(text)
        return claude.PBatch(facts=[pfact(r[0], "We just injected Eylea OD today", "procedure", value="intravitreal injection (Eylea)",
                                          eye="OD", temporality="completed"),
                                    pfact(r[1], "the injection was canceled", "procedure", value="intravitreal injection",
                                          eye=None, certainty="negated")], signals=[])
    s = claude_session(FakeClient(script))
    s.ingest([S(i + 1, sp, t) for i, (sp, t) in enumerate(lines)])
    assert billed(s.draft()) == []


def test_provider_positive_controls_still_pass():
    d = _provider("Today's OCT shows less fluid OD than in 2022.", "imaging_interpretation",
                  quote="Today's OCT shows less fluid OD than in 2022", value="OCT shows less fluid", eye="OD", temporality="current")
    assert d.quarantined_facts == [] and dx_codes(d) == ["92134"]
    d = _provider("We injected Eylea OD today.", "procedure", quote="injected Eylea OD today",
                  value="intravitreal injection (Eylea)", eye="OD", temporality="completed")
    assert d.quarantined_facts == [] and billed(d) == [("67028", ["RT"])]
