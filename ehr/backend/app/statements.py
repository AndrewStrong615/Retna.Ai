"""What a patient gets on paper about money (migration 057): the statement of what is left to pay, and a receipt for a payment. Both write themselves; this app sends nothing and charges no card.

The rule of the statement: ONLY WHAT IS CERTAIN IS ASKED FOR. A visit whose newest claim nobody has decided or closed (also a correction under way), or that waits for a second insurer, is named as
"not known yet" with its day and without an amount. What came in is counted toward the oldest certain visit first, as the balance does, so the page never asks for more than the balance.
No diagnosis, no treatment, no birthday and no staff note is on it: it goes by mail and others may open it.

A page is due when something is certain and the last one is 30 days old. It is due at once when the page the patient holds asks for too much by now (a corrected claim, a write-off, a correction under
way): the new one names it, and when nothing is left to ask for it is a letter that takes the old one back. Before real use a biller and a lawyer have to confirm the wording.
"""
import datetime as dt
import hashlib
import json
from decimal import Decimal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from . import audit, auth, db
from .main import app, conn_for
from .payments import DESK

EVERY = 30      # days between two statements
JAM = dt.timedelta(days=3)      # so long the pages of one press can be printed again; later they would go out with an old day on them
CLINIC = "name, address_line, city, state, zip, phone"
NEWER = "A page for this patient was printed a moment ago. Look at it before you print another one."
WITH_INSURER = ("submitting", "submitted", "accepted")
# One SQL statement, so that all numbers are of one moment. Money leaves it as text: JSON numbers would come back as floats.
# `joins`: the moments at which a page or a payment came over from another chart of the same person (join_charts.py)
FACTS = """
WITH came AS MATERIALIZED (SELECT x.id::uuid, jsonb_agg(j.joined_at) AS joins FROM chart_joins j, jsonb_array_elements_text(coalesce(j.moved -> 'patient_statements', '[]') || coalesce(j.moved -> 'patient_payments', '[]')) x(id)
                           WHERE j.undone_at IS NULL GROUP BY 1)
SELECT p.patient_id, p.first_name, p.last_name, p.dob, p.address_line, p.city, p.state, p.zip, p.phone, p.language, p.needs_interpreter, b.balance,
  (SELECT coalesce(jsonb_agg(jsonb_build_object('encounter_id', e.encounter_id, 'day', e.date_of_service, 'status', l.clearinghouse_status, 'closed', l.closed_at IS NOT NULL, 'counts', s.claim_id IS NOT NULL,
                                                'self_pay', s.self_pay, 'charged', c.total_charges::text, 'insurance', CASE WHEN NOT s.self_pay THEN c.paid_amount END::text,
                                                'second', CASE WHEN s.second_status = 'paid' THEN s.second_paid END::text, 'by_hand', s.second_status = 'closed', 'share', s.share::text, 'written_off', s.written_off::text, 'waiting', s.waiting > 0)
                             ORDER BY s.posted_at, e.encounter_id), '[]')
     FROM encounters e LEFT JOIN billing_claims l ON l.encounter_id = e.encounter_id AND l.superseded_at IS NULL LEFT JOIN visit_shares s ON s.encounter_id = e.encounter_id AND s.patient_id = e.patient_id
     LEFT JOIN billing_claims c ON c.claim_id = s.claim_id WHERE e.patient_id = p.patient_id AND (l.claim_id IS NOT NULL OR s.claim_id IS NOT NULL)) AS visits,
  (SELECT coalesce(jsonb_agg(jsonb_build_object('payment_id', y.payment_id, 'kind', y.kind, 'amount', y.amount::text, 'method', y.method, 'at', y.taken_at, 'voids', y.voids, 'joins', coalesce(c.joins, '[]')) ORDER BY y.taken_at), '[]')
     FROM patient_payments y LEFT JOIN came c ON c.id = y.payment_id WHERE y.patient_id = p.patient_id AND y.method <> 'writeoff') AS payments,
  (SELECT coalesce(jsonb_agg(jsonb_build_object('id', t.statement_id, 'at', t.printed_at, 'amount', t.amount::text, 'days', (SELECT coalesce(jsonb_agg(v -> 'day'), '[]') FROM jsonb_array_elements(t.content -> 'visits') v WHERE v ->> 'left' <> '0.00'), 'replaces', coalesce(t.content -> 'replaces', '[]'), 'joins', coalesce(c.joins, '[]')) ORDER BY t.printed_at DESC), '[]')
     FROM patient_statements t LEFT JOIN came c ON c.id = t.statement_id WHERE t.patient_id = p.patient_id AND NOT t.statement_id = ANY (%(without)s)) AS printed
FROM patients p JOIN patient_balances b USING (patient_id) WHERE """
# who can be due at all: somebody who owes, or whose newest page asks for more than was paid since, or something was decided since (then the money may have been for that); of joined charts all, because each had pages of its own
SOMEBODY = """(b.balance > 0 OR p.patient_id IN (SELECT kept FROM chart_joins WHERE undone_at IS NULL)
              OR (SELECT t.amount > 0 AND (EXISTS (SELECT 1 FROM encounters e JOIN billing_claims c USING (encounter_id) WHERE e.patient_id = p.patient_id AND greatest(c.created_at, c.posted_at, c.closed_at) > t.printed_at)
                    OR EXISTS (SELECT 1 FROM encounters e JOIN second_claims z USING (encounter_id) WHERE e.patient_id = p.patient_id AND greatest(z.created_at, z.posted_at, z.closed_at, z.superseded_at) > t.printed_at)
                    OR EXISTS (SELECT 1 FROM patient_payments w WHERE w.patient_id = p.patient_id AND w.method = 'writeoff' AND w.taken_at > t.printed_at) OR t.amount > (SELECT coalesce(sum(y.amount), 0) FROM patient_payments y WHERE y.patient_id = p.patient_id AND y.kind = 'payment' AND y.taken_at > t.printed_at
                                                                           AND NOT EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id)))
                  FROM patient_statements t WHERE t.patient_id = p.patient_id ORDER BY t.printed_at DESC LIMIT 1))
              ORDER BY lower(p.last_name), lower(p.first_name), p.patient_id"""


def _money(x) -> str:
    return f"{x:.2f}"


def _facts(conn, where, without=(), **args) -> list:
    rows = conn.execute(FACTS + where, {"without": list(without), **args}).fetchall()
    return audit.read(conn, "patients", rows, "patient_id")


def _clinic(conn) -> dict:
    return conn.execute(f"SELECT {CLINIC} FROM clinics WHERE clinic_id = current_clinic()").fetchone()


def _unknown(v) -> str | None:
    """Why nobody can say yet what this visit costs the patient; None = it is certain (also: nothing)."""
    if v["waiting"]:
        return "We are waiting for your other insurance."
    if v["status"] in (None, "paid") or v["closed"]:
        return None
    if v["counts"]:
        return "We are checking this bill again."
    return "Your insurance has not answered yet." if v["status"] in WITH_INSURER else "We are still working on this bill."


def _chart(x, at) -> tuple:
    """On which chart a page or a payment stood at that moment: two of them stood on the same one if the same joins brought them here since."""
    return tuple(sorted(j for j in x["joins"] if j > at))


def _held(printed, payments) -> tuple:
    """The pages in the patient's hand that still count, newest first: a page replaces all before it, on its own chart (two charts that were joined since had one each).
    `open` = what is left of each once the payments made after it are counted; also what came in beyond that. Money given back does not reopen a page that was paid; a payment that was taken back does."""
    held = [t for i, t in enumerate(printed) if not any(_chart(u, u["at"]) == _chart(t, u["at"]) for u in printed[:i])] if any(t["joins"] for t in printed) else printed[:1]
    back = {y["voids"] for y in payments if y["kind"] == "void"}
    over = Decimal(0)
    for t in held:
        t["open"], t["settled"] = t["amount"], False
    for y in payments:
        money = y["amount"] if y["kind"] == "payment" and y["payment_id"] not in back else 0
        its = [t for t in reversed(held) if y["at"] > t["at"] and _chart(y, y["at"]) == _chart(t, y["at"])]
        for t in its:
            part = min(money, t["open"])
            t["settled"] = t["settled"] or money == t["amount"]      # one payment of exactly what the page asks for is the payment of that page
            t["open"], money = t["open"] - part, money - part
        over += money if its else 0
    return held, over


def _named(ask, earlier, *more) -> list:
    """The pages a new one tells the patient not to pay: those of an earlier page once more (not one that asked for no more than this one does: "please pay $40, do not pay $40"), and its own."""
    named = [x for x in earlier if Decimal(x["amount"]) > Decimal(ask)] + [x for m in more for x in m]
    return [x for i, x in enumerate(named) if x not in named[:i]]


def state(f, clinic, today, letter=False) -> dict:
    """What one patient's page says today, and whether it is time to print it. `page` is None when there is nothing to say (`letter`: also then it is written, for the one that is printed again)."""
    at = dt.datetime.fromisoformat      # in the clinic's time zone, so .date() is its day
    known = lambda x: {**x, "at": at(x["at"]), "amount": Decimal(x["amount"]), "joins": [at(j) for j in x["joins"]]}      # noqa: E731
    visits = sorted(({**v, "why": _unknown(v)} for v in f["visits"]), key=lambda v: v["day"])
    payments = [known(y) for y in f["payments"]]
    printed = [known(t) for t in f["printed"]]
    held, over = _held(printed, payments)
    since = min((t["at"] for t in held), default=None)
    left_over, before = sum((y["amount"] for y in payments), Decimal(0)), sum((y["amount"] for y in payments if since and y["at"] <= since), Decimal(0))
    rows, others = [], -over      # others: money since then that went to visits which are on none of those pages, such as today's copay: it did not pay them
    for v in visits:
        if v["why"] or not v["counts"]:
            continue
        share, off = Decimal(v["share"]), Decimal(v["written_off"])
        paid, had = (min(max(m, Decimal(0)), share - off) for m in (left_over, before))
        left_over, before = left_over - paid, before - had
        if not any(v["day"] in t["days"] for t in held):
            others += max(paid - had, Decimal(0))
        if share - off == paid and not (since and paid > had):      # nothing left to pay, and that is no news since the last page
            continue
        paid_by = Decimal(v["insurance"] or 0) + Decimal(v["second"] or 0)
        rest = Decimal(v["charged"]) - paid_by - share
        # what the insurers paid and what was taken off are one number where nobody knows how it splits: the second insurer's part was settled by hand, or the split does not add up
        one = rest < 0 or v["by_hand"]
        rows.append({"day": v["day"], "charged": _money(Decimal(v["charged"])), "insurance": None if v["self_pay"] or one else _money(paid_by), "taken_off": None if one else _money(rest), "together": _money(Decimal(v["charged"]) - share) if one else None,
                     "part": _money(share), "not_charged": _money(off), "paid": _money(paid), "left": _money(share - off - paid)})
    for t in held:
        if others > 0 and not t["settled"]:
            t["open"], others = min(t["open"] + others, t["amount"]), others - (t["amount"] - t["open"])
    ask = sum((Decimal(r["left"]) for r in rows), Decimal(0))
    unknown = [{"day": v["day"], "why": v["why"]} for v in visits if v["why"]]
    old, too_much = sum((t["amount"] for t in held), Decimal(0)), sum((t["open"] for t in held), Decimal(0)) > ask      # the pages they hold ask for more than they owe
    last = held[0]["at"].date() if held else None
    due = too_much or bool(ask) and (not old or (today - last).days >= EVERY)
    page = None
    if ask or too_much or letter:
        taken_back = {y["voids"]: y["at"] for y in payments if y["kind"] == "void"}
        paid = []      # since the page they hold; on a first page the table says it all
        for y in payments if since else ():
            back = taken_back.get(y["payment_id"])
            if y["kind"] != "void" and (y["at"] > since and not back or back and back > since >= y["at"]):      # one that was entered and taken back in between is a slip of the pen
                paid.append({"day": y["at"].date().isoformat(), "kind": y["kind"], "amount": _money(abs(y["amount"])), "method": y["method"], "taken_back": back and back.date().isoformat()})
        name = " ".join(x for x in (f["first_name"], f["last_name"]) if x)
        town = " ".join(x for x in (", ".join(x for x in (f["city"], f["state"]) if x), f["zip"]) if x)
        replaces = [{"day": t["at"].date().isoformat(), "amount": _money(t["amount"])} for t in held if t["open"]] if too_much else []
        if printed and today - printed[0]["at"].date() <= JAM:      # nobody knows yet whether the last page went out, so what it told the patient not to pay is told again
            replaces = _named(ask, printed[0]["replaces"], replaces)
        child = today.year - f["dob"].year - ((today.month, today.day) < (f["dob"].month, f["dob"].day)) < 18
        page = {"clinic": clinic, "to": [("Parent or guardian of " if child else "") + name, *(x for x in (f["address_line"], town) if x)], "patient": name, "ask": _money(ask), "visits": rows, "unknown": unknown, "payments": paid,
                "replaces": replaces}
        # what the page says about money and to whom: when this is unchanged, printing again gives the very same page
        page["version"] = hashlib.sha256(json.dumps([page[k] for k in ("clinic", "to", "ask", "visits", "unknown")], sort_keys=True).encode()).hexdigest()[:16]
        page["day"] = today.isoformat()
    return {"patient_id": f["patient_id"], "first_name": f["first_name"], "last_name": f["last_name"], "language": f["language"], "needs_interpreter": f["needs_interpreter"], "ask": _money(ask), "on_hold": _money(max(f["balance"] - ask, Decimal(0))), "unknown": unknown, "due": due, "takes_back": too_much and not ask,
            "no_address": not all(f[k] for k in ("address_line", "city", "state", "zip")), "today": today.isoformat(), "holds": [t["id"] for t in held], "last": {"day": last.isoformat(), "amount": _money(old), "too_much": too_much} if held else None, "page": page}


def _one_at_a_time(conn):
    """Two desks that press at the same moment must not print everybody twice."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('patient statements'), hashtext(current_clinic()::text))")


def _store(conn, s, batch=None, statement_id=None) -> dict:
    row = conn.execute("INSERT INTO patient_statements (statement_id, patient_id, batch, amount, content) VALUES (coalesce(%s, gen_random_uuid()), %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING statement_id",
                       (statement_id, s["patient_id"], batch, s["page"]["ask"], Jsonb(s["page"]))).fetchone()
    if not row:
        raise HTTPException(409, "this page number is already used; reload the page")
    return {"statement_id": row["statement_id"], "no_address": s["no_address"], **s["page"]}


def _right(t, before, now, clinic, today) -> tuple:
    """Whether the page `t` can be printed again word for word, and what it would say today. `before` = the facts without it."""
    same = state(before, clinic, today)
    if not same["page"] and t["content"]["replaces"] and not t["amount"]:      # a letter stays true as long as nothing is asked for, however often it was printed
        same = state(now, clinic, today, letter=True)
    return bool(same["page"]) and same["page"]["version"] == t["content"]["version"], same["page"]


def _again(conn, t, before, now, clinic, today, batch=None) -> dict | None:
    """The page `t` once more: a lost answer, a paper jam, a closed print window. The very same page if it is still right, else a new one; None if there is nothing to say any more.
    What it told the patient not to pay stays on it, and it names itself too if it asks for too much by now: nobody knows whether it went out."""
    (right, page), s = _right(t, before, now, clinic, today), state(now, clinic, today)
    if right:
        return {"statement_id": t["statement_id"], "no_address": s["no_address"], **t["content"]}
    page = page or s["page"]
    if not page:
        return None
    return _store(conn, {**s, "page": {**page, "replaces": _named(page["ask"], t["content"]["replaces"], page["replaces"], (s["page"] or page)["replaces"])}}, batch)


@app.get("/statements", dependencies=[Depends(auth.require_role(*DESK))])
def statements(conn=conn_for):
    """Everybody who owes something or holds a page that asks for too much: what can be asked for now, what is on hold, whether a page is due, and each press on "Print statements" of the last days."""
    clinic, today = _clinic(conn), db.today(conn)
    people = [{k: v for k, v in state(f, clinic, today).items() if k != "page"} for f in _facts(conn, SOMEBODY)]
    people = [p for p in people if p["due"] or Decimal(p["ask"]) or Decimal(p["on_hold"])]
    presses = conn.execute("SELECT t.batch, min(t.printed_at) AS printed_at, count(DISTINCT t.patient_id) AS pages, min(u.full_name) AS printed_by FROM patient_statements t JOIN users u ON u.user_id = t.printed_by "
                           "WHERE t.batch IS NOT NULL GROUP BY 1 HAVING min(t.printed_at) > now() - %s ORDER BY 2 DESC", (JAM,)).fetchall()
    return {"patients": people, "due": sum(p["due"] for p in people), "batches": presses, "missing": [k for k in ("address_line", "phone") if not clinic[k]]}


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch: UUID      # made by the page: pressing again after a lost answer, a paper jam or a closed print window prints the same people


@app.post("/statements", dependencies=[Depends(auth.require_role(*DESK))])
def print_due(body: Batch, conn=conn_for):
    """The pages of everybody who is due. The same batch again gives the same pages; whose numbers have changed since gets a new one, and who has nothing to pay any more, or got a newer page since, is left out."""
    _one_at_a_time(conn)
    clinic, today = _clinic(conn), db.today(conn)
    all_of_it = conn.execute("SELECT * FROM patient_statements WHERE batch = %s ORDER BY printed_at", (body.batch,)).fetchall()
    if not all_of_it:
        return {"pages": [_store(conn, s, body.batch) for s in (state(f, clinic, today) for f in _facts(conn, SOMEBODY)) if s["due"]], "left_out": 0}
    if all_of_it[0]["printed_at"] < dt.datetime.now(dt.timezone.utc) - JAM:
        raise HTTPException(409, "These pages are too old to print again. Open the patient's statement and print a new one.")
    people = list({t["patient_id"] for t in audit.read(conn, "patient_statements", all_of_it, "statement_id")})
    before, now = ({f["patient_id"]: f for f in _facts(conn, "p.patient_id = ANY (%(who)s)", without=ids, who=people)} for ids in ([t["statement_id"] for t in all_of_it], ()))
    held = {i for f in now.values() for i in state(f, clinic, today)["holds"]}
    had = {t["patient_id"]: t for t in all_of_it if str(t["statement_id"]) in held}      # the newest of each that no later page has replaced (two charts that were joined since may have one each)
    pages = [x for x in (_again(conn, t, before[pid], now[pid], clinic, today, body.batch) for pid, t in had.items()) if x]
    return {"pages": pages, "left_out": len(people) - len(pages)}


def _of(conn, patient_id, without=()) -> dict:
    rows = _facts(conn, "p.patient_id = %(p)s", without=without, p=patient_id)
    if not rows:
        raise HTTPException(404, "patient not found")
    return rows[0]


@app.get("/patients/{patient_id}/statement", dependencies=[Depends(auth.require_role(*DESK))])
def statement(patient_id: UUID, conn=conn_for):
    now, clinic, today = _of(conn, patient_id), _clinic(conn), db.today(conn)
    printed = conn.execute("SELECT t.statement_id, t.amount, t.content, t.printed_at, t.printed_at::date AS day, u.full_name AS printed_by FROM patient_statements t JOIN users u ON u.user_id = t.printed_by WHERE t.patient_id = %s ORDER BY t.printed_at DESC",
                           (patient_id,)).fetchall()
    t = printed[0] if printed and printed[0]["printed_at"] > dt.datetime.now(dt.timezone.utc) - JAM else None
    again = t and _right(t, _of(conn, patient_id, [t["statement_id"]]), now, clinic, today)[0]
    return {**state(now, clinic, today), "again": again and t["statement_id"] or None, "printed": audit.read(conn, "patient_statements", printed, "statement_id"), "missing": [k for k in ("address_line", "phone") if not clinic[k]]}


class One(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement_id: UUID      # made by the page: one press is one page on file, however often it is sent
    version: str            # of the page on the screen
    last: UUID | None      # the newest page printed for this patient that the screen knew


@app.post("/patients/{patient_id}/statement", dependencies=[Depends(auth.require_role(*DESK))])
def print_one(patient_id: UUID, body: One, conn=conn_for):
    """The page for one patient, also before it is due (somebody stands at the desk and asks for it)."""
    _one_at_a_time(conn)
    had = conn.execute("SELECT * FROM patient_statements WHERE statement_id = %s AND patient_id = %s", (body.statement_id, patient_id)).fetchall()
    if had:
        t = audit.read(conn, "patient_statements", had, "statement_id")[0]
        now = _of(conn, patient_id)
        if now["printed"][0]["id"] != str(t["statement_id"]):      # a newer one is on file: from another desk, or from this very press, whose answer was lost twice
            raise HTTPException(409, NEWER)
        again = _again(conn, t, _of(conn, patient_id, [t["statement_id"]]), now, _clinic(conn), db.today(conn))
        if not again:
            raise HTTPException(409, "What this patient owes has changed. Look at the page again before you print it.")
        return again
    s = state(f := _of(conn, patient_id), _clinic(conn), db.today(conn))
    if body.last != (UUID(f["printed"][0]["id"]) if f["printed"] else None):      # another desk, or another window of this one
        raise HTTPException(409, NEWER)
    if not s["page"] or s["page"]["version"] != body.version:
        raise HTTPException(409, "What this patient owes has changed. Look at the page again before you print it.")
    return _store(conn, s, statement_id=body.statement_id)


@app.get("/payments/{payment_id}/receipt", dependencies=[Depends(auth.require_role(*DESK))])
def receipt(payment_id: UUID, conn=conn_for):
    """For money that came in or was given back; the same receipt again at any time. One that was taken back says so."""
    y = conn.execute("SELECT y.payment_id, y.kind, y.amount, y.method, y.taken_at::date AS day, u.full_name AS taken_by, concat_ws(' ', p.first_name, p.last_name) AS patient, "
                     "(SELECT v.taken_at::date FROM patient_payments v WHERE v.voids = y.payment_id) AS taken_back FROM patient_payments y JOIN users u ON u.user_id = y.taken_by JOIN patients p USING (patient_id) "
                     "WHERE payment_id = %s AND kind IN ('payment', 'refund')", (payment_id,)).fetchall()
    if not y:
        raise HTTPException(404, "payment not found")
    r = audit.read(conn, "patient_payments", y, "payment_id")[0]
    return {**r, "amount": _money(abs(r["amount"])), "number": str(r["payment_id"])[:8].upper(), "clinic": _clinic(conn)}
