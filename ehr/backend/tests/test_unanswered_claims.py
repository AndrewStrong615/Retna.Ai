"""Claims nobody may lose (migration 020): every unpaid claim stays listed however old it is, and one the payer does not
answer comes back to the biller, who waits on, or replaces it. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import datetime as dt

import psycopg
import pytest

from tests.test_claim_corrections import body_of, correct, finish, send
from tests.test_claim_outbox import claim_row
from tests.test_integrity import clean_claim, h, owner_rows, queue  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401


def in_days(n):
    return str(dt.date.today() + dt.timedelta(days=n))


def sent_days_ago(env, h, tmp_path, days):
    eid, claim = clean_claim(env, h)
    finish(env, h, claim, tmp_path, to="accepted")
    owner_rows(env, "UPDATE billing_claims SET submitted_at = now() - make_interval(days => %s) WHERE claim_id = %s RETURNING 1",
               days, claim["claim_id"])
    return eid, claim


def listed(env, h, cid):
    return next((r for r in env["client"].get("/claims", headers=h["biller"]).json() if r["claim_id"] == cid), None)


def count(env, h):
    return env["client"].get("/claims/count", headers=h["biller"]).json()["attention"]


def put(env, cid, change):
    return owner_rows(env, f"UPDATE billing_claims SET {change} WHERE claim_id = %s RETURNING 1", cid)


def remit(env, h, cid):
    return env["client"].post(f"/claims/{cid}/remit", headers=h["biller"])


def wait(env, who, cid, **body):
    return env["client"].post(f"/claims/{cid}/still-waiting", headers=who, json={"note": "in process", "check_on": in_days(14), **body})


def test_old_unpaid_claims_stay_listed_behind_200_newer_ones(env, h, tmp_path):
    old = {}
    for to in ("accepted", "rejected", "error", "denied", "review"):
        _, claim = clean_claim(env, h)
        finish(env, h, claim, tmp_path, to="accepted" if to in ("denied", "review") else to)
        put(env, claim["claim_id"], f"created_at = now() - interval '300 days', clearinghouse_status = '{to}'")
        old[to] = claim["claim_id"]
    with psycopg.connect(env["owner"]) as conn:   # 201 unpaid and 201 paid claims, all newer, the paid ones posted one a minute
        conn.execute("WITH e AS (INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service) SELECT clinic_id, "
                     "patient_id, provider_id, current_date FROM encounters, generate_series(1, 402) WHERE encounter_id = %s "
                     "RETURNING encounter_id, clinic_id), n AS (SELECT *, row_number() OVER () AS i FROM e) INSERT INTO billing_claims "
                     "(clinic_id, encounter_id, cpt_codes, icd10_codes, modifiers, total_charges, clearinghouse_status, created_at, "
                     "posted_at) SELECT clinic_id, encounter_id, '[]', '[]', '[]', i, CASE WHEN i > 201 THEN 'paid' ELSE 'accepted' END, "
                     "now() + interval '1 day', now() + make_interval(mins => i::int) FROM n", (claim["encounter_id"],))
    try:
        rows = env["client"].get("/claims", headers=h["biller"]).json()
        assert set(old.values()) <= {r["claim_id"] for r in rows}
        paid = {int(float(r["total_charges"])) for r in rows if r["clearinghouse_status"] == "paid"}
        assert paid == set(range(203, 403))                                          # only paid ones are cut off, the oldest
    finally:
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("DELETE FROM billing_claims WHERE created_at > now()")


@pytest.mark.parametrize("change, needs", [
    ("clearinghouse_status = 'review'", True), ("clearinghouse_status = 'rejected'", True), ("clearinghouse_status = 'error'", True),
    ("clearinghouse_status = 'denied'", True), ("clearinghouse_status = 'paid'", False), ("clearinghouse_status = 'accepted'", False),
    ("submitted_at = now() - interval '29 days'", False), ("submitted_at = now() - interval '30 days'", True),
    ("clearinghouse_status = 'submitted', submitted_at = now() - interval '30 days'", True),
    ("clearinghouse_status = 'queued', next_attempt_at = now() - interval '2 hours'", False),
    ("clearinghouse_status = 'queued', next_attempt_at = now() - interval '25 hours'", True)])
def test_which_claims_need_a_person(env, h, tmp_path, change, needs):
    _, claim = clean_claim(env, h)
    finish(env, h, claim, tmp_path, to="accepted")
    before = count(env, h)
    put(env, claim["claim_id"], change)
    row = listed(env, h, claim["claim_id"])
    assert (row["attention"], count(env, h) - before) == (needs, int(needs))
    assert row["stuck"] is ("25 hours" in change) and row["overdue"] is ("30 days" in change)
    put(env, claim["claim_id"], "clearinghouse_status = 'paid'")


def test_no_answer_for_30_days_then_the_biller_waits_on(env, h, tmp_path):
    for days, late in ((29, False), (30, True)):
        _, claim = sent_days_ago(env, h, tmp_path, days)
        cid = claim["claim_id"]
        assert listed(env, h, cid)["overdue"] is late
        if not late:
            assert wait(env, h["biller"], cid).status_code == 409                   # the payer still has time
    for bad in ({"note": "  "}, {"check_on": in_days(0)}, {"check_on": in_days(61)}, {"check_on": None}):
        assert wait(env, h["biller"], cid, **bad).status_code == 422, bad
    assert wait(env, login(env["client"], "biller@other.example"), cid).status_code == 409
    assert listed(env, h, cid)["overdue"] is True                                   # nothing above moved it
    r = wait(env, h["biller"], cid, note="in process,\nref 77")
    assert r.status_code == 200, r.text
    row = listed(env, h, cid)
    assert (row["overdue"], row["check_on"]) == (False, in_days(14)) and row["status_detail"].endswith(": in process, ref 77")
    assert owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'AMEND' AND record_id = %s", cid) == [{"detail": {"check_on": in_days(14)}}]
    put(env, cid, "check_on = current_date")
    assert listed(env, h, cid)["overdue"] is True                                   # it comes back on the day
    assert remit(env, h, cid).status_code == 200                                    # and a late payment still posts
    row = listed(env, h, cid)
    assert row["overdue"] is False and "in process, ref 77\nstub 835" in row["status_detail"]   # what the payer said stays


@pytest.mark.parametrize("answer, frequency", [({"not_on_file": True}, "1"), ({"payer_claim_number": "PCN-5"}, "7")])
def test_an_unanswered_claim_is_replaced_and_its_first_sending_stays_on_file(env, h, tmp_path, answer, frequency):
    eid, claim = sent_days_ago(env, h, tmp_path, 40)
    old = claim_row(env, claim["claim_id"])
    r = correct(env, h, claim["claim_id"], **body_of(claim))
    assert r.status_code == 422 and "ask them first" in r.text                      # a blind resend would be a duplicate
    new = correct(env, h, claim["claim_id"], **body_of(claim, **answer))
    assert new.status_code == 201, new.text
    clm = next(s for s in send(env, h, new.json(), tmp_path) if s[0] == "CLM")
    assert clm[5] == f"11:B:{frequency}"
    kept = claim_row(env, claim["claim_id"])                                        # proof it was filed on time
    assert kept.pop("superseded_at") and {k: v for k, v in old.items() if k != "superseded_at"} == kept
    assert listed(env, h, claim["claim_id"]) is None             # replaced: no longer chased
    assert wait(env, h["biller"], claim["claim_id"]).status_code == 409


def test_a_missing_replacement_still_names_the_claim_the_payer_has(env, h, tmp_path):
    """The payer has A as PCN-5 but never got its replacement B: C must replace A too, not arrive as a second claim."""
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, payer_claim_number="PCN-5")).json()
    send(env, h, b, tmp_path)
    put(env, b["claim_id"], "submitted_at = now() - interval '31 days'")
    assert correct(env, h, b["claim_id"], **body_of(claim, payer_claim_number="PCN-5")).status_code == 422   # nothing new was learned
    third = correct(env, h, b["claim_id"], **body_of(claim, not_on_file=True)).json()
    assert (third["frequency_code"], third["original_ref"]) == ("7", "PCN-5")


def test_a_late_answer_to_a_replaced_claim_is_kept_and_stops_the_duplicate(env, h, tmp_path):
    c = env["client"]
    eid, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    r = remit(env, h, claim["claim_id"])                                             # the payer had it after all
    assert r.status_code == 200 and r.json()["clearinghouse_status"] == "paid" and r.json()["superseded_at"]
    assert remit(env, h, claim["claim_id"]).status_code == 409                       # once
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE billing_claims SET paid_amount = 1 WHERE claim_id = %s", (claim["claim_id"],))   # then frozen again
    r = c.post(f"/claims/{b['claim_id']}/approve", headers=h["biller"])
    assert r.status_code == 409 and "meanwhile decided" in r.text
    assert owner_rows(env, "SELECT title FROM tasks WHERE encounter_id = %s AND status = 'open' AND role = 'biller' AND kind = 'claim-rejected'",
                      eid) == [{"title": "Late answer to a replaced claim: paid"}]
    number = claim_row(env, claim["claim_id"])["payer_claim_number"]
    assert c.get(f"/claims/{b['claim_id']}", headers=h["biller"]).json()["payer_number"] == number   # the form fills it in
    third = correct(env, h, b["claim_id"], **body_of(claim)).json()
    assert (third["frequency_code"], third["original_ref"]) == ("7", number)
    send(env, h, third, tmp_path)


def test_a_late_answer_waits_for_an_approval_and_the_other_way_round(env, h, tmp_path):
    """The approval of the replacement and the late answer to the first claim cannot slip past each other."""
    import threading
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    done = []
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SELECT 1 FROM billing_claims WHERE claim_id = %s FOR UPDATE", (b["claim_id"],))   # as approve holds it
        t = threading.Thread(target=lambda: done.append(remit(env, h, claim["claim_id"]).status_code))
        t.start(); t.join(1)
        assert not done and claim_row(env, claim["claim_id"])["clearinghouse_status"] == "accepted"
    t.join(10)
    assert done == [200]


@pytest.mark.parametrize("state", ["rejected", "error", "pending"])
def test_a_replacement_already_approved_is_not_sent_after_a_late_answer(env, h, tmp_path, state):
    """Resend, and the worker's own sending of a waiting claim, ask the same question as the approval."""
    from app import worker
    from tests.test_claim_corrections import CountingHouse
    c = env["client"]
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    put(env, b["claim_id"], f"clearinghouse_status = '{state}', next_attempt_at = now()")
    assert remit(env, h, claim["claim_id"]).status_code == 200
    if state != "pending":
        assert c.post(f"/claims/{b['claim_id']}/resubmit", headers=h["biller"]).status_code == 409
    else:
        assert worker.process(claim_row(env, b["claim_id"])["clinic_id"], b["claim_id"], CountingHouse(tmp_path)) == "review"
        assert not (tmp_path / f"{b['claim_id']}.837").exists()
    number = claim_row(env, claim["claim_id"])["payer_claim_number"]
    if state == "error":   # the payer's number of the first claim does not answer whether the failed one arrived too
        assert correct(env, h, b["claim_id"], **body_of(claim, payer_claim_number=number)).status_code == 422
    third = correct(env, h, b["claim_id"], **body_of(claim, **({"not_on_file": True} if state == "error" else {}))).json()
    assert (third["frequency_code"], third["original_ref"]) == ("7", number)
    send(env, h, third, tmp_path)


def test_an_older_number_than_the_payers_last_answer_is_pointed_out(env, h, tmp_path):
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    remit(env, h, claim["claim_id"])
    third = correct(env, h, b["claim_id"], **body_of(claim, payer_claim_number="OLD-1")).json()
    assert any("last answer has the number" in r for r in third["review_reasons"])


def test_the_payer_may_answer_before_the_chosen_day(env, h, tmp_path):
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    cid = claim["claim_id"]
    assert wait(env, h["biller"], cid, check_on=in_days(60)).status_code == 200
    row = listed(env, h, cid)
    assert (row["overdue"], row["late"]) == (False, True)
    assert wait(env, h["biller"], cid, check_on=in_days(5)).json()["check_on"] == in_days(5)   # sooner after all
    assert correct(env, h, cid, **body_of(claim, not_on_file=True)).status_code == 201


def test_a_failed_claim_the_payer_had_after_all_is_recorded_once_replaced(env, h, tmp_path):
    _, claim = clean_claim(env, h)
    finish(env, h, claim, tmp_path, to="error")
    assert remit(env, h, claim["claim_id"]).status_code == 409                       # first find out and replace it
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    assert remit(env, h, claim["claim_id"]).status_code == 200
    assert env["client"].post(f"/claims/{b['claim_id']}/approve", headers=h["biller"]).status_code == 409


def test_a_replaced_claim_cannot_be_brought_back_or_its_sending_rewritten(env, h, tmp_path):
    _, claim = sent_days_ago(env, h, tmp_path, 40)
    b = correct(env, h, claim["claim_id"], **body_of(claim, not_on_file=True)).json()
    for change in ("superseded_at = NULL", "submitted_at = now()", "clearinghouse_ref = 'X'"):
        with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE billing_claims SET superseded_at = now() WHERE claim_id = %s", (b["claim_id"],))
            conn.execute(f"UPDATE billing_claims SET clearinghouse_status = 'paid', {change} WHERE claim_id = %s", (claim["claim_id"],))
