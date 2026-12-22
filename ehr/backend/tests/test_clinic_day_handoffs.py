"""What a full clinic day showed (2026-12-22): work one signed visit pushes onto the next person."""
import datetime as dt

import pytest

from app import main
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_task_outcomes import close, open_tasks

PLAN = "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year. Order OCT macula OU. Refer to retina OD."


def again(env, h, pid, plan=PLAN, title=None):
    """The same patient, seen and signed again."""
    c = env["client"]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": plan}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    if title:
        [o for o in body["orders"] if o["kind"] == "referral"][0]["title"] = title
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    return r.json()


def first(env, h):
    eid, pid, _, body = new_visit(env["client"], h, PLAN)
    assert sign(env["client"], h, eid, body).status_code == 200
    return pid


def aged(env, task, days):
    owner_rows(env, "UPDATE tasks SET created_at = created_at - make_interval(days => %s) WHERE task_id = %s RETURNING 1", days, task["task_id"])


def test_an_order_repeated_while_open_stays_one_task_with_its_age_and_story(env, h):
    pid = first(env, h)
    old, ref = open_tasks(env, h, "technician", pid, "order"), open_tasks(env, h, "frontdesk", pid, "referral")
    day = str(dt.date.today() + dt.timedelta(days=9))
    assert close(env, h, "technician", old, outcome="waiting", resolution="machine down", check_on=day).status_code == 200
    aged(env, ref, 200)
    again(env, h, pid)
    now = open_tasks(env, h, "technician", pid, "order")   # exactly one is open
    assert now["task_id"] == old["task_id"] and now["due_on"] == str(dt.date.today()) and not now["urgent"]   # the hold ends
    assert "machine down" in now["detail"] and now["detail"].endswith(f"Ordered again on {dt.date.today()}.")
    late = env["client"].get("/tasks/overlooked", headers=h["provider"]).json()   # ordering it again does not hide that nobody did it
    assert [t["task_id"] for t in late if t["patient_id"] == pid] == [ref["task_id"]]


def test_wanted_today_the_second_time_makes_it_urgent(env, h):
    pid = first(env, h)
    ref = open_tasks(env, h, "frontdesk", pid, "referral")
    later = str(dt.date.today() + dt.timedelta(days=20))
    assert close(env, h, "frontdesk", ref, outcome="waiting", resolution="sent", check_on=later).status_code == 200
    again(env, h, pid, PLAN.replace("to retina OD.", "to retina OD urgently."), title="Refer to retina OD")
    now = open_tasks(env, h, "frontdesk", pid, "referral")
    assert now["task_id"] == ref["task_id"] and now["urgent"] and now["due_on"] == str(dt.date.today())


def test_an_order_for_a_later_time_is_a_second_order(env, h):
    plan = "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year. Order OCT macula OU in 6 months."
    eid, pid, _, body = new_visit(env["client"], h, plan)
    assert sign(env["client"], h, eid, body).status_code == 200
    again(env, h, pid, plan)
    assert len([t for t in env["client"].get("/tasks", headers=h["technician"]).json() if t["patient_id"] == pid and t["kind"] == "order"]) == 2


def test_only_the_same_order_for_the_same_eye_is_merged(env, h):
    pid = first(env, h)
    closed = open_tasks(env, h, "technician", pid, "order")
    again(env, h, pid, PLAN.replace("macula OU", "macula OS").replace("to retina", "to cornea"))
    mine = [t for r in ("technician", "frontdesk") for t in env["client"].get("/tasks", headers=h[r]).json()
            if t["patient_id"] == pid and t["kind"] in ("order", "referral")]
    assert len(mine) == 4
    close(env, h, "technician", closed, resolution="taken")   # a finished order is left as it ended
    again(env, h, pid)
    [t] = owner_rows(env, "SELECT status, resolution FROM tasks WHERE task_id = %s", closed["task_id"])
    assert t == {"status": "done", "resolution": "taken"}


def test_a_claim_with_inactive_insurance_waits_for_the_biller(env, h):
    eid, pid, _, body = new_visit(env["client"], h, PLAN)
    check = env["client"].post(f"/patients/{pid}/eligibility", headers=h["frontdesk"]).json()
    owner_rows(env, "UPDATE eligibility_checks SET active = false WHERE check_id = %s RETURNING 1", check["check_id"])
    r = sign(env["client"], h, eid, body).json()
    assert r["claim"]["clearinghouse_status"] == "review" and "insurance was not active" in " ".join(r["claim_review"])
    # checked again, active now: the next claim goes on by itself
    env["client"].post(f"/patients/{pid}/eligibility", headers=h["frontdesk"])
    assert not any("insurance" in x for x in again(env, h, pid)["claim_review"])


@pytest.mark.parametrize("title,time", [("OCT macula OU", False), ("HVF 24-2 OU", False), ("Refer to cornea OD", False), ("OCT macula OU 6 mo", True),
                                        ("OCT macula OU q6mo", True), ("OCT macula OU post-op", True), ("Visual field OU annually", True),
                                        ("OCT macula OU 3 months", True), ("OCT OU 6m", True)])
def test_which_titles_name_a_time(title, time):
    assert bool(main._NAMES_A_TIME.search(title)) == time
