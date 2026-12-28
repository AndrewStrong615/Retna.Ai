"""What the patient really takes (told_meds.py): the lines beside the dictated words, and the patient's words on a line of the medication list (migration 062)."""
import datetime as dt
import logging
from typing import Literal
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db, deid, drug_check, join_charts, logsafe, summary, told_meds
from . import told as told_mod
from .main import _latest_draft, _own_open_encounter, _task, app, chart_lists, conn_for, required_text

log = logging.getLogger("aetheris.told_meds")

class SaidMeds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field("", max_length=100000)                                      # before there is a note; with one, its own dictation is read
    note: bool = False
    told: list[told_mod.Sentence] = Field([], max_length=told_mod.MOST)
    plan_text: str | None = Field(None, max_length=20000)
    medications: list[str] = Field([], max_length=100)                                  # what the note prescribes, by name


def lines(conn, e, active, text: str, plan, prescribed) -> list[dict]:
    sex = conn.execute("SELECT sex FROM patients WHERE patient_id = %s", (e["patient_id"],)).fetchone()["sex"]
    sure = not join_charts.mixed_up(conn, e["patient_id"], "provider")
    return told_meds.compare(told_meds.read(text, sex), active, plan, prescribed, sure, f"{e['date_of_service']:%b %-d, %Y}")


@app.post("/encounters/{encounter_id}/said-meds")
def said_meds(encounter_id: UUID, body: SaidMeds, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What was said about his medicines, against the list. Stores nothing; a fault in here answers "nothing", never an error in the middle of a dictation."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    with audit.again(conn):
        lists = chart_lists(conn, e["patient_id"], active_only=True)
        text = _latest_draft(conn, e)["transcript"] if body.note else deid.mask(body.transcript, e["first_name"], e["last_name"], e["dob"])
    try:
        found = lines(conn, e, lists["medications"], told_mod.said(text, body.told), body.plan_text, body.medications)
        for r in found:
            r["warn"] = _warnings(lists, r, e) if r["kind"] == "add" else []
    except Exception as exc:
        log.error("said-meds: %s", logsafe.error(exc))
        found = []
    return {"lines": found}


def told_one(conn, e, active, words: str) -> list[str] | None:
    """Told to the assistant: the lines of the box it makes ([]: the list says so already), or None when these words are not, all of them, about what he takes."""
    try:
        return [r["id"] for r in lines(conn, e, active, words, None, ())] if told_meds.only(words) else None
    except Exception as exc:
        log.error("fact: %s", logsafe.error(exc))
        return None


def _warnings(lists: dict, r: dict, e) -> list[str]:
    """What the chart says against a medicine he takes already: it stands beside the button, it holds nothing up."""
    new = {"med_id": "said", "name": r["name"], "eye": r["eye"], "sig": r["sig"]}
    before = {a["message"] for a in drug_check.on_the_list(lists, e["dob"], e["date_of_service"])}
    return [a["message"] for a in drug_check.on_the_list({**lists, "medications": [*lists["medications"], new]}, e["dob"], e["date_of_service"]) if a["message"] not in before]


def open_lines(conn, e, active, text: str, plan, prescribed, gone=frozenset(), asked=frozenset(), part=frozenset()) -> list[dict]:
    """What a technician still has to ask. gone: lines the signature itself stops, replaces or refills; part: only for one eye, and he uses it in neither. asked: lines whose stop is being asked about already."""
    try:
        return [r for r in lines(conn, e, active, text, plan, prescribed) if (r["med_id"] not in gone or r["kind"] == "off" and r["med_id"] in part) and not (r["kind"] == "off" and r["med_id"] in asked) and r["task"]]
    except Exception as exc:
        log.error("said-meds: %s", logsafe.error(exc))
        return []


def what_was_said(rows: list[dict]) -> str | None:
    """What the technician reads: the patient's words, and what of the list they are about. None: nothing is left to ask."""
    said = "\n".join(dict.fromkeys(("The plan of this visit: " if r["by"] == "plan" else "") + f"“{r['said']}”" + (f" {r['label']}: {r['why'][:1].lower()}{r['why'][1:]}" if r["label"] else "") + (f" The plan of this visit: “{r['plan']}”" if r["plan"] else "") for r in rows))
    return said or None


def at_signing(conn, e, active, text: str, plan, prescribed, gone: set, asked: set, left: list[str], part: set) -> None:
    """Whatever nobody pressed is ONE task of the technician. left: ids the physician pressed "Not needed" on; which lines that were stays on file, the words stand in the dictation."""
    rows = open_lines(conn, e, active, text, plan, prescribed, gone, asked, part)
    if waved := [r for r in rows if r["id"] in left]:
        audit.event(conn, "SIGN", "encounters", e["encounter_id"], {"medicines_not_needed": [{"kind": r["kind"], "med_id": r["med_id"]} for r in waved]})
    said, more = what_was_said([r for r in rows if r["id"] not in left]), _about_open(conn, e, text, rows)
    if not (said := "\n".join(filter(None, (said, *more)))):
        return
    if conn.execute("UPDATE tasks SET detail = concat_ws(E'\n', detail, 'Said again on ' || current_date || ':', %s::text) WHERE patient_id = %s AND kind = 'clinical' AND role = 'technician' "
                    "AND title = %s AND status = 'open' RETURNING 1", (said, e["patient_id"], told_meds.TASK)).fetchone():
        return
    _task(conn, e["patient_id"], e["encounter_id"], "clinical", told_meds.TASK, None, "technician",
          detail=f"Said at the visit, and the list was not changed:\n{said}\nAsk the patient, put the list right on the chart, and close with what was found.")


def _about_open(conn, e, text: str, rows: list[dict]) -> list[str]:
    """Said today about a medicine an open task is about, although the list agrees with it by now: "He takes tamsulosin." last time, "He stopped tamsulosin." today. The technician reads both."""
    words = [w for _, w in unchecked(conn, e["patient_id"])]
    about = {x for w in words for x in told_meds.one_name(w)}
    if not about:
        return []
    try:
        shown = {r["said"] for r in rows} | set(words)
        return list(dict.fromkeys(f"\u201c{f.said}\u201d" for f in told_meds.read(text) if f.said not in shown and any(about & told_meds.one_name(m[0]) for m in f.meds)))
    except Exception as exc:
        log.error("said-meds: %s", logsafe.error(exc))
        return []


def words_about(text: str, row: dict) -> str:
    """The patient's own words about one line, for the task that asks whether it is stopped."""
    try:
        said = dict.fromkeys(f.said for f in told_meds.read(text) if f.kind != "takes" and any(told_meds.one_name(row["name"]) & told_meds.one_name(m[0]) for m in f.meds))
    except Exception as exc:
        log.error("said-meds: %s", logsafe.error(exc))
        said = {}
    return f" Said at the visit: {' '.join(f'\u201c{x}\u201d' for x in said)}." if said else ""


def unchecked(conn, pid) -> list[tuple[dt.date, str]]:
    """What was said about his medicines at an earlier visit and nobody has checked yet. Names of the patient are masked in it already: it was read from the stored dictation."""
    rows = conn.execute("SELECT task_id, title, detail, status, created_at FROM tasks WHERE patient_id = %s AND kind = 'clinical' AND status = 'open' AND title = ANY(%s) ORDER BY created_at", (pid, [told_meds.TASK, told_meds.NOT_DONE])).fetchall()
    return told_meds.unchecked(audit.read(conn, "tasks", rows, "task_id")) if rows else []


def checked(conn, user, pid) -> None:
    """The list was changed: when it says by now all that was said, the reminder to check it is done, like the one about an allergy (main._reminders_met)."""
    tasks = conn.execute("SELECT task_id, title, detail, status, created_at FROM tasks WHERE patient_id = %s AND kind = 'clinical' AND status = 'open' AND title = ANY(%s)", (pid, [told_meds.TASK, told_meds.NOT_DONE])).fetchall()
    active = conn.execute("SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", (pid,)).fetchall() if tasks else []      # for the comparison only, shown to nobody
    if ids := met(tasks, active):
        conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = ANY(%s) AND status = 'open'", (user["sub"], CLOSED_ITSELF, ids))
    # "Undo", or a stop pressed right behind: what closed by itself a moment ago is open again when the list does not say it any more
    late = conn.execute("SELECT task_id, title, detail, 'open' AS status, created_at FROM tasks WHERE patient_id = %s AND kind = 'clinical' AND status = 'done' AND resolution = %s AND done_at > now() - interval '1 day' AND done_at < now()", (pid, CLOSED_ITSELF)).fetchall()
    if late and (ids := {t["task_id"] for t in late} - set(met(late, active or conn.execute("SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", (pid,)).fetchall()))):
        conn.execute("UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL WHERE task_id = ANY(%s)", (list(ids),))


CLOSED_ITSELF = "the medication list says so now"


def met(tasks: list[dict], active: list[dict]) -> list:
    return [t["task_id"] for t in tasks if "The plan of this visit: " not in (t["detail"] or "") and told_meds.fits([w for _, w in told_meds.unchecked([t])], active)]


class Use(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["not using", "differently"] | None = None                             # None: he uses it as it is written
    words: required_text(2, 400) | None = None
    seen: str | None = Field(None, max_length=400)                                      # the words that stood on the line when the button was pressed (None: none did): nobody writes over words they have not seen
    encounter_id: UUID | None = None
    on: dt.date | None = None                                                           # "Undo" puts back what stood there, with its day


@app.post("/medications/{med_id}/use")
def medication_use(med_id: UUID, body: Use, background: BackgroundTasks, user=Depends(auth.require_role("provider", "technician", "admin")), conn=conn_for):
    """The patient's own words on a line of the list: he does not use it now, or differently. The line stays, no order goes anywhere."""
    if bool(body.kind) != bool(body.words):
        raise HTTPException(422, "the words and what they mean belong together")
    today = db.today(conn)
    if body.on and body.on > today:
        raise HTTPException(422, "that day is still to come")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM medications WHERE med_id = %s) FOR NO KEY UPDATE", (med_id,))       # not while a visit is being signed (/sign)
    if body.encounter_id:
        v = conn.execute("SELECT e.status FROM encounters e JOIN medications m USING (patient_id) WHERE e.encounter_id = %s AND m.med_id = %s", (body.encounter_id, med_id)).fetchone()
        if not v:
            raise HTTPException(422, "this visit is not one of that patient's")
        if v["status"] not in ("queued", "in-progress"):
            raise HTTPException(409, "this visit is closed: write it on the patient's chart")
    was = conn.execute("SELECT use_words FROM medications WHERE med_id = %s AND status = 'active'", (med_id,)).fetchone()
    if was and was["use_words"] != (body.seen or None) and was["use_words"] != (body.words or None):
        raise HTTPException(409, "somebody has changed what stands on this line meanwhile: look at it again")
    values = (body.kind, body.words, body.on or today, user["sub"], body.encounter_id) if body.kind else (None,) * 5
    m = conn.execute("UPDATE medications SET use_kind = %s, use_words = %s, use_on = %s, use_by = %s, use_encounter = %s WHERE med_id = %s AND status = 'active' RETURNING *", (*values, med_id)).fetchone()
    if not m:
        raise HTTPException(409, "medication not found or already stopped")
    checked(conn, user, m["patient_id"])
    background.add_task(summary.look, user["clinic"], user["sub"], m["patient_id"])
    return m
