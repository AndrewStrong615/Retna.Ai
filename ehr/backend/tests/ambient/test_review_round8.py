"""Regression tests for the eighth review of PR 78 (2026-12-18): what may release a safety block, and what may resolve a dispute.

1. Identity: a question, uncertainty, a negation or a self-contradiction about "the right patient" never releases a wrong-patient
   hold (and is itself a reason to hold); only a plain physician affirmation does.
2. A spoken correction settles a prescription dispute only if it states every attribute in dispute.
3. A spoken correction about a DIFFERENT finding of the study does not settle a disagreement about another finding.
4. Contextual numbers (room, bed, a date, an age, a time) never hide a correction; real measurements and doses still do.

Each reported case, then parameterized variants (different drugs, findings, cue words, numbers, speakers), positive controls,
every segmentation view, and the simulated-provider path. Synthetic data only; simulated extraction shows mechanics, not
clinical accuracy.
"""
import itertools

import pytest

from .test_review_round3 import billed, draft
from .test_review_round5 import INJ, blocking, meaning, provider, stream
from .test_review_round6 import INJ_FACT, dx, meds
from .identity_util import every_view_resolved
from .test_review_round7 import P, every_view, issues_of, lines, oct_, rx

WRONG = "Sorry, wrong patient."


def held_off(d):
    """Nothing billed or prescribed, and a blocking question is open."""
    assert billed(d) == [] and blocking(d)


# ============================================================================== 1. identity statements

NOT_AFFIRMATIONS = [
    "Is this the right patient?", "Are you sure this is the right patient?", "I'm not sure this is the right patient.",
    "It is the right patient but the wrong chart.", "Is it the right patient", "Am I sure this is the right patient?",
    "I think this is the right patient, maybe.", "I don't know if this is the right patient.", "This might be the right patient.",
    "Is that the correct patient?", "Not sure it is the right patient.", "This is not the right patient.",
    "It isn't the right patient.", "Wait, is this even the right patient?", "Could this be the right patient?",
    "It is the right patient, no wait, wrong patient.", "He is the right patient but this is another patient's chart.",
    "I'm not certain that is the correct patient.", "Do we know this is the right patient?", "I doubt this is the right patient.",
]


@pytest.mark.parametrize("text", NOT_AFFIRMATIONS)
def test_only_a_plain_affirmation_releases_a_wrong_patient_hold(text):
    every_view([INJ, WRONG, text], held_off)


@pytest.mark.parametrize("text", NOT_AFFIRMATIONS)
def test_a_doubt_about_the_patient_holds_what_was_said_before_it(text):
    held_off(draft(*lines(INJ, text)))


@pytest.mark.parametrize("speaker", ["nurse", "patient", "unknown"])
def test_nobody_but_the_physician_can_release(speaker):
    d = draft(*lines(INJ, WRONG, (speaker, "It is the right patient.")))
    held_off(d)


@pytest.mark.parametrize("text", NOT_AFFIRMATIONS)
def test_doubt_after_a_release_holds_again(text):
    d = draft(*lines(INJ, WRONG, "It is the right patient.", text))
    held_off(d)


def test_a_question_then_a_plain_answer_is_evidence_and_the_action_releases():
    texts = [INJ, WRONG, "Is this the right patient?", "Yes, it is the right patient."]
    every_view(texts, held_off)                         # round 10: speech alone never releases

    def ok(d):
        assert billed(d) == [("67028", ["RT"])] and not blocking(d)
    every_view_resolved(texts, ok)


@pytest.mark.parametrize("text", ["It is the right patient.", "Yes, this is the right patient.", "That's the correct patient.",
                                  "No wait, it is the right patient after all.", "Actually this is the right patient.",
                                  "This is not the wrong patient."])
def test_positive_control_plain_affirmation_is_evidence_and_the_action_releases(text):
    every_view([INJ, WRONG, text], held_off)            # round 10: the words alone release nothing

    def ok(d):
        assert billed(d) == [("67028", ["RT"])] and not blocking(d)
    every_view_resolved([INJ, WRONG, text], ok)


def test_repeating_the_event_after_a_question_does_not_release():
    held_off(draft(*lines(INJ, WRONG, "Is this the right patient?", INJ)))


def test_a_doubt_with_nothing_said_yet_blocks_nothing_billable():
    d = draft(*lines("Is this the right patient?", "The cornea is clear in the right eye."))
    assert billed(d) == []


def test_provider_path_question_does_not_release():
    d = provider({INJ: [INJ_FACT]}, INJ, WRONG, "Is this the right patient?")
    held_off(d)


def test_provider_path_affirmation_is_evidence_only():
    d = provider({INJ: [INJ_FACT]}, INJ, WRONG, "It is the right patient.")
    held_off(d)                                          # the provider path obeys the same rule (the action: test_review_round10.py)


# ============================================================================== 2. incomplete prescription corrections

def _rx_held(d):
    assert meds(d) == [] and blocking(d)


@pytest.mark.parametrize("drug", ["latanoprost", "timolol", "brimonidine", "dorzolamide"])
@pytest.mark.parametrize("cue", ["Actually,", "Correction,", "Sorry,", "Wait,", "I mean,"])
def test_a_correction_without_the_disputed_frequency_does_not_choose_one(drug, cue):
    texts = [rx(drug, "OD"), rx(drug, "OD", freq="twice daily"), f"{cue} start {drug} OD."]
    every_view(texts, _rx_held)


def test_reported_latanoprost_case():
    d = draft(*lines("Start latanoprost OD nightly.", "Start latanoprost OD twice daily.", "Actually, start latanoprost OD."))
    _rx_held(d)
    assert any(i.blocking and "latanoprost" in i.message for i in issues_of(d))


@pytest.mark.parametrize("strengths", [("0.25%", "0.5%"), ("0.5%", "0.25%")])
def test_a_correction_without_the_disputed_strength_does_not_choose_one(strengths):
    a, b = (rx("timolol", "OD", s, "twice daily") for s in strengths)
    every_view([a, b, "Actually, start timolol OD twice daily."], _rx_held)


def test_a_correction_without_the_disputed_eye_coverage_does_not_choose_one():
    every_view([rx("latanoprost", "OD"), rx("latanoprost", "OU"), "Actually, start latanoprost nightly."], _rx_held)


def test_a_correction_naming_only_the_eye_when_the_frequency_is_disputed():
    every_view([rx("latanoprost", "OD"), rx("latanoprost", "OD", freq="twice daily"), "Actually, start latanoprost OU."], _rx_held)


def test_repeating_the_incomplete_correction_does_not_settle_it():
    d = draft(*lines(rx("latanoprost", "OD"), rx("latanoprost", "OD", freq="twice daily"), "Actually, start latanoprost OD.",
                     "Actually, start latanoprost OD."))
    _rx_held(d)


@pytest.mark.parametrize("freq,expect", [("nightly", "nightly"), ("twice daily", "twice daily"), ("three times daily", "three times daily")])
def test_positive_control_a_complete_correction_settles_the_dispute(freq, expect):
    def ok(d):
        assert [m.sig for m in meds(d)] == [expect] and not blocking(d)
    every_view([rx("latanoprost", "OD"), rx("latanoprost", "OD", freq="twice daily"), f"Actually, start latanoprost OD {freq}."], ok)


def test_positive_control_a_complete_correction_of_strength_and_eye():
    def ok(d):
        assert len(meds(d)) == 1 and "0.5%" in meds(d)[0].sig and not blocking(d)
    every_view([rx("timolol", "OD", "0.25%", "twice daily"), rx("timolol", "OD", "0.5%", "twice daily"),
                "Actually, start timolol 0.5% OD twice daily."], ok)


def test_positive_control_a_bare_correction_with_nothing_in_dispute_changes_nothing():
    d = draft(*lines(rx("latanoprost", "OD"), "Actually, start latanoprost OD."))
    assert [m.sig for m in meds(d)] == ["nightly"] and not blocking(d)


def test_provider_path_incomplete_correction_does_not_choose():
    def f(t, freq):
        return (t.rstrip("."), "prescription", dict(med_name="latanoprost", med_action="start", med_sig=freq, eye="OD",
                                                    value="latanoprost", temporality="planned"))
    a, b, c = "Start latanoprost OD nightly.", "Start latanoprost OD twice daily.", "Actually, start latanoprost OD."
    d = provider({a: [f(a, "nightly")], b: [f(b, "twice daily")], c: [f(c, None)]}, a, b, c)
    _rx_held(d)


# ============================================================================== 3. an unrelated finding does not settle a dispute

OTHER_FINDINGS = ["thinning", "drusen", "a macular hole", "an epiretinal membrane", "hemorrhage"]


@pytest.mark.parametrize("other", OTHER_FINDINGS)
@pytest.mark.parametrize("cue", ["Actually,", "Correction,", "Sorry,", "Wait,", "I mean,"])
def test_a_cued_statement_about_another_finding_does_not_settle_fluid(other, cue):
    def ok(d):
        assert dx(d) == [] and blocking(d)
        by = {f.value.lower(): f.status for f in d.facts if f.category == "imaging_interpretation"}
        assert by[oct_("fluid").lower().rstrip(".")] == by[oct_("no fluid").lower().rstrip(".")] == "contradicted"
        assert "active" in by.values()                       # the other finding is its own statement
    every_view([oct_("fluid"), oct_("no fluid"), f"{cue} today's OCT shows {other} OD."], ok)


def test_reported_thinning_case():
    d = draft(*lines(oct_("fluid"), oct_("no fluid"), "Actually, today's OCT shows thinning OD."))
    assert dx(d) == [] and blocking(d)
    st = {f.value.lower(): f.status for f in d.facts}
    assert st["today's oct shows thinning od"] == "active" and st["today's oct shows fluid od"] == "contradicted"
    assert st["today's oct shows no fluid od"] == "contradicted"


def test_the_other_finding_arriving_first_changes_nothing():
    d = draft(*lines("Actually, today's OCT shows thinning OD.", oct_("fluid"), oct_("no fluid")))
    assert dx(d) == [] and blocking(d)


@pytest.mark.parametrize("other", OTHER_FINDINGS)
def test_a_cued_statement_about_another_finding_with_nothing_in_dispute_is_just_a_finding(other):
    d = draft(*lines(oct_("fluid"), f"Actually, today's OCT shows {other} OD."))
    assert dx(d) == ["92134"] and not blocking(d)
    assert [f.status for f in d.facts if f.category == "imaging_interpretation"] == ["active", "active"]


def test_positive_control_a_cued_statement_about_the_disputed_finding_settles_it():
    def ok(d):
        assert dx(d) == ["92134"] and not blocking(d)
        assert [f.status for f in d.facts if f.category == "imaging_interpretation"].count("active") == 1
    every_view([oct_("fluid"), oct_("no fluid"), "Actually, today's OCT shows no fluid OD."], ok)


def test_positive_control_settles_the_dispute_and_keeps_the_other_finding():
    d = draft(*lines(oct_("fluid"), oct_("no fluid"), "Actually, today's OCT shows thinning OD.", "Correction, today's OCT shows fluid OD."))
    assert dx(d) == ["92134"] and not blocking(d)
    assert sorted(f.status for f in d.facts if f.category == "imaging_interpretation").count("active") == 2


def test_provider_path_other_finding_does_not_settle():
    def f(t, v):
        return (t.rstrip("."), "imaging_interpretation", dict(structure="oct", value=v, eye="OD"))
    a, b, c = oct_("fluid"), oct_("no fluid"), "Actually, today's OCT shows thinning OD."
    d = provider({a: [f(a, "fluid")], b: [f(b, "no fluid")], c: [f(c, "thinning")]}, a, b, c)
    assert dx(d) == [] and blocking(d)


# ============================================================================== 4. contextual numbers

ROOM_NOT_EYE = ["Sorry, not the right eye in room 3.", "Sorry, not the right eye, bed 12.", "Sorry, not the right eye in exam lane 2.",
                "Sorry, not the right eye, this is the 3 o'clock chair.", "Wait, not the right eye, the patient is 72.",
                "Sorry, not the right eye at 3 pm.", "Oops, not the right eye in room 2B.", "Sorry, not the right eye in suite 40."]


@pytest.mark.parametrize("text", ROOM_NOT_EYE)
def test_a_negated_eye_with_a_contextual_number_is_still_a_correction(text):
    every_view([INJ, text], held_off)


DATES = ["Sorry, that injection was on December 3.", "Sorry, that injection was on 12/3.", "Sorry, that injection was on the 3rd of December.",
         "Sorry, that injection was on Dec 3rd.", "Oops, that injection was on December 3, last year.", "Sorry, that injection was on March 14."]


@pytest.mark.parametrize("text", DATES)
def test_a_dated_correction_no_longer_leaves_todays_injection_active(text):
    every_view([INJ, text], held_off)


@pytest.mark.parametrize("text", DATES)
def test_a_dated_correction_in_the_same_segment(text):
    held_off(draft((P, INJ + " " + text)))


@pytest.mark.parametrize("a", ["Eylea", "Avastin"])
def test_a_dated_correction_keeps_unrelated_events(a):
    d = draft(*lines("Right macula has drusen.", f"I injected {a} OD today.", "Sorry, that injection was on December 3.", oct_("thinning")))
    assert billed(d) == [] and d.scribe_result.findings.macula_od == "drusen" and dx(d) == ["92134"]


def test_a_wrong_eye_correction_with_a_contextual_number_still_moves_the_eye():
    def ok(d):
        assert billed(d) == [("67028", ["LT"])]
    every_view([INJ, "Sorry, I meant the left eye, room 3."], ok)


def test_positive_control_last_week_with_a_room_number_is_history():
    d = draft(*lines(INJ, "Sorry, that injection was last week, room 3."))
    assert billed(d) == []


@pytest.mark.parametrize("text", ["Pressure is 18 in the right eye.", "Start timolol 0.5% OD twice daily.", "Vision is 20/40 in the right eye.",
                                  "Follow up in 4 weeks.", "The pressure in room 3 is 18 in the right eye today."])
def test_measurements_and_doses_are_not_corrections(text):
    d = draft(*lines(INJ, text))
    assert billed(d) == [("67028", ["RT"])] and not any(i.blocking and i.kind in ("laterality", "uncertain") and "correction" in i.message.lower()
                                                        for i in issues_of(d))


def test_provider_path_numeric_corrections():
    for t in ("Sorry, not the right eye in room 3.", "Sorry, that injection was on December 3."):
        held_off(provider({INJ: [INJ_FACT]}, INJ, t))


# ============================================================================== 5. combinations and persistence

@pytest.mark.parametrize("first,second", list(itertools.permutations(
    ["Is this the right patient?", "Sorry, not the right eye in room 3.", "Sorry, that injection was on December 3."], 2)))
def test_several_blocks_each_need_their_own_answer(first, second):
    d = draft(*lines(INJ, first, second, "It is the right patient."))
    held_off(d)


def test_streaming_matches_complete_for_every_new_case():
    cases = [[INJ, WRONG, "Is this the right patient?"], [INJ, "Sorry, not the right eye in room 3."],
             [oct_("fluid"), oct_("no fluid"), "Actually, today's OCT shows thinning OD."],
             [rx("latanoprost", "OD"), rx("latanoprost", "OD", freq="twice daily"), "Actually, start latanoprost OD."]]
    for texts in cases:
        views = [draft(*lines(*texts)), stream(texts, draft_each=True), stream(texts, draft_each=True, restore_at=len(texts) - 1)]
        assert meaning(views[0]) == meaning(views[1]) == meaning(views[2])


# ============================================================================== 6. a correction made while the patient is in doubt still counts

@pytest.mark.parametrize("doubt", ["Is this the right patient?", WRONG])
def test_an_eye_correction_made_during_a_patient_hold_applies_after_the_release(doubt):
    texts = [INJ, doubt, "Sorry, I meant the left eye.", "It is the right patient."]
    every_view(texts, held_off)

    def ok(d):
        assert billed(d) == [("67028", ["LT"])] and not blocking(d)
    every_view_resolved(texts, ok)


def test_the_eye_correction_alone_does_not_release_the_patient_hold():
    held_off(draft(*lines(INJ, "Is this the right patient?", "Sorry, I meant the left eye.")))


def test_a_withdrawal_made_during_a_patient_hold_survives_the_release():
    d = draft(*lines(INJ, WRONG, "Scratch that, the injection did not happen.", "It is the right patient."))
    assert billed(d) == []


def test_a_release_leaves_a_still_open_dispute_held():
    d = draft(*lines(oct_("fluid"), oct_("no fluid"), "Is this the right patient?", "Yes, it is the right patient."))
    assert dx(d) == [] and blocking(d)


# ============================================================================== 7. seeded combinations

def _combo(seed):
    import random
    r = random.Random(seed)
    doubt = r.choice(NOT_AFFIRMATIONS)
    num = r.choice(ROOM_NOT_EYE + DATES)
    noise = r.sample(["Pressure is 15 in the right eye.", "The cornea is clear in the left eye.", "Follow up in 4 weeks.",
                      "Vision is 20/40 in the right eye."], r.randint(0, 3))
    return doubt, num, noise, r.choice([P, "nurse"])


@pytest.mark.parametrize("seed", range(16))
def test_random_doubts_and_numeric_corrections_never_leave_the_injection_billable(seed):
    doubt, num, noise, who = _combo(seed)
    seq = [INJ, *noise[:1], doubt, *noise[1:], num]
    d = draft(*lines(*seq))
    held_off(d)
    # a plain physician affirmation answers the identity question only: the numeric correction still holds the injection
    d2 = draft(*lines(*seq, "It is the right patient."))
    held_off(d2)
    # and the same words, streamed and restored, mean the same
    assert meaning(stream(seq, draft_each=True)) == meaning(draft(*lines(*seq)))


@pytest.mark.parametrize("seed", range(10))
def test_random_competing_statements_with_cued_remarks_about_other_findings(seed):
    import random
    r = random.Random(100 + seed)
    drug = r.choice(["latanoprost", "timolol", "brimonidine"])
    a, b = r.sample(["nightly", "twice daily", "three times daily", "once daily"], 2)
    other = r.choice(OTHER_FINDINGS)
    cue = r.choice(["Actually,", "Sorry,", "Correction,", "Wait,"])
    texts = [rx(drug, "OD", freq=a), oct_("fluid"), rx(drug, "OD", freq=b), oct_("no fluid"),
             f"{cue} start {drug} OD.", f"{cue} today's OCT shows {other} OD."]
    d = draft(*lines(*texts))
    assert meds(d) == [] and dx(d) == [] and blocking(d)
    # naming the frequency settles the prescription only; the study stays disputed
    d2 = draft(*lines(*texts, f"Actually, start {drug} OD {a}."))
    assert [m.sig for m in meds(d2)] == [a] and dx(d2) == [] and blocking(d2)
    d3 = draft(*lines(*texts, "Correction, today's OCT shows no fluid OD."))
    assert meds(d3) == [] and dx(d3) == ["92134"]
