"""An empty assessment or plan is filled from the words behind its own spoken heading (app/spoken_headings.py)."""
import json
import time
from pathlib import Path

import pytest

from app import coverage, returns, scribe, spoken_headings as sh

SPOKEN = json.loads((Path(__file__).parent / "spoken_visits.json").read_text())


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("SCRIBE_PROVIDER", "mock")


def test_spoken_visits_get_what_was_said_behind_the_heading():
    """14 visits spoken by a computer voice, as the speech engine wrote them (audit of 2026-12-23): 7 of them had an assessment before."""
    for v in SPOKEN:
        d = scribe.structure(v["say"], {})
        assert ((d.findings.assessment_text, d.findings.plan_text) == (v["assessment"], v["plan"])), v["name"]


def test_words_are_the_physicians_own():
    for v in SPOKEN:
        for said in sh.read(v["say"]).values():
            assert said in v["say"]


@pytest.mark.parametrize("said, want", [
    ("Macula flat OU, assessment, cataract OD, plan, observe, return in 6 months.", ("cataract OD", "observe, return in 6 months")),
    ("Lens clear both eyes assessment, dry eye.", ("dry eye", None)),
    ("Optic nerve OD.7, OS.7 Assessment, glaucoma.", ("glaucoma", None)),
    ("Assessment is mild dry eye. The plan is to continue tears.", ("mild dry eye", "continue tears")),
    ("Assessment: dry AMD. Stable. Plan: AREDS.", ("dry AMD. Stable", "AREDS")),
    ("Assessment: 1. Glaucoma OD. 2. Cataract OS. Plan: observe.", ("1. Glaucoma OD. 2. Cataract OS", "observe")),
    ("Assessment and plan: glaucoma OU. Continue latanoprost. Return in 4 months.", ("glaucoma OU", "Continue latanoprost. Return in 4 months")),
    ("Assessment right eye: wet AMD. Assessment left eye: dry AMD.", ("Assessment right eye: wet AMD\nAssessment left eye: dry AMD", None)),
    ("Assessment, glaucoma, at target, clam, continue latanoprost.", ("glaucoma, at target", "continue latanoprost")),
    ("Stable since last visit, assessment, glaucoma, plan, observe.", ("glaucoma", "observe")),
    ("Assessment: dry eye. Exam: cornea clear both eyes. Plan: tears.", ("dry eye", "tears")),
    # what is ordered ends an assessment without a "plan"; it is not moved there
    ("Assessment, wet AMD left eye. We injected Eylea today. Return in 6 weeks.", ("wet AMD left eye. We injected Eylea today", None)),
])
def test_read(said, want):
    got = sh.read(said)
    assert (got.get("assessment_text"), got.get("plan_text")) == want


@pytest.mark.parametrize("said", [
    "Cornea clear both eyes. Continue latanoprost. Return in 4 months.",                 # no heading at all
    "We went over the findings, assessment, plan, and risks. Return in 6 months.",       # talk about them
    "The assessment, plan, risks and benefits were discussed with her.",
    "Assessment and plan were reviewed with the patient.",
    "Here for glaucoma assessment, pressure 14 both eyes.",
    "No change in plan, return in 3 months.", "She understands the plan, return in 4 weeks.",
    "Assessment of the angle was difficult.", "Impression of a small tear temporally.", "Plan B is surgery.",
    "Her plan is to move to Florida.", "Dr. Smith's assessment: cataract.",              # somebody else's
    "Last visit. Assessment: cataract. Plan: observe.", "Last visit, assessment, ocular hypertension, plan, observe.",
    "Assessment: cataract. Actually, assessment, dry eye both eyes.",                    # said again: which one stands is not known
    "If the pressure is up, plan, laser.",
    "Pressure fine, clam, continue latanoprost.",                                        # no assessment before it
    "Assessment.", "",
])
def test_nothing_without_a_sure_heading(said):
    assert sh.read(said) == {}


def _draft(**text):
    d = scribe._mock("")
    for k, v in text.items():
        setattr(d.findings, k, v)
    return d


def test_what_stands_there_is_never_touched():
    d = _draft(assessment_text="typed by the model")
    sh.fill(d, "OU, assessment, dry eye, plan, tears.")
    assert (d.findings.assessment_text, d.findings.plan_text) == ("typed by the model", "tears")


def test_another_speakers_heading_does_not_count():
    d = _draft()
    sh.fill(d, "patient: Assessment, I need glasses.\nphysician: Assessment, dry eye.")
    assert d.findings.assessment_text == "dry eye"


def test_an_exam_finding_said_later_stays_in_the_exam():
    d = scribe.structure("Assessment: cataract OD. Macula OU flat. Plan: observe.", {})
    assert (d.findings.macula_od, d.findings.assessment_text) == ("flat", "cataract OD")


@pytest.mark.parametrize("follow_up, plan, want", [
    ("continue AREDS, return in six months", "continue AREDS, return in six months", "return in six months"),
    ("dry eye both eyes, plan, tears, return in 3 weeks for pressure, then in 4 months", "tears, return in 3 weeks for pressure, then in 4 months", "return in 3 weeks for pressure, then in 4 months"),
    ("continue AREDS, return in six months", None, "continue AREDS, return in six months"),            # the plan does not hold the rest
    ("continue AREDS, tears, return in six months", "continue AREDS, return in six months", "continue AREDS, tears, return in six months"),
    ("pressure check in 1 week, return in 6 months", "pressure check in 1 week, return in 6 months", "pressure check in 1 week, return in 6 months"),      # two visits
    ("no need to return in 6 months", "no need to return in 6 months", "no need to return in 6 months"),
])
def test_follow_up_holds_the_return_visit(follow_up, plan, want):
    d = _draft(plan_text=plan)
    d.follow_up = follow_up
    sh.fill(d, "")
    assert d.follow_up == want
    assert returns.return_days(want, plan) == returns.return_days(follow_up, plan)


def test_a_lost_prescription_is_still_asked_about():
    """The plan holds the words now; that is no prescription, so the question stays."""
    said = "Macula flat OU, assessment, dry eye both eyes, plan, start cyclosporine twice a day both eyes, order OCT macula both eyes, return in 3 months."
    d = scribe.structure(said, {})
    d.medications, d.orders, d.follow_up = [], [], None
    assert "start cyclosporine" in d.findings.plan_text
    assert {"medications[cyclosporine]", "orders[oct]"} <= {f for _, f, _ in coverage.unfiled(d, said)}


def test_a_correction_inside_the_assessment_is_asked_about():
    said = "Macula flat OU, assessment, cataract right eye, sorry, left eye."
    d = scribe.structure(said, {})
    assert any(i.field == "assessment_text" and i.kind in scribe.BLOCKING for i in scribe.review(d, said, {}))


def test_long_and_odd_input_is_quick():
    for unit in ("eyes, assessment, dry eye, plan, tears, ", "plan plan ", "Assessment, plan. ", "- ", "return in 2 weeks, plan, ", ", the the and "):
        text = unit * (20000 // len(unit))
        t0 = time.perf_counter()
        sh.read(text)
        sh._return_only(text, text, text)
        assert time.perf_counter() - t0 < 2, unit
