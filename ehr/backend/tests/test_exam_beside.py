"""What was described at an earlier visit, to stand beside today's exam (app/exam_beside.py): which questions ask for it, whose words come, from which day, and with which corrections."""
import datetime as dt
import json
import pathlib
import random
import re
import uuid

import pytest

from app import exam_beside, look_up
from app.normal_exam import BACK, FRONT, WHOLE
from app.unchanged import SHOWN
from tests.test_kinds import EMPTY
from tests.test_look_up import CHART, TODAY, V1, V2, V3, D, note

W = json.loads((pathlib.Path(__file__).parent / "exam_beside_wordings.json").read_text())
visit = lambda v, day, status="signed", at=None: dict(encounter_id=v, date_of_service=day, status=status, chief_complaint="", signed_at=at)      # noqa: E731
OLD, LAST = D(2026, 3, 10), D(2026, 11, 8)


def chart(*notes, days=((V1, D(2025, 9, 10)), (V2, OLD), (V3, LAST))):
    return {**EMPTY, "encounters": [visit(v, d) for v, d in days], "notes": list(notes)}


def beside(q, c):
    r = look_up.search(q, c, TODAY)
    assert "since" not in r and r["short"] is None and not r["missing"] and not r["dropped"] and not r["chart"] and not r["visits"] and not r["read_as"], q
    return r["beside"]


PARTS = [(q, parts) for part, qs in W["parts"].items() for q in qs for parts in [(part,)]] + [(q, {"back": BACK, "front": FRONT}[g]) for g, qs in W["groups"].items() for q in qs]


@pytest.mark.parametrize("q", W["whole"])
def test_the_whole_exam(q):
    assert exam_beside.understand(q) == (None, set())
    x = beside(q, chart(note(V1, {"lids_od": "normal"}), note(V2, {"cornea_od": "scar"}), note(V3, {"macula_od": "dry", "macula_os": "drusen", "iop_od": "14", "refraction_od": "-1.00", "assessment_text": "wet AMD"})))
    assert x == {"parts": None, "eyes": [], "on": "2026-11-08", "fields": {"macula_od": {"text": "dry", "on": "2026-11-08", "since": None}, "macula_os": {"text": "drusen", "on": "2026-11-08", "since": None}}, "amended": []}


@pytest.mark.parametrize("q, parts", PARTS)
def test_one_part_of_it(q, parts):
    assert exam_beside.understand(q) == (parts, set())
    assert beside(q, chart())["parts"] == list(parts)


@pytest.mark.parametrize("eye, q", [(e, q) for e, qs in W["eyes"].items() for q in qs])
def test_one_eye(eye, q):
    x = beside(q, chart(note(V3, {f"{k}_{e}": f"{k} {e}" for k in WHOLE for e in ("od", "os")} | {"eom": "full"})))
    assert x["eyes"] == [eye] and x["fields"] and all(k == "eom" or k.endswith(eye.lower()) for k in x["fields"])


@pytest.mark.parametrize("q", W["visit"] + ["What is different from last visit?", "What changed since the last visit?"])
def test_the_whole_visit_has_the_exam_above_what_changed_on_the_chart(q):
    r = look_up.search(q, CHART, TODAY)
    assert r["since"]["title"].startswith("Since the last signed visit here, Sep 12, 2026") and set(r["beside"]["fields"]) == {"periphery_od", "periphery_os"} and r["beside"]["amended"] == [{"on": "2026-09-12", "text": "The hole is in the LEFT eye."}]


@pytest.mark.parametrize("q", W["other"])
def test_other_questions_are_what_they_were(q):
    assert exam_beside.understand(q) is None and not exam_beside.as_visit(q)


@pytest.mark.parametrize("eye, q", [(e, q) for e, qs in W["eye_itself"].items() for q in qs])
def test_an_eye_is_more_than_its_exam(eye, q):
    """The same exam words beside a pressure of 38: the pressure has to stand there as well."""
    assert exam_beside.understand(q) is None
    r = look_up.search(q, chart(note(V2, {"macula_od": "flat", "macula_os": "flat", "iop_od": "14", "iop_os": "15"}), note(V3, {"macula_od": "flat", "macula_os": "flat", "iop_od": "38", "iop_os": "39"})), TODAY)
    assert r["beside"]["eyes"] == [eye] and list(r["beside"]["fields"]) == [f"macula_{eye.lower()}"] and eye in [e["eye"] for e in r["since"]["eyes"]]
    assert {"OD": "38", "OS": "39"}[eye] in json.dumps(r["since"], default=str) and {"OD": "14", "OS": "15"}[eye] in json.dumps(r["since"], default=str)


def test_my_last_exam_is_not_a_colleagues():
    c = chart(note(V2, {"lens_od": "mine"}), note(V3, {"lens_od": "theirs"}), note(V3, {"text": "Lens was 1+."}, "amendment", 2)) | {"me": "a"}
    for v, who in zip(c["encounters"], "aab"):
        v["provider_id"] = who
    for q in W["mine"]:
        x = beside(q, c)
        assert x["fields"]["lens_od"]["text"] == "mine" and x["mine"] and x["theirs"] == "2026-11-08" and x["on"] == "2026-03-10" and [a["on"] for a in x["amended"]] == ["2026-11-08"], q
        assert beside(q, c | {"me": "z"})["fields"] == {}
    assert beside("compare the exam with last time", c)["fields"]["lens_od"]["text"] == "theirs"
    assert look_up.search("compare today to when I last saw her", c, TODAY)["beside"]["fields"]["lens_od"]["text"] == "mine"


def test_a_correction_of_a_visit_that_left_the_part_out_stands_there_too():
    c = chart(note(V1, {"lens_od": "clear"}), note(V1, {"text": "too old"}, "amendment", 2), note(V2, {"optic_nerve_od": "0.6"}), note(V3, {"macula_od": "flat"}), note(V3, {"text": "Optic nerve right eye was 0.8, left out by mistake."}, "amendment", 2))
    assert [a["on"] for a in beside("compare the nerve with last time", c)["amended"]] == ["2026-11-08"]
    assert len(beside("compare the periphery with last time", c)["amended"]) == 2      # nothing describes it, unless a correction does


def test_a_newer_visit_without_an_exam_is_named():
    c = chart(note(V2, {"macula_od": "flat"}), note(V3, {"pupils_od": "PERRL"}))
    x = beside("compare the exam with last time", c)
    assert x["bare"] == {"on": "2026-11-08", "some": True} and list(x["fields"]) == ["macula_od"] and "bare" not in beside("compare the macula with last time", c)
    assert list(beside("compare the exam with last time", chart(note(V3, {"pupils_od": "PERRL"})))["fields"]) == ["pupils_od"]
    assert beside("compare the exam with last time", chart(note(V2, {"macula_od": "flat"})))["bare"] == {"on": "2026-11-08", "some": False}


def test_a_second_visit_of_that_day_without_an_exam_still_brings_its_correction():
    c = {**chart(note(V1, {"lens_od": "clear"}), note(V2, {}), note(V2, {"text": "Lens was 1+."}, "amendment", 2)), "encounters": [visit(V2, LAST, at="2026-11-08T20"), visit(V1, LAST, at="2026-11-08T09")]}
    x = beside("compare the exam with last time", c)
    assert x["amended"] == [{"on": "2026-11-08", "text": "Lens was 1+."}] and "bare" not in x


def test_a_part_the_last_exam_left_out_comes_from_the_visit_that_described_it_with_its_day():
    c = chart(note(V1, {"optic_nerve_od": "0.5", "optic_nerve_os": "0.5"}), note(V2, {"optic_nerve_od": "0.6"}), note(V3, {"macula_od": "dry"}))
    x = beside("compare the nerve with last time", c)
    assert x["on"] == "2026-11-08" and x["fields"] == {"optic_nerve_od": {"text": "0.6", "on": "2026-03-10", "since": None}, "optic_nerve_os": {"text": "0.5", "on": "2025-09-10", "since": None}}
    assert set(beside("compare the exam with last time", c)["fields"]) == {"macula_od"}      # the whole exam is one visit


def test_words_taken_over_keep_their_day_and_the_corrections_of_both_visits():
    c = chart(note(V2, {"macula_od": "drusen"}), note(V2, {"text": "Macula is OS, not OD."}, "amendment", 2), note(V2, {"text": "new lenses", "glasses": {}}, "amendment", 3), note(V1, {"lens_od": "clear"}), note(V1, {"text": "of no concern here"}, "amendment", 2),
              note(V3, {"macula_od": "drusen"}, unchanged={"macula_od": "2026-03-10"}), note(V3, {"text": "Cornea was clear."}, "amendment", 2), note(V3, {"billing_codes": ["92014"], "text": "codes"}, "amendment", 3))
    x = beside("did the exam change?", c)
    assert x["fields"] == {"macula_od": {"text": "drusen", "on": "2026-11-08", "since": "2026-03-10"}} and x["amended"] == [{"on": "2026-11-08", "text": "Cornea was clear."}, {"on": "2026-03-10", "text": "Macula is OS, not OD."}]


def test_visits_that_are_not_signed_do_not_count():
    c = chart(note(V1, {"lens_od": "clear"}), note(V2, {"lens_od": "cataract"}), note(V3, {"lens_od": "draft"}))
    c["encounters"] = [visit(V1, D(2025, 9, 10), "billed"), visit(V2, OLD, "cancelled"), visit(V3, LAST, "in-progress")]
    assert beside("compare the exam with last time", c)["fields"]["lens_od"] == {"text": "clear", "on": "2025-09-10", "since": None}
    c["encounters"] = []
    assert beside("compare the exam with last time", c) == {"parts": None, "eyes": [], "on": None, "fields": {}, "amended": []}


def test_two_visits_of_one_day_the_later_signature_counts():
    c = {**chart(note(V1, {"lens_od": "first"}), note(V2, {"lens_od": "second"})), "encounters": [visit(V2, LAST, at="2026-11-08T20"), visit(V1, LAST, at="2026-11-08T09")]}
    assert beside("compare the exam with last time", c)["fields"]["lens_od"]["text"] == "second"


def test_random_charts_against_a_second_count():
    rng, asked = random.Random(5), [("compare the exam with last time", None, ("od", "os")), *((qs[0], (part,), ("od", "os")) for part, qs in W["parts"].items()), ("Compare the right macula to the previous exam", ("macula",), ("od",)),
                                    ("Is the retina stable compared to last visit?", BACK, ("od", "os")), ("What is new on the left eye exam?", None, ("os",))]
    for _ in range(400):
        ids, days = [uuid.UUID(int=n + 1) for n in range(rng.randint(0, 6))], rng.sample(range(1, 900), 6)
        vs = [visit(v, D(2024, 1, 1) + dt.timedelta(days=d), rng.choice(["signed", "signed", "billed", "cancelled", "queued"])) for v, d in zip(ids, days)]
        notes = []
        for v in vs:
            f = {k: rng.choice([None, "", " ", "clear", "2+ cell", "flat."]) for k in rng.sample(SHOWN, rng.choice([0, 3, 12, len(SHOWN)]))}
            notes.append(note(v["encounter_id"], f, unchanged={k: str(rng.choice(vs)["date_of_service"]) for k in f if (f[k] or "").strip() and rng.random() < 0.2}))
            notes += [note(v["encounter_id"], {"text": f"fix {v['date_of_service']} {n}"}, "amendment", n + 2) for n in range(rng.choice([0, 0, 1, 2]))]
        rng.shuffle(notes)
        c = {**EMPTY, "encounters": rng.sample(vs, len(vs)), "notes": notes}
        real = sorted([v for v in vs if v["status"] in ("signed", "billed")], key=lambda v: v["date_of_service"])      # oldest first: the last one that has it wins
        for q, parts, eyes in asked:
            want, used, last = {}, set(), None
            none = not any(k.rsplit("_", 1)[0] in WHOLE and (x or "").strip() for v in real for n in notes if n["encounter_id"] == v["encounter_id"] and n["kind"] == "signed" for k, x in n["content"]["findings"].items())
            for v in real:
                f = next(n["content"] for n in notes if n["encounter_id"] == v["encounter_id"] and n["kind"] == "signed")
                here = {k: x.strip() for k, x in f["findings"].items() if x and x.strip()}
                exam = any(k.rsplit("_", 1)[0] in WHOLE for k in here)
                if parts is None and (exam or none and here):      # pupils alone count only where nothing else is on file
                    want = {}
                for k, x in here.items():
                    if ((exam or none) if parts is None else re.sub("_o[ds]$", "", k) in parts) and (k == "eom" or k[-2:] in eyes):
                        want[k] = {"text": x, "on": str(v["date_of_service"]), "since": f["unchanged"].get(k)}
                last = str(v["date_of_service"]) if exam else last
            first = min((w["on"] for w in want.values()), default="")
            used = {w["on"] for w in want.values()} | {w["since"] for w in want.values() if w["since"]}
            fixes = sorted(n["content"]["text"] for n in notes if n["kind"] == "amendment" for v in real if v["encounter_id"] == n["encounter_id"] and (str(v["date_of_service"]) in used or str(v["date_of_service"]) > first))
            got = beside(q, c)
            assert (got["fields"], got["on"], sorted(a["text"] for a in got["amended"])) == (want, last, fixes), (q, c)


def test_long_and_odd_input_is_quick():
    import time
    t = time.perf_counter()
    for q in ("compare the " + "macula " * 40, "did " + "the " * 70 + "exam change", "is " + "a.b/c-" * 45, "what changed " + "in the " * 40, "?" * 300, "", " , "):
        assert exam_beside.understand(q) is None or "exam change" in q
    assert time.perf_counter() - t < 1
