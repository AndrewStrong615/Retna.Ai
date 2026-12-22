"""An empty allergy or medication list says "none" only when the patient was asked (migration 031)."""
import uuid

import pytest

from tests.test_phase1 import ADMIN, env, login  # noqa: F401  (env: a fresh database for this module)


@pytest.fixture(scope="module")
def h(env):
    return {r: login(env["client"], f"{r}@demo.example") for r in ("frontdesk", "technician", "provider")}


@pytest.fixture
def pid(env, h):
    return env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={
        "first_name": "Synthetic", "last_name": f"Asked{uuid.uuid4().hex[:8]}", "dob": "1950-05-05"}).json()["patient_id"]


def test_none_means_the_patient_was_asked(env, h, pid):
    c, tech = env["client"], h["technician"]
    say = lambda what, *shown: c.post(f"/patients/{pid}/asked", headers=tech, json={"list": what, "shown": shown})
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    seen = lambda: c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["asked"]
    assert seen() == {}                                                          # nobody asked
    assert say("allergies").status_code == 201
    a = seen()["allergies"]
    assert a["known_none"] and a["today"] and a["by"] and "medications" not in seen()
    assert c.get(f"/patients/{pid}", headers=h["frontdesk"]).json()["asked"]["allergies"]["known_none"]

    # an allergy recorded afterwards wins, and "none" can no longer be said over it
    al = c.post(f"/patients/{pid}/allergies", headers=tech, json={"substance": "sulfa"}).json()["allergy_id"]
    assert not seen()["allergies"]["known_none"] and not seen()["allergies"]["holds"]
    assert say("allergies").status_code == 409                                   # a screen that still shows an empty list
    assert say("allergies", al).status_code == 201 and seen()["allergies"]["none"] is False and seen()["allergies"]["holds"]

    # a medication started and stopped since: the old "none" is not an answer to today's question
    assert say("medications").status_code == 201 and seen()["medications"]["known_none"]
    m = c.post(f"/patients/{pid}/medications", headers=tech, json={"name": "timolol"}).json()["med_id"]
    assert c.post(f"/medications/{m}/stop", headers=tech).status_code == 200
    assert not seen()["medications"]["known_none"]
    assert say("medications", m).status_code == 409 and say("medications").status_code == 201   # stopped ones do not count
    assert seen()["medications"]["known_none"]


def test_an_allergy_only_dictated_ends_none(env, h, pid):
    c = env["client"]
    say = lambda: c.post(f"/patients/{pid}/asked", headers=h["technician"], json={"list": "allergies", "shown": []}).json()["allergies"]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    assert say()["known_none"]
    def after(words):
        c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": words + " Lens OS 2+ NS. Assessment: cataract OS. Plan: observe."})
        return c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["asked"]["allergies"]["known_none"]
    for words in ("", "No known drug allergies.", "Denies allergies to drugs.", "Not allergic to anything.", "NKDA."):
        assert after(words), words
    for words in ("Patient is allergic to sulfa.", "She has a sulfa allergy.", "Allergies: penicillin.", "No pain, allergic to latex.",
                  "No known drug allergies except penicillin.", "No allergies, other than sulfa.", "Denies allergies to drugs but penicillin gives hives."):
        assert not after(words), words
        assert say()["known_none"]                                               # asked again after the note was written


@pytest.mark.parametrize("typed", ["NKDA", "none", "No known allergies", "no known drug allergies.", " ", "n/a", "N.K.D.A.",
                                   "No known medication  allergies", "none known", "no known food or drug allergies", "denies any", "NKDA, NKFA", "No known allergies to medications",
                                   "patient denies allergies", "None reported"])
def test_none_is_not_an_allergy(env, h, pid, typed):
    r = env["client"].post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": typed})
    assert r.status_code == 422 and "button" in r.text


def test_real_names_still_go_in(env, h, pid):
    for s in ("nickel", "Novocain", "no-tears shampoo", "nonsteroidals", "no-show gel", "NaCl", "food dye", "other eye drops"):
        assert env["client"].post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": s}).status_code == 201
