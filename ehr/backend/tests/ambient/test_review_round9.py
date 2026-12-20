"""Regression tests for the ninth review of PR 78 (2026-12-18): identity reconciliation fails CLOSED.

A wrong-patient hold is released only by a physician sentence that is, in full, a plain affirmation that this IS the right
patient. Every other sentence about the patient's identity (a request, a condition, a report of what somebody else said, an
inability to verify, a contradiction) keeps the hold and is a reason to hold itself. While a hold is unresolved, every
billable or actionable statement made after the warning (procedure, imaging result, order, prescription) is held too, and
nothing held reaches billing, orders, prescriptions or the plan. Checked on one segment, sentence segments, a stream, a
restored stream, fragmented speech, provisional + final segments and the simulated provider path. Synthetic data only; the
extraction is simulated, so this shows mechanics, not clinical accuracy.
"""

import pytest

from app.ambient.contracts import Segment
from app.ambient.session import AmbientSession

from .identity_util import every_view_resolved, resolved
from .test_review_round3 import S, billed, draft
from .test_review_round5 import INJ, blocking, meaning, provider, stream
from .test_review_round6 import INJ_FACT, dx, meds
from .test_review_round7 import P, every_view, lines, oct_, rx
from .test_review_round8 import NOT_AFFIRMATIONS, WRONG, held_off

REPORTED = ["I can't verify this is the right patient.", "Please check if this is the right patient.",
            "If this is the right patient, we can proceed.", "The nurse said this is the right patient.",
            "This is the right patient but the chart is wrong.", "Don't assume this is the right patient."]

MORE = ["Can someone verify the patient's identity?", "I haven't confirmed this is the right patient.",
        "Let's make sure this is the right patient.", "Whether this is the right patient is unclear.",
        "The nurse confirmed it is the right patient.", "Per the nurse, this is the correct patient.",
        "Assume this is the right patient.", "This is the right patient, I think.", "This would be the right patient.",
        "Supposedly this is the right patient.", "Check that this is the right patient before we proceed.",
        "Someone told me this is the right patient.", "This is the right patient, I guess.", "Unable to confirm the right patient.",
        "Verify this is the right patient.", "We need to verify which patient this is.", "Whose chart is this?",
        "This was the right patient yesterday.", "She said it is the right patient.", "The right patient? I am not sure."]

ALL_NOT_AFFIRMATIONS = REPORTED + MORE + NOT_AFFIRMATIONS


@pytest.mark.parametrize("text", REPORTED)
def test_reported_statements_never_release(text):
    every_view([INJ, WRONG, text], held_off)


@pytest.mark.parametrize("text", MORE + NOT_AFFIRMATIONS)
def test_further_statements_never_release(text):
    every_view([INJ, WRONG, text], held_off)


@pytest.mark.parametrize("text", ALL_NOT_AFFIRMATIONS)
def test_none_of_them_releases_even_after_a_valid_release_and_a_new_warning(text):
    held_off(draft(*lines(INJ, WRONG, "It is the right patient.", WRONG, text)))


@pytest.mark.parametrize("text", ALL_NOT_AFFIRMATIONS)
def test_a_non_affirmation_after_an_affirmation_holds_again(text):
    held_off(draft(*lines(INJ, WRONG, "It is the right patient.", text)))


# ============================================================================== later statements while the hold is open

LATER = {
    "procedure_same_eye": ("I also injected Eylea OD today.", lambda d: billed(d) == []),
    "procedure_other_eye": ("I injected Eylea OS today.", lambda d: billed(d) == []),
    "imaging": ("Today's OCT shows fluid OS.", lambda d: dx(d) == []),
    "order": ("Order an OCT of the left eye.", lambda d: not d.scribe_result.orders),
    "prescription": (rx("latanoprost", "OD"), lambda d: meds(d) == []),
}


@pytest.mark.parametrize("name", list(LATER))
def test_actionable_statements_after_a_wrong_patient_warning_are_held(name):
    text, ok = LATER[name]

    def check(d):
        assert ok(d) and billed(d) == [] and blocking(d)
    every_view([INJ, WRONG, text], check)


@pytest.mark.parametrize("name", list(LATER))
@pytest.mark.parametrize("doubt", REPORTED[:3] + ["Is this the right patient?"])
def test_actionable_statements_after_an_unresolved_doubt_are_held(name, doubt):
    text, ok = LATER[name]
    d = draft(*lines(INJ, WRONG, doubt, text))
    assert ok(d) and billed(d) == [] and blocking(d)


def test_everything_said_after_the_warning_is_held_together():
    texts = [WRONG, "Today's OCT shows fluid OD.", "Order an OCT of the left eye.", rx("timolol", "OS", "0.5%", "twice daily"),
             "I injected Eylea OS today."]
    d = draft(*lines(*texts))
    assert billed(d) == [] and dx(d) == [] and meds(d) == [] and not d.scribe_result.orders and blocking(d)


def test_findings_that_are_not_actionable_still_reach_the_exam():
    d = draft(*lines(INJ, WRONG, "The cornea is clear in the right eye."))
    assert d.scribe_result.findings.cornea_od and billed(d) == []


def test_nothing_held_appears_in_the_plan_text():
    d = draft(*lines(INJ, WRONG, rx("latanoprost", "OD"), oct_("fluid")))
    plan = d.scribe_result.findings.plan_text or ""
    assert "latanoprost" not in plan.lower() and "injected" not in plan.lower() and "fluid" not in plan.lower()


@pytest.mark.parametrize("name", list(LATER))
def test_positive_control_the_physician_action_releases_everything_held(name):
    text, _ = LATER[name]
    texts = [INJ, WRONG, text, "Yes, it is the right patient."]
    every_view(texts, held_off)                         # round 10: the spoken "yes" is evidence only

    def check(d):
        assert not blocking(d) and ("67028", ["RT"]) in billed(d)
    every_view_resolved(texts, check)


def test_positive_control_statements_after_the_release_are_ordinary():
    texts = [INJ, WRONG, "It is the right patient.", oct_("fluid"), rx("latanoprost", "OD")]
    held_off(draft(*lines(*texts)))                     # without the physician action everything stays held
    d = resolved(texts)
    assert billed(d) == [("67028", ["RT"])] and dx(d) == ["92134"] and len(meds(d)) == 1 and not blocking(d)


def test_a_new_warning_after_a_release_holds_what_comes_after_it_only():
    d = draft(*lines(INJ, WRONG, "It is the right patient.", oct_("fluid"), WRONG, rx("latanoprost", "OD")))
    assert meds(d) == [] and blocking(d)
    assert dx(d) == [] and billed(d) == []          # the warning covers the whole visit's actionable statements


# ============================================================================== contradictory follow-ups

@pytest.mark.parametrize("seq", [
    [WRONG, "It is the right patient.", "No, wait, this is the wrong patient."],
    [WRONG, "It is the right patient.", "Actually, I can't verify the patient."],
    [WRONG, "It is the right patient.", "Is this the right patient?"],
    [WRONG, "It is the right patient.", "It is not the right patient."],
    [WRONG, "Is this the right patient?", "It is the right patient."],        # an answer to a question: still only evidence
    ["It is the right patient.", WRONG],
])
def test_no_identity_statement_decides_only_the_action_does(seq):
    held_off(draft(*lines(INJ, *seq)))
    d = resolved([INJ, *seq])                           # the explicit action for every open hold
    assert billed(d) == [("67028", ["RT"])] and not blocking(d)


def test_the_nurse_cannot_release_by_any_wording():
    for who in ("nurse", "patient", "unknown"):
        for text in ("It is the right patient.", "Yes, this is the right patient."):
            held_off(draft(*lines(INJ, WRONG, (who, text))))


def test_the_physician_affirmation_must_be_the_whole_sentence():
    for text in ("It is the right patient and the pressure is 18 in the right eye.", "It is the right patient so go ahead.",
                 "Okay it's the right patient, probably.", "It is the right patient; confirm with the nurse."):
        held_off(draft(*lines(INJ, WRONG, text)))


# ============================================================================== fragmented speech, provisional + final, restore

def _frag(parts, speaker=P):
    s = AmbientSession("synthetic-r9")
    s.give_consent("patient", "verbal")
    t = 0
    for i, part in enumerate(parts):
        s.ingest([Segment(id=f"f{i}", speaker=speaker, text=part, start_ms=t, final=True)])
        t += 700
    return s.draft()


def test_fragmented_doubt_does_not_release():
    for whole in ("I can't verify this is the right patient.", "Please check if this is the right patient.", "Is this the right patient?"):
        words = whole.split()
        for cut in range(1, len(words)):
            d = _frag([INJ, WRONG, " ".join(words[:cut]), " ".join(words[cut:])])
            held_off(d)


def test_fragmented_affirmation_releases_or_stays_held_but_never_misreleases():
    # a fragment on its own ("it is the") never releases; the joined sentence may
    d = _frag([INJ, WRONG, "It is the", "right patient."])
    assert billed(d) in ([], [("67028", ["RT"])])
    held_off(_frag([INJ, WRONG, "If this is", "the right patient, we can proceed."]))


def test_a_provisional_doubt_replaced_by_the_final_words():
    s = AmbientSession("synthetic-r9")
    s.give_consent("patient", "verbal")
    for i, t in enumerate([INJ, WRONG]):
        s.ingest([S(i, P, t)])
    s.ingest([Segment(id="p", speaker=P, text="It is the right patient", start_ms=9000, final=False)])
    s.ingest([Segment(id="p", speaker=P, text="Can you check if this is the right patient.", start_ms=9000, final=True)])
    held_off(s.draft())


def test_a_provisional_affirmation_replaced_by_a_doubt_does_not_release():
    s = AmbientSession("synthetic-r9")
    s.give_consent("patient", "verbal")
    for i, t in enumerate([INJ, WRONG]):
        s.ingest([S(i, P, t)])
    s.ingest([Segment(id="p", speaker=P, text="It is the right patient.", start_ms=9000, final=False)])
    s.draft()
    s.ingest([Segment(id="p", speaker=P, text="I can't verify this is the right patient.", start_ms=9000, final=True)])
    held_off(s.draft())


@pytest.mark.parametrize("restore_at", [0, 1, 2, 3])
def test_restore_at_any_point_keeps_the_hold_closed(restore_at):
    texts = [INJ, WRONG, "I can't verify this is the right patient.", oct_("fluid")]
    live = stream(texts, draft_each=True)
    restored = stream(texts, draft_each=True, restore_at=restore_at)
    held_off(restored)
    assert dx(restored) == [] and meaning(live) == meaning(restored)


def test_restore_then_a_plain_affirmation_still_releases_nothing():
    held_off(stream([INJ, WRONG, "Is this the right patient?", "Yes, it is the right patient."], draft_each=True, restore_at=2))


def test_delayed_segment_after_the_warning_is_held():
    s = AmbientSession("synthetic-r9")
    s.give_consent("patient", "verbal")
    s.ingest([S(0, P, INJ, t=0)])
    s.ingest([S(2, P, "Today's OCT shows fluid OD.", t=9000)])
    s.ingest([S(1, P, WRONG, t=4000)])                       # arrives late, belongs between the two
    d = s.draft()
    assert billed(d) == [] and dx(d) == [] and blocking(d)


# ============================================================================== simulated provider path

def test_provider_reported_statements_never_release():
    for text in REPORTED + MORE[:6]:
        held_off(provider({INJ: [INJ_FACT]}, INJ, WRONG, text))


def test_provider_actionable_statements_after_the_warning_are_held():
    oct_fact = (oct_("fluid").rstrip("."), "imaging_interpretation", dict(structure="oct", value="fluid", eye="OD"))
    rx_fact = ("Start latanoprost OD nightly", "prescription", dict(med_name="latanoprost", med_action="start", med_sig="nightly", eye="OD",
                                                                     value="latanoprost", temporality="planned"))
    inj2 = ("injected Eylea OS today", "procedure", dict(value="intravitreal injection (Eylea)", eye="OS", temporality="completed"))
    mapping = {INJ: [INJ_FACT], oct_("fluid"): [oct_fact], "Start latanoprost OD nightly.": [rx_fact], "I injected Eylea OS today.": [inj2]}
    d = provider(mapping, INJ, WRONG, oct_("fluid"), "Start latanoprost OD nightly.", "I injected Eylea OS today.")
    assert billed(d) == [] and dx(d) == [] and meds(d) == [] and blocking(d)


def test_provider_path_affirmation_releases_nothing():
    oct_fact = (oct_("fluid").rstrip("."), "imaging_interpretation", dict(structure="oct", value="fluid", eye="OD"))
    mapping = {INJ: [INJ_FACT], oct_("fluid"): [oct_fact]}
    d = provider(mapping, INJ, WRONG, oct_("fluid"), "It is the right patient.")
    assert billed(d) == [] and dx(d) == [] and blocking(d)       # (the action on this path: test_review_round10.py)
