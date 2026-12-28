"""Physician working drafts (migration 015): save the physician's edits to an AI draft and resume them later.

  GET /encounters/{id}/physician-draft   the latest working revision (or none) + server-computed review state
  PUT /encounters/{id}/physician-draft   save a new revision, only if `expected_revision` is still the latest

Both: provider of the encounter only. A working draft is NOT a note: saving writes no finding, claim, prescription,
order or task, and cannot sign. /sign (main.py) is the only way to finalize, and it checks `working_revision`.

Locking (one order everywhere): the encounter row FOR UPDATE first, then notes / drafts. /sign and /process take the
same lock, so a save, a new AI draft and a signature are always serialized; whichever commits first decides and the
others see its result (409). Full contract and examples: docs/PHYSICIAN_DRAFT_API.md.
"""
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, deid, drug_check, review_protocol, same_again, scribe, told as told_mod, unchanged
from .main import app, conn_for
from .treatments import Detail

DECISIONS = Literal["confirm", "correct", "remove"]


class DraftContent(BaseModel):
    """The editable note. Same models as /sign, so what is saved is what could be signed; nothing else is accepted."""
    model_config = ConfigDict(extra="forbid")
    findings: scribe.Exam
    billing: scribe.Billing
    orders: list[scribe.Order] = []
    medications: list[scribe.MedDraft] = []
    follow_up: str | None = Field(None, max_length=500)
    fulfilled_recalls: list[UUID] = Field([], max_length=20)
    treatments: list[Detail] | None = Field(None, max_length=40)
    told: list[told_mod.Sentence] = Field([], max_length=told_mod.MOST)      # sentences pressed at the visit assistant (told.py): their rows need no dictated words


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(max_length=120)    # an item_id from `review.items`, e.g. "uncertain:lens_os"
    decision: DECISIONS
    fingerprint: str = Field(max_length=32)  # the item's `fingerprint` the physician saw: the value they decided about


class DraftSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_draft_version: int = Field(ge=1)      # the AI draft the physician edited
    expected_revision: int = Field(ge=0)         # the working revision they started from; 0 = first save
    request_id: UUID                             # new per save attempt, reused on a retry of the SAME attempt
    content: DraftContent
    review_decisions: list[Decision] = Field([], max_length=200)


def _err(status, code, message, **extra):
    return HTTPException(status, jsonable_encoder({"code": code, "message": message, **extra}))


def _public(row) -> dict:
    return {"revision": row["revision"], "source_draft_version": row["source_draft_version"],
            "content": row["content"], "review_decisions": row["review_decisions"],
            "updated_at": row["created_at"], "updated_by": row["created_by"],
            "request_id": row["request_id"]}   # so that a window recognises its own save when the answer got lost


def _lock(conn, encounter_id, user, lock):
    e = conn.execute(f"SELECT e.*, {deid.NAMES}, p.dob FROM encounters e "
                     "JOIN patients p USING (patient_id, clinic_id) WHERE encounter_id = %s"
                     + (" FOR UPDATE OF e" if lock else ""), (encounter_id,)).fetchone()
    if not e:
        raise _err(404, "encounter_not_found", "encounter not found")
    if str(e["provider_id"]) != user["sub"]:
        raise _err(403, "not_encounter_provider", "only the encounter's provider can use its working draft")
    return e


def _latest_ai(conn, encounter_id):
    return conn.execute("SELECT version, transcript, content, created_at FROM notes WHERE encounter_id = %s AND kind = 'ai_draft' "
                        "ORDER BY version DESC LIMIT 1", (encounter_id,)).fetchone()


def _latest_rev(conn, encounter_id):
    """The newest working copy. One made of words that belong to another patient's visit (kind 'moved', wrong_chart.py) counts as never made."""
    return conn.execute("SELECT * FROM physician_drafts d WHERE encounter_id = %s AND NOT EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = d.encounter_id "
                        "AND n.version = d.source_draft_version AND n.kind = 'moved') ORDER BY revision DESC LIMIT 1",
                        (encounter_id,)).fetchone()


def _next_rev(conn, encounter_id) -> int:
    """Numbers go on over working copies that count no more, so that a number never means two things."""
    return conn.execute("SELECT coalesce(max(revision), 0) + 1 AS r FROM physician_drafts WHERE encounter_id = %s", (encounter_id,)).fetchone()["r"]


def review_state(conn, e, ai_row, content: dict, decisions: list[dict], working_revision: int | None = None) -> dict:
    """The server's own review of a saved draft: which items exist now, which decisions still hold. Same function
    as /sign (review_protocol.evaluate): a decision counts only while its item still exists AND the server's current
    fingerprint for it equals the one the physician confirmed. The client's word that "everything is resolved" is
    never an input. The clinical rules themselves stay in signing.py / scribe_review.py."""
    from .main import _plan_words, chart_lists
    ai = scribe.ScribeResult(**{k: ai_row["content"][k] for k in scribe.ScribeResult.model_fields if k in ai_row["content"]})
    masked = deid.mask(ai_row["transcript"], *deid.names_then(conn, e["patient_id"], ai_row["created_at"], e["encounter_id"]))
    on_file = conn.execute("SELECT * FROM clinical_findings WHERE encounter_id = %s", (e["encounter_id"],)).fetchone() or {}
    c = DraftContent(**content)
    lists = chart_lists(conn, e["patient_id"], active_only=True)
    alerts = drug_check.visit(lists, told_mod.said(masked, ai_row["content"].get("told"), c.told), c.medications, c.billing.procedures, c.treatments, c.billing.icd10_codes, _plan_words(c.findings), e["dob"], e["date_of_service"])
    rv = review_protocol.evaluate(
        encounter_id=e["encounter_id"], source_version=ai_row["version"], working_revision=working_revision, ai=ai,
        masked=masked, on_file=on_file, findings=c.findings, billing=c.billing, orders=c.orders,
        medications=c.medications, follow_up=c.follow_up, stops=alerts,
        acks=[(d["item_id"], d["fingerprint"]) for d in decisions if d["decision"] in ("confirm", "correct")],
        carried=review_protocol.carried(ai_row["content"]), on_list=lists["medications"], last=unchanged.on_file(conn, e, masked), again=same_again.on_file(conn, e, masked, c.findings), told=told_mod.of(ai_row["content"].get("told"), c))
    present = {i["item_id"] for i in rv["items"]}
    out = []
    for d in decisions:
        ok = d["item_id"] in rv["accepted"] if d["decision"] != "remove" else d["item_id"] not in present
        out.append({**d, "status": "resolved" if ok else "reopened"})
    resolved = {d["item_id"] for d in out if d["status"] == "resolved"}
    return {"decisions": out, "items": rv["items"], "unchanged": rv["unchanged"],
            "open_items": [i for i in rv["open"] if i["item_id"] not in resolved],
            "assessment_missing": any(i["item_id"] == "required:assessment_text" for i in rv["items"])}


def _body(conn, e, ai_row, row) -> dict:
    state = review_state(conn, e, ai_row, row["content"], row["review_decisions"], row["revision"]) if row else None
    return {"encounter_id": str(e["encounter_id"]), "encounter_status": e["status"],
            "latest_source_draft_version": ai_row["version"] if ai_row else None,
            "working": _public(row) if row else None,
            "stale_source": bool(row and ai_row and row["source_draft_version"] != ai_row["version"]),
            "review": state}


@app.get("/encounters/{encounter_id}/physician-draft")
def get_draft(encounter_id: UUID, response: Response, user=Depends(auth.require_role("provider")), conn=conn_for):
    response.headers["Cache-Control"] = "private, no-store"
    e = _lock(conn, encounter_id, user, lock=False)
    audit.read(conn, "patients", [e], "patient_id")   # the name/DOB are read to mask the dictation
    ai = _latest_ai(conn, encounter_id)
    row = _latest_rev(conn, encounter_id)
    if row:
        audit.read(conn, "physician_drafts", [row], "draft_id")
    return _body(conn, e, ai, row)


@app.put("/encounters/{encounter_id}/physician-draft")
def put_draft(encounter_id: UUID, body: DraftSave, response: Response, user=Depends(auth.require_role("provider")),
              conn=conn_for):
    response.headers["Cache-Control"] = "private, no-store"
    e = _lock(conn, encounter_id, user, lock=True)       # from here nothing can sign, regenerate or save in between
    if e["status"] in ("signed", "billed"):
        raise _err(409, "already_signed", "this visit is signed: its working draft can no longer change")
    if e["status"] == "cancelled":
        raise _err(409, "visit_cancelled", "this visit was cancelled: its working draft can no longer change")
    ai = _latest_ai(conn, encounter_id)
    if not ai:
        raise _err(404, "no_ai_draft", "there is no AI draft for this visit: structure the dictation first")
    content = body.content.model_dump(mode="json")
    latest = _latest_rev(conn, encounter_id)
    # A retry of a save whose answer was lost: same request id -> the revision it already created, nothing new.
    again = conn.execute("SELECT * FROM physician_drafts WHERE encounter_id = %s AND request_id = %s",
                         (encounter_id, body.request_id)).fetchone()
    if again:
        # the revision it was saved on: the one before it that still counts (_latest_rev)
        before = conn.execute("SELECT coalesce(max(revision), 0) AS r FROM physician_drafts d WHERE encounter_id = %s AND revision < %s AND NOT EXISTS (SELECT 1 FROM notes n "
                              "WHERE n.encounter_id = d.encounter_id AND n.version = d.source_draft_version AND n.kind = 'moved')", (encounter_id, again["revision"])).fetchone()["r"]
        if before != body.expected_revision or again["content"] != content:
            raise _err(409, "request_id_reused", "this request id was already used for a different save")
        audit.read(conn, "patients", [e], "patient_id")
        return {**_body(conn, e, ai, again), "replayed": True}
    if body.source_draft_version != ai["version"]:
        raise _err(409, "source_draft_changed", "a newer AI draft exists: review it before saving edits",
                   latest_source_draft_version=ai["version"], your_source_draft_version=body.source_draft_version,
                   working=_public(latest) if latest else None)
    have = latest["revision"] if latest else 0
    if body.expected_revision != have:
        raise _err(409, "revision_conflict", "the working draft changed since you opened it: nothing was saved",
                   expected_revision=body.expected_revision, current_revision=have,
                   working=_public(latest) if latest else None)
    audit.read(conn, "patients", [e], "patient_id")
    decisions = [d.model_dump() for d in body.review_decisions]
    new = _next_rev(conn, encounter_id)
    state = review_state(conn, e, ai, content, decisions, new)
    items = {i["item_id"] for i in state["items"]}
    findings = body.content.findings.model_dump()
    bad = []
    for d in decisions:
        if d["decision"] == "remove":
            field = d["item_id"].split(":")[1] if ":" in d["item_id"] else "-"
            gone = d["item_id"] not in items and findings.get(field) in (None, "")
            if field == "-" or not gone:
                bad.append(f"{d['item_id']}: 'remove' needs the field or entry to be gone from the saved note")
        elif d["item_id"] not in items:
            bad.append(f"{d['item_id']}: no such review item for this draft")
    if len({d["item_id"] for d in decisions}) != len(decisions):
        bad.append("one decision per review item")
    if bad:
        raise _err(422, "invalid_review_decisions", "review decisions refused", problems=bad)
    for d in decisions:
        d["source_draft_version"] = ai["version"]
    row = conn.execute(
        "INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, source_draft_version, "
        "content, review_decisions, request_id, created_by) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s) "
        "RETURNING *", (encounter_id, e["patient_id"], e["provider_id"], new, ai["version"], Jsonb(content),
                        Jsonb(decisions), body.request_id, user["sub"])).fetchone()
    return {**_body(conn, e, ai, row), "replayed": False}


from . import corrections  # noqa: E402,F401   # one press changes the note on the screen: POST /encounters/{id}/correct (stores nothing). Here and not in main.py: it needs DraftContent, whoever is imported first
