"""An instruction said to the assistant in the dictation ("Chart, order an OCT of the nerve, both eyes."): the word "Chart" is on no order and in no plan, and the eye in the
sentence counts. The page writes the sentence without "Chart" (web/lib/assistant/doing.ts); this is the same for whatever reaches the server with it."""
import pytest

from app import deid, plan_lines, scribe
from tests.test_additions import add
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

NOTE = " Lens OS 2+ NS. Assessment: cataract OS. Plan: observe. Return in 6 months."


@pytest.mark.parametrize("said, out", [
    ("Chart, order an OCT of the nerve both eyes.", "Order an OCT of the nerve both eyes."), ("Lens clear. Chart: see him back in 7 weeks.", "Lens clear. See him back in 7 weeks."),
    ("chart. please refer to retina.", "Please refer to retina."), ("Hey chart, tell the front desk to call her daughter.", "Tell the front desk to call her daughter."), ("Chart order an OCT.", "Order an OCT."),
    ("Chart, refer to retina, she had a tear last year.", "Refer to retina, she had a tear last year."), ("Chart, tell the front desk she missed her appointment.", "Tell the front desk she missed her appointment."),
    ("Plan: observe.\nChart, letter to her PCP.", "Plan: observe.\nLetter to her PCP."),
])
def test_the_name_of_the_assistant_is_taken_off_an_instruction(said, out):
    assert deid.mask(said) == out


@pytest.mark.parametrize("said", ["Chart the pressures.", "Chart reviewed.", "Chart order reviewed.", "Chart, pressure 18 right eye.", "The chart, order OCT.", "Chart notes from Dr. Kim reviewed.", "Charts, records and letters reviewed.",
                                  "Old chart. Orders reviewed.", "Eye chart, letters 20/40.", "Snellen chart: letter F missed.", "Chart, orders and notes reviewed.", "Chart, see note.", "Chart: do not dilate.",
                                  # what was done earlier is history (review, 2026-12-26)
                                  "Chart: stop timolol 2022 because of asthma.", "Chart: start latanoprost 2021, stopped 2022.", "Chart: follow up in 3 months was missed.", "Chart, refer to Dr. Kim's note for details.", "Chart, order OCT was not done.", "Chart. Ask him to read the last line."])
def test_other_charts_stay(said):
    assert deid.mask(said) == said


@pytest.mark.parametrize("said, eye", [
    ("Order an OCT of the nerve, both eyes.", "OU"), ("Order an OCT of the nerve both eyes.", "OU"), ("Order visual field for the left eye today.", "OS"), ("Order an OCT of the right eye at the next visit.", "OD"), ("Get an OCT, right eye, today.", "OD"),
    # whose eye it is is not sure: no eye is filed, and the review asks
    ("Order an OCT, corneal ulcer left eye.", "NA"), ("Order an OCT of the nerve left eye has a corneal ulcer.", "NA"), ("Order OCT, right eye, sorry, left eye.", "NA"), ("Order an OCT right eye and visual field left eye.", "NA"),
    ("Order an OCT, not the left eye.", "NA"), ("Order an OCT, the left eye is painful.", "NA"), ("Order an OCT of the other eye, left eye had it.", "NA"), ("Order an OCT.", "NA"),
    ("Schedule cataract surgery, left eye.", "NA"), ("Refer to retina with OCT of the left eye.", "NA"), ("Order OCT with visual field, right eye.", "NA"), ("Order OCT visual field, right eye.", "NA"), ("Refer to retina for the left eye.", "OS"), ("Order OCT of the macula and visual field, both eyes, in 2 weeks.", "OU"),
    # the eye that stands last is not always the one that is meant (review, 2026-12-26)
    ("Schedule cataract surgery two weeks after the right eye.", "NA"), ("Schedule the second eye two weeks after the right eye.", "NA"), ("Schedule cataract surgery following the left eye.", "NA"), ("Order an OCT and skip the left eye.", "NA"),
    ("Order an OCT instead of the right eye.", "NA"), ("Order OCT of the macula to compare with the right eye.", "NA"), ("Order an OCT exactly as in the left eye.", "NA"), ("Order an OCT and start timolol in the left eye.", "NA"), ("Order an OCT and patch the left eye.", "NA"),
    ("Refer to retina and get an OCT left eye.", "NA"), ("Order an OCT and leave out the left eye.", "NA"), ("Order an OCT to check the thickness, right eye.", "NA"), ("Order an OCT for all but the prosthetic, left eye.", "NA"), ("Schedule laser once the pressure is down in the fellow, left eye.", "NA"),
    ("Order an OCT today and phaco right eye in 2 weeks.", "NA"), ("Order an OCT this week and right eye surgery next month.", "NA"), ("Order an OCT right eye and refer to glaucoma.", "NA"), ("Order an OCT, cataract surgery right eye.", "NA"), ("Order a visual field, phaco right eye.", "NA"), ("Schedule cataract surgery, yag left eye.", "NA"), ("Order an OCT, do the laser left eye.", "NA"), ("Refer her to retina, cataract surgery left eye.", "NA"),
    ("Order a visual field and photos of the right eye.", "NA"), ("We get an OCT of the right eye. It was normal.", "NA"), ("The new specialist will get an OCT of the right eye.", "NA"), ("Order visual field in 2 weeks, at the right eye injection visit.", "NA"),
])
def test_the_eye_named_in_words_is_the_eye_of_the_order(said, eye):
    note = NOTE.replace("OS", "OU")
    r = scribe.structure(said + note, {})
    r.review = scribe.review(r, said + note, {})
    assert [o.eye for o in r.orders] == [eye]
    asked = [i for i in r.review if i.kind in scribe.BLOCKING and "eye" in i.message.lower()]
    assert not asked if eye != "NA" or said == "Order an OCT." else asked, [i.message for i in r.review]


@pytest.mark.parametrize("behind", ["Sorry, left eye.", "No, the left eye.", "Nope, left eye.", "Hmm, left.", "Left eye, that is.", "The other eye, please.", "I misspoke, left eye.", "I said right, but left.", "Do the left eye instead.", "Better do both eyes.", "The left one too.",
                                    "I got the eyes mixed up.", "Patient has it in the left eye.", "Never mind the OCT.", "He wants the left done first.", "The right eye was done in May.", "And the left eye.", "Lens clear. Cornea clear. Sorry, the OCT is for the left eye.",
                                    # third review: words of the exam, of a pressure or of a plan in a correction, and corrections that name no eye
                                    "The lens on the right is worse, so that one first.", "The surgery is for the left lens.", "I want the left lens done.", "Left lens.", "The lens on the left is the one.", "Vision is better there, so do the right one.", "Pressure is high in the left so do that one.",
                                    "Order it for the left.", "Schedule left first.", "Schedule it for the left lens.", "Plan is for the left eye.", "Stop, left eye.", "Exam was left.", "Start with the left.", "The opposite one.", "Opposite.", "Swap that.", "On second thought no.", "Hmm no.",
                                    "I misspoke.", "Let me rephrase that.", "Let me start over.", "Take that back.", "Scrap that.", "Drop that.", "Omit that.", "Undo that.", "Don't.", "Not needed.", "She does not want it.", "That was for the last patient.", "Order an OCT of the macula, left eye.", "Get RNFL, left eye.", "Order macular scan, left eye.",
                                    "Observe for now.", "Continue observation.", "Assessment: macular edema both eyes with photography both eyes.", "Assessment: macular hole right eye so photograph right eye and left eye lost to trauma.", "Assessment: ptosis LUL.", "Assessment: macular hole H35.342.", "Bilateral.", "Contralateral please.", "L eye.", "Lt eye.", "LE.", "O.S.", "I confused the eyes.", "Laterality uncertain.", "Double check which eye.", "Assessment: macular hole. Disregard the above.",
                                    "Assessment: macular hole. Image both.", "Assessment: macular hole. Nope.", "Assessment: macular edema, get left eye.", "Assessment: macular hole O.S.", "Assessment: macular hole 0S.", "Assessment: macular edema OS2.", "Assessment: macular hole, lt eye.", "Assessment: cataract, worse on the L.", "Assessment: cataract both eyes. Left to be done.", "Let us go with the left eye.", "Switch to the left.", "He prefers the left.", "Oops, left.", "My mistake, left eye.", "Change of plan, left eye.", "Assessment: cataract both eyes. Start with the left.",
                                    "Return visit for the left eye.", "Continue with the left eye."])
def test_what_is_said_behind_an_order_may_take_its_eye_back(behind):
    for eye in ("right eye", "both eyes"):
        r = scribe.structure(f"Order an OCT of the macula, {eye}. " + behind + NOTE.replace("OS", "OD"), {})
        assert r.orders[0].eye == "NA", eye


@pytest.mark.parametrize("behind", ["Pressure 15 right, 16 left.", "Vision 20/40 right eye, 20/25 left eye.", "Cornea clear both eyes. Lens 2 plus nuclear sclerosis both eyes. Macula flat both eyes.", "Start latanoprost at bedtime both eyes.", "Order a visual field, both eyes.", "Refer to retina.",
                                    "Return in 4 weeks with dilation.", "Assessment: glaucoma both eyes, moderate. Dry eye.", "Assessment: cataract right eye. Plan: observe. Follow up in 6 months."])
def test_the_rest_of_an_ordinary_visit_leaves_the_eye_alone(behind):
    assert scribe.structure("Order an OCT of the nerve, right eye. " + behind, {}).orders[0].eye == "OD"


@pytest.mark.parametrize("before", ["She wants the left eye done.", "Lens OD clear, lens OS 3 plus nuclear sclerosis.", "Assessment: dry eye both eyes, macular hole left eye. Plan: observe.", "Impression: retinal detachment left eye, right eye normal. Plan: observe."])
def test_the_other_eye_named_in_front_of_it_is_asked_about_too(before):
    assert scribe.structure(before + " Refer to retina, right eye.", {}).orders[0].eye == "NA"
    assert scribe.structure("Refer to retina, right eye. " + before, {}).orders[0].eye == "NA"


@pytest.mark.parametrize("before,eye", [("Right eye is prosthetic.", "NA"), ("I may have the eyes reversed.", "NA"), ("Lt eye is the bad one.", "NA"), ("Not sure which eye.", "NA"), ("Horseshoe tear superotemporal right eye.", "OD"), ("Vision hand motion right eye.", "OD"), ("Dry eye symptoms.", "OD"), ("Letter to her PCP.", "OD"), ("The scan is for the red eye.", "NA"), ("The hole is in the painful one.", "NA"), ("Letter to Dr. Kim asking where the hole is.", "NA"), ("Tell the front desk she needs the left eye.", "NA"), ("Tell the tech the other one.", "NA"), ("Cornea clear both eyes.", "OD"), ("The right eye was done last year.", "NA"), ("Blurry vision right eye for 2 weeks.", "OD"), ("Here for a follow up.", "OD"), ("Lens OD 3 plus nuclear sclerosis.", "OD")])
def test_what_is_said_of_the_same_eye_elsewhere(before, eye):
    assert scribe.structure(before + " Refer to retina, right eye. Assessment: cataract right eye. Plan: observe.", {}).orders[0].eye == eye
    assert scribe.structure("Refer to retina, right eye. Assessment: cataract right eye. Plan: observe. " + before, {}).orders[0].eye == (eye if before.startswith(("Letter", "Lens", "Cornea")) else "NA")


def test_the_right_eye_is_ordered_and_only_the_left_is_ill():
    assert scribe.structure("Schedule cataract surgery, right eye. Assessment: cataract left eye, visually significant. Plan: observe.", {}).orders[0].eye == "NA"
    r = scribe.structure("Lens OS 2+ NS. Assessment: cataract left eye. Plan: Observe. Schedule cataract surgery, right eye.", {})
    assert [o.eye for o in r.orders] in ([], ["NA"])
    assert [i for i in scribe.review(r, "Lens OS 2+ NS. Assessment: cataract left eye. Plan: Observe. Schedule cataract surgery, right eye.", {}) if i.kind in scribe.BLOCKING]


def test_weeks_are_no_street():
    """"7 weeks with Dr." was taken for the address of a Drive, and the return visit was gone."""
    assert deid.mask("Return in 7 weeks with Dr. Kim.") == "Return in 7 weeks with Dr. Kim." and deid.mask("Return in 48 hours with Dr. Kim.") == "Return in 48 hours with Dr. Kim."
    assert all(deid.mask(x) == x for x in ("Return in 3 months see Dr. Lee.", "Return in 4 weeks Dr. Kim.", "Return in 2 weeks CT orbits.", "Return in 3 months okay to drive.", "Follow up in 1 week post op Dr. Lee."))
    assert all(deid.mask(f"She lives at {x}.") == "She lives at [ADDRESS]" for x in ("12 Old Mill Road", "14 Day Street", "5 Month Lane", "9 Days Court", "12 Day Drive", "12 Oak Ct", "7 Kings Way", "22 Day St", "310 Weeks Dr", "18 Day Lily Way", "77 Hour Glass Dr", "14 Day And Night Lane", "15 Minutes From Town Road", "12 Day At Rest Road"))
    assert deid.mask("She lives in 12 Week Dr with her son. New address: in 30 Day Dr, Apt 4. They live up 9 Day Drive. She is back in 12 Day Drive with her son, visit her in 30 Day Dr, second floor.") == "She lives in [ADDRESS] with her son. New address: in [ADDRESS], Apt 4. They live up [ADDRESS] She is back in [ADDRESS] with her son, visit her in [ADDRESS], second floor."


def test_said_to_the_assistant_and_made_into_a_note(env, h):
    said = "Chart, order an OCT of the nerve both eyes." + NOTE.removesuffix(" Return in 6 months.") + " Chart, see him back in 7 weeks."
    eid, _, note, _ = new_visit(env["client"], h, said)
    assert [(o["title"], o["eye"]) for o in note["orders"]] == [("Order an OCT of the nerve both eyes", "OU")]
    assert "chart" not in (note["findings"]["plan_text"] + (note["follow_up"] or "")).lower() and "7 weeks" in note["follow_up"]
    assert not [i for i in note["review"] if i["kind"] in scribe.BLOCKING], note["review"]
    assert owner_rows(env, "SELECT transcript FROM notes WHERE encounter_id = %s", eid)[0]["transcript"] == said          # what was said is kept as it was said


@pytest.mark.parametrize("words, kind", [("Order an OCT of the nerve, both eyes.", "orders"), ("Refer to retina.", "orders"), ("Return in 7 weeks.", "asked"), ("Refill latanoprost, both eyes.", "asked"),
                                         ("Tell the front desk to call her daughter.", "asked"), ("Remind the patient to bring her glasses.", "asked")])
def test_a_line_added_to_a_note_is_filed_or_asked_about(words, kind):
    _, mine, _, asked = add(words)
    assert (any(words.rstrip(".") == o.title for o in mine.orders) and not asked) if kind == "orders" else asked, (mine.orders, asked)


@pytest.mark.parametrize("words", ["Tell the front desk to call her daughter.", "Ask the technician to repeat the pressure.", "Remind her to bring her glasses.", "Let the front desk know that she needs an interpreter.",
                                   "Tell her not to drive.", "Tell her to use warm compresses.", "Tell the front desk not to call her at work."])
def test_told_before_the_plan_was_said(words):
    """In the middle of the exam it stands in no plan: before, nobody was told and nobody was asked."""
    text = "Lens OS 2+ NS. " + words + " Assessment: cataract OS. Plan: observe. Return in 6 months."
    r = scribe.structure(text, {})
    assert plan_lines.lines(text, r.findings.plan_text, r.findings.plan_text, r.orders, r.billing) == [words.rstrip(".")]


@pytest.mark.parametrize("words", ["Tell me about the pain.", "She was told to call the front desk.", "The front desk told her to come.", "Ask about flashes.", "He asked the technician to stop.", "I told the patient to use tears.", "Remind me to check the angle.", "Tells the technician to hurry.", "Tell the patient to look up.", "Tell her to blink.", "Tell her to keep looking straight ahead.", "Tell him to put his chin on the rest.",
                                   "Tell her to say which is better, one or two.", "Tell her to count my fingers.", "Tell him to try again.", "Tell him to wait outside until the drops work.", "Ask the tech to turn off the lights.", "Ask staff to close the door."])
def test_talk_in_the_exam_is_no_task(words):
    text = "Lens OS 2+ NS. " + words + " Assessment: cataract OS. Plan: observe. Return in 6 months."
    r = scribe.structure(text, {})
    assert plan_lines.lines(text, r.findings.plan_text, r.findings.plan_text, r.orders, r.billing) == []
