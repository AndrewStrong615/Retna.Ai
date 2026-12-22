"""Dictated words offered as the read of today's scans (app/scan_reads.py). What must never happen: words about the other eye, another test,
an earlier scan, an order or another person standing in the read box. Invented sentences; synthetic patients only."""
import json
import time
from pathlib import Path

import pytest

from app import scan_reads
from tests.review_util import sign_confirming
from tests.test_ambient_ehr import second_provider
from tests.test_imaging import ada, h, owner, png, store, study, up  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def S(*names):
    kinds = {"m": "oct_macula", "n": "oct_nerve", "f": "visual_field", "p": "fundus_photo"}
    eyes = {"R": "OD", "L": "OS", "B": "OU"}
    return [{"study_id": n, "kind": kinds[n[0]], "eye": eyes[n[1]]} for n in names]


ALL = S("mR", "mL", "nR", "nL", "fR", "fL", "pR", "pL")


def boxes(text, studies=ALL, findings=None, **draft):
    """{study: the words standing in its box}"""
    f = findings or {}
    out = {}
    for o in scan_reads.offers(studies, text, f, {"findings": f, **draft}):
        if o["pick"] == "said":
            out[o["study_id"]] = ". ".join(o["said"])
        elif o["pick"] == "exam":
            out[o["study_id"]] = "exam: " + ", ".join(x["text"] for x in o["exam"])
    return out


@pytest.mark.parametrize("text, want", [
    ("OCT macula left eye trace subretinal fluid, less than last time.", {"mL": "OCT macula left eye trace subretinal fluid, less than last time"}),
    ("OCT macula today, right eye dry, left eye trace subretinal fluid.", {"mR": "Right eye dry", "mL": "Left eye trace subretinal fluid"}),
    ("OCT macula today. Right eye dry. Left eye trace fluid.", {"mR": "Right eye dry", "mL": "Left eye trace fluid"}),
    ("OCT macula OU: no fluid.", {"mR": "OCT macula OU: no fluid", "mL": "OCT macula OU: no fluid"}),
    ("OCT of the macula shows a dry macula in the right eye and trace fluid in the left eye.",
     {"mR": "OCT of the macula shows a dry macula in the right eye", "mL": "Trace fluid in the left eye"}),
    ("OCT nerve OD thin superiorly, OS normal.", {"nR": "OD thin superiorly", "nL": "OS normal"}),
    ("RNFL thinning inferiorly OD, stable compared to last year.", {"nR": "RNFL thinning inferiorly OD, stable compared to last year"}),
    ("Humphrey visual field 24-2 OD superior arcuate defect, reliable. OS full.", {"fR": "Humphrey visual field 24-2 OD superior arcuate defect, reliable", "fL": "OS full"}),
    ("Fundus photo right eye shows a flat choroidal nevus.", {"pR": "Fundus photo right eye shows a flat choroidal nevus"}),
    ("No fluid on OCT macula OD.", {"mR": "No fluid on OCT macula OD"}),
    ("OCT macula left eye stable today, repeat in four months.", {"mL": "OCT macula left eye stable today"}),
    ("OCT macula OS shows fluid, consider Eylea.", {"mL": "OCT macula OS shows fluid"}),
    ("OCT macula OS improved, less fluid since the injection four weeks ago.", {"mL": "OCT macula OS improved, less fluid since the injection four weeks ago"}),
    ("OCT macula OD: ERM without traction, unchanged since March.", {"mR": "OCT macula OD: ERM without traction, unchanged since March"}),
])
def test_words_about_this_scan_stand_in_its_box(text, want):
    assert boxes(text) == want


@pytest.mark.parametrize("text", [
    "Last OCT macula showed fluid in the left eye.", "In March OCT macula was dry OD.", "The OCT from the optometrist shows macular fluid OS.",
    "Repeat OCT macula both eyes in 4 weeks to check the fluid.", "Ordered OCT macula both eyes, follow the fluid.", "If the OCT macula shows fluid in the left eye we inject.",
    "OCT macula OD could show early drusen.", "OCT macula OD dry?", "OCT macula was not done today, macula flat OD.", "No OCT macula today, fovea looks flat OD.",
    "OCT macula right eye trace fluid. Sorry, I meant left eye.", "OCT macula right eye, no, left eye, trace fluid.",
    "OCT macula right eye dry. We will observe. Actually that is the left eye, so inject left.",
    "Fluorescein angiogram OS shows leakage, OCT macula OS dry.", "Mother had fluid on OCT macula right eye.", "Patient: they said my OCT macula shows fluid in the right eye.",
    "OCT macula OD no fluid, the other eye has a small PED.", "OCT macula OS shows fluid, might be the right eye though.",
    "OCT macula both eyes dry except trace fluid left eye.", "OCT macula right eye worse than left.", "OCT macula OD shows less fluid than OS.", "OCT macula right dry left wet.",
    "OCT macula left stable.", "OCT macula OS fluid is right at the fovea.", "OCT macula with trace fluid.", "OCT shows a dry macula OD and a thin nerve OS.",
    "Visual fields full OU.", "Visual field today shows a left homonymous hemianopia both eyes.", "Confrontation visual fields full OD.",
    "Panretinal photocoagulation scars both eyes, stable.", "Fundus photos taken both eyes for documentation of the nevus.",
    "Macula OS trace fluid. Macula OD dry.", "Vision right eye stable. Pressure left eye normal.",
])
def test_nothing_stands_in_a_box_when_it_is_not_plain(text):
    assert boxes(text) == {}


SENTENCES = json.loads((Path(__file__).parent / "scan_sentences.json").read_text())      # [scans on file ("" = all), what was dictated, what may stand in a box]


def test_reviewers_sentences_fill_nothing_more_than_they_say():
    """Sentences two reviewers wrote to break this (swapped eyes, corrections, results that go on in the next sentence, other tests, other people, orders,
    old scans); the first versions filled half of them wrongly. An empty box where the list has words costs one press; words where the list has none may
    be about the wrong eye."""
    wrong = {t: got for st, t, want in SENTENCES if (got := boxes(t, S(*st.split(",")) if st else ALL)) != want}
    assert not wrong


@pytest.mark.parametrize("text", ["OCT macula OS dry" + " - " * 20000, "OCT macula OS dry. " * 3000, "OCT macula OS dry" + " and" * 15000, "OCT macula today, " + "right eye dry, " * 3000, "a " * 100000 + "OCT macula OS shows fluid."])
def test_a_strange_transcript_cannot_hang_the_server(text):
    start = time.perf_counter()
    scan_reads.offers(ALL, text, {}, {})
    assert time.perf_counter() - start < 8                                              # about 1 second here


def test_missing_pieces_of_a_draft_are_no_error():
    assert all(o["pick"] is None for o in scan_reads.offers(ALL, None, None, {"findings": None, "evidence": [{"field": "macula_od", "quote": None}], "review": None}))


def test_an_exam_that_is_no_scan_result_or_was_followed_by_more_is_not_filled_in():
    f = {"macula_os": "no view through dense cataract"}
    assert boxes("OCT macula done OS.", S("mL"), f) == {}
    f = {"macula_os": "flat"}
    for t in ("OCT macula OS done, not read yet.", "OCT macula done OS. Poor signal on the scan.", "OCT macula OS done. The scan is of the wrong eye.", "Risks of OCT macula discussed.",
              "OCT macula done today, see report.", "OCT macula done today both eyes. Results pending.", "OCT macula done today. Not quite right on the left.", "OCT macula OS done. Dense cataract, limited view.",
              "OCT macula done today. Assessment: macular edema left eye.", "OCT macula done today. Assessment: edema seen on today's scan.", "OCT macula OS done. Subretinal fluid nasally."):
        assert boxes(t, S("mL"), f) == {}, t


def test_words_that_cannot_be_placed_are_a_button_and_never_for_the_eye_they_do_not_name():
    got = {o["study_id"]: o["maybe"] for o in scan_reads.offers(ALL, "OCT macula OD no fluid, the other eye has a small PED. Visual fields full OU.", {}, {})}
    assert got["mR"] == ["OCT macula OD no fluid, the other eye has a small PED"] and got["mL"] == []
    assert got["fR"] == got["fL"] == ["Visual fields full OU"] and got["nR"] == []


def test_an_oct_without_its_part_is_the_one_there_is():
    assert boxes("OCT today left eye trace fluid, stable.", S("mR", "mL")) == {"mL": "OCT today left eye trace fluid, stable"}
    assert boxes("OCT left eye stable.") == {}                                          # an OCT of the nerve and one of the macula: which?
    assert boxes("OCT left eye shows RNFL thinning.", S("mR", "mL")) == {}


def test_two_scans_of_one_kind_and_eye_are_not_guessed():
    two = [*S("mL"), {**S("mL")[0], "study_id": "mL2"}]
    assert boxes("OCT macula OS shows fluid.", two) == {}
    assert boxes("OCT macula OS shows fluid.", S("mL", "mB")) == {}
    assert boxes("OCT macula shows no fluid.", S("mB")) == {"mB": "OCT macula shows no fluid"}


EXAM = {"macula_od": "dry, few drusen", "macula_os": "trace subretinal fluid, less than last time"}
VISIT = "Macula OS trace subretinal fluid, less than last time. Macula OD dry, few drusen. OCT macula done today both eyes. Inject Eylea left eye today. Assessment: wet AMD OS."


def test_the_exam_of_the_same_part_and_eye_stands_in_when_the_scan_was_only_said_to_be_done():
    assert boxes(VISIT, findings=EXAM) == {"mR": "exam: dry, few drusen", "mL": "exam: trace subretinal fluid, less than last time"}
    assert boxes("OCT macula right eye done.", findings=EXAM) == {"mR": "exam: dry, few drusen"}
    assert boxes("OCT macula both eyes in 4 weeks.", findings=EXAM) == {}
    assert boxes("OCT macula was dry in the right eye in March. OCT macula done today.", findings=EXAM) == {}      # a result was said that was not understood
    assert boxes("OCT nerve done today both eyes.", findings={"optic_nerve_od": "0.3", "optic_nerve_os": "0.3"}) == {}
    held = [{"kind": "laterality", "field": "macula_os", "message": "which eye?"}]
    assert boxes(VISIT, findings=EXAM, review=held) == {"mR": "exam: dry, few drusen"}
    assert boxes(VISIT, findings=EXAM, evidence=[{"field": "macula_os", "quote": "Macula OD dry"}]) == {"mR": "exam: dry, few drusen"}


# ---------- the route ----------

def day(env, h, ada, text=VISIT):
    c = env["client"]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": ada}).json()["encounter_id"]
    ids = {}
    for eye, seed in (("OD", 901), ("OS", 902)):
        ids[eye] = study(c, h, ada, kind="oct_macula", eye=eye, encounter_id=eid)["study_id"]
        assert up(c, h, ids[eye], png(seed), "image/png", eye=eye).status_code == 201
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": text})
    assert note.status_code == 200, note.text
    return c, eid, ids, note.json()


def words(c, h, eid, who="provider"):
    r = c.get(f"/encounters/{eid}/scan-words", headers=h[who] if isinstance(who, str) else who)
    assert r.status_code == 200, r.text
    return r.json(), {s["study_id"]: s for s in r.json()["studies"]}


def test_route_offers_the_words_saves_nothing_and_drops_what_is_read(env, h, ada):
    c, eid, ids, _ = day(env, h, ada, "OCT macula today, right eye dry, left eye trace subretinal fluid. Assessment: wet AMD OS.")
    _, got = words(c, h, eid)
    assert got[ids["OD"]]["said"] == ["Right eye dry"] and got[ids["OS"]]["said"] == ["Left eye trace subretinal fluid"]
    assert all(s["read_status"] == "none" for s in c.get(f"/patients/{ada}/imaging", headers=h["provider"]).json()["studies"] if s["study_id"] in ids.values())
    rev = c.get(f"/imaging/{ids['OD']}", headers=h["provider"]).json()["image_revision"]
    assert c.put(f"/imaging/{ids['OD']}", headers=h["provider"], json={"interpretation": "Right eye dry", "image_revision": rev}).status_code == 200
    assert set(words(c, h, eid)[1]) == {ids["OS"]}
    r = c.get("/imaging/unread", headers=h["provider"]).json()
    assert ids["OS"] not in {s["study_id"] for s in r}                                 # an open visit's scans are not a task yet


def test_route_follows_the_physicians_own_corrections(env, h, ada):
    c, eid, ids, note = day(env, h, ada)
    _, got = words(c, h, eid)
    assert got[ids["OS"]]["pick"] == "exam" and "subretinal" in got[ids["OS"]]["exam"][0]["text"]
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    body["findings"] = {**body["findings"], "macula_os": "large subretinal hemorrhage"}
    r = sign_confirming(c, h["provider"], eid, body)                                              # confirms the review's questions: this test is about the words
    assert r.status_code == 200, r.text
    top, got = words(c, h, eid)
    assert top["status"] in ("signed", "billed") and got[ids["OS"]]["exam"][0]["text"] == "large subretinal hemorrhage"
    late = [s for s in c.get("/imaging/unread", headers=h["provider"]).json() if s["study_id"] in ids.values()]
    assert {s["encounter_id"] for s in late} == {eid} and len(late) == 2
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The two eyes were mixed up."}).raise_for_status()
    assert {s["pick"] for s in words(c, h, eid)[1].values()} == {None}                 # the words may be what was wrong


def test_another_physicians_words_are_shown_but_never_filled_in(env, h, ada):
    c, eid, ids, _ = day(env, h, ada, "OCT macula today, right eye dry, left eye trace fluid.")
    _, got = words(c, h, eid, second_provider(env, c))
    assert got[ids["OD"]]["pick"] is None and got[ids["OD"]]["said"] == ["Right eye dry"]


def test_cancelled_and_other_clinics_visits(env, h, ada):
    c, eid, ids, _ = day(env, h, ada)
    assert c.get(f"/encounters/{eid}/scan-words", headers=h["provider@other"]).status_code == 404
    assert c.get(f"/encounters/{eid}/scan-words", headers=h["technician"]).status_code == 403
    r = c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "opened by mistake", "seen": ["images", "a draft note", "an imaging order"]})
    assert r.status_code == 200, r.text
    assert words(c, h, eid)[1] == {}


def test_a_draft_that_was_taken_back_offers_nothing(env, h, ada):
    c, eid, ids, _ = day(env, h, ada)
    owner(env, "UPDATE notes SET content = content || '{\"redacted\": true}' WHERE encounter_id = %s", (eid,))
    top, got = words(c, h, eid)
    assert set(got) == set(ids.values()) and top["mine"]
    assert all(not (o["said"] or o["maybe"] or o["pick"] or any(x["text"] for x in o["exam"])) for o in got.values())
