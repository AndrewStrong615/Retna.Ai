"""Questions about a kind of entry (app/kinds.py): whole known wordings, every row of that kind, an empty list says what was counted, and nothing is concluded."""
import datetime as dt
import json
import pathlib
import random
import uuid

import pytest

from app import kinds, look_up
from tests.test_look_up import CHART, TODAY, D, T, V1, V2, V3, ask, med, note, scan

ORDER = dict(kind="order", status="open", title="OCT macula right eye next visit", eye="OD", resolution=None, created_at=T(2026, 9, 12), done_at=None, due_on=None, urgent=False)
EMPTY = {**{k: [] for k in CHART}, "asked": {}}


def rows(q, chart=CHART):
    x = look_up.search(q, chart, TODAY)["kind"]
    return x["none"] or [r["text"] for r in x["rows"] if not r["title"].startswith(("Missed", "Left"))]


@pytest.mark.parametrize("key, questions", json.loads((pathlib.Path(__file__).parent / "kinds_wordings.json").read_text()).items())      # web/e2e/assistant_unit.mjs reads them, too
def test_wordings(key, questions):
    for q in questions:
        assert kinds.understand(q) == (None if key == "none" else key), q


def test_what_is_ahead():
    assert rows("When is her next appointment?") == ["Jan 20, 2027: pressure check", "due Jun 1, 2027: yearly dilated exam"]
    late = {**CHART, "appointments": [*CHART["appointments"], dict(starts_at=T(2026, 12, 20), status="scheduled", reason="x")], "tasks": [*CHART["tasks"], ORDER], "notes": [*CHART["notes"][:2], note(V3, {"iop_od": "16"}, follow_up="4 months"), CHART["notes"][3]]}
    x = ask("next appointment?", late)["kind"]
    got = [r["text"] for r in x["rows"] if not r["title"].startswith(("Missed", "Correction"))][2:]
    assert got == ["4 months (that note was corrected later)", "OCT macula right eye next visit, since Sep 12, 2026"] and x["notes"] == ["What became of the booking of Dec 20, 2026 is not written down."]
    assert rows("next appointment?", EMPTY) == "No booking ahead, no return visit due and no open order in this record."


def test_due_for_a_test_shows_the_last_one_and_never_says_due():
    x = ask("When is she due for an OCT?")["kind"]
    assert (x["rows"][-1]["title"], x["rows"][-1]["on"]) == ("The last OCT stored here, right eye", "2026-09-12")
    x = ask("Is she due for a visual field?", EMPTY)["kind"]
    assert [r["text"] for r in x["rows"]] == ["none is stored here"] and x["none"] == "No booking ahead, no return visit due and no open order in this record."


def test_why_nothing_is_ahead():
    """Missed since the last signed visit: said beside "nothing is ahead", never instead of it."""
    miss = lambda day, status="no-show": dict(starts_at=T(2026, *day), status=status, reason="pressure check")      # noqa: E731
    x = ask("next appointment?", {**CHART, "recalls": [], "tasks": [], "appointments": [miss((12, 14)), miss((12, 2), "left"), miss((5, 1))]})["kind"]
    assert x["none"].startswith("No booking ahead") and [(r["title"], r["on"]) for r in x["rows"]] == [("Missed appointment (no-show)", "2026-12-14"), ("Left without being seen", "2026-12-02")]


def test_calls_and_what_waits():
    assert rows("Did she call?") == ["right eye itchy since new drop. Answered: cold compresses"]      # the one on the wrong chart is not hers
    c = dict(said="sudden floaters", answers=[], taken_at=T(2026, 12, 24), appointment_id=None, state="waiting")
    assert rows("any calls?", {**CHART, "calls": [*CHART["calls"], c]})[0] == "sudden floaters (not answered yet)"
    assert rows("Did she call?", EMPTY) == "No phone call is written down in this record."


def test_orders_with_what_became_of_them():
    done = dict(ORDER, status="done", title="Visual field", eye="OU", resolution=None, done_at=T(2026, 9, 20), created_at=T(2026, 9, 1))
    got = ask("Did we order anything last time?", {**CHART, "tasks": [*CHART["tasks"], ORDER, done], "imaging": [*CHART["imaging"], scan("outside_report", "NA", T(2026, 11, 1), "Laser done, retina flat")]})["kind"]["rows"]
    assert [(r["title"], r["text"]) for r in got] == [("Outside report", "Read: Laser done, retina flat"), ("Referral, right eye", "Refer to retina, Dr. Kim. Done on Oct 1, 2026: report is back: treated with laser"), ("Order", "OCT macula right eye next visit. Still open"), ("Order, both eyes", "Visual field. Done on Sep 20, 2026")]
    assert rows("Any orders?", EMPTY) == "No order, no referral and no outside report in this record."


def test_what_came_off_the_list():
    x = ask("What drops has she failed?")["kind"]
    assert [r["text"] for r in x["rows"]] == ["timolol 0.5%, twice a day. On the list since Sep 10, 2025. Stopped on Mar 10, 2026: burning"] and x["notes"][:2] == ["On the allergy list: penicillin (rash, moderate).", "1 line taken off as a mistake is not shown."] and "failed" not in x["title"]
    again = {**CHART, "medications": [*CHART["medications"], med("Cosopt", "twice a day", since=T(2026, 9, 12))]}
    assert rows("Which drops were stopped?", again)[0].endswith(": burning (on the list now: Cosopt)")      # timolol stands again, under another name


CLEAR = {**CHART, "notes": [], "problems": [], "allergies": [], "treatments": [], "tasks": [], "calls": [], "imaging": [], "appointments": [], "medications": []}      # one return visit is due, for a dilated exam


def test_before_dilating_nothing_is_called_safe():
    x = ask("Can I dilate her?", CLEAR)["kind"]
    assert x["none"].startswith("Nothing found: no narrow angle on the problem list") and x["notes"] == ["This is what is written here. It does not say that dilating is safe."] and not x["rows"]


@pytest.mark.parametrize("where, words", [
    *[("anterior_chamber_od", w) for w in ("shallow", "Shallow, quiet", "narrow", "flat", "deep and quiet")],      # always shown, whatever it says
    *[(box, w) for box in ("iris_od", "test_results", "assessment_text", "plan_text") for w in (
        "VH 1", "VH grade 2", "grade 0-1 Shaffer", "closed 360", "closed 270 degrees", "no TM visible", "PAS 360", "peripheral anterior synechiae", "PI patent", "patent PI at 11", "laser PI done", "peripheral iridectomy", "LPI both eyes",
        "plateau configuration", "phacomorphic", "nanophthalmos", "crowded", "history of acute attack left eye", "Avoid dilation", "Dilation contraindicated", "pressure rose to 45 after dilating drops", "fainted after tropicamide", "allergic to phenylephrine drops",
        "Occludable angles", "anatomical narrow angle", "Gonioscopy: grade 1 superiorly", "do not dilate")]])
def test_words_about_an_angle_in_a_note_are_never_missed(where, words):
    got = ask("Is it safe to dilate her?", {**CLEAR, "notes": [note(V2, {where: words})]})["kind"]
    assert [r["text"] for r in got["rows"]] == [words] and got["none"] is None


@pytest.mark.parametrize("more", [
    {"problems": [dict(problem_id=9, code=None, description=d, eye="OU", status=st, recorded_at=T(2026, 1, 1), ended_at=None, encounter_id=None)]} if d else {"problems": [dict(problem_id=9, code="H40.033", description="Anatomical NA", eye="OU", status=st, recorded_at=T(2026, 1, 1), ended_at=None, encounter_id=None)]}
    for st in ("active", "resolved") for d in ("s/p LPI both eyes", "Status post laser PI", "Peripheral anterior synechiae", "Reaction to dilating drops", "Anatomical narrow angle", None)] + [
    {"treatments": [dict(name=n, drug=None, note=None, done_on=D(2026, 2, 1), eye="OD", removed_at=None)]} for n in ("Laser peripheral iridotomy", "Peripheral iridectomy", "YAG PI")] + [
    {"allergies": [dict(substance=n, reaction=None, severity=None, recorded_at=T(2026, 1, 1))]} for n in ("tropicamide", "Neo-Synephrine", "Cyclogyl", "dilating drops")] + [
    {"tasks": [{**ORDER, "title": "Laser peripheral iridotomy both eyes, narrow angles"}]}, {"tasks": [{**ORDER, "kind": "referral", "status": "done", "title": "Refer to glaucoma", "resolution": "LPI both eyes done", "done_at": T(2026, 10, 1)}]},
    {"imaging": [scan("outside_report", "NA", T(2026, 11, 1), "Occludable angles both eyes, LPI advised")]}, {"appointments": [dict(starts_at=T(2027, 1, 3), status="scheduled", reason="LPI both eyes")]},
    {"calls": [dict(said="severe eye pain after dilation last week, ER said angle closure", answers=[], taken_at=T(2026, 12, 1), appointment_id=None, state="done")]},
    {"medications": [{**med("tropicamide 1%", "once", status="stopped", off=T(2026, 3, 1)), "stopped_reason": "angle closure attack"}]}])
def test_nor_anywhere_else_on_the_chart(more):
    got = ask("Can I dilate her?", {**CLEAR, **more})["kind"]
    assert len(got["rows"]) == 1 and got["none"] is None


def test_a_correction_stands_beside_what_it_corrects():
    fix = lambda text: dict(note(V2, {}), kind="amendment", version=2, content={"text": text})      # noqa: E731
    one = lambda f, text, q="Can I dilate her?": [r["text"] for r in ask(q, {**CLEAR, "notes": [note(V2, f), fix(text)]})["kind"]["rows"]]      # noqa: E731
    assert one({"macula_od": "flat"}, "Gonioscopy: angles are narrow in both eyes, do not dilate.") == ["Gonioscopy: angles are narrow in both eyes, do not dilate."]
    assert one({"test_results": "Gonioscopy: open to ciliary body"}, "Wrong patient's numbers.") == ["Gonioscopy: open to ciliary body (that note was corrected later)", "Wrong patient's numbers."]
    assert one({}, "Dilated exam: periphery flat both eyes, forgotten in the note", "When was her last dilated exam?") == ["Dilated exam: periphery flat both eyes, forgotten in the note"]


def test_two_calls_of_one_day_keep_their_own_state():
    c = lambda said, state, *words: dict(said=said, answers=[dict(answer="line", words=w) for w in words], taken_at=T(2026, 12, 20), appointment_id=None, state=state)      # noqa: E731
    assert rows("any calls?", {**CLEAR, "calls": [c("red eye", "waiting"), c("red eye and severe pain", "done", "come today")]}) == ["red eye and severe pain. Answered: come today", "red eye (not answered yet)"]


def test_a_time_that_was_not_applied_is_said():
    assert ask("What did I order last visit?", {**CHART, "tasks": [ORDER]})["kind"]["notes"][0] == "All of them are listed, not only those of “last visit”."
    assert not ask("When was the last time she was dilated?").get("kind", {}).get("notes", [""])[0].startswith("All of them")


def test_what_came_from_elsewhere_and_what_waits_to_be_read():
    x = ask("Has she ever had an OCT?", {**CLEAR, "imaging": [scan("outside_report", "OU", T(2026, 11, 1), "OCT macula both eyes: CME")]})["kind"]
    assert [r["title"] for r in x["rows"]] == ["Outside report, both eyes"] and x["none"] is None
    assert rows("Are the lab results back?", {**CLEAR, "tasks": [{**ORDER, "kind": "clinical", "title": "Read the result: CBC", "eye": None}]}) == ["Read the result: CBC"]


def test_scans_dilated_exams_and_glasses():
    x = ask("Has she ever had an OCT?")
    assert [(r["on"], r["title"], r["text"]) for r in x["kind"]["rows"]] == [("2026-09-12", "OCT of the macula, right eye", "Not read yet"), ("2026-03-10", "OCT of the optic nerve, both eyes", "Read: RNFL thin inferiorly OS")]
    x = ask("Has she ever had a visual field?")
    assert x["kind"]["none"] == "No visual field test is stored in this record." and x["visits"][0]["on"] == "2025-09-10"      # but a note speaks of one, and it stands below
    assert [r["title"] for r in ask("When was her last dilated exam?")["kind"]["rows"]] == ["Periphery, right eye", "Periphery, left eye", "Correction of the note of Sep 12, 2026"] and ask("When was her last dilated exam?")["kind"]["rows"][0]["text"].endswith("(that note was corrected later)")
    chart = {**CHART, "notes": [note(V1, {"refraction_od": "-2.25 -0.50 x 090", "refraction_os": "-2.00"})], "prescriptions": [dict(kind="glasses", od={"sphere": "-2.25"}, os={"sphere": "-2.00"}, created_at=T(2025, 9, 10), standing={"state": "expired"})]}
    got = ask("What is her glasses prescription?", chart)["kind"]["rows"]
    assert len(got) == 3 and any("Not to be used any more: expired" in r["text"] for r in got)


def test_nothing_found_shows_the_lists():
    x = ask("Does she smoke?")
    assert not x["chart"] and x["at_hand"] == {"problems": ["Type 2 diabetes mellitus without complications"], "medicines": ["Eliquis 5 mg, twice daily", "latanoprost 0.005%, at bedtime (both eyes)"], "allergies": ["penicillin (rash, moderate)"]}
    assert "at_hand" not in ask("Why was timolol stopped?") and "at_hand" not in ask("latanoprost in 2019")
    assert ask("Does she smoke?", EMPTY)["at_hand"]["allergies"] == ["none recorded, which is not the same as no known allergies"]


def test_random_charts_lose_no_row():
    """A second count: every order, call, booking ahead and stopped medicine of a random chart stands in its answer once, and no other."""
    r = random.Random(7)
    for _ in range(300):
        tag = lambda k, n: [f"{k}{i}x" for i in range(r.randint(0, n))]      # noqa: E731
        when = lambda: T(2026, r.randint(1, 12), r.randint(1, 28))      # noqa: E731
        tasks = [dict(ORDER, title=t, kind=r.choice(["order", "referral", "clinical"]), status=r.choice(["open", "done", "cancelled"]), resolution=r.choice([None, "sent"]), created_at=when(), done_at=when()) for t in tag("task", 12)]
        calls = [dict(said=t, answers=[dict(answer=r.choice(["line", "mistake"]), words="ok")] * r.randint(0, 1), taken_at=when(), appointment_id=None, state=r.choice(["waiting", "done"])) for t in tag("call", 6)]
        books = [dict(starts_at=dt.datetime(2026, 12, r.randint(1, 31), 9, tzinfo=dt.timezone.utc), status=r.choice(["scheduled", "scheduled", "cancelled", "no-show"]), reason=t) for t in tag("book", 6)]
        meds = [med(t, status=r.choice(["active", "stopped"]), off=when(), mistake=r.random() < .2, eye=r.choice(["OD", "OU", "NA"])) for t in tag("med", 8)]
        chart = {**CHART, "tasks": tasks, "calls": calls, "appointments": books, "medications": meds, "recalls": [], "imaging": [], "encounters": [dict(CHART["encounters"][0], encounter_id=uuid.UUID(int=1))], "notes": []}
        for q, want in (("any orders?", [t["title"] for t in tasks if t["kind"] != "clinical"]), ("any calls?", [c["said"] for c in calls if not any(a["answer"] == "mistake" for a in c["answers"])]),
                        ("next appointment?", [b["reason"] for b in books if b["status"] == "scheduled" and b["starts_at"].date() >= TODAY] + [t["title"] for t in tasks if t["status"] == "open" and t["kind"] != "clinical"]),
                        ("which drops were stopped?", [m["name"] for m in meds if m["status"] == "stopped" and not m["mistake"]])):
            x = ask(q, chart)["kind"]
            missed = [b["reason"] for b in books if q == "next appointment?" and b["status"] == "no-show" and str(CHART["encounters"][0]["date_of_service"]) < str(b["starts_at"].date()) <= str(TODAY)]
            for w in want + missed:
                assert sum(w in row["text"] for row in x["rows"]) == 1, (q, w)
            assert len(x["rows"]) == len(want + missed), q
            assert bool(x["none"]) == (not any(b["status"] == "scheduled" and b["starts_at"].date() >= TODAY for b in books) if q == "next appointment?" else not want), q      # an open order is no booking
