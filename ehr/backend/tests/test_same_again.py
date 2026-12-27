"""Refills, tests and the return visit that point at something written down elsewhere (app/same_again.py, audit C21.1): "Refill all drops", "same plan as last time".
Before, these were signed with everything green and nobody was told. Two dangers, and most tests are about one of them: an order that still vanishes, and a row that nobody meant."""
import datetime as dt
import re
import uuid

import pytest

from app import review_protocol, same_again, scribe
from tests.test_integrity import h, new_visit, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_med_list import preview, put, tasks


def line(n, name, eye="OU", sig="1 drop at bedtime"):
    return {"med_id": uuid.UUID(int=n), "name": name, "eye": eye, "sig": sig, "source": "signed visit", "status": "active", "recorded_at": None, "encounter_id": None}


DROPS = [line(1, "Latanoprost 0.005%"), line(2, "Timolol 0.5%", "OD", "1 drop twice a day")]
SIGNED = {"findings": {"plan_text": "Continue latanoprost and timolol. OCT nerve and visual field at the next visit. Return in 4 months."}, "follow_up": "Return in 4 months", "medications": [],
          "orders": [{"kind": "imaging", "title": "Order OCT optic nerve at the next visit", "eye": "OU"}, {"kind": "imaging", "title": "Visual field at the next visit", "eye": "OU"}], "billing": {"procedures": [], "diagnostics": []}}
LAST = same_again.visit(dt.date(2026, 8, 20), "Dr. Lee", True, SIGNED, [])
HEAD = "Assessment: primary open angle glaucoma both eyes, moderate, stable. Plan: "


def review(plan, active=DROPS, last=LAST, mixed=False, ordered=None, note=None):
    text = plan if plan.startswith("Assess") else HEAD + plan
    ai = scribe.offline(text)
    n = {"orders": ai.orders, "medications": ai.medications, "follow_up": ai.follow_up, **(note or {})}
    rv = review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=None, ai=ai, masked=text, on_file={}, findings=ai.findings, billing=ai.billing, stops=[], acks=[], on_list=active,
                                  again={"mixed": mixed, "last": None if mixed else last, "ordered": ordered or {}}, **n)
    return ai, rv


def card(plan, **k):
    """The one question of this module, or None."""
    found = [i for i in review(plan, **k)[1]["items"] if i.get("again")]
    assert len(found) <= 1
    return found[0]["again"] if found else None


def ticked(c):
    return [r["label"] for r in c["rows"] if r["on"]] if c else None


LAT, TIM = "Refill Latanoprost 0.005% OU 1 drop at bedtime", "Refill Timolol 0.5% OD 1 drop twice a day"
OCT, VF, BACK = "Order OCT optic nerve at the next visit, both eyes", "Order Visual field at the next visit, both eyes", "Return in 4 months"


def last_with(plan, follow_up="", orders=()):
    return same_again.visit(dt.date(2026, 8, 20), "Dr. Lee", True, {"findings": {"plan_text": plan}, "follow_up": follow_up, "orders": list(orders), "medications": [], "billing": {}}, [])


# ---------- what the words stand for ----------
@pytest.mark.parametrize("plan, rows", [
    ("Refill all drops.", [LAT, TIM]), ("Refill all of his drops for a year.", [LAT, TIM]), ("Refills on everything.", [LAT, TIM]), ("Renew her drops.", [LAT, TIM]), ("Send refills to CVS.", [LAT, TIM]),
    ("90 day supply of all meds.", [LAT, TIM]), ("Same drops, refill them.", [LAT, TIM]), ("Refill latanoprost.", [LAT]), ("Refill timolol and latanoprost.", [LAT, TIM]), ("Refill latanoprost, return in 6 months.", [LAT]),
    ("Same plan as last time.", [OCT, VF, BACK]), ("Same plan.", [OCT, VF, BACK]), ("Continue current treatment.", [BACK]), ("Same interval.", [BACK]), ("Return as before.", [BACK]),
    ("Repeat the same tests next visit.", [OCT, VF]), ("Same tests, same interval.", [OCT, VF, BACK]), ("Refill all drops, same tests, same interval.", [LAT, TIM, OCT, VF, BACK])])
def test_the_rows(plan, rows):
    c = card(plan)
    assert sorted(ticked(c)) == sorted(rows) and not c["doubt"], c


@pytest.mark.parametrize("plan", ["Continue treat and extend.", "Extend by two weeks.", "Same plan as last time."])
def test_words_without_anything_to_repeat_still_ask(plan):
    """ "Extend" is never turned into a number, and a first visit has nothing to repeat: asked all the same, never silent."""
    c = card(plan, last=None if "Same" in plan else LAST)
    assert c is not None and not c["rows"] and c["none"]


@pytest.mark.parametrize("plan", ["Continue latanoprost.", "Continue current drops.", "Same drops.", "No change in medications.", "No refills needed.", "She has plenty of refills left.", "Capillary refill normal. Return in 6 months.", "Observe. Return in 6 months.",
                                  "Refill his glasses prescription. Return in 1 year.", "Continue current management, see back in 4 months."])
def test_what_orders_nothing_asks_nothing(plan):
    assert card(plan) is None


def test_the_last_plan_stands_beside_the_rows_whole():
    c = card("Same plan as last time.")
    assert c["last"] == {"on": "2026-08-20", "provider": "Dr. Lee", "plan": SIGNED["findings"]["plan_text"], "follow_up": "Return in 4 months", "amended": []}
    assert card("Refill all drops.")["last"] is None      # that visit is not what these words speak of


# ---------- what must not be offered, or not ticked ----------
def test_a_line_that_may_be_stopped_is_named_not_offered():
    c = card("Stop timolol. Refill all drops.")
    assert ticked(c) == [LAT] and [o["label"] for o in c["out"]] == ["Timolol 0.5% OD 1 drop twice a day"] and "stop" in c["out"][0]["why"]


def test_a_line_without_directions_or_eye_is_named_not_offered():
    c = card("Refill all drops.", active=[DROPS[0], line(3, "Brimonidine 0.2%", "OU", None), line(4, "Dorzolamide drops", "NA", "twice a day")])
    assert ticked(c) == [LAT] and {o["why"] for o in c["out"]} == {"no directions on file", "no eye on file"}


def test_tablets_and_a_course_are_offered_but_not_ticked():
    c = card("Refill all drops.", active=[DROPS[0], line(3, "Metformin 500 mg", "NA", "twice a day"), line(4, "Prednisolone acetate 1%", "OD", "four times a day for one week then stop")])
    assert ticked(c) == [LAT] and [bool(r["why"]) for r in c["rows"]] == [False, True, True]
    assert [r["on"] for r in card("Refill all drops.", active=[line(3, "Metformin 500 mg", "NA", "twice a day"), DROPS[0]])["rows"]] == [True, False]      # what the press files stands first


@pytest.mark.parametrize("plan, on", [
    ("Refill all drops except timolol.", [LAT]), ("Refill all drops. Actually, hold off on that.", []), ("Refill all drops. No, just the latanoprost.", []), ("Refill all drops. Timolol stings her badly.", [LAT]), ("Refill everything but not the timolol.", [LAT]),
    ("Same plan as last time, but skip the OCT.", None), ("Refill all drops for the left eye only.", [])])
def test_an_exception_unticks_and_stands_beside_the_rows(plan, on):
    c = card(plan)
    assert c["doubt"] and c["also"], c
    assert ticked(c) == on if on is not None else OCT not in ticked(c), c


def test_an_order_that_is_not_called_in_yet_is_not_ordered_twice():
    c = card("Refill all drops.", ordered={str(DROPS[0]["med_id"]): "Dec 20"})
    assert ticked(c) == [TIM] and "already ordered on Dec 20" in c["rows"][1]["why"]


def test_a_chart_two_people_shared_offers_nothing():
    for plan in ("Refill all drops.", "Same plan as last time.", "Refill latanoprost."):
        c = card(plan, mixed=True)
        assert c is None and plan == "Refill latanoprost." or not c["rows"] and "two people" in c["out"][0]["why"]


def test_another_physicians_or_a_corrected_plan_is_never_ticked():
    for last, why in ((same_again.visit(dt.date(2026, 8, 20), "Dr. Kim", False, SIGNED, []), "ordered by Dr. Kim"), (same_again.visit(dt.date(2026, 8, 20), "Dr. Lee", True, SIGNED, ["No visual field."]), "that note was corrected later")):
        c = card("Same plan as last time.", last=last)
        assert not ticked(c) and c["doubt"] and {r["why"] for r in c["rows"]} == {why}
    assert c["last"]["amended"] == ["No visual field."]


def test_a_treatment_or_a_referral_is_never_repeated_by_a_press():
    last = same_again.visit(dt.date(2026, 11, 20), "Dr. Lee", True, {**SIGNED, "orders": [{"kind": "referral", "title": "Refer to cornea", "eye": "OS"}, *SIGNED["orders"]],
                                                                      "billing": {"procedures": [{"code": "67028", "description": "Intravitreal injection", "modifiers": ["RT"]}], "diagnostics": []}}, [])
    c = card("Same plan as last time.", last=last)
    assert ticked(c) == [OCT, VF, BACK] and [o["label"] for o in c["out"]] == ["Refer to cornea OS", "Intravitreal injection"]


def test_a_number_said_today_wins_over_the_old_interval():
    c = card("Same plan as last time. Return in 6 months.")
    assert BACK not in ticked(c)


# ---------- the answer ----------
def test_the_question_ends_when_its_rows_are_in_the_note():
    c = card("Refill all drops.")
    ai, _ = review("Refill all drops.")
    first = [scribe.MedDraft(**c["rows"][0]["med"])]
    assert ticked(card("Refill all drops.", note={"medications": first})) == [TIM]
    assert card("Refill all drops.", note={"medications": [scribe.MedDraft(**r["med"]) for r in c["rows"]]}) is None
    # the same line without `refill` is a prescription of what is on the list already, and nobody is told of that
    assert len(ticked(card("Refill all drops.", note={"medications": [scribe.MedDraft(name="Latanoprost 0.005%", eye="OU", sig="1 drop at bedtime")]}))) == 2


def test_an_answer_keeps_counting_while_the_rows_are_filed():
    """One press files some rows and answers the question: its message must not change with them."""
    _, a = review("Same plan as last time. Refill all drops.")
    q = next(i for i in a["items"] if i.get("again"))
    _, b = review("Same plan as last time. Refill all drops.", note={"medications": [scribe.MedDraft(**next(r["med"] for r in q["again"]["rows"] if r["kind"] == "refill"))], "follow_up": BACK})
    assert next(i["message"] for i in b["items"] if i.get("again")) == q["message"]


def test_a_dump_without_refills_is_what_it_was():
    assert scribe.MedDraft(name="Timolol", eye="OU", sig="twice a day").model_dump() == {"name": "Timolol", "eye": "OU", "sig": "twice a day"}
    assert scribe.MedDraft(name="Timolol", eye="OU", sig="twice a day", refill=True).model_dump()["refill"] is True


# ---------- signing ----------
EYE = "Assessment: primary open angle glaucoma both eyes. Plan: "


def patient(env, h, *drops):
    pid, eid, body = visit(env, h, "Observe. Return in 4 months.")
    for name, eye, sig in drops or (("Latanoprost 0.005%", "OU", "at bedtime"), ("Timolol 0.5%", "OD", "twice daily")):
        put(env, h, pid, name=name, eye=eye, sig=sig)
    return pid


def visit(env, h, plan, pid=None):
    eid, pid, _, body = new_visit(env["client"], h, EYE + plan, pid=pid)
    body["billing"]["icd10_codes"] = [{"code": "H40.1132", "description": "Primary open-angle glaucoma, bilateral, moderate stage", "eye": "OU"}]
    return pid, eid, body


def saved(env, h, eid, body):
    """The working copy as the screen saves it, with the server's review of it."""
    r = env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json={"source_draft_version": body["draft_version"], "expected_revision": 0, "request_id": str(uuid.uuid4()), "review_decisions": [],
                          "content": {**{k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "fulfilled_recalls": []}})
    assert r.status_code == 200, r.text
    return r.json()


def file(env, h, eid, body):
    """What the screen does: save the working copy, read the rows, put the ticked ones into the note."""
    now = saved(env, h, eid, body)
    again = next(i["again"] for i in now["review"]["items"] if i.get("again"))
    for r in again["rows"]:
        if r["on"]:
            body["medications"] += [r["med"]] if "med" in r else []
            body["orders"] += [r["order"]] if "order" in r else []
            body["follow_up"] = r.get("follow_up", body["follow_up"])
    body["working_revision"] = now["working"]["revision"]
    return again


def finish(env, h, eid, body, code=200, stop=()):
    asked = preview(env, h, eid, body)
    body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"] if any(s in q["label"] for s in stop)]}
    r = sign(env["client"], h, eid, body)
    assert r.status_code == code, r.text
    return asked, r


def test_nothing_is_signed_while_the_refills_are_open(env, h):
    pid = patient(env, h)
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    r = env["client"].post(f"/encounters/{eid}/sign", json=body, headers=h["provider"])
    assert r.status_code == 422 and "Refill all drops" in str(r.json())


def test_signing_makes_one_task_per_refill_with_the_dictated_words(env, h):
    pid = patient(env, h)
    before = env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"]
    _, eid, body = visit(env, h, "Refill all of her drops for a year. Return in 4 months.", pid)
    file(env, h, eid, body)
    asked, _ = finish(env, h, eid, body)
    assert sorted(asked["refills"]) == ["Latanoprost 0.005% OU at bedtime", "Timolol 0.5% OD twice daily"] and not asked["same"] and not asked["changes"]
    rx = [t for t in tasks(env, pid, "rx") if t["title"].startswith("Refill")]
    assert len(rx) == 2 and all("for a year" in t["detail"] and "REFILL ordered by" in t["detail"] for t in rx)
    # the list is what it was: a refill adds no line and changes none
    assert [(m["med_id"], m["status"]) for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"]] == [(m["med_id"], m["status"]) for m in before]


def test_a_second_visit_does_not_order_a_second_bottle(env, h):
    pid = patient(env, h, ("Latanoprost 0.005%", "OU", "at bedtime"))
    for plan in ("Refill all drops. Return in 4 months.", "Refill latanoprost, 90 day supply. Return in 4 months."):
        _, eid, body = visit(env, h, plan, pid)
        again = file(env, h, eid, body)
        if not body["medications"]:      # not ticked, already ordered: the physician ticks it all the same
            assert "already ordered" in again["rows"][0]["why"]
            body["medications"] = [again["rows"][0]["med"]]
        finish(env, h, eid, body)
    rx = [t for t in tasks(env, pid, "rx") if t["title"].startswith("Refill")]
    assert len(rx) == 1 and "call in one refill, not two" in rx[0]["detail"] and "90 day supply" in rx[0]["detail"]


def test_a_refill_of_something_that_is_not_on_the_list_is_refused(env, h):
    pid = patient(env, h)
    _, eid, body = visit(env, h, "Observe. Return in 4 months.", pid)
    body["medications"] = [{"name": "Timolol 0.5%", "eye": "OU", "sig": "twice daily", "refill": True}]      # the list says right eye
    _, r = finish(env, h, eid, body, 409)
    assert r.json()["detail"]["code"] == "medication_list_changed" and not tasks(env, pid, "rx")


def test_a_line_cannot_be_refilled_and_stopped_at_once(env, h):
    pid = patient(env, h)
    _, eid, body = visit(env, h, "Stop timolol. Return in 4 months.", pid)
    body["medications"] = [{"name": "Timolol 0.5%", "eye": "OD", "sig": "twice daily", "refill": True}]
    _, r = finish(env, h, eid, body, 422, ("Timolol",))
    assert "refilled in the note, and stopped or changed as well" in r.text


def test_a_drop_stopped_after_its_refill_does_not_come(env, h):
    pid = patient(env, h, ("Latanoprost 0.005%", "OU", "at bedtime"))
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    file(env, h, eid, body)
    finish(env, h, eid, body)
    med = next(m for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"] if m["status"] == "active")
    assert env["client"].post(f"/medications/{med['med_id']}/stop", json={"reason": "stopped by the physician"}, headers=h["provider"]).status_code == 200
    assert [t["status"] for t in tasks(env, pid, "rx") if t["title"].startswith("Refill")] == ["cancelled"]
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    r = env["client"].post(f"/encounters/{eid}/sign", json=body, headers=h["provider"])      # nothing left to refill: said, not silent, and the stopped drop does not come back
    assert r.status_code == 422 and "Latanoprost" not in str(r.json())


def test_a_refill_meets_the_drug_check(env, h):
    pid = patient(env, h, ("Timolol 0.5%", "OU", "twice daily"))
    env["client"].post(f"/patients/{pid}/problems", json={"description": "Asthma"}, headers=h["technician"]).raise_for_status()
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    file(env, h, eid, body)
    r = env["client"].post(f"/encounters/{eid}/sign", json=body, headers=h["provider"])
    assert r.status_code == 422 and "asthma" in r.text.lower()


def test_the_same_plan_files_the_tests_and_the_return_visit(env, h):
    pid = patient(env, h)
    _, eid, body = visit(env, h, "Order OCT optic nerve both eyes at the next visit. Return in 4 months.", pid)
    body["orders"] = [{"kind": "imaging", "title": "Order OCT optic nerve at the next visit", "eye": "OU"}]
    finish(env, h, eid, body)
    _, eid, body = visit(env, h, "Same plan as last time.", pid)
    again = file(env, h, eid, body)
    assert [r["kind"] for r in again["rows"]] == ["test", "return"] and again["last"]["plan"].startswith("Order OCT optic nerve")
    finish(env, h, eid, body)
    p = env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()
    due = [r for r in p["recalls"] if r["encounter_id"] == eid]
    assert len(due) == 1 and any("OCT" in t["title"] and t["status"] == "open" for t in p["tasks"])


def test_the_last_visit_is_read_only_when_the_words_ask_for_it(env, h):
    """Every look at a chart is logged; a plan of its own needs none."""
    seen = []
    real, same_again.last_visit = same_again.last_visit, lambda *a: seen.append(1) or real(*a)
    try:
        pid = patient(env, h)
        for plan, looked in (("Observe. Return in 4 months.", False), ("Refill all drops. Return in 4 months.", False), ("Same plan as last time.", True)):
            seen.clear()
            _, eid, body = visit(env, h, plan, pid)
            saved(env, h, eid, body)
            assert bool(seen) == looked, plan
    finally:
        same_again.last_visit = real


# ---------- what the second reviewer found (2026-12-27) ----------
@pytest.mark.parametrize("plan", ["Refill timolol, now once a day.", "Refill timolol. Take it once daily.", "Refill latanoprost and timolol, both once daily.", "Refill timolol. Taking timolol once a day.", "Refill all drops. Timolol 0.25% now."])
def test_other_directions_beside_a_refill_untick_it(plan):
    assert TIM not in ticked(card(plan))


@pytest.mark.parametrize("plan", ["Same plan as two visits ago.", "Same plan as in June.", "Same plan as her sister.", "Same plan as Dr. Kim's."])
def test_somebody_elses_or_an_older_plan_is_never_ticked(plan):
    assert not ticked(card(plan))


def test_the_same_plan_is_asked_about_when_no_row_comes_of_it():
    for plan, back in (("Observe. Return January 14.", ""), ("Start brimonidine twice a day both eyes.", "Return in 4 months"), ("Lid hygiene and warm compresses twice a day.", "")):
        c = card("Same plan as last time. Return in 4 months.", last=last_with(plan, back))
        assert c and c["last"]["plan"] == plan and not c["rows"], plan
    for plan in ("Observe.", "Continue drops. Return as needed.", "Continue latanoprost. Return in 4 months."):
        assert card("Same plan as last time. Return in 4 months.", last=last_with(plan)) is None, plan


def test_the_return_of_an_urgent_visit_is_not_ticked():
    c = card("Same plan.", last=last_with("Return tomorrow.", "Return tomorrow"))
    assert [r["label"] for r in c["rows"]] == ["Return tomorrow"] and not ticked(c)


def test_the_same_line_twice_is_one_bottle():
    """Two charts were joined and both list latanoprost: the refill is ordered for one of the two lines."""
    twin = [*DROPS, line(3, "latanoprost 0.005%")]
    c = card("Refill all drops.", active=twin, ordered=same_again.by_line([{"refill_of": twin[2]["med_id"], "title": "Refill not sent electronically: Latanoprost 0.005% OU 1 drop at bedtime", "day": "Dec 1"}]))
    assert ticked(c) == [TIM] and [r["label"] for r in c["rows"]].count(LAT) == 1


R = {"name": "Timolol 0.5%", "eye": "OD", "sig": "twice daily", "refill": True}


def test_a_refill_and_new_directions_of_the_same_drug_are_not_signed_together(env, h):
    pid = patient(env, h)
    _, eid, body = visit(env, h, "Decrease timolol 0.5% right eye to once daily. Return in 4 months.", pid)
    body["medications"] = [R, {"name": "Timolol 0.5%", "eye": "OD", "sig": "once daily"}]
    _, r = finish(env, h, eid, body, 422)
    assert "refilled in the note, and stopped or changed as well" in r.text and not tasks(env, pid, "rx")
    body["medications"][1] = {"name": "Dorzolamide-timolol", "eye": "OD", "sig": "twice daily"}      # another bottle: a question, not a guess
    assert any("Timolol 0.5%" in q["label"] and "replace it" in q["why"] for q in preview(env, h, eid, body)["questions"])


def test_a_refill_carries_only_its_own_warnings(env, h):
    pid = patient(env, h)
    env["client"].post(f"/patients/{pid}/problems", json={"description": "Asthma"}, headers=h["technician"]).raise_for_status()
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    file(env, h, eid, body)
    from tests.review_util import sign_confirming
    body.pop("working_revision", None)
    asked = preview(env, h, eid, body)
    body["medication_list"] = {"shown": asked["shown"], "answers": []}
    body["working_revision"] = saved_revision(env, h, eid)
    assert sign_confirming(env["client"], h["provider"], eid, body).status_code == 200
    said = {t["title"].split(": ")[1].split()[0]: t["detail"] for t in tasks(env, pid, "rx") if t["title"].startswith("Refill")}
    assert "in spite of" in said["Timolol"] and "in spite of" not in said["Latanoprost"]


def saved_revision(env, h, eid):
    return env["client"].get(f"/encounters/{eid}/physician-draft", headers=h["provider"]).json()["working"]["revision"]


def test_a_patient_who_is_not_told_that_the_refill_does_not_come_reaches_a_doctor(env, h):
    pid = patient(env, h, ("Latanoprost 0.005%", "OU", "at bedtime"))
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    file(env, h, eid, body)
    finish(env, h, eid, body)
    med = env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"][0]
    env["client"].post(f"/medications/{med['med_id']}/stop", json={"reason": "stopped by the physician"}, headers=h["provider"]).raise_for_status()
    t = next(t for t in tasks(env, pid, "call") if t["status"] == "open")
    assert t["title"] == "Tell the patient: the refill does not come"
    env["client"].post(f"/tasks/{t['task_id']}/done", json={"resolution": "no answer, three times", "outcome": "not-done"}, headers=h["frontdesk"]).raise_for_status()
    d = next(t for t in tasks(env, pid, "clinical") if t["title"].startswith("Not done: Tell the patient"))
    assert d["role"] == "provider" and d["status"] == "open" and "The patient does not know yet: The refill of Latanoprost" in d["detail"]


def test_a_refill_written_onto_the_other_persons_is_not_lost_when_the_charts_are_separated(env, h):
    from tests.test_join_charts import joined, separate, two
    a, b = two(env, h)
    for p in (a, b):
        put(env, h, p, name="Latanoprost 0.005%", eye="OU", sig="at bedtime")
    lat = {"name": "Latanoprost 0.005%", "eye": "OU", "sig": "at bedtime", "refill": True}
    _, eid, body = visit(env, h, "Refill latanoprost. Return in 4 months.", a)
    file(env, h, eid, body)
    finish(env, h, eid, body)
    _, eid, body = visit(env, h, "Refill all drops for one year. Return in 4 months.", b)      # opened before the charts are joined, signed after
    j = joined(env, h, a, b)
    body["medications"] = [lat]
    finish(env, h, eid, body)
    assert len([t for t in tasks(env, a, "rx") if t["status"] == "open"]) == 1
    assert separate(env, h, j).status_code == 200
    for p in (a, b):
        assert len([t for t in tasks(env, p, "rx") if t["status"] == "open"]) == 1
    assert "for one year" in tasks(env, b, "rx")[0]["detail"] and str(tasks(env, b, "rx")[0]["encounter_id"]) == eid


def test_new_directions_beside_a_refill_of_the_old_ones_are_asked_about():
    """The row was unticked, "see what else was said", and ticked by hand: the pharmacy heard "twice daily" and nobody was told of "once daily"."""
    for words, asks in (("Refill all drops. Timolol only once daily from now on.", True), ("Refill all drops. Timolol left eye only now.", True), ("Refill all drops. Timolol 0.25% from now on.", True), ("Refill all drops. Timolol twice a day.", False),
                        ("Refill all drops. Return in 4 months.", False), ("Timolol once daily in the past. Refill timolol.", False)):
        filed = [scribe.MedDraft(name="Timolol 0.5%", eye="OD", sig="1 drop twice a day", refill=True)]
        rv = review(words, note={"medications": filed})[1]
        assert any(i["item_id"].endswith("#refill") and i["blocking"] for i in rv["items"]) == asks, words


@pytest.mark.parametrize("plan", ["Same treatment as last visit.", "Same regimen, refill for one year.", "Same medical therapy."])
def test_the_same_treatment_is_not_the_same_tests(plan):
    """The rows stand there, but nobody named a test or a return visit."""
    c = card(plan)
    assert c and not [r for r in c["rows"] if r["on"] and r["kind"] != "refill"]


@pytest.mark.parametrize("plan, on", [
    ("Refill all drops. Redness with timolol.", []), ("Refill all drops. Three a day.", []), ("Refill all drops. Use up the timolol.", []), ("Refill all drops. New regimen today.", []), ("On latanoprost alone. Refill drops.", []), ("Taking latanoprost. Refill drops.", [LAT]),
    ("On latanoprost and timolol. Refill drops.", [LAT, TIM]), ("Same plan. Pressure check next week.", [OCT, VF]), ("Same tests. Visual field in one year.", []), ("Refill timolol. Every morning.", []), ("Refill timolol. Redness with it.", []), ("Refill latanoprost. Timolol too.", [LAT, TIM]),
    ("Refill all drops. IOP 14 and 15. Tolerating her drops well.", [LAT, TIM]), ("Same plan and refills.", [LAT, TIM, OCT, VF, BACK])])
def test_harmless_words_that_say_something_together(plan, on):
    assert sorted(ticked(card(plan))) == sorted(on)


def test_a_refill_beside_a_new_prescription_that_is_not_called_in_is_one_bottle(env, h):
    pid = patient(env, h, ("Latanoprost 0.005%", "OU", "at bedtime"))
    _, eid, body = visit(env, h, "Start dorzolamide 2% twice daily right eye. Return in 4 months.", pid)
    body["medications"] = [{"name": "Dorzolamide 2%", "eye": "OD", "sig": "twice daily"}]
    finish(env, h, eid, body)
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    again = file(env, h, eid, body)
    row = next(r for r in again["rows"] if "Dorzolamide" in r["label"])
    assert not row["on"] and "already ordered" in row["why"]
    body["medications"].append(row["med"])                   # the physician ticks it all the same
    finish(env, h, eid, body)
    said = {t["title"]: t["detail"] for t in tasks(env, pid, "rx") if t["title"].startswith("Refill")}
    assert len(said) == 2 and all(("one bottle now, not two" in d) == ("Dorzolamide" in t) for t, d in said.items())


def test_a_refill_on_hold_is_due_again_when_it_is_ordered_again(env, h):
    pid = patient(env, h, ("Latanoprost 0.005%", "OU", "at bedtime"))
    for again in (False, True):
        _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
        rows = file(env, h, eid, body)["rows"]
        body["medications"] = [rows[0]["med"]]
        finish(env, h, eid, body)
        t = next(t for t in tasks(env, pid, "rx") if t["title"].startswith("Refill"))
        if not again:
            later = (dt.date.today() + dt.timedelta(days=10)).isoformat()
            env["client"].post(f"/tasks/{t['task_id']}/done", json={"resolution": "pharmacy has none", "outcome": "waiting", "check_on": later}, headers=h["technician"]).raise_for_status()
    assert str(t["due_on"]) < later and "pharmacy has none" in t["detail"]


def test_a_line_typed_in_capitals_is_the_same_refill(env, h):
    pid = patient(env, h, ("Latanoprost 0.005%", "OU", "at bedtime"))
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    file(env, h, eid, body)
    finish(env, h, eid, body)
    med = env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"][0]
    from tests.test_record_copy import owner
    owner(env, "UPDATE tasks SET refill_of = NULL WHERE refill_of = %s", med["med_id"])
    owner(env, "UPDATE medications SET name = 'LATANOPROST 0.005%%' WHERE med_id = %s", med["med_id"])
    _, eid, body = visit(env, h, "Refill all drops for a year. Return in 4 months.", pid)
    body["medications"] = [file(env, h, eid, body)["rows"][0]["med"]]
    finish(env, h, eid, body)
    assert len([t for t in tasks(env, pid, "rx") if t["title"].startswith("Refill")]) == 1


def test_a_refill_cancelled_later_does_not_read_as_given_in_the_copy_of_the_record(env, h):
    pid = patient(env, h)
    _, eid, body = visit(env, h, "Refill all drops. Return in 4 months.", pid)
    file(env, h, eid, body)
    finish(env, h, eid, body)
    med = next(m for m in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["medications"] if "Timolol" in m["name"])
    env["client"].post(f"/medications/{med['med_id']}/stop", json={"reason": "slow pulse"}, headers=h["provider"]).raise_for_status()
    page = env["client"].post(f"/patients/{pid}/record-copies", headers=h["frontdesk"], json={"form": "paper"}).text
    lines = re.findall(r"[^<>]*this refill was cancelled later[^<>]*", page)
    assert len(lines) == 1 and re.search(r"Timolol[^;]*this refill was cancelled later", lines[0]) and not re.search(r"Latanoprost[^;]*bedtime \(this refill", lines[0]), lines


def filed_only(words, active, *names):
    """What is still asked when only these refills were filed."""
    note = {"medications": [scribe.MedDraft(name=r["name"], eye=r["eye"], sig=r["sig"], refill=True) for r in active if any(n in r["name"] for n in names)]}
    return next((i["again"] for i in review(words, active=active, note=note)[1]["items"] if i["blocking"] and i.get("again")), None)


def test_a_second_drug_named_by_its_kind_or_by_half_its_name_is_not_forgotten_once_the_first_is_filed():
    active = [line(1, "Latanoprost 0.005%", "OU", "at bedtime"), line(2, "Timolol 0.5%", "OU", "twice a day"), line(3, "Brimonidine 0.2%", "OU", "twice a day")]
    for words in ("Refill latanoprost and the beta blocker.", "Refill latanoprost, brim.", "Refill latanoprost and her others."):
        again = filed_only(words, active, "Latanoprost")
        assert again and not any(r["on"] for r in again["rows"]), words
    assert not filed_only("Refill latanoprost.", active, "Latanoprost")


def test_the_copy_of_the_record_takes_dec_2_for_no_other_day():
    """"Dec 2" stands in "Dec 27", and in another year: a refill that came would be called cancelled on the patient's own paper."""
    import datetime as dt
    from app import med_list, record_copy
    m = {"name": "Timolol 0.5%", "eye": "OU", "sig": "twice a day"}
    ended = [{"title": med_list.refill_title(m), "encounter_id": "first", "detail": "REFILL ordered by Dr. Lee at the visit of Nov 1.\nOrdered again by Dr. Lee at the visit of Dec 27, 2026: call in one refill, not two."}]
    says = lambda *day: record_copy._cancelled(m, {"encounter_id": "x", "date_of_service": dt.date(*day)}, ended)      # noqa: E731
    assert says(2026, 12, 27) and not says(2026, 12, 2) and not says(2025, 12, 27)
