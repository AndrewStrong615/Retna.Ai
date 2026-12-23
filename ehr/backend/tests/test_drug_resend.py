"""Resend, corrections and notes of other visits beside an injected drug: not too little asked, and not too much (written by an independent reviewer of charges.py)."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import charges, clearinghouse, worker
from tests.test_clean_claims import (AMD, CountingHouse, approve, auto, clean, clinic, code, drug_lines, env, first_time, given, h, new_visit, off, one, paid, price, proven, pytestmark,  # noqa: F401
                                     queue, say, sent, services, sign_confirming, sql, visit, why)
from tests.test_claim_corrections import body_of, correct
from tests.test_drug_history import YES, chart, dated, tasks, yes_and_sent


def rej(claim, tmp_path):
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path, clearinghouse.Result("rejected", "R", "member id"))) == "rejected"


def go(claim, tmp_path):
    return worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path))


def resend(c, h, claim):
    return c.post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"])


def test_two_claims_rejected_for_one_wrong_member_id(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a, b = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"], None
    b = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert auto(a) and auto(b)
    rej(a, tmp_path); rej(b, tmp_path)
    ra, rb = resend(clinic, h, a), resend(clinic, h, b)
    assert (ra.status_code, rb.status_code) == (200, 200)


def test_one_claim_rejected_for_a_wrong_member_id(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    rej(a, tmp_path)
    assert resend(clinic, h, a).status_code == 200 and go(a, tmp_path) == "accepted"


def test_rejected_while_a_later_visit_was_denied(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    rej(a, tmp_path)
    b = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    r = resend(clinic, h, a)
    assert r.status_code == 200


def test_resend_and_worker_in_a_circle(env, h, clinic, first_time, tmp_path):
    """Yes for both insurers exists. A claim's line made for DEMO1, the first attempt certainly did not arrive, chart -> DEMO2; worker: error; Resend is allowed; worker: error; ..."""
    pid = proven(env, h, clinic, tmp_path)
    chart(clinic, h, pid, "DEMO2")
    s2, w = yes_and_sent(env, h, clinic, pid, tmp_path)
    assert "first" in w
    chart(clinic, h, pid, "DEMO1")
    c = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert auto(c)

    class Down(CountingHouse):
        def submit(self, *a):
            raise clearinghouse.NotSent("down")
    assert worker.process(c["clinic_id"], c["claim_id"], Down(tmp_path)) == "pending"
    chart(clinic, h, pid, "DEMO2")
    out = []
    sql(env, "UPDATE billing_claims SET next_attempt_at = now() WHERE claim_id = %s", (c["claim_id"],))
    out.append(go(c, tmp_path))
    for _ in range(3):
        r = resend(clinic, h, c)
        out += [r.status_code, r.text[:120] if r.status_code != 200 else "", go(c, tmp_path)]
    assert out[-1] == "accepted" or 409 in out


def test_hold_answer_approve_goes(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    c = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    chart(clinic, h, pid, "DEMO2")
    assert go(c, tmp_path) == "review"
    assert say(env, h, c, **YES).status_code == 200
    r = approve(env, h, c["claim_id"]); assert r.status_code == 200, r.text
    assert go(c, tmp_path) == "accepted" and one(env, h, c)["payer_id"] == "DEMO2"
    assert not [t for t in tasks(clinic, h, pid) if "insurer" in t]


def test_hold_and_changed_back(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    c = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    chart(clinic, h, pid, "DEMO2")
    assert go(c, tmp_path) == "review"
    chart(clinic, h, pid, "DEMO1")
    r = [approve(env, h, c["claim_id"]) for _ in range(2)]
    assert 200 in [x.status_code for x in r] and go(c, tmp_path) == "accepted"


def test_hold_with_a_yes_and_changed_back(env, h, clinic, first_time, tmp_path):
    _, pid, s = visit(clinic, h, "Vabysmo")
    c = s["claim"]
    assert say(env, h, c, **YES).status_code == 200 and approve(env, h, c["claim_id"]).status_code == 200
    chart(clinic, h, pid, "DEMO2")
    assert go(c, tmp_path) == "review"
    one(env, h, c)                       # a look
    chart(clinic, h, pid, "DEMO1")
    assert say(env, h, c, **YES).status_code == 200
    r = approve(env, h, c["claim_id"]); assert r.status_code == 200, r.text
    assert go(c, tmp_path) == "accepted"


@pytest.mark.parametrize("st", ["rejected", "error"])
def test_send_to_another_than_the_chart(env, h, clinic, first_time, tmp_path, st):
    pid = proven(env, h, clinic, tmp_path)
    c = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    if st == "rejected":
        rej(c, tmp_path)
    else:
        assert worker.process(c["clinic_id"], c["claim_id"], CountingHouse(tmp_path, fail=True)) == "error"
    chart(clinic, h, pid, "DEMO2")
    assert resend(clinic, h, c).status_code == 409
    r = correct(env, h, c["claim_id"], **{**body_of(c), "send_to": "DEMO1", "not_on_file": True}); assert r.status_code == 201, r.text
    n = r.json()
    if n["to_do"]:
        assert say(env, h, n, **YES).status_code == 200
    a = approve(env, h, n["claim_id"]); assert a.status_code == 200, a.text
    assert go(n, tmp_path) == "accepted" and one(env, h, n)["payer_id"] == "DEMO1"


def test_send_to_the_new_insurer_and_back(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    c = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    rej(c, tmp_path)
    chart(clinic, h, pid, "DEMO2")
    for to in ("DEMO2", "DEMO1", "DEMO2"):
        r = correct(env, h, c["claim_id"], **{**body_of(c), "send_to": to, "not_on_file": True}); assert r.status_code == 201, r.text
        c = r.json()
    if c["to_do"]:
        assert say(env, h, c, **YES).status_code == 200
    a = approve(env, h, c["claim_id"]); assert a.status_code == 200, a.text
    assert go(c, tmp_path) == "accepted"
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert auto(now)


def test_old_rows(env, h, clinic, first_time, tmp_path):
    """Rows as the commit before wrote them: basis without the taken-off part, automatic lines without payer."""
    _, pid, s = visit(clinic, h, "Vabysmo")
    assert say(env, h, s["claim"], **YES).status_code == 200
    sent(env, h, s["claim"], tmp_path)
    c = one(env, h, s["claim"])
    lines = c["cpt_codes"]
    for x in lines:
        if "drug" in x:
            x["basis"] = hashlib.md5(json.dumps([0, [["Vabysmo", "", ""]]]).encode()).hexdigest()[:12]
    sql(env, "SET session_replication_role = replica; UPDATE billing_claims SET cpt_codes = '%s'::jsonb WHERE claim_id = '%s'" % (json.dumps(lines).replace("'", "''").replace("%", "%%"), c["claim_id"]))
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert auto(now)


def checkup(c, h, pid, text):
    eid, _, _, body = new_visit(c, h, text, pid=pid)
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, r.json()


@pytest.mark.parametrize("extra", ["Macula fluid free, continue Vabysmo every 8 weeks.", "Her daughter will bring her for the next injection.", "Transport brings her to every injection.", "Macula is fluid free on Vabysmo.", "Husband brought her in for the injection.", "",
                                   "Injection OD done, not a sample.", "Vabysmo injected OD, artificial tears samples given.", "Vabysmo for her right eye.", "After the injection she had mild pain."])
def test_the_same_harmless_sentence_at_every_injection(env, h, clinic, first_time, tmp_path, extra):
    pid = proven(env, h, clinic, tmp_path)
    asked = []
    for i in range(5):
        s, w = yes_and_sent(env, h, clinic, pid, tmp_path, text=AMD.format("Vabysmo") + " " + extra)
        asked.append(w)
    assert not any(asked[1:])                                            # never every second visit either


@pytest.mark.parametrize("before", ["Vabysmo for her right eye.", "She was nervous like butter about the Vabysmo.", "After the injection she had mild pain."])
@pytest.mark.parametrize("fact", ["The Vabysmo was a free sample from the rep.", "Half of the dose leaked out."])
def test_every_doubtful_sentence_is_shown_not_only_the_first(env, h, clinic, first_time, tmp_path, before, fact):
    """A yes to a harmless sentence billed the free sample of the next one."""
    pid = proven(env, h, clinic, tmp_path)
    c = visit(clinic, h, "Vabysmo", AMD.format("Vabysmo") + f" {before} {fact}", pid=pid)[2]["claim"]
    assert not auto(c) and why(c).count(fact[:-1]) == 1


def test_a_long_sentence_is_shown_whole(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    long = "vabysmo right eye today " + "and the macula looks better than last time " * 20 + "and we used a free sample from the rep"
    assert why(visit(clinic, h, "Vabysmo", AMD.format("Vabysmo") + " " + long, pid=pid)[2]["claim"]).count("free sample from the rep") == 1


@pytest.mark.parametrize("extra", ["Accredo ships it, bring her back in six weeks for the next injection.", "Bring her back in six weeks with the Vabysmo.", "Bring her back in six weeks, the study covers the Vabysmo.", "Return in six weeks with the Vabysmo.",
                                   "Bring her back in six weeks and she is to have the Vabysmo in hand."])
def test_she_brings_it_next_time_said_at_a_checkup(env, h, clinic, first_time, tmp_path, extra):
    pid = proven(env, h, clinic, tmp_path)
    checkup(clinic, h, pid, f"Macula OD dry. IOP 15 OD. Assessment: wet AMD OD, stable. Plan: observe. {extra}")
    assert not auto(visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"])


@pytest.mark.parametrize("extra", ["Macula fluid free, continue Vabysmo every 8 weeks.", "Patient received the flu shot at the pharmacy.", "Her daughter will bring her for the next injection."])
def test_a_harmless_sentence_at_a_checkup_between(env, h, clinic, first_time, tmp_path, extra):
    pid = proven(env, h, clinic, tmp_path)
    asked = []
    for i in range(3):
        checkup(clinic, h, pid, f"Macula OD dry. IOP 15 OD. Assessment: wet AMD OD, stable. Plan: return 4 weeks. {extra}")
        asked.append(yes_and_sent(env, h, clinic, pid, tmp_path)[1])
    assert not asked[-1]


@pytest.mark.parametrize("reason", ["no referral on file, not worth an appeal", "filed too late"])
def test_closing_an_old_denied_claim(env, h, clinic, first_time, tmp_path, reason):
    pid = proven(env, h, clinic, tmp_path)
    s = [visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"] for _ in range(5)]
    assert all(auto(x) for x in s)
    for x in s:
        sent(env, h, x, tmp_path)
    sql(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', paid_amount = 0, posted_at = now(), payer_claim_number = 'I1' WHERE claim_id = %s", (s[0]["claim_id"],))
    assert clinic.post(f"/claims/{s[0]['claim_id']}/close", headers=h["biller"], json={"reason": reason}).status_code == 200
    n = tasks(clinic, h, pid).count(charges.NOT_OURS)
    assert n == 0


@pytest.mark.parametrize("st", ["review", "paid", "denied"])
def test_ordinary_correction_makes_no_task_and_no_question(env, h, clinic, first_time, tmp_path, st):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"] if st == "review" else [])[2]["claim"]
    if st != "review":
        sent(env, h, a, tmp_path)
    b = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]; sent(env, h, b, tmp_path)
    if st == "paid":
        paid(env, a)
    if st == "denied":
        sql(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', paid_amount = 0, posted_at = now(), payer_claim_number = 'I1' WHERE claim_id = %s", (a["claim_id"],))
    x = one(env, h, a)
    r = correct(env, h, a["claim_id"], **{**body_of(x, icd10_codes=[{"code": "H35.3212", "description": "", "eye": "OD"}]), "reason": "the stage of the disease was wrong"})
    assert r.status_code == 201, r.text
    assert charges.NOT_OURS not in tasks(clinic, h, pid)
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    if st != "denied":
        assert auto(now)


def test_bill_patient_with_a_reason(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]["claim"]
    price(env, h, "92083", 5)
    b = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]; assert auto(b); sent(env, h, b, tmp_path)
    x = one(env, h, a)
    amount = x["self_pay"]["amount"] if x.get("self_pay") else None
    r = clinic.post(f"/claims/{a['claim_id']}/bill-patient", headers=h["biller"], json={"reason": "her pharmacy supplies the drug since October, she pays the visit", "amount": amount, "not_insured": True})
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)
    assert charges.NOT_OURS in tasks(clinic, h, pid)


def test_two_eyes_one_drug_auto_left_dropped_as_sample(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    both = {"procedures": [code("67028", ["50"])], "icd10_codes": [{"code": "H35.3231", "description": "", "eye": "OU"}]}
    a = visit(clinic, h, ["Vabysmo", "Vabysmo"], pid=pid, billing=both)[2]["claim"]
    sent(env, h, a, tmp_path); paid(env, a)
    x = one(env, h, a)
    cpt = [dict(c, modifiers=["RT"]) if c["code"] == "67028" else c for c in x["cpt_codes"]]
    r = correct(env, h, a["claim_id"], **{**body_of(x, cpt_codes=cpt), "reason": "left eye was the foundation's drug, they supply all from now on"})
    assert r.status_code == 201, r.text
    n = r.json()
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)
    off(clinic, h, given(clinic, h, pid, eye="OS")[0], "the left eye was not injected")
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]


@pytest.mark.parametrize("which", ["void", "close"])
def test_two_drugs_reason_about_one(env, h, clinic, first_time, tmp_path, which):
    """OD Vabysmo, OS Eylea, both proven and by themselves; ended."""
    pid = proven(env, h, clinic, tmp_path)
    s = visit(clinic, h, "Eylea", AMD.format("Eylea"), pid=pid)[2]["claim"]
    assert say(env, h, s, code="J0178", units=2).status_code == 200; sent(env, h, one(env, h, s), tmp_path)
    both = {"procedures": [code("67028", ["50"])], "icd10_codes": [{"code": "H35.3231", "description": "", "eye": "OU"}]}
    a = visit(clinic, h, ["Vabysmo", "Eylea"], pid=pid, billing=both)[2]["claim"]
    b = visit(clinic, h, "Eylea", AMD.format("Eylea"), pid=pid)[2]["claim"]; assert auto(b); sent(env, h, b, tmp_path)
    sent(env, h, a, tmp_path)
    paid(env, a)
    if which == "close":
        sql(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', paid_amount = 0 WHERE claim_id = %s", (a["claim_id"],))
    r = clinic.post(f"/claims/{a['claim_id']}/{which}", headers=h["biller"], json={"reason": "the Eylea was a sample"}); assert r.status_code in (200, 201), r.text
    assert tasks(clinic, h, pid).count(charges.NOT_OURS) == 1
    for d in ("Vabysmo", "Eylea"):
        n = visit(clinic, h, d, AMD.format(d), pid=pid)[2]["claim"]
        assert not auto(n), d


def test_reason_does_not_grow(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]["claim"]
    for i in range(5):
        assert say(env, h, a, not_billed=f"reason {i}").status_code == 200
        r = clinic.post(f"/claims/{a['claim_id']}/close", headers=h["biller"], json={"reason": f"closing {i}"}); assert r.status_code == 200, r.text
        r = correct(env, h, a["claim_id"], **{**body_of(one(env, h, a)), "reason": f"again {i}"}); assert r.status_code == 201, r.text
        a = r.json()
    sizes = []
    for i in range(6):
        price(env, h, "92083", 10 + i)
        x = one(env, h, a); sizes.append(len(str(x["to_do"])))
    assert len(set(sizes)) == 1
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]


def test_rows_of_all_kinds(env, h, clinic, first_time, tmp_path):
    """to_do 'said' as a string; visits without claim; amendment without findings; empty transcript."""
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]["claim"]
    sql(env, """SET session_replication_role = replica; UPDATE billing_claims SET cpt_codes = (SELECT jsonb_agg(x) FROM jsonb_array_elements(cpt_codes) x WHERE NOT x ? 'drug'), to_do = '[{"kind":"drug","drug":["x"],"given":"Vabysmo","name":"Intravitreal injection","eye":"OD","why":"w","again":true,"said":"an old string"}]' WHERE claim_id = '%s'""" % a["claim_id"])
    eid, _ = checkup(clinic, h, pid, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.")
    assert clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The pharmacy ships the Vabysmo."}).status_code == 201
    sql(env, "SET session_replication_role = replica; UPDATE notes SET transcript = NULL WHERE encounter_id = '%s'; DELETE FROM billing_claims WHERE encounter_id = '%s'" % (eid, eid))
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert "an old string" in why(now) and "ships" in why(now)


def test_many_at_once(env, h, clinic, first_time, tmp_path):
    """Close, answer, correct and void at visits of one patient at the same moment: no 500."""
    for round_ in range(4):
        pid = proven(env, h, clinic, tmp_path)
        s = [visit(clinic, h, "Vabysmo", pid=pid, add=["92083"] if i in (1, 3) else [])[2]["claim"] for i in range(6)]
        for i in (0, 2, 4, 5):
            sent(env, h, s[i], tmp_path)
            paid(env, s[i]) if i in (0, 4) else sql(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', paid_amount = 0, posted_at = now(), payer_claim_number = 'I1' WHERE claim_id = %s", (s[i]["claim_id"],))
        cl, hb = env["client"], h["biller"]
        x5 = one(env, h, s[5])
        jobs = [lambda: cl.post(f"/claims/{s[0]['claim_id']}/void", headers=hb, json={"reason": "sample"}), lambda: say(env, h, s[1], not_billed="sample"), lambda: cl.post(f"/claims/{s[2]['claim_id']}/close", headers=hb, json={"reason": "sample"}),
                lambda: say(env, h, s[3], not_billed="sample too"), lambda: cl.post(f"/claims/{s[4]['claim_id']}/void", headers=hb, json={"reason": "sample"}),
                lambda: correct(env, h, s[5]["claim_id"], **{**body_of(x5, cpt_codes=[code("92012")]), "reason": "sample"}), lambda: price(env, h, "92083", 10 + round_)]
        with ThreadPoolExecutor(7) as ex:
            res = [f.result() for f in [ex.submit(j) for j in jobs]]
        assert all(r.status_code < 500 for r in res)


@pytest.mark.parametrize("x", ["Genentech will provide the Vabysmo free of charge from January.", "Her Vabysmo is free of cost to us from now on, the company sends it."])
def test_free_of_charge(env, h, clinic, first_time, tmp_path, x):
    pid = proven(env, h, clinic, tmp_path)
    checkup(clinic, h, pid, f"Macula OD dry. IOP 15 OD. Assessment: wet AMD OD, stable. Plan: return 4 weeks. {x}")
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now), now["clearinghouse_status"]


@pytest.mark.parametrize("x", ["Beginning in January her specialty pharmacy ships the Vabysmo.", "As of January the specialty pharmacy ships her Vabysmo.", "Specialty pharmacy takes over her Vabysmo in the new year.", "This was our last own Vabysmo, the pharmacy ships it after the holidays.",
                               "Specialty pharmacy to supply Vabysmo effective January 1.", "Once approved, the specialty pharmacy ships the Vabysmo."])
def test_answered_yes_today_but_the_note_speaks_of_january(env, h, clinic, first_time, tmp_path, x):
    pid = proven(env, h, clinic, tmp_path)
    s, w = yes_and_sent(env, h, clinic, pid, tmp_path, text=AMD.format("Vabysmo") + " " + x)
    assert w
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now), now["clearinghouse_status"]


def test_way_out_of_two_rejected(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]; b = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    rej(a, tmp_path); rej(b, tmp_path)
    r = correct(env, h, a["claim_id"], **body_of(a)); assert r.status_code == 201, r.text
    n = r.json()
    assert say(env, h, n, **YES).status_code == 200
    assert approve(env, h, n["claim_id"]).status_code == 200 and go(n, tmp_path) == "accepted"
    r = resend(clinic, h, b)
    assert r.status_code == 200 and go(b, tmp_path) == "accepted"


def test_rejected_in_a_row_and_the_older_one_resent_first(env, h, clinic, first_time, tmp_path):
    """Wrong member ID since New Year: V2 by itself, rejected; V3 asked and answered yes, rejected too. ID fixed; Resend, oldest first."""
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]; rej(a, tmp_path)
    b = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert say(env, h, b, **YES).status_code == 200 and approve(env, h, b["claim_id"]).status_code == 200
    rej(b, tmp_path)
    r = resend(clinic, h, a)
    r2 = resend(clinic, h, b); go(b, tmp_path)
    r3 = resend(clinic, h, a)
    assert r.status_code == 200


def test_resend_waits_for_an_open_question(env, h, clinic, first_time, tmp_path):
    """V2 by itself, rejected (member ID). V3: a note with an odd word waits for the biller. ID fixed, Resend V2."""
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    b = visit(clinic, h, "Vabysmo", AMD.format("Vabysmo") + " The Vabysmo went in like butter.", pid=pid)[2]["claim"]
    assert why(b)
    rej(a, tmp_path)
    r = resend(clinic, h, a)
    assert r.status_code == 409 and "is still open" in r.text                # what is asked there may hold here too


def test_resend_after_a_checkup_note(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]; rej(a, tmp_path)
    checkup(clinic, h, pid, "Macula OD dry. IOP 15 OD. Assessment: wet AMD OD, stable. Plan: return 4 weeks. Patient received the flu shot at the pharmacy.")
    r = resend(clinic, h, a)
    assert r.status_code == 200


def test_circle_way_out(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    c = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]

    class Down(CountingHouse):
        def submit(self, *a):
            raise clearinghouse.NotSent("down")
    assert worker.process(c["clinic_id"], c["claim_id"], Down(tmp_path)) == "pending"
    chart(clinic, h, pid, "DEMO2")
    sql(env, "UPDATE billing_claims SET next_attempt_at = now() WHERE claim_id = %s", (c["claim_id"],))
    assert go(c, tmp_path) == "error"
    x = one(env, h, c)
    r = resend(clinic, h, c)
    r = correct(env, h, c["claim_id"], **body_of(c))
    r = correct(env, h, c["claim_id"], **{**body_of(c), "not_on_file": True}); assert r.status_code == 201, r.text
    n = r.json()
    assert say(env, h, n, **YES).status_code == 200 and approve(env, h, n["claim_id"]).status_code == 200 and go(n, tmp_path) == "accepted"


def test_doubled_quote(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    checkup(clinic, h, pid, "Macula OD dry. IOP 15 OD. Assessment: wet AMD OD, stable. Plan: return 4 weeks. Specialty pharmacy ships the Vabysmo from now on.")
    w = why(visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"])
    assert w.count("Specialty pharmacy ships") == 1


def test_insurer_removed_while_pending(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    c = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    chart(clinic, h, pid, None)
    assert go(c, tmp_path) == "review"
    chart(clinic, h, pid, "demo1 ")
    r = approve(env, h, c["claim_id"])
    r = approve(env, h, c["claim_id"]) if r.status_code != 200 else r
    assert r.status_code == 200, r.text
    assert go(c, tmp_path) == "accepted"


def test_long_reasons(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]["claim"]
    for i in range(8):
        r = clinic.post(f"/claims/{a['claim_id']}/close", headers=h["biller"], json={"reason": f"{i} " + "x\u201d\u2019 y" * 99}); assert r.status_code == 200, r.text
        r = correct(env, h, a["claim_id"], **{**body_of(one(env, h, a)), "reason": f"again {i}"}); assert r.status_code == 201, r.text
        a = r.json()
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert say(env, h, now, **YES).status_code == 200 and approve(env, h, now["claim_id"]).status_code == 200


def test_yes_each_time_with_denials(env, h, clinic, first_time, tmp_path):
    """Asked again although nothing new was said: V2 not billed; V3.. yes and sent; no further question."""
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]["claim"]
    assert say(env, h, a, not_billed="syringe broke").status_code == 200
    w = [yes_and_sent(env, h, clinic, pid, tmp_path)[1] for _ in range(4)]
    price(env, h, "92083", 5)
    assert approve(env, h, a["claim_id"]).status_code == 200 and go(a, tmp_path) == "accepted"
    w += [yes_and_sent(env, h, clinic, pid, tmp_path)[1] for _ in range(2)]
    assert w[0] and not any(w[1:])


def test_taken_off_and_typed_again_then_closed(env, h, clinic, first_time, tmp_path):
    """V2 by itself and sent. Treatment off ('company gave it, and will from now on'), typed in again. V3?"""
    pid = proven(env, h, clinic, tmp_path); dated(env, pid, 30)
    e2, _, s2 = visit(clinic, h, "Vabysmo", pid=pid); a = s2["claim"]; sent(env, h, a, tmp_path)
    off(clinic, h, next(t for t in given(clinic, h, pid) if t["encounter_id"] == e2), "typed for the wrong eye")
    day = str(one(env, h, a)["date_of_service"])
    clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": day, "drug": "Vabysmo"}).raise_for_status()
    w1 = why(visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]["claim"])
    assert w1


# ---------- what a looser rule let through once ----------

CK = "Macula OD dry. IOP 15 OD. Assessment: wet AMD OD, stable. Plan: return 4 weeks. "


@pytest.mark.parametrize("x", ["Patient will bring in her own Vabysmo from now on.", "Patient brings Vabysmo from home.", "She will bring Vabysmo with her next time.", "Vabysmo is no longer buy and bill.",
    "Insurance does not allow buy-and-bill for Vabysmo from January.", "The next Vabysmo will be brought in by the patient."])
def test_the_patient_brings_it_or_buy_and_bill_ends(env, h, clinic, first_time, tmp_path, x):
    pid = proven(env, h, clinic, tmp_path)
    checkup(clinic, h, pid, CK + x)
    assert not auto(visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"])


@pytest.mark.parametrize("x", ["Daughter brought her for the injection with her Vabysmo.", "Daughter brought her to the clinic with her Vabysmo."])
def test_brought_her_with_her_drug(env, h, clinic, first_time, tmp_path, x):
    pid = proven(env, h, clinic, tmp_path)
    assert not auto(visit(clinic, h, "Vabysmo", AMD.format("Vabysmo") + " " + x, pid=pid)[2]["claim"])


@pytest.mark.parametrize("how", ["lot", "note", "amend", "note2", "amend2", "yes_then_amend"])
def test_resend_later_visit_open_with_words(env, h, clinic, first_time, tmp_path, how):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]; assert auto(a)
    t = AMD.format("Vabysmo") + {"note": " The rep left us two Vabysmo.", "note2": " Genentech gave us the Vabysmo for this patient, all of them this year."}.get(how, "")
    e, _, s = visit(clinic, h, "Vabysmo", t, pid=pid, lot="SAMPLE FROM REP" if how == "lot" else None, add=["92083"])
    if how.startswith("amend"):
        assert clinic.post(f"/encounters/{e}/amend", headers=h["provider"], json={"text": {"amend": "The Vabysmo was a gift of the company.", "amend2": "Vabysmo came from the rep, as did the last one."}[how]}).status_code == 201
    if how == "yes_then_amend":
        visit3 = visit(clinic, h, "Vabysmo", AMD.format("Vabysmo") + " The Vabysmo went in like butter.", pid=pid, add=["92083"]); e, s = visit3[0], visit3[2]
        assert say(env, h, s["claim"], **YES).status_code == 200
        assert clinic.post(f"/encounters/{e}/amend", headers=h["provider"], json={"text": "The Vabysmo came from the rep."}).status_code == 201
    b = one(env, h, s["claim"])
    rej(a, tmp_path)
    r = resend(clinic, h, a)
    out = go(a, tmp_path) if r.status_code == 200 else None
    assert r.status_code == 409

def test_resend_yes_moved_to_other_insurer(env, h, clinic, first_time, tmp_path):
    _, pid, s1 = visit(clinic, h, "Vabysmo"); v1 = s1["claim"]
    assert say(env, h, v1, **YES).status_code == 200; sent(env, h, v1, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]; assert auto(a)
    rej(a, tmp_path)
    sql(env, "UPDATE billing_claims SET clearinghouse_status='denied', paid_amount=0, posted_at=now(), payer_claim_number='I1' WHERE claim_id=%s", (v1["claim_id"],))
    chart(clinic, h, pid, "DEMO2")
    r = correct(env, h, v1["claim_id"], **{**body_of(one(env, h, v1)), "send_to": "DEMO2", "not_on_file": True}); assert r.status_code == 201, r.text
    n = r.json(); assert say(env, h, n, **YES).status_code == 200
    assert approve(env, h, n["claim_id"]).status_code == 200 and go(n, tmp_path) == "accepted"
    chart(clinic, h, pid, "DEMO1")
    new = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    r = resend(clinic, h, a)
    assert r.status_code == 409


SEQ = ["notbilled", "close", "void", "drop", "off", "closeplain", "supplynote", "lotfill"]
@pytest.mark.parametrize("how", SEQ)
@pytest.mark.parametrize("also", [False, True])
def test_resend_must_refuse(env, h, clinic, first_time, tmp_path, how, also):
    pid = proven(env, h, clinic, tmp_path)
    a = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    e, _, s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"] if how == "notbilled" else []); b = s["claim"]
    if how != "notbilled": sent(env, h, b, tmp_path)
    if also:
        z = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]["claim"]
    rej(a, tmp_path)
    if how == "notbilled": assert say(env, h, b, not_billed="gift").status_code == 200
    if how in ("close", "closeplain"):
        sql(env, "UPDATE billing_claims SET clearinghouse_status='denied', paid_amount=0, posted_at=now(), payer_claim_number='I1' WHERE claim_id=%s", (b["claim_id"],))
        assert clinic.post(f"/claims/{b['claim_id']}/close", headers=h["biller"], json={"reason": "it was refused" if how == "closeplain" else "gift"}).status_code == 200
    if how == "void":
        paid(env, b); assert clinic.post(f"/claims/{b['claim_id']}/void", headers=h["biller"], json={"reason": "how it is still open"}).status_code in (200, 201)
    if how == "drop":
        paid(env, b)
        r = correct(env, h, b["claim_id"], **{**body_of(one(env, h, b), cpt_codes=[code("92012")]), "reason": "was refused"}); assert r.status_code == 201, r.text
    t = next(t for t in given(clinic, h, pid) if t["encounter_id"] == e)
    if how == "off": off(clinic, h, t, "was refused")
    if how == "supplynote": checkup(clinic, h, pid, CK + "Specialty pharmacy ships the Vabysmo from now on.")
    if how == "lotfill": assert clinic.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"lot": "SAMPLE FROM REP"}).status_code == 200
    r = resend(clinic, h, a)
    assert r.status_code == 409


@pytest.mark.parametrize("reason,want", [("sample", 1), ("not acquired by the clinic", 1), ("filed too late", 0), ("goodwill unit, no invoice for it", 1)])
def test_the_task_about_later_claims_follows_the_reason(env, h, clinic, first_time, tmp_path, reason, want):
    pid = proven(env, h, clinic, tmp_path)
    s = [visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"] for _ in range(2)]
    for x in s: sent(env, h, x, tmp_path)
    paid(env, s[0])
    r = clinic.post(f"/claims/{s[0]['claim_id']}/void", headers=h["biller"], json={"reason": reason}); assert r.status_code in (200, 201)
    assert tasks(clinic, h, pid).count(charges.NOT_OURS) == want
