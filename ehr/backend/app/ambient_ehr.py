"""Ambient encounter sessions in the EHR (contract: docs/AMBIENT_EHR_API.md, `ambient-ehr/1.0`; migration 016).

The engine (app/ambient/, PR 78) turns a consented conversation into a draft. This module makes it an encounter workflow:

  consent + start -> segments -> pause / resume / stop | discard | withdraw-consent -> (identity resolution) -> finalize
  -> the EXISTING AI draft pipeline: notes(kind 'ai_draft') -> physician-draft (PR 76) -> /sign (value-bound review)

Rules this file keeps (each has a real-Postgres test in tests/test_ambient_ehr.py):
- OFF unless AMBIENT_ENABLED=1: every route is a plain 404 first (before authentication), so with the flag off nothing
  here can be reached or written. Production refuses the flag (config.problems()).
- Who: role provider, the encounter's own provider; clinic isolation by RLS (other clinics' rows are invisible -> 404).
  Patient, clinic and actor always come from the encounter and the verified login, never from the request body.
- State lives in Postgres, not in this process: the engine's session snapshot is stored ENCRYPTED (pgp_sym_encrypt with
  AMBIENT_SNAPSHOT_KEY) and restored for every request, so any process, after any restart, continues the same session.
  Identity holds are also mirrored into ambient_identity_holds (status only, forward-only, trigger-enforced), apart from
  the snapshot: a hold outlives revisions, reconnects, discards and expiry.
- Lock order is the one every encounter writer uses: the encounter row FOR UPDATE first, then the session row. So
  ingest, resolution, finalize, physician-draft saves, /process's write and /sign of one visit are serialized.
- Idempotent: start and finalize take a request_id; segments are idempotent by segment id/revision; repeating a
  lifecycle action that already took effect is a no-op. A transcript + identity state already finalized into the latest
  AI draft is never stored twice.
- Nothing autonomous: finalize only adds an AI draft (like /process). Findings, claims, prescriptions, orders, tasks and
  recalls are created only by /sign from what the physician submits. Signing is additionally guarded by a database trigger
  (identity holds, running recordings, discarded/withdrawn or outdated ambient drafts).
- Minimal retention: no audio; snapshots erased on discard / withdrawal / signing / expiry; an unsigned AI draft made
  from a discarded or withdrawn session is erased too (ambient_redact_draft). Transcript words never reach logs or audit.
"""
import collections
import datetime as dt
import json
import threading
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, charges, config, deid, drug_check, physician_drafts, scribe, treatments
from .ambient import extractors
from .ambient.contracts import INPUT_SCHEMA_VERSIONS, Actor, EncounterContext, IdentityResolution, Segment
from .ambient.privacy import AmbientError, ConsentError
from .ambient.session import AmbientSession
from .ambient.transcript import utterances
from .main import _plan_words, app, chart_lists, conn_for

API_VERSION = "1.0"
LIVE = ("recording", "paused", "stopped")
ENDED = ("discarded", "withdrawn", "closed")
MAX_SEGMENTS = 500


# ---------------------------------------------------------------------------------------------------------- plumbing

def _enabled():
    """Runs before anything else on every ambient route: with the flag off the feature does not exist (plain 404)."""
    if not config.ambient_enabled():
        raise HTTPException(404, "Not Found")


def _no_store(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/ambient/v1", tags=["ambient"], dependencies=[Depends(_enabled), Depends(_no_store)])
provider = auth.require_role("provider")


def _err(status, code, message, **extra):
    return HTTPException(status, jsonable_encoder({"code": code, "message": message, "retryable": False, **extra}))


def _guard(fn, state=None):
    """Engine errors -> structured HTTP errors. Messages are the engine's fixed phrases (never transcript words)."""
    try:
        return fn()
    except ConsentError as exc:
        raise _err(409, "consent", str(exc), state=state)
    except AmbientError as exc:
        raise HTTPException(503 if exc.retryable else 502, {"code": f"ambient_{exc.kind}", "message": str(exc),
                                                             "retryable": exc.retryable})


# A process-local cache of per-utterance extractions, keyed by session (never shared between sessions). Content-keyed, so a
# stale entry is never wrong, only unused; it only saves re-extracting unchanged speech. Losing it (restart) costs time only.
_CACHE: "collections.OrderedDict[str, dict]" = collections.OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_SESSIONS = 32


def _cache_for(sid) -> dict:
    with _CACHE_LOCK:
        c = _CACHE.pop(str(sid), None) or {}
        _CACHE[str(sid)] = c
        while len(_CACHE) > _CACHE_SESSIONS:
            _CACHE.popitem(last=False)
        return c


def _forget(sid):
    with _CACHE_LOCK:
        _CACHE.pop(str(sid), None)


# ---------------------------------------------------------------------------------------------------------- loading

def _encounter(conn, encounter_id, user, lock: bool):
    e = conn.execute(f"SELECT e.*, {deid.NAMES}, p.dob FROM encounters e "
                     "JOIN patients p USING (patient_id, clinic_id) WHERE encounter_id = %s"
                     + (" FOR UPDATE OF e" if lock else ""), (encounter_id,)).fetchone()
    if not e:
        raise _err(404, "encounter_not_found", "encounter not found")
    if str(e["provider_id"]) != user["sub"]:
        raise _err(403, "not_encounter_provider", "only the encounter's provider can use its ambient sessions")
    return e


def _open(e):
    if e["status"] not in ("queued", "in-progress"):
        raise _err(409, "encounter_signed", "this visit is signed or cancelled: its ambient sessions are closed")


def _session(conn, sid, user, lock: bool):
    """(encounter, session row). With lock: the encounter row FOR UPDATE first, then the session row (one lock order)."""
    row = conn.execute("SELECT * FROM ambient_sessions WHERE session_id = %s", (sid,)).fetchone()
    if not row:
        raise _err(404, "session_not_found", "ambient session not found")
    e = _encounter(conn, row["encounter_id"], user, lock)
    if lock:
        row = conn.execute("SELECT * FROM ambient_sessions WHERE session_id = %s FOR UPDATE", (sid,)).fetchone()
    return e, row


def _expired(row) -> bool:
    return row["snapshot"] is not None and row["expires_at"] <= dt.datetime.now(dt.timezone.utc)


def _need_live(row):
    if row["state"] not in LIVE:
        raise _err(409, "consent", f"not allowed: this ambient session has ended ({row['state']})", state=row["state"])
    if _expired(row):
        raise _err(410, "session_expired", "this ambient session passed its retention limit; its transcript is gone")


def _key() -> str:
    k = config.ambient_snapshot_key()
    if len(k) < 32:
        raise _err(503, "ambient_not_configured", "ambient sessions are not configured (AMBIENT_SNAPSHOT_KEY)")
    return k


def _context(conn, e) -> EncounterContext:
    """What the EHR already holds, built fresh from the database: technician values (compared, never overwritten), the
    physician's own edits of the latest working draft (kept as typed), the patient this encounter belongs to (identity
    resolutions must name it) and the name/DOB used to mask speech before any provider call."""
    f = conn.execute("SELECT va_sc_od, va_sc_os, va_cc_od, va_cc_os, iop_od, iop_os FROM clinical_findings "
                     "WHERE encounter_id = %s", (e["encounter_id"],)).fetchone() or {}
    baseline = {k: v for k, v in f.items() if v is not None}
    if e["chief_complaint"]:
        baseline["chief_complaint"] = deid.mask(e["chief_complaint"], e["first_name"], e["last_name"], e["dob"])
    typed = {}
    ai = _latest_ai(conn, e["encounter_id"])
    wd = _latest_working(conn, e["encounter_id"])
    if ai and wd and wd["source_draft_version"] == ai["version"]:
        before = (ai["content"].get("findings") or {})
        for k, v in (wd["content"].get("findings") or {}).items():
            if v not in (None, "") and v != before.get(k):        # an edit the physician made, not the AI's value
                typed[k] = str(v)
    return EncounterContext(baseline=baseline, physician_entered=typed, date_of_service=str(e["date_of_service"] or "") or None,
                            deid={"first_name": e["first_name"] or "", "last_name": e["last_name"] or "",
                                  "dob": e["dob"].isoformat() if e["dob"] else ""},
                            patient_id=str(e["patient_id"]))


def _latest_ai(conn, encounter_id):
    return conn.execute("SELECT version, transcript, content FROM notes WHERE encounter_id = %s AND kind = 'ai_draft' "
                        "ORDER BY version DESC LIMIT 1", (encounter_id,)).fetchone()


def _latest_working(conn, encounter_id):
    return physician_drafts._latest_rev(conn, encounter_id)


def _load(conn, row, e) -> AmbientSession:
    """Restore the engine session from its encrypted snapshot (checksum verified by the engine), exactly as stored."""
    blob = conn.execute("SELECT pgp_sym_decrypt(%s, %s) AS j", (row["snapshot"], _key())).fetchone()["j"]
    snap = json.loads(blob)
    s = _guard(lambda: AmbientSession.restore(snap, extractors.default_extractor()), row["state"])
    # restore() comes back paused and notes a "restored" event for a human-driven resume; here the database IS the session,
    # so it continues exactly in its stored state with its stored consent log.
    s.state, s.consent_log = snap["state"], list(snap["consent_log"])
    s.context = _context(conn, e)
    s.cache = _cache_for(row["session_id"])
    return s


def _save(conn, row, s: AmbientSession):
    r = conn.execute(
        "UPDATE ambient_sessions SET snapshot = pgp_sym_encrypt(%s, %s), state = %s, transcript_revision = %s, "
        "identity_version = %s, segments = %s, row_version = row_version + 1 WHERE session_id = %s AND row_version = %s "
        "RETURNING *",
        (json.dumps(s.snapshot(), default=str), _key(), s.state, s.store.revision, s.identity_version,
         len(s.store.segments), row["session_id"], row["row_version"])).fetchone()
    if not r:      # cannot happen under the row lock; kept as a fail-safe
        raise _err(409, "session_changed", "the ambient session changed meanwhile: retry", retryable=True)
    _sync_holds(conn, r, s)
    return r


def _sync_holds(conn, row, s: AmbientSession):
    """Mirror every hold the engine registered, and its status, into the database (forward-only by trigger)."""
    by_hold: dict[str, list[dict]] = {}
    for r in s.identity_resolutions:
        by_hold.setdefault(r["hold_id"], []).append(r)
    for hid in dict.fromkeys([*s.identity_holds, *by_hold]):
        rs = by_hold.get(hid, [])
        wrong = next((r for r in rs if r["action"] == "confirm_wrong_patient"), None)
        right = next((r for r in rs if r["action"] == "confirm_right_patient"), None)
        r = wrong or right
        status = "wrong_patient_confirmed" if wrong else "resolved" if right else "open"
        conn.execute(
            "INSERT INTO ambient_identity_holds (clinic_id, session_id, encounter_id, hold_id, status, resolved_by, resolved_at, "
            "auth_session_id, request_id) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (session_id, hold_id) DO UPDATE SET status = EXCLUDED.status, resolved_by = EXCLUDED.resolved_by, "
            "resolved_at = EXCLUDED.resolved_at, auth_session_id = EXCLUDED.auth_session_id, request_id = EXCLUDED.request_id "
            "WHERE ambient_identity_holds.status IS DISTINCT FROM EXCLUDED.status",
            (row["session_id"], row["encounter_id"], hid, status, r and r["user_id"], r and r["at"],
             r and r.get("auth_session_id"), r and r["request_id"]))


def _view(conn, row) -> dict:
    holds = conn.execute("SELECT hold_id, status FROM ambient_identity_holds WHERE session_id = %s ORDER BY created_at, hold_id",
                         (row["session_id"],)).fetchall()
    fin = conn.execute("SELECT note_version, transcript_revision, identity_version, created_at FROM ambient_finalizations "
                       "WHERE session_id = %s ORDER BY note_version", (row["session_id"],)).fetchall()
    live = row["state"] in LIVE
    return jsonable_encoder({
        "api_version": API_VERSION, "session_id": row["session_id"], "encounter_id": row["encounter_id"],
        "state": row["state"], "recording": row["state"] == "recording", "consented": row["state"] != "withdrawn",
        "consent": {"given_by": row["consent_given_by"], "method": row["consent_method"],
                    "recorded_by": row["consent_recorded_by"], "recorded_at": row["created_at"]},
        "segments": row["segments"], "transcript_revision": row["transcript_revision"],
        "rejected_segments": None, "row_version": row["row_version"],
        "identity": {"version": row["identity_version"],
                     "signing_blocked": any(h["status"] != "resolved" for h in holds) and (live or bool(fin)),
                     "holds": [{"hold_id": h["hold_id"], "status": h["status"]} for h in holds]},
        "finalized": [{"draft_version": f["note_version"], "transcript_revision": f["transcript_revision"],
                       "identity_version": f["identity_version"], "created_at": f["created_at"]} for f in fin],
        "provider": row["provider_kind"], "simulated": row["provider_kind"] == "simulated",
        "created_at": row["created_at"], "updated_at": row["updated_at"], "expires_at": row["expires_at"],
        "end_reason": row["end_reason"], "expired": _expired(row)})


def _with_rejected(view: dict, s: AmbientSession | None) -> dict:
    if s is not None:
        view["rejected_segments"] = s.rejected
    return view


def _event(conn, row, event, **detail):
    audit.event(conn, "AMBIENT", "ambient_sessions", row["session_id"], {"event": event, **detail})


# ---------------------------------------------------------------------------------------------------------- bodies

class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    given_by: Literal["patient", "guardian", "representative"]
    method: Literal["verbal", "written", "electronic"]


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    consent: Consent


class SegmentsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str = "1.2"
    segments: list[Segment] = Field(max_length=MAX_SEGMENTS)


class ActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID | None = None      # accepted for symmetry; lifecycle actions are idempotent by state


class ResolveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    hold_id: str = Field(min_length=1, max_length=64)
    action: Literal["confirm_right_patient", "confirm_wrong_patient"]
    attest: Literal[True]
    reason: str | None = Field(None, max_length=500)
    expected_identity_version: int | None = Field(None, ge=0)


class FinalizeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    expected_draft_version: int = Field(ge=0)             # latest AI draft the screen knows; 0 = none
    expected_working_revision: int | None = Field(None, ge=1)


# ---------------------------------------------------------------------------------------------------------- routes

@router.get("/capabilities")
def capabilities(user=Depends(provider)):
    ex = _guard(extractors.default_extractor)
    return {"api_version": API_VERSION, "enabled": True, "provider": ex.name, "simulated": ex.simulated, "draft_schema": "1.2",
            "segment_schema_versions": list(INPUT_SCHEMA_VERSIONS), "max_segments_per_request": MAX_SEGMENTS,
            "retention_hours": config.ambient_retention_hours()}


@router.post("/encounters/{encounter_id}/sessions", status_code=201)
def start(encounter_id: UUID, body: StartBody, response: Response, user=Depends(provider), conn=conn_for):
    e = _encounter(conn, encounter_id, user, lock=True)
    again = conn.execute("SELECT * FROM ambient_sessions WHERE encounter_id = %s AND request_id = %s",
                         (encounter_id, body.request_id)).fetchone()
    if again:
        if (again["consent_given_by"], again["consent_method"]) != (body.consent.given_by, body.consent.method):
            raise _err(409, "request_id_reused", "this request id was already used for a different start")
        response.status_code = 200
        return {**_view(conn, again), "replayed": True}
    _open(e)
    live = conn.execute("SELECT session_id FROM ambient_sessions WHERE encounter_id = %s AND state IN ('recording', 'paused')",
                        (encounter_id,)).fetchone()
    if live:
        raise _err(409, "active_session_exists", "this visit already has a running ambient session: resume it",
                   session_id=str(live["session_id"]))
    audit.read(conn, "patients", [e], "patient_id")        # name/DOB go into the masking context
    key = _key()
    s = _guard(lambda: AmbientSession(str(encounter_id), extractors.default_extractor(), _context(conn, e)))
    _guard(lambda: s.give_consent(body.consent.given_by, body.consent.method))
    row = conn.execute(
        "INSERT INTO ambient_sessions (clinic_id, encounter_id, patient_id, provider_id, state, consent_given_by, consent_method, "
        "consent_recorded_by, request_id, snapshot, provider_kind, expires_at) VALUES (current_clinic(), %s, %s, %s, 'recording', "
        "%s, %s, %s, %s, pgp_sym_encrypt(%s, %s), %s, now() + make_interval(hours => %s)) RETURNING *",
        (encounter_id, e["patient_id"], e["provider_id"], body.consent.given_by, body.consent.method, user["sub"],
         body.request_id, json.dumps(s.snapshot(), default=str), key, s.extractor.name,
         config.ambient_retention_hours())).fetchone()
    _event(conn, row, "consent_given", given_by=body.consent.given_by, method=body.consent.method)
    return {**_view(conn, row), "replayed": False}


@router.get("/encounters/{encounter_id}/sessions")
def list_sessions(encounter_id: UUID, user=Depends(provider), conn=conn_for):
    _encounter(conn, encounter_id, user, lock=False)
    rows = conn.execute("SELECT * FROM ambient_sessions WHERE encounter_id = %s ORDER BY created_at DESC",
                        (encounter_id,)).fetchall()
    return {"api_version": API_VERSION, "sessions": [_view(conn, r) for r in rows]}


@router.get("/sessions/{session_id}")
def get_session(session_id: UUID, user=Depends(provider), conn=conn_for):
    _, row = _session(conn, session_id, user, lock=False)
    return _view(conn, row)


@router.post("/sessions/{session_id}/segments")
def segments(session_id: UUID, body: SegmentsBody, user=Depends(provider), conn=conn_for):
    if body.schema_version not in INPUT_SCHEMA_VERSIONS:
        raise _err(422, "bad_schema_version", f"schema_version must be one of {', '.join(INPUT_SCHEMA_VERSIONS)}")
    e, row = _session(conn, session_id, user, lock=True)
    _open(e)
    _need_live(row)
    s = _load(conn, row, e)
    counts = _guard(lambda: s.ingest(body.segments), row["state"])
    row = _save(conn, row, s)
    return {"api_version": API_VERSION, "counts": counts, "session": _with_rejected(_view(conn, row), s)}


_TARGET = {"pause": "paused", "resume": "recording", "stop": "stopped"}


def _lifecycle(action: str):
    def route(session_id: UUID, body: ActionBody | None = None, user=Depends(provider), conn=conn_for):
        e, row = _session(conn, session_id, user, lock=True)
        if row["state"] == _TARGET[action]:
            return _view(conn, row)                            # already done (a retry): nothing changes
        _open(e)
        _need_live(row)
        s = _load(conn, row, e)
        _guard(getattr(s, action), row["state"])
        row = _save(conn, row, s)
        _event(conn, row, {"pause": "paused", "resume": "resumed", "stop": "stopped"}[action])
        return _with_rejected(_view(conn, row), s)
    route.__name__ = f"ambient_{action}"
    return route


for _a in ("pause", "resume", "stop"):
    router.add_api_route(f"/sessions/{{session_id}}/{_a}", _lifecycle(_a), methods=["POST"], name=f"ambient_{_a}")


def _end(conn, e, row, user, state: str):
    """Discard / withdrawal: erase the stored transcript now, keep the record, and erase any UNSIGNED AI draft made from it
    (it can never be signed: encounter_sign_ambient_guard). Identity hold rows stay (they hold no words)."""
    row = conn.execute("UPDATE ambient_sessions SET state = %s, snapshot = NULL, row_version = row_version + 1, "
                       "ended_at = coalesce(ended_at, now()), end_reason = %s WHERE session_id = %s RETURNING *",
                       (state, state, row["session_id"])).fetchone()
    _forget(row["session_id"])
    _event(conn, row, "discarded" if state == "discarded" else "consent_withdrawn", drafts_erased=_erase_drafts(conn, e, row, state))
    return row


def _erase_drafts(conn, e, row, state: str) -> int:
    erased = 0
    if e["status"] in ("queued", "in-progress", "cancelled"):
        empty = scribe.ScribeResult(findings=scribe.Exam(), billing=scribe.Billing(
            visit_code=scribe.Code(code="", description="", modifiers=[]), procedures=[], diagnostics=[], icd10_codes=[],
            ncci_flags=[])).model_dump()
        for f in conn.execute("SELECT note_version FROM ambient_finalizations WHERE session_id = %s",
                              (row["session_id"],)).fetchall():
            content = {**empty, "redacted": True, "source": "ambient", "redacted_reason": state, "problems": [], "alerts": []}
            if conn.execute("SELECT ambient_redact_draft(%s, %s, %s) AS ok",
                            (row["encounter_id"], f["note_version"], Jsonb(content))).fetchone()["ok"]:
                erased += 1
    return erased


@router.post("/sessions/{session_id}/discard")
def discard(session_id: UUID, body: ActionBody | None = None, user=Depends(provider), conn=conn_for):
    e, row = _session(conn, session_id, user, lock=True)
    if row["state"] in ENDED:
        return _view(conn, row)                                # already ended: nothing changes
    return _view(conn, _end(conn, e, row, user, "discarded"))


@router.post("/sessions/{session_id}/withdraw-consent")
def withdraw(session_id: UUID, body: ActionBody | None = None, user=Depends(provider), conn=conn_for):
    e, row = _session(conn, session_id, user, lock=True)
    if row["state"] == "withdrawn":
        return _view(conn, row)
    if row["state"] == "closed" and e["status"] not in ("signed", "billed"):   # cancelled or expired, never signed: its draft goes too
        erased = _erase_drafts(conn, e, row, "withdrawn")
        _event(conn, row, "consent_withdrawn_after_close", end_reason=row["end_reason"], drafts_erased=erased)
        return {**_view(conn, row), "note_changed": erased > 0}
    if row["state"] == "closed":
        # signed: the transcript is already gone; a signed note is a legal record and is not changed here
        _event(conn, row, "consent_withdrawn_after_close", end_reason=row["end_reason"])
        return {**_view(conn, row), "note_changed": False}
    return _view(conn, _end(conn, e, row, user, "withdrawn"))


@router.get("/sessions/{session_id}/draft")
def preview(session_id: UUID, user=Depends(provider), conn=conn_for):
    e, row = _session(conn, session_id, user, lock=False)
    _need_live(row)
    audit.read(conn, "patients", [e], "patient_id")
    audit.read(conn, "ambient_sessions", [row], "session_id")
    s = _load(conn, row, e)
    d = _guard(s.draft, row["state"])
    return {"api_version": API_VERSION, "session_id": str(row["session_id"]), "row_version": row["row_version"],
            "stored": False, "draft": d.model_dump(mode="json")}


@router.post("/sessions/{session_id}/identity-resolutions")
def resolve(session_id: UUID, body: ResolveBody, user=Depends(provider), conn=conn_for):
    e, row = _session(conn, session_id, user, lock=True)
    _open(e)
    _need_live(row)
    audit.read(conn, "patients", [e], "patient_id")
    s = _load(conn, row, e)
    rid = str(body.request_id)
    prior = next((r for r in s.identity_resolutions if r["request_id"] == rid), None)
    if prior and (prior["hold_id"], prior["action"]) != (body.hold_id, body.action):
        raise _err(409, "request_id_reused", "this request id was already used for a different identity decision")
    res = IdentityResolution(
        hold_id=body.hold_id, action=body.action, encounter_id=str(e["encounter_id"]), patient_id=str(e["patient_id"]),
        resolved_by=Actor(user_id=user["sub"], role="physician", auth_session_id=str(user.get("sid") or user["sub"])),
        request_id=rid, attest=True, reason=body.reason, expected_version=body.expected_identity_version)
    try:
        out = s.resolve_identity(res)
    except ConsentError as exc:
        raise _err(409, "consent", str(exc), state=row["state"])
    except AmbientError as exc:
        if exc.kind == "conflict":
            raise _err(409, "identity_conflict", str(exc), retryable=True, identity_version=s.identity_version)
        if exc.kind in ("bad_input", "not_authorized"):
            raise _err(422, "identity_refused", str(exc))
        raise HTTPException(503 if exc.retryable else 502, {"code": f"ambient_{exc.kind}", "message": str(exc),
                                                             "retryable": exc.retryable})
    row = _save(conn, row, s)
    if out["status"] != "already_resolved":
        _event(conn, row, "identity_resolved", hold_id=out["hold_id"], action=body.action)
    return {"api_version": API_VERSION, "result": out["status"], "hold_id": out["hold_id"],
            "session": _with_rejected(_view(conn, row), s)}


def _render(s: AmbientSession) -> str:
    """The dictation stored with the AI draft: the transcript as the draft read it, one speaker-labelled utterance per line
    (the same joining as the engine, so evidence quotes are found in it at /sign)."""
    segs, _ = s.store.usable()
    return "\n".join(f"{u.speaker.capitalize()}: {u.text}" for u in utterances(segs))


def _review_items(d) -> list[dict]:
    """The engine's blocking issues, carried with the AI draft into the value-bound review (review_protocol.carried)."""
    held = {fid for h in d.identity.holds if h.status != "resolved" for fid in h.fact_ids}
    items, seen = [], set()
    for h in d.identity.holds:
        if h.status != "resolved":
            items.append({"item_id": f"ambient:identity:{h.id}", "kind": "identity", "field": None, "confirmable": False,
                          "message": ("Patient identity confirmed WRONG for part of this conversation: this draft cannot be "
                                      "signed" if h.status == "wrong_patient_confirmed" else
                                      "Patient identity was questioned during the conversation: resolve the identity hold, "
                                      "then finalize again"),
                          "content": {"hold_id": h.id, "status": h.status}})
    for issue in [*d.uncertainties, *d.contradictions, *d.omissions, *d.attribution, *d.physician_entered_kept]:
        iid = f"ambient:{issue.id}"
        if not issue.blocking or iid in seen:
            continue
        seen.add(iid)
        items.append({"item_id": iid, "kind": issue.kind, "field": issue.field, "message": issue.message,
                      "confirmable": not (set(issue.fact_ids) & held),
                      "content": {"fact_ids": sorted(issue.fact_ids), "field": issue.field, "message": issue.message}})
    return items


@router.post("/sessions/{session_id}/finalize", status_code=201)
def finalize(session_id: UUID, body: FinalizeBody, response: Response, user=Depends(provider), conn=conn_for):
    """The session's draft becomes the visit's next AI draft (same shape and table as /process). Everything happens
    under the encounter lock, so it is serialized with saves, /process and /sign: whichever commits first decides."""
    e, row = _session(conn, session_id, user, lock=True)
    rid = body.request_id
    again = conn.execute("SELECT * FROM ambient_finalizations WHERE session_id = %s AND request_id = %s",
                         (session_id, rid)).fetchone()
    if again:
        return _stored(conn, e, row, again, response)
    _open(e)
    _need_live(row)
    ai = _latest_ai(conn, e["encounter_id"])
    have = ai["version"] if ai else 0
    if body.expected_draft_version != have:
        raise _err(409, "draft_version_changed", "the visit's AI draft changed since this screen loaded it: reload",
                   latest_draft_version=have, your_draft_version=body.expected_draft_version)
    wd = _latest_working(conn, e["encounter_id"])
    live_rev = wd["revision"] if wd and ai and wd["source_draft_version"] == ai["version"] else None
    if body.expected_working_revision != live_rev:
        raise _err(409, "working_draft_exists", "the physician's saved edits on the current draft were not named: reload "
                   "them first (they are never pushed aside silently)", current_revision=live_rev,
                   your_revision=body.expected_working_revision)
    audit.read(conn, "patients", [e], "patient_id")
    s = _load(conn, row, e)
    t0 = time.perf_counter()
    d = _guard(s.draft, row["state"])
    ms = round((time.perf_counter() - t0) * 1000)
    if d.processing.utterances == 0:
        raise _err(422, "nothing_to_finalize", "this session has no final speech yet")
    if (s.identity_version, s.store.revision) != (row["identity_version"], row["transcript_revision"]) or \
            s.identity_holds.keys() != set(h["hold_id"] for h in conn.execute(
                "SELECT hold_id FROM ambient_identity_holds WHERE session_id = %s", (session_id,)).fetchall()):
        row = _save(conn, row, s)                              # the draft registered a hold: store it before anything else
    same = conn.execute("SELECT * FROM ambient_finalizations WHERE session_id = %s AND transcript_revision = %s AND "
                        "identity_version = %s AND note_version = %s", (session_id, s.store.revision, s.identity_version,
                                                                         have)).fetchone()
    if same:                                                   # this exact state is already the latest AI draft
        return _stored(conn, e, row, same, response)
    result = d.scribe_result
    lists = chart_lists(conn, e["patient_id"], active_only=True)
    said = deid.mask(_render(s), e["first_name"], e["last_name"], e["dob"])
    out = {**result.model_dump(), "problems": scribe.check(result.billing, e["date_of_service"]) + treatments.billed_twice(result.billing.procedures),
           "drugs_heard": treatments.heard(said), "drug_quotes": treatments.drug_quotes(said),
           "alerts": drug_check.visit(lists, said, result.medications, result.billing.procedures, None, result.billing.icd10_codes, _plan_words(result.findings), e["dob"], e["date_of_service"]),
           "total_charges": scribe.total_charges(result.billing, charges.prices(conn, e["date_of_service"])),
           "model": s.extractor.model, "served_by": s.extractor.name, "simulated": s.extractor.simulated,
           "prompt_version": s.extractor.prompt_version, "structuring_ms": ms, "source": "ambient",
           "ambient": {"session_id": str(session_id), "transcript_revision": s.store.revision,
                       "identity_version": s.identity_version, "transcript_digest": d.processing.transcript_digest,
                       "review_items": _review_items(d), "draft": d.model_dump(mode="json")}}
    version = conn.execute("SELECT max(version) AS v FROM notes WHERE encounter_id = %s", (e["encounter_id"],)).fetchone()["v"] or 0      # also above a note that was moved to another visit
    version += 1
    conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content, model, created_by) "
                 "VALUES (current_clinic(), %s, %s, 'ai_draft', %s, %s, %s, %s)",
                 (e["encounter_id"], version, _render(s), Jsonb(jsonable_encoder(out)), s.extractor.model, user["sub"]))
    fin = conn.execute(
        "INSERT INTO ambient_finalizations (clinic_id, encounter_id, note_version, session_id, request_id, transcript_revision, "
        "identity_version, transcript_digest, created_by) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (e["encounter_id"], version, session_id, rid, s.store.revision, s.identity_version,
         d.processing.transcript_digest, user["sub"])).fetchone()
    _event(conn, row, "finalized", draft_version=version, blocking_items=len(out["ambient"]["review_items"]),
           signing_blocked=d.identity.signing_blocked)
    return {**jsonable_encoder(out), "provisional": False, "draft_version": version, "replayed": False,
            "session": _with_rejected(_view(conn, row), s), "finalized_at": fin["created_at"].isoformat()}


def _stored(conn, e, row, fin, response):
    """A finalize retried (same request id) or already done for this exact state: the draft it stored, nothing new."""
    note = conn.execute("SELECT content FROM notes WHERE encounter_id = %s AND version = %s",
                        (fin["encounter_id"], fin["note_version"])).fetchone()
    audit.read(conn, "patients", [e], "patient_id")
    response.status_code = 200
    return {**note["content"], "provisional": False, "draft_version": fin["note_version"], "replayed": True,
            "session": _view(conn, row), "finalized_at": fin["created_at"].isoformat()}


app.include_router(router)
