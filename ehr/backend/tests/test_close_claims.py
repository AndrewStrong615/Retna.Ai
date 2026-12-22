"""Ending a claim that will not be paid (migration 022): off the work lists with a reason, never sent again, history kept,
and a correction bills it again. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import psycopg
import pytest

from app import worker
from tests.test_claim_corrections import CountingHouse, approve, body_of, correct, finish, send
from tests.test_claim_outbox import claim_row
from tests.test_integrity import clean_claim, h, owner_rows, queue  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_unanswered_claims import count, in_days, listed, put, remit, sent_days_ago, wait


def close(env, who, cid, reason="denial is right"):
    return env["client"].post(f"/claims/{cid}/close", headers=who, json={"reason": reason})


@pytest.mark.parametrize("state", ["review", "rejected", "error", "denied", "late"])
def test_a_closed_claim_leaves_the_work_lists_and_is_never_sent(env, h, tmp_path, state):
    c = env["client"]
    eid, claim = sent_days_ago(env, h, tmp_path, 40)
    cid = claim["claim_id"]
    if state != "late":
        put(env, cid, f"clearinghouse_status = '{state}'")
    owner_rows(env, "INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role) SELECT clinic_id, patient_id, encounter_id, "
                    "'claim-rejected', 'Claim denied', 'biller' FROM encounters WHERE encounter_id = %s RETURNING 1", eid)
    before = count(env, h)
    assert close(env, h["biller"], cid, "  ").status_code == 422
    assert close(env, login(c, "biller@other.example"), cid).status_code == 409
    assert close(env, h["biller"], cid).status_code == 200
    row = listed(env, h, cid)
    assert count(env, h) == before - 1 and not row["attention"] and not row["overdue"] and row["closed_reason"] == "denial is right"
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND status = 'open' AND role = 'biller'", eid)
    for again in (close(env, h["biller"], cid), approve(env, h, cid), wait(env, h["biller"], cid, check_on=in_days(5)),
                  c.post(f"/claims/{cid}/resubmit", headers=h["biller"])):
        assert again.status_code == 409
    for change in ("clearinghouse_status = 'pending'", "closed_at = NULL, closed_by = NULL, closed_reason = NULL", "closed_reason = 'other'"):
        with pytest.raises(psycopg.errors.CheckViolation):
            put(env, cid, change)
    v = c.get(f"/claims/{cid}", headers=h["biller"]).json()["versions"][-1]
    assert v["closed_by_name"] and v["closed_at"] and v["clearinghouse_status"] == claim_row(env, cid)["clearinghouse_status"]
    # closed by mistake: a correction bills it again
    new = correct(env, h, cid, **body_of(claim, payer_claim_number="PCN-9"))
    assert new.status_code == 201 and new.json()["closed_at"] is None, new.text
    send(env, h, new.json(), tmp_path)


@pytest.mark.parametrize("to", ["accepted", "paid"])
def test_a_claim_with_the_payer_or_paid_cannot_be_closed(env, h, tmp_path, to):
    _, claim = clean_claim(env, h)
    finish(env, h, claim, tmp_path, to=to)
    assert close(env, h["biller"], claim["claim_id"]).status_code == 409
    with pytest.raises(psycopg.errors.CheckViolation):
        put(env, claim["claim_id"], "closed_at = now(), closed_by = (SELECT user_id FROM users LIMIT 1), closed_reason = 'x y'")


def test_a_correction_no_longer_needed_is_closed_once_the_first_claim_is_paid(env, h, tmp_path):
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    assert remit(env, h, claim["claim_id"]).status_code == 200
    assert close(env, h["biller"], b["claim_id"], "the first claim was paid").status_code == 200
    assert not listed(env, h, b["claim_id"])["attention"]
    assert worker.process(b["clinic_id"], b["claim_id"], CountingHouse(tmp_path)) is None


@pytest.mark.parametrize("state", ["accepted", "error"])
def test_a_late_payment_of_a_closed_claim_is_still_posted(env, h, tmp_path, state):
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    cid = claim["claim_id"]
    put(env, cid, f"clearinghouse_status = '{state}'")
    assert close(env, h["biller"], cid, "too old to pursue").status_code == 200
    r = remit(env, h, cid)
    assert r.status_code == 200 and listed(env, h, cid)["clearinghouse_status"] == "paid"


def test_a_resent_failed_replacement_stopped_by_a_late_answer_still_asks_whether_it_arrived(env, h, tmp_path):
    c = env["client"]
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    assert approve(env, h, b["claim_id"]).status_code == 200
    assert worker.process(b["clinic_id"], b["claim_id"], CountingHouse(tmp_path, fail=True)) == "error"
    assert c.post(f"/claims/{b['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
    assert remit(env, h, claim["claim_id"]).status_code == 200
    assert worker.process(b["clinic_id"], b["claim_id"], CountingHouse(tmp_path)) == "error"
    assert "check the clearinghouse first" in correct(env, h, b["claim_id"], **body_of(claim)).text


def test_the_warning_about_an_older_payer_number_stays_on_the_next_correction(env, h, tmp_path):
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    remit(env, h, claim["claim_id"])
    for _ in range(2):
        b = correct(env, h, b["claim_id"], **body_of(claim, payer_claim_number="OLD-1")).json()
        assert any("last answer has the number" in r for r in b["review_reasons"])
