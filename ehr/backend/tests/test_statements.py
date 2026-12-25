"""Statements and receipts on paper (migration 057). The rule: only what is certain is asked for, never more than the balance, and nobody has to keep count of who has had one.
Synthetic patients, stub clearinghouse, real PostgreSQL."""
import datetime as dt
import json
import os
import random
import threading
import uuid
from decimal import Decimal as D

import psycopg
import pytest

from app import db, worker

from tests.test_claim_corrections import approve, body_of, correct, finish, send
from tests.test_integrity import CountingHouse, clean_claim, h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_join_charts import joined, separate
from tests.test_patient_payments import account, owing, pay  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_second_insurer import press, seconds, visit  # noqa: F401
from tests.test_unanswered_claims import put, remit
from tests.test_writeoffs_self_pay import bill, forgive, rules, uninsured, void  # noqa: F401

DESK = "frontdesk"


def due(env, h, pid):
    """This patient's line on the Balances page."""
    return next((p for p in env["client"].get("/statements", headers=h[DESK]).json()["patients"] if p["patient_id"] == pid), None)


def page(env, h, pid):
    r = env["client"].get(f"/patients/{pid}/statement", headers=h[DESK])
    assert r.status_code == 200, r.text
    return r.json()


def one(env, h, pid, version=None, number=None, seen=None):
    """The Print button of the patient's page; `seen` = what stood on that screen (as it is now, unless it is older)."""
    r = env["client"].get(f"/patients/{pid}/statement", headers=h[DESK])
    seen = seen or (r.json() if r.status_code == 200 else {"printed": []})
    return env["client"].post(f"/patients/{pid}/statement", headers=h[DESK], json={"statement_id": number or str(uuid.uuid4()), "version": version or seen["page"]["version"],
                                                                                  "last": seen["printed"][0]["statement_id"] if seen["printed"] else None})


def printed(env, h, pid):
    r = one(env, h, pid)
    assert r.status_code == 200, r.text
    return r.json()


def batch(env, h, number=None, who=DESK):
    r = env["client"].post("/statements", headers=h[who], json={"batch": number or str(uuid.uuid4())})
    assert r.status_code == 200, r.text
    return r.json()


def mine(env, h, pid, got):
    """The pages of one patient out of a batch (other tests' patients are in it too)."""
    ids = {str(r["statement_id"]) for r in owner_rows(env, "SELECT statement_id FROM patient_statements WHERE patient_id = %s", pid)}
    return [p for p in got["pages"] if p["statement_id"] in ids]


def force(env, q, *args):
    """Straight into the database, past its locks: numbers and days a test cannot reach otherwise."""
    with psycopg.connect(env["owner"]) as o:
        o.execute("SET session_replication_role = replica")
        o.execute(q, args)


def days_ago(env, pid, n):
    """n days go by: everything that was printed and paid is that much older."""
    for table, column in (("patient_statements", "printed_at"), ("patient_payments", "taken_at")):
        force(env, f"UPDATE {table} SET {column} = {column} - make_interval(days => %s) WHERE patient_id = %s", n, pid)


def second_visit(env, h, tmp_path, pid, share):
    """Another signed visit of the same patient, decided by the insurer."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, pid=pid)
    claim = sign(c, h, eid, body).json()["claim"]
    if claim["clearinghouse_status"] == "review":
        assert approve(env, h, claim["claim_id"]).status_code == 200
    finish(env, h, claim, tmp_path, to="accepted")
    assert remit(env, h, claim["claim_id"]).status_code == 200
    put(env, claim["claim_id"], f"patient_responsibility = {share}")
    return eid, claim


# ---------- the statement ----------

def test_it_says_what_was_charged_paid_and_left_and_nothing_medical(env, h, owing):
    pid, eid, claim = owing
    force(env, "UPDATE billing_claims SET total_charges = 200, paid_amount = 120 WHERE claim_id = %s", claim["claim_id"])
    assert pay(env, h, pid, "15.50", note="copay, slept badly").status_code == 201
    s = page(env, h, pid)
    [v], p = s["page"]["visits"], s["page"]
    assert {k: v[k] for k in ("charged", "insurance", "taken_off", "part", "not_charged", "paid", "left")} == \
        {"charged": "200.00", "insurance": "120.00", "taken_off": "40.00", "part": "40.00", "not_charged": "0.00", "paid": "15.50", "left": "24.50"}
    assert p["ask"] == s["ask"] == "24.50" and s["due"] and not s["last"] and p["unknown"] == [] and p["replaces"] == []
    assert p["payments"] == []                                           # a first page: the table says what was paid
    words = json.dumps(p).lower()
    note = owner_rows(env, "SELECT icd10_codes, cpt_codes FROM billing_claims WHERE claim_id = %s", claim["claim_id"])[0]
    for word in [x["code"].lower() for k in note.values() for x in k] + ["slept", "glaucoma", "cataract", "1960", "m123", "diagnos"]:
        assert word not in words, word


def test_one_press_prints_who_is_due_and_then_nobody_for_30_days(env, h, owing):
    pid, _, _ = owing
    assert due(env, h, pid)["due"]
    got = batch(env, h)
    [p] = mine(env, h, pid, got)
    assert p["ask"] == "40.00" and got["left_out"] == 0
    d = due(env, h, pid)
    assert not d["due"] and d["last"] == {"day": db_today(env), "amount": "40.00", "too_much": False}
    assert batch(env, h)["pages"] == [] and env["client"].get("/statements", headers=h["biller"]).json()["due"] == 0
    days_ago(env, pid, 29)
    assert not due(env, h, pid)["due"]
    days_ago(env, pid, 1)
    assert due(env, h, pid)["due"] and mine(env, h, pid, batch(env, h))[0]["replaces"] == []


def db_today(env):
    return str(owner_rows(env, "SELECT (now() AT TIME ZONE 'UTC')::date AS d")[0]["d"])


def test_the_same_press_again_gives_the_same_pages(env, h, owing):
    """A lost answer, a closed print window, a paper jam."""
    pid, _, claim = owing
    number = str(uuid.uuid4())
    first = batch(env, h, number)
    assert batch(env, h, number) == first
    last = env["client"].get("/statements", headers=h[DESK]).json()["batches"][0]
    assert last["batch"] == number and last["pages"] == len(first["pages"]) and last["printed_by"]
    assert len(owner_rows(env, "SELECT 1 FROM patient_statements WHERE patient_id = %s", pid)) == 1
    # some of it was paid meanwhile: a new page, not the old number
    assert pay(env, h, pid, 10).status_code == 201
    again = batch(env, h, number)
    assert [p["ask"] for p in mine(env, h, pid, again)] == ["30.00"] and len(again["pages"]) == len(first["pages"])
    assert batch(env, h, number) == again
    assert pay(env, h, pid, 30).status_code == 201
    done = batch(env, h, number)
    assert mine(env, h, pid, done) == [] and done["left_out"] == 1


def test_two_desks_at_the_same_moment_print_everybody_once(env, h, owing):
    pid, _, _ = owing
    out = []
    ts = [threading.Thread(target=lambda: out.append(batch(env, h))) for _ in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sum(len(mine(env, h, pid, x)) for x in out) == 1 and len(out) == 4


def test_a_single_page_is_on_file_once_and_never_one_that_was_not_on_the_screen(env, h, owing):
    pid, _, _ = owing
    s, number = page(env, h, pid), str(uuid.uuid4())
    a, b = one(env, h, pid, s["page"]["version"], number), one(env, h, pid, s["page"]["version"], number)
    assert a.status_code == b.status_code == 200 and a.json()["ask"] == b.json()["ask"] == "40.00"
    assert len(page(env, h, pid)["printed"]) == 1
    assert pay(env, h, pid, 5).status_code == 201
    assert one(env, h, pid, s["page"]["version"]).status_code == 409
    assert one(env, h, str(uuid.uuid4()), "x").status_code == 404


def test_somebody_who_owes_nothing_gets_no_page(env, h, owing):
    pid, _, _ = owing
    assert pay(env, h, pid, 40).status_code == 201
    s = page(env, h, pid)
    assert s["page"] is None and s["ask"] == "0.00" and not s["due"] and due(env, h, pid) is None
    assert one(env, h, pid, "x").status_code == 409


# ---------- only what is certain ----------

def test_a_claim_nobody_has_decided_is_named_without_an_amount(env, h, owing, tmp_path):
    pid, _, _ = owing
    c = env["client"]
    eid, _, _, body = new_visit(c, h, pid=pid)
    claim = sign(c, h, eid, body).json()["claim"]
    s = page(env, h, pid)
    assert s["ask"] == "40.00" and [u["why"] for u in s["page"]["unknown"]] == ["We are still working on this bill."] and set(s["page"]["unknown"][0]) == {"day", "why"}
    for status in ("submitted", "accepted"):
        put(env, claim["claim_id"], f"clearinghouse_status = '{status}'")
        assert page(env, h, pid)["page"]["unknown"][0]["why"] == "Your insurance has not answered yet."
    for status in ("rejected", "error", "denied"):                       # the clinic has to do something: nobody can say yet what is left
        put(env, claim["claim_id"], f"clearinghouse_status = '{status}'")
        assert page(env, h, pid)["page"]["unknown"][0]["why"] == "We are still working on this bill."
    assert c.post(f"/claims/{claim['claim_id']}/close", headers=h["biller"], json={"reason": "too late to file"}).status_code == 200
    assert page(env, h, pid)["page"]["unknown"] == []


def test_a_correction_under_way_takes_the_amount_back_at_once(env, h, owing, tmp_path):
    """The patient holds a page over $40, and the claim it rests on is being corrected."""
    pid, _, claim = owing
    printed(env, h, pid)
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    assert float(account(env, h, pid)["balance"]) == 40                  # the balance still counts the old answer
    d = due(env, h, pid)
    assert d["ask"] == "0.00" and d["on_hold"] == "40.00" and d["due"] and d["takes_back"] and d["last"]["too_much"]
    [p] = mine(env, h, pid, batch(env, h))
    assert p["ask"] == "0.00" and p["visits"] == [] and p["replaces"] == [{"day": db_today(env), "amount": "40.00"}] and [u["why"] for u in p["unknown"]] == ["We are checking this bill again."]
    assert not due(env, h, pid)["due"]                                   # told once
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    put(env, new["claim_id"], "patient_responsibility = 25")
    d = due(env, h, pid)
    assert d["ask"] == "25.00" and d["due"] and not d["last"]["too_much"]      # certain again: at once, not in 30 days
    assert mine(env, h, pid, batch(env, h))[0]["ask"] == "25.00"


def test_a_corrected_claim_that_leaves_less_replaces_the_page_and_more_waits(env, h, owing):
    pid, _, claim = owing
    printed(env, h, pid)
    put(env, claim["claim_id"], "patient_responsibility = 55")           # more: the page they hold asks for nothing that is not owed
    assert not due(env, h, pid)["due"] and page(env, h, pid)["page"]["ask"] == "55.00"
    put(env, claim["claim_id"], "patient_responsibility = 30")
    d = due(env, h, pid)
    assert d["due"] and d["last"]["too_much"] and not d["takes_back"]
    p = printed(env, h, pid)
    assert p["ask"] == "30.00" and p["replaces"] == [{"day": db_today(env), "amount": "40.00"}]
    assert not due(env, h, pid)["due"]


def test_what_waits_for_a_second_insurer_is_not_asked_for(env, h, visit, tmp_path):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    assert float(account(env, h, pid)["waiting"]) == 40
    assert due(env, h, pid) is None and page(env, h, pid)["page"] is None
    assert [u["why"] for u in page(env, h, pid)["unknown"]] == ["We are waiting for your other insurance."]
    second_visit(env, h, tmp_path, pid, 0)
    owner_rows(env, "UPDATE second_claims SET status = 'paid', paid_amount = 28, patient_responsibility = 12, posted_at = now(), sent_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    [v] = page(env, h, pid)["page"]["visits"]
    paid = owner_rows(env, "SELECT paid_amount, total_charges FROM billing_claims WHERE claim_id = %s", claim["claim_id"])[0]
    assert v["left"] == "12.00" and D(v["insurance"]) == paid["paid_amount"] + 28 and D(v["taken_off"]) == paid["total_charges"] - paid["paid_amount"] - 40


def test_a_visit_billed_to_the_patient_and_what_the_clinic_forgives(env, h, uninsured, rules):
    pid, _, claim = uninsured
    force(env, "UPDATE billing_claims SET total_charges = 150 WHERE claim_id = %s", claim["claim_id"])
    assert page(env, h, pid)["page"] is None                             # in review: nobody has said what it costs
    rules(self_pay_discount=20)
    assert bill(env, h, claim["claim_id"], 120).status_code == 200
    [v] = page(env, h, pid)["page"]["visits"]
    assert (v["charged"], v["insurance"], v["taken_off"], v["part"], v["left"]) == ("150.00", None, "30.00", "120.00", "120.00")
    printed(env, h, pid)
    assert forgive(env, h, pid, 20).status_code == 201
    p = printed(env, h, pid)
    assert p["ask"] == "100.00" and p["visits"][0]["not_charged"] == "20.00" and p["replaces"][0]["amount"] == "120.00"
    assert p["payments"] == []                                           # a write-off is no payment


# ---------- payments, refunds, slips ----------

def test_payments_go_to_the_oldest_visit_and_a_slip_is_not_told(env, h, owing, tmp_path):
    pid, _, _ = owing
    second_visit(env, h, tmp_path, pid, 60)
    assert printed(env, h, pid)["ask"] == "100.00"
    assert pay(env, h, pid, 50).status_code == 201
    slip = pay(env, h, pid, 7).json()
    assert void(env, h, slip["payment_id"]).status_code == 201
    p = printed(env, h, pid)
    assert [(v["part"], v["paid"], v["left"]) for v in p["visits"]] == [("40.00", "40.00", "0.00"), ("60.00", "10.00", "50.00")] and p["ask"] == "50.00"      # also the visit that was paid off since the last page: where did my $50 go?
    assert [(x["amount"], x["taken_back"]) for x in p["payments"]] == [("50.00", None)]
    # one that stood on a page the patient holds, and is taken back now, is told
    y = next(x for x in account(env, h, pid)["payments"] if float(x["amount"]) == 50)
    assert void(env, h, y["payment_id"]).status_code == 201
    s = page(env, h, pid)
    assert s["page"]["ask"] == "100.00" and [(x["amount"], bool(x["taken_back"])) for x in s["page"]["payments"]] == [("50.00", True)] and not s["due"]


def test_paid_ahead_and_a_refund(env, h, owing):
    pid, _, _ = owing
    assert pay(env, h, pid, 70).status_code == 201
    assert page(env, h, pid)["page"] is None
    assert pay(env, h, pid, 50, kind="refund", note="paid twice").status_code == 201
    p = printed(env, h, pid)
    assert p["ask"] == "20.00" and p["visits"][0]["paid"] == "20.00" and p["payments"] == []
    assert pay(env, h, pid, 5).status_code == 201 and pay(env, h, pid, 5, kind="refund", note="wrong card").status_code == 201
    p = printed(env, h, pid)
    assert p["ask"] == "20.00" and [(x["kind"], x["amount"]) for x in p["payments"]] == [("payment", "5.00"), ("refund", "5.00")]
    assert pay(env, h, pid, 20).status_code == 201
    assert due(env, h, pid) is None                                      # paid what the page asked for: no letter, no new page


def test_paid_after_the_page_went_out_and_the_claim_is_paid_again(env, h, owing, tmp_path):
    """They paid the $40 of the page; then the corrected claim leaves $10. Nothing is asked for; the balance says that money is due back."""
    pid, _, claim = owing
    printed(env, h, pid)
    assert pay(env, h, pid, 40).status_code == 201
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    assert due(env, h, pid) is None
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    put(env, new["claim_id"], "patient_responsibility = 10")
    assert float(account(env, h, pid)["balance"]) == -30 and due(env, h, pid) is None and page(env, h, pid)["page"] is None


def test_money_given_back_does_not_reopen_a_page_that_was_paid(env, h, owing, tmp_path):
    """They paid the page. The corrected claim leaves $10 and the clinic refunds $30: no letter "please do not pay"."""
    pid, _, claim = owing
    printed(env, h, pid)
    assert pay(env, h, pid, 40).status_code == 201
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    put(env, new["claim_id"], "patient_responsibility = 10")
    assert pay(env, h, pid, 30, kind="refund", note="insurance paid more").status_code == 201
    assert float(account(env, h, pid)["balance"]) == 0 and due(env, h, pid) is None and page(env, h, pid)["page"] is None


def test_visits_stand_in_the_order_of_their_days(env, h, owing, tmp_path):
    """The insurer answered the older visit last."""
    pid, _, _ = owing
    eid, _ = second_visit(env, h, tmp_path, pid, 60)
    force(env, "UPDATE encounters SET date_of_service = date_of_service - 50 WHERE encounter_id = %s", eid)
    assert pay(env, h, pid, 10).status_code == 201
    assert [(v["part"], v["paid"]) for v in page(env, h, pid)["page"]["visits"]] == [("60.00", "10.00"), ("40.00", "0.00")]


def test_what_two_insurers_paid_is_one_number_when_a_person_settled_the_second(env, h, visit, tmp_path):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    owner_rows(env, "UPDATE second_claims SET status = 'closed', patient_responsibility = 8, closed_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    [v] = page(env, h, pid)["page"]["visits"]
    assert v["left"] == "8.00" and v["insurance"] is None and v["taken_off"] is None and D(v["together"]) == D(v["charged"]) - 8


# ---------- the same page again ----------

ADDRESS = {"address_line": "4 Elm St", "city": "Austin", "state": "TX", "zip": "78701"}


def test_the_letter_can_be_printed_again_with_the_address(env, h, owing):
    """The desk prints the letter that takes a page back, is told that the address is missing, enters it and prints again."""
    pid, _, claim = owing
    printed(env, h, pid)
    correct(env, h, claim["claim_id"], **body_of(claim))
    number = str(uuid.uuid4())
    [p] = mine(env, h, pid, batch(env, h, number))
    assert p["replaces"] and p["no_address"]
    assert env["client"].patch(f"/patients/{pid}", headers=h[DESK], json=ADDRESS).status_code == 200
    for _ in range(3):
        got = batch(env, h, number)
        [q] = mine(env, h, pid, got)
        assert q["replaces"] == p["replaces"] and q["to"][1:] == ["4 Elm St", "Austin, TX 78701"] and not q["no_address"] and got["left_out"] == 0
    # and from the patient's own page
    last = page(env, h, pid)
    assert last["page"] is None and last["printed"][0]["content"]["replaces"]
    r = one(env, h, pid, "whatever stands on the screen", str(last["printed"][0]["statement_id"]))
    assert r.status_code == 200 and r.json()["replaces"] == p["replaces"]


def test_printed_again_it_still_says_what_not_to_pay(env, h, owing):
    pid, _, claim = owing
    printed(env, h, pid)
    put(env, claim["claim_id"], "patient_responsibility = 30")
    number = str(uuid.uuid4())
    assert mine(env, h, pid, batch(env, h, number))[0]["ask"] == "30.00"
    put(env, claim["claim_id"], "patient_responsibility = 20")           # nobody knows whether the page over $30 went out: name both
    [p] = mine(env, h, pid, batch(env, h, number))
    assert p["ask"] == "20.00" and [x["amount"] for x in p["replaces"]] == ["40.00", "30.00"]


def test_a_single_page_again_after_it_was_paid(env, h, owing):
    """The answer was lost; the patient paid at the other desk; Print is pressed again."""
    pid, _, _ = owing
    s, number = page(env, h, pid), str(uuid.uuid4())
    assert one(env, h, pid, s["page"]["version"], number).status_code == 200
    assert pay(env, h, pid, 15).status_code == 201
    r = one(env, h, pid, s["page"]["version"], number)
    assert r.status_code == 200 and r.json()["ask"] == "25.00"
    assert pay(env, h, pid, 25).status_code == 201
    assert one(env, h, pid, s["page"]["version"], number).status_code == 409


def test_an_old_press_is_neither_offered_nor_printed_again(env, h, owing):
    pid, _, _ = owing
    old = str(uuid.uuid4())
    batch(env, h, old)
    force(env, "UPDATE patient_statements SET printed_at = printed_at - interval '4 days' WHERE batch = %s", old)
    assert old not in [b["batch"] for b in env["client"].get("/statements", headers=h[DESK]).json()["batches"]]
    assert env["client"].post("/statements", headers=h[DESK], json={"batch": old}).status_code == 409


def twenty_days_ago(env, pid, claim):
    """The visit and its page; the page went out ten days later."""
    force(env, "UPDATE encounters SET date_of_service = date_of_service - 20 WHERE encounter_id = %s", claim["encounter_id"])
    force(env, "UPDATE patient_statements SET printed_at = printed_at - interval '10 days', content = jsonb_set(content, '{visits,0,day}', to_jsonb((current_date - 20)::text)) WHERE patient_id = %s", pid)


def test_todays_copay_does_not_pay_the_page_of_another_visit(env, h, owing, tmp_path):
    """The page asks $40 for visit A. The copay of visit B comes in, then A is corrected to $10 and B decided with $30: who pays the page now pays $30 too much."""
    pid, _, claim = owing
    printed(env, h, pid)
    twenty_days_ago(env, pid, claim)
    assert pay(env, h, pid, 30, note="copay").status_code == 201
    second_visit(env, h, tmp_path, pid, 30)
    assert due(env, h, pid)["last"]["too_much"] is False and page(env, h, pid)["page"]["ask"] == "40.00"      # 40 + 30 - 30: the old page is still right
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    assert due(env, h, pid)["last"]["too_much"]
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    put(env, new["claim_id"], "patient_responsibility = 10")
    s = page(env, h, pid)
    assert s["due"] and s["last"]["too_much"] and s["page"]["ask"] == "10.00" and [x["amount"] for x in s["page"]["replaces"]] == ["40.00"]
    assert pay(env, h, pid, 10).status_code == 201                       # nothing is left, and they still hold the page: also then somebody hears of it
    assert due(env, h, pid)["takes_back"]


def test_a_page_that_was_paid_is_paid_whatever_comes_later(env, h, owing, tmp_path):
    pid, _, claim = owing
    printed(env, h, pid)
    assert pay(env, h, pid, 40).status_code == 201
    twenty_days_ago(env, pid, claim)
    second_visit(env, h, tmp_path, pid, 25)
    s = page(env, h, pid)
    assert s["page"]["ask"] == "25.00" and not s["last"]["too_much"] and not s["page"]["replaces"]


def test_who_paid_a_page_hears_nothing_when_that_claim_is_corrected_later(env, h, owing, tmp_path):
    """Page $40, paid $40; the next visit is decided; then the first claim goes into correction, and the money counts toward the other visit. No letter "please do not pay"."""
    pid, _, claim = owing
    printed(env, h, pid)
    assert pay(env, h, pid, 40).status_code == 201
    twenty_days_ago(env, pid, claim)
    second_visit(env, h, tmp_path, pid, 25)
    correct(env, h, claim["claim_id"], **body_of(claim))
    s = page(env, h, pid)
    assert not s["due"] and s["page"] is None and D(s["ask"]) == 0


def test_the_list_and_the_patients_page_agree_when_the_second_insurer_changes_something(env, h, visit, tmp_path):
    """Both visits waited for the second insurer. A page over $40 for the first one; two payments of $20 at the next visit; the other visit is decided; then the first one's claim is sent again."""
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    e2, _ = second_visit(env, h, tmp_path, pid, 30)
    force(env, "UPDATE encounters SET date_of_service = current_date - 90 WHERE encounter_id = %s", eid)
    a, b = (next(x for x in seconds(env, h, e) if not x["superseded_at"]) for e in (eid, e2))
    force(env, "UPDATE second_claims SET status = 'denied', sent_at = now(), posted_at = now() WHERE second_id = %s", a["second_id"])
    force(env, "UPDATE second_claims SET status = 'accepted', sent_at = now() WHERE second_id = %s", b["second_id"])
    assert press(env, h, a, "close", patient_owes="40", reason="the patient pays").status_code == 200
    assert printed(env, h, pid)["ask"] == "40.00"
    for _ in range(2):
        assert pay(env, h, pid, 20, note="copay").status_code == 201
    force(env, "UPDATE second_claims SET status = 'paid', paid_amount = 0, patient_responsibility = 30, posted_at = now() WHERE second_id = %s", b["second_id"])
    assert press(env, h, a, "send", not_on_file=True).status_code < 300
    s = page(env, h, pid)
    assert s["due"] and s["last"]["too_much"] and float(account(env, h, pid)["balance"]) == -10
    assert due(env, h, pid)["due"] and [x["amount"] for p in mine(env, h, pid, batch(env, h)) for x in p["replaces"]] == ["40.00"]


def test_the_same_press_a_third_time_after_the_amount_changed(env, h, owing):
    """Not another page each time: the newest one is shown instead."""
    pid, _, claim = owing
    seen, number = page(env, h, pid), str(uuid.uuid4())
    assert one(env, h, pid, number=number, seen=seen).status_code == 200
    put(env, claim["claim_id"], "patient_responsibility = 30")
    assert [one(env, h, pid, number=number, seen=seen).status_code for _ in range(3)] == [200, 409, 409] and len(page(env, h, pid)["printed"]) == 2


@pytest.mark.parametrize("newer", (0, 1))
def test_a_press_is_printed_again_after_two_of_its_charts_were_joined(env, h, owing, tmp_path, newer):
    """One of the two got a newer page at the desk in between; the page of the other may still lie in the jammed printer."""
    a = owing[0]
    b = another_chart(env, h, a)
    second_visit(env, h, tmp_path, b, 60)
    number = str(uuid.uuid4())
    batch(env, h, number)
    assert pay(env, h, (a, b)[newer], 5).status_code == 201
    printed(env, h, (a, b)[newer])
    joined(env, h, a, b)
    got = batch(env, h, number)
    assert [p["ask"] for p in mine(env, h, a, got)] == ["95.00"] and got["left_out"] == 0


def test_two_desks_on_one_patients_page_print_it_once(env, h, owing):
    pid, _, claim = owing
    printed(env, h, pid)
    put(env, claim["claim_id"], "patient_responsibility = 30")
    seen, out = page(env, h, pid), []
    ts = [threading.Thread(target=lambda: out.append(one(env, h, pid, seen=seen))) for _ in range(3)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(r.status_code for r in out) == [200, 409, 409] and "a moment ago" in next(r for r in out if r.status_code == 409).text
    assert next(r for r in out if r.status_code == 200).json()["replaces"] and len(page(env, h, pid)["printed"]) == 2
    seen = page(env, h, pid)
    batch(env, h)                                                        # nobody is due: nothing changes
    assert page(env, h, pid)["printed"][0]["statement_id"] == seen["printed"][0]["statement_id"]


def test_the_paper_jam_of_yesterday(env, h, owing):
    """From the patient's page a page or a letter can be printed again for three days, word for word; a changed one still says what the jammed one said."""
    pid, _, claim = owing
    yesterday = lambda: force(env, "UPDATE patient_statements SET printed_at = printed_at - interval '1 day' WHERE patient_id = %s", pid)      # noqa: E731
    printed(env, h, pid)
    put(env, claim["claim_id"], "patient_responsibility = 30")
    p = printed(env, h, pid)
    yesterday()
    s = page(env, h, pid)
    assert s["again"] == p["statement_id"] and one(env, h, pid, number=s["again"]).json() == p and [x["amount"] for x in p["replaces"]] == ["40.00"]
    put(env, claim["claim_id"], "patient_responsibility = 20")
    s = page(env, h, pid)
    assert s["again"] is None and [x["amount"] for x in s["page"]["replaces"]] == ["40.00", "30.00"]
    put(env, claim["claim_id"], "patient_responsibility = 40")           # as the first page said: "please pay $40, do not pay $40" helps nobody
    assert page(env, h, pid)["page"]["replaces"] == []
    correct(env, h, claim["claim_id"], **body_of(claim))
    letter = printed(env, h, pid)
    yesterday()
    s = page(env, h, pid)
    assert letter["ask"] == "0.00" and s["page"] is None and s["again"] == letter["statement_id"] and one(env, h, pid, "x", s["again"]).json() == letter
    for _ in range(3):
        yesterday()
    assert page(env, h, pid)["again"] is None


def test_nothing_to_print_again_once_it_is_paid(env, h, owing):
    pid, _, _ = owing
    printed(env, h, pid)
    assert page(env, h, pid)["again"]
    assert pay(env, h, pid, 40).status_code == 201
    s = page(env, h, pid)
    assert s["page"] is None and s["again"] is None


def test_every_press_of_the_last_days_can_be_printed_again(env, h, owing, tmp_path):
    pid, _, _ = owing
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    batch(env, h, first)
    b = another_chart(env, h, pid)
    second_visit(env, h, tmp_path, b, 20)
    batch(env, h, second)
    assert [x["batch"] for x in env["client"].get("/statements", headers=h[DESK]).json()["batches"]][:2] == [second, first]
    # who was handed a newer page at the desk since is not in the old press any more
    assert pay(env, h, pid, 10).status_code == 201
    printed(env, h, pid)
    got = batch(env, h, first)
    assert mine(env, h, pid, got) == [] and got["left_out"] == 1 and len(page(env, h, pid)["printed"]) == 2


# ---------- to whom ----------

def test_the_address_a_child_and_what_is_missing(env, h, owing):
    pid, _, _ = owing
    c = env["client"]
    assert page(env, h, pid)["no_address"] and len(page(env, h, pid)["page"]["to"]) == 1
    assert c.patch(f"/patients/{pid}", headers=h[DESK], json={"address_line": "4 Elm St", "city": "Austin", "state": "TX", "zip": "78701"}).status_code == 200
    s = page(env, h, pid)
    force(env, "UPDATE patients SET zip = NULL WHERE patient_id = %s", pid)
    assert page(env, h, pid)["no_address"]                               # without a ZIP code it does not arrive
    force(env, "UPDATE patients SET zip = '78701' WHERE patient_id = %s", pid)
    assert not s["no_address"] and s["page"]["to"][1:] == ["4 Elm St", "Austin, TX 78701"] and s["page"]["to"][0] == s["page"]["patient"]
    today = dt.date.fromisoformat(db_today(env))
    for born, child in ((today.replace(year=today.year - 18, day=min(today.day, 28)), today.day > 28), (dt.date(today.year - 9, 5, 5), True)):
        force(env, "UPDATE patients SET dob = %s WHERE patient_id = %s", born, pid)
        assert page(env, h, pid)["page"]["to"][0].startswith("Parent or guardian of ") == child, born


# ---------- receipts ----------

def test_a_receipt_at_any_time_and_one_that_was_taken_back_says_so(env, h, owing):
    pid, _, _ = owing
    c = env["client"]
    get = lambda y, who=DESK: c.get(f"/payments/{y}/receipt", headers=h[who])      # noqa: E731
    y = pay(env, h, pid, "12.50", method="check", note="no. 1021, bounced before").json()["payment_id"]
    r = get(y).json()
    assert (r["kind"], r["amount"], r["method"], r["taken_back"], r["day"]) == ("payment", "12.50", "check", None, db_today(env)) and r["number"] == y[:8].upper() and r["taken_by"] and r["patient"].startswith("Test Synth")
    assert "bounced" not in json.dumps(r) and r["clinic"]["name"]
    back = pay(env, h, pid, 2, kind="refund", note="too much").json()["payment_id"]
    assert (get(back).json()["kind"], get(back).json()["amount"]) == ("refund", "2.00")
    v = void(env, h, back).json()["payment_id"]
    assert get(back).json()["taken_back"] == db_today(env)
    off = forgive(env, h, pid, 1).json()["payment_id"]
    assert [get(x).status_code for x in (v, off, str(uuid.uuid4()))] == [404, 404, 404]
    assert get(y, "technician").status_code == 403


# ---------- two charts ----------

def test_joined_charts_hold_two_pages_until_the_next_one(env, h, owing, tmp_path):
    a = owing[0]
    who = env["client"].get(f"/patients/{a}", headers=h[DESK]).json()
    b = env["client"].post("/patients?confirm_new=true", headers=h[DESK], json={k: who[k] for k in ("first_name", "last_name", "dob", "insurance_payer_id", "insurance_member_id")}).json()["patient_id"]
    _, claim = second_visit(env, h, tmp_path, b, 60)
    printed(env, h, a), printed(env, h, b)
    join = joined(env, h, a, b)
    d = due(env, h, a)
    assert not d["due"] and d["ask"] == "100.00" and d["last"]["amount"] == "100.00"      # both pages together ask for exactly this
    put(env, claim["claim_id"], "patient_responsibility = 0")
    d = due(env, h, a)
    assert d["due"] and d["last"]["too_much"]
    p = printed(env, h, a)
    assert p["ask"] == "40.00" and [x["amount"] for x in p["replaces"]] == ["60.00", "40.00"]
    d = due(env, h, a)
    assert not d["due"] and d["last"]["amount"] == "40.00"               # the new page replaced both
    assert separate(env, h, join).status_code == 200
    tasks = owner_rows(env, "SELECT patient_id::text, detail FROM tasks WHERE title = 'A statement may name another person''s visits' AND patient_id = ANY (%s::uuid[])", [a, b])
    assert len(tasks) == 1 and "$40.00" in tasks[0]["detail"]
    assert page(env, h, a)["ask"] == "40.00" and len(page(env, h, b)["printed"]) == 1


def another_chart(env, h, pid):
    who = env["client"].get(f"/patients/{pid}", headers=h[DESK]).json()
    return env["client"].post("/patients?confirm_new=true", headers=h[DESK], json={k: who[k] for k in ("first_name", "last_name", "dob", "insurance_payer_id", "insurance_member_id")}).json()["patient_id"]


def test_three_charts_and_a_page_that_replaced_two(env, h, owing, tmp_path):
    a = owing[0]
    b, c = another_chart(env, h, a), another_chart(env, h, a)
    second_visit(env, h, tmp_path, b, 60), second_visit(env, h, tmp_path, c, 25)
    printed(env, h, a), printed(env, h, b)
    joined(env, h, a, b)
    assert printed(env, h, a)["ask"] == "100.00"
    printed(env, h, c)
    joined(env, h, a, c)
    d = due(env, h, a)
    assert d["ask"] == "125.00" and d["last"]["amount"] == "125.00" and not d["due"]


def test_a_payment_counts_for_the_page_of_its_own_chart(env, h, owing, tmp_path):
    """A holds an unpaid page over $40. B paid a page over $60 and holds a new one over $30. Joined; then A's $40 are not owed any more."""
    a, _, claim = owing
    b = another_chart(env, h, a)
    second_visit(env, h, tmp_path, b, 60)
    printed(env, h, a), printed(env, h, b), pay(env, h, b, 60)
    second_visit(env, h, tmp_path, b, 30)
    assert printed(env, h, b)["ask"] == "30.00"
    joined(env, h, a, b)
    assert not due(env, h, a)["due"]
    put(env, claim["claim_id"], "patient_responsibility = 0")
    d = due(env, h, a)
    assert d["ask"] == "30.00" and d["due"] and d["last"]["too_much"]


# ---------- on file for good ----------

def test_a_printed_page_cannot_be_changed_or_backdated(env, h, owing):
    pid, _, _ = owing
    printed(env, h, pid)
    clinic, user = (owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'frontdesk@demo.example'")[0][k] for k in ("clinic_id", "user_id"))
    for q in ("UPDATE patient_statements SET amount = 1", "DELETE FROM patient_statements", "INSERT INTO patient_statements (patient_id, amount, content, printed_at) VALUES (%(p)s, 1, '{}', now() - interval '9 days')",
              "INSERT INTO patient_statements (patient_id, amount, content, printed_by) VALUES (%(p)s, 1, '{}', gen_random_uuid())"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.scoped(clinic, user) as conn:
            conn.execute(q, {"p": pid})
    seen = owner_rows(env, "SELECT action FROM audit_logs WHERE table_name = 'patient_statements' AND record_id IN (SELECT statement_id::text FROM patient_statements WHERE patient_id = %s)", pid)
    assert "CREATE" in {r["action"] for r in seen}
    env["client"].get(f"/patients/{pid}/statement", headers=h[DESK])
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'patient_statements' AND action = 'READ' AND record_id IN (SELECT statement_id::text FROM patient_statements WHERE patient_id = %s)", pid)


# ---------- any order of steps ----------

def test_any_order_of_steps_never_asks_for_too_much(env, h, owing, tmp_path):
    """Random presses of a front desk, a biller and insurers. After each step, counted a second way from the plain rows: what the page asks for; and what the patient would have paid by following every page:
    a page that is not due never asks for more than is owed. SEED=n runs another order."""
    pid = owing[0]
    rng, c = random.Random(int(os.environ.get("SEED", 57))), env["client"]
    for share in (60, 25):
        second_visit(env, h, tmp_path, pid, share)
    force(env, "UPDATE encounters e SET date_of_service = current_date - 40 * (SELECT count(*)::int FROM encounters x WHERE x.patient_id = e.patient_id AND x.created_at > e.created_at) WHERE patient_id = %s", pid)
    hand = None                                                          # (what the last page asks for, the payments that were on file when it was printed, the visits it asks for)
    said = {"pages": 0, "letters": 0, "too much": 0}

    def account_again():
        """Per visit, oldest first: the newest version the insurer has decided, unless a newer one is open; less write-offs of that version. And the money."""
        certain = []
        for e in owner_rows(env, "SELECT encounter_id FROM encounters WHERE patient_id = %s ORDER BY date_of_service, encounter_id", pid):
            versions = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s ORDER BY created_at DESC", e["encounter_id"])
            if versions[0]["clearinghouse_status"] != "paid" and not versions[0]["closed_at"]:
                continue
            taken_back = {v["original_ref"] for v in versions if v["frequency_code"] == "8" and v["clearinghouse_status"] == "paid"}
            v = next((v for v in versions if v["clearinghouse_status"] == "paid" and v["frequency_code"] != "8" and v["payer_claim_number"] not in taken_back), None)
            if v:
                off = owner_rows(env, "SELECT coalesce(sum(amount), 0) AS x FROM patient_payments WHERE for_claim = %s", v["claim_id"])[0]["x"]
                certain.append((e["encounter_id"], max(v["patient_responsibility"] - off, D(0))))
        money = owner_rows(env, "SELECT coalesce(sum(amount), 0) AS x FROM patient_payments WHERE patient_id = %s AND method <> 'writeoff'", pid)[0]["x"]
        return certain, money

    def spread(certain, money):
        """What of the money each visit gets."""
        got = {}
        for e, share in certain:
            got[e] = max(min(money, share), D(0))
            money -= got[e]
        return got

    step = 0
    while step < 110 or said["pages"] < 5 and step < 400:
        step += 1
        live = rng.choice(owner_rows(env, "SELECT b.* FROM billing_claims b JOIN encounters e USING (encounter_id) WHERE e.patient_id = %s AND b.superseded_at IS NULL ORDER BY e.created_at, e.encounter_id", pid))
        do = rng.choice(["pay", "pay", "refund", "void", "void", "write off", "correct", "decide", "decide", "decide", "close", "print", "print", "batch", "month"])
        cid = live["claim_id"]
        if do in ("pay", "refund"):
            pay(env, h, pid, rng.choice([5, 10, 40, 90]), **({"kind": "refund", "note": "back"} if do == "refund" else {}))
        elif do == "void":
            rows = [y for y in account(env, h, pid)["payments"] if not y["voided"] and y["kind"] != "void"]
            rows and void(env, h, rng.choice(rows)["payment_id"])
        elif do == "write off":
            a = account(env, h, pid)
            left = [v for v in a["visits"] if float(v["share"]) > float(v["written_off"])]
            left and forgive(env, h, pid, rng.choice([5, 15]), who="admin", claim_id=rng.choice(left)["claim_id"])
        elif do == "correct" and live["clearinghouse_status"] == "paid":
            r = correct(env, h, cid, **body_of(live))
            assert r.status_code in (201, 409, 422), r.text
        elif do == "decide" and live["clearinghouse_status"] == "review":
            r = approve(env, h, cid)
            if r.status_code == 200:
                if worker.process(live["clinic_id"], cid, CountingHouse(tmp_path)) == "accepted" and remit(env, h, cid).status_code == 200:
                    put(env, cid, f"patient_responsibility = {rng.choice([0, 10, 40, 80])}")
        elif do == "close" and live["clearinghouse_status"] == "review":
            c.post(f"/claims/{cid}/close", headers=h["biller"], json={"reason": "given up"})
        elif do == "month" and hand:
            days_ago(env, pid, 31)
        s = page(env, h, pid)
        certain, money = account_again()
        want = max(sum(x for _, x in certain) - money, D(0))
        assert D(s["ask"]) == want, (step, do, s["ask"], want)
        assert D(s["ask"]) <= max(D(account(env, h, pid)["balance"]), D(0)), (step, do)
        if s["page"]:
            p = s["page"]
            assert sum(D(v["left"]) for v in p["visits"]) == D(p["ask"]) and all(D(v["part"]) - D(v["not_charged"]) - D(v["paid"]) == D(v["left"]) >= 0 for v in p["visits"])
        if hand:
            came = owner_rows(env, "SELECT coalesce(sum(amount), 0) AS x FROM patient_payments y WHERE patient_id = %s AND kind = 'payment' AND NOT payment_id = ANY (%s) AND NOT EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id)", pid, list(hand[1]))[0]["x"]
            then, now = spread(certain, sum(hand[1].values(), D(0))), spread(certain, money)
            single = hand[0] in [y["amount"] for y in owner_rows(env, "SELECT amount FROM patient_payments y WHERE patient_id = %s AND kind = 'payment' AND NOT payment_id = ANY (%s) AND NOT EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id)", pid, list(hand[1]))]
            came -= 0 if single else sum(max(now[e] - then[e], D(0)) for e in now if e not in hand[2])       # what went to other visits did not pay this page
            would_pay = max(hand[0] - max(came, D(0)), D(0))             # following the page they hold, with what they paid since; money given back does not reopen it
            assert (hand[0] > 0 and would_pay > want) == bool(s["last"]["too_much"]), (step, do, hand, money, want)
            said["too much"] += s["last"]["too_much"]
        if do == "print" and s["page"] or do == "batch" and s["due"]:
            got = [printed(env, h, pid)] if do == "print" else mine(env, h, pid, batch(env, h))
            assert len(got) == 1 and D(got[0]["ask"]) == want
            now = spread(certain, money)
            hand = (want, {y["payment_id"]: y["amount"] if y["method"] != "writeoff" else D(0) for y in owner_rows(env, "SELECT payment_id, amount, method FROM patient_payments WHERE patient_id = %s", pid)}, {e for e, x in certain if x > now[e]})
            said["pages" if want else "letters"] += 1
            assert not page(env, h, pid)["due"]
        elif do == "batch":
            assert mine(env, h, pid, batch(env, h)) == []
    print(said)
    assert said["pages"] >= 5
