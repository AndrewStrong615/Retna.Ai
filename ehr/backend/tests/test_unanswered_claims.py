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


def listed(env, h, cid, query=""):
    return next((r for r in env["client"].get("/claims" + query, headers=h["biller"]).json() if r["claim_id"] == cid), None)


def wait(env, who, cid, **body):
    return env["client"].post(f"/claims/{cid}/still-waiting", headers=who, json={"note": "in process", "check_on": in_days(14), **body})


def test_an_old_unpaid_claim_stays_listed_behind_200_newer_ones(env, h, tmp_path):
    _, claim = sent_days_ago(env, h, tmp_path, 3)
    cid = claim["claim_id"]
    with psycopg.connect(env["owner"]) as conn:   # 201 newer claims of 201 newer visits, half of them paid
        conn.execute("WITH e AS (INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service) SELECT clinic_id, "
                     "patient_id, provider_id, current_date FROM encounters, generate_series(1, 402) WHERE encounter_id = %s "
                     "RETURNING encounter_id, clinic_id) INSERT INTO billing_claims (clinic_id, encounter_id, cpt_codes, icd10_codes, "
                     "modifiers, total_charges, clearinghouse_status, created_at, posted_at) SELECT clinic_id, encounter_id, '[]', '[]', '[]', "
                     "1, CASE WHEN row_number() OVER () > 201 THEN 'paid' ELSE 'accepted' END, now() + interval '1 day', now() FROM e",
                     (claim["encounter_id"],))
    try:
        rows = env["client"].get("/claims", headers=h["biller"]).json()
        assert cid in {r["claim_id"] for r in rows}
        assert sum(r["clearinghouse_status"] == "paid" for r in rows) == 200          # only finished ones are cut off
        assert listed(env, h, cid)["overdue"] is False and listed(env, h, cid, "?attention=true") is None
    finally:
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("DELETE FROM billing_claims WHERE created_at > now()")


def test_what_needs_a_person(env, h, tmp_path):
    for to in ("rejected", "error", "paid"):
        _, claim = clean_claim(env, h)
        finish(env, h, claim, tmp_path, to=to)
        assert bool(listed(env, h, claim["claim_id"], "?attention=true")) is (to != "paid"), to


def test_no_answer_for_30_days_then_the_biller_waits_on(env, h, tmp_path):
    for days, late in ((29, False), (30, True)):
        _, claim = sent_days_ago(env, h, tmp_path, days)
        cid = claim["claim_id"]
        assert listed(env, h, cid)["overdue"] is late and bool(listed(env, h, cid, "?attention=true")) is late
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
    owner_rows(env, "UPDATE billing_claims SET check_on = current_date WHERE claim_id = %s RETURNING 1", cid)
    assert listed(env, h, cid)["overdue"] is True                                   # it comes back on the day
    assert env["client"].post(f"/claims/{cid}/remit", headers=h["biller"]).status_code == 200   # and a late payment still posts
    assert listed(env, h, cid)["overdue"] is False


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
    assert listed(env, h, claim["claim_id"], "?attention=true") is None             # replaced: no longer chased
    assert wait(env, h["biller"], claim["claim_id"]).status_code == 409
