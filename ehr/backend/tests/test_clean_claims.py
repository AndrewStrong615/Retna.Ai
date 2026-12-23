"""Ordinary claims go by themselves (app/charges.py, migration 041): the clinic's prices, the injected drug as its own line, diagnosis codes from the CDC's list.
A claim never goes out at $0 because nobody had a price, and never with a drug the chart does not name. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import datetime as dt
import random

import psycopg
import pytest

from app import charges, coding, config, scribe, treatments, worker, x12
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
def clean(env):
    yield
    wipe(env)


def price(env, h, k, v, who="admin", **body):
    return env["client"].put("/clinic/prices", headers=h[who], json={"code": k, "words": f"service {k}", "price": v, **body})


def visit(c, h, drug, text=None, add=(), findings=None, billing=None):
    """Sign an injection visit; `drug` = what the physician pressed for each injection (None: nobody said)."""
    eid, pid, note, body = new_visit(c, h, text or AMD.format("faricimab"), tech={"va_sc_od": "20/60", "iop_od": 17})
    for x in add:
        body["billing"]["diagnostics"].append({"code": x, "description": f"test {x}", "modifiers": []})
    body["findings"].update(findings or {})
    body["billing"].update(billing or {})
    drugs = drug if isinstance(drug, list) else [drug] * 9
    done = treatments.done([scribe.Code(**p) for p in body["billing"]["procedures"]])
    body["treatments"] = [{"code": r["code"], "eye": r["eye"], "drug": d} for r, d in zip(done, drugs)]
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, pid, r.json()


def approve(env, h, cid):
    return env["client"].post(f"/claims/{cid}/approve", headers=h["biller"])


def drug_lines(claim):
    return [(x["code"], x["units"], x["modifiers"], x["charge"]) for x in claim["cpt_codes"] if "drug" in x]


def say(env, h, claim, who="biller", **body):
    box = env["client"].get(f"/claims/{claim['claim_id']}", headers=h[who]).json()["drugs"]
    return env["client"].post(f"/claims/{claim['claim_id']}/drug", headers=h[who], json={"drug": box[0]["drug"], **({"single_dose": True} if "code" in body else {}), **body})


def one(env, h, claim):
    return env["client"].get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()


# ---------- which product a chart entry names ----------

@pytest.mark.parametrize("said, want", [
    ("aflibercept (Eylea)", ("J0178", 2)), ("Eylea", ("J0178", 2)), ("eylea 2 mg", ("J0178", 2)), ("Eylea 2mg/0.05mL", ("J0178", 2)), ("aflibercept 8 mg (Eylea HD)", ("J0177", 8)),
    ("Eylea HD", ("J0177", 8)), ("EYLEA-HD 8 mg", ("J0177", 8)), ("faricimab (Vabysmo)", ("J2777", 60)), ("faricimab", ("J2777", 60)), ("Vabysmo 6 mg", ("J2777", 60)),
    ("brolucizumab (Beovu)", ("J0179", 6)), ("pegcetacoplan (Syfovre)", ("J2781", 15)), ("avacincaptad pegol (Izervay)", ("J2782", 20)), ("dexamethasone implant (Ozurdex)", ("J7312", 7)),
    ("fluocinolone implant (Iluvien)", ("J7313", 19)), ("fluocinolone implant (Yutiq)", ("J7314", 18)), ("ranibizumab (Byooviz)", ("Q5124", 5)), ("aflibercept (Pavblu)", ("Q5147", 2))])
def test_a_named_single_dose_product_is_known(said, want):
    p = charges.product(said)
    assert (p[2], p[3]) == want


@pytest.mark.parametrize("said", ["aflibercept", "aflibercept 2 mg", "aflibercept 8 mg", "ranibizumab (Lucentis)", "Lucentis 0.3 mg", "ranibizumab (Cimerli)", "bevacizumab (Avastin)", "Eylea 8 mg", "Eylea HD 2 mg",
                                  "Eylea 1 mg", "Eylea 12 mg", "Eylea 0.2 mg", "half Eylea", "Eylea or Vabysmo", "not Eylea", "Eylea sample", "Vabysmo and Ozurdex", "dexamethasone", "dexamethasone implant",
                                  "Vabysmo 3 mg", "Vabysmo x2", "triamcinolone (Kenalog)", "ranibizumab implant (Susvimo)", "Eyelea", "", None])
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
    assert (r["claims"] >= 1, r["ready"] >= 1, r["from"]) == (True, True, None)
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
    assert drug_lines(visit(clinic, h, "aflibercept (Eylea)", billing=both)[2]["claim"]) == [("J0178", 4, ["JZ"], 3920.0)]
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
    assert again["clearinghouse_status"] == "review" and one(env, h, again)["drugs"][0]["last_time"] == {"code": "J9035", "units": 1, "single_dose": False}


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
    assert r.json()["waiting_for_confirmation"] == ["J9035 x5"] and r.json()["cpt_codes"][-2]["charge"] == 376.25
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
    assert x12.line_charge({"code": "92012"}, {"92012": 110}) == 110 and x12.line_charge({"code": "92083"}, {}) == 0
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
