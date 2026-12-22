"""coverage.py: what the physician said that the draft does not hold. Pure tests on synthetic text."""
import pytest

from app import coverage, scribe, signing
from tests.test_scribe_review import draft, med


def fields(text, ai=None, **kw):
    return {f for _, f, _ in coverage.unfiled(ai or draft(assessment="x"), text, **kw)}


def order(title, eye="OS", kind="imaging"):
    return scribe.Order(kind=kind, title=title, eye=eye)


@pytest.mark.parametrize("text,field", [
    ("Start ofloxacin four times a day in the right eye.", "medications[ofloxacin]"),
    ("Continue Zyxadrine drops twice a day in both eyes.", "medications[zyxadrine]"),          # a name nobody listed
    ("Stop the prednisolone right away.", "medications[prednisolone acetate]"),
    ("Keep the artificial tears four times a day.", "medications[artificial tears]"),
    ("Plan: OCT macula left eye today.", "orders[oct]"),
    ("We'll get an MRI of the brain and orbits this week.", "orders[mri]"),
    ("I'm also referring you for a temporal artery biopsy.", "orders[referral]"),
    ("We'll inject Eylea in the left eye today.", "procedures[intravitreal injection]"),
    ("See you in one week.", "follow_up"), ("We'll check again in six months.", "follow_up"), ("Come back tomorrow.", "follow_up"),
    ("Come back in one month, sooner if it hurts.", "follow_up"),
    ("The macula shows edema in the right eye, sorry, left eye.", "findings[edema]"),
    ("Left eye, there is a flap tear at eleven o'clock.", "findings[retinal tear]"),
])
def test_a_lost_instruction_or_finding_is_a_blocking_item_with_the_words(text, field):
    got = coverage.unfiled(draft(assessment="x"), text)
    assert field in {f for _, f, _ in got}
    kind, _, msg = next(x for x in got if x[1] == field)
    assert kind in scribe.BLOCKING and text in msg


@pytest.mark.parametrize("text", [
    "Are you still using the latanoprost twice a day?",                                    # a question
    "If the fluid is still there next time, we might switch you to Vabysmo.",              # conditional
    "If that isn't enough after three months, we may talk about punctal plugs.",
    "She had an injection last month and laser two years ago.",                            # history
    "No drops in the left eye. No tear or detachment.",                                    # refused / negated
    "Do not start any steroid drops.",
    "This is a posterior vitreous detachment.",                                            # benign, not a retinal detachment
    "The conjunctiva has mild injection today.",                                           # a red eye, not a procedure
    "I recommend an Avastin injection in the right eye today. That's fine, we won't inject today.",
    "The lens is clear. Follow the light, please.",
])
def test_talk_that_is_not_an_instruction_stays_silent(text):
    assert fields(text) == set()


def test_other_people_do_not_give_instructions():
    text = "Patient: I start ofloxacin four times a day and come back in two weeks.\nPhysician: The lens is clear."
    assert fields(text) == set()
    assert "medications[ofloxacin]" in fields(text.replace("Patient:", "Physician:"))
    assert "medications[ofloxacin]" in fields(text.replace("Patient:", "Unknown:"))        # unidentified speech is not assumed harmless


def test_filed_facts_raise_nothing():
    ai = draft(meds=[med("ofloxacin", "OD", "four times a day"), med("dorzolamide-timolol", "OU", "twice a day")],
               orders=[order("OCT macula")], follow_up="See you in 4 weeks", assessment="macular edema OS", plan="x")
    assert fields("Start ofloxacin four times a day in the right eye. Start Cosopt twice a day in both eyes. "
                  "Plan: OCT macula left eye. Macular edema in the left eye. See you in four weeks.", ai) == set()


def test_a_brand_name_filed_under_its_generic_name_is_not_called_undictated():
    from app import scribe_review as sr
    text = "Continue Xalatan at bedtime in both eyes. Start timolol twice a day in both eyes."
    assert sr.medication_issues([med("latanoprost", "OU", "at bedtime")], text) == []
    assert sr.medication_issues([med("brimonidine", "OU", "at bedtime")], text)[0]["code"] == "not_in_dictation"
    # the wrong eye is still caught when only the brand name was said
    assert sr.medication_issues([med("latanoprost", "OD", "at bedtime")], text)[0]["code"] == "eye_mismatch"


def test_one_fact_kept_does_not_hide_the_other_in_the_same_sentence():
    text = "Start prednisolone four times a day and ofloxacin four times a day, both in the right eye."
    ai = draft(meds=[med("prednisolone acetate", "OD", "four times a day")], assessment="x", plan=text)
    assert fields(text, ai) == {"medications[ofloxacin]"}


def test_words_taken_back_are_not_missing():
    assert "medications[timolol]" not in fields("Start timolol twice a day. Actually, do not start timolol.")


def test_an_item_already_asked_about_is_not_asked_twice():
    text = "See you in one week."
    assert fields(text, flagged=["The AI draft claimed follow_up = \"one week\", but the quoted words do not support it"]) == set()


def _submit(ai, text, acks=(), **final):
    kw = dict(medications=ai.medications, orders=ai.orders, billing=ai.billing, follow_up=ai.follow_up)
    findings = final.pop("findings", ai.findings)
    return signing.review_submission(ai, findings, text, {}, list(acks), **{**kw, **final})


def test_filing_the_missing_thing_clears_it_and_only_it():
    text = "Assessment: glaucoma. Plan: OCT macula left eye. Continue Zyxadrine drops twice a day. See you in 6 weeks."
    ai = draft(assessment="glaucoma")
    ai.review = scribe.review(ai, text, {})                        # as stored with the draft
    open_ = lambda r: {i["field"] for i in r["open_items"]}  # noqa: E731
    lost = {"orders[oct]", "medications[zyxadrine]", "follow_up"}
    assert open_(_submit(ai, text)) == lost
    assert open_(_submit(ai, text, orders=[order("OCT macula left eye")])) == lost - {"orders[oct]"}
    assert open_(_submit(ai, text, follow_up="See you in 6 weeks")) == lost - {"follow_up"}
    typed = ai.findings.model_copy(update={"plan_text": "Continue Zyxadrine drops twice a day"})
    assert open_(_submit(ai, text, findings=typed)) == lost - {"medications[zyxadrine]"}
    unrelated = ai.findings.model_copy(update={"lens_od": "clear"})
    assert lost <= open_(_submit(ai, text, findings=unrelated))
    assert open_(_submit(ai, text, acks=["uncertain:follow_up"])) == lost - {"follow_up"}     # left out on purpose


def test_the_claude_path_files_what_a_provider_labels_as_current():
    """A provider that says "current" for a return visit, or "medication" for a new prescription, used to lose both silently."""
    from app.ambient.claude import PFact, _as_instruction
    from types import SimpleNamespace as NS

    def fact(**kw):
        return PFact(**{**{k: None for k in PFact.model_fields}, "ref": "u0", "certainty": "asserted", "relayed": False, **kw})
    doc, pat = NS(speaker="physician"), NS(speaker="patient")
    assert _as_instruction(doc, fact(category="follow_up", quote="Come back in 4 weeks", temporality="current")).temporality == "planned"
    assert _as_instruction(doc, fact(category="follow_up", quote="Come back if it hurts", temporality="hypothetical")).temporality == "hypothetical"
    start = dict(category="medication", quote="start timolol twice a day", temporality="current", med_name="timolol", med_action="start")
    assert _as_instruction(doc, fact(**start)).category == "prescription"
    for who, change in ((pat, {}), (doc, {"relayed": True}), (doc, {"temporality": "historical"}), (doc, {"certainty": "negated"}),
                        (doc, {"med_action": "stop"}), (doc, {"quote": "you're still using timolol", "med_action": "continue"})):
        assert _as_instruction(who, fact(**{**start, **change})).category == "medication"


def test_ambient_plan_heading_is_an_order_and_never_an_exam_finding():
    from app.ambient.session import process
    from app.ambient.contracts import TranscriptInput
    words = ["The macula shows edema in the left eye. Lens clear OU.",
             "Plan: OCT macula left eye today. Continue Preservision twice a day. Follow up in 4 weeks."]
    d = process(TranscriptInput(schema_version="1.0", encounter_id="e1", segments=[{"id": f"s{i}", "speaker": "physician", "text": w, "start_ms": i * 5000,
                                                              "end_ms": i * 5000 + 4000} for i, w in enumerate(words)]))
    r = d.scribe_result
    assert "edema" in r.findings.macula_os and "OCT" not in r.findings.macula_os
    assert [(o.kind, o.eye) for o in r.orders] == [("imaging", "OS")]
    assert [m.name for m in r.medications] == ["AREDS2 vitamins"] and "4 weeks" in r.follow_up
    assert not [i for i in r.review if i.code == coverage.CODE]
