"""What changed since the last visit, since the laser, since January (app/since.py), and the last few visits on one page (look_up._newest). Every row of the chart with a day in that time is there once, the
day that was taken is named, and nothing is concluded."""
import datetime as dt
import json
import pathlib
import random

import pytest

from app import look_up, since
from tests.test_look_up import CHART, TODAY, D, T, V1, V2, V3, ask, med, note, scan
from tests.test_worked_out import SHOT, SLT, _chart, given


def told(q, **k):
    return look_up.search(q, {**CHART, **k}, TODAY).get("since")


def rows(x, group=None):
    return [(r["on"], r["text"]) for g in x["groups"] if group in (None, g["title"]) for r in g["rows"]]


LAST = ["What changed since the last visit?", "what's new?", "Anything new since her last visit", "what is different since the last exam?", "Has anything changed since his last appointment?", "any changes since last time we saw her", "since the last visit, what changed?",
        "What happened since he was last here?", "Is there anything new?", "what has changed with her since the last visit", "Any news?", "changes since last visit please", "what changed in the right eye since the last visit?", "ok, what’s new since last time?"]


@pytest.mark.parametrize("q", LAST)
def test_since_the_last_visit(q):
    r = ask(q)
    x = r["since"]
    assert x["title"] == "Since the last signed visit here, Sep 12, 2026 (3 months ago)" and x["last"] and x["star"]
    assert [e["lines"] for e in x["eyes"]] == [["Pressure: 16* at that visit, 17 the time before (Mar 10, 2026)"], ["Pressure: 15* at that visit, 16 the time before (Mar 10, 2026)"]]
    assert rows(x, "After it") == [("2026-12-02", "Cancelled appointment of that day: cancelled one"), ("2026-12-01", "Missed appointment (no-show): glaucoma follow-up"), ("2026-11-02", "Visit, not signed yet, so its numbers are not counted: itching"),
                                   ("2026-10-01", "Refer to retina, Dr. Kim (right eye): done, report is back: treated with laser"), ("2026-09-13", "The note of Sep 12, 2026 was corrected: The hole is in the LEFT eye.")]
    assert rows(x, "On the day of that visit") == [("2026-09-12", "OCT of the macula (right eye), not read yet")] and not r["looked_for"] and not r["dropped"] and not r["missing"] and r["period"] == ["2026-09-12", None] and not r["visits"] and not r["chart"]


@pytest.mark.parametrize("q", ["what is new with the macula since last visit", "what happened?", "What happened to her right eye", "did the pressure change since the last visit", "what changed since the last visit and did she get the OCT", "nothing new since last visit", "what did not change since the last visit",
                               "new since last visit: floaters", "new floaters since the last visit", "what changed since the baby was born", "why did it change since the last visit", "what changed since we started the new job", "what changed since the last visit to the retina specialist", "changed", "since the last visit",
                               "is the vision different since the last visit", "what is new in glaucoma", "what happened in the last exam to the left eye"])
def test_another_question_is_not_answered_so(q):
    assert not ask(q).get("since")


def test_since_i_saw_her_is_the_doctors_own_last_visit():
    me, other = "a", "b"
    who = {V1: me, V2: me, V3: other}
    seen = [{**e, "provider_id": who.get(e["encounter_id"], me)} for e in CHART["encounters"]]
    assert told("What changed since I last saw her?", encounters=seen, me=me)["title"].startswith("Since your last signed visit, Mar 10, 2026")
    assert told("What changed since the last visit?", encounters=seen, me=me)["title"].startswith("Since the last signed visit here, Sep 12, 2026")
    assert told("anything new since my last visit with her?", encounters=seen, me="c")["title"] == "You have no signed visit with this patient here"
    assert told("What changed since the last visit?", encounters=[])["title"] == "No signed visit here yet"


@pytest.mark.parametrize("q, title", [
    ("What happened since we started timolol?", "Since timolol 0.5% (both eyes), on the list since Sep 10, 2025"), ("What changed since the laser?", "Since Laser trabeculoplasty (SLT) (right eye), Mar 10, 2026"), ("anything new after the SLT", "Since Laser trabeculoplasty (SLT) (right eye), Mar 10, 2026"),
    ("what has happened since timolol was stopped?", "Since timolol 0.5% (both eyes), off the list Mar 10, 2026"), ("What changed since the first Eylea injection?", "Since Intravitreal injection: aflibercept 2 mg (Eylea) (right eye), May 5, 2026"),
    ("What changed since the last injection in the right eye?", "Since Intravitreal injection: aflibercept 2 mg (Eylea) (right eye), Jun 5, 2026")])
def test_since_a_treatment_or_a_medicine(q, title):
    assert told(q, treatments=[*CHART["treatments"], SLT])["title"] == title


def test_when_two_are_meant_the_others_are_named():
    x = told("What changed since the last injection?")
    assert x["title"] == "Since Intravitreal injection: aflibercept 2 mg (Eylea) (left eye), Jul 5, 2026"
    assert x["notes"] == ["Also on file: Intravitreal injection: aflibercept 2 mg (Eylea) (right eye), May 5, 2026; Intravitreal injection: aflibercept 2 mg (Eylea) (right eye), Jun 5, 2026. Shown is what came after the newest one."]
    x = told("What changed since the laser?", treatments=[SLT, given("Panretinal laser (PRP)", None, D(2026, 7, 1), "OS")])
    assert "Jul 1, 2026" in x["title"] and "SLT" in x["notes"][0]


@pytest.mark.parametrize("q, title, first, last", [
    ("What happened in 2025?", "From Jan 1, 2025 to Dec 31, 2025", "2025-09-10", "2025-09-10"), ("what changed since March 2026?", "Since Mar 1, 2026", "2026-12-02", "2026-03-10"), ("Anything new since April 2, 2026?", "Since Apr 2, 2026", "2026-12-02", "2026-05-05"),
    ("what changed in the last year", "From Dec 25, 2025 to Dec 25, 2026", "2026-12-02", "2026-03-10"), ("What happened between March and June 2026?", "From Mar 1, 2026 to Jun 30, 2026", "2026-06-05", "2026-03-10")])
def test_a_time(q, title, first, last):
    x = told(q)
    assert x["title"] == title and not x["last"] and (rows(x)[0][0], rows(x)[-1][0]) == (first, last)
    r = ask(q)      # below it the notes of that time in their own words, each with what was corrected later
    assert [v["on"] for v in r["visits"]] == [d for d in ("2026-09-12", "2026-03-10", "2025-09-10") if d in {on for on, text in rows(x) if text.startswith("Visit:")}] and all(v["corrections"] for v in r["visits"] if v["on"] == "2026-09-12") and not r["looked_for"] and not r["dropped"]


def test_the_lists_say_what_was_changed_and_what_was_a_mistake():
    new = med("timolol 0.5%", "once a day", since=T(2026, 10, 1))
    lists = [{**new, "med_id": "new"}, {**med("timolol 0.5%", "twice a day", status="stopped", since=T(2025, 1, 1), off=T(2026, 10, 1)), "med_id": "old", "replaced_by": "new"}, {**med("Lumigan", status="stopped", since=T(2025, 1, 1), off=T(2026, 10, 2), why="wrong patient", mistake=True)},
             {**med("prednisolone 1%", status="stopped", since=T(2025, 1, 1), off=T(2026, 10, 3)), "med_id": "p"}, {**med("Restasis", since=T(2026, 10, 4)), "source": "old system", "med_id": "r"}]
    x = told("What changed since the last visit?", medications=lists, problems=[], allergies=[dict(substance="sulfa", reaction=None, severity=None, recorded_at=T(2026, 10, 5))],
             allergies_off=[dict(substance="codeine", reaction=None, recorded_at=T(2020, 1, 1), removed_at=T(2026, 10, 6), removed_reason="It was nausea")], imaging=[], calls=[], tasks=[], appointments=[], notes=[], treatments=[], encounters=CHART["encounters"][:3])
    assert rows(x) == [("2026-10-06", "Taken off the allergies: codeine. It was nausea"), ("2026-10-05", "New allergy on the list: sulfa"), ("2026-10-04", "Brought from the old system, now on the medication list: Restasis (both eyes)"), ("2026-10-03", "Off the medication list: prednisolone 1% (both eyes). No reason written"),
                       ("2026-10-02", "Taken off the medication list as a mistake: Lumigan (both eyes). wrong patient"), ("2026-10-01", "Changed on the medication list: timolol 0.5%, twice a day (both eyes), now timolol 0.5%, once a day (both eyes)")]


def test_a_scan_read_later_and_a_time_with_nothing_in_it():
    x = told("What changed since the last visit?", imaging=[scan("oct_macula", "OS", T(2026, 9, 12), "new fluid", reviewed_at=T(2026, 9, 20))])
    assert ("2026-09-20", "Read on that day: OCT of the macula (left eye) of Sep 12, 2026: new fluid") in rows(x, "After it") and ("2026-09-12", "OCT of the macula (left eye), read: new fluid") in rows(x, "On the day of that visit")
    x = told("What happened in 2019?")
    assert not x["groups"] and [e["lines"] for e in x["eyes"]] == [[], []]


def test_a_long_list_says_how_many_are_missing():
    shots = [given(SHOT, None, D(2026, 9, 13) + dt.timedelta(days=k), "OD") for k in range(50)]
    g = told("What changed since the last visit?", treatments=shots)["groups"][0]
    assert len(g["rows"]) == since.MOST and g["more"] == 50 + 5 - since.MOST


def test_random_charts_against_a_second_count():
    """Every treatment, medicine, visit and correction of the time asked for is there once, and nothing from another time; the numbers are the ones of the notes."""
    r, many = random.Random(11), 0
    for _ in range(500):
        c = {**_chart(r), "tasks": [], "calls": [], "appointments": [], "imaging": [], "problems": [], "allergies": []}
        a = TODAY - dt.timedelta(days=r.randrange(1, 900))
        kind = r.choice(["window", "last"])
        x = look_up.search("What changed since the last visit?" if kind == "last" else f"What changed since {a:%B} {a.day}, {a.year}?", c, TODAY)["since"]
        signed = {e["encounter_id"]: e["date_of_service"] for e in c["encounters"]}
        if kind == "last":
            if not signed:
                assert x["title"] == "No signed visit here yet" and not x["groups"]
                continue
            a = max(signed.values())
        inside = lambda d: a <= d <= TODAY      # noqa: B023, E731
        truth = [str(t["done_on"]) for t in c["treatments"] if inside(t["done_on"])] + [str(d) for d in signed.values() if inside(d) and not (kind == "last" and d == a)] + [str(n["created_at"].date()) for n in c["notes"] if n["kind"] == "amendment" and inside(n["created_at"].date())]
        for m in c["medications"]:
            truth += [str(d.date()) for d in (m["recorded_at"], m["stopped_at"]) if d and inside(d.date())]
        truth += [str(t["recorded_at"].date()) for t in c["treatments"] if t["recorded_at"].date() > t["done_on"] and inside(t["recorded_at"].date()) and not inside(t["done_on"])]      # typed in later than it was done
        got = [d for d, _ in rows(x)]
        assert sorted(got) == sorted(truth) and got == sorted(got, reverse=True)
        many += len(got)
        fixed = {n["encounter_id"] for n in c["notes"] if n["kind"] == "amendment"}
        for e in x["eyes"]:
            k = f"iop_{e['eye'].lower()}"
            ps = sorted((signed[n["encounter_id"]], n["content"]["findings"][k] + ("*" if n["encounter_id"] in fixed else "")) for n in c["notes"] if n["kind"] == "signed" and n["content"]["findings"].get(k))
            line = next((y for y in e["lines"] if y.startswith("Pressure")), "")
            before, since_then = [v for d, v in ps if d < a], [v for d, v in ps if d >= a]
            assert bool(line) == bool(ps)
            if kind == "last" and line:
                assert (f"{since_then[0]} at that visit" if since_then else "not measured at that visit") in line and (f"{before[-1]} the time before" if before else "not measured before") in line
            elif line:
                assert (f"before {before[-1]} (" if before else "not measured before") in line and ("not measured in that time" in line) == (not since_then)
                assert len(since_then) > 4 or all(f"{v} (" in line.split("in that time ")[-1] for v in since_then)
    assert many > 1500


@pytest.mark.parametrize("q, n", [("Summarize the last three visits", 3), ("show me the last 2 visits", 2), ("the last five visits", 5), ("Summary of her last two visits", 2), ("last 3 visits", 3), ("recap the last visit", 1)])
def test_the_last_visits(q, n):
    r = ask(q)
    assert r["last"] == {"asked": n, "of": 3} and [v["on"] for v in r["visits"]] == ["2026-09-12", "2026-03-10", "2025-09-10"][:n]
    v = r["visits"][0]
    assert [(e["title"], e["text"]) for e in v["lines"]] == [("Reason for the visit", "flashes right eye"), ("Eye pressure, right eye", "16"), ("Eye pressure, left eye", "15"), ("Assessment", "PVD with atrophic hole right eye"), ("Plan", "SLT discussed, prefers drops. Refer to Dr. Kim, retina.")]
    assert v["corrections"][0]["text"] == "The hole is in the LEFT eye."      # a note never stands without its correction


@pytest.mark.parametrize("q", ["did she miss the last three visits", "last three visits to the retina specialist", "pressure at the last three visits", "vision last 2 visits"])
def test_other_questions_about_the_last_visits(q):
    assert not ask(q).get("last")


def test_no_visit_yet():
    assert look_up.search("Summarize the last three visits", {**CHART, "encounters": [], "notes": []}, TODAY)["last"] == {"asked": 3, "of": 0}


def test_everything_about_one_eye():
    x = ask("Everything about the right eye")["story"]
    assert x["only"] == "OD" and [e["eye"] for e in x["eyes"]] == ["OD"] and x["eyes"] == ask("Catch me up")["story"]["eyes"][:1] and x["allergies"] and x["rest"]
    assert ask("Catch me up")["story"]["only"] is None


def test_it_is_plain_data_and_judges_nothing():
    for q in (LAST[0], "What happened in 2026?", "What changed since the last injection?"):
        text = json.dumps(told(q)).lower()
        assert not any(w in text for w in (" better", "worse", "improved", "worked", "went up", "went down", "nothing changed", "no change"))




WORDS = json.loads((pathlib.Path(__file__).parent / "since_wordings.json").read_text())      # the page's own part of them is read by web/e2e/assistant_unit.mjs


@pytest.mark.parametrize("q", ["what changed since the last visit", *WORDS["last"]])
def test_what_the_page_sends(q):
    assert bool(ask(q).get("since")) or q == "Any changes since then?"      # the page sends the first of these, whatever was said


@pytest.mark.parametrize("q", [f"summarize the last {n} visits" for n in ("two", "three", "four", "five")] + WORDS["visits"])
def test_the_visits_the_page_sends(q):
    assert ask(q)["last"]


# ---------- what the reviewer found (21 faults) ----------
EYLEA = "aflibercept 2 mg (Eylea)"
M3, S9 = dict(encounter_id=1, date_of_service=D(2026, 3, 10), status="signed", chief_complaint=None), dict(encounter_id=2, date_of_service=D(2026, 9, 12), status="signed", chief_complaint=None)
TWO = dict(encounters=[M3, S9], notes=[note(1, {"iop_od": "30", "iop_os": "15"}), note(2, {"iop_od": "18", "iop_os": "15"})])
EMPTY = {k: [] for k in ("medications", "problems", "allergies", "treatments", "imaging", "calls", "tasks", "appointments", "recalls")}
LV = "What changed since the last visit?"


def seen(q=LV, **k):
    return look_up.search(q, {**EMPTY, **TWO, **k}, TODAY)


def lines(x):
    return [r["text"] for g in x["since"]["groups"] for r in g["rows"]]


def test_since_we_started_is_the_first_one():
    shots = [given(SHOT, EYLEA, D(2026, m, 5), "OD") for m in (3, 4, 5, 6, 7)]
    for q in ("What changed since we started Eylea?", "What changed since we started injections?"):
        x = seen(q, treatments=shots)["since"]
        assert x["title"].endswith("Mar 5, 2026") and "Jul 5, 2026" in x["notes"][0] and "after the first one" in x["notes"][0]
    drops = [med("timolol 0.25%", "bid", since=T(2025, 1, 3), status="stopped", off=T(2026, 8, 1), by="timolol 0.5%"), med("timolol 0.5%", "bid", since=T(2026, 8, 1))]
    assert "Jan 3, 2025" in seen("What changed since we started timolol?", medications=drops)["since"]["title"]


def test_what_was_written_down_later_than_its_day_is_named():
    late = {**given("Laser trabeculoplasty (SLT)", None, D(2026, 8, 20), "OD"), "recorded_at": T(2026, 10, 1)}
    paper = scan("outside_report", "OD", T(2026, 8, 1), created_at=T(2026, 10, 1))
    for q in (LV, "What changed since October 1, 2026?"):
        got = lines(seen(q, treatments=[late], imaging=[paper]))
        assert "Written down that day: treatment of Aug 20, 2026, Laser trabeculoplasty (SLT) (right eye)" in got and any(t.startswith("Filed that day: ") and "of Aug 1, 2026, not read yet" in t for t in got), got
    got = lines(seen("What changed since January 2026?", treatments=[late], imaging=[paper]))      # both days: once
    assert len([t for t in got if "trabeculoplasty" in t]) == 1 and len([t for t in got if "not read yet" in t]) == 1


def test_the_last_visits_name_what_was_done():
    shot = {**given(SHOT, EYLEA, D(2026, 9, 12), "OD"), "encounter_id": 2}
    r = seen("Summarize the last three visits", treatments=[shot, {**given(SHOT, "bevacizumab", D(2026, 9, 12), "OD"), "removed_at": T(2026, 9, 13)}])
    first = [(x["title"], x["text"]) for x in r["visits"][0]["lines"]]
    assert ("Treatment, right eye", f"{SHOT}: {EYLEA}") in first and not any("bevacizumab" in t for _, t in first), first
    assert not any("Eylea" in x["text"] for x in r["visits"][1]["lines"])


def test_a_read_whose_pictures_changed():
    s = scan("outside_report", "OD", T(2026, 8, 1), "new tear OD", reviewed_at=T(2026, 10, 5), read_outdated_at=T(2026, 11, 1))
    got = lines(seen(imaging=[s]))
    assert any("new tear OD. Its pictures changed after that, on Nov 1, 2026" in t for t in got) and any(t.startswith("Pictures changed after they were read: ") for t in got), got


def test_between_the_last_two_visits():
    x = seen("What changed between the last two visits?", medications=[med("timolol 0.5%", "bid", since=T(2026, 5, 1), status="stopped", off=T(2026, 6, 1), why="burning")], allergies=[dict(substance="sulfa", reaction=None, severity=None, recorded_at=T(2026, 11, 1))])
    assert x["since"]["title"] == "From the signed visit of Mar 10, 2026 to the last one, Sep 12, 2026" and "Off the medication list: timolol 0.5%, bid (both eyes). burning" in lines(x) and not any("sulfa" in t for t in lines(x)), x
    assert x["since"]["eyes"][0]["lines"] == ["Pressure: 30 at that visit, not measured before, after it 18 (Sep 12, 2026)"]
    assert not seen("What changed between the last two visits?", encounters=[S9], notes=TWO["notes"][1:])["since"]["groups"]


def test_the_eyes_of_the_question():
    shots = [given(SHOT, EYLEA, D(2026, 5, 5), "OS"), given(SHOT, EYLEA, D(2026, 7, 5), "OD")]
    assert not seen("What changed in the right eye since the injection in the left eye?", treatments=shots).get("since")
    x = seen("What is new in the left eye?", treatments=shots)["since"]
    assert "Asked for the left eye. Both eyes are shown, and every entry of one eye names it." in x["notes"]
    both = seen("What changed since the injection in the left eye?", treatments=[given(SHOT, EYLEA, D(2026, 5, 5), "OU")])["since"]
    assert "(both eyes), May 5, 2026" in both["title"]


def test_a_prescription_that_must_not_be_used():
    rx = dict(kind="glasses", created_at=T(2026, 10, 1), od={"sphere": "-1.00"}, os={"sphere": "-1.00"}, reason=None)
    assert "Glasses prescription withdrawn: wrong axis" in lines(seen(prescriptions=[{**rx, "withdrawn": True, "reason": "wrong axis", "standing": {"state": "withdrawn"}}]))
    assert "Glasses prescription written. Not to be used any more: the note was corrected later" in lines(seen(prescriptions=[{**rx, "standing": {"state": "held"}}]))
    assert "Glasses prescription written" in lines(seen(prescriptions=[{**rx, "standing": {"state": None}}]))


def test_two_visits_on_one_day_keep_both_numbers():
    x = seen(encounters=[M3, {**M3, "encounter_id": 3}, S9], notes=[*TWO["notes"], note(3, {"iop_od": "52"})])["since"]
    assert "30" in x["eyes"][0]["lines"][0] and "52" in x["eyes"][0]["lines"][0]


def test_allergies_of_an_old_system_and_those_taken_off():
    a = dict(substance="sulfa", reaction="hives", severity=None, recorded_at=T(2026, 10, 1))
    assert "Brought from the old system, now on the allergies: sulfa (hives)" in lines(seen(allergies=[{**a, "source": "old system"}]))
    off = {**a, "recorded_at": T(2025, 3, 1), "removed_at": T(2026, 10, 1), "removed_reason": "entered for husband"}
    assert lines(seen("What happened in 2025?", allergies_off=[off])) == ["New allergy on the list: sulfa (hives). Not on it any more, taken off on Oct 1, 2026"]


def test_a_medicine_without_the_day_it_was_stopped():
    assert any(t.startswith("No day is written down for: Off the medication list: timolol 0.5%") for t in seen(medications=[med("timolol 0.5%", "bid", status="stopped", since=T(2025, 1, 1))])["since"]["notes"])


def test_since_the_cataract_started_is_no_operation():
    op = [given("Cataract surgery with lens implant", None, D(2026, 4, 1), "OD")]
    assert not seen("What changed since the cataract started?", treatments=op).get("since") and seen("What changed since the cataract surgery?", treatments=op)["since"]


def test_what_was_new_then_does_not_read_as_current():
    got = lines(seen(medications=[med("timolol 0.5%", "bid", since=T(2026, 10, 1), status="stopped", off=T(2026, 10, 2), why="burning"), med("latanoprost", "qhs", since=T(2026, 10, 3))]))
    assert "New on the medication list: timolol 0.5%, bid (both eyes). Not on it any more" in got and "New on the medication list: latanoprost, qhs (both eyes)" in got


# ---------- what the second reviewer found ----------
def test_since_the_oct_is_no_month():
    s = [scan("oct_macula", "OD", T(2026, 3, 10), "dry")]
    for q in ("What changed since the OCT?", "What changed after the OCT?"):
        assert not seen(q, imaging=s).get("since"), q
    assert seen("What changed since Oct?")["since"]["title"].endswith("Since Oct 1, 2026")


def test_an_entry_that_stands_again_is_not_called_gone():
    a = dict(substance="sulfa", reaction="hives", severity=None, recorded_at=T(2025, 3, 1))
    got = lines(seen("What happened in 2025?", allergies=[{**a, "recorded_at": T(2026, 1, 5)}], allergies_off=[{**a, "removed_at": T(2026, 1, 5), "removed_reason": "wrong reaction"}]))
    assert got == ["New allergy on the list: sulfa (hives). That entry was taken off on Jan 5, 2026, and sulfa is on the list now"]
    got = lines(seen(medications=[{**med("timolol 0.5%", "bid", since=T(2026, 10, 1), status="stopped", off=T(2026, 10, 2)), "med_id": "a"}, {**med("timolol 0.5%", "bid", since=T(2026, 11, 1)), "med_id": "b"}]))
    assert "New on the medication list: timolol 0.5%, bid (both eyes). That line came off, and it is on the list now" in got and "New on the medication list: timolol 0.5%, bid (both eyes)" in got


def test_two_alike_in_one_eye_are_not_both_eyes():
    slt = given("Laser trabeculoplasty (SLT)", None, D(2026, 10, 5), "OD")
    assert seen("What changed since the laser?", treatments=[slt, dict(slt)])["since"]["title"] == "Since Laser trabeculoplasty (SLT) (right eye), Oct 5, 2026"


def test_since_the_injection_is_the_newest_one():
    shots = [given(SHOT, EYLEA, d, "OD") for d in (D(2023, 3, 5), D(2026, 7, 5), D(2026, 10, 5))]
    for q in ("What changed since the Eylea injection?", "What changed since the Eylea?", "What changed since the injection?"):
        assert seen(q, treatments=shots)["since"]["title"].endswith("Oct 5, 2026"), q
    assert seen("What changed since we started Eylea?", treatments=shots)["since"]["title"].endswith("Mar 5, 2023")
    x = seen("What changed since we started Lucentis?", treatments=[given(SHOT, "ranibizumab-nuna (Byooviz)", D(2026, 10, 5), "OD")])["since"]
    assert "Lucentis itself is not on file here; this holds the same drug." in x["notes"]


def test_the_glasses_that_were_confirmed():
    rx = dict(kind="glasses", od={"sphere": "-1.00"}, os={"sphere": "-1.00"}, created_at=T(2026, 11, 20), date_of_service=D(2026, 3, 10), reason=None)
    assert "Glasses prescription of the visit of Mar 10, 2026 corrected or confirmed: still right" in lines(seen(prescriptions=[{**rx, "reason": "still right", "standing": {"state": None}}]))
    assert "Glasses prescription written. Not to be used any more: the eyes were measured again later" in lines(seen(prescriptions=[{**rx, "standing": {"state": "again"}}]))


def test_a_visit_signed_later_is_named():
    late = {**S9, "signed_at": T(2026, 10, 1)}
    got = lines(seen("What changed since September 20, 2026?", encounters=[M3, late], medications=[med("prednisolone 1%", "qid", since=T(2026, 10, 1), visit=2)]))
    assert got == ["The visit of Sep 12, 2026 was signed that day. What its note put on or took off the lists stands under Sep 12, 2026"]


def test_what_may_have_been_one_is_counted_and_has_its_eye():
    shots = [given(SHOT, EYLEA, D(2026, m, 5), "NA") for m in range(1, 9)] + [given(SHOT, EYLEA, D(2026, 9, 5), "OD")]
    n = seen("What changed since the last injection?", treatments=shots)["since"]["notes"][-1]
    assert n.startswith("May have been one as well: ") and "Aug 5, 2026" in n and n.endswith("; and 4 more.") and "eye not recorded" in n, n
    x = seen("What changed since the laser in the left eye?", treatments=[given("Laser trabeculoplasty (SLT)", None, D(2026, 5, 5), "OS"), given("Goniopuncture", None, D(2026, 10, 5), "OD")])["since"]
    assert not any("Goniopuncture" in n for n in x["notes"]), x


def test_one_laser_typed_in_by_hand_stands_at_one_visit():
    slt = given("Laser trabeculoplasty (SLT)", None, D(2026, 9, 12), "OD")
    r = seen("Summarize the last two visits", encounters=[S9, {**S9, "encounter_id": 3}], notes=[*TWO["notes"][1:], note(3, {"iop_od": "17"})], treatments=[slt])
    assert sum("trabeculoplasty" in x["text"] for v in r["visits"] for x in v["lines"]) == 1


def test_scans_whose_pictures_were_taken_off():
    s = scan("oct_macula", "OD", T(2026, 10, 1), "new fluid", no_images_left=True, read_outdated_at=T(2026, 10, 3))
    got = lines(seen(imaging=[s]))
    assert got == ["All pictures taken off after they were read: OCT of the macula (right eye) of Oct 1, 2026"]
