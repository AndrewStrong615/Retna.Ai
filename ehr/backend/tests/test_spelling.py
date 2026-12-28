"""An allergy counts however it is spelled (app/spelling.py): on the list, in the dictation, in words told to the assistant, in the questions about the chart. A name nobody can read is said, never
passed in silence; ordinary words never become a drug. Synthetic patients only."""
import datetime as dt
import pathlib
import re
import time

import pytest

from app import main, cds, look_up, said_risks, spelling, told_facts  # noqa: F401   (main first: it imports the rest in the right order)
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_told import make

EMPTY = {"allergies": [], "problems": [], "medications": [], "next_time": []}
# what the audit of 2026-12-28 wrote on the list and said: 17 were silent on the list, 63 when said
WRITTEN = {"brimonidine": "brimonadine brimonodine bromonidine brimondine brimonidin brimodine", "acetazolamide": "sulpha sulfer sulfur sufla sulfas sulfar diamoxx dimox acetazolomide acetazolamid",
           "amoxicillin": "penicilin pencillin penicillen pennicillin pencilin penacillin PCN", "timolol": "timolo timalol tymolol timolal timilol", "latanoprost": "latanaprost latanoprast lantanoprost latanaprast xalatin benzakonium",
           "dorzolamide": "dorzolomide dorsolamide dorzalamide", "cephalexin": "keflx kefflex keflix cephelexin cefalexin", "erythromycin ointment": "erythromicin erithromycin erythromyacin",
           "moxifloxacin": "moxifloxicin moxyfloxacin moxifloxocin vigamax", "ofloxacin": "ciproflaxin ciprofloxicin", "prednisolone acetate": "prednisalone prednisilone", "doxycycline": "doxycyclin doxicycline doxycyline",
           "neomycin polymyxin dexamethasone": "neomicin neomyacin", "povidone iodine": "iodene betadyne povidine iodyne", "aflibercept": "eyelea eylia aflibercep", "tropicamide": "tropicomide tropicamid",
           "ketorolac": "ketorolack ketoralac toradal", "bacitracin ointment": "bacitracen bacitrasin", "tobramycin": "tobramicin tobramyacin tobradx"}
PAIRS = [(drug, w) for drug, ws in WRITTEN.items() for w in ws.split()]


def alerts(drug, text="", allergies=(), problems=()):
    lists = {**EMPTY, "allergies": [{"allergy_id": str(i), "substance": a, "reaction": None} for i, a in enumerate(allergies)], "problems": list(problems)}
    return said_risks.alerts(lists, text, [{"name": drug, "eye": "OU", "sig": ""}])


@pytest.mark.parametrize("drug, written", PAIRS)
def test_a_misspelled_allergy_warns_on_the_list_and_said(drug, written):
    for found in (alerts(drug, allergies=[written]), alerts(drug, f"He is allergic to {written}.")):
        assert any("llerg" in a["message"] and not a["id"].startswith("cds:unread:") for a in found), (drug, written, found)


def test_the_line_says_what_was_read():
    assert any("brimonadine" in a["message"] and "brimonidine" in a["message"] for a in alerts("brimonidine", "She is alergic to brimonadine."))
    assert said_risks.names(EMPTY, "She is allergic to brimonadine. He has asthema.") == {"allergies": ["brimonidine (written brimonadine)"], "problems": ["asthma or COPD"], "unread": []}


def test_a_name_nobody_can_read_is_said():
    found = alerts("timolol", "He is allergic to flubbox.")
    assert [a["message"] for a in found if a["id"].startswith("cds:unread:")] and "flubbox" in found[-1]["message"]
    assert any("flubbox" in a["message"] for a in alerts("timolol", allergies=["flubbox"]))
    for quiet in ("He is allergic to cats.", "Seasonal allergies.", "Allergic conjunctivitis both eyes.", "No known allergies.", "He is not allergic to flubbox.", "His mother is allergic to flubbox.", "Is he allergic to flubbox?", "He is allergic to sulfa."):
        assert not [a for a in alerts("latanoprost", quiet) if a["id"].startswith("cds:unread:")], quiet


@pytest.mark.parametrize("wrong, drug", [("asthema", "timolol"), ("athsma", "timolol"), ("heart blok", "timolol"), ("dialisis", "acetazolamide"), ("miasthenia gravis", "timolol"), ("narow angles", "atropine")])
def test_a_misspelled_disease_counts(wrong, drug):
    assert alerts(drug, f"He has {wrong}."), (wrong, drug)


def test_two_names_that_differ_by_a_letter_are_asked():
    """A real medicine is never respelled, and one letter more than a slip is a question with the names as buttons."""
    assert not any(spelling.meant(w)[0] for w in ("Maxzide", "Celebrex", "Zantac", "Lamictal", "penicillamine", "clonidine", "Zyrtec"))
    rows = told_facts.look("He is allergic to penicilamin.", EMPTY)["rows"]
    assert rows and all(r["ask"] for r in rows)
    sure = told_facts.look("He is allergic to brimonadine.", EMPTY)["rows"]
    assert [(r["label"], r["written"], r.get("ask")) for r in sure] == [("Brimonidine", "brimonadine", None)] or not sure[0].get("ask")


def test_an_ordinary_word_is_no_drug():
    words = [w for w in (pathlib.Path(spelling.__file__).parent / "coding_data" / "common_words.txt").read_text().split() if w.isalpha()]
    assert len(words) > 5000 and not [w for w in words if spelling.meant(w)[0]]
    here = " ".join((pathlib.Path(__file__).parent / f).read_text() for f in ("whole_visits.json",))
    drugs = {w for w in re.findall(r"[a-z]{5,}", here.lower()) if spelling.meant(w)[0]}
    assert not drugs, drugs


# ---- found by the first reviewer: a sentence with one name nobody can be sure of must not swallow the names beside it
@pytest.mark.parametrize("said, drug", [("He is allergic to brimonadine and sulfa.", "acetazolamide"), ("Allergies: flubbox; penicillin.", "amoxicillin"), ("Allergic to penicilamin, sulfa and latex.", "acetazolamide"), ("She is allergic to keflx/sulfa.", "acetazolamide"),
                                        ("He is elergic to sulfa.", "acetazolamide"), ("She has allegries to penicillin.", "amoxicillin"), ("Allergicto sulfa.", "acetazolamide")])
def test_what_stands_beside_a_misspelled_name_counts(said, drug):
    assert any("llerg" in a["message"] and not a["id"].startswith("cds:unread:") for a in alerts(drug, said)), said


@pytest.mark.parametrize("written, one", [("kodine", "Codeine"), ("betadan", "Betadine"), ("prednisole", "Prednisolone")])
def test_a_name_that_may_be_two_is_asked(written, one):
    rows = told_facts.look(f"He is allergic to {written}.", EMPTY)["rows"]
    assert one in [r["label"] for r in rows] and all(r["ask"] for r in rows), rows


@pytest.mark.parametrize("said", ["Flubbox gave her hives.", "She cannot take flubbox.", "Flubbox allergy.", "Allergies: flubbox.", "She had a reaction to flubbox.", "She is allergic to some antibiotic."])
def test_every_wording_of_an_unread_allergy_is_said(said):
    assert any(a["id"].startswith("cds:unread:") for a in alerts("timolol", said)), said


@pytest.mark.parametrize("said", ["He is allergic to peanuts and shellfish.", "She is allergic to adhesive tape.", "Allergic to nickel.", "He is allergic to dogs, dust and pollen.", "Dr. Athma saw him.", "Tim Hart is here for a check.", "Koban wrap was put on.", "Allegra once a day.", "Allergan samples were given."])
def test_ordinary_things_and_people_bring_no_line(said):
    assert not alerts("timolol", said), said


def test_an_entry_of_the_list_with_two_names_says_which_one_was_not_read():
    for entry in ("flubbox; penicillin", "PCN/flubbox"):
        found = alerts("amoxicillin", allergies=[entry])
        assert any(a["id"].startswith("cds:unread:") and "flubbox" in a["message"] for a in found) and any("llerg" in a["message"] and not a["id"].startswith("cds:unread:") for a in found), (entry, found)
    assert not any(a["id"].startswith("cds:unread:") for a in alerts("timolol", allergies=["penicillin (terrible rash)", "Sulfa - hives"]))

def test_the_two_lists_of_other_medicines_are_the_same():
    """web/lib/speech/other.ts keeps the page from writing over a real name, coding_data/other_drugs.txt the server: a name goes into both."""
    page = (pathlib.Path(spelling.__file__).parents[2] / "web" / "lib" / "speech" / "other.ts")
    if not page.exists():
        pytest.skip("the web app is not here")
    words = lambda text: {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z-]+", text)}      # noqa: E731
    ours = words("\n".join(x for x in (pathlib.Path(spelling.__file__).parent / "coding_data" / "other_drugs.txt").read_text(encoding="utf-8").splitlines() if not x.startswith("#")))
    theirs = set().union(*map(words, re.findall(r"`([^`]*)`", page.read_text(encoding="utf-8"))))
    assert len(ours) > 1500 and ours == theirs, sorted(ours ^ theirs)[:20]


def test_long_dictations_are_quick():
    text = "He is allergic to brimonadine and flubbox. Cornea clear both eyes, pressure 14 and 15. " * 250
    said_risks.names(EMPTY, "warm up")
    at = time.perf_counter()
    said_risks.names(EMPTY, text)
    assert time.perf_counter() - at < 3


# ---- the answers look at what was said today ----
def may(q, said=""):
    chart = {**EMPTY, "encounters": [], "notes": [], "treatments": [], "tasks": [], "appointments": [], "recalls": [], "iop_targets": [], "imaging": [], "calls": [], "said": said}
    return look_up.search(q, chart, dt.date(2026, 12, 28))["may"]


def test_can_he_take_it_reads_todays_words():
    assert not may("Can he take timolol?")["rows"][0]["warnings"]
    got = may("Can he take timolol?", "He has athsma.")
    assert got["rows"][0]["warnings"][0]["level"] == "stop" and got["said"] == ["asthma or COPD"]
    left = may("Which pressure drops are left?", "He is allergic to brimonadine.")
    assert left["said"] == ["allergy to brimonidine (written brimonadine)"] and any("brimonidine" in w["text"].lower() for r in left["rows"] for w in r["warnings"])
    assert any("flubbox" in x for x in may("Can he take timolol?", "He is allergic to flubbox.")["unread"]["allergies"])


def test_the_visit_hands_in_its_words_and_the_chart_alone_has_none(env, h):  # noqa: F811
    c, me = env["client"], h["provider"]
    eid, pid, _ = make(c, h, "")
    ask = {"question": "Can he take timolol?"}
    here = c.post(f"/encounters/{eid}/look-up", json={**ask, "transcript": "He has asthma."}, headers=me)
    assert here.status_code == 200 and here.json()["may"]["said"] == ["asthma or COPD"]
    told = c.post(f"/encounters/{eid}/look-up", json={**ask, "told": ["He is allergic to brimonadine."]}, headers=me).json()["may"]
    assert told["said"] == ["allergy to brimonidine (written brimonadine)"]
    assert not c.post(f"/encounters/{eid}/look-up", json=ask, headers=me).json()["may"]["said"]
    out = c.post(f"/patients/{pid}/look-up", json={**ask, "transcript": "He has asthma."}, headers=me)
    assert out.status_code == 422 or not out.json()["may"].get("said")
    said = c.post(f"/encounters/{eid}/listen", json={"transcript": "", "told": ["He has asthma."]}, headers=me).json()["said"]
    assert said["problems"] == ["asthma or COPD"]


# ---------- the second reviewer (2026-12-28): real medicines, ordinary things, and the ways a list is written ----------
@pytest.mark.parametrize("text, want", [
    ("Allergies: sulfa. penicilin. codiene.", ["sulfa", "penicillin", "codeine"]), ("Allergies: demerol. penicilin.", ["penicillin"]),
    ("He is allergic to PCN's.", ["penicillin"]), ("He is allergic to NSAID's.", ["nsaid"]), ("He is allergic to E-mycin.", ["erythromycin"]), ("He is allergic to beta-lactams.", ["beta lactams"]),
    ("He is allergic to benzyl penicillin.", ["penicillin"]), ("He is allergic to beta blokers.", ["beta blocker"]),
    ("Allergies:\n- sulfa\n- penicillin", ["sulfa", "penicillin"]), ("Allergies:\n1) Sulfa.\n2) Penicillin.\nPlan:\n1) timolol", ["sulfa", "penicillin"]), ("Allergies: 1. sulfa 2. penicillin", ["sulfa", "penicillin"]),
    ("Allergies are as follows: sulfa, penicillin.", ["sulfa", "penicillin"]), ("Allergic to the following: sulfa, penicillin", ["sulfa", "penicillin"]), ("Allergies per chart: sulfa.", ["sulfa"]),
    ("He is allergic to a drug called brimonadine.", ["brimonidine"]), ("Allergic to the glaucoma drop brimonidine.", ["brimonidine"]), ("Allergic to high dose prednizone.", ["prednisone"]),
    ("He is not allergic to sulfa but to codeine.", ["codeine"]), ("He is not allergic to sulfa but he is allergic to codeine and gets hives.", ["codeine"]),
    ("Allergies:\n- sulfa - no\n- penicillin - yes", ["penicillin"]), ("Allergies:\n- Keflex - tolerated\n- sulfa", ["sulfa"]), ("Allergies:\n- no latex allergy\n- penicillin", ["penicillin"]), ("Allergies:\n- NKDA", []),
    ("Allergies:\n- sulfa\n- meds: timolol", ["sulfa"]), ("Allergy:\n- sulfa", ["sulfa"]), ("Drug Allergies\n1. sulfa\n2. latex", ["sulfa", "latex"]), ("Allergic to:\n- sulfa", ["sulfa"]), ("Allergies include:\n- sulfa", ["sulfa"]), ("Allergies (2):\n- sulfa\n- codeine", ["sulfa", "codeine"]),
    ("Allergies on file: sulfa", ["sulfa"]), ("He is allergic to the following:\n- sulfa\n- codeine", ["sulfa", "codeine"]), ("Allergies:\n- sulfa (no anaphylaxis, hives)", ["sulfa"]), ("He was seen today. Allergies:\n- sulfa", ["sulfa"]), ("He is allergic to brufen.", ["brufen"]),
    # and what is no allergy stays none
    ("PMH:\n- glaucoma\n- allergies\n- timolol OU bid\nPlan: refill timolol.", []), ("Problem list:\n- seasonal allergies\n- aspirin 81 mg daily", []), ("1. Dry eye\n2. Allergies\n3. Timolol refill", []), ("PMH:\n- allergies\n- Prednisone 5 mg", []),
    ("Seasonal allergies:\n- Pataday\n- cool compresses", []), ("Assessment: allergies:\n1. Pataday\n2. Alrex", []), ("Plan for allergies:\n- ketotifen\n- Restasis", []), ("Ocular allergies\n- Zaditor\n- Lotemax", []),
    ("He is not allergic to sulfa but to Keflex we switched him.", []), ("She has no allergies but to timolol she switched last year.", []), ("He is not allergic to:\n- sulfa\n- latex", []),
    ("Not allergic to the following: sulfa, penicillin.", []), ("Allergies: none\n- timolol", []), ("Allergies:\n- none\nMeds:\n- timolol", []), ("Allergies:\n- timolol 0.5% twice a day", []), ("Allergies: seasonal.\nPlan:\n1. Start timolol", []),
])
def test_an_allergy_list_however_it_is_written(text, want):
    assert [a["substance"] for a in said_risks.allergies(text)] == want


@pytest.mark.parametrize("word", "Panadol Visken Omnipen Cortaid Vistide Moban Vastarel Forteo Platinol prilocaine diamond prolene Clariti Topcon Naftin Seconal eucerin cardamom wasabi nickle polen".split())
def test_a_real_name_is_no_misspelling_of_another(word):
    assert spelling.meant(word) == ((), False) and not spelling.unreadable(word)


def test_what_is_held_is_never_called_unreadable():
    for x in ("flucloxacillin", "roxithromycin", "pefloxacin", "cefditoren"):
        assert said_risks.allergies(f"He is allergic to {x}.") and not said_risks.unread(f"He is allergic to {x}."), x
    assert said_risks.unread("Allergic to Flubbox 5 mg.") == ["Flubbox"]


@pytest.mark.parametrize("drug, listed, level", [("doxycycline", "oxytetracycline", "stop"), ("ketorolac", "Brufen", "stop"), ("ketorolac", "etodolac", "stop"), ("timolol", "Bystolic", "info"), ("sotalol", "sotalol", "stop"), ("Bystolic", "nebivolol", "stop"), ("labetalol", "Trandate", "stop"), ("timolol", "beta blockers (Bystolic)", "stop"), ("timolol", "Bystolic / beta blocker", "stop"), ("sotalol", "timolol", "info"), ("timolol", "metoprolol", "info"), ("timolol", "beta blockers", "stop"),
                                                 ("prednisolone acetate", "Cortaid", "stop"), ("cephalexin", "Claforan", "stop"), ("amoxicillin", "beta-lactams", "stop"), ("latanoprost", "etodolac", "")])
def test_another_one_of_the_family_counts(drug, listed, level):
    assert cds.allergy_match(drug, listed)[0] == level


@pytest.mark.parametrize("text, group", [("He has kidney desease.", "kidney, unstaged"), ("He has kindey failure.", "kidney"), ("She has C.O.P.D.", "lung"), ("He has cirhossis.", "liver"), ("She is pregnat.", "pregnancy"), ("He has enphasema.", "lung"), ("Endophtalmitis in the right eye.", "infected eye"), ("Iritus left eye.", "inflamed eye")])
def test_more_misspelled_diseases(text, group):
    assert group in said_risks.diseases(text)


def test_an_unsure_reading_says_so():
    assert said_risks.names(EMPTY, "He is allergic to clomide.")["allergies"] == ["alomide (written clomide, please check)"]
