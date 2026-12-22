"""What patients owe and have paid (migration 023): the payer's answer sets the patient's share, payments are recorded once,
never edited, and never go back beyond what came in. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import threading
import uuid

import psycopg
import pytest

from tests.test_claim_corrections import body_of, correct, finish, send
from tests.test_integrity import clean_claim, h, owner_rows, queue  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_unanswered_claims import put, remit


@pytest.fixture
def owing(env, h, tmp_path):
    """A visit whose claim the payer paid, leaving $40 to the patient."""
    eid, claim = clean_claim(env, h)
    finish(env, h, claim, tmp_path, to="accepted")
    assert remit(env, h, claim["claim_id"]).status_code == 200
    put(env, claim["claim_id"], "patient_responsibility = 40")
    [(pid,)] = [tuple(r.values()) if isinstance(r, dict) else r for r in owner_rows(env, "SELECT patient_id::text FROM encounters WHERE encounter_id = %s", eid)]
    return pid, eid, claim


def pay(env, h, pid, amount, who="biller", **body):
    return env["client"].post(f"/patients/{pid}/payments", headers=h[who],
                              json={"payment_id": str(uuid.uuid4()), "amount": amount, "method": "cash", **body})


def account(env, h, pid):
    return env["client"].get(f"/patients/{pid}/account", headers=h["biller"]).json()


def listed(env, h, pid):
    return next((r for r in env["client"].get("/balances", headers=h["biller"]).json() if r["patient_id"] == pid), None)


def test_what_the_payer_leaves_to_the_patient_is_owed_until_it_is_paid(env, h, owing):
    pid, _, _ = owing
    assert float(listed(env, h, pid)["balance"]) == 40 and listed(env, h, pid)["owed_since"]
    r = pay(env, h, pid, "15.50")
    assert r.status_code == 201, r.text
    assert float(listed(env, h, pid)["balance"]) == 24.5
    assert pay(env, h, pid, "24.50", method="check", note="no. 1021").status_code == 201
    assert listed(env, h, pid) is None
    a = account(env, h, pid)
    assert float(a["balance"]) == 0 and a["owed_since"] is None and len(a["payments"]) == 2 and a["payments"][0]["taken_by_name"]


def test_a_copay_taken_before_the_payer_answers_counts_when_it_does(env, h, tmp_path):
    eid, claim = clean_claim(env, h)
    pid = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    assert pay(env, h, pid, 40).status_code == 201
    assert float(listed(env, h, pid)["balance"]) == -40                                  # paid ahead, not owed
    finish(env, h, claim, tmp_path, to="accepted")
    assert remit(env, h, claim["claim_id"]).status_code == 200
    put(env, claim["claim_id"], "patient_responsibility = 40")
    assert listed(env, h, pid) is None


def test_the_same_save_twice_is_one_payment(env, h, owing):
    pid, _, _ = owing
    body = {"payment_id": str(uuid.uuid4()), "amount": 10, "method": "card"}
    post = lambda b: env["client"].post(f"/patients/{pid}/payments", headers=h["biller"], json=b)
    out = []
    ts = [threading.Thread(target=lambda: out.append(post(body))) for _ in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert [r.status_code for r in out] == [201] * 4 and float(account(env, h, pid)["received"]) == 10
    assert post({**body, "note": "copay"}).status_code == 409                            # a changed form is never reported as saved
    assert post({**body, "amount": 11}).status_code == 409                               # another payment under a used number


def test_a_refund_or_void_whose_answer_was_lost_can_be_sent_again(env, h, owing):
    pid, _, _ = owing
    p = pay(env, h, pid, 40).json()
    same = lambda path, body: [env["client"].post(path, headers=h["biller"], json=body).status_code for _ in range(2)]
    assert same(f"/patients/{pid}/payments", {"payment_id": str(uuid.uuid4()), "kind": "refund", "amount": 40, "method": "cash", "note": "paid twice"}) == [201, 201]
    assert float(account(env, h, pid)["received"]) == 0
    p = pay(env, h, pid, 15).json()
    v = {"payment_id": str(uuid.uuid4()), "reason": "typed wrong"}
    assert same(f"/payments/{p['payment_id']}/void", v) == [201, 201] and len(account(env, h, pid)["payments"]) == 4
    assert pay(env, h, pid, 5, note="a\0bcd").status_code == 422


def test_a_mistake_is_voided_once_and_both_rows_stay(env, h, owing):
    c, (pid, _, _) = env["client"], owing
    p = pay(env, h, pid, 400).json()
    void = lambda: c.post(f"/payments/{p['payment_id']}/void", headers=h["biller"], json={"payment_id": str(uuid.uuid4()), "reason": "typed 400 for 40"})
    v = void()
    assert v.status_code == 201 and void().status_code == 409
    assert c.post(f"/payments/{v.json()['payment_id']}/void", headers=h["biller"], json={"payment_id": str(uuid.uuid4()), "reason": "undo"}).status_code == 404
    a = account(env, h, pid)
    assert float(a["balance"]) == 40 and [(x["kind"], x["voided"]) for x in a["payments"]] == [("void", False), ("payment", True)]


def test_money_goes_back_only_if_it_came_in_and_with_a_reason(env, h, owing):
    pid, _, _ = owing
    pay(env, h, pid, 50)
    assert pay(env, h, pid, 10, kind="refund").status_code == 422
    assert pay(env, h, pid, 60, kind="refund", note="paid twice").status_code == 409
    out = []                                                                             # two people refund at the same moment
    ts = [threading.Thread(target=lambda: out.append(pay(env, h, pid, 30, kind="refund", note="paid twice").status_code)) for _ in range(2)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(out) == [201, 409] and float(account(env, h, pid)["received"]) == 20


@pytest.mark.parametrize("bad", [0, -5, "1.005", 100001, "x"])
def test_an_amount_that_is_no_money_is_refused(env, h, owing, bad):
    assert pay(env, h, owing[0], bad).status_code == 422


def test_a_recorded_payment_cannot_be_changed_even_by_the_owner(env, h, owing):
    p = pay(env, h, owing[0], 5).json()
    for sql in ("UPDATE patient_payments SET amount = 500 WHERE payment_id = %s RETURNING 1", "DELETE FROM patient_payments WHERE payment_id = %s RETURNING 1"):
        with pytest.raises(psycopg.errors.CheckViolation):
            owner_rows(env, sql, p["payment_id"])


def test_another_clinic_sees_and_takes_nothing(env, h, owing):
    c, (pid, _, _) = env["client"], owing
    p = pay(env, h, pid, 5).json()
    other = login(c, "biller@other.example")
    assert c.get(f"/patients/{pid}/account", headers=other).status_code == 404
    assert pid not in [r["patient_id"] for r in c.get("/balances", headers=other).json()]
    body = {"payment_id": str(uuid.uuid4()), "amount": 5, "method": "cash"}
    assert c.post(f"/patients/{pid}/payments", headers=other, json=body).status_code == 404
    assert c.post(f"/payments/{p['payment_id']}/void", headers=other, json={"payment_id": str(uuid.uuid4()), "reason": "not mine"}).status_code == 404


def test_a_corrected_claim_changes_the_share_only_once_the_payer_answers_it(env, h, tmp_path, owing):
    pid, _, claim = owing
    b = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    send(env, h, b, tmp_path)
    assert float(listed(env, h, pid)["balance"]) == 40
    assert remit(env, h, b["claim_id"]).status_code == 200
    put(env, b["claim_id"], "patient_responsibility = 25")
    a = account(env, h, pid)
    assert float(a["balance"]) == 25 and len(a["visits"]) == 1                           # never both


def test_a_denied_correction_leaves_the_first_claims_share(env, h, tmp_path, owing):
    pid, _, claim = owing
    b = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    send(env, h, b, tmp_path)
    put(env, b["claim_id"], "clearinghouse_status = 'denied'")
    assert float(listed(env, h, pid)["balance"]) == 40


def test_the_schedule_shows_what_the_patient_owes(env, h, owing):
    c, (pid, _, _) = env["client"], owing
    import datetime as dt
    a = c.post("/appointments", headers=h["provider"], json={"patient_id": pid, "starts_at": dt.datetime.now(dt.timezone.utc).isoformat()})
    assert a.status_code < 300, a.text
    row = next(r for r in c.get("/appointments", headers=h["provider"]).json() if r["patient_id"] == pid)
    assert float(row["balance"]) == 40
