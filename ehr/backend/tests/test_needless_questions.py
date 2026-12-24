"""Whole invented visits with a CORRECT draft (whole_visits.json, written by hand from the dictation, 26 ordinary and 12 complicated). A question on
one of them is a question about nothing. Before 2026-12-22 they had 15; ASKED holds what is left. A new check that adds one here either needs a
narrower rule, or a line in ASKED that says why the question is worth a physician's click.

The second half: the same rules still ask when the words really are wrong. A rule that drops a question covers whole plain wordings only."""
import json
import pathlib

import pytest

from app import coverage, diagnoses, med_list, returns, review_protocol, said_risks, scribe, test_results
from app import scribe_review as sr
from tests.test_integrity import h, new_visit, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

VISITS = {x["name"]: x for x in json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text(encoding="utf-8"))}
ASKED = {
    "post-op week one": {"medications[prednisolone#1]"},                      # a taper with no eye said: the eye is the physician's to confirm
    "diabetic retinopathy with DME": {"macula_od"},                           # the OCT thickness really is not in the note
    # what a test measured is never written down by itself (test_results.py): one press puts the words into the note. Before, these four were lost without a question
    **{k: {"findings[tests]"} for k in ("glaucoma on drops", "dry eye", "glaucoma suspect", "stable keratoconus")},
    "corneal ulcer, contact lens": {"orders[referral]"},                      # a referral "if not better" that nobody would otherwise see
    "self-corrected eye": {"orders[oculoplastics-for-biopsy-left#1]", "diagnoses[d49.2-os#1]"},      # "right, sorry, left lower lid"; a "lesion" may be anything
    "steroid responder": {"medications[prednisolone#1]", "diagnoses[h40.041-od#1]"},      # no eye said with the taper; "steroid response" can be the good kind
}
# "Is it stopped?" in the signing dialog: a stop said in the plan is never carried out by itself. The tapers ("then stop") are needless.
STOPPED = {"two diseases, swap, two returns": 1, "two returns, natural": 1, "post-op week one": 2, "steroid responder": 1}


def draft(x) -> scribe.ScribeResult:
    exam, evidence = {}, []
    for k, (value, quote) in x["exam"].items():
        assert quote in x["say"], quote
        for f in [k] if k in scribe.Exam.model_fields else [k + "_od", k + "_os"]:
            exam[f] = value
            evidence.append(scribe.Evidence(field=f, quote=quote))
    code = lambda c, d, *m: scribe.Code(code=c, description=d, modifiers=list(m))  # noqa: E731
    d = scribe.ScribeResult(
        findings=scribe.Exam(**exam, assessment_text=x["a"], plan_text=x["p"]), evidence=evidence, follow_up=x["fu"],
        billing=scribe.Billing(visit_code=code(x["visit"], "visit"), procedures=[code(*p) for p in x["proc"]], diagnostics=[code(*p) for p in x["diag"]],
                               icd10_codes=[scribe.Diagnosis(code=c, description=d, eye=e) for c, d, e in x["dx"]], ncci_flags=[]),
        medications=[scribe.MedDraft(name=n, eye=e, sig=s) for n, e, s in x["meds"]], orders=[scribe.Order(kind=k, title=t, eye=e) for k, t, e in x["orders"]])
    test_results.clear(d)      # as structure() does after every provider: this box is never the provider's
    return d


@pytest.mark.parametrize("name", VISITS)
def test_a_correct_draft_is_not_questioned(name):
    x = VISITS[name]
    d = draft(x)
    d.review = scribe.review(d, x["say"], x["base"])
    chart = {k: [] for k in ("medications", "problems", "allergies")}
    chart["medications"] = [dict(med_id=f"m{i}", name=n, eye=e, sig=s, directions=s, status="active") for i, (n, e, s) in enumerate(x["chart"].get("medications", ()))]
    chart["problems"] = [dict(code=c, description=t, eye=e, status="active") for c, t, e in x["chart"].get("problems", ())]
    chart["allergies"] = [dict(substance=s, reaction=None) for s in x["chart"].get("allergies", ())]
    stops = [a for a in said_risks.alerts(chart, x["say"], [m.model_dump() for m in d.medications]) if a["severity"] == "stop"]
    rv = review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=None, ai=d, masked=x["say"], on_file=x["base"], findings=d.findings,
                                  billing=d.billing, orders=d.orders, medications=d.medications, follow_up=d.follow_up, stops=stops, acks=[])
    assert {i["item_id"].partition(":")[2] for i in rv["open"]} == ASKED.get(name, set()), [i["message"] for i in rv["open"]]
    assert scribe.check(d.billing) == []
    words = f"{x['a']}\n{x['p']}"
    questions = med_list.questions(chart["medications"], med_list.changes(chart["medications"], d.medications, words), words, d.medications)
    assert len(questions) == STOPPED.get(name, 0) and not med_list.unclear(chart["medications"], words)


# ---------- and the questions that must stay ----------

LASERS = {"66761": "Iridotomy/iridectomy by laser surgery", "65855": "Trabeculoplasty by laser surgery",
          "67228": "Treatment of extensive or progressive retinopathy, photocoagulation"}


def billed(code, side, text):
    lines = [scribe.Code(code=code, description=LASERS[code], modifiers=[side])]
    b = scribe.Billing(visit_code=scribe.Code(code="92012", description="", modifiers=[]), procedures=lines, diagnostics=[], icd10_codes=[], ncci_flags=[])
    return sr.check_billed_today(b, text)


@pytest.mark.parametrize("code,side,text", [
    ("66761", "LT", "LPI done today in the left eye."), ("65855", "RT", "SLT performed right eye today, no complications."),
    ("66761", "LT", "Patent iridotomy right eye. LPI performed left eye today. Assessment: angle closure right eye, resolved."),
    ("67228", "LT", "Proliferative diabetic retinopathy both eyes. PRP completed left eye today."),
])
def test_a_laser_under_its_everyday_name(code, side, text):
    assert billed(code, side, text) == []
    assert billed(code, "RT" if side == "LT" else "LT", text), "the other eye is still asked about"


@pytest.mark.parametrize("code,text", [("66761", t) for t in (
    "We talked about LPI for the left eye.", "LPI will be done today in the left eye.", "LPI not done today left eye.", "LPI done today at another clinic in the left eye.",
    "LPI done today in the left eye. Sorry, right eye.", "LPI done today in the left eye. Right eye.", "LPI completed today left eye. No, the other eye.",
    "LPI completed today left eye. Oops, that was the right.", "Was LPI done today in the left eye?", "If the pressure rises LPI is done today left eye.",
    "She had LPI done last year left eye.", "LPI completed today left eye. The LPI on the right is for next week.")] + [
    ("66761", "LPI done today left eye. She tolerated it well. Actually it was the right eye."), ("66761", "LPI done today left eye, right eye too."), ("66761", "LPI done today left eye. The right eye got it, not the left."), ("66761", "LPI done today left eye. And in the right eye as well."),
    ("66761", "LPI done today left eye. We were unable to complete it."), ("66761", "LPI done today left eye. I said left but it was the right eye."), ("66761", "LPI done today left eye. My mistake, right eye was treated."), ("66761", "LPI done today left eye. The right eye was the one treated."),
    *[("65855", s) for s in ("Pressure check done today after SLT left eye.", "SLT follow-up done today left eye.", "Consent for SLT done today left eye.", "Order for SLT left eye placed today.",
                             "Iopidine given today for SLT left eye.", "Pressure is 14 today with SLT done left eye in March.", "Counseling about SLT left eye done today.")],
    *[("66761", s) for s in ("LPI patent left eye on gonioscopy done today.", "LPI evaluation done today left eye.", "LPI left eye today partially completed.")],
    *[("67228", s) for s in ("Eylea given today left eye instead of PRP.", "OCT done today left eye stable after PRP.")],
    ("65855", "SLT scheduled today for the left eye."), ("65855", "SLT aborted today, left eye, not completed."), ("65855", "SLT to be performed left eye today at 3."),
    ("67228", "Proliferative diabetic retinopathy right eye. PRP completed today, 1200 spots.")])
def test_a_laser_not_plainly_done_today_in_that_eye_is_asked_about(code, text):
    assert billed(code, "LT", text)


def a1c(sentence, plan=None):
    d = scribe.ScribeResult(findings=scribe.Exam(plan_text=plan or sentence), evidence=[], medications=[], orders=[], follow_up=None,
                            billing=scribe.Billing(visit_code=scribe.Code(code="92012", description="", modifiers=[]), procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[]))
    return [m for _, f, m in coverage.unfiled(d, sentence) if "a1c" in f]


def test_an_a1c_result_is_no_order():
    for s in ("Plan: A1c is nine.", "Plan: A1c is 9.2, message to her primary care doctor.", "Plan: A1c is nine. Return in 4 weeks."):
        assert not a1c(s), s
    for s in ("Plan: A1c is due.", "Plan: A1c is overdue, message to her primary care doctor.", "Plan: A1c is nine, recheck in three months.", "Plan: A1c is nine, repeat it.",
              "Plan: A1c is 9, let her primary care doctor order another.", "Plan: A1c today, message to her primary care doctor."):
        assert a1c(s), s
    for s in ("Plan: A1c is 9. Repeat it in 3 months.", "Plan: A1c is 10. Needs a new one.", "Plan: A1c is nine. Message her primary doctor. Repeat in 3 months.", "Plan: A1c is 9.4, message to her primary care doctor. Order a new one."):
        assert a1c(s), s
    assert a1c("Plan: A1c is nine, message to her primary care doctor.", plan="Return in 6 months."), "the message was lost"


def test_a_pressure_for_each_eye_after_both_eyes():
    both = "Glaucoma both eyes, pressure 25 and 24 on latanoprost."
    assert not sr.check_iop(both, {"iop_od": 25, "iop_os": 24})
    assert sr.check_iop(both, {"iop_od": 24, "iop_os": 25})           # swapped
    for s in ("Both eyes pressure 18 and 20. Sorry, 20 and 18.", "Pressure both eyes 18 and 20, sorry, reversed.", "Pressure both eyes 18 and 20. No, other way around.", "Pressure both eyes 18 and 20. Left first.", "Pressure both eyes 18 and 20. I read those backwards."):
        assert sr.check_iop(s, {"iop_od": 18, "iop_os": 20}), s
    assert sr.check_iop("Pressure both eyes 18.", {"iop_od": 18, "iop_os": 20})


def test_a_follow_up_only_if_needed_books_nothing_but_never_hides_a_visit():
    plan = "Red for three days. It should clear in two weeks. Follow up only if it comes back."
    assert not sr.check_follow_up("only if it comes back", plan)
    for f in ("only if it comes back", "as needed", "PRN", "if worse"):
        assert returns.return_days(f, plan.partition(". ")[2]) == [], f                    # the two weeks were booked as a visit before
        for p, days in (("Return in 6 months.", 180), ("Reevaluate in 3 weeks.", 21), ("Suture out in 1 week, otherwise see me as needed.", 7), ("IOP 4 weeks.", 28)):
            assert returns.return_days(f, p) == [days], (f, p)
    for p, days in (("Abrasion should heal in 2 days, recheck then. Follow up as needed.", 2), ("It should resolve in 4 weeks, see me then if it hasn't. Follow up as needed.", 28),
                    ("It should clear in 2 weeks and I will look at it then.", 14)):
        assert returns.return_days("as needed", p) == [days], p
    for f, say in (("if worse", "Come back if worse. Suture removal on the 14th."), ("if worse", "See me in a couple of weeks, come back if worse."), ("if worse", "Come back for the visual field, come back if worse."), ("if worse", "Let's reassess in 10 days, sooner if worse."), ("only if it comes back", "Reevaluate in 3 weeks."), ("if worse", "See me Monday, come back if worse."),
                   ("if it gets worse", "Recheck her in clinic Friday, sooner if it gets worse."), ("only if she wants glasses", plan), ("only if it comes back", "Follow up in 2 weeks, come back if worse.")):
        assert sr.check_follow_up(f, say), (f, say)


def med_codes(say, sig, name="prednisolone"):
    return {i["code"] for i in sr.medication_issues([scribe.MedDraft(name=name, eye="OD", sig=sig)], say)}


def test_a_course_with_its_end_and_keep_using():
    say = "Cut the prednisolone in the right eye to once a day for a week and then stop."
    assert not med_codes(say, "once a day for a week, then stop")
    assert med_codes(say, "once a day for a week")                                            # the end was lost
    for s in ("Stop the prednisolone right eye.", "Hold the prednisolone right eye once a day for a week and then stop.", "She used prednisolone right eye once a day for a week then stopped."):
        assert "stopped_in_dictation" in med_codes(s, "once a day for a week, then stop"), s
    for s in ("Prednisolone and ofloxacin right eye four times a day for a week and then stop the ofloxacin.", "Cut prednisolone and ofloxacin right eye to once a day for a week, then stop.",
              "Cut the prednisolone right eye to once a day for a week, then stop only if the pain is gone.", "The ER gave prednisolone right eye once a day for a week then stop.",
              "Do not use prednisolone right eye once a day for a week then stop."):
        assert "stopped_in_dictation" in med_codes(s, "once a day for a week, then stop"), s
    assert not med_codes("Plan: keep using the latanoprost at night right eye.", "at night", "latanoprost")
    for s in ("She is using the latanoprost at night right eye.", "Keep using warm compresses, she is on latanoprost at night right eye from Dr. Lee.", "Keep using the timolol, she is also on latanoprost at night right eye.", "Her old doctor said, keep using the latanoprost at night right eye.", "She says friends keep using the latanoprost at night right eye.", "Keep using the latanoprost at night right eye?"):
        assert "reported_use" in med_codes(s, "at night", "latanoprost"), s


def test_a_complaint_is_no_second_finding():
    say = "Bump on the left upper lid for three weeks."
    assert not sr.check_omissions({"lids_os": "firm chalazion"}, [], say)
    for text, note in ((say, {"lids_os": "normal"}), (say, {"lids_od": "chalazion"}), ("Lump on the left lower lid for two months.", {"lids_os": "blepharitis"}), ("Swelling of the left disc for four weeks.", {"optic_nerve_os": "cup 0.5"}),
                       ("Bump four millimeters on the left upper lid for two weeks.", {"lids_os": "firm chalazion"})):
        assert sr.check_omissions(note, [], text), (text, note)


def dx(code, eye, text):
    return diagnoses.issues([scribe.Diagnosis(code=code, description="Steroid responder, right eye", eye=eye)], text)


def test_a_steroid_responder():
    assert not dx("H40.041", "OD", "Known steroid responder.")
    for t in ("Not a steroid responder.", "Possible steroid responder right eye.", "Steroid responder left eye.", "Her mother is a steroid responder.", "Good steroid response right eye.",
              "Some patients are steroid responders so we check pressure.", "Steroid-responder status unknown right eye."):
        assert dx("H40.041", "OD", t), t


# ---------- a visit inside the surgery's global period ----------

def test_a_post_op_visit_can_be_signed_and_waits_for_the_biller(env, h):
    say = "Cornea OS clear. Assessment: post-op day one after cataract surgery left eye. Plan: return in 1 week."
    for code, words in (("99024", "nothing to charge"), ("92012", "global period")):
        eid, _, _, body = new_visit(env["client"], h, say)
        body["billing"]["visit_code"] = {"code": code, "description": "visit", "modifiers": []}
        body["billing"]["icd10_codes"] = [{"code": "Z96.1", "description": "Presence of intraocular lens", "eye": "OS"}]
        r = sign(env["client"], h, eid, body)
        assert r.status_code == 200, r.text
        claim = r.json()["claim"]
        assert claim["clearinghouse_status"] == "review" and any(words in w for w in claim["review_reasons"])
        assert code != "99024" or float(claim["total_charges"]) == 0


def test_no_note_of_words_that_were_not_written_down(env, h):  # noqa: F811
    """The dictation page marks speech the engine wrote nothing for (web/lib/speech/open.ts). A note made of it would hide the gap."""
    c = env["client"]
    eid, _, _, _ = new_visit(c, h)
    for text in ("Lens clear. [words missing 09:04:07] Return in one year.", "Lens clear. words missing 09:04:07 Macula flat."):
        for q in ("", "?provisional=true"):
            r = c.post(f"/encounters/{eid}/process{q}", headers=h["provider"], json={"transcript": text})
            assert r.status_code == 422 and "not written down" in r.json()["detail"]
    assert c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "He notices words missing when he reads. Lens clear OU."}).status_code == 200
