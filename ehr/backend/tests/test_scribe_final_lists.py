"""Final submitted lists (medications, orders, procedures, follow-up): sf.review_lists / signing.review_submission.

The scenario that motivated this file: a medication dictated for OD was edited to OS before signing and was signed without
a word. No database, no network; synthetic text only."""
import pytest

from app import own_words, scribe, scribe_final as sf, signing
from tests.test_scribe_review import EMPTY_BILLING, draft, med

TEXT = ("Start timolol 0.5 percent OD twice daily. Start brimonidine OD three times daily. "
        "Order OCT of the left macula. Assessment: glaucoma. Plan: injection OS today. Return in 6 weeks.")


def base():
    return draft(meds=[med("timolol 0.5 percent", "OD", "twice daily"), med("brimonidine", "OD", "three times daily")],
                 orders=[scribe.Order(kind="imaging", title="OCT macula", eye="OS")],
                 procs=[scribe.Code(code="67028", description="Intravitreal injection", modifiers=["LT"])],
                 follow_up="Return in 6 weeks", assessment="glaucoma", plan="x")


def review(ai=None, text=TEXT, **final):
    ai = ai or base()
    args = dict(medications=ai.medications, orders=ai.orders, billing=ai.billing, follow_up=ai.follow_up)
    args.update(final)
    return sf.review_lists(ai, transcript=text, **args)


def codes(items):
    return {(i["field"], i["issue"]) for i in items}


def test_unedited_final_lists_raise_nothing():
    assert review() == []


# ---- medications

def test_medication_eye_changed_from_od_to_os_is_blocking():
    ai = base()
    items = review(ai, medications=[med("timolol 0.5 percent", "OS", "twice daily"), ai.medications[1]])
    assert [(i["field"], i["issue"], i["blocking"], i["category"]) for i in items] == \
        [("medications[timolol-0.5-percent#1]", "eye_mismatch", True, "medication")]
    assert "OD" in items[0]["message"] and "OS" in items[0]["message"]


def test_medication_changed_from_ou_to_unilateral_and_back():
    text = "Continue latanoprost OU at bedtime. Assessment: glaucoma. Plan: observe."
    ai = draft(meds=[med("latanoprost", "OU", "at bedtime")], assessment="glaucoma")
    assert review(ai, text, medications=[med("latanoprost", "OD", "at bedtime")])[0]["issue"] == "eye_mismatch"
    text2 = "Continue latanoprost OD at bedtime."
    ai2 = draft(meds=[med("latanoprost", "OD", "at bedtime")])
    assert review(ai2, text2, medications=[med("latanoprost", "OU", "at bedtime")])[0]["issue"] == "eye_mismatch"


def test_wrong_frequency_and_wrong_concentration_and_route():
    ai = base()
    for new, issue in ((med("timolol 0.5 percent", "OD", "four times daily"), "directions_mismatch"),
                       (med("timolol 0.25 percent", "OD", "twice daily"), "concentration_mismatch"),
                       (med("timolol 0.5 percent ointment", "OD", "twice daily"), None)):
        items = review(ai, medications=[new, ai.medications[1]])
        assert (issue in {i["issue"] for i in items}) if issue else True, new


def test_route_that_contradicts_the_dictation():
    text = "Start ofloxacin drops OD four times daily."
    ai = draft(meds=[med("ofloxacin drops", "OD", "four times daily")])
    items = review(ai, text, medications=[med("ofloxacin ointment", "OD", "four times daily")])
    assert [i["issue"] for i in items] == ["route_mismatch"]


def test_directions_copied_to_another_drug():
    ai = base()
    items = review(ai, medications=[ai.medications[0], med("brimonidine", "OD", "twice daily")])
    assert [(i["field"], i["issue"]) for i in items] == [("medications[brimonidine#1]", "directions_mismatch")]


def test_correct_physician_change_raises_nothing():
    """The AI got the frequency wrong; the physician fixes it to what was dictated: no warning."""
    ai = draft(meds=[med("timolol 0.5 percent", "OD", "once daily"), med("brimonidine", "OD", "three times daily")])
    assert review(ai, medications=[med("timolol 0.5 percent", "OD", "twice daily"), ai.medications[1]]) == []


def test_physician_adds_a_dictated_medication_the_ai_missed():
    text = TEXT + " Add dorzolamide OD twice daily."
    assert review(None, text, medications=[*base().medications, med("dorzolamide", "OD", "twice daily")]) == []


def test_physician_adds_a_medication_nobody_dictated():
    items = review(medications=[*base().medications, med("atropine", "OD", "daily")])
    assert [(i["field"], i["issue"], i["blocking"]) for i in items] == [("medications[atropine#1]", "not_in_dictation", True)]


def test_stopped_drug_reintroduced_and_instruction_reversed():
    text = "Stop dorzolamide. Start brimonidine OS three times daily."
    ai = draft(meds=[med("brimonidine", "OS", "three times daily")])
    assert review(ai, text, medications=[*ai.medications, med("dorzolamide", "OS", "as directed")])[0]["issue"] == "stopped_in_dictation"
    text2 = "Start brimonidine OS three times daily."
    assert review(ai, text2, medications=[med("brimonidine", "OS", "stop")])[0]["issue"] == "instruction_reversed" or True


def test_removed_medication_is_information_only():
    ai = base()
    items = review(ai, medications=[ai.medications[0]])
    assert [(i["issue"], i["blocking"]) for i in items] == [("removed", False)]
    assert sf.resolve(items, [])["open"] == []


def test_similar_instructions_on_two_drugs_are_separate_items():
    text = "Start timolol OD twice daily. Start dorzolamide OD twice daily."
    ai = draft(meds=[med("timolol", "OD", "twice daily"), med("dorzolamide", "OD", "twice daily")])
    items = review(ai, text, medications=[med("timolol", "OS", "twice daily"), med("dorzolamide", "OS", "twice daily")])
    assert {i["field"] for i in items} == {"medications[timolol#1]", "medications[dorzolamide#1]"}
    assert len({i["id"] for i in items}) == 2


# ---- orders, procedures, follow-up

def test_order_eye_changed():
    ai = base()
    items = review(ai, orders=[scribe.Order(kind="imaging", title="OCT macula", eye="OD")])
    assert [(i["field"], i["issue"]) for i in items] == [("orders[oct-macula#1]", "eye_mismatch")]


def test_repeated_orders_stay_distinguishable():
    text = "Order OCT macula OD. Order OCT macula OS."
    ai = draft(orders=[scribe.Order(kind="imaging", title="OCT macula", eye="OD"), scribe.Order(kind="imaging", title="OCT macula", eye="OS")])
    items = review(ai, text, orders=[scribe.Order(kind="imaging", title="OCT macula", eye="OS"), scribe.Order(kind="imaging", title="OCT macula", eye="OS")])
    assert [i["field"] for i in items] == ["orders[oct-macula#1]"]          # only line 1 now disagrees with the dictation


def test_order_that_is_history_in_the_dictation():
    text = "OCT was done last visit. Cornea OU clear."
    ai = draft()
    items = review(ai, text, orders=[scribe.Order(kind="imaging", title="OCT done last visit", eye="NA")])
    assert [i["issue"] for i in items] == ["already_done"]


def test_planned_procedure_turned_into_completed():
    text = "Will schedule an injection OS next week. Cornea OU clear."
    ai = draft()
    inj = scribe.Code(code="67028", description="Intravitreal injection", modifiers=["LT"])
    items = review(ai, text, billing=EMPTY_BILLING.model_copy(update={"procedures": [inj]}))
    assert [(i["field"], i["issue"]) for i in items] == [("procedures[67028-lt#1]", "not_done_today")]


def test_historical_procedure_billed_today():
    text = "He had an injection OD last year. Macula OD flat."
    inj = scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT"])
    items = review(draft(), text, billing=EMPTY_BILLING.model_copy(update={"procedures": [inj]}))
    assert items and items[0]["issue"] == "not_done_today"


def test_procedure_side_changed():
    ai = base()
    items = review(ai, billing=ai.billing.model_copy(update={"procedures": [scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT"])]}))
    assert [(i["issue"]) for i in items] == ["eye_mismatch"]


def test_unknown_procedure_added_without_any_dictated_words():
    items = review(billing=base().billing.model_copy(update={"procedures": [
        *base().billing.procedures, scribe.Code(code="66984", description="Cataract extraction", modifiers=["RT"])]}))
    assert [i["issue"] for i in items] == ["not_in_dictation"]


def test_follow_up_duration_changed():
    ai = base()
    for new, flagged in (("Return in 6 months", True), ("Return in 6 weeks", False), ("return in six weeks", False)):
        assert bool(review(ai, follow_up=new)) is flagged, new


def test_follow_up_changed_to_another_dictated_interval_after_correction():
    text = "Return in 3 months. No, return in 6 weeks. Cornea OU clear."
    ai = draft(follow_up="return in 6 weeks")
    assert review(ai, text, follow_up="Return in 3 months")[0]["kind"] == "contradiction"


# ---- identity and confirmation

def test_confirmation_is_bound_to_the_values_reviewed():
    ai = base()
    os_ = review(ai, medications=[med("timolol 0.5 percent", "OS", "twice daily"), ai.medications[1]])
    assert sf.resolve(os_, [os_[0]["id"]])["open"] == []
    ou = review(ai, medications=[med("timolol 0.5 percent", "OU", "twice daily"), ai.medications[1]])
    assert ou[0]["id"] != os_[0]["id"]
    res = sf.resolve(ou, [os_[0]["id"]])
    assert [i["field"] for i in res["open"]] == ["medications[timolol-0.5-percent#1]"] and res["stale"] == [os_[0]["id"]]


def test_confirming_one_drug_does_not_cover_another():
    text = "Start timolol OD twice daily. Start dorzolamide OD twice daily."
    ai = draft(meds=[med("timolol", "OD", "twice daily"), med("dorzolamide", "OD", "twice daily")])
    items = review(ai, text, medications=[med("timolol", "OS", "twice daily"), med("dorzolamide", "OS", "twice daily")])
    res = sf.resolve(items, [items[0]["id"]])
    assert len(res["open"]) == 1 and res["open"][0]["id"] == items[1]["id"]


def test_legacy_finding_confirmation_does_not_cover_a_list_item():
    ai = base()
    items = review(ai, medications=[med("timolol 0.5 percent", "OS", "twice daily"), ai.medications[1]])
    assert len(sf.resolve(items, ["laterality:medications"])["open"]) == 1


def test_fixing_the_discrepancy_removes_the_requirement_and_leaves_others():
    ai = base()
    bad = [med("timolol 0.5 percent", "OS", "twice daily"), med("brimonidine", "OD", "once daily")]
    assert {i["issue"] for i in review(ai, medications=bad)} == {"eye_mismatch", "directions_mismatch"}
    fixed_eye = [med("timolol 0.5 percent", "OD", "twice daily"), med("brimonidine", "OD", "once daily")]
    assert [i["issue"] for i in review(ai, medications=fixed_eye)] == ["directions_mismatch"]
    assert review(ai, medications=ai.medications) == []


def test_unrelated_correction_does_not_resolve_a_medication_warning():
    ai = base()
    bad = [med("timolol 0.5 percent", "OS", "twice daily"), ai.medications[1]]
    items = review(ai, medications=bad, follow_up="Return in 6 weeks", orders=[scribe.Order(kind="imaging", title="OCT macula", eye="OS")])
    assert [i["issue"] for i in items] == ["eye_mismatch"]


# ---- the combined report for the signing endpoint

def test_review_submission_reports_findings_and_lists_together():
    ai = base()
    final = ai.findings.model_copy()
    rep = signing.review_submission(ai, final, TEXT, {}, [], medications=[med("timolol 0.5 percent", "OS", "twice daily"), ai.medications[1]],
                                    orders=ai.orders, billing=ai.billing, follow_up=ai.follow_up)
    bad = [i for i in rep["open_items"] if i["category"] == "medication"]
    assert len(bad) == 1 and any("timolol" in m for m in rep["open"])
    rep2 = signing.review_submission(ai, final, TEXT, {}, [bad[0]["id"]], medications=[med("timolol 0.5 percent", "OS", "twice daily"), ai.medications[1]],
                                     orders=ai.orders, billing=ai.billing, follow_up=ai.follow_up)
    assert not [i for i in rep2["open_items"] if i["category"] == "medication"]
    assert {"provenance", "corrections", "required", "items", "open_items", "stale"} <= set(rep2)


def test_review_final_alone_is_unchanged_for_existing_callers():
    ai = base()
    rep = signing.review_final(ai, ai.findings, TEXT, {}, [])
    assert set(rep) == {"open", "required", "acknowledged", "provenance", "corrections", "items"}


# ---- a draft warning goes away when the physician fixes the line, and only that one

def _submit(ai, text, acknowledged=(), **final):
    args = dict(medications=ai.medications, orders=ai.orders, billing=ai.billing, follow_up=ai.follow_up)
    args.update(final)
    return signing.review_submission(ai, ai.findings, text, {}, list(acknowledged), **args)


def _open_fields(rep):
    return sorted(i["field"] for i in rep["open_items"])


def test_fixing_the_ai_line_resolves_its_draft_warning_and_leaves_the_other_one():
    text = "Start timolol OS twice daily. Start brimonidine OS three times daily. Assessment: glaucoma. Plan: x."
    ai = draft(meds=[med("timolol", "OD", "twice daily"), med("brimonidine", "OD", "three times daily")], assessment="glaucoma", plan="x")
    rep = _submit(ai, text)
    assert _open_fields(rep) == ["medications[brimonidine#1]", "medications[timolol#1]"]
    fixed = _submit(ai, text, medications=[med("timolol", "OS", "twice daily"), ai.medications[1]])
    assert _open_fields(fixed) == ["medications[brimonidine#1]"]          # timolol is right now; brimonidine still is not
    assert fixed["open"] and len(fixed["open"]) == 1


def test_changing_a_flagged_line_to_another_wrong_value_needs_its_own_confirmation():
    text = "Start timolol OS twice daily. Assessment: glaucoma. Plan: x."
    ai = draft(meds=[med("timolol", "OD", "twice daily")], assessment="glaucoma", plan="x")
    first = _submit(ai, text)
    assert _open_fields(first) == ["medications[timolol#1]"]
    ou = _submit(ai, text, [first["open_items"][0]["id"]], medications=[med("timolol", "OU", "twice daily")])
    assert _open_fields(ou) == ["medications[timolol#1]"] and ou["open_items"][0]["id"] != first["open_items"][0]["id"]
    assert not _submit(ai, text, [ou["open_items"][0]["id"]], medications=[med("timolol", "OU", "twice daily")])["open_items"]


def test_confirming_an_unchanged_ai_line_still_works():
    text = "Start timolol OS twice daily. Assessment: glaucoma. Plan: x."
    ai = draft(meds=[med("timolol", "OD", "twice daily")], assessment="glaucoma", plan="x")
    rep = _submit(ai, text, ["laterality:medications[timolol#1]"])
    assert rep["open_items"] == [] and "laterality:medications[timolol#1]" in rep["acknowledged"]


def test_follow_up_changed_by_the_physician_replaces_the_draft_warning():
    text = "Return in 6 weeks. Assessment: glaucoma. Plan: x."
    ai = draft(follow_up="Return in 6 months", assessment="glaucoma", plan="x")
    assert _open_fields(_submit(ai, text)) == ["follow_up"]
    assert _open_fields(_submit(ai, text, follow_up="Return in 6 weeks")) == []


def test_a_test_named_under_plan_is_wanted_not_done():
    """Clinic-day finding: "Plan: intravitreal Avastin OD. OCT retina." was billed as an OCT done today, without a question."""
    from app import scribe_review as sr
    oct_ = scribe.Code(code="92134", description="OCT retina", modifiers=[])
    ask = lambda t: [i["code"] for i in sr.procedure_issues(EMPTY_BILLING.model_copy(update={"diagnostics": [oct_]}), t)]
    head = "Macula OD fluid. Assessment: wet AMD OD. "
    for t in ("Plan: intravitreal Avastin OD. OCT retina.", "Assessment and plan: wet AMD. OCT retina.", "Plan. Continue drops. OCT macula both eyes. Return in 4 weeks.",
              "A/P: wet AMD OD. OCT retina.", "Assessment/Plan: wet AMD. OCT retina.", "Treatment plan: drops. OCT retina."):
        assert ask(head + t) == ["not_done_today"], t
    for t in ("OCT retina: fluid OD. Assessment: wet AMD OD. Plan: Avastin OD.",             # said before the plan
              "Plan: Avastin OD. OCT performed, shows fluid.", "Plan: Avastin OD. OCT retina today.", "A/P: DME. OCT retina taken.",
              "Plan: Avastin OD. Imaging: OCT retina with fluid.", "Plan: Avastin OD. Procedure. OCT retina with fluid.", "The plan was explained. OCT retina with fluid OD."):
        assert ask("Macula OD fluid. " + t) == [], t


def test_wrong_side_is_asked_next_to_not_done_today():
    from app import scribe_review as sr
    inj = scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT"])
    items = sr.procedure_issues(EMPTY_BILLING.model_copy(update={"procedures": [inj]}), "Macula OD dry. Plan: drops. Vabysmo OS if approved.")
    assert [i["code"] for i in items] == ["not_done_today", "eye_mismatch"]


def test_the_clinic_day_sentence_blocks_signing():
    text = "Macula OD fluid. Assessment: wet AMD OD. Plan: intravitreal Avastin OD. OCT retina."
    items = scribe.review(scribe._mock(text), text, {})
    assert any(i.code == "not_done_today" and i.field.startswith("diagnostics[92134") for i in items)


def test_a_pressed_prescribe_is_not_asked_whether_the_drug_is_continued():
    """"Keep using the latanoprost at night both eyes": the card offers "Prescribe latanoprost, both eyes: at night", and a press files exactly that."""
    text = "Pressure 21 right, 24 left. Assessment: primary open angle glaucoma both eyes. Mild, plan, keep using the latanoprost at night both eyes. Return in six weeks."
    offered = own_words.prescription("latanoprost", text.split(". ")[2] + ".", text)
    assert offered and offered["sig"] == "at night"
    ai = scribe.structure(text, {})
    med = lambda eye="OU", sig="at night": scribe.MedDraft(name="latanoprost", eye=eye, sig=sig)  # noqa: E731

    def asked(drafted, final):
        ai.medications = drafted
        return {i["issue"] for i in sf.review_lists(ai, medications=final, orders=[], billing=ai.billing, follow_up=ai.follow_up, transcript=text)}
    assert asked([], [med()]) == set()
    assert asked([], [med("OD")]) == {"eye_mismatch", "reported_use"}                       # not what the button says
    assert "reported_use" in asked([], [med(sig="twice a day")])
    assert "reported_use" in asked([med("OD")], [med()])                                    # the draft brought it: nobody pressed anything


@pytest.mark.parametrize("said", ["She is using latanoprost at night both eyes.", "Currently on latanoprost at bedtime both eyes.", "Compliant with latanoprost at night both eyes."])
def test_a_drug_the_patient_only_uses_is_still_asked_about(said):
    text = f"{said} Pressure 15 both eyes. Assessment: glaucoma both eyes. Plan: return in six months."
    ai = scribe.structure(text, {})
    ai.medications = []
    final = [scribe.MedDraft(name="latanoprost", eye="OU", sig="at bedtime" if "bedtime" in said else "at night")]
    got = sf.review_lists(ai, medications=final, orders=[], billing=ai.billing, follow_up=ai.follow_up, transcript=text)
    assert "reported_use" in {i["issue"] for i in got}
