"""A patient's phone call reaches the doctor, and the doctor's answer reaches the front desk (migration 051).

Before, a call could only become a booking: "right eye very painful since last night, had a shot 2 days ago" was on nobody's list. Now whoever is on the
phone writes one line on the patient's page. It stands on the doctors' lists until a doctor answers, with what they need beside it (last visit, last
treatment and how long ago, medicines, allergies, the number). Worrying words put it first (call_words.py; an eye doctor must confirm that list), and so does
whoever took the call. The answer becomes a task of the front desk: tell the patient, and for "come today" or "come this week" also book them. A refill is
only a line that stands on the medication list, checked like every prescription; the staff call it in, the app sends nothing.
Nothing is ever closed by silence: an unanswered call only gets older and "I will call" keeps it open. What an answer rested on may end: nobody reached the
patient, the booking was missed, cancelled or put off, two charts were separated. Then the call is asked again (reopen: an answer 'again' that says why).
"""
import datetime as dt
import uuid
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db, drug_check, med_list, said_risks, treatments
from .call_words import UNCLEAR, only_office, worrying
from .main import FRONT, _patient_exists, _send_rx, _task, app, chart_lists, conn_for
from .textcheck import required_text, trim

DESK = tuple(r for r in FRONT if r != "provider")      # who writes a call down; a doctor on the phone needs nobody's answer
AFTER_TREATMENT = 30      # days in which any complaint after an injection, a laser or an operation goes first. Ours: an eye doctor must confirm it, like the words
AGAIN_AFTER = dt.timedelta(minutes=60)      # "I will call" was pressed, or "come today", and an hour later it has not happened
WEEK = 7
OPEN = (None, "callback", "again")      # the newest answer: a doctor still has to answer


def _treated(conn, patient_id) -> int | None:
    """Days since the last treatment on the chart."""
    return conn.execute("SELECT current_date - max(done_on) AS n FROM treatments WHERE patient_id = %s AND removed_at IS NULL AND done_on <= current_date", (patient_id,)).fetchone()["n"]


def _ago(days: int) -> str:
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"


def reasons(conn, patient_id, said: str) -> list[str]:
    """Why this call goes first. [] = nothing in it says so."""
    out, days = worrying(said), _treated(conn, patient_id)
    lately = days is not None and days <= AFTER_TREATMENT
    if not out and only_office(said, about=not lately):
        return []
    return [*out, f"treated {_ago(days)}"] if lately else out or [UNCLEAR]


class Said(BaseModel):
    model_config = ConfigDict(extra="forbid")
    said: str = Field(max_length=500)


@app.post("/patients/{patient_id}/calls/check")
def check_call(patient_id: UUID, body: Said, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """While the call is being typed: does it go first? Saves nothing."""
    _patient_exists(conn, patient_id)
    why = reasons(conn, patient_id, body.said) if trim(body.said) else []
    return {"first": why, "unclear": why == [UNCLEAR]}


class CallIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_id: UUID                                # made by the page, once per call: sent again after a lost answer it is the same call
    said: required_text(3, 500)
    phone: str | None = Field(None, max_length=40)
    first: bool = False                          # whoever took the call puts it first
    can_wait: bool = False                       # they have read it again: nothing is wrong with the eye. Counts only for words nobody here knows (UNCLEAR)


@app.post("/patients/{patient_id}/calls", status_code=201)
def take_call(patient_id: UUID, body: CallIn, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    _patient_exists(conn, patient_id)
    said = " ".join(body.said.split())
    words = reasons(conn, patient_id, said)
    if words == [UNCLEAR] and (body.can_wait or body.first):
        words = []
    phone = trim(body.phone or "") or None
    conn.execute("INSERT INTO patient_calls (call_id, patient_id, said, phone, urgent, words, taken_by) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (call_id) DO NOTHING",
                 (body.call_id, patient_id, said, phone, bool(words) or body.first, words, user["sub"]))
    c = conn.execute("SELECT * FROM patient_calls WHERE call_id = %s AND patient_id = %s AND said = %s AND taken_by = %s AND (urgent OR NOT %s)", (body.call_id, patient_id, said, user["sub"], body.first)).fetchone()
    if not c:
        raise HTTPException(409, "this call was saved before with other words or for another patient: look at the patient's calls first")
    return c


_NO_NEWS = {"after an operation or injection", "sudden or getting worse", "something is wrong"}      # beside a complaint that is on the doctors' lists at this moment
# seen since the call: signed for good, whatever was booked for it
_SEEN = "EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = c.patient_id AND e.created_at > c.taken_at AND e.status IN ('signed', 'billed'))"


def from_booking(conn, user, a: dict):
    """The reason typed into a new booking says something worrying: the doctors see it now, not on the day. Not when a doctor books, and not when they have
    this already: a call of the last week that waits and says the same, or was answered with "come" and the patient has not been seen since."""
    days = _treated(conn, a["patient_id"])
    lately = days is not None and days <= AFTER_TREATMENT
    words = worrying(a["reason"], booked=True, treated=lately)
    if not words or user["role"] == "provider" or len(trim(a["reason"])) < 3:
        return
    for c in conn.execute(f"SELECT c.words, w.answer, {_SEEN} AS seen, %s::timestamptz::date = current_date AS soon FROM patient_calls c {_NEWEST} WHERE c.patient_id = %s AND c.taken_at > now() - interval '7 days'", (a["starts_at"], a["patient_id"])).fetchall():
        if c["answer"] in OPEN and set(words) - _NO_NEWS <= set(c["words"]) or not c["seen"] and (c["answer"] == "today" and c["soon"] or c["answer"] in ("today", "week") and set(words) <= set(c["words"])):
            return
    conn.execute("INSERT INTO patient_calls (call_id, patient_id, said, urgent, words, appointment_id, taken_by) VALUES (%s, %s, %s, true, %s, %s, %s)",
                 (uuid.uuid4(), a["patient_id"], trim(a["reason"])[:500], [*words, *([f"treated {_ago(days)}"] if lately else [])], a["appointment_id"], user["sub"]))


# ---------- the lists ----------

_NEWEST = ("LEFT JOIN LATERAL (SELECT w.answer_id, w.answer, w.words AS answer_words, w.refills, w.answered_at, w.answered_by, u.full_name AS doctor FROM call_answers w JOIN users u ON u.user_id = w.answered_by "
           "WHERE w.call_id = c.call_id ORDER BY w.answered_at DESC LIMIT 1) w ON true")
# whose patient: the doctor of the booking, else of the last signed visit, else of the next booking; only one who can still sign in
_DOCTOR = ("(SELECT user_id FROM users WHERE disabled_at IS NULL AND role = 'provider' AND user_id = coalesce(a.provider_id, "
           "(SELECT e.provider_id FROM encounters e WHERE e.patient_id = c.patient_id AND e.status IN ('signed', 'billed') ORDER BY e.date_of_service DESC, e.signed_at DESC LIMIT 1), "
           "(SELECT n.provider_id FROM appointments n WHERE n.patient_id = c.patient_id AND n.status IN ('scheduled', 'checked-in') ORDER BY n.starts_at LIMIT 1)))")
_ROWS = (f"SELECT c.*, w.*, a.starts_at, a.status AS booking, p.first_name, p.last_name, p.dob, coalesce(c.phone, p.phone) AS call_back, p.language, p.needs_interpreter, "
         f"t.full_name AS taken_by_name, {_DOCTOR} AS doctor_id, "
         "(SELECT min(k.created_at) FROM tasks k WHERE k.call_id = c.call_id AND k.kind = 'call' AND k.role <> 'provider' AND k.status = 'open' AND k.urgent AND coalesce(k.due_on, current_date) <= current_date "
         # booked or here since the answer: then somebody has spoken with them
         "AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = c.patient_id AND e.created_at > w.answered_at AND e.status <> 'cancelled') "
         "AND NOT EXISTS (SELECT 1 FROM appointments n WHERE n.patient_id = c.patient_id AND n.created_at > w.answered_at AND n.status IN ('scheduled', 'checked-in'))) AS not_told, "
         "(SELECT string_agg(k.resolution, ' ' ORDER BY k.done_at) FROM tasks k WHERE k.call_id = c.call_id AND k.kind = 'call' AND k.status <> 'open') AS desk_said "
         f"FROM patient_calls c JOIN patients p USING (patient_id, clinic_id) JOIN users t ON t.user_id = c.taken_by LEFT JOIN appointments a ON a.appointment_id = c.appointment_id {_NEWEST} ")
# a booking's words are seen with the visit: once that is signed nobody has to answer them any more
_WAITS = ("(w.answer IS NULL OR w.answer IN ('callback', 'again')) AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = a.encounter_id AND e.status IN ('signed', 'billed'))")


def _public(r: dict, now: dt.datetime) -> dict:
    """state: waiting (nobody has answered, or it is asked again), callback (a doctor said "I will call"), told (come today, but nobody has reached the patient for an hour), answered."""
    waiting = r["answer"] in OPEN and not r.get("seen_at_visit")
    r["state"] = "callback" if r["answer"] == "callback" and waiting else "waiting" if waiting else "told" if r["answer"] == "today" and r["not_told"] and now - r["not_told"] > AGAIN_AFTER else "answered"
    r["first"] = r["urgent"] and (r["state"] in ("waiting", "told") or r["state"] == "callback" and now - r["answered_at"] > AGAIN_AFTER)
    r["refills"] = r["refills"] or []
    return r


def _beside(conn, r: dict) -> dict:
    """What the doctor needs to answer: the last signed visit, the last treatments, the next booking, medicines (each with what the drug check says) and allergies."""
    pid = r["patient_id"]
    visit = audit.read(conn, "encounters", conn.execute(
        "SELECT e.encounter_id, e.date_of_service, current_date - e.date_of_service AS days, u.full_name AS doctor, (SELECT n.content #>> '{findings,assessment_text}' FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'signed' LIMIT 1) AS assessment "
        "FROM encounters e JOIN users u ON u.user_id = e.provider_id WHERE e.patient_id = %s AND e.status IN ('signed', 'billed') ORDER BY e.date_of_service DESC, e.signed_at DESC LIMIT 1", (pid,)).fetchall(), "encounter_id")
    given = treatments.history(conn, pid)
    today = db.today(conn)
    lists = chart_lists(conn, pid, active_only=True)
    nxt = audit.read(conn, "appointments", conn.execute(
        "SELECT a.appointment_id, a.starts_at, a.reason, u.full_name AS doctor FROM appointments a JOIN users u ON u.user_id = a.provider_id WHERE a.patient_id = %s AND a.status = 'scheduled' AND a.starts_at::date >= current_date ORDER BY a.starts_at LIMIT 1", (pid,)).fetchall(), "appointment_id")
    return {"visit": visit[0] if visit else None, "next": nxt[0] if nxt else None,
            "treatments": [{"name": t["name"], "drug": t["drug"], "eye": t["eye"], "done_on": t["done_on"], "ago": _ago((today - t["done_on"]).days)} for t in given if given and t["done_on"] == given[0]["done_on"]],
            "medicines": [{"med_id": m["med_id"], "line": med_list.label(m), "alerts": _alerts(lists, m, r["dob"], today, r["said"])} for m in lists["medications"]],
            "allergies": [a["substance"] for a in lists["allergies"]], "problems": [f"{x['description']}{'' if x['eye'] in (None, 'NA') else ' ' + x['eye']}" for x in lists["problems"]]}


@app.get("/calls")
def calls(brief: bool = False, patient_id: UUID | None = None, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Every call that waits for a doctor, and every "come today" that the patient has not heard for an hour. First the worrying ones, then the doctor's own patients, then by age."""
    now = conn.execute("SELECT now() AS t").fetchone()["t"]
    rows = [_public(r, now) for r in conn.execute(f"{_ROWS} WHERE ({_WAITS} OR w.answer = 'today') AND (%(p)s::uuid IS NULL OR c.patient_id = %(p)s) ORDER BY c.taken_at", {"p": patient_id}).fetchall()]
    rows = [r for r in rows if r["state"] != "answered"]
    names = {d["user_id"]: d["full_name"] for d in conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider'").fetchall()}
    audit.read(conn, "patients", rows, "patient_id")
    audit.read(conn, "patient_calls", rows, "call_id")
    out = []
    for r in rows:
        r["whose"] = names.get(r["doctor_id"])
        r["mine"] = r["doctor_id"] is None or str(r["doctor_id"]) == user["sub"]
        if user["role"] == "provider" and not brief:
            r["beside"] = _beside(conn, r)
        r.pop("dob")
        out.append(r)
    return sorted(out, key=lambda r: (not r["first"], r["words"] == [UNCLEAR], not r["urgent"], not r["mine"], r["taken_at"]))


def of_patient(conn, patient_id) -> list[dict]:
    """All calls of one patient with every answer, newest first (the chart)."""
    now = conn.execute("SELECT now() AS t").fetchone()["t"]
    rows = conn.execute(f"SELECT x.*, EXISTS (SELECT 1 FROM appointments a JOIN encounters e ON e.encounter_id = a.encounter_id WHERE a.appointment_id = x.appointment_id AND e.status IN ('signed', 'billed')) AS seen_at_visit "
                        f"FROM ({_ROWS} WHERE c.patient_id = %s) x ORDER BY x.taken_at DESC", (patient_id,)).fetchall()
    past = conn.execute("SELECT w.call_id, w.answer_id, w.answer, w.words, w.refills, w.answered_at, u.full_name AS doctor FROM call_answers w JOIN patient_calls c USING (call_id, clinic_id) JOIN users u ON u.user_id = w.answered_by "
                        "WHERE c.patient_id = %s ORDER BY w.answered_at", (patient_id,)).fetchall()
    audit.read(conn, "call_answers", past, "answer_id")
    for w in [*past, *rows]:      # the warnings a doctor went past name diseases: not for every role, and not needed here
        w["refills"] = [{"med_id": x["med_id"], "line": x["line"]} for x in w["refills"] or []]
    drop = ("dob", "first_name", "last_name", "language", "needs_interpreter")
    return [{**{k: v for k, v in _public(r, now).items() if k not in drop}, "answers": [w for w in past if w["call_id"] == r["call_id"]]} for r in audit.read(conn, "patient_calls", rows, "call_id")]


# ---------- the answer ----------

def _alerts(lists: dict, m: dict, born, today, said: str) -> list[dict]:
    """The drug check of one more bottle of a line on the list, with what the patient said on the phone: what a label rules out ("stop") and the quiet lines."""
    line = {"name": m["name"], "eye": m["eye"], "sig": m["sig"]}
    found = said_risks.alerts(lists, said, [line]) + drug_check.pairs([line], [x for x in lists["medications"] if x["med_id"] != m["med_id"]]) + drug_check.ages([line], born, today)
    return [{"severity": a["severity"], "message": a["message"]} for a in found]


class Refill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    med_id: UUID
    line: str = Field(max_length=1000)                       # as it stood on the screen: what is refilled is what was read
    despite: list[str] = Field([], max_length=20)            # the "stop" warnings that stood there


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: Literal["today", "week", "refill", "line", "callback", "spoke", "booked"]
    words: str | None = Field(None, max_length=500)
    refills: list[Refill] = Field([], max_length=20)
    answer_id: UUID | None = None                            # made by the page, once per press: sent again after a lost answer it is the same one
    was: UUID | None = None                                  # the newest answer on the screen: another doctor may have answered meanwhile


SAY = {"today": "Call the patient: come today", "week": "Call the patient: come this week", "refill": "Tell the patient: the refill is ordered", "line": "Tell the patient the doctor's answer"}


def _locked(conn, call_id) -> dict:
    """The patient's chart, then the call: two doctors answer one after the other, and a join waits."""
    pid = conn.execute("SELECT patient_id FROM patient_calls WHERE call_id = %s", (call_id,)).fetchone()
    if not pid:
        raise HTTPException(404, "call not found")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (pid["patient_id"],))
    return conn.execute(f"{_ROWS} WHERE c.call_id = %s", (call_id,)).fetchone()


def _take_back(conn, user, call_id, why: str, keep=()) -> set:
    """A new answer replaces the one before: what the staff were asked to do is not wanted any more. keep: the medicines the new answer orders again; returned are those of them that need
    nothing more, because the earlier order of this call stands or has been called in."""
    conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s WHERE call_id = %s AND status = 'open' AND kind = 'call'", (user["sub"], why, call_id))
    settled, over = set(), []
    for t in {t["refill_of"]: t for t in conn.execute("SELECT * FROM tasks WHERE call_id = %s AND kind = 'rx' ORDER BY created_at FOR UPDATE", (call_id,)).fetchall()}.values():      # the newest of each line
        ordered, off = t["title"].startswith("Refill"), med_list.not_wanted(t)
        if str(t["refill_of"]) not in keep:
            over += [t] if ordered else []
        elif not ordered and t["status"] == "open" and not t["due_on"]:      # nobody has cancelled it at the pharmacy yet: it stands
            conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s", (user["sub"], why, t["task_id"]))
            settled.add(str(t["refill_of"]))
        elif ordered and t["status"] in ("open", "done"):
            if off:
                conn.execute("UPDATE tasks SET detail = concat_ws(E'\n', detail, concat(current_date, ' WANTED AFTER ALL: the doctor has ordered it again.')) WHERE task_id = %s", (t["task_id"],))
            settled.add(str(t["refill_of"]))
    med_list.refills_over(conn, user, over, why)
    return settled


def reopen(conn, user, call_id, why: str, refills=False):
    """What the answer rested on is over: a doctor has to look again. refills: what was ordered with it is taken back, too."""
    if refills:
        _take_back(conn, user, call_id, why)
    else:
        conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s WHERE call_id = %s AND status = 'open' AND kind = 'call'", (user["sub"], why[:500], call_id))
    conn.execute("INSERT INTO call_answers (call_id, answer, words, answered_by) VALUES (%s, 'again', %s, %s)", (call_id, trim(" ".join(why.split())[:500]), user["sub"]))


@app.post("/calls/{call_id}/answer", status_code=201)
def answer_call(call_id: UUID, body: Answer, user=Depends(auth.require_role("provider")), conn=conn_for):
    c = _locked(conn, call_id)
    if body.answer_id and conn.execute("SELECT 1 FROM call_answers WHERE answer_id = %s AND call_id = %s AND answered_by = %s", (body.answer_id, call_id, user["sub"])).fetchone():
        return c      # it had arrived
    if c["answer_id"] != body.was:
        raise HTTPException(409, (f"{c['doctor']} has answered this call meanwhile. Nothing was sent: look at that first" if c["answer"] != "again" else "this call has changed: look at it again") if c["answer_id"] else "this call has changed: reload the page")
    if c["answer"] == "mistake":
        raise HTTPException(409, "this call was taken off this chart: it was not this patient's")
    words = trim(" ".join((body.words or "").split())) or None
    if body.answer == "line" and not words:
        raise HTTPException(422, "write the answer first")
    if body.answer == "booked" and not (c["starts_at"] and c["booking"] in ("scheduled", "checked-in")) and not conn.execute(
            "SELECT 1 FROM appointments WHERE patient_id = %s AND status = 'scheduled' AND starts_at::date >= current_date", (c["patient_id"],)).fetchone():
        raise HTTPException(409, "there is no booking to leave as it is: say when the patient should come")
    if body.answer == "refill" and not body.refills:
        raise HTTPException(422, "choose what is refilled")
    if body.refills and body.answer in ("callback", "booked"):
        raise HTTPException(422, "a refill goes with an answer to the patient")
    refills = _refills(conn, c, body.refills)
    conn.execute("INSERT INTO call_answers (answer_id, call_id, answer, words, refills, answered_by) VALUES (%s, %s, %s, %s, %s, %s)",
                 (body.answer_id or uuid.uuid4(), call_id, body.answer, words, Jsonb([{k: r[k] for k in ("med_id", "line", "despite")} for r in refills]), user["sub"]))
    if body.answer == "callback":
        if c["answer"] not in OPEN:
            _take_back(conn, user, call_id, "the doctor calls the patient instead")
        return conn.execute(f"{_ROWS} WHERE c.call_id = %s", (call_id,)).fetchone()
    before = conn.execute("SELECT count(*) AS n FROM call_answers WHERE call_id = %s AND answer NOT IN ('callback', 'again')", (call_id,)).fetchone()["n"] > 1      # the one just written, and an earlier one
    settled = _take_back(conn, user, call_id, "the doctor has answered this call again", {r["med_id"] for r in refills}) if before else set()
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    called = f"The patient called on {_day(conn, c['taken_at'])}: \u201c{c['said']}\u201d"
    for r in refills:
        if r["med_id"] not in settled and _send_rx(user, r["med"]) != "sent":
            t = _task(conn, c["patient_id"], None, "rx", med_list.rx_title(r["med"]).replace("Prescription", "Refill", 1), r["med"]["eye"], "technician",
                      detail=f"REFILL ordered by {who} on the phone, exactly as it stands on the medication list. {called}" + "".join(f"\nOrdered in spite of: {x}" for x in r["despite"]) +
                             "\nElectronic prescribing is not live. Print it for the physician's signature or call it in under the physician's authority; close with the pharmacy and how it was sent.")
            conn.execute("UPDATE tasks SET call_id = %s, refill_of = %s WHERE task_id = %s", (call_id, r["med"]["med_id"], t))
    if body.answer in SAY or refills or before and c["answer"] != "again":      # before: the patient may have been told something else. Asked again and it stays as it was: nothing to tell
        lines = [f"{who}: \u201c{words}\u201d" if words else f"Answer of {who}.", called, f"Number: {c['call_back'] or 'none on the chart'}"]
        if refills:
            lines.append(f"Refill ordered: {'; '.join(r['line'] for r in refills)}")
        if c["starts_at"] and c["booking"] == "scheduled":
            lines.append(f"Booked for {_day(conn, c['starts_at'])}" + (": move that booking if it is later than the doctor wants." if body.answer in ("today", "week") else "."))
        if before:
            lines.append("This replaces an earlier answer, which the patient may have heard already.")
        soon = body.answer == "today" or c["urgent"]
        title = SAY.get(body.answer) or ("Tell the patient: the refill is ordered" if refills else "The doctor changed the answer to a call: nothing more to do for the patient unless you had told them otherwise")
        t = _task(conn, c["patient_id"], None, "call", title, None, "frontdesk", due=db.today(conn), detail="\n".join(lines), urgent=soon)
        conn.execute("UPDATE tasks SET call_id = %s WHERE task_id = %s", (call_id, t))
    return conn.execute(f"{_ROWS} WHERE c.call_id = %s", (call_id,)).fetchone()


def _day(conn, at) -> str:
    return conn.execute("SELECT to_char(%s::timestamptz, 'FMMon FMDD, FMHH12:MI AM') AS d", (at,)).fetchone()["d"]


def _refills(conn, c: dict, wanted: list[Refill]) -> list[dict]:
    """The lines as they stand on the list now. Stopped, changed or newly forbidden since the screen was drawn: nothing is ordered, and it says why."""
    if not wanted:
        return []
    lists, out = chart_lists(conn, c["patient_id"], active_only=True), []
    for w in {x.med_id: x for x in wanted}.values():
        m = next((m for m in lists["medications"] if m["med_id"] == w.med_id), None)
        if not m or med_list.label(m) != w.line:
            raise HTTPException(409, f"{w.line} is not on the medication list any more as it stood here. Nothing was sent: look at the medicines again")
        stops = [a["message"] for a in _alerts(lists, m, c["dob"], db.today(conn), c["said"]) if a["severity"] == "stop"]
        if new := [s for s in stops if s not in w.despite]:
            raise HTTPException(409, {"code": "drug_alert", "med_id": str(w.med_id), "alerts": new, "message": "Not ordered. " + " ".join(new)})
        out.append({"med": m, "med_id": str(m["med_id"]), "line": w.line, "despite": stops})
    return out


class Mistake(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/calls/{call_id}/mistake", status_code=201)
def not_this_patient(call_id: UUID, body: Mistake, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Written on the wrong chart, or twice. It leaves the lists and stays on file with the reason; once a doctor has answered it is theirs to answer again."""
    c = _locked(conn, call_id)
    if c["answer"]:
        raise HTTPException(409, "a doctor has answered this call already: ask them")
    conn.execute("INSERT INTO call_answers (call_id, answer, words, answered_by) VALUES (%s, 'mistake', %s, %s)", (call_id, body.reason, user["sub"]))
    return {"call_id": call_id}


# ---------- the front desk's part (main.task_done) ----------

# the patient is here now, or was here after the answer, and did not leave unseen
_CAME = ("EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = %(p)s AND e.status <> 'cancelled' AND (e.created_at > %(on)s OR e.status IN ('queued', 'in-progress') AND e.date_of_service = current_date) "
         "AND NOT EXISTS (SELECT 1 FROM appointments x WHERE x.encounter_id = e.encounter_id AND x.status = 'left'))")


def told(conn, user, t: dict):
    """The front desk closes "come today" / "come this week" as done. Without a booking that is still ahead nobody would notice that the patient never came: it is refused. Booked later than the
    doctor asked for: the call is asked again."""
    if t["kind"] != "call" or not t["call_id"] or t["title"] not in (SAY["today"], SAY["week"]):
        return
    days = 0 if t["title"] == SAY["today"] else WEEK
    r = conn.execute(f"SELECT {_CAME} AS came, (SELECT min(a.starts_at) FROM appointments a WHERE a.patient_id = %(p)s AND a.status = 'scheduled' AND a.starts_at > now() - interval '30 minutes') AS booked", {"on": t["created_at"], "p": t["patient_id"]}).fetchone()
    if r["came"]:
        return
    if not r["booked"]:
        raise HTTPException(409, "the patient has no appointment ahead: book it on the schedule first. If they will not come or could not be reached, press Not reached and say why: the doctors see the call again")
    if conn.execute("SELECT %s::timestamptz::date - %s::timestamptz::date AS n", (r["booked"], t["created_at"])).fetchone()["n"] > days:
        reopen(conn, user, t["call_id"], f"{'Come today' if days == 0 else 'Come this week'} was asked for on {_day(conn, t['created_at'])}, but the patient is booked for {_day(conn, r['booked'])}. Is that soon enough?")


def held(conn, t: dict, check_on: dt.date):
    """ "Try again later": later today, when the doctor said today. The call must not disappear from the desk for days."""
    if t["kind"] == "call" and (check_on - db.today(conn)).days > (0 if t["title"] == SAY["today"] else 3):
        raise HTTPException(422, "the doctor said today: try again later today, or press Not reached and the doctors see the call again" if t["title"] == SAY["today"] else "try again within 3 days")


def not_reached(conn, user, t: dict, said: str):
    if t["kind"] == "call" and t["call_id"]:
        reopen(conn, user, t["call_id"], f"{conn.execute('SELECT full_name FROM users WHERE user_id = %s', (user['sub'],)).fetchone()['full_name']}: not reached or not done. {said}")


def booking_over(conn, user, a: dict, what: str):
    """The booking `a` (as it was) was missed, cancelled, left or put off: a call that was answered with "come" or "the booking is fine" rested on it, unless the desk still has the task, the
    patient has been here since, or another booking is as early."""
    for c in conn.execute(f"SELECT c.call_id FROM patient_calls c {_NEWEST} WHERE c.patient_id = %(p)s AND c.taken_at > now() - interval '30 days' AND w.answer IN ('today', 'week', 'booked') "
                          "AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.call_id = c.call_id AND t.kind = 'call' AND t.status = 'open') "
                          "AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = c.patient_id AND e.status <> 'cancelled' AND e.created_at > c.taken_at AND NOT EXISTS (SELECT 1 FROM appointments x WHERE x.encounter_id = e.encounter_id AND x.status = 'left')) "
                          "AND NOT EXISTS (SELECT 1 FROM appointments n WHERE n.patient_id = c.patient_id AND n.appointment_id <> %(a)s AND n.status IN ('scheduled', 'checked-in') AND n.starts_at::date BETWEEN current_date AND %(d)s::timestamptz::date)",
                          {"p": a["patient_id"], "a": a["appointment_id"], "d": a["starts_at"]}).fetchall():
        reopen(conn, user, c["call_id"], what)


def separated(conn, user, j: dict):
    """Two charts were joined by mistake and are separate again (separate_charts.py): what was answered or done about a call meanwhile may have reached the other person."""
    for c in conn.execute(f"SELECT c.call_id, w.answer, w.doctor FROM patient_calls c {_NEWEST} WHERE c.patient_id IN (%(k)s, %(o)s) AND w.answer NOT IN ('again', 'callback', 'mistake') AND (w.answered_at > %(at)s "
                          "OR EXISTS (SELECT 1 FROM tasks t WHERE t.call_id = c.call_id AND (t.created_at > %(at)s OR t.done_at > %(at)s)))", {"k": j["kept"], "o": j["other"], "at": j["joined_at"]}).fetchall():
        reopen(conn, user, c["call_id"], f"Two charts had been joined by mistake when this was answered ({c['doctor']}: {WAS[c['answer']]}). The other person may have been told, or the refill may have been the other one's: answer again.", refills=True)


WAS = {"today": "come today", "week": "come this week", "refill": "refill", "line": "a line to the patient", "spoke": "spoken with them", "booked": "the booking is fine"}
