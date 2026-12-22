"""A claim stays with the insurer it was sent to (migration 028): the patient's plan may have changed since the visit.
Synthetic patients, stub clearinghouse, real PostgreSQL."""
import psycopg
import pytest

from tests.test_claim_corrections import body_of, correct, finish, send
from tests.test_claim_outbox import claim_row
from tests.test_integrity import clean_claim, h, owner_rows, queue  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_unanswered_claims import remit
from tests.test_void_claims import detail, ref_and_frequency, void


@pytest.fixture
def visit(env, h):
    eid, claim = clean_claim(env, h)
    pid = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    insure(env, h, pid, "PLAN-A", "A1")
    return pid, claim


def insure(env, h, pid, payer, member):
    r = env["client"].patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": payer, "insurance_member_id": member})
    assert r.status_code == 200, r.text


def sent_to(segs):
    return next(s for s in segs if s[:2] == ["NM1", "PR"])[9], next(s for s in segs if s[:2] == ["NM1", "IL"])[9]


def test_a_correction_and_a_take_back_go_to_the_insurer_that_has_the_claim(env, h, tmp_path, visit):
    pid, claim = visit
    old = finish(env, h, claim, tmp_path, to="paid")
    assert (old["payer_id"], old["member_id"]) == ("PLAN-A", "A1")
    insure(env, h, pid, "PLAN-B", "B1")
    d = detail(env, h, claim["claim_id"])
    assert (d["insurer_now"], d["payer_number"]) == ("PLAN-B", old["payer_claim_number"])
    r = correct(env, h, claim["claim_id"], **body_of(claim))
    assert r.status_code == 422 and "PLAN-A" in r.text and "PLAN-B" in r.text                     # a person chooses
    assert correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-C").status_code == 422
    r = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B")
    assert r.status_code == 409 and "take that claim back" in r.text                              # never paid by two insurers
    new = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-A").json()
    segs = send(env, h, new, tmp_path)
    assert (sent_to(segs), ref_and_frequency(segs)) == (("PLAN-A", "A1"), ("7", old["payer_claim_number"]))
    assert remit(env, h, new["claim_id"]).status_code == 200
    v = void(env, h, new["claim_id"]).json()
    segs = send(env, h, v, tmp_path)
    assert sent_to(segs) == ("PLAN-A", "A1") and ref_and_frequency(segs)[0] == "8"
    assert remit(env, h, v["claim_id"]).status_code == 200
    again = correct(env, h, v["claim_id"], **body_of(claim), send_to="PLAN-B")                    # now it may be billed to B
    assert again.status_code == 201, again.text
    segs = send(env, h, again.json(), tmp_path)
    assert (sent_to(segs), ref_and_frequency(segs)) == (("PLAN-B", "B1"), ("1", None))


def test_a_denied_visit_is_billed_to_the_right_insurer_as_a_new_claim(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', denial_code = 'CO-27', paid_amount = 0 WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    a_number = claim_row(env, claim["claim_id"])["payer_claim_number"]
    insure(env, h, pid, "PLAN-B", "B1")
    r = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", payer_claim_number=a_number)
    assert r.status_code == 422 and "another insurer" in r.text
    new = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B").json()
    assert any("goes to PLAN-B" in x for x in new["review_reasons"])
    segs = send(env, h, new, tmp_path)
    assert (sent_to(segs), ref_and_frequency(segs)) == (("PLAN-B", "B1"), ("1", None))
    # a further correction of B's claim never names A's number
    assert detail(env, h, new["claim_id"])["payer_number"] is None
    assert remit(env, h, new["claim_id"]).status_code == 200
    third = correct(env, h, new["claim_id"], **body_of(claim)).json()
    assert (third["payer_id"], third["original_ref"]) == ("PLAN-B", claim_row(env, new["claim_id"])["payer_claim_number"])


def test_a_fixed_member_id_goes_out_with_a_resend_but_another_insurer_is_asked_about(env, h, tmp_path, visit):
    pid, claim = visit
    from app import worker
    from tests.test_integrity import CountingHouse
    from tests.test_claim_corrections import segments
    finish(env, h, claim, tmp_path, to="rejected")
    insure(env, h, pid, " plan-a ", "A2")                                                         # the same insurer, typed differently
    assert env["client"].post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
    from app import clearinghouse
    rejected = clearinghouse.Result("rejected", "R2", "stub", ack_277ca="A7:453")
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path, rejected)) == "rejected"
    row = claim_row(env, claim["claim_id"])
    assert (row["payer_id"], row["member_id"]) == ("PLAN-A", "A2")
    insure(env, h, pid, "PLAN-B", "B1")
    r = env["client"].post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"])
    assert r.status_code == 409 and "choose" in r.text
    new = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-A").json()
    segs = send(env, h, new, tmp_path)
    assert (sent_to(segs), ref_and_frequency(segs)) == (("PLAN-A", "A2"), ("1", None))


def test_an_unsent_claim_follows_the_chart_and_a_sent_one_is_locked(env, h, tmp_path, visit):
    pid, claim = visit
    insure(env, h, pid, "PLAN-B", "B1")
    row = finish(env, h, claim, tmp_path, to="paid")
    assert (row["payer_id"], row["member_id"]) == ("PLAN-B", "B1")
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "UPDATE billing_claims SET payer_id = 'PLAN-A' WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    # no insurer on the chart any more: a correction still goes where the claim is
    insure(env, h, pid, "", "")
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    assert sent_to(send(env, h, new, tmp_path)) == ("PLAN-B", "B1")


def test_a_failed_claim_is_checked_before_another_insurer_gets_it(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="error")
    insure(env, h, pid, "PLAN-B", "B1")
    assert correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B").status_code == 422
    r = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", not_on_file=True)
    assert r.status_code == 201 and (r.json()["payer_id"], r.json()["frequency_code"]) == ("PLAN-B", "1"), r.text
