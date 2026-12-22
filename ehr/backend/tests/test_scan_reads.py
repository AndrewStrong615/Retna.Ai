"""Dictated words offered as the read of today's scans (app/scan_reads.py). What must never happen: words about the other eye, another test,
an earlier scan, an order or another person standing in the read box. Invented sentences; synthetic patients only."""
import json
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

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


@pytest.mark.parametrize("text, silent", [
    ("Macula OD dry.", "mp"), ("Macula OD dry. OCT macula done today both eyes.", "mp"), ("Macula OD dry. Plan: repeat OCT macula in 4 weeks.", "mp"), ("Macula OD dry. Return in 4 weeks with OCT.", "mp"),
    ("Macula OD dry. OCT macula left eye worse.", "p"), ("Macula OD dry. OCTs look worse.", ""), ("Macula OD dry. OCT reviewed.", "p"), ("Macula OD dry. OCT not done today.", "p"),
    ("Macula OD dry. Both scans are worse.", ""), ("Macula OD dry. Imaging shows new fluid.", ""), ("Macula OD dry. I went over the pictures, some change.", ""), ("Macula OD dry. Fundus photo shows a new hemorrhage.", "m"),
    ("Macula OD dry. Repeat OCT with new fluid right eye.", "p"), ("Macula OD dry. We see her fluid is back on OCT.", "p"), ("Macula OD dry. Central subfield thickness is up to 398.", ""), ("Macula OD dry. Spectralis shows new cysts.", ""),
    ("Macula OD dry. The O.C.T. is worse.", ""), ("Macula OD dry.\nTechnician: The OCT shows new fluid.", "p")])
def test_silent_only_when_nothing_was_said_about_this_kind_of_scan(text, silent):
    """Then alone does the signing window's button "Use my exam findings" count this scan in (web/lib/encounter/scans.ts quick)."""
    got = {o["study_id"]: o["silent"] for o in scan_reads.offers(S("mR", "pR"), text, {}, {})}
    assert got == {"mR": "m" in silent, "pR": "p" in silent}
    assert not any(o["silent"] for o in scan_reads.offers(S("mR", "pR"), text, {}, {}, mine=False))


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


def test_an_exam_finding_is_a_button_and_never_stands_in_the_box():
    """The third reviewer: "Macula flat OU. OCT macula done today. Assessment: DME left eye." put "flat" under the scan that shows the edema."""
    f = {"macula_od": "flat", "macula_os": "flat"}
    for t in ("Macula flat OU. OCT macula done today both eyes.", "Macula flat OU. OCT macula done today. Assessment: DME left eye. Plan: Avastin left eye.", "The scan shows new fluid in the left eye. Macula flat OU. OCT macula done today OU."):
        got = scan_reads.offers(S("mR", "mL"), t, f, {"findings": f})
        assert all(o["pick"] is None and o["exam"][0]["text"] == "flat" for o in got), t


@pytest.mark.parametrize("text", [
    # an adjective of the second eye must not end the first one's words
    "OCT macula right eye dry and worsening left eye edema.", "OCT macula OD normal and decreased OS edema.", "OCT macula right eye normal and subretinal left eye fluid.", "HVF OD full and worsening OS arcuate defect.",
    "OCT nerve right eye normal and inferior left eye thinning.",
    # the field test at the chair is not the machine's
    "Pupils equal, no APD. Visual field: full both eyes. Motility full.", "Pressure 14. Visual field: OD full, OS full. Pupils normal.", "Visual field today full both eyes. Pupils equal.", "Visual field: loss temporally OS.",
    # an earlier scan told in the present tense
    "At presentation vision was 20/200 in the left eye. OCT macula left eye subretinal fluid. Vision today is 20/40. Pressure 14.", "She went to the emergency room on Sunday. OCT macula OS subretinal fluid. Vision here 20/50.",
    "Report from Wills Eye reviewed. OCT macula OS dry. Vision 20/40.", "Dr. Lee found a macular hole. OCT macula OS full thickness hole. Vision here is 20/80.", "OCT macula OS subretinal fluid. Vision then 20/80. Vision now 20/30. Lens clear.",
    "At diagnosis pressure was 32. OCT nerve OD inferior thinning. Pressure today 14.",
    # corrected after the assessment
    *(f"OCT macula OS dry. Lens clear. Assessment: wet AMD OS. Plan: Eylea OS. {x}" for x in ("Change dry to trace fluid.", "Switch OD and OS.", "Eyes are reversed.", "The left macula has fluid.", "Left macula was not dry.",
      "There is trace fluid temporally on the left.", "Add trace fluid temporally on the left.", "Addendum, trace fluid left eye.", "Amend the left eye to trace fluid.", "Replace dry with wet.", "That should have been the right.")),
    # the result stands in a sentence about something else, or in a plan
    "OCT macula OS dry. Vision 20/60, new subretinal fluid temporally.", "OCT macula OD dry. Lens clear, fluid is left eye.", "OCT macula OS stable. Vitreous pulling, new traction OS.", "OCT macula OS dry. Observe the new pocket temporally.",
    "OCT macula OS dry. Repeat the scan today, she blinked.", "OCT macula OS dry. Dense cataract degrades quality.",
    # an order or a billing line with its reason; a question
    "I ordered some testing. OCT macula both eyes, edema. Vision 20/40.", "Billing for today. OCT macula both eyes, macular edema. Eylea left eye.", "Assessment: diabetes. OCT macula today both eyes, edema.",
    "OCT macula OS any fluid.", "OCT macula OS is there fluid.", "OCT macula OS dry, or fluid."])
def test_what_the_third_reviewer_still_got_in(text):
    assert boxes(text) == {}


@pytest.mark.parametrize("text, want", [
    ("OCT macula left eye dry. Six weeks.", {"mL": "OCT macula left eye dry"}), ("OCT macula left eye dry. Risks and benefits discussed. She agrees. Return in 5 weeks.", {"mL": "OCT macula left eye dry"}),
    ("OCT macula was done today and shows drusen without fluid in both eyes.", {"mR": "OCT macula was done today and shows drusen without fluid in both eyes", "mL": "OCT macula was done today and shows drusen without fluid in both eyes"}),
    ("Visual field OD superior arcuate defect.", {"fR": "Visual field OD superior arcuate defect"}), ("OCT macula OD hole closed, much improved.", {"mR": "OCT macula OD hole closed, much improved"}),
    ("OCT macula OS trace fluid, less than last time. Fundus photo OS drusen, no hemorrhage.", {"mL": "OCT macula OS trace fluid, less than last time", "pL": "Fundus photo OS drusen, no hemorrhage"}),
    ("OCT macula OS trace fluid. Assessment: wet AMD OS with trace fluid. Dry AMD OD. Plan: Eylea OS. 4 weeks.", {"mL": "OCT macula OS trace fluid"})])
def test_ordinary_wordings_that_gave_nothing_before(text, want):
    assert boxes(text) == want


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


VISIT = "OCT macula right eye dry, few drusen. OCT macula left eye trace subretinal fluid, less than last time. Inject Eylea left eye today. Assessment: wet AMD OS."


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


def beside(w, study_id):
    """What the page sends with dictated words: the note and the exam findings they stood beside."""
    return {"note": w["note"], "exam": [x["text"] for s in w["studies"] if s["study_id"] == study_id for x in s["exam"]]}


def test_dictated_words_of_an_older_note_are_refused(env, h, ada):
    """Two windows: this one still shows "trace fluid" while the other one made the note again with "dry"."""
    c, eid, ids, _ = day(env, h, ada, "OCT macula left eye trace fluid. Assessment: wet AMD OS.")
    old, _ = words(c, h, eid)
    assert old["transcript"].startswith("OCT macula left eye trace")
    assert c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "OCT macula left eye dry. Assessment: wet AMD OS."}).status_code == 200
    rev = c.get(f"/imaging/{ids['OS']}", headers=h["provider"]).json()["image_revision"]
    put = lambda **b: c.put(f"/imaging/{ids['OS']}", headers=h["provider"], json={"image_revision": rev, **b})
    r = put(interpretation="OCT macula left eye trace fluid", words="filled", **beside(old, ids["OS"]))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "words_changed"
    new, got = words(c, h, eid)
    assert got[ids["OS"]]["said"] == ["OCT macula left eye dry"]
    assert put(interpretation="OCT macula left eye dry", words="filled", **beside(new, ids["OS"])).status_code == 200
    assert put(interpretation="typed").status_code == 409                     # already read: not about the words


def test_words_are_refused_once_the_finding_was_corrected(env, h, ada):
    """The other window corrected the exam finding (saved, not signed): the words that stood there by themselves are out of date; a press on what is offered counts."""
    c, eid, ids, note = day(env, h, ada, "Macula OS trace fluid. OCT macula left eye trace fluid. Assessment: wet AMD OS.")
    old = words(c, h, eid)[0]
    content = {k: note[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}
    content["findings"] = {**content["findings"], "macula_os": "dry, no fluid"}
    r = c.put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json={"source_draft_version": note["draft_version"], "expected_revision": 0, "request_id": str(uuid.uuid4()), "content": content})
    assert r.status_code in (200, 201), r.text
    rev = c.get(f"/imaging/{ids['OS']}", headers=h["provider"]).json()["image_revision"]
    new = words(c, h, eid)[0]
    put = lambda text, how, w: c.put(f"/imaging/{ids['OS']}", headers=h["provider"], json={"image_revision": rev, "interpretation": text, "words": how, **beside(w, ids["OS"])}).status_code
    assert put("OCT macula left eye trace fluid", "filled", old) == 409
    assert put("OCT macula left eye trace fluid", "filled", new) == 409
    assert put("OCT macula left eye trace fluid", "picked", old) == 409                           # picked before the correction
    assert put("Macula: trace fluid", "picked", new) == 409                                       # the exam finding as it was
    assert put("OCT macula right eye trace fluid", "picked", new) == 409                          # never said
    assert put("Macula: dry, no fluid", "picked", new) == 200


def test_words_picked_before_an_amendment_are_refused(env, h, ada):
    c, eid, ids, note = day(env, h, ada, "OCT macula left eye trace fluid, quite jumpy. Assessment: wet AMD OS.")
    assert sign_confirming(c, h["provider"], eid, {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}).status_code == 200
    old = words(c, h, eid)
    text = [*old[1][ids["OS"]]["said"], *old[1][ids["OS"]]["maybe"]][0]
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Correction: the two eyes were mixed up, the left macula is dry."}).status_code in (200, 201)
    rev = c.get(f"/imaging/{ids['OS']}", headers=h["provider"]).json()["image_revision"]
    put = lambda w: c.put(f"/imaging/{ids['OS']}", headers=h["provider"], json={"image_revision": rev, "interpretation": text, "words": "picked", **beside(w, ids["OS"])}).status_code
    assert put(old[0]) == 409
    assert put(words(c, h, eid)[0]) == 200                                                        # chosen again, with the amendment on file


def test_words_of_a_conversation_about_another_patient(env, h, ada):
    """A hold that is open or confirmed wrong on the recording behind the draft: none of its words are offered or accepted."""
    c, eid, ids, note = day(env, h, ada, "OCT macula left eye trace fluid. Assessment: wet AMD OS.")
    assert words(c, h, eid)[1][ids["OS"]]["pick"] == "said"
    with psycopg.connect(env["owner"], row_factory=dict_row) as db:
        sid = db.execute("INSERT INTO ambient_sessions (clinic_id, encounter_id, patient_id, provider_id, state, consent_given_by, consent_method, consent_recorded_by, request_id, "
                         "provider_kind, expires_at) SELECT clinic_id, encounter_id, patient_id, provider_id, 'recording', 'patient', 'verbal', provider_id, gen_random_uuid(), 'simulated', "
                         "now() + interval '1 hour' FROM encounters WHERE encounter_id = %s RETURNING session_id", (eid,)).fetchone()["session_id"]
        assert words(c, h, eid)[1][ids["OS"]]["pick"] == "said"                                    # a recording this draft did not come from
        db.execute("INSERT INTO ambient_finalizations (clinic_id, encounter_id, note_version, session_id, request_id, transcript_revision, identity_version, transcript_digest, created_by) "
                   "SELECT clinic_id, encounter_id, %s, session_id, gen_random_uuid(), 0, 0, 'x', provider_id FROM ambient_sessions WHERE session_id = %s", (note["draft_version"], sid))
        db.execute("INSERT INTO ambient_identity_holds (clinic_id, session_id, encounter_id, hold_id, status) SELECT clinic_id, session_id, encounter_id, 'idh_1', 'open' "
                   "FROM ambient_sessions WHERE session_id = %s", (sid,))
    got = words(c, h, eid)
    assert got[0]["transcript"] == "" and got[1][ids["OS"]]["pick"] is None and not got[1][ids["OS"]]["said"] and not any(x["text"] for x in got[1][ids["OS"]]["exam"])
    rev = c.get(f"/imaging/{ids['OS']}", headers=h["provider"]).json()["image_revision"]
    body = {"image_revision": rev, "interpretation": "OCT macula left eye trace fluid"}
    assert c.put(f"/imaging/{ids['OS']}", headers=h["provider"], json={**body, "words": "filled", **beside(got[0], ids["OS"])}).status_code == 409
    assert c.put(f"/imaging/{ids['OS']}", headers=h["provider"], json=body).status_code == 200     # typed by the physician: their own words


@pytest.mark.parametrize("before", ["No new scan since last visit.", "Not rescanned since last visit.", "No imaging since January.", "Scans were taken more than two weeks ago.",
                                    "Imaging deferred, unchanged since last visit.", "Scan was less than a week ago so not repeated."])
def test_since_last_visit_can_also_mean_no_scan_today(before):
    assert boxes(before + " OCT macula left eye trace fluid.") == {}


@pytest.mark.parametrize("before", ["Stable since last injection eight weeks ago.", "Vision improved since last visit two months ago.", "No new symptoms since last visit six weeks ago."])
def test_the_time_since_the_last_injection_is_not_about_the_scan(before):
    assert boxes(before + " OCT macula left eye dry.") == {"mL": "OCT macula left eye dry"}


def test_route_follows_the_physicians_own_corrections(env, h, ada):
    c, eid, ids, note = day(env, h, ada, "Macula OS trace subretinal fluid. OCT macula done today both eyes. Assessment: wet AMD OS.")
    _, got = words(c, h, eid)
    assert got[ids["OS"]]["pick"] is None and "subretinal" in got[ids["OS"]]["exam"][0]["text"]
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
