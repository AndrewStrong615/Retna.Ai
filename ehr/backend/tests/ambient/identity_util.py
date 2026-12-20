"""Test helpers for the identity action (`AmbientSession.resolve_identity`): sessions bound to a synthetic patient, the same
transcript in the four usual views, and resolving every open hold the way a future authenticated router would."""
import copy

from app.ambient.contracts import Actor, EncounterContext, IdentityResolution
from app.ambient.session import AmbientSession

from .test_review_round3 import S
from .test_review_round5 import meaning

ENC, PATIENT = "synthetic-r10", "synthetic-patient-001"
DOCTOR = Actor(user_id="synthetic-dr-1", role="physician", auth_session_id="synthetic-auth-1")
P = "physician"


def new_session(**kw):
    s = AmbientSession(ENC, context=EncounterContext(patient_id=PATIENT, **kw))
    s.give_consent("patient", "verbal")
    return s


def feed(s, texts, restore_at=None, draft_each=False):
    for i, t in enumerate(texts):
        sp, tx = t if isinstance(t, tuple) else (P, t)
        s.ingest([S(i, sp, tx)])
        if draft_each:
            s.draft()
        if restore_at == i:
            s = AmbientSession.restore(copy.deepcopy(s.snapshot()))
            s.resume()
    return s


def resolution(hold, action="confirm_right_patient", **over):
    base = dict(hold_id=hold, action=action, encounter_id=ENC, patient_id=PATIENT, resolved_by=DOCTOR, request_id="req-1", attest=True)
    return IdentityResolution(**{**base, **over})


def open_holds(d):
    return [h for h in d.identity.holds if h.status == "open"]


def views(texts):
    """One segment, sentence segments, a stream, a restored stream."""
    one = new_session()
    one.ingest([S(0, P, " ".join(t if isinstance(t, str) else t[1] for t in texts))])
    return [one, feed(new_session(), texts), feed(new_session(), texts, draft_each=True),
            feed(new_session(), texts, restore_at=max(0, len(texts) - 2), draft_each=True)]


def resolve_all(s, action="confirm_right_patient"):
    """What the physician's identity action does for every open hold; returns the new draft."""
    d = s.draft()
    for h in open_holds(d):
        s.resolve_identity(resolution(h.id, action, request_id=f"req-{h.id}"))
    return s.draft()


def resolved(texts):
    return resolve_all(feed(new_session(), texts))


def every_view_resolved(texts, expected):
    """`expected(d)` holds in every view AFTER the physician's explicit action, and the views mean the same."""
    drafts = [resolve_all(s) for s in views(texts)]
    for d in drafts:
        expected(d)
    assert all(meaning(x) == meaning(drafts[0]) for x in drafts[1:])
    return drafts[0]
