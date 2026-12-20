"""Tests for the twelfth review of PR 78: identity warnings spoken in FRAGMENTS, revised, reordered, raced and restored, plus the
cost of long visits. Written first; the fragmented ones failed on 027478c (the warning was only registered when a DRAFT joined its
pieces, so revising a piece before any draft lost it). Synthetic data only; the reviewer's own 24-test file did not arrive, so these
are written from its description. Simulated extraction: mechanics, not clinical accuracy. The service stays disabled and unmounted."""
import copy
import threading
import time

import pytest

from app.ambient import events
from app.ambient.contracts import EncounterContext, Segment
from app.ambient.extractors import RuleExtractor
from app.ambient.privacy import AmbientError
from app.ambient.session import AmbientSession, _checksum
from app.ambient.transcript import TranscriptStore

from .identity_util import ENC, PATIENT, new_session, open_holds, resolution
from .test_review_round3 import billed
from .test_review_round5 import INJ, blocking
from .test_review_round7 import P
from .test_review_round8 import held_off

A = "Wait, this might be the wrong—"
B = "—patient's chart."
NURSE = "nurse"
WAIT = 10


def seg(id_, text, t, rev=None, speaker=P, corrects=None, final=True):
    return Segment(id=id_, speaker=speaker, text=text, start_ms=t, final=final, revision=rev, corrects=corrects)


def start(*segs):
    s = new_session()
    for x in segs:
        s.ingest([x])
    return s


def one_hold(d):
    assert len(d.identity.holds) == 1, [h.warning_quote for h in d.identity.holds]
    return d.identity.holds[0]


# ======================================================================= 1. fragmented warnings are remembered at arrival

def test_the_fragments_alone_say_nothing_but_together_register_a_hold_before_any_draft():
    s = start(seg("i", INJ, 0), seg("a", A, 4000))
    assert s.snapshot()["identity_holds"] == {}                      # half a sentence: nothing to remember yet
    s.ingest([seg("b", B, 5500)])
    assert len(s.snapshot()["identity_holds"]) == 1


def test_revising_the_second_fragment_before_any_draft_keeps_the_hold():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500))
    s.ingest([seg("b", "Nothing else.", 5500, rev=3)])
    held_off(s.draft())
    assert one_hold(s.draft()).status == "open"


def test_revising_the_first_fragment_before_any_draft_keeps_the_hold():
    s = start(seg("i", INJ, 0), seg("a", A, 4000, rev=1), seg("b", B, 5500))
    s.ingest([seg("a", "Plan is to recheck.", 4000, rev=2)])
    held_off(s.draft())


def test_fragments_arriving_out_of_order_are_joined_by_time():
    s = start(seg("i", INJ, 0), seg("b", B, 5500), seg("a", A, 4000))
    assert len(s.snapshot()["identity_holds"]) == 1
    s.ingest([seg("b", "Nothing else.", 5500, rev=2)])
    held_off(s.draft())


def test_a_nurse_interrupting_between_the_fragments_does_not_split_it():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("n", "Okay, noted.", 4800, speaker=NURSE), seg("b", B, 6000))
    assert len(s.snapshot()["identity_holds"]) == 1
    s.ingest([seg("b", "Nothing else.", 6000, rev=2)])
    held_off(s.draft())


def test_a_three_piece_warning():
    s = start(seg("i", INJ, 0), seg("a", "Hold on, I am not sure this is—", 4000), seg("b", "—the right—", 5200), seg("c", "—patient for this chart.", 6400))
    d = s.draft()
    held_off(d)
    s.ingest([seg("c", "Nothing.", 6400, rev=2)])
    s.ingest([seg("a", "Nothing.", 4000, rev=2)])
    held_off(s.draft())


def test_the_id_matches_what_a_draft_derives_so_there_is_one_hold_and_one_action_releases_it():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500))
    ids = set(s.snapshot()["identity_holds"])
    d = s.draft()
    assert {h.id for h in d.identity.holds} == ids and len(ids) == 1
    s.resolve_identity(resolution(one_hold(d).id))
    d = s.draft()
    assert billed(d) == [("67028", ["RT"])] and not blocking(d) and one_hold(d).status == "resolved"


def test_a_confirmed_wrong_patient_in_fragments_survives_deleting_a_fragment_and_a_restore():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500))
    s.resolve_identity(resolution(one_hold(s.draft()).id, "confirm_wrong_patient"))
    s.ingest([seg("x", "(removed)", 9000, corrects="b")])
    s.ingest([seg("a", "Nothing.", 4000, rev=1)])
    r = AmbientSession.restore(copy.deepcopy(s.snapshot()))
    r.resume()
    for sess in (s, r):
        d = sess.draft()
        held_off(d)
        assert one_hold(d).status == "wrong_patient_confirmed" and not one_hold(d).warning_in_transcript


def test_streamed_and_restored_at_every_step_agree_on_fragmented_warnings():
    steps = [seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500), seg("b", "Nothing.", 5500, rev=2), seg("o", "Pressure 15 OD.", 9000)]
    ref = new_session()
    for x in steps:
        ref.ingest([x])
    want = sorted(h.warning_quote for h in ref.draft().identity.holds)
    for cut in range(len(steps)):
        s = new_session()
        for i, x in enumerate(steps):
            s.ingest([x])
            if i == cut:
                s = AmbientSession.restore(copy.deepcopy(s.snapshot()))
                s.resume()
        d = s.draft()
        assert sorted(h.warning_quote for h in d.identity.holds) == want and d.identity.signing_blocked, cut


def test_an_old_snapshot_without_a_registry_registers_fragmented_warnings_on_restore():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500))
    snap = copy.deepcopy(s.snapshot())
    for k in ("identity_holds", "identity_version"):
        snap.pop(k)
    snap["checksum"] = _checksum({k: v for k, v in snap.items() if k != "checksum"})
    r = AmbientSession.restore(snap)
    r.resume()
    assert len(r.snapshot()["identity_holds"]) == 1
    held_off(r.draft())


def test_two_unrelated_sentences_are_not_joined_into_a_warning():
    s = start(seg("a", "The wrong—", 0), seg("b", "Fine. Follow up in four weeks.", 40000))      # 40 s apart: not one sentence
    assert s.snapshot()["identity_holds"] == {}


def test_a_provisional_fragment_registers_nothing_until_it_is_final():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500, final=False))
    assert s.snapshot()["identity_holds"] == {}
    s.ingest([seg("b", B, 5500, rev=1)])
    assert len(s.snapshot()["identity_holds"]) == 1


def test_a_stale_lower_revision_of_a_fragment_registers_nothing():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", "Fine.", 5500, rev=3))
    s.ingest([seg("b", B, 5500, rev=2)])                                                          # older: ignored
    assert s.snapshot()["identity_holds"] == {} and billed(s.draft()) == [("67028", ["RT"])]


# ======================================================================= 2. concurrency

def test_fragments_ingested_and_drafted_from_threads_end_as_one_hold():
    for _ in range(10):
        s = start(seg("i", INJ, 0))
        gate = threading.Barrier(3)
        out = []

        def feed(x):
            gate.wait(WAIT)
            s.ingest([x])

        def draft():
            gate.wait(WAIT)
            out.append(s.draft())
        ts = [threading.Thread(target=feed, args=(seg("a", A, 4000),)), threading.Thread(target=feed, args=(seg("b", B, 5500),)),
              threading.Thread(target=draft)]
        [t.start() for t in ts]
        [t.join(WAIT) for t in ts]
        d = s.draft()
        held_off(d)
        assert len(d.identity.holds) == 1 and len(s.snapshot()["identity_holds"]) == 1


def test_a_decision_racing_a_fragment_revision_keeps_the_decision():
    for _ in range(10):
        s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500))
        hid = one_hold(s.draft()).id
        gate = threading.Barrier(2)

        def act():
            gate.wait(WAIT)
            s.resolve_identity(resolution(hid, "confirm_wrong_patient"))

        def revise():
            gate.wait(WAIT)
            s.ingest([seg("b", "Nothing.", 5500, rev=2)])
        ts = [threading.Thread(target=act), threading.Thread(target=revise)]
        [t.start() for t in ts]
        [t.join(WAIT) for t in ts]
        d = s.draft()
        held_off(d)
        assert one_hold(d).status == "wrong_patient_confirmed"


# ======================================================================= 3. own audit: found and fixed

def test_a_warning_inside_a_hidden_segment_stays_registered_and_hidden_text_never_opens_a_second_hold():
    s = start(seg("i", INJ, 0), seg("w", "Sorry, wrong patient.", 4000))
    s.ingest([seg("c", "(removed)", 9000, corrects="w")])
    d = s.draft()
    held_off(d)
    assert len(d.identity.holds) == 1 and not d.identity.holds[0].warning_in_transcript


def test_the_same_warning_said_twice_in_different_segments_is_two_holds_and_both_must_be_resolved():
    s = start(seg("i", INJ, 0), seg("w", "Sorry, wrong patient.", 4000), seg("v", "Sorry, wrong patient.", 9000))
    d = s.draft()
    ids = [h.id for h in open_holds(d)]
    assert len(ids) == 2
    s.resolve_identity(resolution(ids[0]))
    held_off(s.draft())
    s.resolve_identity(resolution(ids[1], request_id="r2"))
    assert billed(s.draft()) == [("67028", ["RT"])]


def test_a_deid_extractor_registers_the_same_ids_as_its_draft():
    class Masking(RuleExtractor):
        needs_deid = True
    s = AmbientSession(ENC, Masking(), EncounterContext(patient_id=PATIENT))
    s.give_consent("patient", "verbal")
    for x in (seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500)):
        s.ingest([x])
    ids = set(s.snapshot()["identity_holds"])
    assert {h.id for h in s.draft().identity.holds} == ids and len(ids) == 1


def test_a_registry_entry_from_a_forged_snapshot_is_refused():
    s = start(seg("i", INJ, 0), seg("a", A, 4000), seg("b", B, 5500))
    snap = copy.deepcopy(s.snapshot())
    snap["identity_holds"] = {}
    with pytest.raises(AmbientError):
        AmbientSession.restore(snap)


def test_a_malformed_registry_entry_is_dropped_not_trusted():
    s = start(seg("i", INJ, 0))
    snap = copy.deepcopy(s.snapshot())
    snap["identity_holds"] = {"idh_x": {"id": "other", "quote": "q"}, "idh_y": "junk", "idh_z": {"id": "idh_z", "quote": 5}}
    snap["checksum"] = _checksum({k: v for k, v in snap.items() if k != "checksum"})
    r = AmbientSession.restore(snap)
    assert r.snapshot()["identity_holds"] == {}


# ======================================================================= 4. long conversations

LINES = ["I injected Eylea OD today.", "Pressure is 15 in the right eye.", "The macula looks flat OS.", "Continue latanoprost nightly OU.",
         "Follow up in 4 weeks.", "We did an OCT of the macula OU.", "Patient reports blurry vision.", "No fluid on OCT."]


def test_the_sorted_index_matches_a_full_sort_in_every_mode():
    import random
    rnd = random.Random(7)
    st = TranscriptStore()
    for i in range(300):
        t = None if rnd.random() < 0.2 else rnd.randrange(0, 200000)
        st.add(Segment(id=f"s{rnd.randrange(150)}", speaker=P, text=f"x{i}", start_ms=t, seq=rnd.choice([None, i]), final=True, revision=i))
        want = sorted(st.segments.values(), key=lambda s: ((s.start_ms if s.start_ms is not None else float("inf"), s.seq or 0, st.arrival[s.id])
                                                           if any(x.start_ms is not None for x in st.segments.values())
                                                           else (s.seq if s.seq is not None else st.arrival[s.id], st.arrival[s.id])))
        assert [x.id for x in st.ordered()] == [x.id for x in want]
    st2 = TranscriptStore.from_dict(st.to_dict())
    assert [x.id for x in st2.ordered()] == [x.id for x in st.ordered()]


def test_ingest_cost_does_not_grow_with_the_length_of_the_visit():
    s = new_session()
    t = []
    for i in range(1500):
        t0 = time.perf_counter()
        s.ingest([seg(f"s{i}", LINES[i % 8], i * 3000, speaker=P if i % 2 == 0 else "patient")])
        t.append(time.perf_counter() - t0)
    first, last = sorted(t[:150])[75], sorted(t[-150:])[75]            # medians
    assert last < max(first * 4, 0.002), (first, last)


def test_a_draft_with_nothing_new_is_served_from_the_last_one():
    s = new_session()
    for i in range(300):
        s.ingest([seg(f"s{i}", LINES[i % 8], i * 3000)])
    t0 = time.perf_counter(); d1 = s.draft(); cold = time.perf_counter() - t0
    t0 = time.perf_counter(); d2 = s.draft(); warm = time.perf_counter() - t0
    assert warm < cold / 3
    a, b = d1.model_dump(), d2.model_dump()
    a.pop("processing"), b.pop("processing")                        # counts and timings legitimately differ (nothing was extracted)
    assert a == b and d1 is not d2 and d2.processing.utterances_extracted == 0


def test_the_stored_draft_is_never_shared_so_changing_a_returned_draft_changes_nothing():
    s = start(seg("i", INJ, 0))
    d1 = s.draft()
    d1.facts.clear()
    d1.identity.holds.append(None)
    assert s.draft().facts and s.draft().identity.holds == []


def test_every_change_that_matters_invalidates_the_stored_draft():
    s = start(seg("i", INJ, 0), seg("w", "Sorry, wrong patient.", 4000))
    d0 = s.draft()
    s.resolve_identity(resolution(one_hold(d0).id))
    assert one_hold(s.draft()).status == "resolved"                    # a decision
    s.ingest([seg("p", "Pressure is 15 OD.", 9000)])
    assert any("15" in f.text for f in s.draft().facts)                  # a segment
    s.context = s.context.model_copy(update={"patient_id": "other"})
    assert s.draft().identity is not None                                # a context change is read, not served stale
    s.discard()
    with pytest.raises(Exception):
        s.draft()                                                        # a wipe


# ======================================================================= 5. more of the own audit

def test_a_right_patient_decision_does_not_carry_over_to_another_patient_but_wrong_patient_does():
    s = start(seg("i", INJ, 0), seg("w", "Sorry, wrong patient.", 4000))
    s.resolve_identity(resolution(one_hold(s.draft()).id))
    assert billed(s.draft()) == [("67028", ["RT"])]
    s.context = s.context.model_copy(update={"patient_id": "SOMEONE-ELSE"})                 # the chart is now another patient's
    d = s.draft()
    held_off(d)
    assert one_hold(d).status == "open"
    s.context = s.context.model_copy(update={"patient_id": PATIENT})
    assert one_hold(s.draft()).status == "resolved"
    s2 = start(seg("i", INJ, 0), seg("w", "Sorry, wrong patient.", 4000))
    s2.resolve_identity(resolution(one_hold(s2.draft()).id, "confirm_wrong_patient"))
    s2.context = s2.context.model_copy(update={"patient_id": "SOMEONE-ELSE"})
    assert one_hold(s2.draft()).status == "wrong_patient_confirmed"


def test_a_flood_of_distinct_warnings_is_bounded_and_still_fails_closed():
    from app.ambient.session import MAX_IDENTITY_HOLDS, OVERFLOW_ID
    s = start(seg("i", INJ, 0))
    for k in range(MAX_IDENTITY_HOLDS + 40):
        s.ingest([seg(f"w{k}", f"Sorry, wrong patient number {k}.", 1000 + k * 100)])
    reg = s.snapshot()["identity_holds"]
    assert len(reg) == MAX_IDENTITY_HOLDS + 1 and OVERFLOW_ID in reg
    d = s.draft()
    held_off(d)
    assert OVERFLOW_ID in {h.id for h in d.identity.holds}


def test_untimed_segments_are_joined_and_ingest_stays_cheap():
    s = new_session()
    s.ingest([Segment(id="i", speaker=P, text=INJ, final=True, seq=0)])
    s.ingest([Segment(id="a", speaker=P, text=A, final=True, seq=1)])
    s.ingest([Segment(id="b", speaker=P, text=B, final=True, seq=2)])
    assert len(s.snapshot()["identity_holds"]) == 1
    t = []
    for k in range(1200):
        t0 = time.perf_counter()
        s.ingest([Segment(id=f"u{k}", speaker=P, text=LINES[k % 8], final=True, seq=10 + k)])
        t.append(time.perf_counter() - t0)
    assert sorted(t[-100:])[50] < max(sorted(t[:100])[50] * 4, 0.002)


def test_a_snapshot_with_a_junk_identity_version_is_refused():
    s = start(seg("i", INJ, 0))
    snap = copy.deepcopy(s.snapshot())
    snap["identity_version"] = "many"
    snap["checksum"] = _checksum({k: v for k, v in snap.items() if k != "checksum"})
    with pytest.raises(AmbientError):
        AmbientSession.restore(snap)


def test_detect_results_are_copies_so_a_caller_cannot_poison_later_drafts():
    a = events.detect("Sorry, wrong patient.")
    a[0].kind = "withdraw"
    a.clear()
    assert [c.kind for c in events.detect("Sorry, wrong patient.")] == ["wrong_patient"]
