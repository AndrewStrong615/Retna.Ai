"""The second insurer's part of a visit (migration 053), once the first insurer has paid.

  first_answered()                 called by /remit: writes the claim for the second insurer, or notes that the first one passed it on itself
  GET  /second-claims              for the Claims page
  POST /claims/{id}/second         the second insurer was entered after the first had paid
  POST /second-claims/{id}/send    (again): goes to the plan that the chart names now
  POST /second-claims/{id}/remit   its answer (835)
  POST /second-claims/{id}/close   nothing comes from it: the patient owes what the first insurer left

Until the second insurer has answered, or a person has closed its part, the patient owes nothing for the visit (view visit_shares). Nothing goes out by itself when anything is odd:
another claim of the visit went to that insurer before, or the insurer that paid is not on the chart any more. The worker sends (worker.process_second)."""
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from . import audit, auth, clearinghouse, db, insured
from .claims import _taken_back
from .main import _task, app, conn_for
from .textcheck import required_text

BILLING = ("biller", "admin")
LATE = "(s.status IN ('submitted', 'accepted', 'forwarded') AND s.open_since < now() - interval '30 days')"      # as claim_overdue()
STUCK = "(s.status IN ('pending', 'submitting') AND s.next_attempt_at < now() - interval '1 day')"
ATTENTION = f"(s.status IN ('review', 'rejected', 'error', 'denied') OR {LATE} OR {STUCK})"


def _went_out(s) -> bool:
    return bool(s["open_since"] or s["payer_claim_number"] or s["status"] in ("paid", "denied"))


def _biller(conn, c, title, detail):
    _task(conn, c["patient_id"], c["encounter_id"], "claim-rejected", title, None, "biller", detail=detail)


def _add(conn, c, plan, status, detail=None, ref=None):
    return conn.execute("INSERT INTO second_claims (encounter_id, claim_id, payer_id, member_id, plan_holder, status, status_detail, original_ref, open_since) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s = 'forwarded' THEN now() END) ON CONFLICT (claim_id) DO NOTHING RETURNING *",
                        (c["encounter_id"], c["claim_id"], plan["payer"], plan["member"], plan["holder"] and Jsonb(plan["holder"]), status, detail, ref, status)).fetchone()


def first_answered(conn, c, r):
    """c: the first insurer's claim with the answer just recorded (its visit's claims are locked), r: that answer."""
    if c["clearinghouse_status"] != "paid":
        return                                                          # denied: an earlier payment, if there is one, stands as it did
    now = conn.execute("SELECT claim_id, self_pay FROM visit_shares WHERE encounter_id = %s", (c["encounter_id"],)).fetchone()
    stands = now and now["claim_id"] == c["claim_id"]
    if not stands and not _taken_back(c):
        return                                                          # a late answer to a replaced claim: the biller is told by /remit
    before = conn.execute("SELECT * FROM second_claims WHERE encounter_id = %s AND claim_id IS DISTINCT FROM %s ORDER BY created_at FOR UPDATE", (c["encounter_id"], now and now["claim_id"])).fetchall()
    conn.execute("UPDATE second_claims SET status = 'closed', closed_at = now(), lease_until = NULL, open_since = CASE WHEN status = 'submitting' THEN now() ELSE open_since END, "
                 "status_detail = concat_ws(E'\n', status_detail, 'The first insurer''s claim was replaced or taken back.') WHERE encounter_id = %s AND claim_id IS DISTINCT FROM %s AND status NOT IN ('paid', 'closed')",
                 (c["encounter_id"], now and now["claim_id"]))
    out = next((s for s in reversed(before) if _went_out(s) or s["status"] == "submitting"), None)
    left = c["patient_responsibility"] or 0
    if not stands or not left:
        if out:
            _biller(conn, c, "The second insurer has an outdated claim", f"{out['payer_id']} got a claim for this visit{f' and paid {out['paid_amount']}' if out['status'] == 'paid' else ''}, but the first insurer "
                    f"has {'taken its payment back' if not stands else 'answered anew and leaves nothing to pay'}. Ask {out['payer_id']} to take that claim back.")
        return
    chart = insured.chart(conn, c["patient_id"])
    plan, sure = insured.other(chart, c["payer_id"], c["member_id"])
    if r.forwarded_to:
        same = plan and plan["payer"] == insured.key(r.forwarded_to)
        _add(conn, c, plan if same else {"payer": r.forwarded_to, "member": None, "holder": None}, "forwarded", f"{c['payer_id'] or 'The first insurer'} passed the claim on to it. Nothing is sent from here.")
        return
    plan = plan or out and {"payer": out["payer_id"], "member": out["member_id"], "holder": out["plan_holder"]}
    if not plan:
        return
    why = None
    if out:
        why = f"{out['payer_id']} already got an earlier claim for this visit" + (f" and paid {out['paid_amount']}." if out["status"] == "paid" else ". Ask what became of it first.")
    elif not sure:
        why = f"{c['payer_id'] or 'The insurer that paid'} is not on the patient's chart any more. Check that {plan['payer']} covers this visit too."
    elif not conn.execute("SELECT auto_submit_clean_claims AS x FROM clinics WHERE clinic_id = current_clinic()").fetchone()["x"]:
        why = "Clinic policy: every claim is reviewed."
    _add(conn, c, plan, "review" if why else "pending", why, out["payer_claim_number"] if out and out["payer_id"] == plan["payer"] else None)


def could_go_to(conn, patient_id, visits) -> list[dict]:
    """Which insurer an open share could still be sent to, per visit of an account."""
    chart = insured.chart(conn, patient_id)
    for v in visits:
        v["could_go_to"] = None
        if chart["second_payer_id"] and v["share"] and not v["self_pay"] and not v["second_status"]:
            c = conn.execute("SELECT payer_id, member_id FROM billing_claims WHERE claim_id = %s", (v["claim_id"],)).fetchone()
            plan = insured.other(chart, c["payer_id"], c["member_id"])[0]
            v["could_go_to"] = plan and plan["payer"]
    return visits


@app.get("/second-claims", dependencies=[Depends(auth.require_role(*BILLING))])
def second_claims(conn=conn_for):
    """Everything that is not settled, and what was settled last."""
    rows = conn.execute(f"SELECT s.*, {LATE} AS late, {STUCK} AS stuck, {ATTENTION} AS attention, b.payer_id AS first_payer, b.paid_amount AS first_paid, b.patient_responsibility AS first_left, "
                        "e.date_of_service, e.patient_id, p.first_name, p.last_name FROM second_claims s JOIN billing_claims b USING (claim_id) JOIN encounters e ON e.encounter_id = s.encounter_id "
                        "JOIN patients p USING (patient_id) WHERE s.status NOT IN ('paid', 'closed') OR s.second_id IN (SELECT second_id FROM second_claims WHERE status IN ('paid', 'closed') "
                        "ORDER BY coalesce(posted_at, closed_at) DESC LIMIT 200) ORDER BY s.created_at DESC").fetchall()
    return audit.read(conn, "second_claims", rows, "second_id")


def _locked(conn, second_id: UUID) -> dict:
    """The first insurer's claims before the second one's, the order of /remit."""
    s = conn.execute("SELECT encounter_id FROM second_claims WHERE second_id = %s", (second_id,)).fetchone()
    if not s:
        raise HTTPException(404, "claim not found")
    conn.execute("SELECT 1 FROM billing_claims WHERE encounter_id = %s ORDER BY created_at FOR UPDATE", (s["encounter_id"],))
    return conn.execute(f"SELECT s.*, {LATE} AS late, e.patient_id, b.cpt_codes, b.payer_id AS first_payer, b.member_id AS first_member, b.patient_responsibility AS first_left, "
                        f"{insured.CORRECTING} AS correcting, b.claim_id IN (SELECT claim_id FROM visit_shares WHERE encounter_id = s.encounter_id) AS stands "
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
    return _add(conn, c, plan, "pending")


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
    earlier = conn.execute("SELECT payer_id, payer_claim_number FROM second_claims WHERE encounter_id = %s AND second_id <> %s AND open_since IS NOT NULL ORDER BY created_at DESC LIMIT 1", (s["encounter_id"], second_id)).fetchone()
    waiting = s["payer_id"] if s["open_since"] else earlier and earlier["payer_id"]
    if waiting and not body.not_on_file:
        raise HTTPException(422, f"{waiting} may have a claim for this visit: ask them first, then confirm that it is not on file")
    plan = insured.other(insured.chart(conn, s["patient_id"]), s["first_payer"], s["first_member"])[0]
    if not plan:
        raise HTTPException(409, "there is no second insurer on the patient's chart: add it there, or bill the patient")
    # what the insurer decided is replaced by its number, never sent as a new claim (a duplicate); another insurer's number means nothing to this one
    ref = (s["payer_claim_number"] or s["original_ref"]) if plan["payer"] == s["payer_id"] else None
    if s["denial_code"]:
        s["status_detail"] = f"{s['payer_id']} denied it before ({s['denial_code']})."
    audit.event(conn, "APPROVE", "second_claims", second_id, {"from": s["status"], "not_on_file": body.not_on_file})
    return conn.execute("UPDATE second_claims SET status = 'pending', payer_id = %s, member_id = %s, plan_holder = %s, original_ref = %s, status_detail = %s, open_since = NULL, denial_code = NULL, "
                        "payer_claim_number = NULL, paid_amount = NULL, patient_responsibility = NULL, adjustment = NULL, posted_at = NULL, closed_at = NULL, attempts = 0, next_attempt_at = now() WHERE second_id = %s RETURNING *",
                        (plan["payer"], plan["member"], plan["holder"] and Jsonb(plan["holder"]), ref, s["status_detail"] if s["denial_code"] else None, second_id)).fetchone()


@app.post("/second-claims/{second_id}/remit", dependencies=[Depends(auth.require_role(*BILLING))])
def remit(second_id: UUID, conn=conn_for):
    """Its 835 (stub). Also for one that failed on the way or was closed while the insurer had it: a late answer counts."""
    s = _locked(conn, second_id)
    if not s["open_since"] or s["status"] in ("pending", "submitting"):
        raise HTTPException(409, "only a claim that is with the insurer can be paid or denied")
    try:
        r = clearinghouse.get().remit({"claim_id": second_id, "cpt_codes": s["cpt_codes"], "member_id": s["member_id"], "frequency_code": "7" if s["original_ref"] else "1", "share": s["first_left"]})
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    row = conn.execute("UPDATE second_claims SET status = CASE WHEN status = 'closed' AND %(status)s = 'denied' THEN 'closed' ELSE %(status)s END, open_since = NULL, paid_amount = %(paid)s, patient_responsibility = %(left)s, "
                       "adjustment = %(adj)s, denial_code = %(code)s, payer_claim_number = %(number)s, status_detail = concat_ws(E'\n', CASE WHEN status = 'closed' THEN status_detail END, %(detail)s::text), posted_at = now() "
                       "WHERE second_id = %(id)s RETURNING *", {"status": r.status, "paid": r.paid_amount, "left": r.patient_responsibility, "adj": r.adjustment, "code": r.denial_code, "number": r.payer_claim_number,
                                                               "detail": r.detail, "id": second_id}).fetchone()
    if not s["stands"]:      # an answer to a claim whose first insurer's part was replaced since
        next_ = conn.execute("UPDATE second_claims SET original_ref = %s, status_detail = concat_ws(E'\n', status_detail, %s::text) WHERE encounter_id = %s AND second_id <> %s AND payer_id = %s AND status = 'review' RETURNING 1",
                             (r.payer_claim_number, f"{s['payer_id']} has {r.status} the earlier claim ({r.payer_claim_number or 'no number given'}).", s["encounter_id"], second_id, s["payer_id"])).fetchone()
        if not next_ and r.status == "paid":
            _biller(conn, s, "The second insurer paid an outdated claim", f"{s['payer_id']} paid {r.paid_amount} ({r.payer_claim_number or 'no number given'}) for a claim whose first insurer's part was replaced or taken back "
                    "since. It is not on the patient's account. Ask which payment stands, or the visit may be paid twice.")
    return row


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)


@app.post("/second-claims/{second_id}/close")
def close(second_id: UUID, body: CloseIn, user=Depends(auth.require_role(*BILLING)), conn=conn_for):
    s = _locked(conn, second_id)
    if s["status"] not in ("review", "rejected", "error", "denied") and not s["late"]:
        raise HTTPException(409, f"this claim is {s['status']}: only one that is stuck can be left to the patient; reload the list")
    if conn.execute("SELECT 1 FROM second_claims WHERE encounter_id = %s AND second_id <> %s AND status = 'paid' AND payer_id = %s", (s["encounter_id"], second_id, s["payer_id"])).fetchone():
        raise HTTPException(409, f"{s['payer_id']} has paid an earlier claim for this visit: send this one, so that its payment counts for the patient")
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    audit.event(conn, "AMEND", "second_claims", second_id, {"closed": True, "from": s["status"]})
    return conn.execute("UPDATE second_claims SET status = 'closed', closed_at = now(), status_detail = concat_ws(E'\n', status_detail, %s::text) WHERE second_id = %s RETURNING *",
                        (f"{db.today(conn)} {who}: {body.reason}", second_id)).fetchone()
