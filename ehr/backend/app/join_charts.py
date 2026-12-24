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

from . import audit, auth, db, patients, pressure, summary
from .main import app, chart_list, check_eligibility, conn_for
from .textcheck import required_text, trim

DESK = ("frontdesk", "admin")
BUSY = "Somebody is working on one of these charts at this moment. Nothing was changed: try again in a minute."
# What belongs together is taken over together, never the street of one chart with the city of the other.
GROUPS = (("sex",), ("phone",), ("email",), ("address_line", "city", "state", "zip"), ("emergency_contact",), ("insurance_payer_id", "insurance_member_id"), ("language",), ("needs_interpreter",),
          ("primary_care_name", "primary_care_contact"), ("referring_name", "referring_contact"))
INSURER = GROUPS[5]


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
        raise HTTPException(409, {"code": "joined", "joined_into": str(j["kept"]), "message": f"This chart was joined with another chart of {j['first_name']} {j['last_name']}: use that one. Nothing was saved here."})


def joins(conn, patient_id) -> list[dict]:
    """The charts that were joined into this one, newest first; `last`: the one that can be separated again."""
    rows = conn.execute("SELECT j.join_id, j.other, j.first_name, j.last_name, j.dob, j.sex, j.details, j.filled, j.reason, j.joined_at, u.full_name AS joined_by_name, "
                        "j.joined_at = max(j.joined_at) OVER () AS last FROM chart_joins j JOIN users u ON u.user_id = j.joined_by WHERE j.kept = %s AND j.undone_at IS NULL ORDER BY j.joined_at DESC",
                        (patient_id,)).fetchall()
    return audit.read(conn, "chart_joins", rows, "join_id")


def _apart(a: str, b: str) -> str:
    return f"EXISTS (SELECT 1 FROM charts_apart n WHERE (n.chart_a, n.chart_b) = (least({a}, {b}), greatest({a}, {b})))"


def others(conn, p: dict) -> list[dict]:
    """Charts that look like the same person's, with the allergies and medicines no check of this chart knows about."""
    rows = conn.execute("SELECT q.patient_id, q.first_name, q.last_name, q.dob FROM patients q WHERE q.patient_id <> %(p)s AND (q.dob = %(d)s OR q.name_key = plain_name(%(f)s) || ' ' || plain_name(%(l)s)) "
                        f"AND NOT {_apart('q.patient_id', '%(p)s::uuid')} ORDER BY q.created_at", {"p": p["patient_id"], "d": p["dob"], "f": p["first_name"], "l": p["last_name"]}).fetchall()
    rows = audit.read(conn, "patients", [r for r in rows if patients.one_person(p, r)], "patient_id")
    return [{**r, "same": (patients.plain(r["first_name"]), patients.plain(r["last_name"]), r["dob"]) == (patients.plain(p["first_name"]), patients.plain(p["last_name"]), p["dob"]),
             "allergies": [{k: a[k] for k in ("substance", "reaction")} for a in chart_list(conn, r["patient_id"], "allergies", True)],
             "medications": [{k: m[k] for k in ("name", "eye", "sig")} for m in chart_list(conn, r["patient_id"], "medications", True)]} for r in rows]


@app.get("/chart-doubles", dependencies=[Depends(auth.require_role(*DESK))])
def doubles(conn=conn_for):
    """Pairs of charts that look like one person each, for a quiet moment at the front desk. At most 50."""
    pair = "SELECT p.patient_id AS a, q.patient_id AS b, p.first_name, p.last_name, p.dob, q.first_name AS first2, q.last_name AS last2, q.dob AS dob2 FROM patients p JOIN patients q ON {} AND p.patient_id < q.patient_id"
    rows = conn.execute(f"SELECT * FROM ({pair.format('p.dob = q.dob')} UNION {pair.format('p.name_key = q.name_key')}) x WHERE NOT {_apart('x.a', 'x.b')} ORDER BY last_name, first_name, a, b").fetchall()
    rows = [r for r in rows if patients.one_person(r, {"first_name": r["first2"], "last_name": r["last2"], "dob": r["dob2"]})][:50]
    who = {r["patient_id"]: r for r in audit.read(conn, "patients", conn.execute(f"SELECT {patients.ROW} FROM patients p WHERE p.patient_id = ANY(%s)", ([i for r in rows for i in (r["a"], r["b"])],)).fetchall(), "patient_id")}
    return [[who[r["a"]], who[r["b"]]] for r in rows]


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
    return a == b or isinstance(a, str) and isinstance(b, str) and " ".join(a.lower().split()) == " ".join(b.lower().split())


def _filled(kept: dict, other: dict, insurer: str | None) -> dict:
    """{column: [now, then]}: what the kept chart does not say and the other one does; the insurer as chosen."""
    out = {}
    for group in GROUPS:
        a, b = ({k: None if _blank(x[k]) or k == "sex" and x[k] == "U" else x[k] for k in group} for x in (kept, other))
        if group == INSURER and insurer == "other" or all(v is None or _same(v, b[k]) for k, v in a.items()):
            out |= {k: [kept[k], b[k]] for k in group if not (a[k] is not None and _same(a[k], b[k])) and (b[k] is not None or a[k] is not None)}
    return out


def _two_insurers(kept: dict, other: dict) -> bool:
    return not _blank(kept[INSURER[0]]) and not _blank(other[INSURER[0]]) and any(not _blank(other[k]) and not _same(kept[k], other[k]) for k in INSURER) and not _filled(kept, other, None).keys() & set(INSURER)


def _side(conn, p: dict) -> dict:
    """One of the two columns: what the front desk knows people by."""
    pid = p["patient_id"]
    visits = conn.execute("SELECT e.encounter_id, e.date_of_service, e.status, u.full_name AS provider FROM encounters e JOIN users u ON u.user_id = e.provider_id WHERE e.patient_id = %s AND e.status <> 'cancelled' "
                          "ORDER BY e.date_of_service DESC, e.created_at DESC", (pid,)).fetchall()
    booked = conn.execute("SELECT appointment_id, starts_at, reason FROM appointments WHERE patient_id = %s AND status = 'scheduled' AND starts_at::date >= current_date ORDER BY starts_at LIMIT 5", (pid,)).fetchall()
    return {**{k: p[k] for k in ("patient_id", "first_name", "last_name", "dob", "created_at", *(k for g in GROUPS for k in g))},
            "allergies": chart_list(conn, pid, "allergies", True), "medications": chart_list(conn, pid, "medications", True),
            "visits": audit.read(conn, "encounters", visits, "encounter_id"), "appointments": audit.read(conn, "appointments", booked, "appointment_id"),
            "joined": len(joins(conn, pid))}


def _born(p) -> str:
    return f"{p['dob']:%b} {p['dob'].day}, {p['dob'].year}"


def _questions(conn, a: dict, b: dict) -> list[dict]:
    """What speaks against one person, or needs a look first. Each needs its own yes."""
    out = []
    ask = lambda code, text: out.append({"code": code, "text": text})      # noqa: E731
    if a["dob"] != b["dob"]:
        ask("birthday", f"The birthdays differ: {_born(a)} and {_born(b)}.")
    if not patients.one_person(a, {**b, "dob": a["dob"]}):
        ask("name", f"The names differ: {a['first_name']} {a['last_name']} and {b['first_name']} {b['last_name']}.")
    if {a["sex"], b["sex"]} == {"M", "F"}:
        ask("sex", "One chart says male, the other female.")
    if conn.execute(f"SELECT {_apart('%(a)s::uuid', '%(b)s::uuid')} AS x", {"a": a["patient_id"], "b": b["patient_id"]}).fetchone()["x"]:
        ask("apart", "Somebody has said that these are two people.")
    open_on = [[f"{v['date_of_service']:%b} {v['date_of_service'].day} ({v['provider']})" for v in x["visits"] if v["status"] in ("queued", "in-progress")] for x in (a, b)]
    if all(open_on):
        ask("open_visits", f"Both charts have a visit that is not signed: {', '.join(open_on[0])} and {', '.join(open_on[1])}. If it is one visit, finish one of them and cancel the other afterwards.")
    return out


def _pair(conn, kept: UUID, other: UUID) -> dict:
    for x in (kept, other):                               # `kept` too: somebody may have joined it while this press waited for the lock
        leads_on(conn, x)
    rows = {r["patient_id"]: r for r in conn.execute("SELECT * FROM patients WHERE patient_id IN (%s, %s)", (kept, other)).fetchall()}
    if kept == other or len(rows) != 2:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", list(rows.values()), "patient_id")
    a, b = _side(conn, rows[kept]), _side(conn, rows[other])
    out = {"kept": a, "other": b, "questions": _questions(conn, a, b), "two_insurers": _two_insurers(a, b), "filled": {k: v[1] for k, v in _filled(a, b, None).items()}}
    out["shown"] = hashlib.sha256(json.dumps([[{k: v for k, v in x.items() if k in ("patient_id", "first_name", "last_name", "dob", *(k for g in GROUPS for k in g))} for x in (a, b)], out["questions"]],
                                             default=str, sort_keys=True).encode()).hexdigest()
    return out


@app.get("/patients/{patient_id}/join/{other}", dependencies=[Depends(auth.require_role(*DESK))])
def side_by_side(patient_id: UUID, other: UUID, conn=conn_for):
    return _pair(conn, patient_id, other)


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
        "SELECT b.claim_id, b.encounter_id, b.clearinghouse_status, b.last_attempt_at, e.date_of_service, e.patient_id, payer_key(p.insurance_payer_id) AS payer, payer_key(p.insurance_member_id) AS member "
        "FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p ON p.patient_id = e.patient_id WHERE e.patient_id = ANY(%s) AND b.superseded_at IS NULL AND b.closed_at IS NULL "
        "AND b.clearinghouse_status IN ('review', 'pending', 'queued', 'submitting') FOR UPDATE OF b", (list(charts),)).fetchall()}


def _hold(conn, before: dict, why: str, *charts):
    """A claim whose insurer would change without anybody looking at it waits for the biller."""
    now = _unsent(conn, *charts)
    for i, was in before.items():
        c = now[i]
        if not was["payer"] or (was["payer"], was["member"]) == (c["payer"], c["member"]):
            continue
        if c["clearinghouse_status"] == "submitting":
            raise HTTPException(409, BUSY)
        words = lambda x: " ".join(v for v in (x["payer"], x["member"]) if v) or "no insurer"      # noqa: E731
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
        now = _pair(conn, patient_id, body.other)
        if now["shown"] != body.shown:
            raise HTTPException(409, {"code": "changed", "message": "One of the charts was changed meanwhile. Nothing was joined: look at both once more."})
        if open_ := [q["text"] for q in now["questions"] if q["code"] not in body.confirmed]:
            raise HTTPException(409, {"code": "questions", "message": " ".join(["Not joined yet.", *open_])})
        if now["two_insurers"] and not body.insurer:
            raise HTTPException(409, {"code": "insurer", "message": "Not joined yet: choose which insurance is right now."})
        claims = _unsent(conn, patient_id, body.other)
        targets = [{eye: t["mmhg"] for eye, t in pressure.current(conn, x).items() if t["mmhg"] is not None} for x in (patient_id, body.other)]
        filled = _filled(now["kept"], now["other"], body.insurer if now["two_insurers"] else None)
        join_id = conn.execute("SELECT chart_join(%s, %s, %s, %s::jsonb) AS id", (patient_id, body.other, body.reason, json.dumps(filled))).fetchone()["id"]
        _hold(conn, claims, "Two charts of this patient were joined.", patient_id)
    except psycopg.errors.LockNotAvailable:
        raise HTTPException(409, BUSY)
    if two := [f"{eye} {targets[0][eye]} and {targets[1][eye]}" for eye in ("OD", "OS") if eye in targets[0] and eye in targets[1] and targets[0][eye] != targets[1][eye]]:
        _task(conn, patient_id, "provider", "Target pressure: two charts said different things", f"Two charts of this patient were joined. Targets: {'; '.join(two)} mmHg. The newer one counts until you set another.")
    _checked_again(conn, patient_id)
    background.add_task(summary.look, user["clinic"], user["sub"], patient_id)
    return {"patient_id": patient_id, "join_id": join_id}


class Separate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/chart-joins/{join_id}/separate")
def separate(join_id: UUID, body: Separate, background: BackgroundTasks, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """They were two people after all. What came from the other chart goes back; what was written since stays where its visit is, else on the kept chart, and people are told to look."""
    j = conn.execute("SELECT * FROM chart_joins WHERE join_id = %s", (join_id,)).fetchone()
    if not j:
        raise HTTPException(404, "these charts are not joined")
    try:
        _locked(conn, j["kept"], j["other"])
        claims = _unsent(conn, j["kept"])
        conn.execute("SELECT chart_separate(%s, %s)", (join_id, body.reason))
        _hold(conn, claims, "Two charts that had been joined were separated again.", j["kept"], j["other"])
    except psycopg.errors.LockNotAvailable:
        raise HTTPException(409, BUSY)
    since = conn.execute("SELECT date_of_service FROM encounters WHERE patient_id = %s AND created_at > %s AND status <> 'cancelled' ORDER BY 1", (j["kept"], j["joined_at"])).fetchall()
    paid = conn.execute("SELECT count(*) AS n FROM patient_payments WHERE patient_id = %s AND taken_at > %s", (j["kept"], j["joined_at"])).fetchone()["n"]
    stayed = [f"{len(since)} visit{'s' * (len(since) > 1)} ({', '.join(str(e['date_of_service']) for e in since)})"] * bool(since) + [f"{paid} payment{'s' * (paid > 1)}"] * bool(paid)
    for pid in (j["kept"], j["other"]):
        _task(conn, pid, "technician", "Go through allergies, medicines and problems with the patient",
              f"This chart was joined with another person's from {db_day(conn, j['joined_at'])} to {db.today(conn)} and is separate again. What was added or stopped in that time may belong to the other one."
              + (f" On this chart stayed, from that time: {' and '.join(stayed)}." if stayed and pid == j["kept"] else ""))
        _checked_again(conn, pid)
        background.add_task(summary.look, user["clinic"], user["sub"], pid)
    return {"kept": j["kept"], "other": j["other"], "stayed": stayed}


def db_day(conn, at):
    return at.astimezone(conn.info.timezone).date()
