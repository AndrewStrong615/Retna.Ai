"""Regression tests for the third review of PR 78 (2026-12-17): procedure temporality and completion, session restore
safety, the nurse speaker, and new distinct scenarios (temporal ambiguity, interruptions, historical / declined /
other-provider procedures, mixed eyes, competing speakers, restore), with positive controls so nothing is over-corrected.

Synthetic data only. Provider tests use a FAKE client (no network, no paid call).
"""
import copy

import pytest

from app.ambient import claude
from app.ambient.contracts import Segment, TranscriptInput
from app.ambient.privacy import AmbientError, ConsentError
from app.ambient.session import AmbientSession, process

from .test_review_regressions import FakeClient, claude_session, pfact, refs


# ------------------------------------------------------------------------------------------------ helpers

def draft(*lines, version="1.2"):
    segs = [{"id": f"s{i}", "speaker": sp, "text": t, "start_ms": i * 3000, "final": True} for i, (sp, t) in enumerate(lines)]
    return process(TranscriptInput(schema_version=version, encounter_id="synthetic-r3", segments=segs))


def billed(d):
    return [(p.code, p.modifiers) for p in d.scribe_result.billing.procedures]


def procs(d, category=("procedure", "ocular_history")):
    return [f for f in d.facts if f.category in category and f.status == "active"]


def issues(d):
    return d.uncertainties + d.contradictions + d.omissions + d.attribution


def safety(d):
    """Everything that decides whether a draft is safe to sign, for before/after restore comparisons."""
    return {
        "blocking": sorted((i.kind, i.field, i.message) for i in issues(d) if i.blocking),
        "nonblocking": sorted((i.kind, i.field, i.message) for i in issues(d) if not i.blocking),
        "review": sorted((r.kind, r.field, r.message) for r in d.scribe_result.review),
        "findings": d.scribe_result.findings.model_dump(),
        "billing": d.scribe_result.billing.model_dump(),
        "facts": sorted((f.id, f.status, f.value, f.eye, f.certainty, f.temporality, f.source) for f in d.facts),
        "quarantined": sorted((q.id, tuple(q.reasons)) for q in d.quarantined_facts),
        "ignored": sorted((i.segment_id, i.reason) for i in d.ignored_segments),
        "sections": d.sections.model_dump(),
    }


def session():
    s = AmbientSession("synthetic-r3")
    s.give_consent("patient", "verbal")
    return s


def S(i, sp, text, t=None, **kw):
    return Segment(id=str(i), speaker=sp, text=text, start_ms=t if t is not None else int(i) * 3000, final=True, **kw)


# ================================================================================================ 1. temporality

# the three statements of the review, then other ways a procedure is mentioned without being done at this visit
NOT_DONE_THIS_VISIT = [
    ("We almost injected Eylea into the right eye today.", "not_done_almost"),
    ("We injected Eylea OD in 2022.", "previous_year"),
    ("I injected Eylea OD last week and today we are just checking the pressure.", "previous_week_today_other_task"),
    ("Dr. Patel injected the right eye last month.", "other_provider"),
    ("The right eye was injected at another clinic yesterday.", "other_clinic"),
    ("We were going to inject the left eye today but the pressure was too high.", "was_going_to"),
    ("We considered an injection for the right eye today but decided to observe.", "considered"),
    ("The patient declined the injection in the right eye today.", "declined"),
    ("We canceled today's injection of the left eye.", "canceled"),
    ("We are scheduling an Eylea injection for the right eye next week.", "scheduled"),
    ("I recommend laser for the left eye.", "recommended"),
    ("If the fluid persists we will inject the right eye.", "conditional"),
    ("We tried to do the laser in the right eye today but she could not hold still.", "attempted"),
    ("She had SLT in the left eye three years ago.", "years_ago"),
    ("Eylea was injected OD.", "no_time_stated"),
]


@pytest.mark.parametrize("text,case", NOT_DONE_THIS_VISIT, ids=[c for _, c in NOT_DONE_THIS_VISIT])
def test_procedure_not_completed_this_visit_is_never_billed(text, case):
    d = draft(("physician", text))
    assert billed(d) == [], (case, billed(d))
    done = [f for f in procs(d, ("procedure",)) if f.temporality == "completed" and f.certainty == "asserted"
            and not any("not billed" in n for n in f.notes)]
    assert done == [], (case, [(f.text, f.notes) for f in done])
    # the information is PRESERVED for review (not silently dropped), except for plain plans/recommendations
    assert procs(d) or case in ("recommended",), case


def test_the_three_reviewed_statements_keep_the_right_meaning():
    almost = procs(draft(("physician", "We almost injected Eylea into the right eye today.")))
    assert [(f.certainty, f.eye) for f in almost] == [("negated", "OD")]
    old = procs(draft(("physician", "We injected Eylea OD in 2022.")))
    assert [(f.category, f.temporality, f.eye) for f in old] == [("ocular_history", "historical", "OD")]
    week = procs(draft(("physician", "I injected Eylea OD last week and today we are just checking the pressure.")))
    assert [(f.temporality, f.eye) for f in week] == [("historical", "OD")]


def test_undated_completion_is_kept_with_a_reason():
    f = procs(draft(("physician", "Eylea was injected OD.")))[0]
    assert any("not billed" in n for n in f.notes)


COMPLETED = [
    ("We injected Eylea into the right eye today.", [("67028", ["RT"])]),
    ("All done, the Eylea injection in the left eye went well.", [("67028", ["LT"])]),
    ("SLT was performed in the right eye today.", [("65855", ["RT"])]),
    ("Today we injected Eylea in the left eye, which was last injected six weeks ago.", [("67028", ["LT"])]),
]


@pytest.mark.parametrize("text,codes", COMPLETED)
def test_positive_controls_still_billed(text, codes):
    assert billed(draft(("physician", text))) == codes


def test_two_events_two_dates_in_one_sentence():
    d = draft(("physician", "I injected the right eye today and the left eye last month."))
    assert billed(d) == [("67028", ["RT"])]
    assert ("historical", "OS") in [(f.temporality, f.eye) for f in procs(d)]


def test_two_sentences_today_and_march():
    d = draft(("physician", "We injected the right eye today. The left eye was injected in March."))
    assert billed(d) == [("67028", ["RT"])]
    assert ("historical", "OS") in [(f.temporality, f.eye) for f in procs(d)]


def test_mixed_eyes_one_done_one_declined():
    d = draft(("physician", "The right eye was injected today, but the left eye was declined."))
    assert billed(d) == [("67028", ["RT"])]
    assert ("negated", "OS") in [(f.certainty, f.eye) for f in procs(d)]


def test_history_then_todays_injection_across_utterances():
    d = draft(("physician", "Your last injection in the right eye was in October."),
              ("physician", "Today I injected the right eye again."))
    assert billed(d) == [("67028", ["RT"])]
    assert [f.category for f in procs(d)] == ["ocular_history", "procedure"]


def test_spoken_eye_correction_inside_the_sentence_is_kept_for_review_not_billed():
    d = draft(("physician", "I injected the left eye today, sorry, the right eye."))
    f = procs(d)[0]
    assert (f.eye, f.certainty, f.temporality) == ("OD", "uncertain", "completed")
    assert "sorry, the right eye" in f.evidence[0].quote
    assert billed(d) == []
    assert any(i.kind == "uncertain" and i.blocking for i in d.uncertainties)


def test_correction_in_a_later_utterance_removes_the_completed_procedure():
    d = draft(("physician", "We injected the right eye today."),
              ("physician", "Correction: we did not inject today, the patient declined."))
    assert billed(d) == []
    assert not [f for f in procs(d, ("procedure",)) if f.temporality == "completed"]


def test_patient_report_of_an_outside_injection_is_not_billed():
    d = draft(("patient", "The doctor at the hospital injected my right eye last month."))
    assert billed(d) == []


def test_interrupted_sentence_joined_then_billed():
    d = draft(("physician", "I injected the right eye—"), ("patient", "Ouch."), ("physician", "—today, all done."))
    assert billed(d) == [("67028", ["RT"])]


def test_unfinished_procedure_sentence_is_not_billed():
    d = draft(("physician", "We injected the right—"), ("patient", "Can I go home now?"))
    assert billed(d) == []


# ------------------------------------------------------------------------------------- real-provider validation

def _provider(line, **fact):
    q = fact.pop("quote")

    def script(text):
        r = refs(text)
        return claude.PBatch(facts=[pfact(r[0], q, "procedure", **fact)], signals=[])
    s = claude_session(FakeClient(script))
    s.ingest([S(1, "physician", line)])
    return s.draft()


@pytest.mark.parametrize("line,quote", [
    ("We almost injected Eylea into the right eye today.", "almost injected Eylea into the right eye today"),
    ("We injected Eylea OD in 2022.", "injected Eylea OD in 2022"),
    ("I injected Eylea OD last week and today we are just checking the pressure.", "I injected Eylea OD last week"),
    ("Dr. Patel injected Eylea in the right eye last month.", "Dr. Patel injected Eylea in the right eye last month"),
    ("We were going to inject Eylea OD today but stopped.", "inject Eylea OD today"),
])
def test_provider_completed_label_is_quarantined_when_the_words_disagree(line, quote):
    d = _provider(line, quote=quote, value="intravitreal injection (Eylea)", eye="OD", temporality="completed")
    assert billed(d) == []
    assert d.quarantined_facts and not procs(d, ("procedure",))


def test_provider_completed_today_still_passes():
    d = _provider("We injected Eylea into the right eye today.", quote="injected Eylea into the right eye today",
                  value="intravitreal injection (Eylea)", eye="OD", temporality="completed")
    assert d.quarantined_facts == [] and billed(d) == [("67028", ["RT"])]


# ================================================================================================ 2. restore safety

def _restored(s):
    return AmbientSession.restore(copy.deepcopy(s.snapshot()))


def test_revision_conflict_survives_restore():
    s = session()
    s.ingest([S(1, "physician", "Right macula has drusen.", revision=1)])
    s.ingest([S(1, "physician", "Left macula has drusen.", revision=1)])     # same id, same revision, other words
    before = s.draft()
    assert any(i.kind == "transcript_revision" and i.blocking for i in before.uncertainties)
    after = _restored(s).draft()
    assert safety(after) == safety(before)


def test_stale_retry_after_restore_is_still_stale():
    s = session()
    s.ingest([S(1, "physician", "Right lens is clear.")])
    s.ingest([S(1, "physician", "Right lens has 2+ nuclear sclerosis.")])  # unversioned replacement (reported)
    r = _restored(s)
    r.resume()
    counts = r.ingest([S(1, "physician", "Right lens is clear.")])          # delayed retry of the OLD text
    assert counts["stale"] == 1
    assert r.draft().scribe_result.findings.lens_od == "2+ nuclear sclerosis"
    assert safety(r.draft())["nonblocking"] == safety(s.draft())["nonblocking"]


def test_correction_relationship_survives_restore():
    s = session()
    s.ingest([S(1, "physician", "Right macula has drusen."), S(2, "physician", "Left macula has drusen.", corrects="1")])
    before = s.draft()
    after = _restored(s).draft()
    assert safety(after) == safety(before)
    assert after.scribe_result.findings.macula_od is None and after.scribe_result.findings.macula_os == "drusen"


def test_procedure_and_billing_identical_after_restore():
    s = session()
    s.ingest([S(1, "physician", "We almost injected Eylea into the right eye today."),
              S(2, "physician", "SLT was performed in the left eye today."),
              S(3, "nurse", "The right eye was injected today.")])
    assert safety(_restored(s).draft()) == safety(s.draft())


def test_quarantined_provider_fact_survives_restore():
    def script(text):
        r = refs(text)
        return claude.PBatch(facts=[pfact(r[0], "Left macula has drusen", "exam_finding", structure="macula",
                                          value="normal", eye="OS")], signals=[])
    s = claude_session(FakeClient(script))
    s.ingest([S(1, "physician", "Left macula has drusen.")])
    before = s.draft()
    r = AmbientSession.restore(copy.deepcopy(s.snapshot()), claude.ClaudeExtractor(client=FakeClient(script), model="test-model"))
    after = r.draft()
    assert before.quarantined_facts and safety(after) == safety(before)


def test_consent_state_survives_restore():
    s = session()
    s.ingest([S(1, "physician", "Right lens is clear.")])
    s.pause()
    r = _restored(s)
    assert r.state == "paused" and r.consent_log[:-1] == s.consent_log and r.consent_log[-1]["event"] == "restored"
    assert r.ingest([S(2, "physician", "Left lens is clear.")])["rejected"] == 1    # paused stays paused


def test_old_snapshot_without_safety_state_gets_a_blocking_issue():
    s = session()
    s.ingest([S(1, "physician", "Right macula has drusen.")])
    snap = s.snapshot()
    old = {"schema_version": "1.1", "encounter_id": snap["encounter_id"], "state": snap["state"],
           "consent_log": snap["consent_log"], "context": snap["context"], "rejected": 0,
           "segments": snap["store"]["segments"], "hidden": {}, "history": {}}
    d = AmbientSession.restore(old).draft()
    blocking = [i for i in d.uncertainties if i.kind == "transcript_revision" and i.blocking]
    assert blocking and "older snapshot" in blocking[0].message
    assert any(r.field == "ambient.transcript" for r in d.scribe_result.review)


def test_changed_or_truncated_snapshot_is_refused():
    s = session()
    s.ingest([S(1, "physician", "Right macula has drusen.", revision=1)])
    s.ingest([S(1, "physician", "Left macula has drusen.", revision=1)])
    snap = s.snapshot()
    edited = copy.deepcopy(snap)
    edited["store"]["notes"] = []                    # someone drops the conflict note
    with pytest.raises(AmbientError):
        AmbientSession.restore(edited)
    missing = copy.deepcopy(snap)
    del missing["store"]
    with pytest.raises(AmbientError):
        AmbientSession.restore(missing)
    for bad in ({**snap, "schema_version": "9.9"}, {**snap, "consent_log": []}):
        with pytest.raises((AmbientError, ConsentError)):
            AmbientSession.restore(bad)


# ================================================================================================ 3. nurse speaker

def test_nurse_statements_never_become_physician_confirmed():
    d = draft(("nurse", "The right eye was injected with Eylea today."),
              ("nurse", "The left macula looks swollen."),
              ("nurse", "Looks like wet macular degeneration."),
              ("nurse", "Let's get an OCT of the left eye."))
    r = d.scribe_result
    assert billed(d) == [] and r.findings.model_dump(exclude_none=True) == {}
    assert r.billing.diagnostics == [] and r.billing.icd10_codes == []
    sec = d.sections
    assert sec.examination == [] and sec.assessment == [] and sec.plan == [] and sec.proposed_orders == []
    assert len(sec.reported_for_confirmation) == 4
    assert all(f.source == "nurse_reported" for f in d.facts)
    msgs = [i.message for i in d.attribution]
    assert any("Said by the nurse" in m and "not billed" in m for m in msgs)


def test_nurse_then_physician_confirmation_is_billed_once():
    d = draft(("nurse", "The right eye was injected today."), ("physician", "Yes, I injected the right eye today."))
    assert billed(d) == [("67028", ["RT"])]


def test_nurse_measurement_kept_as_reported():
    d = draft(("nurse", "Pressure is 18 in the right eye."))
    m = [f for f in d.facts if f.category == "measurement"]
    assert [(f.field, f.value, f.source) for f in m] == [("iop_od", "18", "nurse_reported")]


def test_physician_contradicting_the_nurse_wins_and_nothing_is_billed():
    d = draft(("nurse", "The left eye was injected today."), ("physician", "No, we did not inject the left eye today."))
    assert billed(d) == []


def test_nurse_speaker_in_older_inputs_and_schema():
    from app.ambient.contracts import INPUT_SCHEMA_VERSIONS, Fact, Segment as Seg
    assert "1.2" in INPUT_SCHEMA_VERSIONS
    assert "nurse" in Seg.model_json_schema()["properties"]["speaker"]["enum"]
    assert "nurse_reported" in Fact.model_json_schema()["properties"]["source"]["enum"]
