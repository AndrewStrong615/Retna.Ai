"""What patients owe and have paid (migration 023), write-offs and the clinic's billing rules (037). Payments are recorded by hand: no card is charged here and nothing is
sent to anyone. Routes are registered on main.app, as in claims.py."""
from decimal import Decimal
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth
from .main import app, conn_for
from .second_claims import could_go_to
from .textcheck import required_text

DESK = ("frontdesk", "biller", "admin")
Money = Field(gt=0, le=100_000, max_digits=8, decimal_places=2)


@app.get("/balances", dependencies=[Depends(auth.require_role(*DESK))])
def balances(conn=conn_for):
    """Every patient who owes the clinic (oldest first), then those who paid ahead or are due money back."""
    rows = conn.execute("SELECT b.*, p.first_name, p.last_name, p.phone, p.language, p.needs_interpreter FROM patient_balances b JOIN patients p USING (patient_id) "
                        "WHERE balance <> 0 ORDER BY balance < 0, owed_since, p.last_name").fetchall()
    return audit.read(conn, "patients", rows, "patient_id")


@app.get("/patients/{patient_id}/account", dependencies=[Depends(auth.require_role(*DESK))])
def account(patient_id: UUID, conn=conn_for):
    b = conn.execute("SELECT * FROM patient_balances WHERE patient_id = %s", (patient_id,)).fetchone()
    if not b:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [b], "patient_id")
    return {**b, "visits": could_go_to(conn, patient_id, audit.read(conn, "billing_claims", conn.execute(
                "SELECT * FROM visit_shares WHERE patient_id = %s ORDER BY date_of_service DESC", (patient_id,)).fetchall(), "claim_id")),
            "payments": audit.read(conn, "patient_payments", conn.execute(
                "SELECT y.*, u.full_name AS taken_by_name, EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id) AS voided, "
                "for_claim IS NOT NULL AND NOT EXISTS (SELECT 1 FROM visit_shares s JOIN billing_claims b USING (claim_id) WHERE s.patient_id = y.patient_id AND s.claim_id = y.for_claim AND writeoff_counts(y, b)) AS lapsed "
                "FROM patient_payments y JOIN users u ON u.user_id = y.taken_by WHERE patient_id = %s ORDER BY taken_at DESC",
                (patient_id,)).fetchall(), "payment_id")}


def _record(conn, patient_id, payment_id, kind, amount, method, note, voids=None, for_claim=None):
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    if for_claim:   # the claim before the patient, as /remit locks them: the other way round the two can deadlock
        conn.execute("SELECT 1 FROM billing_claims WHERE claim_id = %s FOR KEY SHARE", (for_claim,))
    row, refused = None, "this payment number is already used; reload the page"
    try:
        with conn.transaction():
            row = conn.execute("INSERT INTO patient_payments (payment_id, patient_id, kind, amount, method, note, voids, for_claim) VALUES "
                               "(%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (payment_id) DO NOTHING RETURNING *",
                               (payment_id, patient_id, kind, amount, method, note, voids, for_claim)).fetchone()
    except psycopg.errors.CheckViolation as exc:
        refused = exc.diag.message_primary
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(404, "visit not found")
    except psycopg.errors.UniqueViolation:
        refused = "this payment was already voided"
    if row:
        return row
    # The same save again (double click, retry after a lost answer) is already recorded, once. Asked after a refusal too:
    # the money rules run first, so a repeated refund or void looks like a second one to them.
    same = conn.execute("SELECT * FROM patient_payments WHERE payment_id = %s AND patient_id = %s AND kind = %s AND amount = %s "
                        "AND method = %s AND voids IS NOT DISTINCT FROM %s AND for_claim IS NOT DISTINCT FROM %s AND note IS NOT DISTINCT FROM %s",
                        (payment_id, patient_id, kind, amount, method, voids, for_claim, note)).fetchall()
    if not same:
        raise HTTPException(409, refused)
    return audit.read(conn, "patient_payments", same, "payment_id")[0]


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID
    kind: Literal["payment", "refund"] = "payment"
    amount: Decimal = Money
    method: Literal["cash", "card", "check", "other"]
    note: required_text(3, 300) | None = None


@app.post("/patients/{patient_id}/payments", status_code=201, dependencies=[Depends(auth.require_role(*DESK))])
def record_payment(patient_id: UUID, body: PaymentIn, conn=conn_for):
    if body.kind == "refund" and not body.note:
        raise HTTPException(422, "a refund needs a reason")
    return _record(conn, patient_id, body.payment_id, body.kind, body.amount if body.kind == "payment" else -body.amount,
                   body.method, body.note)


class WriteOffIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID
    claim_id: UUID   # the visit's charge that is forgiven (visits[].claim_id of the account)
    amount: Decimal = Money
    reason: required_text(3, 300)


@app.post("/patients/{patient_id}/write-offs", status_code=201, dependencies=[Depends(auth.require_role("biller", "admin"))])
def write_off(patient_id: UUID, body: WriteOffIn, conn=conn_for):
    """The clinic forgives part of what the patient owes for one visit. No money moves; the limits are in the trigger, under the patient's lock."""
    return _record(conn, patient_id, body.payment_id, "writeoff", body.amount, "writeoff", body.reason, for_claim=body.claim_id)


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    writeoff_limit: Decimal = Field(ge=0, le=100_000, max_digits=8, decimal_places=2)
    self_pay_discount: int = Field(ge=0, le=90)


@app.get("/clinic/billing-rules", dependencies=[Depends(auth.require_role(*DESK))])
def billing_rules(conn=conn_for):
    return conn.execute("SELECT writeoff_limit, self_pay_discount FROM clinics WHERE clinic_id = current_clinic()").fetchone()


@app.put("/clinic/billing-rules", dependencies=[Depends(auth.require_role("admin"))])
def set_billing_rules(body: Rules, conn=conn_for):
    """For decisions from now on: visits already billed to a patient keep their amount."""
    old = conn.execute("SELECT clinic_id, writeoff_limit, self_pay_discount FROM clinics WHERE clinic_id = current_clinic() FOR UPDATE").fetchone()
    new = conn.execute("UPDATE clinics SET writeoff_limit = %s, self_pay_discount = %s WHERE clinic_id = current_clinic() "
                       "RETURNING writeoff_limit, self_pay_discount", (body.writeoff_limit, body.self_pay_discount)).fetchone()
    audit.event(conn, "ADMIN", "clinics", old["clinic_id"], {k: [str(old[k]), str(new[k])] for k in new})
    return new


class VoidIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID   # of the void itself
    reason: required_text(3, 300)


@app.post("/payments/{payment_id}/void", status_code=201, dependencies=[Depends(auth.require_role(*DESK))])
def void_payment(payment_id: UUID, body: VoidIn, user=Depends(auth.current_user), conn=conn_for):
    """Recorded by mistake: a second row cancels it, and both stay on file."""
    p = conn.execute("SELECT * FROM patient_payments WHERE payment_id = %s AND kind <> 'void'", (payment_id,)).fetchone()
    if not p:
        raise HTTPException(404, "payment not found")
    if p["kind"] == "writeoff" and user["role"] not in ("biller", "admin"):
        raise HTTPException(403, "only a biller or an administrator can take back a write-off")
    return _record(conn, p["patient_id"], body.payment_id, "void", -p["amount"], p["method"], body.reason, payment_id, p["for_claim"])
