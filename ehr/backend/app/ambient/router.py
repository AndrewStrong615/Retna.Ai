"""Optional HTTP interface (FastAPI router). NOT mounted in app/main.py: see INTEGRATION.md for the one-line change
and the authorization dependency the EHR must supply. Sessions here are in memory (one process); a production
integration keeps snapshots in encrypted storage instead.

Every route returns the recording status, so a client can always show whether the microphone is live.
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .contracts import INPUT_SCHEMA_VERSIONS, AmbientDraft, EncounterContext, Segment, TranscriptInput
from .extractors import default_extractor
from .privacy import AmbientError, ConsentError
from .session import AmbientSession, process


class StartBody(BaseModel):
    encounter_id: str = Field(min_length=1, max_length=128)
    consent_given_by: str
    consent_method: str
    context: EncounterContext = Field(default_factory=EncounterContext)


class SegmentsBody(BaseModel):
    schema_version: str = "1.0"
    segments: list[Segment] = Field(max_length=500)


def _no_auth():
    return {"sub": "anonymous"}


def make_router(auth=_no_auth, extractor_factory=default_extractor) -> APIRouter:
    r = APIRouter(prefix="/ambient", tags=["ambient"])
    sessions: dict[str, AmbientSession] = {}

    def get(sid: str) -> AmbientSession:
        s = sessions.get(sid)
        if s is None:
            raise HTTPException(404, "ambient session not found")
        return s

    def guard(fn):
        try:
            return fn()
        except ConsentError as exc:
            raise HTTPException(409, {"error": "consent", "message": str(exc)})
        except AmbientError as exc:
            raise HTTPException(503 if exc.retryable else 502, {"error": exc.kind, "message": str(exc), "retryable": exc.retryable})

    @r.post("/sessions")
    def start(body: StartBody, user=Depends(auth)):
        s = guard(lambda: AmbientSession(body.encounter_id, extractor_factory(), body.context))
        guard(lambda: s.give_consent(body.consent_given_by, body.consent_method))
        sid = uuid.uuid4().hex
        sessions[sid] = s
        return {"session_id": sid, **s.status()}

    @r.post("/sessions/{sid}/segments")
    def segments(sid: str, body: SegmentsBody, user=Depends(auth)):
        if body.schema_version not in INPUT_SCHEMA_VERSIONS:
            raise HTTPException(422, "schema_version must be 1.0 or 1.1")
        s = get(sid)
        counts = guard(lambda: s.ingest(body.segments))
        return {"counts": counts, **s.status()}

    for action in ("pause", "resume", "stop", "discard", "withdraw_consent"):
        def route(sid: str, user=Depends(auth), _a=action):
            s = get(sid)
            guard(getattr(s, _a))
            return s.status()
        r.add_api_route(f"/sessions/{{sid}}/{action.replace('_', '-')}", route, methods=["POST"], name=f"ambient_{action}")

    @r.get("/sessions/{sid}")
    def status(sid: str, user=Depends(auth)):
        return get(sid).status()

    @r.get("/sessions/{sid}/draft", response_model=AmbientDraft)
    def draft(sid: str, user=Depends(auth)):
        s = get(sid)
        return guard(s.draft)

    @r.post("/process", response_model=AmbientDraft)
    def offline(body: TranscriptInput, user=Depends(auth)):
        """One-shot: a complete transcript (the caller asserts consent was given for its recording)."""
        return guard(lambda: process(body, extractor_factory()))

    return r
