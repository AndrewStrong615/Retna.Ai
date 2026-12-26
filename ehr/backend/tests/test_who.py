"""Small questions about the patient (app/who.py): whole known wordings only, and what nobody wrote is said as that."""
import datetime as dt

import pytest

from app import look_up, who
from tests.test_look_up import CHART, TODAY, D

DR = "33333333-3333-3333-3333-333333333333"
PATIENT = dict(dob=D(1958, 12, 26), language="Spanish", needs_interpreter=True, primary_care_name="Dr. Lee", referring_name=None, insurance_payer_id="MEDICARE", insurance_member_id="M1", second_payer_id="AETNA")
CHECK = dict(active=True, payer_id="Medicare", member_id="M1", checked_at=dt.datetime(2026, 12, 20, 9, tzinfo=dt.timezone.utc))


def card(q="How old is she?", patient=None, **k):
    visits = [{**v, "provider_id": DR} for v in CHART["encounters"]]
    return look_up.search(q, {**CHART, "encounters": visits, "patient": {**PATIENT, **(patient or {})}, "eligibility": [CHECK], "doctors": {DR: "Dr. Demo"}, **k}, TODAY)["who"]


def text(x):
    return {r["key"]: r["text"] for r in x["rows"]}


@pytest.mark.parametrize("key,questions", [
    ("age", ["How old is she?", "what's her age", "Her age?", "When was she born?", "What is the patient's date of birth?", "How old is she now?", "Whats her age?", "What is the patients age?", "Can you tell me how old she is?", "Birthday?", "And how old is he, please?", "DOB?"]),
    ("first", ["When was she first seen?", "How long has she been a patient here?", "How long has he been coming to us?", "When was her first visit?", "Is she a new patient?", "Have we seen her before?", "Has she been here before?", "New patient?", "How long have we been seeing her?", "Is this her first visit?"]),
    ("last", ["Who saw her last?", "Who saw her last time?", "Which doctor saw him last?", "Who last examined her?", "Who saw her the last time?", "Who saw her at the last visit?", "Which doctor did she see last time?", "Who did she see last time?"]),
    ("count", ["How many visits has she had?", "How many times has she been seen here?", "How many times have we seen her?", "How many times has she been here?", "How often has she been in?", "How many visits?"]),
    ("language", ["What language does she speak?", "Does she need an interpreter?", "Does he speak English?", "Do we need an interpreter?", "Interpreter?", "Interpreter needed?", "Does she need an interpreter today?", "Does he need a translator?"]),
    ("care", ["Who is her primary care doctor?", "Who's her PCP?", "Who is his family doctor?", "Primary care doctor?", "Who is the PCP?", "Who is her primary?", "PCP?"]),
    ("referring", ["Who referred her?", "Who sent her to us?", "Who is the referring doctor?", "Referring provider?", "Who was she referred by?", "Who sent her in?"]),
    ("insurance", ["What insurance does she have?", "Is she insured?", "Does she have insurance?", "Is her insurance still active?", "What insurance is she on?", "Is the insurance active?", "Tell me what insurance she has"])])
def test_what_is_asked_stands_first(key, questions):
    for q in questions:
        x = card(q)
        assert x["asked"] == key == x["rows"][0]["key"] and sorted(r["key"] for r in x["rows"]) == sorted(k for k, _ in who.WORDINGS), q


@pytest.mark.parametrize("q", ["How old is the lens?", "How old is her hemorrhage?", "How old is she when she had surgery?", "When was the retina first seen?", "Who saw her last OCT?", "Who referred her to retina?", "How long has she been on latanoprost?", "How long has she been blind?",
                               "Does she need an interpreter for the consent?", "Does she need surgery?", "What language is the form in?", "Who is her retina doctor?", "Is insurance paying for Eylea?", "When was she first seen for glaucoma?", "How often has she been injected?", "How many visits did she miss?",
                               "Is she new to drops?", "Who saw the retina last?", "Have we seen her retina?", "Is this her first injection?", "Did she see her primary care doctor?", "insurance denied", "age-related macular degeneration", "What was the age of onset?",
                               "Have I seen her before?", "When did I first see her?", "How many times have I seen her?", "Who is her doctor here?", "Who is her regular doctor?", "Who is her doctor?", "When were they first seen?", "How long have they been seen?", "Have we seen them before?",
                               "When is her first appointment?", "Who did she see?", "Who did she see before?", "Insurance before?", "Her insurance before?", "Who saw her last, left eye?"])
def test_a_question_about_something_else(q):
    assert who.understand(q) is None and "who" not in look_up.search(q, {**CHART, "patient": PATIENT}, TODAY)


def test_every_line_of_the_card():
    assert text(card()) == {"age": "67 years, born Dec 26, 1958", "first": "Sep 10, 2025 (15 months ago), Dr. Demo", "last": "Sep 12, 2026 (3 months ago), Dr. Demo. Not signed yet: Nov 2, 2026 (53 days ago), Dr. Demo", "count": "3. Not signed yet: Nov 2, 2026 (53 days ago), Dr. Demo", "phone": "not on file", "language": "Spanish, needs an interpreter", "care": "Dr. Lee", "referring": "not on file",
                            "insurance": "MEDICARE. Checked on Dec 20, 2026: active. Second: AETNA, which is not checked here"}


def test_what_nobody_wrote_is_said_so():
    none = {k: None for k in who.PATIENT}
    x = text(card(patient={**none, "dob": D(2026, 9, 26)}, encounters=[], eligibility=[]))
    assert x == {"age": "12 weeks, born Sep 26, 2026", "first": "none yet", "last": "none yet", "count": "0", "phone": "not on file", "language": "nobody asked", "care": "not on file", "referring": "not on file", "insurance": "none on file"}
    assert text(card(patient={"language": "English", "needs_interpreter": None}))["language"] == "English, nobody asked about an interpreter" and text(card(patient={"needs_interpreter": False}))["language"] == "Spanish, no interpreter needed" and text(card(patient={"language": " ", "needs_interpreter": False}))["language"] == "not on file, no interpreter needed"
    for other in ({"payer_id": "AETNA"}, {"member_id": "M9"}, {"payer_id": None, "member_id": None}, {"member_id": None}):
        assert text(card(eligibility=[{**CHECK, **other}]))["insurance"] == "MEDICARE. The plan now on file was never checked. Second: AETNA, which is not checked here"
    assert text(card(eligibility=[]))["insurance"] == "MEDICARE. Never checked. Second: AETNA, which is not checked here"
    assert text(card(eligibility=[{**CHECK, "active": False}, {**CHECK, "checked_at": dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)}]))["insurance"].startswith("MEDICARE. Checked on Dec 20, 2026: NOT active")


def test_a_visit_nobody_signed_and_a_chart_from_an_old_system():
    visits = [{**v, "provider_id": DR} for v in CHART["encounters"]]
    mine = [*visits, {**visits[0], "encounter_id": "x1", "status": "in-progress", "date_of_service": D(2026, 12, 18), "provider_id": "other"}, {**visits[0], "encounter_id": "x2", "status": "cancelled", "date_of_service": D(2026, 12, 19)}, {**visits[0], "encounter_id": "x3", "status": "queued", "date_of_service": TODAY}]
    x = text(card(encounters=mine, doctors={DR: "Dr. Demo", "other": "Dr. B"}))
    assert x["last"] == "Sep 12, 2026 (3 months ago), Dr. Demo. Not signed yet: Nov 2, 2026 (53 days ago), Dr. Demo; Dec 18, 2026 (7 days ago), Dr. B" and x["count"] == "3. Not signed yet: Nov 2, 2026 (53 days ago), Dr. Demo; Dec 18, 2026 (7 days ago), Dr. B"
    assert text(card(encounters=[], brought=D(2026, 12, 1)))["first"] == "none yet. Chart brought from the old system on Dec 1, 2026: visits before that are not in this record"


def test_ages_at_a_birthday():
    for born, want in ((D(2000, 12, 25), "26 years"), (D(2000, 12, 26), "25 years"), (D(2004, 2, 29), "22 years"), (D(2024, 12, 25), "24 months"), (D(2026, 8, 25), "4 months"), (D(2026, 11, 25), "4 weeks"), (D(2026, 12, 18), "1 week"), (D(2026, 12, 24), "0 weeks")):
        assert who._age(born, TODAY) == want, born


def test_how_long_ago():
    for day, want in ((TODAY, "today"), (D(2026, 12, 24), "yesterday"), (D(2026, 10, 26), "60 days ago"), (D(2026, 10, 25), "2 months ago"), (D(2025, 1, 25), "23 months ago"), (D(2024, 12, 26), "23 months ago"), (D(2024, 12, 25), "2 years ago")):
        assert who._ago(day, TODAY) == want, day
