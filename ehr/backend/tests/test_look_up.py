"""A question in the doctor's own words (app/look_up.py): the entries of this patient's record that hold its words, each with its day and its place, whole boxes, corrections beside them; never a
conclusion, and what no entry holds is said of the words only."""
import datetime as dt
import uuid

import pytest

from app import look_up
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

D, T = dt.date, lambda *a: dt.datetime(*a, 15, tzinfo=dt.timezone.utc)      # noqa: E731
TODAY = D(2026, 12, 25)
V1, V2, V3, V4 = (uuid.UUID(int=n) for n in (1, 2, 3, 4))


def note(v, f, kind="signed", version=1, at=T(2025, 1, 1), **k):
    return {"encounter_id": v, "version": version, "kind": kind, "created_at": at, "content": f if kind == "amendment" else {"findings": f, **k}}


def med(name, sig="", eye="OU", status="active", since=T(2026, 3, 10), off=None, why=None, visit=None, off_visit=None, mistake=False, by=None):
    return {"med_id": name, "name": name, "eye": eye, "sig": sig, "status": status, "recorded_at": since, "stopped_at": off, "stopped_reason": why, "stopped_encounter": off_visit, "encounter_id": visit, "replaced_by": by, "mistake": mistake}


def scan(kind, eye, at, read=None, **k):
    return {"kind": kind, "eye": eye, "study_local": None, "study_at": at, "created_at": at, "encounter_id": None, "interpretation": read, "read_outdated_at": None, "description": None, "no_images_left": False, **k}


CHART = {
    "encounters": [dict(encounter_id=V1, date_of_service=D(2025, 9, 10), status="billed", chief_complaint="glaucoma follow-up"), dict(encounter_id=V2, date_of_service=D(2026, 3, 10), status="signed", chief_complaint="burning with drops"),
                   dict(encounter_id=V3, date_of_service=D(2026, 9, 12), status="signed", chief_complaint="flashes right eye"), dict(encounter_id=V4, date_of_service=D(2026, 11, 2), status="in-progress", chief_complaint="itching")],
    "notes": [note(V1, {"iop_od": "21", "iop_os": "20", "assessment_text": "Mild POAG both eyes", "plan_text": "Start timolol both eyes twice a day. HVF next visit."}, follow_up="3 months",
                   billing={"diagnostics": [{"code": "92083", "description": "Visual field, extended"}], "icd10_codes": [{"code": "H40.1131", "description": "Primary open-angle glaucoma, bilateral, mild stage", "eye": "OU"}]}),
              note(V2, {"iop_od": "17", "iop_os": "16", "conjunctiva_od": "2+ injection", "assessment_text": "Mild POAG. Timolol burns.", "plan_text": "Stop timolol. Start latanoprost at bedtime. Drives at night, glare discussed."}),
              note(V3, {"iop_od": "16", "iop_os": "15", "periphery_od": "small round hole at 10 o'clock, no fluid", "periphery_os": "flat, no breaks", "assessment_text": "PVD with atrophic hole right eye", "plan_text": "SLT discussed, prefers drops. Refer to Dr. Kim, retina."}),
              note(V3, {"text": "The hole is in the LEFT eye."}, "amendment", 2, T(2026, 9, 13))],
    "medications": [med("timolol 0.5%", "twice a day", status="stopped", since=T(2025, 9, 10), off=T(2026, 3, 10), why="burning", visit=V1, off_visit=V2), med("latanoprost 0.005%", "at bedtime", visit=V2),
                    med("Eliquis 5 mg", "twice daily", "NA", since=T(2024, 3, 10)), med("ketorolac 0.5%", status="stopped", off=T(2026, 4, 1), mistake=True)],
    "problems": [dict(problem_id=1, code="E11.9", description="Type 2 diabetes mellitus without complications", eye="NA", status="active", recorded_at=T(2024, 1, 1), encounter_id=None), dict(problem_id=2, code=None, description="asthma", eye="NA", status="mistake", recorded_at=T(2024, 1, 1), encounter_id=None)],
    "allergies": [dict(substance="penicillin", reaction="rash", severity="moderate", recorded_at=T(2024, 1, 1))],
    "treatments": [dict(name="Intravitreal injection", drug="aflibercept 2 mg (Eylea)", note=None, done_on=D(2026, m, 5), eye=e, removed_at=r) for m, e, r in ((5, "OD", None), (6, "OD", None), (7, "OS", None), (8, "OS", T(2026, 8, 6)))],
    "imaging": [scan("oct_nerve", "OU", T(2026, 3, 10), "RNFL thin inferiorly OS"), scan("oct_macula", "OD", T(2026, 9, 12)), scan("fundus_photo", "OD", T(2026, 1, 1), no_images_left=True)],
    "calls": [dict(said="right eye itchy since new drop", answers=[dict(answer="line", words="cold compresses")], taken_at=T(2026, 4, 1), appointment_id=None), dict(said="wrong chart: severe headache", answers=[dict(answer="mistake", words=None)], taken_at=T(2026, 4, 2), appointment_id=None)],
    "tasks": [dict(kind="referral", status="done", title="Refer to retina, Dr. Kim", resolution="report is back: treated with laser", done_at=T(2026, 10, 1), eye="OD"), dict(kind="clinical", status="open", title="Call the biller", resolution=None, done_at=None)],
    "appointments": [dict(starts_at=T(2027, 1, 20), status="scheduled", reason="pressure check"), dict(starts_at=T(2026, 12, 1), status="no-show", reason="glaucoma follow-up"), dict(starts_at=T(2026, 12, 2), status="cancelled", reason="cancelled one")],
    "recalls": [dict(due_on=D(2027, 6, 1), reason="yearly dilated exam", status="due"), dict(due_on=D(2025, 6, 1), reason="old one", status="done")]}


def ask(q, chart=CHART):
    return look_up.search(q, chart, TODAY)


def first(q):
    return ask(q)["chart"][0]


def days(r):
    return [v["on"] for v in r["visits"]]


@pytest.mark.parametrize("q", ["Why did she stop timolol?", "why was the timelol stopped", "Reason timolol was discontinued?", "when did he come off Timoptic", "is the patient still on timolol", "what happened with the timolol", "Tell me about timolol", "timolol"])
def test_a_drug_by_any_name(q):
    r = ask(q)
    assert r["chart"][0]["text"] == "timolol 0.5%, twice a day. On the list since Sep 10, 2025. Stopped on Mar 10, 2026: burning"
    assert days(r) == ["2026-03-10", "2025-09-10"] and not r["missing"]
    assert r["visits"][0]["lines"][-1]["text"].endswith("glare discussed.")      # the whole plan


def test_a_misheard_word_is_read_and_said():
    assert ask("why was the timelol stopped")["read_as"] == [{"said": "timelol", "as": "timolol"}] and ask("pvd or fashes")["read_as"] == [{"said": "fashes", "as": "flashes"}]
    assert ask("timolol")["read_as"] == []


@pytest.mark.parametrize("q, title, text", [
    ("Is she on a blood thinner?", "Medication list", "Eliquis"), ("any anticoagulants", "Medication list", "Eliquis"), ("does she have diabetes", "Problem list", "Type 2 diabetes"), ("is he diabetic?", "Problem list", "Type 2 diabetes"), ("any reaction to penicillin", "Allergy", "penicillin: rash"),
    ("what is she allergic to", "Allergy", "penicillin"), ("When is her next appointment?", "Booked visit", "Jan 20, 2027"), ("did she miss an appointment", "Missed appointment", "Dec 1, 2026"), ("no-shows?", "Missed appointment", "Dec 1, 2026"), ("last OCT of the macula", "OCT of the macula, right eye", "Not read yet"),
    ("nerve fiber layer", "OCT of the optic nerve", "RNFL thin"), ("what did the retina doctor say", "Referral", "treated with laser"), ("did she call about itching", "Phone call", "cold compresses"), ("Eylea left eye", "Treatment, left eye", "aflibercept"), ("yearly dilated exam", "Return visit, not booked", "due Jun 1, 2027")])
def test_the_lists_of_the_chart(q, title, text):
    e = first(q)
    assert e["title"].startswith(title) and text in e["text"], e


def test_the_other_eye_comes_last_and_is_named():
    r = ask("Eylea left eye")
    assert [(e["on"], e["other"]) for e in r["chart"]] == [("2026-07-05", False), ("2026-06-05", True), ("2026-05-05", True)]
    r = ask("what was seen in the periphery left eye")
    assert [e["title"] for e in r["visits"][0]["lines"]] == ["Periphery, left eye", "Periphery, right eye"] and r["visits"][0]["lines"][1]["other"]


def test_a_corrected_note_never_stands_without_its_correction():
    for q in ("retinal hole", "retinal tear", "flashes", "PVD", "Dr. Kim", "laser", "pressure in september 2026", "what happened in 2026"):
        v = [v for v in ask(q)["visits"] if v["on"] == "2026-09-12"]
        assert v and [c["text"] for c in v[0]["corrections"]] == ["The hole is in the LEFT eye."], q


def test_how_many_counts_treatments_only():
    assert ask("how many injections has she had")["count"] == "3 on the list of treatments: right eye 2, left eye 1. The first on May 5, 2026, the last on Jul 5, 2026."
    assert ask("how many visual fields")["count"] is None and ask("injections")["count"] is None


def test_redness_is_no_injection():
    assert "2026-03-10" not in days(ask("injection")) and days(ask("redness")) == ["2026-03-10"]


def test_two_things_stand_together():
    r = ask("pressure on timolol")
    assert days(r) == ["2026-03-10", "2025-09-10"] and {"Eye pressure, right eye", "Plan"} <= {e["title"] for e in r["visits"][0]["lines"]} and not r["chart"]
    r = ask("diabetes and flashes")      # in no entry, in no visit together
    assert r["apart"] and r["chart"][0]["title"] == "Problem list" and days(r) == ["2026-09-12"]


def test_what_no_entry_holds_is_named():
    r = ask("does he smoke")
    assert r["missing"] == ["smoke"] and not r["chart"] and not r["visits"] and "none" not in str(r).lower().replace(": none", "")
    r = ask("timolol and keratoconus")
    assert r["missing"] == ["keratoconus"] and r["chart"][0]["text"].startswith("timolol")
    assert ask("what do you think?")["looked_for"] == [] and ask("???")["looked_for"] == []


def test_years():
    r = ask("pressure in 2025")
    assert days(r) == ["2025-09-10"] and r["period"] == ["2025-01-01", "2025-12-31"]
    assert days(ask("pressure since march 2026")) == ["2026-09-12", "2026-03-10"] and days(ask("pressure before 2026")) == ["2025-09-10"] and days(ask("pressure last year")) == ["2025-09-10"]
    assert ask("timolol in 2024")["chart"] == [] and first("what drops in 2026, timolol?")["text"].startswith("timolol")
    r = ask("what happened in 2024")
    assert {e["title"] for e in r["chart"]} == {"Medication list", "Problem list", "Allergy"} and all(e["on"].startswith("2024") for e in r["chart"])


@pytest.mark.parametrize("q, since, until", [
    ("pressure in March", "2026-03-01", "2026-03-31"), ("what happened last december", "2026-12-01", "2026-12-31"), ("pressure since May", "2026-05-01", None), ("last month", "2026-11-01", "2026-12-25"), ("pressure in the last 6 months", "2026-06-25", "2026-12-25"),
    ("over the past two years, pressure", "2024-12-25", "2026-12-25"), ("pressure 9 months ago", "2025-11-09", "2026-08-10"), ("what did we do a year ago", "2025-06-25", "2026-06-25"), ("since three weeks ago", "2026-12-04", None), ("last week", "2026-12-11", "2026-12-25")])
def test_a_stretch_of_time_is_said_with_its_days(q, since, until):
    assert ask(q)["period"] == [since, until]


def test_may_and_other_words_are_no_month():
    for q in ("she may have timolol", "march of the disease", "timolol may burn"):
        assert ask(q)["period"] is None, q


def test_a_whole_list_can_be_asked_for():
    for q in ("what drops is she taking", "what is she on", "medication list", "is he taking his meds?"):
        r = ask(q)
        assert [e["title"].split(",")[0] for e in r["chart"]] == ["Medication list"] * len(r["chart"]) and [e["title"] for e in r["chart"]] == sorted((e["title"] for e in r["chart"]), key=lambda t: "not taken" in t) and len(r["chart"]) >= 3 and not r["visits"], q
    assert {x["title"] for v in ask("what did we do last time")["visits"] for x in v["lines"]} == {"Assessment", "Plan"} and ask("what did we do last time")["visits"][0]["corrections"]
    assert all(e["title"].startswith("Treatment") for e in ask("what treatments did she have")["chart"])


def test_what_is_not_searched():
    for q in ("ketorolac", "asthma", "headache", "itching", "biller", "cancelled", "fundus photo", "old one"):      # a mistake, a call on the wrong chart, an unsigned visit, staff work, no pictures left
        r = ask(q)
        assert not [e for e in r["chart"] if not e["text"].startswith("right eye itchy")] and not r["visits"], (q, r)
    assert ask("timolol")["searched"] == {"visits": 3, "since": "2025-09-10", "unsigned": ["2026-11-02"]}
    assert "Aug 5" not in str(ask("eylea"))      # a treatment taken off as wrong


def test_marks_stand_on_the_words():
    for q in ("timolol", "side effects of the drops", "pressure and glaucoma", "laser", "retina", "blood thinner"):
        r = ask(q)
        for e in [*r["chart"], *(x for v in r["visits"] for x in (*v["lines"], *v["corrections"]))]:
            assert all(0 <= a < b <= len(e["text"]) for a, b in e["marks"]) and e["marks"] == sorted(e["marks"]), e
    e = first("timolol")
    assert [e["text"][a:b] for a, b in e["marks"]] == ["timolol"]


def test_any_question_is_answered():
    """Nothing a person can type may fail, and an empty chart has no entry."""
    empty = {k: [] for k in CHART}
    for q in ("(", "[a-z", "a" * 300, "\\", "OD OS OU", "20/40", "0.5%", "in 0000", "in 1999", "since may 2026", "don't they?", "Ω≈ç", "12345", "what's up?", ".", "   ", "right eye", "last year last year", "how many"):
        for chart in (CHART, empty):
            r = ask(q, chart)
            assert set(r) >= {"chart", "visits", "missing", "searched"}
    assert ask("timolol", empty)["searched"] == {"visits": 0, "since": None, "unsigned": []}


# ---------- the route ----------

def test_the_route_reads_this_patient_only_and_keeps_no_question(env, h):  # noqa: F811
    c = env["client"]
    old, pid, _, body = new_visit(c, h, text="Cornea OD clear. Assessment: dry eye both eyes. Plan: brimonidine makes the mouth dry, observe without drops, return in 4 months.")
    body["billing"]["icd10_codes"] = [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}]
    assert (r := sign(c, h, old, body)).status_code == 200, r.text
    c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": "zolpidem 5 mg", "eye": "NA", "sig": "at bedtime"})
    eid = new_visit(c, h, pid=pid)[0]
    other = new_visit(c, h)[0]
    look = lambda e, q, who="provider": c.post(f"/encounters/{e}/look-up", headers=h[who], json={"question": q})      # noqa: E731
    r = look(eid, "zolpidem?")
    assert r.status_code == 200 and r.json()["chart"][0]["text"].startswith("zolpidem 5 mg, at bedtime. On the list since")
    r = look(eid, "why no brimonidine?").json()
    assert [v["encounter_id"] for v in r["visits"]] == [old] and r["visits"][0]["lines"][0]["text"].startswith("brimonidine makes the mouth dry"), r
    assert look(other, "zolpidem?").json()["chart"] == []
    reads = owner_rows(env, "SELECT table_name, detail::text AS d FROM audit_logs WHERE action = 'READ' AND detail->>'route' = '/encounters/{encounter_id}/look-up'")
    assert {"encounters", "notes", "medications"} <= {x["table_name"] for x in reads} and not any("zolpidem" in x["d"] for x in reads)
    n = len(reads)
    look(eid, "timolol?")
    assert len(owner_rows(env, "SELECT 1 AS x FROM audit_logs WHERE action = 'READ' AND detail->>'route' = '/encounters/{encounter_id}/look-up'")) == n      # the same rows, looked through once more
    assert look(eid, "zolpidem?", "technician").status_code == 403 and look(uuid.uuid4(), "x").status_code == 404
    assert look(eid, "").status_code == 422 and look(eid, "x" * 301).status_code == 422
