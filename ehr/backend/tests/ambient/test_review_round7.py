"""Regression tests for the seventh review of PR 78 (2026-12-18): reconciliation compares EVERY prior statement of an event
(not the first match), medication attributes (strength, dose, frequency, route, eye, duration, action), wrong-patient
statements that contain numbers, and conflicts that stay open until a physician resolves them (repetition never does).

Reported cases, then parameterized adversarial combinations (seeded, each case a different clinical situation), positive
controls, segmentation equivalence and the fake provider path. Synthetic data only; no paid call; simulated extraction shows
mechanics, not clinical accuracy.
"""
import itertools
import random

import pytest


from .test_review_round3 import billed, draft
from .test_review_round5 import INJ, active, blocking, meaning, plan, provider, stream
from .test_review_round6 import INJ_FACT, dx, meds

P = "physician"
UNRELATED = ["Pressure is 15 in the right eye.", "The cornea is clear in the left eye.", "Follow up in 4 weeks.",
             "The patient tolerated the exam well."]


def lines(*texts, speaker=P):
    return [(speaker, t) if isinstance(t, str) else t for t in texts]


def oct_(finding, eye="OD"):
    return f"Today's OCT shows {finding} {eye}."


def rx(drug, eye, strength="", freq="nightly", verb="Start"):
    return f"{verb} {drug} {strength + ' ' if strength else ''}{eye} {freq}.".replace("  ", " ")


def every_view(texts, expected):
    """The same clinical meaning in one segment, sentence segments, a live stream, a restored stream: `expected(d)` holds on each."""
    views = [draft((P, " ".join(texts))), draft(*lines(*texts)), stream(texts, draft_each=True),
             stream(texts, draft_each=True, restore_at=max(0, len(texts) - 2))]
    for d in views:
        expected(d)
    first = meaning(views[0])
    assert all(meaning(v) == first for v in views[1:])
    return views[0]


# ============================================================================== 1. several competing statements

def test_three_statements_fluid_thinning_and_no_fluid():
    texts = ["Today's OCT shows thinning OD.", "Today's OCT shows fluid OD.", "Today's OCT shows no fluid OD."]

    def ok(d):
        assert dx(d) == [] and any(i.kind == "contradiction" and i.blocking for i in issues_of(d))
        by = {f.value.lower(): f.status for f in d.facts if f.category == "imaging_interpretation"}
        assert by["today's oct shows thinning od"] == "active"          # the unrelated finding is kept
        assert by["today's oct shows fluid od"] == by["today's oct shows no fluid od"] == "contradicted"
    every_view(texts, ok)


def issues_of(d):
    return d.uncertainties + d.contradictions + d.omissions + d.attribution


@pytest.mark.parametrize("order", list(itertools.permutations(["thinning", "fluid", "no fluid"])))
def test_competing_oct_statements_in_any_order(order):
    d = draft(*lines(*[oct_(x) for x in order]))
    assert dx(d) == [] and blocking(d)
    assert sorted(f.status for f in d.facts if f.category == "imaging_interpretation") == ["active", "contradicted", "contradicted"]


@pytest.mark.parametrize("gap", [0, 1, 3])
def test_conflict_survives_unrelated_statements_between(gap):
    mid = UNRELATED[:gap]
    d = draft(*lines(oct_("fluid"), *mid, oct_("no fluid")))
    assert dx(d) == [] and blocking(d)
    assert (d.scribe_result.findings.cornea_os or "").startswith("clear") == (gap > 1)       # unrelated exam findings stay in the note


def test_every_assertion_keeps_its_evidence_in_a_conflict():
    d = draft(*lines(oct_("thinning"), oct_("fluid"), oct_("no fluid")))
    quotes = {e.quote for i in blocking(d) for e in i.evidence}
    assert {oct_("fluid").rstrip("."), oct_("no fluid").rstrip(".")} <= {q.rstrip(".") for q in quotes}


def test_distinct_findings_of_one_study_are_not_a_conflict():
    d = draft(*lines(oct_("thinning"), oct_("fluid"), "Today's OCT shows drusen OD."))
    assert dx(d) == ["92134"] and not blocking(d) and len(active(d, "imaging_interpretation")) == 3


def test_a_conflict_in_one_eye_does_not_touch_the_other_eye():
    d = draft(*lines(oct_("fluid"), oct_("no fluid"), oct_("thinning", "OS")))
    assert blocking(d) and dx(d) == ["92134"]                      # the left-eye report is undisputed
    assert [f.eye for f in active(d, "imaging_interpretation")] == ["OS"]


# ============================================================================== 2. medication reconciliation

@pytest.mark.parametrize("a,b", [
    (rx("timolol", "OD", "0.25%", "twice daily"), rx("timolol", "OD", "0.5%", "twice daily")),
    (rx("timolol", "OD", "0.5%", "twice daily"), rx("timolol", "OD", "0.25%", "twice daily")),
    (rx("latanoprost", "OD", "", "nightly"), rx("latanoprost", "OU", "", "nightly")),
    (rx("latanoprost", "OU", "", "nightly"), rx("latanoprost", "OD", "", "nightly")),
    (rx("dorzolamide", "OS", "2%", "three times daily"), rx("dorzolamide", "OS", "2%", "twice daily")),
    (rx("prednisolone acetate", "OD", "1%", "four times daily"), "Stop prednisolone acetate OD."),
    ("Start timolol 0.5% OD twice daily for 2 weeks.", "Start timolol 0.5% OD twice daily for 6 weeks."),
    ("Start erythromycin ointment OD at bedtime.", "Start erythromycin drops OD at bedtime."),
    ("Start timolol 0.5% OD twice daily.", "Start timolol 0.5% OD twice daily if the pressure stays high."),
], ids=["strength", "strength2", "OD->OU", "OU->OD", "frequency", "start-stop", "duration", "route", "conditional"])
def test_clinically_different_instructions_are_held_not_merged(a, b):
    d = draft(*lines(a, b))
    assert meds(d) == [] and blocking(d)
    assert len([f for f in d.facts if f.status == "contradicted"]) == 2          # both kept as evidence


def test_reported_strengths_each_keep_their_evidence():
    d = draft(*lines("Start timolol 0.25% OD twice daily.", "Start timolol 0.5% OD twice daily."))
    ev = [e.quote for i in blocking(d) for e in i.evidence]
    assert any("0.25%" in q for q in ev) and any("0.5%" in q for q in ev)


@pytest.mark.parametrize("a,b", [
    (rx("timolol", "OD", "0.5%", "twice daily"), rx("timolol", "OD", "0.5%", "twice a day")),
    (rx("latanoprost", "OD", "", "nightly"), rx("latanoprost", "OD", "", "at bedtime")),
    (rx("latanoprost", "OD", "", "nightly"), rx("latanoprost", "OD", "", "nightly")),
    (rx("latanoprost", "OD", "", "nightly"), rx("latanoprost", "OD", "", "every night")),
])
def test_the_same_instruction_in_other_words_is_one_prescription(a, b):
    d = draft(*lines(a, b))
    assert len(meds(d)) == 1 and not blocking(d)


@pytest.mark.parametrize("a,b", [
    (rx("latanoprost", "OD", "", "nightly"), rx("latanoprost", "OS", "", "nightly")),
    (rx("timolol", "OD", "0.25%", "twice daily"), rx("timolol", "OS", "0.5%", "twice daily")),
    (rx("latanoprost", "OD", "", "nightly"), rx("timolol", "OD", "0.5%", "twice daily")),
])
def test_independent_prescriptions_are_both_kept(a, b):
    d = draft(*lines(a, b))
    assert len(meds(d)) == 2 and not blocking(d)


def test_detail_added_later_refines_the_earlier_instruction():
    d = draft(*lines("Start timolol OD.", "Start timolol 0.5% OD twice daily."))
    assert len(meds(d)) == 1 and "twice daily" in meds(d)[0].sig and not blocking(d)


def test_a_less_specific_repeat_does_not_replace_the_detailed_one():
    d = draft(*lines("Start timolol 0.5% OD twice daily.", "Start timolol OD."))
    assert len(meds(d)) == 1 and "twice daily" in meds(d)[0].sig and not blocking(d)


def test_three_competing_strengths_are_all_held():
    d = draft(*lines(*[rx("timolol", "OD", s, "twice daily") for s in ("0.25%", "0.5%", "0.1%")]))
    assert meds(d) == [] and blocking(d)


def test_spoken_correction_chooses_a_strength():
    d = draft(*lines("Start timolol 0.25% OD twice daily.", "Actually, start timolol 0.5% OD twice daily."))
    assert len(meds(d)) == 1 and "0.5%" in meds(d)[0].sig and "0.5%" in plan(d) and "0.25%" not in plan(d) and not blocking(d)


# ============================================================================== 3. wrong patient with numbers

WRONG = ["Sorry, wrong patient, that was room 2.", "That was the wrong patient in room 3.",
         "Oops, wrong patient. This 54 year old is in room 9.", "Sorry, I mixed up the patients, this one is 62.",
         "That was for another patient, the one with pressure 18.", "Wrong chart, that was for the patient on 0.5% timolol.",
         "Sorry, wrong patient, that was 12/03."]


@pytest.mark.parametrize("tail", WRONG)
def test_wrong_patient_with_numbers_is_quarantined(tail):
    for d in (draft(*lines(INJ, tail)), draft((P, INJ + " " + tail)), stream([INJ, tail], draft_each=True)):
        assert billed(d) == [] and blocking(d), tail
        assert not active(d, "procedure") and any("patient" in i.message.lower() for i in blocking(d))


@pytest.mark.parametrize("speaker", ["nurse", "patient", "technician"])
def test_wrong_patient_said_by_someone_else_still_holds(speaker):
    d = draft((P, INJ), (speaker, "That was the wrong patient in room 3."), version="1.2")
    assert billed(d) == [] and blocking(d)


def test_wrong_patient_after_many_statements_holds_billable_events_only():
    d = draft(*lines(*UNRELATED[:2], INJ, oct_("fluid"), *UNRELATED[2:], "Sorry, wrong patient, that was room 2."))
    assert billed(d) == [] and dx(d) == [] and blocking(d)
    assert (d.scribe_result.findings.cornea_os or "").startswith("clear")          # the exam findings stay; the issue asks for a check of the note


def test_numbers_that_are_not_corrections_do_not_trigger_anything():
    d = draft(*lines(INJ, "Pressure is 18 in the right eye, we are in room 2.", "Start timolol 0.5% OS twice daily."))
    assert billed(d) == [("67028", ["RT"])] and len(meds(d)) == 1 and not blocking(d)


# ============================================================================== 4. conflicts persist until resolved

def test_repeating_one_side_of_an_imaging_conflict_does_not_resolve_it():
    texts = [oct_("fluid"), oct_("no fluid"), oct_("fluid")]

    def ok(d):
        assert dx(d) == [] and blocking(d) and not active(d, "imaging_interpretation")
    every_view(texts, ok)


def test_repeating_the_other_side_does_not_resolve_it_either():
    d = draft(*lines(oct_("fluid"), oct_("no fluid"), oct_("no fluid"), *UNRELATED[:2]))
    assert dx(d) == [] and blocking(d)


def test_repeating_one_side_of_a_prescription_conflict_does_not_resolve_it():
    texts = [rx("latanoprost", "OD"), rx("latanoprost", "OD", freq="twice daily"), rx("latanoprost", "OD")]

    def ok(d):
        assert meds(d) == [] and blocking(d)
    every_view(texts, ok)


def test_repeating_a_wrong_patient_event_does_not_bring_billing_back():
    texts = [INJ, "Sorry, wrong patient.", INJ]

    def ok(d):
        assert billed(d) == [] and blocking(d) and not active(d, "procedure")
    every_view(texts, ok)


def test_unrelated_independent_events_survive_a_persistent_conflict():
    d = draft(*lines(oct_("fluid"), "I injected Eylea OS today.", oct_("no fluid"), oct_("fluid")))
    assert billed(d) == [("67028", ["LT"])] and dx(d) == [] and blocking(d)


def test_a_cued_restatement_resolves_an_imaging_conflict():
    d = draft(*lines(oct_("fluid"), oct_("no fluid"), "Correction, today's OCT shows no fluid OD."))
    assert dx(d) == ["92134"] and not blocking(d)
    assert [f.status for f in d.facts if f.category == "imaging_interpretation"] == ["superseded", "superseded", "active"]
    quotes = [e.quote for f in d.facts if f.status == "active" for e in f.evidence]
    assert any("shows fluid" in q for q in quotes) and any("no fluid" in q for q in quotes)     # history kept
    active = [f for f in d.facts if f.status == "active" and f.category == "imaging_interpretation"][0]
    assert all(f.superseded_by == active.id for f in d.facts if f.status == "superseded" and f.category == "imaging_interpretation")


def test_a_cued_restatement_resolves_a_prescription_conflict():
    d = draft(*lines(rx("latanoprost", "OD"), rx("latanoprost", "OD", freq="twice daily"), "Actually, start latanoprost OD nightly."))
    assert [m.sig for m in meds(d)] == ["nightly"] and not blocking(d)


def test_only_an_explicit_physician_action_releases_a_wrong_patient_hold():
    # round 10: spoken words, however plain, never release; the authenticated action does (see test_review_round10.py)
    from .identity_util import resolved
    texts = [INJ, "Sorry, wrong patient.", "No, wait, it is the right patient after all."]
    held = draft(*lines(*texts))
    assert billed(held) == [] and blocking(held)
    d = resolved(texts)
    assert billed(d) == [("67028", ["RT"])] and not blocking(d)


def test_a_cued_remark_about_something_else_does_not_release_a_wrong_patient_hold():
    d = draft(*lines(INJ, "Sorry, wrong patient.", "Actually, follow up in 4 weeks."))
    assert billed(d) == [] and blocking(d)


# ============================================================================== 5. seeded adversarial combinations

def _oct_case(rng):
    findings = rng.sample(["thinning", "fluid", "drusen", "hemorrhage", "edema"], k=rng.randint(2, 4))
    texts = [oct_(f) for f in findings]
    contradicted = rng.choice(findings)
    texts.insert(rng.randint(1, len(texts)), oct_("no " + contradicted))
    for _ in range(rng.randint(0, 2)):
        texts.insert(rng.randint(0, len(texts)), rng.choice(texts))        # repeats anywhere
    for _ in range(rng.randint(0, 3)):
        texts.insert(rng.randint(0, len(texts)), rng.choice(UNRELATED))
    return texts, contradicted, findings


@pytest.mark.parametrize("seed", range(12))
def test_random_imaging_conversations(seed):
    rng = random.Random(7000 + seed)
    texts, contradicted, findings = _oct_case(rng)
    d = draft(*lines(*texts))
    by = {}
    for f in d.facts:
        if f.category == "imaging_interpretation":
            by.setdefault(f.value.lower().replace("today's oct shows ", "").replace(" od.", "").replace(" od", ""), set()).add(f.status)
    assert by[contradicted] <= {"contradicted"} and by["no " + contradicted] <= {"contradicted"}, (texts, by)
    for other in set(findings) - {contradicted}:
        assert "active" in by[other], (texts, other)             # unrelated findings are never swallowed
    assert dx(d) == [] and blocking(d), texts                  # the disputed study is not billed
    assert meaning(d) == meaning(stream(texts, draft_each=True)), texts


def _rx_case(rng):
    drug = rng.choice(["timolol", "latanoprost", "brimonidine", "dorzolamide"])
    eye = rng.choice(["OD", "OS"])
    base = dict(strength=rng.choice(["0.25%", "0.5%", ""]), freq=rng.choice(["nightly", "twice daily", "three times daily"]))
    alt = dict(base)
    kind = rng.choice(["strength", "freq", "eye", "same"])
    if kind == "strength":
        alt["strength"] = "0.1%" if base["strength"] != "0.1%" else "2%"
        if not base["strength"]:
            base["strength"] = "0.5%"
    elif kind == "freq":
        alt["freq"] = "twice daily" if base["freq"] != "twice daily" else "nightly"
    a = rx(drug, eye, **base)
    b = rx(drug, "OU" if kind == "eye" else eye, **alt)
    return drug, kind, a, b


@pytest.mark.parametrize("seed", range(14))
def test_random_prescription_pairs_with_repeats_and_noise(seed):
    rng = random.Random(9000 + seed)
    drug, kind, a, b = _rx_case(rng)
    other = rx("brimonidine" if drug != "brimonidine" else "timolol", "OS", freq="twice daily")
    seq = [a, b] + [rng.choice([a, b]) for _ in range(rng.randint(0, 3))]
    for t in rng.sample(UNRELATED, k=rng.randint(0, 2)):
        seq.insert(rng.randint(0, len(seq)), t)
    seq.insert(rng.randint(0, len(seq)), other)
    d = draft(*lines(*seq))
    names = [m.name for m in meds(d)]
    if kind == "same":
        assert names.count(drug) == 1 and not [i for i in blocking(d)], seq
    else:
        assert drug not in names and blocking(d), (kind, seq)               # the disputed one is not drafted, however often repeated
    assert other.split()[1] in names or other.split()[1] == drug, seq     # the independent prescription survives
    assert meaning(d) == meaning(stream(seq, draft_each=True)), seq


@pytest.mark.parametrize("seed", range(8))
def test_random_wrong_patient_with_numbers_and_noise(seed):
    rng = random.Random(11000 + seed)
    before = rng.sample(UNRELATED, k=rng.randint(0, 3))
    tail = rng.choice(WRONG)
    again = rng.random() < 0.5
    seq = before + [INJ, tail] + ([INJ] if again else []) + [rng.choice(UNRELATED)]
    speaker = rng.choice([P, P, "nurse"])
    segs = [(P, t) for t in seq]
    segs[segs.index((P, tail))] = (speaker, tail)
    d = draft(*segs, version="1.2")
    assert billed(d) == [] and blocking(d), seq


# ============================================================================== 6. provider path

def _pf(text, cat, **kw):
    return (text.rstrip(".").replace("Start ", ""), cat, kw)


def test_provider_three_competing_oct_statements():
    mapping, texts = {}, ["thinning", "fluid", "no fluid"]
    for x in texts:
        mapping[oct_(x)] = [(oct_(x).rstrip("."), "imaging_interpretation", dict(structure="oct", value=x, eye="OD"))]
    d = provider(mapping, *[oct_(x) for x in texts])
    assert dx(d) == [] and blocking(d)
    assert [f.status for f in d.facts if f.category == "imaging_interpretation"].count("active") == 1


def test_provider_medication_strengths():
    def fact(t, strength):
        return (t.rstrip("."), "prescription", dict(med_name="timolol", med_action="start", med_sig="twice daily", eye="OD",
                                                    value=f"timolol {strength}", temporality="planned"))
    a, b = "Start timolol 0.25% OD twice daily.", "Start timolol 0.5% OD twice daily."
    d = provider({a: [fact(a, "0.25%")], b: [fact(b, "0.5%")]}, a, b)
    assert meds(d) == [] and blocking(d)


def test_provider_wrong_patient_with_numbers_then_repeat():
    t = "Sorry, wrong patient, that was room 2."
    d = provider({INJ: [INJ_FACT]}, INJ, t, INJ)
    assert billed(d) == [] and blocking(d)


def test_provider_repeat_after_a_conflict_stays_held():
    a = (oct_("fluid").rstrip("."), "imaging_interpretation", dict(structure="oct", value="fluid", eye="OD"))
    b = (oct_("no fluid").rstrip("."), "imaging_interpretation", dict(structure="oct", value="no fluid", eye="OD"))
    d = provider({oct_("fluid"): [a], oct_("no fluid"): [b]}, oct_("fluid"), oct_("no fluid"), oct_("fluid"))
    assert dx(d) == [] and blocking(d)


# ============================================================================== 7. positive controls

def test_positive_control_full_encounter_keeps_every_legitimate_event():
    d = draft(*lines("Right macula has drusen.", INJ, "I also injected Eylea OS today.", oct_("thinning"), oct_("drusen", "OS"),
                     rx("latanoprost", "OD"), rx("timolol", "OS", "0.5%", "twice daily"), "Follow up in 4 weeks."))
    assert sorted(billed(d)) == [("67028", ["LT"]), ("67028", ["RT"])] and dx(d) == ["92134"]
    assert len(meds(d)) == 2 and not blocking(d) and d.scribe_result.findings.macula_od == "drusen"
