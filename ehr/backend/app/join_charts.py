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

from . import audit, auth, db, med_list, patients, pressure, summary
from .main import app, chart_list, check_eligibility, conn_for
from .textcheck import required_text, trim

DESK = ("frontdesk", "admin")
BUSY = "Somebody is working on one of these charts at this moment. Nothing was changed: try again in a minute."
# What belongs together is taken over together, never the street of one chart with the city of the other.
GROUPS = (("sex",), ("phone",), ("email",), ("address_line", "city", "state", "zip"), ("emergency_contact",), ("insurance_payer_id", "insurance_member_id"), ("language", "needs_interpreter"),
          ("primary_care_name", "primary_care_contact"), ("referring_name", "referring_contact"))
INSURER, LANGUAGE = GROUPS[5], GROUPS[6]
MIXED = "Two people were mixed up on this chart: go through the lists with the patient"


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
        raise HTTPException(409, {"code": "joined", "joined_into": str(j["kept"]), "message": f"This chart was joined with another chart of {j['first_name']} {j['last_name']}: use that one. If you were saving something, it was not saved."})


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


# Every chart as often as it has or had a name: the married name has the maiden name on file, and the chart joined into it.
FACES = ("(SELECT patient_id, first_name, last_name, dob, phone, name_key FROM patients UNION ALL SELECT p.patient_id, f.first_name, f.last_name, f.dob, p.phone, plain_name(f.first_name) || ' ' || plain_name(f.last_name) "
         "FROM former_identities f JOIN patients p USING (patient_id))")


def others(conn, p: dict) -> list[dict]:
    """Charts that look like the same person's, with what no check of this chart knows about. Read for one line: nobody has opened those charts (audit.a_line)."""
    pid = p["patient_id"]
    mine = conn.execute(f"SELECT * FROM {FACES} f WHERE patient_id = %s", (pid,)).fetchall()
    like = conn.execute(f"SELECT * FROM {FACES} f WHERE patient_id <> %(p)s AND (dob = ANY(%(d)s) OR name_key = ANY(%(n)s)) AND NOT {_apart('f.patient_id', '%(p)s::uuid')}",
                        {"p": pid, "d": [m["dob"] for m in mine], "n": [m["name_key"] for m in mine]}).fetchall()
    found = list({b["patient_id"] for b in like if any(patients.one_person(a, b) for a in mine)})
    if not found:
        return []
    now = lambda x: (patients.plain(x["first_name"]), patients.plain(x["last_name"]), x["dob"])      # noqa: E731
    with audit.a_line(conn):
        rows = audit.read(conn, "patients", conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = ANY(%s) ORDER BY created_at", (found,)).fetchall(), "patient_id")
        return [{**r, "same": now(r) == now(p), **_checked_lists(conn, r["patient_id"]),
                 "last_visit": conn.execute("SELECT max(date_of_service) AS d FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed')", (r["patient_id"],)).fetchone()["d"]} for r in rows]


def _checked_lists(conn, pid) -> dict:
    """What the drug checks read."""
    return {"allergies": [{k: a[k] for k in ("substance", "reaction")} for a in chart_list(conn, pid, "allergies", True)],
            "medications": [{k: m[k] for k in ("name", "eye", "sig")} for m in chart_list(conn, pid, "medications", True)],
            "problems": [{k: x[k] for k in ("description", "eye")} for x in chart_list(conn, pid, "problems", True)]}


def mixed_up(conn, pid) -> str | None:
    """This chart was joined with another person's and separated again, and nobody has gone through its lists since."""
    t = conn.execute("SELECT detail FROM tasks WHERE patient_id = %s AND title = %s AND status = 'open' ORDER BY created_at DESC LIMIT 1", (pid, MIXED)).fetchone()
    return t and t["detail"]


@app.get("/chart-doubles", dependencies=[Depends(auth.require_role(*DESK))])
def doubles(conn=conn_for):
    """Pairs of charts that look like one person each, for a quiet moment at the front desk. At most 50."""
    pair = "SELECT a.patient_id AS a, b.patient_id AS b, a.first_name, a.last_name, a.dob, a.phone, b.first_name AS first2, b.last_name AS last2, b.dob AS dob2, b.phone AS phone2 FROM faces a JOIN faces b ON {} AND a.patient_id < b.patient_id"
    rows = conn.execute(f"WITH faces AS MATERIALIZED {FACES} {pair.format('a.dob = b.dob')} UNION {pair.format('a.name_key = b.name_key')} ORDER BY last_name, first_name, a, b").fetchall()
    pairs = list(dict.fromkeys((r["a"], r["b"]) for r in rows if patients.one_person(r, {"first_name": r["first2"], "last_name": r["last2"], "dob": r["dob2"], "phone": r["phone2"]})))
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
    return a == b or isinstance(a, str) and isinstance(b, str) and " ".join(a.lower().split()) == " ".join(b.lower().split())


def _filled(kept: dict, other: dict, insurer: str | None) -> dict:
    """{column: [now, then]}: what the kept chart does not say and the other one does; the insurer as chosen."""
    out = {}
    for group in GROUPS:
        a, b = ({k: None if _blank(x[k]) or k == "sex" and x[k] == "U" else x[k] for k in group} for x in (kept, other))
        fits = all(v is None or _same(v, b[k]) for k, v in a.items())
        if group == INSURER and insurer == "other" or (b["needs_interpreter"] and not a["needs_interpreter"] if group == LANGUAGE and not fits else fits):       # an interpreter that is needed is never lost
            new = {k: [kept[k], b[k]] for k in group if not (a[k] is not None and _same(a[k], b[k])) and (b[k] is not None or a[k] is not None)}
            out |= new and {k: new.get(k, [kept[k], kept[k]]) for k in group}       # the whole group, so that the whole group goes back (chart_separate)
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
            "allergies": chart_list(conn, pid, "allergies", True), "medications": chart_list(conn, pid, "medications", True), "problems": chart_list(conn, pid, "problems", True),
            "visits": audit.read(conn, "encounters", visits, "encounter_id"), "appointments": audit.read(conn, "appointments", booked, "appointment_id"),
            "joined": len(joins(conn, pid))}


def _day(d) -> str:
    return f"{d:%b} {d.day}, {d.year}"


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


def _pair(conn, kept: UUID, other: UUID) -> dict:
    for x in (kept, other):                               # `kept` too: somebody may have joined it while this press waited for the lock
        leads_on(conn, x)
    rows = {r["patient_id"]: r for r in conn.execute("SELECT * FROM patients WHERE patient_id IN (%s, %s)", (kept, other)).fetchall()}
    if kept == other or len(rows) != 2:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", list(rows.values()), "patient_id")
    a, b = _side(conn, rows[kept]), _side(conn, rows[other])
    out = {"kept": a, "other": b, "questions": _questions(conn, a, b), "two_insurers": _two_insurers(a, b), "filled": {k: v[1] for k, v in _filled(a, b, None).items() if v[0] != v[1]}}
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
                    out.append(f"{what} {off['name']}: taken off{f' on {_day(db_day(conn, off['at']))}' if off['at'] else ''}, \u201c{off['why'] or 'no reason given'}\u201d.")
    return list(dict.fromkeys(out))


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
        targets = [{eye: t["mmhg"] for eye, t in pressure.current(conn, x).items()} for x in (patient_id, body.other)]
        crossed = _crossed(conn, patient_id, body.other)
        filled = _filled(now["kept"], now["other"], body.insurer if now["two_insurers"] else None)
        join_id = conn.execute("SELECT chart_join(%s, %s, %s, %s::jsonb) AS id", (patient_id, body.other, body.reason, json.dumps(filled))).fetchone()["id"]
        _hold(conn, claims, "Two charts of this patient were joined.", patient_id)
    except psycopg.errors.LockNotAvailable:
        raise HTTPException(409, BUSY)
    if two := [f"{eye} {targets[0][eye] or 'taken away'} and {targets[1][eye] or 'taken away'}" for eye in ("OD", "OS") if eye in targets[0] and eye in targets[1] and targets[0][eye] != targets[1][eye]]:
        _task(conn, patient_id, "provider", "Target pressure: two charts said different things", f"Two charts of this patient were joined. Targets: {'; '.join(two)} mmHg. The newer one counts until you set another.")
    if crossed:
        _task(conn, patient_id, "technician", "Two charts were joined: ask the patient about these", "On one chart it is on the list, on the other it was taken off. It is on the list now. " + " ".join(crossed))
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
        before = conn.execute("SELECT * FROM patients WHERE patient_id = %s", (j["kept"],)).fetchone()
        if not before:
            leads_on(conn, j["kept"])
        conn.execute("SELECT chart_separate(%s, %s)", (join_id, body.reason))
        _hold(conn, claims, "Two charts that had been joined were separated again.", j["kept"], j["other"])
    except psycopg.errors.LockNotAvailable:
        raise HTTPException(409, BUSY)
    clinical, desk = _sort_out(conn, j, before, user)
    first, last = _day(db_day(conn, j["joined_at"])), _day(db.today(conn))
    days = f"This chart was joined with another person's {f'on {first}' if first == last else f'from {first} to {last}'}, by mistake, and is separate again."
    for pid in (j["kept"], j["other"]):
        lines = lambda x: "\n".join(f"- {t}" for t in (t.replace("{kept}", "this chart" if pid == j["kept"] else "the other chart").replace("{other}", "the other chart" if pid == j["kept"] else "this chart") for t in x))      # noqa: E731, B023
        _task(conn, pid, "technician", MIXED, f"{days} Ask this patient about every allergy, medicine and problem." + (f" From that time, for one of the two:\n{lines(clinical)}" if clinical else ""))
        if desk:
            _task(conn, pid, "frontdesk", "Two people were mixed up on this chart: sort out what belongs to whom", f"{days} From that time, for one of the two:\n{lines(desk)}")
        _checked_again(conn, pid)
        background.add_task(summary.look, user["clinic"], user["sub"], pid)
    return {"kept": j["kept"], "other": j["other"], "stayed": [t.replace("{kept}", "this chart").replace("{other}", "the other chart") for t in dict.fromkeys(clinical + desk)]}


def _sort_out(conn, j: dict, before: dict, user) -> tuple[list[str], list[str]]:
    """After chart_separate(): what was written while the charts were joined and is not tied to a visit can be either person's. An allergy or a disease then stands on both, and what was taken off is
    back, because the drug checks must not lose it; all the rest is named. Returns the lines for the technician and for the front desk ({kept}, {other} = the two charts)."""
    kept, other, at = j["kept"], j["other"], j["joined_at"]
    q = lambda sql, *a: conn.execute(sql, a).fetchall()      # noqa: E731
    on = lambda t: _day(db_day(conn, t))      # noqa: E731
    since = lambda tab, key, more="true": q(f"SELECT * FROM {tab} x WHERE patient_id = %s AND NOT (%s::jsonb ? x.{key}::text) AND {more} ORDER BY 1", kept, json.dumps(j["had"].get(tab, [])))      # noqa: E731
    where, clinical, desk = {kept: "{kept}", other: "{other}"}, [], []

    def once(pid, tab, r, *same):
        """The entry on this chart too, unless it is there."""
        cols = {"allergies": ("substance", "reaction", "severity"), "problems": ("code", "description", "eye"), "medications": ("name", "eye", "sig")}[tab]
        is_on = "removed_at IS NULL" if tab == "allergies" else "status = 'active'"
        if not q(f"SELECT 1 FROM {tab} WHERE patient_id = %s AND {is_on} AND " + " AND ".join(f"lower({c}) IS NOT DISTINCT FROM lower(%s)" for c in same), pid, *(r[c] for c in same)):
            conn.execute(f"INSERT INTO {tab} (clinic_id, patient_id, source, {', '.join(cols)}) VALUES (current_clinic(), %s, %s, {', '.join(['%s'] * len(cols))})", (pid, user["role"], *(r[c] for c in cols)))

    eye = lambda r: "" if r["eye"] in (None, "NA") else f" {r['eye']}"      # noqa: E731
    for a in since("allergies", "allergy_id", "removed_at IS NULL"):
        once(other, "allergies", a, "substance", "reaction")
        clinical.append(f"Allergy {a['substance']}{f' ({a['reaction']})' if a['reaction'] else ''}, written down on {on(a['recorded_at'])}: now on both charts.")
    for p in since("problems", "problem_id", "status = 'active' AND encounter_id IS NULL"):
        once(other, "problems", p, "code", "description", "eye")
        clinical.append(f"Problem {p['description']}{eye(p)}, written down on {on(p['recorded_at'])}: now on both charts.")
    for m in since("medications", "med_id", "status = 'active' AND encounter_id IS NULL"):
        clinical.append(f"Medicine {m['name']}{eye(m)}, written down on {on(m['recorded_at'])}: stands on {{kept}}.")
    here = "patient_id IN (%s, %s) AND (%s::jsonb ? {k}::text OR patient_id = %s)"
    mine = lambda tab, k, more: q(f"SELECT * FROM {tab} x WHERE {here.format(k=k)} AND {more} ORDER BY 1", kept, other, json.dumps(j["had"].get(tab, [])), other, at)      # noqa: E731
    for a in mine("allergies", "allergy_id", "removed_at > %s"):
        once(a["patient_id"], "allergies", a, "substance", "reaction")
        clinical.append(f"Allergy {a['substance']} was taken off on {on(a['removed_at'])} (\u201c{a['removed_reason']}\u201d): it is on {where[a['patient_id']]} again.")
    # ended or stopped at a visit of one's own, it stays so
    theirs = "NOT EXISTS (SELECT 1 FROM {t} JOIN encounters e USING (encounter_id) WHERE {on} AND e.patient_id = x.patient_id)"
    for p in mine("problems", "problem_id", "ended_at > %s AND " + theirs.format(t="problems r", on="r.problem_id = x.replaced_by")):
        once(p["patient_id"], "problems", p, "code", "description", "eye")
        clinical.append(f"Problem {p['description']}{eye(p)} was ended on {on(p['ended_at'])} (\u201c{p['ended_reason']}\u201d): it is on {where[p['patient_id']]} again.")
    for m in mine("medications", "med_id", "stopped_at > %s AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = x.stopped_encounter AND e.patient_id = x.patient_id)"):
        why = f"Medicine {m['name']}{eye(m)} was stopped on {on(m['stopped_at'])} (\u201c{m['stopped_reason'] or 'no reason given'}\u201d)"
        if m["stopped_encounter"]:      # by the plan for the other person
            once(m["patient_id"], "medications", m, "name", "eye", "sig")
            clinical.append(f"{why} at a visit of the other person: it is on {where[m['patient_id']]} again.")
        else:
            clinical.append(f"{why} on {where[m['patient_id']]}: ask both patients whether they still take it.")
    for t in since("treatments", "treatment_id", "encounter_id IS NULL AND removed_at IS NULL"):
        clinical.append(f"Treatment {t['name']}{eye(t)} of {_day(t['done_on'])}: stands on {{kept}}.")
    for t in since("iop_targets", "target_id"):
        clinical.append(f"Target pressure {t['eye']} {t['mmhg'] or 'taken away'}, set on {on(t['set_at'])}: stands on {{kept}}. Ask the physician.")
    for s in since("imaging_studies", "study_id", "encounter_id IS NULL"):
        clinical.append(f"Images ({s['kind']}{eye(s)}) filed on {on(s['created_at'])}: stand on {{kept}}.")
    for v in since("encounters", "encounter_id", "status <> 'cancelled'"):
        line = f"The visit of {_day(v['date_of_service'])}, with all that was written at it: stands on {{kept}}."
        clinical.append(line)
        desk.append(line)
    # the day of an appointment is the clinic's, as is every date here
    for a in since("appointments", "appointment_id", "encounter_id IS NULL AND status = 'scheduled'"):
        desk.append(f"Appointment on {on(a['starts_at'])}{f' ({a['reason']})' if a['reason'] else ''}: stands on {{kept}}.")
    for r in since("recalls", "recall_id", "encounter_id IS NULL AND status IN ('due', 'scheduled')"):
        desk.append(f"Follow-up due on {_day(r['due_on'])}: stands on {{kept}}.")
    for y in since("patient_payments", "payment_id"):
        desk.append(f"{y['kind'].capitalize()} of ${abs(y['amount'])} ({y['method']}) on {on(y['taken_at'])}: stands on {{kept}}. If it belongs to {{other}}, take it back on {{kept}} and enter it on {{other}}.")
    was = {**j["kept_details"], **{k: v[1] for k, v in j["filled"].items()}}
    for k in ("first_name", "last_name", "dob", *(k for g in GROUPS for k in g)):
        if (was.get(k) or None) != (str(before[k]) if k == "dob" else before[k] or None):
            desk.append(f"{'Birthday' if k == 'dob' else k.replace('_', ' ').capitalize()} was changed from \u201c{was.get(k) or 'nothing'}\u201d to \u201c{before[k] or 'nothing'}\u201d: "
                        + ("taken off {kept} again, because it had come from {other}." if k in j["filled"] else "it stands on {kept}."))
    return clinical, desk


def db_day(conn, at):
    return at.astimezone(conn.info.timezone).date()
