"""app/own_words.py: a dictated drug read as the line one press may prescribe, the item's own part of a long sentence, and its eye.

Nothing is prescribed by the server: these are the words a button shows in full. What may never happen is an offer for a drug that was stopped, refused,
conditional, corrected or somebody else's, or a line with another eye or schedule than the one dictated."""
import json
import pathlib
import time

import pytest

from app import coverage, own_words, review_protocol, scribe


def lines(text, name=None):
    """{drug: (name, eye, sig)} for every lost drug the screen could offer as a prescription."""
    ai = scribe.structure(text, {})
    out = {}
    for _, field, message in coverage.unfiled(ai, text):
        if field.startswith("medications"):
            more = own_words.extras(field, message, coverage.physician_words(text))
            out[field[12:-1]] = [(x["name"], x["eye"], x["sig"]) for x in more["rx"]] if more.get("rx") else None
    return out.get(name) if name else out


@pytest.mark.parametrize("said, drug, want", [
    ("Moxifloxacin every hour right eye around the clock.", "moxifloxacin", ("moxifloxacin", "OD", "every hour around the clock")),
    ("Plan: start timolol 0.5 percent every morning both eyes.", "timolol", ("timolol 0.5%", "OU", "every morning")),
    ("Plan: taper prednisolone to three times a day for a week, then twice a day for a week, then stop.", "prednisolone acetate",
     ("prednisolone", "NA", "taper to three times a day for a week, then twice a day for a week, then stop")),
    ("Plan: preservative free artificial tears four times a day both eyes, warm compresses twice a day.", "artificial tears",
     ("preservative free artificial tears", "OU", "four times a day")),
    ("Plan: prednisolone acetate every hour while awake left eye, cyclopentolate twice a day left eye.", "cyclopentolate", ("cyclopentolate", "OS", "twice a day")),
    ("Continue the prednisolone, moxifloxacin, and ketorolac four times a day in the left eye.", "ketorolac", ("ketorolac", "OS", "four times a day")),
    ("Continue the prednisolone, moxifloxacin, and ketorolac four times a day in the left eye.", "moxifloxacin", ("moxifloxacin", "OS", "four times a day")),
    ("Plan: stop timolol, start dorzolamide timolol twice a day right eye.", "dorzolamide", ("dorzolamide timolol", "OD", "twice a day")),
    ("Plan: doxycycline 100 mg by mouth twice a day for a month.", "doxycycline", ("doxycycline 100 mg", "NA", "by mouth twice a day for a month")),
    ("Right eye, moxifloxacin every two hours.", "moxifloxacin", ("moxifloxacin", "OD", "every two hours")),
])
def test_the_line_is_what_was_said(said, drug, want):
    assert lines("Assessment: see below. " + said + " Return in one week.", drug) == [want]


@pytest.mark.parametrize("said", [
    "Stop timolol.", "Avoid timolol, start latanoprost at bedtime.", "She refused timolol, start latanoprost nightly.", "Do not start timolol twice a day.",
    "Start timolol twice a day if the pressure is above 25.", "Start timolol in two months.", "We discussed starting timolol twice a day but she wants to wait.",
    "Switch timolol to brimonidine twice a day.", "Replace timolol with dorzolamide twice a day.", "Timolol twice a day caused bradycardia.",
    "Dr. Lee started timolol twice a day.", "Her sister uses timolol twice a day.", "Stop both timolol and latanoprost, start brimonidine twice a day.",
    "Start timolol twice a day. Actually, no.", "Start timolol twice a day. Scratch that.", "Start timolol twice a day. On second thought hold off.",
    "Start timolol twice a day. She has asthma so stop timolol.", "Previous plan, start timolol twice a day.", "Keep timolol at home for flares.",
    "Start timolol twice a day in the right eye. Sorry, the left eye.", "Start timolol twice a day in the right eye. Not the left.",
])
def test_no_line_for_what_does_not_stand(said):
    assert not lines("Plan: observe. " + said + " Return in 3 months.").get("timolol")


def test_an_eye_that_is_not_sure_stays_open():
    assert lines("Plan: start timolol twice a day.", "timolol") == [("timolol", "NA", "twice a day")]
    got = lines("Left eye pressure is fine, start timolol twice a day in the other eye.", "timolol")
    assert not got or got[0][1] == "NA"


@pytest.mark.parametrize("text, drug", [
    ("Macula OU flat. Both eyes, assessment, dry eye, plan, artificial tears four times a day both eyes, return in 3 months.", "artificial tears"),
    ("Assessment: iritis left eye. Prednisolone acetate every hour while awake. Cyclopentolate twice a day. Return in one week.", "cyclopentolate"),
    ("Assessment: bacterial keratitis OD. Plan: fortified vancomycin every hour OD.", "vancomycin")])
def test_a_drug_nobody_asked_about_before_is_asked_about(text, drug):
    assert drug in lines(text)


@pytest.mark.parametrize("text", [
    "The ER doctor wrote, impression, corneal ulcer, plan, moxifloxacin every hour. Today cornea OS clear.",
    "In the emergency room, impression, iritis, plan, cyclopentolate twice a day. Today anterior chamber quiet.",
    "Assessment: corneal ulcer right eye, improving on fortified vancomycin every hour."])
def test_another_plan_is_not_todays(text):
    assert not any(lines(text).values())


def test_run_on_speech_files_only_the_items_own_words():
    sent = "Cyclopentolate twice a day left eye, labs, HLA B27, RPR, chest x-ray, continue the prednisolone drops as before, return in three days."
    assert own_words.own_part("orders[blood tests]", sent) == "labs, HLA B27, RPR, chest x-ray"
    assert own_words.parts("follow_up", [sent])[0]["words"] == "return in three days."
    long = ("Panretinal laser completed in the left eye today, 800 spots, and Avastin injected in the right eye, both tolerated well.")
    laser, shot = own_words.parts("procedures[laser photocoagulation]", [long])[0], own_words.parts("procedures[intravitreal injection]", [long])[0]
    assert (laser["eye"], shot["eye"], shot["words"]) == ("OS", "OD", "Avastin injected in the right eye, both tolerated well.")


def test_a_cut_loses_no_advice_and_no_condition():
    tears = "Plan: preservative free artificial tears four times a day both eyes, warm compresses twice a day."
    more = own_words.extras("medications[artificial tears]", f'Artificial tears: a medication was dictated ("{tears}") but is not in the draft', tears)
    assert more["rx"][0]["also"] == "warm compresses twice a day"
    # short sentences stay whole, and so does one where a correction or a condition hangs on the item
    assert own_words.parts("orders[oct]", ["Back in six weeks, OCT and possible injection."])[0]["words"] == "Back in six weeks, OCT and possible injection."
    assert "only if the vision is worse" in own_words.parts("orders[oct]", ["Cornea clear both eyes, macula flat both eyes, order an OCT of the macula, only if the vision is worse, return in three months."])[0]["words"]
    for hangs in ("Cornea clear both eyes, macula flat both eyes, order an OCT of the right macula, sorry, the left macula, return in three months.",):
        assert own_words.parts("orders[oct]", [hangs])[0]["words"] == hangs


def _evaluate(text, meds=(), on_list=()):
    ai = scribe.structure(text, {})
    return review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=1, ai=ai, masked=text, on_file={}, findings=ai.findings, billing=ai.billing,
                                    orders=ai.orders, medications=list(meds), follow_up=ai.follow_up, stops=[], acks=[], on_list=on_list)


def test_continue_what_the_chart_says_already_is_no_question():
    text = "Assessment: glaucoma both eyes, stable. Plan: continue latanoprost at bedtime both eyes. Return in 6 months."
    row = lambda **kw: {"medication_id": "1", "name": "latanoprost", "eye": "OU", "sig": "at bedtime", "active": True, **kw}  # noqa: E731
    asked = lambda *a, t=text: [i["field"] for i in _evaluate(t, on_list=a)["open"] if (i["field"] or "").startswith("medications")]  # noqa: E731
    assert asked(row()) == []
    assert not any("latanoprost" in (i["field"] or "") for i in _evaluate(text, on_list=[row()])["items"])        # nothing is recorded as confirmed either
    for other in ([], [row(eye="OD")], [row(sig="twice a day")], [row(name="bimatoprost")]):
        assert asked(*other) == ["medications[latanoprost]"], other
    for t in (text.replace("continue", "start"), text.replace("at bedtime", "twice a day"), text.replace("Plan: ", "")):      # new, another schedule, or not in the plan
        assert asked(row(), t=t) == ["medications[latanoprost]"], t


def test_the_line_is_part_of_the_answer_but_not_of_the_fingerprint():
    text = "Assessment: corneal ulcer right eye. Plan: cultures taken. Moxifloxacin every hour right eye around the clock."
    [item] = [i for i in _evaluate(text)["items"] if (i["field"] or "").startswith("medications")]
    assert item["rx"][0]["sig"] == "every hour around the clock" and item["own"][0]["eye"] == "OD"
    filed = scribe.MedDraft(name="moxifloxacin", eye="OD", sig="every hour around the clock")
    assert not [i for i in _evaluate(text, meds=[filed])["open"] if (i["field"] or "").startswith("medications")]      # the press answers it and asks nothing new


def test_an_eye_the_physician_picked_is_asked_again_only_against_the_visit():
    text = "Assessment: iritis left eye. Plan: rest. Prednisolone acetate every hour while awake. Return in one week."
    asks = lambda eye: [i["message"] for i in _evaluate(text, meds=[scribe.MedDraft(name="prednisolone acetate", eye=eye, sig="every hour while awake")])["open"] if (i["field"] or "").startswith("medications")]  # noqa: E731
    assert asks("OS") == [] and len(asks("OD")) == 1 and len(asks("OU")) == 1


SENTENCES = json.loads((pathlib.Path(__file__).parent / "prescribe_sentences.json").read_text())


def offers(text):
    """{drug: [[name, eye, directions]]}: what the screen may offer to prescribe when the draft has none of the plan."""
    got, asked = {}, {}
    ai = scribe.structure(text, {}).model_copy(deep=True)
    ai.medications, ai.orders, ai.follow_up, ai.billing.procedures, ai.billing.diagnostics = [], [], None, [], []
    ai.findings = ai.findings.model_copy(update={"plan_text": ""})
    lost = coverage.unfiled(ai, text)
    for _, field, message in lost:
        asked.setdefault(field, []).extend(own_words.quoted(message))
    for _, field, message in lost:
        for x in own_words.extras(field, message, coverage.physician_words(text), asked).get("rx", []):
            got.setdefault(field[12:-1], []).append([x["name"], x["eye"], x["sig"]])
    return got


def test_the_reviewers_dictations():
    """What two reviewers wrote to get a wrong prescription offered (refused, cancelled, later, conditional, somebody else's, two eyes, two drugs, corrections), each with
    the lines that may be offered, read one by one on 2026-12-23. A new offer, another eye or other directions need the same look before the file is changed."""
    wrong = [(text, got, want) for text, want in SENTENCES if (got := offers(text)) != want]
    assert not wrong, wrong[:5]


@pytest.mark.parametrize("text", [
    "Plan: SLT both eyes. She will stop the following two drops. Timolol twice a day both eyes. Latanoprost at bedtime both eyes. Return in 6 weeks.",
    "Plan: SLT both eyes. Not today. Timolol twice a day both eyes. Return in 6 weeks.",
    "Plan: cataract surgery right eye next month. After the surgery. Moxifloxacin four times a day right eye. Return in one month.",
    "Medications tried and failed. Timolol twice a day both eyes. Latanoprost at bedtime both eyes. Plan: SLT both eyes.",
    "Assessment: glaucoma both eyes. Last visit we started her on drops. Timolol twice a day both eyes. Pressure is good today. Plan: return in 3 months.",
])
def test_the_sentence_before_a_drug_can_take_it_back(text):
    assert offers(text) == {}


def test_the_draft_is_not_told_that_its_own_guess_was_the_physicians_choice():
    text = "Assessment: iritis both eyes. Plan: prednisolone acetate every hour. Return in one week."
    ai = scribe.structure(text, {})
    med = lambda eye, sig="every hour": scribe.MedDraft(name="prednisolone acetate", eye=eye, sig=sig)  # noqa: E731
    for drafted, final, open_ in (([med("OD")], [med("OD", "hourly")], True), ([], [med("OD")], False)):
        ai.medications = drafted
        got = review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=1, ai=ai, masked=text, on_file={}, findings=ai.findings, billing=ai.billing,
                                       orders=ai.orders, medications=final, follow_up=ai.follow_up, stops=[], acks=[])["open"]
        assert any("no eye in the dictation" in i["message"] for i in got) is open_, (drafted, final)


def test_an_eye_borrowed_from_another_drug_is_still_asked_about():
    text = "Assessment: status post cataract surgery right eye, glaucoma both eyes. Plan: ketorolac four times a day, right eye, start latanoprost at bedtime. Return in one month."
    assert offers(text)["latanoprost"] == [["latanoprost", "NA", "at bedtime"]]
    assert own_words.as_dictated({"drug": "ketorolac", "eye": "OD", "directions": "four times a day"}, text)
    assert not own_words.as_dictated({"drug": "latanoprost", "eye": "OD", "directions": "at bedtime"}, text)


def test_a_second_eye_in_the_next_sentence_keeps_the_question():
    text = "Assessment: glaucoma both eyes. Plan: continue latanoprost at bedtime right eye. Same in the left eye for the glaucoma. Return in 3 months."
    row = {"medication_id": "1", "name": "latanoprost", "eye": "OD", "sig": "at bedtime", "active": True}
    assert "medications[latanoprost]" in [i["field"] for i in _evaluate(text, on_list=[row])["open"]]


def test_what_hangs_on_an_item_is_not_cut_off():
    text = "Plan: start latanoprost at bedtime both eyes, refer to retina right eye, she declined, return in 3 months."
    assert "she declined" in own_words.parts("orders[retina referral]", [text])[0]["words"]
    text = "Plan: prednisolone four times a day for a week, then twice a day for a week, then stop, start moxifloxacin four times a day right eye. Return in one week."
    assert offers(text)["prednisolone acetate"][0][2].endswith("then stop")
    assert offers("Plan: acyclovir ointment five times a day. Return in one week.") == {"acyclovir": [["acyclovir ointment", "NA", "five times a day"]]}
    sent = "Plan: acyclovir ointment five times a day."
    assert own_words.prescription("acyclovir", sent, sent)["oral"] is False       # an ointment needs its eye


def test_whose_eye_it_is():
    assert lines("Plan: right eye timolol twice a day, left eye latanoprost at bedtime.") == {"timolol": [("timolol", "OD", "twice a day")], "latanoprost": [("latanoprost", "OS", "at bedtime")]}
    assert lines("Plan: timolol twice a day, left eye SLT.", "timolol")[0][1] == "NA"      # the laser's eye
    for name, eye in (("doxycycline 100 mg", True), ("tobramycin 14 mg/ml", False), ("vancomycin 25 mg per ml", False)):      # a tablet has no eye, fortified drops do
        assert own_words.prescription(name.split()[0], f"Plan: {name} every hour.", f"Plan: {name} every hour.")["oral"] is eye
    two = "Assessment: wet macular degeneration both eyes, plan, Eylea right eye today, Vabysmo left eye today, both tolerated well, return in four weeks."
    assert own_words.parts("procedures[intravitreal injection]", [two])[0]["eye"] == "NA"
    own_words.parts("procedures[intravitreal injection]", ["No ocular history, plan, Avastin injected today, tolerated well, return in four weeks, call if there is pain."])      # "ocular" is no eye


def test_advice_goes_with_the_press_unless_somebody_else_asks_about_it():
    t = "Plan: moxifloxacin every hour right eye and erythromycin ointment at bedtime right eye, call if worse, return tomorrow."
    message = f'Moxifloxacin: a medication was dictated ("{t}") but is not in the draft'
    also = lambda others, filed="": own_words.extras("medications[moxifloxacin]", message, t, others, filed)["rx"][0]["also"]  # noqa: E731
    everything = {"medications[moxifloxacin]", "medications[erythromycin ointment]", "follow_up"}
    assert also(everything) == "call if worse"
    assert "return tomorrow" in also(everything - {"follow_up"})                       # nobody asks about it and the note does not hold it
    assert also(everything, "call if worse") == ""


def test_an_exam_of_both_eyes_does_not_choose_the_drops_eye():
    text = "Cornea clear both eyes. Assessment: iritis left eye. Plan: prednisolone acetate every hour while awake."
    assert own_words.eyes_of_the_visit(text) == {"OS"}
    line = {"drug": "prednisolone acetate", "directions": "every hour", "eye": "OD"}
    said = "Assessment: iritis both eyes. Plan: prednisolone acetate every hour right eye, timolol twice a day left eye."
    assert own_words.as_dictated(line, said) and not own_words.as_dictated({**line, "eye": "OS"}, said) and not own_words.as_dictated({**line, "directions": "every two hours"}, said)


def test_a_long_plan_is_read_quickly():
    t = "Plan: " + ", ".join(["timolol twice a day right eye", "latanoprost at bedtime left eye", "call if worse"] * 60) + "."
    at = time.perf_counter()
    own_words.extras("medications[timolol]", f'Timolol: a medication was dictated ("{t}") but is not in the draft', t, {"medications[timolol]"})
    assert time.perf_counter() - at < 2


@pytest.mark.parametrize("text, drug", [
    ("Plan: moxifloxacin four times a day right eye, prednisolone four times a day right eye, ketorolac twice a day right eye, all for one week. Return in one week.", "moxifloxacin"),
    ("Plan: ketorolac four times a day right eye. Prednisolone four times a day right eye, both for one month. Return in one week.", "ketorolac"),
    ("Plan: prednisolone acetate four times a day right eye. Return in one week, then twice a day for one week.", "prednisolone acetate"),
    ("Plan: Durezol 6 times a day OD. Return in 3 days, 4 times a day.", "difluprednate"),
    ("Plan: moxifloxacin every hour right eye. Return tomorrow, decrease to four times a day and add prednisolone.", "moxifloxacin"),
    ("Plan: timolol every morning both eyes. Pressure 24, twice a day.", "timolol"),
    ("Plan: timolol twice a day right eye, pressure 24, both eyes.", "timolol"),
])
def test_a_schedule_or_eye_said_further_on_takes_the_offer_away(text, drug):
    """The third reviewer: "all for one week", or a step behind the return visit, stood in no line and nobody asked."""
    assert drug not in offers(text)


def test_a_schedule_of_something_else_does_not():
    for text, drug in (("Plan: timolol twice a day both eyes, warm compresses twice a day, lid scrubs at bedtime. Return in 3 months.", "timolol"),
                       ("Plan: moxifloxacin four times a day right eye, prednisolone acetate four times a day right eye, then three times a day. Return in one week.", "moxifloxacin"),
                       ("Plan: latanoprost at bedtime both eyes, OCT macula, both eyes. Return in 3 months.", "latanoprost")):
        assert drug in offers(text), text


def test_a_combined_drop_is_never_offered_as_one_half():
    for pair in ("timolol dorzolamide", "timolol/brimonidine", "latanoprost timolol", "tobramycin loteprednol"):
        assert offers(f"Plan: start {pair} twice a day both eyes. Return in one month.") == {}, pair


def test_a_drug_for_later_or_from_an_old_visit_is_not_offered():
    for text in ("Plan: recheck in 3 months and start latanoprost at bedtime both eyes.",
                 "Plan: cataract surgery right eye, then moxifloxacin four times a day right eye and Pred Forte four times a day right eye.",
                 "June 4th visit, assessment, glaucoma both eyes, plan, start latanoprost at bedtime both eyes, return in 3 months."):
        assert offers(text) == {}, text


def _also(text, field):
    return own_words.extras(field, f'X: a medication was dictated ("{own_words.physician(text)}") but is not in the draft', text,
                            {f: [text] for f in ("medications[prednisolone acetate]", "medications[ketorolac]", "medications[moxifloxacin]", "follow_up") if own_words._takes(f, text)})["own"][0]


def test_a_limit_on_a_drug_named_twice_is_kept():
    text = "Plan: prednisolone and ketorolac four times a day right eye, stop ketorolac in two weeks."
    assert _also(text, "medications[prednisolone acetate]")["also"] == "stop ketorolac in two weeks"
    text = "Assessment, status post cataract surgery right eye, plan, moxifloxacin, prednisolone, and ketorolac four times a day right eye, discontinue ketorolac in two weeks, shield at night, return in one month."
    got = _also(text, "medications[prednisolone acetate]")
    assert got["words"] == "moxifloxacin, prednisolone, and ketorolac four times a day right eye" and got["also"] == "discontinue ketorolac in two weeks, shield at night"
    text = "Assessment, iritis right eye, plan, prednisolone acetate four times a day right eye, left eye next week, return in 4 days."
    assert "left eye next week" in _also(text, "medications[prednisolone acetate]")["words"]


def test_every_drug_of_a_spoken_list_is_asked_about():
    text = "Assessment, status post cataract surgery right eye, plan, moxifloxacin, prednisolone, and ketorolac four times a day right eye, shield at night, return in one month."
    assert offers(text) == {"moxifloxacin": [["moxifloxacin", "OD", "four times a day"]], "prednisolone acetate": [["prednisolone", "OD", "four times a day"]],
                            "ketorolac": [["ketorolac", "OD", "four times a day"]]}


@pytest.mark.parametrize("assessment, eyes", [
    ("iritis left eye", {"OS"}), ("glaucoma both eyes", {"OD", "OS"}), ("cataract surgery right eye, glaucoma both eyes", {"OD", "OS"}), ("allergic conjunctivitis", {"OD", "OS"}),
    ("iritis right eye, sorry, left eye", set()), ("corneal ulcer left eye, right eye normal", set()), ("prosthesis right eye, open angle glaucoma left eye", set()),
])
def test_the_eyes_the_assessment_is_surely_about(assessment, eyes):
    assert own_words.eyes_of_the_visit(f"Cornea clear both eyes. Assessment: {assessment}. Plan: moxifloxacin every hour.") == eyes


def test_a_renamed_line_keeps_the_question_about_a_guessed_eye():
    text = "Assessment: iritis both eyes. Plan: prednisolone acetate every two hours. Return in one week."
    ai = scribe.structure(text, {})
    ai.medications = [scribe.MedDraft(name="prednisolone acetate", eye="OD", sig="every two hours")]
    got = review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=1, ai=ai, masked=text, on_file={}, findings=ai.findings, billing=ai.billing, orders=ai.orders,
                                   medications=[scribe.MedDraft(name="Pred Forte", eye="OD", sig="every two hours")], follow_up=ai.follow_up, stops=[], acks=[])["open"]
    assert any("no eye in the dictation" in i["message"] for i in got)


# ---------- no sure line: the words laid out for the physician ----------

def cards(text):
    d = scribe.structure(text, {})
    d.review = scribe.review(d, text, {})
    return {i["field"]: i for i in review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=1, ai=d, masked=text, on_file={}, findings=d.findings, billing=d.billing,
                                                            orders=d.orders, medications=d.medications, follow_up=d.follow_up, stops=[], acks=[])["open"]}


def test_an_unsure_drug_can_be_written_from_its_own_words():
    text = ("Cornea right eye 2 mm central infiltrate. Assessment: bacterial corneal ulcer right eye. Plan: Corneal scraping and culture taken from the right eye today. "
            "Moxifloxacin every hour right eye. Return tomorrow. Call her with the culture result in three days.")
    i = cards(text)["medications[moxifloxacin]"]
    assert ("rx" in i) != ("write" in i)                  # one or the other, never both
    text = "Assessment: iritis right eye. Plan: Prednisolone acetate every hour right eye, but she wants to think it over. Return tomorrow."
    i = cards(text)["medications[prednisolone acetate]"]
    assert "rx" not in i and [(x["name"], x["eye"], x["sig"]) for x in i["write"]] == [("prednisolone acetate", "OD", "every hour, but she wants to think it over")], "nothing behind the name is left out"
    assert "Return tomorrow" in i["write"][0]["said"]     # the sentences around it are shown with the form


def _form(plan, drug, assessment="glaucoma both eyes"):
    """Name, eye and directions of every form the review offers for this drug."""
    return [(x["name"], x["eye"], x["sig"]) for i in cards(f"Assessment: {assessment}. Plan: {plan} Return in one week.").values() for x in i.get("write", []) if drug in x["name"].lower()]


@pytest.mark.parametrize("own, said, want", [
    ("moxifloxacin four times a day right eye, or left eye rather", "", "NA"), ("moxifloxacin four times a day", "", "NA"), ("moxifloxacin four times a day both eyes", "", "OU"),
    ("Left eye start timolol twice a day", "", "OS"), ("moxifloxacin hourly right eye", "moxifloxacin hourly right eye. Return tomorrow. Wait, that should be the left eye.", "NA"),
    # another drug's eye, or the eye that is only watched
    ("atropine twice a day, right eye observe", "For the left eye prednisolone every two hours and atropine twice a day, right eye observe.", "NA"),
    ("prednisolone every hour, left eye four times a day", "Right eye prednisolone every hour, left eye four times a day.", "NA"),
    ("continue latanoprost right eye at bedtime", "Left eye prednisolone every two hours, continue latanoprost right eye at bedtime.", "NA"),      # two eyes: the physician says which
    ("timolol twice a day and left eye", "Right eye, timolol twice a day and left eye, latanoprost at bedtime.", "NA"), ("prednisolone every two hours OD", "Prednisolone every two hours OD. Oops, OS.", "NA"),
    ("prednisolone every two hours right eye", "Prednisolone every two hours right eye. Wrong eye.", "NA"), ("prednisolone every two hours right eye", "Prednisolone every two hours right eye. The left eye.", "NA"),
])
def test_the_eye_of_the_form_is_never_a_guess(own, said, want):
    drug = own_words._drugs(own)[0][2]
    assert own_words.as_said(drug, own, said)["eye"] == want


def test_the_directions_of_the_form_are_the_drugs_own():
    left = lambda plan: [(x["name"].lower(), x["eye"], x["sig"]) for x in own_words.not_prescribed(plan, [], [])]  # noqa: E731
    assert left("Fortified vancomycin 25 mg per ml and fortified tobramycin 14 mg per ml alternating every half hour right eye.")[1] == ("fortified tobramycin 14 mg per ml", "OD", "alternating every half hour")
    assert left("Prednisolone acetate every hour, stop. Return tomorrow.") == [] or "stop" in left("Prednisolone acetate every hour, stop. Return tomorrow.")[0][2]
    assert left("Ketorolac and prednisolone, both four times a day, left eye.")[0][0] == "ketorolac"
    assert left("Prednisone 60 mg by mouth daily and prednisolone drops four times a day both eyes.") == [("prednisone 60 mg", "NA", "by mouth daily"), ("prednisolone", "OU", "four times a day")]
    assert left("Moxifloxacin every hour right eye. Moxifloxacin twice a day left eye.") == [("moxifloxacin", "NA", "every hour right eye"), ("moxifloxacin", "OS", "twice a day")]
    assert left("Lodine 400 mg twice a day, prednisolone right eye.")[-1] == ("prednisolone", "OD", ""), "not the schedule of a drug nobody knows"
    assert left("She was on prednisolone twice a day, now prednisolone every hour left eye.")[-1][2] != "twice a day"
    assert left("Every morning timolol OD and brimonidine OS every eight hours.")[0] == ("timolol", "NA", "")
    assert left("Prednisolone four times a day right eye. Then twice a day after one week.")[0][2] == "four times a day. Then twice a day after one week"
    assert left("Prednisolone every hour while the lens is in.")[0][2] == "every hour while the lens is in"


@pytest.mark.parametrize("plan, new, old", [
    ("Change ofloxacin to moxifloxacin every hour right eye.", "moxifloxacin", "ofloxacin"), ("Switch from ofloxacin to moxifloxacin every hour right eye.", "moxifloxacin", "ofloxacin"),
    ("Instead of ofloxacin use moxifloxacin every hour right eye.", "moxifloxacin", "ofloxacin"), ("Replace latanoprost with Vyzulta at bedtime both eyes.", "vyzulta", "latanoprost"),
    ("Trade latanoprost for Vyzulta at bedtime both eyes.", "vyzulta", "latanoprost"), ("Substitute Lumigan for latanoprost at bedtime both eyes.", "lumigan", "latanoprost"),
])
def test_only_the_new_drug_of_a_change_is_offered(plan, new, old):
    got = [x["name"].lower() for x in own_words.not_prescribed(plan, [], [])]
    assert got == [new] and old not in " ".join(x[0].lower() for x in _form(plan, old))


@pytest.mark.parametrize("plan, wanted", [
    ("Decided not to start timolol twice a day.", False), ("She does not want to start timolol twice a day.", False), ("Timolol was stopped.", False), ("Timolol is not needed.", False),
    ("Continue holding timolol.", False), ("She is allergic to timolol.", False), ("Pressure is not low enough add timolol twice a day both eyes.", True), ("Do not stop the timolol, twice a day both eyes.", True),
    ("Timolol twice a day both eyes for a week then stop.", True), ("Call me if vision drops, continue timolol twice a day both eyes.", True), ("Timolol twice a day both eyes given penicillin allergy.", True),
    ("Stop the timolol sample she has, start timolol 0.5% twice a day both eyes.", True), ("No asthma no COPD timolol twice a day both eyes.", True), ("She cannot take timolol.", False), ("Discussed starting timolol, will observe.", False),
    ("Her mother uses timolol.", False), ("Timolol too expensive.", False),
    ("Restart the timolol she stopped two weeks ago, twice a day both eyes.", True), ("Timolol.", True), ("Not improving on latanoprost so timolol twice a day both eyes.", True),
])
def test_what_is_nothing_to_prescribe(plan, wanted):
    assert any(x["name"].lower().startswith("timolol") for x in own_words.not_prescribed(plan, [], [])) == wanted


def test_only_a_drug_the_patient_is_told_to_use_can_be_written():
    for text in ("Plan: Stop timolol both eyes. Return in 3 months.", "Plan: She refused latanoprost. Return in 3 months.", "Plan: If the pressure rises, start timolol twice a day. Return in 3 months."):
        assert all("write" not in i for i in cards("Assessment: glaucoma both eyes. " + text).values()), text


def _left(plan, meds=(), chart=()):
    return [x["words"] for x in own_words.not_prescribed(plan, [scribe.MedDraft(name=n, eye=e, sig=s) for n, e, s in meds],
                                                         [{"med_id": "1", "name": n, "eye": e, "sig": s, "encounter_id": None} for n, e, s in chart])]


def test_a_drug_that_stays_plan_text_is_named():
    plan = "Moxifloxacin every hour right eye. Return tomorrow."
    assert _left(plan) == ["Moxifloxacin every hour right eye"]
    assert _left(plan, meds=[("Vigamox", "OD", "every hour")]) == [], "a brand of the same drug prescribes it"
    assert _left(plan, meds=[("moxifloxacin", "OS", "every hour")]) != [], "the other eye does not"
    assert _left("Continue latanoprost at bedtime both eyes.", chart=[("latanoprost", "OU", "at bedtime")]) == []
    assert _left("Increase latanoprost to twice a day both eyes.", chart=[("latanoprost", "OU", "at bedtime")]) != []
    for quiet in ("Stop timolol both eyes.", "If the pressure rises, start timolol twice a day.", "Should we start timolol twice a day?", "She refused latanoprost."):
        assert _left(quiet) == [], quiet


def test_the_correct_visits_name_nothing_and_a_lost_prescription_is_always_named():
    import json
    from pathlib import Path
    for v in json.loads((Path(__file__).parent / "whole_visits.json").read_text(encoding="utf-8")):
        chart = (v.get("chart") or {}).get("medications") or []
        assert _left(v["p"], v["meds"], chart) == [], v["name"]
        text = " ".join(f"{n} {sig} {eye}." for n, eye, sig in v["meds"] if own_words._drugs(n) and sig != "continue")
        assert len(_left(text)) == len({n for n, _, sig in v["meds"] if own_words._drugs(n) and sig != "continue"}), text


@pytest.mark.parametrize("later", ["That is for the other one.", "Contralateral eye please.", "Flip that.", "I have the sides mixed up.", "Not the right.", "Also the fellow eye.",
                                   "Moxifloxacin and natamycin are for the left eye.", "Confirming laterality: left."])
def test_an_eye_that_is_spoken_against_afterwards_stays_open(later):
    assert own_words.not_prescribed(f"Natamycin hourly while awake right eye. {later}", [], [])[0]["eye"] == "NA"


@pytest.mark.parametrize("words", ["and patch the left eye", "with a shield on the left eye", ", spare the right eye", ", not in the left eye", ", cataract surgery left eye in June", ", OCT left eye next time",
                                   "until the left eye surgery", ", left eye looks good", ", history of trauma left eye", ", last month it was the right eye"])
def test_an_eye_that_belongs_to_something_else_is_not_the_drugs(words):
    """Only known words may stand between a drug and its eye."""
    assert {x["eye"] for x in own_words.not_prescribed(f"Prednisolone four times a day {words}.", [], [])} == {"NA"}
    text = f"Assessment: uveitis. Plan: prednisolone four times a day {words}."
    assert not any(eye not in ("NA",) for lines in offers(text).values() for _, eye, _ in lines)


@pytest.mark.parametrize("later, sig", [("Seven day course.", "four times a day. Seven day course"), ("We will taper it over six weeks.", "four times a day. We will taper it over six weeks"),
                                        ("Ends on Sunday.", "four times a day. Ends on Sunday"), ("Return in one week.", "four times a day"),
                                        ("Cyclopentolate at night. After three days the steroid goes to twice a day.", "")])
def test_what_is_said_about_time_afterwards_is_in_the_directions_or_they_stay_empty(later, sig):
    lines = own_words.not_prescribed(f"Prednisolone four times a day right eye. {later}", [], [])
    assert lines[0]["sig"] == sig and all("steroid" not in x["sig"] for x in lines)


@pytest.mark.parametrize("plan, listed, names", [("Rocklatan both eyes.", "latanoprost", ["Rocklatan"]), ("Combigan both eyes.", "brimonidine 0.2%", ["Combigan"]), ("Cosopt both eyes.", "dorzolamide/timolol", []),
                                                 ("Upgrade latanoprost to Rocklatan nightly both eyes.", "latanoprost", ["Rocklatan"]), ("Get her on Cequa.", "timolol", ["Cequa"]),
                                                 ("To stop the itching Pataday daily both eyes.", "timolol", ["Pataday"]), ("Given the timolol allergy dorzolamide three times a day both eyes.", "latanoprost", ["dorzolamide"]),
                                                 ("Eylea right eye today and prednisolone four times a day.", "latanoprost", ["prednisolone"])])
def test_a_part_of_a_combined_drug_on_the_list_is_not_the_drug(plan, listed, names):
    assert [x["name"] for x in own_words.not_prescribed(plan, [], [{"name": listed, "eye": "OU", "sig": "at bedtime"}])] == names


@pytest.mark.parametrize("paper", ["Work note for two days.", "School note for today.", "Prior auth for Eylea right eye.", "Work note until Friday."])
@pytest.mark.parametrize("line", ["Start timolol twice a day both eyes.", "Start latanoprost at bedtime both eyes.", "Start brimonidine twice a day left eye.", "Start ketorolac four times a day left eye."])
def test_a_paper_beside_a_drug_takes_nothing_from_it(line, paper):
    """Before, 0 of 10 drugs kept their one press beside a work note or a prior authorization."""
    name, went = line.split()[1], []
    for plan in (line, f"{line} {paper}", f"{paper} {line}"):
        said = f"Plan: {line}" if plan.startswith(line) else line
        r = own_words.prescription(name, said, f"Assessment: dry eye both eyes. Plan: {plan} Return in 4 months.")
        went.append(r and (r["name"], r["eye"], r["sig"]))
    assert went[0] and went == [went[0]] * 3


def test_a_paper_for_this_very_drug_and_the_other_eye_is_no_help():
    line = "Plan: Start brimonidine twice a day left eye."
    assert own_words.prescription("brimonidine", line, f"Assessment: glaucoma both eyes. {line} Return in 4 months.")
    assert own_words.prescription("brimonidine", line, f"Assessment: glaucoma both eyes. {line} Prior auth for brimonidine right eye. Return in 4 months.") is None


@pytest.mark.parametrize("line, paper", [
    ("Start timolol twice a day both eyes.", "Prior auth for Rocklatan both eyes because timolol gave her asthma."),
    ("Start ketorolac four times a day right eye.", "Work note for two days because he is allergic to ketorolac."),
    ("Start Durezol four times a day right eye.", "Work note for two days because she uses the drops every hour for two days."),
    ("Start moxifloxacin four times a day right eye.", "School note. Five days."),
])
def test_what_a_paper_says_of_the_drug_still_counts(line, paper):
    name = line.split()[1]
    assert own_words.prescription(name, f"Plan: {line}", f"Assessment: dry eye both eyes. Plan: {line} {paper} Return in 4 months.") is None
