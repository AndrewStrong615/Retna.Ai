"""A second insurer, and plans held by somebody else (migration 053): who is asked for the rest, and what the patient owes meanwhile.
Synthetic patients, stub clearinghouse, real PostgreSQL."""
import datetime as dt
import os
import random

import psycopg
import pytest

from app import clearinghouse, worker, x12
from tests.test_claim_corrections import approve, body_of, correct, finish, segments, send
from tests.test_claim_insurer import insure
from tests.test_claim_outbox import claim_row
from tests.test_integrity import CountingHouse, clean_claim, h, new_visit, owner_rows, queue  # noqa: F401
from tests.test_join_charts import joined, look, register, separate, two
from tests.test_patient_payments import account, listed, pay
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_unanswered_claims import remit
from tests.test_void_claims import void

MOM = {"relation": "child", "first_name": "Ann~a", "last_name": "Hol*der", "dob": "1970-03-04"}
MBI = "1EG4-TE5-MK73"      # the example number from Medicare's own leaflet


def again(env, h, s, **body):
    """Sent once more: the row that goes out now (one that went out before stays as it was)."""
    r = press(env, h, s, "send", **body)
    assert r.status_code == 200, r.text
    return r.json()


def edit(env, h, pid, **fields):
    return env["client"].patch(f"/patients/{pid}", headers=h["frontdesk"], json=fields)


def seconds(env, h, eid):
    return [s for s in env["client"].get("/second-claims", headers=h["biller"]).json() if s["encounter_id"] == eid]


def press(env, h, s, what, **body):
    return env["client"].post(f"/second-claims/{s['second_id']}/{what}", headers=h["biller"], json=body)


def work(claim, s, house):
    return worker.process_second(claim["clinic_id"], s["second_id"], house)


def due(env, eid):
    owner_rows(env, "UPDATE second_claims SET next_attempt_at = now() WHERE encounter_id = %s AND status = 'pending' RETURNING 1", eid)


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
    ({"insurance_payer_id": None}, "no first one"), ({"second_payer_id": None}, "no payer ID"), ({"second_member_id": " "}, "no member ID"),
    ({"insurance_payer_id": None, "insurance_holder": MOM}, "no payer ID"), ({"second_payer_id": " plan-a ", "second_member_id": "a1"}, "same plan"),
    ({"second_holder": {**MOM, "dob": "2999-01-01"}}, "birthday"), ({"second_holder": {**MOM, "relation": "self"}}, "relation"), ({"second_holder": {"relation": "child"}}, "first_name"),
    ({"insurance_holder": {**MOM, "last_name": " "}}, "last_name")])
def test_plans_that_cannot_be_right_are_refused(env, h, visit, fields, why):
    r = edit(env, h, visit[0], **fields)
    assert r.status_code == 422 and why in r.text
    assert edit(env, h, visit[0], phone="555-0177").status_code == 200


def test_a_name_that_cannot_be_stored_is_refused(env, h, visit):
    body = b'{"second_holder": {"relation": "child", "first_name": "\\ud800", "last_name": "Holder", "dob": "1970-03-04"}}'
    assert env["client"].patch(f"/patients/{visit[0]}", headers={**h["frontdesk"], "Content-Type": "application/json"}, content=body).status_code == 422


def test_who_holds_a_plan_goes_with_the_plan(env, h, visit):
    pid = visit[0]
    assert edit(env, h, pid, insurance_holder=MOM, second_payer_id=None, second_member_id=None).status_code == 200
    p = edit(env, h, pid, insurance_payer_id=None, insurance_member_id=None).json()
    assert (p["insurance_payer_id"], p["insurance_holder"]) == (None, None)


def test_a_change_typed_over_other_plans_is_not_saved(env, h, visit):
    """Two people at the desk: one swaps the plans, the other corrects "the first one's" member ID."""
    pid = visit[0]
    was = {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1", "insurance_holder": None, "second_payer_id": "PLAN-B", "second_member_id": "B1", "second_holder": None}
    assert edit(env, h, pid, **SWAP, insurance_was=was).status_code == 200
    r = edit(env, h, pid, insurance_member_id="A9", insurance_was=was)
    assert r.status_code == 409 and "meanwhile" in r.text and insurance(env, h, pid) == SWAP
    assert edit(env, h, pid, second_member_id="A9", insurance_was={**was, **SWAP}).status_code == 200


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
    assert [press(env, h, s, "remit").status_code, press(env, h, s, "send").status_code] == [409] * 2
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
    owner_rows(env, "UPDATE second_claims SET sent_at = now() - interval '31 days' WHERE second_id = %s RETURNING 1", s["second_id"])
    n = attention(env, h)
    assert seconds(env, h, eid)[0]["attention"]                                                      # never answered: a person asks, and only then may it be sent
    r = press(env, h, s, "send")
    assert r.status_code == 422 and "PLAN-B" in r.text
    new = again(env, h, s, not_on_file=True)
    assert attention(env, h) == n - 1 and work(claim, new, house) == "accepted"


@pytest.mark.parametrize("member, medicare", [(MBI, True), ("1eg4te5mk73", True), ("1EG4TE5MK7", False), ("1SG4TE5MK73", False), ("A1", False), (None, False)])
def test_a_medicare_number_is_known_by_its_form(member, medicare):
    assert x12.medicare(member) is medicare


def test_a_denial_waits_for_a_person_and_can_be_left_to_the_patient(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_member_id="X9").status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    assert press(env, h, s, "close", reason="no answer", patient_owes=40).status_code == 409                              # it is with the insurer
    n = attention(env, h)
    r = press(env, h, s, "remit").json()
    assert r["status"] == "denied" and attention(env, h) == n + 1 and owes(env, h, pid) == (0, 40)      # never the patient's by itself
    # the number was wrong: it replaces the denied one
    assert edit(env, h, pid, second_member_id="B9").status_code == 200
    q = press(env, h, s, "send")
    assert q.status_code == 422 and "CO-27" in q.json()["detail"]["message"] and q.json()["detail"]["number"] == r["payer_claim_number"]
    was, s = s, again(env, h, s, replaces=r["payer_claim_number"])
    assert (s["original_ref"], s["member_id"], "CO-27" in s["status_detail"]) == (r["payer_claim_number"], "B9", True)
    old = next(x for x in seconds(env, h, eid) if x["second_id"] == was["second_id"])
    assert (old["status"], old["denial_code"], old["stands"]) == ("denied", "CO-27", False)              # the first sending and its denial stay on file
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    segs = segments(tmp_path, s["second_id"])
    assert next(x for x in segs if x[0] == "CLM")[5].endswith(":7") and ["REF", "F8", r["payer_claim_number"]] in segs
    owner_rows(env, "UPDATE second_claims SET status = 'rejected', sent_at = NULL WHERE second_id = %s RETURNING 1", s["second_id"])
    assert press(env, h, s, "close", reason="not covered").status_code == 422                              # what the patient owes is said, never assumed
    assert press(env, h, s, "close", reason="not covered", patient_owes=40.01).status_code == 422
    assert press(env, h, s, "close", reason="not covered", patient_owes=40).status_code == 200 and owes(env, h, pid) == (40, 0) and listed(env, h, pid)["owed_since"]


def test_a_failed_one_may_have_arrived_and_its_late_answer_counts(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path, fail=True)) == "error" and owes(env, h, pid) == (0, 40)
    r = press(env, h, s, "send")
    assert r.status_code == 422 and "may not have decided it" in r.text
    assert press(env, h, s, "close", reason="patient asked to pay", patient_owes=40).status_code == 200 and owes(env, h, pid) == (40, 0)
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
    row = owner_rows(env, "UPDATE second_claims SET next_attempt_at = now(), attempts = %s WHERE second_id = %s RETURNING sent_at", worker.MAX_ATTEMPTS - 1, s["second_id"])
    assert row[0]["sent_at"] is None and work(claim, s, Down()) == "error"
    assert press(env, h, s, "send").status_code == 200                                                   # it certainly did not arrive: nothing to ask
    owner_rows(env, "UPDATE second_claims SET status = 'submitting', sent_at = NULL, lease_until = now() - interval '1 second' WHERE second_id = %s RETURNING 1", s["second_id"])
    assert dict(worker.run_once(CountingHouse(tmp_path)))[s["second_id"]] == "error"
    assert press(env, h, s, "send").status_code == 422
    log = owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'CLAIM' AND table_name = 'second_claims' AND record_id = %s", s["second_id"])
    assert "lease expired" in [x["detail"].get("failure") for x in log]


def test_a_plan_entered_afterwards_is_one_press(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    assert pay(env, h, pid, 40).status_code == 201                                                       # nothing is open: only offered
    second = f"/claims/{claim['claim_id']}/second"
    assert env["client"].post(second, headers=h["biller"]).status_code == 409 and account(env, h, pid)["visits"][0]["could_go_to"] is None
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    assert owes(env, h, pid) == (0, 0) and account(env, h, pid)["visits"][0]["could_go_to"] == "PLAN-B"
    assert env["client"].post(second, headers=h["frontdesk"]).status_code == 403
    assert env["client"].post(second, headers=h["biller"]).status_code == 201 and owes(env, h, pid) == (-40, 40)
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
    assert (s["status"], s["claim_id"], was["stands"]) == ("pending", new["claim_id"], False) and owes(env, h, pid) == (0, 40)         # the first never went out: nothing to ask
    due(env, eid)
    assert work(claim, was, house) == "review" and not house.calls and press(env, h, was, "send").status_code == press(env, h, was, "close", reason="outdated", patient_owes=0).status_code == 409
    assert [x["second_id"] for x in seconds(env, h, eid) if x["attention"]] == []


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
    assert (s["status"], s["paid_before"], number in s["status_detail"]) == ("review", True, True) and owes(env, h, pid) == (0, 40)
    r = press(env, h, s, "send")
    assert r.status_code == 422 and "PLAN-B got a claim for this visit, paid 32" in r.text and r.json()["detail"]["number"] == number
    assert again(env, h, s, replaces=number) and work(claim, s, CountingHouse(tmp_path)) == "accepted"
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
    assert owes(env, h, pid) == (0, 0) and not seconds(env, h, eid)[0]["stands"] and not seconds(env, h, eid)[0]["attention"]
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
    [s] = seconds(env, h, eid)
    assert owes(env, h, pid) == (0, 40)
    s = again(env, h, s)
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


SWAP = {"insurance_payer_id": "PLAN-B", "insurance_member_id": "B1", "second_payer_id": "PLAN-A", "second_member_id": "A1"}


def part_of(env, h, eid, claim_id):
    return next(s for s in seconds(env, h, eid) if s["claim_id"] == claim_id)


def fixed(env, h, claim, tmp_path, answer=True, **more):
    """The first insurer's claim corrected, sent and paid again."""
    new = correct(env, h, claim["claim_id"], **body_of(claim), **more)
    assert new.status_code == 201, new.text
    send(env, h, new.json(), tmp_path)
    assert not answer or remit(env, h, new.json()["claim_id"]).status_code == 200
    return new.json()


def taken_back(env, h, claim_id, tmp_path, **more):
    v = void(env, h, claim_id, **more)
    assert v.status_code == 201, v.text
    send(env, h, v.json(), tmp_path)
    assert remit(env, h, v.json()["claim_id"]).status_code == 200
    return v.json()


def names(tmp_path, claim_id):
    """(frequency, the number it replaces, whose member number) of a claim as it was sent"""
    segs = segments(tmp_path, claim_id)
    segs = segs[:next((i for i, x in enumerate(segs) if x[0] == "SBR" and i > segs.index(next(y for y in segs if y[0] == "CLM"))), None)]      # without the other insurer's part
    return next(x for x in segs if x[0] == "CLM")[5][-1], next((x[2] for x in segs if x[:2] == ["REF", "F8"]), None), next(x for x in segs if x[:2] == ["NM1", "IL"])[9]


class Refuses(CountingHouse):
    def submit(self, cid, edi):
        self.calls.append(cid)
        return clearinghouse.Result("rejected", "R", "duplicate of a claim already received")


def paid_by_b(env, h, visit, tmp_path):
    """A paid, B paid 32 of the 40."""
    finish(env, h, visit[2], tmp_path, to="paid")
    [s] = seconds(env, h, visit[1])
    assert work(visit[2], s, CountingHouse(tmp_path)) == "accepted"
    return s, press(env, h, s, "remit").json()["payer_claim_number"]


@pytest.mark.parametrize("chart", [{"second_member_id": "X1"}, {"second_payer_id": None, "second_member_id": None}, {"second_payer_id": "PLAN-D", "second_member_id": "D1"}])
def test_an_earlier_payment_can_stand_when_the_corrected_claim_gets_none(env, h, tmp_path, visit, chart):
    pid, eid, claim = visit
    _, n = paid_by_b(env, h, visit, tmp_path)
    new = fixed(env, h, claim, tmp_path, answer=False)
    assert edit(env, h, pid, **chart).status_code == 200
    assert remit(env, h, new["claim_id"]).status_code == 200
    s = part_of(env, h, eid, new["claim_id"])
    assert s["status"] == "review" and "PLAN-B got a claim for this visit, paid 32" in s["status_detail"] and s["paid_before"] and owes(env, h, pid) == (0, 40)
    if chart.get("second_member_id") == "X1":                                                          # the insurer refuses the replacement
        assert again(env, h, s, replaces=n) and work(claim, s, CountingHouse(tmp_path)) == "accepted" and press(env, h, s, "remit").json()["status"] == "denied"
    r = press(env, h, s, "close", reason="told by phone", patient_owes=8).json()
    assert (r["status"], float(r["patient_responsibility"])) == ("closed", 8) and owes(env, h, pid) == (8, 0) and "told by phone" in r["status_detail"]


def test_an_earlier_payment_that_was_taken_back_is_the_patients(env, h, tmp_path, visit):
    pid, eid, claim = visit
    paid_by_b(env, h, visit, tmp_path)
    s = part_of(env, h, eid, fixed(env, h, claim, tmp_path)["claim_id"])
    assert press(env, h, s, "close", reason="recouped", patient_owes=40).json()["status"] == "closed" and owes(env, h, pid) == (40, 0)
    assert press(env, h, s, "close", reason="no, it did not", patient_owes=8).json()["status_detail"].count("the patient owes") == 2 and owes(env, h, pid) == (8, 0)


def test_a_payment_that_the_second_insurer_takes_back_is_recorded(env, h, tmp_path, visit):
    pid, eid, claim = visit
    s, _ = paid_by_b(env, h, visit, tmp_path)
    assert owes(env, h, pid) == (8, 0)
    r = press(env, h, s, "close", reason="took its payment back", patient_owes=40)
    assert r.status_code == 200 and owes(env, h, pid) == (40, 0)
    was = next(x for x in seconds(env, h, eid) if x["second_id"] == s["second_id"])
    assert (was["status"], float(was["paid_amount"]), was["stands"]) == ("paid", 32, False)              # what it paid stays on file
    assert press(env, h, r.json(), "send").status_code == 422 and work(claim, again(env, h, r.json(), not_on_file=True), CountingHouse(tmp_path)) == "accepted"


@pytest.mark.parametrize("early", [False, True])
def test_an_older_payment_that_stands_again_brings_its_second_part_back(env, h, tmp_path, visit, early):
    """The insurer pays a claim that was replaced as 'not on file' AND the new one; the new one is taken back."""
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="error")
    new = fixed(env, h, claim, tmp_path, answer=False, not_on_file=True)
    for cid in (claim["claim_id"], new["claim_id"]) if early else (new["claim_id"], claim["claim_id"]):
        assert remit(env, h, cid).status_code == 200
    s = part_of(env, h, eid, new["claim_id"])
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    taken_back(env, h, new["claim_id"], tmp_path)
    assert owes(env, h, pid) == (0, 40)                                                                  # the older payment stands, and what it left is the second insurer's first
    old, house = part_of(env, h, eid, claim["claim_id"]), CountingHouse(tmp_path)
    due(env, eid)
    assert work(claim, old, house) == ("review" if early else None) and not house.calls
    old = part_of(env, h, eid, claim["claim_id"])
    assert old["stands"] and old["attention"] and "PLAN-B" in old["status_detail"] and press(env, h, old, "send").status_code == 422
    if early:                                                                                            # its own part was waiting to be sent: not beside the other one
        assert owner_rows(env, "SELECT detail FROM tasks WHERE encounter_id = %s AND title = 'The second insurer has an outdated claim'", eid)[0]["detail"].count("taken back the payment")


def test_a_late_payment_is_named_whatever_became_of_the_newer_claim(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [old] = seconds(env, h, eid)
    assert work(claim, old, CountingHouse(tmp_path)) == "accepted"
    new = part_of(env, h, eid, fixed(env, h, claim, tmp_path)["claim_id"])
    assert press(env, h, new, "send").status_code == 422
    new = again(env, h, new, not_on_file=True)
    assert work(claim, new, Refuses(tmp_path)) == "rejected"
    n = press(env, h, old, "remit").json()["payer_claim_number"]
    r = press(env, h, new, "send")
    assert r.status_code == 422 and r.json()["detail"]["number"] == n and "paid 32" in r.text and owes(env, h, pid) == (0, 40)
    new = again(env, h, new, replaces=n)
    assert work(claim, new, CountingHouse(tmp_path)) == "accepted" and names(tmp_path, new["second_id"])[:2] == ("7", n)


def test_a_late_payment_stops_the_newer_claim_before_it_goes_out(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [old] = seconds(env, h, eid)
    work(claim, old, CountingHouse(tmp_path))
    new = part_of(env, h, eid, fixed(env, h, claim, tmp_path)["claim_id"])
    assert press(env, h, new, "send", not_on_file=True).status_code == 200
    assert press(env, h, old, "remit").status_code == 200
    due(env, eid)
    assert work(claim, new, house := CountingHouse(tmp_path)) == "review" and not house.calls and part_of(env, h, eid, new["claim_id"])["status"] == "review"


@pytest.mark.parametrize("between", [None, "PLAN-C"])
def test_the_number_of_a_payment_survives_several_corrections(env, h, tmp_path, visit, between):
    pid, eid, claim = visit
    _, n = paid_by_b(env, h, visit, tmp_path)
    if between:
        assert edit(env, h, pid, second_payer_id=between).status_code == 200
    c2 = fixed(env, h, claim, tmp_path)
    s2 = part_of(env, h, eid, c2["claim_id"])
    if between:                                                                                          # one insurer's number means nothing to another
        assert press(env, h, s2, "send", replaces=n).status_code == 422 and "is not from PLAN-C" in press(env, h, s2, "send", replaces=n).text
    s2 = again(env, h, s2, **({} if between else {"replaces": n}))
    assert work(claim, s2, CountingHouse(tmp_path)) == "accepted" and names(tmp_path, s2["second_id"])[:2] == (("1", None) if between else ("7", n))
    assert edit(env, h, pid, second_payer_id="PLAN-B").status_code == 200
    s3 = part_of(env, h, eid, fixed(env, h, c2, tmp_path)["claim_id"])
    r = press(env, h, s3, "send")
    assert r.status_code == 422 and r.json()["detail"]["number"] == n and (not between or "PLAN-C got a claim" in s3["status_detail"])
    s3 = again(env, h, s3, replaces=n)
    assert work(claim, s3, CountingHouse(tmp_path)) == "accepted" and names(tmp_path, s3["second_id"])[:2] == ("7", n)


def test_a_payment_can_always_be_recorded(env, h, tmp_path, visit):
    """The first sending had arrived after all; the second try is refused as a duplicate."""
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path, fail=True)) == "error"
    new = again(env, h, s, not_on_file=True)
    assert work(claim, new, Refuses(tmp_path)) == "rejected"
    assert press(env, h, new, "send").status_code == 422                                                 # asked again: the first one may be there
    assert press(env, h, s, "remit").json()["status"] == "paid" and press(env, h, s, "remit").status_code == 409      # the first one's answer
    assert owes(env, h, pid) == (0, 40) and owner_rows(env, "SELECT detail FROM tasks WHERE encounter_id = %s AND title = 'The second insurer paid an outdated claim'", eid)
    assert press(env, h, new, "close", reason="paid on the first try", patient_owes=8).status_code == 200 and owes(env, h, pid) == (8, 0)


@pytest.mark.parametrize("b", ["accepted", "paid"])
def test_an_insurer_that_was_second_is_not_billed_beside_it_as_first(env, h, tmp_path, visit, b):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    work(claim, s, CountingHouse(tmp_path))
    if b == "paid":
        n = press(env, h, s, "remit").json()["payer_claim_number"]
    v = taken_back(env, h, claim["claim_id"], tmp_path)
    assert edit(env, h, pid, **SWAP).status_code == 200
    r = correct(env, h, v["claim_id"], **body_of(claim), send_to="PLAN-B")
    assert r.status_code == 422 and "as the second insurer" in r.text
    said = next(i["as_second"] for i in env["client"].get(f"/claims/{v['claim_id']}", headers=h["biller"]).json()["insurers"] if i["payer_id"] == "PLAN-B")
    assert said == ({"number": None, "member": "B1", "open": True} if b == "accepted" else {"number": n, "member": "B1", "open": False})
    new = fixed(env, h, {**claim, "claim_id": v["claim_id"]}, tmp_path, send_to="PLAN-B", **({"not_on_file": True} if b == "accepted" else {"payer_claim_number": n}))
    assert names(tmp_path, new["claim_id"])[:2] == (("1", None) if b == "accepted" else ("7", n))
    s = part_of(env, h, eid, new["claim_id"])                                                            # A got the visit as the first insurer before
    assert (s["payer_id"], s["status"], s["original_ref"]) == ("PLAN-A", "review", None) and "PLAN-B got a claim" in s["status_detail"] and owes(env, h, pid) == (0, 40)
    assert press(env, h, s, "send").status_code == 200                                                   # A took its own back: it has nothing for this visit


def test_an_insurer_that_denied_the_visit_as_first_is_not_asked_again_by_itself(env, h, tmp_path, visit, monkeypatch):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    real = clearinghouse.StubClearinghouse.remit
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("denied", denial_code="CO-22", payer_claim_number="DEN-1", detail="another insurer comes first"))
    assert remit(env, h, claim["claim_id"]).status_code == 200
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", real)
    assert edit(env, h, pid, **SWAP).status_code == 200
    s = part_of(env, h, eid, fixed(env, h, claim, tmp_path, send_to="PLAN-B")["claim_id"])
    assert (s["payer_id"], s["status"], s["original_ref"]) == ("PLAN-A", "review", None) and "CO-22" in s["status_detail"]
    assert press(env, h, s, "send").json()["detail"]["number"] == "DEN-1" and again(env, h, s, replaces="DEN-1")["original_ref"] == "DEN-1"


@pytest.mark.parametrize("how", ["correct", "resubmit", "taken back"])
def test_two_plans_at_one_insurer_do_not_mix_after_a_swap(env, h, tmp_path, visit, how):
    pid, eid, claim = visit
    both = {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A2", "insurance_holder": MOM, "second_payer_id": "PLAN-A", "second_member_id": "A1", "second_holder": None}
    assert edit(env, h, pid, second_payer_id="PLAN-A", second_member_id="A2", second_holder=MOM).status_code == 200
    finish(env, h, claim, tmp_path, to="error" if how == "resubmit" else "paid")
    assert edit(env, h, pid, **both).status_code == 200
    if how == "resubmit":
        assert env["client"].post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
        assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"
        assert names(tmp_path, claim["claim_id"])[2] == "A1"
        return
    old = taken_back(env, h, claim["claim_id"], tmp_path) if how == "taken back" else claim
    assert names(tmp_path, old["claim_id"])[2] == "A1"
    new = fixed(env, h, {**claim, "claim_id": old["claim_id"]}, tmp_path)
    assert names(tmp_path, new["claim_id"])[2] == ("A2" if how == "taken back" else "A1")                 # after a take-back it is a new bill: the order the chart has now
    s = part_of(env, h, eid, new["claim_id"])
    assert s["member_id"] == ("A1" if how == "taken back" else "A2")


def test_the_only_plan_left_on_the_chart_is_offered(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    assert edit(env, h, pid, insurance_payer_id="PLAN-B", insurance_member_id="B1", second_payer_id=None, second_member_id=None).status_code == 200
    assert remit(env, h, claim["claim_id"]).status_code == 200
    assert not seconds(env, h, eid) and account(env, h, pid)["visits"][0]["could_go_to"] == "PLAN-B"      # may as well be next year's plan: never by itself
    assert env["client"].post(f"/claims/{claim['claim_id']}/second", headers=h["biller"]).json()["payer_id"] == "PLAN-B" and owes(env, h, pid) == (0, 40)


def test_no_refund_is_asked_for_while_a_second_insurer_is_open(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    assert pay(env, h, pid, 40).status_code == 201
    e2, _, _, body = new_visit(env["client"], h, pid=pid)
    other = env["client"].post(f"/encounters/{e2}/sign", headers=h["provider"], json=body).json()["claim"]
    finish(env, h, other, tmp_path, to="paid")
    taken_back(env, h, other["claim_id"], tmp_path)
    assert owes(env, h, pid) == (-40, 40) and not owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND title = 'Patient may be due money back'", pid)


def test_medicare_passes_on_a_corrected_claim_beside_ours(env, h, tmp_path, visit):
    pid, eid, claim = visit
    insure(env, h, pid, "MCARE", MBI)
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    [s] = seconds(env, h, eid)
    work(claim, again(env, h, s), CountingHouse(tmp_path))
    press(env, h, s, "remit")
    assert part_of(env, h, eid, fixed(env, h, claim, tmp_path)["claim_id"])["status"] == "forwarded"
    assert owner_rows(env, "SELECT role FROM tasks WHERE encounter_id = %s AND title = 'The second insurer may pay twice'", eid) == [{"role": "biller"}]


PLANS = {"A": ("PLAN-A", "A1"), "B": ("PLAN-B", "B1"), "Bx": ("PLAN-B", "X1"), "C": ("PLAN-C", "C1"), "A2": ("PLAN-A", "A2"), "-": (None, None)}


def test_any_order_of_steps_leaves_the_right_balance(env, h, tmp_path, visit):
    """Random presses of a front desk, a biller, insurers and a worker. After each: the balance against a second account; at each sending: no insurer gets a new claim beside one that it has decided,
    or that it has and nobody asked about. At the end the visit can always be settled."""
    pid, eid, claim = visit
    rng, clinic, c = random.Random(int(os.environ.get("SEED", 53))), claim["clinic_id"], env["client"]
    asked, wrong, paid = set(), [], {}                                             # claims whose sending a person allowed with "not on file"

    class House(CountingHouse):
        def submit(self, cid, edi):
            segs = [x.split("*") for x in edi.split("~")]
            payer, new = next(x[3] for x in segs if x[:2] == ["NM1", "PR"]), next(x for x in segs if x[0] == "CLM")[5].endswith(":1")
            as_second = next(x for x in segs if x[0] == "SBR")[1] == "S"
            if new:
                got = owner_rows(env, "SELECT second_id::text AS id, payer_claim_number AS n, posted_at, sent_at FROM second_claims WHERE encounter_id = %s AND payer_id = %s AND sent_at IS NOT NULL", eid, payer)
                got += owner_rows(env, "SELECT claim_id::text AS id, payer_claim_number AS n, posted_at, submitted_at AS sent_at FROM billing_claims b WHERE encounter_id = %s AND payer_id = %s AND submitted_at IS NOT NULL "
                                  "AND frequency_code <> '8' AND NOT claim_cancelled(b) AND clearinghouse_status <> 'rejected' AND claim_id::text <> %s", eid, payer, cid) if as_second else []
                first = owner_rows(env, "SELECT payer_id, member_id FROM billing_claims WHERE claim_id = (SELECT claim_id FROM second_claims WHERE second_id::text = %s)", cid) if as_second else []
                if not (first and first[0]["payer_id"] == payer):        # two plans at one insurer: each has claims of its own
                    wrong.extend(["a new claim to an insurer that has decided one"] if [x for x in got if x["n"]] else [])
                    wrong.extend(["a new claim beside one that is with the insurer"] if cid not in asked and [x for x in got if not x["posted_at"] or x["posted_at"] < x["sent_at"]] else [])
            r = super().submit(cid, edi)
            if rng.random() < .1:
                raise TimeoutError("no answer")
            return clearinghouse.Result("rejected", "R", "member not found") if rng.random() < .1 else r
    house = House(tmp_path)
    finish(env, h, claim, tmp_path, to="paid")

    def check(where):
        assert not wrong, (where, wrong)                                 # not asserted in submit(): the worker takes an error there for a broken line
        versions = owner_rows(env, "SELECT b.*, claim_cancelled(b) AS gone FROM billing_claims b WHERE encounter_id = %s ORDER BY created_at DESC", eid)
        stands = next((v for v in versions if v["clearinghouse_status"] == "paid" and v["frequency_code"] != "8" and not v["gone"]), None)
        rows = seconds(env, h, eid)
        part = next((x for x in rows if stands and x["claim_id"] == str(stands["claim_id"]) and not x["superseded_at"]), None)
        left = float(stands["patient_responsibility"]) if stands else 0
        want = (left, 0) if not part else (float(part["patient_responsibility"]), 0) if part["status"] in ("paid", "closed") else (0, left)
        assert owes(env, h, pid) == want, where
        assert [x["second_id"] for x in rows if x["stands"]] == ([part["second_id"]] if part else []), where
        answered = {x["second_id"]: [x[k] for k in ("payer_id", "paid_amount", "patient_responsibility", "payer_claim_number", "sent_at")] for x in rows if x["status"] == "paid"}
        assert all(answered.get(i, v) == v for i, v in paid.items()), where      # what an insurer has paid never changes
        paid.update(answered)
        return part

    for step in range(140):
        live = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s AND superseded_at IS NULL", eid)[0]
        rows = seconds(env, h, eid)
        s = rng.choice(rows) if rows else None
        do = rng.choice(["correct", "void", "approve", "remit", "worker", "worker", "send", "send", "second remit", "second remit", "close", "chart", "add", "late"])
        sure = rng.random() < .5
        if rng.random() < .5:                                            # half blind presses, half what moves the first claim on: else hardly anything is ever sent
            do, sure = {"review": "approve", "pending": "worker", "accepted": "remit", "paid": "correct", "error": "correct", "rejected": "correct", "denied": "correct"}.get(live["clearinghouse_status"], do), True
        elif rng.random() < .5 and any(x["stands"] for x in rows):       # or the second one on
            s = next(x for x in rows if x["stands"])
            do = {"pending": "worker", "accepted": "second remit"}.get(s["status"], "send" if s["status"] != "paid" else do)
        if do == "correct":
            now = c.get(f"/patients/{pid}", headers=h["frontdesk"]).json()["insurance_payer_id"]
            r = correct(env, h, live["claim_id"], **body_of(live), **({"not_on_file": True} if sure else {}), **({"send_to": rng.choice([live["payer_id"], now])} if live["payer_id"] and now and now != live["payer_id"] else {}))
            asked |= {r.json()["claim_id"]} if r.status_code == 201 and sure else set()
        elif do == "void" and sure:
            void(env, h, live["claim_id"])
        elif do == "approve":
            c.post(f"/claims/{live['claim_id']}/approve", headers=h["biller"])
        elif do == "remit":
            for v in owner_rows(env, "SELECT claim_id FROM billing_claims WHERE encounter_id = %s", eid) if sure else [live]:      # also late answers to replaced ones
                remit(env, h, v["claim_id"])
        elif do == "worker":
            due(env, eid)
            worker.process(clinic, live["claim_id"], house)
            for x in rows:
                worker.process_second(clinic, x["second_id"], house)
        elif do == "chart":
            a, b = rng.choice([("A", "B"), ("A", "B"), ("A", "Bx"), ("B", "A"), ("A", "C"), ("A", "-"), ("B", "-"), ("A", "A2"), ("A2", "A")])
            assert edit(env, h, pid, **dict(zip(SWAP, PLANS[a] + PLANS[b]))).status_code == 200
        elif do == "add":
            c.post(f"/claims/{live['claim_id']}/second", headers=h["biller"])
        elif s and do == "late":
            owner_rows(env, "UPDATE second_claims SET sent_at = sent_at - interval '40 days' WHERE second_id = %s AND sent_at IS NOT NULL AND posted_at IS NULL RETURNING 1", s["second_id"])
        elif s and do in ("send", "second remit", "close"):
            r = press(env, h, s, {"second remit": "remit"}.get(do, do), **({"reason": "random", "patient_owes": rng.choice([0, 8, 40])} if do == "close" else {}))
            if do == "send" and r.status_code == 422 and "message" in r.json()["detail"] and sure:      # the person says what the insurer has
                n = r.json()["detail"]["number"]
                r = press(env, h, s, "send", **({"replaces": n} if n else {"not_on_file": True}))
                asked |= {r.json()["second_id"]} if r.status_code == 200 else set()
            assert r.status_code in (200, 409, 422), r.text
        check((step, do))
    for _ in range(4):                                                   # no dead end: whatever happened, a biller can settle it
        part = check("end")
        if not part or part["status"] in ("paid", "closed"):
            break
        due(env, eid)
        worker.process_second(clinic, part["second_id"], CountingHouse(tmp_path))
        press(env, h, part, "remit")
        press(env, h, part, "close", reason="the end", patient_owes=0)
    assert owes(env, h, pid)[1] == 0 or owner_rows(env, "SELECT 1 FROM billing_claims WHERE encounter_id = %s AND superseded_at IS NULL AND closed_at IS NULL AND clearinghouse_status NOT IN ('paid', 'denied')", eid)
    print("sent:", len(house.calls))
    assert len(house.calls) >= (6 if "SEED" not in os.environ else 1)


# ---------- two charts ----------

A_AND_B = {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1", "insurance_holder": MOM, "second_payer_id": "PLAN-B", "second_member_id": "B1"}


def insurance(env, h, pid):
    p = env["client"].get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    return {k: p[k] for k in ("insurance_payer_id", "insurance_member_id", "insurance_holder", "second_payer_id", "second_member_id", "second_holder") if p[k]}


@pytest.mark.parametrize("kept, other, choice, after", [
    ({}, A_AND_B, None, A_AND_B), ({"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1"}, A_AND_B, "other", A_AND_B),      # the patient's own plan, or Mom's?
    ({"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1"}, A_AND_B, "kept", {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1"}),
    ({"insurance_payer_id": "PLAN-A"}, A_AND_B, None, A_AND_B), (A_AND_B, {"insurance_payer_id": "plan-a "}, None, A_AND_B),
    (A_AND_B, {"insurance_payer_id": "PLAN-B", "insurance_member_id": "B1"}, "other", {"insurance_payer_id": "PLAN-B", "insurance_member_id": "B1"}),
    (A_AND_B, {"insurance_payer_id": "PLAN-B", "insurance_member_id": "B1"}, "kept", A_AND_B),
    (A_AND_B, {**A_AND_B, "insurance_holder": {**MOM, "last_name": "HOL*DER"}}, None, A_AND_B)])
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


def test_separating_names_a_claim_that_medicare_passed_on_and_a_plan_in_words(env, h, tmp_path, visit):
    pid, eid, claim = visit
    first = env["client"].get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    assert edit(env, h, pid, insurance_payer_id="MCARE", insurance_member_id=MBI, second_payer_id=None, second_member_id=None).status_code == 200
    other = register(env, h, first_name=first["first_name"], last_name=first["last_name"], dob=first["dob"], insurance_payer_id="MCARE", insurance_member_id=MBI, second_payer_id="PLAN-B", second_member_id="B1")["patient_id"]
    j = joined(env, h, pid, other)
    finish(env, h, claim, tmp_path, to="paid")
    assert seconds(env, h, eid)[0]["status"] == "forwarded"
    assert edit(env, h, pid, second_holder={**MOM, "first_name": "Ann", "last_name": "Holder"}).status_code == 200
    said = "\n".join(separate(env, h, j).json()["stayed"])
    assert "PLAN-B B1" in said and "Ann Holder, born 1970-03-04" in said and "{" not in said


def test_a_second_claim_that_was_not_sent_yet_stays_here_after_separating(env, h, tmp_path, visit):
    pid, eid, claim = visit
    first = env["client"].get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    other = register(env, h, first_name=first["first_name"], last_name=first["last_name"], dob=first["dob"], insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1")["patient_id"]
    j = joined(env, h, pid, other)
    finish(env, h, claim, tmp_path, to="paid")
    assert separate(env, h, j).status_code == 200
    [s], house = seconds(env, h, eid), CountingHouse(tmp_path)
    due(env, eid)
    assert work(claim, s, house) == "review" and not house.calls and press(env, h, s, "send").status_code == 409      # no second insurer on this chart
    assert press(env, h, s, "close", reason="has no second insurer", patient_owes=40).status_code == 200 and owes(env, h, pid) == (40, 0)


# ---------- what the second review found ----------

def namesake(env, h, pid, **b):
    p = env["client"].get(f"/patients/{pid}", headers=h["frontdesk"]).json()
    return register(env, h, **{k: p[k] for k in ("first_name", "last_name", "dob")}, **b)["patient_id"]


def test_a_new_plan_is_never_named_as_second_on_the_old_insurers_claim(env, h, tmp_path, visit):
    """One insurer, Medicare; next year another plan. A correction of last year's claim must not have Medicare forward it to that plan."""
    pid, eid, claim = visit
    assert edit(env, h, pid, insurance_payer_id="MCARE", insurance_member_id=MBI, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    insure(env, h, pid, "PLAN-N", "N1")
    new = fixed(env, h, claim, tmp_path, send_to="MCARE")
    assert [x[1] for x in segments(tmp_path, new["claim_id"]) if x[0] == "SBR"] == ["P"]
    assert seconds(env, h, eid) == [] and owes(env, h, pid) == (40, 0)


def test_two_plans_at_one_insurer_each_have_claims_of_their_own(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id="PLAN-A", second_member_id="A2", second_holder=MOM).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert s["status"] == "pending" and work(claim, s, CountingHouse(tmp_path)) == "accepted" and names(tmp_path, s["second_id"]) == ("1", None, "A2")
    mine = env["client"].get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()
    assert [i["as_second"] for i in mine["insurers"]] == [None]
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()                                    # nothing untrue has to be confirmed
    assert new["original_ref"] == mine["payer_number"]


def test_a_waiting_claim_stops_when_that_insurer_answers_another_one(env, h, tmp_path, visit):
    """Late answers on both sides: as the second insurer while a new first claim to it waits, and as the first one while a new second claim waits."""
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    v = taken_back(env, h, claim["claim_id"], tmp_path)
    assert edit(env, h, pid, **SWAP).status_code == 200
    new = correct(env, h, v["claim_id"], **body_of(claim), send_to="PLAN-B", not_on_file=True).json()
    assert press(env, h, s, "remit").json()["status"] == "paid"                                          # it had it after all
    r = env["client"].post(f"/claims/{new['claim_id']}/approve", headers=h["biller"])
    assert r.status_code == 409, r.text


def test_a_second_claim_stops_when_that_insurer_answers_as_the_first(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="error")                                                          # A may have it
    assert edit(env, h, pid, **SWAP).status_code == 200
    new = fixed(env, h, claim, tmp_path, send_to="PLAN-B", not_on_file=True)
    s = part_of(env, h, eid, new["claim_id"])
    assert (s["payer_id"], s["status"]) == ("PLAN-A", "review") and press(env, h, s, "send").status_code == 422
    s = again(env, h, s, not_on_file=True)
    assert remit(env, h, claim["claim_id"]).status_code == 200                                           # A had it
    due(env, eid)
    assert work(claim, s, house := CountingHouse(tmp_path)) == "review" and not house.calls


def test_a_plan_entered_after_the_first_insurer_paid_reaches_the_biller(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    for member in ("B1", "B2"):                                                                          # once, not at every correction
        assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id=member).status_code == 200
    [s] = seconds(env, h, eid)
    assert (s["payer_id"], s["status"], s["stands"], s["attention"]) == ("PLAN-B", "review", True, True) and "after the first insurer had paid" in s["status_detail"]
    assert owes(env, h, pid) == (0, 40) and work(claim, s, CountingHouse(tmp_path)) is None               # nobody is asked for the $40, and nothing goes out by itself
    assert work(claim, again(env, h, s), CountingHouse(tmp_path)) == "accepted" and names(tmp_path, s["second_id"])[2] == "B2"      # as the chart says now


def test_the_desk_is_not_told_to_collect_a_copay_the_second_insurer_is_asked_for(env, h, visit):
    pid, c = visit[0], env["client"]
    at = (dt.datetime.now(dt.UTC) + dt.timedelta(minutes=1)).isoformat()
    a = c.post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": pid, "provider_id": c.get("/providers", headers=h["frontdesk"]).json()[0]["user_id"], "starts_at": at}).json()
    of = lambda: next(x["second_payer"] for x in c.get(f"/appointments?date={a['starts_at'][:10]}", headers=h["frontdesk"]).json() if x["appointment_id"] == a["appointment_id"])      # noqa: E731
    assert of() == "PLAN-B"
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200 and of() is None


@pytest.mark.parametrize("space", [" ", "\u00a0", "\t"])
def test_spaces_around_a_payer_or_member_never_matter(env, h, visit, space):
    pid = visit[0]
    owner_rows(env, "UPDATE patients SET insurance_payer_id = %s, insurance_member_id = %s WHERE patient_id = %s RETURNING 1", f"PLAN-A{space}", f"{space}A1", pid)
    was = {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1", "insurance_holder": None, "second_payer_id": "PLAN-B", "second_member_id": "B1", "second_holder": None}
    r = edit(env, h, pid, second_payer_id=f"PLAN-C{space}", second_member_id=f"{space}C1", insurance_was=was)
    assert r.status_code == 200 and (r.json()["second_payer_id"], r.json()["second_member_id"]) == ("PLAN-C", "C1"), r.text


def test_a_waiting_claim_whose_plan_holder_changes_by_joining_is_held(env, h, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, insurance_holder=MOM, second_payer_id=None, second_member_id=None).status_code == 200
    joined(env, h, pid, namesake(env, h, pid, insurance_payer_id="PLAN-A", insurance_member_id="A1", insurance_holder={**MOM, "first_name": "Dad"}), insurer="other")
    row = claim_row(env, claim["claim_id"])
    assert row["clearinghouse_status"] == "review" and "through Dad" in row["status_detail"]


def test_the_second_claim_of_a_visit_nobody_knows_whose_it_was_waits(env, h, tmp_path):
    a, b = two(env, h, {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1", "second_payer_id": "PLAN-B", "second_member_id": "B1"}, {})
    j = joined(env, h, a, b)
    owner_rows(env, "INSERT INTO eligibility_checks (clinic_id, patient_id, active, copay, checked_at) SELECT clinic_id, patient_id, true, 40, now() + interval '1 hour' FROM patients WHERE patient_id = %s RETURNING 1", a)
    eid, _, _, body = new_visit(env["client"], h, pid=a)
    claim = env["client"].post(f"/encounters/{eid}/sign", headers=h["provider"], json=body).json()["claim"]
    finish(env, h, claim, tmp_path, to="paid")
    assert seconds(env, h, eid)[0]["status"] == "pending" and separate(env, h, j).status_code == 200
    [s], house = seconds(env, h, eid), CountingHouse(tmp_path)
    assert s["status"] == "review" and "whose visit" in s["status_detail"] and work(claim, s, house) is None and not house.calls
    assert owner_rows(env, "SELECT role FROM tasks WHERE encounter_id = %s AND title = 'Whose visit is the claim to the second insurer for?'", eid) == [{"role": "biller"}]


def test_a_second_claim_sent_in_the_other_family_members_name_is_named(env, h, tmp_path, visit):
    """Father and son share the plan and its member number; the claim says the son is the father."""
    pid, eid, claim = visit
    assert edit(env, h, pid, second_holder=MOM).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    j = joined(env, h, other := namesake(env, h, pid, insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1"), pid, insurer="kept")
    [s] = seconds(env, h, eid)
    assert work(claim, s, CountingHouse(tmp_path)) == "review" and work(claim, again(env, h, s), CountingHouse(tmp_path)) == "accepted"
    assert "PLAN-B B1" in "\n".join(separate(env, h, j).json()["stayed"]) and other


def test_a_plan_typed_while_two_charts_were_joined_is_asked_about(env, h):
    a, b = two(env, h, {}, {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1"})
    j = joined(env, h, a, b)
    assert edit(env, h, a, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    said = next(x for x in separate(env, h, j).json()["stayed"] if "PLAN-B" in x)
    assert "Ask whose it is" in said and "because it had come" not in said and insurance(env, h, a) == {}


# ---------- found by the third review ----------
def test_a_plan_entered_later_is_asked_only_for_what_is_still_owed(env, h, tmp_path, visit):
    """Two visits, one of them paid by the patient: one is asked about, and a changed member ID or an order swapped adds nothing."""
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    e2, _, _, body = new_visit(env["client"], h, pid=pid)
    finish(env, h, env["client"].post(f"/encounters/{e2}/sign", headers=h["provider"], json=body).json()["claim"], tmp_path, to="paid")
    assert pay(env, h, pid, 40).status_code == 201 and owes(env, h, pid) == (40, 0)
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    assert len(seconds(env, h, e2) + seconds(env, h, eid)) == 1 and owes(env, h, pid) == (0, 40)
    assert edit(env, h, pid, **SWAP).status_code == 200 and edit(env, h, pid, second_member_id="A9").status_code == 200 and len(seconds(env, h, e2) + seconds(env, h, eid)) == 1


def test_a_plan_that_comes_with_another_chart_reaches_the_biller(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    other = namesake(env, h, pid, insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1")
    joined(env, h, pid, other)
    [s] = seconds(env, h, eid)
    assert (s["payer_id"], s["status"]) == ("PLAN-B", "review") and owes(env, h, pid) == (0, 40)


def test_next_years_plan_is_not_offered_once_the_share_is_paid(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    assert edit(env, h, pid, insurance_payer_id="PLAN-N", insurance_member_id="N1").status_code == 200
    assert account(env, h, pid)["visits"][0]["could_go_to"] == "PLAN-N"
    assert pay(env, h, pid, 40).status_code == 201 and account(env, h, pid)["visits"][0]["could_go_to"] is None


def test_a_duplicate_at_the_first_insurer_means_that_it_got_the_claim(env, h, tmp_path, visit):
    """B was billed first, by mistake: no answer, sent again, refused. Once A has paid, B may have a claim."""
    pid, eid, claim = visit
    assert edit(env, h, pid, **SWAP).status_code == 200
    finish(env, h, claim, tmp_path, to="error")
    assert env["client"].post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
    assert worker.process(claim["clinic_id"], claim["claim_id"], Refuses(tmp_path)) == "rejected"
    assert edit(env, h, pid, insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    s = part_of(env, h, eid, fixed(env, h, claim, tmp_path, send_to="PLAN-A")["claim_id"])
    assert s["payer_id"] == "PLAN-B" and s["status"] == "review" and "as the first insurer" in s["status_detail"]


@pytest.mark.parametrize("answer", ["denied", "rejected"])
def test_refused_because_the_other_parents_plan_is_first(env, h, tmp_path, visit, monkeypatch, answer):
    """Both parents with one insurer: after the swap the corrected claim goes to the other plan, as a new claim."""
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id="PLAN-A", second_member_id="A2", second_holder=MOM).status_code == 200
    finish(env, h, claim, tmp_path, to="accepted" if answer == "denied" else "rejected")
    if answer == "denied":
        with monkeypatch.context() as m:
            m.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("denied", denial_code="CO-22", payer_claim_number="DEN-1"))
            assert remit(env, h, claim["claim_id"]).json()["clearinghouse_status"] == "denied"
    assert edit(env, h, pid, insurance_member_id="A2", insurance_holder=MOM, second_member_id="A1", second_holder=None).status_code == 200
    form = lambda c: env["client"].get(f"/claims/{c['claim_id']}", headers=h["biller"]).json()
    assert form(claim)["payer_number"] is None and not form(claim)["payer_processed"] and form(claim)["insurers"][0]["other_plan"]      # nothing of the other plan is filled in
    if answer == "denied":
        assert correct(env, h, claim["claim_id"], **body_of(claim), payer_claim_number="DEN-1").status_code == 422
    r = correct(env, h, claim["claim_id"], **body_of(claim))
    assert r.status_code == 201, r.text
    r = correct(env, h, r.json()["claim_id"], **body_of(claim))                                          # and once more: still a new claim
    assert r.status_code == 201 and (r.json()["member_id"], r.json()["frequency_code"]) == ("A2", "1"), r.text
    new = r.json()
    assert (new["member_id"], new["frequency_code"], new["original_ref"]) == ("A2", "1", None) 
    send(env, h, new, tmp_path)
    assert names(tmp_path, new["claim_id"])[2] == "A2" and remit(env, h, new["claim_id"]).json()["clearinghouse_status"] == "paid"
    s = part_of(env, h, eid, new["claim_id"])
    assert s["member_id"] == "A1" and s["status"] == "review"                                            # that plan has refused the visit once


def test_the_first_plans_number_is_not_offered_for_the_second_plan(env, h, tmp_path, visit):
    pid, eid, claim = visit
    assert edit(env, h, pid, second_payer_id="PLAN-A", second_member_id="A2", second_holder=MOM).status_code == 200
    finish(env, h, claim, tmp_path, to="paid")
    s = part_of(env, h, eid, fixed(env, h, claim, tmp_path)["claim_id"])
    assert (s["member_id"], s["status"]) == ("A2", "pending")                                            # A2 has never got a claim for this visit


def test_work_on_the_first_claim_leaves_the_tasks_about_the_second_insurer(env, h, tmp_path, visit):
    pid, eid, claim = visit
    paid_by_b(env, h, visit, tmp_path)
    old = taken_back(env, h, claim["claim_id"], tmp_path)
    task = lambda: owner_rows(env, "SELECT status FROM tasks WHERE encounter_id = %s AND title = 'The second insurer has an outdated claim'", eid)
    assert task() == [{"status": "open"}]
    new = correct(env, h, old["claim_id"], **body_of(claim)).json()
    assert approve(env, h, new["claim_id"]).status_code == 200
    finish(env, h, {**claim, "claim_id": new["claim_id"]}, tmp_path, to="error")
    assert env["client"].post(f"/claims/{new['claim_id']}/resubmit", headers=h["biller"]).status_code == 200
    assert task() == [{"status": "open"}]


def test_a_number_of_the_first_insurer_is_refused_for_the_second(env, h, tmp_path, visit):
    pid, eid, claim = visit
    paid_by_b(env, h, visit, tmp_path)
    new = fixed(env, h, claim, tmp_path)
    number = claim_row(env, new["claim_id"])["payer_claim_number"]
    r = press(env, h, part_of(env, h, eid, new["claim_id"]), "send", replaces=number)
    assert r.status_code == 422 and "is not from PLAN-B" in r.text
    old = taken_back(env, h, new["claim_id"], tmp_path)
    assert edit(env, h, pid, **SWAP).status_code == 200
    r = correct(env, h, old["claim_id"], **body_of(claim), send_to="PLAN-B", payer_claim_number=number)
    assert r.status_code == 422 and "is not from PLAN-B" in r.text


@pytest.mark.parametrize("ours", [False, True])
def test_a_late_answer_that_was_passed_on_is_kept(env, h, tmp_path, visit, ours):
    """Medicare had got the replaced claim after all, and has passed it on: nothing may go to that insurer unseen."""
    pid, eid, claim = visit
    insure(env, h, pid, "MCARE", MBI)
    finish(env, h, claim, tmp_path, to="error")
    assert edit(env, h, pid, second_payer_id=None, second_member_id=None).status_code == 200
    new = fixed(env, h, claim, tmp_path, not_on_file=True)
    if not ours:
        assert pay(env, h, pid, 40).status_code == 201                                                   # nothing is open, so nothing waits for the biller
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    before = owes(env, h, pid)
    r = remit(env, h, claim["claim_id"])
    assert r.status_code == 200 and part_of(env, h, eid, claim["claim_id"])["status"] == "forwarded" and owes(env, h, pid) == before
    assert len(owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND title = 'The second insurer may pay twice'", eid)) == ours
    if not ours:
        assert env["client"].post(f"/claims/{new['claim_id']}/second", headers=h["biller"]).json()["status"] == "review"
    s = press(env, h, part_of(env, h, eid, new["claim_id"]), "send")
    assert s.status_code == 422 and "may not have decided it" in s.text


def test_a_part_closed_by_hand_does_not_go_out_with_the_corrected_claim(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    assert work(claim, s, Refuses(tmp_path)) == "rejected" and press(env, h, s, "close", reason="B does not cover this", patient_owes=40).status_code == 200
    owner_rows(env, "UPDATE second_claims SET sent_at = NULL WHERE second_id = %s RETURNING 1", s["second_id"])      # closed before it was ever sent
    s = part_of(env, h, eid, fixed(env, h, claim, tmp_path)["claim_id"])
    assert s["status"] == "review" and "B does not cover this" in s["status_detail"]


def test_a_number_from_before_it_was_the_second_insurer_is_asked_about(env, h, tmp_path, visit, monkeypatch):
    """B got the visit first (and denied it), then as the second insurer, then the clinic makes it the first again."""
    pid, eid, claim = visit
    assert edit(env, h, pid, **SWAP).status_code == 200
    finish(env, h, claim, tmp_path, to="accepted")
    with monkeypatch.context() as m:
        m.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("denied", denial_code="CO-22", payer_claim_number="DEN-1"))
        assert remit(env, h, claim["claim_id"]).json()["clearinghouse_status"] == "denied"
    assert edit(env, h, pid, insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1").status_code == 200
    new = fixed(env, h, claim, tmp_path, send_to="PLAN-A")
    s = again(env, h, part_of(env, h, eid, new["claim_id"]), replaces="DEN-1")
    work(claim, s, CountingHouse(tmp_path))
    later = press(env, h, s, "remit").json()["payer_claim_number"]
    old = taken_back(env, h, new["claim_id"], tmp_path)
    assert edit(env, h, pid, **SWAP).status_code == 200
    r = correct(env, h, old["claim_id"], **body_of(claim), send_to="PLAN-B", payer_claim_number="DEN-1")
    assert r.status_code == 422 and later in r.text
    r = correct(env, h, old["claim_id"], **body_of(claim), send_to="PLAN-B", payer_claim_number=later)
    assert r.status_code == 201 and any(f"replaces claim {later}, which PLAN-B got as the second insurer" in x for x in r.json()["review_reasons"])


# ---------- found by the last check of these fixes ----------
SAME = {"insurance_payer_id": "PLAN-A", "insurance_member_id": "A1", "insurance_holder": None, "second_payer_id": "PLAN-A", "second_member_id": "A2", "second_holder": MOM}
SWAPPED = {**SAME, "insurance_member_id": "A2", "insurance_holder": MOM, "second_member_id": "A1", "second_holder": None}


def test_swapped_and_swapped_back_each_plan_keeps_its_own_number(env, h, tmp_path, visit, monkeypatch):
    pid, eid, claim = visit
    edit(env, h, pid, **SAME)
    finish(env, h, claim, tmp_path, to="accepted")
    with monkeypatch.context() as m:
        m.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: clearinghouse.Remittance("denied", denial_code="CO-22", payer_claim_number="DEN-1"))
        remit(env, h, claim["claim_id"])
    edit(env, h, pid, **SWAPPED)
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    approve(env, h, new["claim_id"])
    assert worker.process(claim["clinic_id"], new["claim_id"], Refuses(tmp_path)) == "rejected"
    edit(env, h, pid, **SAME)
    r = correct(env, h, new["claim_id"], **body_of(claim))
    assert r.status_code == 201 and (r.json()["member_id"], r.json()["frequency_code"], r.json()["original_ref"]) == ("A1", "7", "DEN-1"), r.text


def test_the_other_plan_may_still_have_the_claim(env, h, tmp_path, visit):
    pid, eid, claim = visit
    edit(env, h, pid, **SAME)
    finish(env, h, claim, tmp_path, to="error")
    new = correct(env, h, claim["claim_id"], **body_of(claim), not_on_file=True).json()
    approve(env, h, new["claim_id"])
    assert worker.process(claim["clinic_id"], new["claim_id"], Refuses(tmp_path)) == "rejected"          # "duplicate": the first one had arrived
    edit(env, h, pid, **SWAPPED)
    r = correct(env, h, new["claim_id"], **body_of(claim))
    assert r.status_code == 422 and "PLAN-A (member ID A1) got a claim" in r.text
    r = correct(env, h, new["claim_id"], **body_of(claim), not_on_file=True)
    assert r.status_code == 201 and (r.json()["member_id"], r.json()["frequency_code"]) == ("A2", "1")


@pytest.mark.parametrize("chart, payer, member", [({"second_payer_id": "PLAN-A", "second_member_id": "A2", "second_holder": MOM}, "PLAN-A", "A2"), (SWAP, "PLAN-B", "B1")])
def test_any_new_plan_beside_another_reaches_the_biller(env, h, tmp_path, visit, chart, payer, member):
    """A second plan at the same insurer; or the new one is the first, and the one that paid is now the second."""
    pid, eid, claim = visit
    edit(env, h, pid, second_payer_id=None, second_member_id=None)
    finish(env, h, claim, tmp_path, to="paid")
    assert edit(env, h, pid, **chart).status_code == 200
    assert [(s["payer_id"], s["member_id"], s["status"]) for s in seconds(env, h, eid)] == [(payer, member, "review")] and owes(env, h, pid) == (0, 40)


def test_a_plan_entered_during_a_correction_that_comes_to_nothing(env, h, tmp_path, visit):
    pid, eid, claim = visit
    edit(env, h, pid, second_payer_id=None, second_member_id=None)
    finish(env, h, claim, tmp_path, to="paid")
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1")
    assert env["client"].post(f"/claims/{new['claim_id']}/close", headers=h["biller"], json={"reason": "not needed"}).status_code == 200
    s = part_of(env, h, eid, claim["claim_id"])
    assert s["stands"] and work(claim, again(env, h, s), CountingHouse(tmp_path)) == "accepted"


def test_a_plan_typed_by_mistake_leaves_nothing_behind(env, h, tmp_path, visit):
    pid, eid, claim = visit
    none = {"second_payer_id": None, "second_member_id": None}
    edit(env, h, pid, **none)
    finish(env, h, claim, tmp_path, to="paid")
    before = attention(env, h)
    for _ in range(2):
        edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1")
        assert owes(env, h, pid) == (0, 40) and attention(env, h) == before + 1
        edit(env, h, pid, **none)
        assert owes(env, h, pid) == (40, 0) and attention(env, h) == before
    edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1")
    edit(env, h, pid, second_payer_id="PLAN-C", second_member_id="C1")                                   # B was a slip
    assert [s["payer_id"] for s in seconds(env, h, eid) if s["stands"]] == ["PLAN-C"]
    other = next(s for s in seconds(env, h, eid) if s["stands"])
    again(env, h, other)
    edit(env, h, pid, **none)                                                                            # once the biller has said yes, it is no longer only a question
    assert part_of(env, h, eid, claim["claim_id"])["stands"] and owes(env, h, pid) == (0, 40)


@pytest.mark.parametrize("kept_has_it", [False, True])
def test_a_plan_from_joining_goes_with_separating(env, h, tmp_path, visit, kept_has_it):
    pid, eid, claim = visit
    edit(env, h, pid, second_payer_id=None, second_member_id=None)
    finish(env, h, claim, tmp_path, to="paid")
    other = namesake(env, h, pid, insurance_payer_id="PLAN-A", insurance_member_id="A1", second_payer_id="PLAN-B", second_member_id="B1")
    a, b = (other, pid) if kept_has_it else (pid, other)
    j = joined(env, h, a, b)
    assert [s["status"] for s in seconds(env, h, eid)] == ["review"] and owes(env, h, a) == (0, 40)
    assert separate(env, h, j).status_code == 200 and owes(env, h, pid) == (40, 0)


def test_a_visit_that_the_patient_has_paid_is_not_asked_about(env, h, tmp_path, visit):
    pid, eid, claim = visit
    edit(env, h, pid, second_payer_id=None, second_member_id=None)
    finish(env, h, claim, tmp_path, to="paid")
    assert pay(env, h, pid, 40).status_code == 201
    assert edit(env, h, pid, second_payer_id="PLAN-B", second_member_id="B1").status_code == 200 and not seconds(env, h, eid)


def test_another_insurers_number_in_small_letters_is_refused_too(env, h, tmp_path, visit):
    pid, eid, claim = visit
    paid_by_b(env, h, visit, tmp_path)
    new = fixed(env, h, claim, tmp_path)
    number = claim_row(env, new["claim_id"])["payer_claim_number"]
    assert press(env, h, part_of(env, h, eid, new["claim_id"]), "send", replaces=number.lower()).status_code == 422


def test_after_a_take_back_the_other_plans_number_is_not_asked_for(env, h, tmp_path, visit):
    """Both plans at PLAN-A: A1 is billed again, and what A2 got as the second one is no claim of A1's."""
    pid, eid, claim = visit
    edit(env, h, pid, **SAME)
    finish(env, h, claim, tmp_path, to="paid")
    [s] = seconds(env, h, eid)
    work(claim, s, CountingHouse(tmp_path))
    press(env, h, s, "remit")
    old = taken_back(env, h, claim["claim_id"], tmp_path)
    r = correct(env, h, old["claim_id"], **body_of(claim))
    assert r.status_code == 201 and (r.json()["member_id"], r.json()["frequency_code"]) == ("A1", "1"), r.text
