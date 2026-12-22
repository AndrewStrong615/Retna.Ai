"""A claim stays with the insurer it was sent to (migration 028): the patient's plan may have changed since the visit.
Synthetic patients, stub clearinghouse, real PostgreSQL."""
import psycopg
import pytest

from app import clearinghouse, worker
from tests.test_claim_corrections import body_of, correct, finish, segments, send
from tests.test_claim_outbox import claim_row
from tests.test_integrity import CountingHouse, clean_claim, h, owner_rows, queue  # noqa: F401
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


def deny(env, cid):
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', denial_code = 'CO-27', paid_amount = 0 WHERE claim_id = %s RETURNING 1", cid)


def late(env, cid):
    owner_rows(env, "UPDATE billing_claims SET submitted_at = now() - interval '40 days' WHERE claim_id = %s RETURNING 1", cid)


def sent_to(segs):
    return next(s for s in segs if s[:2] == ["NM1", "PR"])[9], next(s for s in segs if s[:2] == ["NM1", "IL"])[9]


def test_a_correction_and_a_take_back_go_to_the_insurer_that_has_the_claim(env, h, tmp_path, visit):
    pid, claim = visit
    old = finish(env, h, claim, tmp_path, to="paid")
    assert (old["payer_id"], old["member_id"]) == ("PLAN-A", "A1")
    insure(env, h, pid, "PLAN-B", "B1")
    d = detail(env, h, claim["claim_id"])
    assert (d["insurer_changed"], d["payer_number"]) == (True, old["payer_claim_number"])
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
    deny(env, claim["claim_id"])
    a_number = claim_row(env, claim["claim_id"])["payer_claim_number"]
    insure(env, h, pid, "PLAN-B", "B1")
    r = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", payer_claim_number=a_number)
    assert r.status_code == 422 and "not from PLAN-B" in r.text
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
    finish(env, h, claim, tmp_path, to="rejected")
    insure(env, h, pid, " plan-a ", "A2")                                                         # the same insurer, typed differently
    assert env["client"].post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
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


def test_a_typed_number_of_the_old_insurer_never_goes_to_the_new_one(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    late(env, claim["claim_id"])
    insure(env, h, pid, "PLAN-B", "B1")
    for typed in ({"payer_claim_number": "A-ICN-77"}, {"payer_claim_number": "A-ICN-77", "not_on_file": True}, {}):
        assert correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", **typed).status_code == 422
    # known only because it was typed in for A
    a2 = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-A", payer_claim_number="A-ICN-77").json()
    assert a2["original_ref"] == "A-ICN-77"
    assert correct(env, h, a2["claim_id"], **body_of(claim), send_to="PLAN-B", payer_claim_number="A-ICN-77").status_code == 422
    # A holds the first claim and has not decided it: billing B as well is a question, also through the unsent correction
    r = correct(env, h, a2["claim_id"], **body_of(claim), send_to="PLAN-B")
    assert r.status_code == 422 and "PLAN-A got a claim" in r.text
    b = correct(env, h, a2["claim_id"], **body_of(claim), send_to="PLAN-B", not_on_file=True).json()
    assert (b["payer_id"], b["frequency_code"], b["original_ref"]) == ("PLAN-B", "1", None)
    # B's claim is not sent yet: A's number is still refused, and not offered
    assert detail(env, h, b["claim_id"])["payer_number"] is None
    assert correct(env, h, b["claim_id"], **body_of(claim), payer_claim_number="A-ICN-77").status_code == 422


def test_each_insurer_is_described_and_a_wrong_move_can_be_undone(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    deny(env, claim["claim_id"])
    a_number = claim_row(env, claim["claim_id"])["payer_claim_number"]
    insure(env, h, pid, "PLAN-B", "B1")
    b = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", prior_auth_number="PA-A").json()
    assert any("PA-A is from PLAN-B" in x for x in b["review_reasons"])
    d = detail(env, h, b["claim_id"])
    assert (d["payer_processed"], d["payer_number"], d["insurer_changed"]) == (False, None, False)       # A's denial says nothing about B
    assert {(i["payer_id"], i["member_id"], i["number"], i["processed"]) for i in d["insurers"]} == \
        {("PLAN-A", "A1", a_number, True), ("PLAN-B", "B1", None, False)}
    assert correct(env, h, b["claim_id"], **body_of(claim), send_to="PLAN-X").status_code == 422          # never silently ignored
    assert correct(env, h, b["claim_id"], **body_of(claim), send_to="PLAN-B", member_id="B9").status_code == 422   # that one is on the chart
    back = correct(env, h, b["claim_id"], **body_of(claim), send_to="PLAN-A", member_id="A7").json()
    segs = send(env, h, back, tmp_path)
    assert (sent_to(segs), ref_and_frequency(segs)) == (("PLAN-A", "A7"), ("7", a_number))


def test_when_both_insurers_paid_the_biller_says_whose_payment_goes_back(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    late(env, claim["claim_id"])
    insure(env, h, pid, "PLAN-B", "B1")
    b = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", not_on_file=True).json()
    send(env, h, b, tmp_path)
    assert remit(env, h, b["claim_id"]).status_code == remit(env, h, claim["claim_id"]).status_code == 200
    assert [v["payer_id"] for v in detail(env, h, b["claim_id"])["voidable"]] == ["PLAN-A", "PLAN-B"]
    assert void(env, h, b["claim_id"]).status_code == void(env, h, b["claim_id"], insurer="PLAN-X").status_code == 422
    v = void(env, h, b["claim_id"], insurer="PLAN-A").json()
    segs = send(env, h, v, tmp_path)
    assert (sent_to(segs), ref_and_frequency(segs)) == (("PLAN-A", "A1"), ("8", claim_row(env, claim["claim_id"])["payer_claim_number"]))
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert [x["payer_id"] for x in detail(env, h, v["claim_id"])["voidable"]] == ["PLAN-B"]                # B's payment stands


def test_a_sending_that_never_arrived_does_not_fix_the_insurer(env, h, tmp_path, visit, monkeypatch):
    class Down:
        def submit(self, *a):
            raise clearinghouse.NotSent("connection refused")

    pid, claim = visit
    cid = claim["claim_id"]
    assert worker.process(claim["clinic_id"], cid, Down()) == "pending" and claim_row(env, cid)["payer_id"] is None
    owner_rows(env, "UPDATE billing_claims SET next_attempt_at = now() WHERE claim_id = %s RETURNING 1", cid)
    monkeypatch.setattr(worker, "MAX_ATTEMPTS", 2)
    assert worker.process(claim["clinic_id"], cid, Down()) == "error" and claim_row(env, cid)["payer_id"] is None
    insure(env, h, pid, "PLAN-B", "B1")
    assert env["client"].post(f"/claims/{cid}/resubmit", headers=h["biller"]).status_code == 200
    assert worker.process(claim["clinic_id"], cid, CountingHouse(tmp_path)) == "accepted"
    assert sent_to(segments(tmp_path, cid)) == ("PLAN-B", "B1")


def test_a_claim_from_before_the_insurer_was_recorded_is_flagged(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    with psycopg.connect(env["owner"]) as c:
        c.execute("ALTER TABLE billing_claims DISABLE TRIGGER claim_payer_fixed")
        c.execute("UPDATE billing_claims SET payer_id = NULL, member_id = NULL WHERE claim_id = %s", (claim["claim_id"],))
        c.execute("ALTER TABLE billing_claims ENABLE TRIGGER claim_payer_fixed")
    insure(env, h, pid, "PLAN-B", "B1")
    r = correct(env, h, claim["claim_id"], **body_of(claim))
    assert any("before insurers were recorded" in x for x in r.json()["review_reasons"]), r.text
    v = void(env, h, r.json()["claim_id"])
    assert any("before insurers were recorded" in x for x in v.json()["review_reasons"]), v.text


def test_a_take_back_names_the_member_the_claim_was_paid_under(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    insure(env, h, pid, "PLAN-A", "A2")
    assert sent_to(send(env, h, void(env, h, claim["claim_id"]).json(), tmp_path)) == ("PLAN-A", "A1")


def test_a_chart_changed_after_the_correction_is_asked_about_before_sending(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    deny(env, claim["claim_id"])
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    insure(env, h, pid, "PLAN-B", "B1")
    approve = lambda c: env["client"].post(f"/claims/{c['claim_id']}/approve", headers=h["biller"])
    r = approve(new)
    assert r.status_code == 409 and "PLAN-B" in r.text
    chosen = correct(env, h, new["claim_id"], **body_of(claim), send_to="PLAN-A").json()
    assert approve(chosen).status_code == 200                     # they saw both and chose
    # and an unchanged resend of it does not ask again
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'rejected' WHERE claim_id = %s RETURNING 1", chosen["claim_id"])
    assert env["client"].post(f"/claims/{chosen['claim_id']}/resubmit", headers=h["biller"]).status_code == 200


def test_going_back_to_an_insurer_whose_number_was_never_recorded(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    deny(env, claim["claim_id"])
    owner_rows(env, "UPDATE billing_claims SET payer_claim_number = NULL WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    insure(env, h, pid, "PLAN-B", "B1")
    b = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B").json()
    assert correct(env, h, b["claim_id"], **body_of(claim), send_to="PLAN-A").status_code == 422      # the number is needed
    a = correct(env, h, b["claim_id"], **body_of(claim), send_to="PLAN-A", payer_claim_number="ICN-A").json()
    assert (a["payer_id"], a["frequency_code"], a["original_ref"]) == ("PLAN-A", "7", "ICN-A")


def test_a_take_back_that_failed_is_resent_after_a_plan_change(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    insure(env, h, pid, "PLAN-B", "B1")
    v = void(env, h, claim["claim_id"]).json()
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'error' WHERE claim_id = %s RETURNING 1", v["claim_id"])
    assert env["client"].post(f"/claims/{v['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
    assert worker.process(claim["clinic_id"], v["claim_id"], CountingHouse(tmp_path)) == "accepted"
    assert sent_to(segments(tmp_path, v["claim_id"])) == ("PLAN-A", "A1")


def forget_insurer(env, cid):
    """As if it was sent before migration 028."""
    with psycopg.connect(env["owner"]) as c:
        c.execute("ALTER TABLE billing_claims DISABLE TRIGGER claim_payer_fixed")
        c.execute("ALTER TABLE billing_claims DISABLE TRIGGER claim_content_fixed")
        c.execute("UPDATE billing_claims SET payer_id = NULL, member_id = NULL WHERE claim_id = %s", (cid,))
        c.execute("ALTER TABLE billing_claims ENABLE TRIGGER claim_payer_fixed")
        c.execute("ALTER TABLE billing_claims ENABLE TRIGGER claim_content_fixed")


def test_an_old_claim_belongs_to_the_insurer_its_replacement_went_to(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    forget_insurer(env, claim["claim_id"])
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    assert [v["payer_id"] for v in detail(env, h, new["claim_id"])["voidable"]] == ["PLAN-A"]      # one insurer, one payment


def test_an_old_claim_rejected_by_the_wrong_insurer_can_still_go_back(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    number = claim_row(env, claim["claim_id"])["payer_claim_number"]
    forget_insurer(env, claim["claim_id"])
    insure(env, h, pid, "PLAN-B", "B1")
    wrong = correct(env, h, claim["claim_id"], **body_of(claim)).json()      # known limit: follows the chart, with a warning
    send(env, h, wrong, tmp_path)
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'rejected' WHERE claim_id = %s RETURNING 1", wrong["claim_id"])
    insure(env, h, pid, "PLAN-A", "A1")
    back = correct(env, h, wrong["claim_id"], **body_of(claim), send_to="PLAN-A").json()
    assert (back["payer_id"], back["frequency_code"], back["original_ref"]) == ("PLAN-A", "7", number)


def test_every_insurer_that_may_still_pay_is_named(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    late(env, claim["claim_id"])
    insure(env, h, pid, "PLAN-B", "B1")
    b = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", not_on_file=True).json()
    send(env, h, b, tmp_path)
    late(env, b["claim_id"])
    insure(env, h, pid, "PLAN-C", "C1")
    assert next(i for i in detail(env, h, b["claim_id"])["insurers"] if i["payer_id"] == "PLAN-C")["open_elsewhere"] == "PLAN-A and PLAN-B"


def test_two_payments_without_numbers_only_one_is_taken_back(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    late(env, claim["claim_id"])
    insure(env, h, pid, "PLAN-B", "B1")
    b = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", not_on_file=True).json()
    send(env, h, b, tmp_path)
    remit(env, h, b["claim_id"]), remit(env, h, claim["claim_id"])
    with psycopg.connect(env["owner"]) as c:
        c.execute("ALTER TABLE billing_claims DISABLE TRIGGER claim_content_fixed")
        c.execute("UPDATE billing_claims SET payer_claim_number = NULL WHERE encounter_id = %s", (claim["encounter_id"],))
        c.execute("ALTER TABLE billing_claims ENABLE TRIGGER claim_content_fixed")
    v = void(env, h, b["claim_id"], insurer="PLAN-A", payer_claim_number="ICN-A").json()
    send(env, h, v, tmp_path)
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert [x["payer_id"] for x in detail(env, h, v["claim_id"])["voidable"]] == ["PLAN-B"]


def test_a_late_denial_by_the_old_insurer_does_not_stop_the_new_ones_claim(env, h, tmp_path, visit):
    pid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    late(env, claim["claim_id"])
    insure(env, h, pid, "PLAN-B", "B1")
    b = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-B", not_on_file=True).json()
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', denial_code = 'CO-27', paid_amount = 0, payer_claim_number = 'A9', "
                    "posted_at = clock_timestamp() WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    assert sent_to(send(env, h, b, tmp_path)) == ("PLAN-B", "B1")
