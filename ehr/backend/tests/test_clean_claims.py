"""Ordinary claims go by themselves (app/charges.py, migration 041): the clinic's prices, the injected drug as its own line, diagnosis codes from the CDC's list.
A claim never goes out at $0 because nobody had a price, and never with a drug the chart does not name. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import datetime as dt
import json
import pathlib
import random
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from app import charges, coding, config, drug_words, scribe, treatments, worker, x12
from tests.review_util import sign_confirming
from tests.test_claim_corrections import body_of, correct, segments
from tests.test_claim_outbox import claim_row
from tests.test_integrity import CountingHouse, code, h, new_visit, owner_rows, queue  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

AMD = "Macula OD subretinal fluid. Injected {} OD today without complication. Assessment: wet AMD OD. Plan: return 6 weeks."
PRICES = {"J0178": 980, "J2777": 38.5, "J2778": 200, "J9035": 75.25, "J0177": 330}


@pytest.fixture
def clinic(env, h):
    """Drug prices as a clinic would have entered them; every test leaves the list as the others expect it."""
    c = env["client"]
    for k, v in PRICES.items():
        assert price(env, h, k, v).status_code == 200
    yield c
    wipe(env)


def wipe(env):
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("DELETE FROM clinic_prices")
        conn.execute("UPDATE tasks SET status = 'done', done_at = now() WHERE kind = 'system' AND title LIKE 'Enter a price%'")


@pytest.fixture(autouse=True)
def clean(env, request, monkeypatch):
    """These patients had the drug billed to this insurer before; the tests with `first_time` use the real question."""
    if "first_time" not in request.fixturenames:
        monkeypatch.setattr(charges, "_new_here", lambda *a: False)
    yield
    wipe(env)


def price(env, h, k, v, who="admin", **body):
    return env["client"].put("/clinic/prices", headers=h[who], json={"code": k, "words": f"service {k}", "price": v, **body})


def visit(c, h, drug, text=None, add=(), findings=None, billing=None, separate=True, lot=None, pid=None):
    """Sign an injection visit; `drug` = what the physician pressed for each injection (None: nobody said)."""
    eid, pid, note, body = new_visit(c, h, text or AMD.format("faricimab"), tech={"va_sc_od": "20/60", "iop_od": 17}, pid=pid)
    for x in add:
        body["billing"]["diagnostics"].append({"code": x, "description": f"test {x}", "modifiers": []})
    body["findings"].update(findings or {})
    body["billing"].update(billing or {})
    drugs = drug if isinstance(drug, list) else [drug] * 9
    done = treatments.done([scribe.Code(**p) for p in body["billing"]["procedures"]])
    if done and separate:
        body["billing"]["visit_code"]["modifiers"] = ["25"]                                       # the exam was a piece of work of its own
    body["treatments"] = [{"code": r["code"], "eye": r["eye"], "drug": d, "lot": lot} for r, d in zip(done, drugs)]
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, pid, r.json()


def approve(env, h, cid):
    return env["client"].post(f"/claims/{cid}/approve", headers=h["biller"])


def drug_lines(claim):
    return [(x["code"], x["units"], x["modifiers"], x["charge"]) for x in claim["cpt_codes"] if "drug" in x]


def say(env, h, claim, who="biller", **body):
    box = env["client"].get(f"/claims/{claim['claim_id']}", headers=h[who]).json()["drugs"]
    return env["client"].post(f"/claims/{claim['claim_id']}/drug", headers=h[who], json={"drug": box[0]["drug"], "given": box[0]["given"], **({"single_dose": True} if "code" in body else {}), **body})


def one(env, h, claim):
    return env["client"].get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()


# ---------- which product a chart entry names ----------

@pytest.mark.parametrize("said, want", [
    ("aflibercept (Eylea)", ("J0178", 2)), ("Eylea", ("J0178", 2)), ("eylea 2 mg", ("J0178", 2)), ("Eylea 2mg/0.05mL", ("J0178", 2)), ("aflibercept 8 mg (Eylea HD)", ("J0177", 8)),
    ("Eylea HD", ("J0177", 8)), ("EYLEA-HD 8 mg", ("J0177", 8)), ("faricimab (Vabysmo)", ("J2777", 60)), ("faricimab", ("J2777", 60)), ("Vabysmo 6 mg", ("J2777", 60)),
    ("brolucizumab (Beovu)", ("J0179", 6)), ("pegcetacoplan (Syfovre)", ("J2781", 15)), ("avacincaptad pegol (Izervay)", ("J2782", 20)), ("dexamethasone implant (Ozurdex)", ("J7312", 7)),
    ("fluocinolone implant (Iluvien)", ("J7313", 19)), ("fluocinolone implant (Yutiq)", ("J7314", 18)), ("ranibizumab (Byooviz)", ("Q5124", 5)), ("aflibercept (Pavblu)", ("Q5147", 2)),
    ("Vabysmo 6.0 mg", ("J2777", 60)), ("faricimab-svoa", ("J2777", 60)), ("aflibercept-jbvf (Yesafili)", ("Q5155", 2)), ("Eylea HD 8 mg/0.07 mL", ("J0177", 8)), ("Vabysmo\u2122", ("J2777", 60)),
    ("Syfovre 15 mg/0.1 mL", ("J2781", 15)), ("Ozurdex 0.7 mg", ("J7312", 7)), ("Vabysmo .05 cc", ("J2777", 60))])
def test_a_named_single_dose_product_is_known(said, want):
    p = charges.product(said)
    assert (p[2], p[3]) == want


@pytest.mark.parametrize("said", ["aflibercept", "aflibercept 2 mg", "aflibercept 8 mg", "ranibizumab (Lucentis)", "Lucentis 0.3 mg", "ranibizumab (Cimerli)", "bevacizumab (Avastin)", "Eylea 8 mg", "Eylea HD 2 mg",
                                  "Eylea 1 mg", "Eylea 12 mg", "Eylea 0.2 mg", "half Eylea", "Eylea or Vabysmo", "not Eylea", "Eylea sample", "Vabysmo and Ozurdex", "dexamethasone", "dexamethasone implant",
                                  "Vabysmo 3 mg", "Vabysmo x2", "triamcinolone (Kenalog)", "ranibizumab implant (Susvimo)", "Eyelea", "", None,
                                  "Vabysmo 0.025 mL", "Eylea 2 mg 0.1 mL", "Eylea 0.07 mL", "Syfovre 0.05 mL", "Ozurdex 0.05 mL", "Vabysmo?", "Vabysmo \u00bd", "Vabysmo 0.5 mL", "Eylea 2.05 mL", "\u0395ylea"])
def test_anything_else_is_asked(said):
    assert charges.product(said) is None


def test_every_button_of_the_signing_window_is_known_or_asked():
    known = {label for _, label in treatments.DRUGS if charges.product(label)}
    assert known == {"aflibercept 8 mg (Eylea HD)", "aflibercept (Eylea)", "faricimab (Vabysmo)", "faricimab", "brolucizumab (Beovu)", "brolucizumab", "pegcetacoplan (Syfovre)", "pegcetacoplan",
                     "avacincaptad pegol (Izervay)", "avacincaptad pegol", "dexamethasone implant (Ozurdex)", "fluocinolone implant (Iluvien)", "fluocinolone implant (Yutiq)", "aflibercept (Pavblu)",
                     "aflibercept (Yesafili)", "aflibercept (Opuviz)", "aflibercept (Ahzantive)", "aflibercept (Enzeevu)", "ranibizumab (Byooviz)"}


def test_units_are_the_dose_over_the_unit_of_the_code():
    for *_, units, dose, unit, _ in charges.PRODUCTS:
        assert units == round(float(dose.split()[0]) / float(unit.split()[0]), 6)


# ---------- diagnosis codes ----------

def test_the_cdc_list_decides_which_diagnosis_exists():
    b = lambda c, e: scribe.Billing(visit_code=code("92012"), procedures=[], diagnostics=[], ncci_flags=[], icd10_codes=[{"code": c, "description": "", "eye": e}])   # noqa: E731
    day = dt.date(2026, 12, 1)
    for c, e in (("H10.13", "OU"), ("H33.011", "OD"), ("E11.3211", "OD"), ("H25.11", "OD"), ("E11.9", "NA")):
        assert scribe.claim_warnings(b(c, e), day) == [], c
    assert "is not on the list" in scribe.claim_warnings(b("H33.019X", "OD"), day)[0] and "is not on the list" in scribe.claim_warnings(b("H99.9", "OD"), day)[0]
    assert "is a code for OS, but OD is picked" in scribe.claim_warnings(b("H33.012", "OD"), day)[0]
    assert "is not on the list" in scribe.claim_warnings(b("H10.13", "OU"), coding.ICD10_TO + dt.timedelta(days=1))[0]         # the next release is not loaded


def test_an_ordinary_visit_goes_by_itself(env, h, tmp_path):
    c = env["client"]
    eid, pid, note, body = new_visit(c, h)
    body["billing"]["icd10_codes"] = [{"code": "H10.13", "description": "Acute atopic conjunctivitis, bilateral", "eye": "OU"}]             # the physician picked another diagnosis
    r = sign_confirming(c, h["provider"], eid, body).json()
    assert r["claim_review"] == [] and r["claim"]["clearinghouse_status"] == "pending" and r["claim"]["to_do"] == []
    assert worker.process(r["claim"]["clinic_id"], r["claim"]["claim_id"], CountingHouse(tmp_path)) == "accepted"
    body2 = new_visit(c, h)
    other = "92012" if body2[3]["billing"]["visit_code"]["code"] != "92012" else "92014"
    body2[3]["billing"]["visit_code"]["code"] = other                                                                                      # another visit code is still looked at
    assert "codes changed at signing" in sign_confirming(c, h["provider"], body2[0], body2[3]).json()["claim_review"][0]


# ---------- prices ----------

def test_a_service_without_a_price_waits_and_never_goes_at_zero(env, h, tmp_path):
    c = env["client"]
    _, _, s = visit(c, h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92083"])
    claim = s["claim"]
    assert claim["clearinghouse_status"] == "review" and [x["code"] for x in claim["to_do"]] == ["92083"] and "no price for 92083" in s["claim_review"][-1]
    assert claim["cpt_codes"][-1]["charge"] is None
    r = approve(env, h, claim["claim_id"])
    assert r.status_code == 409 and "no price for 92083" in r.text
    assert env["client"].post(f"/claims/{claim['claim_id']}/bill-patient", headers=h["biller"], json={"reason": "uninsured", "amount": claim["total_charges"], "not_insured": True}).status_code == 409
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):                                              # nor past the program
        conn.execute("UPDATE billing_claims SET clearinghouse_status = 'pending' WHERE claim_id = %s", (claim["claim_id"],))
    task = [t for t in c.get("/tasks", headers=h["admin"]).json() if t["title"] == "Enter a price for 92083"]
    assert len(task) == 1
    top = c.get("/clinic/prices", headers=h["biller"]).json()[0]
    assert (top["code"], top["price"], top["waiting"] >= 1) == ("92083", None, True)
    assert price(env, h, "92083", 64.5, who="biller").status_code == 403
    r = price(env, h, "92083", 64.5).json()
    assert (r["claims"] >= 1, r["from"]) == (True, None)
    now = one(env, h, claim)
    assert now["clearinghouse_status"] == "review" and now["to_do"] == [] and float(now["total_charges"]) == float(claim["total_charges"]) + 64.5       # ready, not sent
    assert not [t for t in c.get("/tasks", headers=h["admin"]).json() if t["title"] == "Enter a price for 92083"]
    tomorrow = str(dt.date.today() + dt.timedelta(days=1))
    assert price(env, h, "92083", 99, effective_from=tomorrow).status_code == 200 and one(env, h, claim)["cpt_codes"][-1]["charge"] == 64.5
    assert price(env, h, "92083", 65).json()["from"] == str(dt.date.today()) and one(env, h, claim)["cpt_codes"][-1]["charge"] == 65       # a typing error is put right before it is sent


def test_a_price_counts_from_its_day_and_never_changes_what_was_sent(env, h, tmp_path):
    c, today = env["client"], dt.date.today()
    assert price(env, h, "92083", 50).json()["from"] is None
    assert price(env, h, "92083", 70, effective_from=str(today + dt.timedelta(days=30))).status_code == 200
    row = next(r for r in c.get("/clinic/prices", headers=h["admin"]).json() if r["code"] == "92083")
    assert (float(row["price"]), float(row["next"]["price"]), row["next"]["from"]) == (50, 70, str(today + dt.timedelta(days=30)))
    _, _, s = visit(c, h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92083"])
    cid = s["claim"]["claim_id"]
    if s["claim"]["clearinghouse_status"] == "review":
        assert approve(env, h, cid).status_code == 200
    assert price(env, h, "92083", 10, effective_from=str(today)).status_code == 200                       # too late for this one: already approved
    assert worker.process(s["claim"]["clinic_id"], cid, CountingHouse(tmp_path)) == "accepted"
    assert next(x for x in segments(tmp_path, cid) if x[0] == "SV1" and "92083" in x[1])[2] == "50.00"


@pytest.mark.parametrize("body", [{"price": 0}, {"price": -1}, {"code": "99024", "price": 5}, {"code": "9208", "price": 5}, {"code": "92083\n", "price": 5}, {"price": 1.234}, {"words": " ", "price": 5},
                                  {"price": 5, "effective_from": "1999-01-01"}, {"price": 5, "effective_from": "2031-01-01"}, {"price": "NaN"}])
def test_prices_that_cannot_be_meant_are_refused(env, h, body):
    assert env["client"].put("/clinic/prices", headers=h["admin"], json={"code": "92083", "words": "Visual field", **body}).status_code == 422
    assert owner_rows(env, "SELECT 1 FROM clinic_prices") == []


def test_zero_on_purpose_is_a_price(env, h):
    assert price(env, h, "92083", 0, free=True).status_code == 200
    _, _, s = visit(env["client"], h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92083"])
    assert s["claim"]["to_do"] == [] and s["claim"]["cpt_codes"][-1]["charge"] == 0


# ---------- the drug ----------

def test_the_signed_drug_is_on_the_claim_with_its_units(env, h, clinic, tmp_path):
    _, _, s = visit(clinic, h, "faricimab (Vabysmo)")
    claim = s["claim"]
    assert s["claim_review"] == [] and claim["clearinghouse_status"] == "pending"                         # nobody had to press anything
    assert drug_lines(claim) == [("J2777", 60, ["JZ"], 2310.0)]
    assert float(claim["total_charges"]) == sum(x["charge"] for x in claim["cpt_codes"])
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"
    segs = segments(tmp_path, claim["claim_id"])
    sv = next(x for x in segs if x[0] == "SV1" and "J2777" in x[1])
    assert sv[1:5] == ["HC:J2777:JZ", "2310.00", "UN", "60"]
    assert next(x for x in segs if x[0] == "CLM")[2] == f"{sum(float(x[2]) for x in segs if x[0] == 'SV1'):.2f}"


def test_both_eyes_are_one_line_and_two_drugs_are_two(env, h, clinic):
    both = {"procedures": [{"code": "67028", "description": "", "modifiers": ["50"]}], "icd10_codes": [{"code": "H35.3231", "description": "", "eye": "OU"}]}
    assert drug_lines(visit(clinic, h, "aflibercept (Eylea)", AMD.format("Eylea"), billing=both)[2]["claim"]) == [("J0178", 4, ["JZ"], 3920.0)]
    claim = visit(clinic, h, ["aflibercept (Eylea)", "Vabysmo"], billing=both)[2]["claim"]
    assert [(x["code"], x["eye"]) for x in claim["cpt_codes"] if "drug" in x] == [("J0178", "OD"), ("J2777", "OS")]


def test_a_drug_line_points_at_its_own_eye():
    line = {"modifiers": ["JZ"], "eye": "OD"}
    assert x12._pointers(line, ["OS", "OD", "NA"]) == "2:3" and x12._pointers({**line, "eye": "OU"}, ["OS", "OD"]) == "1:2"


@pytest.mark.parametrize("words", ["Used a sample of Vabysmo.", "Drug from specialty pharmacy.", "Patient's own drug.", "Vial was supplied by the pharmacy.", "Half of the vial was discarded.", "Partial dose given."])
def test_a_drug_the_clinic_may_not_have_paid_for_is_asked(env, h, clinic, words):
    s = visit(clinic, h, "faricimab (Vabysmo)", AMD.format("faricimab").replace("Plan:", words + " Plan:"))[2]
    assert drug_lines(s["claim"]) == [] and [x["kind"] for x in s["claim"]["to_do"]] == ["drug"] and "the note says" in s["claim_review"][-1]
    assert approve(env, h, s["claim"]["claim_id"]).status_code == 409


def test_bevacizumab_is_asked_once_and_then_suggested(env, h, clinic, tmp_path):
    claim = visit(clinic, h, "bevacizumab (Avastin)")[2]["claim"]
    assert claim["to_do"][0]["given"] == "bevacizumab (Avastin)" and drug_lines(claim) == []
    assert one(env, h, claim)["drugs"][0]["last_time"] is None
    assert say(env, h, claim, who="provider", code="J9035", units=1).status_code == 403
    for body, why in (({"code": "J0178", "units": 2}, "J0178 is aflibercept"), ({"code": "J9035"}, "units"), ({}, "needed"), ({"code": "J9035", "units": 1, "wasted": 1, "single_dose": False}, "several doses")):
        r = say(env, h, claim, **body)
        assert r.status_code == 422 and why in r.text, r.text
    r = say(env, h, claim, code="J9035", units=1, single_dose=False)
    assert r.status_code == 200 and drug_lines(r.json()) == [("J9035", 1, [], 75.25)] and r.json()["to_do"] == []
    assert approve(env, h, claim["claim_id"]).status_code == 200
    assert say(env, h, {"claim_id": claim["claim_id"]}, code="J9035", units=1).status_code == 409 if one(env, h, claim)["drugs"] else True      # approved: fixed
    again = visit(clinic, h, "bevacizumab (Avastin)")[2]["claim"]
    assert again["clearinghouse_status"] == "review" and one(env, h, again)["drugs"][0]["last_time"] == {"code": "J9035", "units": 1, "wasted": 0, "single_dose": False}


def test_what_was_thrown_away_is_its_own_line(env, h, clinic):
    claim = visit(clinic, h, "ranibizumab (Lucentis)")[2]["claim"]
    r = say(env, h, claim, code="J2778", units=3, wasted=2)
    assert drug_lines(r.json()) == [("J2778", 3, [], 600.0), ("J2778", 2, ["JW"], 400.0)]
    r = say(env, h, claim, not_billed="a sample from the company")                                         # changed their mind
    assert drug_lines(r.json()) == [] and r.json()["drugs_unbilled"][0]["reason"] == "a sample from the company" and r.json()["to_do"] == []
    assert approve(env, h, claim["claim_id"]).status_code == 200


def test_the_reason_a_drug_was_not_billed_outlives_a_take_back(env, h, clinic):
    """Billed again after the payer took the claim back: a sample is still a sample, whoever pays."""
    claim = visit(clinic, h, "ranibizumab (Lucentis)")[2]["claim"]
    assert say(env, h, claim, not_billed="a sample from the company").status_code == 200
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 80, payer_claim_number = 'P1' WHERE claim_id = %s RETURNING 1", claim["claim_id"])
    back = clinic.post(f"/claims/{claim['claim_id']}/void", headers=h["biller"], json={"reason": "wrong patient"})
    assert back.status_code == 201, back.text
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 0 WHERE claim_id = %s RETURNING 1", back.json()["claim_id"])
    again = correct(env, h, back.json()["claim_id"], **body_of(claim))
    assert again.status_code == 201 and again.json()["to_do"] == [] and again.json()["drugs_unbilled"][0]["reason"] == "a sample from the company", again.text


def test_never_more_than_the_chart_records(env, h, clinic):
    s = visit(clinic, h, "aflibercept (Eylea)", AMD.format("faricimab").replace("Plan:", "Used a sample. Plan:"))[2]
    for body in ({"code": "J0178", "units": 3}, {"code": "J0178", "units": 2, "wasted": 1}, {"code": "J0177", "units": 8}, {"code": "J3590", "units": 1}):
        assert say(env, h, s["claim"], **body).status_code == 422, body
    assert drug_lines(say(env, h, s["claim"], code="J0178", units=2).json()) == [("J0178", 2, ["JZ"], 1960.0)]


def test_an_unknown_drug_waits_for_the_chart_and_then_gets_its_line(env, h, clinic):
    eid, pid, s = visit(clinic, h, None)
    assert "does not say which drug" in s["claim_review"][-1] and say(env, h, s["claim"], code="J2777", units=60).status_code == 409
    t = clinic.get(f"/patients/{pid}", headers=h["technician"]).json()["treatments"][0]
    assert clinic.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"drug": "faricimab (Vabysmo)"}).status_code == 200
    now = one(env, h, s["claim"])
    assert drug_lines(now) == [("J2777", 60, ["JZ"], 2310.0)] and now["to_do"] == [] and now["clearinghouse_status"] == "review"
    # taken off the chart as wrong: the line goes with it
    assert clinic.post(f"/treatments/{t['treatment_id']}/remove", headers=h["provider"], json={"reason": "never given"}).status_code == 200
    assert drug_lines(one(env, h, s["claim"])) == []


def test_a_treatment_taken_off_after_approval_tells_the_biller(env, h, clinic):
    eid, pid, s = visit(clinic, h, "faricimab (Vabysmo)")
    t = clinic.get(f"/patients/{pid}", headers=h["technician"]).json()["treatments"][0]
    assert clinic.post(f"/treatments/{t['treatment_id']}/remove", headers=h["provider"], json={"reason": "wrong patient"}).status_code == 200
    assert drug_lines(claim_row(env, s["claim"]["claim_id"])) and [x for x in clinic.get("/tasks", headers=h["biller"]).json() if x["encounter_id"] == eid and "taken off the chart" in x["title"]]


def test_a_child_is_asked_about(env, h, clinic):
    eid, pid, note, body = new_visit(clinic, h, AMD.format("faricimab"))
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SELECT set_config('app.correction_reason', 'test', true)")
        conn.execute("UPDATE patients SET dob = current_date - 400 WHERE patient_id = %s", (pid,))
    body["treatments"] = [{"code": "67028", "eye": "OD", "drug": "Vabysmo"}]
    assert "under 18" in sign_confirming(clinic, h["provider"], eid, body).json()["claim_review"][-1]


# ---------- corrections ----------

def test_a_correction_keeps_the_drug_and_needs_no_second_yes_for_it(env, h, clinic, tmp_path):
    eid, _, s = visit(clinic, h, "faricimab (Vabysmo)")
    claim = s["claim"]
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"
    assert clinic.post(f"/claims/{claim['claim_id']}/remit", headers=h["biller"]).json()["clearinghouse_status"] in ("denied", "paid")
    services = [x for x in claim["cpt_codes"] if "drug" not in x]
    plain = [{k: x[k] for k in ("code", "description", "modifiers")} for x in services]
    r = correct(env, h, claim["claim_id"], **body_of(claim, cpt_codes=plain))
    assert r.status_code == 201, r.text
    assert drug_lines(r.json()) == drug_lines(claim) and r.json()["waiting_for_confirmation"] == [] and float(r.json()["total_charges"]) == float(claim["total_charges"])
    # the drug typed in a second time is refused; one the chart does not hold needs the physician's yes, units and all
    assert correct(env, h, r.json()["claim_id"], **body_of(claim, cpt_codes=plain + [code("J2777")])).status_code == 422
    r = correct(env, h, r.json()["claim_id"], **body_of(claim, cpt_codes=plain + [{**code("J9035"), "units": 5}]))
    assert r.json()["waiting_for_confirmation"] == ["J9035 x5"] and r.json()["cpt_codes"][-1]["charge"] == 376.25
    assert drug_lines(r.json()) == [] and "already names J9035" in r.json()["to_do"][0]["why"]                # two drugs for one injection: somebody has to look
    # without the injection there is no drug to bill
    r = correct(env, h, r.json()["claim_id"], **body_of(claim, cpt_codes=[x for x in plain if x["code"] != "67028"]))
    assert drug_lines(r.json()) == [] and r.json()["to_do"] == []


def test_a_claim_from_before_is_priced_once_and_sent_ones_keep_their_fee(env, h, tmp_path):
    c = env["client"]
    _, _, s = visit(c, h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92083"])
    cid = s["claim"]["claim_id"]
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("ALTER TABLE billing_claims DISABLE TRIGGER USER")
        conn.execute("UPDATE billing_claims SET to_do = '[]', cpt_codes = (SELECT jsonb_agg(l - 'charge') FROM jsonb_array_elements(cpt_codes) l) WHERE claim_id = %s", (cid,))
        conn.execute("ALTER TABLE billing_claims ENABLE TRIGGER USER")
    assert approve(env, h, cid).status_code == 409                                                          # not at $0, as it would have gone before
    assert [x["code"] for x in next(r for r in c.get("/claims", headers=h["biller"]).json() if r["claim_id"] == cid)["to_do"]] == ["92083"]
    assert x12.line_charge({"code": "92012"}, {"92012": 110}) == 110 and x12.line_charge({"code": "99024"}, {}) == 0
    with pytest.raises(ValueError):
        x12.line_charge({"code": "92083"}, {})                                                              # never at $0, an old claim neither
    with pytest.raises(ValueError):
        x12.line_charge({"code": "92083", "charge": None}, {"92083": 5})


@pytest.mark.parametrize("change", ["cpt_codes = jsonb_set(cpt_codes, '{0,code}', '\"92014\"')", "cpt_codes = jsonb_set(cpt_codes, '{0,charge}', '1')", "total_charges = total_charges + 1", "cpt_codes = cpt_codes - 0",
                                    "to_do = '[]', clearinghouse_status = 'pending'", "cpt_codes = cpt_codes || '[{\"code\": \"67028\", \"charge\": 1, \"modifiers\": [], \"description\": \"\"}]', total_charges = total_charges + 1"])
def test_the_database_keeps_what_was_signed(env, h, change):
    _, _, s = visit(env["client"], h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92083"])
    cid, clinic_id = s["claim"]["claim_id"], s["claim"]["clinic_id"]
    with psycopg.connect(config.DATABASE_URL) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("SELECT set_config('app.clinic_id', %s, true)", (clinic_id,))
        conn.execute(f"UPDATE billing_claims SET {change} WHERE claim_id = %s", (cid,))


def test_random_steps_never_lose_a_cent(env, h, clinic, tmp_path):
    """Prices, drug answers, chart changes, corrections and approvals in any order: after every step the total is the sum of the lines, every line is price x units,
    nothing sent changes, and what goes out is what was approved."""
    c, rnd = env["client"], random.Random(41)
    for _ in range(6):
        eid, pid, s = visit(c, h, rnd.choice(["faricimab (Vabysmo)", "bevacizumab (Avastin)", "ranibizumab (Lucentis)", None]), add=rnd.choice([[], ["92083"]]))
        cid, sent = s["claim"]["claim_id"], {}
        for _ in range(9):
            step = rnd.choice(["price", "drug", "none", "fill", "correct", "approve", "remove", "send"])
            now = one(env, h, {"claim_id": cid})
            if step == "price":
                price(env, h, rnd.choice(["92083", "J2777", "J9035", "J2778", "67028"]), rnd.choice([12.34, 99.99, 0.07]), effective_from=str(dt.date.today() - dt.timedelta(days=2)))
            elif step == "drug" and now["drugs"]:
                say(env, h, now, code=rnd.choice(["J2777", "J9035", "J2778"]), units=rnd.choice([1, 3, 60]), wasted=rnd.choice([0, 0, 2]))
            elif step == "none" and now["drugs"]:
                say(env, h, now, not_billed="sample")
            elif step in ("fill", "remove"):
                for t in c.get(f"/patients/{pid}", headers=h["technician"]).json()["treatments"]:
                    c.post(f"/treatments/{t['treatment_id']}/{step}", headers=h["provider"], json={"drug": "Vabysmo"} if step == "fill" else {"reason": "mistake"})
            elif step == "correct":
                r = correct(env, h, cid, **body_of(now, cpt_codes=[{k: x[k] for k in ("code", "description", "modifiers")} for x in now["cpt_codes"] if "drug" not in x], not_on_file=True))
                cid = r.json()["claim_id"] if r.status_code == 201 else cid
            elif step == "approve":
                approve(env, h, cid)
            elif step == "send":
                worker.process(s["claim"]["clinic_id"], cid, CountingHouse(tmp_path))
            for v in owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", eid):
                lines = v["cpt_codes"]
                assert abs(float(v["total_charges"]) - sum(x["charge"] or 0 for x in lines)) < 0.001
                if v["clearinghouse_status"] != "review":
                    assert v["to_do"] == [] and all(x["charge"] is not None for x in lines)
                    assert sent.setdefault(v["claim_id"], (lines, v["total_charges"])) == (lines, v["total_charges"])
                if v["submitted_at"]:
                    out = [x for x in segments(tmp_path, v["claim_id"]) if x[0] == "SV1"]
                    assert [(x[1].split(":")[1], x[2], x[4]) for x in out] == [(x["code"], f"{x['charge']:.2f}", str(x.get("units", 1))) for x in lines]


def test_another_clinic_sees_and_changes_nothing(env, h, clinic):
    other = login(clinic, "provider@demo.example")                                                         # same clinic, wrong role
    assert clinic.get("/clinic/prices", headers=other).status_code == 403
    with psycopg.connect(config.DATABASE_URL) as conn:
        conn.execute("SELECT set_config('app.clinic_id', '00000000-0000-4000-8000-0000000000ff', true)")
        assert conn.execute("SELECT count(*) FROM clinic_prices").fetchone()[0] == 0
        for stmt in ("UPDATE clinic_prices SET price = 1", "DELETE FROM clinic_prices"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(stmt)


# ---------- what the note says about the drug ----------

ASK = """Used a sample of Vabysmo.|Drug from specialty pharmacy.|Patient's own drug.|Vial was supplied by the pharmacy.|Patient brought her own Vabysmo from home.|She brought the drug with her.|Drug mailed to us by CVS Specialty.|Drug from Accredo.
The company gave us this vial at no charge.|Vabysmo at no cost from Genentech.|Free Vabysmo from Genentech.|Complimentary dose from the manufacturer.|Given under the Genentech Patient Foundation.|Patient assistance program drug.|Starter dose from the rep.
Drug rep gave us the vial.|Enrolled in the LUCERNE trial, masked injection.|Study injection given per protocol.|Part of a trial.|Expanded access drug.|Compassionate use.|White bagged.|Whitebagged drug.|Bagged drug from the payer pharmacy.|VA supplied drug.
Drug was billed by the pharmacy.|Pharmacy-supplied drug.|Drug bought by patient.|Injection was stopped halfway because of pain.|Only 0.02 mL went in.|Only half was injected.|Half of it went in.|Needle came out early, most of the drug was lost.
Drug leaked out onto the conjunctiva.|Most of the drug refluxed.|Syringe broke, only some drug delivered.|Injection could not be completed.|First syringe was dropped, a second one was used.|Threw away the rest.|Injected 3 mg.|Gave 0.03 mL.
Replaced by the manufacturer.|Credit from Genentech for the bad syringe.|We attempted, but no drug entered the eye.|Injection abandoned.|Injection was cancelled.|Actually we used Eylea instead.|Patient declined the injection after prep.
No Vabysmo was given.|The full dose was not given.|The rep left it for us.|Her insurance pharmacy sent it.|Vabysmo donated by a colleague.|Used her Vabysmo, the clinic did not buy it.|Vabysmo injected, about 3 units short.|Injected Vabysmo x2.""".replace("\n", "|").split("|")
FINE = """Tolerated well without complication.|Lot number recorded.|Vabysmo lot B1234A5.|Needle discarded in sharps.|Speculum and needle discarded.|No drug wasted.|No wastage.|Entire contents used, no waste.|Remaining overfill discarded.|Not a sample.|Patient given samples of artificial tears.
Gave samples of preservative-free tears.|Refresh samples given.|Betadine prep, lid speculum, 4 mm from limbus.|Subconjunctival lidocaine given.|Injection number 12.|Benefits verified, authorization on file.|Temporal quadrant, 30 gauge needle.|Slight reflux of vitreous.
Sent by Dr. Jones for wet AMD.|Patient was brought in by her daughter.|OCT was provided by the referring office.|A vitreous sample was not needed.|Injected Vabysmo 6 mg in 0.05 mL, 3.5 mm posterior to the limbus.|The right eye was switched from Avastin to Vabysmo and injected today.
Avastin failed.|Prescription sent to her pharmacy.|Rest of the exam is normal.|Discharge instructions given.|Macula free of fluid.|Consent signed after risks, benefits and alternatives were discussed.|Return in 8 weeks for another injection.|She is here for her Vabysmo injection, last one 6 weeks ago.
Eylea #4 today.|Third loading dose given.|Single-dose vial, prefilled syringe.|Injected without difficulty, optic nerve perfused, patient counts fingers.""".replace("\n", "|").split("|")


def test_a_note_that_may_speak_of_a_sample_or_half_a_dose_is_asked_about():
    """Billing a drug nobody paid for is a false claim, so only known harmless words let a drug go by itself."""
    doubt = lambda x: drug_words.doubt([x], ("6 mg", "0.05 ml"))          # noqa: E731
    assert [x for x in ASK if not doubt(x)] == []
    assert [x for x in FINE if doubt(x)] == []
    assert drug_words.doubt([{"plan_text": "Return.", "notes": ["Fine.", {"x": "Used a sample."}]}]) == "Used a sample."


def test_ordinary_whole_visits_raise_no_doubt():
    """The 38 correct visits of whole_visits.json: what is asked about needlessly there costs a biller's press at every clinic."""
    asked = {v["name"]: d for v in json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text()) if (d := drug_words.doubt([v["say"]], ("2 mg", "6 mg", "0.05 ml", "1.25 mg")))}
    assert asked == {}


def test_a_lot_number_that_says_sample_is_asked_about(env, h, clinic):
    s = visit(clinic, h, "Vabysmo", lot="SAMPLE A123")[2]
    assert drug_lines(s["claim"]) == [] and "SAMPLE A123" in s["claim"]["to_do"][0]["why"]


def test_an_amendment_about_the_drug_reaches_the_biller(env, h, clinic):
    def amend(eid, text):
        assert clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": text}).status_code in (200, 201)
        return [t["title"] for t in clinic.get("/tasks", headers=h["biller"]).json() if t["encounter_id"] == eid and "The physician added" in t["title"]]
    eid, _, s = visit(clinic, h, "Vabysmo")
    assert s["claim"]["clearinghouse_status"] == "pending"
    assert len(amend(eid, "It was the left eye that was treated.")) == 1                                              # approved: a person has to correct it
    eid, _, s = visit(clinic, h, "Vabysmo", add=["92083"])                                                     # waits for a price
    assert drug_lines(s["claim"]) and amend(eid, "The Vabysmo was a free sample.") == []
    assert drug_lines(one(env, h, s["claim"])) == [] and "free sample" in one(env, h, s["claim"])["to_do"][-1]["why"]


# ---------- an answer is never forgotten, an eye never mixed up ----------

BOTH = {"procedures": [code("67028", ["50"])], "icd10_codes": [{"code": "H35.3231", "description": "", "eye": "OU"}]}


def given(c, h, pid, **want):
    return [t for t in c.get(f"/patients/{pid}", headers=h["technician"]).json()["treatments"] if all(t[k] == v for k, v in want.items())]


def services(claim):
    return [{k: x[k] for k in ("code", "description", "modifiers")} for x in claim["cpt_codes"] if "drug" not in x]


def off(c, h, t, why="mistake"):
    assert c.post(f"/treatments/{t['treatment_id']}/remove", headers=h["provider"], json={"reason": why}).status_code == 200


def test_not_billed_never_becomes_a_bill_because_the_chart_changed(env, h, clinic):
    _, pid, s = visit(clinic, h, "Vabysmo", billing=BOTH, add=["92083"])
    assert say(env, h, s["claim"], not_billed="two samples from the company").json()["to_do"][0]["kind"] == "price"
    off(clinic, h, given(clinic, h, pid, eye="OS")[0], "only the right eye")
    for k in (50, 51):                                                                                         # and it stays a question however often it is looked at
        now = one(env, h, s["claim"])
        assert drug_lines(now) == [] and [x["kind"] for x in now["to_do"] if x["kind"] == "drug"] == ["drug", "drug"]
        price(env, h, "92083", k)


def test_a_drug_filled_in_later_does_not_undo_the_answer_about_the_other_eye(env, h, clinic):
    _, pid, s = visit(clinic, h, ["Vabysmo", None], billing=BOTH)
    od = next(d for d in one(env, h, s["claim"])["drugs"] if d["given"])
    assert clinic.post(f"/claims/{s['claim']['claim_id']}/drug", headers=h["biller"], json={"drug": od["drug"], "given": "Vabysmo", "not_billed": "a sample"}).status_code == 200
    t = given(clinic, h, pid, drug=None)[0]
    assert clinic.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"drug": "Vabysmo"}).status_code == 200
    now = one(env, h, s["claim"])
    assert drug_lines(now) == [] and "answered before" in now["to_do"][0]["why"]


def test_the_answer_outlives_a_code_taken_off_and_put_back(env, h, clinic):
    _, _, s = visit(clinic, h, "Vabysmo", add=["92083"])
    claim = s["claim"]
    say(env, h, claim, not_billed="a sample")
    r = correct(env, h, claim["claim_id"], **body_of(claim, cpt_codes=[x for x in services(claim) if x["code"] != "67028"])).json()
    r = correct(env, h, r["claim_id"], **body_of(claim, cpt_codes=services(claim))).json()
    assert drug_lines(r) == [] and "answered before" in r["to_do"][-1]["why"]


def test_the_drug_follows_the_eye_that_is_billed(env, h, clinic):
    _, _, s = visit(clinic, h, "Vabysmo", billing=BOTH, add=["92083"])
    claim = s["claim"]
    assert drug_lines(claim) == [("J2777", 120, ["JZ"], 4620.0)]
    right = [x if x["code"] != "67028" else {**x, "modifiers": ["RT"]} for x in services(claim)]
    r = correct(env, h, claim["claim_id"], **body_of(claim, cpt_codes=right)).json()
    assert drug_lines(r) == [("J2777", 60, ["JZ"], 2310.0)] and "left eye, which this claim does not bill" in r["to_do"][-1]["why"]
    left = one(env, h, r)["drugs"][-1]
    assert clinic.post(f"/claims/{r['claim_id']}/drug", headers=h["biller"], json={"drug": left["drug"], "given": "Vabysmo", "code": "J2777", "units": 60, "single_dose": True}).status_code == 409
    assert clinic.post(f"/claims/{r['claim_id']}/drug", headers=h["biller"], json={"drug": left["drug"], "given": "Vabysmo", "not_billed": "the left eye was not injected"}).status_code == 200


def test_an_injection_on_the_claim_and_not_on_the_chart_is_asked_about(env, h, clinic):
    eid, pid, s = visit(clinic, h, "aflibercept (Eylea)", add=["92083"])
    off(clinic, h, given(clinic, h, pid)[0], "it was Vabysmo")
    now = one(env, h, s["claim"])
    assert drug_lines(now) == [] and "not on the patient's chart" in now["to_do"][-1]["why"]
    today = now["date_of_service"]
    r = clinic.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": str(today), "drug": "Vabysmo"})
    assert r.status_code == 201 and drug_lines(one(env, h, s["claim"])) == [("J2777", 60, ["JZ"], 2310.0)]        # entered again: the claim takes it
    off(clinic, h, r.json()[0])
    assert drug_lines(one(env, h, s["claim"])) == []


def test_a_drug_already_on_the_claim_is_not_billed_twice(env, h, clinic):
    s = visit(clinic, h, "Vabysmo", add=["J2777"])[2]
    assert drug_lines(s["claim"]) == [] and "already names J2777" in s["claim"]["to_do"][-1]["why"]
    assert say(env, h, s["claim"], code="J2777", units=60).status_code == 409


def test_the_answer_is_about_the_drug_that_was_shown(env, h, clinic):
    _, pid, s = visit(clinic, h, None, add=["92083"])
    box = one(env, h, s["claim"])["drugs"][0]
    clinic.post(f"/treatments/{given(clinic, h, pid)[0]['treatment_id']}/fill", headers=h["technician"], json={"drug": "Lucentis"})
    r = clinic.post(f"/claims/{s['claim']['claim_id']}/drug", headers=h["biller"], json={"drug": box["drug"], "given": box["given"], "not_billed": "nobody knows which"})
    assert r.status_code == 409 and "changed" in r.json()["detail"]


@pytest.mark.parametrize("drug, answer, status", [
    ("bevacizumab (Avastin)", {"code": "J9035", "units": 1250}, 422), ("Zirabev", {"code": "Q5118", "units": 1}, 200), ("Avastn", {"code": "J9035", "units": 1}, 200), ("Vabsymo", {"code": "J2777", "units": 60}, 200),
    ("ranibizumab (Lucentis)", {"code": "J2778", "units": 5}, 200), ("ranibizumab (Lucentis)", {"code": "J2778", "units": 5, "wasted": 1}, 422), ("Lucentis", {"code": "J9035", "units": 1}, 422)])
def test_units_nobody_can_use_up_and_other_molecules_are_refused(env, h, clinic, drug, answer, status):
    r = say(env, h, visit(clinic, h, drug)[2]["claim"], **answer)
    assert r.status_code == status, r.text


# ---------- prices, once more ----------

def test_a_corrected_price_says_which_waiting_visits_keep_the_old_one(env, h):
    c = env["client"]
    price(env, h, "92132", 6450)
    _, _, s = visit(c, h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92132"])
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("ALTER TABLE encounters DISABLE TRIGGER USER")
        conn.execute("UPDATE encounters SET date_of_service = date_of_service - 3 WHERE encounter_id = %s", (s["claim"]["encounter_id"],))
        conn.execute("ALTER TABLE encounters ENABLE TRIGGER USER")
        day = conn.execute("SELECT date_of_service FROM encounters WHERE encounter_id = %s", (s["claim"]["encounter_id"],)).fetchone()[0]
    r = price(env, h, "92132", 64.5).json()
    assert (r["claims"], r["kept"], r["later"]) == (0, {"n": 1, "from": str(day)}, None), r
    r = price(env, h, "92132", 64.5, effective_from=str(day)).json()
    assert (r["claims"], r["kept"]) == (1, None) and one(env, h, s["claim"])["cpt_codes"][-1]["charge"] == 64.5


def test_the_task_for_a_price_ends_when_nobody_needs_it(env, h, clinic):
    asked = lambda: [t for t in clinic.get("/tasks", headers=h["admin"]).json() if t["title"] == "Enter a price for J2779"]   # noqa: E731
    claim = visit(clinic, h, "Lucentis")[2]["claim"]
    assert say(env, h, claim, code="J2779", units=5).json()["to_do"][0]["code"] == "J2779" and len(asked()) == 1            # a slip: the port implant's code
    assert say(env, h, claim, code="J2778", units=5).json()["to_do"] == [] and asked() == []


def test_visits_signed_at_once_ask_for_a_price_once(env, h):
    c, ready = env["client"], []
    for _ in range(4):
        eid, _, _, body = new_visit(c, h, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.")
        body["billing"]["diagnostics"].append(code("92025"))
        ready.append((eid, body))
    with ThreadPoolExecutor(4) as ex:
        assert [r.status_code for r in ex.map(lambda x: sign_confirming(c, h["provider"], *x), ready)] == [200] * 4
    assert len([t for t in c.get("/tasks", headers=h["admin"]).json() if t["title"] == "Enter a price for 92025"]) == 1


def test_one_line_for_both_eyes_is_charged_for_both(env, h, clinic):
    price(env, h, "67028", 200)
    two, single = visit(clinic, h, "Vabysmo", billing=BOTH)[2]["claim"], visit(clinic, h, "Vabysmo")[2]["claim"]
    charge = lambda x: next(l["charge"] for l in x["cpt_codes"] if l["code"] == "67028")   # noqa: E731, E741
    assert (charge(two), charge(single)) == (400.0, 200.0)


def test_an_old_claim_without_a_price_is_not_sent_again_at_zero(env, h):
    c = env["client"]
    claim = visit(c, h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92083"])[2]["claim"]
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("ALTER TABLE billing_claims DISABLE TRIGGER USER")
        conn.execute("UPDATE billing_claims SET to_do = '[]', clearinghouse_status = 'rejected', submitted_at = now(), last_attempt_at = now(), cpt_codes = (SELECT jsonb_agg(l - 'charge') FROM "
                     "jsonb_array_elements(cpt_codes) l) WHERE claim_id = %s", (claim["claim_id"],))
        conn.execute("ALTER TABLE billing_claims ENABLE TRIGGER USER")
    r = c.post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"])
    assert r.status_code == 409 and "no price for 92083" in r.json()["detail"] and one(env, h, claim)["self_pay"]["no_fee"] == ["92083"]


# ---------- an exam on the day of a procedure ----------

def test_an_exam_beside_an_injection_waits_until_somebody_says_it_was_separate(env, h, clinic, tmp_path):
    claim = visit(clinic, h, "Vabysmo", separate=False)[2]["claim"]
    assert claim["clearinghouse_status"] == "review" and any("modifier 25" in x for x in claim["review_reasons"])
    assert clinic.post(f"/claims/{claim['claim_id']}/exam-separate", headers=h["provider"]).status_code == 403
    r = clinic.post(f"/claims/{claim['claim_id']}/exam-separate", headers=h["biller"])
    assert r.status_code == 200 and r.json()["cpt_codes"][0]["modifiers"] == ["25"] and r.json()["total_charges"] == claim["total_charges"], r.text
    assert clinic.post(f"/claims/{claim['claim_id']}/exam-separate", headers=h["biller"]).json()["cpt_codes"][0]["modifiers"] == ["25"]      # a double click
    assert approve(env, h, claim["claim_id"]).status_code == 200                                               # no second yes from the physician for it
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"
    assert any(x[0] == "SV1" and x[1].endswith(":25") for x in segments(tmp_path, claim["claim_id"]))
    assert visit(clinic, h, "Vabysmo")[2]["claim"]["clearinghouse_status"] == "pending"                         # signed with it: goes by itself


def test_general_diagnoses_do_not_hold_an_eye_claim():
    for c in ("E78.5", "Z79.01", "I48.91", "L40.9", "Z87.891"):
        assert scribe.claim_warnings(scribe.Billing(visit_code=code("92012"), procedures=[], diagnostics=[], ncci_flags=[], icd10_codes=[{"code": c, "description": "", "eye": "NA"}]), dt.date(2026, 12, 1)) == [], c


# ---------- whose drug was it: a person says it once per patient, drug and insurer ----------

@pytest.fixture
def first_time():
    """The real rule instead of the shortcut in `clean`."""


def test_the_first_drug_of_a_patient_is_asked_and_the_next_goes_by_itself(env, h, clinic, first_time, tmp_path):
    _, pid, s = visit(clinic, h, "Vabysmo")
    claim = s["claim"]
    assert drug_lines(claim) == [] and "Did the clinic pay for the drug?" in claim["to_do"][0]["why"]
    box = one(env, h, claim)["drugs"][0]
    assert (box["code"], box["units"], box["last_time"]) == ("J2777", 60, None)                                # ready to be said with one press
    assert say(env, h, claim, code="J2777", units=60).status_code == 200 and approve(env, h, claim["claim_id"]).status_code == 200
    early = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert drug_lines(early) == [] and say(env, h, early, code="J2777", units=60).status_code == 200           # not sent yet: nothing is known
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"
    s = visit(clinic, h, "Vabysmo", pid=pid)[2]
    assert s["claim"]["clearinghouse_status"] == "pending" and drug_lines(s["claim"]) == [("J2777", 60, ["JZ"], 2310.0)]
    assert drug_lines(visit(clinic, h, "aflibercept (Eylea)", AMD.format("Eylea"), pid=pid)[2]["claim"]) == []       # another drug
    assert drug_lines(visit(clinic, h, "Vabysmo")[2]["claim"]) == []                                           # another patient
    clinic.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "DEMO2", "insurance_member_id": "M9"}).raise_for_status()
    assert drug_lines(visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]) == []                                  # another insurer


def test_a_sample_last_time_is_asked_about_this_time(env, h, clinic, first_time, tmp_path):
    _, pid, s = visit(clinic, h, "Vabysmo")
    for answer in ({"code": "J2777", "units": 60}, {"not_billed": "sent by a specialty pharmacy"}):
        assert say(env, h, s["claim"], **answer).status_code == 200 and approve(env, h, s["claim"]["claim_id"]).status_code == 200
        assert worker.process(s["claim"]["clinic_id"], s["claim"]["claim_id"], CountingHouse(tmp_path)) == "accepted"
        s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]                                             # 92083: waits, so that the second one can be answered
        if "code" in answer:
            price(env, h, "92083", 50)
            assert drug_lines(s["claim"])
    assert drug_lines(s["claim"]) == [] and s["claim"]["to_do"][-1]["kind"] == "drug"


def sent(env, h, claim, tmp_path, answer="accepted"):
    r = approve(env, h, claim["claim_id"]) if claim["clearinghouse_status"] == "review" else None
    assert not r or r.status_code == 200, r.text
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"
    if answer != "accepted":
        sql(env, "UPDATE billing_claims SET clearinghouse_status = %s WHERE claim_id = %s", (answer, claim["claim_id"]))


def proven(env, h, clinic, tmp_path, drug="Vabysmo", **kw):
    """A patient whose first injection a person said was the clinic's own."""
    _, pid, s = visit(clinic, h, drug, **kw)
    r = say(env, h, s["claim"], code="J2777", units=60)
    assert r.status_code == 200, r.text
    sent(env, h, s["claim"], tmp_path)
    return pid


def sql(env, q, args=()):
    with psycopg.connect(env["owner"]) as conn:
        cur = conn.execute(q, args)
        return cur.fetchall() if cur.description else None


@pytest.mark.parametrize("end", ["review", "queued", "accepted", "rejected", "denied", "error", "closed"])
def test_not_ours_last_time_counts_whatever_became_of_that_claim(env, h, clinic, first_time, tmp_path, end):
    pid = proven(env, h, clinic, tmp_path)
    s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
    assert drug_lines(s["claim"])
    assert say(env, h, s["claim"], not_billed="specialty pharmacy sends it from now on").status_code == 200
    if end == "closed":
        assert env["client"].post(f"/claims/{s['claim']['claim_id']}/close", headers=h["biller"], json={"reason": "not worth it"}).status_code == 200
    elif end == "queued":
        price(env, h, "92083", 50)
        assert approve(env, h, s["claim"]["claim_id"]).status_code == 200
    elif end != "review":
        price(env, h, "92083", 50)
        sent(env, h, one(env, h, s["claim"]), tmp_path, end)
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert drug_lines(now) == [] and "specialty pharmacy sends it from now on" in now["to_do"][-1]["why"]


@pytest.mark.parametrize("end", ["denied", "rejected", "error"])
def test_a_refused_drug_is_asked_about(env, h, clinic, first_time, tmp_path, end):
    pid = proven(env, h, clinic, tmp_path)
    sent(env, h, visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"], tmp_path, end)
    assert "was refused" in visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]["to_do"][-1]["why"]


def test_a_claim_that_only_waits_says_nothing_yet(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    for _ in range(2):                                                                                         # the other eye a week later, before the first claim went out
        assert drug_lines(visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]) == [("J2777", 60, ["JZ"], 2310.0)]


def test_a_claim_taken_back_or_amended_is_no_proof(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    eid, _, s = visit(clinic, h, "Vabysmo", pid=pid)
    sent(env, h, s["claim"], tmp_path)
    assert clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The Vabysmo was a free sample."}).status_code in (200, 201)
    assert "changed since" in visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]["to_do"][-1]["why"]
    pid = proven(env, h, clinic, tmp_path)
    s = visit(clinic, h, "Vabysmo", pid=pid)[2]
    sent(env, h, s["claim"], tmp_path)
    sql(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 100, patient_responsibility = 0, payer_claim_number = 'ICN77' WHERE claim_id = %s", (s["claim"]["claim_id"],))
    r = env["client"].post(f"/claims/{s['claim']['claim_id']}/void", headers=h["biller"], json={"reason": "it was a free sample"})
    assert r.status_code == 201, r.text
    assert "taken back" in visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]["to_do"][-1]["why"]


def test_one_eye_a_sample_last_time(env, h, clinic, first_time, tmp_path):
    _, pid, s = visit(clinic, h, "Vabysmo", billing=BOTH)
    assert len(given(clinic, h, pid)) == 2
    assert say(env, h, s["claim"], code="J2777", units=60).status_code == 200
    sent(env, h, s["claim"], tmp_path)
    now = visit(clinic, h, "Vabysmo", billing=BOTH, pid=pid)[2]["claim"]
    assert drug_lines(now) == [] and "another amount" in now["to_do"][-1]["why"]


def test_an_amendment_does_not_hide_the_reason_before_it(env, h, clinic):
    eid, _, s = visit(clinic, h, "Vabysmo", AMD.format("faricimab") + " The rep left us this one.", add=["92083"])
    add = lambda x: clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": x})      # noqa: E731
    add("The Vabysmo was a free sample from the rep."), add("Glaucoma is moderate, not severe.")
    why = one(env, h, s["claim"])["to_do"][-1]["why"]
    assert all(x in why for x in ("rep left us this one", "free sample from the rep", "Glaucoma is moderate")), why


def test_a_refused_claim_whose_drug_changed_is_not_sent_again(env, h, clinic, tmp_path):
    def refused(**kw):
        eid, pid, s = visit(clinic, h, "Vabysmo", **kw)
        return pid, s["claim"]
    again = lambda c: env["client"].post(f"/claims/{c['claim_id']}/resubmit", headers=h["biller"])         # noqa: E731
    pid, claim = refused()                                                                                     # nothing changed: goes again
    sent(env, h, claim, tmp_path, "rejected")
    assert again(claim).status_code == 200
    pid, claim = refused()                                                                                     # its lot number, added late
    sent(env, h, claim, tmp_path, "rejected")
    assert clinic.post(f"/treatments/{given(clinic, h, pid)[0]['treatment_id']}/fill", headers=h["technician"], json={"lot": "SAMPLE A123"}).status_code == 200
    assert again(claim).status_code == 409
    pid, claim = refused()                                                                                     # taken off before the worker had sent it
    off(clinic, h, given(clinic, h, pid)[0], "never given")
    sent(env, h, claim, tmp_path, "rejected")
    assert again(claim).status_code == 409
    pid, claim = refused(add=["92083"])                                                                        # corrected by hand, and that one taken off
    off(clinic, h, given(clinic, h, pid)[0], "typing error")
    t = clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": str(one(env, h, claim)["date_of_service"]), "drug": "Vabysmo"}).json()
    price(env, h, "92083", 50)
    assert say(env, h, one(env, h, claim), code="J2777", units=60).status_code == 200
    sent(env, h, one(env, h, claim), tmp_path, "rejected")
    assert again(claim).status_code == 200
    sql(env, "UPDATE billing_claims SET clearinghouse_status = 'rejected' WHERE claim_id = %s", (claim["claim_id"],))
    off(clinic, h, given(clinic, h, pid)[0], "never given")
    assert t and again(claim).status_code == 409


def test_two_entries_for_one_drug_are_both_read(env, h, clinic):
    _, pid, s = visit(clinic, h, ["Avastin", "Avastin, sample from the rep"], AMD.format("Avastin"), billing=BOTH)
    boxes = one(env, h, s["claim"])["drugs"]
    assert len(boxes) == 1 and "sample" in boxes[0]["given"] and "Avastin" in boxes[0]["given"]


def test_big_surgery_and_the_modifier_the_physician_chose():
    assert [scribe.exam_modifier([x]) for x in ("67210", "67027", "66985", "67311", "67904", "67917", "65756", "67110", "65855", "66761", "67228", "67105", "67145", "67028", "92083")] == ["57"] * 8 + ["25"] * 6 + [None]
    assert scribe.exam_modifier(["67028", "67210"]) == "57"
    assert scribe.exam_said(["57"], ["67210"]) and scribe.exam_said(["57"], ["67880"]) and not scribe.exam_said(["25"], ["67210"]) and not scribe.exam_said(["57"], ["67028"])


def test_what_was_thrown_away_last_time_is_filled_in_too(env, h, clinic):
    text = AMD.format("Avastin")
    s = visit(clinic, h, "Triesence", text)[2]
    assert say(env, h, s["claim"], code="J3300", units=4, wasted=36).status_code == 200
    s = visit(clinic, h, "Triesence", text)[2]
    assert one(env, h, s["claim"])["drugs"][0]["last_time"] == {"code": "J3300", "units": 4, "wasted": 36, "single_dose": True}


def test_another_insurer_before_the_first_sending_asks_again(env, h, clinic):
    _, pid, s = visit(clinic, h, "Avastin")
    assert say(env, h, s["claim"], code="J9035", units=1, single_dose=False).status_code == 200
    clinic.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "DEMO2", "insurance_member_id": "M9"}).raise_for_status()
    assert approve(env, h, s["claim"]["claim_id"]).status_code == 409 and drug_lines(one(env, h, s["claim"])) == []


def test_answers_and_a_price_change_at_the_same_moment(env, h, clinic):
    from concurrent.futures import ThreadPoolExecutor
    price(env, h, "J9035", 60)
    with ThreadPoolExecutor(2) as pool:
        for i in range(12):
            claim = one(env, h, visit(clinic, h, "Avastin")[2]["claim"])
            a = pool.submit(lambda: say(env, h, claim, code="J9035", units=1, single_dose=False, state=claim["state"]).status_code)
            b = pool.submit(lambda: price(env, h, "67028", 110 + i).status_code)
            assert (a.result() in (200, 409), b.result()) == (True, 200)


def test_a_name_nobody_can_read_may_be_this_drug(env, h, clinic, first_time, tmp_path):
    for said, asks in (("Vabismo", True), ("anti-VEGF", True), ("Avastin", False)):
        pid = proven(env, h, clinic, tmp_path)
        s = visit(clinic, h, said, pid=pid)[2]
        assert say(env, h, s["claim"], not_billed="white bagged from now on").status_code == 200
        sent(env, h, one(env, h, s["claim"]), tmp_path)
        now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
        assert ("white bagged from now on" in str(now["to_do"])) == asks == (drug_lines(now) == []), said


def test_what_was_said_stays_said_when_the_injection_is_taken_off_the_claim(env, h, clinic, first_time, tmp_path):
    for answer in ({"not_billed": "specialty pharmacy"}, None):
        pid = proven(env, h, clinic, tmp_path)
        s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
        if answer:
            assert say(env, h, s["claim"], **answer).status_code == 200
        r = correct(env, h, s["claim"]["claim_id"], **body_of(one(env, h, s["claim"]), cpt_codes=[code("92012")]))
        assert r.status_code == 201 and r.json()["to_do"] == [] == r.json()["drugs_unbilled"], r.text
        now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
        assert drug_lines(now) == [] and ("specialty pharmacy" if answer else "changed since") in now["to_do"][-1]["why"]


def test_the_drug_goes_when_its_injection_goes(env, h, clinic):
    _, pid, s = visit(clinic, h, ["Lucentis", "Avastin"], AMD.format("Avastin"), billing=BOTH)
    boxes = one(env, h, s["claim"])["drugs"]
    for b in boxes:
        r = env["client"].post(f"/claims/{s['claim']['claim_id']}/drug", headers=h["biller"], json={"drug": b["drug"], "given": b["given"], "single_dose": False, "units": 1, "code": "J2778" if b["given"] == "Lucentis" else "J9035"})
        assert r.status_code == 200, r.text
    assert len(drug_lines(r.json())) == 2
    r = correct(env, h, s["claim"]["claim_id"], **body_of(r.json(), cpt_codes=[code("92012", ["25"]), code("67028", ["RT"])]))
    assert r.status_code == 201 and len(drug_lines(r.json())) == 1 and "does not bill" in r.json()["to_do"][0]["why"], r.text


def test_an_answer_about_a_treatment_that_is_off_the_chart_can_be_sent_again(env, h, clinic, tmp_path):
    _, pid, s = visit(clinic, h, "Vabysmo", add=["92083"])
    off(clinic, h, given(clinic, h, pid)[0])
    assert say(env, h, s["claim"], not_billed="the drug came from the rep").status_code == 200
    price(env, h, "92083", 50)
    sent(env, h, one(env, h, s["claim"]), tmp_path, "rejected")
    assert env["client"].post(f"/claims/{s['claim']['claim_id']}/resubmit", headers=h["biller"]).status_code == 200


def test_a_biller_one_visit_behind_is_not_asked_for_ever(env, h, clinic, first_time, tmp_path):
    _, pid, s = visit(clinic, h, "Vabysmo")
    asked = []
    for _ in range(5):
        _, _, nxt = visit(clinic, h, "Vabysmo", pid=pid)
        asked.append(drug_lines(nxt["claim"]) == [])
        now = one(env, h, s["claim"])
        if now["clearinghouse_status"] == "review" and now["to_do"]:
            assert say(env, h, now, code="J2777", units=60).status_code == 200
        sent(env, h, one(env, h, now), tmp_path)
        s = nxt
    assert asked == [True, False, False, False, False]


def test_last_time_is_told_beside_another_doubt(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
    assert say(env, h, s["claim"], not_billed="specialty pharmacy sends it").status_code == 200
    why = visit(clinic, h, "Vabysmo", AMD.format("faricimab") + " The rep left us this one.", pid=pid)[2]["claim"]["to_do"][-1]["why"]
    assert "specialty pharmacy sends it" in why and "The rep left us" in why


def test_not_ours_holds_for_every_insurer(env, h, clinic):
    _, pid, s = visit(clinic, h, "Avastin", add=["92083"])
    assert say(env, h, s["claim"], not_billed="a free sample").status_code == 200
    clinic.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "DEMO2", "insurance_member_id": "M9"}).raise_for_status()
    price(env, h, "92083", 50)
    assert one(env, h, s["claim"])["to_do"] == [] and approve(env, h, s["claim"]["claim_id"]).status_code == 200


def test_the_note_names_another_drug_than_the_chart(env, h, clinic):
    assert drug_lines(visit(clinic, h, "Vabysmo", AMD.format("Eylea"))[2]["claim"]) == []
    assert drug_lines(visit(clinic, h, "aflibercept (Eylea)", AMD.format("Eylea HD"))[2]["claim"]) == []
    assert drug_words.doubt(["Vabysmo injected."], ("6 mg",), ["faricimab"]) and not drug_words.doubt(["Faricimab injected."], ("6 mg",), ["faricimab (Vabysmo)"])


SILENT = """The medication was supplied by the patient's insurance.|Medication shipped by Optum.|We used her own medication.|Do not bill for the medication.|Some of the medication came back out of the eye.
Only a small amount entered the eye.|The procedure was stopped early because she moved.|We used her Vabysmo.|Vabysmo obtained through her insurance.|Vabysmo given at the hospital.|Injected 1/2 of the Vabysmo OD today because of pain.
Patient had the Vabysmo with her.|Vabysmo was given yesterday.|Please do not bill the medication.|Not all of it got in.|The plunger jammed partway.|Both eyes were done from the same box.|Patient paid cash for it.|Her son picked it up at Walgreens.
Used what was left from the last patient.|Drug was with the patient.|Injection was given at the other office.|Used the patient's medication.""".replace("\n", "|").split("|")


def test_harmless_words_can_say_harmful_things():
    assert [x for x in SILENT if not drug_words.doubt([x], ("6 mg", "0.05 ml"), ["faricimab (Vabysmo)"])] == []


@pytest.mark.parametrize("lot,plain", [("1190233", True), ("LOT B4021-7", True), ("AB12345", True), (None, True), ("SAMPLE A123", False), ("pt supplied", False), ("CVS Specialty", False), ("NOT FOR RESALE", False),
                                       ("WHITE BAG 77", False), ("SAMPLE123", False), ("sample", False)])
def test_what_is_a_lot_number(lot, plain):
    assert charges._plain_lot(lot) == plain


def test_a_lot_number_or_a_note_added_later_is_read_too(env, h, clinic):
    eid, pid, s = visit(clinic, h, "Vabysmo", add=["92083"])
    assert drug_lines(s["claim"])
    fill = lambda lot: clinic.post(f"/treatments/{given(clinic, h, pid)[0]['treatment_id']}/fill", headers=h["technician"], json={"lot": lot})      # noqa: E731
    assert fill("SAMPLE A123").status_code == 200
    assert drug_lines(one(env, h, s["claim"])) == [] and "SAMPLE A123" in one(env, h, s["claim"])["to_do"][-1]["why"]
    eid, pid, s = visit(clinic, h, "Vabysmo")                                                                  # already on its way: a person is told
    assert fill("SAMPLE A124").status_code == 200
    assert [t for t in clinic.get("/tasks", headers=h["biller"]).json() if t["encounter_id"] == eid and "SAMPLE A124" in t["detail"]]
    _, pid, s = visit(clinic, h, "Vabysmo", add=["92083"])
    off(clinic, h, given(clinic, h, pid)[0])
    assert clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": str(one(env, h, s["claim"])["date_of_service"]),
                                                                                     "drug": "Vabysmo", "note": "from the rep"}).status_code == 201
    assert drug_lines(one(env, h, s["claim"])) == [] and "from the rep" in one(env, h, s["claim"])["to_do"][-1]["why"]


# ---------- an answer rests on what was known ----------

def test_a_sample_is_remembered_through_every_look_at_the_claim(env, h, clinic):
    _, pid, s = visit(clinic, h, "Vabysmo", add=["92083"])
    say(env, h, s["claim"], not_billed="a free sample")
    off(clinic, h, given(clinic, h, pid)[0], "wrong lot number")
    price(env, h, "92083", 50), price(env, h, "92083", 51)
    assert clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": str(one(env, h, s["claim"])["date_of_service"]), "drug": "Vabysmo"}).status_code == 201
    now = one(env, h, s["claim"])
    assert drug_lines(now) == [] and "answered before" in now["to_do"][-1]["why"]


def test_an_answer_ends_when_what_it_rests_on_changes(env, h, clinic):
    eid, _, s = visit(clinic, h, "ranibizumab (Lucentis)", AMD.format("Lucentis"))
    price(env, h, "J2778", 200)
    assert say(env, h, s["claim"], code="J2778", units=5).json()["to_do"] == []
    assert clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "It came from the company."}).status_code == 201
    now = one(env, h, s["claim"])
    assert drug_lines(now) == [] and "It came from the company" in now["to_do"][0]["why"] and approve(env, h, now["claim_id"]).status_code == 409
    _, pid, s = visit(clinic, h, None)                                                                         # not billed because nobody knew the drug: now it is known
    assert say(env, h, s["claim"], not_billed="the chart does not say which").json()["to_do"] == []
    assert clinic.post(f"/treatments/{given(clinic, h, pid)[0]['treatment_id']}/fill", headers=h["technician"], json={"drug": "Vabysmo"}).status_code == 200
    assert [x["kind"] for x in one(env, h, s["claim"])["to_do"]] == ["drug"]


def test_nobody_approves_or_answers_what_they_did_not_see(env, h, clinic):
    _, _, s = visit(clinic, h, "Vabysmo", add=["92083"])
    price(env, h, "92083", 64)
    seen = next(r for r in clinic.get("/claims", headers=h["biller"]).json() if r["claim_id"] == s["claim"]["claim_id"])["state"]
    assert one(env, h, s["claim"])["state"] == seen
    price(env, h, "92083", 6400)
    go = lambda state: clinic.post(f"/claims/{s['claim']['claim_id']}/approve", headers=h["biller"], json={"state": state})                      # noqa: E731
    assert go(seen).status_code == 409 and one(env, h, s["claim"])["clearinghouse_status"] == "review"
    now = one(env, h, s["claim"])["state"]
    assert say(env, h, s["claim"], not_billed="a sample", state=now).status_code == 200                        # one tab
    assert say(env, h, s["claim"], code="J2777", units=60, state=now).status_code == 409                       # the other one, not loaded again
    assert go(now).status_code == 409 and go(one(env, h, s["claim"])["state"]).status_code == 200


def test_too_few_units_are_a_slip_of_the_finger(env, h, clinic, first_time):
    s = visit(clinic, h, "Vabysmo")[2]
    assert say(env, h, s["claim"], code="J2777", units=6).status_code == 422
    assert say(env, h, s["claim"], code="J2777", units=30, wasted=30).status_code == 200


def test_a_rejected_claim_is_not_sent_again_after_the_chart_changed(env, h, clinic, tmp_path):
    for what in ("treatment", "note", None):
        eid, pid, s = visit(clinic, h, "Vabysmo")
        cid = s["claim"]["claim_id"]
        assert worker.process(s["claim"]["clinic_id"], cid, CountingHouse(tmp_path)) == "accepted"
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("UPDATE billing_claims SET clearinghouse_status = 'rejected' WHERE claim_id = %s", (cid,))
        if what == "treatment":
            off(clinic, h, given(clinic, h, pid)[0], "never given")
        elif what:
            assert clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "No injection was given today."}).status_code == 201
        assert clinic.post(f"/claims/{cid}/resubmit", headers=h["biller"]).status_code == (409 if what else 200)


def test_an_exam_that_decided_on_big_surgery_takes_57(env, h, clinic):
    def bill(proc, *mods):
        return scribe.Billing(visit_code=code("92012", mods), procedures=[code(proc, ["RT"])], diagnostics=[], ncci_flags=[], icd10_codes=[{"code": "H26.491", "description": "", "eye": "OD"}])
    asks = lambda *a: [x for x in scribe.claim_warnings(bill(*a), dt.date(2026, 12, 1)) if "modifier" in x]     # noqa: E731
    assert "modifier 57" in asks("66821")[0] and "modifier 57" in asks("66984", "25")[0] and "modifier 25" in asks("67028", "57")[0]
    assert asks("66821", "57") == asks("67028", "25") == asks("65855", "25") == []
    s = visit(clinic, h, None, billing={"procedures": [code("66821", ["RT"])]}, separate=False)[2]
    r = clinic.post(f"/claims/{s['claim']['claim_id']}/exam-separate", headers=h["biller"]).json()
    assert r["cpt_codes"][0]["modifiers"] == ["57"]
    s = visit(clinic, h, None, "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year.", add=["92083"])[2]
    price(env, h, "92083", 50)
    assert clinic.post(f"/claims/{s['claim']['claim_id']}/exam-separate", headers=h["biller"]).status_code == 409      # no procedure: nothing to be separate from


def test_a_price_from_an_earlier_day_says_what_it_does_not_reach(env, h):
    today, text = dt.date.today(), "Cornea clear OU. Assessment: dry eye OU. Plan: return 1 year."
    price(env, h, "92132", 30)
    old, now = visit(env["client"], h, None, text, add=["92132"])[2], visit(env["client"], h, None, text, add=["92083"])[2]
    price(env, h, "92083", 1)
    r = price(env, h, "92132", 40, effective_from=str(today + dt.timedelta(days=9))).json()
    assert (r["kept"], r["later"]) == (None, None)                                                             # planned ahead: nothing is wrong with the claims of today
    assert old and now


def test_two_spellings_are_one_line(env, h, clinic):
    s = visit(clinic, h, ["bevacizumab (Avastin)", "Avastin"], AMD.format("Avastin"), billing=BOTH)[2]
    assert len(s["claim"]["to_do"]) == 1 and len(s["claim"]["to_do"][0]["drug"]) == 2


def test_a_claim_from_before_with_a_free_line_can_be_taken_back():
    line = {"code": "92083", "description": "", "modifiers": []}
    assert x12.line_charge(line, {}, back=True) == 0
    with pytest.raises(ValueError):
        x12.line_charge(line, {})


# ---------- what the other visits say (review of the fourth round) ----------

def auto(claim):
    return [x for x in claim["cpt_codes"] if "drug" in x and not x.get("by")]


def why(claim):
    return next((x["why"] for x in claim["to_do"] if x["kind"] == "drug"), "")


def paid(env, claim):
    sql(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 100, patient_responsibility = 0, payer_claim_number = 'ICN77', posted_at = now() WHERE claim_id = %s", (claim["claim_id"],))


@pytest.mark.parametrize("how", ["close", "drop"])
def test_a_claim_ended_while_the_question_was_open_is_no_silence(env, h, clinic, first_time, tmp_path, how):
    _, pid, first = visit(clinic, h, "Vabysmo")
    s = visit(clinic, h, "Vabysmo", pid=pid)[2]
    if how == "close":
        assert clinic.post(f"/claims/{s['claim']['claim_id']}/close", headers=h["biller"], json={"reason": "free sample, nothing to bill"}).status_code == 200
    else:
        assert correct(env, h, s["claim"]["claim_id"], **{**body_of(one(env, h, s["claim"]), cpt_codes=[code("92012")]), "reason": "free sample, nothing to bill"}).status_code == 201
    assert say(env, h, first["claim"], code="J2777", units=60).status_code == 200                               # a yes about the visit before says nothing about the sample after it
    sent(env, h, one(env, h, first["claim"]), tmp_path)
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now) and "free sample, nothing to bill" in why(now)
    assert say(env, h, now, code="J2777", units=60).status_code == 200                                         # said in spite of it: once is enough
    sent(env, h, one(env, h, now), tmp_path)
    assert auto(visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"])


def test_an_answer_outlives_a_treatment_taken_off_and_the_injection_too(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    eid, _, s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])
    assert say(env, h, s["claim"], not_billed="specialty pharmacy sends it").status_code == 200
    off(clinic, h, next(t for t in given(clinic, h, pid) if t["encounter_id"] == eid), "wrong visit")
    assert "specialty pharmacy sends it" in why(one(env, h, s["claim"]))
    assert correct(env, h, s["claim"]["claim_id"], **body_of(one(env, h, s["claim"]), cpt_codes=[code("92012")])).status_code == 201
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now) and "specialty pharmacy sends it" in why(now)


def test_a_treatment_typed_in_small_letters_is_the_same_treatment(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    eid, _, s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])
    off(clinic, h, next(t for t in given(clinic, h, pid) if t["encounter_id"] == eid), "wrong name")
    assert clinic.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "intravitreal injection", "eye": "OD", "done_on": str(one(env, h, s["claim"])["date_of_service"]), "drug": "Vabismo"}).status_code == 201
    assert say(env, h, s["claim"], not_billed="specialty pharmacy sends it").status_code == 200
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now) and "specialty pharmacy sends it" in why(now)


@pytest.mark.parametrize("how", ["correct", "amend", "remove", "lot"])
def test_a_line_written_by_itself_proves_nothing(env, h, clinic, first_time, tmp_path, how):
    """The first was ours, the next two went by themselves; then somebody finds out that the first of these two was not."""
    pid = proven(env, h, clinic, tmp_path)
    eid, _, s = visit(clinic, h, "Vabysmo", pid=pid)
    last = visit(clinic, h, "Vabysmo", pid=pid)[2]
    assert auto(s["claim"]) and auto(last["claim"])
    sent(env, h, s["claim"], tmp_path), sent(env, h, last["claim"], tmp_path)
    t = next(t for t in given(clinic, h, pid) if t["encounter_id"] == eid)
    if how == "amend":
        assert clinic.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The Vabysmo comes from her specialty pharmacy."}).status_code == 201
    elif how == "remove":
        off(clinic, h, t, "it was a study drug")
    elif how == "lot":
        assert clinic.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"lot": "SPECIALTY PHARMACY"}).status_code == 200
    else:
        paid(env, s["claim"])
        r = correct(env, h, s["claim"]["claim_id"], **body_of(s["claim"]))
        assert say(env, h, r.json(), not_billed="specialty pharmacy sends it").status_code == 200
        tasks = [t for t in clinic.get("/tasks", headers=h["biller"]).json() if t["title"] == charges.NOT_OURS and t["patient_id"] == pid]
        assert len(tasks) == 1 and "specialty pharmacy sends it" in tasks[0]["detail"]                         # the claim that went out after it by itself
    now = visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"]
    assert not auto(now) and "Did the clinic pay for the drug?" in why(now)


def test_a_visit_signed_late_hears_the_later_one_too(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    late = new_visit(clinic, h, AMD.format("faricimab"), tech={"va_sc_od": "20/60", "iop_od": 17}, pid=pid)
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("UPDATE encounters SET date_of_service = current_date - 1 WHERE encounter_id = %s", (late[0],))
    s = visit(clinic, h, "Vabysmo", pid=pid, add=["92083"])[2]
    assert say(env, h, s["claim"], not_billed="specialty pharmacy sends it since October").status_code == 200
    late[3]["billing"]["visit_code"]["modifiers"], late[3]["treatments"] = ["25"], [{"code": "67028", "eye": "OD", "drug": "Vabysmo"}]
    claim = sign_confirming(clinic, h["provider"], late[0], late[3]).json()["claim"]
    assert not auto(claim) and "since October" in why(claim)


@pytest.mark.parametrize("answered", [True, False])
def test_a_drug_does_not_come_back_on_a_claim_taken_back(env, h, clinic, first_time, tmp_path, answered):
    pid = None if answered else proven(env, h, clinic, tmp_path)
    s = visit(clinic, h, "Vabysmo", pid=pid)[2]
    if answered:
        assert say(env, h, s["claim"], code="J2777", units=60).status_code == 200
    sent(env, h, one(env, h, s["claim"]), tmp_path)
    paid(env, s["claim"])
    v = clinic.post(f"/claims/{s['claim']['claim_id']}/void", headers=h["biller"], json={"reason": "the Vabysmo was a free sample"}).json()
    sent(env, h, v, tmp_path)
    sql(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 0, posted_at = now() WHERE claim_id = %s", (v["claim_id"],))
    r = correct(env, h, v["claim_id"], **body_of(s["claim"]))
    assert r.status_code == 201 and drug_lines(r.json()) == [] and "the Vabysmo was a free sample" in why(r.json()), r.text
    assert say(env, h, r.json(), code="J2777", units=60).status_code == 200                                    # it can still be said
    assert approve(env, h, r.json()["claim_id"]).status_code == 200


def test_a_correction_that_waits_asks_nothing_new(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    first = sql(env, "SELECT claim_id::text FROM billing_claims b JOIN encounters USING (encounter_id) WHERE patient_id = %s", (pid,))[0][0]
    claim = one(env, h, {"claim_id": first})
    paid(env, claim)
    assert correct(env, h, first, **body_of(claim)).status_code == 201
    assert auto(visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"])


@pytest.mark.parametrize("change", ["insurer", "colleague"])
def test_an_answer_to_a_question_that_changed_is_refused(env, h, clinic, first_time, change):
    drug, units = ("Avastin", {"code": "J9035", "units": 1}) if change == "insurer" else ("Vabysmo", {"code": "J2777", "units": 60})
    _, pid, before = visit(clinic, h, drug)
    s = visit(clinic, h, drug, pid=pid)[2]
    box = one(env, h, s["claim"])
    if change == "insurer":
        clinic.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "DEMO2", "insurance_member_id": "M9"}).raise_for_status()
    else:
        assert say(env, h, before["claim"], not_billed="specialty pharmacy sends it").status_code == 200
    seen = {"state": box["state"], "asked": box["drugs"][0]["asked"]}
    assert say(env, h, s["claim"], **units, **seen).status_code == 409
    assert say(env, h, s["claim"], **units, state=box["state"], asked=one(env, h, s["claim"])["drugs"][0]["asked"]).status_code == 200


def test_a_long_history_is_read_quickly(env, h, clinic, first_time, tmp_path):
    pid = proven(env, h, clinic, tmp_path)
    for _ in range(8):
        sent(env, h, visit(clinic, h, "Vabysmo", pid=pid)[2]["claim"], tmp_path)
    counted = []
    class Counting(psycopg.Connection):                                                                        # noqa: E306
        def execute(self, q, *a, **k):
            counted.append(q)
            return super().execute(q, *a, **k)
    eid = str(sql(env, "SELECT encounter_id FROM encounters WHERE patient_id = %s ORDER BY created_at DESC LIMIT 1", (pid,))[0][0])
    with Counting.connect(env["owner"], row_factory=psycopg.rows.dict_row) as conn:
        assert charges._new_here(conn, eid, charges.product("Vabysmo"), "DEMO1") is None and len(counted) == 2       # however many visits there were


def test_dictations_of_injection_days():
    said = json.loads((pathlib.Path(__file__).parent / "drug_sentences.json").read_text())

    def asked(drug, text):
        p = charges.product(drug)
        return drug_words.doubt([text], [x for x in (p[4], charges.VOLUME.get(p[2], "0.05 ml")) if x] if p else [], [drug])
    assert [x for x in said["ask"] if not asked(*x)] == [] and [(x, q) for x in said["fine"] if (q := asked(*x))] == []
    assert len(said["ask"]) >= 640 and len(said["fine"]) >= 430                                                # these may only grow


def test_who_supplies_the_drug_said_at_a_checkup():
    said = json.loads((pathlib.Path(__file__).parent / "drug_sentences.json").read_text())

    def heard(text):
        return drug_words.supply([text], lambda x: "faricimab" in charges._molecules(x) or not charges._molecules(x))
    assert [x for x in said["supplied"] if not heard(x)] == [] and [x for x in said["checkup"] if heard(x)] == []
    assert len(said["supplied"]) >= 200 and len(said["checkup"]) >= 195
