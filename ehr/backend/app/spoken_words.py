"""Dictated words that are in no note yet (migration 050), so that a reload, a crash, an empty battery or a session that ends loses none of them.

  GET /encounters/{id}/spoken-words   what is kept for this visit ("" = nothing)
  PUT /encounters/{id}/spoken-words   the whole dictation box as it stands ("" = cleared), sent a few seconds behind the speaker

Provider of the visit only. The words are encrypted with a key made from the server's own secret, which the database never holds. They are gone once a note
holds them, the physician clears them, the visit is signed or cancelled, and after 24 hours. A window that does not know the newest words never
overwrites them: it gets them back (409 `newer_words`). Never the words of a recorded conversation (ambient_ehr.py): those need consent and can be withdrawn.
Lock order as everywhere: the encounter row first.
"""
import hashlib
import hmac
import json
from uuid import UUID

import psycopg
from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, physician_drafts as pd
from .main import _own_open_encounter, app, conn_for

KEEP = "24 hours"


class Words(BaseModel):
    model_config = ConfigDict(extra="forbid")
    words: str = Field(max_length=100000)
    draft_version: int = Field(0, ge=0)          # the AI draft on that screen; 0 = none
    expected_revision: int = Field(0, ge=0)      # the last revision that screen saved or was shown
    known: int | None = Field(None, ge=0)        # the revision whose words that screen's text surely holds: words that were moved to another patient later may still stand in it (wrong_chart.brought_back). None = it cannot say


def _key() -> str:
    return hmac.new(auth._secret().encode(), b"aetheris spoken words v1", hashlib.sha256).hexdigest()


def stored(conn, encounter_id) -> dict:
    """What is kept now. Words that are too old, or that were locked with a key this server no longer has, are gone."""
    row = conn.execute(f"SELECT revision, draft_version, saved_at, CASE WHEN saved_at > clock_timestamp() - interval '{KEEP}' THEN words END AS locked "
                       "FROM spoken_words WHERE encounter_id = %s", (encounter_id,)).fetchone()
    kept = {"words": "", "revision": row["revision"] if row else 0, "draft_version": 0, "saved_at": None}
    if row and row["locked"]:
        try:
            with conn.transaction():
                words = conn.execute("SELECT pgp_sym_decrypt(%s, %s) AS w", (row["locked"], _key())).fetchone()["w"]
        except psycopg.errors.ExternalRoutineInvocationException:      # "Wrong key or corrupt data"
            return kept
        kept |= {"words": words, "draft_version": row["draft_version"], "saved_at": row["saved_at"]}
    return kept


def _flat(words: str) -> str:
    return " ".join(words.split())


def _in(words: str, transcript: str) -> bool:
    """The note was made from these words, or from these and more behind them (a save is a few seconds behind the box)."""
    return f"{_flat(transcript)} ".startswith(f"{_flat(words)} ")


def _erase(conn, encounter_id) -> None:
    conn.execute("UPDATE spoken_words SET words = NULL WHERE encounter_id = %s AND words IS NOT NULL", (encounter_id,))


def put(conn, encounter_id, words: str, draft_version: int) -> None:
    """These words are kept now, "" = none: a new revision in any case, so an older save that is still on its way must not bring its words back."""
    if not words:
        conn.execute("INSERT INTO spoken_words (encounter_id) VALUES (%s) ON CONFLICT (encounter_id) DO UPDATE SET words = NULL", (encounter_id,))
    else:
        conn.execute("INSERT INTO spoken_words (encounter_id, words, draft_version) VALUES (%(e)s, pgp_sym_encrypt(%(w)s, %(k)s), %(v)s) "
                     "ON CONFLICT (encounter_id) DO UPDATE SET words = excluded.words, draft_version = excluded.draft_version, saved_at = clock_timestamp()",
                     {"e": encounter_id, "w": words, "k": _key(), "v": draft_version})


def away(conn, encounter_id) -> list[dict]:
    """What was moved from here to another patient's visit in the last day (wrong_chart.py): [{"words", "to", "n"}], oldest first. n = the revision from which on they were gone."""
    row = conn.execute(f"SELECT CASE WHEN away_at > clock_timestamp() - interval '{KEEP}' THEN away END AS locked FROM spoken_words WHERE encounter_id = %s", (encounter_id,)).fetchone()
    if not row or not row["locked"]:
        return []
    try:
        with conn.transaction():
            return json.loads(conn.execute("SELECT pgp_sym_decrypt(%s, %s) AS w", (row["locked"], _key())).fetchone()["w"])
    except psycopg.errors.ExternalRoutineInvocationException:      # "Wrong key or corrupt data"
        return []


def put_away(conn, encounter_id, gone: list[dict]) -> None:
    conn.execute("UPDATE spoken_words SET away = CASE WHEN %(n)s THEN pgp_sym_encrypt(%(w)s, %(k)s) END, away_at = clock_timestamp() WHERE encounter_id = %(e)s",
                 {"n": bool(gone), "w": json.dumps(gone), "k": _key(), "e": encounter_id})


def in_a_note(conn, encounter_id, transcript: str) -> None:
    """A note was just made from this dictation (/process, /add-words): what it holds is kept nowhere else."""
    if (kept := stored(conn, encounter_id))["words"] and _in(kept["words"], transcript):
        _erase(conn, encounter_id)


def before_signing(conn, encounter_id, transcript: str) -> None:
    """Signing erases what is kept. Words of another window that no note holds are never signed over in silence."""
    if (kept := stored(conn, encounter_id))["words"] and not _in(kept["words"], transcript):
        raise pd._err(409, "words_elsewhere", "Nothing was signed: words dictated for this visit are in no note yet. Bring them in at the dictation, then add them or leave them out.")


@app.get("/encounters/{encounter_id}/spoken-words")
def read_words(encounter_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    _own_open_encounter(conn, encounter_id, user, lock=False)
    kept = stored(conn, encounter_id)
    if kept["words"]:
        audit.read(conn, "spoken_words", [{"encounter_id": encounter_id}], "encounter_id")
    return kept


@app.put("/encounters/{encounter_id}/spoken-words")
def save_words(encounter_id: UUID, body: Words, user=Depends(auth.require_role("provider")), conn=conn_for):
    _own_open_encounter(conn, encounter_id, user)
    kept, words = stored(conn, encounter_id), body.words.strip()
    if words and words != kept["words"]:
        from . import wrong_chart      # it needs this module
        if wrong_chart.moved_away(conn, encounter_id, words, body.known):
            raise pd._err(409, "moved_away", "These words were moved to another patient's visit. They are not kept here again.")
    if kept["revision"] != body.expected_revision and kept["words"] != words:      # also when nothing is kept: a save that lands after its words were left out
        if kept["words"]:
            audit.read(conn, "spoken_words", [{"encounter_id": encounter_id}], "encounter_id")
        raise pd._err(409, "newer_words", "Other words were dictated for this visit in another window.", kept=kept)
    note = pd._latest_ai(conn, encounter_id)
    if words and conn.execute("SELECT 1 FROM ambient_sessions WHERE encounter_id = %s", (encounter_id,)).fetchone():
        raise pd._err(409, "from_recording", "this visit has a recorded conversation: its words are not kept here")
    # A save that was on its way while the note was made comes too late: the note holds these words.
    if words and note and (_in(words, note["transcript"]) if body.draft_version < note["version"] else _flat(words) == _flat(note["transcript"])):
        words = ""
    if not words or words != kept["words"] or body.draft_version != kept["draft_version"]:
        put(conn, encounter_id, words, body.draft_version)
    now = conn.execute("SELECT revision, saved_at FROM spoken_words WHERE encounter_id = %s", (encounter_id,)).fetchone()
    return {"revision": now["revision"] if now else 0, "saved_at": now["saved_at"] if now and words else None}
