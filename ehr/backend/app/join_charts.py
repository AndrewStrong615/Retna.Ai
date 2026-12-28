"""Two charts of one person become one (migration 048).

The front desk or an administrator sees both side by side, picks the one to keep, says why, and presses once. Everything of the other chart (visits, lists, images, claims, payments ...) then
hangs on the kept one, so no other part of the program knows about joins; the other number leads there (leads_on). Signed notes, letters and sent claims are moved, never changed.
Nothing is dropped: only an entry that stands word for word on both lists is shown once. A wrong join is taken back the same way.
Until somebody joins them, the doctor and the technician see one line: there is another chart with this name and birthday (others)."""
import hashlib
import json
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db, med_list, patients, pressure, said_risks, summary, told_meds
from .main import app, chart_list, check_eligibility, conn_for
from .textcheck import required_text, trim

DESK = ("frontdesk", "admin")
DESK_ONLY = ("frontdesk",)                              # sees no diseases
BUSY = "Somebody is working on one of these charts at this moment. Nothing was changed: try again in a minute."
# What belongs together is taken over together, never the street of one chart with the city of the other.
GROUPS = (("sex",), ("phone",), ("email",), ("address_line", "city", "state", "zip"), ("emergency_contact",), ("insurance_payer_id", "insurance_member_id", "insurance_holder", "second_payer_id", "second_member_id", "second_holder"), ("language", "needs_interpreter"),
          ("primary_care_name", "primary_care_contact"), ("referring_name", "referring_contact"))
INSURER, LANGUAGE = GROUPS[5], GROUPS[6]
MIXED = "Two people were mixed up on this chart: go through the lists with the patient"
MIXED_DESK = "Two people were mixed up on this chart: sort out what belongs to whom"
NOT_GONE = f"Not done: {MIXED}"                           # what the physicians are told when the technician closes it unfinished (main.finish_task)


# ---------- a chart that was joined, seen from outside ----------

def leads_on(conn, patient_id: str | None):
    """An old link, an open page, a bookmark: 409 with the chart to use, instead of "not found" or, worse, an empty list."""
    try:
        pid = UUID(str(patient_id))
    except ValueError:
        return
    j = conn.execute("SELECT j.kept, p.first_name, p.last_name FROM chart_joins j JOIN patients p ON p.patient_id = j.kept WHERE j.other = %s AND j.undone_at IS NULL", (pid,)).fetchone()
    if j:
        audit.read(conn, "patients", [j], "kept")
        raise HTTPException(409, {"code": "joined", "was": str(pid), "joined_into": str(j["kept"]), "message": f"This chart was joined with another chart of {j['first_name']} {j['last_name']}: use that one, and look there whether what you were saving is on it."})


def joins(conn, patient_id) -> list[dict]:
    """The charts that were joined into this one, newest first; `last`: the one that can be separated again."""
    rows = conn.execute("SELECT j.join_id, j.other, j.first_name, j.last_name, j.dob, j.sex, j.details, j.filled, j.reason, j.joined_at, u.full_name AS joined_by_name, "
                        "j.joined_at = max(j.joined_at) OVER () AS last FROM chart_joins j JOIN users u ON u.user_id = j.joined_by WHERE j.kept = %s AND j.undone_at IS NULL ORDER BY j.joined_at DESC",
                        (patient_id,)).fetchall()
    return audit.read(conn, "chart_joins", rows, "join_id")


def _apart(a: str, b: str) -> str:
    """Somebody has said that these are two people: of the two charts, or of one that was joined into them since."""
    with_joined = lambda x: f"(SELECT {x} UNION ALL SELECT other FROM chart_joins WHERE kept = {x} AND undone_at IS NULL)"      # noqa: E731
    return f"EXISTS (SELECT 1 FROM charts_apart n WHERE n.chart_a IN {with_joined(a)} AND n.chart_b IN {with_joined(b)} OR n.chart_a IN {with_joined(b)} AND n.chart_b IN {with_joined(a)})"


# Every chart as often as it has or had a name: the married name has the maiden name on file, and the chart joined into it. Not a name and birthday that were both wrong: another person's, typed by mistake.
FACES = ("(SELECT patient_id, first_name, last_name, dob, sex, phone FROM patients UNION ALL SELECT p.patient_id, f.first_name, f.last_name, f.dob, p.sex, p.phone "
         "FROM former_identities f JOIN patients p USING (patient_id) WHERE f.dob = p.dob OR plain_name(f.first_name) = plain_name(p.first_name) OR plain_name(f.last_name) = plain_name(p.last_name))")


def others(conn, p: dict, role: str) -> list[dict]:
    """Charts that look like the same person's, with what no check of this chart knows about. Read for one line: nobody has opened those charts (audit.a_line)."""
    pid = p["patient_id"]
    mine = conn.execute(f"SELECT * FROM {FACES} f WHERE patient_id = %s", (pid,)).fetchall()
    like = conn.execute(f"SELECT * FROM {FACES} f WHERE patient_id <> %(p)s AND dob = ANY(%(d)s) AND NOT {_apart('f.patient_id', '%(p)s::uuid')}",
                        {"p": pid, "d": list({d for m in mine for d in (m["dob"], *patients.slips(m["dob"]))})}).fetchall()
    found = list({b["patient_id"] for b in like if any(patients.one_person(a, b) for a in mine)})
    if not found:
        return []
    now = lambda x: (patients.plain(x["first_name"]), patients.plain(x["last_name"]), x["dob"])      # noqa: E731
    with audit.a_line(conn):
        rows = audit.read(conn, "patients", conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = ANY(%s) ORDER BY created_at", (found,)).fetchall(), "patient_id")
        return [{**r, "same": now(r) == now(p), **_checked_lists(conn, r["patient_id"], role),
                 "last_visit": conn.execute("SELECT max(date_of_service) AS d FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed')", (r["patient_id"],)).fetchone()["d"]} for r in rows]


def said_apart(conn, pid) -> list[dict]:
    """Charts that somebody has said are not this person's (twins, or separated again), and who said so: no line warns of them any more."""
    rows = conn.execute("WITH side AS (SELECT %(p)s::uuid AS id UNION ALL SELECT other FROM chart_joins WHERE kept = %(p)s AND undone_at IS NULL) "
                        "SELECT DISTINCT ON (p.patient_id) p.patient_id, p.first_name, p.last_name, p.dob, u.full_name AS by, n.said_at FROM charts_apart n JOIN users u ON u.user_id = n.said_by "
                        "JOIN patients o ON o.patient_id IN (n.chart_a, n.chart_b) AND o.patient_id NOT IN (SELECT id FROM side) "
                        "JOIN patients p ON p.patient_id = o.patient_id WHERE n.chart_a IN (SELECT id FROM side) OR n.chart_b IN (SELECT id FROM side) ORDER BY p.patient_id, n.said_at DESC", {"p": pid}).fetchall()
    with audit.a_line(conn):
        return audit.read(conn, "patients", rows, "patient_id")


def _checked_lists(conn, pid, role) -> dict:
    """What the drug checks read, and what they would need to know: an allergy somebody mentioned, a medicine that was stopped and why. No diseases for the front desk (CHART_SECTIONS)."""
    lists = {"allergies": [{k: a[k] for k in ("substance", "reaction")} for a in chart_list(conn, pid, "allergies", True)],
             "medications": [{k: m[k] for k in ("name", "eye", "sig", "use_kind", "use_words", "use_on")} for m in chart_list(conn, pid, "medications", True)]}
    if role in DESK_ONLY:
        return lists
    stopped = conn.execute("SELECT med_id, name, eye, stopped_reason AS reason FROM medications m WHERE patient_id = %s AND status = 'stopped' AND replaced_by IS NULL AND NOT mistake AND stopped_reason <> '' AND stopped_encounter IS NULL "
                           "AND NOT EXISTS (SELECT 1 FROM medications k WHERE k.patient_id = m.patient_id AND k.status = 'active' AND lower(k.name) = lower(m.name)) ORDER BY stopped_at DESC LIMIT 5", (pid,)).fetchall()
    said = conn.execute("SELECT task_id, title FROM tasks WHERE patient_id = %s AND status = 'open' AND starts_with(title, %s) ORDER BY created_at", (pid, said_risks.ALLERGY_TASK)).fetchall()
    return {**lists, "problems": [{k: x[k] for k in ("description", "eye")} for x in chart_list(conn, pid, "problems", True)],
            "stopped": [{k: x[k] for k in ("name", "eye", "reason")} for x in audit.read(conn, "medications", stopped, "med_id")],
            "mentioned": [x["title"][len(said_risks.ALLERGY_TASK):] for x in audit.read(conn, "tasks", said, "task_id")]}


def mixed_up(conn, pid, role: str) -> str | None:
    """This chart was joined with another person's and separated again, and nobody has gone through its lists since: the task is open, or was closed as not done and no physician has decided."""
    rows = conn.execute("SELECT detail FROM tasks WHERE patient_id = %(p)s AND title = %(t)s AND (status = 'open' OR status = 'cancelled' AND EXISTS (SELECT 1 FROM tasks n WHERE n.patient_id = %(p)s "
                        "AND n.title = %(n)s AND n.status = 'open' AND n.created_at >= tasks.done_at)) ORDER BY created_at DESC", {"p": pid, "t": MIXED, "n": NOT_GONE}).fetchall()
    return "\n".join(t["detail"].split("\n")[0] if role in DESK_ONLY else t["detail"] for t in rows) or None


def shared(conn) -> list[dict]:
    """Every chart that `mixed_up` speaks of, for a question about all patients (ask_all.py)."""
    return conn.execute("SELECT DISTINCT t.patient_id FROM tasks t WHERE t.title = %(t)s AND (t.status = 'open' OR t.status = 'cancelled' AND EXISTS (SELECT 1 FROM tasks n WHERE n.patient_id = t.patient_id "
                        "AND n.title = %(n)s AND n.status = 'open' AND n.created_at >= t.done_at))", {"t": MIXED, "n": NOT_GONE}).fetchall()


@app.get("/chart-doubles", dependencies=[Depends(auth.require_role(*DESK))])
def doubles(conn=conn_for):
    """Pairs of charts that look like one person each, for a quiet moment at the front desk. At most 50."""
    pairs = patients.doubles(conn.execute(f"SELECT row_number() OVER (ORDER BY last_name, first_name, patient_id) AS n, * FROM {FACES} f ORDER BY n").fetchall())
    pairs = [(x["a"], x["b"]) for x in conn.execute(f"SELECT a, b FROM unnest(%s::uuid[], %s::uuid[]) WITH ORDINALITY x (a, b, n) WHERE NOT {_apart('x.a', 'x.b')} ORDER BY n LIMIT 50", ([a for a, _ in pairs], [b for _, b in pairs])).fetchall()]
    who = {r["patient_id"]: r for r in audit.read(conn, "patients", conn.execute(f"SELECT {patients.ROW} FROM patients p WHERE p.patient_id = ANY(%s)", ([i for x in pairs for i in x],)).fetchall(), "patient_id")}
    return [[who[a], who[b]] for a, b in pairs]


class Apart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    other: UUID


@app.post("/patients/{patient_id}/apart", dependencies=[Depends(auth.require_role(*DESK))])
def apart(patient_id: UUID, body: Apart, conn=conn_for):
    """These are two people (father and son, twins): the line about another chart is not shown any more."""
    leads_on(conn, str(body.other))
    if patient_id == body.other or conn.execute("SELECT count(*) AS n FROM patients WHERE patient_id IN (%s, %s)", (patient_id, body.other)).fetchone()["n"] != 2:
        raise HTTPException(404, "patient not found")
    conn.execute("INSERT INTO charts_apart (chart_a, chart_b) VALUES (least(%(a)s::uuid, %(b)s), greatest(%(a)s::uuid, %(b)s)) ON CONFLICT DO NOTHING", {"a": patient_id, "b": body.other})
    return {"ok": True}


# ---------- side by side ----------

def _blank(v) -> bool:
    return v is None or isinstance(v, str) and not trim(v)


def _same(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):      # the person who holds a plan
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b or isinstance(a, str) and isinstance(b, str) and " ".join(a.lower().split()) == " ".join(b.lower().split())


def _whose(a: dict, b: dict) -> bool:
    """One chart names a holder of a plan, the other one, complete too, says it is the patient's own: a contradiction, not a gap."""
    return any(not any(_blank(x[f"{p}_{k}"]) for x in (a, b) for k in ("payer_id", "member_id")) and _blank(a[f"{p}_holder"]) != _blank(b[f"{p}_holder"]) for p in ("insurance", "second"))


def _filled(kept: dict, other: dict, insurer: str | None) -> dict:
    """{column: [now, then]}: what the kept chart does not say and the other one does; the insurer as chosen."""
    out = {}
    for group in GROUPS:
        a, b = ({k: None if _blank(x[k]) or k == "sex" and x[k] == "U" else x[k] for k in group} for x in (kept, other))
        fits = all(v is None or _same(v, b[k]) for k, v in a.items())
        if group == INSURER and _whose(kept, other):
            fits = False
        if group == INSURER and insurer == "other" or (b["needs_interpreter"] and not a["needs_interpreter"] if group == LANGUAGE and not fits else fits):       # an interpreter that is needed is never lost
            new = {k: [kept[k], b[k]] for k in group if not (a[k] is not None and _same(a[k], b[k])) and (b[k] is not None or a[k] is not None)}
            out |= new and {k: new.get(k, [kept[k], kept[k]]) for k in group}       # the whole group, so that the whole group goes back (chart_separate)
    return out


def _two_insurers(kept: dict, other: dict) -> bool:
    return not _blank(kept[INSURER[0]]) and not _blank(other[INSURER[0]]) and (any(not _blank(other[k]) and not _same(kept[k], other[k]) for k in INSURER) and not _filled(kept, other, None).keys() & set(INSURER)
        or _whose(kept, other))


def _side(conn, p: dict, role: str) -> dict:
    """One of the two columns: what the front desk knows people by."""
    pid = p["patient_id"]
    visits = conn.execute("SELECT e.encounter_id, e.date_of_service, e.status, u.full_name AS provider FROM encounters e JOIN users u ON u.user_id = e.provider_id WHERE e.patient_id = %s AND e.status <> 'cancelled' "
                          "ORDER BY e.date_of_service DESC, e.created_at DESC", (pid,)).fetchall()
    booked = conn.execute("SELECT appointment_id, starts_at, reason FROM appointments WHERE patient_id = %s AND status = 'scheduled' AND starts_at::date >= current_date ORDER BY starts_at LIMIT 5", (pid,)).fetchall()
    return {**{k: p[k] for k in ("patient_id", "first_name", "last_name", "dob", "created_at", *(k for g in GROUPS for k in g))},
            "allergies": chart_list(conn, pid, "allergies", True), "medications": chart_list(conn, pid, "medications", True),
            **({} if role in DESK_ONLY else {"problems": chart_list(conn, pid, "problems", True)}),
            "visits": audit.read(conn, "encounters", visits, "encounter_id"), "appointments": audit.read(conn, "appointments", booked, "appointment_id"),
            "joined": len(joins(conn, pid))}


def _day(d) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _on(conn, at) -> str:
    """The clinic's day of a moment, in words."""
    return _day(at.astimezone(conn.info.timezone).date())


def _born(p) -> str:
    return _day(p["dob"])


def _questions(conn, a: dict, b: dict) -> list[dict]:
    """What speaks against one person, or needs a look first. Each needs its own yes."""
    out = []
    ask = lambda code, text: out.append({"code": code, "text": text})      # noqa: E731
    if a["dob"] != b["dob"]:
        ask("birthday", f"The birthdays differ: {_born(a)} and {_born(b)}.")
    if not patients.same_names(a, b):       # Jayden and Hayden: one letter, and two people
        ask("name", f"The names differ: {a['first_name']} {a['last_name']} and {b['first_name']} {b['last_name']}.")
    if {a["sex"], b["sex"]} == {"M", "F"}:
        ask("sex", "One chart says male, the other female.")
    if conn.execute(f"SELECT {_apart('%(a)s::uuid', '%(b)s::uuid')} AS x", {"a": a["patient_id"], "b": b["patient_id"]}).fetchone()["x"]:
        ask("apart", "Somebody has said that these are two people.")
    open_on = [[f"{v['date_of_service']:%b} {v['date_of_service'].day} ({v['provider']})" for v in x["visits"] if v["status"] in ("queued", "in-progress")] for x in (a, b)]
    if all(open_on):
        ask("open_visits", f"Both charts have a visit that is not signed: {', '.join(open_on[0])} and {', '.join(open_on[1])}. If it is one visit, finish one of them and cancel the other afterwards.")
    return out


def _pair(conn, kept: UUID, other: UUID, role: str) -> dict:
    for x in (kept, other):                               # `kept` too: somebody may have joined it while this press waited for the lock
        leads_on(conn, x)
    rows = {r["patient_id"]: r for r in conn.execute("SELECT * FROM patients WHERE patient_id IN (%s, %s)", (kept, other)).fetchall()}
    if kept == other or len(rows) != 2:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", list(rows.values()), "patient_id")
    a, b = _side(conn, rows[kept], role), _side(conn, rows[other], role)
    out = {"kept": a, "other": b, "questions": _questions(conn, a, b), "two_insurers": _two_insurers(a, b), "filled": {k: v[1] for k, v in _filled(a, b, None).items() if v[0] != v[1]}}
    out["shown"] = hashlib.sha256(json.dumps([[{k: v for k, v in x.items() if k in ("patient_id", "first_name", "last_name", "dob", *(k for g in GROUPS for k in g))} for x in (a, b)], out["questions"]],
                                             default=str, sort_keys=True).encode()).hexdigest()
    return out


@app.get("/patients/{patient_id}/join/{other}")
def side_by_side(patient_id: UUID, other: UUID, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    return _pair(conn, patient_id, other, user["role"])


# ---------- joining, and back ----------

def _locked(conn, a: UUID, b: UUID):
    """Both charts for ourselves: registering waits, then the visits, then the charts, the order in which /sign takes them. Whoever is at work on one of them comes first (gives up within
    PostgreSQL's deadlock_timeout of 1 s, so it is always the join that steps back)."""
    conn.execute("SET LOCAL lock_timeout = '800ms'")
    patients.one_at_a_time(conn)
    conn.execute("SELECT 1 FROM encounters WHERE patient_id IN (%s, %s) ORDER BY encounter_id FOR UPDATE", (a, b))
    conn.execute("SELECT 1 FROM patients WHERE patient_id IN (%s, %s) ORDER BY patient_id FOR UPDATE", (a, b))


def _unsent(conn, *charts) -> dict:
    """Claims that have not been sent and will take the insurer from the chart: {claim_id: (that insurer, as words)}."""
    return {r["claim_id"]: r for r in conn.execute(
        "SELECT b.claim_id, b.encounter_id, b.clearinghouse_status, b.last_attempt_at, e.date_of_service, e.patient_id, payer_key(p.insurance_payer_id) AS payer, payer_key(p.insurance_member_id) AS member, p.insurance_holder AS holder "
        "FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p ON p.patient_id = e.patient_id WHERE e.patient_id = ANY(%s) AND b.superseded_at IS NULL AND b.closed_at IS NULL "
        "AND b.clearinghouse_status IN ('review', 'pending', 'queued', 'submitting') FOR UPDATE OF b", (list(charts),)).fetchall()}


def _hold(conn, before: dict, why: str, *charts):
    """A claim whose insurer would change without anybody looking at it waits for the biller."""
    now = _unsent(conn, *charts)
    for i, was in before.items():
        c = now[i]
        if not was["payer"] or all(was[k] == c[k] for k in ("payer", "member", "holder")):
            continue
        if c["clearinghouse_status"] == "submitting":
            raise HTTPException(409, BUSY)
        words = lambda x: " ".join(v for v in (x["payer"], x["member"], x["holder"] and f"through {x['holder']['first_name']} {x['holder']['last_name']}") if v) or "no insurer"      # noqa: E731
        text = f"{why} This visit's chart named {words(was)}, now it names {words(c)}. Check which one the visit belongs to before it is sent."
        conn.execute("UPDATE billing_claims SET clearinghouse_status = CASE WHEN clearinghouse_status = 'review' OR last_attempt_at IS NULL THEN 'review' ELSE 'error' END, status_detail = %s WHERE claim_id = %s", (text, i))
        conn.execute("INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, detail) VALUES (current_clinic(), %s, %s, 'claim-rejected', 'Check the insurer of this claim', 'biller', %s)",
                     (c["patient_id"], c["encounter_id"], text))


def _checked_again(conn, patient_id):
    """The newest insurance check may be the other chart's, with other insurance: ask the payer again."""
    if conn.execute("SELECT 1 FROM patients p JOIN eligibility_checks USING (patient_id, clinic_id) WHERE p.patient_id = %s AND payer_key(p.insurance_payer_id) IS NOT NULL LIMIT 1", (patient_id,)).fetchone():
        try:
            with conn.transaction():
                check_eligibility(conn, patient_id)
        except HTTPException:
            pass


def _task(conn, patient_id, role, title, detail):
    conn.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, role, detail) VALUES (current_clinic(), %s, 'clinical', %s, %s, %s)", (patient_id, title, role, detail))


def _crossed(conn, *charts) -> list[str]:
    """On the list of one chart, taken off the other one: a drop that was stopped because of the asthma."""
    rows = {pid: {what: conn.execute(q, (pid,)).fetchall() for what, q in {
        "Medicine": "SELECT name, status = 'active' AS on, stopped_reason AS why, stopped_at AS at FROM medications WHERE patient_id = %s AND replaced_by IS NULL",
        "Allergy": "SELECT substance AS name, removed_at IS NULL AS on, removed_reason AS why, removed_at AS at FROM allergies WHERE patient_id = %s"}.items()} for pid in charts}
    drugs = lambda what, r: med_list.drugs(r["name"]) if what == "Medicine" else {r["name"].strip().lower()}      # noqa: E731
    out = []
    for a, b in (charts, charts[::-1]):
        for what, here in rows[a].items():
            for off in (r for r in here if not r["on"]):
                if any(r["on"] and drugs(what, r) & drugs(what, off) for r in rows[b][what]) and not any(r["on"] and drugs(what, r) & drugs(what, off) for r in here):
                    out.append(f"{what} {off['name']}: taken off{f' on {_on(conn, off['at'])}' if off['at'] else ''}, \u201c{off['why'] or 'no reason given'}\u201d.")
    return list(dict.fromkeys(out))


def _joined_again(conn, user, kept, other):
    """They had been joined before and separated: "two people were mixed up" is not true any more. created_at of those tasks is the moment of that separation (one transaction)."""
    pair = {"a": kept, "b": other, "u": user["sub"], "t": [MIXED, MIXED_DESK], "n": NOT_GONE}
    conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %(u)s, resolution = 'out of date: the two charts were joined again' WHERE patient_id = %(a)s AND status = 'open' AND "
                 "(title = ANY(%(t)s) AND created_at IN (SELECT undone_at FROM chart_joins WHERE (kept, other) IN ((%(a)s, %(b)s), (%(b)s, %(a)s))) "
                 "OR title = %(n)s AND NOT EXISTS (SELECT 1 FROM chart_joins WHERE undone_at IS NOT NULL AND (kept IN (%(a)s, %(b)s) OR other IN (%(a)s, %(b)s)) AND NOT (kept IN (%(a)s, %(b)s) AND other IN (%(a)s, %(b)s))))", pair)


class Join(BaseModel):
    model_config = ConfigDict(extra="forbid")
    other: UUID
    reason: required_text(3, 300)
    shown: str                                            # what stood on the screen (_pair)
    confirmed: list[str] = Field([], max_length=10)       # the questions that were answered with yes
    insurer: Literal["kept", "other"] | None = None


@app.post("/patients/{patient_id}/join")
def join(patient_id: UUID, body: Join, background: BackgroundTasks, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """`patient_id` stays, `other` is joined into it."""
    try:
        _locked(conn, patient_id, body.other)
        now = _pair(conn, patient_id, body.other, user["role"])
        if now["shown"] != body.shown:
            raise HTTPException(409, {"code": "changed", "message": "One of the charts was changed meanwhile. Nothing was joined: look at both once more."})
        if open_ := [q["text"] for q in now["questions"] if q["code"] not in body.confirmed]:
            raise HTTPException(409, {"code": "questions", "message": " ".join(["Not joined yet.", *open_])})
        if now["two_insurers"] and not body.insurer:
            raise HTTPException(409, {"code": "insurer", "message": "Not joined yet: choose which insurance is right now."})
        claims = _unsent(conn, patient_id, body.other)
        targets = [{eye: t["mmhg"] for eye, t in pressure.current(conn, x).items()} for x in (patient_id, body.other)]
        crossed, differ = _crossed(conn, patient_id, body.other), []
        filled = _filled(now["kept"], now["other"], body.insurer if now["two_insurers"] else None)
        join_id = conn.execute("SELECT chart_join(%s, %s, %s, %s::jsonb) AS id", (patient_id, body.other, body.reason, json.dumps(filled))).fetchone()["id"]
        # the same line on both charts is one line now: what the patient said about using it comes with it
        twice = conn.execute("SELECT k.med_id, x.use_kind AS x_kind, x.use_words AS x_words, x.use_on AS x_on, x.use_by AS x_by, x.use_encounter AS x_encounter, k.name, k.eye, k.use_kind, k.use_words, k.use_on FROM medications k JOIN medications x ON x.patient_id = %s AND x.status = 'active' "
                             "AND x.use_kind IS NOT NULL AND (lower(btrim(k.name)), k.eye, lower(btrim(coalesce(k.sig, '')))) = (lower(btrim(x.name)), x.eye, lower(btrim(coalesce(x.sig, '')))) WHERE k.patient_id = %s AND k.status = 'active'", (body.other, patient_id)).fetchall()
        for m in twice:
            theirs = {"use_kind": m["x_kind"], "use_words": m["x_words"], "use_on": m["x_on"]}
            newer = not m["use_kind"] or m["x_on"] > m["use_on"]
            if newer:
                conn.execute("UPDATE medications SET use_kind = %s, use_words = %s, use_on = %s, use_by = %s, use_encounter = %s WHERE med_id = %s", (*theirs.values(), m["x_by"], m["x_encounter"], m["med_id"]))
            if m["use_kind"] and m["use_words"] != m["x_words"]:
                differ.append(f"{med_list.label(m)}: {told_meds.used(theirs if newer else m)}. On the other chart: {told_meds.used(m if newer else theirs)}.")
        _hold(conn, claims, "Two charts of this patient were joined.", patient_id)
        second_claims.entered(conn, patient_id, now["kept"], now["other"])
    except psycopg.errors.LockNotAvailable:
        raise HTTPException(409, BUSY)
    if two := [f"{eye} {targets[0][eye] or 'taken away'} and {targets[1][eye] or 'taken away'}" for eye in ("OD", "OS") if eye in targets[0] and eye in targets[1] and targets[0][eye] != targets[1][eye]]:
        _task(conn, patient_id, "provider", "Target pressure: two charts said different things", f"Two charts of this patient were joined. Targets: {'; '.join(two)} mmHg. The newer one counts until you set another.")
    if crossed:
        _task(conn, patient_id, "technician", "Two charts were joined: ask the patient about these", "On one chart it is on the list, on the other it was taken off. It is on the list now. " + " ".join(crossed))
    if differ:
        _task(conn, patient_id, "technician", "Two charts were joined: ask how the patient uses these", "The patient said something else about the same medicine on each chart. The newer words stand on the line. " + " ".join(differ))
    _joined_again(conn, user, patient_id, body.other)
    _checked_again(conn, patient_id)
    background.add_task(summary.look, user["clinic"], user["sub"], patient_id)
    return {"patient_id": patient_id, "join_id": join_id}


# ... and two again: /chart-joins/{id}/separate
from . import second_claims, separate_charts  # noqa: E402,F401
