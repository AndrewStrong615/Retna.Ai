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


def biller_tasks(env, eid):
    return owner_rows(env, "SELECT title, due_on::text, detail FROM tasks WHERE encounter_id = %s AND status = 'open' AND role = 'biller' ORDER BY title", eid)


def test_closing_a_correction_keeps_the_unanswered_first_claim_in_sight(env, h, tmp_path):
    """The payer turns out to have the first claim: closing its replacement must not hide that nobody answered it yet."""
    eid, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    assert close(env, h["biller"], b["claim_id"], "payer has the first one, in process").status_code == 200
    [t] = biller_tasks(env, eid)
    assert (t["title"], t["due_on"]) == ("Ask the payer about the earlier claim", in_days(14)) and "in process" in t["detail"]
    assert remit(env, h, claim["claim_id"]).status_code == 200                       # its answer ends that task
    assert [t["title"] for t in biller_tasks(env, eid)] == ["Late answer to a replaced claim: paid"]


@pytest.mark.parametrize("first, second, asks", [
    ("clearinghouse_status = 'error'", "clearinghouse_status = 'review'", True),                               # may have arrived
    ("clearinghouse_status = 'error', last_attempt_at = NULL, submitted_at = NULL", "clearinghouse_status = 'review'", False),      # never left
    ("clearinghouse_status = 'accepted', last_attempt_at = NULL", "clearinghouse_status = 'review'", True),    # sent before 008
    ("clearinghouse_status = 'accepted'", "clearinghouse_status = 'denied', posted_at = now()", True)])        # denied as a duplicate
def test_the_biller_is_sent_to_the_payer_only_when_an_answer_is_missing(env, h, tmp_path, first, second, asks):
    eid, claim = sent_days_ago(env, h, tmp_path, 40)
    put(env, claim["claim_id"], first)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    put(env, b["claim_id"], second)
    assert close(env, h["biller"], b["claim_id"]).status_code == 200
    assert bool(biller_tasks(env, eid)) is asks


def test_the_task_to_ask_the_payer_stays_until_every_earlier_claim_is_answered(env, h, tmp_path):
    eid, a = sent_days_ago(env, h, tmp_path, 80)
    b = correct(env, h, a["claim_id"], **body_of(a, not_on_file=True)).json()
    send(env, h, b, tmp_path)
    put(env, b["claim_id"], "submitted_at = now() - interval '40 days'")
    last = correct(env, h, b["claim_id"], **body_of(a, not_on_file=True)).json()
    assert close(env, h["biller"], last["claim_id"]).status_code == 200
    asks = lambda: [t for t in biller_tasks(env, eid) if t["title"].startswith("Ask the payer")]
    assert remit(env, h, a["claim_id"]).status_code == 200 and len(asks()) == 1
    assert remit(env, h, b["claim_id"]).status_code == 200 and not asks()


@pytest.mark.parametrize("state, keeps", [("sent", True), ("maybe sent", True), ("never sent", False)])
def test_closing_a_sent_replacement_keeps_the_paid_twice_warning(env, h, tmp_path, state, keeps):
    eid, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    if state != "never sent":
        assert approve(env, h, b["claim_id"]).status_code == 200
        worker.process(b["clinic_id"], b["claim_id"], CountingHouse(tmp_path, fail=state == "maybe sent"))
    assert remit(env, h, claim["claim_id"]).status_code == 200
    if state == "sent":
        put(env, b["claim_id"], "submitted_at = now() - interval '40 days'")
    assert close(env, h["biller"], b["claim_id"]).status_code == 200
    assert [t["title"] for t in biller_tasks(env, eid)] == ["Late answer to a replaced claim: paid"] * keeps


def test_a_closed_claim_stays_listed_behind_200_newer_paid_ones(env, h, tmp_path):
    """The Claims page is the only place to undo a mistaken close or to post a late payment."""
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    assert close(env, h["biller"], claim["claim_id"]).status_code == 200
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("WITH e AS (INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service) SELECT clinic_id, patient_id, "
                     "provider_id, current_date FROM encounters, generate_series(1, 201) WHERE encounter_id = %s RETURNING encounter_id, clinic_id) "
                     "INSERT INTO billing_claims (clinic_id, encounter_id, cpt_codes, icd10_codes, modifiers, total_charges, clearinghouse_status, "
                     "created_at, posted_at) SELECT clinic_id, encounter_id, '[]', '[]', '[]', 1, 'paid', now() + interval '1 day', "
                     "now() + interval '1 day' FROM e", (claim["encounter_id"],))
    try:
        assert listed(env, h, claim["claim_id"])
    finally:
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("DELETE FROM billing_claims WHERE created_at > now()")


def test_a_late_denial_of_a_closed_claim_is_recorded_and_tells_the_biller(env, h, tmp_path):
    eid, claim = clean_claim(env, h)
    finish(env, h, claim, tmp_path, to="accepted")
    put(env, claim["claim_id"], "submitted_at = now() - interval '40 days'")
    close(env, h["biller"], claim["claim_id"])
    from app import clearinghouse
    denied = clearinghouse.Remittance("denied", 0, 0, 0, "CO-29", "PCN-7", "too late")
    with pytest.MonkeyPatch.context() as m:
        m.setattr(clearinghouse, "get", lambda: type("H", (), {"remit": lambda self, c: denied})())
        assert remit(env, h, claim["claim_id"]).json()["clearinghouse_status"] == "denied"
    assert [t["title"] for t in biller_tasks(env, eid)] == ["Claim denied CO-29"]


def test_a_claim_decided_and_resent_before_017_is_not_sent_as_an_original(env, h, tmp_path):
    eid, claim = clean_claim(env, h)
    put(env, claim["claim_id"], "paid_amount = 0, clearinghouse_status = 'pending', next_attempt_at = now()")
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "review"
    assert not (tmp_path / f"{claim['claim_id']}.837").exists()
    assert "Claim not sent: correct or close it" in [t["title"] for t in biller_tasks(env, eid)]
