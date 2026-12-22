"""An allergy (or asthma) said during the visit and missing on the chart reaches the drug checks. Synthetic sentences and patients."""
import time

import pytest

from app import cds, said_risks
from tests.review_util import confirm_items
from tests.test_integrity import TEXT, h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env  # noqa: F401

EMPTY = {"allergies": [], "problems": []}


def names(text):
    return {a["substance"] for a in said_risks.allergies(text)}


@pytest.mark.parametrize("said, want", [
    ("She is allergic to sulfa.", {"sulfa"}), ("Allergic to sulfa and penicillin.", {"sulfa", "penicillin"}), ("Has a severe penicillin allergy.", {"penicillin"}),
    ("Allergies: sulfa, latex.", {"sulfa", "latex"}), ("Doctor: Are you allergic to anything?\nPatient: Sulfa drugs.", {"sulfa"}),
    ("Are you allergic to sulfa? Yes, I get hives.", {"sulfa"}), ("She had a bad reaction to Diamox.", {"diamox"}),
    ("Doctor: Any allergies?\nPatient: Yeah, sulfa.", {"sulfa"}), ("Doctor: Do you have any allergies?\nPatient: Yes. Sulfa.", {"sulfa"}), ("Allergy: sulfa.", {"sulfa"}),
    ("Doctor: You're allergic to sulfa, right?\nPatient: Right.", {"sulfa"}), ("Allergies to medications: sulfa.", {"sulfa"}), ("Sulfa makes her break out in hives.", {"sulfa"}),
    ("Her daughter says she is allergic to sulfa.", {"sulfa"}), ("Allergic to penicillin (hives), sulfa (rash).", {"penicillin", "sulfa"}), ("Allergic to PCN.", {"penicillin"}), ("Penicillin gave her hives.", {"penicillin"}),
    ("No known allergies except sulfa.", {"sulfa"}), ("No surgery, allergic to sulfa.", {"sulfa"}), ("She can't take sulfa.", {"sulfa"}),
    ("Not allergic to sulfa.", set()), ("No sulfa allergy.", set()), ("Are you allergic to sulfa? No.", set()), ("Her mother is allergic to penicillin.", set()),
    ("Denies allergy to penicillin or sulfa.", set()), ("Allergic conjunctivitis both eyes, start olopatadine.", set()), ("Allergic to cats.", set()),
    ("Itching from allergies, ketotifen twice a day.", set()), ("Itchy eyes from allergies, olopatadine once daily OU.", set()), ("Pataday for allergies and timolol for glaucoma.", set()),
    ("Allergies, prednisolone taper.", set()), ("Can't take aspirin for a week before surgery.", set()), ("Decreased corneal sensitivity, preservative free tears.", set()),
    ("NKDA except for sulfa.", {"sulfa"}), ("I had hives with Bactrim once.", {"bactrim"}), ("Allergic to sulfa, timolol twice a day.", {"sulfa"}),
    ("Doctor: You're not allergic to sulfa, correct?\nPatient: Correct.", set()), ("Pseudomonas sensitive to ciprofloxacin.", set()), ("Penicillin allergy in her mother.", set()),
    ("Risks include infection, bleeding, allergic reaction to lidocaine.", set()), ("Medications: latanoprost, timolol, allergies none.", set()),
    ("She can't take the timolol cap off.", set()), ("Doctor: Any allergies?\nPatient: No, just timolol for my eyes.", set()), ("NKDA, timolol twice a day.", set()),
    ("Allergic conjunctivitis, olopatadine twice a day.", set()), ("Good reaction to latanoprost, pressure is down.", set()), ("If you get hives from the moxifloxacin, call us.", set()), ("Watch for a reaction to timolol.", set()), ("Risks are infection, bleeding, allergic reaction to lidocaine.", set()),
])
def test_which_allergies_were_said(said, want):
    assert names(said) == want


@pytest.mark.parametrize("said, drug, hit", [
    ("Allergic to sulfa, she had hives. Start acetazolamide 250 mg twice a day.", "acetazolamide", True), ("He has asthma. Start timolol twice a day.", "Cosopt", True),
    ("Allergic to sulfa. Start latanoprost.", "latanoprost", False), ("No asthma. Start timolol.", "timolol", False), ("Her son has asthma. Start timolol.", "timolol", False),
])
def test_a_drug_is_checked_against_what_was_said(said, drug, hit):
    a = said_risks.alerts(EMPTY, said, [{"name": drug, "eye": "OU", "sig": "BID"}])
    assert bool(a) == hit and all(x["severity"] == "stop" and "said today" in x["message"] for x in a)


def test_a_drug_being_stopped_for_the_reaction_is_no_alert():
    assert not said_risks.alerts(EMPTY, "She had a bad reaction to brimonidine. Stop brimonidine.", [{"name": "brimonidine", "eye": "OU", "sig": "stop"}])


def test_what_the_chart_already_holds_is_not_said_twice():
    chart = {"allergies": [{"allergy_id": "1", "substance": "Sulfa drugs", "reaction": "hives", "severity": None, "recorded_at": "2026-01-01"}], "problems": []}
    assert len(said_risks.alerts(chart, "Allergic to sulfa.", [{"name": "acetazolamide", "eye": "NA", "sig": "BID"}])) == 1
    assert said_risks.not_on_chart(chart, "Allergic to sulfa.") == ([], [])


def test_from_the_dictation_to_the_technicians_task(env, h):
    """Draft, live check and signing all warn; signing needs the physician's yes; the allergy goes to the technician to record."""
    c = env["client"]
    text = TEXT + " Allergic to sulfa, she had hives. Start dorzolamide twice a day both eyes."
    eid, pid, note, body = new_visit(c, h, text=text)
    med = [{"name": "dorzolamide", "eye": "OU", "sig": "BID"}]
    if body["medications"]:
        assert any("said today" in a["message"] for a in note["alerts"])
    live = c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": med}).json()
    assert len(live) == 1 and "allergy to sulfa said today, not on the chart" in live[0]["message"]
    body["medications"] = med
    refused = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    items = refused.json()["detail"]["review"]["items"]
    assert refused.status_code == 422 and [i for i in items if i["kind"] == "alert" and "said today" in i["message"]]
    ok = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "acknowledgements": confirm_items(items)})
    assert ok.status_code == 200, ok.text
    tasks = owner_rows(env, "SELECT title, role FROM tasks WHERE encounter_id = %s AND kind = 'clinical'", eid)
    assert {"title": "Allergy mentioned, not on the chart: sulfa", "role": "technician"} in tasks
    assert not owner_rows(env, "SELECT 1 FROM allergies WHERE patient_id = %s", pid)       # nobody confirmed it yet: the chart is not changed by itself


def test_no_task_when_it_is_on_the_chart(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=TEXT + " Allergic to sulfa.", allergy="sulfa")
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    if r.status_code == 422:
        r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "acknowledgements": confirm_items(r.json()["detail"]["review"]["items"])})
    assert r.status_code == 200, r.text
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND title LIKE 'Allergy mentioned%%'", eid)


@pytest.mark.parametrize("said, want", [
    ("Mother has glaucoma and patient has asthma.", True), ("Do not use timolol as he has asthma.", True), ("Severe asthma, no beta blockers.", True), ("Hypertension, asthma, glaucoma.", True),
    ("Doctor: Do you have asthma?\nPatient: I do.", True), ("No diabetes but she has asthma.", True),
    ("No history of asthma, COPD, or emphysema.", False), ("Denies diabetes, hypertension, asthma, or heart disease.", False), ("Asthma: no.", False), ("Doctor: No asthma?\nPatient: Correct.", False),
    ("Side effects of timolol include worsening of asthma and COPD, patient understands.", False), ("This drop can make asthma worse.", False),
    ("Beta blockers can worsen asthma or COPD. He has neither.", False), ("Asthma ruled out by her PCP.", False), ("Asthma and COPD: denied.", False), ("Avoid timolol given his asthma.", True),
    ("Timolol is contraindicated in asthma.", False), ("Doctor: Does anyone in the family have asthma?\nPatient: Yes, my brother.", False), ("Does not have asthma.", False),
])
def test_asthma_or_copd(said, want):
    assert bool(said_risks.lungs(said)) == want


@pytest.mark.parametrize("said, drug", [("NSAIDs", "ketorolac"), ("Keflex", "cephalexin"), ("prednisone", "prednisone"), ("lidocaine", "lidocaine"), ("betadine", "betadine"), ("ibuprofen", "ibuprofen")])
def test_the_drug_itself_is_recognised(said, drug):
    assert said_risks.alerts(EMPTY, f"Allergic to {said}.", [{"name": drug, "eye": "OU", "sig": "BID"}])


def test_the_chart_hides_only_what_it_covers():
    chart = {"allergies": [{"allergy_id": "1", "substance": "timolol", "reaction": None, "severity": None, "recorded_at": "2026-01-01"}], "problems": []}
    assert said_risks.alerts(chart, "Allergic to Cosopt.", [{"name": "dorzolamide", "eye": "OU", "sig": "BID"}])


@pytest.mark.parametrize("words", ["timolol, ", "the ", "allergic to ", "no asthma ", "allergic to sulfa, ", "makes "])
def test_a_long_dictation_is_read_quickly(words):
    t = time.perf_counter()
    said_risks.alerts(EMPTY, (words * 20000)[:20000], [{"name": "timolol", "eye": "OU", "sig": "BID"}])
    assert time.perf_counter() - t < 3


def test_a_brand_name_inside_another_word_is_no_match():
    chart = {"allergies": [{"allergy_id": "1", "substance": "NSAIDs", "reaction": None, "severity": None, "recorded_at": "2026-01-01"}], "problems": []}
    assert not said_risks.alerts(chart, "", [{"name": "AREDS macular health", "eye": "NA", "sig": "daily"}])
    assert said_risks.alerts(chart, "", [{"name": "Acular", "eye": "OD", "sig": "QID"}])


def test_a_reminder_is_made_once_and_closed_when_it_is_recorded(env, h):
    from tests.review_util import sign_confirming
    c, text = env["client"], TEXT + " Allergic to sulfa, she had hives. She has asthma."
    eid, pid, _, body = new_visit(c, h, text=text)
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    second = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    assert c.post(f"/encounters/{second}/process", headers=h["provider"], json={"transcript": text}).status_code == 200
    draft = c.get(f"/encounters/{second}", headers=h["provider"]).json()["notes"][-1]
    assert sign_confirming(c, h["provider"], second, {**body, "draft_version": draft["version"]}).status_code == 200
    mine = lambda: {t["title"]: t for t in owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND (title LIKE 'Allergy mentioned%%' OR title LIKE 'Mentioned,%%')", pid)}
    rows = owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND (title LIKE 'Allergy mentioned%%' OR title LIKE 'Mentioned,%%')", pid)
    assert len(rows) == 2 and all(t["encounter_id"] == __import__("uuid").UUID(eid) and "Said again on" in t["detail"] for t in mine().values())
    add = lambda what, **v: c.post(f"/patients/{pid}/{what}", headers=h["technician"], json=v)
    assert add("allergies", substance="latex").status_code == 201 and {t["status"] for t in mine().values()} == {"open"}
    assert add("allergies", substance="Sulfa drugs", reaction="hives").status_code == 201
    assert mine()["Allergy mentioned, not on the chart: sulfa"]["resolution"] == "recorded on the chart"
    assert add("problems", description="Asthma, no inhaler").status_code == 201        # the code is optional
    assert {t["status"] for t in mine().values()} == {"done"}


@pytest.mark.parametrize("problem, warns", [
    ({"description": "Asthma"}, True), ({"description": "mild COPD, not on oxygen"}, True), ({"description": "Emphysema", "code": "J43.9"}, True), ({"description": "x", "code": "J45.909"}, True),
    ({"description": "Family history of asthma"}, False), ({"description": "No asthma"}, False), ({"description": "Family history of asthma", "code": "Z82.5"}, False), ({"description": "Astigmatism"}, False),
    *(({"description": d}, True) for d in ("Never smoker, asthma", "Not well controlled asthma", "No diabetes. Asthma since childhood", "Family history of glaucoma; asthma",
                                           "Family history of asthma; patient has COPD", "No O2 use, COPD", "Diabetes without complications, asthma", "Mother reports asthma", "No inhaler asthma", "Inhaler daily, no asthma attacks lately", "no asthma medication now"))])
def test_asthma_typed_without_a_code_stops_timolol(problem, warns):
    assert bool(cds.alerts([], [problem], [{"name": "Timolol 0.5%"}])) is warns


@pytest.mark.parametrize("said, chart, drug", [
    ("nsaid", "NSAIDs", "ketorolac"), ("penicillin", "PCN", "amoxicillin"), ("sulfa", "Sulpha", "acetazolamide"), ("fluoroquinolone", "Quinolones", "moxifloxacin"),
    ("beta blocker", "beta-blockers", "timolol"), ("sulfa", "sulfa", "dorzolamide"), ("sulfa", "Sulpha", "Sulphacetamide 10%"), ("penicillin", "PCN", "PCN VK")])
def test_the_ways_a_clinic_writes_a_class_all_count(said, chart, drug):
    assert cds.alerts([{"substance": chart, "recorded_at": "2026-01-01"}], [], [{"name": drug}])
    assert said_risks.recorded(said_risks.ALLERGY_TASK + said, {"allergies": [{"substance": chart}], "problems": []})
    assert not said_risks.recorded(said_risks.ALLERGY_TASK + said, {"allergies": [{"substance": "latex"}], "problems": []})
