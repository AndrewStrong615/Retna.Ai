"""A fact about the patient told to the visit assistant (app/told_facts.py): what one press enters, and that an allergy counts in every drug check from the moment it is told.
First the sentences alone, then the routes on a real PostgreSQL. Synthetic patients only."""
import json
import pathlib

import pytest

from app import main, said_risks, told as told_mod, told_facts  # noqa: F401   (main first: it imports the rest in the right order)
from tests.review_util import sign_confirming
from tests.test_integrity import h, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_told import BASE, asked, make

W = json.loads((pathlib.Path(__file__).parent / "told_facts_wordings.json").read_text())
EMPTY = {"allergies": [], "problems": [], "next_time": []}
SAID = "He is allergic to brimonidine."


def labels(words, lists=EMPTY):
    return [r["label"] for r in told_facts.look(words, lists)["rows"]]


@pytest.mark.parametrize("words, rows", W["rows"])
def test_one_press_enters_exactly_what_was_said(words, rows):
    got = told_facts.look(words, EMPTY)
    assert [r["label"] for r in got["rows"]] == rows and got["counts"]
    for r in got["rows"]:      # the entry warns like the words did, and is not asked about again
        lists = {**EMPTY, "allergies": [{"substance": r["substance"], "reaction": r["reaction"]}]} if r["list"] == "allergies" else {**EMPTY, "problems": [{"description": r["description"], "code": None, "eye": "NA", "status": "active", "problem_id": 1}]}
        assert r["label"] not in labels(words, lists) and any(r["label"] in t for t in told_facts.look(words, lists)["there"])


@pytest.mark.parametrize("words", W["no_rows"])
def test_nothing_is_offered_for_a_list_when_it_is_not_plainly_said(words):
    assert labels(words) == []


@pytest.mark.parametrize("words", ["Is he allergic to sulfa?", "is he allergic to sulfa", "His mother is allergic to penicillin.", "Her brother has asthma.", "He is not allergic to sulfa.", "No known drug allergies.", "She has no asthma."])
def test_questions_relatives_and_denials_do_not_count(words):
    assert not told_facts.look(words, EMPTY)["counts"]


@pytest.mark.parametrize("words", W["counts"])
def test_a_plain_statement_counts_however_it_is_said(words):
    assert told_facts.look(words, EMPTY)["counts"]


@pytest.mark.parametrize("words, reads", W["reads"])
def test_a_list_is_read_to_its_end(words, reads):
    assert told_facts.look(words, EMPTY)["reads"] == reads


@pytest.mark.parametrize("entry", ["Family history of asthma", "No asthma", "Rule out asthma", "Asthma ruled out", "Asthma, childhood, resolved", "Asthma in mother", "Asthma, denies", "Asthma denied by patient", "Asthma (no)", "Asthma, no longer", "Asthma?", "Asthma never confirmed", "Rule-out asthma",
                                   "Family history: diabetes, asthma", "Denies diabetes, asthma", "No diabetes, asthma, or COPD", "Mother: glaucoma, asthma", "Asthma, family history of", "Father, asthma", "Childhood asthma", "Resolved asthma"])
def test_an_entry_that_does_not_say_it_of_this_patient_is_not_there_already(entry):
    got = told_facts.look("He has asthma.", {**EMPTY, "problems": [{"description": entry, "code": None, "eye": "NA", "status": "active", "problem_id": 1}]})
    assert [r["label"] for r in got["rows"]] == ["Asthma"] and not got["there"]
    assert labels("He is allergic to sulfa, hives.", {**EMPTY, "allergies": [{"substance": "sulfa", "reaction": "rash, no hives"}]}) == ["Sulfa (hives)"]


@pytest.mark.parametrize("entry", ["Asthma, not well controlled", "Mild persistent asthma without exacerbation", "Asthma, no inhaler", "Asthma", "Asthma, managed by family doctor", "Asthma, wife confirms", "Diabetes, not on insulin, asthma"])
def test_an_entry_with_more_words_is_there_already(entry):
    got = told_facts.look("He has asthma.", {**EMPTY, "problems": [{"description": entry, "code": None, "eye": "NA", "status": "active", "problem_id": 1}]})
    assert not got["rows"] and got["there"]


@pytest.mark.parametrize("words", W["asks"] + W["tells"])
def test_what_is_asked_without_its_question_mark(words):      # the page has the same rule: assistant_unit.mjs reads the same two lists
    assert told_facts._asks(words) == (words in W["asks"])


def test_only_what_treats_an_allergy_is_no_culprit():
    """New allergy, X: every drug we know is the culprit, except those given for an allergy. A new name of such a drug belongs into said_risks._TREATS."""
    from app import cds
    gone = said_risks.KNOWN - said_risks.CULPRITS
    assert {"prednisolone", "lotemax", "pataday", "ketotifen", "restasis", "lumify", "benadryl", "zyrtec", "steroid"} <= gone
    assert not gone & {"sulfa", "penicillin", "latex", "brimonidine", "timolol", "dorzolamide", "tobramycin", "neomycin", "atropine", "aspirin", "ibuprofen", "povidone", "fluorescein"}
    steroids = {n for n, found in cds.NAMES.items() if any("corticosteroid" in cds.DRUGS[x].families for x in ([found] if isinstance(found, str) else found))}
    assert len(steroids) > 30 and not steroids & said_risks.CULPRITS


def test_a_note_made_anew_follows_the_text_it_was_made_from():
    fact, base, new = "He is allergic to sulfa.", "Cornea clear both eyes. Plan: observe.", {"orders": [], "medications": [], "findings": {}}
    text, told = told_mod.again(base, [], base, {**new, "told": []}, {**new, "told": [fact]})
    assert fact in text and told == [fact]                                                                  # it was told behind the note: it is put back
    for now in (base, text.replace("allergic", "not allergic"), text.replace("sulfa", "penicillin")):      # taken out or corrected in the text since: it is over
        assert told_mod.again(now, [], text, {**new, "told": [fact]}, {**new, "told": [fact]}) == (now, [])
    hers = base + " Her sister has asthma."                                                                # a relative's sentence does not hold it
    assert told_mod.again(hers, [], hers, {**new, "told": []}, {**new, "told": ["Has asthma."]})[1] == ["Has asthma."]


def body(note, **more):
    return {**{k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}, **more}


def test_told_before_the_note_it_stops_the_prescription(env, h):
    c = env["client"]
    eid, _, note = make(c, h, f"{SAID} Start brimonidine twice a day right eye.")
    rx = [{"name": "brimonidine", "eye": "OD", "sig": "twice a day"}]                                        # what the button of the question about it files
    assert any(a["severity"] == "stop" and "brimonidine" in a["message"].lower() for a in c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": rx}).json())
    assert any("allerg" in m.lower() for m in asked(c, h, eid, {**note, "medications": rx}))
    assert sign(c, h, eid, body({**note, "medications": rx}, working_revision=1)).status_code == 422


def test_told_after_the_note_it_counts_in_every_check_and_the_staff_are_reminded(env, h):
    c = env["client"]
    eid, pid, note = make(c, h, "")
    note["billing"]["icd10_codes"] = [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}]
    r = c.post(f"/encounters/{eid}/fact", headers=h["provider"], json={"words": SAID})
    assert r.status_code == 200 and r.json()["rows"] == [{"list": "allergies", "substance": "brimonidine", "reaction": None, "label": "Brimonidine"}]
    assert not owner_rows(env, "SELECT 1 FROM allergies WHERE patient_id = %s", pid)                       # looking stores nothing
    rx = [{"name": "brimonidine", "eye": "OD", "sig": "twice a day"}]
    assert not c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": rx}).json()
    assert any(a["severity"] == "stop" for a in c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": rx, "told": [SAID]}).json())
    assert sign(c, h, eid, body({**note, "medications": rx}, told=[SAID])).status_code == 422
    assert any("brimonidine" in m.lower() for m in asked(c, h, eid, {**note, "medications": rx}, told=[SAID]))
    asked(c, h, eid, note, 1, told=[SAID])                                                                  # without the drop it is only recorded
    r = sign_confirming(c, h["provider"], eid, body(note, told=[SAID], working_revision=2))
    assert r.status_code == 200, r.text
    assert [t for t in owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND role = 'technician'", pid) if "brimonidine" in t["title"].lower()]
    assert owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]["told"] == [SAID]


def test_a_note_made_anew_keeps_the_fact(env, h):
    c = env["client"]
    eid, _, note = make(c, h, "")
    asked(c, h, eid, note, told=[SAID, "Order an OCT macula right eye."])
    r = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": BASE + " Vitreous clear both eyes."})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["transcript"].count(SAID) == 1                                                                # it files no row, so it stands in the words again
    assert any(a["severity"] == "stop" for a in c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": [{"name": "brimonidine", "eye": "OD", "sig": "twice a day"}]}).json())


def test_the_entry_is_on_the_chart_and_the_same_words_offer_it_no_more(env, h):
    c = env["client"]
    eid, pid, _ = make(c, h, "")
    look = lambda w: c.post(f"/encounters/{eid}/fact", headers=h["provider"], json={"words": w}).json()      # noqa: E731
    a = look("She is allergic to sulfa, she gets hives")["rows"][0]
    assert c.post(f"/patients/{pid}/allergies", headers=h["provider"], json={k: a[k] for k in ("substance", "reaction")}).status_code == 201
    p = look("He has asthma.")["rows"][0]
    assert c.post(f"/patients/{pid}/problems", headers=h["provider"], json={"description": p["description"], "eye": "NA"}).status_code == 201
    for w in ("She is allergic to sulfa.", "He has asthma."):
        got = look(w)
        assert not got["rows"] and "already" in got["there"][0]


def test_only_the_visits_own_physician_may_ask(env, h):
    c = env["client"]
    eid, _, _ = make(c, h, "")
    assert c.post(f"/encounters/{eid}/fact", headers=h["technician"], json={"words": SAID}).status_code == 403
