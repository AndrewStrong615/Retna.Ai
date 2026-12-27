"""Clinical cross-checks of a scribe draft (app/scribe_review.py). No database, no network, no model.

Each test builds a draft by hand (what a provider might return) and a dictation, then asks scribe.review() /
signing.review_final() what a physician would be told. Names say what must (or must not) happen. Synthetic text only.
"""
import pytest

from app import scribe, scribe_review

EMPTY_BILLING = scribe.Billing(visit_code=scribe.Code(code="92012", description="Eye exam", modifiers=[]),
                               procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[])


def draft(findings=None, quotes=None, meds=(), orders=(), follow_up=None, procs=(), diags=(), assessment="stable", plan="observe"):
    f = {"assessment_text": assessment, "plan_text": plan, **(findings or {})}
    ev = [scribe.Evidence(field=k, quote=q) for k, q in (quotes or {}).items()]
    b = EMPTY_BILLING.model_copy(update={"procedures": list(procs), "diagnostics": list(diags)})
    return scribe.ScribeResult(findings=scribe.Exam(**f), billing=b, evidence=ev, medications=list(meds),
                               orders=list(orders), follow_up=follow_up)


def items(result, text, baseline=None):
    return {scribe.item_id(i): i.message for i in scribe.review(result, text, baseline or {})}


def has(got, kind, field):
    """An item of this kind on the field, or on any list item of it ("medications" matches "medications[timolol#1]")."""
    return any(k == f"{kind}:{field}" or k.startswith(f"{kind}:{field}[") for k in got)


# ---------------------------------------------------------------- clean notes stay quiet

def test_clean_note_raises_nothing_beyond_the_required_items():
    text = "Cornea OD clear. Cornea OS trace edema. Lens OU 1 plus nuclear sclerosis. Assessment: cataract. Plan: observe."
    r = draft({"cornea_od": "clear", "cornea_os": "trace edema", "lens_od": "1 plus nuclear sclerosis",
               "lens_os": "1 plus nuclear sclerosis"},
              {"cornea_od": "Cornea OD clear.", "cornea_os": "Cornea OS trace edema.",
               "lens_od": "Lens OU 1 plus nuclear sclerosis.", "lens_os": "Lens OU 1 plus nuclear sclerosis."},
              assessment="cataract", plan="observe")
    assert items(r, text) == {}


def test_paraphrased_normal_findings_are_not_interrupted():
    text = "Right eye cornea is clear. Left eye cornea is clear."
    r = draft({"cornea_od": "clear", "cornea_os": "clear"},
              {"cornea_od": "Right eye cornea is clear.", "cornea_os": "Left eye cornea is clear."})
    assert items(r, text) == {}


# ---------------------------------------------------------------- A. laterality

def test_both_eyes_in_one_quote_each_value_must_follow_its_own_eye():
    text = "Cornea OD clear, lens OS 2 plus nuclear sclerosis."
    r = draft({"lens_od": "2 plus nuclear sclerosis"}, {"lens_od": text})
    assert has(items(r, text), "laterality", "lens_od")


def test_one_normal_one_abnormal_eye_is_accepted():
    text = "Macula OD flat. Macula OS subretinal fluid."
    r = draft({"macula_od": "flat", "macula_os": "subretinal fluid"},
              {"macula_od": "Macula OD flat.", "macula_os": "Macula OS subretinal fluid."})
    assert items(r, text) == {}


def test_bilateral_finding_with_unilateral_exception():
    text = "Cornea OU clear except OS trace edema."
    r = draft({"cornea_od": "clear", "cornea_os": "trace edema"}, {"cornea_od": text, "cornea_os": text})
    assert items(r, text) == {}
    swapped = draft({"cornea_od": "trace edema", "cornea_os": "clear"}, {"cornea_od": text, "cornea_os": text})
    got = items(swapped, text)
    assert has(got, "laterality", "cornea_od")


def test_physician_correction_of_the_eye_retracts_the_first_statement():
    text = "Cornea clear OD. Actually, correct that, the left eye."
    r = draft({"cornea_od": "clear"}, {"cornea_od": "Cornea clear OD."})
    assert has(items(r, text), "contradiction", "cornea_od")


def test_correction_aimed_at_one_eye_does_not_undo_the_other():
    text = "Vitreous OU clear. Actually vitreous OS has a few floaters."
    r = draft({"vitreous_od": "clear", "vitreous_os": "few floaters"},
              {"vitreous_od": "Vitreous OU clear.", "vitreous_os": "Actually vitreous OS has a few floaters."})
    got = items(r, text)
    assert not has(got, "contradiction", "vitreous_od")


# ---------------------------------------------------------------- B. negation and uncertainty

@pytest.mark.parametrize("hedge", ["Possible trace fluid on the left.", "Cannot exclude early edema OS.",
                                   "I believe there is trace fluid OS.", "Likely early edema OS."])
def test_hedged_statements_stay_uncertain(hedge):
    r = draft({"macula_os": "trace fluid"}, {"macula_os": hedge})
    assert has(items(r, hedge), "uncertain", "macula_os")


def test_no_evidence_of_is_not_a_hedge():
    text = "No evidence of recurrent hemorrhage OD."
    r = draft({"vitreous_od": "no recurrent hemorrhage"}, {"vitreous_od": text})
    assert not has(items(r, text), "uncertain", "vitreous_od")


def test_hedge_aimed_at_the_other_eye_does_not_flag_this_eye():
    text = "Lens OD 2 plus nuclear sclerosis, possibly OS 1 plus."
    r = draft({"lens_od": "2 plus nuclear sclerosis"}, {"lens_od": text})
    assert not has(items(r, text), "uncertain", "lens_od")


def test_present_finding_written_as_absent_is_caught():
    text = "Cornea OS mild edema."
    r = draft({"cornea_os": "no mild edema"}, {"cornea_os": text})
    assert has(items(r, text), "unsupported", "cornea_os")


def test_absent_finding_written_as_present_is_caught():
    text = "Macula OD no fluid."
    r = draft({"macula_od": "fluid"}, {"macula_od": text})
    assert has(items(r, text), "unsupported", "macula_od")


def test_no_in_a_separate_clause_does_not_negate_the_finding():
    text = "Cornea OD clear, no cells."
    r = draft({"cornea_od": "clear, no cells"}, {"cornea_od": text})
    assert items(r, text) == {}


# ---------------------------------------------------------------- C. numbers

def test_number_in_value_must_be_in_its_quote():
    text = "Optic nerve OD cup to disc 0.4."
    r = draft({"optic_nerve_od": "cup to disc 0.9"}, {"optic_nerve_od": text})
    assert has(items(r, text), "unsupported", "optic_nerve_od")


def test_severity_word_the_quote_contradicts_is_caught():
    text = "Lens OS mild cataract."
    r = draft({"lens_os": "severe cataract"}, {"lens_os": text})
    assert has(items(r, text), "unsupported", "lens_os")


@pytest.mark.parametrize("said,tech,flag", [
    ("Pressure OD 18. Pressure OS 17.", {"iop_od": 18, "iop_os": 17}, False),
    ("Pressure OD 16.5. Pressure OS 15.", {"iop_od": 16.0, "iop_os": 15}, True),                 # decimals count
    ("Pressure OD 18. Correction, OD 16. OS 17.", {"iop_od": 16, "iop_os": 17}, False),         # the corrected value wins
    ("Pressure OD 18. Correction, OD 16. OS 17.", {"iop_od": 14, "iop_os": 17}, True),
    ("Intraocular pressure is 14 in the right eye and 15 in the left eye.", {"iop_od": 14, "iop_os": 19}, True),
    ("IOP 15 OD, 16 OS.", {"iop_od": 15, "iop_os": 16}, False),
    ("Pressure OD 116. Pressure OS 16.", {"iop_od": 16, "iop_os": 16}, True),
    ("Pressure OS 0.5 higher than OD. Pressure OD 15.", {"iop_od": 15, "iop_os": 15}, False),    # comparison, not a reading
    ("Pressure OD 18 millimeters of mercury.", {"iop_od": 18}, False),
    ("Pressure today 14 right, 15 left, cornea clear, lens 1 plus nuclear sclerosis both eyes.", {"iop_od": 14, "iop_os": 15}, False),      # spoken without full stops: a grade
    ("Pressure 14 right, 15 left, lens one plus OS, AC 2+ cell OD.", {"iop_od": 14, "iop_os": 15}, False),
    ("Pressure 14 right, 15 left, lens 1 plus both eyes.", {"iop_od": 14, "iop_os": 17}, True),        # the real conflict is still told
    ("Pressure 24 plus right, 15 left.", {"iop_od": 14, "iop_os": 15}, True),
    ("Lens 2 plus right, pressure 14 right, 24 left.", {"iop_od": 14, "iop_os": 24}, False),        # a grade before the pressures keeps its own eye
    ("Lids clear, 4+ injection OD, pressure 9 right, 17 left.", {"iop_od": 17, "iop_os": 17}, True),
    ("Lens four plus, pressure right 30, left 22.", {"iop_od": 30, "iop_os": 30}, True),            # and leaves the pressure's eye alone
    ("Lens four plus, pressure right 30, left 22.", {"iop_od": 22, "iop_os": 22}, True),
    ("Pressure 4 right, 15 left.", {"iop_od": 14, "iop_os": 15}, True),                             # a low pressure is one
    ("Recheck pressure in 2 weeks. Cornea OD clear.", {"iop_od": 18}, False),                      # a time, not a pressure
])
def test_dictated_iop_against_technician(said, tech, flag):
    r = draft()
    got = items(r, said, tech)
    assert any(k.startswith("contradiction:iop_") for k in got) is flag, got


def test_unsided_pressures_are_compared_as_a_pair():
    got = items(draft(), "Pressures twelve and thirteen.", {"iop_od": 21, "iop_os": 13})
    assert has(got, "contradiction", "iop_od") and not has(got, "contradiction", "iop_os")


def test_visual_acuity_conflict_names_the_technician_value():
    got = items(draft(), "Visual acuity right eye 20 over 40 uncorrected.", {"va_sc_od": "20/20", "va_cc_od": "20/20"})
    assert "technician recorded 20/20" in got["contradiction:va_sc_od"]
    assert items(draft(), "Visual acuity with correction 20 slash 25 both eyes.",
                 {"va_cc_od": "20/25", "va_cc_os": "20/25"}) == {}


def test_chief_complaint_eye_conflict():
    got = items(draft(), "Chief complaint is blurry vision in the left eye.", {"chief_complaint": "blurry vision right eye"})
    assert has(got, "contradiction", "chief_complaint")


# ---------------------------------------------------------------- D. medications

def med(name, eye, sig):
    return scribe.MedDraft(name=name, eye=eye, sig=sig)


def test_medication_matching_the_dictation_is_clean():
    text = "Start timolol 0.5 percent OD twice daily. Assessment: glaucoma. Return in 6 weeks."
    r = draft(meds=[med("timolol", "OD", "0.5 percent twice daily")], follow_up="Return in 6 weeks", assessment="glaucoma", plan="x")
    assert items(r, text) == {}


def test_medication_wrong_eye():
    text = "Start timolol 0.5 percent OD twice daily."
    assert has(items(draft(meds=[med("timolol", "OS", "twice daily")]), text), "laterality", "medications")
    assert has(items(draft(meds=[med("timolol", "NA", "twice daily")]), text), "laterality", "medications")


def test_medication_frequency_and_duration_must_match():
    text = "Prescribe moxifloxacin OS four times daily for 7 days."
    assert has(items(draft(meds=[med("moxifloxacin", "OS", "four times daily for 7 days")]), text), "contradiction", "medications") is False
    for bad in ("twice daily for 7 days", "four times daily for 7 weeks", "four times daily every hour"):
        assert has(items(draft(meds=[med("moxifloxacin", "OS", bad)]), text), "contradiction", "medications"), bad
    # the same schedule in other words is not a conflict
    assert not has(items(draft(meds=[med("moxifloxacin", "OS", "QID x 7 days")]), text), "contradiction", "medications")
    # "QID" alone lost the seven days: a question since 2026-12-22 (directions.py)
    assert has(items(draft(meds=[med("moxifloxacin", "OS", "QID")]), text), "contradiction", "medications")


def test_stopped_medication_is_not_a_new_prescription():
    text = "Stop dorzolamide. Start brimonidine OS three times daily."
    got = items(draft(meds=[med("dorzolamide", "OS", "as directed"), med("brimonidine", "OS", "three times daily")]), text)
    assert has(got, "contradiction", "medications") and "dorzolamide" in got["contradiction:medications[dorzolamide#1]"]


def test_medication_not_in_the_dictation_is_unsupported():
    assert has(items(draft(meds=[med("atropine", "OD", "daily")]), "Cornea OD clear."), "unsupported", "medications")


def test_medication_corrected_later_uses_the_last_eye():
    text = "Plan: start drops OS. Correction, drops OU. Return in 2 weeks."
    assert has(items(draft(meds=[med("drops", "OS", "as directed")]), text), "laterality", "medications")
    assert not has(items(draft(meds=[med("drops", "OU", "as directed")]), text), "laterality", "medications")


def test_reported_use_is_not_a_prescription():
    text = "Patient is currently using latanoprost OU at bedtime."
    assert has(items(draft(meds=[med("latanoprost", "OU", "at bedtime")]), text), "uncertain", "medications")


def test_each_medication_gets_its_own_item():
    text = "Start timolol OD twice daily. Start brimonidine OD three times daily."
    got = items(draft(meds=[med("timolol", "OS", "twice daily"), med("brimonidine", "OS", "three times daily")]), text)
    assert sorted(k for k in got if k.startswith("laterality")) == [
        "laterality:medications[brimonidine#1]", "laterality:medications[timolol#1]"]


def test_identical_lines_stay_two_items():
    text = "Start timolol OD twice daily."
    got = items(draft(meds=[med("timolol", "OS", "twice daily"), med("timolol", "OS", "twice daily")]), text)
    assert sorted(k for k in got if k.startswith("laterality")) == ["laterality:medications[timolol#1]", "laterality:medications[timolol#2]"]


# ---------------------------------------------------------------- E. time

def test_history_sentence_cannot_become_an_order():
    text = "OCT was done last visit. Cornea OU clear."
    o = scribe.Order(kind="imaging", title="OCT was done last visit", eye="NA")
    assert has(items(draft(orders=[o]), text), "unsupported", "orders")


def test_planned_order_is_clean():
    text = "Order repeat fundus photos in one year. Cornea OD clear."
    o = scribe.Order(kind="imaging", title="repeat fundus photos in one year", eye="NA")
    assert not has(items(draft(orders=[o]), text), "unsupported", "orders")


def test_order_for_one_eye_filed_without_eye():
    text = "We will schedule cataract surgery for the left eye."
    o = scribe.Order(kind="procedure", title="cataract surgery", eye="NA")
    assert has(items(draft(orders=[o]), text), "laterality", "orders")


def test_test_done_last_visit_is_not_billed_today():
    text = "OCT was done last visit. Repeat next visit."
    d = scribe.Code(code="92134", description="OCT retina", modifiers=[])
    assert has(items(draft(diags=[d]), text), "unsupported", "diagnostics")
    today = "OCT was done today. Macula OU flat."
    assert not has(items(draft(diags=[d]), today), "unsupported", "diagnostics")


def test_red_eye_is_not_an_injection():
    text = "Conjunctiva OD injected. Cornea OD clear."
    p = scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT"])
    assert has(items(draft(procs=[p]), text), "unsupported", "procedures")
    real = "Plan: injection OD today."
    assert not has(items(draft(procs=[p]), real), "unsupported", "procedures")
    assert has(items(draft(procs=[scribe.Code(code="67028", description="Intravitreal injection", modifiers=["LT"])]), real),
               "laterality", "procedures")


def test_history_is_not_filed_as_todays_finding():
    text = "Last year he had a corneal ulcer in the right eye. Cornea OD clear today."
    r = draft({"cornea_od": "ulcer"}, {"cornea_od": "Last year he had a corneal ulcer in the right eye."})
    assert has(items(r, text), "uncertain", "cornea_od")


def test_history_clause_next_to_a_current_finding_is_fine():
    text = "Conjunctiva OD white, was red last week."
    r = draft({"conjunctiva_od": "white"}, {"conjunctiva_od": text})
    assert not has(items(r, text), "uncertain", "conjunctiva_od")


# ---------------------------------------------------------------- follow-up, plan text

def test_follow_up_interval_must_be_the_dictated_one():
    text = "Optic nerve OD cup to disc 0.7. Return in 6 weeks."
    assert not has(items(draft(follow_up="Return in 6 weeks"), text), "unsupported", "follow_up")
    assert has(items(draft(follow_up="Return in 6 months"), text), "unsupported", "follow_up")


def test_follow_up_corrected_in_the_dictation():
    text = "Return in 3 months. No, return in 6 weeks. Cornea OU clear."
    assert has(items(draft(follow_up="Return in 3 months"), text), "contradiction", "follow_up")
    assert not has(items(draft(follow_up="return in 6 weeks"), text), "contradiction", "follow_up")


def test_follow_up_that_is_not_an_interval():
    assert has(items(draft(follow_up="Let me recheck that, OS 19"), "Pressure OS 21. Let me recheck that, OS 19."),
               "unsupported", "follow_up")


def test_plan_with_a_number_nobody_said():
    text = "Cornea OD clear. Plan: observe."
    assert has(items(draft(plan="observe, repeat in 3 months"), text), "unsupported", "plan_text")


# ---------------------------------------------------------------- F. evidence and provenance

def test_correct_quote_on_the_wrong_structure():
    text = "Cornea OD clear. Lens OD 2 plus nuclear sclerosis."
    r = draft({"lens_od": "2 plus nuclear sclerosis"}, {"lens_od": "Cornea OD clear."})
    assert has(items(r, text), "unsupported", "lens_od")


def test_quote_that_is_not_in_the_dictation():
    r = draft({"iris_od": "normal"}, {"iris_od": "documented on slit lamp examination"})
    assert has(items(r, "Cornea OD clear."), "unsupported", "iris_od")


def test_dictated_finding_missing_from_the_note():
    text = "Cornea OD clear. Lens OD 2 plus nuclear sclerosis."
    r = draft({"cornea_od": "clear"}, {"cornea_od": "Cornea OD clear."})
    assert has(items(r, text), "missing", "lens_od")


def test_hedged_finding_missing_from_the_note_is_an_open_question():
    text = "I think there is a small hemorrhage near the disc on the right. Optic nerve OS sharp."
    r = draft({"optic_nerve_os": "sharp"}, {"optic_nerve_os": "Optic nerve OS sharp."})
    assert has(items(r, text), "uncertain", "optic_nerve_od")


def test_cited_elsewhere_is_not_reported_as_missing():
    text = "Retina OD attached with a small tear."
    r = draft({"periphery_od": "attached with a small tear"}, {"periphery_od": text})
    assert not any(k.startswith("missing:") and k != "missing:plan_text" for k in items(r, text))


def test_second_measurement_the_note_does_not_show():
    text = "Optic nerve OS cup to disc 0.7. Optic nerve OD cup to disc 0.5. Discs OU sharp."
    r = draft({"optic_nerve_os": "sharp", "optic_nerve_od": "sharp"},
              {"optic_nerve_os": "Discs OU sharp.", "optic_nerve_od": "Discs OU sharp."})
    got = items(r, text)
    assert has(got, "uncertain", "optic_nerve_os") and has(got, "uncertain", "optic_nerve_od")


def test_self_correction_inside_a_value():
    text = "Optic nerve OD cup to disc 0.5, no, make that 0.6."
    r = draft({"optic_nerve_od": "cup to disc 0.5, no, make that 0.6"}, {"optic_nerve_od": text})
    assert has(items(r, text), "contradiction", "optic_nerve_od")


def test_exam_sentence_inside_plan_text():
    text = "Plan: warm compress. Cornea OD epithelial defect."
    r = draft({"cornea_od": "epithelial defect"}, {"cornea_od": "Cornea OD epithelial defect."},
              plan="warm compress. Cornea OD epithelial defect")
    assert has(items(r, text), "unsupported", "plan_text")


def test_provider_items_are_kept_and_not_repeated():
    text = "Lens OD mild cataract."
    r = draft({"lens_od": "mild cataract"}, {"lens_od": text})
    r.review = [scribe.ReviewItem(kind="uncertain", field="lens_od", message="model says unsure")]
    out = scribe.review(r, text, {})
    assert [i.message for i in out if i.field == "lens_od"] == ["model says unsure"]


# ---------------------------------------------------------------- the keyword parser end to end

@pytest.mark.parametrize("text", [
    "Cornea OD clear. Cornea OS clear. Lens OU 1 plus nuclear sclerosis. Assessment: early cataract. Plan: observe. Return in 1 year.",
    "Start timolol 0.5 percent OD twice daily. Optic nerve OD cup to disc 0.7. Assessment: glaucoma right eye. Return in 6 weeks.",
])
def test_mock_parser_notes_pass_their_own_review(monkeypatch, text):
    monkeypatch.setenv("SCRIBE_PROVIDER", "mock")
    r = scribe.structure(text, {})
    assert [i for i in scribe.review(r, text, {}) if i.kind in scribe.BLOCKING] == []


def test_review_is_fast_enough_to_be_invisible():
    import time
    text = " ".join(["Cornea OD clear. Lens OS 2 plus nuclear sclerosis. Pressure OD 15. Start timolol OD twice daily."] * 30)
    r = draft({"cornea_od": "clear"}, {"cornea_od": "Cornea OD clear."})
    t0 = time.perf_counter()
    for _ in range(20):
        scribe.review(r, text, {"iop_od": 15})
    assert (time.perf_counter() - t0) / 20 < 0.05      # a 30-paragraph dictation, well under 50 ms
    full = draft({"cornea_od": "clear"}, {"cornea_od": "Cornea OD clear."}, meds=[scribe.MedDraft(name="timolol", eye="OD", sig="twice daily")],
                 orders=[scribe.Order(kind="imaging", title="OCT macula", eye="OD")])
    t0 = time.perf_counter()
    for _ in range(20):
        scribe.review(full, text, {"iop_od": 15})
    assert (time.perf_counter() - t0) / 20 < 0.1       # with a medicine and an order the checks of their lists run too (65 ms on GitHub, 30 on a laptop)


def test_value_that_drops_a_measurement_from_one_of_its_quotes():
    text = "Optic nerve OS C slash D 0.7. Discs OU sharp."
    r = draft({"optic_nerve_os": "sharp"}, {"optic_nerve_os": "Optic nerve OS C slash D 0.7"})
    r.evidence.append(scribe.Evidence(field="optic_nerve_os", quote="Discs OU sharp"))
    assert has(items(r, text), "uncertain", "optic_nerve_os")


def test_leading_correction_label_over_the_standing_statement_is_not_blocking():
    """cr11-style: the value is the corrected statement with the word "Correction," in front: nothing to decide."""
    t = "Assessment: wet AMD right eye. Correction, wet AMD left eye. Plan: inject today."
    r = draft(assessment="Correction, wet AMD left eye", plan="inject today")
    assert not has(items(r, t), "contradiction", "assessment_text")


def test_correction_marker_inside_a_value_still_fires():
    t = "Cornea OD clear. Correction, cornea OD scarred. Plan: observe."
    r = draft({"cornea_od": "clear, correction, scarred"}, quotes={"cornea_od": "Cornea OD clear"})
    assert has(items(r, t), "contradiction", "cornea_od")


def test_red_eye_injection_is_not_an_intravitreal_injection():
    """md05/rt05: "Conjunctiva OU mild injection" is redness. A billed 67028 has nothing behind it and is reported."""
    t = "Conjunctiva OU mild injection. Assessment: dry eye. Plan: artificial tears."
    inj = scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT"])
    assert has(items(draft(procs=[inj]), t), "unsupported", "procedures")
    t2 = "Intravitreal injection OD done today. Assessment: wet AMD. Plan: monthly."
    assert not has(items(draft(procs=[inj]), t2), "unsupported", "procedures")


def test_order_without_an_eye_says_so():
    t = "We will schedule cataract surgery for the left eye. Plan: preop."
    got = items(draft(orders=[scribe.Order(kind="procedure", title="We will schedule cataract surgery for the left eye", eye="NA")]), t)
    assert any("filed without an eye" in m for m in got.values())


def test_dictation_cut_off_mid_word_makes_its_value_uncertain():
    """ms06: "Anterior chamber OS deep and qui" was filed as 'deep and qui' with no warning."""
    t = "Anterior chamber OD deep and quiet. Anterior chamber OS deep and qui"
    r = draft({"anterior_chamber_os": "deep and qui", "anterior_chamber_od": "deep and quiet"},
              quotes={"anterior_chamber_os": "Anterior chamber OS deep and qui", "anterior_chamber_od": "Anterior chamber OD deep and quiet"})
    got = items(r, t)
    assert has(got, "uncertain", "anterior_chamber_os") and not has(got, "uncertain", "anterior_chamber_od")


def test_a_dictation_that_just_has_no_final_period_is_not_truncated():
    for end in ("deep and quiet", "clear", "1 plus nuclear sclerosis", "OD"):
        t = f"Anterior chamber OD {end}"
        r = draft({"anterior_chamber_od": end}, quotes={"anterior_chamber_od": t})
        assert not has(items(r, t), "uncertain", "anterior_chamber_od"), end
    t = "Cornea OS clea"                             # the start of "clear", dictation ends there
    r = draft({"cornea_os": "clea"}, quotes={"cornea_os": t})
    assert has(items(r, t), "uncertain", "cornea_os")


@pytest.mark.parametrize("said, od, os_", [
    ("Pressure 23 right, 22 left, cornea clear both eyes, optic nerve 0.4 both eyes, no hemorrhage.", 23, 22),
    ("Pressure 21 right, 24 left, SLT performed left eye today, 100 spots.", 21, 24),
    ("IOP 14 OD, 15 OS, cup to disc 0.4 right, 0.5 left.", 14, 15),
    ("Pressure 23 right, 22 left. Cup 0.4 both eyes.", 23, 22),
    ("Pressure 14 right, 18 left, SLT 50 spots right eye.", 14, 18)])
def test_a_cup_and_a_count_of_laser_spots_are_no_pressure(said, od, os_):
    assert scribe_review.check_iop(said, {"iop_od": od, "iop_os": os_}) == []
    assert len(scribe_review.check_iop(said, {"iop_od": od + 9, "iop_os": os_ + 9})) == 2        # a pressure that differs is still asked about


@pytest.mark.parametrize("said", [
    "Pressure right 22, nerve 0.4, left 24.", "Pressure 22 right, 23 left, nerve 0.4, correction, 30 left.", "Optic nerve 0.4 both eyes, pressure 30 left.",
    "Pressure 22 right, 23 left, optic nerve 0.4 right, pressure after dilation 30 left.", "Pressure 0.4 left.", "Pressure 100 left.", "Pressure 22 right, 95 left.",
    "Pressure 30, nerve 0.4.", "Pressure 30, optic nerve 0.8 left eye.", "Left eye pressure today is 30, nerve 0.8 left.", "Pressure right eye 22, left eye has gone up to 30, nerve 0.8 left.",
    "Pressure after SLT was 34, 100 spots left eye.", "Pressure 30 after SLT, 100 spots.", "Pressure 22 right, 23 left, nerve 0.4, sorry, left sixty.", "Pressure right 22, nerve 0.4, left 30 drops twice a day.",
    "Pressure 22 right, 23 left, nerve 0.4 both eyes, sorry, the other way around.",
    "Pressure 22 right, 23 left, no, the other way around, nerve 0.4 both eyes.", "Pressure 22 right, 23 left, nerve 0.4 both eyes. Sorry, the other way around.", "IOP 22 OD, 23 OS, sorry, left sixty, cup to disc 0.4 right, 0.5 left.",
    "Pressure 22 right, 23 left, SLT left eye, 100 spots. Correction, left sixty.", "Pressure 22 right, 23 left, nerve 0.4 both eyes, vice versa."])
def test_where_a_pressure_can_still_follow_the_question_stays(said):
    assert scribe_review.check_iop(said, {"iop_od": 22, "iop_os": 23})


@pytest.mark.parametrize("said, asked", [
    ("Glaucoma. Mild, plan, keep using the latanoprost at night both eyes.", False), ("Plan, keep using the latanoprost at night both eyes.", False),
    ("Urgent care plan: keep using the latanoprost at night both eyes.", True), ("Glaucoma, using latanoprost at night both eyes.", True),
    ("Mild, plan, keep using the latanoprost at night both eyes.\nPatient: I haven't been using the latanoprost for weeks, it burns.", True)])
def test_keep_using_behind_a_spoken_plan_is_an_instruction(said, asked):
    got = [i["code"] for i in scribe_review.medication_issues([scribe.MedDraft(name="latanoprost", eye="OU", sig="at night")], said)]
    assert ("reported_use" in got) is asked, got


@pytest.mark.parametrize("behind, eye, asked", [("Sorry, left eye.", "OD", True), ("Sorry, left eye.", "OS", True), ("I mean OS.", "OD", True), ("Actually left eye, not right.", "OD", True),
                                                ("Left eye.", "OD", False), ("No edema left eye.", "OD", False), ("Sorry about the wait.", "OD", False), ("Return in 4 months. Sorry, left eye.", "OD", False),
                                                ("Sorry, not the left eye.", "OS", True), ("No, not the left eye.", "OS", True), ("No left eye.", "OS", True), ("Sorry, left eye, not the right.", "OD", True),
                                                ("Sorry, not the left eye.", "OD", False), ("No, not left.", "OD", False), ("No left eye.", "OD", False), ("Wait for the left eye.", "OD", False),
                                                ("No to the left eye.", "OD", False), ("No, left eye.", "OD", True), ("No, that's right.", "OD", False), ("Actually, it is right.", "OD", False), ("Actually, left eye only.", "OD", True)])
def test_the_eye_of_a_drug_corrected_in_the_next_sentence(behind, eye, asked):
    issues = {i["code"] for i in scribe_review.medication_issues([scribe.MedDraft(name="timolol", eye=eye, sig="twice daily")], f"Start timolol OD twice daily. {behind}")}
    assert ("eye_mismatch" in issues) is asked      # filed as OS is asked about whatever stands behind it: such a sentence only ever adds a question
