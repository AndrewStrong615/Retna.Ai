"""Tests for the tenth review of PR 78 (2026-12-18): a wrong-patient hold is released ONLY by an explicit, attributed physician
action bound to this encounter, this patient and this hold (`AmbientSession.resolve_identity`). Spoken words, in any form, are
evidence shown to the physician and never release anything.

The service stays disabled and unmounted: the "authenticated" actor is what a future router builds from a verified login;
this module checks that the service refuses every resolution that is not exactly that. Synthetic data only; extraction is
simulated, so this shows mechanics, not clinical accuracy.
"""
import copy

import pytest
from pydantic import ValidationError

from app.ambient.contracts import Actor, EncounterContext, IdentityResolution, Segment
from app.ambient.privacy import AmbientError, ConsentError
from app.ambient.session import AmbientSession

from .test_review_regressions import claude_session
from .test_review_round3 import S, billed
from .test_review_round5 import INJ, blocking, meaning, scripted
from .test_review_round6 import INJ_FACT, dx, meds
from .test_review_round7 import P, oct_, rx
from .test_review_round8 import WRONG, held_off

from .identity_util import ENC, PATIENT, feed, new_session, open_holds, resolution, views


# ============================================================================== 1. spoken words never release

REPORTED = ["This is the right patient?", "Identity confirmed?", "This is the right patient?!", "It is the right patient.",
            "Yes, this is the right patient.", "I can't verify this is the right patient.", "Is this the right patient?",
            "Identity confirmed.", "This is the right patient!", "Yes, yes, it is definitely the right patient, I checked.",
            "The patient confirmed his name and date of birth.", "No wait, it is the right patient after all."]


@pytest.mark.parametrize("text", REPORTED)
def test_no_spoken_statement_releases_the_hold(text):
    for s in views([INJ, WRONG, text]):
        d = s.draft()
        held_off(d)
        assert d.identity.signing_blocked and len(open_holds(d)) >= 1


@pytest.mark.parametrize("speaker", ["physician", "nurse", "patient", "unknown", "technician"])
def test_no_speaker_releases_the_hold_by_speaking(speaker):
    s = feed(new_session(), [INJ, WRONG, (speaker, "It is the right patient.")])
    held_off(s.draft())


def test_a_spoken_affirmation_is_kept_as_evidence_next_to_the_hold():
    d = feed(new_session(), [INJ, WRONG, "Yes, it is the right patient."]).draft()
    (h,) = open_holds(d)
    assert any("right patient" in q for q in h.spoken_evidence) and "evidence" in h.explanation.lower()


def test_the_hold_names_what_it_holds_and_what_to_do():
    d = feed(new_session(), [INJ, WRONG]).draft()
    (h,) = d.identity.holds
    assert h.id and h.status == "open" and h.warning_quote and h.fact_ids and h.required_action == "resolve_identity"
    assert d.identity.signing_blocked and any(i.blocking for i in d.uncertainties)


# ============================================================================== 2. the explicit resolution action

def test_an_authorised_resolution_releases_the_held_statements():
    for s in views([INJ, WRONG, "It is the right patient."]):
        d = s.draft()
        out = s.resolve_identity(resolution(open_holds(d)[0].id))
        assert out["status"] == "released"
        d2 = s.draft()
        assert billed(d2) == [("67028", ["RT"])] and not blocking(d2) and not d2.identity.signing_blocked
        (h,) = d2.identity.holds
        assert h.status == "resolved" and h.resolved_by == "synthetic-dr-1" and h.resolution == "confirm_right_patient"


def test_resolution_releases_what_was_said_after_the_warning_too():
    s = feed(new_session(), [INJ, WRONG, oct_("fluid"), "Order an OCT of the left eye.", rx("latanoprost", "OD")])
    d = s.draft()
    assert billed(d) == [] and dx(d) == [] and meds(d) == [] and not d.scribe_result.orders
    s.resolve_identity(resolution(open_holds(d)[0].id))
    d = s.draft()
    assert billed(d) == [("67028", ["RT"])] and dx(d) == ["92134"] and len(meds(d)) == 1 and d.scribe_result.orders and not blocking(d)


def test_the_action_survives_restore_and_streaming():
    s = feed(new_session(), [INJ, WRONG], draft_each=True)
    s.resolve_identity(resolution(open_holds(s.draft())[0].id))
    r = AmbientSession.restore(copy.deepcopy(s.snapshot()))
    r.resume()
    d = r.draft()
    assert billed(d) == [("67028", ["RT"])] and not blocking(d) and d.identity.holds[0].status == "resolved"
    r.ingest([S(9, P, oct_("fluid"))])
    assert dx(r.draft()) == ["92134"]


def test_a_new_warning_after_a_resolution_is_a_new_open_hold():
    s = feed(new_session(), [INJ, WRONG])
    s.resolve_identity(resolution(open_holds(s.draft())[0].id))
    s.ingest([S(5, P, "Wait, this is another patient's chart.")])
    d = s.draft()
    held_off(d)
    assert len(open_holds(d)) == 1 and len(d.identity.holds) == 2


def test_resolving_one_hold_leaves_another_open():
    s = feed(new_session(), [INJ, WRONG, "Is this the right patient?"])
    d = s.draft()
    first = open_holds(d)
    assert len(first) == 2
    s.resolve_identity(resolution(first[0].id))
    held_off(s.draft())
    s.resolve_identity(resolution(first[1].id, request_id="req-2"))
    assert billed(s.draft()) == [("67028", ["RT"])]


def test_confirming_the_wrong_patient_keeps_everything_held_for_good():
    s = feed(new_session(), [INJ, WRONG])
    hid = open_holds(s.draft())[0].id
    assert s.resolve_identity(resolution(hid, "confirm_wrong_patient"))["status"] == "confirmed_wrong"
    d = s.draft()
    held_off(d)
    assert d.identity.signing_blocked and d.identity.holds[0].status == "wrong_patient_confirmed"
    with pytest.raises(AmbientError):
        s.resolve_identity(resolution(hid, "confirm_right_patient", request_id="req-2"))     # no reversing it here
    held_off(s.draft())


# ============================================================================== 3. every unauthorised attempt is refused

def _setup():
    s = feed(new_session(), [INJ, WRONG])
    return s, open_holds(s.draft())[0].id


@pytest.mark.parametrize("role", ["nurse", "front_desk", "biller", "admin", "technician", "unknown"])
def test_only_a_physician_can_resolve(role):
    s, hid = _setup()
    with pytest.raises(AmbientError) as e:
        s.resolve_identity(resolution(hid, resolved_by=Actor(user_id="u", role=role, auth_session_id="a")))
    assert e.value.kind == "not_authorized"
    held_off(s.draft())


def test_the_wrong_encounter_is_refused():
    s, hid = _setup()
    with pytest.raises(AmbientError):
        s.resolve_identity(resolution(hid, encounter_id="another-encounter"))
    held_off(s.draft())


def test_the_wrong_patient_id_is_refused():
    s, hid = _setup()
    with pytest.raises(AmbientError):
        s.resolve_identity(resolution(hid, patient_id="another-patient"))
    held_off(s.draft())


def test_a_session_not_bound_to_a_patient_cannot_be_resolved():
    s = AmbientSession(ENC)
    s.give_consent("patient", "verbal")
    feed(s, [INJ, WRONG])
    hid = open_holds(s.draft())[0].id
    with pytest.raises(AmbientError):
        s.resolve_identity(resolution(hid))
    held_off(s.draft())


def test_an_unknown_hold_is_refused():
    s, _ = _setup()
    with pytest.raises(AmbientError):
        s.resolve_identity(resolution("idh_does_not_exist"))
    held_off(s.draft())


def test_an_attestation_is_required():
    with pytest.raises(ValidationError):
        resolution("x", attest=False)
    with pytest.raises(ValidationError):
        resolution("x", resolved_by=Actor(user_id="", role="physician", auth_session_id="a"))
    with pytest.raises(ValidationError):
        resolution("x", resolved_by=Actor(user_id="u", role="physician", auth_session_id=""))


def test_a_resolution_for_words_that_changed_applies_only_to_the_old_hold():
    # Round 11: the old hold is kept apart from the transcript, so it can be resolved; the NEW warning is a new hold and stays open.
    s = AmbientSession(ENC, context=EncounterContext(patient_id=PATIENT))
    s.give_consent("patient", "verbal")
    s.ingest([S(0, P, INJ), Segment(id="w", speaker=P, text=WRONG, start_ms=4000, final=True, revision=1)])
    hid = open_holds(s.draft())[0].id
    s.ingest([Segment(id="w", speaker=P, text="Sorry, this is another patient's chart.", start_ms=4000, final=True, revision=2)])
    s.resolve_identity(resolution(hid))
    d = s.draft()
    held_off(d)                                                 # the replacement warning is still open
    assert sorted(h.status for h in d.identity.holds) == ["open", "resolved"] and [h.id for h in open_holds(d)] != [hid]


@pytest.mark.parametrize("state", ["discarded", "withdrawn"])
def test_a_closed_session_cannot_be_resolved(state):
    s, hid = _setup()
    s.discard() if state == "discarded" else s.withdraw_consent()
    with pytest.raises(ConsentError):
        s.resolve_identity(resolution(hid))


def test_resolving_is_idempotent_and_a_replay_changes_nothing():
    s, hid = _setup()
    a = s.resolve_identity(resolution(hid))
    b = s.resolve_identity(resolution(hid))                      # same request id
    assert a["status"] == "released" and b["status"] == "already_resolved"
    assert len(s.snapshot()["identity_resolutions"]) == 1
    c = s.resolve_identity(resolution(hid, request_id="req-9"))
    assert c["status"] == "already_resolved" and len(s.snapshot()["identity_resolutions"]) == 1


def test_an_edited_snapshot_cannot_add_a_resolution():
    s, hid = _setup()
    snap = copy.deepcopy(s.snapshot())
    snap["identity_resolutions"] = [{"hold_id": hid, "action": "confirm_right_patient", "user_id": "u", "role": "physician",
                                     "request_id": "forged", "at": "2026-12-18T00:00:00+00:00", "patient_id": PATIENT}]
    with pytest.raises(AmbientError):
        AmbientSession.restore(snap)                            # the checksum no longer matches


def test_a_snapshot_never_carries_a_resolution_that_was_not_made():
    s, _ = _setup()
    assert s.snapshot()["identity_resolutions"] == []


# ============================================================================== 4. nothing actionable while a hold is open

def test_nothing_actionable_leaves_the_draft_while_a_hold_is_open():
    texts = [INJ, WRONG, oct_("fluid"), "Order an OCT of the left eye.", rx("timolol", "OS", "0.5%", "twice daily"),
             "I injected Eylea OS today.", "Plan: continue current drops."]
    for s in views(texts):
        d = s.draft()
        assert billed(d) == [] and dx(d) == [] and meds(d) == [] and not d.scribe_result.orders and not d.scribe_result.billing.diagnostics
        assert d.problems is not None and d.identity.signing_blocked
        assert any(i.blocking for i in d.uncertainties)
        review = [r for r in d.scribe_result.review]
        assert any(getattr(r, "blocking", True) for r in review)


def test_the_plan_text_has_nothing_held():
    d = feed(new_session(), [INJ, WRONG, rx("latanoprost", "OD"), oct_("fluid")]).draft()
    plan = (d.scribe_result.findings.plan_text or "").lower()
    assert "latanoprost" not in plan and "injected" not in plan and "fluid" not in plan


def test_exam_findings_still_reach_the_note():
    d = feed(new_session(), [INJ, WRONG, "The cornea is clear in the right eye."]).draft()
    assert d.scribe_result.findings.cornea_od


def test_a_signing_flag_only_clears_when_every_hold_is_resolved():
    s = feed(new_session(), [INJ, WRONG, "Is this the right patient?"])
    ids = [h.id for h in open_holds(s.draft())]
    s.resolve_identity(resolution(ids[0]))
    assert s.draft().identity.signing_blocked
    s.resolve_identity(resolution(ids[1], request_id="r2"))
    assert not s.draft().identity.signing_blocked


# ============================================================================== 5. fragments, delayed segments, provider path

def test_fragmented_speech_cannot_release_and_the_action_still_can():
    s = new_session()
    t = 0
    for i, part in enumerate([INJ, WRONG, "It is the", "right patient."]):
        s.ingest([Segment(id=f"f{i}", speaker=P, text=part, start_ms=t, final=True)])
        t += 700
    d = s.draft()
    held_off(d)
    for h in open_holds(d):
        s.resolve_identity(resolution(h.id, request_id=f"r-{h.id}"))
    assert billed(s.draft()) == [("67028", ["RT"])]


def test_a_delayed_segment_is_held_and_released_by_the_action():
    s = new_session()
    s.ingest([S(0, P, INJ, t=0)])
    s.ingest([S(2, P, oct_("fluid"), t=9000)])
    s.ingest([S(1, P, WRONG, t=4000)])
    d = s.draft()
    assert billed(d) == [] and dx(d) == []
    s.resolve_identity(resolution(open_holds(d)[0].id))
    d = s.draft()
    assert billed(d) == [("67028", ["RT"])] and dx(d) == ["92134"]


def test_provider_path_spoken_release_is_ignored_and_the_action_releases():
    oct_fact = (oct_("fluid").rstrip("."), "imaging_interpretation", dict(structure="oct", value="fluid", eye="OD"))
    mapping = {INJ: [INJ_FACT], oct_("fluid"): [oct_fact]}
    s = claude_session(scripted(mapping), patient_id=PATIENT)
    s.encounter_id = ENC
    for i, t in enumerate([INJ, WRONG, oct_("fluid"), "It is the right patient."]):
        s.ingest([S(i, P, t)])
    d = s.draft()
    assert billed(d) == [] and dx(d) == [] and blocking(d)
    s.resolve_identity(resolution(open_holds(d)[0].id))
    d = s.draft()
    assert billed(d) == [("67028", ["RT"])] and dx(d) == ["92134"] and not blocking(d)


def test_both_extractors_produce_the_same_hold_ids():
    rules = feed(new_session(), [INJ, WRONG]).draft()
    prov = claude_session(scripted({INJ: [INJ_FACT]}), patient_id=PATIENT)
    prov.encounter_id = ENC
    for i, t in enumerate([INJ, WRONG]):
        prov.ingest([S(i, P, t)])
    assert [h.id for h in rules.identity.holds] == [h.id for h in prov.draft().identity.holds]


def test_the_same_transcript_gives_the_same_hold_ids_in_every_view():
    ids = [[h.id for h in s.draft().identity.holds] for s in views([INJ, WRONG])]
    assert ids[1] == ids[2] == ids[3] and all(i for i in ids)


# ============================================================================== 6. positive controls: ordinary visits are untouched

def test_a_visit_without_any_identity_words_has_no_holds():
    s = feed(new_session(), ["Right macula has drusen.", INJ, oct_("thinning"), rx("latanoprost", "OD"), "The patient tolerated it well."])
    d = s.draft()
    assert d.identity.holds == [] and not d.identity.signing_blocked
    assert billed(d) == [("67028", ["RT"])] and dx(d) == ["92134"] and len(meds(d)) == 1


def test_meaning_is_the_same_with_or_without_streaming_after_a_resolution():
    outs = []
    for s in views([INJ, WRONG, oct_("fluid")]):
        s.resolve_identity(resolution(open_holds(s.draft())[0].id))
        outs.append(meaning(s.draft()))
    assert outs[1] == outs[2] == outs[3]


# ============================================================================== 7. the contract

def test_the_resolution_contract_is_committed_and_matches_the_model():
    import json

    from app.ambient.__main__ import HERE
    on_disk = json.loads((HERE / "schema" / "identity-resolution-1.2.json").read_text())
    assert on_disk == json.loads(json.dumps(IdentityResolution.model_json_schema(), sort_keys=True))
    assert on_disk["properties"]["attest"]["const"] is True and set(on_disk["required"]) >= {"hold_id", "action", "resolved_by", "attest"}


def test_a_resolution_cannot_carry_extra_fields_such_as_a_transcript_supplied_actor():
    with pytest.raises(ValidationError):
        IdentityResolution(**{**resolution("x").model_dump(), "said_by_speaker": "physician"})


def test_the_session_never_logs_the_warning_words():
    s, hid = _setup()
    s.resolve_identity(resolution(hid))
    assert "wrong patient" not in repr(s.status()).lower() and "wrong patient" not in repr(s.snapshot()["identity_resolutions"]).lower()


def test_the_service_is_still_not_mounted():
    import app.main as m
    assert not any("ambient" in getattr(r, "path", "") for r in m.app.routes)
