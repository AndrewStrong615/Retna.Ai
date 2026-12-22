"""What patients owe and have paid (migration 023). Payments are recorded by hand: no card is charged here and nothing is
sent to anyone. Routes are registered on main.app, as in claims.py."""
from decimal import Decimal
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth
from .main import app, conn_for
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
    return {**b, "visits": audit.read(conn, "billing_claims", conn.execute(
                "SELECT * FROM visit_shares WHERE patient_id = %s ORDER BY date_of_service DESC", (patient_id,)).fetchall(), "claim_id"),
            "payments": audit.read(conn, "patient_payments", conn.execute(
                "SELECT y.*, u.full_name AS taken_by_name, EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id) AS voided "
                "FROM patient_payments y JOIN users u ON u.user_id = y.taken_by WHERE patient_id = %s ORDER BY taken_at DESC",
                (patient_id,)).fetchall(), "payment_id")}


def _record(conn, patient_id, payment_id, kind, amount, method, note, voids=None):
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    row, refused = None, "this payment number is already used; reload the page"
    try:
        with conn.transaction():
            row = conn.execute("INSERT INTO patient_payments (payment_id, patient_id, kind, amount, method, note, voids) VALUES "
                               "(%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (payment_id) DO NOTHING RETURNING *",
                               (payment_id, patient_id, kind, amount, method, note, voids)).fetchone()
    except psycopg.errors.CheckViolation as exc:
        refused = exc.diag.message_primary
    except psycopg.errors.UniqueViolation:
        refused = "this payment was already voided"
    if row:
        return row
    # The same save again (double click, retry after a lost answer) is already recorded, once. Asked after a refusal too:
    # the money rules run first, so a repeated refund or void looks like a second one to them.
    same = conn.execute("SELECT * FROM patient_payments WHERE payment_id = %s AND patient_id = %s AND kind = %s AND amount = %s "
                        "AND method = %s AND voids IS NOT DISTINCT FROM %s AND note IS NOT DISTINCT FROM %s",
                        (payment_id, patient_id, kind, amount, method, voids, note)).fetchall()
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


class VoidIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID   # of the void itself
    reason: required_text(3, 300)


@app.post("/payments/{payment_id}/void", status_code=201, dependencies=[Depends(auth.require_role(*DESK))])
def void_payment(payment_id: UUID, body: VoidIn, conn=conn_for):
    """Recorded by mistake: a second row cancels it, and both stay on file."""
    p = conn.execute("SELECT * FROM patient_payments WHERE payment_id = %s AND kind <> 'void'", (payment_id,)).fetchone()
    if not p:
        raise HTTPException(404, "payment not found")
    return _record(conn, p["patient_id"], body.payment_id, "void", -p["amount"], p["method"], body.reason, payment_id)
