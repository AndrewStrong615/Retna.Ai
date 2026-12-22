"""Taking back a paid claim that should never have been billed (migration 027): approved like a correction, names the payer's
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
    assert first["voidable"][0]["payer_number"] == first["payer_claim_number"]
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
    assert (done["voidable"], done["payer_number"], done["payer_processed"]) == ([], None, False)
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


def twice_paid(env, h, tmp_path):
    """Never answered, billed again as not on file, and then the payer paid both."""
    eid, a = clean_claim(env, h)
    finish(env, h, a, tmp_path, to="accepted")
    put(env, a["claim_id"], "submitted_at = now() - interval '40 days'")
    b = correct(env, h, a["claim_id"], **body_of(a, not_on_file=True)).json()
    assert b["frequency_code"] == "1"
    send(env, h, b, tmp_path)
    for c in (b, a):
        assert remit(env, h, c["claim_id"]).status_code == 200
        put(env, c["claim_id"], "patient_responsibility = 40") if c is b else None
    return env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"], a, b


def open_titles(env, h, claim):
    return [t["title"] for t in env["client"].get("/tasks", headers=h["biller"]).json() if t["encounter_id"] == claim["encounter_id"]]


def test_only_the_named_payment_is_taken_back(env, h, tmp_path):
    pid, a, b = twice_paid(env, h, tmp_path)
    v = void(env, h, b["claim_id"]).json()
    assert v["original_ref"] == detail(env, h, b["claim_id"])["payer_claim_number"]
    send(env, h, v, tmp_path)
    assert "Late answer to a replaced claim: paid" in open_titles(env, h, a)               # the other payment is still on a list
    assert remit(env, h, v["claim_id"]).status_code == 200
    one = detail(env, h, a["claim_id"])
    now = detail(env, h, v["claim_id"])
    assert now["voidable"][0]["payer_number"] == now["payer_number"] == one["payer_claim_number"] and now["payer_processed"]
    assert [x["claim_id"] for x in account(env, h, pid)["visits"]] == [a["claim_id"]]
    again = correct(env, h, v["claim_id"], **body_of(a)).json()                            # no second original while one is paid
    assert (again["frequency_code"], again["original_ref"]) == ("7", one["payer_claim_number"])
    w = void(env, h, again["claim_id"]).json()
    send(env, h, w, tmp_path)
    assert remit(env, h, w["claim_id"]).status_code == 200
    end = detail(env, h, w["claim_id"])
    assert (end["voidable"], end["payer_number"], end["payer_processed"]) == ([], None, False) and not account(env, h, pid)["visits"]


def test_a_replaced_claim_is_cancelled_with_its_replacement(env, h, tmp_path, paid):
    pid, a = paid
    b = correct(env, h, a["claim_id"], **body_of(a)).json()
    send(env, h, b, tmp_path)
    assert remit(env, h, b["claim_id"]).status_code == 200
    v = void(env, h, b["claim_id"]).json()
    send(env, h, v, tmp_path)
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert detail(env, h, v["claim_id"])["voidable"] == [] and not account(env, h, pid)["visits"]


def test_a_take_back_answered_late(env, h, tmp_path, paid):
    pid, a = paid
    pay(env, h, pid, 40)
    v = void(env, h, a["claim_id"]).json()
    send(env, h, v, tmp_path)
    put(env, v["claim_id"], "submitted_at = now() - interval '40 days'")
    c = correct(env, h, v["claim_id"], **body_of(a, not_on_file=True)).json()
    assert (c["frequency_code"], c["original_ref"]) == ("7", v["original_ref"])
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert {"Late answer to a replaced claim: taken back", "Patient may be due money back"} <= set(open_titles(env, h, a))
    assert approve(env, h, c["claim_id"]).status_code == 409
    d = correct(env, h, c["claim_id"], **body_of(a)).json()                                # not the number that no longer exists
    assert (d["frequency_code"], d["original_ref"]) == ("1", None) and approve(env, h, d["claim_id"]).status_code == 200


def test_a_refused_take_back_is_followed_by_the_paid_claims_number(env, h, tmp_path, paid, monkeypatch):
    from app import clearinghouse
    _, a = paid
    v = void(env, h, a["claim_id"]).json()
    send(env, h, v, tmp_path)
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance(
        "denied", denial_code="CO-29", payer_claim_number="REFUSAL-1", detail="too late"))
    assert remit(env, h, v["claim_id"]).json()["clearinghouse_status"] == "denied"
    assert "Payer refused to take a claim back" in open_titles(env, h, a)
    now = detail(env, h, v["claim_id"])
    assert now["payer_number"] == now["voidable"][0]["payer_number"] == v["original_ref"] != "REFUSAL-1"
    c = correct(env, h, v["claim_id"], **body_of(a)).json()
    assert c["original_ref"] == v["original_ref"] and not [x for x in c["review_reasons"] if "last answer" in x]


def test_the_first_claim_is_cancelled_through_a_number_typed_in(env, h, tmp_path, paid):
    """A paid; B, which replaced it, failed on the way and its number was typed in; C replaced B, was paid and is taken back."""
    pid, a = paid
    b = correct(env, h, a["claim_id"], **body_of(a)).json()
    put(env, b["claim_id"], "clearinghouse_status = 'error', last_attempt_at = now()")
    c = correct(env, h, b["claim_id"], **body_of(a, payer_claim_number="B-1")).json()
    assert c["original_ref"] == "B-1"
    send(env, h, c, tmp_path)
    assert remit(env, h, c["claim_id"]).status_code == 200
    v = void(env, h, c["claim_id"]).json()
    send(env, h, v, tmp_path)
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert detail(env, h, v["claim_id"])["voidable"] == [] and not account(env, h, pid)["visits"]
    assert correct(env, h, v["claim_id"], **body_of(a)).json()["frequency_code"] == "1"


def test_a_payment_that_crosses_a_take_back_is_named_by_its_own_number(env, h, tmp_path, paid):
    _, a = paid
    b = correct(env, h, a["claim_id"], **body_of(a)).json()
    send(env, h, b, tmp_path)
    put(env, b["claim_id"], "submitted_at = now() - interval '40 days'")
    c = correct(env, h, b["claim_id"], **body_of(a, not_on_file=True)).json()
    v = void(env, h, c["claim_id"]).json()
    assert remit(env, h, b["claim_id"]).status_code == 200
    assert approve(env, h, v["claim_id"]).status_code == 409
    assert detail(env, h, v["claim_id"])["payer_number"] == detail(env, h, b["claim_id"])["payer_claim_number"]


def test_a_second_payment_without_a_number_still_stands(env, h, tmp_path, monkeypatch):
    from app import clearinghouse
    real = clearinghouse.StubClearinghouse.remit
    def remittance(self, c):   # the late answer (to a replaced claim) comes without the payer's number
        r = real(self, c)
        r.payer_claim_number = None if c["superseded_at"] else r.payer_claim_number
        return r
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", remittance)
    pid, a, b = twice_paid(env, h, tmp_path)
    v = void(env, h, b["claim_id"]).json()
    send(env, h, v, tmp_path)
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert detail(env, h, v["claim_id"])["voidable"] == [{"payer_id": "DEMO1", "payer_number": None, "paid_amount": detail(env, h, a["claim_id"])["paid_amount"]}]


def test_a_late_refusal_says_the_payment_stands(env, h, tmp_path, paid, monkeypatch):
    from app import clearinghouse
    _, a = paid
    v = void(env, h, a["claim_id"]).json()
    send(env, h, v, tmp_path)
    put(env, v["claim_id"], "submitted_at = now() - interval '40 days'")
    c = correct(env, h, v["claim_id"], **body_of(a, not_on_file=True)).json()
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("denied", payer_claim_number="REFUSAL-1"))
    assert remit(env, h, v["claim_id"]).status_code == 200
    [t] = [t for t in env["client"].get("/tasks", headers=h["biller"]).json() if t["encounter_id"] == a["encounter_id"] and t["title"].startswith("Late answer")]
    assert v["original_ref"] in t["detail"] and "REFUSAL-1" not in t["detail"]
    assert detail(env, h, c["claim_id"])["payer_number"] == v["original_ref"]
