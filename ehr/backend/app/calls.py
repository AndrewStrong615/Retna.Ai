"""A patient's phone call reaches the doctor, and the doctor's answer reaches the front desk (migration 051).

Before, a call could only become a booking: "right eye very painful since last night, had a shot 2 days ago" was on nobody's list. Now whoever is on the
phone writes one line on the patient's page and says with one press whether something is wrong with the eye or it can wait; words that are known to be bad
(call_words.py; an eye doctor must confirm that list) put it first whatever was pressed. It stands on the doctors' lists until a doctor answers, with what
they need beside it (last visit, last treatment and how long ago, medicines, allergies, the number). The answer becomes a task of the front desk: tell the
patient, and for "come today" or "come this week" also book them. A refill is only a line that stands on the medication list, checked like every
prescription; the staff call it in, the app sends nothing. An order stands until a doctor takes it back or stops the medicine, whatever else is answered.
Nothing is ever closed by silence: an unanswered call only gets older and "I will call" keeps it open. What an answer rested on may end: nobody reached the
patient, the booking was missed, cancelled or put off, two charts were separated. Then the call is asked again (reopen: an answer 'again' that says why).
"""
import datetime as dt
import re
import uuid
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db, drug_check, med_list, said_risks, scribe_review, told_meds, treatments
from .call_words import AFTER_TREATMENT, ordinary, worrying
from .main import FRONT, _patient_exists, _send_rx, _task, app, chart_lists, conn_for
from .textcheck import required_text, trim

DESK = tuple(r for r in FRONT if r != "provider")      # who writes a call down; a doctor on the phone needs nobody's answer
AGAIN_AFTER = dt.timedelta(minutes=60)      # "I will call" was pressed, or "come today", and an hour later it has not happened
WEEK = 7
OPEN = (None, "callback", "again")      # the newest answer: a doctor still has to answer


# the patient has been here since the answer, or came between the call and the answer (or into a visit that was open before) and is still here or was signed since; and did not leave unseen: a visit of an earlier day that nobody began with counts as that
_CAME = ("EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = {p} AND e.status <> 'cancelled' AND NOT (e.status = 'queued' AND e.date_of_service < current_date) "
         "AND (e.created_at > {answered} OR (e.status IN ('queued', 'in-progress') AND e.date_of_service = current_date OR e.signed_at > {answered}) "
         "AND (e.created_at > {taken} OR EXISTS (SELECT 1 FROM appointments j WHERE j.encounter_id = e.encounter_id AND (j.appointment_id = c.appointment_id OR j.created_at > c.taken_at)))) "
         "AND NOT EXISTS (SELECT 1 FROM appointments x WHERE x.encounter_id = e.encounter_id AND x.status = 'left'))")


def _treated(conn, patient_id) -> str | None:
    """ "treated 2 days ago": the last treatment on the chart, if it was lately."""
    n = conn.execute("SELECT current_date - max(done_on) AS n FROM treatments WHERE patient_id = %s AND removed_at IS NULL AND done_on <= current_date", (patient_id,)).fetchone()["n"]
    return f"treated {_ago(n)}" if n is not None and n <= AFTER_TREATMENT else None


def _ago(days: int) -> str:
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"


class Said(BaseModel):
    model_config = ConfigDict(extra="forbid")
    said: str = Field(max_length=500)
    booked: bool = False                         # the reason typed into a booking, not a call


@app.post("/patients/{patient_id}/calls/check")
def check_call(patient_id: UUID, body: Said, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """While the call or the reason of a booking is being typed: which words put it first whatever is pressed, a treatment lately, and `ask`: a reason that may be a complaint nobody
    has a word for, so the desk says with one press what it is. Saves nothing."""
    _patient_exists(conn, patient_id)
    lately = _treated(conn, patient_id)
    first = worrying(body.said, booked=body.booked, treated=bool(lately))
    return {"first": first, "treated": lately, **({"ask": not first and not ordinary(body.said, bool(lately))} if body.booked else {})}


class CallIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call_id: UUID                                # made by the page, once per call: sent again after a lost answer it is the same call
    said: required_text(3, 500)
    phone: str | None = Field(None, max_length=40)
    can_wait: bool = False                       # they pressed "Can wait": nothing is wrong with the eye. Words that are known to be bad count more


@app.post("/patients/{patient_id}/calls", status_code=201)
def take_call(patient_id: UUID, body: CallIn, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    _patient_exists(conn, patient_id)
    said = " ".join(body.said.split())
    words = worrying(said)
    urgent = bool(words) or not body.can_wait
    if urgent and (lately := _treated(conn, patient_id)):
        words.append(lately)
    conn.execute("INSERT INTO patient_calls (call_id, patient_id, said, phone, urgent, words, taken_by) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (call_id) DO NOTHING",
                 (body.call_id, patient_id, said, trim(body.phone or "") or None, urgent, words, user["sub"]))
    c = conn.execute("SELECT * FROM patient_calls WHERE call_id = %s AND patient_id = %s AND said = %s AND taken_by = %s AND (urgent OR %s)", (body.call_id, patient_id, said, user["sub"], body.can_wait)).fetchone()
    if not c:
        raise HTTPException(409, "this call was saved before with other words or for another patient: look at the patient's calls first")
    return c


_NO_NEWS = {"after an operation or injection", "sudden or getting worse", "something is wrong"}      # beside a complaint that is on the doctors' lists at this moment
# seen since the call: signed for good, whatever was booked for it
_SEEN = "EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = c.patient_id AND e.created_at > c.taken_at AND e.status <> 'cancelled')"


def from_booking(conn, user, a: dict, eye: bool = False, task_id=None) -> bool:
    """The reason typed into a new booking says something worrying, or the desk pressed "Eye problem" (eye): the doctors see it now, not on the day. Not when a doctor books, and not when they have
    this already: these are the words of the call they answered (task_id: booked()), or a call of the last week stands on their lists and says the same, or was answered with "come" and the patient
    has not come in since. True: a call was made."""
    lately = _treated(conn, a["patient_id"])
    words, eyes = worrying(a["reason"], booked=True, treated=bool(lately)), scribe_review.sides(a["reason"] or "")
    said = trim(a["reason"] or "")[:500]
    if not (words or eye) or user["role"] == "provider" or not said:
        return False
    if task_id and conn.execute("SELECT 1 FROM tasks t JOIN patient_calls c USING (call_id, clinic_id) WHERE t.task_id = %s AND starts_with(c.said, %s)", (task_id, trim(a["reason"]))).fetchone():
        return False
    for c in conn.execute(f"SELECT c.said, c.urgent, c.words, w.answer, {_WAITS} AS waits, {_SEEN} AS seen, %s::timestamptz::date = current_date AS soon FROM patient_calls c LEFT JOIN appointments a ON a.appointment_id = c.appointment_id {_NEWEST} WHERE c.patient_id = %s AND c.taken_at > now() - interval '7 days'", (a["starts_at"], a["patient_id"])).fetchall():
        news, had = set(words) - _NO_NEWS, set(c["words"])
        known = set(words) <= had if words else c["said"].strip('"').lower() == said.lower()      # no word to compare: only the same sentence is no news
        if not c["urgent"] or (theirs := scribe_review.sides(c["said"])) and eyes - theirs:      # the other eye is news
            continue
        if c["waits"] and (news and news <= had or known) or not c["seen"] and (c["answer"] == "today" and c["soon"] and not eye and news <= had or c["answer"] in ("today", "week") and known):
            return False
    conn.execute("INSERT INTO patient_calls (call_id, patient_id, said, urgent, words, appointment_id, taken_by) VALUES (%s, %s, %s, true, %s, %s, %s)",
                 (uuid.uuid4(), a["patient_id"], said if len(said) > 2 else f'"{said}"', [*words, *([lately] if lately else [])], a["appointment_id"], user["sub"]))
    return True


# ---------- the lists ----------

_NEWEST = ("LEFT JOIN LATERAL (SELECT w.answer_id, w.answer, w.words AS answer_words, w.refills, w.answered_at, w.answered_by, u.full_name AS doctor FROM call_answers w JOIN users u ON u.user_id = w.answered_by "
           "WHERE w.call_id = c.call_id ORDER BY w.answered_at DESC LIMIT 1) w ON true")
# whose patient: the doctor of the booking, else of the last signed visit, else of the next booking; only one who can still sign in
_DOCTOR = ("(SELECT user_id FROM users WHERE disabled_at IS NULL AND role = 'provider' AND user_id = coalesce(a.provider_id, "
           "(SELECT e.provider_id FROM encounters e WHERE e.patient_id = c.patient_id AND e.status IN ('signed', 'billed') ORDER BY e.date_of_service DESC, e.signed_at DESC LIMIT 1), "
           "(SELECT n.provider_id FROM appointments n WHERE n.patient_id = c.patient_id AND n.status IN ('scheduled', 'checked-in') ORDER BY n.starts_at LIMIT 1)))")
# The words of a booking are seen with its visit: from check-in on the patient stands on the lists of visits, and once it is signed nobody has to answer them any more. Looked up, never written down:
# "left" or a cancelled visit, and the call is back by itself. So it is when nobody has begun with them after an hour, or the day is over: they may have gone home, and nobody pressed "Left".
# What is asked anew after they came (a refill could not be told, say) is not covered by the visit: it waits for its own answer
_AT_VISIT = ("(EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = a.encounter_id AND (e.status IN ('signed', 'billed') OR a.status = 'checked-in' AND e.date_of_service = current_date "
             f"AND (e.status = 'in-progress' OR e.created_at > now() - interval '{AGAIN_AFTER.seconds // 60} minutes')) "
             "AND NOT EXISTS (SELECT 1 FROM call_answers x WHERE x.call_id = c.call_id AND x.answer = 'again' AND x.answered_at > e.created_at)))")
_WAITS = f"(w.answer IS NULL OR w.answer IN ('callback', 'again')) AND NOT {_AT_VISIT}"
_ROWS = (f"SELECT c.*, w.*, a.starts_at, a.status AS booking, p.first_name, p.last_name, p.dob, coalesce(c.phone, p.phone) AS call_back, p.language, p.needs_interpreter, "
         f"t.full_name AS taken_by_name, {_DOCTOR} AS doctor_id, "
         # what comes after somebody on the phone: the patient has come in since, or is booked for today with these words
         f"{_CAME.format(p='c.patient_id', answered='coalesce(w.answered_at, c.taken_at)', taken='coalesce(w.answered_at, c.taken_at)')} AS came, {_AT_VISIT} AS at_visit, coalesce(a.status = 'scheduled' AND a.starts_at::date = current_date, false) AS coming, "
         "(SELECT min(k.created_at) FROM tasks k WHERE k.call_id = c.call_id AND k.kind = 'call' AND k.role <> 'provider' AND k.status = 'open' AND k.news IS NULL AND (k.urgent OR w.answer = 'week') AND coalesce(k.due_on, current_date) <= current_date "
         # booked or here since the answer: then somebody has spoken with them
         "AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = c.patient_id AND e.created_at > w.answered_at AND e.status <> 'cancelled' AND NOT EXISTS (SELECT 1 FROM appointments x WHERE x.encounter_id = e.encounter_id AND x.status = 'left')) "
         "AND NOT EXISTS (SELECT 1 FROM appointments n WHERE n.patient_id = c.patient_id AND n.created_at > w.answered_at AND n.status IN ('scheduled', 'checked-in') AND (w.answer = 'week' OR n.starts_at::date <= current_date))) AS not_told, "
         "EXISTS (SELECT 1 FROM call_answers x WHERE x.call_id = c.call_id AND x.answer = 'today') AS same_day, "
         "(SELECT string_agg(k.resolution, ' ' ORDER BY k.done_at) FROM tasks k WHERE k.call_id = c.call_id AND k.kind = 'call' AND k.status = 'done') AS desk_said "
         f"FROM patient_calls c JOIN patients p USING (patient_id, clinic_id) JOIN users t ON t.user_id = c.taken_by LEFT JOIN appointments a ON a.appointment_id = c.appointment_id {_NEWEST} ")


def _public(r: dict, now: dt.datetime) -> dict:
    """state: waiting (nobody has answered, or it is asked again), callback (a doctor said "I will call"), told ("come today", but nobody has reached the patient for an hour, or "come this week" for a week), answered.
    first: worrying, or a doctor has said "today" before."""
    waiting = r["answer"] in OPEN and not r["at_visit"]
    r["state"] = "callback" if r["answer"] == "callback" and waiting else "waiting" if waiting else "told" if r["not_told"] and now - r["not_told"] > {"today": AGAIN_AFTER, "week": dt.timedelta(days=WEEK)}.get(r["answer"], dt.timedelta.max) else "answered"
    r["first"] = (r.pop("same_day") or r["urgent"]) and (r["state"] in ("waiting", "told") or r["state"] == "callback" and now - r["answered_at"] > AGAIN_AFTER)
    r["refills"] = [{"med_id": x["med_id"], "line": x["line"]} for x in r["refills"] or []]      # the warnings a doctor went past name diseases: not for every role, and not needed here
    return r


# The refills that a doctor sees beside call c and can still take back. Not called in yet: whichever call ordered them. Called in: those of this call, or that an answer to this call ordered as well while they were still to be called in
_STANDS = ("t.kind = 'rx' AND t.refill_of IS NOT NULL AND starts_with(t.title, 'Refill') AND t.refill_off IS NULL AND (t.status = 'open' OR t.status = 'done' AND (t.call_id = c.call_id OR EXISTS (SELECT 1 FROM call_answers x "
           "WHERE x.call_id = c.call_id AND x.answered_at BETWEEN t.created_at AND t.done_at AND x.refills @> jsonb_build_array(jsonb_build_object('med_id', t.refill_of)))))")


def _orders(conn, rows: list[dict]) -> None:
    """Beside each call, `ordered`: the patient's refills by phone that stand, seen from this call (_STANDS)."""
    found = conn.execute(f"SELECT c.call_id AS seen_from, t.refill_of, t.title, t.status FROM tasks t JOIN patient_calls c USING (patient_id, clinic_id) WHERE c.call_id = ANY(%s) AND {_STANDS} ORDER BY t.created_at", ([r["call_id"] for r in rows],)).fetchall()
    for r in rows:
        r["ordered"] = [{"med_id": t["refill_of"], "line": med_list.refilled(t), "sent": t["status"] == "done"} for t in found if t["seen_from"] == r["call_id"]]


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
            "medicines": [{"med_id": m["med_id"], "line": med_list.label(m), "use": told_meds.used(m), "alerts": _alerts(lists, m, r["dob"], today, r["said"])} for m in lists["medications"]],
            "allergies": [a["substance"] for a in lists["allergies"]], "problems": [f"{x['description']}{'' if x['eye'] in (None, 'NA') else ' ' + x['eye']}" for x in lists["problems"]]}


@app.get("/calls")
def calls(brief: bool = False, patient_id: UUID | None = None, call_id: Annotated[list[UUID], Query(max_length=50)] = [], user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Every call that waits for a doctor, and every "come today" that the patient has not heard for an hour. First the worrying ones; among them whoever is on the phone before
    patients who have come in since or are booked for today, then the doctor's own patients, then by age.
    call_id: only these calls, as they stand now, answered or not, with `given`: the reader's own answers (a doctor changes an answer; a page asks whether its answer arrived)."""
    now = conn.execute("SELECT now() AS t").fetchone()["t"]
    rows = [_public(r, now) for r in conn.execute(f"{_ROWS} WHERE (c.call_id = ANY(%(c)s) OR cardinality(%(c)s::uuid[]) = 0 AND ({_WAITS} OR w.answer IN ('today', 'week') AND EXISTS (SELECT 1 FROM tasks k WHERE k.call_id = c.call_id AND k.kind = 'call' AND k.status = 'open'))) AND (%(p)s::uuid IS NULL OR c.patient_id = %(p)s) ORDER BY c.taken_at", {"p": patient_id, "c": call_id}).fetchall()]
    rows = [r for r in rows if call_id or r["state"] != "answered"]
    given = conn.execute("SELECT call_id, answer_id FROM call_answers WHERE call_id = ANY(%s) AND answered_by = %s", (call_id, user["sub"])).fetchall()
    names = {d["user_id"]: d["full_name"] for d in conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider'").fetchall()}
    audit.read(conn, "patients", rows, "patient_id")
    audit.read(conn, "patient_calls", rows, "call_id")
    _orders(conn, rows)
    for r in rows:
        r["whose"] = names.get(r["doctor_id"])
        r["mine"] = r["doctor_id"] is None or str(r["doctor_id"]) == user["sub"]
        if call_id:
            r["given"] = [g["answer_id"] for g in given if g["call_id"] == r["call_id"]]
        if user["role"] == "provider" and not brief:
            r["beside"] = _beside(conn, r)
        r.pop("dob")
    return sorted(rows, key=lambda r: (not r["first"], r["state"] == "told", not r["urgent"], r["came"] or r["coming"], not r["mine"], r["taken_at"]))      # told: answered already, the desk is late


def of_patient(conn, patient_id) -> list[dict]:
    """All calls of one patient with every answer, newest first (the chart)."""
    now = conn.execute("SELECT now() AS t").fetchone()["t"]
    rows = conn.execute(f"SELECT x.*, EXISTS (SELECT 1 FROM appointments a JOIN encounters e ON e.encounter_id = a.encounter_id WHERE a.appointment_id = x.appointment_id AND e.status IN ('signed', 'billed')) AS seen_at_visit "
                        f"FROM ({_ROWS} WHERE c.patient_id = %s) x ORDER BY x.taken_at DESC", (patient_id,)).fetchall()
    past = conn.execute("SELECT w.call_id, w.answer_id, w.answer, w.words, w.refills, w.answered_at, u.full_name AS doctor FROM call_answers w JOIN patient_calls c USING (call_id, clinic_id) JOIN users u ON u.user_id = w.answered_by "
                        "WHERE c.patient_id = %s ORDER BY w.answered_at", (patient_id,)).fetchall()
    audit.read(conn, "call_answers", past, "answer_id")
    for w in past:
        w["refills"] = [{"med_id": x["med_id"], "line": x["line"]} for x in w["refills"]]
    _orders(conn, rows)
    drop = ("dob", "first_name", "last_name", "language", "needs_interpreter")
    return [{**{k: v for k, v in _public(r, now).items() if k not in drop}, "answers": [w for w in past if w["call_id"] == r["call_id"]]} for r in audit.read(conn, "patient_calls", rows, "call_id")]


# ---------- the answer ----------

def _alerts(lists: dict, m: dict, born, today, said: str) -> list[dict]:
    """The drug check of one more bottle of a line on the list, with what the patient said on the phone: what a label rules out ("stop") and the quiet lines."""
    line = {"name": m["name"], "eye": m["eye"], "sig": m["sig"]}
    found = said_risks.alerts(lists, said, [line]) + drug_check.pairs([line], [x for x in lists["medications"] if x["med_id"] != m["med_id"]]) + drug_check.ages([line], born, today)
    return [{"severity": a["severity"], "message": a["message"]} for a in found]


def _reason(message: str) -> str:
    """What a warning rests on, however it was learned: an asthma named on the phone and written on the chart later is the same one."""
    m = re.search(r"allergy to (.+?)(?: said today| \(|;|$)", message)
    return m[1].lower() if m else message.partition(": ")[2].split(" (said today")[0]


DESPITE = "Ordered in spite of: "


def _against(conn, t: dict) -> str | None:
    """What the chart says NOW against this refill (its task) that no doctor had before them when they ordered it."""
    m = conn.execute("SELECT m.*, p.dob FROM medications m, patients p WHERE m.med_id = %s AND p.patient_id = %s", (t["refill_of"], t["patient_id"])).fetchone()
    lists = {n: conn.execute(f"SELECT * FROM {n} WHERE patient_id = %s AND {on}", (t["patient_id"],)).fetchall()      # not an opened chart: the technician reads one sentence, in a list that is logged
             for n, on in (("allergies", "removed_at IS NULL"), ("problems", "status = 'active'"), ("medications", "status = 'active'"))}
    known = {_reason(x) for a in conn.execute("SELECT w.refills FROM call_answers w JOIN patient_calls c USING (call_id, clinic_id) WHERE c.patient_id = %s AND w.answered_at >= %s", (t["patient_id"], t["created_at"])).fetchall()
             for r in a["refills"] if r["med_id"] == str(t["refill_of"]) or r["line"] == med_list.refilled(t) for x in r["despite"]}
    known |= {_reason(x.removeprefix(DESPITE)) for x in (t["detail"] or "").splitlines() if x.startswith(DESPITE)}      # ordered at a visit (med_list.refill): what the physician confirmed there
    return " ".join(a["message"] for a in (_alerts(lists, m, m["dob"], db.today(conn), "") if m else []) if a["severity"] == "stop" and _reason(a["message"]) not in known) or None


def gone_past(lists: dict, m: dict, born, today, said: str, accepted) -> list[str]:
    """What a label says against one more bottle of this line, of all the warnings (messages) that the physician went past at signing: a refill of latanoprost has nothing to do with the one about timolol."""
    known = {_reason(x) for x in accepted}
    return [a["message"] for a in _alerts(lists, m, born, today, said) if a["severity"] == "stop" and _reason(a["message"]) in known]


def wait(conn, tasks: list[dict]) -> None:
    """Beside each refill that is still to be called in, `wait` (_against). Looked up with every reading of the list, so it holds whatever way the allergy or the disease came onto the chart (typed,
    signed, joined charts), and it is over when that is."""
    for t in tasks:
        if t["refill_of"] and t["status"] == "open" and t["title"].startswith("Refill"):
            t["wait"] = _against(conn, t)


def called_in(conn, t: dict) -> dict:
    """The technician closes a refill as sent although the chart speaks against it (perhaps the asthma was written down while they were on the phone): the doctors hear of it at once."""
    if not t["refill_of"] or not t["title"].startswith("Refill") or not (why := _against(conn, t)):
        return t
    _task(conn, t["patient_id"], None, "clinical", f"Called in, but the chart speaks against it: {med_list.refilled(t)}"[:300], t["eye"], "provider", due=db.today(conn), urgent=True,
          detail=f"{why} Closed as sent: {t['resolution']}. Stop the medicine on the chart if it must not be used (the pharmacy and the patient are then told), or close this.")
    return {**t, "note": f"Closed as sent, and the doctors have been told, because the chart speaks against it: {why} Ask one now."}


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
    lost: list[UUID] = Field([], max_length=20)                # answer_ids of this page that got no reply: if one had arrived, this one corrects it


SAY = {"today": "Call the patient: come today", "week": "Call the patient: come this week", "line": "Tell the patient the doctor's answer"}


def _locked(conn, call_id) -> dict:
    """The patient's chart, then the call: two doctors answer one after the other, and a join waits."""
    pid = conn.execute("SELECT patient_id FROM patient_calls WHERE call_id = %s", (call_id,)).fetchone()
    if not pid:
        raise HTTPException(404, "call not found")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (pid["patient_id"],))
    return conn.execute(f"{_ROWS} WHERE c.call_id = %s", (call_id,)).fetchone()


def _off_the_desk(conn, user, call_id, why: str):
    """What the front desk was to tell the patient is not the answer any more. Refills are a task of their own (med_list.refill_news)."""
    conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s WHERE call_id = %s AND status = 'open' AND kind = 'call' AND news IS NULL", (user["sub"], why[:500], call_id))


def reopen(conn, user, call_id, why: str):
    """What the answer rested on is over: a doctor has to look again."""
    _off_the_desk(conn, user, call_id, why)
    conn.execute("INSERT INTO call_answers (call_id, answer, words, answered_by) VALUES (%s, 'again', %s, %s)", (call_id, trim(" ".join(why.split())[:500]), user["sub"]))


def joined(conn, user, appointment_id, signed: bool):
    """Checked in to a visit that was there before: the doctor may be in it without these words, or has signed without them. Being at that visit is no answer: the call is asked again, in so many words."""
    for c in conn.execute(f"SELECT c.call_id FROM patient_calls c {_NEWEST} WHERE c.appointment_id = %s AND (w.answer IS NULL OR w.answer IN ('callback', 'again'))", (appointment_id,)).fetchall():
        reopen(conn, user, c["call_id"], "Today's visit was signed before the desk checked them in with these words. Were they seen for this?" if signed else
               "The desk checked them in to a visit that was open before these words came. Look at them before you sign it.")


@app.post("/calls/{call_id}/answer", status_code=201)
def answer_call(call_id: UUID, body: Answer, user=Depends(auth.require_role("provider")), conn=conn_for):
    c = _locked(conn, call_id)
    before = conn.execute("SELECT call_id, answered_by FROM call_answers WHERE answer_id = %s", (body.answer_id,)).fetchone()
    if before and (before["call_id"], str(before["answered_by"])) == (call_id, user["sub"]):
        return _after(conn, call_id)      # it had arrived
    mine = str(c["answered_by"]) == user["sub"]
    if c["answer_id"] != body.was and not (mine and c["answer"] != "again" and c["answer_id"] in body.lost):
        raise HTTPException(409, "this call has changed: look at it again" if not c["answer_id"] or c["answer"] == "again" else
                            f"{'You have' if mine else f'{c['doctor']} has'} answered this call meanwhile{' in another window' if mine else ''}. Nothing was sent: look at that first")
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
    if body.refills and body.answer in ("callback", "booked", "spoke"):
        raise HTTPException(422, "a refill goes with an answer to the patient")
    refills = _refills(conn, c, body.refills)
    if not conn.execute("INSERT INTO call_answers (answer_id, call_id, answer, words, refills, answered_by) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (answer_id) DO NOTHING RETURNING 1",
                        (body.answer_id or uuid.uuid4(), call_id, body.answer, words, Jsonb([{k: r[k] for k in ("med_id", "line", "despite")} for r in refills]), user["sub"])).fetchone():
        raise HTTPException(409, "this answer was sent for another call already: reload the page")
    _off_the_desk(conn, user, call_id, "the doctor has answered this call again")
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    called = f"The patient called on {_day(conn, c['taken_at'])}: \u201c{c['said']}\u201d"
    # refilled exactly as it is written: "he does not use it now" is over (as in main.used_as_written)
    conn.execute("UPDATE medications SET use_kind = NULL, use_words = NULL, use_on = NULL, use_by = NULL, use_encounter = NULL WHERE med_id = ANY(%s) AND use_kind = 'not using'", ([r["med_id"] for r in refills],))
    for r in refills:
        if not _ordered_already(conn, c, r["med_id"]) and _send_rx(user, r["med"]) != "sent":
            t = _task(conn, c["patient_id"], None, "rx", med_list.refill_title(r["med"]), r["med"]["eye"], "technician",
                      detail=f"REFILL ordered by {who} on the phone, exactly as it stands on the medication list. {called}" + "".join(f"\nOrdered in spite of: {x}" for x in r["despite"]) +
                             ("\nAn earlier refill of this line is still to be cancelled at the pharmacy. This one is wanted." if med_list.to_cancel(conn, c["patient_id"], r["line"]) else "") +
                             "\nElectronic prescribing is not live. Print it for the physician's signature or call it in under the physician's authority; close with the pharmacy and how it was sent.")
            conn.execute("UPDATE tasks SET call_id = %s, refill_of = %s WHERE task_id = %s", (call_id, r["med"]["med_id"], t))
    if body.answer != "callback":
        med_list.refill_news(conn, user, c["patient_id"])
    if body.answer == "spoke":      # then they know what comes; a refill that does not come is still said by the desk
        conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = 'the doctor has spoken with them' WHERE call_id = %s AND status = 'open' AND news IS NOT NULL AND NOT EXISTS (SELECT 1 FROM jsonb_each(news) WHERE value <> 'true')", (user["sub"], call_id))
    told = conn.execute("SELECT count(*) > 0 AS any FROM tasks WHERE call_id = %s AND kind = 'call' AND status = 'done' AND news IS NULL", (call_id,)).fetchone()["any"]
    told = told and c["answer"] != "again"
    # who speaks with the patient? "I will call", "I have spoken with them": the doctor. Else the desk, if there is something to say: "the booking is fine" alone is nothing, unless they were told something else before
    news = conn.execute("SELECT detail FROM tasks WHERE patient_id = %s AND news IS NOT NULL AND status = 'open'", (c["patient_id"],)).fetchone()
    heard = [r["line"] for r in refills if not news or f"Refill ordered: {r['line']}" not in news["detail"].split("\n")]      # ordered before, and the patient knows
    if body.answer in ("today", "week", "line") or body.answer == "booked" and told or words and body.answer in ("refill", "booked") or body.answer == "refill" and heard:
        lines = [f"{who}: \u201c{words}\u201d" if words else f"Answer of {who}.", called, f"Number: {c['call_back'] or 'none on the chart'}"]
        if c["starts_at"] and c["booking"] == "scheduled":
            lines.append(f"Booked for {_day(conn, c['starts_at'])}" + (": move that booking if it is later than the doctor wants." if body.answer in ("today", "week") else "."))
        if len(heard) < len(refills):
            lines.append("The refill is a task of its own: tell them both in one call.")
        if heard:
            lines.append(f"The refill was ordered already, and the patient has heard so: {'; '.join(heard)}")
        if told:
            lines.append("This replaces an earlier answer, which the patient has heard already.")
        t = _task(conn, c["patient_id"], None, "call", SAY.get(body.answer) or ("Tell the patient: keep the booking as it is" if body.answer == "booked" else SAY["line"]), None, "frontdesk", due=db.today(conn),
                  detail="\n".join(lines), urgent=body.answer == "today" or c["urgent"] and body.answer != "booked")
        conn.execute("UPDATE tasks SET call_id = %s WHERE task_id = %s", (call_id, t))
    return _after(conn, call_id)


def _after(conn, call_id) -> dict:
    """The call as the page shows it now."""
    r = _public(conn.execute(f"{_ROWS} WHERE c.call_id = %s", (call_id,)).fetchone(), conn.execute("SELECT now() AS t").fetchone()["t"])
    _orders(conn, [r])
    return r


def _ordered_already(conn, c: dict, med_id: str) -> bool:
    """A refill of this line that nobody has called in yet, by whichever call, is this one: no second bottle. The same for one of this call that has been called in; from a later call that is a new bottle."""
    return bool(_standing(conn, c["patient_id"], med_id, c["call_id"]))


def _standing(conn, pid, med_id, call_id) -> list[dict]:
    """The refills of this line that a doctor can still take back, seen from this call. Joined charts may list the same line twice: it is one line, so its words count too."""
    m = conn.execute("SELECT * FROM medications WHERE med_id = %s AND patient_id = %s", (med_id, pid)).fetchone()
    return conn.execute(f"SELECT t.* FROM tasks t JOIN patient_calls c USING (patient_id, clinic_id) WHERE c.call_id = %s AND (t.refill_of = %s OR t.title = %s) AND {_STANDS} FOR UPDATE OF t",
                        (call_id, med_id, m and med_list.refill_title(m))).fetchall()


@app.post("/calls/{call_id}/refills/{med_id}/take-back")
def take_back(call_id: UUID, med_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The one way a refill ordered on the phone ends without the medicine being stopped: a doctor says so."""
    c = _locked(conn, call_id)
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    med_list.refills_over(conn, user, _standing(conn, c["patient_id"], med_id, call_id), f"{who} has taken it back", "the doctor has taken it back")      # pressed twice: nothing is left to take back
    return _after(conn, call_id)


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

def told(conn, user, t: dict, starts_at=None):
    """The front desk closes "come today" / "come this week" as done. Without a booking that is still ahead nobody would notice that the patient never came: it is refused. Booked later than the
    doctor asked for: the call is asked again (True). starts_at: the booking made for this; else the next one there is."""
    if t["kind"] != "call" or not t["call_id"] or t["title"] not in (SAY["today"], SAY["week"]):
        return
    days = 0 if t["title"] == SAY["today"] else WEEK
    r = conn.execute(f"SELECT {_CAME.format(p='c.patient_id', answered='%(on)s', taken='c.taken_at')} AS came, (SELECT min(a.starts_at) FROM appointments a WHERE a.patient_id = c.patient_id AND a.status = 'scheduled' "
                     "AND a.starts_at > now() - interval '30 minutes') AS booked FROM patient_calls c WHERE c.call_id = %(c)s", {"on": t["created_at"], "c": t["call_id"]}).fetchone()
    if r["came"]:
        return
    r["booked"] = starts_at or r["booked"]
    if not r["booked"]:
        raise HTTPException(409, "the patient has no appointment ahead: book it on the schedule first. If they will not come or could not be reached, press Not reached and say why: the doctors see the call again")
    if conn.execute("SELECT %s::timestamptz::date - %s::timestamptz::date AS n", (r["booked"], t["created_at"])).fetchone()["n"] > days:
        reopen(conn, user, t["call_id"], f"{'Come today' if days == 0 else 'Come this week'} was asked for on {_day(conn, t['created_at'])}, but the patient is booked for {_day(conn, r['booked'])}. Is that soon enough?")
        return True


def booked(conn, user, task_id, a: dict) -> bool:
    """Booked from the desk's task "Call the patient: come today" with the patient on the phone: the booking `a` (just made) ends the task, by the rules of told(). True: later than the doctor asked."""
    t = conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND patient_id = %s AND call_id IS NOT NULL AND title = ANY(%s) AND status = 'open' "
                     "AND (role = %s OR %s = 'admin') RETURNING *", (user["sub"], f"Booked on the phone for {_day(conn, a['starts_at'])}", task_id, a["patient_id"], [SAY["today"], SAY["week"]], user["role"], user["role"])).fetchone()
    if not t:
        raise HTTPException(409, f"Nothing was booked. {changed(conn, task_id) or 'Somebody has closed this task meanwhile'}. Look at the tasks and the patient's chart first.")
    if a["starts_at"] < dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=30):
        raise HTTPException(409, "Nothing was booked: this time has passed. Choose a later one.")
    return bool(told(conn, user, t, a["starts_at"]))


def held(conn, t: dict, check_on: dt.date):
    """ "Try again later": later today, when the doctor said today; else within 3 days, and never past a week after the answer. The call must not disappear from the desk."""
    if t["kind"] != "call":
        return
    today = db.today(conn)
    if t["title"] == SAY["today"] and check_on > today:
        raise HTTPException(422, "the doctor said today: try again later today, or press Not reached and the doctors see the call again")
    last = conn.execute("SELECT %s::timestamptz::date + 7 AS d", (t["created_at"],)).fetchone()["d"]
    if max(check_on, today) > last and t["news"] is None:
        raise HTTPException(422, "the doctor answered a week ago: press Not reached and the doctors see the call again")
    if (check_on - today).days > 3:
        raise HTTPException(422, "try again within 3 days")


NOT_ORDERED = "it could not be ordered; the doctors are asked"


def not_reached(conn, user, t: dict, said: str):
    """The task is closed as not done: a call goes back to the doctors; a refill that was not called in is not on its way (main.task_done tells the doctors)."""
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    if t["kind"] == "call" and t["call_id"]:
        reopen(conn, user, t["call_id"], f"{who}: not reached or not done. {said}" + (f" The patient does not know yet: {t['detail'].split(chr(10) + 'Number:')[0]}" if t["news"] else ""))
    elif t["refill_of"] and t["title"].startswith("Refill"):
        conn.execute("UPDATE tasks SET refill_off = %s WHERE task_id = %s", (NOT_ORDERED, t["task_id"]))      # what the technician wrote may name a disease: the doctors read it, the front desk does not
        med_list.refill_news(conn, user, t["patient_id"])


def sent_after_all(conn, user, task_id, said: str) -> dict | None:
    """The technician had the pharmacy on the phone while the refill was taken back: it is there now, so it is closed as sent, and the pharmacy has to hear that it is not wanted.
    Ordered again meanwhile: then this was that one."""
    t = conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND status = 'cancelled' AND kind = 'rx' AND refill_off IS NOT NULL AND starts_with(title, 'Refill') "
                     "AND done_by <> %s AND done_at > now() - interval '14 days' AND (role = %s OR %s = 'admin') RETURNING *", (user["sub"], said, task_id, user["sub"], user["role"], user["role"])).fetchone()
    if not t:
        return None
    if again := conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE patient_id = %s AND refill_of = %s AND kind = 'rx' AND status = 'open' AND starts_with(title, 'Refill') RETURNING *",
                             (user["sub"], said, t["patient_id"], t["refill_of"])).fetchone():
        conn.execute("UPDATE tasks SET status = 'cancelled', resolution = 'ordered again: the later one was sent' WHERE task_id = %s", (task_id,))
        return {**again, "note": called_in(conn, again).get("note") or "The doctor had taken this refill back and ordered it again meanwhile: it counts as sent now, nothing more to do."}
    if t["refill_off"] == NOT_ORDERED and conn.execute("SELECT 1 FROM medications WHERE med_id = %s AND status = 'active'", (t["refill_of"],)).fetchone():      # nobody took it back: a colleague had only failed to send it
        t = conn.execute("UPDATE tasks SET refill_off = NULL WHERE task_id = %s RETURNING *", (task_id,)).fetchone()
        conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE patient_id = %s AND kind = 'clinical' AND status = 'open' AND title = %s",
                     (user["sub"], f"called in after all: {said}"[:500], t["patient_id"], f"Not done: {t['title']}"[:300]))
        med_list.refill_news(conn, user, t["patient_id"])
        return {**t, "note": called_in(conn, t).get("note") or "A colleague had closed this refill as not done meanwhile: it counts as sent now, and the patient is told that it comes."}
    conn.execute("UPDATE tasks SET cancel_at_pharmacy = true WHERE task_id = %s", (task_id,))
    med_list.refill_news(conn, user, t["patient_id"])
    return {**t, "note": f"This refill is not wanted any more: {t['refill_off']}. It is at the pharmacy now, so there is a new task: tell the pharmacy."}


def changed(conn, task_id) -> str | None:
    """Why a task of the front desk is not open any more, if a doctor's new answer took it off while they were on the phone."""
    t = conn.execute("SELECT kind, resolution FROM tasks WHERE task_id = %s AND (kind = 'call' OR refill_of IS NOT NULL) AND status = 'cancelled'", (task_id,)).fetchone()
    if t and t["kind"] == "rx":
        return f"This refill is not wanted any more ({t['resolution']})"
    return t and f"This is not the answer any more ({t['resolution']}). If you have told the patient, call them again when the new answer is here: it is a task of its own"


def booking_over(conn, user, a: dict, what: str):
    """The booking `a` (as it was; appointment_id None: a visit without one) was missed, cancelled, left or put off: a call that was answered with "come" or "the booking is fine" rested on it, unless
    the desk is still booking them, the patient has been here since, or another booking is as early."""
    for c in conn.execute(f"SELECT c.call_id FROM patient_calls c {_NEWEST} WHERE c.patient_id = %(p)s AND c.taken_at > now() - interval '30 days' AND w.answer IN ('today', 'week', 'booked') "
                          "AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.call_id = c.call_id AND t.kind = 'call' AND t.status = 'open' AND t.title = ANY(%(s)s)) "
                          f"AND NOT {_CAME.format(p='c.patient_id', answered='w.answered_at', taken='c.taken_at')} "
                          "AND NOT EXISTS (SELECT 1 FROM appointments n WHERE n.patient_id = c.patient_id AND n.appointment_id IS DISTINCT FROM %(a)s AND n.status = 'scheduled' AND n.starts_at::date BETWEEN current_date AND %(d)s::timestamptz::date)",
                          {"p": a["patient_id"], "a": a["appointment_id"], "d": a["starts_at"], "s": [SAY["today"], SAY["week"]]}).fetchall():
        reopen(conn, user, c["call_id"], what)


def separated(conn, user, j: dict):
    """Two charts were joined by mistake and are separate again (separate_charts.py): what was answered or done about a call meanwhile may have reached the other person. Here, and only here, the
    refills are taken back without a doctor's press: they may be the other person's."""
    conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = 'two charts had been joined by mistake' WHERE patient_id IN (%s, %s) AND status = 'open' AND news IS NOT NULL",
                 (user["sub"], j["kept"], j["other"]))      # what nobody has said yet is worked out anew below
    for c in conn.execute(f"SELECT c.call_id, l.answer, l.doctor FROM patient_calls c {_NEWEST} JOIN LATERAL (SELECT x.answer, u.full_name AS doctor, x.answered_at FROM call_answers x JOIN users u ON u.user_id = x.answered_by "
                          "  WHERE x.call_id = c.call_id AND x.answer = ANY(%(was)s) ORDER BY x.answered_at DESC LIMIT 1) l ON true "
                          "WHERE c.patient_id IN (%(k)s, %(o)s) AND w.answer <> 'mistake' AND (l.answered_at > %(at)s OR EXISTS (SELECT 1 FROM tasks t WHERE t.call_id = c.call_id AND (t.created_at > %(at)s OR t.done_at > %(at)s)))",
                          {"k": j["kept"], "o": j["other"], "at": j["joined_at"], "was": list(WAS)}).fetchall():
        why = f"Two charts had been joined by mistake when this was answered ({c['doctor']}: {WAS[c['answer']]}). The other person may have been told, or the refill may have been the other one's: answer again."
        med_list.refills_over(conn, user, conn.execute("SELECT * FROM tasks WHERE call_id = %s AND kind = 'rx' AND starts_with(title, 'Refill') AND refill_off IS NULL AND (status = 'open' OR status = 'done' AND greatest(created_at, done_at) > %s) FOR UPDATE",
                                                      (c["call_id"], j["joined_at"])).fetchall(),      # called in before they were joined: surely this patient's
                              "two charts had been joined by mistake", "two charts had been joined by mistake")
        reopen(conn, user, c["call_id"], why)
    for pid in (j["kept"], j["other"]):      # one task may have spoken of the refills of both
        med_list.refill_news(conn, user, pid)


WAS = {"today": "come today", "week": "come this week", "refill": "refill", "line": "a line to the patient", "spoke": "spoken with them", "booked": "the booking is fine"}
