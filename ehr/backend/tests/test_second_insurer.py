"""A second insurer, and plans held by somebody else (migration 053): who is asked for the rest, and what the patient owes meanwhile.
Synthetic patients, stub clearinghouse, real PostgreSQL."""
import datetime as dt
import os
import random

import psycopg
import pytest

from app import clearinghouse, worker, x12
from tests.test_claim_corrections import body_of, correct, finish, segments, send
from tests.test_claim_insurer import insure
from tests.test_claim_outbox import claim_row
from tests.test_integrity import CountingHouse, clean_claim, h, owner_rows, queue  # noqa: F401
from tests.test_join_charts import joined, look, register, separate, two
from tests.test_patient_payments import account, listed, pay
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_unanswered_claims import remit
from tests.test_void_claims import void

MOM = {"relation": "child", "first_name": "Ann~a", "last_name": "Hol*der", "dob": "1970-03-04"}
MBI = "1EG4-TE5-MK73"      # the example number from Medicare's own leaflet


def edit(env, h, pid, **fields):
    return env["client"].patch(f"/patients/{pid}", headers=h["frontdesk"], json=fields)


def seconds(env, h, eid):
    return [s for s in env["client"].get("/second-claims", headers=h["biller"]).json() if s["encounter_id"] == eid]


def press(env, h, s, what, **body):
    return env["client"].post(f"/second-claims/{s['second_id']}/{what}", headers=h["biller"], json=body)


def work(claim, s, house):
    return worker.process_second(claim["clinic_id"], s["second_id"], house)


def attention(env, h):
    return env["client"].get("/claims/count", headers=h["biller"]).json()["attention"]


def owes(env, h, pid):
    a = account(env, h, pid)
    return float(a["balance"]), float(a["waiting"])


@pytest.fixture
def visit(env, h):
    """A signed visit of a patient with PLAN-A first and PLAN-B second; A leaves the $40 copay."""
    eid, claim = clean_claim(env, h)
    pid = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    insure(env, h, pid, "PLAN-A", "A1")
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    owner_rows(env, "INSERT INTO eligibility_checks (clinic_id, patient_id, active, copay, checked_at) VALUES (%s, %s, true, 40, now() + interval '1 hour') RETURNING 1", claim["clinic_id"], pid)
    return pid, eid, claim


# ---------- the chart ----------

def test_registration_takes_both_plans_and_who_holds_them(env, h):
    new = {"first_name": "Se", "last_name": "Cond", "dob": "2015-01-02", "insurance_payer_id": "A", "insurance_member_id": "1", "insurance_holder": MOM, "second_payer_id": "B", "second_member_id": "2",
           "second_holder": {**MOM, "relation": "other"}}
    r = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json=new)
    assert r.status_code == 201, r.text
    p = r.json()
    assert (p["insurance_holder"], p["second_payer_id"], p["second_holder"]["relation"]) == (MOM, "B", "other")
    # one press puts the second one first
    swap = {**{f"insurance_{k}": p[f"second_{k}"] for k in ("payer_id", "member_id", "holder")}, **{f"second_{k}": p[f"insurance_{k}"] for k in ("payer_id", "member_id", "holder")}}
    for _ in range(2):                                    # again after a lost answer: the same
        q = edit(env, h, p["patient_id"], **swap).json()
        assert (q["insurance_payer_id"], q["insurance_holder"]["relation"], q["second_payer_id"], q["second_holder"]) == ("B", "other", "A", MOM)
    assert edit(env, h, p["patient_id"], insurance_holder=None).json()["insurance_holder"] is None


@pytest.mark.parametrize("fields, why", [
    ({"insurance_payer_id": None}, "no first one"), ({"second_payer_id": None}, "no payer ID"), ({"second_payer_id": " plan-a ", "second_member_id": "a1"}, "same plan"),
    ({"second_holder": {**MOM, "dob": "2999-01-01"}}, "birthday"), ({"second_holder": {**MOM, "relation": "self"}}, "relation"), ({"second_holder": {"relation": "child"}}, "first_name"),
    ({"insurance_holder": {**MOM, "last_name": " "}}, "last_name")])
def test_plans_that_cannot_be_right_are_refused(env, h, visit, fields, why):
    r = edit(env, h, visit[0], **fields)
    assert r.status_code == 422 and why in r.text
    assert edit(env, h, visit[0], phone="555-0177").status_code == 200


def test_both_parents_with_the_same_insurer(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id="PLAN-A", second_member_id="A2", second_holder=MOM).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert (s["payer_id"], s["member_id"], s["status"]) == ("PLAN-A", "A2", "pending")


# ---------- the claims ----------

def test_one_insurer_goes_out_exactly_as_before(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    segs = segments(tmp_path, claim["claim_id"])
    assert [s for s in segs if s[0] == "SBR"] == [["SBR", "P", "18", "", "", "", "", "", "", "CI"]] and not any(s[0] in ("PAT", "OI", "AMT") for s in segs)
    assert seconds(env, h, eid) == [] and owes(env, h, pid) == (40, 0)


def test_the_second_insurer_gets_what_the_first_one_left(env, h, tmp_path, visit):
    pid, eid, claim = visit
    first = finish(env, h, claim, tmp_path, to="paid")
    other = [s for s in segments(tmp_path, claim["claim_id"]) if s[0] in ("SBR", "OI") or s[:2] == ["NM1", "PR"]]
    assert [x[1] for x in other if x[0] == "SBR"] == ["P", "S"] and [x[3] for x in other if x[0] == "NM1"] == ["PLAN-A", "PLAN-B"]
    [s] = seconds(env, h, eid)
    assert (s["status"], float(s["first_left"])) == ("pending", 40) and owes(env, h, pid) == (0, 40) and listed(env, h, pid) is None
    house = CountingHouse(tmp_path)
    assert [work(claim, s, house), work(claim, s, house)] == ["accepted", None] and len(house.calls) == 1
    segs = segments(tmp_path, s["second_id"])
    assert [x[1] for x in segs if x[0] == "SBR"] == ["S", "P"] and next(x for x in segs if x[0] == "CLM")[1] == s["second_id"][:20].upper()
    assert [x[9] for x in segs if x[:2] == ["NM1", "IL"]] == ["B1", "A1"]
    paid = {x[1]: float(x[2]) for x in segs if x[0] == "AMT"}
    left = {x[1]: float(x[3]) for x in segs if x[0] == "CAS"}
    assert paid == {"D": float(first["paid_amount"]), "EAF": 40} and left == {"CO": float(first["adjustment"]), "PR": 40}
    assert round(paid["D"] + sum(left.values()), 2) == float(claim["total_charges"])                 # the claim balances
    assert ["REF", "F8", first["payer_claim_number"].upper()] in segs and not any(x[:2] == ["REF", "G1"] for x in segs)
    assert owes(env, h, pid) == (0, 40)
    r = press(env, h, s, "remit").json()
    assert (r["status"], float(r["paid_amount"])) == ("paid", 32) and owes(env, h, pid) == (8, 0) and float(listed(env, h, pid)["balance"]) == 8
    assert [press(env, h, s, "remit").status_code, press(env, h, s, "send").status_code, press(env, h, s, "close", reason="no more").status_code] == [409] * 3
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "UPDATE second_claims SET paid_amount = 1 WHERE second_id = %s RETURNING 1", s["second_id"])


def test_a_plan_of_somebody_else_names_them_and_the_patient(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, insurance_holder=MOM, second_holder={**MOM, "relation": "spouse"}).status_code == 200
    row = finish(env, h, claim, tmp_path, to="paid")
    assert row["plan_holder"] == MOM
    segs = segments(tmp_path, claim["claim_id"])
    at = segs.index(["HL", "2", "1", "22", "1"])
    assert segs[at + 1][:3] == ["SBR", "P", ""] and segs[at + 2] == ["NM1", "IL", "1", "HOL DER", "ANN A", "", "", "", "MI", "A1"] and segs[at + 3][:2] == ["NM1", "PR"]
    assert segs[at + 4:at + 6] == [["HL", "3", "2", "23", "0"], ["PAT", "19"]] and segs[at + 6][:3] == ["NM1", "QC", "1"] and segs[at + 7][0] == "DMG"
    [s] = seconds(env, h, eid)
    # the chart changes before the second one goes: nothing leaves with the old name on it
    assert edit(env, h, pid, second_holder=None).status_code == 200
    assert work(claim, s, CountingHouse(tmp_path)) == "review" and owes(env, h, pid) == (0, 40)
    assert press(env, h, s, "send").json()["plan_holder"] is None
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    segs = segments(tmp_path, s["second_id"])
    assert [x[2] for x in segs if x[0] == "SBR"] == ["18", "19"] and not any(x[0] == "PAT" for x in segs)
    # a correction and a take-back name the same holder, whatever the chart says since
    assert edit(env, h, pid, insurance_payer_id="PLAN-C", insurance_member_id="C1", insurance_holder=None).status_code == 200
    new = correct(env, h, claim["claim_id"], **body_of(claim), send_to="PLAN-A").json()
    assert new["plan_holder"] == MOM and ["PAT", "19"] in send(env, h, new, tmp_path)


def test_the_insurance_check_names_the_holder(env, h, visit):
    p = {"first_name": "Kid", "last_name": "One", "dob": dt.date(2015, 1, 2), "clinic_name": "C", "clinic_npi": "1", "insurance_payer_id": "A", "insurance_member_id": "9"}
    segs = [s.split("*") for s in x12.build_270({**p, "insurance_holder": MOM}, 7).split("~")]
    assert ["HL", "3", "2", "22", "1"] in segs and ["HL", "4", "3", "23", "0"] in segs and ["NM1", "03", "1", "ONE", "KID"] in segs and ["DMG", "D8", "19700304"] in segs
    assert ["HL", "3", "2", "22", "0"] in [s.split("*") for s in x12.build_270(p, 7).split("~")]
    assert edit(env, h, visit[0], insurance_holder=MOM).status_code == 200
    assert env["client"].post(f"/patients/{visit[0]}/eligibility", headers=h["frontdesk"]).status_code == 200


def test_what_medicare_forwards_is_never_sent_again(env, h, tmp_path, visit):
    pid, eid, claim = visit
    insure(env, h, pid, "MCARE", MBI)
    finish(env, h, claim, tmp_path, to="paid")
    assert next(s for s in segments(tmp_path, claim["claim_id"]) if s[0] == "SBR")[-1] == "MB"
    [s] = seconds(env, h, eid)
    assert s["status"] == "forwarded" and not s["attention"] and owes(env, h, pid) == (0, 40)
    house = CountingHouse(tmp_path)
    assert work(claim, s, house) is None and not house.calls and str(s["second_id"]) not in {i for i, _ in worker.run_once(house)}
    assert press(env, h, s, "send").status_code == 409
    owner_rows(env, "UPDATE second_claims SET open_since = now() - interval '31 days' WHERE second_id = %s RETURNING 1", s["second_id"])
    n = attention(env, h)
    assert seconds(env, h, eid)[0]["attention"]                                                      # never answered: a person asks, and only then may it be sent
    r = press(env, h, s, "send")
    assert r.status_code == 422 and "PLAN-B" in r.text
    assert press(env, h, s, "send", not_on_file=True).status_code == 200 and attention(env, h) == n - 1
    assert work(claim, s, house) == "accepted"


@pytest.mark.parametrize("member, medicare", [(MBI, True), ("1eg4te5mk73", True), ("1EG4TE5MK7", False), ("1SG4TE5MK73", False), ("A1", False), (None, False)])
def test_a_medicare_number_is_known_by_its_form(member, medicare):
    assert x12.medicare(member) is medicare


def test_a_denial_waits_for_a_person_and_can_be_left_to_the_patient(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_member_id="X9").status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    assert press(env, h, s, "close", reason="no answer").status_code == 409                              # it is with the insurer
    n = attention(env, h)
    r = press(env, h, s, "remit").json()
    assert r["status"] == "denied" and attention(env, h) == n + 1 and owes(env, h, pid) == (0, 40)      # never the patient's by itself
    # the number was wrong: it replaces the denied one
    assert edit(env, h, pid, second_member_id="B9").status_code == 200
    again = press(env, h, s, "send").json()
    assert (again["original_ref"], again["member_id"], "CO-27" in again["status_detail"]) == (r["payer_claim_number"], "B9", True)
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    segs = segments(tmp_path, s["second_id"])
    assert next(x for x in segs if x[0] == "CLM")[5].endswith(":7") and ["REF", "F8", r["payer_claim_number"]] in segs
    owner_rows(env, "UPDATE second_claims SET status = 'rejected', open_since = NULL WHERE second_id = %s RETURNING 1", s["second_id"])
    assert press(env, h, s, "close", reason="not covered").status_code == 200 and owes(env, h, pid) == (40, 0) and listed(env, h, pid)["owed_since"]


def test_a_failed_one_may_have_arrived_and_its_late_answer_counts(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path, fail=True)) == "error" and owes(env, h, pid) == (0, 40)
    r = press(env, h, s, "send")
    assert r.status_code == 422 and "ask them first" in r.text
    assert press(env, h, s, "close", reason="patient asked to pay").status_code == 200 and owes(env, h, pid) == (40, 0)
    assert pay(env, h, pid, 40).status_code == 201
    assert press(env, h, s, "remit").json()["status"] == "paid" and owes(env, h, pid) == (-32, 0)        # money back, seen on Balances


def test_a_dead_worker_and_a_clearinghouse_that_is_down(env, h, tmp_path, visit, monkeypatch):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)

    class Down:
        def submit(self, *_):
            raise clearinghouse.NotSent("503")
    assert work(claim, s, Down()) == "pending" and work(claim, s, Down()) is None                        # waits before the next try
    row = owner_rows(env, "UPDATE second_claims SET next_attempt_at = now(), attempts = %s WHERE second_id = %s RETURNING open_since", worker.MAX_ATTEMPTS - 1, s["second_id"])
    assert row[0]["open_since"] is None and work(claim, s, Down()) == "error"
    assert press(env, h, s, "send").status_code == 200                                                   # it certainly did not arrive: nothing to ask
    owner_rows(env, "UPDATE second_claims SET status = 'submitting', lease_until = now() - interval '1 second' WHERE second_id = %s RETURNING 1", s["second_id"])
    assert dict(worker.run_once(CountingHouse(tmp_path)))[s["second_id"]] == "error"
    assert press(env, h, s, "send").status_code == 422
    log = owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'CLAIM' AND table_name = 'second_claims' AND record_id = %s", s["second_id"])
    assert "lease expired" in [x["detail"].get("failure") for x in log]


def test_a_plan_entered_afterwards_is_one_press(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    second = f"/claims/{claim['claim_id']}/second"
    assert env["client"].post(second, headers=h["biller"]).status_code == 409 and account(env, h, pid)["visits"][0]["could_go_to"] is None
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    assert owes(env, h, pid) == (40, 0) and account(env, h, pid)["visits"][0]["could_go_to"] == "PLAN-B"
    assert env["client"].post(second, headers=h["frontdesk"]).status_code == 403
    assert env["client"].post(second, headers=h["biller"]).status_code == 201 and owes(env, h, pid) == (0, 40)
    assert env["client"].post(second, headers=h["biller"]).status_code == 409
    v = account(env, h, pid)["visits"][0]
    assert (v["second_payer"], v["second_status"], v["could_go_to"]) == ("PLAN-B", "pending", None)


def test_nothing_goes_by_itself_when_the_paying_insurer_left_the_chart(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    assert edit(env, h, pid, insurance_payer_id="PLAN-N", insurance_member_id="N1").status_code == 200     # a new plan since January
    assert remit(env, h, claim["claim_id"]).status_code == 200
    [s] = seconds(env, h, eid)
    assert s["status"] == "review" and "PLAN-A" in s["status_detail"] and s["attention"]


def test_a_swap_after_sending_still_finds_the_other_one(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    assert edit(env, h, pid, insurance_payer_id="PLAN-B", insurance_member_id="B1", second_payer_id="PLAN-A", second_member_id="A1").status_code == 200
    assert remit(env, h, claim["claim_id"]).status_code == 200
    [s] = seconds(env, h, eid)
    assert (s["payer_id"], s["member_id"], s["status"]) == ("PLAN-B", "B1", "pending")
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"


# ---------- the first insurer's claim changes afterwards ----------

def test_while_the_first_claim_is_corrected_the_second_waits_and_then_follows(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [old] = seconds(env, h, eid)
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    house = CountingHouse(tmp_path)
    assert work(claim, old, house) is None and not house.calls and "corrected" in seconds(env, h, eid)[0]["status_detail"]
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    s, was = seconds(env, h, eid)
    assert (s["status"], s["claim_id"], was["status"]) == ("pending", new["claim_id"], "closed") and owes(env, h, pid) == (0, 40)      # the first never went out: nothing to ask


def test_a_corrected_first_claim_after_the_second_paid(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [old] = seconds(env, h, eid)
    work(claim, old, CountingHouse(tmp_path))
    number = press(env, h, old, "remit").json()["payer_claim_number"]
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    s = next(x for x in seconds(env, h, eid) if x["claim_id"] == new["claim_id"])
    assert (s["status"], s["original_ref"]) == ("review", number) and owes(env, h, pid) == (0, 40)
    assert press(env, h, s, "close", reason="leave it").status_code == 409                               # its payment would be lost for the patient
    assert press(env, h, s, "send").status_code == 200 and work(claim, s, CountingHouse(tmp_path)) == "accepted"
    assert ["REF", "F8", number] in segments(tmp_path, s["second_id"]) and press(env, h, s, "remit").status_code == 200 and owes(env, h, pid) == (8, 0)


@pytest.mark.parametrize("second", ["pending", "accepted", "paid"])
def test_a_first_claim_that_is_taken_back(env, h, tmp_path, visit, second):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    if second != "pending":
        work(claim, s, CountingHouse(tmp_path))
    if second == "paid":
        press(env, h, s, "remit")
    send(env, h, v := void(env, h, claim["claim_id"]).json(), tmp_path)
    assert remit(env, h, v["claim_id"]).status_code == 200
    assert owes(env, h, pid) == (0, 0) and seconds(env, h, eid)[0]["status"] == ("paid" if second == "paid" else "closed")
    asked = owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND title = 'The second insurer has an outdated claim' AND status = 'open'", eid)
    assert bool(asked) == (second != "pending")
    if second == "accepted":
        assert press(env, h, s, "send").status_code == 409 and press(env, h, s, "remit").json()["status"] == "paid" and owes(env, h, pid) == (0, 0)
        assert owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND title = 'The second insurer paid an outdated claim'", eid)


def test_a_write_off_never_becomes_money(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    r = env["client"].post(f"/patients/{pid}/write-offs", headers=h["biller"], json={"payment_id": "00000000-0000-4000-8000-0000000053aa", "claim_id": claim["claim_id"], "amount": "30", "reason": "hardship"})
    assert r.status_code == 201, r.text
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    s = env["client"].post(f"/claims/{claim['claim_id']}/second", headers=h["biller"]).json()
    assert owes(env, h, pid) == (0, 40)
    work(claim, s, CountingHouse(tmp_path))
    press(env, h, s, "remit")
    assert owes(env, h, pid) == (0, 0)                                                                   # 8 left, 30 forgiven: not -22


def test_other_clinics_and_the_worker_see_only_what_they_may(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    from app import db
    assert owner_rows(env, "SELECT has_function_privilege('ehr_app', 'second_jobs_due(integer)', 'execute') AS x")[0]["x"] is False
    with db.scoped("00000000-0000-4000-8000-000000000001", "") as conn:
        assert conn.execute("SELECT count(*) AS n FROM second_claims").fetchone()["n"] == 0


def test_any_order_of_steps_leaves_the_right_balance(env, h, tmp_path, visit):
    """Random presses of a biller, a payer and a worker, compared after each with a second account of what the patient owes."""
    pid, eid, claim = visit
    rng, sent, clinic = random.Random(int(os.environ.get("SEED", 53))), {}, claim["clinic_id"]
    finish(env, h, claim, tmp_path, to="paid")

    class House(CountingHouse):
        def submit(self, cid, edi):
            n = sum(1 for _ in self.calls)
            r = super().submit(cid, edi)
            if any(s.startswith("SBR*S") for s in edi.split("~")[:12]):
                key = next(s for s in edi.split("~") if s.startswith("CLM"))
                assert "*1" not in key.split(":")[-1] or not sent.get("open"), "a second claim beside one that is with the insurer"
                sent["open"] = True
            assert n + 1 == len(self.calls)
            return r
    house, c = House(tmp_path), env["client"]
    for step in range(160):
        live = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s AND superseded_at IS NULL", eid)[0]
        rows = seconds(env, h, eid)
        s = rng.choice(rows) if rows else None
        do = rng.choice(["correct", "void", "approve", "remit", "worker", "worker", "send", "second remit", "second remit", "close", "member", "add", "late"])
        if rng.random() < .4:                                            # half blind presses, half what moves the first claim on: else hardly anything is ever sent
            do = {"review": "approve", "pending": "worker", "accepted": "remit", "paid": "correct"}.get(live["clearinghouse_status"], do)
        if do == "correct" and live["clearinghouse_status"] in ("paid", "denied"):
            correct(env, h, live["claim_id"], **body_of(live), **({"not_on_file": True} if rng.random() < .5 else {}))
        elif do == "void" and rng.random() < .3:
            void(env, h, live["claim_id"])
        elif do == "approve":
            c.post(f"/claims/{live['claim_id']}/approve", headers=h["biller"])
        elif do == "remit":
            remit(env, h, live["claim_id"])
        elif do == "worker":
            owner_rows(env, "UPDATE second_claims SET next_attempt_at = now() WHERE encounter_id = %s AND status = 'pending' RETURNING 1", eid)
            worker.process(clinic, live["claim_id"], house)
            for x in rows:
                worker.process_second(clinic, x["second_id"], house)
        elif do == "member":
            assert edit(env, h, pid, second_member_id=rng.choice(["B1", "X1"])).status_code == 200
        elif do == "add":
            c.post(f"/claims/{live['claim_id']}/second", headers=h["biller"])
        elif s and do == "late":
            owner_rows(env, "UPDATE second_claims SET open_since = open_since - interval '40 days' WHERE second_id = %s AND open_since IS NOT NULL AND status <> 'paid' RETURNING 1", s["second_id"])
        elif s:
            r = press(env, h, s, {"second remit": "remit"}.get(do, do), **({"reason": "random"} if do == "close" else {"not_on_file": True} if do == "send" and rng.random() < .5 else {}))
            if r.status_code == 200 and do != "close" and (do == "second remit" or not any(x["open_since"] for x in seconds(env, h, eid))):
                sent["open"] = False
        # the second account: the newest version the first insurer paid and has not taken back, and the part that hangs on it
        versions = owner_rows(env, "SELECT b.*, claim_cancelled(b) AS gone FROM billing_claims b WHERE encounter_id = %s ORDER BY created_at DESC", eid)
        stands = next((v for v in versions if v["clearinghouse_status"] == "paid" and v["frequency_code"] != "8" and not v["gone"]), None)
        part = next((x for x in seconds(env, h, eid) if stands and x["claim_id"] == str(stands["claim_id"])), None)
        left = float(stands["patient_responsibility"]) if stands else 0
        want = (left, 0) if not part or part["status"] == "closed" else (float(part["patient_responsibility"]), 0) if part["status"] == "paid" else (0, left)
        assert owes(env, h, pid) == want, (step, do)
        assert not [x for x in seconds(env, h, eid) if x is not part and stands and x["claim_id"] != str(stands["claim_id"]) and x["status"] not in ("paid", "closed")], (step, do)
    assert len(house.calls) >= 8 and claim_row(env, claim["claim_id"])["clearinghouse_status"] == "paid"


# ---------- two charts ----------

A_AND_B = {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1", "insurance_holder": MOM, "second_payer_id": "PLAN-B", "second_member_id": "B1"}


def insurance(env, h, pid):
    p = env["client"].get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    return {k: p[k] for k in ("insurance_payer_id", "insurance_member_id", "insurance_holder", "second_payer_id", "second_member_id", "second_holder") if p[k]}


@pytest.mark.parametrize("kept, other, choice, after", [
    ({}, A_AND_B, None, A_AND_B), ({"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1"}, A_AND_B, None, A_AND_B), (A_AND_B, {"insurance_payer_id": "plan-a "}, None, A_AND_B),
    (A_AND_B, {"insurance_payer_id": "PLAN-B", "insurance_member_id": "B1"}, "other", {"insurance_payer_id": "PLAN-B", "insurance_member_id": "B1"}),
    (A_AND_B, {"insurance_payer_id": "PLAN-B", "insurance_member_id": "B1"}, "kept", A_AND_B)])
def test_both_insurers_come_over_and_go_back_together(env, h, kept, other, choice, after):
    a, b = two(env, h, kept, other)
    before = insurance(env, h, a), insurance(env, h, b)
    assert look(env, h, a, b).json()["two_insurers"] is bool(choice)
    j = joined(env, h, a, b, **({"insurer": choice} if choice else {}))
    assert insurance(env, h, a) == after
    assert separate(env, h, j).status_code == 200 and (insurance(env, h, a), insurance(env, h, b)) == before


def test_a_second_claim_that_went_to_the_other_persons_insurance(env, h, tmp_path, visit):
    pid, eid, claim = visit
    first = env["client"].get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    other = register(env, h, first_name=first["first_name"], last_name=first["last_name"], dob=first["dob"], insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1")["patient_id"]
    j = joined(env, h, pid, other)
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    assert "PLAN-B B1" in "\n".join(separate(env, h, j).json()["stayed"])
    assert [t["role"] for t in owner_rows(env, "SELECT role FROM tasks WHERE encounter_id = %s AND title = 'This claim went to another person''s insurance'", eid)] == ["biller"]


def test_a_second_claim_that_was_not_sent_yet_stays_here_after_separating(env, h, tmp_path, visit):
    pid, eid, claim = visit
    first = env["client"].get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    other = register(env, h, first_name=first["first_name"], last_name=first["last_name"], dob=first["dob"], insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1")["patient_id"]
    j = joined(env, h, pid, other)
    finish(env, h, claim, tmp_path, to="paid")
    assert separate(env, h, j).status_code == 200
    [s], house = seconds(env, h, eid), CountingHouse(tmp_path)
    assert work(claim, s, house) == "review" and not house.calls and press(env, h, s, "send").status_code == 409      # no second insurer on this chart
    assert press(env, h, s, "close", reason="has no second insurer").status_code == 200 and owes(env, h, pid) == (40, 0)
