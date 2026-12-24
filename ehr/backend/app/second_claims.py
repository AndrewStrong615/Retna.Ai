"""The second insurer's part of a visit (migration 053), once the first insurer has paid.

  first_answered()                 called by /remit: writes the claim for the second insurer, or notes that the first one passed it on itself
  GET  /second-claims              for the Claims page
  POST /claims/{id}/second         the second insurer was entered after the first had paid
  POST /second-claims/{id}/send    (again): goes to the plan that the chart names now
  POST /second-claims/{id}/remit   its answer (835)
  POST /second-claims/{id}/close   nothing comes from it: the patient owes what the first insurer left

Until the second insurer has answered, or a person has closed its part, the patient owes nothing for the visit (view visit_shares). Nothing goes out by itself when anything is odd:
another claim of the visit went to that insurer before, or the insurer that paid is not on the chart any more. The worker sends (worker.process_second).

A row belongs to one claim of the first insurer. When that claim is corrected or taken back, the row counts for nothing (STANDS), without being changed: if the older claim comes to stand
again, so does its row. What an insurer got for this visit before, as second or as first insurer, is looked up (had)."""
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from . import audit, auth, clearinghouse, db, insured
from .claims import _taken_back
from .main import _task, app, conn_for
from .textcheck import required_text

BILLING = ("biller", "admin")
STANDS = "EXISTS (SELECT 1 FROM visit_shares v WHERE v.encounter_id = s.encounter_id AND v.claim_id = s.claim_id AND NOT v.self_pay)"
LATE = "(s.status IN ('submitted', 'accepted', 'forwarded') AND s.sent_at < now() - interval '30 days')"      # as claim_overdue()
STUCK = "(s.status IN ('pending', 'submitting') AND s.next_attempt_at < now() - interval '1 day')"
ATTENTION = f"((s.status IN ('review', 'rejected', 'error', 'denied') OR {LATE} OR {STUCK}) AND {STANDS})"


def _undecided(s) -> bool:
    """The insurer has it, or may have it, and has not answered."""
    return bool(s["sent_at"]) and not (s["posted_at"] and s["posted_at"] >= s["sent_at"])


def had(conn, encounter_id, payer, first, but=None) -> list[dict]:
    """What insurers may have got for this visit besides second_id `but`, oldest first: every claim sent to a second insurer, and those `payer` got as the FIRST one.
    first: the claim that is paid now. What ITS insurer got before is no matter of the second one; with both plans at one insurer the member number tells them apart."""
    return conn.execute(
        "SELECT * FROM (SELECT payer_id, member_id, status, sent_at, posted_at, payer_claim_number, original_ref, paid_amount, denial_code, created_at FROM second_claims "
        "WHERE encounter_id = %(e)s AND second_id IS DISTINCT FROM %(but)s AND (sent_at IS NOT NULL OR status = 'submitting') UNION ALL "
        "SELECT payer_id, member_id, CASE WHEN claim_cancelled(b) THEN 'taken back' ELSE clearinghouse_status END, coalesce(submitted_at, last_attempt_at), posted_at, "
        "CASE WHEN NOT claim_cancelled(b) THEN payer_claim_number END, NULL, paid_amount, denial_code, created_at FROM billing_claims b "
        "WHERE encounter_id = %(e)s AND payer_id = %(p)s AND frequency_code <> '8' AND clearinghouse_status IN ('submitted', 'accepted', 'error', 'paid', 'denied') "
        "AND coalesce(submitted_at, last_attempt_at) IS NOT NULL) x "
        "WHERE NOT (payer_id IS NOT DISTINCT FROM %(fp)s AND (%(p)s::text IS DISTINCT FROM %(fp)s OR payer_key(member_id) IS NOT DISTINCT FROM payer_key(%(fm)s))) ORDER BY created_at",
        {"e": encounter_id, "but": but, "p": payer, "fp": first["payer_id"], "fm": first["member_id"]}).fetchall()


def number(rows, payer) -> str | None:
    """The number by which this insurer knows what a new claim replaces: of its last decision, else the one that was named to it last."""
    rows = [s for s in rows if s["payer_id"] == payer]
    decided = [s for s in rows if s["payer_claim_number"] and s["posted_at"]]
    return max(decided, key=lambda s: s["posted_at"])["payer_claim_number"] if decided else next((s["original_ref"] for s in reversed(rows) if s["original_ref"]), None)


def _paid(rows) -> dict:
    """{insurer: its last payment} for this visit: a payment for a corrected claim replaces the one before it."""
    return {s["payer_id"]: s["paid_amount"] or 0 for s in sorted((s for s in rows if s["status"] == "paid"), key=lambda s: s["posted_at"])}


def _biller(conn, c, title, detail):
    _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", title, None, "biller", detail=detail)


def _add(conn, c, plan, status, detail=None, ref=None):
    return conn.execute("INSERT INTO second_claims (encounter_id, claim_id, payer_id, member_id, plan_holder, status, status_detail, original_ref, sent_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s = 'forwarded' THEN now() END) ON CONFLICT (claim_id) DO NOTHING RETURNING *",
                        (c["encounter_id"], c["claim_id"], plan["payer"], plan["member"], plan["holder"] and Jsonb(plan["holder"]), status, detail, ref, status)).fetchone()


def _earlier(rows) -> str | None:
    """The last of them, in words."""
    if not rows:
        return None
    s = rows[-1]
    of = f" ({s['payer_claim_number']})" if s["payer_claim_number"] else ""
    return {"paid": f"{s['payer_id']} already paid {s['paid_amount']} for an earlier claim of this visit{of}.", "denied": f"{s['payer_id']} denied an earlier claim of this visit{of}: {s['denial_code'] or 'no reason given'}.",
            "taken back": f"{s['payer_id']} got this visit as the first insurer before, and that claim was taken back."}.get(s["status"], f"{s['payer_id']} already got an earlier claim for this visit. Ask what became of it first.")


def first_answered(conn, c, r):
    """c: the first insurer's claim with the answer just recorded (its visit's claims are locked), r: that answer."""
    if c["clearinghouse_status"] != "paid":
        return                                                          # denied: an earlier payment, if there is one, stands as it did
    now = conn.execute("SELECT b.* FROM visit_shares s JOIN billing_claims b USING (claim_id) WHERE s.encounter_id = %s AND NOT s.self_pay", (c["encounter_id"],)).fetchone()
    mine = now and now["claim_id"] == c["claim_id"]
    if now and not mine and not _taken_back(c):
        return                                                          # a late answer to a replaced claim: the biller is told by /remit
    first = {**now, "patient_id": c["patient_id"]} if now else c        # after a take-back an older payment may stand again
    own = now and conn.execute("SELECT * FROM second_claims WHERE claim_id = %s FOR UPDATE", (now["claim_id"],)).fetchone()
    chart = insured.chart(conn, c["patient_id"])
    plan, sure = insured.other(chart, first["payer_id"], first["member_id"])
    if not chart["second_payer_id"] and not own:
        plan = None                                                     # the only plan on the chart is another one than paid: offered on the account (could_go_to), never by itself
    rows = had(conn, c["encounter_id"], plan and plan["payer"], first, own and own["second_id"])
    sent = [s for s in rows if s["status"] in ("submitting", "paid") or _undecided(s)]
    left = first["patient_responsibility"] or 0
    if not now or not left or own:
        if sent:
            out = sent[-1]
            paid = f" and paid {out['paid_amount']}" if out["status"] == "paid" else ""
            _biller(conn, c, "The second insurer has an outdated claim", f"{out['payer_id']} got a claim for this visit{paid}, but the first insurer "
                    f"has {'taken its payment back' if not now else 'answered anew and leaves nothing to pay' if not left else 'taken back the payment that it was made from'}. Ask {out['payer_id']} to take that claim back.")
        if own and own["status"] == "pending" and rows:
            conn.execute("UPDATE second_claims SET status = 'review', status_detail = %s WHERE second_id = %s", (_earlier(rows), own["second_id"]))
        return
    if mine and r.forwarded_to:
        same = plan and plan["payer"] == insured.key(r.forwarded_to)
        _add(conn, first, plan if same else {"payer": insured.key(r.forwarded_to), "member": None, "holder": None}, "forwarded", f"{first['payer_id'] or 'The first insurer'} passed the claim on to it. Nothing is sent from here.")
        if sent:
            _biller(conn, c, "The second insurer may pay twice", f"{_earlier(sent)} Now {first['payer_id'] or 'the first insurer'} has passed the corrected claim on to {r.forwarded_to} itself. Ask which of the two counts.")
        return
    last = next((s for s in reversed(rows) if s["status"] != "taken back"), None)
    if not plan and last:
        plan = {"payer": last["payer_id"], "member": None, "holder": None}       # not on the chart any more, but it has a claim or paid one
    if not plan:
        return
    why = _earlier(rows)
    if not why and not sure:
        why = f"{first['payer_id'] or 'The insurer that paid'} is not on the patient's chart any more. Check that {plan['payer']} covers this visit too."
    elif not why and not conn.execute("SELECT auto_submit_clean_claims AS x FROM clinics WHERE clinic_id = current_clinic()").fetchone()["x"]:
        why = "Clinic policy: every claim is reviewed."
    _add(conn, first, plan, "review" if why else "pending", why, number(rows, plan["payer"]))


def could_go_to(conn, patient_id, visits) -> list[dict]:
    """Which insurer an open share could still be sent to, per visit of an account."""
    chart = insured.chart(conn, patient_id)
    for v in visits:
        v["could_go_to"] = None
        if v["share"] and not v["self_pay"] and not v["second_status"]:
            c = conn.execute("SELECT payer_id, member_id FROM billing_claims WHERE claim_id = %s", (v["claim_id"],)).fetchone()
            plan = insured.other(chart, c["payer_id"], c["member_id"])[0]
            v["could_go_to"] = plan and plan["payer"]
    return visits


@app.get("/second-claims", dependencies=[Depends(auth.require_role(*BILLING))])
def second_claims(conn=conn_for):
    """Everything that is not settled, and what was settled last."""
    rows = conn.execute(f"SELECT s.*, {STANDS} AS stands, {LATE} AS late, {STUCK} AS stuck, {ATTENTION} AS attention, s.sent_at IS NOT NULL AND (s.posted_at IS NULL OR s.posted_at < s.sent_at) AS undecided, b.payer_id AS first_payer, b.paid_amount AS first_paid, b.patient_responsibility AS first_left, "
                        "e.date_of_service, e.patient_id, p.first_name, p.last_name FROM second_claims s JOIN billing_claims b USING (claim_id) JOIN encounters e ON e.encounter_id = s.encounter_id "
                        f"JOIN patients p USING (patient_id) WHERE (s.status NOT IN ('paid', 'closed') AND {STANDS}) OR s.second_id IN (SELECT second_id FROM second_claims "
                        "ORDER BY coalesce(posted_at, closed_at, created_at) DESC LIMIT 200) ORDER BY s.created_at DESC").fetchall()
    return audit.read(conn, "second_claims", rows, "second_id")


def _locked(conn, second_id: UUID) -> dict:
    """The first insurer's claims before the second one's, the order of /remit."""
    s = conn.execute("SELECT encounter_id FROM second_claims WHERE second_id = %s", (second_id,)).fetchone()
    if not s:
        raise HTTPException(404, "claim not found")
    conn.execute("SELECT 1 FROM billing_claims WHERE encounter_id = %s ORDER BY created_at FOR UPDATE", (s["encounter_id"],))
    return conn.execute(f"SELECT s.*, {LATE} AS late, e.patient_id, b.cpt_codes, b.payer_id AS first_payer, b.member_id AS first_member, b.patient_responsibility AS first_left, "
                        f"{insured.CORRECTING} AS correcting, {STANDS} AS stands "
                        "FROM second_claims s JOIN billing_claims b USING (claim_id) JOIN encounters e ON e.encounter_id = s.encounter_id WHERE second_id = %s FOR UPDATE OF s", (second_id,)).fetchone()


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
    plan = insured.other(insured.chart(conn, c["patient_id"]), c["payer_id"], c["member_id"])[0]
    if not plan:
        raise HTTPException(409, "there is no second insurer on the patient's chart")
    rows = had(conn, c["encounter_id"], plan["payer"], c)
    return _add(conn, c, plan, "review" if rows else "pending", _earlier(rows), number(rows, plan["payer"]))


class SendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    not_on_file: bool = False        # "I asked: neither the clearinghouse nor the insurer has it"


@app.post("/second-claims/{second_id}/send")
def send(second_id: UUID, body: SendIn = SendIn(), user=Depends(auth.require_role(*BILLING)), conn=conn_for):
    s = _locked(conn, second_id)
    if s["status"] not in ("review", "rejected", "error", "denied", "closed") and not s["late"]:
        raise HTTPException(409, f"this claim is {s['status']}: reload the list")
    if not s["stands"]:
        raise HTTPException(409, "the first insurer's claim that this one hangs on was replaced or taken back")
    plan = insured.other(insured.chart(conn, s["patient_id"]), s["first_payer"], s["first_member"])[0]
    if not plan:
        raise HTTPException(409, "there is no second insurer on the patient's chart: have the front desk add it, or bill the patient")
    rows = had(conn, s["encounter_id"], plan["payer"], {"payer_id": s["first_payer"], "member_id": s["first_member"]}, second_id)
    waiting = next((x["payer_id"] for x in reversed([*rows, s]) if x["status"] == "submitting" or _undecided(x)), None)
    if waiting and not body.not_on_file:
        raise HTTPException(422, f"{waiting} may have a claim for this visit: ask them first, then confirm that it is not on file")
    # what the insurer decided is replaced by its number, never sent as a new claim (a duplicate); another insurer's number means nothing to this one
    same = plan["payer"] == s["payer_id"]
    ref = number([*rows, s] if same else rows, plan["payer"])
    said = f"{s['payer_id']} denied it before ({s['denial_code']})." if s["denial_code"] else None
    audit.event(conn, "APPROVE", "second_claims", second_id, {"from": s["status"], "not_on_file": body.not_on_file})
    # the number and the day of the last decision stay until the next one: a claim that then fails on the way still replaces it
    return conn.execute("UPDATE second_claims SET status = 'pending', payer_id = %s, member_id = %s, plan_holder = %s, original_ref = %s, status_detail = %s, denial_code = NULL, "
                        "paid_amount = NULL, patient_responsibility = NULL, adjustment = NULL, closed_at = NULL, attempts = 0, next_attempt_at = now()"
                        f"{'' if same else ', sent_at = NULL, payer_claim_number = NULL, posted_at = NULL'} WHERE second_id = %s RETURNING *",
                        (plan["payer"], plan["member"], plan["holder"] and Jsonb(plan["holder"]), ref, said, second_id)).fetchone()


@app.post("/second-claims/{second_id}/remit", dependencies=[Depends(auth.require_role(*BILLING))])
def remit(second_id: UUID, conn=conn_for):
    """Its 835 (stub). Also for one that failed on the way or was closed while the insurer had it: a late answer counts."""
    s = _locked(conn, second_id)
    if not _undecided(s) or s["status"] in ("pending", "submitting"):
        raise HTTPException(409, "only a claim that is with the insurer can be paid or denied")
    try:
        r = clearinghouse.get().remit({"claim_id": second_id, "cpt_codes": s["cpt_codes"], "member_id": s["member_id"], "frequency_code": "7" if s["original_ref"] else "1", "share": s["first_left"]})
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    row = conn.execute("UPDATE second_claims SET status = CASE WHEN status = 'closed' AND %(status)s = 'denied' THEN 'closed' ELSE %(status)s END, paid_amount = %(paid)s, patient_responsibility = %(left)s, "
                       "adjustment = %(adj)s, denial_code = %(code)s, payer_claim_number = %(number)s, status_detail = concat_ws(E'\n', CASE WHEN status = 'closed' THEN status_detail END, %(detail)s::text), posted_at = now() "
                       "WHERE second_id = %(id)s RETURNING *", {"status": r.status, "paid": r.paid_amount, "left": r.patient_responsibility, "adj": r.adjustment, "code": r.denial_code, "number": r.payer_claim_number,
                                                               "detail": r.detail, "id": second_id}).fetchone()
    if not s["stands"]:      # an answer to a claim whose first insurer's part was replaced since: the one that counts now must name its number, so it does not go out by itself
        next_ = conn.execute(f"UPDATE second_claims s SET status = CASE status WHEN 'pending' THEN 'review' ELSE status END, original_ref = %s, status_detail = concat_ws(E'\n', status_detail, %s::text) "
                             f"WHERE encounter_id = %s AND second_id <> %s AND payer_id = %s AND status IN ('review', 'pending', 'rejected', 'error', 'denied') AND {STANDS} RETURNING 1",
                             (r.payer_claim_number, f"{s['payer_id']} has {r.status} the earlier claim ({r.payer_claim_number or 'no number given'}).", s["encounter_id"], second_id, s["payer_id"])).fetchone()
        if not next_ and r.status == "paid":
            _biller(conn, s, "The second insurer paid an outdated claim", f"{s['payer_id']} paid {r.paid_amount} ({r.payer_claim_number or 'no number given'}) for a claim whose first insurer's part was replaced or taken back "
                    "since. It is not on the patient's account. Ask which payment stands, or the visit may be paid twice.")
    return row


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)
    earlier_payment: Literal["stands", "taken back"] | None = None      # needed when a second insurer has paid an earlier claim of the visit


@app.post("/second-claims/{second_id}/close")
def close(second_id: UUID, body: CloseIn, user=Depends(auth.require_role(*BILLING)), conn=conn_for):
    s = _locked(conn, second_id)
    paid = _paid(had(conn, s["encounter_id"], s["payer_id"], {"payer_id": s["first_payer"], "member_id": s["first_member"]}, second_id))
    if s["status"] not in ("review", "rejected", "error", "denied") and not s["late"] and not (s["status"] == "closed" and body.earlier_payment == "stands") or not s["stands"]:
        raise HTTPException(409, f"this claim is {s['status'] if s['stands'] else 'outdated'}: only one that is stuck can be left to the patient; reload the list")
    if paid and not body.earlier_payment:
        raise HTTPException(422, f"{' and '.join(f'{p} paid {x}' for p, x in paid.items())} for an earlier claim of this visit: say whether that payment stands")
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    said = f"{db.today(conn)} {who}: {body.reason}"
    audit.event(conn, "AMEND", "second_claims", second_id, {"closed": True, "from": s["status"], "earlier_payment": body.earlier_payment})
    if paid and body.earlier_payment == "stands":
        got = min(sum(paid.values()), s["first_left"])
        return conn.execute("UPDATE second_claims SET status = 'paid', posted_at = now(), closed_at = NULL, denial_code = NULL, paid_amount = %s, patient_responsibility = %s, adjustment = 0, "
                            "status_detail = concat_ws(E'\n', status_detail, %s::text, %s::text) WHERE second_id = %s RETURNING *",
                            (got, s["first_left"] - got, f"The payment for the earlier claim ({', '.join(paid)}) stands; no claim is sent for the corrected one.", said, second_id)).fetchone()
    return conn.execute("UPDATE second_claims SET status = 'closed', closed_at = now(), status_detail = concat_ws(E'\n', status_detail, %s::text) WHERE second_id = %s RETURNING *",
                        (said, second_id)).fetchone()
