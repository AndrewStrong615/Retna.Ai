"""Regression tests for the fifth review of PR 78 (2026-12-18): corrections, repeated events and retractions are reconciled
against the clinical event they are about (app/ambient/events.py), for the rule extractor and for provider output.

Covers the independently reported cases, other ways to say them, positive controls (bilateral and distinct events stay), and
segmentation equivalence (one segment, sentence segments, incremental, provisional + final, delayed, restored). Synthetic
data only. Provider tests use a FAKE client (no network, no paid call). Simulated results prove mechanics, not clinical accuracy.
"""
import copy


from app.ambient import claude
from app.ambient.contracts import Segment
from app.ambient.session import AmbientSession

from .test_review_regressions import FakeClient, claude_session, pfact
from .test_review_round3 import S, billed, draft, issues

INJ = "I injected Eylea OD today."


def blocking(d):
    return [i for i in issues(d) if i.blocking]


def active(d, cat):
    return [f for f in d.facts if f.category == cat and f.status == "active"]


def plan(d):
    return d.scribe_result.findings.plan_text or ""


def meaning(d):
    """Clinical meaning, apart from ids, offsets and wording of messages."""
    return {
        "billing": sorted((c.code, tuple(c.modifiers)) for c in d.scribe_result.billing.procedures + d.scribe_result.billing.diagnostics),
        "active": sorted((f.category, f.field, f.eye, f.temporality, f.certainty) for f in d.facts if f.status == "active"),
        "blocking": sorted({i.kind for i in blocking(d)}),
        "exam": {k: v for k, v in d.scribe_result.findings.model_dump().items() if v and k != "plan_text"},
    }


def lines(*pairs):
    return [("physician", t) if isinstance(t, str) else t for t in pairs]


def stream(texts, draft_each=False, restore_at=None, speaker="physician"):
    """Segments arrive one by one (as a live visit), a draft is asked for along the way."""
    s = AmbientSession("synthetic-r5")
    s.give_consent("patient", "verbal")
    for i, t in enumerate(texts):
        sp, tx = t if isinstance(t, tuple) else (speaker, t)
        s.ingest([S(i, sp, tx)])
        if draft_each:
            s.draft()
        if restore_at == i:
            s = AmbientSession.restore(copy.deepcopy(s.snapshot()))
            s.resume()                                   # a restored session is paused until someone resumes it
    return s.draft()


# ===================================================================================== 1. wrong-eye corrections

MACULA = ("physician", "Right macula has drusen.")


def _moved_to_left(d):
    assert [(p.code, p.modifiers) for p in d.scribe_result.billing.procedures] == [("67028", ["LT"])]
    assert d.scribe_result.findings.macula_od == "drusen" and d.scribe_result.findings.macula_os is None
    assert "OD" not in plan(d) and "right" not in plan(d).lower() and "left eye" in plan(d)
    old = [f for f in d.facts if f.category == "procedure" and f.eye == "OD"]
    assert old and old[0].status == "superseded" and any("Sorry" in e.quote for f in active(d, "procedure") for e in f.evidence)


def test_repro_wrong_eye_correction_same_segment_leaves_the_exam_finding_alone():
    _moved_to_left(draft(MACULA, ("physician", INJ + " Sorry, I meant the left eye.")))


def test_repro_wrong_eye_correction_separate_segment_keeps_plan_and_billing_consistent():
    _moved_to_left(draft(MACULA, ("physician", INJ), ("physician", "Sorry, I meant the left eye.")))


def test_correction_after_unrelated_findings_and_a_measurement():
    d = draft(MACULA, ("physician", "Pressure is 15 in the right eye."), ("physician", INJ), ("physician", "No wait, the left eye."))
    assert billed(d) == [("67028", ["LT"])] and d.scribe_result.findings.macula_od == "drusen"
    assert any(f.field == "iop_od" and f.status == "active" for f in d.facts)


def test_the_other_eye_flips_the_event_not_the_finding():
    d = draft(MACULA, ("physician", INJ), ("physician", "Sorry, it was the other eye."))
    assert billed(d) == [("67028", ["LT"])] and d.scribe_result.findings.macula_od == "drusen"


def test_other_eye_when_the_event_named_no_eye_is_held_not_guessed():
    d = draft(("physician", "We did the injection today."), ("physician", "Sorry, the other eye."))
    assert billed(d) == [] and blocking(d)


def test_correction_after_consecutive_same_eye_statements_is_held():
    d = draft(("physician", "Right macula has drusen."), ("physician", "Right disc is pale."), ("physician", "Sorry, I meant the left eye."))
    assert any(i.kind == "laterality" and i.blocking for i in issues(d))
    assert d.scribe_result.findings.macula_os is None and d.scribe_result.findings.macula_od is None


def test_correction_by_a_patient_is_not_applied():
    d = draft(("physician", INJ), ("patient", "No, I think it was the left eye."))
    assert billed(d) in ([("67028", ["RT"])], []) and not any(c == ("67028", ["LT"]) for c in billed(d))


def test_correction_by_the_nurse_is_not_applied_and_raises_a_blocking_conflict():
    d = draft(("physician", INJ), ("nurse", "Sorry, I meant the left eye."), version="1.2")
    assert ("67028", ["LT"]) not in billed(d)
    assert billed(d) == [] and blocking(d)


def test_correction_for_the_eye_already_stated_changes_nothing():
    d = draft(("physician", INJ), ("physician", "Sorry, I meant the right eye."))
    assert billed(d) == [("67028", ["RT"])]


def test_correction_far_from_its_target_is_held():
    talk = [("physician", f"Patient has {w}.") for w in ("no flashes", "no floaters", "no pain", "good vision", "no allergies")]
    d = draft(("physician", INJ), *talk, ("physician", "Sorry, I meant the left eye."))
    assert billed(d) == [] and blocking(d)


def test_delayed_correction_within_range_still_applies():
    d = draft(("physician", INJ), ("physician", "Pressure is 15 in the right eye."), ("physician", "Sorry, I meant the left eye for the injection."))
    assert billed(d) == [("67028", ["LT"])]


# ===================================================================================== 2. repeated events

def test_repro_identical_repeated_injection_is_one_billing_line():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "We injected Eylea OD today."))
    assert billed(d) == [("67028", ["RT"])]
    one = active(d, "procedure")
    assert len(one) == 1 and len({e.segment_id for e in one[0].evidence}) == 2          # both mentions kept as evidence
    assert plan(d).count("injected") == 1


def test_repro_paraphrased_repeat_is_one_billing_line():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "I injected Eylea in the right eye today."))
    assert billed(d) == [("67028", ["RT"])] and len(active(d, "procedure")) == 1 and not blocking(d)


def test_bilateral_injections_are_both_billed():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "I also injected Eylea OS today."))
    assert sorted(billed(d)) == [("67028", ["LT"]), ("67028", ["RT"])]


def test_distinct_events_with_different_codes_are_both_billed():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "We did a YAG capsulotomy OS today."))
    assert sorted(c for c, _ in billed(d)) == ["66821", "67028"]


def test_a_second_injection_same_eye_asks_how_many_and_bills_one():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "I gave another injection of Eylea OD today."))
    assert billed(d) == [("67028", ["RT"])] and blocking(d)


def test_again_wording_asks_instead_of_merging():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "We injected Eylea OD again today."))
    assert billed(d) == [("67028", ["RT"])] and blocking(d)


def test_different_drug_in_the_same_eye_asks():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "We injected Avastin OD today."))
    assert billed(d) == [("67028", ["RT"])] and blocking(d)


def test_both_eyes_after_one_eye_asks():
    d = draft(("physician", "We injected Eylea OD today."), ("physician", "We injected Eylea in both eyes today."))
    assert len(billed(d)) == 1 and blocking(d)


def test_repeat_of_a_planned_event_is_one_order():
    d = draft(("physician", "Let's get an OCT next visit."), ("physician", "We'll get an OCT at the next visit."))
    assert len([o for o in d.scribe_result.orders if "OCT" in o.title.upper()]) == 1


# ===================================================================================== 3. retractions and reversals

def test_repro_oct_then_retraction_is_not_billed():
    d = draft(("physician", "Today's OCT shows fluid OD."), ("physician", "Wait, we did not do an OCT today."))
    assert d.scribe_result.billing.diagnostics == [] and not active(d, "imaging_interpretation")
    old = [f for f in d.facts if f.category == "imaging_interpretation"][0]
    assert old.status == "superseded" and any("did not do" in e.quote for e in old.evidence)      # history kept


def test_oct_denial_without_a_correction_is_a_blocking_contradiction():
    d = draft(("physician", "Today's OCT shows fluid OD."), ("physician", "We did not do an OCT today."))
    assert d.scribe_result.billing.diagnostics == [] and any(i.kind == "contradiction" and i.blocking for i in issues(d))


def test_denial_of_something_never_said_changes_nothing():
    d = draft(("physician", INJ), ("physician", "We did not do an OCT today."))
    assert billed(d) == [("67028", ["RT"])] and not blocking(d)


def test_order_then_cancellation():
    d = draft(("physician", "Let's get an OCT next visit."), ("physician", "Scratch that, we decided against it."))
    assert not [o for o in d.scribe_result.orders if "OCT" in o.title.upper()] and "OCT" not in plan(d)


def test_prescription_then_withdrawal():
    d = draft(("physician", "Start latanoprost in the right eye at bedtime."), ("physician", "Actually, ignore that."))
    assert d.scribe_result.medications == [] and "latanoprost" not in plan(d).lower()


def test_that_was_from_last_visit_makes_the_injection_history():
    d = draft(("physician", INJ), ("physician", "Wait, that was from last visit."))
    assert billed(d) == [] and [f.category for f in d.facts if f.status == "active" and f.field == "intravitreal injection"] == ["ocular_history"]


def test_that_was_another_doctors_report_is_not_billed():
    d = draft(("physician", "Today's OCT shows fluid OD."), ("physician", "Sorry, that was another doctor's report."))
    assert d.scribe_result.billing.diagnostics == []


def test_that_was_only_a_possibility_is_not_done():
    d = draft(("physician", INJ), ("physician", "Actually, that was only a possibility."))
    assert billed(d) == [] and [f.temporality for f in active(d, "procedure")] == ["hypothetical"]


def test_ignore_what_i_said_earlier_is_held_with_a_question():
    d = draft(("physician", INJ), ("physician", "Pressure is 15 in the right eye."), ("physician", "Ignore what I said earlier."))
    assert billed(d) == [] and blocking(d)
    assert any(f.status == "contradicted" for f in d.facts)


def test_retraction_does_not_touch_other_events():
    d = draft(("physician", "Right macula has drusen."), ("physician", "We injected Eylea OD today."), ("physician", "Wait, that was canceled."))
    assert billed(d) == [] and d.scribe_result.findings.macula_od == "drusen"


def test_positive_control_a_later_statement_about_something_else_keeps_the_event():
    d = draft(("physician", INJ), ("physician", "We did not do an OCT today."), ("physician", "Follow up in 4 weeks."))
    assert billed(d) == [("67028", ["RT"])]


# ===================================================================================== 4. output consistency

def test_every_representation_agrees_after_an_eye_correction():
    d = draft(("physician", "Let's inject Eylea OD next week."), ("physician", "Sorry, I meant the left eye."))
    assert all(o.eye == "OS" for o in d.scribe_result.orders if "inject" in o.title.lower() or "Eylea" in o.title)
    assert "OD" not in plan(d) and "right" not in plan(d).lower()


def test_original_quotations_are_kept_as_evidence_and_the_transcript_is_untouched():
    d = draft(("physician", INJ), ("physician", "Sorry, I meant the left eye."))
    new = active(d, "procedure")[0]
    assert [e.quote for e in new.evidence if "injected" in e.quote] and [e.quote for e in new.evidence if "left eye" in e.quote]
    assert all(e.quote in {INJ, "Sorry, I meant the left eye."} or e.quote in INJ for f in d.facts for e in f.evidence)


def test_disputed_segment_withholds_its_billing_but_not_unrelated_events():
    s = AmbientSession("synthetic-r5")
    s.give_consent("patient", "verbal")
    s.ingest([Segment(id="a", speaker="physician", text="We injected Eylea OD today.", start_ms=0, final=True, revision=1)])
    s.ingest([Segment(id="a", speaker="physician", text="We injected Eylea OS today.", start_ms=0, final=True, revision=1)])
    s.ingest([S("b", "physician", "We did a YAG capsulotomy OS today.", t=5000)])
    d = s.draft()
    assert billed(d) == [("66821", ["LT"])] and any(i.kind == "transcript_revision" and i.blocking for i in issues(d))


# ===================================================================================== 5. segmentation equivalence

CONV = [("physician", "Right macula has drusen."), ("physician", INJ), ("physician", "Sorry, I meant the left eye."),
        ("physician", "We injected Eylea OS today.")]


def test_one_segment_sentences_and_stream_mean_the_same():
    whole = draft(("physician", "Right macula has drusen. " + INJ + " Sorry, I meant the left eye."))
    sentences = draft(MACULA, ("physician", INJ), ("physician", "Sorry, I meant the left eye."))
    live = stream([MACULA, ("physician", INJ), ("physician", "Sorry, I meant the left eye.")], draft_each=True)
    assert meaning(whole) == meaning(sentences) == meaning(live)


def test_repeat_is_the_same_in_every_segmentation():
    texts = ["We injected Eylea OD today.", "I injected Eylea in the right eye today."]
    one = draft(("physician", " ".join(texts)))
    many = draft(*[("physician", t) for t in texts])
    live = stream(texts, draft_each=True)
    assert meaning(one) == meaning(many) == meaning(live) and billed(one) == [("67028", ["RT"])]


def test_retraction_is_the_same_in_every_segmentation():
    texts = ["Today's OCT shows fluid OD.", "Wait, we did not do an OCT today."]
    one = draft(("physician", " ".join(texts)))
    many = draft(*[("physician", t) for t in texts])
    live = stream(texts, draft_each=True)
    assert meaning(one) == meaning(many) == meaning(live)


def test_a_draft_between_segments_does_not_block_a_later_correction():
    d = stream([INJ, "Pressure is 15 in the right eye.", "Sorry, I meant the left eye for the injection."], draft_each=True)
    assert billed(d) == [("67028", ["LT"])]


def test_correction_after_a_session_restore():
    live = stream([MACULA, ("physician", INJ), ("physician", "Sorry, I meant the left eye.")])
    restored = stream([MACULA, ("physician", INJ), ("physician", "Sorry, I meant the left eye.")], restore_at=1)
    assert meaning(live) == meaning(restored) and billed(restored) == [("67028", ["LT"])]


def test_provisional_then_final_segment_means_the_same():
    s = AmbientSession("synthetic-r5")
    s.give_consent("patient", "verbal")
    s.ingest([Segment(id="p", speaker="physician", text="I injected Eylea OD today", start_ms=0, final=False)])
    s.ingest([Segment(id="p", speaker="physician", text=INJ, start_ms=0, final=True)])
    s.ingest([S("q", "physician", "Sorry, I meant the left eye.", t=4000)])
    assert billed(s.draft()) == [("67028", ["LT"])]


def test_the_cached_extraction_is_not_changed_by_a_correction():
    s = AmbientSession("synthetic-r5")
    s.give_consent("patient", "verbal")
    s.ingest([S(0, "physician", INJ)])
    first = billed(s.draft())
    s.ingest([S(1, "physician", "Sorry, I meant the left eye.")])
    assert billed(s.draft()) == [("67028", ["LT"])] and first == [("67028", ["RT"])]
    assert billed(s.draft()) == [("67028", ["LT"])]          # asking again gives the same answer


# ===================================================================================== 6. provider (fake client) path

def scripted(mapping):
    """FakeClient whose answer depends on the target utterance text: mapping[text] = list of (quote, category, kwargs)."""
    def script(content):
        out = []
        for line in content.split("TARGET:")[1].strip().splitlines():
            ref, rest = line.split(" ", 1)
            text = rest.split("]: ", 1)[1]
            for quote, cat, kw in mapping.get(text.strip(), []):
                out.append(pfact(ref, quote, cat, **kw))
        return claude.PBatch(facts=out, signals=[])
    return FakeClient(script)


def provider(mapping, *texts):
    s = claude_session(scripted(mapping))
    for i, t in enumerate(texts):
        s.ingest([S(i, "physician", t)])
    return s.draft()


INJ_FACT = ("injected Eylea OD today", "procedure", dict(value="intravitreal injection (Eylea)", eye="OD", temporality="completed"))
MAC_FACT = ("Right macula has drusen", "exam_finding", dict(structure="macula", value="drusen", eye="OD"))


def test_provider_wrong_eye_correction_in_the_same_segment():
    t = INJ + " Sorry, I meant the left eye."
    d = provider({"Right macula has drusen.": [MAC_FACT], t: [INJ_FACT]}, "Right macula has drusen.", t)
    assert billed(d) == [("67028", ["LT"])] and d.scribe_result.findings.macula_od == "drusen" and "OD" not in plan(d)


def test_provider_wrong_eye_correction_in_a_separate_segment():
    d = provider({"Right macula has drusen.": [MAC_FACT], INJ: [INJ_FACT]}, "Right macula has drusen.", INJ, "Sorry, I meant the left eye.")
    assert billed(d) == [("67028", ["LT"])] and d.scribe_result.findings.macula_od == "drusen" and "OD" not in plan(d)


def test_provider_that_also_restates_the_correction_does_not_double_bill():
    fix = ("I meant the left eye", "procedure", dict(value="intravitreal injection (Eylea)", eye="OS", temporality="completed"))
    d = provider({INJ: [INJ_FACT], "Sorry, I meant the left eye injection.": [fix]}, INJ, "Sorry, I meant the left eye injection.")
    assert len(billed(d)) <= 1 and ("67028", ["RT"]) not in billed(d)


def test_provider_duplicate_injection_is_one_billing_line():
    d = provider({"We injected Eylea OD today.": [INJ_FACT], "I injected Eylea in the right eye today.": [INJ_FACT]},
                 "We injected Eylea OD today.", "I injected Eylea in the right eye today.")
    assert billed(d) == [("67028", ["RT"])]


def test_provider_oct_retraction():
    oct_fact = ("Today's OCT shows fluid OD", "imaging_interpretation", dict(structure="oct", value="fluid", eye="OD"))
    d = provider({"Today's OCT shows fluid OD.": [oct_fact]}, "Today's OCT shows fluid OD.", "Wait, we did not do an OCT today.")
    assert d.scribe_result.billing.diagnostics == []


def test_provider_output_that_keeps_a_withdrawn_event_is_still_withdrawn():
    d = provider({INJ: [INJ_FACT]}, INJ, "Wait, that was canceled.")
    assert billed(d) == [] and "Eylea" not in plan(d)


def test_provider_bilateral_events_are_kept():
    os_fact = ("injected Eylea OS today", "procedure", dict(value="intravitreal injection (Eylea)", eye="OS", temporality="completed"))
    d = provider({INJ: [INJ_FACT], "I also injected Eylea OS today.": [os_fact]}, INJ, "I also injected Eylea OS today.")
    assert sorted(billed(d)) == [("67028", ["LT"]), ("67028", ["RT"])]


def test_provider_correction_after_a_statement_with_two_kinds_is_held():
    t = "The macula has drusen OD and I injected Eylea OD today."
    both = [("macula has drusen OD", "exam_finding", dict(structure="macula", value="drusen", eye="OD")),
            ("I injected Eylea OD today", "procedure", dict(value="intravitreal injection (Eylea)", eye="OD", temporality="completed"))]
    d = provider({t: both}, t, "Sorry, I meant the left eye.")
    assert billed(d) == [] and any(i.kind == "laterality" and i.blocking for i in issues(d))
    assert d.scribe_result.findings.macula_od is None and d.scribe_result.findings.macula_os is None


def test_correction_after_an_unrelated_statement_is_not_pushed_onto_older_events():
    d = draft(("physician", INJ), ("physician", "Patient has no allergies."), ("physician", "Sorry, I meant the left eye."))
    assert billed(d) == [] and blocking(d)
