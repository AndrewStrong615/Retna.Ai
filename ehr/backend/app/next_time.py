"""Notes for the next visit (migration 059): "Remind me next visit to do gonioscopy" is kept word for word on the patient and stands on top of the next visit, for the
physician and the technician ("dilate him" is the technician's), until somebody presses Done or "Again next time".

  POST /encounters/{id}/next-time   {"next_id", "words"}                 the visit's own physician, while it is open
  POST /next-time/{id}              {"do", "encounter_id" or null}       done | open (Done was a mistake) | again (this visit is not the one) | take back (never meant)

Nothing reads the words to act on them: an "if" is shown, not judged; there is no due date and nobody's queue. Signing, a cancelled visit and a missed appointment do not end
one; Done pressed at a visit that is then cancelled, or whose patient left, does not count, because nobody was seen. The words are part of the chart: an allergy or a disease said in one counts in
every drug check like any other spoken word (said_risks.not_on_chart reads them out of `chart_lists`), and signing or Done makes the usual reminder to write it on the list.
What stands on a visit's page from such a note is never sent to the AI and never on a page for the patient, except in the copy of the record.
A dictated sentence that is kept stays in the dictation and is read like every other one. Two versions took it out where "nothing could be lost by it", and in both reviews an order or
a finding of today went with it ("Next time repeat the field. Tell the technician to do it now."): do not bring that back.
"""
import re
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, deid, physician_drafts as pd, said_risks
from .main import CLINICAL, _not_closed, _own_open_encounter, _task, app, chart_lists, conn_for
from .textcheck import required_text

MOST = 6                         # open on one patient: more would be a second task list, and nobody would read it
ROWS = ("SELECT n.*, e.date_of_service AS said_on, e.status AS visit_status, w.full_name AS by, a.date_of_service AS again_on, b.full_name AS ended_by_name, n.ended_at::date AS ended_on "
        "FROM next_time_notes n JOIN encounters e USING (encounter_id, clinic_id) JOIN users w ON w.user_id = n.written_by LEFT JOIN encounters a ON a.encounter_id = n.again_encounter "
        "LEFT JOIN users b ON b.user_id = n.ended_by WHERE n.patient_id = %s ORDER BY n.written_at, n.next_id")
SENT = ("next_id", "encounter_id", "words", "said_on", "visit_status", "by", "written_at", "again_on", "ended_on", "ended_by_name", "end_kind")


def _rows(conn, pid) -> list[dict]:
    return conn.execute(ROWS, (pid,)).fetchall()


def of_patient(conn, pid) -> list[dict]:
    """All of them, for the chart, the search and the copy of the record; without those that were taken back or said again later."""
    rows = [r for r in _rows(conn, pid) if r["end_kind"] not in ("taken back", "said again")]
    return [{k: r[k] for k in SENT} for r in audit.read(conn, "next_time_notes", rows, "next_id")]


_OPEN = ("(n.ended_at IS NULL OR n.end_kind = 'done' AND EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = n.patient_id AND e.status IN ('queued', 'in-progress') AND e.created_at <= n.ended_at))")


def spoken(conn, pid, said_at=None) -> list[str]:
    """The words as the drug checks read them, names of the patient masked: of the open ones, and of those ticked off, wherever that was, while a visit was open that still is (the technician's
    Done must not take a warning from the doctor of the same visit). said_at: only what was said at this visit."""
    rows = conn.execute("SELECT n.next_id, n.words FROM next_time_notes n WHERE n.patient_id = %s AND " + ("n.encounter_id = %s AND n.end_kind IS DISTINCT FROM 'taken back'" if said_at else _OPEN)
                        + " ORDER BY n.written_at, n.next_id", (pid, *([said_at] if said_at else ()))).fetchall()
    if not rows:
        return []
    p = conn.execute(f"SELECT {deid.NAMES}, p.dob FROM patients p WHERE p.patient_id = %s", (pid,)).fetchone()
    return [deid.mask(r["words"], p["first_name"], p["last_name"], p["dob"]) for r in audit.read(conn, "next_time_notes", rows, "next_id")]


def shown(conn, e) -> list[dict]:
    """The ones that belong on this visit's page. `place`: "now" (said or put off at an earlier visit), "kept" (said here, for the next one), "later" (put off here), "done" (ended here).
    An older visit that was never signed does not show what was said after it."""
    out, here = [], e["encounter_id"]
    for r in _rows(conn, e["patient_id"]):
        base, day = (r["again_encounter"], r["again_on"]) if r["again_encounter"] else (r["encounter_id"], r["said_on"])
        if r["end_kind"] in ("taken back", "said again"):
            continue
        if r["ended_at"]:
            place = "done" if r["ended_encounter"] == here else None
        elif r["encounter_id"] == here:
            place = "kept"                       # said here, for the next one, whatever another visit did with it
        elif base == here:
            place = "later"
        else:
            place = "now" if e["status"] in ("queued", "in-progress") and day <= e["date_of_service"] else None
        if place:
            out.append({**r, "place": place})
    return [{**{k: r[k] for k in SENT}, "place": r["place"]} for r in audit.read(conn, "next_time_notes", out, "next_id")]


def visit_cancelled(conn, encounter_id) -> None:
    """Nobody was seen (cancelled, or the patient left): what was ticked off there is still to be done, what was put off there is due again."""
    conn.execute("UPDATE next_time_notes SET again_encounter = NULL, again_by = NULL, again_at = NULL WHERE again_encounter = %s", (encounter_id,))
    conn.execute("UPDATE next_time_notes SET ended_at = NULL, ended_by = NULL, ended_encounter = NULL, end_kind = NULL WHERE ended_encounter = %s AND end_kind = 'done'", (encounter_id,))


def separated(conn, both: tuple, at) -> list[dict]:
    """Two people had shared a chart: a note that was ticked off meanwhile is open again, wherever that was (nobody knows who came), and so is one that was put off or said again at the
    other one's visit. Every row follows the visit at which it was said."""
    return conn.execute("UPDATE next_time_notes n SET ended_at = NULL, ended_by = NULL, ended_encounter = NULL, end_kind = NULL, again_encounter = NULL, again_by = NULL, again_at = NULL "
                        "WHERE n.patient_id = ANY(%(b)s) AND (n.ended_at > %(at)s AND (n.end_kind = 'done' OR n.end_kind = 'said again' AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = n.ended_encounter AND e.patient_id = n.patient_id)) "
                        "OR n.ended_at IS NULL AND n.again_at > %(at)s AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = n.again_encounter AND e.patient_id = n.patient_id)) RETURNING patient_id, words",
                        {"b": list(both), "at": at}).fetchall()


def _same(a: str, b: str) -> bool:
    """But for capitals, spaces, commas and stops: "< 12" and "> 12" are two notes."""
    bare = lambda x: " ".join(re.sub(r"[.,;:!]+(?=\s|$)", " ", x).casefold().split())      # noqa: E731
    return bare(a) == bare(b)


class Keep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    next_id: UUID
    words: required_text(2, 500)


@app.post("/encounters/{encounter_id}/next-time")
def keep(encounter_id: UUID, body: Keep, user=Depends(auth.require_role("provider")), conn=conn_for):
    """Kept for the next visit. The same words said again at a later visit are this visit's own note, and the old one is over."""
    e = _own_open_encounter(conn, encounter_id, user)
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (e["patient_id"],))
    was = conn.execute("SELECT encounter_id, words FROM next_time_notes WHERE next_id = %s", (body.next_id,)).fetchone()
    if was and (was["encounter_id"] != encounter_id or was["words"] != body.words):
        raise pd._err(409, "other_note", "Something else is kept under this number.")
    if not was:
        open_ = conn.execute("SELECT * FROM next_time_notes WHERE patient_id = %s AND ended_at IS NULL ORDER BY written_at FOR UPDATE", (      # locked: somebody may be pressing Done on one
            e["patient_id"],)).fetchall()
        same = [r for r in open_ if _same(r["words"], body.words)]
        if any(r["encounter_id"] == encounter_id for r in same):
            pass
        elif len(open_) - len(same) >= MOST:
            raise pd._err(409, "too_many", f"{MOST} notes for the next visit are open for this patient already. Press Done on one that is over, then keep this one.")
        else:
            try:
                with conn.transaction():
                    conn.execute("INSERT INTO next_time_notes (next_id, patient_id, encounter_id, words, written_by) VALUES (%s, %s, %s, %s, %s)", (body.next_id, e["patient_id"], encounter_id, body.words, user["sub"]))
                    for r in same:
                        _end(conn, r, "said again", e, user)
            except psycopg.errors.UniqueViolation:      # a number of another clinic
                raise pd._err(409, "other_note", "Something else is kept under this number.")
    return {"next_time": shown(conn, e)}


def _again(conn, next_id, encounter_id, user) -> None:
    conn.execute("UPDATE next_time_notes SET again_encounter = %s, again_by = %s, again_at = clock_timestamp() WHERE next_id = %s", (encounter_id, user["sub"], next_id))


class Press(BaseModel):
    model_config = ConfigDict(extra="forbid")
    do: Literal["done", "open", "again", "take back"]
    encounter_id: UUID | None = None      # the visit whose page it was pressed on; None: on the chart


@app.post("/next-time/{next_id}")
def press(next_id: UUID, body: Press, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    n = conn.execute("SELECT * FROM next_time_notes WHERE next_id = %s", (next_id,)).fetchone()
    if not n:
        raise HTTPException(404, "note not found")
    e = None
    if body.encounter_id:
        e = conn.execute("SELECT * FROM encounters WHERE encounter_id = %s FOR SHARE", (body.encounter_id,)).fetchone()
        if not e or e["patient_id"] != n["patient_id"]:
            raise pd._err(409, "other_visit", "This note belongs to another patient. Reload the page.")
        _not_closed(e)
    if body.do in ("open", "take back"):      # the same lock as `keep`: the same words must not become two open notes
        conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (n["patient_id"],))
    n = conn.execute("SELECT * FROM next_time_notes WHERE next_id = %s FOR UPDATE", (next_id,)).fetchone()
    if body.do == "done" and not n["ended_at"]:
        _end(conn, n, "done", e, user)
        _not_forgotten(conn, n)
    elif body.do == "take back" and n["end_kind"] != "taken back":
        if user["role"] != "provider" or not e or n["encounter_id"] != e["encounter_id"]:
            raise pd._err(403, "not_yours", "Only the physician can take it back, at the visit at which it was said. Press Done instead.")
        if n["ended_at"]:
            raise pd._err(409, "done", "Somebody has pressed Done on this note already.")
        _end(conn, n, "taken back", e, user)
        older = conn.execute("SELECT * FROM next_time_notes WHERE patient_id = %s AND written_at < %s AND end_kind IS DISTINCT FROM 'taken back' ORDER BY written_at DESC FOR UPDATE", (n["patient_id"], n["written_at"])).fetchall()
        same = [r for r in older if _same(r["words"], n["words"])]
        # the one whose place it took stands again; not an older one that somebody has ticked off since
        if same and same[0]["end_kind"] == "said again" and same[0]["ended_encounter"] == e["encounter_id"] and not _is_open(conn, n):
            _open(conn, same[0]["next_id"])
    elif body.do == "open" and n["ended_at"]:
        if n["end_kind"] == "taken back":
            raise pd._err(409, "taken_back", "This note was taken back. Say it again to keep it.")
        if n["end_kind"] == "said again":
            raise pd._err(409, "said_again", "The same words were said again since, and that note counts now.")
        if _is_open(conn, n):
            raise pd._err(409, "said_again", "The same words were kept again since, and that note counts now.")
        _open(conn, next_id)
    elif body.do == "open" and e and n["again_encounter"] == e["encounter_id"]:      # put off here, by mistake
        conn.execute("UPDATE next_time_notes SET again_encounter = NULL, again_by = NULL, again_at = NULL WHERE next_id = %s", (next_id,))
    elif body.do == "again":
        if not e:
            raise pd._err(409, "no_visit", "Only at a visit can it be put off to the next one.")
        if n["ended_at"]:
            raise pd._err(409, "done", "Somebody has pressed Done on this note already.")
        if n["encounter_id"] != e["encounter_id"]:
            _again(conn, next_id, e["encounter_id"], user)
    return {"next_time": shown(conn, e) if e else of_patient(conn, n["patient_id"])}


def _is_open(conn, n) -> bool:
    """These words stand in another note of this patient that is open."""
    return any(_same(r["words"], n["words"]) for r in conn.execute("SELECT words FROM next_time_notes WHERE patient_id = %s AND ended_at IS NULL", (n["patient_id"],)).fetchall())


def _open(conn, next_id) -> None:
    conn.execute("UPDATE next_time_notes SET ended_at = NULL, ended_by = NULL, ended_encounter = NULL, end_kind = NULL WHERE next_id = %s", (next_id,))


def _end(conn, n, kind, e, user) -> None:
    conn.execute("UPDATE next_time_notes SET ended_at = clock_timestamp(), ended_by = %s, ended_encounter = %s, end_kind = %s WHERE next_id = %s", (user["sub"], e and e["encounter_id"], kind, n["next_id"]))


def _not_forgotten(conn, n) -> None:
    """"He told me he is allergic to sulfa", ticked off and never written on the list: the drug checks would forget it with this press. The reminder that signing makes,
    unless there was one since these words were said: then somebody has asked, or will."""
    p = conn.execute(f"SELECT {deid.NAMES}, p.dob FROM patients p WHERE p.patient_id = %s", (n["patient_id"],)).fetchone()
    for title, detail in unrecorded({**chart_lists(conn, n["patient_id"], active_only=True), "next_time": []}, deid.mask(n["words"], p["first_name"], p["last_name"], p["dob"])):
        if not conn.execute("SELECT 1 FROM tasks WHERE patient_id = %s AND kind = 'clinical' AND title = %s AND (status = 'open' OR created_at >= %s)", (n["patient_id"], title, n["written_at"])).fetchone():
            _task(conn, n["patient_id"], n["encounter_id"], "clinical", title, None, "technician", detail=detail)


def unrecorded(lists, words) -> list[tuple[str, str]]:
    """What these words name and the chart lacks: [(title, detail)] of the technician's reminders."""
    return [(title, f"It stood in a note for the next visit: “{said}” Ask the patient and {ask}; close with what was found.") for title, said, ask in said_risks.reminders(*said_risks.not_on_chart(lists, words))]
