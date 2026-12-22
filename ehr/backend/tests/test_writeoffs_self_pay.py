"""Write-offs and visits billed to the patient (migration 037): a person decides both, within the clinic's rules, and what was
forgiven is never counted as money. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import threading
import time
import uuid

import psycopg
import pytest

from app import clearinghouse, worker

from tests.test_claim_corrections import body_of, correct
from tests.test_integrity import clean_claim, h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_patient_payments import account, listed, owing, pay  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_unanswered_claims import put, remit


@pytest.fixture(autouse=True)
def rules(env, h):
    """Every test starts from the defaults, and leaves them."""
    yield lambda **r: env["client"].put("/clinic/billing-rules", headers=h["admin"], json={"writeoff_limit": 50, "self_pay_discount": 0, **r})
    env["client"].put("/clinic/billing-rules", headers=h["admin"], json={"writeoff_limit": 50, "self_pay_discount": 0})


def forgive(env, h, pid, amount, who="biller", **body):
    body.setdefault("claim_id", account(env, h, pid)["visits"][0]["claim_id"])
    return env["client"].post(f"/patients/{pid}/write-offs", headers=h[who],
                              json={"payment_id": str(uuid.uuid4()), "amount": amount, "reason": "hardship", **body})


def void(env, h, payment, who="biller"):
    return env["client"].post(f"/payments/{payment}/void", headers=h[who], json={"payment_id": str(uuid.uuid4()), "reason": "entered by mistake"})


def bill(env, h, claim_id, amount, **body):
    return env["client"].post(f"/claims/{claim_id}/bill-patient", headers=h["biller"], json={"reason": "no insurance", "amount": amount, **body})


@pytest.fixture
def uninsured(env, h):
    """A signed visit of a patient with no insurance on file."""
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "", "insurance_member_id": ""}).status_code == 200
    return pid, eid, sign(c, h, eid, body).json()["claim"]


def test_a_write_off_settles_the_balance_but_is_no_money(env, h, owing):
    pid, _, _ = owing
    assert pay(env, h, pid, 10).status_code == 201
    r = forgive(env, h, pid, 30)
    assert r.status_code == 201, r.text
    a = account(env, h, pid)
    assert [float(a[k]) for k in ("balance", "received", "written_off")] == [0, 10, 30] and listed(env, h, pid) is None and a["owed_since"] is None
    r2 = pay(env, h, pid, 11, kind="refund", note="wants it back")                 # only the 10 that came in can go back
    assert r2.status_code == 409 and "than the patient has paid" in r2.text
    assert void(env, h, r.json()["payment_id"]).status_code == 201
    a = account(env, h, pid)
    assert [float(a[k]) for k in ("balance", "received", "written_off")] == [30, 10, 0]


def test_who_may_write_off_and_how_much(env, h, owing, rules):
    pid, _, _ = owing
    assert forgive(env, h, pid, 5, who="frontdesk").status_code == 403
    assert forgive(env, h, pid, 41).status_code == 409                                                       # more than is owed
    assert forgive(env, h, pid, 5, reason="  ").status_code == 422
    assert rules(writeoff_limit=20).status_code == 200
    first = forgive(env, h, pid, 15)
    assert first.status_code == 201
    r = forgive(env, h, pid, 6)                                                                              # 15 + 6 > 20: in steps does not help
    assert r.status_code == 409 and "administrator" in r.text
    assert void(env, h, first.json()["payment_id"], who="frontdesk").status_code == 403
    assert void(env, h, first.json()["payment_id"]).status_code == 201
    assert forgive(env, h, pid, 20).status_code == 201                                                       # one taken back no longer counts
    assert forgive(env, h, pid, 20, who="admin").status_code == 201


def test_two_write_offs_at_once_cannot_pass_the_limit(env, h, owing, rules):
    pid, _, _ = owing
    rules(writeoff_limit=20)
    out = []
    ts = [threading.Thread(target=lambda: out.append(forgive(env, h, pid, 15).status_code)) for _ in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(out) == [201, 409, 409, 409]


def test_the_database_itself_refuses_a_front_desk_write_off(env, owing):
    pid, _, claim = owing
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation, match="biller or an administrator"):
        conn.execute("INSERT INTO patient_payments (payment_id, clinic_id, patient_id, kind, amount, method, note, for_claim, taken_by) SELECT gen_random_uuid(), "
                     "p.clinic_id, patient_id, 'writeoff', 5, 'writeoff', 'because', %s, u.user_id FROM patients p JOIN users u USING (clinic_id) "
                     "WHERE patient_id = %s AND role = 'frontdesk' LIMIT 1", (claim["claim_id"], pid))


def test_a_lost_answer_sent_again_is_one_write_off(env, h, owing):
    pid, _, _ = owing
    same = str(uuid.uuid4())
    assert [forgive(env, h, pid, 40, payment_id=same).status_code for _ in range(2)] == [201, 201]
    assert float(account(env, h, pid)["written_off"]) == 40


def test_only_an_admin_changes_the_rules_and_it_is_logged(env, h, rules):
    c = env["client"]
    assert c.get("/clinic/billing-rules", headers=h["frontdesk"]).json() == {"writeoff_limit": 50, "self_pay_discount": 0}
    assert c.put("/clinic/billing-rules", headers=h["biller"], json={"writeoff_limit": 900, "self_pay_discount": 0}).status_code == 403
    assert rules(self_pay_discount=95).status_code == 422 and rules(writeoff_limit=-1).status_code == 422
    assert rules(self_pay_discount=10).json()["self_pay_discount"] == 10
    [(d,)] = [tuple(r.values()) if isinstance(r, dict) else r for r in owner_rows(
        env, "SELECT detail->'self_pay_discount' FROM audit_logs WHERE table_name = %s AND action = 'ADMIN' ORDER BY \"timestamp\" DESC LIMIT 1", "clinics")]
    assert d == ["0", "10"]


def test_no_insurance_waits_for_a_person_and_is_never_sent(env, h, uninsured):
    _, _, claim = uninsured
    assert claim["clearinghouse_status"] == "review" and any(x.startswith("no insurance on file") for x in claim["review_reasons"])
    r = env["client"].post(f"/claims/{claim['claim_id']}/approve", headers=h["biller"])
    assert r.status_code == 409 and "bill the patient" in r.text


def test_the_patient_owes_the_fees_less_the_discount(env, h, uninsured, rules):
    pid, eid, claim = uninsured
    c, full = env["client"], float(claim["total_charges"])
    assert listed(env, h, pid) is None                                                                       # nothing is owed until somebody decides
    rules(self_pay_discount=15)
    assert bill(env, h, claim["claim_id"], full).status_code == 409                                          # the biller saw another amount
    due = c.get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()["self_pay"]["amount"]
    assert float(due) == round(full * 0.85, 2)
    r = bill(env, h, claim["claim_id"], due)
    assert r.status_code == 200, r.text
    rules()                                                                                                  # a later change does not touch it
    b, a = listed(env, h, pid), account(env, h, pid)
    assert float(b["balance"]) == float(due) and b["owed_since"] and a["visits"][0]["self_pay"]
    assert bill(env, h, claim["claim_id"], due).status_code == 409 and c.post(f"/claims/{claim['claim_id']}/approve", headers=h["biller"]).status_code == 409
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND kind = 'claim-review' AND status = 'open'", eid)
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE billing_claims SET self_pay_amount = 1 WHERE claim_id = %s", (claim["claim_id"],))


def test_insurance_that_turns_up_ends_the_patients_charge(env, h, uninsured):
    pid, _, claim = uninsured
    assert bill(env, h, claim["claim_id"], claim["total_charges"]).status_code == 200
    assert pay(env, h, pid, 20).status_code == 201
    env["client"].patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "DEMO1", "insurance_member_id": "M5"})
    r = correct(env, h, claim["claim_id"], **body_of(claim))
    assert r.status_code == 201, r.text
    assert float(listed(env, h, pid)["balance"]) == -20
    assert env["client"].post(f"/claims/{r.json()['claim_id']}/approve", headers=h["biller"]).status_code == 200


def test_an_insured_patient_is_billed_only_when_someone_confirms(env, h):
    eid, pid, _, body = new_visit(env["client"], h)
    body["billing"]["ncci_flags"] = ["look at this one"]                                                     # kept back for review
    claim = sign(env["client"], h, eid, body).json()["claim"]
    if claim["clearinghouse_status"] != "review":
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s", (claim["claim_id"],))
    r = bill(env, h, claim["claim_id"], claim["total_charges"])
    assert r.status_code == 409 and "DEMO1" in r.text
    assert bill(env, h, claim["claim_id"], claim["total_charges"], not_insured=True).status_code == 200


def test_a_visit_an_insurer_has_seen_is_never_billed_at_full_fees(env, h, owing):
    _, _, claim = owing                                                                                      # paid
    assert bill(env, h, claim["claim_id"], claim["total_charges"], not_insured=True).status_code == 409
    eid, sent = clean_claim(env, h)
    for status in ("submitted", "denied"):
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("UPDATE billing_claims SET clearinghouse_status = %s, submitted_at = now() WHERE claim_id = %s", (status, sent["claim_id"]))
        assert bill(env, h, sent["claim_id"], sent["total_charges"], not_insured=True).status_code == 409, status


def test_a_write_off_ends_with_the_charge_it_forgave(env, h, uninsured, tmp_path):
    """Otherwise the insurer's later share, or another visit's, would be swallowed by it and never asked for."""
    pid, _, claim = uninsured
    assert bill(env, h, claim["claim_id"], claim["total_charges"]).status_code == 200
    assert forgive(env, h, pid, 40).status_code == 201
    env["client"].patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "DEMO1", "insurance_member_id": "M5"})
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    a = account(env, h, pid)
    assert float(a["balance"]) == 0 and listed(env, h, pid) is None and a["payments"][0]["lapsed"]           # no credit nobody paid
    assert env["client"].post(f"/claims/{new['claim_id']}/approve", headers=h["biller"]).status_code == 200
    assert worker.process(new["clinic_id"], new["claim_id"], clearinghouse.StubClearinghouse(tmp_path)) == "accepted"
    assert remit(env, h, new["claim_id"]).status_code == 200
    put(env, new["claim_id"], "patient_responsibility = 40")
    assert float(listed(env, h, pid)["balance"]) == 40
    assert forgive(env, h, pid, 40).status_code == 201 and listed(env, h, pid) is None                       # the old one does not use up the limit


def test_without_an_insurer_nothing_is_sent_or_resent(env, h, tmp_path):
    c = env["client"]
    eid, claim = clean_claim(env, h)
    pid = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "", "insurance_member_id": ""})
    assert worker.process(claim["clinic_id"], claim["claim_id"], clearinghouse.StubClearinghouse(tmp_path)) == "review"
    assert not list(tmp_path.glob("*.837"))
    assert owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND title LIKE 'Claim not sent: no insurance%%' AND status = 'open'", eid)
    put(env, claim["claim_id"], "clearinghouse_status = 'rejected'")
    assert c.post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"]).status_code == 409
    assert bill(env, h, claim["claim_id"], claim["total_charges"]).status_code == 200


def test_a_failed_claim_is_billed_to_the_patient_once_someone_asked(env, h, uninsured):
    pid, _, claim = uninsured
    put(env, claim["claim_id"], "clearinghouse_status = 'error', last_attempt_at = now()")
    new = correct(env, h, claim["claim_id"], **body_of(claim), not_on_file=True).json()
    assert any("no insurance on file" in x for x in new["review_reasons"])
    r = bill(env, h, new["claim_id"], new["total_charges"])
    assert r.status_code == 409 and "ask the clearinghouse" in r.text
    assert bill(env, h, new["claim_id"], new["total_charges"], not_on_file=True).status_code == 200


def test_a_claim_the_payer_once_decided_is_not_billed_to_the_patient(env, h, uninsured):
    _, _, claim = uninsured
    put(env, claim["claim_id"], "clearinghouse_status = 'rejected', paid_amount = 0")
    assert bill(env, h, claim["claim_id"], claim["total_charges"]).status_code == 409


@pytest.mark.parametrize("sent", ["error", "rejected"])
@pytest.mark.parametrize("replaced", [True, False])
@pytest.mark.parametrize("answer", ["paid", "denied"])
def test_an_insurer_that_answers_after_the_patient_was_billed(env, h, uninsured, monkeypatch, replaced, answer, sent):
    """The failed claim had arrived after all (or was refused as a duplicate of a try that had). Its answer is recorded, the
    full-fee charge ends, and the biller is told, also after the claim is corrected."""
    pid, eid, claim = uninsured
    put(env, claim["claim_id"], f"clearinghouse_status = '{sent}', last_attempt_at = now(), submitted_at = now()")
    live = correct(env, h, claim["claim_id"], **body_of(claim), not_on_file=True).json() if replaced else claim
    assert "ask the clearinghouse" in bill(env, h, live["claim_id"], live["total_charges"]).text
    assert bill(env, h, live["claim_id"], live["total_charges"], not_on_file=True).status_code == 200
    assert forgive(env, h, pid, 30).status_code == 201
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("paid", 60, 40, 10, None, "PCN1")
                        if answer == "paid" else clearinghouse.Remittance("denied", 0, 0, 0, "CO-27", "PCN1"))
    r = remit(env, h, claim["claim_id"])
    assert r.status_code == 200 and r.json()["clearinghouse_status"] == answer, r.text
    a = account(env, h, pid)                                                                                 # the write-off was of the full fees, not of this share
    assert float(a["balance"]) == (40 if answer == "paid" else 0) and a["payments"][0]["lapsed"]
    row = next(x for x in env["client"].get("/claims", headers=h["biller"]).json() if x["encounter_id"] == eid)
    assert row["self_pay_amount"] is None
    for step in ("answered", "corrected"):                                                                   # correcting gives nobody their money back
        open_tasks = owner_rows(env, "SELECT title FROM tasks WHERE encounter_id = %s AND kind = 'claim-rejected' AND status = 'open'", eid)
        assert len(open_tasks) == 1 and "billed to the patient" in str(open_tasks[0]), step
        assert step == "corrected" or correct(env, h, live["claim_id"], **body_of(claim)).status_code == 201


def test_a_rejected_claim_is_not_resent_to_an_insurer_taken_off_the_chart(env, h, tmp_path):
    c = env["client"]
    eid, claim = clean_claim(env, h)
    pid = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_member_id": ""})
    assert worker.process(claim["clinic_id"], claim["claim_id"], clearinghouse.StubClearinghouse(tmp_path)) == "rejected"
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "", "insurance_member_id": ""})
    r = c.post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"])
    assert r.status_code == 409 and "DEMO1" in r.text


def test_a_write_off_before_the_insurer_paid_is_no_credit(env, h, uninsured, monkeypatch):
    pid, _, claim = uninsured
    put(env, claim["claim_id"], "clearinghouse_status = 'error', last_attempt_at = now(), submitted_at = now()")
    full = float(claim["total_charges"])
    assert bill(env, h, claim["claim_id"], full, not_on_file=True).status_code == 200
    assert pay(env, h, pid, full - 50).status_code == 201
    old = forgive(env, h, pid, 50).json()
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("paid", 60, full - 40, 0, None, "PCN1"))
    assert remit(env, h, claim["claim_id"]).status_code == 200
    assert float(account(env, h, pid)["balance"]) == 10                                                      # paid full - 50, owes full - 40
    assert forgive(env, h, pid, 10).status_code == 201 and listed(env, h, pid) is None                       # a new one counts, within the limit
    assert void(env, h, old["payment_id"]).status_code == 201 and listed(env, h, pid) is None


def test_a_second_payment_is_still_warned_about(env, h, uninsured, monkeypatch):
    _, eid, claim = uninsured
    failed = "clearinghouse_status = 'error', last_attempt_at = now(), submitted_at = now()"
    put(env, claim["claim_id"], failed)
    second = correct(env, h, claim["claim_id"], **body_of(claim), not_on_file=True).json()
    put(env, second["claim_id"], failed)
    assert bill(env, h, second["claim_id"], second["total_charges"], not_on_file=True).status_code == 200
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("paid", 60, 40, 10, None, "P" + str(c["claim_id"])[:6]))
    assert [remit(env, h, x["claim_id"]).status_code for x in (claim, second)] == [200, 200]
    text = str(owner_rows(env, "SELECT title, detail FROM tasks WHERE encounter_id = %s AND kind = 'claim-rejected' AND status = 'open'", eid))
    assert text.count("that charge has ended") == 1 and "paid twice" in text


@pytest.mark.parametrize("scan, owed", [(True, 45), (False, 0)])
def test_a_postoperative_visit_is_free_but_a_scan_done_there_is_not(env, h, scan, owed):
    """99024 has a price, and it is 0: it must not block billing the patient for the rest of the visit."""
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Cornea OS clear. OCT macula OS done, no fluid. Assessment: post-op day one after cataract surgery left eye. Plan: return in 1 week.")
    assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "", "insurance_member_id": ""}).status_code == 200
    body["billing"].update(visit_code={"code": "99024", "description": "visit", "modifiers": []}, procedures=[],
                           icd10_codes=[{"code": "Z96.1", "description": "Presence of intraocular lens", "eye": "OS"}],
                           diagnostics=[{"code": "92134", "description": "OCT macula", "modifiers": ["LT"]}] if scan else [])
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    r = bill(env, h, r.json()["claim"]["claim_id"], owed)
    if scan:
        assert r.status_code == 200 and r.json()["self_pay_amount"] == owed, r.text
    else:
        assert r.status_code == 409 and "nothing to charge" in r.text, r.text


def test_a_mistyped_claim_number_does_not_block_billing_the_patient(env, h, uninsured):
    _, _, claim = uninsured
    put(env, claim["claim_id"], "clearinghouse_status = 'error', last_attempt_at = now()")
    slip = correct(env, h, claim["claim_id"], **body_of(claim), payer_claim_number="TYPO1").json()
    assert bill(env, h, slip["claim_id"], claim["total_charges"], not_on_file=True).status_code == 409       # an insurer is said to have it
    new = correct(env, h, slip["claim_id"], **body_of(claim), not_on_file=True).json()
    assert bill(env, h, new["claim_id"], claim["total_charges"], not_on_file=True).status_code == 200


def test_a_write_off_waits_for_an_insurers_answer(env, h, uninsured, monkeypatch):
    """Both touch the claim and the patient: in one order, or PostgreSQL ends one of them with a deadlock."""
    pid, _, claim = uninsured
    put(env, claim["claim_id"], "clearinghouse_status = 'error', last_attempt_at = now(), submitted_at = now()")
    assert bill(env, h, claim["claim_id"], claim["total_charges"], not_on_file=True).status_code == 200
    inside = threading.Event()

    def slow(self, c):
        inside.set()
        time.sleep(1)
        return clearinghouse.Remittance("paid", 60, 10, 0, None, "PCN1")
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", slow)
    answers = []
    t = threading.Thread(target=lambda: answers.append(remit(env, h, claim["claim_id"])))
    t.start()
    assert inside.wait(10)
    r = forgive(env, h, pid, 20, claim_id=claim["claim_id"])
    t.join()
    assert answers[0].status_code == 200 and r.status_code == 409 and "more than" in r.text                  # judged by the new share, 10
