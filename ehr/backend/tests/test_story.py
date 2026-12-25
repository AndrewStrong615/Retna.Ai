""" "Catch me up" and "What is still open?" (app/story.py): the rows of the chart by eye and by day. Nothing on the chart is missing without a word, nothing is judged, and a question that names a part
of the record is not answered with the whole of it."""
import json
import pathlib
import random
import re

import pytest

from app import look_up, story
from tests.test_look_up import CHART, TODAY, D, T, V1, ask, med, scan
from tests.test_worked_out import _chart, given

WORDS = json.loads((pathlib.Path(__file__).parent / "story_wordings.json").read_text())      # the page's own part of them is read by web/e2e/assistant_unit.mjs


def told(q="Catch me up", **k):
    return look_up.search(q, {**CHART, **k}, TODAY)["story"]


def problem(n, text, eye="OD", status="active", since=T(2025, 1, 1), **k):
    return dict(problem_id=n, code=None, description=text, eye=eye, status=status, recorded_at=since, encounter_id=None, **k)


@pytest.mark.parametrize("q", WORDS["story"])
def test_the_whole_story(q):
    x = ask(q)
    assert x["story"] and not x["story"]["only_open"] and not x["chart"] and not x["visits"] and not x["looked_for"] and not x["worked"] and not x.get("may")


@pytest.mark.parametrize("q", WORDS["open"])
def test_what_is_open(q):
    assert told(q)["only_open"] and told(q)["open"] == told()["open"] and not told(q)["eyes"]


@pytest.mark.parametrize("q", WORDS["neither"])
def test_a_part_of_the_record_is_not_the_whole(q):
    assert not ask(q).get("story")


def test_what_the_page_takes_out_of_a_dictation_is_understood():
    for q in WORDS["taken"]:
        assert story.understand(re.split(r"\b[Cc]har(?:t|ge)[,.:] ", q)[-1]), q


def test_each_eye_by_itself():
    x = told()
    od, os = x["eyes"]
    assert od["measured"] == ["Pressure: 21 (Sep 10, 2025), 17 (Mar 10, 2026), 16* (Sep 12, 2026)"] and os["measured"] == ["Pressure: 20 (Sep 10, 2025), 16 (Mar 10, 2026), 15* (Sep 12, 2026)"] and x["star"]
    assert [e["text"] for e in od["events"]] == ["Refer to retina, Dr. Kim: done, report is back: treated with laser", "Intravitreal injection: aflibercept 2 mg (Eylea), 2 times", "timolol 0.5%, on the medication list. Came off: burning"]
    assert [(e["on"], e["until"]) for e in od["events"]] == [("2026-10-01", None), ("2026-05-05", "2026-06-05"), ("2025-09-10", "2026-03-10")]
    assert [e["on"] for e in os["events"]] == ["2026-07-05", "2025-09-10"]      # the injection that was taken off as a mistake is not there
    assert od["medicines"] == os["medicines"] == ["latanoprost 0.005%, at bedtime. On the list since Mar 10, 2026"]
    assert x["rest"]["medicines"] == ["Eliquis 5 mg, twice daily. On the list since Mar 10, 2024"] and x["rest"]["problems"] == ["Type 2 diabetes mellitus without complications. On the list since Jan 1, 2024"]
    everything = json.dumps(x)
    assert "ketorolac" not in everything and "asthma" not in everything      # mistakes
    assert x["allergies"] == ["penicillin (rash, moderate)"] and "One appointment missed or left without being seen, on Dec 1, 2026." in x["visits"]


def test_what_still_stands_open():
    assert told()["open"] == ["Not signed: the visit of Nov 2, 2026", "OCT of the macula (right eye) of Sep 12, 2026: not read yet", "Call the biller", "Return visit, not booked: due Jun 1, 2027: yearly dilated exam", "Booked: Jan 20, 2027: pressure check"]
    tasks = [dict(kind=k, status=s, title=t, eye=e, urgent=u, due_on=d, resolution=None, done_at=None) for k, s, t, e, u, d in (
        ("order", "open", "Visual field", "OU", False, D(2026, 12, 1)), ("referral", "open", "Refer to cornea, right eye", "OD", True, None), ("biller", "open", "Claim refused", None, True, None), ("order", "done", "OCT macula", "OD", False, None))]
    got = told(tasks=tasks, encounters=CHART["encounters"][:3], imaging=[scan("oct_nerve", "OD", T(2026, 3, 1), "thin", read_outdated_at=T(2026, 4, 1))], recalls=[], appointments=[],
               calls=[dict(said="red eye", answers=[], taken_at=T(2026, 12, 24), appointment_id=None, state="waiting"), dict(said="old", answers=[], taken_at=T(2026, 12, 1), appointment_id=None, state="done")])["open"]
    assert got == ["Phone call of Dec 24, 2026, not answered yet: red eye", "OCT of the optic nerve (right eye) of Mar 1, 2026: its pictures changed since it was read", "Urgent: Refer to cornea, right eye", "Visual field (both eyes), due Dec 1, 2026 (24 days ago)"]
    assert told(encounters=[dict(CHART["encounters"][3], date_of_service=TODAY)], tasks=[], imaging=[], calls=[], recalls=[], appointments=[])["open"] == []      # today's own visit is no news


def test_an_empty_list_of_allergies_is_no_answer():
    assert told(allergies=[])["allergies"] == ["none recorded, which is not the same as no known allergies"]
    assert told(allergies=[], asked={"allergies": {"known_none": True}})["allergies"] == ["the patient said there are none"]


def test_a_stage_that_changed_and_a_problem_that_ended():
    rows = [problem(1, "Glaucoma, mild", status="replaced", replaced_by=2, ended_at=T(2026, 3, 10)), problem(2, "Glaucoma, moderate", since=T(2026, 3, 10)), problem(3, "Corneal ulcer", "OS", "resolved", ended_at=T(2026, 5, 1), ended_reason="healed"), problem(4, "Iritis", status="mistake", ended_at=T(2026, 5, 1))]
    od, os = told(problems=rows, treatments=[], tasks=[], medications=[])["eyes"]
    assert od["problems"] == ["Glaucoma, moderate. On the list since Mar 10, 2026"] and [(e["on"], e["text"]) for e in od["events"]] == [("2026-03-10", "Problem list: Glaucoma, mild was changed to Glaucoma, moderate")]
    assert os["problems"] == [] and [(e["on"], e["text"]) for e in os["events"]] == [("2026-05-01", "Off the problem list: Corneal ulcer. healed")]


def test_medicines_without_a_reason_are_named_and_every_reason_is_told():
    rows = [med("Restasis", status="stopped", since=T(2025, 1, 1), off=T(2025, 6, 1)), {**med("Alphagan", status="stopped", since=T(2025, 1, 2), off=T(2025, 6, 2)), "source": "old system"},
            {**med("timolol 0.5%", "daily", status="stopped", since=T(2025, 1, 1), off=T(2025, 6, 1), why="burning"), "med_id": 1}, {**med("timolol 0.5%", "twice a day", since=T(2025, 6, 1)), "med_id": 2}]
    od = told(medications=rows, treatments=[], tasks=[], problems=[])["eyes"][0]
    assert od["quiet"] == "Alphagan (until Jun 2, 2025), Restasis (Jan 1, 2025 to Jun 1, 2025)"
    assert od["medicines"] == ["timolol 0.5%, twice a day (since Jun 1, 2025). On the list since Jan 1, 2025"]
    assert [e["text"] for e in od["events"]] == ["timolol 0.5%, daily, on the medication list. This line came off, another one stands: burning"]


def test_the_directions_of_the_line_that_stands():
    a, b = {**med("timolol 0.5%", "twice a day", since=T(2025, 1, 1)), "med_id": 1}, {**med("timolol 0.5%", "daily", status="stopped", since=T(2025, 3, 1), off=T(2025, 6, 1)), "med_id": 2}
    assert told(medications=[a, b])["eyes"][0]["medicines"] == ["timolol 0.5%, twice a day. On the list since Jan 1, 2025"]
    assert told(medications=[a, {**b, "status": "active", "stopped_at": None}])["eyes"][0]["medicines"] == ["timolol 0.5%, twice a day / daily (since Mar 1, 2025). On the list since Jan 1, 2025"]


def test_only_what_follows_and_is_the_same_is_folded():
    E, A = "aflibercept 2 mg (Eylea)", "bevacizumab 1.25 mg (Avastin)"
    rows = [given("Intravitreal injection", d, D(2026, m, 1)) for m, d in ((1, E), (2, E), (3, A), (4, E), (5, E), (6, E))]
    got = [(e["on"], e["until"], e["text"][-7:]) for e in told(treatments=rows, medications=[], tasks=[], problems=[])["eyes"][0]["events"]]
    assert got == [("2026-04-01", "2026-06-01", "3 times"), ("2026-03-01", None, "vastin)"), ("2026-01-01", "2026-02-01", "2 times")]


def test_long_rows_of_numbers():
    ids = [V1.__class__(int=50 + k) for k in range(6)]
    v = [dict(encounter_id=i, date_of_service=D(2026, 1 + k, 1), status="signed", chief_complaint="") for k, i in enumerate(ids)]
    n = [dict(encounter_id=i, version=1, kind="signed", created_at=T(2026, 1, 1), content={"findings": {"iop_od": p, "va_cc_od": a}}) for i, p, a in zip(ids, ("18", "34", "soft", "22", "15", "16"), ("20/60", "20/20", "HM", "20/40", "20/30", "20/40"))]
    got = told(encounters=v, notes=n)["eyes"][0]["measured"]
    assert got[0].startswith("Pressure: first 18 (Jan 1, 2026), highest 34 (Feb 1, 2026), lowest 15 (May 1, 2026), last 16 (Jun 1, 2026), measured 6 times. ") and "soft (Mar 1, 2026)" in got[0]
    assert got[1].startswith("Vision with correction: first 20/60 (Jan 1, 2026), best 20/20 (Feb 1, 2026), worst HM (Mar 1, 2026), last 20/40 (Jun 1, 2026), measured 6 times")


def test_no_word_of_judgement():
    fixed = pathlib.Path(story.__file__).read_text().split("def understand")[1]
    words = " ".join(re.findall(r'"([^"]*)"', fixed)).lower()
    assert not re.search(r"\b(?:improved|better|worse|stable|controlled|worked|should|recommend|normal|probably|because)\b", words)


def test_random_charts_nothing_is_missing():
    """A second account straight from the rows: every treatment is counted, every medicine and problem named, for its own eye and for no other."""
    r = random.Random(11)
    for _ in range(500):
        c = _chart(r)
        c["problems"] = [problem(k, f"Disease {k}", r.choice(["OD", "OS", "OU", "NA", None]), r.choice(["active", "resolved", "mistake"]), T(2025, 1 + r.randrange(12), 1), ended_at=T(2026, 2, 1), ended_reason=r.choice([None, "over"])) for k in range(r.randrange(5))]
        x = look_up.search("Catch me up", c, TODAY)["story"]
        for side in (*x["eyes"], {**x["rest"], "eye": None}):
            mine = lambda e: e in (side["eye"], "OU") if side["eye"] else e not in ("OD", "OS", "OU")      # noqa: B023, E731
            shots = [t for t in c["treatments"] if mine(t["eye"])]
            told_of = [e for e in side["events"] if re.match(r"Intravitreal|Laser", e["text"])]
            assert sum(int((re.search(r", (\d+) times$", e["text"]) or [0, 1])[1]) for e in told_of) == len(shots)
            assert all(any(e["on"] <= str(t["done_on"]) <= (e["until"] or e["on"]) and (t["drug"] or t["name"]) in e["text"] for e in told_of) for t in shots)
            whole = json.dumps(side)
            for p in c["problems"]:
                assert (f"{p['description']}" in whole) == (mine(p["eye"]) and p["status"] != "mistake")
                assert any(x.startswith(p["description"]) for x in side["problems"]) == (mine(p["eye"]) and p["status"] == "active")
            for m in c["medications"]:
                if mine(m["eye"]):
                    assert m["name"] in whole
                    assert m["status"] != "active" or any(x.startswith(m["name"]) for x in side["medicines"])
            days = [e["until"] or e["on"] for e in side["events"]]
            assert days == sorted(days, reverse=True)
        n = sum(1 for n in c["notes"] if n["kind"] == "signed" and n["content"]["findings"].get("iop_od"))
        first = next((m for m in x["eyes"][0]["measured"] if m.startswith("Pressure")), "")
        assert (f"measured {n} times" in first) if n > 3 else (len(re.findall(r"\(\w{3} \d", first)) == n)


def test_a_chart_with_nothing_on_it():
    none = {k: [] for k in ("encounters", "notes", "medications", "problems", "allergies", "treatments", "imaging", "calls", "tasks", "appointments", "recalls")}
    x = told(**none)
    assert x["visits"] == ["No signed visit here yet."] and x["open"] == [] and all(not e["events"] and not e["measured"] for e in x["eyes"]) and isinstance(x["rest"], dict)


def alone(**k):
    """A chart with only these rows."""
    return told(**{**{x: [] for x in ("encounters", "notes", "medications", "problems", "allergies", "treatments", "imaging", "calls", "tasks", "appointments", "recalls")}, **k})


def appointment(on, status="scheduled", reason="pressure check"):
    return dict(starts_at=on, status=status, reason=reason, encounter_id=None)


def test_a_booking_that_is_over_without_an_outcome_is_open():
    got = alone(appointments=[appointment(T(2026, 11, 3)), appointment(T(2027, 1, 20)), appointment(T(2026, 10, 1), "cancelled"), appointment(T(2026, 9, 1), "checked-in")])["open"]
    assert got == ["Was booked, and what became of it is not written down: Nov 3, 2026: pressure check", "Booked: Jan 20, 2027: pressure check"]


def test_every_state_of_a_scan():
    s = lambda n, **k: {**scan("oct_macula", "OD", T(2026, 1, n), None), **k}      # noqa: E731
    got = alone(imaging=[s(1), s(2, interpretation="dry"), s(3, interpretation="dry", read_outdated_at=T(2026, 2, 1), no_images_left=True), s(4, interpretation="dry", read_outdated_at=T(2026, 2, 1)), s(5, has_images=False), s(6, no_images_left=True), s(7, has_images=True)])
    of = "OCT of the macula (right eye) of Jan {}, 2026: {}".format
    assert got["open"] == [of(1, "not read yet"), of(3, "read, and all its pictures were taken off since"), of(4, "its pictures changed since it was read"), of(5, "no picture stored"), of(7, "not read yet")]
    assert got["scans"] == ["OCT of the macula: right eye 4 on file, the last of Jan 7, 2026"]      # 3, 5 and 6 hold no picture


def test_the_last_scan_of_each_eye_and_a_scan_without_a_day():
    v = [dict(encounter_id=V1, date_of_service=D(2025, 3, 3), status="signed", chief_complaint="")]
    got = alone(encounters=v, imaging=[scan("oct_macula", "OD", T(2026, 5, 1), "x"), scan("oct_macula", "OS", T(2024, 5, 1), "x"), scan("oct_macula", "OS", T(2023, 5, 1), "x"), {**scan("visual_field", "OS", T(2026, 6, 1), "x"), "study_at": None, "study_local": None, "encounter_id": V1},
                                           {**scan("visual_field", "OD", T(2026, 6, 1), "x"), "study_at": None, "study_local": None, "encounter_id": None, "created_at": T(2026, 6, 2)}])["scans"]
    assert got == ["OCT of the macula: right eye 1 on file, of May 1, 2026; left eye 2 on file, the last of May 1, 2024", "Visual field test: right eye 1 on file, with no date, filed Jun 2, 2026; left eye 1 on file, with no date, of the visit of Mar 3, 2025"]


@pytest.mark.parametrize("title,eye,want", [("Eyelid biopsy", "OD", "Eyelid biopsy (right eye)"), ("Dry eye testing", "OS", "Dry eye testing (left eye)"), ("OCT macula, left eye", "OS", "OCT macula, left eye"), ("OCT macula OU", "OU", "OCT macula OU (both eyes)"), ("Co-manage with Dr. Lee, OD", "OS", "Co-manage with Dr. Lee, OD (left eye)"), ("OCT macula, compare to left eye", "OD", "OCT macula, compare to left eye (right eye)"), ("Call her", None, "Call her")])
def test_a_task_keeps_its_eye(title, eye, want):
    assert alone(tasks=[dict(kind="order", status="open", title=title, eye=eye, urgent=False, due_on=None, resolution=None, done_at=None)])["open"] == [want]


def test_each_reason_stands_at_its_own_line():
    a = {**med("timolol 0.5%", "daily", status="stopped", since=T(2024, 1, 1), off=T(2024, 6, 1), why="burning"), "med_id": 1}
    b = {**med("timolol 0.5%", "twice a day", status="stopped", since=T(2024, 6, 1), off=T(2025, 6, 1)), "med_id": 2}
    od = alone(medications=[a, b])["eyes"][0]
    assert [e["text"] for e in od["events"]] == ["timolol 0.5%, daily, on the medication list. This line came off, another one followed: burning"] and od["quiet"] == "timolol 0.5% (Jan 1, 2024 to Jun 1, 2025)"      # the last stop has no reason of its own
    od = alone(medications=[{**a, "stopped_reason": None}, {**b, "status": "active", "stopped_at": None}])["eyes"][0]
    assert od["medicines"] == ["timolol 0.5%, twice a day (since Jun 1, 2024). On the list since Jan 1, 2024"] and [e["text"] for e in od["events"]] == ["timolol 0.5%, daily, on the medication list. This line came off, another one stands: no reason written"]


def test_what_was_brought_from_the_old_system_has_no_beginning_here():
    old = dict(source="old system")
    x = alone(medications=[{**med("timolol 0.5%", "daily", since=T(2026, 12, 1)), **old, "med_id": 1}, {**med("Alphagan", status="stopped", since=T(2026, 12, 1), off=T(2026, 12, 9), why="itching"), **old, "med_id": 2}], problems=[problem(1, "Glaucoma", since=T(2026, 12, 1), **old)])["eyes"][0]
    assert x["medicines"] == ["timolol 0.5%, daily. Brought from the old system"] and x["problems"] == ["Glaucoma. Brought from the old system on Dec 1, 2026"]
    assert [(e["on"], e["text"]) for e in x["events"]] == [("2026-12-09", "Alphagan, on the medication list (brought from the old system, since when is not known). Came off: itching")]


def test_a_drop_with_no_eye_and_a_tablet_with_one():
    x = alone(medications=[{**med("timolol 0.5% eye drops", "daily", eye="NA"), "med_id": 1}, {**med("Diamox 250 mg tablet", "daily", eye="OD"), "med_id": 2}])
    assert [m for m in x["rest"]["medicines"] if "timolol" in m][0].startswith("timolol 0.5% eye drops (no eye recorded)") and [m for m in x["rest"]["medicines"] if "Diamox" in m][0].startswith("Diamox 250 mg tablet (entered for the right eye)")


def test_an_injection_without_a_drug_says_so():
    assert [e["text"] for e in alone(treatments=[given("Intravitreal injection", None, D(2026, 1, 1))])["eyes"][0]["events"]] == ["Intravitreal injection, drug not recorded"]
    assert [e["text"] for e in alone(treatments=[given("Intravitreal implant", None, D(2026, 1, 1))])["eyes"][0]["events"]] == ["Intravitreal implant, drug not recorded"]


def test_a_tablet_is_named_for_the_eye_it_was_entered_for_and_no_other():
    a, b = {**med("prednisone 10 mg", "daily", eye="NA", status="stopped", since=T(2026, 1, 5), off=T(2026, 3, 5), why="dose changed"), "med_id": 1}, {**med("prednisone 10 mg", "twice a day", eye="OD", since=T(2026, 3, 5)), "med_id": 2}
    x = alone(medications=[a, b])["rest"]
    assert x["medicines"] == ["prednisone 10 mg (entered for the right eye), twice a day. On the list since Mar 5, 2026"] and [e["text"] for e in x["events"]] == ["prednisone 10 mg, on the medication list. Came off: dose changed"]
    x = alone(medications=[{**med("Diamox 250 mg", "daily", eye="OD", status="stopped", since=T(2026, 1, 5), off=T(2026, 3, 5), why="pressure fine"), "med_id": 1}, {**med("Diamox 250 mg", "daily", eye="OS", status="stopped", since=T(2026, 1, 5), off=T(2026, 3, 5), why="kidney stones"), "med_id": 2}])["rest"]
    assert sorted(e["text"] for e in x["events"]) == ["Diamox 250 mg (entered for the left eye), on the medication list. Came off: kidney stones", "Diamox 250 mg (entered for the right eye), on the medication list. Came off: pressure fine"]


def test_random_tablets_and_drops_without_an_eye():
    """Every direction that stands and every reason is there, and no eye is named that no row has."""
    r = random.Random(5)
    for _ in range(600):
        rows = [{**med(r.choice(["Diamox 250 mg", "prednisone 10 mg", "Eliquis 5 mg", "moxifloxacin 0.5%"]), f"direction {k}", eye=r.choice(["OD", "OS", "OU", "NA", None]), since=T(2025, 1 + r.randrange(12), 1)), "med_id": k} for k in range(r.randrange(1, 6))]
        for m in rows:
            if r.random() < 0.5:
                m.update(status="stopped", stopped_at=T(2026, 1 + r.randrange(6), 1), stopped_reason=f"reason {m['med_id']}")
        x = alone(medications=rows)
        mixed = rows[:]
        r.shuffle(mixed)
        assert alone(medications=mixed) == x
        for m in rows:
            whole = json.dumps(x)
            assert (m["sig"] in whole) or m["status"] != "active"
            assert (m.get("stopped_reason") or "") in whole
        for name in {m["name"] for m in rows}:
            for side, words in (("OD", "right"), ("OS", "left")):
                if f"{name} (entered for the {words} eye)" in json.dumps(x):
                    assert any(m["name"] == name and m["eye"] == side for m in rows)
        assert not [t for t in x["rest"]["medicines"] if t.startswith("moxifloxacin") and "(no eye recorded)" not in t]


def test_the_day_of_directions_is_the_day_they_began():
    both, left = {**med("timolol 0.5%", "daily", eye="OU", status="stopped", since=T(2024, 1, 1), off=T(2025, 12, 1), why="stopped for the right eye"), "med_id": 1}, {**med("timolol 0.5%", "daily", eye="OS", since=T(2025, 12, 1)), "med_id": 2}
    assert alone(medications=[both, left])["eyes"][1]["medicines"] == ["timolol 0.5%, daily. On the list since Jan 1, 2024"]
    old = [{**med("timolol 0.5%", sig, since=T(2026, 12, d)), "med_id": d, "source": "old system"} for d, sig in ((1, "daily"), (5, "twice a day"))]
    assert alone(medications=old)["eyes"][0]["medicines"] == ["timolol 0.5%, daily / twice a day. Brought from the old system"]


def test_what_stood_beside_it_did_not_follow_it():
    a, b = {**med("timolol 0.5%", "daily", status="stopped", since=T(2024, 1, 1), off=T(2025, 12, 1)), "med_id": 1}, {**med("timolol 0.5%", "twice a day", status="stopped", since=T(2024, 3, 1), off=T(2024, 4, 1), why="burning"), "med_id": 2}
    assert [e["text"] for e in alone(medications=[a, b])["eyes"][0]["events"]] == ["timolol 0.5%, twice a day, on the medication list. This line came off, another one was on the list as well: burning"]
    assert [e["text"] for e in alone(medications=[{**a, "stopped_reason": "red eye"}, {**b, "stopped_at": T(2025, 12, 1), "stopped_reason": None}])["eyes"][0]["events"]] == ["timolol 0.5%, on the medication list. Came off: red eye; no reason written at another line of it"]


def test_days_that_are_not_known():
    x = alone(problems=[problem(1, "Iritis", status="resolved", since=T(2020, 1, 1), ended_at=None)], asked={"allergies": {"known_none": True, "asked_on": D(2024, 2, 1)}})
    assert x["eyes"][0]["events"][0]["text"] == "Off the problem list (when is not recorded, this is the day it was put on): Iritis" and x["allergies"] == ["the patient said there are none, asked Feb 1, 2024"]
