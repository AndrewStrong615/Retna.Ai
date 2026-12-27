"""The routes of a doctor's own plans; what they decide is in own_plans.py.

  GET  /own-plans                         this doctor's plans, names and rows
  POST /encounters/{id}/keep-plan         what of the note on the screen would be kept, and what not and why. Stores nothing
  POST /own-plans                         keep these rows under this name
  POST /own-plans/{id}/rename | /remove
  POST /encounters/{id}/use-plan          the rows of one plan beside THIS patient's chart, note and dictation. Stores nothing
"""
import re
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, deid
from .main import _latest_draft, _own_open_encounter, app, chart_lists, conn_for
from .own_plans import _NAMED, MOST, Note, Row, about_patient, beside, cleaned, keep, key, label, why_not


def _mine(conn, plan_id=None) -> list[dict]:
    rows = conn.execute("SELECT plan_id, name, rows, created_at FROM own_plans WHERE gone_at IS NULL AND (%(p)s::uuid IS NULL OR plan_id = %(p)s::uuid) ORDER BY lower(name)", {"p": plan_id}).fetchall()
    if plan_id and not rows:
        raise HTTPException(404, "this plan is not saved any more")
    return rows


@app.get("/own-plans")
def own_plans(user=Depends(auth.require_role("provider")), conn=conn_for):
    return [{"plan_id": p["plan_id"], "name": p["name"], "eyed": any(r.get("eyed") for r in p["rows"]), "rows": [label(Row(**r).line(None)) for r in p["rows"]]} for p in _mine(conn)]


@app.post("/encounters/{encounter_id}/keep-plan")
def keep_plan(encounter_id: UUID, body: Note, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What would be kept of the note on the screen. Stores nothing."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    audit.read(conn, "patients", [e], "patient_id")      # the names, to keep them out
    return keep(body, e)


class Save(BaseModel):
    model_config = ConfigDict(extra="forbid")
    encounter_id: UUID                         # whose names must not be in it
    name: str = Field(max_length=100)
    rows: list[Row] = Field(min_length=1, max_length=MOST)
    replaces: UUID | None = None               # the plan of the same name that was shown


def _name(name: str, e=None) -> str:
    t = cleaned(name)
    if not 2 <= len(t) <= 60 or not _NAMED.fullmatch(t) or not key(t) or re.search(r"\d{4,}", re.sub(r"\D(?=\d)", "", t)):
        raise HTTPException(422, "Give the plan a name of its own, for example “dry eye”.")
    if e and (why := about_patient(t, e)):
        raise HTTPException(422, f"Choose another name for the plan: {why}.")
    return t


def _taken(conn, name: str, but=None):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('own plans ' || current_setting('app.user_id'), 0))")      # "Dry eye" and "dry-eye" saved at the same moment
    if old := next((p for p in _mine(conn) if key(p["name"]) == key(name) and str(p["plan_id"]) != str(but)), None):
        raise HTTPException(409, {"code": "name_taken", "message": f"You have a plan called “{old['name']}” already.", "plan_id": str(old["plan_id"])})


@app.post("/own-plans", status_code=201)
def save_plan(body: Save, user=Depends(auth.require_role("provider")), conn=conn_for):
    e = _own_open_encounter(conn, body.encounter_id, user, lock=False)
    audit.read(conn, "patients", [e], "patient_id")
    name = _name(body.name, e)
    for r in body.rows:
        if why := why_not(r, e):
            raise HTTPException(422, f"Not saved: “{label(r.line(None))}”: {why}.")
    if sum(r.list == "follow_up" for r in body.rows) > 1:
        raise HTTPException(422, "a plan has one return visit")
    if body.replaces:
        if key(_mine(conn, body.replaces)[0]["name"]) != key(name):
            raise HTTPException(422, "Only the plan of the same name can be replaced.")
        conn.execute("UPDATE own_plans SET gone_at = now() WHERE plan_id = %s", (body.replaces,))
    _taken(conn, name)
    try:
        return conn.execute("INSERT INTO own_plans (name, rows) VALUES (%s, %s) RETURNING plan_id, name", (name, Jsonb([r.kept() for r in body.rows]))).fetchone()
    except psycopg.errors.UniqueViolation:      # saved in another window at the same moment
        raise HTTPException(409, "You have saved a plan with this name in another window.")


class Name(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=100)


@app.post("/own-plans/{plan_id}/rename")
def rename_plan(plan_id: UUID, body: Name, user=Depends(auth.require_role("provider")), conn=conn_for):
    _mine(conn, plan_id)
    name = _name(body.name)
    _taken(conn, name, plan_id)
    try:
        return conn.execute("UPDATE own_plans SET name = %s WHERE plan_id = %s RETURNING plan_id, name", (name, plan_id)).fetchone()
    except psycopg.errors.UniqueViolation:      # saved in another window at the same moment
        raise HTTPException(409, "You have a plan with this name already.")


@app.post("/own-plans/{plan_id}/remove")
def remove_plan(plan_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    _mine(conn, plan_id)
    conn.execute("UPDATE own_plans SET gone_at = now() WHERE plan_id = %s", (plan_id,))
    return {"ok": True}


class Use(Note):
    plan_id: UUID
    eye: Literal["OD", "OS", "OU"] | None = None
    transcript: str | None = Field(None, max_length=100000)      # what was dictated and is in no note yet


@app.post("/encounters/{encounter_id}/use-plan")
def use_plan(encounter_id: UUID, body: Use, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The rows of a plan beside this patient. Stores nothing: the page files the ticked ones into the note, with their tokens."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    p = _mine(conn, body.plan_id)[0]
    draft = _latest_draft(conn, e)
    masked = "\n".join(x for x in (draft["transcript"], deid.mask(body.transcript or "", e["first_name"], e["last_name"], e["dob"])) if x)
    return beside([Row(**r) for r in p["rows"]], p["name"], body.eye, body, masked, chart_lists(conn, e["patient_id"], active_only=True), f"{body.assessment_text or ''}\n{body.plan_text or ''}", e["dob"], e["date_of_service"], draft["content"].get("told"))

