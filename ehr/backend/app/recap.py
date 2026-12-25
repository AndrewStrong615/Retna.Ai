"""The visit assistant before the doctor walks in (plan item 4): what is different since this patient was last here. GET /encounters/{id}/recap.

A few dated facts, each only when it is there: a pressure that is clearly up with what the chart holds since the last one, a missed
appointment, what was added to the lists in between, and worrying calls. The rules:
- Facts with their day, in the chart's own words. Never a reason, never advice, and never "nothing has changed": no lines means only that none of these was found.
- What the visit page says anyway ("+13 from 16", "was 20/20", the last plan, treatments, open orders, stopped medicines) is not repeated here.
- It reads only. No AI.
- What nobody notices from one visit to the next (a yearly test that is not on file) comes from watching.py.
BEFORE REAL USE an eye doctor must confirm the limits in pressure_change.py.
"""
import logging
import re
from uuid import UUID

from fastapi import Depends

from . import audit, auth, db, join_charts, logsafe, pressure_change, urgent, watching
from .call_words import strongest, worrying
from .main import _own_open_encounter, app, conn_for

log = logging.getLogger(__name__)
NAMES = 4          # of what was added to a list
CALLS = 2          # the worst ones; how many more there were is said

_ANSWER = {"today": "a doctor said: come today", "week": "a doctor said: come this week", "refill": "a doctor answered with a refill", "spoke": "a doctor called back", "booked": "it was left at the booking"}
# not what the last visit itself put there when it was signed, and not what came from an old system's files
_NEW = "x.patient_id = %(p)s AND (x.recorded_at > %(signed)s OR x.recorded_at::date > %(day)s) AND x.source <> 'old system'"
_ADDED = {
    "allergies": ("allergy_id", "SELECT x.allergy_id, x.substance AS name, NULL AS eye, x.recorded_at::date AS day FROM allergies x WHERE x.removed_at IS NULL AND " + _NEW),
    "problem list": ("problem_id", "SELECT x.problem_id, x.description AS name, x.eye, x.recorded_at::date AS day FROM problems x WHERE x.status = 'active' AND x.encounter_id IS NULL AND " + _NEW),
    "medication list": ("med_id", "SELECT x.med_id, x.name, x.eye, x.recorded_at::date AS day FROM medications x WHERE x.status = 'active' AND x.encounter_id IS NULL AND " + _NEW),
}
_TABLE = {"allergies": "allergies", "problem list": "problems", "medication list": "medications"}
_EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


def _on(day, today) -> str:
    return "today" if day == today else f"{day:%b} {day.day}, {day.year}"


def _line(kind, text, eye=None, quote=None) -> dict:
    return {"kind": kind, "eye": eye, "text": text, "quote": quote}


def _pressure(eyes, today):
    for x in eyes:                       # without anything on the chart beside it, the page's own "+13 from 16" says it all
        facts = [f"{y['text']} {_on(y['on'], today)}" + (f", stopped {_on(y['until'], today)}" if y["until"] else "") + (f" ({y['note']})" if y.get("note") else "") for y in x["facts"]]
        was = "earlier today" if x["on"] == today else f"on {_on(x['on'], today)}"
        yield _line("pressure", f"Pressure {x['now']}, was {x['was']} {was}{' (note corrected later)' if x['amended'] else ''}{f", target {x['target']}" if x['target'] is not None else ''}. On the chart: {'; '.join(facts)}", x["eye"])


def _calls(conn, e, last, top, shown, today):
    """The worst first, then the newest. A call on the day of the last visit counts if it came after that patient's arrival. What stands at the top of the page already is left out: those
    calls by number (top), and lately ones by their words (shown); the same complaint months ago is another one."""
    rows = conn.execute("SELECT c.call_id, c.said, c.urgent, c.appointment_id, c.taken_at::date AS day, a.answer_id, a.answer, a.words, c.taken_at > %s - interval '14 days' AS lately FROM patient_calls c LEFT JOIN LATERAL "
                        "(SELECT x.answer_id, x.answer, x.words FROM call_answers x WHERE x.call_id = c.call_id ORDER BY x.answer = 'refill', x.answered_at DESC LIMIT 1) a ON true "
                        "WHERE c.patient_id = %s AND (c.taken_at::date > %s OR c.taken_at::date = %s AND c.taken_at > least(%s, %s)) "
                        "AND NOT EXISTS (SELECT 1 FROM appointments b WHERE b.appointment_id = c.appointment_id AND b.encounter_id IN (%s, %s)) ORDER BY c.taken_at DESC",
                        (e["created_at"], e["patient_id"], last["date_of_service"], last["date_of_service"], last["created_at"], last["signed_at"], e["encounter_id"], last["encounter_id"])).fetchall()
    rows = [c for c in rows if c["answer"] != "mistake" and (c["urgent"] or worrying(c["said"])) and str(c["call_id"]) not in top and not (c["lately"] and c["said"].strip('"').lower() in shown)]
    rows.sort(key=lambda c: 0 if strongest(c["said"]) else 1 if worrying(c["said"]) else 2)
    audit.read(conn, "patient_calls", rows[:CALLS], "call_id")
    audit.read(conn, "call_answers", [c for c in rows[:CALLS] if c["answer_id"]], "answer_id")
    for c in rows[:CALLS]:
        # the words beside 'again' are the app's own, for the doctor who looked at the list then
        answer = c["words"] if c["answer"] == "line" else _ANSWER.get(c["answer"], "not answered yet") + (f": {c['words']}" if c["words"] and c["answer"] in _ANSWER else "")
        yield _line("call", f"{'Reason of a booking' if c['appointment_id'] else 'Called'} {_on(c['day'], today)} ({answer}):", quote=c["said"].strip('"'))
    if len(rows) > CALLS:
        yield _line("call", f"and {len(rows) - CALLS} more on the chart")


@app.get("/encounters/{encounter_id}/recap")
def recap(encounter_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    last = conn.execute("SELECT encounter_id, date_of_service, created_at, signed_at FROM encounters WHERE patient_id = %s AND encounter_id <> %s AND status IN ('signed', 'billed') "
                        "AND date_of_service <= %s ORDER BY date_of_service DESC, signed_at DESC LIMIT 1", (e["patient_id"], encounter_id, e["date_of_service"])).fetchone()
    # charts two people shared: of whom the old visits and entries are, nobody has sorted out yet. The page says so itself
    if not last or join_charts.mixed_up(conn, e["patient_id"], "provider"):
        return {"since": None, "lines": []}
    today = db.today(conn)
    f = conn.execute("SELECT iop_od, iop_os FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    eyes = pressure_change.since(conn, e, f)
    lines, named = [*_pressure(eyes, today)], set().union(*(x["meds"] for x in eyes))
    first, worry = urgent._words(conn, [encounter_id]).get(encounter_id, ([], []))
    # word for word at the top of the page already. The reason of today counts only if it says exactly that: "no eye pain" is not "eye pain"
    top = {r["field"].removeprefix("call ") for r in first}
    quotes = [r["text"].lower() for r in first if r["field"] != "said"] + [w.lower() for w in worry if w != e["chief_complaint"]]
    lines += _calls(conn, e, last, top, [x for t in quotes for x in re.findall(r': "(.+)"$', t)] + [(e["chief_complaint"] or "").strip().lower()], today)
    gone = audit.read(conn, "appointments", conn.execute(      # a follow-up that nobody booked stands with the follow-ups of the page
        "SELECT appointment_id, starts_at::date AS day, status FROM appointments WHERE patient_id = %s AND status IN ('no-show', 'left') AND starts_at::date > %s AND starts_at::date < %s ORDER BY starts_at",
        (e["patient_id"], last["date_of_service"], e["date_of_service"])).fetchall(), "appointment_id")
    for status, one, many in (("no-show", "Appointment missed", "appointments missed"), ("left", "Left without being seen", "times left without being seen")):
        if days := [a["day"] for a in gone if a["status"] == status]:
            lines.append(_line("missed", f"{one if len(days) == 1 else f'{len(days)} {many}, the last'} {_on(days[-1], today)}"))
    for name, (key, q) in _ADDED.items():
        rows = conn.execute(q + " ORDER BY x.recorded_at DESC", {"p": e["patient_id"], "signed": last["signed_at"], "day": last["date_of_service"]}).fetchall()
        rows = [r for r in rows if r[key] not in named]                                         # said with the pressure
        audit.read(conn, _TABLE[name], rows, key)
        if rows:
            said = list(dict.fromkeys(f"{r['name']}{', ' + _EYES[r['eye']] if r['eye'] in _EYES else ''} ({_on(r['day'], today)})" for r in rows))
            lines.append(_line("added", f"Added to the {name}: {'; '.join(said[:NAMES])}" + (f"; and {len(said) - NAMES} more" if len(said) > NAMES else "")))
    # a possible second chart may hold the test
    try:
        with audit.apart(conn):
            if not join_charts.others(conn, e, "provider"):
                lines += watching.of(conn, e, today)
    except Exception as exc:
        log.error("watching: %s", logsafe.error(exc))
    return {"since": str(last["date_of_service"]), "lines": lines}
