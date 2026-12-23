"""What a patient's other visits say about an injected drug, as sequences over several visits (written by an independent reviewer of charges.py)."""
import psycopg
import pytest

from app import charges, clearinghouse, worker
from tests.test_clean_claims import (AMD, CountingHouse, approve, auto, clean, clinic, code, drug_lines, env, first_time, given, h, new_visit, off, one, paid, price, proven, pytestmark,  # noqa: F401
                                     queue, say, sent, services, sign_confirming, sql, visit, why)
from tests.test_claim_corrections import body_of, correct

NO = "specialty pharmacy sends it from now on"
YES = {"code": "J2777", "units": 60}


def chart(c, h, pid, ins):
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": ins, "insurance_member_id": "M9"}).raise_for_status()


def dated(env, pid, days):
    """Every visit of this patient so far moves `days` back, with its treatments."""
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("UPDATE encounters SET date_of_service = date_of_service - %s WHERE patient_id = %s", (days, pid))
        conn.execute("UPDATE treatments SET done_on = done_on - %s WHERE patient_id = %s", (days, pid))


def show(x):
    return x["clearinghouse_status"], drug_lines(x), [(t["kind"], t.get("why") or t.get("code"), t.get("first"), t.get("again")) for t in x["to_do"]], [d["reason"] for d in x["drugs_unbilled"]]


def answer(env, h, claim, i, **body):
    box = one(env, h, claim)["drugs"][i]
    return env["client"].post(f"/claims/{claim['claim_id']}/drug", headers=h["biller"], json={"drug": box["drug"], "given": box["given"], "asked": box["asked"], **({"single_dose": True} if "code" in body else {}), **body})


def tasks(c, h, pid):
    return [t["title"] for t in c.get("/tasks", headers=h["biller"]).json() if t["patient_id"] == pid]


def yes_and_sent(env, h, clinic, pid, tmp_path, drug="Vabysmo", **k):
    s = visit(clinic, h, drug, pid=pid, **k)[2]
    w = why(s["claim"])
    if w:
        r = say(env, h, s["claim"], **YES)
        assert r.status_code == 200, r.text
    sent(env, h, one(env, h, s["claim"]), tmp_path)
    return s, w


def test_lot_of_a_treatment_typed_in_again(env, h, clinic, first_time, tmp_path):
    """V2's treatment was typed in again by the technician; amended harmlessly; V3 yes; then V2's lot reads SAMPLE."""
    pid = proven(env, h, clinic, tmp_path)
    dated(env, pid, 30)
    e2, _, s2 = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])                 # waits: no price for 92083
    off(clinic, h, next(t for t in given(clinic, h, pid) if t["encounter_id"] == e2), "typed for the wrong eye")
    r = clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": str(one(env, h, s2["claim"])["date_of_service"]), "drug": "Vabysmo"})
    assert r.status_code == 201, r.text
    hand = r.json()[0]["treatment_id"]
    price(env, h, "92083", 5)
    assert say(env, h, s2["claim"], **YES).status_code == 200
    sent(env, h, one(env, h, s2["claim"]), tmp_path)
    assert clinic.post(f"/encounters/{e2}/amend", headers=h["provider"], json={"text": "Macula drier than in the fall."}).status_code == 201
    s3, w = yes_and_sent(env, h, clinic, pid, tmp_path)
    assert "changed since" in w
    assert clinic.post(f"/treatments/{hand}/fill", headers=h["technician"], json={"lot": "SAMPLE FROM REP"}).status_code == 200
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)


def test_lot_of_a_signed_treatment_the_same_with_a_signed_treatment_is_asked(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    e2, _, s2 = visit(clinic, h, "Vabysmo", pid=pid)
    sent(env, h, s2["claim"], tmp_path)
    clinic.post(f"/encounters/{e2}/amend", headers=h["provider"], json={"text": "Macula drier than in the fall."})
    yes_and_sent(env, h, clinic, pid, tmp_path)
    t = next(t for t in given(clinic, h, pid) if t["encounter_id"] == e2)
    assert clinic.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"lot": "SAMPLE FROM REP"}).status_code == 200
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)


def test_second_reason_of_a_visit_with_two_drug_entries(env, h, clinic, first_time, tmp_path):
    """V2: right eye not billed (dropped), left eye (name misspelt) billed. V3 yes in spite of 'dropped'. Then V2's left eye: pharmacy sends it from now on. V4?"""
    pid = proven(env, h, clinic, tmp_path)
    both = {"procedures": [code("67028", ["50"])], "icd10_codes": [{"code": "H35.3231", "description": "", "eye": "OU"}]}
    s2 = visit(clinic, h, ["Vabysmo", "Vabismo"], pid=pid, add=["92083"], billing=both)[2]
    box = one(env, h, s2["claim"])["drugs"]
    i, j = [k for k, d in enumerate(box) if d["given"] == "Vabysmo"][0], [k for k, d in enumerate(box) if d["given"] == "Vabismo"][0]
    assert answer(env, h, s2["claim"], i, not_billed="the syringe fell on the floor").status_code == 200
    r = answer(env, h, s2["claim"], j, **YES); assert r.status_code == 200, r.text                                      # noqa: E702
    s3, w = yes_and_sent(env, h, clinic, pid, tmp_path)
    assert "fell on the floor" in w
    assert answer(env, h, s2["claim"], j, not_billed=NO).status_code == 200
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now) and NO in why(now)


def test_a_reason_longer_than_160_letters(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
    long = "Spoke with the front desk and with Dr. Lee about the injection of this visit, and we went over the chart, the drug log and the refrigerator count together on Monday; "
    assert say(env, h, s2["claim"], not_billed=long + "one syringe broke, so nothing is billed this once").status_code == 200
    s3, w = yes_and_sent(env, h, clinic, pid, tmp_path)
    assert say(env, h, s2["claim"], not_billed=long + "the drug is a sample and all the next ones will be too").status_code == 200
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)


@pytest.mark.parametrize("st", ["rejected", "error"])
def test_a_refused_claim_sent_again_after_the_drug_was_said_not_ours(env, h, clinic, first_time, tmp_path, st):
    """V1 yes, V2 yes?, V3 by itself and rejected by the clearinghouse; V2 is now said to be the pharmacy's; the biller presses Resend on V3."""
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
    s3 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    assert auto(s3["claim"])
    house = CountingHouse(tmp_path, clearinghouse.Result("rejected", "R", "member id")) if st == "rejected" else CountingHouse(tmp_path, fail=True)
    assert worker.process(s3["claim"]["clinic_id"], s3["claim"]["claim_id"], house) == st
    assert say(env, h, s2["claim"], not_billed="the patient's specialty pharmacy has been sending it since October").status_code == 200
    r = clinic.post(f"/claims/{s3['claim']['claim_id']}/resubmit", headers=h["biller"])
    assert r.status_code == 409 or charges.NOT_OURS in tasks(clinic, h, pid)


@pytest.mark.parametrize("how", ["void", "close", "drop"])
def test_later_claims_when_the_earlier_one_is_taken_back_as_a_sample(env, h, clinic, first_time, tmp_path, how):
    """The task 'was this claim's drug the clinic's own' exists for an answer; the same words said while closing, dropping or taking back?"""
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    sent(env, h, s2["claim"], tmp_path)
    s3 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    assert auto(s3["claim"])
    sent(env, h, s3["claim"], tmp_path)
    if how == "close":
        sql(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', paid_amount = 0, posted_at = now(), payer_claim_number = 'I1' WHERE claim_id = %s", (s2["claim"]["claim_id"],))
        assert clinic.post(f"/claims/{s2['claim']['claim_id']}/close", headers=h["biller"], json={"reason": "her pharmacy has been sending the Vabysmo since October"}).status_code == 200
    else:
        paid(env, s2["claim"])
        if how == "void":
            assert clinic.post(f"/claims/{s2['claim']['claim_id']}/void", headers=h["biller"], json={"reason": "her pharmacy has been sending the Vabysmo since October"}).status_code == 201
        else:
            assert correct(env, h, s2["claim"]["claim_id"], **{**body_of(s2["claim"], cpt_codes=[code("92012")]), "reason": "her pharmacy has been sending the Vabysmo since October"}).status_code == 201
    assert charges.NOT_OURS in tasks(clinic, h, pid)


def test_insurer_changes_between_signing_and_sending(env, h, clinic, first_time, tmp_path):
    """V2's line is written by itself for DEMO1 and waits for the worker; the front desk changes the insurer; the worker sends it to DEMO2, where nobody ever said yes."""
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    assert auto(s2["claim"]) and s2["claim"]["clearinghouse_status"] == "pending"
    chart(clinic, h, pid, "DEMO2")
    r = worker.process(s2["claim"]["clinic_id"], s2["claim"]["claim_id"], CountingHouse(tmp_path))
    got = one(env, h, s2["claim"])
    assert not (r == "accepted" and got["payer_id"] == "DEMO2" and drug_lines(got))


def test_a_yes_for_one_insurer_proves_the_other(env, h, clinic, first_time, tmp_path):
    """V1: yes while DEMO1 is on the chart, approved; insurer becomes DEMO2 before the worker sends. V2 for DEMO2 by itself?"""
    _, pid, s1 = visit(clinic, h, "Vabysmo")
    assert say(env, h, s1["claim"], **YES).status_code == 200
    assert approve(env, h, s1["claim"]["claim_id"]).status_code == 200
    chart(clinic, h, pid, "DEMO2")
    assert worker.process(s1["claim"]["clinic_id"], s1["claim"]["claim_id"], CountingHouse(tmp_path)) == "review"       # the yes was for DEMO1
    assert approve(env, h, s1["claim"]["claim_id"]).status_code == 409 and not drug_lines(one(env, h, s1["claim"]))         # asked again for DEMO2
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)


@pytest.mark.parametrize("where", ["dictated", "amended"])
def test_said_at_a_visit_without_an_injection(env, h, clinic, first_time, tmp_path, where):
    pid = proven(env, h, clinic, tmp_path)
    said = "Her insurance now makes a specialty pharmacy ship the Vabysmo to us."
    eid, _, note, body = new_visit(clinic, h, "Macula OD dry. Assessment: wet AMD OD, stable. Plan: return 4 weeks for Vabysmo. " + (said if where == "dictated" else ""), pid=pid)
    r = sign_confirming(clinic, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    if where == "amended":
        assert clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": said}).status_code == 201
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)


def test_yes_this_time_but_the_note_says_not_next_time(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Vabysmo", AMD.format("Vabysmo") + " From the next visit on her specialty pharmacy ships the drug.", pid=pid)[2]
    assert say(env, h, s2["claim"], **YES).status_code == 200
    sent(env, h, one(env, h, s2["claim"]), tmp_path)
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)


@pytest.mark.parametrize("how", ["close", "void"])
def test_why_a_claim_ended_after_it_was_corrected_without_the_injection(env, h, clinic, first_time, tmp_path, how):
    """The reason said when it was closed or taken back; then the exam alone is billed. Is the reason still told at the next visit?"""
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    sent(env, h, s2["claim"], tmp_path)
    if how == "close":
        sql(env, "UPDATE billing_claims SET clearinghouse_status = 'denied', paid_amount = 0, posted_at = now(), payer_claim_number = 'I1' WHERE claim_id = %s", (s2["claim"]["claim_id"],))
        assert clinic.post(f"/claims/{s2['claim']['claim_id']}/close", headers=h["biller"], json={"reason": "the Vabysmo was a free sample"}).status_code == 200
        last = s2["claim"]
    else:
        paid(env, s2["claim"])
        last = clinic.post(f"/claims/{s2['claim']['claim_id']}/void", headers=h["biller"], json={"reason": "the Vabysmo was a free sample"}).json()
        sent(env, h, last, tmp_path)
        sql(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 0, posted_at = now() WHERE claim_id = %s", (last["claim_id"],))
    r = correct(env, h, last["claim_id"], **{**body_of(s2["claim"], cpt_codes=[code("92012")]), "reason": "exam only"})
    assert r.status_code == 201, r.text
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)
    assert "free sample" in why(now)


def test_eylea_hd_taken_back_as_the_companys(env, h, clinic, first_time, tmp_path):
    """Eylea yes; Eylea HD yes, then taken back: 'the company supplies all her aflibercept'; Eylea again."""
    _, pid, s1 = visit(clinic, h, "Eylea", AMD.format("Eylea"))
    assert say(env, h, s1["claim"], code="J0178", units=2).status_code == 200
    sent(env, h, s1["claim"], tmp_path)
    s2 = visit(clinic, h, "Eylea HD", AMD.format("Eylea HD"), pid=pid)[2]
    assert not auto(s2["claim"])
    assert say(env, h, s2["claim"], code="J0177", units=8).status_code == 200
    sent(env, h, one(env, h, s2["claim"]), tmp_path)
    paid(env, s2["claim"])
    assert clinic.post(f"/claims/{s2['claim']['claim_id']}/void", headers=h["biller"], json={"reason": "the company supplies all her aflibercept"}).status_code == 201
    now = visit(clinic, h, "Eylea", AMD.format("Eylea"), pid=pid)[2]["claim"]
    assert not auto(now)


def test_not_billed_with_another_name_on_the_chart(env, h, clinic, first_time, tmp_path):
    """The chart says Avastin by mistake; the biller: 'wrong drug on the chart, it was a Vabysmo sample'."""
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Avastin", pid=pid)[2]
    assert say(env, h, s2["claim"], not_billed="wrong drug on the chart, it was a free Vabysmo sample").status_code == 200
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now)


def test_two_visits_on_one_day(env, h, clinic, first_time, tmp_path):
    """Two visits of one day (retina and glaucoma): the by-hand treatment of that day belongs to both claims?"""
    pid = proven(env, h, clinic, tmp_path)
    dated(env, pid, 30)
    ea, _, a = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])
    eb, _, b = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"], billing={"procedures": [code("67028", ["LT"])], "icd10_codes": [{"code": "H35.3231", "description": "", "eye": "OU"}]})
    for e in (ea, eb):
        off(clinic, h, next(t for t in given(clinic, h, pid) if t["encounter_id"] == e), "again")
    for eye in ("OD", "OS"):
        assert clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": eye, "done_on": str(one(env, h, a["claim"])["date_of_service"]), "drug": "Vabysmo"}).status_code == 201
    x, y = one(env, h, a["claim"]), one(env, h, b["claim"])
    assert not {i for d in x["drugs"] for i in d["drug"]} & {i for d in y["drugs"] for i in d["drug"]}


def test_four_visits_speak_against_it(env, h, clinic, first_time, tmp_path):
    """The cap of three: the fourth reason must come at the next visit, then silence."""
    pid = proven(env, h, clinic, tmp_path)
    for i in range(5):
        s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
        assert say(env, h, s["claim"], not_billed=f"reason number {i}").status_code == 200
    seen = []
    for _ in range(4):
        s, w = yes_and_sent(env, h, clinic, pid, tmp_path)
        seen.append(w)
    assert all(any(f"reason number {i}" in w for w in seen) for i in range(5)) and not seen[2] and not seen[3]


def test_removed_and_typed_in_again_twice(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    dated(env, pid, 30)
    e2, _, s2 = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])
    assert say(env, h, s2["claim"], not_billed=NO).status_code == 200
    day = str(one(env, h, s2["claim"])["date_of_service"])
    off(clinic, h, next(t for t in given(clinic, h, pid) if t["encounter_id"] == e2), "x wrong")
    for _ in range(2):
        r = clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": day, "drug": "Vabysmo"}).json()[0]
        got = one(env, h, s2["claim"])
        assert not drug_lines(got) and NO in why(got), show(got)
        off(clinic, h, r, "wrong again")
    r = correct(env, h, s2["claim"]["claim_id"], **body_of(got, cpt_codes=[code("92012")])).json()
    r = correct(env, h, r["claim_id"], **body_of(r, cpt_codes=[code("92012", ["25"]), code("67028", ["RT"])]))
    assert r.status_code == 201, r.text
    clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": day, "drug": "Vabysmo"})
    got = one(env, h, r.json())
    assert not drug_lines(got)


def test_answers_to_different_drugs_are_not_mixed_up(env, h, clinic, first_time, tmp_path):
    """Right eye Vabysmo billed, left eye Avastin 'free sample'; insurer changes: what is told about the Vabysmo?"""
    both = {"procedures": [code("67028", ["50"])], "icd10_codes": [{"code": "H35.3231", "description": "", "eye": "OU"}]}
    _, pid, s = visit(clinic, h, ["Vabysmo", "Avastin"], add=["92083"], billing=both)
    box = one(env, h, s["claim"])["drugs"]
    i = [k for k, d in enumerate(box) if d["given"] == "Vabysmo"][0]
    assert answer(env, h, s["claim"], i, **YES).status_code == 200
    assert answer(env, h, s["claim"], 1 - i, not_billed="Avastin came as a free sample").status_code == 200
    chart(clinic, h, pid, "DEMO2")
    price(env, h, "J2777", 39)                                                     # any refresh
    got = one(env, h, s["claim"])
    assert "Avastin came as" not in why(got)


# ---------- a claim closed or corrected while its question was open ----------

SAID = "free sample, nothing to bill for the drug"


def closed_and_corrected(env, h, clinic, claim):
    assert clinic.post(f"/claims/{claim['claim_id']}/close", headers=h["biller"], json={"reason": SAID}).status_code == 200
    r = correct(env, h, claim["claim_id"], **{**body_of(one(env, h, claim)), "reason": "exam and injection are still billed"})
    assert r.status_code == 201, r.text
    return r.json()


def test_the_closed_visit_itself(env, h, clinic, first_time, tmp_path):
    """V1 asks the first question; closed as a free sample; corrected so that exam and injection are billed. V2 (another day) is the clinic's own. V1's claim then?"""
    _, pid, s1 = visit(clinic, h, "Vabysmo")
    dated(env, pid, 30)
    c2 = closed_and_corrected(env, h, clinic, s1["claim"])
    s2, w = yes_and_sent(env, h, clinic, pid, tmp_path)
    a = approve(env, h, c2["claim_id"]); b = approve(env, h, c2["claim_id"])                                    # noqa: E702
    now = one(env, h, c2)
    assert not auto(now), "the drug closed as a free sample is billed by itself"


def test_the_visit_after_it(env, h, clinic, first_time, tmp_path):
    """The free sample is never told to anybody, and V3 goes by itself."""
    _, pid, s1 = visit(clinic, h, "Vabysmo")
    dated(env, pid, 30)
    closed_and_corrected(env, h, clinic, s1["claim"])
    s2, w = yes_and_sent(env, h, clinic, pid, tmp_path)
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert SAID in w or not auto(now)


def test_after_a_yes_long_ago(env, h, clinic, first_time, tmp_path):
    """V1 yes. V2 asked (V0 speaks against), closed as a free sample, corrected. Is V2's drug billed by itself once V0 is settled?"""
    pid = proven(env, h, clinic, tmp_path)
    dated(env, pid, 60)
    s0 = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
    assert say(env, h, s0["claim"], not_billed="syringe broke").status_code == 200
    dated(env, pid, 30)
    s2 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    c2 = closed_and_corrected(env, h, clinic, s2["claim"])
    assert say(env, h, s0["claim"], **YES).status_code == 200                                                     # V0: it was billed after all
    approve(env, h, c2["claim_id"]); b = approve(env, h, c2["claim_id"])                                        # noqa: E702
    now = one(env, h, c2)
    assert not auto(now)


@pytest.mark.parametrize("how", ["open", "dropped"])
def test_why_a_treatment_was_taken_off_while_the_claim_waited(env, h, clinic, first_time, tmp_path, how):
    """V2 waits with its question; the physician takes the treatment off: 'it was a study drug'. What is V3 told?"""
    _, pid, s1 = visit(clinic, h, "Vabysmo")
    dated(env, pid, 30)
    e2, _, s2 = visit(clinic, h, "Vabysmo", pid=pid)
    off(clinic, h, next(t for t in given(clinic, h, pid) if t["encounter_id"] == e2), "it was a study drug, all her injections are")
    if how == "dropped":
        assert correct(env, h, s2["claim"]["claim_id"], **{**body_of(one(env, h, s2["claim"]), cpt_codes=[code("92012")]), "reason": "exam only"}).status_code == 201
    assert say(env, h, s1["claim"], **YES).status_code == 200
    sent(env, h, one(env, h, s1["claim"]), tmp_path)
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now) and "study drug" in why(now)


def test_dropped_as_a_sample_and_put_back(env, h, clinic, first_time, tmp_path):
    """The question is open; the biller takes the injection off ('free sample ...'), later puts it back. After a yes at another visit?"""
    _, pid, s1 = visit(clinic, h, "Vabysmo")
    dated(env, pid, 30)
    r = correct(env, h, s1["claim"]["claim_id"], **{**body_of(one(env, h, s1["claim"]), cpt_codes=[code("92012")]), "reason": SAID})
    assert r.status_code == 201
    r = correct(env, h, r.json()["claim_id"], **{**body_of(s1["claim"]), "reason": "the injection itself is billed"}).json()
    s2, w = yes_and_sent(env, h, clinic, pid, tmp_path)
    approve(env, h, r["claim_id"]); b = approve(env, h, r["claim_id"])                                          # noqa: E702
    assert not auto(one(env, h, r))


def test_later_claims_and_a_misspelt_name(env, h, clinic, first_time, tmp_path):
    """V2's chart says 'Vabismo'. V3 went out by itself?? (V2 open: asked) -> V3 yes. V4 by itself. V2: 'pharmacy sends it'. A task about V4?"""
    pid = proven(env, h, clinic, tmp_path)
    dated(env, pid, 60)
    s2 = visit(clinic, h, "Vabismo", pid=pid)[2]
    yes_and_sent(env, h, clinic, pid, tmp_path)
    s4 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    assert auto(s4["claim"])
    sent(env, h, s4["claim"], tmp_path)
    assert say(env, h, s2["claim"], not_billed="specialty pharmacy has been sending it since October").status_code == 200
    mine = [t["title"] for t in clinic.get("/tasks", headers=h["biller"]).json() if t["patient_id"] == pid]
    assert "Was this claim's drug the clinic's own?" in mine


def test_approved_but_not_yet_sent(env, h, clinic, first_time, tmp_path):
    """V3's automatic claim still waits for the worker (it was down) when V2 is said to be the pharmacy's: does it go out?"""
    pid = proven(env, h, clinic, tmp_path)
    s2 = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
    s3 = visit(clinic, h, "Vabysmo", pid=pid)[2]
    assert auto(s3["claim"])
    assert say(env, h, s2["claim"], not_billed="specialty pharmacy has been sending it since October").status_code == 200
    r = worker.process(s3["claim"]["clinic_id"], s3["claim"]["claim_id"], CountingHouse(tmp_path))
    mine = [t["title"] for t in clinic.get("/tasks", headers=h["biller"]).json() if t["patient_id"] == pid]
    assert r != "accepted" or "Was this claim's drug the clinic's own?" in mine
