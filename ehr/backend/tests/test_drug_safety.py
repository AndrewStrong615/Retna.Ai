"""A prescribed drug against the allergies and diseases of the chart (drug_labels.py, cds.py) and against those said today (said_risks.py).
"stop" = the label rules it out, "info" = one quiet line, "" = nothing at all: a warning about nothing is as much a fault here as a missing one."""
import json
import pathlib

import pytest

from app import cds, diseases, said_risks
from app import drug_labels as labels
from tests.review_util import confirm_items
from tests.test_integrity import TEXT, h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env  # noqa: F401
from tests.test_physician_drafts import save

EMPTY = {"allergies": [], "problems": []}


def level(drug, allergy=None, reaction=None, problem=None, eye="OU", problem_eye="NA", sig="BID"):
    al = [{"substance": allergy, "reaction": reaction, "recorded_at": "2026-01-01"}] if allergy else []
    pr = [{"code": problem[0] or None, "description": problem[1], "eye": problem_eye, "status": "active"}] if problem else []
    found = [a["severity"] for a in cds.alerts(al, pr, [{"name": drug, "eye": eye, "sig": sig}]) if not a["id"].startswith("cds:unknown")]
    assert len(found) < 2
    return found[0] if found else ""


@pytest.mark.parametrize("allergy, drug, want", [
    ("morphine sulfate", "atropine 1%", ""), ("atropine sulfate", "Diamox", ""), ("sulfa", "Polytrim", ""), ("sulfa", "polymyxin B sulfate-trimethoprim", ""), ("Bactrim", "Polytrim", "stop"),
    ("sulfur", "Diamox", "stop"), ("sulfites", "Diamox", ""), ("sulfites", "Pred Forte", "stop"), ("penicillin, tolerates Keflex", "Keflex", ""), ("penicillin", "Keflex", "info"), ("PCN", "doxycycline", ""),
    ("codeine", "ketorolac", ""), ("shellfish", "povidone iodine", ""), ("latex", "latanoprost", ""), ("clindamycin", "azithromycin", ""), ("vancomycin", "erythromycin", ""), ("Zpak", "erythromycin ointment", "stop"),
    ("mold", "moxifloxacin", ""), ("moxifloxicin", "Vigamox", "stop"), ("Cipro", "ofloxacin", "stop"), ("steroids", "Durezol", "stop"), ("prednisone", "prednisolone acetate", "stop"), ("BAK", "Travatan Z", ""), ("BAK", "timolol PF", ""),
    ("preservatives", "Cosopt PF", ""), ("preservatives", "Cosopt", "stop"), ("thimerosal", "Viroptic", "stop"), ("tree nuts", "fish oil", ""), ("erythromycin", "doxycycline", ""), ("neomycin", "tobramycin", "stop"),
    ("timolol", "betaxolol", "info"), ("beta blockers", "betaxolol", "stop"), ("latanoprost", "bimatoprost", ""), ("lidocaine", "proparacaine", ""), ("acetaminophen", "ketorolac", ""), ("Tylenol with codeine", "Acular", ""), ("NSAIDs", "AREDS", ""),
    ("Neosporin", "Maxitrol", "stop"), ("Neosporin", "Polytrim", "stop"), ("contrast dye", "fluorescein", ""), ("eye drops", "artificial tears", ""), ("vitamin K", "vitamin C", ""), ("NKDA", "timolol", ""), ("none", "timolol", ""),
    ("adhesive tape", "timolol", ""), ("amoxicillin/clavulanate", "Augmentin", "stop"), ("tetracyclines", "minocycline", "stop"), ("iodine", "Betadine", "stop"), ("Celebrex", "ketorolac", "stop"), ("sulfasalazine", "acetazolamide", "stop"),
    ("clonidine", "apraclonidine", "stop"), ("acyclovir", "ganciclovir gel", "info"), ("hydrocortisone cream", "loteprednol", "stop"), ("hydrochlorothiazide", "acetazolamide", ""), ("Zyrtec", "ketotifen", ""),
    ("amoxicillin", "Augmentin", "stop"), ("brimonidine", "Combigan", "stop"), ("ranibizumab", "Lucentis", "stop"), ("latanoprost", "Vyzulta", "stop"), ("acyclovir", "Valtrex 1 g", "stop"), ("acyclovir", "famciclovir 500 mg", "info"),
    ("tobramycin", "gentamicin", "stop"), ("levofloxacin", "Vigamox", "stop"), ("aspirin (asthma, hives)", "ketorolac", "stop"), ("BAK", "Lotemax ointment", ""), ("metoprolol", "timolol", "info"),
])
def test_an_allergy_and_a_drug(allergy, drug, want):
    assert level(drug, allergy) == want


@pytest.mark.parametrize("allergy, reaction, drug, want",     [("aspirin", "GI upset", "ketorolac", "info"), ("aspirin", "hives", "ketorolac", "stop"), ("prednisone", "insomnia", "Pred Forte", "info"), ("erythromycin", "nausea and vomiting", "azithromycin", "info"), ("erythromycin", "nausea, rash", "azithromycin", "stop"), ("ketorolac", "nausea", "ketorolac", "stop"), ("aspirin", None,"ketorolac", "stop")])
def test_an_upset_stomach_is_no_allergy_to_the_whole_family(allergy, reaction, drug, want):
    assert level(drug, allergy, reaction) == want


@pytest.mark.parametrize("code, words, drug, want", [
    ("", "First degree AV block", "timolol", ""), ("I44.0", "First degree AV block", "timolol", ""), ("", "2nd degree heart block", "timolol", "stop"), ("", "Right bundle branch block", "timolol", ""), ("", "Bradycardia, pacemaker", "Betimol", "stop"),
    ("I11.9", "Hypertensive heart disease without heart failure", "timolol", ""), ("", "CHF", "levobunolol", "stop"), ("", "chf, compensated", "Cosopt", "stop"), ("", "HFpEF", "timolol", "stop"), ("", "atrial fibrillation", "timolol", ""),
    ("", "Hypertension", "timolol", ""), ("", "Sick sinus syndrome", "timolol", "stop"), ("", "CHF", "dorzolamide", ""), ("", "COPD", "betaxolol", "info"), ("", "COPD", "brimonidine", ""), ("", "asthma", "latanoprost", ""),
    ("", "CKD", "Diamox", "stop"), ("", "CKD stage 2", "Diamox", ""), ("N18.2", "Chronic kidney disease, stage 2 (mild)", "Diamox", ""), ("N18.30", "Chronic kidney disease, stage 3 unspecified", "Diamox", "info"), ("", "CKD 3b", "methazolamide", "info"),
    ("", "stage IV chronic kidney disease", "methazolamide", "stop"), ("", "ckd5", "Diamox", "stop"), ("", "on dialysis", "acetazolamide", "stop"), ("", "CKD stage 3, not on dialysis", "acetazolamide", "info"), ("", "kidney stones", "acetazolamide", ""),
    ("", "ESRD", "dorzolamide", "info"), ("", "ESRD", "Valtrex 1 g", "info"), ("", "ESRD", "latanoprost", ""), ("", "Fatty liver", "acetazolamide", ""), ("", "Cirrhosis", "acetazolamide", "stop"), ("", "hyponatremia", "acetazolamide", "stop"),
    ("", "low sodium diet", "acetazolamide", ""), ("", "Addison's disease", "acetazolamide", "stop"), ("I12.9", "Hypertensive chronic kidney disease with stage 1 through stage 4 chronic kidney disease", "acetazolamide", "info"),
    ("I12.0", "Hypertensive chronic kidney disease with stage 5 chronic kidney disease or end stage renal disease", "acetazolamide", "stop"),
    ("", "HSV keratitis", "Pred Forte", "stop"), ("", "dendritic ulcer", "Durezol", "stop"), ("", "History of HSV keratitis", "Pred Forte", "info"), ("", "HSV stromal keratitis", "Pred Forte", "info"), ("", "Herpes zoster keratitis", "Pred Forte", ""),
    ("", "Genital herpes", "Pred Forte", ""), ("", "herpes labialis", "Pred Forte", ""), ("", "shingles", "Pred Forte", ""), ("B00.52", "Herpesviral keratitis", "Tobradex", "stop"), ("", "herpes simplex keratitis", "prednisolone acetate", "stop"),
    ("", "ocular herpes", "lotemax", "stop"), ("", "fungal keratitis", "Pred Forte", "stop"), ("", "fungal keratitis", "natamycin", ""), ("H16.061", "Mycotic corneal ulcer, right eye", "FML", "stop"), ("", "toenail fungus", "Pred Forte", ""),
    ("", "corneal ulcer", "Pred Forte", "info"), ("H16.041", "Marginal corneal ulcer, right eye", "Pred Forte", ""), ("", "HSV keratitis", "Zirgan", ""),
    ("", "narrow angles", "atropine", "stop"), ("", "narrow angles s/p LPI", "atropine", "info"), ("", "narrow angles, needs LPI", "atropine", "stop"), ("", "narrow angles, untreated", "cyclopentolate", "stop"), ("", "Primary open angle glaucoma", "atropine", ""),
    ("H40.1131", "Primary open-angle glaucoma, bilateral, mild stage", "cyclopentolate", ""), ("H40.011", "Open angle with borderline findings, low risk, right eye", "cyclopentolate", ""), ("H40.2211", "Chronic angle-closure glaucoma, right eye, mild stage", "Cyclogyl", "stop"),
    ("H40.031", "Anatomical narrow angle, right eye", "pilocarpine", ""), ("", "iritis", "latanoprost", "info"), ("", "anterior uveitis", "prednisolone acetate", ""), ("", "Pregnant, 20 weeks", "doxycycline", "stop"), ("", "pregnancy test negative", "doxycycline", ""),
    ("", "not pregnant", "doxycycline", ""), ("", "breast cancer", "methotrexate", ""), ("", "myasthenia gravis", "timolol", "info"), ("", "Family history of heart failure", "timolol", ""), ("Z82.49", "Family history of ischemic heart disease and heart failure", "timolol", ""),
    ("J45.909", "Unspecified asthma, uncomplicated", "timolol", "stop"), ("", "asthma as a child", "timolol", "stop"), ("", "MG", "timolol", ""), ("", "Diabetes, on dialysis MWF", "Diamox", "stop"), ("", "chronic angle closure", "Diamox", ""), ("", "angle closure ruled out", "atropine", ""),
    ("", "kidney transplant 2019", "Diamox", ""), ("", "Heart murmur", "timolol", ""), ("", "heart attack 2015", "timolol", ""),
    ("", "Marginal corneal ulcer", "Pred Forte", ""), ("", "Sickle cell disease", "acetazolamide", ""), ("", "Steroid responder", "Pred Forte", ""), ("O09.90", "Pregnancy", "latanoprost", ""), ("O09.90", "Pregnancy", "acetazolamide", "info"),
    ("Z33.1", "Pregnant state, incidental", "methotrexate", "stop"), ("", "CKD stage 4, was stage 3 last year", "Diamox", "stop"),
])
def test_a_disease_and_a_drug(code, words, drug, want):
    assert level(drug, problem=(code, words)) == want


def test_a_disease_of_the_other_eye_does_not_count():
    narrow = ("H40.032", "Anatomical narrow angle, left eye")
    assert level("atropine", problem=narrow, eye="OD", problem_eye="OS") == ""
    assert level("atropine", problem=narrow, eye="OS", problem_eye="OS") == level("atropine", problem=narrow, eye="OU", problem_eye="OS") == "stop"
    assert level("timolol", problem=("", "asthma"), eye="OD", problem_eye="OS") == "stop"            # the lungs belong to both


@pytest.mark.parametrize("said, drug, stops",     [("He has heart block. Start timolol both eyes.", "timolol", 1), ("He is on dialysis. Start Diamox 250 mg.", "Diamox", 1), ("His father died of heart failure. Start timolol.", "timolol", 0), ("Timolol can cause bradycardia. Start timolol.", "timolol", 0),
    ("No heart block, no asthma. Start timolol.", "timolol", 0), ("She is 20 weeks pregnant. Start doxycycline.", "doxycycline", 1), ("Do not become pregnant on methotrexate.", "methotrexate", 0), ("If you get pregnant, stop the methotrexate.", "methotrexate", 0), ("Not pregnant. Start doxycycline.", "doxycycline", 0),
    ("Assessment: HSV dendritic keratitis right eye. Start prednisolone acetate four times a day right eye.", "prednisolone acetate", 1), ("Cornea clear, no dendrites. Uveitis. Start prednisolone acetate.", "prednisolone acetate", 0), ("Old herpetic scar left eye. Start prednisolone acetate.", "prednisolone acetate", 0),
    ("Angles narrow both eyes. Start atropine.", "atropine", 1), ("Angles open, not narrow. Start atropine.", "atropine", 0), ("Narrow angles, LPI patent both eyes. Start atropine.", "atropine", 0), ("Risk of angle closure discussed. Start atropine.", "atropine", 0), ("Pulse is fine, he has a pacemaker for complete heart block. Start timolol.", "timolol", 1),
    ("Pregnancy test negative. Start doxycycline.", "doxycycline", 0), ("Wife is pregnant. Start doxycycline.", "doxycycline", 0), ("She has CKD stage 4. Start acetazolamide.", "acetazolamide", 1), ("History of CHF, on metoprolol. Start timolol.", "timolol", 1), ("Pressure 34, blood pressure and heart failure clinic follow-up. Start timolol", "timolol", 1)])
def test_a_disease_said_today(said, drug, stops):
    found = [a for a in said_risks.alerts(EMPTY, said, [{"name": drug, "eye": "OU", "sig": "BID"}]) if a["severity"] == "stop"]
    assert len(found) == stops and all("said today" in a["message"] for a in found)


@pytest.mark.parametrize("sig, quiet", [("stop", True), ("Discontinue both eyes", True), ("hold", True), ("stop after one week", False), ("twice a day, then stop", False), ("", False)])
def test_a_line_that_only_takes_the_drug_away(sig, quiet):
    assert (level("timolol", problem=("", "asthma"), sig=sig) == "") is quiet


def test_a_drug_that_is_not_in_the_list_is_named_and_never_blocks():
    a, = cds.alerts([], [], [{"name": "Zyxadrine 1%", "eye": "OU", "sig": "BID"}])
    assert a["severity"] == "info" and "Not checked" in a["message"] and "Zyxadrine 1%" in a["message"]
    for name in ("AREDS 2 vitamins", "preservative free artificial tears", "Refresh PM", "warm compresses", "Lumify", "PCN VK", "timolol-dorzolamide", "bacitracin/polymyxin ointment", "fortified vancomycin"):
        assert cds.known(name), name
    assert not cds.on_the_list([], [], [{"name": "Zyxadrine"}])            # what the patient already takes is no news


def test_the_medication_list_shows_only_what_a_label_rules_out():
    heart = [{"code": "I44.2", "description": "Complete heart block", "eye": "NA", "status": "active"}, {"code": "G70.00", "description": "Myasthenia gravis", "eye": "NA", "status": "active"}]
    found = cds.on_the_list([], heart, [{"name": "Timolol 0.5%", "eye": "OU"}])
    assert [a["severity"] for a in found] == ["warn"] and "heart block" in found[0]["message"]


def test_the_table_is_whole():
    assert all(len(line.split("|")) == 6 and line.split("|")[-1].strip() for line in labels.DRUGS.strip().splitlines())      # every row names its label
    risks = {r for d in cds.DRUGS.values() for r in d.risks}
    assert risks == {r[0].removeprefix("oral ") for r in labels.RISKS} and {r[1] for r in labels.RISKS} <= set(diseases.DISEASES) and all(r[2] in ("stop", "info") and r[4].startswith("https://") for r in labels.RISKS)
    assert {f for d in cds.DRUGS.values() for f in d.families} == set(labels.FAMILIES) and {b for d in cds.DRUGS.values() for b in d.bottle} == set(labels.IN_THE_BOTTLE)
    assert all(x in cds.DRUGS for names in cds.NAMES.values() for x in names)
    for brand, generic in cds.BRANDS.items():                                # med_list.py's shorter list says the same
        assert brand == "vyzulta" or set(generic.split()) <= cds.read(brand).ingredients, brand


def test_the_correct_visits_get_no_new_line():
    """38 whole visits with a correct draft (whole_visits.json): no stop, no caution, no "not checked"."""
    for x in json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text(encoding="utf-8")):
        chart = {"problems": [dict(code=c, description=t, eye=e, status="active") for c, t, e in x["chart"].get("problems", ())],
                 "allergies": [dict(substance=s, reaction=None, recorded_at="2026-01-01") for s in x["chart"].get("allergies", ())]}
        assert said_risks.alerts(chart, x["say"], [dict(name=n, eye=e, sig=s) for n, e, s in x["meds"]]) == [], x["name"]


def test_heart_block_said_today_reaches_the_physician_and_the_technician(env, h):
    """The screen gets a blocking item and a quiet line; signing needs the yes; the technician is asked to record the heart block, once it is there it counts."""
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, text=TEXT + " He has complete heart block.")
    body["medications"] = [{"name": "timolol 0.5%", "eye": "OU", "sig": "BID"}, {"name": "Zyxadrine", "eye": "OU", "sig": "BID"}]
    items = [i for i in save(c, h, eid, body).json()["review"]["items"] if i["category"] == "alert"]
    assert [(i["kind"], i["blocking"], bool(i["actions"])) for i in items] == [("alert", True, True), ("note", False, False)]
    assert "heart block" in items[0]["message"] and "Not checked" in items[1]["message"]
    body["working_revision"] = 1
    refused = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert refused.status_code == 422
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "acknowledgements": confirm_items(refused.json()["detail"]["review"]["items"])})
    assert r.status_code == 200, r.text
    mine = lambda: [t["status"] for t in owner_rows(env, "SELECT status FROM tasks WHERE patient_id = %s AND title = 'Mentioned, not on the problem list: slow heartbeat, heart block or heart failure'", pid)]  # noqa: E731
    assert mine() == ["open"]
    assert c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": "Complete heart block"}).status_code == 201
    assert mine() == ["done"]


def test_no_reminder_for_a_pregnancy_or_for_the_eye():
    text = "She is 20 weeks pregnant. Narrow angles both eyes. She is on dialysis."
    assert [t for t, *_ in said_risks.reminders(*said_risks.not_on_chart(EMPTY, text))] == ["Mentioned, not on the problem list: severe kidney disease"]


@pytest.mark.parametrize("words", ["heart block, ", "herpes simplex ", "ckd stage ", "narrow angle ", "no angle closure ", "a", "herpes of the "])
def test_long_and_odd_input_is_quick(words):
    import time
    t = time.perf_counter()
    said_risks.alerts(EMPTY, (words * 20000)[:20000], [{"name": "timolol", "eye": "OU", "sig": "BID"}])
    cds.alerts([{"substance": (words * 2000)[:2000], "recorded_at": "2026"}], [{"description": (words * 2000)[:2000]}], [{"name": (words * 200)[:200]}])
    assert time.perf_counter() - t < 3


CASES = json.loads((pathlib.Path(__file__).parent / "drug_safety_cases.json").read_text())


def test_the_reviewers_cases_stay_right():
    """About 2,000 cases three reviewers wrote to break it (their "gaps" are listed in the file: known and still wrong)."""
    wrong = [c for c in CASES["chart"] if ({"stop": "s", "info": "i"}.get(level(c[1], c[2] or None, c[3] or None, (c[4], c[5]) if c[4] or c[5] else None), "n")) not in c[0].split("/")]
    for want, drug, text in CASES["said"]:
        stops = any(a["severity"] == "stop" for a in said_risks.alerts(EMPTY, text, [{"name": drug, "eye": "OU", "sig": "BID"}]))
        wrong += [] if stops == (want == "S") else [[want, drug, text]]
    for text, meds in CASES["visits"]:
        wrong += [x["message"] for x in said_risks.alerts(EMPTY, text, [{"name": n, "eye": e, "sig": g} for n, e, g in meds]) if x["severity"] == "stop"]
    assert wrong == [] and len(CASES["chart"]) + len(CASES["said"]) > 1900


def chart(allergies=(), problems=()):
    return {"allergies": [{"substance": s, "reaction": r, "recorded_at": "2026-01-01"} for s, r in allergies],
            "problems": [{"code": None, "description": d, "eye": e, "status": "active"} for d, e in problems]}


@pytest.mark.parametrize("on_file, said, drug, eye, want", [
    # the chart knows less than what was said: it does not hide it
    (chart([("penicillin", "hives")]), "Allergic to Keflex.", "Keflex", "OU", "stop"),
    (chart([("timolol", "rash")]), "Allergic to beta blockers.", "Betagan", "OU", "stop"),
    (chart([("Cipro", "nausea")]), "Cipro gave her hives last year.", "Vigamox", "OU", "stop"),
    (chart(problems=[("CKD stage 3", "NA")]), "He is on dialysis now.", "Diamox", "OU", "stop"),
    (chart(problems=[("Old herpes keratitis scar", "NA")]), "New dendritic ulcer.", "Pred Forte", "OU", "stop"),
    (chart(problems=[("Anatomical narrow angle", "OD")]), "Narrow angle left eye now too.", "atropine", "OS", "stop"),
    (chart(problems=[("Narrow angles, LPI done", "OU")]), "Angle closure again, LPI closed.", "atropine", "OU", "stop"),
    # the chart says it more exactly: that wins
    (chart([("Cipro", "nausea")]), "She is allergic to Cipro.", "Vigamox", "OU", "info"),
    (chart(problems=[("CKD stage 2", "NA")]), "History of CKD.", "Diamox", "OU", ""),
    (chart(problems=[("Narrow angles, LPI done", "OU")]), "Narrow angles.", "atropine", "OU", "info"),
    # only the eye that was named
    (chart(), "Narrow angle left eye.", "atropine", "OD", ""),
    (chart(), "Dendritic ulcer right eye. Uveitis left eye.", "Pred Forte", "OS", ""),
    (chart(), "Dendritic ulcer right eye. Dendritic ulcer left eye as well.", "Pred Forte", "OS", "stop"),
    (chart(), "Narrow angles both eyes. LPI done in the right eye.", "atropine", "OS", "stop"),
    (chart(), "Narrow angles both eyes. LPI patent both eyes.", "atropine", "OS", "info"),
])
def test_what_was_said_beside_the_chart(on_file, said, drug, eye, want):
    levels = {a["severity"] for a in said_risks.alerts(on_file, said, [{"name": drug, "eye": eye, "sig": "BID"}])}
    assert ("stop" if "stop" in levels else "info" if levels else "") == want


@pytest.mark.parametrize("said, wants", [
    ("Rule out myasthenia gravis.", 0), ("Myasthenia gravis on Mestinon.", 1), ("Dr. Brady sent her.", 0), ("CKD stage 3.", 0), ("She has CKD.", 1), ("He is on dialysis three times a week.", 1), ("His father has heart failure.", 0),
])
def test_reminders_for_the_technician(said, wants):
    assert len(said_risks.reminders(*said_risks.not_on_chart(EMPTY, said))) == wants


def test_half_filled_records_do_not_break_it():
    med = [{"name": "timolol", "eye": None, "sig": None}]
    assert cds.alerts([{"substance": None}, {"substance": "timolol", "reaction": 5}], [{"code": "j45909", "description": None}, {"code": None}], [*med, {"name": None}])
    assert diseases.groups({"code": "N184", "description": None}) == {"kidney"}


def test_a_drug_whose_disease_warnings_were_not_read_says_so():
    asthma = [{"code": "J45.909", "description": "Asthma", "eye": "NA", "status": "active"}]
    assert ["only" in a["message"] for a in cds.alerts([], asthma, [{"name": "propranolol 40 mg", "eye": "NA", "sig": "BID"}])] == [True]
    assert cds.alerts([], [], [{"name": "propranolol 40 mg", "eye": "NA", "sig": "BID"}]) == [] == cds.on_the_list([], asthma, [{"name": "propranolol 40 mg", "eye": "NA"}])
    assert cds.NOT_COMPARED <= set(cds.DRUGS)


@pytest.mark.parametrize("said, drug, want", [
    ("Cornea clear without herpetic lesions. Iritis.", "Pred Forte", ""), ("Conjunctivitis both eyes, not herpetic.", "Lotemax", ""), ("Punctate keratitis, never had herpes.", "Pred Forte", ""),
    ("Cornea clear, denies herpes or cold sores. Iritis.", "Pred Forte", ""), ("Keratitis not healing, herpes simplex suspected.", "Pred Forte", "stop"), ("Cornea not healing. Herpetic keratitis.", "Pred Forte", "stop"),
    ("Doctor: Are your angles narrow?\nPatient: No.", "atropine", ""), ("Doctor: Is your heart rate slow at all?\nPatient: No, it's normal.", "timolol", ""), ("Doctor: Is your heart rate slow?\nPatient: Yes, always.", "timolol", "stop"),
    ("Doctor: How is your asthma?\nPatient: Fine.", "timolol", "stop"),
    ("She is penicillin allergic.", "Augmentin 875", "stop"), ("Patient is sulfa-allergic, gets hives.", "Diamox", "stop"), ("PCN allergic.", "amoxicillin", "stop"), ("She is not sulfa allergic.", "Diamox", ""),
    ("Pataday for allergic conjunctivitis.", "Pataday", ""), ("On Pataday, allergic conjunctivitis both eyes.", "Pataday", ""), ("Continue Pataday allergic conjunctivitis.", "Pataday", ""),
    ("Doctor: Any allergies?\nPatient: Um, I think sulfa.", "Diamox", "stop"), ("Allergy list: sulfa, latex.", "Diamox", "stop"), ("Reaction to sulfa was hives.", "Diamox", "stop"),
    ("Patient: My dad passed last month. He had heart failure.", "timolol", ""), ("Neg for asthma, bradycardia, heart block.", "timolol", ""),
])
def test_what_the_fourth_reviewer_found(said, drug, want):
    levels = {a["severity"] for a in said_risks.alerts(EMPTY, said, [{"name": drug, "eye": "OU", "sig": "BID"}])}
    assert ("stop" if "stop" in levels else "info" if levels else "") == want


@pytest.mark.parametrize("code, words, drug, want", [
    ("", "Heart failure, family history", "timolol", ""), ("", "Father - heart failure", "timolol", ""), ("", "Asthma FHx", "timolol", ""), ("", "HSV keratitis", "latanoprost", "info"), ("", "Narrow angles", "Phospholine Iodide", "stop"),
    ("Z88.2", "Allergy status to sulfonamides", "Diamox", "stop"), ("Z88.0", "Allergy status to penicillin", "amoxicillin", "stop"), ("", "Sulfa allergy", "Diamox", "stop"), ("", "No sulfa allergy", "Diamox", ""), ("", "Allergic conjunctivitis", "ketotifen", ""),
])
def test_problem_lines_the_fourth_reviewer_found(code, words, drug, want):
    assert level(drug, problem=(code, words)) == want
