""" "Can she take Diamox?" and "Which pressure drops are left?" (app/may_have.py): the label check of a prescription and what the chart says about earlier use. Never "yes", never "safe";
a question that holds a word nobody here knows is not answered this way, because an answer that leaves it out would read like a yes."""
import datetime as dt
import json
import pathlib
import random

import pytest

from app import cds, drug_check, may_have, scribe, worked_out
from tests.test_look_up import CHART, D, T, TODAY, V1, ask, med, note

ASTHMA = dict(problem_id=1, code="J45.909", description="Asthma", eye="NA", status="active", recorded_at=T(2024, 1, 1), encounter_id=None)
SULFA = dict(allergy_id=1, substance="sulfa", reaction="rash", severity="moderate", recorded_at=T(2024, 1, 1))
SLT = dict(name="Laser trabeculoplasty (SLT)", drug=None, note=None, done_on=D(2025, 3, 10), eye="OD", removed_at=None)
HERS = {**CHART, "problems": [ASTHMA], "allergies": [SULFA], "treatments": [*CHART["treatments"], SLT]}
EMPTY = {**CHART, **{k: [] for k in ("encounters", "notes", "medications", "problems", "allergies", "treatments")}}
_ = V1


def may(q, chart=HERS):
    return ask(q, chart).get("may")


def rows(q, chart=HERS):
    return {r["title"]: r for r in may(q, chart)["rows"]}


# ---------- which questions ----------

@pytest.mark.parametrize("q, title", [(q, t) for t, qs in {
    "Diamox": ["Can she take Diamox?", "can he have Diamox", "Could the patient still tolerate Diamox?", "Is it safe to give her Diamox?", "Is Diamox safe for her?", "Would Diamox be ok?", "Any contraindication to Diamox?", "Is there any reason not to give her Diamox?", "Is there anything against Diamox?",
               "What speaks against Diamox?", "Can I give her Diamox now?", "Can we start her on Diamox?", "What about Diamox?", "And how about Diamox for her?", "Is she allergic to Diamox?", "Please tell me if she can take Diamox", "Can she take Diamox for the pressure?", "Is Diamox contraindicated for her?"],
    "Diamox tablet": ["can she take a Diamox tablet"],
    "Timolol 0.5%": ["Can she take timolol 0.5%?", "Can we restart her on timolol 0.5% in the left eye?", "Is timolol 0.5% OK for her with her asthma?", "Can she use timolol 0.5% twice a day?", "What's against timolol 0.5%?"],
    "Beta blockers": ["Can I use a beta blocker?", "Can she take beta blockers", "Any reason not to use a beta-blocker?"],
    "Carbonic anhydrase inhibitors, tablets": ["Can she take oral CAIs?", "is an oral carbonic anhydrase inhibitor ok"]}.items() for q in qs])
def test_a_drug_or_a_kind_is_asked_about(q, title):
    assert [x["title"] for x in may(q)["rows"]] == [title]


@pytest.mark.parametrize("q", ["Which pressure drops are left?", "Which pressure drops has she not tried?", "What pressure drops has she tried so far?", "What else can I give her for the pressure?", "What are the options for her pressure?", "Which glaucoma drops has she failed?", "What pressure drops are left for the left eye?",
                               "Which drops are left?", "What options are left for her glaucoma?", "What other drops can I add?", "What has she already tried for the pressure?", "What glaucoma medications has she been on?"])
def test_all_the_kinds(q):
    assert [r["title"] for r in may(q)["rows"]] == [*(k for k, _m in may_have.KINDS), "Laser and surgery for the pressure"]


@pytest.mark.parametrize("q", [
    "Can she take Diamox with alcohol?", "Can she take Diamox while pregnant?", "Can she take Zelotan?", "Can she drive?", "Can she take a break from timolol?", "Can she stop timolol?", "Is timolol working?", "Does timolol help?", "Is she happy with timolol?", "Is she using timolol correctly?",
    "Why was timolol stopped?", "Is she on timolol?", "How long has she been on timolol?", "What drops does she take?", "Her pressure drops", "Which drops burned?", "What did she take for the pressure in 2024?", "What was the pressure before the laser?", "Was the pressure ever above 30?", "last pressure left?",
    "What is the right pressure?", "Can she take 500 mg of Diamox if her kidneys are bad?", "Can she take Diamox, or was that her sister?", "What is she allergic to?", "Can she have surgery?", "Can she see?", "Can we do SLT?", "Can she take two drops of timolol an hour before surgery?", "Is it time to give her Diamox?",
    "Can she take it?", "Which drug is she allergic to?", "Can her sister take Diamox?", "Is Diamox in stock?", "When can she take Diamox?", "Did she tolerate Diamox?"])
def test_other_questions_stay_with_the_entries(q):
    assert may(q) is None


def test_the_bare_question_is_for_glaucoma_only():
    dry = {**EMPTY, "medications": [med("Restasis")]}
    assert may("Which drops are left?", dry) is None and may("Which pressure drops are left?", dry) is not None
    assert may("Which drops are left?", {**dry, "problems": [dict(ASTHMA, code="H40.1131", description="Primary open-angle glaucoma")]}) is not None


# ---------- what is said ----------

def test_warnings_and_what_was_tried():
    r = rows("Can I give her Cosopt?")["Cosopt"]
    assert r["members"] == "dorzolamide + timolol" and [w["level"] for w in r["warnings"]] == ["stop", "stop"] and "sulfa" in r["warnings"][0]["text"] and "Asthma" in r["warnings"][1]["text"]
    assert r["had"] == ["On the list before: timolol 0.5%, both eyes, since Sep 10, 2025 until Mar 10, 2026. Taken off: burning"]
    every = rows("Which pressure drops are left?")
    assert every["Prostaglandins"]["had"] == ["On the list now: latanoprost 0.005%, both eyes, since Mar 10, 2026"]
    assert [(w["level"], w["text"].split(":")[0]) for w in every["Prostaglandins"]["warnings"]] == [("info", "bimatoprost, travoprost, tafluprost, latanoprostene bunod with latanoprost 0.005% (on the medication list)")]
    beta = every["Beta blockers"]
    assert beta["warnings"][0]["text"].startswith("timolol, levobunolol, carteolol with Asthma: ") and [w["level"] for w in beta["warnings"]] == ["stop", "info"] and beta["warnings"][1]["text"].startswith("betaxolol with Asthma")
    assert every["Carbonic anhydrase inhibitors, tablets"]["warnings"][0]["text"] == "Documented allergy to sulfa (rash)"
    assert every["Laser and surgery for the pressure"]["had"] == ["Laser trabeculoplasty (SLT), right eye, Mar 10, 2025"] and every["Rho kinase inhibitors"]["had"] == [] == every["Rho kinase inhibitors"]["warnings"]
    assert rows("Which pressure drops are left for the left eye?")["Laser and surgery for the pressure"]["had"], "what was done to the other eye is told, with its eye"


def test_an_entry_that_was_a_mistake_does_not_count():
    assert rows("can she have ketorolac?")["Ketorolac"]["had"] == []
    gone = {**HERS, "allergies": [dict(SULFA, removed_at=T(2026, 1, 1))], "problems": [dict(ASTHMA, status="mistake")]}
    assert not any(w["level"] == "stop" for r in may("Which pressure drops are left?", gone)["rows"] for w in r["warnings"])
    assert may("can she take Diamox?", gone)["empty"][0].startswith("No allergies recorded")


def test_nothing_on_file_is_said():
    m = may("can she take Diamox?", EMPTY)
    assert m["empty"] == ["No allergies recorded. That is not the same as no known allergies.", "The problem list is empty."] and m["compared"] == {"allergies": [], "problems": []} and m["unread"] == {"allergies": [], "problems": [], "medications": []}
    asked = {**EMPTY, "asked": {"allergies": {"known_none": True}}}
    assert may("can she take Diamox?", asked)["empty"] == ["The problem list is empty."]


def test_a_note_that_names_the_drug():
    r = rows("can she take Cosopt?", {**EMPTY, "encounters": CHART["encounters"], "notes": [note(V1, {"plan_text": "Tried dorzolamide, stung."})]})["Cosopt"]
    assert r["had"] == [] and r["named"] == "1 signed note (Sep 10, 2025)"
    corrected = {**EMPTY, "encounters": CHART["encounters"], "notes": [note(V1, {}), note(V1, {"text": "She had Azopt last year."}, "amendment", 2, T(2025, 9, 12))]}
    assert rows("which pressure drops are left?", corrected)["Carbonic anhydrase inhibitors, drops"]["named"]


def test_put_into_the_eye():
    r = rows("Can she have Eylea in the left eye?")["Eylea"]
    assert sorted(r["had"]) == ["Given here or typed in: aflibercept 2 mg (Eylea), left eye, Jul 5, 2026", "Given here or typed in: aflibercept 2 mg (Eylea), right eye, 2 times from May 5, 2026 to Jun 5, 2026"]
    iodine = {**HERS, "allergies": [dict(SULFA, substance="povidone-iodine", reaction="burn")]}
    assert any(w["level"] == "stop" and "iodine" in w["text"].lower() for w in rows("Can she have Eylea?", iodine)["Eylea"]["warnings"])
    sore = {**HERS, "problems": [dict(ASTHMA, code="H44.001", description="Endophthalmitis", eye="OD")]}
    assert [w["level"] for w in rows("Can she have Eylea in the right eye?", sore)["Eylea"]["warnings"]][:1] == ["stop"]
    assert [w["text"].split(":")[0] for w in rows("Can she have Eylea in the left eye?", sore)["Eylea"]["warnings"] if w["level"] == "stop"] == ["Only for the right eye"]


def test_every_level_is_the_one_of_the_prescription_check():
    """The reviewers' cases of the drug check, asked as a question: the same level as when the drug is prescribed."""
    cases, seen, wrong = json.loads((pathlib.Path(__file__).parent / "drug_safety_cases.json").read_text())["chart"], 0, []
    for want, drug, allergy, reaction, code, disease in cases:
        chart = {**EMPTY, "allergies": [dict(SULFA, substance=allergy, reaction=reaction or None)] if allergy else [], "problems": [dict(ASTHMA, code=code or None, description=disease or None)] if code or disease else []}
        m = may(f"can she take {drug}?", chart)
        if not m or len(m["rows"]) != 1:
            continue
        lists = {"allergies": chart["allergies"], "problems": chart["problems"], "medications": []}
        alerts = drug_check.visit(lists, "", [scribe.MedDraft(name=drug, eye="OU", sig="")], [], None, [], None, None, TODAY)
        real = {a["severity"] for a in alerts if not a["id"].startswith("cds:unread:")}
        if len(real) < len({a["id"].startswith("cds:unread:") for a in alerts}):      # an entry nobody can read: a line of the prescription, named once beside every row here
            assert m["unread"]["allergies"], (drug, allergy)
        got = {w["level"] for w in m["rows"][0]["warnings"]}
        seen += 1
        if "stop" in real and "stop" not in got or real and not got:
            wrong.append((drug, allergy, code, disease, real, got))
    assert not wrong and seen > 600, (seen, wrong[:10])


def test_random_charts():
    """Everything the list holds of the drug or its kind is told, whichever eye was asked for, with its reason; what was a mistake is not; no warning of any member is lost."""
    r, names = random.Random(7), ["timolol 0.5%", "Cosopt", "Combigan", "latanoprost 0.005%", "Rocklatan", "Lumigan", "Alphagan P", "Diamox 250 mg", "pilocarpine 1%", "Pred Forte", "Eliquis 5 mg", "Azopt", "Vyzulta"]
    ills = [("J45.909", "Asthma"), ("I50.9", "Heart failure"), ("N18.6", "End stage renal disease"), (None, "sleep apnea"), ("H40.1131", "Primary open-angle glaucoma"), (None, "narrow angles"), ("H20.9", "Iritis")]
    for n in range(300):
        meds = []
        for name in r.sample(names, r.randint(0, 6)):
            on = T(2024, r.randint(1, 12), r.randint(1, 28))
            stopped = r.random() < .5
            meds.append(med(name, eye=r.choice(["OD", "OS", "OU", "NA"]), since=on, status="stopped" if stopped else "active", off=on + dt.timedelta(days=r.randint(1, 500)) if stopped else None, why=r.choice(["burning", None]) if stopped else None, mistake=stopped and r.random() < .2))
        chart = {**EMPTY, "medications": meds, "problems": [dict(ASTHMA, code=c, description=t) for c, t in r.sample(ills, r.randint(0, 3))], "allergies": [dict(SULFA, substance=s) for s in r.sample(["sulfa", "timolol", "brimonidine", "latex"], r.randint(0, 2))]}
        eye, words = r.choice([("OD", " for the right eye"), ("OS", " for the left eye"), ("OU", "")])
        got = may(f"which pressure drops are left{words}?", chart)["rows"]
        lists = {"allergies": chart["allergies"], "problems": chart["problems"], "medications": [m for m in meds if m["status"] == "active"]}
        for (title, members), row in zip(may_have.KINDS, got):
            assert row["title"] == title
            held = may_have._kin(frozenset(may_have._MORE.get(m, m) for m in members), sulfa=False)
            mine = [m for m in meds if not m["mistake"] and cds.read(m["name"]).ingredients & held]
            assert {m["name"] for m in mine} == {h.split(": ", 1)[1].split(",")[0].split(" (")[0] for h in row["had"]}, (n, title, row["had"])
            assert sum(m["status"] == "active" for m in mine) == sum(h.startswith("On the list now") for h in row["had"])
            assert sum(m["stopped_reason"] == "burning" for m in mine) == sum("Taken off: burning" in h for h in row["had"])
            for m in members:
                for a in drug_check.visit(lists, "", [scribe.MedDraft(name=m, eye=eye, sig="")], [], None, [], None, None, TODAY):
                    if a["severity"] == "stop":
                        assert any(w["level"] == "stop" and (": " not in w["text"] or m in w["text"] or not w["text"].startswith(tuple(members))) for w in row["warnings"]), (n, m, a["message"], row["warnings"])


def test_no_answer_ever_says_yes():
    for q in ("can she take Diamox?", "which pressure drops are left?", "is Eylea safe for her?"):
        for chart in (HERS, EMPTY):
            told = json.dumps(ask(q, chart), default=str).lower().replace("the label does not recommend", "")
            assert not any(w in told for w in ('"yes', "is safe", "never tried", "no problem", "recommend"))
    assert worked_out.understand("can she take diamox") is None


# ---------- what the review of the first version found ----------

def test_the_other_eye_is_always_told():
    c = {**EMPTY, "medications": [med("Combigan", eye="OS", since=T(2025, 1, 5), status="stopped", off=T(2025, 3, 5), why="severe allergic conjunctivitis")]}
    for q in ("Can she have Combigan in the right eye?", "Can she have Combigan, right?", "Which pressure drops are left for the right eye?"):
        assert "severe allergic conjunctivitis" in json.dumps(may(q, c)), q
    assert [may(q)["eye"] for q in ("Right, can she take timolol?", "She can take timolol, right?", "Can she take timolol, yes or no?")] == [None] * 3
    assert may("Can she take timolol in the right eye?")["eye"] == "OD"


def test_every_reason_and_not_only_the_last():
    c = {**EMPTY, "medications": [med("timolol 0.5%", eye="OU", since=T(2024, 1, 5), status="stopped", off=T(2024, 6, 5), why="wheezing"), med("timolol 0.5%", eye="OU", since=T(2024, 6, 5), status="stopped", off=T(2025, 6, 5), why="cost")]}
    told = " ".join(rows("can she take timolol?", c)["Timolol"]["had"])
    assert "wheezing" in told and "cost" in told


def test_relatives_are_named_apart():
    c = {**EMPTY, "medications": [med("metoprolol 50 mg", eye="NA", since=T(2024, 1, 5)), med("Vuity", eye="OU", since=T(2024, 1, 5), status="stopped", off=T(2024, 2, 5), why="headache")]}
    beta, pilo = rows("can she take timolol?", c)["Timolol"], rows("can she take pilocarpine?", c)["Pilocarpine"]
    assert beta["had"] == [] and "metoprolol" in beta["kin"][0] and "headache" in " ".join(pilo["had"] + pilo["kin"])
    drops = {**EMPTY, "medications": [med("Bactrim DS", eye="NA", since=T(2024, 1, 5)), med("Diamox 250 mg", eye="NA", since=T(2024, 1, 5), status="stopped", off=T(2024, 2, 5), why="tingling")]}
    cai = rows("which pressure drops are left?", drops)["Carbonic anhydrase inhibitors, drops"]
    assert "tingling" in " ".join(cai["had"]) and "Bactrim" not in json.dumps(cai)


def test_notes_are_counted_beside_the_list_and_their_entries_shown():
    c = {**HERS, "encounters": CHART["encounters"], "notes": [note(V1, {"assessment_text": "Wheezed on Timoptic, stopped the beta blocker."})]}
    r = ask("can she take timolol?", c)
    row = r["may"]["rows"][0]
    assert row["had"] and row["named"].startswith("1 signed note") and "Wheezed" in json.dumps(r["visits"])
    every = ask("which pressure drops are left?", c)
    beta = next(x for x in every["may"]["rows"] if x["title"] == "Beta blockers")
    assert beta["named"] and beta["ask"] == "What about beta blockers?" and not every["visits"]
    assert "Wheezed" in json.dumps(ask(beta["ask"], c)["visits"])
    for row in every["may"]["rows"]:
        assert row["ask"] is None or [x["title"] for x in may(row["ask"], c)["rows"]] == [row["title"]], row["ask"]


def test_what_the_check_cannot_read_is_named():
    c = {**HERS, "allergies": [SULFA, dict(SULFA, allergy_id=2, substance="some glaucoma drop")], "problems": [ASTHMA, dict(ASTHMA, problem_id=2, code="N20.0", description="Kidney stones")]}
    m = may("can she take Diamox?", c)
    assert m["unread"] == {"allergies": ["some glaucoma drop (rash)"], "problems": ["Kidney stones"], "medications": []} and m["compared"] == {"allergies": ["sulfa"], "problems": ["Asthma"]}
    assert may("can she take Diamox with her kidney stones?", c) is None and may("can she take timolol with her asthma?", c)
    assert rows("can she take Plaquenil?", c)["Plaquenil"]["allergies_only"] and not rows("can she take timolol?", c)["Timolol"]["allergies_only"]


@pytest.mark.parametrize("q", ["Can she take timolol and Diamox?", "Can she take Cosopt plus latanoprost?", "Can she take timolol with her Eliquis?", "Can she take Diamox with her mother's asthma?", "Can she take 2 Diamox?", "Can I give her 500 Diamox?", "Can she take Maxzide?",
                               "Has she had any reason for timolol?", "Can we change her latanoprost?", "What medications has she had?", "What medications has she been on?", "Which pressure drops did she try last year?", "Which pressure drops has she tried since 2024?", "Can she take dilating drops?"])
def test_not_answered_this_way(q):
    assert may(q) is None
    assert "maxidex" not in json.dumps(ask(q, HERS), default=str).lower()


@pytest.mark.parametrize("name", ["Maxzide", "Demadex", "Lopid", "Terramycin", "gemifloxacin", "cycloserine", "Propine", "sulfites", "protamine"])
def test_a_medicine_of_its_own_is_never_read_as_another(name):
    assert ask(f"when did she take {name}?", HERS)["read_as"] == []


# ---------- what the second review found ----------

def off(name, why, **more):
    return med(name, eye=more.get("eye", "OU"), since=T(2025, 1, 5), status="stopped", off=T(2025, 3, 5), why=why)


@pytest.mark.parametrize("name", ["DORZOL/TIMOL SOL 22.3-6.8/ML", "DuoTrav", "glaucoma drop, yellow cap", "BRINZOLAMIDE/BRIMON 1-0.2%"])
def test_a_line_that_cannot_be_read_is_named_with_its_reason(name):
    c = {**EMPTY, "medications": [off(name, "asthma attack")]}
    for q in ("can she take timolol?", "which pressure drops are left?"):
        assert may(q, c)["unread"]["medications"] == [f"{name} (taken off: asthma attack)"]
    assert may("can she take timolol?", {**EMPTY, "medications": [med("lisinopril 10 mg", eye="NA"), med("Alphagan P 0.1%"), med("timolol maleate 0.5% ophth soln")]})["unread"]["medications"] == []


def test_words_of_the_kind_and_reasons_of_other_lines_count():
    c = {**EMPTY, "medications": [off("Beta blocker eye drops", "wheezing"), off("latanoprost", "lids swollen, was the timolol")]}
    for r in (rows("can she take timolol?", c)["Timolol"], rows("which pressure drops are left?", c)["Beta blockers"]):
        assert "wheezing" in " ".join(r["kin"]) and "was the timolol" in " ".join(r["kin"])
    steroid = {**EMPTY, "treatments": [dict(SLT, name="Steroid injection", note="pressure 45 after it")]}
    assert "pressure 45" in json.dumps(rows("can she have Triesence?", steroid)["Triesence"]["kin"])


def test_a_call_is_not_hidden_behind_thirty_injections():
    call = dict(call_id="1", said="eye very swollen and vision gone after the Eylea shot", taken_at=T(2024, 3, 1), appointment_id=None, answers=[])
    c = {**EMPTY, "calls": [call], "treatments": [dict(name="Intravitreal injection", drug="Eylea", note=None, done_on=D(2024, 1, 1) + dt.timedelta(days=30 * i), eye="OD", removed_at=None) for i in range(30)]}
    r = ask("can she have Eylea?", c)
    assert r["may"]["rows"][0]["named"] == "phone call" and "very swollen" in json.dumps(r["chart"][0]) and "all" not in r
    cancelled = {**EMPTY, "appointments": [dict(starts_at=T(2026, 1, 5), reason="reaction to timolol, eye swollen", status="cancelled")]}
    assert rows("can she take timolol?", cancelled)["Timolol"]["named"] == "cancelled appointment"


@pytest.mark.parametrize("drug, substance, reaction", [("latanoprost", "bimatoprost", "iritis"), ("Eylea", "Beovu", "retinal vasculitis"), ("Vabysmo", "Avastin", "severe inflammation"), ("timolol", "eye drops", "wheezing with timolol"), ("latanoprost", "PGA", "iritis")])
def test_an_allergy_to_a_relative_is_told(drug, substance, reaction):
    r = may(f"can she have {drug}?", {**EMPTY, "allergies": [dict(SULFA, substance=substance, reaction=reaction)]})["rows"][0]
    assert f"On the allergy list: {substance} ({reaction})" in r["kin"] or any(substance in w["text"] for w in r["warnings"])


@pytest.mark.parametrize("drug, before", [("cephalexin", "amoxicillin 500 mg"), ("Augmentin", "Keflex"), ("Valtrex", "famciclovir"), ("acyclovir", "Zirgan"), ("brimonidine", "clonidine 0.1 mg"), ("atropine", "cyclopentolate 1%"), ("proparacaine", "lidocaine")])
def test_relatives_beyond_the_pressure_drops(drug, before):
    assert "anaphylaxis" in " ".join(rows(f"can she have {drug}?", {**EMPTY, "medications": [off(before, "anaphylaxis")]}).popitem()[1]["kin"])


def test_what_was_compared_is_told_truly():
    on_problems = {**EMPTY, "problems": [dict(ASTHMA, code="Z88.8", description="Allergy to timolol")]}
    m = may("can she take timolol?", on_problems)
    assert m["rows"][0]["warnings"][0]["level"] == "stop" and m["unread"]["problems"] == []
    half = may("can she take latanoprost?", {**EMPTY, "allergies": [dict(SULFA, substance="sulfa and a glaucoma drop")], "problems": [dict(ASTHMA, code=None, description="Asthma, kidney stones"), dict(ASTHMA, code=None, description="Chronic kidney disease, stage 4")]})
    assert half["unread"]["allergies"] == ["sulfa and a glaucoma drop (rash), only partly read"] and half["unread"]["problems"] == ["Asthma, kidney stones, only partly read"]
    for whole in ("aspirin (GI upset)", "penicillin, rash", "timolol / brimonidine", "sulfa: hives and swelling"):
        assert may("can she take latanoprost?", {**EMPTY, "allergies": [dict(SULFA, substance=whole)]})["unread"]["allergies"] == [], whole


@pytest.mark.parametrize("drug", ["Durysta", "iDose", "Dexycu"])
def test_an_implant_is_checked_with_its_antiseptic(drug):
    assert any(w["level"] == "stop" and "iodine" in w["text"] for w in may(f"can she have {drug}?", {**EMPTY, "allergies": [dict(SULFA, substance="povidone-iodine", reaction="burn")]})["rows"][0]["warnings"])


@pytest.mark.parametrize("q", ["Can she take timolol in the right eye, latanoprost in the left?", "Can I give timolol, Diamox?", "Can she take Diamox? Timolol?", "Can she take timolol + brimonidine?", "Can she take timolol & brimonidine?", "Can she take timolol, Alphagan, Azopt?",
                               "Can she take Lumigan at bedtime, latanoprost at night?", "Can she take timolol with latanoprost?", "Can she take Diamox with stage 4?", "Can she take Diamox with her disease?", "Can she take Diamox with chronic?"])
def test_two_drugs_and_fragments_are_not_answered(q):
    c = {**HERS, "allergies": [SULFA, dict(SULFA, allergy_id=2, substance="latanoprost")], "problems": [ASTHMA, dict(ASTHMA, code="N18.4", description="Chronic kidney disease, stage 4")]}
    assert may(q, c) is None
    assert may("Can she take timolol with her latanoprost allergy?", c) and may("Can she take Diamox with her chronic kidney disease?", c) and may("Can she take timolol or Diamox?", c)
