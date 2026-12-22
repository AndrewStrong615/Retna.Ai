"""A medication line that lost part of what was dictated (app/directions.py)."""
import pytest

from app import directions, scribe, scribe_review
from app.scribe import MedDraft

TAPER = "Start prednisolone acetate right eye four times a day for one week, then twice a day for one week, then stop."


def lost(text, *lines):
    return directions.lost([MedDraft(name=n, eye=e, sig=s) for n, e, s in lines], text)


@pytest.mark.parametrize("text, line, what", [
    (TAPER, ("prednisolone acetate", "OD", "four times a day"), "how often or for how long"),       # the steroid would never end
    (TAPER, ("prednisolone acetate", "OD", "four times a day for one week"), "how often"),
    (TAPER, ("prednisolone acetate", "OD", "BID x 1 wk, then QID x 1 wk"), "order of the steps"),
    (TAPER, ("prednisolone acetate", "OD", ""), "how often"),
    ("Start moxifloxacin left eye four times a day for seven days.", ("moxifloxacin", "OS", "QID"), "for how long"),
    ("Start moxifloxacin left eye. Four times a day for seven days.", ("moxifloxacin", "OS", "QID"), "for how long"),
    ("Start timolol both eyes twice a day, sorry, once a day.", ("timolol", "OU", "twice a day"), "how often"),
    ("Continue latanoprost at bedtime and start timolol twice a day, both eyes.", ("latanoprost", "OU", "twice a day"), "how often"),
    ("Increase prednisolone from twice a day to every two hours right eye.", ("prednisolone", "OD", "twice a day"), "how often"),
    ("Start Cosopt right eye twice a day and Alphagan left eye three times a day.", ("Cosopt", "OD", "three times a day"), "how often"),
    ("Start acetazolamide 250 milligrams four times a day.", ("acetazolamide", "NA", "four times a day"), "the strength"),
    ("Taper prednisolone by one drop a week, right eye.", ("prednisolone", "OD", "one drop"), "the taper"),
    ("Physician: Prednisolone four times a day for a week.\nPatient: Okay.\nPhysician: Then twice a day, right eye.",
     ("prednisolone", "OD", "four times a day for a week"), "how often"),
])
def test_what_the_line_lost_is_asked_about(text, line, what):
    assert what in lost(text, line)[0]["message"]


@pytest.mark.parametrize("text, lines", [
    (TAPER, [("prednisolone acetate", "OD", "QID x 1 wk, BID x 1 wk, stop")]),
    ("Moxifloxacin left eye four times a day for seven days.", [("moxifloxacin", "OS", "4x/day for 1 week")]),
    ("Continue latanoprost once a day at bedtime both eyes.", [("latanoprost", "OU", "qhs")]),
    ("She has been using timolol twice a day. Change timolol to once a day, both eyes.", [("timolol", "OU", "once a day")]),
    ("Prednisolone was four times a day last week. Taper prednisolone to twice a day for one week, right eye.", [("prednisolone", "OD", "BID x 1 week")]),
    ("Start valacyclovir 1 gram three times a day for ten days.", [("valacyclovir", "NA", "1000 mg TID x 10 days")]),
    ("Start timolol twice a day in the right eye and once a day in the left eye.", [("timolol", "OD", "twice a day"), ("timolol", "OS", "once a day")]),
    ("Continue latanoprost at bedtime. Return in four weeks. Warm compresses twice a day for one week.", [("latanoprost", "OU", "at bedtime")]),
    ("Refill latanoprost, she has been using it once a day for five years.", [("latanoprost", "OU", "")]),
    ("Physician: Start timolol twice a day.\nPatient: I took timolol once a day for a year.", [("timolol", "OU", "BID")]),
    ("Start timolol twice a day.", [("timolol", "OU", "stop")]),
])
def test_a_line_that_holds_it_is_not_asked_about(text, lines):
    assert lost(text, *lines) == {}


def test_it_is_a_question_about_that_line():
    issues = scribe_review.medication_issues([MedDraft(name="prednisolone acetate", eye="OD", sig="four times a day")], TAPER)
    assert [(i["code"], i["kind"], i["field"]) for i in issues] == [("directions_lost", "contradiction", "medications[prednisolone-acetate#1]")]


def test_milligrams_said_and_mg_filed_are_the_same():
    assert not scribe_review.medication_issues([MedDraft(name="acetazolamide 250 mg", eye="NA", sig="four times a day")],
                                               "Start acetazolamide 250 milligrams four times a day.")


# ---------- found by the first review ----------
@pytest.mark.parametrize("text, line, what", [
    ("Start serum tears six times a day both eyes.", ("serum tears", "OU", ""), "how often"),                # crashed: "six" was cut at its x
    ("Start timolol. One drop twice a day, left eye.", ("timolol", "OS", ""), "how often"),
    ("Start prednisolone in the right eye. You'll use it four times a day for a week.", ("prednisolone", "OD", ""), "how often"),
    ("Start prednisolone four times a day for a week. Followed by twice a day for one week.", ("prednisolone", "OD", "QID x 1 wk"), "how often"),
    ("Start prednisolone QID for a week. Continue timolol twice a day. Then taper the prednisolone to twice a day for a week.",
     ("prednisolone", "OD", "BID x 1 week"), "how often"),
    ("Ofloxacin and prednisolone four times a day for one week.", ("ofloxacin", "OD", ""), "how often"),
    ("One week of Polytrim four times a day.", ("Polytrim", "OD", "QID"), "for how long"),
    ("Tobradex four times daily for 7 to 10 days right eye.", ("Tobradex", "OD", "QID"), "for how long"),
    ("Prednisone forty milligrams daily.", ("prednisone", "NA", "daily"), "the strength"),
    ("Start valacyclovir 500 mg three times a day.", ("valacyclovir 1 g", "NA", "TID"), "the strength"),
    ("Prednisone 60 mg daily for one week, then 40 mg daily for one week.", ("prednisone 60 mg", "NA", "daily x 1 wk, daily x 1 wk"), "the strength"),
    ("Continue timolol twice a day as needed.", ("timolol", "OU", "BID"), "as needed"),
])
def test_losses_the_first_version_missed(text, line, what):
    assert what in lost(text, line)[0]["message"]


@pytest.mark.parametrize("text, sig", [
    ("Start drug X four times a day for seven days.", "four (4) times a day, 7 (seven) days"), ("Start drug X four times a day for seven days.", "QID, 1 week"),
    ("Start drug X four times a day for a month.", "QID x 4 weeks"), ("Start drug X every morning.", "in AM"), ("Start drug X twice a day.", "AM and PM"),
    ("Start drug X twice a day, morning and night.", "BID"), ("Start drug X every 12 hours.", "BID"), ("Start drug X once a week.", "weekly"),
    ("Drug X for one week four times a day, then for one week twice a day.", "QID x 1 week, BID x 1 week"),
    ("Drug X four times a day for a week, three times a day for a week, twice a day for a week, daily for a week.", "QID/TID/BID/QD, 1 week each"),
    ("Start drug X four times a day and use cold compresses twice a day for two days.", "QID"), ("Continue drug X once a day, no taper yet.", "QD"),
    ("Continue drug X twice a day. If the pressure is up use drug X three times a day.", "BID"), ("Drug X twice a day, or if you forget once a day is fine.", "BID"),
    ("Start drug X three times a day. On second thought do twice a day.", "BID"),
])
def test_correct_lines_the_first_version_asked_about(text, sig):
    assert lost(text.replace("drug X", "brimonidine").replace("Drug X", "Brimonidine"), ("brimonidine", "OU", sig)) == {}


@pytest.mark.parametrize("text, lines, what", [        # found by the second review
    ("Start prednisolone in the right eye four times a day for one week. Use lubricating eye drops as needed.",
     [("prednisolone", "OD", ""), ("eye drops", "OU", "as needed")], "how often"),
    ("Start moxifloxacin right eye four times a day for one week. Start prednisolone right eye four times a day for one month.",
     [("prednisolone ophthalmic", "OD", "QID"), ("moxifloxacin ophthalmic", "OD", "QID x 1 week")], "for how long"),
    ("Moxifloxacin QID, 7 days.", [("moxifloxacin", "OS", "QID")], "for how long"),
    ("Prednisolone QID one week, TID one week, BID one week.", [("prednisolone", "OD", "QID, TID, BID")], "for how long"),
    ("Prednisolone right eye four times a day, going down one drop each week.", [("prednisolone", "OD", "QID")], "the taper"),
])
def test_losses_the_second_version_missed(text, lines, what):
    assert list(lost(text, *lines)) == [0] and what in lost(text, *lines)[0]["message"]


@pytest.mark.parametrize("text, line", [
    ("On timolol twice a day, change to once a day in the morning.", ("timolol", "OU", "qAM")),
    ("Prednisolone right eye QID, decrease to BID.", ("prednisolone", "OD", "BID")),
    ("Restasis point oh five percent twice a day.", ("Restasis 0.05%", "OU", "qAM and qPM")),
    ("Refill latanoprost at bedtime, 90 days with 3 refills.", ("latanoprost", "OU", "evenings")),
    ("Moxifloxacin four times a day, ten day course.", ("moxifloxacin", "OS", "QID x 10 days")),
    ("Start timolol twice a day, 3 month follow up.", ("timolol", "OU", "BID")),
])
def test_correct_lines_the_second_version_asked_about(text, line):
    assert lost(text, line) == {}


def test_other_words_for_the_same_schedule_or_strength_are_no_mismatch():
    def codes(text, *line): return [i["code"] for i in scribe_review.medication_issues(_meds(line), text)]
    assert codes("Start Combigan every twelve hours left eye.", "Combigan", "OS", "BID") == []
    assert codes("Start Valtrex 1 gram three times a day.", "Valtrex 1000 mg", "NA", "TID") == []
    assert "directions_mismatch" in codes("Start Combigan every eight hours left eye.", "Combigan", "OS", "BID")
    assert "concentration_mismatch" in codes("Start Valtrex 1 gram three times a day.", "Valtrex 500 mg", "NA", "TID")


T = "Start prednisolone right eye four times a day for one week, then twice a day for one week."
ONE, TWO = ("prednisolone", "OD", "QID x 1 week"), ("prednisolone", "OD", "BID x 1 week")


def _review(draft, final, text=T):
    from app import signing
    ai = scribe.ScribeResult(findings=scribe.Exam(assessment_text="Uveitis"), medications=draft,
                             billing=scribe.Billing(visit_code=scribe.Code(code="92014", description="", modifiers=[]), procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[]))
    rep = signing.review_submission(ai, ai.findings, text, {}, [], medications=final, orders=[], billing=ai.billing, follow_up=None)
    return [i for i in rep["open_items"] if "the list does not say" in i["message"]]


def _meds(*lines):
    return [MedDraft(name=n, eye=e, sig=s) for n, e, s in lines]


def test_deleting_the_second_line_of_a_taper_is_asked_about():
    assert not _review(_meds(ONE, TWO), _meds(ONE, TWO))
    assert len(_review(_meds(ONE, TWO), _meds(ONE))) == 1


def test_adding_the_missing_line_answers_the_question():
    assert len(_review(_meds(ONE), _meds(ONE))) == 1
    assert not _review(_meds(ONE), _meds(ONE, TWO))


def test_a_confirmation_covers_all_lines_of_the_drug():
    both = "Start prednisolone right eye four times a day and left eye twice a day."
    od = ("prednisolone", "OD", "QID")
    draft = _meds(od, ("prednisolone", "OS", ""))
    ids = {_review(draft, final, both)[0]["id"] for final in (draft, _meds(od, ("prednisolone", "OS", "1 gtt")), _meds(od, ("prednisolone", "OS", "TID")))}
    assert len(ids) == 3


def test_a_confirmed_mismatch_does_not_cover_a_later_loss():
    from app import scribe_final
    ids = [scribe_final._item(i, True)["id"] for lines in (_meds(("prednisolone", "OD", "1 drop QID x 1 week"), TWO), _meds(("prednisolone", "OD", "1 drop QID x 1 week")))
           for i in scribe_review.medication_issues(lines, T) if i["code"] == "directions_mismatch"]
    assert len(set(ids)) == 2


def test_a_fault_becomes_a_question(monkeypatch):
    monkeypatch.setattr(directions, "_lost", lambda *a: 1 / 0)
    assert "read them once more" in lost(T, ONE)[0]["message"] and directions.lost([], T) == {}


def test_long_dictation_without_punctuation_stays_fast():
    import time
    talk = "the cornea is clear and the pressure is sixteen in both eyes and start prednisolone four times a day for one week and timolol twice a day and "
    t0 = time.perf_counter()
    lost(talk * 140, ("prednisolone", "OD", "QID"), ("timolol", "OS", "BID"))
    assert time.perf_counter() - t0 < 1


@pytest.mark.parametrize("said,name,sig", [
    ("Plan: continue AREDS vitamins, Amsler grid daily, return in 6 months.", "AREDS vitamins", "continue"),
    ("Plan: lid scrubs twice daily, erythromycin ointment at bedtime both eyes for two weeks.", "erythromycin ointment", "at bedtime for two weeks"),
])
def test_the_schedule_of_a_grid_or_scrubs_is_not_the_drugs(said, name, sig):
    assert not directions.lost([scribe.MedDraft(name=name, eye="OU", sig=sig)], said)
