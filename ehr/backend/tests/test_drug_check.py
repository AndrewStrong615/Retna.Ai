"""Drugs given at the visit, povidone-iodine before an injection, drug pairs and the age limit (app/drug_check.py).
Every warning is proven in both directions: it comes when a label says so, and it stays away from the visits where nothing is wrong."""
import datetime as dt
import json
import pathlib

import pytest

from app import cds, drug_check, said_risks
from app import drug_labels as labels
from app.scribe import Code, Diagnosis, MedDraft
from app.treatments import Detail
from tests.review_util import confirm_items
from tests.test_integrity import TEXT, h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env  # noqa: F401
from tests.test_physician_drafts import save

DAY, ADULT = dt.date(2026, 12, 24), dt.date(1950, 1, 1)
EYLEA, VABYSMO, AVASTIN, OZURDEX = "aflibercept (Eylea)", "faricimab (Vabysmo)", "bevacizumab (Avastin)", "dexamethasone implant (Ozurdex)"
SIDE = {"OD": "RT", "OS": "LT", "OU": "50"}


def lists(allergies=(), problems=(), medications=()):
    return {"allergies": [{"allergy_id": f"a{i}", "substance": a, "reaction": None, "recorded_at": "2026-01-01"} for i, a in enumerate(allergies)],
            "problems": [{"problem_id": f"p{i}", "code": c, "description": d, "eye": e, "status": "active"} for i, (c, d, e) in enumerate(problems)],
            "medications": [{"med_id": f"m{i}", "name": n, "eye": e, "sig": s} for i, (n, e, s) in enumerate(medications)]}


def inject(drug, eye="OS", code="67028", said="", today=(), born=ADULT, **chart):
    """[(severity, message)] for one injection."""
    found = drug_check.visit(lists(**chart), said, [], [Code(code=code, description="", modifiers=[SIDE[eye]])],
                             [Detail(code=code, eye=x, drug=drug) for x in (("OD", "OS") if eye == "OU" else (eye,))],
                             [Diagnosis(code=c, description=d, eye=e) for c, d, e in today], "", born, DAY)
    return [(a["severity"], a["message"]) for a in found]


def prescribe(*meds, listed=(), plan="", born=ADULT, **chart):
    found = drug_check.visit(lists(medications=listed, **chart), "", [MedDraft(name=n, eye=e, sig=s) for n, e, s in meds], [], [], [], plan, born, DAY)
    return [(a["severity"], a["message"]) for a in found]


# ---------- what was put into the eye ----------

@pytest.mark.parametrize("allergy, drug, want", [
    ("Eylea", EYLEA, "stop"), ("aflibercept", "aflibercept 8 mg (Eylea HD)", "stop"), ("Eylea", VABYSMO, None), ("Avastin", AVASTIN, "stop"), ("Triesence", "triamcinolone (Triesence)", "stop"),
    ("latex", EYLEA, None), ("BAK", EYLEA, None), ("sulfa", EYLEA, None),
])
def test_an_allergy_and_the_drug_that_was_injected(allergy, drug, want):
    found = inject(drug, allergies=[allergy])
    assert [s for s, _ in found] == ([want] if want else [])
    assert not want or "given today, left eye" in found[0][1]


@pytest.mark.parametrize("allergy, want", [
    ("povidone-iodine", "stop"), ("Betadine", "stop"), ("iodine", "stop"), ("topical iodine", "stop"), ("iodine and contrast dye", "stop"), ("iodine, contrast", "stop"), ("Betadine / IV contrast", "stop"),
    # an allergy to the dye of a CT scan or to shellfish is not one to iodine
    ("iodine contrast", "info"), ("shellfish (iodine)", "info"), ("IV contrast dye", None), ("shellfish", None), ("chlorhexidine", None),
])
def test_the_iodine_before_every_injection(allergy, want):
    for drug in (None, EYLEA):                                       # also before the drug was chosen
        assert [s for s, _ in inject(drug, allergies=[allergy])] == ([want] if want else []), drug
    both = inject(EYLEA, "OU", allergies=[allergy])
    assert len(both) == bool(want)                                   # both eyes: said once
    assert not want or "Povidone-iodine" in both[0][1]


def test_without_an_injection_there_is_no_iodine():
    laser = Code(code="67228", description="", modifiers=["LT"])
    assert drug_check.visit(lists(["Betadine"]), "", [], [laser], [], [], "", ADULT, DAY) == []


INFECTED, IRITIS = (None, "Purulent endophthalmitis, left eye", "NA"), ("H20.012", "Primary iridocyclitis, left eye", "OS")


@pytest.mark.parametrize("problem, drug, eye, want", [
    (INFECTED, EYLEA, "OS", "stop"), (INFECTED, EYLEA, "OU", "stop"), (INFECTED, EYLEA, "OD", None), (INFECTED, "vancomycin 1 mg", "OS", None), (INFECTED, "ceftazidime", "OS", None),     # the antibiotic is the treatment
    ((None, "History of endophthalmitis 2019", "OS"), EYLEA, "OS", "info"), ((None, "Endophthalmitis resolved", "OS"), VABYSMO, "OS", "info"), (("B00.52", "Herpesviral keratitis", "OS"), AVASTIN, "OS", "stop"),
    (("H00.014", "Hordeolum externum left upper eyelid", "OS"), "triamcinolone (Triesence)", "OS", "stop"),
    (IRITIS, EYLEA, "OS", "stop"), (IRITIS, EYLEA, "OD", None), (IRITIS, "brolucizumab (Beovu)", "OS", "stop"), (IRITIS, "avacincaptad pegol (Izervay)", "OS", "stop"), (IRITIS, AVASTIN, "OS", "info"), (IRITIS, OZURDEX, "OS", None),
    (("H40.1122", "Primary open-angle glaucoma, left eye, moderate stage", "OS"), OZURDEX, "OS", "info"), (("H40.1122", "Primary open-angle glaucoma, left eye, moderate stage", "OS"), EYLEA, "OS", None),
    (("O09.90", "Pregnancy, 20 weeks", "NA"), EYLEA, "OS", "info"), (("H35.3221", "Exudative AMD, left eye", "OS"), EYLEA, "OS", None), ((None, "Blepharitis", "OU"), EYLEA, "OS", None),
    ((None, "Family history of uveitis", "NA"), EYLEA, "OS", None), ((None, "Asthma", "NA"), EYLEA, "OS", None), ((None, "Dialysis", "NA"), "methotrexate 400 mcg", "OS", None),
])
def test_a_disease_and_the_drug_that_was_injected(problem, drug, eye, want):
    assert [s for s, _ in inject(drug, eye, problems=[problem])] == ([want] if want else [])


def test_todays_diagnosis_counts_too_and_only_once():
    assert [s for s, _ in inject(EYLEA, today=[IRITIS])] == ["stop"] == [s for s, _ in inject(EYLEA, today=[IRITIS], problems=[IRITIS])]
    assert inject(EYLEA, "OD", today=[IRITIS]) == []
    assert [s for s, _ in inject(EYLEA, today=[INFECTED and ("H44.002", "Unspecified purulent endophthalmitis, left eye", "OS")], said="Assessment: endophthalmitis left eye.")] == ["stop"]
    # a prescription is judged as before: the diagnosis of today is not on the chart yet, but it is what the drug is for
    assert drug_check.visit(lists(), "", [MedDraft(name="prednisolone acetate", eye="OS", sig="q1h")], [], [], [Diagnosis(code=IRITIS[0], description=IRITIS[1], eye="OS")], "", ADULT, DAY) == []


@pytest.mark.parametrize("said, eye, stops", [
    ("She has a stye on the left upper lid. Injected Eylea left eye today.", "OS", 1), ("There is a hypopyon in the left eye.", "OS", 1),
    ("Risks including infection, endophthalmitis and retinal detachment were discussed. Injected Eylea left eye today.", "OS", 0), ("No sign of infection or inflammation. Injected Eylea left eye.", "OS", 0),
    ("Call right away for pain or redness, it may be endophthalmitis.", "OS", 0), ("Her mother lost an eye to endophthalmitis.", "OS", 0), ("Anterior chamber quiet, no iritis.", "OS", 0),
])
def test_an_infection_said_today(said, eye, stops):
    assert [s for s, _ in inject(EYLEA, eye, said=said)] == ["stop"] * stops


def test_an_injected_steroid_is_not_the_cream():
    """Kenalog is also a cream and a shot in the arm: only what went into the eye is judged by what a label says about the eye."""
    stye = [("H00.014", "Hordeolum externum left upper eyelid", "OS")]
    assert prescribe(("triamcinolone cream", "NA", "twice a day"), problems=stye) == []


def test_two_alike_take_the_first_and_the_second_answer():
    twice = [Code(code="67028", description="", modifiers=["LT"])] * 2
    drugs = [m["name"] for m in drug_check.given(twice, [Detail(code="67028", eye="OS", drug="Eylea"), Detail(code="67028", eye="OS", drug="Ozurdex")])]
    assert drugs == ["Eylea", "Ozurdex", "povidone-iodine"]


def test_a_drug_nobody_knows_is_not_called_checked():
    (level, text), = inject("Zyxadrine")
    assert level == "info" and "Not checked" in text


# ---------- two drugs, and age ----------

BRIM = ("brimonidine 0.2%", "OU", "three times a day")


@pytest.mark.parametrize("mao", ["phenelzine 15 mg", "Nardil", "tranylcypromine", "Marplan", "selegiline", "Emsam patch", "rasagiline", "Azilect", "Xadago", "linezolid 600 mg"])
def test_an_mao_inhibitor_and_brimonidine(mao):
    pill = (mao, "NA", "daily")
    for found in (prescribe(BRIM, listed=[pill]), prescribe(pill, listed=[BRIM]), prescribe(BRIM, pill), prescribe(("Combigan", "OD", "BID"), listed=[pill]), prescribe(("Iopidine", "OS", "once"), listed=[pill])):
        assert [s for s, _ in found if s == "stop"] == ["stop"], found
    assert [s for s, _ in prescribe(("latanoprost", "OU", "qhs"), listed=[pill])] == []
    shown = drug_check.on_the_list(lists(medications=[BRIM, pill]), ADULT, DAY)
    assert [a["severity"] for a in shown] == ["warn"] and "On the medication list" in shown[0]["message"]


@pytest.mark.parametrize("pill", ["sertraline 50 mg", "amitriptyline", "levodopa", "tramadol", "metoprolol"])
def test_other_tablets_are_not_mao_inhibitors(pill):
    assert not [m for s, m in prescribe(BRIM, listed=[(pill, "NA", "daily")]) if "rule" in m]


@pytest.mark.parametrize("new, listed, plan, want", [
    ([("timolol 0.5%", "OU", "BID"), ("Cosopt", "OU", "BID")], [], "", 1),
    ([("timolol 0.5%", "OD", "BID"), ("Cosopt", "OS", "BID")], [], "", 0),                                  # one in each eye
    ([("latanoprost", "OU", "qhs"), ("Lumigan", "OD", "qhs")], [], "", 1),
    ([("Diamox", "NA", "BID"), ("methazolamide", "NA", "BID")], [], "", 1),
    ([("Betoptic", "OU", "BID")], [("timolol", "OU", "BID")], "", 1),
    ([("Betoptic", "OU", "BID")], [("timolol", "OU", "BID")], "Stop timolol, start Betoptic.", 0),           # it replaces it
    ([("Lumigan", "OU", "qhs")], [("latanoprost", "OU", "qhs")], "Switch latanoprost to Lumigan.", 0),
    ([("Lumigan", "OU", "qhs")], [("latanoprost", "OU", "qhs")], "Start Lumigan.", 1),
    ([("latanoprost", "OU", "qhs")], [("latanoprost", "OU", "qhs")], "Continue latanoprost.", 0),            # the same line goes on
    ([("timolol", "OU", "qam")], [("timolol", "OU", "BID")], "", 0),                                         # its directions change
    ([("Cosopt", "OU", "BID")], [("timolol", "OU", "BID")], "", 0),                                          # the signing window asks whether it replaces it
    ([("timolol", "OU", "stop"), ("Cosopt", "OU", "BID")], [], "", 0),
    ([("brimonidine", "OU", "BID"), ("timolol", "OU", "BID"), ("latanoprost", "OU", "qhs"), ("dorzolamide", "OU", "BID")], [], "", 0),     # four kinds: ordinary treatment
    ([("acetazolamide", "NA", "BID"), ("dorzolamide", "OU", "BID")], [], "", 0),
    ([("prednisolone acetate", "OD", "QID"), ("ketorolac", "OD", "QID"), ("moxifloxacin", "OD", "QID")], [], "", 0),
])
def test_the_same_kind_of_drug_twice(new, listed, plan, want):
    assert [s for s, _ in prescribe(*new, listed=listed, plan=plan)] == ["info"] * want


def test_an_mao_inhibitor_that_ends_today_still_counts():
    """Its effect lasts for about two weeks after the last tablet."""
    assert "stop" in [s for s, _ in prescribe(BRIM, listed=[("phenelzine", "NA", "daily")], plan="Stop phenelzine.")]


@pytest.mark.parametrize("born, drug, want", [
    (dt.date(2026, 2, 20), "brimonidine 0.2%", ["stop"]), (dt.date(2024, 12, 25), "Combigan", ["stop"]), (dt.date(2024, 12, 24), "brimonidine 0.2%", []), (dt.date(2026, 2, 20), "timolol 0.25%", []),
    (None, "brimonidine 0.2%", []), (dt.date(2024, 2, 29), "Alphagan P", []),
])
def test_brimonidine_and_the_youngest(born, drug, want):
    assert [s for s, _ in prescribe((drug, "OU", "BID"), born=born)] == want
    assert len(drug_check.on_the_list(lists(medications=[(drug, "OU", "BID")]), born, DAY)) == len(want)


def test_each_warning_has_a_name_of_its_own():
    """A confirmation is bound to one warning: two of them must never share an id."""
    found = drug_check.visit(lists(["Eylea", "iodine"], [INFECTED, IRITIS], [("phenelzine", "NA", "daily"), ("Nardil", "NA", "daily")]), "",
                             [MedDraft(name="brimonidine", eye="OD", sig="BID"), MedDraft(name="brimonidine", eye="OS", sig="TID"), MedDraft(name="Eylea", eye="OS", sig="")],
                             [Code(code="67028", description="", modifiers=["50"])], [Detail(code="67028", eye=e, drug="Eylea") for e in ("OD", "OS")], [], "", ADULT, DAY)
    ids = [a["id"] for a in found]
    assert len(ids) == len(set(ids)) > 8 and all({"severity", "message", "source"} <= set(a) for a in found)


def test_the_short_lists_are_whole():
    kinds = {k: {x.strip() for x in v.split(",")} for k, v in labels.KINDS.items()}
    assert all(x in cds.DRUGS for v in kinds.values() for x in v)
    rows = [(a, b, *rest) for a, b, *rest in labels.PAIRS]
    assert all(a in kinds and b in kinds and level in ("stop", "info") and why and link.startswith("https://") for a, b, level, why, link in rows)
    assert all(k in kinds and why and link.startswith("https://") for k, why, link in labels.TWICE)
    assert all(k in kinds and years and level == "stop" and link.startswith("https://") for k, years, level, why, link in labels.AGES)


# ---------- nothing new on a visit where nothing is wrong ----------

def test_the_correct_visits_get_no_new_line_whatever_was_injected():
    visits = json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text(encoding="utf-8"))
    injections = 0
    for x in visits:
        c, meds = x["chart"], [MedDraft(name=n, eye=e, sig=s) for n, e, s in x["meds"]]
        chart = lists(c.get("allergies", ()), c.get("problems", ()), c.get("medications", ()))
        dx, words = [Diagnosis(code=a, description=b, eye=e) for a, b, e in x["dx"]], f"{x['a']}\n{x['p']}"
        for drug in (None, EYLEA, VABYSMO, AVASTIN, "ranibizumab (Lucentis)", "brolucizumab (Beovu)"):
            proc = [Code(code=k, description=d, modifiers=m) for k, d, *m in x["proc"]]
            detail = [Detail(code="67028", eye=e, drug=drug) for e in ("OD", "OS")]
            injections += any(p.code == "67028" for p in proc)
            assert drug_check.visit(chart, x["say"], meds, proc, detail, dx, words, ADULT, DAY) == [], (x["name"], drug)
        assert drug_check.on_the_list(chart, ADULT, DAY) == [], x["name"]
    assert injections == 36


@pytest.mark.parametrize("said, drug", [
    ("Doctor: How is your husband?\nPatient: He is back in the hospital with his heart failure.\nDoctor: I am sorry. Start timolol, both eyes.", "timolol"),
    ("Doctor: How is your wife?\nPatient: She was short of breath, it is her heart failure again.\nDoctor: Start timolol, both eyes.", "timolol"),
])
def test_a_relatives_illness_is_a_quiet_line(said, drug):
    found = said_risks.alerts({"allergies": [], "problems": []}, said, [{"name": drug, "eye": "OU", "sig": "BID"}])
    assert [a["severity"] for a in found] == ["info"] and "probably a relative's" in found[0]["message"]
    assert said_risks.reminders(*said_risks.not_on_chart({"allergies": [], "problems": []}, said)) == []


@pytest.mark.parametrize("said, drug", [
    ("Patient: My husband drove me. I have asthma.\nDoctor: Start timolol, both eyes.", "timolol"),
    ("Her husband is here with her. She has heart failure. Start timolol.", "timolol"),
    ("Mother had glaucoma. Patient has COPD. Start timolol.", "timolol"),
])
def test_the_patients_own_illness_beside_a_relative_still_stops(said, drug):
    assert [a["severity"] for a in said_risks.alerts({"allergies": [], "problems": []}, said, [{"name": drug, "eye": "OU", "sig": "BID"}])] == ["stop"]


CASES = json.loads((pathlib.Path(__file__).parent / "drugs_given_cases.json").read_text())


def _case(drug, eye="OS", code="67028", said="", today=(), meds=(), listed=(), plan="", al=(), pr=()):
    """One line of drugs_given_cases.json: what a drug injected into this eye (None: not chosen yet; eye "none": no injection) and these prescriptions raise."""
    chart = lists(al, [p if isinstance(p, list) else (None, p, "NA") for p in pr], listed)
    given = [] if eye == "none" else [Code(code=code, description="", modifiers=[SIDE[eye]])]
    return drug_check.visit(chart, said, [MedDraft(name=n, eye=e, sig=s) for n, e, s in meds], given, [Detail(code=code, eye=x, drug=drug) for x in (("OD", "OS") if eye == "OU" else (eye,))] if given else [],
                            [Diagnosis(code=c, description=d, eye=e) for c, d, e in today], plan, ADULT, DAY)


def _right(want, found):
    got = sorted(a["severity"] for a in found)
    return ("stop" in got) if want == "stop+" else ("stop" not in got) if want == "-stop" else got == sorted(x for x in want.split(",") if x)


def test_the_reviewers_cases_stay_right():
    """Written by reviewers who tried to break it: allergies as people type them, consent talk, old and other eyes' infections, tapers. "gaps" are known and still wrong."""
    wrong = [[want, drug, k, [a["message"] for a in found]] for want, drug, k in CASES["cases"] for found in [_case(drug, **k)] if not _right(want, found) or len({a["id"] for a in found}) < len(found)]
    assert wrong == [] and len(CASES["cases"]) > 2200
    assert [c for c in CASES["gaps"] if _right(c[0], _case(c[1], **c[2]))] == [], "a gap was closed: move it to the cases"


def test_one_allergy_and_both_eyes_is_one_warning():
    (level, message), = inject(EYLEA, "OU", allergies=["Eylea"])
    assert level == "stop" and "given today, both eyes" in message


def test_two_diagnoses_with_one_code_have_names_of_their_own():
    found = drug_check.visit(lists(), "", [], [Code(code="67028", description="", modifiers=["50"])], [Detail(code="67028", eye=e, drug=EYLEA) for e in ("OD", "OS")],
                             [Diagnosis(code="H44.009", description="Endophthalmitis", eye=e) for e in ("OD", "OS")], "", ADULT, DAY)
    assert len({a["id"] for a in found}) == len(found) == 2


@pytest.mark.parametrize("said", ["Patient: My husband has asthma and so do I.\nDoctor: Start timolol.", "Patient: My father had heart failure. I got it as well.\nDoctor: Start timolol.",
                                  "Here with his daughter. She reports a history of asthma. Start timolol.", "His wife interprets. She says heart failure. Start timolol.",
                                  "Patient: My daughter has a cat. She knows I have asthma.\nDoctor: Start timolol."])
def test_who_tells_it_is_not_who_has_it(said):
    assert [a["severity"] for a in said_risks.alerts({"allergies": [], "problems": []}, said, [{"name": "timolol", "eye": "OU", "sig": "BID"}])] == ["stop"]


def test_a_long_dictation_does_not_make_it_slow():
    import time
    start = time.process_time()
    inject(EYLEA, said=("she was seen for uveitis in the left eye and we talked about it at length " * 300)[:20000])
    assert time.process_time() - start < 5


# ---------- the real routes ----------

def test_the_drug_pressed_before_signing_stops_the_signature(env, h):
    """The live check, the saved draft and /sign say the same; another drug clears it; keeping it needs the physician's yes and leaves no task about a pharmacy."""
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, text="Macula OD subretinal fluid. Intravitreal injection OD today without complication. Assessment: wet AMD OD. Plan: return 6 weeks.")
    assert c.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "Eylea", "reaction": "swelling"}).status_code == 201
    body["billing"]["procedures"] = [{"code": "67028", "description": "Intravitreal injection", "modifiers": ["RT"]}]
    ask = lambda drug: c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": [], "procedures": body["billing"]["procedures"], "treatments": [{"code": "67028", "eye": "OD", "drug": drug}]}).json()  # noqa: E731
    assert [a["severity"] for a in ask(EYLEA)] == ["stop"] and ask(VABYSMO) == [] == ask(None)
    assert c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": []}).json() == []       # an older page sends only the prescriptions
    body["treatments"] = [{"code": "67028", "eye": "OD", "drug": EYLEA}]
    item, = [i for i in save(c, h, eid, body).json()["review"]["items"] if i["category"] == "alert"]
    assert item["blocking"] and "given today, right eye: documented allergy to Eylea (swelling)" in item["message"]
    body["working_revision"] = 1
    refused = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert refused.status_code == 422 and [i["message"] for i in refused.json()["detail"]["review"]["items"] if i["category"] == "alert"] == [item["message"]]
    yes = confirm_items(refused.json()["detail"]["review"]["items"])
    other = {**body, "treatments": [{"code": "67028", "eye": "OD", "drug": "aflibercept 8 mg (Eylea HD)"}], "acknowledgements": yes}
    assert c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=other).status_code in (409, 422)      # the yes was for the other product
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "acknowledgements": yes})
    assert r.status_code == 200, r.text
    assert not owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND title LIKE 'Alert overridden%%'", pid)
    assert owner_rows(env, "SELECT drug FROM treatments WHERE encounter_id = %s", eid)[0]["drug"] == EYLEA


def test_a_pair_that_is_kept_still_tells_the_technician(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, text=TEXT)
    assert c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": "phenelzine 15 mg", "eye": "NA", "sig": "three times a day"}).status_code == 201
    body["medications"] = [{"name": "brimonidine 0.2%", "eye": "OU", "sig": "BID"}]
    refused = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert refused.status_code == 422 and any("phenelzine" in i["message"] and i["kind"] == "alert" for i in refused.json()["detail"]["review"]["items"])
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "acknowledgements": confirm_items(refused.json()["detail"]["review"]["items"])})
    assert r.status_code == 200, r.text
    assert len(owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND title LIKE 'Alert overridden%%'", pid)) == 1


def test_a_drug_the_technician_adds_later_is_checked_too(env, h):
    """The physician signed without naming the drug: nobody could compare it. When it is filled in, a clash with the chart becomes the physician's urgent task."""
    c = env["client"]
    for allergy, said, tasks in (("Eylea", "", 1), ("latex", "", 0), ("latex", "She is allergic to Eylea. ", 1)):
        eid, pid, _, body = new_visit(c, h, text=said + "Macula OD subretinal fluid. Intravitreal injection OD today without complication. Assessment: wet AMD OD. Plan: return 6 weeks.")
        assert c.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": allergy, "reaction": "swelling"}).status_code == 201
        body["billing"]["procedures"] = [{"code": "67028", "description": "Intravitreal injection", "modifiers": ["RT"]}]
        refused = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
        if refused.status_code != 200:
            refused = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "acknowledgements": confirm_items(refused.json()["detail"]["review"]["items"])})
        assert refused.status_code == 200, refused.text
        row, = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)
        assert c.post(f"/treatments/{row['treatment_id']}/fill", headers=h["technician"], json={"drug": EYLEA}).status_code == 200
        found = owner_rows(env, "SELECT role, urgent, detail FROM tasks WHERE patient_id = %s AND title LIKE 'Drug warning after the injection%%'", pid)
        assert len(found) == tasks and all(t["role"] == "provider" and t["urgent"] and "allergy to eylea" in t["detail"].lower() for t in found)
