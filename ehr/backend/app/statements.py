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
CLINIC = "name, address_line, city, state, zip, phone"
WITH_INSURER = ("submitting", "submitted", "accepted")
# One SQL statement, so that all numbers are of one moment. Money leaves it as text: JSON numbers would come back as floats.
FACTS = """
SELECT p.patient_id, p.first_name, p.last_name, p.dob, p.address_line, p.city, p.state, p.zip, p.phone, p.language, p.needs_interpreter, b.balance,
  (SELECT coalesce(jsonb_agg(jsonb_build_object('encounter_id', e.encounter_id, 'day', e.date_of_service, 'status', l.clearinghouse_status, 'closed', l.closed_at IS NOT NULL, 'counts', s.claim_id IS NOT NULL,
                                                'self_pay', s.self_pay, 'charged', c.total_charges::text, 'insurance', CASE WHEN NOT s.self_pay THEN c.paid_amount END::text,
                                                'second', CASE WHEN s.second_status = 'paid' THEN s.second_paid END::text, 'share', s.share::text, 'written_off', s.written_off::text, 'waiting', s.waiting > 0)
                             ORDER BY s.posted_at, e.encounter_id), '[]')
     FROM encounters e LEFT JOIN billing_claims l ON l.encounter_id = e.encounter_id AND l.superseded_at IS NULL LEFT JOIN visit_shares s ON s.encounter_id = e.encounter_id AND s.patient_id = e.patient_id
     LEFT JOIN billing_claims c ON c.claim_id = s.claim_id WHERE e.patient_id = p.patient_id AND (l.claim_id IS NOT NULL OR s.claim_id IS NOT NULL)) AS visits,
  (SELECT coalesce(jsonb_agg(jsonb_build_object('payment_id', y.payment_id, 'kind', y.kind, 'amount', y.amount::text, 'method', y.method, 'at', y.taken_at, 'voids', y.voids) ORDER BY y.taken_at), '[]')
     FROM patient_payments y WHERE y.patient_id = p.patient_id AND y.method <> 'writeoff') AS payments,
  -- `came`: when this page came over from another chart of the same person (join_charts.py)
  (SELECT coalesce(jsonb_agg(jsonb_build_object('at', t.printed_at, 'amount', t.amount::text,
                                                'came', (SELECT max(j.joined_at) FROM chart_joins j WHERE j.undone_at IS NULL AND j.moved -> 'patient_statements' ? t.statement_id::text)) ORDER BY t.printed_at DESC), '[]')
     FROM patient_statements t WHERE t.patient_id = p.patient_id AND NOT t.statement_id = ANY (%(without)s)) AS printed
FROM patients p JOIN patient_balances b USING (patient_id) WHERE """
# who can be due at all: somebody who owes, or who holds a page that asks for more than came in since
SOMEBODY = """(b.balance > 0 OR EXISTS (SELECT 1 FROM patient_statements t WHERE t.patient_id = p.patient_id AND t.amount >
              (SELECT coalesce(sum(y.amount), 0) FROM patient_payments y WHERE y.patient_id = p.patient_id AND y.method <> 'writeoff' AND y.taken_at > t.printed_at)))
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


def _held(printed) -> list:
    """The pages the patient holds that still count for them: the newest one, which replaced all before it. Two charts that became one since then had one each."""
    out = printed[:1]
    for t in printed[1:]:
        joined = max(filter(None, (t["came"], out[0]["came"])), default=None)
        if joined and joined > out[0]["at"] and t["came"] not in [x["came"] for x in out]:
            out.append(t)
    return out


def state(f, clinic, today) -> dict:
    """What one patient's page says today, and whether it is time to print it. `page` is None when there is nothing to say."""
    at = lambda x: x and dt.datetime.fromisoformat(x)      # noqa: E731   # in the clinic's time zone, so .date() is its day
    visits = [{**v, "why": _unknown(v)} for v in f["visits"]]
    payments, printed = [{**y, "at": at(y["at"])} for y in f["payments"]], [{"amount": Decimal(t["amount"]), "at": at(t["at"]), "came": at(t["came"])} for t in f["printed"]]
    left_over = sum((Decimal(y["amount"]) for y in payments), Decimal(0))
    rows = []
    for v in visits:
        if v["why"] or not v["counts"]:
            continue
        share, off = Decimal(v["share"]), Decimal(v["written_off"])
        paid = min(max(left_over, Decimal(0)), share - off)
        left_over -= paid
        if share - off == paid:
            continue
        paid_by = [Decimal(v[k] or 0) for k in ("insurance", "second")]
        rest = Decimal(v["charged"]) - sum(paid_by) - share
        rows.append({"day": v["day"], "charged": _money(Decimal(v["charged"])), "insurance": None if v["self_pay"] else _money(sum(paid_by)), "taken_off": _money(rest) if rest >= 0 else None,      # never a number that does not add up
                     "part": _money(share), "not_charged": _money(off), "paid": _money(paid), "left": _money(share - off - paid)})
    ask = sum((Decimal(r["left"]) for r in rows), Decimal(0))
    unknown = sorted(({"day": v["day"], "why": v["why"]} for v in visits if v["why"]), key=lambda v: v["day"])
    held = _held(printed)
    old, since = sum((t["amount"] for t in held), Decimal(0)), min((t["at"] for t in held), default=None)
    too_much = bool(old) and old - sum((Decimal(y["amount"]) for y in payments if y["at"] > since), Decimal(0)) > ask      # the page they hold asks for more than they owe
    last = held[0]["at"].date() if held else None
    due = too_much or bool(ask) and (not old or (today - last).days >= EVERY)
    page = None
    if ask or too_much:
        new = lambda t: t > since if since else t.date().isoformat() >= min(r["day"] for r in rows)      # noqa: E731   # since the last page, or else since the first visit on this one
        taken_back = {y["voids"]: y["at"] for y in payments if y["kind"] == "void"}
        paid = []
        for y in payments:
            back = taken_back.get(y["payment_id"])
            if y["kind"] != "void" and (new(y["at"]) and not back or since and back and back > since >= y["at"]):      # one that was entered and taken back in between is a slip of the pen
                paid.append({"day": y["at"].date().isoformat(), "kind": y["kind"], "amount": _money(abs(Decimal(y["amount"]))), "method": y["method"], "taken_back": back and back.date().isoformat()})
        name = " ".join(x for x in (f["first_name"], f["last_name"]) if x)
        town = " ".join(x for x in (", ".join(x for x in (f["city"], f["state"]) if x), f["zip"]) if x)
        child = today.year - f["dob"].year - ((today.month, today.day) < (f["dob"].month, f["dob"].day)) < 18
        page = {"clinic": clinic, "to": [("To the parent or guardian of " if child else "") + name, *(x for x in (f["address_line"], town) if x)], "patient": name, "ask": _money(ask), "visits": rows, "unknown": unknown, "payments": paid,
                "replaces": [{"day": t["at"].date().isoformat(), "amount": _money(t["amount"])} for t in held if t["amount"]] if too_much else []}
        # what the page says about money and to whom: when this is unchanged, printing again gives the very same page
        page["version"] = hashlib.sha256(json.dumps([page[k] for k in ("clinic", "to", "ask", "visits", "unknown")], sort_keys=True).encode()).hexdigest()[:16]
        page["day"] = today.isoformat()
    return {"patient_id": f["patient_id"], "first_name": f["first_name"], "last_name": f["last_name"], "language": f["language"], "needs_interpreter": f["needs_interpreter"], "ask": _money(ask), "on_hold": _money(max(f["balance"] - ask, Decimal(0))), "unknown": unknown, "due": due, "takes_back": too_much and not ask,
            "no_address": not (f["address_line"] and f["city"]), "last": {"day": last.isoformat(), "amount": _money(old), "too_much": too_much} if held else None, "page": page}


def _one_at_a_time(conn):
    """Two desks that press at the same moment must not print everybody twice."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('patient statements'), hashtext(current_clinic()::text))")


def _store(conn, s, batch=None, statement_id=None) -> dict:
    row = conn.execute("INSERT INTO patient_statements (statement_id, patient_id, batch, amount, content) VALUES (coalesce(%s, gen_random_uuid()), %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING statement_id",
                       (statement_id, s["patient_id"], batch, s["page"]["ask"], Jsonb(s["page"]))).fetchone()
    if not row:
        raise HTTPException(409, "this page number is already used; reload the page")
    return {"statement_id": row["statement_id"], "no_address": s["no_address"], **s["page"]}


@app.get("/statements", dependencies=[Depends(auth.require_role(*DESK))])
def statements(conn=conn_for):
    """Everybody who owes something or holds a page that asks for too much: what can be asked for now, what is on hold, whether a page is due, and the last press on "Print statements"."""
    clinic, today = _clinic(conn), db.today(conn)
    people = [{k: v for k, v in state(f, clinic, today).items() if k != "page"} for f in _facts(conn, SOMEBODY)]
    last = conn.execute("SELECT t.batch, min(t.printed_at) AS printed_at, count(DISTINCT t.patient_id) AS pages, min(u.full_name) AS printed_by FROM patient_statements t JOIN users u ON u.user_id = t.printed_by "
                        "WHERE t.batch = (SELECT batch FROM patient_statements WHERE batch IS NOT NULL ORDER BY printed_at DESC LIMIT 1) GROUP BY 1").fetchone()
    return {"patients": people, "due": sum(p["due"] for p in people), "last_batch": last, "missing": [k for k in ("address_line", "phone") if not clinic[k]]}


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch: UUID      # made by the page: pressing again after a lost answer, a paper jam or a closed print window prints the same people


@app.post("/statements", dependencies=[Depends(auth.require_role(*DESK))])
def print_due(body: Batch, conn=conn_for):
    """The pages of everybody who is due. The same batch again gives the same pages; whose numbers have changed since gets a new one, and who has nothing to pay any more is left out."""
    _one_at_a_time(conn)
    clinic, today = _clinic(conn), db.today(conn)
    had = {}
    for t in conn.execute("SELECT * FROM patient_statements WHERE batch = %s ORDER BY printed_at", (body.batch,)).fetchall():
        had[t["patient_id"]] = t
    if not had:
        return {"pages": [_store(conn, s, body.batch) for s in (state(f, clinic, today) for f in _facts(conn, SOMEBODY)) if s["due"]], "left_out": 0}
    audit.read(conn, "patient_statements", list(had.values()), "statement_id")
    before = {f["patient_id"]: f for f in _facts(conn, "p.patient_id = ANY (%(who)s)", without=[t["statement_id"] for t in had.values()], who=list(had))}      # as if this page had not been printed: is it still the same one?
    now, pages = {f["patient_id"]: f for f in _facts(conn, "p.patient_id = ANY (%(who)s)", who=list(had))}, []
    for pid, t in had.items():
        same, s = state(before[pid], clinic, today), state(now[pid], clinic, today)
        if same["page"] and same["page"]["version"] == t["content"]["version"]:
            pages.append({"statement_id": t["statement_id"], "no_address": s["no_address"], **t["content"]})
        elif s["page"]:
            pages.append(_store(conn, s, body.batch))
    return {"pages": pages, "left_out": len(had) - len(pages)}


def _of(conn, patient_id) -> dict:
    rows = _facts(conn, "p.patient_id = %(p)s", p=patient_id)
    if not rows:
        raise HTTPException(404, "patient not found")
    return state(rows[0], _clinic(conn), db.today(conn))


@app.get("/patients/{patient_id}/statement", dependencies=[Depends(auth.require_role(*DESK))])
def statement(patient_id: UUID, conn=conn_for):
    s, clinic = _of(conn, patient_id), _clinic(conn)
    printed = conn.execute("SELECT t.statement_id, t.amount, t.content, t.printed_at::date AS day, u.full_name AS printed_by FROM patient_statements t JOIN users u ON u.user_id = t.printed_by WHERE t.patient_id = %s ORDER BY t.printed_at DESC",
                           (patient_id,)).fetchall()
    return {**s, "printed": audit.read(conn, "patient_statements", printed, "statement_id"), "missing": [k for k in ("address_line", "phone") if not clinic[k]]}


class One(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement_id: UUID      # made by the page: one press is one page on file, however often it is sent
    version: str            # of the page on the screen


@app.post("/patients/{patient_id}/statement", dependencies=[Depends(auth.require_role(*DESK))])
def print_one(patient_id: UUID, body: One, conn=conn_for):
    """The page for one patient, also before it is due (somebody stands at the desk and asks for it)."""
    _one_at_a_time(conn)
    had = conn.execute("SELECT * FROM patient_statements WHERE statement_id = %s AND patient_id = %s", (body.statement_id, patient_id)).fetchall()
    if had:
        t = audit.read(conn, "patient_statements", had, "statement_id")[0]
        return {"statement_id": t["statement_id"], **t["content"]}
    s = _of(conn, patient_id)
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
