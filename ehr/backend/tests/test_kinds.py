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


def test_operations_with_the_days_since():
    x = ask("How long since the surgery?")["kind"]
    assert [(r["on"], r["text"]) for r in x["rows"][:3]] == [("2026-07-05", "Intravitreal injection: aflibercept 2 mg (Eylea) (5 months ago, 173 days)"), ("2026-06-05", "Intravitreal injection: aflibercept 2 mg (Eylea) (6 months ago, 203 days)"), ("2026-05-05", "Intravitreal injection: aflibercept 2 mg (Eylea) (7 months ago, 234 days)")]
    assert "report is back: treated with laser" in x["rows"][3]["text"]      # done elsewhere, it stands in words alone
    assert [r["title"] for r in x["rows"][4:]] == ["Plan", "Correction of the note of Sep 12, 2026"]      # "SLT discussed", and what was corrected in that note
    one = {**EMPTY, "treatments": [dict(name="Cataract surgery", drug=None, note=None, done_on=TODAY - dt.timedelta(days=d), eye="OD", removed_at=None) for d in (0, 1, 7, 59)]}
    assert [r["text"] for r in ask("What day post op is she?", one)["kind"]["rows"]] == [f"Cataract surgery ({x})" for x in ("today", "yesterday", "7 days ago", "59 days ago")]
    assert rows("Any surgeries?", EMPTY).startswith("Nothing found: no operation, laser or injection is on the list")


OPS = ("s/p CE IOL OD 2019 | pseudophakic both eyes | POD 1 | POW#1 phaco | trabeculectomy 2015 | LASIK in 2003 | Had cataract surgery at another clinic | Vitrectomy OS | Post op week 1 | LPI both eyes | corneal transplant | PKP | had crosslinking | CEIOL OD 2019 | ACIOL OD | cataract sx OD 2018 | cat ext OD '19 | "
         "Had both cataracts removed in Mexico | lens exchange OS | RD repair OD 2015 | pneumatic retinopexy | TPPV OS | vitrectomised eye | silicone oil OD | cryo OD | DSEK OD | DALK OD | LASEK | pterygium removed OS | iStent OS | trab OS 2010 | Ahmed valve OS | Xen gel OS | Peripheral iridotomies OU | LPIs OU | PI OU | trabeculectomies | "
         "DCR OS | eye removed as a child, prosthesis OS | strabismus corrected as a child | punctal plugs placed | Avastin x3 in Dallas last spring | had shots in both eyes in Dallas | Injection OS last week elsewhere").split(" | ")


@pytest.mark.parametrize("words", OPS)
def test_an_operation_that_stands_in_words_only(words):
    chart = {**EMPTY, "encounters": CHART["encounters"], "notes": [note(V3, {"assessment_text": words})]}
    assert rows("Has she had any eye surgery?", chart) == [words]


@pytest.mark.parametrize("words", ["2+ injection", "1+ conjunctival injection OD", "Mild POAG, continue drops", "Lens clear", "No holes or tears"])
def test_a_red_eye_is_no_injection(words):
    assert rows("Any surgeries?", {**EMPTY, "encounters": CHART["encounters"], "notes": [note(V3, {"assessment_text": words})]}).startswith("Nothing found")


TODAYS = dict(encounter_id=uuid.uuid4(), date_of_service=TODAY, status="queued", chief_complaint="1 day post op cataract surgery right eye")


@pytest.mark.parametrize("more, title", [
    ({"encounters": [TODAYS]}, "Reason of today's visit"), ({"encounters": [dict(TODAYS, date_of_service=D(2026, 11, 2))]}, "Reason of a visit that is not signed yet"),
    ({"recalls": [dict(due_on=D(2027, 1, 1), reason="1 week post op, cataract OD", status="due")]}, "Return visit, not booked"), ({"appointments": [dict(starts_at=T(2026, 12, 1), status="checked-in", reason="1 week post op")]}, "Appointment"),
    ({"tasks": [dict(ORDER, kind="clinical", title="Cataract surgery OD is planned for Jan 5")]}, "Task, right eye"), ({"tasks": [dict(ORDER, kind="referral", title="Cataract surgery OS", status="done", done_at=T(2026, 10, 1))]}, "Referral, right eye"),
    ({"medications": [med("prednisolone 1%", "4 times a day after cataract surgery")]}, "Medication list, both eyes"), ({"imaging": [scan("oct_macula", "OD", T(2026, 9, 12), "Flat after vitrectomy")]}, "OCT of the macula, right eye"),
    ({"calls": [dict(said="eye hurts since surgery", answers=[], taken_at=T(2026, 12, 24), appointment_id=None, state="waiting")]}, "Phone call"),
    ({"encounters": CHART["encounters"], "notes": [note(V1, {}, billing={"procedures": [{"code": "66984", "description": "Cataract surgery with lens implant"}]})]}, "Code of the visit")])
def test_an_operation_is_found_wherever_it_stands(more, title):
    """"No entry speaks of one" was said on the very day after the operation."""
    assert [r["title"] for r in ask("What day post op is she?", {**EMPTY, **more})["kind"]["rows"]] == [title]


def test_the_operation_that_was_asked_for_comes_first():
    t = lambda name, day, eye, drug=None: dict(name=name, drug=drug, note=None, done_on=day, eye=eye, removed_at=None)      # noqa: E731
    chart = {**EMPTY, "treatments": [t("Intravitreal injection", D(2026, 12, 20), "OD", "Eylea"), t("Laser trabeculoplasty (SLT)", D(2026, 12, 18), "OS"), t("Cataract surgery with lens implant", D(2026, 6, 1), "OD")]}
    x = ask("How many days since the cataract surgery?", chart)["kind"]
    assert [r["text"].split(" (")[0] for r in x["rows"]] == ["Cataract surgery with lens implant", "Laser trabeculoplasty", "Intravitreal injection: Eylea"] and x["notes"][0] == "All operations, lasers and injections are listed, not only those that are “cataract”."
    assert [r["text"].split(" (")[0] for r in ask("How long since the surgery?", chart)["kind"]["rows"]][-1] == "Intravitreal injection: Eylea"


def test_refills_and_letters_that_stand_in_words_only():
    call = dict(said="ran out of latanoprost 3 days ago, asks for a refill", answers=[], taken_at=T(2026, 12, 24), appointment_id=None, state="waiting")
    assert rows("Is she out of drops?", {**EMPTY, "calls": [call]}) == ["ran out of latanoprost 3 days ago, asks for a refill (not answered yet)"]
    plan = lambda text: {**EMPTY, "encounters": CHART["encounters"], "notes": [note(V3, {"plan_text": text})]}      # noqa: E731
    for q, text in (("Did we refill anything last time?", "Refilled timolol both eyes. Gave samples of Lumigan."), ("Did the letter go out?", "Letter to PCP about her diabetes.")):
        assert rows(q, plan(text)) == [text]
    assert rows("Did the letter go out?", {**EMPTY, "tasks": [dict(ORDER, title="Fax letter to DMV", eye="NA", status="done", done_at=T(2026, 12, 1), resolution="faxed")]}) == ["Fax letter to DMV. Done on Dec 1, 2026: faxed"]
    many = [dict(ORDER, kind="rx", title=f"Refill latanoprost {i}", eye="NA", created_at=T(2026, 1, 1)) for i in range(40)]
    got = ask("What did we prescribe last time?", {**EMPTY, "encounters": CHART["encounters"], "tasks": many, "notes": [note(V3, {}, medications=[{"name": "prednisolone 1%", "sig": "4 times a day", "eye": "OD"}]), note(V3, {"text": "left eye"}, "amendment", 2, T(2026, 9, 13))]})["kind"]
    assert [r["text"] for r in got["rows"][:2]] == ["prednisolone 1%, 4 times a day (that note was corrected later)", "left eye"] and len(got["rows"]) == 42 and not got["more"]      # the newest first, its correction beside it


def test_the_last_visit_is_not_mistaken_for_the_one_before():
    chart = {**EMPTY, "encounters": [dict(CHART["encounters"][0], chief_complaint="itching"), dict(CHART["encounters"][2], chief_complaint=None)]}
    x = ask("Why was she here last time?", chart)["kind"]
    assert x["notes"][0] == "At the last signed visit, Sep 12, 2026, nothing of this kind is written." and [r["text"] for r in x["rows"]] == ["itching"]


def test_codes_that_were_changed_are_named():
    v = {**EMPTY, "encounters": CHART["encounters"], "notes": [note(V3, {}, billing={"procedures": [{"code": "67028-RT", "description": "Intravitreal injection"}]}), note(V3, {"text": "Yes, the left eye.", "billing_codes": ["67028-LT", "92014"]}, "amendment", 2, T(2026, 9, 14))]}
    assert rows("What did we bill last time?", v) == ["Intravitreal injection (67028-RT) (that note was corrected later)", "The codes of the bill were changed later to 67028-LT, 92014", "Yes, the left eye."]


def test_why_they_came():
    assert rows("What did she complain about last time?") == ["itching", "flashes right eye (that note was corrected later)", "The hole is in the LEFT eye.", "burning with drops", "glaucoma follow-up", "right eye itchy since new drop. Answered: cold compresses"]
    x = ask("What did she complain about last time?")["kind"]
    assert x["notes"][0] == "All of them are listed, not only those of “last time”." and x["rows"][0]["title"] == "Reason of a visit that is not signed yet"


def test_refills_codes_and_letters():
    rx = lambda title, status="done", **x: dict(ORDER, kind="rx", title=title, eye="NA", status=status, done_at=T(2026, 9, 13) if status != "open" else None, **x)      # noqa: E731
    chart = {**CHART, "tasks": [rx("Refill latanoprost 0.005%: at bedtime", resolution="sent to the pharmacy"), rx("Refill timolol", "open", refill_off="is at the pharmacy, but from now on it is only for: timolol OS"), rx("Send prescription: ketorolac", "cancelled", resolution="pharmacy closed"),
                                dict(ORDER, kind="letter", title="Letter to primary care", eye="NA", status="done", done_at=T(2026, 9, 20), resolution="mailed"), dict(ORDER, kind="letter", title="Letter to Dr. Kim", eye="NA", created_at=T(2026, 9, 14))],
             "notes": [*CHART["notes"], note(V2, {}, medications=[{"name": "latanoprost 0.005%", "sig": "at bedtime", "eye": "OU"}])]}
    x = ask("When was the last refill?", chart)["kind"]
    assert [(r["title"], r["text"]) for r in x["rows"]] == [("Refill", "Refill timolol. Still open. Later: is at the pharmacy, but from now on it is only for: timolol OS"), ("Refill", "Refill latanoprost 0.005%: at bedtime. Done on Sep 13, 2026: sent to the pharmacy"), ("For the pharmacy", "Send prescription: ketorolac. Not done on Sep 13, 2026: pharmacy closed"), ("Prescribed, both eyes", "latanoprost 0.005%, at bedtime")]
    assert rows("Did the letter go out?", chart) == ["Letter to Dr. Kim. Still open", "Letter to primary care. Done on Sep 20, 2026: mailed"]
    assert rows("What did we bill last time?") == ["Primary open-angle glaucoma, bilateral, mild stage (H40.1131)", "Visual field, extended (92083)"]
    for q in ("Any refills?", "Did the letter go out?", "diagnosis codes", "last chief complaint"):
        assert rows(q, EMPTY).startswith(("No ", "Nothing found: no ")), q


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
