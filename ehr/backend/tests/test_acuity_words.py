"""Dictated vision against what the technician measured: which eye each value belongs to, and vision too poor for the letter chart
("hand motion"), which was never compared before. Synthetic sentences only."""
import itertools

import pytest

from app import scribe_review as R
from app.ambient import grounding, reconcile
from tests.ambient.test_provider_path import pfact

ON_FILE = {"va_sc_od": "20/40", "va_sc_os": "20/25"}
WORDINGS = ["Vision {a} right, {b} left.", "Right eye {a}, left eye {b}.", "Right eye, {a}, left eye, {b}.", "{a} in the right eye and {b} in the left eye.",
            "Vision right {a} and left {b}.", "{a} OD, {b} OS", "OD {a} OS {b}", "The right eye sees {a}, the left {b}.",
            "In the right eye, vision without correction is {a}, and {b} in the left.", "{a} right eye {b} left eye",
            "The right is {a} but the left is {b}.", "With the right eye she reads {a} and with the left {b}."]


@pytest.mark.parametrize("wording", WORDINGS)
def test_each_value_goes_to_its_own_eye(wording):
    for a, b in itertools.product(["20/40", "20/25", "20/60", "hand motion", "counting fingers"], repeat=2):
        want = {k for k, v in (("va_sc_od", a), ("va_sc_os", b)) if v != ON_FILE[k]}
        assert {i[1] for i in R.check_va(wording.format(a=a, b=b), ON_FILE)} == want, (a, b)


def said(text, **on_file):
    return [i[2] for i in R.check_va(text, on_file)]


def test_very_poor_vision_is_compared():
    assert said("Vision is hand motion in the left eye.", va_cc_os="20/40") == ["VA OS: dictated HM, technician recorded 20/40"]
    assert said("No light perception in the right eye.", va_sc_od="LP") == ["VA OD: dictated NLP, technician recorded LP"]
    assert said("The left eye is 20/40.", va_sc_os="CF") == ["VA OS: dictated 20/40, technician recorded CF"]
    assert said("Counting fingers in the left eye.", va_sc_os="CF") == said("Hand movements only, right eye.", va_sc_od="HM") == []
    assert said("Visual fields are full to finger counting in the right eye.", va_sc_od="20/20") == []       # a field test, not an acuity


def reasons(text, value, measure="va", eye="OS", **kw):
    return grounding.check(text, 0, len(text), pfact("u1", text, "measurement", measure=measure, value=value, eye=eye, **kw))[1]


@pytest.mark.parametrize("text,value", [
    ("Left eye hand motion only.", "HM"), ("Left eye is counting fingers.", "CF"), ("Left eye, no light perception.", "NLP"),
    ("Left eye has light perception.", "LP"), ("Left eye vision is twenty two hundred.", "20/200"), ("Left eye twenty over four hundred.", "20/400")])
def test_a_recorded_very_poor_vision_is_supported_by_its_words(text, value):
    assert reasons(text, value) == []


@pytest.mark.parametrize("text,value", [
    ("Left eye hand motion only.", "CF"), ("Left eye, no light perception.", "LP"), ("Left eye has light perception.", "NLP"),
    ("Left eye is not hand motion.", "HM"), ("Left eye vision is blurry.", "HM"), ("Left eye fields full to counting fingers.", "CF"),
    ("Left eye went from counting fingers to hand motion.", "HM"), ("Left eye vision is twenty two hundred.", "20/100"),
    ("Left eye vision is twenty two hundred.", "20/20"), ("Left eye hand motion only.", "poor"), ("Left eye hand motion.", "hand motion or CF"),
    ("Left eye cannot see hand motion.", "HM"), ("Left eye better than hand motion.", "HM"), ("Left eye pain with hand motion.", "HM"),
    ("Left eye lost even light perception.", "LP"), ("Left eye scheduled for LP.", "LP"), ("Left optic disc swelling, needs an LP.", "LP"),
    ("Left eye worse than counting fingers.", "CF"), ("Left eye can count fingers in all quadrants.", "CF"),
    ("Left eye twenty two hundred microns thick.", "20/200"), ("Left eye thickness twenty two hundred.", "20/200"),
    ("Is the left eye hand motion?", "HM"), ("Is the left eye hand motion", "HM")])
def test_other_words_do_not_support_it(text, value):
    assert "measurement value not in the words" in reasons(text, value)


@pytest.mark.parametrize("words,digits", [
    ("cup is point seven", "cup is 0.7"), ("zero point seven", "0.7"), ("sixteen point five", "16.5"),
    ("point five two times a day", "point 5 2 times a day"), ("at this point seven patients", "at this point 7 patients"),
    ("start atropine at one point 1 drop", "start atropine at one point 1 drop"), ("at some point 2 times a day", "at some point 2 times a day"),
    ("pressure 16 point 2 weeks after", "pressure 16 point 2 weeks after")])
def test_spoken_decimals(words, digits):
    assert grounding._said_numbers(words) == digits


def test_one_acuity_written_two_ways_is_the_same():
    same = reconcile._same_measure
    assert same("20/25 -2", "20/25") and same("HM", "hand motion") and same("CF 3 FT", "counting fingers") and same("16", "16.0")
    assert not same("20/25", "20/250") and not same("LP", "no light perception") and not same("20/40", "HM")
    assert not same("20/40 (CF before)", "CF") and not same("20/20 LP", "LP") and not same("20/25 -2", "20/25 +2")


@pytest.mark.parametrize("text", [
    "20/40 right eye left eye 20/60.", "20/40 OD OS 20/60.", "20/40 in the right eye while the left eye is 20/60.", "20/25 left eye before surgery (now 20/60)."])
def test_an_eye_named_outside_its_part_still_counts(text):
    assert "va_sc_os" in {i[1] for i in R.check_va(text, ON_FILE)}


@pytest.mark.parametrize("text", ["20/40 right eye sorry 20/60.", "20/40 right eye no 20/60.", "Was 20/40 right eye now 20/60.", "20/40 right eye down to 20/60 today."])
def test_a_later_value_for_the_same_eye_still_counts(text):
    assert "va_sc_od" in {i[1] for i in R.check_va(text, ON_FILE)}


@pytest.mark.parametrize("text", ["Bilateral papilledema, LP recommended.", "He has CF, left eye is dry.", "Can count fingers in all four quadrants, both eyes.",
                                  "CVF CF OU.", "Papilledema in the left eye, LP ordered."])
def test_other_meanings_ask_nothing(text):
    assert R.check_va(text, ON_FILE) == []


@pytest.mark.parametrize("text", ["LP OS.", "Vision LP in the left eye.", "Left eye LP.", "OS: LP", "Left eye: CF.", "Left eye is just LP.", "CF left eye.", "Left eye vision is CF at 3 feet.", "20/40 OD, CF OS"])
def test_the_letters_count_next_to_the_eye(text):
    assert {i[1] for i in R.check_va(text, ON_FILE)} == {"va_sc_os"}


def test_a_plain_acuity_is_not_a_past_date():
    for text in ("Left eye 20/40.", "Left eye is 20/40 with glasses.", "Left eye twenty over four hundred.".replace("four hundred", "forty")):
        assert reasons(text, "20/40") == [], text


@pytest.mark.parametrize("text", ["Left eye had been 20/40.", "Left eye initially 20/40.", "Left eye 20/40 pre-op.", "Left eye went from 20/40 to 20/80.",
                                  "Left eye goal is 20/40.", "Left eye is not 20/40.", "Is the left eye 20/40?", "Is the left eye 20/40"])
def test_a_past_or_denied_acuity_is_held(text):
    assert reasons(text, "20/40")


@pytest.mark.parametrize("text", ["Right eye, 20/60 worse than the left.", "The right eye, 20/60 same as left.", "The right eye is the problem, it sees 20/60 while the left is fine.",
                                  "Right eye, 20/60 with the left covered.", "Right eye, 20/60 looking left.", "Right eye, 20/60 left eye, 20/25.", "OD, 20/60 OS 20/25."])
def test_when_two_eyes_are_possible_both_are_compared(text):
    assert "va_sc_od" in {i[1] for i in R.check_va(text, {"va_sc_od": "20/40", "va_sc_os": "20/60"})}


@pytest.mark.parametrize("text", ["Right eye was 20/40, now 20/60 worse than the left.", "Right eye was 20/40 and is 20/60 now while the left is unchanged.",
                                  "Right eye 20/40 before dilation and 20/60 with the left covered.", "Right vision 20/40 in January, 20/60 since the left cataract surgery.",
                                  "Right eye was 20/40, now 20/60 left eye 20/60.", "Right eye was 20/40, now 20/60 with the left eye 20/60.",
                                  "Right eye was 20/40 in May, 20/60 with the left now patched."])
def test_a_second_value_of_the_first_eye_is_not_lost_to_the_other_eye(text):
    for left in ({}, {"va_sc_os": "20/60"}):
        assert "va_sc_od" in {i[1] for i in R.check_va(text, {"va_sc_od": "20/40", **left})}


@pytest.mark.parametrize("text,value", [("Left eye hand motion, now 20/40.", "HM"), ("Left eye 20/200, now 20/40.", "20/200"), ("Left eye counting fingers, today 20/40.", "CF"),
                                        ("Left eye is without hand motion.", "HM"), ("Left eye without light perception.", "LP"), ("Left eye 20/40 at 3 feet.", "CF 3 feet")])
def test_only_one_plain_acuity_is_accepted(text, value):
    assert reasons(text, value)
