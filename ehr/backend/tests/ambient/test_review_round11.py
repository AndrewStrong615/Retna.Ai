"""Tests for the eleventh review of PR 78 (2026-12-18): identity safety state is kept apart from the mutable transcript, and
identity decisions are versioned so a draft made before a decision can never be published after it.

(The reviewer's own test_identity_persistence.py did not arrive with the request; these tests are written from its description
and should be run next to it when it does.) Synthetic data only; the extraction is simulated, so this shows mechanics, not
clinical accuracy. The service stays disabled and unmounted.
"""
import copy
import threading

import pytest

from app.ambient.contracts import Segment
from app.ambient.extractors import RuleExtractor
from app.ambient.privacy import AmbientError
from app.ambient.session import AmbientSession
from app.ambient import rules

from .identity_util import ENC, PATIENT, new_session, open_holds, resolution
from .test_review_round3 import billed
from .test_review_round5 import INJ, blocking
from .test_review_round6 import dx
from .test_review_round7 import P, oct_
from .test_review_round8 import WRONG, held_off

WAIT = 10


def seg(id_, text, rev=None, t=0, final=True, corrects=None):
    return Segment(id=id_, speaker=P, text=text, start_ms=t, final=final, revision=rev, corrects=corrects)


def session_with(*segs, patient=PATIENT):
    s = new_session() if patient else None
    s.ingest(list(segs))
    return s


def state(d):
    return {h.id: h.status for h in d.identity.holds}


# ============================================================================== 1. the decision outlives the transcript

def test_replacing_the_warning_with_a_higher_revision_does_not_erase_an_open_hold():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    s.draft()
    s.ingest([seg("w", "The pressure is 15 in the right eye.", 2, 4000)])
    d = s.draft()
    held_off(d)
    assert d.identity.signing_blocked and [h.status for h in d.identity.holds].count("open") == 1
    assert any(h.warning_in_transcript is False for h in d.identity.holds)


def test_replacing_the_warning_before_any_draft_was_made_still_leaves_a_hold():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    s.ingest([seg("w", "The pressure is 15 in the right eye.", 2, 4000)])         # no draft in between
    held_off(s.draft())


def test_a_confirmed_wrong_patient_survives_a_revision_of_the_warning():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    hid = open_holds(s.draft())[0].id
    s.resolve_identity(resolution(hid, "confirm_wrong_patient"))
    s.ingest([seg("w", "Nothing to report.", 2, 4000)])
    d = s.draft()
    held_off(d)
    assert [h.status for h in d.identity.holds] == ["wrong_patient_confirmed"] and d.identity.signing_blocked


def test_a_confirmed_wrong_patient_survives_deletion_of_the_warning_segment():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    hid = open_holds(s.draft())[0].id
    s.resolve_identity(resolution(hid, "confirm_wrong_patient"))
    s.ingest([seg("del", "(removed)", 0, 5000, corrects="w")])                    # a segment that hides the warning
    held_off(s.draft())
    assert s.draft().identity.holds[0].status == "wrong_patient_confirmed"


def test_a_confirmed_wrong_patient_survives_regeneration_and_a_restore():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    s.resolve_identity(resolution(open_holds(s.draft())[0].id, "confirm_wrong_patient"))
    s.ingest([seg("w", "Nothing to report.", 2, 4000)])
    s.cache = {}                                                                    # regeneration from scratch
    r = AmbientSession.restore(copy.deepcopy(s.snapshot()))
    r.resume()
    for sess in (s, r):
        d = sess.draft()
        held_off(d)
        assert d.identity.holds[0].status == "wrong_patient_confirmed"
    with pytest.raises(AmbientError):
        r.resolve_identity(resolution(d.identity.holds[0].id, "confirm_right_patient", request_id="late"))


def test_a_resolved_hold_is_not_reopened_by_a_revision_and_a_new_warning_is_new():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    s.resolve_identity(resolution(open_holds(s.draft())[0].id))
    s.ingest([seg("w", "Nothing to report.", 2, 4000)])
    d = s.draft()
    assert billed(d) == [("67028", ["RT"])] and not blocking(d) and [h.status for h in d.identity.holds] == ["resolved"]
    s.ingest([seg("w", "Sorry, this is another patient's chart.", 3, 4000)])        # a different warning: a new, open hold
    d = s.draft()
    held_off(d)
    assert sorted(h.status for h in d.identity.holds) == ["open", "resolved"]


def test_the_same_words_sent_again_as_a_new_revision_stay_one_hold():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    s.draft()
    s.ingest([seg("w", WRONG, 2, 4000)])
    assert len(s.draft().identity.holds) == 1


def test_overlapping_revisions_arriving_out_of_order():
    s = session_with(seg("a", INJ, 0))
    s.ingest([seg("w", "Nothing to report.", 3, 4000)])
    s.ingest([seg("w", WRONG, 2, 4000)])                                           # stale: ignored, no hold
    assert billed(s.draft()) == [("67028", ["RT"])] and s.draft().identity.holds == []
    s2 = session_with(seg("a", INJ, 0))
    for rev, text in ((1, WRONG), (2, "Nothing to report."), (3, "Wait, wrong patient again.")):
        s2.ingest([seg("w", text, rev, 4000)])
    d = s2.draft()
    held_off(d)
    assert len(open_holds(d)) == 2                                                  # the first warning is still open, plus the new one


def test_a_provisional_warning_that_never_became_final_opens_nothing():
    s = session_with(seg("a", INJ, 0))
    s.ingest([seg("w", WRONG, None, 4000, final=False)])
    assert billed(s.draft()) == [("67028", ["RT"])]


def test_a_withdrawn_session_forgets_everything():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    s.draft()
    s.withdraw_consent()
    assert s.snapshot()["identity_holds"] == {} and s.snapshot()["identity_resolutions"] == []


# ============================================================================== 2. decisions are versioned

def test_every_decision_changes_the_identity_version_and_drafts_carry_it():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000), seg("x", "Is this the right patient?", 1, 8000))
    d0 = s.draft()
    a, b = [h.id for h in open_holds(d0)]
    s.resolve_identity(resolution(a))
    d1 = s.draft()
    s.resolve_identity(resolution(b, request_id="r2"))
    d2 = s.draft()
    assert d0.identity.version < d1.identity.version < d2.identity.version
    assert s.draft().identity.version == d2.identity.version                        # unchanged without a decision


def test_a_replay_does_not_change_the_version():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    hid = open_holds(s.draft())[0].id
    s.resolve_identity(resolution(hid))
    v = s.draft().identity.version
    s.resolve_identity(resolution(hid))
    assert s.draft().identity.version == v


def test_an_expected_version_that_is_out_of_date_is_refused():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000), seg("x", "Is this the right patient?", 1, 8000))
    d = s.draft()
    a, b = [h.id for h in open_holds(d)]
    s.resolve_identity(resolution(a, expected_version=d.identity.version))
    with pytest.raises(AmbientError) as e:
        s.resolve_identity(resolution(b, request_id="r2", expected_version=d.identity.version))     # read before the first action
    assert e.value.kind == "conflict" and e.value.retryable
    held_off(s.draft())
    s.resolve_identity(resolution(b, request_id="r3", expected_version=s.draft().identity.version))
    assert billed(s.draft()) == [("67028", ["RT"])]


def _hooked(on_extract):
    """A simulated extractor that runs `on_extract()` once, in the middle of extraction (no session lock is held there)."""
    done = []

    class Hooked(RuleExtractor):
        def extract_many(self, todo, all_utts, usage, should_stop=None):
            out = {}
            for u in todo:
                if not done and "pressure" in u.text.lower():
                    done.append(1)
                    on_extract()
                out[u.key] = rules.extract(u.speaker, u.text)
            return out
    return Hooked()


def test_a_draft_in_flight_when_a_decision_is_made_is_regenerated_not_returned_stale():
    box = {}
    ext = _hooked(lambda: box["s"].resolve_identity(resolution(box["hid"])))
    s = AmbientSession(ENC, ext, new_session().context)
    s.give_consent("patient", "verbal")
    s.ingest([seg("a", INJ, 0), seg("w", WRONG, 1, 4000)])
    box["s"], box["hid"] = s, open_holds(s.draft())[0].id                          # cache warm for the two sentences
    s.ingest([seg("p", "The pressure is 15 in the right eye.", 0, 9000)])           # the new utterance is extracted mid-draft
    d = s.draft()                                                                    # the action happens during this draft
    assert billed(d) == [("67028", ["RT"])] and not blocking(d) and d.identity.holds[0].status == "resolved"


def test_a_draft_in_flight_when_a_wrong_patient_is_confirmed_returns_the_confirmation():
    box = {}
    ext = _hooked(lambda: box["s"].resolve_identity(resolution(box["hid"], "confirm_wrong_patient")))
    s = AmbientSession(ENC, ext, new_session().context)
    s.give_consent("patient", "verbal")
    s.ingest([seg("a", INJ, 0), seg("w", WRONG, 1, 4000)])
    box["s"], box["hid"] = s, open_holds(s.draft())[0].id
    s.ingest([seg("p", "The pressure is 15 in the right eye.", 0, 9000)])
    d = s.draft()
    held_off(d)
    assert d.identity.holds[0].status == "wrong_patient_confirmed"


def test_a_draft_that_started_before_a_new_warning_is_not_published_without_it():
    box = {}
    ext = _hooked(lambda: box["s"].ingest([seg("z", "Sorry, wrong patient.", 0, 12000)]))
    s = AmbientSession(ENC, ext, new_session().context)
    s.give_consent("patient", "verbal")
    s.ingest([seg("a", INJ, 0)])
    box["s"] = s
    s.ingest([seg("p", "The pressure is 15 in the right eye.", 0, 9000)])
    held_off(s.draft())                                                              # the transcript revision check regenerates it


def test_simultaneous_physician_actions_end_in_one_safe_state():
    for round_ in range(15):
        s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
        hid = open_holds(s.draft())[0].id
        gate = threading.Barrier(2)
        errs = []

        def act(action, rid):
            gate.wait(WAIT)
            try:
                s.resolve_identity(resolution(hid, action, request_id=rid))
            except AmbientError as e:
                errs.append(e)
        ts = [threading.Thread(target=act, args=("confirm_right_patient", "ra")), threading.Thread(target=act, args=("confirm_wrong_patient", "rb"))]
        [t.start() for t in ts]
        [t.join(WAIT) for t in ts]
        d = s.draft()
        assert d.identity.holds[0].status == "wrong_patient_confirmed" and held_off(d) is None      # wrong always wins
        recs = s.snapshot()["identity_resolutions"]
        assert [r["action"] for r in recs].count("confirm_wrong_patient") == 1 and len(recs) <= 2


def test_simultaneous_identical_actions_are_recorded_once():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    hid = open_holds(s.draft())[0].id
    gate = threading.Barrier(4)

    def act():
        gate.wait(WAIT)
        s.resolve_identity(resolution(hid))
    ts = [threading.Thread(target=act) for _ in range(4)]
    [t.start() for t in ts]
    [t.join(WAIT) for t in ts]
    assert len(s.snapshot()["identity_resolutions"]) == 1 and billed(s.draft()) == [("67028", ["RT"])]


def test_decisions_on_two_holds_at_once_both_apply():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000), seg("x", "Is this the right patient?", 1, 8000))
    ids = [h.id for h in open_holds(s.draft())]
    gate = threading.Barrier(2)

    def act(i):
        gate.wait(WAIT)
        s.resolve_identity(resolution(ids[i], request_id=f"r{i}"))
    ts = [threading.Thread(target=act, args=(i,)) for i in range(2)]
    [t.start() for t in ts]
    [t.join(WAIT) for t in ts]
    d = s.draft()
    assert billed(d) == [("67028", ["RT"])] and not d.identity.signing_blocked


# ============================================================================== 3. restoration

def test_the_registry_and_version_survive_a_restore_and_cannot_be_forged():
    s = session_with(seg("a", INJ, 0), seg("w", WRONG, 1, 4000))
    s.draft()
    s.ingest([seg("w", "Nothing to report.", 2, 4000)])
    snap = copy.deepcopy(s.snapshot())
    assert len(snap["identity_holds"]) == 1 and snap["identity_version"] >= 1
    r = AmbientSession.restore(copy.deepcopy(snap))
    r.resume()
    held_off(r.draft())
    forged = copy.deepcopy(snap)
    forged["identity_holds"] = {}
    with pytest.raises(AmbientError):
        AmbientSession.restore(forged)                                               # the checksum no longer matches


def test_an_older_snapshot_without_the_identity_state_restores_without_inventing_holds():
    s = session_with(seg("a", INJ, 0))
    snap = copy.deepcopy(s.snapshot())
    for k in ("identity_holds", "identity_version", "identity_resolutions"):
        snap.pop(k)
    from app.ambient.session import _checksum
    snap["checksum"] = _checksum({k: v for k, v in snap.items() if k != "checksum"})
    r = AmbientSession.restore(snap)
    r.resume()
    assert billed(r.draft()) == [("67028", ["RT"])]


def test_streamed_and_restored_sessions_agree_after_a_revision():
    def run(restore):
        s = new_session()
        for i, sg in enumerate([seg("a", INJ, 0), seg("w", WRONG, 1, 4000), seg("w", "Nothing.", 2, 4000), seg("o", oct_("fluid"), 0, 9000)]):
            s.ingest([sg])
            s.draft()
            if restore and i == 1:
                s = AmbientSession.restore(copy.deepcopy(s.snapshot()))
                s.resume()
        return s.draft()
    a, b = run(False), run(True)
    held_off(a)
    held_off(b)
    assert dx(a) == dx(b) == [] and [h.status for h in a.identity.holds] == [h.status for h in b.identity.holds] == ["open"]
