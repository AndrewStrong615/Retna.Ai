"""Taking back a paid claim that should never have been billed (migration 024): approved like a correction, names the payer's
number, changes the money only once the payer answers. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import pytest

from tests.test_claim_corrections import approve, body_of, correct, finish, send
from tests.test_integrity import clean_claim, h, owner_rows, queue  # noqa: F401
from tests.test_patient_payments import account, pay
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_unanswered_claims import put, remit


@pytest.fixture
def paid(env, h, tmp_path):
    eid, claim = clean_claim(env, h)
    finish(env, h, claim, tmp_path, to="paid")
    put(env, claim["claim_id"], "patient_responsibility = 40")
    return env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"], claim


def void(env, h, cid, **body):
    return env["client"].post(f"/claims/{cid}/void", headers=h["biller"], json={"reason": "billed to the wrong patient", **body})


def detail(env, h, cid):
    return env["client"].get(f"/claims/{cid}", headers=h["biller"]).json()


def ref_and_frequency(segs):
    return next(s for s in segs if s[0] == "CLM")[5].split(":")[2], next((s[2] for s in segs if s[:2] == ["REF", "F8"]), None)


def test_a_paid_claim_is_taken_back_and_the_visit_can_be_billed_again(env, h, tmp_path, paid):
    pid, claim = paid
    pay(env, h, pid, 40)
    first = detail(env, h, claim["claim_id"])
    assert first["voidable"]["payer_number"] == first["payer_claim_number"]
    v = void(env, h, claim["claim_id"])
    assert v.status_code == 201 and v.json()["clearinghouse_status"] == "review" and v.json()["cpt_codes"] == claim["cpt_codes"], v.text
    v = v.json()
    assert void(env, h, v["claim_id"]).status_code == void(env, h, claim["claim_id"]).status_code == 409   # once
    assert ref_and_frequency(send(env, h, v, tmp_path)) == ("8", first["payer_claim_number"])
    assert float(account(env, h, pid)["balance"]) == 0                                                     # until the payer answers
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert float(account(env, h, pid)["balance"]) == -40                                                   # the $40 is due back
    tasks = env["client"].get("/tasks", headers=h["biller"]).json()
    assert [t for t in tasks if t["title"] == "Patient may be due money back" and t["patient_id"] == pid and "40.00" in t["detail"]]

    done = detail(env, h, v["claim_id"])
    assert (done["voidable"], done["payer_number"], done["payer_processed"]) == (None, None, False)
    again = correct(env, h, v["claim_id"], **body_of(claim)).json()
    assert ref_and_frequency(send(env, h, again, tmp_path)) == ("1", None)                                 # a new bill, not a replacement
    assert remit(env, h, again["claim_id"]).status_code == 200
    third = correct(env, h, again["claim_id"], **body_of(claim)).json()
    assert (third["frequency_code"], third["original_ref"]) == ("7", detail(env, h, again["claim_id"])["payer_claim_number"])


def test_a_refused_or_abandoned_take_back_leaves_the_payment_standing(env, h, tmp_path, paid):
    pid, claim = paid
    v = void(env, h, claim["claim_id"]).json()
    assert env["client"].post(f"/claims/{v['claim_id']}/close", headers=h["biller"], json={"reason": "it was the right patient"}).status_code == 200
    assert float(account(env, h, pid)["balance"]) == 40
    w = void(env, h, v["claim_id"]).json()                                                                 # changed their mind again
    send(env, h, w, tmp_path)
    put(env, w["claim_id"], "clearinghouse_status = 'denied'")
    assert float(account(env, h, pid)["balance"]) == 40 and detail(env, h, w["claim_id"])["voidable"]
    c = correct(env, h, w["claim_id"], **body_of(claim)).json()                                            # or replace it instead
    assert (c["frequency_code"], c["original_ref"]) == ("7", w["original_ref"])


@pytest.mark.parametrize("state", ["review", "rejected", "accepted", "denied"])
def test_a_claim_the_payer_never_paid_cannot_be_taken_back(env, h, tmp_path, state):
    _, claim = clean_claim(env, h)
    put(env, claim["claim_id"], f"clearinghouse_status = '{state}'")
    assert void(env, h, claim["claim_id"]).status_code == 409
    assert approve(env, h, claim["claim_id"]).status_code == (200 if state == "review" else 409)


def test_a_paid_claim_without_a_payer_number_asks_for_it(env, h, paid):
    _, claim = paid
    put(env, claim["claim_id"], "payer_claim_number = NULL")
    assert void(env, h, claim["claim_id"]).status_code == 422
    assert void(env, h, claim["claim_id"], payer_claim_number="PCN 77").json()["original_ref"] == "PCN 77"


def test_taking_back_a_confirmed_claim_needs_no_new_confirmation(env, h, tmp_path, paid):
    _, claim = paid
    owner_rows(env, "INSERT INTO notes (clinic_id, encounter_id, version, kind, created_by, content) SELECT clinic_id, encounter_id, 99, 'amendment', "
               "provider_id, '{\"text\": \"other codes\", \"billing_codes\": [\"99213\"]}' FROM encounters WHERE encounter_id = %s RETURNING 1", claim["encounter_id"])
    v = void(env, h, claim["claim_id"]).json()
    assert approve(env, h, v["claim_id"]).status_code == 200
