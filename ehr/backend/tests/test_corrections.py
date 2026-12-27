"""One correction of the finished note is one row, before and after (app/corrections.py), and a sentence that cancels something never adds it. First the sentences
alone, then the routes on a real PostgreSQL. The dangerous side is a row for something nobody meant: the wrong drug, eye or order. Synthetic patients only."""
import pytest

from app import main, scribe, scribe_review as sr  # noqa: F401   (main first: it imports the rest in the right order)
from app import corrections as co, physician_drafts as pd
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_drafts import content, save, url

# the dictation of the audit (2026-12-26): ten corrections said after its note changed nothing
WORDS = ("Cornea clear both eyes. Optic nerve right eye 0.7. Optic nerve left eye 0.6. Macula flat both eyes. Assessment: primary open angle glaucoma both eyes, mild, stable. "
         "Plan: start timolol twice a day both eyes. Order OCT optic nerve both eyes. Order visual field both eyes. Return in 4 months.")
PLAN = "start timolol twice a day both eyes. Order OCT optic nerve both eyes. Order visual field both eyes. Return in 4 months"
OCT, VF = {"kind": "imaging", "title": "OCT optic nerve both eyes", "eye": "OU"}, {"kind": "imaging", "title": "Visual field both eyes", "eye": "OU"}
TIMOLOL = {"name": "timolol", "eye": "OU", "sig": "twice a day"}
VISIT = {"code": "92012", "description": "x", "modifiers": []}


def note(findings=None, codes=(), **k):
    base = dict(orders=[OCT, VF], medications=[TIMOLOL], follow_up="Return in 4 months", billing={"visit_code": VISIT, "procedures": [], "diagnostics": [], "ncci_flags": [],
                "icd10_codes": [{"code": c, "description": d, "eye": e} for c, d, e in codes]})
    f = {"macula_od": "flat", "macula_os": "flat", "optic_nerve_od": "0.7", "optic_nerve_os": "0.6", "assessment_text": "primary open angle glaucoma both eyes, mild, stable", "plan_text": PLAN}
    return pd.DraftContent(findings={**f, **(findings or {})}, **{**base, **k})


def rows(words, n=None, active=()):
    return [r for f in co.look(co.Look(words=words, note=n or note()), active)["found"] for r in f["rows"]]


def only(words, n=None, active=()):
    out = rows(words, n, active)
    assert len(out) == 1, (words, out)
    return out[0]


@pytest.mark.parametrize("words, was, now, plan", [
    ("Return in 3 months instead.", "Return in 4 months", "Return in 3 months", ("Return in 4 months", "Return in 3 months")),
    ("Change the follow-up to 3 months.", "Return in 4 months", "Return in 3 months", ("Return in 4 months", "Return in 3 months")),
    ("The right optic nerve is 0.6, not 0.7.", "0.7", "0.6", None),
    ("Take out the timolol.", "timolol, both eyes: twice a day", None, ("start timolol twice a day both eyes", None)),
    ("No visual field, just the OCT.", "Visual field both eyes", None, ("Order visual field both eyes", None)),
    ("The timolol is for the left eye only.", "timolol, both eyes: twice a day", "timolol, left eye: twice a day", ("start timolol twice a day both eyes", "start timolol twice a day left eye")),
    ("Make it moderate, not mild.", "primary open angle glaucoma both eyes, mild, stable", "primary open angle glaucoma both eyes, moderate, stable", None),
    ("Macula left eye has drusen, sorry.", "flat", "drusen", None),
    ("Cancel the OCT.", "OCT optic nerve both eyes", None, ("Order OCT optic nerve both eyes", None)),
    ("Timolol once a day, not twice.", "timolol, both eyes: twice a day", "timolol, both eyes: once a day", ("start timolol twice a day both eyes", "start timolol once a day both eyes")),
])
def test_the_ten_corrections_of_the_audit(words, was, now, plan):
    r = only(words)
    assert (r["was"], r["now"]) == (was, now) and ((r["plan"]["was"], r["plan"]["now"]) if r["plan"] else None) == plan
    # the press changes exactly that: everything else in the note is what it was
    before, after = note().model_dump(), {**note().model_dump(), **{k: v for k, v in r["set"].items() if k != "findings"}}
    fields = r["set"].get("findings", {})
    assert set(fields) <= {"plan_text", "optic_nerve_od", "macula_os", "assessment_text"} and (("plan_text" in fields) == bool(plan))
    if plan:
        assert fields["plan_text"].count(".") <= PLAN.count(".") and (plan[0] not in fields["plan_text"]) and all(s in fields["plan_text"] for s in PLAN.split(". ") if s != plan[0])
    for k in ("orders", "medications"):
        kept = [x for x in before[k] if was not in (x.get("title"), co._of_med(pd.DraftContent(**before).medications[0]) if k == "medications" else None)]
        assert all(any(y == x for y in after[k]) for x in kept)


@pytest.mark.parametrize("words", [
    # an instruction for a drug the patient takes, not a correction of the note
    "Stop timolol.", "Hold the timolol.", "Discontinue timolol.", "Stop the timolol, it burns.", "No timolol.", "Taper the timolol.",
    # one word more says something else
    "Cancel the OCT, we did it last month.", "Cancel the OCT if the pressure is fine.", "Cancel the OCT. Actually keep it.", "Take out the timolol next week.", "Do we cancel the OCT?", "Take out the visual field in the left eye.",
    # what is not in the note, or not sure
    "Take out the latanoprost.", "Cancel the MRI.", "Take out the OCT macula.", "Remove the drops.", "Cancel everything.", "Take that out.", "The left optic nerve is 0.8, not 0.7.", "Timolol twice a day, not once.",
    "Timolol left eye, not right.", "Change the timolol to dorzolamide.", "The macula in the left eye is not flat.", "Macula right eye has drusen, not left.", "Remove the diagnosis H40.1131.", "Cancel the follow-up.",
    # an ordinary instruction and an ordinary finding stay what they were
    "Return in 3 months.", "Order OCT macula both eyes.", "Start latanoprost at bedtime both eyes.", "Lens 2+ NS right eye.",
])
def test_no_row_for_anything_else(words):
    assert rows(words) == []


def test_two_that_fit_are_two_rows():
    n = note(orders=[{"kind": "imaging", "title": "OCT macula", "eye": "OD"}, {"kind": "imaging", "title": "OCT optic nerve", "eye": "OS"}])
    assert [r["was"] for r in rows("Cancel the OCT.", n)] == ["OCT macula, right eye", "OCT optic nerve, left eye"]
    assert [r["was"] for r in rows("Cancel the OCT of the macula.", n)] == ["OCT macula, right eye"]
    n = note(medications=[{**TIMOLOL, "eye": "OD"}, {**TIMOLOL, "eye": "OS", "sig": "once a day"}])
    assert len(rows("Take out the timolol.", n)) == 2


def test_a_diagnosis_comes_off_by_its_code():
    n = note(codes=[("H40.1131", "Primary open-angle glaucoma, bilateral, mild stage", "OU"), ("H04.123", "Dry eye syndrome of bilateral lacrimal glands", "OU")])
    r = only("Remove the diagnosis H40.1131.", n)
    assert [c["code"] for c in r["set"]["icd10_codes"]] == ["H04.123"] and r["was"].startswith("H40.1131")
    # the stage said anew: the code of the old one may not stay without a word
    r = only("Make it moderate, not mild.", n)
    assert r["set"].get("icd10_codes") or r["notes"], r


def test_a_drug_on_the_list_says_what_the_note_can_do():
    """"Take out" is about the note: the chart's medication list is never touched, and the row says so."""
    r = only("Take out the timolol.", active=[{"name": "timolol 0.5%", "eye": "OU", "sig": "BID", "medication_id": "x"}])
    assert "medications" in r["set"] and any("list" in x for x in r["notes"]), r


# ---- for everybody, assistant on or off: words that cancel something add nothing
def test_cancelling_adds_no_code_and_offers_no_prescription(env, h):
    c = env["client"]
    for words, bad in [("Cancel the OCT.", "92133"), ("No visual field, just the OCT.", "92083"), ("Take out the timolol.", "timolol"), ("Skip the fundus photos.", "92250")]:
        eid, *_ = new_visit(c, h)
        first = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": WORDS}).json()
        assert save(c, h, eid, first).status_code == 200
        r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": WORDS + " " + words, "draft_version": first["draft_version"], "working_revision": 1})
        assert r.status_code == 200, r.text
        n = r.json()["draft"]
        codes = [x["code"] for x in n["billing"]["diagnostics"] + n["billing"]["procedures"]]
        assert bad not in codes and not any(m["name"].lower().startswith(bad) for m in n["medications"]), (words, codes, n["medications"])


@pytest.mark.parametrize("words", ["Cancel the OCT.", "No visual field.", "Take out the timolol.", "Skip the visual field today.", "Never mind the OCT."])
def test_what_takes_something_out(words):
    assert sr.TAKES_OUT.fullmatch(words)


@pytest.mark.parametrize("words", ["OCT done today both eyes.", "Order OCT macula.", "Cancel the OCT and start timolol.", "No drusen both eyes.", "Stop timolol.", "No fluid on OCT.", "Visual field no change.", "Cancel the injection but do the OCT today."])
def test_what_does_not(words):
    assert not sr.TAKES_OUT.fullmatch(words)


def test_the_route_answers_and_stores_nothing(env, h):
    c = env["client"]
    eid, *_ = new_visit(c, h)
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": WORDS}).json()
    body = {"words": "Cancel the OCT.", "note": content(n)}
    before = owner_rows(env, "SELECT (SELECT count(*) FROM notes), (SELECT count(*) FROM physician_drafts), (SELECT count(*) FROM audit_logs WHERE action <> 'READ')")
    r = c.post(f"/encounters/{eid}/correct", headers=h["provider"], json=body)
    assert r.status_code == 200 and r.json()["found"][0]["rows"][0]["now"] is None, r.text
    assert owner_rows(env, "SELECT (SELECT count(*) FROM notes), (SELECT count(*) FROM physician_drafts), (SELECT count(*) FROM audit_logs WHERE action <> 'READ')") == before
    assert c.post(f"/encounters/{eid}/correct", headers=h["technician"], json=body).status_code == 403
