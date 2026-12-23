"""The page a patient takes home, written from the signed note (app/summary.py, migration 044)."""
import datetime as dt
import json
import threading
from pathlib import Path

import pytest

from app import med_list, summary
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

VISITS = json.loads((Path(__file__).parent / "whole_visits.json").read_text())
CATARACT = "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year."


@pytest.mark.parametrize("text, want", [
    ("1 gtt qid x 7 days", "1 drop four times a day for 7 days"), ("BID", "twice a day"), ("t.i.d.", "three times a day"), ("1 drop q4h", "1 drop every 4 hours"),
    ("q 2 hours while awake", "every 2 hours while awake"), ("q1h", "every hour"), ("q4-6h prn", "every 4 to 6 hours as needed"), ("qhs", "at bedtime"), ("hs", "at bedtime"),
    ("250 mg po bid", "250 mg by mouth twice a day"), ("qid x 1 week, then bid x 2 wks", "four times a day for 1 week, then twice a day for 2 weeks"), ("qod", "every other day"),
    ("four times a day for a week, then stop", "four times a day for a week, then stop"), ("1 drop OD qAM", "1 drop OD every morning"), ("2 gtts daily", "2 drops daily"), (None, ""), ("", "")])
def test_directions_in_words(text, want):
    assert summary.plain(text, True) == want


def test_a_plan_keeps_what_can_mean_something_else():
    assert summary.plain("HS keratitis OS, treat bid. PO box on file.") == "HS keratitis OS, treat twice a day. PO box on file."


@pytest.mark.parametrize("left", ["ac", "gtt", "q4", "ut dict", "hs", "pc", "tbd"])
def test_an_abbreviation_nobody_knows_is_found(left):
    assert summary._SHORT.search(f"1 drop {left}")


@pytest.mark.parametrize("plain", ["1 drop twice a day in the right eye", "250 mg by mouth every 12 hrs", "OD at 8 pm", "quickly, a quarter tablet"])
def test_plain_words_are_not(plain):
    assert not summary._SHORT.search(plain)


@pytest.mark.parametrize("plan, drug, want", [
    ("Start timolol 0.5% every morning.", "timolol 0.5%", "New"), ("Continue latanoprost at bedtime.", "latanoprost", "Continue"), ("Keep using Xalatan.", "latanoprost", "Prescribed today"),
    ("Continue timolol OD, start timolol OS.", "timolol", "Prescribed today"), ("Timolol twice a day.", "timolol", "Prescribed today"), ("Start Cosopt. Continue timolol.", "timolol", "Continue"),
    ("Do not continue timolol, start brimonidine.", "brimonidine", "New"), ("", "timolol", "Prescribed today")])
def test_new_or_continued_only_when_the_plan_says_so(plan, drug, want):
    assert summary._says(plan, drug) == want


# ---------- through the API ----------

def visit(c, h, text=CATARACT, meds=(), rx=(), plan=None, answers=None, pid=None, **over):
    """A signed visit. `meds`: on the list before; `rx`: prescribed (name, eye, sig); `answers`: {name: the eye that is stopped, "all", or False = it stays}."""
    if pid is None:
        pid = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Test", "last_name": "Home" + str(dt.datetime.now().timestamp())[-9:].replace(".", ""), "dob": "1960-01-01",
                                                                                 "insurance_payer_id": "D1", "insurance_member_id": "M1"}).json()["patient_id"]
    for name, eye, sig in meds:
        assert c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": name, "eye": eye, "sig": sig}).status_code == 201
    eid, pid, _, body = new_visit(c, h, text, pid=pid)
    body = {**body, **over, "medications": [dict(zip(("name", "eye", "sig"), m)) for m in rx]}
    if plan is not None:
        body["findings"] = {**body["findings"], "plan_text": plan}
    if answers is not None:
        w = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={
            "medications": body["medications"], "orders": body["orders"], "follow_up": body["follow_up"], **{k: body["findings"].get(k) for k in ("assessment_text", "plan_text")}}).json()
        rows = {m["name"]: m["med_id"] for m in on_list(env_owner(c), pid)}
        body["medication_list"] = {"shown": w["shown"] if "shown" in w else [], "answers": [{"med_id": str(rows[n]), "stop": bool(e), "eye": e if e in ("OD", "OS") else None} for n, e in answers.items()],
                                   "unclear_settled": True}
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, pid


OWNER = {}


def env_owner(c):
    return OWNER["env"]


@pytest.fixture(autouse=True)
def _owner(env):
    OWNER["env"] = env


def on_list(env, pid):
    return owner_rows(env, "SELECT * FROM medications WHERE patient_id = %s AND status = 'active'", pid)


def page(c, h, eid, who="frontdesk"):
    r = c.get(f"/encounters/{eid}/summary", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def table(s):
    return {(m["name"], m["eye"]): m for m in s["content"]["medicines"]}


def printed(c, h, eid, version=None):
    return c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": version or page(c, h, eid)["content"]["version"]})


def told(c, h, eid):
    return [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["encounter_id"] == eid and t["title"] == summary.OUT_OF_DATE]


def test_what_was_prescribed_and_what_goes_on(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("latanoprost", "OU", "qhs"), ("metformin", "NA", "500 mg bid"), ("brimonidine", "OD", "bid")], rx=[("timolol 0.5%", "OS", "1 gtt qam")],
                     plan="Start timolol 0.5% every morning left eye. Continue latanoprost at bedtime. Return in 1 year.")
    s = page(c, h, eid)
    t = table(s)
    assert t["timolol 0.5%", "left eye"] == {"name": "timolol 0.5%", "eye": "left eye", "status": "New", "was": None, "how": "1 drop every morning", "corrected": False}
    assert t["latanoprost", "both eyes"]["status"] == "No change" and t["latanoprost", "both eyes"]["how"] == "at bedtime"
    assert t["brimonidine", "right eye"]["status"] == "No change"                      # nobody mentioned it: it is still on the list
    assert s["content"]["other_medicines"] == ["metformin"] and len(t) == 3
    assert s["content"]["medicines"][0]["name"] == "timolol 0.5%"
    assert any("Not at the pharmacy yet: timolol 0.5% OS 1 gtt qam" in x for x in s["tell"])
    assert s["content"]["diagnoses"] == ["Age-related nuclear cataract, left eye"]
    assert "H25" not in json.dumps(s["content"]) and "920" not in json.dumps({**s["content"], "version": ""})      # no codes


def test_changed_shows_what_it_was(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("prednisolone acetate 1%", "OD", "qid")], rx=[("prednisolone acetate 1%", "OD", "twice a day for a week, then stop")], plan="Taper. Return in 1 week.", answers={})
    (m,), rows = page(c, h, eid)["content"]["medicines"], on_list(env, pid)
    assert m == {"name": "prednisolone acetate 1%", "eye": "right eye", "status": "Changed", "was": "before: four times a day", "how": "twice a day for a week, then stop", "corrected": False} and len(rows) == 1


def test_stopped_in_one_eye_and_altogether(env, h):
    c = env["client"]
    eid, _ = visit(c, h, meds=[("timolol", "OU", "bid"), ("ketorolac", "OS", "qid")], plan="Stop timolol right eye. Stop ketorolac. Return in 1 year.", answers={"timolol": "OD", "ketorolac": "all"})
    t = table(page(c, h, eid))
    assert t["timolol", "right eye"]["status"] == "Stop" and t["timolol", "right eye"]["how"] == ""
    assert t["timolol", "left eye"]["status"] == "Continue" and t["timolol", "left eye"]["how"] == "twice a day" and t["timolol", "left eye"]["was"] == "this eye only"
    assert t["ketorolac", "left eye"]["status"] == "Stop" and len(t) == 3


def test_a_question_nobody_answered_is_not_an_instruction(env, h):
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol. Return in 1 year.")
    s = page(c, h, eid)
    assert table(s)["timolol", "both eyes"]["status"] == "Ask us" and "twice" not in table(s)["timolol", "both eyes"]["how"]
    assert any("Nobody has said yet whether this is stopped: timolol OU bid" in x for x in s["tell"])
    assert printed(c, h, eid).status_code == 201
    # the technician finds out: it is stopped. The patient at home has a page that says "ask us"
    assert c.post(f"/medications/{on_list(env, pid)[0]['med_id']}/stop", headers=h["technician"], json={"reason": "the physician says so"}).status_code == 200
    assert table(page(c, h, eid))["timolol", "both eyes"]["status"] == "Stop"
    assert len(told(c, h, eid)) == 1


def test_the_answer_that_it_goes_on_is_news_too(env, h):
    c = env["client"]
    eid, _ = visit(c, h, meds=[("timolol", "OU", "bid")], plan="Stop timolol. Return in 1 year.")
    printed(c, h, eid)
    t = next(t for t in c.get("/tasks", headers=h["technician"]).json() if t["encounter_id"] == eid and t["title"].startswith("Medication list"))
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"resolution": "it goes on"}).status_code == 200
    assert table(page(c, h, eid))["timolol", "both eyes"]["status"] == "No change" and len(told(c, h, eid)) == 1


def test_missing_directions_and_eyes_are_said(env, h):
    c = env["client"]
    eid, _ = visit(c, h, meds=[("brimonidine 0.2% drops", "NA", ""), ("dorzolamide", "OD", "as directed")], rx=[("moxifloxacin", "NA", "ac tid")], plan="Moxifloxacin. Return in 1 year.")
    s = page(c, h, eid)
    t = {m["name"]: m for m in s["content"]["medicines"]}
    assert "ask us" in t["brimonidine 0.2% drops"]["eye"] and "ask us" in t["brimonidine 0.2% drops"]["how"] and "ask us" in t["dorzolamide"]["how"]
    said = " ".join(s["tell"])
    assert "brimonidine 0.2% drops: no directions" in said and "moxifloxacin: the eye is not written down" in said and "\u201cac\u201d is an abbreviation" in said


@pytest.mark.parametrize("plan, also", [
    ("Start timolol 0.5% twice a day right eye. Continue latanoprost. Return in 1 year.", ["timolol"]), ("Begin Cosopt. Return in 1 year.", ["dorzolamide", "timolol"]),
    ("Dexamethasone drops four times a day. Return in 1 year.", ["dexamethasone"]), ("Avastin right eye today. Return in 4 weeks.", []), ("Continue Xalatan at bedtime. Return in 1 year.", [])])
def test_a_drug_that_only_the_plan_names(env, h, plan, also):
    """"Add to plan text only": the page must not say that nothing was prescribed."""
    s = page(env["client"], h, visit(env["client"], h, meds=[("latanoprost", "OU", "qhs")], plan=plan)[0])
    assert s["content"]["also_named"] == also and any(f"speaks of {', '.join(also)}, but" in x for x in s["tell"]) == bool(also)


def test_a_line_that_a_correction_is_about_says_so(env, h):
    c = env["client"]
    eid, _ = visit(c, h, rx=[("Cosopt", "OD", "bid"), ("moxifloxacin", "OD", "qid")], plan="Start Cosopt twice a day and moxifloxacin four times a day right eye. Return in 1 year.")
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The timolol dorzolamide drop is for the left eye. Start prednisolone too."})
    s = page(c, h, eid)["content"]
    assert {m["name"]: m["corrected"] for m in s["medicines"]} == {"Cosopt": True, "moxifloxacin": False} and s["also_named"] == ["prednisolone"]


def test_treatments_diagnosis_orders_and_visits(env, h):
    c = env["client"]
    text = "Assessment: wet macular degeneration right eye with active choroidal neovascularization. Plan: intravitreal injection right eye today. Order visual field OU. Return in 4 weeks."
    eid, pid, _, body = new_visit(c, h, text)
    body["billing"] = {**body["billing"], "procedures": [{"code": "67028", "description": "Intravitreal injection", "modifiers": ["RT"]}], "diagnostics": [],
                       "icd10_codes": [{"code": "H35.3211", "description": "wet AMD", "eye": "OD"}, {"code": "H25.12", "description": "cataract", "eye": "OS"}]}
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    s = page(c, h, eid)
    p = s["content"]
    assert p["done"] == [{"name": "Intravitreal injection, right eye", "drug": None}]
    assert p["diagnoses"][0] == "Exudative age-related macular degeneration, right eye, with active choroidal neovascularization"
    assert any("isual field" in o and "both eyes" in o or "OU" in o for o in p["orders"])
    due = dt.date.today() + dt.timedelta(days=28)
    assert p["visits"] == [] and p["to_book"] == [f"Not booked yet: please book a visit for about {summary._day(due)}."] and any("Book it first" in x for x in s["tell"])
    r = next(r for r in c.get("/recalls", headers=h["frontdesk"]).json() if r["patient_id"] == pid)
    assert c.post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": f"{due}T14:30:00"}).status_code in (200, 201)
    p2 = page(c, h, eid)["content"]
    assert len(p2["visits"]) == 1 and summary._day(due) in p2["visits"][0] and "2:30 PM, with Demo Provider" in p2["visits"][0] and not p2["to_book"]
    # the drug that is filled in later stands on the page; a visit or a drug name is no reason to call the patient
    printed(c, h, eid)
    tid = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)[0]["treatment_id"]
    assert c.post(f"/treatments/{tid}/fill", headers=h["technician"], json={"drug": "faricimab"}).status_code == 200
    assert page(c, h, eid)["content"]["done"][0]["drug"] == "faricimab" and not told(c, h, eid) and page(c, h, eid)["printed"]["out_of_date"] is False
    # a treatment or a diagnosis that was a mistake is
    assert c.post(f"/treatments/{tid}/remove", headers=h["provider"], json={"reason": "not given"}).status_code == 200
    assert page(c, h, eid)["content"]["done"] == [] and len(told(c, h, eid)) == 1
    prob = owner_rows(env, "SELECT problem_id FROM problems WHERE patient_id = %s AND code = 'H25.12'", pid)[0]["problem_id"]
    assert c.post(f"/problems/{prob}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "wrong patient"}).status_code == 200
    assert len(page(c, h, eid)["content"]["diagnoses"]) == 1
    (t,) = told(c, h, eid)
    assert "Changed again on" in t["detail"]


def test_a_correction_stands_first_and_the_desk_hears_of_it(env, h):
    c = env["client"]
    eid, _ = visit(c, h, rx=[("timolol", "OD", "bid")], plan="Start timolol twice a day right eye. Return in 1 year.")
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Before anybody printed: fine."})
    assert not told(c, h, eid)
    old = page(c, h, eid)["content"]["version"]
    assert printed(c, h, eid).status_code == 201
    assert page(c, h, eid)["printed"] == {"on": summary._day(dt.date.today()), "by": "Demo Frontdesk", "out_of_date": False}
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Timolol is for the left eye."})
    s = page(c, h, eid)
    assert s["content"]["corrections"][-1]["text"] == "Timolol is for the left eye." and s["printed"]["out_of_date"] and len(told(c, h, eid)) == 1
    assert printed(c, h, eid, old).status_code == 409                                  # the page that was on the screen is not printed any more
    assert printed(c, h, eid).status_code == 201 and not page(c, h, eid)["printed"]["out_of_date"]
    assert len(told(c, h, eid)) == 1                                                  # printed is not told: the desk closes it with how
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "And stronger."})
    assert len(told(c, h, eid)) == 1


def test_a_correction_about_a_letter_is_no_news_for_the_patient(env, h):
    c = env["client"]
    eid, _ = visit(c, h)
    printed(c, h, eid)
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Letter to PCP too."})
    assert page(c, h, eid)["content"]["corrections"] == [] and not told(c, h, eid)
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Letter to PCP too. Stop timolol."})
    assert len(page(c, h, eid)["content"]["corrections"]) == 1 and len(told(c, h, eid)) == 1


def test_a_medicine_stopped_later(env, h):
    c = env["client"]
    eid, pid = visit(c, h, rx=[("timolol", "OU", "bid")], plan="Start timolol twice a day both eyes. Return in 1 year.")
    printed(c, h, eid)
    assert c.post(f"/medications/{on_list(env, pid)[0]['med_id']}/stop", headers=h["technician"], json={"reason": "wheezing"}).status_code == 200
    m, = page(c, h, eid)["content"]["medicines"]
    assert m["status"] == "Stop" and "after this visit" in m["was"] and m["how"] == "" and "wheezing" not in json.dumps(page(c, h, eid)["content"])
    assert len(told(c, h, eid)) == 1


def test_the_page_of_an_earlier_visit_sends_to_the_newest(env, h):
    c = env["client"]
    a, pid = visit(c, h, rx=[("timolol", "OU", "bid")], plan="Start timolol twice a day both eyes. Return in 1 year.")
    printed(c, h, a)
    b, _ = visit(c, h, rx=[("brimonidine", "OU", "bid")], plan="Start brimonidine twice a day both eyes. Return in 1 year.", pid=pid)
    s = page(c, h, a)
    assert s["content"]["newer_visit"] and s["content"]["medicines"] == [] and "newer signed visit" in s["tell"][0] and not s["printed"]["out_of_date"]
    assert {m["name"]: m["status"] for m in page(c, h, b)["content"]["medicines"]} == {"brimonidine": "New", "timolol": "No change"}
    # a stop counts for the newest page only, a correction for the page of its own visit
    printed(c, h, b)
    c.post(f"/medications/{next(m['med_id'] for m in on_list(env, pid) if m['name'] == 'timolol')}/stop", headers=h["technician"], json={"reason": "wheezing"})
    assert len(told(c, h, b)) == 1 and not told(c, h, a)
    c.post(f"/encounters/{a}/amend", headers=h["provider"], json={"text": "The cataract is in the right eye."})
    assert len(told(c, h, a)) == 1


def test_interpreter_and_clinic_without_a_phone(env, h):
    c = env["client"]
    eid, pid = visit(c, h)
    assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"language": "Spanish", "needs_interpreter": True}).status_code == 200
    s = page(c, h, eid)
    assert s["content"]["interpreter"] == "Spanish" and any("interpreter (Spanish)" in x for x in s["tell"])
    assert s["content"]["phone"] == "(214) 555-0100" and s["content"]["address"] == "1 Demo Way, Dallas, TX 75201"


def test_only_signed_visits_and_only_who_may(env, h):
    c = env["client"]
    eid, pid, _, _ = new_visit(c, h, CATARACT)
    assert c.get(f"/encounters/{eid}/summary", headers=h["frontdesk"]).status_code == 409
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": "x"}).status_code == 409
    eid, _ = visit(c, h)
    assert c.get(f"/encounters/{eid}/summary", headers=h["biller"]).status_code == 403
    for who in ("provider", "technician", "admin"):
        page(c, h, eid, who)
    # what was printed cannot be changed or removed by the API's role
    printed(c, h, eid)
    import psycopg
    from app import db
    clinic, user = owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'admin@demo.example'")[0].values()
    for q in ("UPDATE visit_summaries SET printed_at = now()", "DELETE FROM visit_summaries"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.scoped(clinic, user) as conn:
            conn.execute(q)
    assert owner_rows(env, "SELECT count(*) AS n FROM audit_logs WHERE table_name = 'visit_summaries' AND action = 'CREATE'")[0]["n"] >= 1


def test_printed_and_corrected_at_the_same_moment(env, h):
    """Whichever is first: the print is refused, or the desk hears that the page the patient has is out of date."""
    c = env["client"]
    for i in range(6):
        eid, _ = visit(c, h)
        v, got = page(c, h, eid)["content"]["version"], {}
        jobs = [threading.Thread(target=lambda: got.update(p=printed(c, h, eid, v).status_code)),
                threading.Thread(target=lambda: got.update(a=c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The cataract is in the right eye."}).status_code))]
        for j in jobs if i % 2 else jobs[::-1]:
            j.start()
        for j in jobs:
            j.join()
        assert got["a"] == 201 and (got["p"], len(told(c, h, eid))) in ((201, 1), (409, 0)), got


@pytest.mark.parametrize("v", VISITS, ids=lambda v: v["name"])
def test_the_38_whole_visits(env, h, v):
    """Every medicine the physician signed is on the page with its eye and directions, and every sentence of the plan."""
    c = env["client"]
    pid = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Test", "last_name": f"Whole{VISITS.index(v)}", "dob": "1960-01-01", "insurance_payer_id": "D", "insurance_member_id": "M"}).json()["patient_id"]
    for name, eye, sig in v["chart"].get("medications", []):
        c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": name, "eye": eye, "sig": sig})
    eid, _, _, body = new_visit(c, h, v["say"], pid=pid)
    body["findings"].update(assessment_text=v["a"], plan_text=v["p"])
    body["billing"].update(icd10_codes=[dict(zip(("code", "description", "eye"), d)) for d in v["dx"]], diagnostics=[],
                           procedures=[{"code": x[0], "description": x[1], "modifiers": [x[2]]} for x in v["proc"]])
    body.update(medications=[dict(zip(("name", "eye", "sig"), m)) for m in v["meds"]], orders=[dict(zip(("kind", "title", "eye"), o)) for o in v["orders"]], follow_up=v["fu"])
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    p = page(c, h, eid)["content"]
    assert p["plan"] == v["p"] and p["diagnoses"] and len(p["done"]) == sum(2 if x[2] == "50" else 1 for x in v["proc"])
    for name, eye, sig in v["meds"]:
        assert any(med_list.drugs(m["name"]) == med_list.drugs(name) and m["eye"] == summary.EYES.get(eye, "") and m["how"] == ("as before" if sig == "continue" else sig) for m in p["medicines"]), (name, p["medicines"])
    assert all(any(o[1] in x for x in p["orders"]) for o in v["orders"])


# ---------- the clinic's own details ----------

GOOD = {"name": "Demo Eye Clinic", "address_line": "1 Demo Way", "city": "Dallas", "state": "TX", "zip": "75201", "phone": "(214) 555-0100"}


def test_an_administrator_enters_the_clinic(env, h):
    c = env["client"]
    eid, _ = visit(c, h)
    r = c.put("/clinic/details", headers=h["admin"], json={**GOOD, "name": "  North Eye  ", "state": "tx", "phone": "214.555.0199 x12"})
    assert r.status_code == 200 and r.json() == {**GOOD, "name": "North Eye", "phone": "(214) 555-0199 ext. 12"}
    p = page(c, h, eid)["content"]
    assert p["clinic"] == "North Eye" and p["phone"] == "(214) 555-0199 ext. 12"
    for who in ("provider", "technician", "frontdesk", "biller"):
        assert c.put("/clinic/details", headers=h[who], json=GOOD).status_code == 403
        assert c.get("/clinic/details", headers=h[who]).json()["name"] == "North Eye"
    assert owner_rows(env, "SELECT name FROM clinics WHERE name = 'Other Eye Clinic'")               # nobody else's
    assert owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'ADMIN' AND table_name = 'clinics' ORDER BY log_id DESC LIMIT 1")[0]["detail"]["name"] == ["Demo Eye Clinic", "North Eye"]
    assert c.put("/clinic/details", headers=h["admin"], json=GOOD).status_code == 200


@pytest.mark.parametrize("wrong", [{"phone": "555-0100"}, {"phone": "call us"}, {"state": "Texas"}, {"state": "T1"}, {"zip": "7520"}, {"zip": "\u0667\u0665\u0662\u0660\u0661"}, {"name": " "}, {"address_line": ""},
                                   {"city": "D\0"}, {"tax_id": "1"}, {"name": "x" * 61}])
def test_details_that_cannot_be_right(env, h, wrong):
    assert env["client"].put("/clinic/details", headers=h["admin"], json={**GOOD, **wrong}).status_code == 422
