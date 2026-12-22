"""What a full clinic day showed (2026-12-22): work one signed visit pushes onto the next person."""
import datetime as dt

from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_task_outcomes import close, open_tasks

PLAN = "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year. Order OCT macula OU. Refer to retina OD."


def again(env, h, pid, plan=PLAN):
    """The same patient, seen and signed again."""
    c = env["client"]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": plan}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    return r.json()


def first(env, h):
    eid, pid, _, body = new_visit(env["client"], h, PLAN)
    assert sign(env["client"], h, eid, body).status_code == 200
    return pid


def test_an_order_repeated_while_open_is_one_task_that_keeps_its_story(env, h):
    pid = first(env, h)
    old = open_tasks(env, h, "technician", pid, "order")
    day = str(dt.date.today() + dt.timedelta(days=9))
    assert close(env, h, "technician", old, outcome="waiting", resolution="machine down", check_on=day).status_code == 200
    again(env, h, pid)
    new = open_tasks(env, h, "technician", pid, "order")   # exactly one is open
    assert new["task_id"] != old["task_id"] and not new["urgent"] and new["due_on"] is None
    assert "machine down" in new["detail"] and f"Already ordered on {dt.date.today()}, still open when ordered again (was due {day})." in new["detail"]
    [gone] = owner_rows(env, "SELECT status, resolution, done_by FROM tasks WHERE task_id = %s", old["task_id"])
    assert gone["status"] == "cancelled" and gone["resolution"].startswith("ordered again on") and gone["done_by"]


def test_an_urgent_order_stays_urgent_and_its_waiting_notice_ends(env, h):
    pid = first(env, h)
    old = open_tasks(env, h, "frontdesk", pid, "referral")
    owner_rows(env, "UPDATE tasks SET urgent = true, due_on = current_date WHERE task_id = %s RETURNING 1", old["task_id"])
    soon = str(dt.date.today() + dt.timedelta(days=2))
    assert close(env, h, "frontdesk", old, outcome="waiting", resolution="no answer", check_on=soon).status_code == 200
    assert open_tasks(env, h, "provider", pid, "clinical")["title"].startswith("Still waiting")
    again(env, h, pid)
    new = open_tasks(env, h, "frontdesk", pid, "referral")
    assert new["urgent"] and new["due_on"] == soon
    assert not [t for t in env["client"].get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]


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
