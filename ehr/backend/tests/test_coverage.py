"""coverage.py: what the physician said that the draft does not hold. Pure tests on synthetic text."""
import pytest

from app import coverage, said_findings, scribe, signing
from tests.test_scribe_review import draft, med


def asked_about(items):
    """[(field, message)]. The exam question stands for each finding that is named in the words it quotes."""
    out = [(f, m) for _, f, m in items]
    return out + [(f"findings[{n}]", m) for f, m in out if f == said_findings.FIELD for n, rx in coverage.LESION_RX if any(rx.search(q) for q in said_findings.quoted(m))]


def fields(text, ai=None, **kw):
    return {f for f, _ in asked_about(coverage.unfiled(ai or draft(assessment="x"), text, **kw))}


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
    ("Order a retina consult for the right eye.", "orders[referral]"),
    ("Consult retina for the left eye.", "orders[referral]"), ("Plan: cornea consult OD.", "orders[referral]"),
    ("I'd like a retina consult this week.", "orders[referral]"), ("I would like a retina consult for the left eye.", "orders[referral]"),
    ("Put in a retina consult.", "orders[referral]"), ("Set her up for a retina consult.", "orders[referral]"),
    ("We'll inject Eylea in the left eye today.", "procedures[intravitreal injection]"),
    ("See you in one week.", "follow_up"), ("We'll check again in six months.", "follow_up"), ("Come back tomorrow.", "follow_up"),
    ("Come back in one month, sooner if it hurts.", "follow_up"),
    ("The macula shows edema in the right eye, sorry, left eye.", "findings[edema]"),
    ("Left eye, there is a flap tear at eleven o'clock.", "findings[retinal tear]"),
    # found by the independent review of this check: common wording that used to stay silent
    ("Plan: artificial tears four times a day in both eyes.", "medications[artificial tears]"),
    ("Pressure is not controlled so start timolol twice a day.", "medications[timolol]"),
    ("Prior dose was too low so increase timolol to twice a day.", "medications[timolol]"),
    ("Status post cataract surgery, continue prednisolone twice a day.", "medications[prednisolone acetate]"),
    ("Don't stop the latanoprost, continue it every night.", "medications[latanoprost]"),
    ("Hold the latanoprost for now.", "medications[latanoprost]"),
    ("Put her on Lumigan at bedtime.", "medications[bimatoprost]"),
    ("I'm going to give you brimonidine twice a day.", "medications[brimonidine]"),
    ("We'll go with doxycycline twice a day.", "medications[doxycycline]"),
    ("Start timolol twice a day, okay?", "medications[timolol]"),
    ("Start ofloxacin four times a day. Sorry, let me move the chair.", "medications[ofloxacin]"),
    ("Start ofloxacin four times a day. Actually, make that six times a day.", "medications[ofloxacin]"),
    ("Start timolol twice a day in the right eye. Do not use timolol in the left eye.", "medications[timolol]"),
    ("I'll see you in six weeks, okay?", "follow_up"),
    ("No changes to your drops, and I'll see you in six months.", "follow_up"),
    ("Pressure is not great, so come back in two weeks.", "follow_up"),
    ("Follow up in three months. Wait, let me grab your drops.", "follow_up"),
    ("Follow up in a couple of weeks.", "follow_up"),
    ("The retina is detached in the left eye.", "findings[detachment]"),
    # second review: words about someone else, the past, risks or today's visit in ONE clause must not silence another clause
    ("Patient still has pain, start prednisolone four times a day.", "medications[prednisolone acetate]"),
    ("You are still at 24, so start dorzolamide twice a day.", "medications[dorzolamide]"),
    ("Patient is already on latanoprost, start timolol twice a day.", "medications[timolol]"),
    ("The pressure is still high and you are already on latanoprost, add timolol twice a day.", "medications[timolol]"),
    ("She is allergic to brimonidine, so start timolol twice a day.", "medications[timolol]"),
    ("You already know the routine, continue latanoprost every night.", "medications[latanoprost]"),
    ("The other doctor stopped timolol, we will restart timolol twice a day.", "medications[timolol]"),
    ("You were told to stop but continue the prednisolone twice a day.", "medications[prednisolone acetate]"),
    ("Your wife is here, start timolol twice a day.", "medications[timolol]"),
    ("Your mother has glaucoma, so start latanoprost every night.", "medications[latanoprost]"),
    ("No refills today and start timolol twice a day.", "medications[timolol]"),
    ("Start timolol twice a day. Actually, no refills needed.", "medications[timolol]"),
    ("I want to refer you to retina, Doctor Patel has openings next week.", "orders[referral]"),
    ("Risks and benefits discussed, Eylea injected in the left eye.", "procedures[intravitreal injection]"),
    ("Risks reviewed and we performed SLT in the right eye today.", "procedures[selective laser trabeculoplasty]"),
    ("There is a risk of bleeding but we will inject Avastin in the left eye today.", "procedures[intravitreal injection]"),
    ("High-risk PDR with vitreous hemorrhage in the right eye.", "findings[hemorrhage]"),
    ("Watch for flashes, there is a horseshoe tear in the left eye.", "findings[retinal tear]"),
    ("There is a retinal tear, I will laser it today, precautions given.", "findings[retinal tear]"),
    ("Two years ago, she had laser, now there is a hemorrhage in the left eye.", "findings[hemorrhage]"),
    ("Last month, you had an injection, and we will inject Eylea in the left eye today.", "procedures[intravitreal injection]"),
    ("You are still using the latanoprost, keep taking it every night.", "medications[latanoprost]"),
    ("Start the prednisolone your other doctor stopped, four times a day.", "medications[prednisolone acetate]"),
    ("Refer to Doctor Smith who said he can see you for a retina consult.", "orders[referral]"),
    # fourth review
    ("The OCT looks stable, repeat it in six months.", "orders[oct]"),
    ("OCT is normal, repeat in one year.", "orders[oct]"),
    ("OCT is stable, repeat next year.", "orders[oct]"),
    ("Visual field looks stable, we will repeat it in a year.", "orders[visual field]"),
    ("Reviewed the OCT with the patient, repeat in six months.", "orders[oct]"),
    ("Your visual field came back abnormal, I want to repeat it in a month.", "orders[visual field]"),
    ("Your fundus photos look good, we will repeat them next year.", "orders[fundus photo]"),
    ("She is currently on latanoprost and timolol, continue both.", "medications[latanoprost]"),
    ("She is currently on latanoprost and timolol, continue both.", "medications[timolol]"),
    ("Patient is currently using latanoprost and timolol, continue current drops.", "medications[timolol]"),
    ("She is still on latanoprost at bedtime and timolol twice a day, continue them.", "medications[latanoprost]"),
    ("He is currently on prednisolone and ofloxacin, stop both.", "medications[ofloxacin]"),
    ("He is currently on prednisolone four times a day and ofloxacin, taper to twice a day.", "medications[prednisolone acetate]"),
    ("There is a high risk of vision loss with this macular hole.", "findings[macular hole]"),
    ("Patient is at high risk of progression with macular edema in the left eye.", "findings[edema]"),
    ("There is a risk of permanent vision loss from this corneal ulcer in the right eye.", "findings[ulcer]"),
    ("Watch for worsening of the macular edema in the right eye.", "findings[edema]"),
    ("I explained the risk of blindness from the retinal detachment in the right eye.", "findings[detachment]"),
    ("Risks of Avastin injection in the right eye were discussed and we will proceed today.", "procedures[intravitreal injection]"),
    ("Discussed the risks of SLT, we will do it in the left eye today.", "procedures[selective laser trabeculoplasty]"),
    ("Risks of the Eylea injection reviewed and given in the left eye.", "procedures[intravitreal injection]"),
    ("Risks and benefits of cataract surgery discussed, she wants to proceed, schedule the left eye.", "procedures[cataract surgery]"),
    ("Watch for pain or redness after the Eylea injection in the left eye today.", "procedures[intravitreal injection]"),
    ("Don't forget to use the latanoprost every night.", "medications[latanoprost]"),
    ("Do not skip the timolol, use it twice a day.", "medications[timolol]"),
    ("We will not change the timolol, continue twice a day.", "medications[timolol]"),
    ("Doctor Lee started you on Combigan, continue that twice a day.", "medications[brimonidine-timolol]"),
    ("Last visit, we started timolol, continue it twice a day.", "medications[timolol]"),
    ("Today's plan is to come back in two weeks.", "follow_up"),
    ("This is the first visit and I want to see you in 4 weeks.", "follow_up"),
    ("This is the plan: follow up in 3 months.", "follow_up"),
    ("Do not miss your drops and come back in 2 weeks.", "follow_up"),
    ("Let me get an OCT of the left macula.", "orders[oct]"), ("Let me get you an MRI.", "orders[mri]"),
    ("The OCT looks worse, repeat the OCT in four weeks.", "orders[oct]"),
])
def test_a_lost_instruction_or_finding_is_a_blocking_item_with_the_words(text, field):
    got = coverage.unfiled(draft(assessment="x"), text)
    msg = dict(asked_about(got))[field]
    assert all(kind in scribe.BLOCKING for kind, *_ in got)
    assert text.split(". ")[0] in msg or said_findings.FIELD in {f for _, f, m in got if m == msg}          # the words themselves (the first sentence, if two)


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
    # false alarms found by the independent review
    "The periphery is negative for detachment.", "We ruled out retinal detachment.", "Patient denies hemorrhage.", "The edema has resolved.",
    "Return precautions for retinal detachment were reviewed.", "Risks of injection including detachment and hemorrhage were discussed today.",
    "Watch for flashes, floaters, or a detachment.", "Two years ago, we had you use timolol twice a day.",
    "Here for her six month follow up.", "This is your 6 month follow up.", "You came back in 4 weeks as I asked.",
    "She was told to start timolol by her other doctor.", "You told me you take metformin twice a day.",
    "Your brother needs to start insulin twice a day.", "Patient continues to use latanoprost.", "Allergic to erythromycin, use caution.",
    "Take your time, we do this twice a day.", "Use the Amsler grid twice a day.", "Let me get the OCT up on the screen.",
    "Today the laser scars look stable.", "Plan is unchanged, blood work came back fine.",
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


def test_one_eye_filed_does_not_hide_the_other():
    ai = draft({"macula_od": "no edema", "cornea_od": "edema"})
    assert "findings[edema]" in fields("The left macula shows edema.", ai)
    assert fields("The left macula shows edema.", draft({"macula_os": "edema"})) == set()
    both = "Start prednisolone four times a day in the right eye. Start prednisolone twice a day in the left eye."
    (_, _, msg), = coverage.unfiled(draft(assessment="x"), both)
    assert "right eye" in msg and "left eye" in msg          # one answer covers both, so both are shown


def test_a_test_done_today_does_not_stand_for_the_one_to_repeat():
    ai = draft(assessment="x")
    ai.billing.diagnostics = [scribe.Code(code="92134", description="OCT retina", modifiers=[])]
    assert fields("OCT done today.", ai) == set()
    for text in ("Repeat the OCT in four weeks.", "Repeat the OCT in six months. Let's get an OCT today.", "We'll repeat the OCT next visit."):
        assert "orders[oct]" in fields(text, ai), text


def test_the_same_words_added_to_the_plan_clear_the_item():
    text = "Continue Zyxadrine drops twice a day in both eyes."
    ai = draft(assessment="x", plan=text)
    for added in (text, text.rstrip(".")):
        assert fields(text, ai, findings=ai.findings.model_copy(update={"plan_text": f"{text.rstrip('.')}; {added}"})) == set()


def test_right_away_is_not_an_eye():
    from app import scribe_review as sr
    assert sr.sides("Get an OCT of the left macula right away") == {"OS"} and sr.sides("start it right now") == set()
    assert sr.sides("the right eye") == {"OD"}


@pytest.mark.parametrize("text,findings", [
    ("On the right there is macular edema, and the left macula is flat.", {"macula_os": "edema"}),
    ("On the right there is macular edema, on the left it is flat.", {"macula_os": "edema"}),
    ("On the right there is a corneal ulcer, the left cornea is clear.", {"cornea_os": "ulcer"}),
    ("Left macula is flat, on the right there is edema.", {"macula_os": "edema"}),
])
def test_a_finding_filed_in_the_wrong_eye_is_still_caught(text, findings):
    ai = draft(findings, quotes={k: text for k in findings})
    assert any(i.kind == "laterality" for i in scribe.review(ai, text, {}))


def test_a_corrected_drug_is_the_one_asked_about():
    assert fields("Start timolol twice a day. Sorry, brimonidine twice a day.") == {"medications[brimonidine]"}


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
    doc, pat = NS(speaker="physician", text=""), NS(speaker="patient", text="")
    assert _as_instruction(doc, fact(category="follow_up", quote="Come back in 4 weeks", temporality="current")).temporality == "planned"
    assert _as_instruction(doc, fact(category="follow_up", quote="Come back if it hurts", temporality="hypothetical")).temporality == "hypothetical"
    start = dict(category="medication", quote="start timolol twice a day", temporality="current", med_name="timolol", med_action="start")
    assert _as_instruction(doc, fact(**start)).category == "prescription"
    for who, change in ((pat, {}), (doc, {"relayed": True}), (doc, {"temporality": "historical"}), (doc, {"certainty": "negated"}),
                        (doc, {"med_action": "stop"}), (doc, {"quote": "you're still using timolol", "med_action": "continue"})):
        assert _as_instruction(who, fact(**{**start, **change})).category == "medication"


@pytest.mark.parametrize("sentence,quote", [
    ("Do not start timolol twice a day in the left eye.", "start timolol twice a day"),
    ("Did Doctor Smith start timolol twice a day in the left eye?", "start timolol twice a day"),
    ("Doctor Smith wanted you to start timolol twice a day in the left eye.", "start timolol twice a day"),
    ("We could start timolol twice a day in the left eye.", "start timolol twice a day"),
    ("So you still use timolol twice a day in the left eye.", "use timolol twice a day"),
    ("This is your 6 month follow up.", "6 month follow up"), ("You came back in 4 weeks as I asked.", "back in 4 weeks"),
])
def test_a_quote_cut_out_of_a_refusal_or_question_never_becomes_an_instruction(sentence, quote):
    from types import SimpleNamespace as NS
    from app.ambient.claude import PFact, _as_instruction
    assert not coverage.instructs(sentence, quote)
    kind = dict(category="medication", med_name="timolol", med_action="start") if "timolol" in quote else dict(category="follow_up")
    f = PFact(**{**{k: None for k in PFact.model_fields}, "ref": "u0", "certainty": "asserted", "relayed": False, "temporality": "current", "quote": quote, **kind})
    assert _as_instruction(NS(speaker="physician", text=f"The lens is clear. {sentence} Thank you."), f) == f          # the label stays
    assert coverage.instructs("No other changes, " + quote if "start" in quote else "Come back in 4 weeks.", quote if "start" in quote else "Come back in 4 weeks")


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


def test_nothing_once_caught_becomes_silent():
    """About 400 invented sentences from three independent reviews, with what the check raises on an empty draft. Raising more is
    fine; losing one means a new exclusion hides a real instruction. Change the file only for a silence that is meant."""
    import json
    from pathlib import Path
    floor = json.loads((Path(__file__).parent / "coverage_floor.json").read_text())
    ai = draft(assessment="x")
    lost = {t: missing for t, want in floor.items() if (missing := set(want) - fields(t, ai))}
    assert not lost


@pytest.mark.parametrize("text,field", [
    ("There is macular edema on right now, left macula is flat.", "macula_os"),
    ("Edema in right after cataract surgery, left cornea is clear.", "cornea_os"),
    ("Macular edema on right after surgery, left macula flat.", "macula_os"),
])
def test_a_clipped_right_is_still_an_eye(text, field):
    assert any(i.kind == "laterality" for i in scribe.review(draft({field: "edema"}, quotes={field: text}), text, {}))


@pytest.mark.parametrize("text,field", [
    ("Dense cataract left eye, no surgery right now.", "lens_od"), ("Lens left eye 2+ nuclear sclerosis, not bothering her right now.", "lens_od"),
    ("Drusen in the left macula, stable right now.", "macula_od"), ("Left cornea has guttata, no treatment right now.", "cornea_od"),
    ("Left optic nerve cupping 0.8, stable right now.", "optic_nerve_od"), ("Left cornea abrasion, healed right after treatment.", "cornea_od"),
    ("Left lid ptosis, not bothersome right now.", "lids_od"), ("Macular edema left eye, worse right now.", "macula_od"),
])
def test_right_now_does_not_hide_a_finding_filed_in_the_wrong_eye(text, field):
    assert any(i.kind == "laterality" for i in scribe.review(draft({field: "x"}, quotes={field: text}), text, {}))


@pytest.mark.parametrize("text", ["Start latanoprost twice a day in the right eye. She used Xalatan in the left eye.",
                                  "Start latanoprost twice a day in the right eye. Xalatan is the brand name."])
def test_a_brand_name_elsewhere_does_not_change_the_eye(text):
    from app import scribe_review as sr
    assert sr.medication_issues([med("latanoprost", "OD", "twice a day")], text) == []
    assert "eye_mismatch" in {i["code"] for i in sr.medication_issues([med("latanoprost", "OS", "twice a day")], text)}


@pytest.mark.parametrize("text", ["Refer to cornea. Order a retina consult.", "Order a retina consult. Refer to cornea.", "Refer to retina OD. Refer to cornea OD."])
def test_one_referral_does_not_stand_for_another(text):
    """Two colleagues are two referrals: the one filed used to hide the one lost."""
    retina, cornea = order("Retina consult", "OD", "referral"), order("Refer to cornea", "OD", "referral")
    assert "orders[referral]" in fields(text, orders=[retina])
    assert "orders[referral]" in fields(text, orders=[cornea])
    assert "orders[referral]" in fields(text, orders=[cornea, order("OCT retina", "OD")])
    assert "orders[referral]" not in fields(text, orders=[retina, cornea])


@pytest.mark.parametrize("text,filed", [
    ("Order OCT OD. Order OCT OS.", "OD"), ("Order OCT OD. Order OCT OS.", "OS"), ("Order OCT of both eyes.", "OD"),
    ("Order OCT, right eye today, left eye next visit.", "OD"), ("Order OCT right eye, sorry, left eye.", "OD"),
    ("Order OCT OD and OS.", "OD"), ("Order OCT right eye and left eye.", "OD"), ("Order OCT OD, OS.", "OD"),
    ("Order OCT OD. Also OS.", "OD"), ("Order OCT OD. Actually, do both eyes.", "OD"),
    ("Order OCT right eye. And the left eye.", "OD"), ("Order OCT right eye. Do the left eye as well.", "OD"), ("Order OCT OD. Same for the left.", "OD"),
])
def test_an_order_filed_for_one_eye_does_not_stand_for_the_other(text, filed):
    assert "orders[oct]" in fields(text, orders=[order("OCT", filed)])
    assert "orders[oct]" not in fields(text, orders=[order("OCT", "OD"), order("OCT", "OS")])


@pytest.mark.parametrize("text,filed", [
    ("Order OCT OD. Order OCT OS.", "OU"), ("Order OCT OD. Sorry, order OCT OS.", "OS"), ("Order OCT OD. Actually, make it OS.", "OS"),
    ("Order OCT right eye, sorry, left eye.", "OS"), ("Order OCT OD. Don't order OCT OS.", "OD"), ("OCT OD shows fluid. Order OCT OS.", "OS"),
    ("Right eye is dry, left eye has fluid, order OCT.", "OS"), ("Order OCT macula.", "OD"),
    ("Order OCT OD. Actually, the left eye is fine.", "OD"), ("Order an OCT of the left eye. Wait, the right eye pressure was 18.", "OS"),
    ("Order OCT right eye then dilate both eyes.", "OD"), ("Order OCT left eye. Sorry, the right eye is the one with the cataract.", "OS"), ("Order OCT of the right eye to compare with the left eye.", "OD"),
])
def test_a_right_or_corrected_eye_is_not_asked_about(text, filed):
    assert "orders[oct]" not in fields(text, orders=[order("OCT", filed)])


def test_a_referral_for_one_eye_does_not_stand_for_the_other():
    assert "orders[referral]" in fields("Refer to retina OD. Refer to retina OS.", orders=[order("Refer to retina", "OD", "referral")])
    assert "orders[referral]" in fields("Refer to retina OD and OS.", orders=[order("Refer to retina", "OD", "referral")])
    assert "orders[referral]" in fields("Refer to retina for the right eye, sorry, left eye.", orders=[order("Refer to retina", "OD", "referral")])
    assert "orders[referral]" not in fields("Refer to retina for the right eye, sorry, left eye.", orders=[order("Refer to retina", "OS", "referral")])
    assert "orders[referral]" not in fields("Refer to retina for the tear OD, cornea is fine OS.", orders=[order("Refer to retina", "OD", "referral")])


def lost_as(text, drug):
    """What the question calls the lost drug: "a prescription" is filed on the medication list by one click, the rest as plan words."""
    ai = scribe.structure("x.", {})
    return next((m.split(": ", 1)[1].split(" was dictated")[0] for _, f, m in coverage.unfiled(ai, text) if f == f"medications[{drug}]"), None)


@pytest.mark.parametrize("text", [
    "Start timolol twice a day in the left eye.", "Plan: we'll start timolol 0.5% one drop twice a day in both eyes.", "Continue timolol.",
    "Please start her on timolol in the right eye every morning for two weeks.", "Macula flat OU. Start timolol OU BID. Return in 3 months.",
])
def test_a_plain_instruction_is_a_prescription(text):
    assert lost_as(text, "timolol") == "a prescription"


@pytest.mark.parametrize("text", [
    "Avoid timolol, start latanoprost at bedtime.", "Timolol caused bradycardia so we will use latanoprost at bedtime.",
    "Quit the timolol, use latanoprost at bedtime.", "She refused timolol, start latanoprost nightly.", "Continue holding timolol.",
    "Start brimonidine twice a day in the right eye, timolol is stopped.", "Start timolol twice a day in the right eye. Actually, left eye.",
    "Left eye pressure is fine, start timolol twice a day in the other eye.", "Stop both timolol and latanoprost, start brimonidine twice a day.",
    "Start timolol twice a day, the patient has the drops left over.", "Start timolol twice a day if the pressure is above 25.",
    "When the pressure goes up we will add timolol twice a day.", "Switch timolol to brimonidine twice a day.", "Start timolol in two months.",
    "Start timolol twice a day in the right eye. Not the left.", "Start timolol twice a day OD. Never mind.", "Don't start timolol.",
    "Start timolol twice a day in the right eye. Start timolol once a day in the left eye.", "Start timolol OD. She had asthma on timolol.",
    "Start timolol twice a day in the right eye. Also the left eye.", "Start timolol twice a day. If the pressure stays high.",
    "Start timolol twice a day in the right eye. Hold off on that.", "Start timolol twice a day in the right eye. She has asthma. So we will skip it.",
    "Start timolol twice a day in the right eye. Replace that with brimonidine.", "Start timolol twice a day OD. Pressure is 24. Actually, left eye.",
    "Start timolol twice a day in the right eye. Oops, left eye.", "Start timolol OD. That should be left.", "Start timolol OD. Hold it for now.",
    "Start timolol twice a day OD. Wrong eye. It is the left.", "Start timolol twice a day OD. Use it in the left eye.",
])
def test_any_other_wording_is_never_filed_as_a_prescription(text):
    assert lost_as(text, "timolol") != "a prescription"
    for other in ("latanoprost", "brimonidine"):
        assert lost_as(text, other) != "a prescription"


def test_a_tablet_is_not_offered_as_the_eye_ointment():
    assert lost_as("Start erythromycin 500 mg twice a day.", "erythromycin ointment") == "a medication"
    assert lost_as("Start prednisolone 5 mg tablet once a day.", "prednisolone acetate") == "a medication"
    assert lost_as("Start erythromycin ointment at bedtime in the left eye.", "erythromycin ointment") == "a prescription"


@pytest.mark.parametrize("text", ["Continue twice a day.", "Continue both drops twice a day.", "Continue current drops twice a day.", "Start Zyxadrine twice a day OS."])
def test_only_a_known_drug_is_offered_as_a_prescription(text):
    ai = scribe.structure("x.", {})
    assert not [m for *_, m in coverage.unfiled(ai, text) if "a prescription was dictated" in m]


@pytest.mark.parametrize("drug,substance,hit", [
    ("Diamox 250 mg", "Sulfa", True), ("moxifloxacin", "Vigamox", True), ("Vigamox", "moxifloxacin", True), ("Cosopt", "timolol", True),
    ("timolol", "Cosopt", True), ("Xalatan", "latanoprost", True), ("latanoprost", "Vigamox", False), ("Lumigan", "sulfa", False), ("timolol", "", False),
    ("Diamox", "sulfonamides", True), ("Betimol", "beta-blockers", True), ("Diamox", "sulfites", False), ("fish oil", "-", False), ("Diamox", "sulfonylurea", False),
])
def test_allergies_meet_brand_and_generic_names(drug, substance, hit):
    from app import cds
    assert cds._matches_allergy(drug, substance) is hit
