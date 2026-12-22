"""Several return visits in one plan: each is booked when it is in the note, and asked about when it is not. No database."""
import pytest

from app import scribe
from app.returns import named_visits, return_days


@pytest.mark.parametrize("follow_up, days", [
    ("Return in 1 week for a pressure check, then in 6 months for a dilated exam", [7, 180]),
    ("Return in 6 months for a dilated exam; Come back in 1 week for a pressure check", [7, 180]),
    ("Follow up in four weeks for the injection and in six months with Dr. Lee", [28, 180]),
    ("See me tomorrow, then in 1 week, then every 3 months", [1, 7, 90]),
    ("Return in 1 day, 1 week and 1 month", [1, 7, 30]),
    ("See you next week; Return in 6 months", [7, 180]),
    # one visit, not two
    ("Return in 4 to 6 weeks", [42]), ("Return in 3 months and 2 weeks", [90]), ("Return in 4 weeks; see you in 1 month", [28]),
    ("Return in 6 months, sooner if new floaters", [180]), ("Return in 6 months. If worse come back in 1 day", [180]),
    ("Use the drops for 2 weeks and come back in 3 months", [90]), ("Return in 3 months and take doxycycline for 1 month", [90]),
    ("Return in 6 weeks, sorry, 8 weeks", [56]), ("Come back in 2 weeks. Actually, 8 weeks.", [56]), ("Return in 6 weeks. No, make that 8 weeks", [56]),
    ("Return in 4 weeks, last visit was 3 months ago", [28]), ("Return in 1 year, no need to come back in 6 months", [365]),
    # what the first review found: filler or another instruction is no correction, and the visit before it stands
    ("Recheck in 2 days, let's do 1 week of drops", [2]), ("Return in 1 week, wait 2 weeks before restarting contacts", [7]),
    ("Follow up in 3 months. Wait 1 week before wearing contacts.", [90]), ("Return in 4 weeks. No, 2 weeks of drops is enough.", [28]),
    ("Return in 1 day, um, 1 week, and 1 month", [1, 7, 30]), ("Return in 1 week. Let's see you back in 6 months for the dilated exam.", [7, 180]),
    ("Her pressure was high so return in 1 week, then in 3 months", [7, 90]), ("Return in 1 week without contact lenses, then in 6 months", [7, 180]),
    ("Return in 6 months for the dilated exam and 1 week for the pressure", [7, 180]), ("Return in 1 week for pressure check. Then again in 6 months.", [7, 180]),
    ("1 week; 6 months", [7, 180]), ("IOP check 1 week; DFE 6 months", [7, 180]), ("Return in 2 weeks, sooner if pain, then in 6 months", [14, 180]),
    ("Return in 2 weeks, wear the patch 2 hours a day, back to work in 3 days", [14]), ("Return in 3 months unless the vision changes, then come back in 1 day", [90]),
    ("Follow up in 6 months, call if vision drops, we will see you in 1 day", [180]), ("Return in 4 months. Follow up with oculoplastics in 3 weeks.", [120]),
    ("Return in 1 week for a pressure check, actually 2 weeks", [14]), ("Return in 6 months for a dilated exam. Actually, make that 1 year.", [365]),
    ("Return tomorrow. Actually, 1 week is fine.", [7]), ("See me in 1 month. On second thought, see me in 2 weeks.", [14]),
    # the second review: an interval that goes on to say something else replaces nothing
    ("Return in 1 week. Sorry, 2 weeks off contacts.", [7]), ("Return in 2 days. Actually, 1 week off work.", [2]),
    ("Return in 1 week. Actually, in 2 weeks she has surgery.", [7]), ("Return in 1 week. Sorry, 2 weeks ago she had the surgery.", [7]),
    ("Return in 6 months for field; return in 2 weeks or so for pressure", [14, 180]), ("Return next week and again next month", [7, 30]),
    ("Return as needed", []), ("", []), (None, [])])
def test_what_signing_books(follow_up, days):
    assert return_days(follow_up, None) == days


def test_a_changed_follow_up_field_beats_the_plans_old_words():
    assert return_days("Return 6 weeks", "Continue drops. Return 4 weeks.") == [42]
    assert return_days(None, "Return in 1 week, then in 6 months.") == [7, 180]
    assert return_days("As above", "Return in 1 week, then in 6 months.") == [7, 180]


def test_words_that_name_no_visit_here():
    for said in ("Drops for 2 weeks", "Repeat OCT in 3 months", "Call us in 3 days", "Had surgery 2 weeks ago", "She missed her 6 month follow up",
                 "Follow up with retina in 2 weeks", "Return 1 week after surgery", "Do not come back in 1 month"):
        assert named_visits(said) == [], said


def _asked(text, follow_up):
    r = scribe._mock(text)
    r.follow_up = follow_up
    return [i.message for i in scribe.review(r, text, {}) if i.field == "follow_up" and i.code == "not_in_draft"]


def test_the_return_visit_the_draft_lost_is_asked_about():
    a, b = "Return in 1 week for a pressure check.", "Return in 6 months for a dilated exam."
    for text in (f"{a} {b}", f"{b} {a}"):
        for kept, lost in ((a, b), (b, a)):
            said = _asked(text, kept)
            assert len(said) == 1 and lost in said[0] and kept not in said[0]
        assert _asked(text, f"{a}; {b}") == []
        assert a in _asked(text, None)[0] and b in _asked(text, None)[0]
    assert _asked("See me tomorrow for a pressure check. Then follow up in 3 months.", "follow up in 3 months")
    assert _asked("Return in 1 week, then in 6 months.", "Return in 1 week") and not _asked("Return in 1 week, then in 6 months.", "1 week, then return in 6 months")


def test_a_corrected_interval_is_one_visit():
    assert _asked("Return in 6 weeks. Actually, return in 8 weeks.", "return in 8 weeks") == []
    assert _asked("Come back in 2 weeks. Actually, 8 weeks.", "Return in 8 weeks") == []
    assert "Actually, 8 weeks" in _asked("Come back in 2 weeks. Actually, 8 weeks.", None)[0]      # it was lost in silence


def test_an_annual_exam_is_a_return_visit():
    assert "Annual exam in 1 year." in _asked("Cornea clear. Annual exam in 1 year.", None)[0]


def test_a_moved_return_visit_does_not_hide_what_else_the_sentence_says():
    for text, name in (("Pressure check in 1 week, start timolol twice a day OU. Sorry, 2 weeks.", "timolol"),
                       ("Return in 1 week, start timolol twice a day OU. Sorry, 2 weeks.", "timolol"),
                       ("Dilated exam in 6 months and refer to retina for the hole. Actually, 3 months.", "referral")):
        r = scribe._mock(text)
        r.medications, r.orders, r.follow_up = [], [], None
        lost = {i.field for i in scribe.review(r, text, {}) if i.code == "not_in_draft"}
        assert "follow_up" in lost and any(name in f for f in lost), (text, lost)


def test_a_later_exam_does_not_silence_an_earlier_return():
    later = "Dilated exam in 6 months."
    for first in ("Return in 1 week or so.", "Follow up in 1 week or 10 days.", "Return 1 week after the laser.", "Follow up with cornea in 2 weeks.",
                  "The cornea was hazy today I will recheck it in 1 week.", "Return in 24 hours."):
        assert any(first in m for m in _asked(f"{first} {later}", later)), first
    for text, kept in (("Return in 1 week. Dilated exam in 6 months, actually 1 year.", "Dilated exam in 1 year"),
                       ("Come back in 1 week for pressure and in 6 months for the field. See me in 6 months with an OCT.", "See me in 6 months with an OCT")):
        assert "in 1 week" in " ".join(_asked(text, kept)), text
