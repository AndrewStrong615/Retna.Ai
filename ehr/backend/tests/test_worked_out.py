"""Answers worked out of the patient's own measurements (app/worked_out.py): it counts, names the day and the event it took, and concludes nothing."""
import datetime as dt
import random
import re

import pytest

from app import look_up, over_time, worked_out
from tests.test_look_up import CHART, D, T, V1, V2, V3, med, note

TODAY = D(2026, 12, 25)


def given(name, drug, on, eye="OD", **k):
    return dict(name=name, drug=drug, note=None, done_on=on, eye=eye, removed_at=None, recorded_at=T(2025, 1, 1), **k)


SLT = given("Laser trabeculoplasty (SLT)", None, D(2026, 3, 10))
SHOT = "Intravitreal injection"


def ask(q, **k):
    return look_up.search(q, {**CHART, "treatments": [*CHART["treatments"], SLT], **k}, TODAY)


def lines(q, eye="OD", block=0, **k):
    w = ask(q, **k)["worked"]
    side = next((e for e in (w or {"eyes": []})["eyes"] if e["eye"] == eye), None)
    return side and [side["blocks"][block]["title"], *side["blocks"][block]["lines"]]


BEFORE = ["What was the pressure before the laser?", "What was her IOP right before the SLT in the right eye?", "Did the pressure go down after the laser?", "pressure before and after the laser", "What happened to the pressure after the laser?",
          "How has the pressure been since her laser?", "Did the laser lower the pressure?", "how did the pressure respond to the SLT", "What was the pressure on the day of the laser?", "Can you tell me what the pressure was before the laser, right eye?"]


@pytest.mark.parametrize("q", BEFORE)
def test_before_and_after_a_laser(q):
    assert lines(q) == ["Laser trabeculoplasty (SLT), Mar 10, 2026", "Before: 21 (Sep 10, 2025)", "That day: 17 (Mar 10, 2026)", "After: 16* (Sep 12, 2026)",
                        "Also since then: latanoprost 0.005% on the list Mar 10, 2026; timolol 0.5% off the list Mar 10, 2026; Intravitreal injection: aflibercept 2 mg (Eylea), 2 times from May 5, 2026 to Jun 5, 2026"]
    assert ask(q)["worked"]["star"] and lines(q, "OS") is None      # that eye had no laser


@pytest.mark.parametrize("q", ["What was the pressure when timolol was stopped?", "pressure after stopping timolol", "pressure since she came off timolol", "did the pressure go up after we stopped timolol", "pressure after Timoptic was stopped"])
def test_after_a_drop_was_stopped(q):
    got = [x for x in lines(q) if x != "Timoptic itself is not on file here; this holds the same drug"]
    assert ("Timoptic" in q) == (len(got) < len(lines(q)))
    assert got[:4] == ["timolol 0.5%: off the list Mar 10, 2026", "Before: 21 (Sep 10, 2025)", "That day: 17 (Mar 10, 2026)", "After: 16* (Sep 12, 2026)"]


@pytest.mark.parametrize("q", ["What was the pressure on timolol?", "pressure while she was on timolol", "pressure while using timolol drops", "pressure during timolol"])
def test_while_a_drop_was_listed(q):
    assert lines(q) == ["timolol 0.5%: on the list since Sep 10, 2025, until Mar 10, 2026", "That day: 21 (Sep 10, 2025)", "While it was listed: 17 (Mar 10, 2026)", "Also in that time: Laser trabeculoplasty (SLT) Mar 10, 2026; latanoprost 0.005% on the list Mar 10, 2026"]


def test_the_number_of_the_first_day_is_not_the_highest_on_it():
    assert lines("highest pressure on timolol")[1] == "Highest while it was listed, after the first day: 17 (Mar 10, 2026), measured 1 time"      # 21 was the reason to begin it
    assert lines("highest pressure since the laser")[1] == "Highest after that day: 16* (Sep 12, 2026), measured 1 time"
    assert lines("highest pressure before the laser")[1] == "Highest before that day: 21 (Sep 10, 2025), measured 1 time"


def test_a_drop_brought_over_has_no_beginning():
    old = {**med("timolol 0.5%", "twice a day", since=T(2025, 9, 10)), "source": "old system"}
    assert lines("pressure before timolol", medications=[old])[:3] == ["timolol 0.5%: brought from the old system Sep 10, 2025", "When it was begun is not known", "That day: 21 (Sep 10, 2025)"]
    assert "timolol" not in (lines("pressure since the laser", medications=[{**old, "recorded_at": T(2026, 5, 1)}])[-1])      # the day it was brought over is no day on which something changed


def test_which_one_was_meant_is_said():
    more = {"treatments": [*CHART["treatments"], SLT, {**SLT, "done_on": D(2025, 10, 1)}]}
    assert lines("pressure before the first laser", **more)[:2] == ["Laser trabeculoplasty (SLT), Oct 1, 2025, the first of 2", "Before: 21 (Sep 10, 2025)"]
    assert lines("pressure before the laser", **more)[0] == lines("pressure before the last laser", **more)[0] == "Laser trabeculoplasty (SLT), Mar 10, 2026, the last of 2"
    assert lines("pressure before the injections")[0] == "Intravitreal injection: aflibercept 2 mg (Eylea), May 5, 2026, the first of 2"
    twice = [med("timolol 0.5%", status="stopped", since=T(2025, 9, 10), off=T(2025, 12, 1)), med("timolol 0.25%", since=T(2026, 3, 10))]
    assert [lines("pressure on timolol", block=k, medications=twice)[0] for k in (0, 1)] == ["timolol 0.5%: on the list since Sep 10, 2025, until Dec 1, 2025, the first of 2", "timolol 0.25%: on the list since Mar 10, 2026, the last of 2"]


def test_what_may_have_been_one_is_named_and_not_counted():
    t = {"treatments": [given(SHOT, "bevacizumab 1.25 mg (Avastin)", D(2026, 1, 5)), given("Beovu", None, D(2026, 2, 5)), given(SHOT, "bevacizumab 1.25 mg (Avastin)", D(2026, 3, 9)), given("Injection", "Eylea", D(2026, 4, 9), "NA")]}
    assert lines("how far apart were the injections", **t) == ["2 injections into this eye", "Not counted: Injection: Eylea, eye not recorded Apr 9, 2026",
                                                              "Mar 9, 2026: Intravitreal injection: bevacizumab 1.25 mg (Avastin), 63 days after the one before (9 weeks); in between Beovu Feb 5, 2026", "Jan 5, 2026: Intravitreal injection: bevacizumab 1.25 mg (Avastin)"]
    assert lines("pressure before the last injection", **t)[-1] == "Not counted: Beovu Feb 5, 2026, Injection: Eylea, eye not recorded Apr 9, 2026"
    only = {"treatments": [given("Beovu", None, D(2026, 2, 5))]}
    assert lines("pressure before the injection", **only) == ["No injection into the eye with this eye and a day on file", "Not counted: Beovu Feb 5, 2026"]
    assert lines("days between her Avastin injections", treatments=[*t["treatments"][:1], given(SHOT, "aflibercept 2 mg (Eylea)", D(2026, 2, 1)), t["treatments"][2]])[1].endswith("63 days after the one before (9 weeks); in between Intravitreal injection: aflibercept 2 mg (Eylea) Feb 1, 2026")


@pytest.mark.parametrize("q, said", [("Was the pressure ever above 18?", "1 of 3 pressures of signed visits: 21 (Sep 10, 2025)"), ("when was the IOP over 30", "0 of 3 pressures of signed visits"), ("How many times was the pressure below 17?", "1 of 3 pressures of signed visits: 16* (Sep 12, 2026)"),
                                     ("has the pressure ever been higher than 16 since January", "1 of 2 pressures of signed visits of that time: 17 (Mar 10, 2026)"), ("was the pressure at least 21", "1 of 3 pressures of signed visits: 21 (Sep 10, 2025)")])
def test_above_a_number(q, said):
    r = ask(q)
    assert lines(q)[1] == said and not r["dropped"] and not r["missing"]


def test_a_time():
    assert lines("highest pressure since January") == ["Pressure of that time", "Highest: 17 (Mar 10, 2026)", "17 (Mar 10, 2026), 16* (Sep 12, 2026)"]
    assert lines("pressures in 2025", "OS") == ["Pressure of that time", "20 (Sep 10, 2025)"] and lines("vision in 2025") == ["Pressure of that time".replace("Pressure", "Vision"), "Not measured at a signed visit of that time"]


def test_both_kinds_of_vision_keep_their_names():
    sees = [note(V1, {"va_cc_od": "20/40"}), note(V2, {"va_sc_od": "20/100"}), note(V3, {"va_cc_od": "20/25 -2", "va_sc_od": "HM"})]
    x = lines("best vision since the laser", notes=sees)
    assert x[1:6] == ["Best after that day: 20/25 -2 with correction (Sep 12, 2026), measured 1 time", "Best after that day: HM without correction (Sep 12, 2026), measured 1 time", "Before: 20/40 with correction (Sep 10, 2025)", "That day: 20/100 without correction (Mar 10, 2026)",
                      "After: 20/25 -2 with correction, HM without correction (Sep 12, 2026)"]


# one word that is none of ours, another meaning, or nothing on file: nothing is worked out, and the entries are shown as ever
@pytest.mark.parametrize("q", ["pressure on no timolol", "pressure without timolol", "What was the blood pressure before the laser?", "pressure before Vabysmo", "vision before Restasis", "Was the laser before the pressure went up because of steroids?", "highest vision since the laser",
                               "Why was the pressure high before the laser?", "What was the pressure before the laser in 2024?", "Was the vision ever above 20?", "What did we say about the pressure before the laser?", "pressure before breakfast", "Was the pressure not measured after the laser?", "pressure", "What is her pressure?"])
def test_anything_else_is_left_to_the_entries(q):
    assert ask(q)["worked"] is None


def test_no_word_of_judgement():
    said = " ".join(x for q in BEFORE for x in lines(q)).lower()
    assert not re.search(r"\b(?:yes|no|worked|because|improved|better|worse|should|normal|controlled|responded)\b", said)


def _chart(r):
    day = lambda: TODAY - dt.timedelta(days=r.randrange(1, 900))      # noqa: E731
    visits = sorted({day() for _ in range(r.randrange(0, 14))})
    ids = [V1.__class__(int=100 + k) for k in range(len(visits))]
    v = lambda: r.choice([str(r.randrange(6, 45)), str(r.randrange(6, 45)), None, "14.5", "soft"])      # noqa: E731
    notes = [note(i, {"iop_od": v(), "iop_os": v(), "va_cc_od": r.choice([None, "20/20", "20/60 -1", "CF 3 FT"])}) for i in ids]
    notes += [note(i, {"text": "x"}, "amendment", 2) for i in ids if r.random() < 0.15]
    shots = [given(SHOT, r.choice(["aflibercept 2 mg (Eylea)", "bevacizumab 1.25 mg (Avastin)"]), day(), r.choice(["OD", "OS", "OU", "NA"])) for _ in range(r.randrange(0, 6))]
    lasers = [given("Laser trabeculoplasty (SLT)", None, day(), r.choice(["OD", "OS", "OU"])) for _ in range(r.randrange(0, 3))]
    meds = []
    for _ in range(r.randrange(0, 4)):
        a, b = sorted((day(), day()))
        off = r.random() < 0.6
        meds.append({**med(r.choice(["timolol 0.5%", "latanoprost 0.005%"]), "x", r.choice(["OD", "OS", "OU"]), "stopped" if off else "active", T(a.year, a.month, a.day), T(b.year, b.month, b.day) if off else None), "med_id": r.random()})
    return {**CHART, "encounters": [dict(encounter_id=i, date_of_service=d, status="signed", chief_complaint="") for i, d in zip(ids, visits)], "notes": notes, "treatments": shots + lasers, "medications": meds}


def _said(x):      # "17* (Sep 12, 2026)" -> [(day, "17*")]
    return [(dt.datetime.strptime(d, "%b %d, %Y").date(), v) for v, d in re.findall(r"([\w.*/ -]+?) \((\w{3} \d+, \d{4})\)", x)]


def test_random_charts_against_a_second_count():
    """Every number that is given is counted once more straight from the notes: right eye, right side of the day, none left out."""
    r, seen = random.Random(7), 0
    for _ in range(600):
        c, eye = _chart(r), r.choice(["OD", "OS"])
        name = "right eye" if eye == "OD" else "left eye"
        on = {e["encounter_id"]: e["date_of_service"] for e in c["encounters"]}
        fixed = {n["encounter_id"] for n in c["notes"] if n["kind"] == "amendment"}
        truth = sorted((on[n["encounter_id"]], n["content"]["findings"][f"iop_{eye.lower()}"] + ("*" if n["encounter_id"] in fixed else "")) for n in c["notes"] if n["kind"] == "signed" and n["content"]["findings"].get(f"iop_{eye.lower()}"))
        lasers = sorted(t["done_on"] for t in c["treatments"] if "SLT" in t["name"] and t["eye"] in (eye, "OU"))
        w = look_up.search(f"What was the pressure before the first laser, {name}?", c, TODAY)["worked"]
        assert bool(w) == bool(lasers)
        if w:
            seen += 1
            title, got = w["eyes"][0]["blocks"][0]["title"], w["eyes"][0]["blocks"][0]["lines"]
            assert w["eyes"][0]["eye"] == eye and f"{lasers[0]:%b} {lasers[0].day}, {lasers[0].year}" in title
            row = lambda k: next((_said(x) for x in got if x.startswith(k)), [])      # noqa: B023, E731
            before, after = [t for t in truth if t[0] < lasers[0]], [t for t in truth if t[0] > lasers[0]]
            strip = lambda rows: [(d, v.split(": ")[-1].strip()) for d, v in rows]      # noqa: E731
            assert strip(row("Before")) == before[-1:] and strip(row("That day")) == [t for t in truth if t[0] == lasers[0]]
            assert len(after) > worked_out.MOST or strip(row("After")) == after
            if len(after) > worked_out.MOST:
                ns = [float(v.strip("*")) for _, v in after if v[0].isdigit()]
                long = " ".join(got)
                assert f"{len(after)} times" in long and (not ns or f"Highest: {max(ns):g}" in long.replace(".0", "") and f"Lowest: {min(ns):g}" in long.replace(".0", ""))
        n = r.randrange(8, 40)
        numbers = [float(v.strip("*")) for _, v in truth if v[0].isdigit()]
        x = look_up.search(f"Was the pressure ever above {n} in the {name}?", c, TODAY)["worked"]["eyes"][0]["blocks"][0]["lines"][0]
        assert x.startswith(f"{sum(a > n for a in numbers)} of {len(numbers)} ") if numbers else x == "Not measured at a signed visit" if not truth else x.startswith("Without a number to compare: ")
        shots = sorted(t["done_on"] for t in c["treatments"] if t["name"] == SHOT and t["eye"] in (eye, "OU"))
        w = look_up.search(f"injection intervals {name}", c, TODAY)["worked"]
        if shots:
            got = [int(m) for m in re.findall(r"(\d+) days after", " ".join(reversed([x for x in w["eyes"][0]["blocks"][0]["lines"]])))]
            assert got == [(b - a).days for a, b in zip(shots, shots[1:])][-9:]
    assert seen > 150


def test_words_thrown_together_are_quick_and_harmless():
    r, bag = random.Random(3), "pressure vision before after the laser injection first last timolol went down up since on stopped above 20 highest when was how far apart between and not left eye shots started".split()
    begun = dt.datetime.now()
    for _ in range(4000):
        worked_out.work_out(" ".join(r.choice(bag) for _ in range(r.randrange(1, 14))), None, None, None, CHART, TODAY)
    assert (dt.datetime.now() - begun).total_seconds() < 20


def _of(q, visits, given=(), drops=()):
    """The blocks of the right eye, from rows as over_time.build makes them."""
    day = lambda on, v, star=False: {"on": on, "iop": v if v[0] != "2" or "/" not in v else None, "va_cc": None, "va_sc": None, "corrected": star}      # noqa: E731
    rows = [{**day(*x[:1], x[1], *x[2:]), **({"iop": None, "va_cc": x[1]} if "/" in x[1] or x[1][:2] in ("CF", "HM") else {})} for x in visits]
    data = {"visits": rows, "given": [{"on": on, "name": n, "drug": d, "no_eye": False} for on, n, d in given], "drops": [{"name": n, "since": a, "until": b, "known": True, "no_eye": False, "kind": "drop"} for n, a, b in drops]}
    real, worked_out.over_time.build = worked_out.over_time.build, lambda chart, today: {"OD": data, "OS": {"visits": [], "given": [], "drops": []}}
    try:
        w = worked_out.work_out(q, "OD", None, None, {}, TODAY)
    finally:
        worked_out.over_time.build = real
    return " # ".join(b["title"] + " | " + " / ".join(b["lines"]) for e in w["eyes"] for b in e["blocks"]) if w else ""


EYLEA = [(on, SHOT, "Eylea") for on in ("2024-01-05", "2024-02-05", "2024-03-05", "2026-09-01")]
SEEN = [("2024-01-05", "20/200"), ("2025-01-05", "20/50"), ("2026-08-01", "20/25"), ("2026-10-01", "20/20")]


@pytest.mark.parametrize("q", ["vision when we started Eylea", "vision since Eylea was started", "vision before starting Eylea", "best vision since starting Eylea", "did the vision improve with Eylea", "BCVA before the first shot", "vision since starting the injection"])
def test_the_start_of_a_drug_is_its_first_injection(q):
    assert _of(q, SEEN, EYLEA).startswith(f"{SHOT}: Eylea, Jan 5, 2024, the first of 4 |") and "That day: 20/200" in _of(q, SEEN, EYLEA)


def test_two_that_may_be_meant_are_both_shown():
    x = _of("vision before Eylea", SEEN, EYLEA)
    assert "Sep 1, 2026, the last of 4 | Before: 20/25" in x and "Jan 5, 2024, the first of 4 | Before: not measured" in x
    x = _of("pressure before the laser", [("2024-01-01", "40"), ("2024-02-01", "22")], [("2024-01-15", "SLT", None), ("2024-03-01", "YAG capsulotomy", None)])
    assert "YAG capsulotomy, Mar 1, 2024, the last of 2 | Before: 22" in x and "SLT, Jan 15, 2024, the first of 2 | Before: 40" in x


def test_one_height_keeps_the_words_of_each_day():
    x = _of("worst vision since the laser", [("2024-01-05", "CF 1 FT", True), ("2024-06-05", "CF 5 FT"), ("2025-01-05", "20/400")], [("2023-01-01", "SLT", None)])
    assert "Worst after that day: CF 1 FT* with correction (Jan 5, 2024), CF 5 FT with correction (Jun 5, 2024), measured 3 times" in x


def test_a_pressure_without_a_number_is_named():
    odd = [("2024-01-01", "soft"), ("2025-01-01", "14"), ("2026-01-01", "34")]
    assert _of("was the pressure ever above 30", odd[:1]) == "Pressure above 30 | Without a number to compare: soft (Jan 1, 2024)"
    assert "0 of 2 pressures" in _of("was the pressure ever below 10", odd) and "soft (Jan 1, 2024)" in _of("was the pressure ever below 10", odd)


def test_since_a_drop_was_started_goes_on_after_it():
    rows, drop = [("2025-01-01", "22"), ("2025-03-01", "15"), ("2025-09-01", "38")], [("timolol 0.5%", "2025-02-01", "2025-06-01")]
    x = _of("highest pressure since timolol was started", rows, (), drop)
    assert "Highest after that day: 38" in x and "While it was listed: 15" in x and "After it was off the list: 38 (Sep 1, 2025)" in x
    assert "38" not in _of("highest pressure on timolol", rows, (), drop) and "Highest while it was listed, after the first day: 15" in _of("highest pressure on timolol", rows, (), drop)
    assert _of("lowest pressure on just timolol", rows, (), drop) == "" and _of("lowest pressure on timolol alone", rows, (), drop) == ""


def test_both_sides_of_a_laser_and_other_operations():
    rows = [("2024-01-01", "40"), ("2024-02-01", "22"), ("2024-05-01", "15"), ("2024-06-01", "18")]
    x = _of("highest pressure before and after the laser", rows, [("2024-03-01", "SLT", None)])
    assert "Highest before that day: 40" in x and "Highest after that day: 18" in x
    assert _of("highest pressure around the laser", rows, [("2024-03-01", "SLT", None)]) == ""
    assert _of("pressure before the last surgery", rows, [("2023-01-01", "Cataract surgery", None), ("2024-03-01", "Goniotomy", None)]).startswith("Goniotomy, Mar 1, 2024, the last of 2 | Before: 22")
    assert "Not counted: Something new Mar 1, 2024" in _of("pressure before the last surgery", rows, [("2023-01-01", "Cataract surgery", None), ("2024-03-01", "Something new", None)])
    assert _of("pressure before the yag cap", rows, [("2024-01-15", "YAG capsulotomy", None), ("2024-03-01", "Laser peripheral iridotomy (YAG)", None)]).startswith("YAG capsulotomy, Jan 15, 2024 | Before: 40")


@pytest.mark.parametrize("q", ["Tmax", "max IOP", "how high did the pressure get", "highest pressure"])
def test_the_highest_of_all(q):
    assert _of(q, [("2024-01-01", "40"), ("2024-02-01", "22")]).startswith("Pressure of the signed visits | Highest: 40 (Jan 1, 2024)")


@pytest.mark.parametrize("q", ["last pressure before the laser", "first pressure after the laser", "how much did the pressure drop after the laser", "pressure the day after the laser", "IOP >30", "any pressures above 30", "when was the pressure last above 30"])
def test_more_ordinary_wordings(q):
    assert _of(q, [("2024-01-01", "40"), ("2024-05-01", "15")], [("2024-03-01", "SLT", None)])


def test_the_eye_of_the_laser_is_not_the_eye_of_the_number():
    assert ask("pressure in the left eye after the laser in the right eye")["worked"] is None
    assert ask("pressure in the right eye after the laser")["worked"]


DROP = "timolol 0.5%"


def test_the_same_drug_as_a_drop_and_as_an_implant():
    rows, drop, shot = [("2024-01-10", "16"), ("2024-06-10", "35"), ("2025-02-10", "18")], [("dexamethasone 0.1%", "2024-03-01", "2024-07-01")], [("2025-01-10", SHOT, "dexamethasone")]
    x = _of("highest pressure since starting dexamethasone drops", rows, shot, drop)
    assert "Highest after that day: 35" in x and "Intravitreal injection: dexamethasone, Jan" not in x.split("Also")[0]
    x = _of("pressure before dexamethasone", rows, shot, drop)
    assert "Jan 10, 2025 | Before: 35" in x and "on the list since Mar 1, 2024, until Jul 1, 2024 | Before: 16" in x


def test_every_time_a_drop_stood_on_the_list_counts():
    rows = [("2022-03-01", "38")] + [(f"202{y}-03-01", "30") for y in (3, 4, 5)] + [("2026-03-01", "20")]
    drops = [(DROP, f"202{y}-02-01", f"202{y}-04-01") for y in (2, 3, 4, 5, 6)]
    x = _of("highest pressure on timolol", rows, (), drops)
    assert x.startswith("timolol: 5 times on the list | Highest while it was listed, after each first day: 38 (Mar 1, 2022), measured 5 times")
    assert "Highest after that day: 38" in _of("highest pressure since starting timolol", rows, (), drops) and "the first of 5" in _of("highest pressure since starting timolol", rows, (), drops)


def test_a_brand_on_file_is_that_brand():
    shots = [("2023-02-10", SHOT, "ranibizumab (Lucentis)"), ("2023-04-10", SHOT, "ranibizumab (Lucentis)"), ("2025-01-10", SHOT, "ranibizumab implant (Susvimo)")]
    assert _of("vision since switching to Susvimo", SEEN, shots).startswith(f"{SHOT}: ranibizumab implant (Susvimo), Jan 10, 2025 |")
    assert _of("vision since starting ranibizumab", SEEN, shots).startswith(f"{SHOT}: ranibizumab (Lucentis), Feb 10, 2023, the first of 3")
    assert "Byooviz itself is not on file here" in _of("vision since starting Byooviz", SEEN, shots)


def test_stopped_only_when_nothing_of_it_went_on():
    rows = [("2023-01-01", "30"), ("2023-06-01", "17")]
    x = _of("pressure after stopping latanoprost", rows, (), [("Xalatan", "2022-01-01", "2023-03-01"), ("latanoprost 0.005%", "2023-03-01", None)])
    assert "Not counted: Xalatan (it went on as latanoprost 0.005%), off the list Mar 1, 2023" in x and "17" not in x
    assert "After: 17" in _of("pressure after stopping Xalatan", rows, (), [("Xalatan", "2022-01-01", "2023-03-01"), ("latanoprost 0.005%", "2023-03-01", None)])


def test_injections_beside_the_eye_and_those_nobody_can_place():
    ken = [(on, "Sub-Tenon injection", "triamcinolone (Kenalog)") for on in ("2023-01-10", "2023-04-10")]
    assert "2 injections of kenalog, this eye" in _of("how far apart were the Kenalog injections", (), ken) and "90 days after" in _of("how often does she get Kenalog", (), ken)
    assert _of("how often does she get timolol", (), (), [(DROP, "2023-01-01", None)]) == ""
    x = _of("vision before the first Avastin", SEEN, [("2023-02-10", SHOT, None), ("2023-06-10", SHOT, "Avastin")])
    assert "Not counted: Intravitreal injection, drug not recorded Feb 10, 2023" in x
    x = _of("how far apart were the injections", (), [("2023-03-10", "Injection", "Avastin"), ("2023-06-10", SHOT, "Avastin"), ("2023-07-10", SHOT, "Avastin")])
    assert "2 injections into this eye" in x and "Not counted: Injection: Avastin Mar 10, 2023" in x


def test_smaller_ones_of_the_second_review():
    rows = [("2023-01-01", "12"), ("2023-07-01", "18"), ("2023-12-01", "soft")]
    lasers = [("2023-02-10", "Argon laser trabeculoplasty", None), ("2023-08-10", "Laser trabeculoplasty (SLT)", None)]
    assert _of("pressure before the first SLT", rows, lasers).startswith("Laser trabeculoplasty (SLT), Aug 10, 2023 | Before: 18")
    assert "Argon laser trabeculoplasty, Feb 10, 2023, the first of 2" in _of("pressure before the laser trabeculoplasty", rows, lasers)
    assert "Without a number to compare: soft (Dec 1, 2023)" in _of("highest pressure after the SLT", rows, lasers)
    assert "Worst after that day: 20/1000" in _of("worst vision after the vitrectomy", [("2024-01-01", "20/40"), ("2024-02-01", "20/1000")], [("2023-01-01", "Vitrectomy", None)])
    assert "That day: not measured at a signed visit" in _of("pressure on the day of the SLT", rows, lasers)
    assert _of("How high is the pressure?", rows) == "" and _of("Is the pressure above 20?", rows) == "" and _of("is the pressure ever above 17", rows)
    w = ask("What was the pressure right when we started timolol?")["worked"]
    assert w and {e["eye"] for e in w["eyes"]} == {"OD", "OS"}


@pytest.mark.parametrize("q", ["when was the pressure highest", "highest pressure on record", "highest pressure she's had", "was the pressure ever 30 or higher", "was the pressure ever over thirty", "pressure ever above twenty five", "pre-laser IOP", "IOP post SLT",
                              "how many weeks apart are the injections", "what's the interval between injections", "pressure at the first injection"])
def test_and_more_ordinary_wordings(q):
    assert _of(q, [("2024-01-01", "40"), ("2024-05-01", "15")], [("2024-03-01", "SLT", None), ("2024-03-02", SHOT, "Avastin"), ("2024-04-02", SHOT, "Avastin")])


@pytest.mark.parametrize("q", ["pressure without drops", "pressure at home", "average pressure after the laser", "pressure in the morning", "pressure in the 30s", "pressure in clinic after the laser", "difference in pressure after the laser", "pressure except after the laser"])
def test_a_word_that_changes_the_question_leaves_it_to_the_entries(q):
    assert _of(q, [("2024-01-01", "40"), ("2024-05-01", "15")], [("2024-03-01", "SLT", None)]) == ""
