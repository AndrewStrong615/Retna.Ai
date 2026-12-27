"""The patient who comes back unchanged (app/unchanged.py, audit C17.1): the last signed exam is offered line by line when the physician says so, and only then.
A line that is wrong here is a finding nobody saw, so most of these tests are about what must NOT be offered."""
import json
import pathlib
import time
import uuid

import psycopg
import pytest

from app import coverage, diagnosis_search, scribe, unchanged
from tests.review_util import confirm_items
from tests.test_integrity import h, new_visit, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

EXAM = {"lids_od": "normal", "lids_os": "normal", "conjunctiva_od": "white and quiet", "conjunctiva_os": "white and quiet", "cornea_od": "clear", "cornea_os": "clear", "anterior_chamber_od": "deep and quiet",
        "anterior_chamber_os": "deep and quiet", "iris_od": "flat", "iris_os": "flat", "lens_od": "2+ nuclear sclerosis", "lens_os": "1+ nuclear sclerosis", "vitreous_od": "clear", "vitreous_os": "clear",
        "optic_nerve_od": "0.7, thin inferior rim", "optic_nerve_os": "0.5", "macula_od": "flat", "macula_os": "few drusen", "vessels_od": "normal", "vessels_os": "normal", "periphery_od": "flat", "periphery_os": "flat"}
DAY = "2026-08-03"
END = " Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 4 months."


def then(findings=None, given=(), note=None, amended=(), older=(), days=None):
    return unchanged.judge([{"id": "x", "on": DAY, "provider": "Dr. Lee", "findings": EXAM if findings is None else findings, "note": {"findings": {"assessment_text": "Primary open angle glaucoma both eyes."}, **(note or {})}, "amended": list(amended)}, *older], list(given), days)


def offered(said, last=None, end=END):
    """({field: words} that one press would file, the whole answer)"""
    text = said + end
    r = scribe.structure(text, {})
    got = unchanged.lines(coverage.physician_words(text), r.findings, last or then())
    return {f"{x['structure']}_{e}": x["words"] for x in got["lines"] if x["eye"] for e in (("od", "os") if x["eye"] == "OU" else (x["eye"].lower(),))}, got


def asked(said, end=END):
    text = said + end
    return [i for i in scribe.review(scribe.structure(text, {}), text, {}) if i.field == unchanged.FIELD]


@pytest.mark.parametrize("said", [
    "Exam unchanged from last visit.", "Exam unchanged.", "Same as last visit.", "No changes since last visit.", "Exam as before.", "Exam stable both eyes.", "Exam is the same as last time.", "Exam today is identical to the last exam.",
    "No change in the exam.", "Everything looks the same as last visit.", "Exam same as August.", "Exam unchanged from August 3.", "Exam same as three months ago, no new findings.", "The exam has not changed.",
    "Eye exam: same as before.", "The same as what I documented in August.", "Copy the exam from last visit.", "Slit lamp exam and dilated exam, unchanged."])
def test_the_words_bring_the_last_exam(said):
    got, all_ = offered(said)
    assert len(asked(said)) == 1 and got and all(EXAM[k] == v for k, v in got.items()), all_
    assert len(got) >= 20 and all(x["since"] == DAY for x in all_["lines"]) and all_["last"] == {"on": DAY, "provider": "Dr. Lee"}


@pytest.mark.parametrize("said", [
    "Cornea clear both eyes.", "No changes to her medications.", "No change in her allergies.", "Vision is unchanged.", "Medical history unchanged.", "Itching the same as last visit.", "Pressure the same as last visit.", "Glasses unchanged.",
    "OCT unchanged from last visit.", "She takes the same drops as before.", "Is the exam unchanged?", "Her job has not changed.", "Lens OD 2+ NS. Same OS.", "Cornea clear right eye. Left eye: same."])
def test_without_the_words_nothing_is_offered(said):
    got, all_ = offered(said)
    assert not asked(said) and not all_["lines"] and not all_["out"]


@pytest.mark.parametrize("said, only", [
    ("Right eye exam unchanged.", {k for k in EXAM if k.endswith("_od")}), ("Left eye unchanged from last visit.", {k for k in EXAM if k.endswith("_os")}), ("Slit lamp exam unchanged.", {k for k in EXAM if k.split("_")[0] in ("lids", "conjunctiva", "cornea", "anterior", "iris", "lens")}),
    ("Discs unchanged.", {"optic_nerve_od", "optic_nerve_os"}), ("Macula left eye unchanged.", {"macula_os"}), ("Cup to disc stable right eye.", {"optic_nerve_od"}), ("Dilated exam unchanged.", {k for k in EXAM if k.split("_")[0] in ("vitreous", "macula", "optic", "vessels", "periphery")})])
def test_only_what_the_words_cover(said, only):
    assert set(offered(said)[0]) == only


@pytest.mark.parametrize("said, field, today", [
    ("Same as last visit except cup to disc right eye now 0.8.", "optic_nerve_od", "0.8"), ("Exam unchanged but lens right eye now 3+ nuclear sclerosis.", "lens_od", "3+ nuclear sclerosis"),
    ("Exam unchanged from last visit except new disc hemorrhage left eye.", "optic_nerve_os", "hemorrhage")])
def test_what_was_said_today_wins(said, field, today):
    got, all_ = offered(said)
    assert today in got.get(field, "") and got[field] != EXAM[field] and "since" not in next(x for x in all_["lines"] if x["structure"] == field[:-3])


@pytest.mark.parametrize("said, not_these", [
    ("Exam unchanged from last visit. Left eye has 2+ cell in the anterior chamber.", ["anterior_chamber_os"]), ("Macula left eye fluid. Exam otherwise unchanged.", ["macula_os"]), ("Exam unchanged. Drusen look larger in the left eye.", ["macula_os"]),
    ("Exam unchanged. She had cataract surgery in the right eye last month.", ["lens_od"]), ("Exam unchanged, except the cataract in the left eye is denser.", ["lens_os"]), ("Exam unchanged. Undilated today.", ["macula_od", "periphery_os", "optic_nerve_od"])])
def test_a_finding_of_today_keeps_the_old_one_out(said, not_these):
    got, all_ = offered(said)
    assert got and not any(got.get(k) == EXAM[k] for k in not_these), all_


@pytest.mark.parametrize("said", ["Exam unchanged. No wait, the left one is worse.", "Exam unchanged. Actually, no.", "Exam unchanged. Sorry, that is the wrong patient.", "Seen at an outside hospital last week. Exam unchanged.", "The optometrist says exam unchanged from last visit."])
def test_a_correction_or_somebody_elses_exam(said):
    """Whatever may still be offered, the words that speak against it stand beside it, and nothing of a named eye is offered after a correction."""
    got, all_ = offered(said)
    assert not got or all_["rest"] and not any(k.endswith("_os") for k in got), all_


def test_an_operation_since_then_and_a_corrected_visit():
    got, all_ = offered("Exam unchanged.", then(given=[{"code": "66984", "name": "Cataract surgery", "eye": "OD", "on": "2026-09-10"}]))
    assert "lens_od" not in got and "lens_os" in got and any(x["structure"] == "lens" and "Cataract surgery on 2026-09-10" in x["why"] and x["was"] == EXAM["lens_od"] for x in all_["out"])
    assert "lens_od" in offered("Exam unchanged.", then(given=[{"code": "66984", "name": "Cataract surgery", "eye": "OD", "on": "2025-01-10"}]))[0]
    got, all_ = offered("Exam unchanged.", then(amended=["The lens finding belongs to the left eye."]))
    assert not got and any("belongs to the left eye" in x for x in all_["rest"])


def test_words_that_speak_of_that_day():
    got, all_ = offered("Exam unchanged.", then({**EXAM, "macula_od": "new subretinal hemorrhage", "cornea_os": "abrasion healing", "optic_nerve_os": "0.5, unchanged"}))
    assert not {"macula_od", "cornea_os"} & got.keys() and {x["structure"] for x in all_["out"]} == {"macula", "cornea"} and got["optic_nerve_os"] == "0.5"


SAID = json.loads((pathlib.Path(__file__).parent / "unchanged_sentences.json").read_text())


@pytest.mark.parametrize("part", range(6))
def test_what_a_reviewer_dictated(part):
    """2,442 dictations of four reviewers, written to break this. [words, the fields that must not be offered, "all" of them | "ask": it is about the exam | "nothing": it is not]. The first version offered a wrong line
    with nothing beside it 254 times. A line that must not be offered may stand there only beside the words that speak against it (then no answer is highlighted)."""
    wrong, silent, needless = [], [], []
    for said, what in SAID[part::6]:
        text = f"Here for glaucoma check. {said} Assessment: primary open angle glaucoma both eyes, stable. Plan: continue same drops. Return in 4 months."
        r = scribe.structure(text, {})
        got = unchanged.lines(coverage.physician_words(text), r.findings, then())
        off = {f"{x['structure']}_{e}" for x in got["lines"] if x.get("since") for e in (("od", "os") if x["eye"] == "OU" else (x["eye"].lower(),))}
        if what == "nothing":
            needless += [said] * bool(off and not (got["rest"] or got["also"]))
        elif what == "ask":
            silent += [said] * (not off)
        elif off and (what == "all" or off & set(what.split())) and not got["rest"] and not got["also"] and not any("findings" in (i.field or "") or (i.field or "").endswith(("_od", "_os")) for i in scribe.review(r, text, {}) if i.field != unchanged.FIELD):
            wrong.append(said)
    assert not wrong, wrong
    assert len(silent) <= 7 and len(needless) <= 1, (silent, needless)         # these numbers may only fall


@pytest.mark.parametrize("said, eyes", [("Exam unchanged. Just the right eye.", "od"), ("Exam unchanged from last visit, left eye only.", "os")])
def test_a_word_afterwards_narrows_it(said, eyes):
    got, _ = offered(said)
    assert got and all(k.endswith(eyes) for k in got)


@pytest.mark.parametrize("said", ["Exam unchanged. Vision 20/25 both eyes, pressure 15 and 16.", "On latanoprost, no complaints. Exam unchanged from last visit.", "Exam unchanged. She uses her drops every day.", "No pain. Exam the same as last visit. Discussed the importance of drops."])
def test_ordinary_words_beside_it_are_no_doubt(said):
    got, all_ = offered(said)
    assert got and not all_["rest"] and not all_["also"], all_


@pytest.mark.parametrize("given, note, gone, kept", [
    ({"code": "66984", "name": "Cataract surgery", "eye": "OD", "on": "2026-09-10"}, "", "lens_od", "lens_os"), ({"code": "67228", "name": "PRP", "eye": "OS", "on": "2026-09-10"}, "", "periphery_os", "macula_os"),
    ({"code": None, "name": "Something new", "eye": "OD", "on": "2026-09-10"}, "", "macula_od", "macula_os"), ({"code": "67028", "name": "Intravitreal injection", "eye": "OD", "on": "2026-09-10"}, "", None, "macula_od"),
    ({"code": "66984", "name": "Cataract surgery", "eye": "OD", "on": "2025-01-10"}, "", None, "lens_od")])
def test_what_was_done_since_takes_its_structures_out(given, note, gone, kept):
    got, all_ = offered("Exam unchanged.", then(given=[given]))
    assert kept in got and (gone is None or gone not in got and any(x["structure"] == gone[:-3] for x in all_["out"])), all_


@pytest.mark.parametrize("words, may", [("subretinal fluid resolved with treatment", False), ("trace residual fluid", False), ("no fluid on today's OCT", False), ("new hemorrhage", False), ("few drusen", True), ("flat, no edema", True), ("mild epiretinal membrane", True)])
def test_words_about_that_day_only_are_not_copied(words, may):
    last = then({**EXAM, "macula_od": words})
    got, all_ = offered("Exam unchanged.", last)
    assert ("macula_od" in got) == may and (may or any(x["structure"] == "macula" and x["eye"] == "OD" and x["was"] == words for x in all_["out"])), all_


def test_a_newer_visit_without_an_exam_is_read_too():
    """Its assessment is the newest word about the eyes: the exam before it may not hold any more."""
    def newer(words):
        return unchanged.judge([{"id": "y", "on": "2026-10-05", "provider": "Dr. Lee", "findings": {"assessment_text": words}, "note": {}, "amended": []}, {"id": "x", "on": DAY, "provider": "Dr. Lee", "findings": EXAM, "note": {}, "amended": []}], [])
    got, all_ = offered("Exam unchanged from last visit.", newer("New choroidal neovascularization left eye."))
    assert got and any("New choroidal" in x and "2026-10-05" in x for x in all_["rest"]), all_
    got, all_ = offered("Exam unchanged from last visit.", newer("Doing well after cataract surgery right eye."))
    assert "lens_od" not in got and got["lens_os"] == "1+ nuclear sclerosis", all_
    planned = then(note={"findings": {"assessment_text": "Cataract right eye.", "plan_text": "Cataract surgery right eye next month. Return in 3 months."}})
    assert any("Cataract surgery right eye next month" in x for x in offered("Exam unchanged from last visit.", planned)[1]["also"])


@pytest.mark.parametrize("said, shut", [
    ("I only looked at the right eye. Exam unchanged.", "macula_os"), ("Exam unchanged from last visit. The left macula has a small bleed now.", "macula_os"),
])
def test_what_was_not_looked_at_or_is_new_is_not_offered(said, shut):
    got, _ = offered(said)
    assert got and shut not in got and shut.replace("_os", "_od") in got


@pytest.mark.parametrize("before, after", [
    ("She could not open the left eye for me.", ""), ("She asked not to have the drops.", ""), ("", " Plan: observe the new spot on the left retina."), ("", " Plan: her husband's eyes were fine."), ("Zorbax thing in the back.", ""),
])
def test_a_sentence_with_an_unknown_word_is_shown_wherever_it_is_said(before, after):
    """Nobody can list what speaks against "unchanged", so whatever is not known to be harmless stands beside the lines, before the words and in the plan too."""
    got, all_ = offered(f"{before} Exam unchanged from last visit.", end=" Assessment: primary open angle glaucoma both eyes, stable." + after)
    assert not got or all_["rest"] or all_["also"], all_


@pytest.mark.parametrize("words, may", [
    ("0.7 cup with inferior thinning", True), ("PCIOL with 2+ posterior capsular opacity", True), ("few drusen, no fluid", True), ("flat without edema", True), ("posterior vitreous detachment", True), ("no new vessels", True), ("lattice at 6 o\u2019clock", True), ("3 mm pearly lesion, lower lid", True),
    ("2 mm central epithelial erosion", False), ("trace subretinal fluid", False), ("1+ cell", False), ("bandage contact lens in place", False), ("flat as far as visible", False), ("two lashes epilated", False), ("pending culture", False), ("0.7, left 0.5", False), ("2+ injection", False),
])
def test_only_words_that_describe_an_eye_for_good_are_offered_again(words, may):
    """A reviewer's 108 phrases of one day: 91 were still offered by a list of bad words, so this is a list of good ones. The old words stand beside the reason."""
    got, all_ = offered("Exam unchanged from last visit.", then({**EXAM, "macula_od": words}))
    assert (got.get("macula_od") == words) is may and (may or any(x["structure"] == "macula" and x["was"] == words for x in all_["out"])), all_


def test_a_day_that_is_no_visit_of_this_chart_is_somebody_elses():
    """Two charts were joined by mistake, "unchanged" was signed, and the charts came apart again: those words were said of the other person."""
    got, all_ = offered("Exam unchanged.", then(note={"unchanged": {"macula_od": "2025-11-20"}}, days={DAY}))
    assert "macula_od" not in got and "macula_os" in got and any(x["structure"] == "macula" for x in all_["out"])


def test_a_fault_loses_nothing_and_offers_nothing(monkeypatch):
    monkeypatch.setattr(unchanged, "_today", lambda *_: 1 / 0)
    r = scribe.structure("Exam unchanged." + END, {})
    assert unchanged.lines("Exam unchanged.", r.findings, then()) == {"lines": [], "rest": [], "also": [], "out": [], "last": None}
    copied = type(r.findings)(**{**r.findings.model_dump(), "cornea_od": "clear"})
    assert unchanged.taken(r.findings, "Exam unchanged.", copied, then()) == {} and unchanged.doubtful(r.findings, "Exam unchanged.", copied, then())


def test_nothing_older_is_mixed_in():
    got, _ = offered("Exam unchanged.", then({"cornea_od": "clear"}, older=[{"id": "y", "on": "2025-08-03", "provider": "", "findings": EXAM, "note": {}, "amended": []}]))
    assert got == {"cornea_od": "clear"}


def test_a_field_that_holds_something_is_never_offered():
    got, _ = offered("Cornea clear both eyes. Lens 3+ nuclear sclerosis right eye. Rest of the exam unchanged.")
    assert not {"cornea_od", "cornea_os", "lens_od"} & got.keys() and "macula_od" in got


def test_the_day_is_the_one_when_it_was_described():
    last = then(note={"unchanged": {"macula_os": "2025-11-20"}}, days={"2025-11-20", DAY})
    assert last.fields["macula_os"]["since"] == "2025-11-20" and last.fields["macula_od"]["since"] == DAY


def test_long_and_odd_input_is_quick():
    for text in ("exam unchanged except " * 1900, "the same as " * 3400, "no new " * 5700, "exam, unchanged, " * 2400, "unchanged from last visit. " * 1500, "same" * 10000, "since the last " * 2700, "stable, right eye, " * 2100):
        t = time.perf_counter()
        last, model = then(), scribe.Exam()
        unchanged.questions(text, model, last)
        unchanged.lines(text, model, last)
        assert time.perf_counter() - t < 2, text[:40]


# ---------- the code of the problem list ----------

POAG = [{"code": "H40.1132", "description": "Primary open-angle glaucoma, bilateral, moderate stage", "eye": "OU"}]


@pytest.mark.parametrize("words, problems, first, listed", [
    ("primary open angle glaucoma both eyes, stable", POAG, "H40.1132", True), ("primary open angle glaucoma left eye", POAG, "H40.1122", True), ("primary open angle glaucoma both eyes, severe stage", POAG, "H40.1133", False),
    ("primary open angle glaucoma both eyes", [], "H40.1130", False), ("dry eye both eyes", POAG, "H04.123", False)])
def test_the_known_stage_comes_first(words, problems, first, listed):
    r = diagnosis_search.diagnosis_codes(diagnosis_search.Ask(assessment=words, problems=problems))
    assert r["codes"][0].code == first and (first in r["on_list"]) == listed, r


@pytest.mark.parametrize("words, code, eye", [
    ("glaucoma right eye from uveitis", "H40.1112", "OD"), ("type 2 diabetes with diabetic retinopathy, no macular edema, both eyes", "E11.3313", "OU"), ("diabetic retinopathy with neovascularization of the disc right eye", "E11.3291", "OD"),
    ("macular degeneration right eye, dry again", "H35.3212", "OD"), ("wet macular degeneration right eye with subretinal fluid", "H35.3212", "OD"), ("primary open angle glaucoma both eyes with field progression", "H40.1132", "OU"), ("pseudoexfoliation glaucoma right eye", "H40.1112", "OD")])
def test_a_known_stage_that_todays_words_do_not_keep_is_not_put_first(words, code, eye):
    r = diagnosis_search.diagnosis_codes(diagnosis_search.Ask(assessment=words, problems=[{"code": code, "description": "", "eye": eye}]))
    assert not r["on_list"] and (not r["codes"] or r["codes"][0].code != code), r


# ---------- through the server ----------

def last_time(env, h, findings=EXAM, day=DAY, pid=None, status="signed", unchanged_=None):  # noqa: F811
    eid, pid, _, _ = new_visit(env["client"], h, pid=pid)
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("INSERT INTO clinical_findings (encounter_id, clinic_id) SELECT encounter_id, clinic_id FROM encounters WHERE encounter_id = %s ON CONFLICT DO NOTHING", (eid,))
        conn.execute(f"UPDATE clinical_findings SET {', '.join(f'{k} = %s' for k in unchanged.FIELDS)} WHERE encounter_id = %s", (*(findings.get(k) for k in unchanged.FIELDS), eid))
        if status == "signed":
            conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content) SELECT clinic_id, encounter_id, 90, 'signed', '', %s FROM encounters WHERE encounter_id = %s",
                         (json.dumps({"unchanged": unchanged_ or {}}), eid))
            conn.execute("UPDATE encounters SET date_of_service = %s, status = 'signed', signed_at = now(), signed_by = provider_id WHERE encounter_id = %s", (day, eid))
        else:
            conn.execute("UPDATE encounters SET date_of_service = %s WHERE encounter_id = %s", (day, eid))
    return pid, eid


def saved(body, at):
    return {"expected_revision": at, "source_draft_version": body["draft_version"], "content": {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "review_decisions": [], "request_id": str(uuid.uuid4())}


def comes_back(env, h, pid, said="Exam unchanged from last visit."):  # noqa: F811
    """(encounter, body to sign, the question or None) of a new visit."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, pid=pid, text=said + END)
    body["billing"] = {**body["billing"], "icd10_codes": POAG}
    r = c.put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(body, 0))
    assert r.status_code == 200, r.text
    return eid, body, next((i for i in r.json()["review"]["items"] if i["field"] == unchanged.FIELD), None)


def pressed(body, item):
    f = dict(body["findings"])
    for x in item["lines"]:
        for e in ("od", "os") if x["eye"] == "OU" else (x["eye"].lower(),):
            f[f"{x['structure']}_{e}"] = f.get(f"{x['structure']}_{e}") or x["words"]
    return {**body, "findings": f}


def signed(env, h, eid, body):  # noqa: F811
    r = env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(body, 1))
    assert r.status_code == 200, r.text
    body = {**body, "working_revision": 2}
    r = sign(env["client"], h, eid, body)
    if r.status_code == 422 and "review" in r.json()["detail"]:
        r = sign(env["client"], h, eid, {**body, "acknowledgements": confirm_items(r.json()["detail"]["review"]["items"])})
    assert r.status_code == 200, r.text
    return env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()


def test_one_press_the_origin_and_the_next_visit(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    eid, body, item = comes_back(env, h, pid)
    assert item and item["blocking"] and not any(body["findings"].get(k) for k in EXAM), "nothing is filed by itself"
    r = sign(env["client"], h, eid, {**body, "working_revision": 1})
    assert r.status_code == 422 and any(i["field"] == unchanged.FIELD for i in r.json()["detail"]["review"]["items"])
    mine = pressed(body, item)
    mine["findings"]["macula_os"] = "few hard drusen"                        # the physician changed this one
    v = signed(env, h, eid, mine)
    note = [n for n in v["notes"] if n["kind"] == "signed"][-1]["content"]
    assert note["unchanged"]["lens_od"] == DAY and "macula_os" not in note["unchanged"] and note["provenance"]["lens_od"] == {"source": "last exam", "since": DAY}
    # at the visit after that, the same words still say when they were really described
    eid, body, item = comes_back(env, h, pid)
    line = {(x["structure"], x["eye"]): x["since"] for x in item["lines"]}
    today = v["date_of_service"]
    assert line["lens", "OD"] == DAY and line["macula", "OS"] == today
    c = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["last_exam"]
    assert c["findings"]["lens_od"] == EXAM["lens_od"] and c["since"]["lens_od"] == DAY and "macula_os" not in c["since"]


def test_words_typed_by_hand_without_the_words_have_no_origin(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    eid, body, item = comes_back(env, h, pid, "Cornea clear both eyes.")
    assert item is None
    body["findings"]["lens_od"] = EXAM["lens_od"]
    v = signed(env, h, eid, body)
    assert not [n for n in v["notes"] if n["kind"] == "signed"][-1]["content"]["unchanged"]


def test_leaving_it_out_is_an_answer(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    eid, body, item = comes_back(env, h, pid)
    v = signed(env, h, eid, {**body, "acknowledgements": confirm_items([item])})
    assert not v["findings"]["lens_od"]


def test_another_patient_an_open_and_a_cancelled_visit_are_never_the_last_exam(env, h):  # noqa: F811
    last_time(env, h)                                                               # somebody else's
    pid, _ = last_time(env, h, status="open")
    eid, _, item = comes_back(env, h, pid)
    assert item and not item["lines"] and item["last"] is None
    pid, old = last_time(env, h, status="open")
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("UPDATE encounters SET status = 'cancelled', cancelled_at = now(), cancelled_by = provider_id, cancel_reason = 'opened by mistake' WHERE encounter_id = %s", (old,))
    eid, _, item = comes_back(env, h, pid)
    assert not item["lines"] and item["last"] is None and env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["last_exam"] is None


def test_a_chart_two_people_shared_offers_nothing(env, h):  # noqa: F811
    from app import join_charts
    pid, _ = last_time(env, h)
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, detail, eye, role) SELECT clinic_id, patient_id, 'clinical', %s, 'go through the lists', 'NA', 'technician' FROM patients WHERE patient_id = %s", (join_charts.MIXED, pid))
    assert not comes_back(env, h, pid)[2]["lines"]


def test_a_later_visit_is_not_the_last_exam_of_an_earlier_one(env, h):  # noqa: F811
    pid, _ = last_time(env, h, day="2026-08-03")
    last_time(env, h, {**EXAM, "lens_od": "3+ nuclear sclerosis"}, day="2099-01-01", pid=pid)
    item = comes_back(env, h, pid)[2]
    assert any(x["words"] == EXAM["lens_od"] for x in item["lines"]) and item["last"]["on"] == "2026-08-03"


def test_every_look_at_the_last_exam_is_logged_and_only_after_the_words(env, h):  # noqa: F811
    pid, old = last_time(env, h)
    q = "SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s"
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        n = conn.execute(q, (old,)).fetchone()[0]
        comes_back(env, h, pid, "Cornea clear both eyes.")
        assert conn.execute(q, (old,)).fetchone()[0] == n
        comes_back(env, h, pid)
        assert conn.execute(q, (old,)).fetchone()[0] > n


def items(r):
    return {i["field"]: i for i in r.json()["review"]["items"]}


def test_the_rest_filed_the_question_about_what_may_not_be_copied_stays(env, h):  # noqa: F811
    pid, _ = last_time(env, h, {**EXAM, "macula_od": "new subretinal hemorrhage"})
    eid, body, item = comes_back(env, h, pid)
    mine = pressed(body, item)
    assert not mine["findings"]["macula_od"]
    r = env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(mine, 1))
    q = items(r)[unchanged.FIELD]
    assert q["blocking"] and not q["lines"] and [(x["structure"], x["was"]) for x in q["out"]] == [("macula", "new subretinal hemorrhage")]
    mine["findings"]["macula_od"] = "hemorrhage smaller"
    r = env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(mine, 2))
    assert unchanged.FIELD not in items(r)


def test_an_operation_written_down_after_the_press_asks_again(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    eid, body, item = comes_back(env, h, pid)
    mine = pressed(body, item)
    r = env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(mine, 1))
    assert unchanged.DOUBT not in items(r) and unchanged.FIELD not in items(r)
    t = env["client"].post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Cataract surgery", "eye": "OD", "done_on": "2026-09-10", "note": "elsewhere"})
    assert t.status_code == 201, t.text
    r = env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(mine, 2))
    q = items(r)[unchanged.DOUBT]
    assert q["blocking"] and "lens, right eye: 2+ nuclear sclerosis" in q["message"] and "left eye" not in q["message"], q
    r = sign(env["client"], h, eid, {**mine, "working_revision": 3})
    assert r.status_code == 422 and any(i["field"] == unchanged.DOUBT for i in r.json()["detail"]["review"]["items"])


def test_saving_again_does_not_fill_the_log(env, h):  # noqa: F811
    pid, old = last_time(env, h)
    q = "SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s AND detail->>'route' LIKE '%%physician-draft%%'"
    eid, body, _ = comes_back(env, h, pid)
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        n = conn.execute(q, (old,)).fetchone()[0]
        for at in range(1, 5):
            assert env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(body, at)).status_code == 200
        assert n >= 1 and conn.execute(q, (old,)).fetchone()[0] == n


def test_words_of_a_visit_this_chart_does_not_have(env, h):  # noqa: F811
    pid, _ = last_time(env, h, unchanged_={"lens_od": "2025-01-07", "lens_os": "2025-01-07"})
    item = comes_back(env, h, pid)[2]
    assert not any(x["structure"] == "lens" for x in item["lines"]) and any(x["structure"] == "cornea" for x in item["lines"])


def test_a_correction_of_the_visit_the_words_come_from_is_shown(env, h):  # noqa: F811
    pid, first = last_time(env, h, day="2026-02-03")
    last_time(env, h, pid=pid, unchanged_={k: "2026-02-03" for k in EXAM})
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content) SELECT clinic_id, encounter_id, 91, 'amendment', '', %s FROM encounters WHERE encounter_id = %s", (json.dumps({"text": "The eyes were mixed up."}), first))
    eid, _, item = comes_back(env, h, pid)
    assert not item["lines"] and any("2026-02-03" in x and "mixed up" in x for x in item["rest"])
    assert env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["last_exam"]["amended"] == ["Visit of 2026-02-03: The eyes were mixed up."]


def test_added_to_a_finished_note_it_is_asked_about_once(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    c = env["client"]
    eid, _, _, body = new_visit(c, h, pid=pid, text="Here for glaucoma check." + END)
    assert c.put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(body, 0)).status_code == 200
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": "Here for glaucoma check." + END + "\nExam unchanged from last visit.", "draft_version": body["draft_version"], "working_revision": 1})
    assert r.status_code == 200, r.text
    about = [i for i in r.json()["review"]["items"] if "unchanged" in i["message"].lower()]
    assert [i["field"] for i in about] == [unchanged.FIELD] and about[0]["lines"], about


@pytest.mark.parametrize("later", ["The view was poor on the left.", "I did not dilate her today.", "There is a small bleed in the left macula.", "She could not keep the left eye open."])
def test_a_doubt_said_after_the_press_is_asked_about(env, h, later):  # noqa: F811
    """The lines stand in the note, then the physician adds a word about them: it must not pass in silence."""
    pid, _ = last_time(env, h)
    c = env["client"]
    eid, body, item = comes_back(env, h, pid)
    body = pressed(body, item)
    r = c.put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(body, 1))
    assert r.status_code == 200 and not [i for i in r.json()["review"]["items"] if i["field"] == unchanged.FIELD], r.text
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": "Exam unchanged from last visit." + END + "\n" + later, "draft_version": body["draft_version"], "working_revision": 2})
    assert r.status_code == 200, r.text
    items = [i["message"] for i in r.json()["review"]["items"] if i["blocking"]]
    assert any(later.rstrip(".") in m for m in items), items


def test_the_38_patients_of_the_clinic_day_come_back_unchanged():
    """Each invented patient of whole_visits.json returns months later. Every line is that eye's own old words, everything else says why not, and most of the exam is one press."""
    held = offers = beside = 0
    for v in json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text(encoding="utf-8")):
        old = {f: str(x[0] if isinstance(x, list) else x).removesuffix(", unchanged") for k, x in v["exam"].items() for f in ([k] if k.endswith(("_od", "_os")) else [f"{k}_od", f"{k}_os"]) if f in unchanged.FIELDS}
        last = then(old, note={"findings": {"assessment_text": v["a"], "plan_text": ""}})
        if not last:
            continue
        got, all_ = offered("Here for follow up, no complaints. Exam unchanged from last visit.", last, end=f" Assessment: {v['a']} Plan: {v['p']}")
        assert got.items() <= old.items(), (v["name"], got)
        why = {f"{x['structure']}_{e}" for x in all_["out"] for e in (("od", "os") if x["eye"] == "OU" else (x["eye"].lower(),))}
        assert old.keys() == got.keys() | why, (v["name"], old.keys() - got.keys() - why)
        held, offers, beside = held + len(old), offers + len(got), beside + bool(all_["rest"])
    assert held > 200 and offers >= 185 and beside <= 7, (held, offers, beside)


def test_the_closed_line_and_the_question_name_the_same_corrections(env, h):  # noqa: F811
    """The last exam of the visit page and app/exam_beside.py: an answer to the biller is no correction of the exam, a newer visit without an exam may hold one."""
    pid, first = last_time(env, h)
    later = last_time(env, h, {}, pid=pid, day="2026-12-01")[1]
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        for n, (e, c) in enumerate(((first, {"text": "Yes, that is right.", "billing_codes": ["92014"]}), (first, {"text": "Lens was 1+."}), (later, {"text": "The macula was dry."}))):
            conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content) SELECT clinic_id, encounter_id, %s, 'amendment', '', %s FROM encounters WHERE encounter_id = %s", (91 + n, json.dumps(c), e))
    eid = comes_back(env, h, pid)[0]
    exam = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["last_exam"]
    assert exam["encounter_id"] == str(first) and exam["amended"] == ["Lens was 1+.", "Visit of 2026-12-01: The macula was dry."]
