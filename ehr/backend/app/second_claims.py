"""The second insurer's part of a visit (migration 053), once the first insurer has paid.

  first_answered()                 called by /remit: writes the claim for the second insurer, or notes that the first one passed it on itself
  GET  /second-claims              for the Claims page
  POST /claims/{id}/second         the second insurer was entered after the first had paid
  POST /second-claims/{id}/send    (again): goes to the plan that the chart names now
  POST /second-claims/{id}/remit   its answer (835)
  POST /second-claims/{id}/close   nothing more comes from it: a person says what the patient owes

Until the second insurer has answered, or a person has closed its part, the patient owes nothing for the visit (view visit_shares).

Only the plain case goes out by itself: the first claim of this visit that this insurer can have got. Whenever it got anything for the visit before, as second or as first insurer (had), a
person says whether the new claim replaces that one, by its number, or that the insurer has none. Nothing is concluded from numbers or member IDs: two reviews broke every rule that did.

A row is one claim that one insurer gets. It belongs to one claim of the first insurer: when that one is corrected or taken back, the row counts for nothing (STANDS) without being changed, and
if the older claim comes to stand again, so does its row. The worker sends (worker.process_second)."""
import datetime as dt
from collections import Counter
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, clearinghouse, db, insured
from .claims import SECOND_TASKS, _taken_back
from .main import _task, app, conn_for
from .textcheck import required_text

BILLING = ("biller", "admin")
STANDS = "(s.superseded_at IS NULL AND EXISTS (SELECT 1 FROM visit_shares v WHERE v.encounter_id = s.encounter_id AND v.claim_id = s.claim_id AND NOT v.self_pay))"
LATE = "(s.status IN ('submitted', 'accepted', 'forwarded') AND s.sent_at < now() - interval '30 days')"      # as claim_overdue()
STUCK = "(s.status IN ('pending', 'submitting') AND s.next_attempt_at < now() - interval '1 day')"
ATTENTION = f"((s.status IN ('review', 'rejected', 'error', 'denied') OR {LATE} OR {STUCK}) AND {STANDS})"
ENTERED = "Entered after the first insurer had paid. Did it cover this visit?"
UNDECIDED = "(s.sent_at IS NOT NULL AND s.posted_at IS NULL)"


def _undecided(s) -> bool:
    """The insurer has it, or may have it, and has not answered."""
    return bool(s["sent_at"]) and not s["posted_at"]


def had(conn, encounter_id, payer, claim_id) -> list[dict]:
    """What insurers got, or may have got, for this visit so far, oldest first: every claim to a second insurer, and those that `payer` got as the FIRST one, besides claim_id (the one paid now)
    and those it has taken back. Each with `words`."""
    rows = conn.execute(
        "SELECT * FROM (SELECT second_id, payer_id, member_id, sent_at, posted_at, payer_claim_number, paid_amount, patient_responsibility, denial_code, created_at, '' AS role FROM second_claims "
        "WHERE encounter_id = %(e)s AND (sent_at IS NOT NULL OR status = 'submitting') UNION ALL "
        "SELECT NULL, payer_id, member_id, last_attempt_at, posted_at, payer_claim_number, paid_amount, patient_responsibility, denial_code, created_at, ' as the first insurer' FROM billing_claims b "
        "WHERE encounter_id = %(e)s AND payer_id = %(p)s AND claim_id <> %(c)s AND frequency_code <> '8' AND NOT claim_cancelled(b) "
        "AND NOT EXISTS (SELECT 1 FROM billing_claims n WHERE n.claim_id = %(c)s AND n.payer_id = b.payer_id AND payer_key(n.member_id) IS NOT DISTINCT FROM payer_key(b.member_id)) "      # both plans at one insurer: the first plan's own claims
        "AND clearinghouse_status IN ('submitting', 'submitted', 'accepted', 'error', 'rejected', 'paid', 'denied')) x ORDER BY created_at",      # rejected: also as a duplicate of one that did arrive
        {"e": encounter_id, "p": payer, "c": claim_id}).fetchall()
    for s in rows:
        got, of = f"{s['payer_id']} got a claim for this visit{s['role']}", f" ({s['payer_claim_number']})" if s["payer_claim_number"] else ""
        s["words"] = (f"{got} and may not have decided it." if not s["posted_at"] else f"{got} and denied it{of}: {s['denial_code']}." if s["denial_code"] else
                      f"{got}, paid {s['paid_amount'] or 0} and left {s['patient_responsibility'] or 0} to the patient{of}.")
    return rows


def _words(rows) -> str | None:
    return " ".join(s["words"] for s in rows) or None


def _biller(conn, c, title, detail):
    _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", title, None, "biller", detail=detail)


def _add(conn, c, plan, status, detail=None, **more):
    """c: a row with encounter_id and claim_id (the first insurer's claim)."""
    row = {"encounter_id": c["encounter_id"], "claim_id": c["claim_id"], "payer_id": plan["payer"], "member_id": plan["member"], "plan_holder": plan["holder"] and Jsonb(plan["holder"]),
           "status": status, "status_detail": detail, **more}
    return conn.execute(f"INSERT INTO second_claims ({', '.join(row)}, sent_at) VALUES ({', '.join(f'%({k})s' for k in row)}, CASE WHEN %(status)s = 'forwarded' THEN now() END) RETURNING *", row).fetchone()


def _propose(conn, c, plan, sure):
    """The claim for the second insurer: it goes out by itself, or waits for a person who is told why."""
    why = _words(had(conn, c["encounter_id"], plan["payer"], c["claim_id"]))
    if not why:                                       # never sent, because a person said that it does not cover the visit
        why = (conn.execute("SELECT status_detail AS x FROM second_claims WHERE encounter_id = %s AND payer_id = %s AND status = 'closed' ORDER BY closed_at DESC", (c["encounter_id"], plan["payer"])).fetchone() or {}).get("x")
    if not why and not sure:
        why = f"{c['payer_id'] or 'The insurer that paid'} is not on the patient's chart any more. Check that {plan['payer']} covers this visit too."
    return _add(conn, c, plan, "review" if why else "pending", why)


def first_answered(conn, c, r):
    """c: the first insurer's claim with the answer just recorded (its visit's claims are locked), r: that answer."""
    if c["clearinghouse_status"] != "paid":
        return                                                          # denied: an earlier payment, if there is one, stands as it did
    now = conn.execute("SELECT b.* FROM visit_shares s JOIN billing_claims b USING (claim_id) WHERE s.encounter_id = %s AND NOT s.self_pay", (c["encounter_id"],)).fetchone()
    mine, chart = now and now["claim_id"] == c["claim_id"], insured.chart(conn, c["patient_id"])
    first = now or c                                                    # after a take-back an older payment may stand again
    plan, sure = insured.other(chart, first["payer_id"], first["member_id"])
    if not chart["second_payer_id"]:
        plan = None                                                     # the only plan on the chart is another one than paid: offered on the account (could_go_to), never by itself
    own = now and conn.execute("SELECT * FROM second_claims WHERE claim_id = %s AND superseded_at IS NULL FOR UPDATE", (now["claim_id"],)).fetchone()
    # still with an insurer, or paid by one, for another claim of the first insurer
    out = [s for s in had(conn, c["encounter_id"], None, first["claim_id"]) if not s["denial_code"] and not (own and s["second_id"] == own["second_id"])]
    if r.forwarded_to and c["patient_responsibility"] and not _taken_back(c) and not (mine and own):      # also for a late answer to a replaced claim: that insurer has it now, whatever counts here
        same = plan and plan["payer"] == insured.key(r.forwarded_to)
        _add(conn, c, plan if same else {"payer": insured.key(r.forwarded_to), "member": None, "holder": None}, "forwarded", f"{c['payer_id'] or 'The first insurer'} passed the claim on to it. Nothing is sent from here.")
        if out or own:
            _biller(conn, c, SECOND_TASKS[1], f"{_words(out) or own['payer_id'] + ' has a claim for this visit, or is about to get one.'} Now {c['payer_id'] or 'the first insurer'} has passed "
                    f"{'the corrected claim' if mine else 'an earlier claim'} on to {r.forwarded_to} itself. Ask which of the two counts.")
        return
    if now and not mine and not _taken_back(c):
        return                                                          # a late answer to a replaced claim: the biller is told by /remit
    left = first["patient_responsibility"] or 0
    if own or left <= 0:
        if out:
            _biller(conn, c, SECOND_TASKS[0], f"{_words(out)} The first insurer has since "
                    f"{'taken its payment back' if not now else 'answered anew and leaves nothing to pay' if left <= 0 else 'taken back the payment that it was made from'}. Ask {out[-1]['payer_id']} to take that claim back.")
        return
    if not plan and out:
        plan = {"payer": out[-1]["payer_id"], "member": None, "holder": None}      # not on the chart any more, but it has a claim or paid one
    if not plan:
        return
    s = _propose(conn, first, plan, sure)
    if s["status"] == "pending" and not conn.execute("SELECT auto_submit_clean_claims AS x FROM clinics WHERE clinic_id = current_clinic()").fetchone()["x"]:
        conn.execute("UPDATE second_claims SET status = 'review', status_detail = 'Clinic policy: every claim is reviewed.' WHERE second_id = %s", (s["second_id"],))


def could_go_to(conn, patient_id, visits) -> list[dict]:
    """Which insurer an open share could still be sent to, per visit of an account."""
    chart, owed = insured.chart(conn, patient_id), conn.execute("SELECT balance > 0 AS x FROM patient_balances WHERE patient_id = %s", (patient_id,)).fetchone()["x"]
    for v in visits:
        v["could_go_to"] = None
        if v["share"] and not v["self_pay"] and not v["second_status"]:
            c = conn.execute("SELECT payer_id, member_id FROM billing_claims WHERE claim_id = %s", (v["claim_id"],)).fetchone()
            plan, sure = insured.other(chart, c["payer_id"], c["member_id"])
            v["could_go_to"] = plan and (sure or owed) and plan["payer"] or None      # a new plan since: only while something is still owed
    return visits


def gone(conn, patient_id):
    """A plan was taken off the chart: what only asked about it, and was never sent, holds the patient's share no longer."""
    chart = insured.chart(conn, patient_id)
    for s in conn.execute("SELECT s.second_id, s.payer_id, b.payer_id AS first_payer, b.member_id AS first_member FROM second_claims s JOIN billing_claims b USING (claim_id) JOIN encounters e ON e.encounter_id = s.encounter_id "
                          "WHERE e.patient_id = %s AND s.status = 'review' AND s.sent_at IS NULL AND s.superseded_at IS NULL AND starts_with(s.status_detail, %s) FOR UPDATE OF s", (patient_id, ENTERED)).fetchall():
        if (insured.other(chart, s["first_payer"], s["first_member"])[0] or {}).get("payer") != s["payer_id"]:
            conn.execute("UPDATE second_claims SET status_detail = 'This plan was taken off the chart again.' WHERE second_id = %s", (s["second_id"],))
            _supersede(conn, s)


def entered(conn, patient_id, *before):
    """before: the chart (or the two that were joined) as it was. A plan that is new beside another one may have to pay what the patient still owes for earlier visits: the biller is asked,
    visit by visit, on the Claims page."""
    chart, payers = insured.chart(conn, patient_id), lambda c: Counter(p["payer"] for p in insured.plans(c))      # counted: both plans can be with one insurer
    gone(conn, patient_id)
    if not chart["second_payer_id"] or not any(payers(chart) - payers(b) for b in before):
        return
    owed = conn.execute("SELECT balance FROM patient_balances WHERE patient_id = %s", (patient_id,)).fetchone()["balance"]
    for v in conn.execute("SELECT s.*, b.payer_id, b.member_id FROM visit_shares s JOIN billing_claims b USING (claim_id) WHERE s.patient_id = %s AND s.share > s.written_off ORDER BY s.date_of_service DESC, s.posted_at DESC", (patient_id,)).fetchall():
        plan, sure = insured.other(chart, v["payer_id"], v["member_id"])
        if owed > 0 and plan and sure and not v["self_pay"] and not v["second_status"]:
            _add(conn, v, plan, "review", ENTERED)
        owed -= v["share"] - v["written_off"]             # payments belong to no visit: the newest shares are the open ones


@app.get("/second-claims", dependencies=[Depends(auth.require_role(*BILLING))])
def second_claims(conn=conn_for):
    """Everything that is not settled or not answered, and what was settled last."""
    rows = conn.execute(f"SELECT s.*, {STANDS} AS stands, {LATE} AS late, {STUCK} AS stuck, {ATTENTION} AS attention, {UNDECIDED} AS undecided, b.payer_id AS first_payer, b.paid_amount AS first_paid, b.patient_responsibility AS first_left, "
                        "EXISTS (SELECT 1 FROM second_claims o WHERE o.encounter_id = s.encounter_id AND o.second_id <> s.second_id AND o.status = 'paid') AS paid_before, "
                        "e.date_of_service, e.patient_id, p.first_name, p.last_name FROM second_claims s JOIN billing_claims b USING (claim_id) JOIN encounters e ON e.encounter_id = s.encounter_id "
                        f"JOIN patients p USING (patient_id) WHERE {UNDECIDED} OR (s.status NOT IN ('paid', 'closed') AND {STANDS}) OR s.second_id IN (SELECT second_id FROM second_claims "
                        "ORDER BY coalesce(posted_at, closed_at, created_at) DESC LIMIT 200) ORDER BY s.created_at DESC").fetchall()
    return audit.read(conn, "second_claims", rows, "second_id")


def _locked(conn, second_id: UUID) -> dict:
    """The first insurer's claims before the second one's, the order of /remit."""
    s = conn.execute("SELECT encounter_id FROM second_claims WHERE second_id = %s", (second_id,)).fetchone()
    if not s:
        raise HTTPException(404, "claim not found")
    conn.execute("SELECT 1 FROM billing_claims WHERE encounter_id = %s ORDER BY created_at FOR UPDATE", (s["encounter_id"],))
    return conn.execute(f"SELECT s.*, {LATE} AS late, e.patient_id, b.cpt_codes, b.payer_id AS first_payer, b.member_id AS first_member, b.patient_responsibility AS first_left, {STANDS} AS stands "
                        "FROM second_claims s JOIN billing_claims b USING (claim_id) JOIN encounters e ON e.encounter_id = s.encounter_id WHERE second_id = %s FOR UPDATE OF s", (second_id,)).fetchone()


def _stands(s):
    if not s["stands"]:
        raise HTTPException(409, "this claim is outdated: the first insurer's claim was replaced or taken back, or this one was sent again; reload the list")


def _supersede(conn, s):
    conn.execute("UPDATE second_claims SET superseded_at = now() WHERE second_id = %s", (s["second_id"],))


@app.post("/claims/{claim_id}/second", status_code=201, dependencies=[Depends(auth.require_role(*BILLING))])
def add_second(claim_id: UUID, conn=conn_for):
    c = conn.execute("SELECT b.*, e.patient_id FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) WHERE claim_id = %s", (claim_id,)).fetchone()
    if not c:
        raise HTTPException(404, "claim not found")
    conn.execute("SELECT 1 FROM billing_claims WHERE encounter_id = %s ORDER BY created_at FOR UPDATE", (c["encounter_id"],))
    v = conn.execute(f"SELECT s.*, {insured.CORRECTING} AS correcting FROM visit_shares s JOIN billing_claims b USING (claim_id) WHERE claim_id = %s", (claim_id,)).fetchone()
    if not v or v["self_pay"] or v["second_status"] or not v["share"]:
        raise HTTPException(409, "only what the first insurer left to the patient can go to a second one, once; reload the page")
    if v["correcting"]:
        raise HTTPException(409, "the first insurer's claim is being corrected: wait for its answer")
    plan, sure = insured.other(insured.chart(conn, c["patient_id"]), c["payer_id"], c["member_id"])
    if not plan:
        raise HTTPException(409, "there is no second insurer on the patient's chart")
    return _propose(conn, c, plan, sure)


class SendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    replaces: required_text(1, 50) | None = None      # the insurer's number of the claim that this one replaces
    not_on_file: bool = False                         # "I asked: they have no claim for this visit"


@app.post("/second-claims/{second_id}/send")
def send(second_id: UUID, body: SendIn = SendIn(), user=Depends(auth.require_role(*BILLING)), conn=conn_for):
    s = _locked(conn, second_id)
    _stands(s)
    if s["status"] not in ("review", "rejected", "error", "denied", "closed") and not s["late"]:
        raise HTTPException(409, f"this claim is {s['status']}: reload the list")
    plan = insured.other(insured.chart(conn, s["patient_id"]), s["first_payer"], s["first_member"])[0]
    if not plan:
        raise HTTPException(409, "there is no second insurer on the patient's chart: have the front desk add it, or bill the patient")
    rows = had(conn, s["encounter_id"], plan["payer"], s["claim_id"])
    own = [x for x in rows if x["payer_id"] == plan["payer"]]
    numbers = [x["payer_claim_number"] for x in sorted((x for x in own if x["posted_at"] and x["payer_claim_number"]), key=lambda x: (insured.key(x["member_id"]) == insured.key(plan["member"]), x["posted_at"]))]
    if own and not body.replaces and not body.not_on_file:
        raise HTTPException(422, {"message": f"{_words(own)} What does {plan['payer']} have on file now?", "number": numbers[-1] if numbers else None})
    if body.replaces and insured.from_another(conn, s["encounter_id"], plan["payer"], body.replaces):
        raise HTTPException(422, f"claim number {body.replaces} is not from {plan['payer']}")
    audit.event(conn, "APPROVE", "second_claims", second_id, {"from": s["status"], "not_on_file": body.not_on_file, "replaces": body.replaces})
    if s["sent_at"]:                                  # what that claim was, and what became of it, stays on file; its late answer can still be posted
        _supersede(conn, s)
        return _add(conn, s, plan, "pending", _words(own), original_ref=body.replaces)
    return conn.execute("UPDATE second_claims SET status = 'pending', payer_id = %s, member_id = %s, plan_holder = %s, original_ref = %s, patient_responsibility = NULL, closed_at = NULL, "
                        "attempts = 0, next_attempt_at = now(), approved_at = clock_timestamp() WHERE second_id = %s RETURNING *",
                        (plan["payer"], plan["member"], plan["holder"] and Jsonb(plan["holder"]), body.replaces, second_id)).fetchone()


@app.post("/second-claims/{second_id}/remit", dependencies=[Depends(auth.require_role(*BILLING))])
def remit(second_id: UUID, conn=conn_for):
    """Its 835 (stub). Also for one that failed on the way, was closed or was sent again while the insurer had it: a late answer counts."""
    s = _locked(conn, second_id)
    if not _undecided(s):
        raise HTTPException(409, "only a claim that is with the insurer can be paid or denied")
    try:
        r = clearinghouse.get().remit({"claim_id": second_id, "cpt_codes": s["cpt_codes"], "member_id": s["member_id"], "frequency_code": "7" if s["original_ref"] else "1", "share": s["first_left"]})
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    settled = s["status"] == "closed" and r.status == "denied"      # a person has said what the patient owes
    row = conn.execute("UPDATE second_claims SET status = %s, paid_amount = %s, patient_responsibility = %s, adjustment = %s, denial_code = %s, payer_claim_number = %s, "
                       "status_detail = concat_ws(E'\n', CASE WHEN status = 'closed' THEN status_detail END, %s::text), posted_at = clock_timestamp() WHERE second_id = %s RETURNING *",
                       ("closed" if settled else r.status, r.paid_amount, s["patient_responsibility"] if settled else r.patient_responsibility, r.adjustment, r.denial_code, r.payer_claim_number, r.detail, second_id)).fetchone()
    if not s["stands"] and r.status == "paid":
        _biller(conn, s, SECOND_TASKS[2], f"{s['payer_id']} paid {r.paid_amount} ({r.payer_claim_number or 'no number given'}) for a claim whose first insurer's part was replaced or taken back "
                "since, or that was sent again. It is not on the patient's account. Ask which payment stands, or the visit may be paid twice.")
    return row


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)
    patient_owes: Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


@app.post("/second-claims/{second_id}/close")
def close(second_id: UUID, body: CloseIn, user=Depends(auth.require_role(*BILLING)), conn=conn_for):
    """By hand: it does not cover the visit, a payment for an earlier claim counts, or it has changed its answer."""
    s = _locked(conn, second_id)
    _stands(s)
    if s["status"] not in ("review", "rejected", "error", "denied", "closed", "paid") and not s["late"]:
        raise HTTPException(409, f"this claim is {s['status']}: only one that is stuck or answered can be settled by hand; reload the list")
    if body.patient_owes > s["first_left"]:
        raise HTTPException(422, f"the first insurer left {s['first_left']} to the patient: they cannot owe more")
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    said = f"{db.today(conn)} {who}: the patient owes {body.patient_owes}. {body.reason}"
    audit.event(conn, "AMEND", "second_claims", second_id, {"closed": True, "from": s["status"], "patient_owes": str(body.patient_owes)})
    if s["status"] == "paid":                         # what it paid stays on file
        _supersede(conn, s)
        return _add(conn, s, {"payer": s["payer_id"], "member": s["member_id"], "holder": s["plan_holder"]}, "closed", said, patient_responsibility=body.patient_owes, closed_at=dt.datetime.now(dt.UTC))
    return conn.execute("UPDATE second_claims SET status = 'closed', closed_at = coalesce(closed_at, now()), patient_responsibility = %s, status_detail = concat_ws(E'\n', status_detail, %s::text) WHERE second_id = %s RETURNING *",
                        (body.patient_owes, said, second_id)).fetchone()
