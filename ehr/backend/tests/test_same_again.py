"""Refills, tests and the return visit that point at something written down elsewhere (app/same_again.py, audit C21.1): "Refill all drops", "same plan as last time".
Before, these were signed with everything green and nobody was told. Two dangers, and most tests are about one of them: an order that still vanishes, and a row that nobody meant."""
import datetime as dt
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
    text = HEAD + plan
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


# ---------- what the words stand for ----------
@pytest.mark.parametrize("plan, rows", [
    ("Refill all drops.", [LAT, TIM]), ("Refill all of his drops for a year.", [LAT, TIM]), ("Refills on everything.", [LAT, TIM]), ("Renew her drops.", [LAT, TIM]), ("Send refills to CVS.", [LAT, TIM]),
    ("90 day supply of all meds.", [LAT, TIM]), ("Same drops, refill them.", [LAT, TIM]), ("Refill latanoprost.", [LAT]), ("Refill timolol and latanoprost.", [LAT, TIM]), ("Refill latanoprost, return in 6 months.", [LAT]),
    ("Same plan as last time.", [OCT, VF, BACK]), ("Same plan.", [OCT, VF, BACK]), ("Same treatment as last visit.", [OCT, VF, BACK]), ("Continue current treatment.", [BACK]), ("Same interval.", [BACK]), ("Return as before.", [BACK]),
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
