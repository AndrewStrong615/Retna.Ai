"""app/own_words.py: a dictated drug read as the line one press may prescribe, the item's own part of a long sentence, and its eye.

Nothing is prescribed by the server: these are the words a button shows in full. What may never happen is an offer for a drug that was stopped, refused,
conditional, corrected or somebody else's, or a line with another eye or schedule than the one dictated."""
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
