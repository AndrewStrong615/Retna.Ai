"""What the visit assistant keeps while a visit is open (migration 058): reminders in the doctor's own words, and which of its lines were seen. Both are there again
after the doctor has left the visit, and on another computer.

  GET /encounters/{id}/assistant-kept   {"reminders": [{"item", "text"}], "seen": [ids]}
  PUT /encounters/{id}/assistant-kept   one thing: {"kind": "reminder", "item", "text"}, the same with "done": true, or {"kind": "seen", "item"}

The visit's own doctor only. A reminder is encrypted with a key made from the server's own secret, which the database never holds. It is no part of the note, stands in no
log, and is gone with "Done", when the visit is signed or cancelled, and after 24 hours. Every save can be sent twice, and in any order: what was done once stays done.
The id of a line travels in the body and not in the address, because addresses are logged.
"""
import hashlib
import hmac
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import audit, auth, physician_drafts as pd
from .main import _own_open_encounter, app, conn_for

KEEP = "24 hours"
MOST = 300                       # things kept for one visit; far more than anybody asks for


class Thing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["reminder", "seen"]
    item: str = Field(pattern=r"^[0-9a-f-]{8,40}$")
    text: str = Field("", max_length=2000)
    done: bool = False

    @model_validator(mode="after")
    def whole(self):
        if self.kind == "reminder" and not self.done and not self.text.strip():
            raise ValueError("a reminder needs words")
        return self


def _key() -> str:
    return hmac.new(auth._secret().encode(), b"aetheris assistant kept v1", hashlib.sha256).hexdigest()


def reminders(conn, encounter_id) -> list[dict]:
    """The open ones, oldest first. One that was locked with a key this server no longer has is gone."""
    out = []
    for r in conn.execute(f"SELECT item, words FROM assistant_kept WHERE encounter_id = %s AND words IS NOT NULL AND saved_at > clock_timestamp() - interval '{KEEP}' ORDER BY saved_at, item", (encounter_id,)).fetchall():
        try:
            with conn.transaction():
                out.append({"item": r["item"], "text": conn.execute("SELECT pgp_sym_decrypt(%s, %s) AS w", (r["words"], _key())).fetchone()["w"]})
        except psycopg.errors.ExternalRoutineInvocationException:      # "Wrong key or corrupt data"
            continue
    return out


@app.get("/encounters/{encounter_id}/assistant-kept")
def read_kept(encounter_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    _own_open_encounter(conn, encounter_id, user, lock=False)
    mine = reminders(conn, encounter_id)
    if mine:
        audit.read(conn, "assistant_kept", [{"encounter_id": encounter_id}], "encounter_id")
    seen = conn.execute(f"SELECT item FROM assistant_kept WHERE encounter_id = %s AND kind = 'seen' AND saved_at > clock_timestamp() - interval '{KEEP}' ORDER BY item", (encounter_id,)).fetchall()
    return {"reminders": mine, "seen": [r["item"] for r in seen]}


@app.put("/encounters/{encounter_id}/assistant-kept")
def keep(encounter_id: UUID, body: Thing, user=Depends(auth.require_role("provider")), conn=conn_for):
    _own_open_encounter(conn, encounter_id, user)
    was = conn.execute("SELECT kind, done_at FROM assistant_kept WHERE encounter_id = %s AND item = %s", (encounter_id, body.item)).fetchone()
    if was and was["kind"] != body.kind:
        raise pd._err(409, "other_kind", "Something else is kept under this number.")
    if was and body.done and not was["done_at"] and body.kind == "reminder":
        conn.execute("UPDATE assistant_kept SET words = NULL, done_at = clock_timestamp() WHERE encounter_id = %s AND item = %s", (encounter_id, body.item))
    if not was:
        if conn.execute("SELECT count(*) AS n FROM assistant_kept WHERE encounter_id = %s", (encounter_id,)).fetchone()["n"] >= MOST:
            raise pd._err(422, "too_many", "Too much is kept for this visit already.")
        # done before it was ever saved: the row stands, so that the save which is still on its way finds it done
        conn.execute("INSERT INTO assistant_kept (encounter_id, item, kind, words, done_at) VALUES (%(e)s, %(i)s, %(k)s, CASE WHEN %(k)s = 'reminder' AND NOT %(d)s THEN pgp_sym_encrypt(%(w)s, %(key)s) END, "
                     "CASE WHEN %(k)s = 'reminder' AND %(d)s THEN clock_timestamp() END)", {"e": encounter_id, "i": body.item, "k": body.kind, "d": body.done, "w": body.text.strip(), "key": _key()})
    return {"kept": body.kind == "seen" or not (body.done or (was and was["done_at"]))}
