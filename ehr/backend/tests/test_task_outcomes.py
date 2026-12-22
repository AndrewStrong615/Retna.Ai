"""An order, referral or prescription of a signed plan never ends in silence: closing says what was done, waiting keeps it
open with a date to look again, and one that was not done goes back to the physicians."""
import datetime as dt

import pytest

from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

PLAN = "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year. Order OCT macula OU. Refer to retina OD."


@pytest.fixture
def plan(env, h):
    """A signed plan's (patient, order for the technician, referral for the front desk)."""
    eid, pid, _, body = new_visit(env["client"], h, PLAN)
    r = sign(env["client"], h, eid, body)
    assert r.status_code == 200, r.text
    return pid, open_tasks(env, h, "technician", pid, "order"), open_tasks(env, h, "frontdesk", pid, "referral")


def open_tasks(env, h, role, pid, kind):
    [t] = [t for t in env["client"].get("/tasks", headers=h[role]).json() if t["patient_id"] == pid and t["kind"] == kind]
    return t


def close(env, h, role, t, **body):
    return env["client"].post(f"/tasks/{t['task_id']}/done", headers=h[role], json=body)


@pytest.mark.parametrize("body", [{}, {"resolution": None}, {"resolution": "  "}, {"resolution": "\u200b\u00a0"},
                                  {"outcome": "not-done"}, {"resolution": "sent", "outcome": "waiting"},
                                  {"resolution": "sent", "outcome": "waiting", "check_on": "2020-01-01"},
                                  {"resolution": "sent", "outcome": "waiting", "check_on": "2072-12-29"},
                                  {"resolution": "sent", "check_on": "2099-01-01"}])
def test_nothing_ends_without_saying_what_happened(env, h, plan, body):
    pid, order, _ = plan
    assert close(env, h, "technician", order, **body).status_code == 422
    assert open_tasks(env, h, "technician", pid, "order") == order


def test_done_keeps_what_was_done_and_the_chart_shows_it(env, h, plan):
    pid, order, _ = plan
    assert close(env, h, "technician", order, resolution=" OCT taken today ").status_code == 200
    [t] = [t for t in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["tasks"]
           if t["task_id"] == order["task_id"]]
    assert (t["status"], t["resolution"]) == ("done", "OCT taken today") and t["done_by"] and t["done_at"]
    assert close(env, h, "technician", order, resolution="again").status_code == 409


def test_waiting_stays_open_with_the_story_and_a_date(env, h, plan):
    pid, _, ref = plan
    soon = [str(dt.date.today() + dt.timedelta(days=d)) for d in (7, 21)]
    for day, what in zip(soon, ("Faxed\nto Dr. Lee", "Visit on the 14th")):
        assert close(env, h, "frontdesk", ref, outcome="waiting", resolution=what, check_on=day).status_code == 200
    t = open_tasks(env, h, "frontdesk", pid, "referral")
    assert t["due_on"] == soon[1] and t["status"] == "open" and t["done_at"] is None
    first, second = t["detail"].splitlines()
    assert first.endswith(": Faxed to Dr. Lee") and second.endswith(": Visit on the 14th")
    name = owner_rows(env, "SELECT full_name FROM users WHERE email = 'frontdesk@demo.example'")[0]["full_name"]
    assert name in first
    assert close(env, h, "frontdesk", ref, resolution="Report received").status_code == 200


def test_an_overdue_wait_comes_before_new_work(env, h, plan):
    pid, order, _ = plan
    owner_rows(env, "UPDATE tasks SET due_on = current_date - 400 WHERE task_id = %s RETURNING 1 AS x", order["task_id"])
    assert env["client"].get("/tasks", headers=h["technician"]).json()[0]["task_id"] == order["task_id"]


def test_not_done_reaches_the_physicians(env, h, plan):
    pid, _, ref = plan
    assert close(env, h, "frontdesk", ref, outcome="not-done", resolution="Patient declined").status_code == 200
    assert owner_rows(env, "SELECT status, resolution FROM tasks WHERE task_id = %s", ref["task_id"]) == \
        [{"status": "cancelled", "resolution": "Patient declined"}]
    t = open_tasks(env, h, "provider", pid, "clinical")
    assert t["title"] == f"No report: {ref['title']}" and t["detail"].startswith("Patient declined") and t["eye"] == "OD"
    assert "closed by Demo Frontdesk; visit of" in t["detail"]
    # the physician's own decision ends it: no new task for themselves
    assert close(env, h, "provider", t, resolution="Will watch, no referral").status_code == 200
    assert not [x for x in env["client"].get("/tasks", headers=h["provider"]).json() if x["patient_id"] == pid]


def test_a_referrals_report_reaches_the_physicians(env, h, plan):
    pid, order, ref = plan
    assert close(env, h, "frontdesk", ref, resolution="Dr. Lee, faxed, in the scan folder").status_code == 200
    t = open_tasks(env, h, "provider", pid, "clinical")
    assert t["title"] == f"Read the report: {ref['title']}" and t["detail"].startswith("Dr. Lee, faxed") and t["eye"] == "OD"
    # an order with nothing left to read is no news, and the physician's reading ends the loop
    assert close(env, h, "technician", order, resolution="glasses handed over", result_to_read=False).status_code == 200
    assert close(env, h, "provider", t, resolution="Macular hole, surgery there").status_code == 200
    assert not [x for x in env["client"].get("/tasks", headers=h["provider"]).json() if x["patient_id"] == pid]


def test_an_overridden_alert_nobody_could_settle_reaches_the_physicians(env, h, plan):
    pid, order, _ = plan
    owner_rows(env, "INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role) SELECT clinic_id, patient_id, "
                    "encounter_id, 'clinical', 'Alert overridden at signing: sulfa', 'technician' FROM tasks "
                    "WHERE task_id = %s RETURNING 1 AS x", order["task_id"])
    t = open_tasks(env, h, "technician", pid, "clinical")
    assert close(env, h, "technician", t, outcome="not-done", resolution="Patient confirms a rash").status_code == 200
    assert "Patient confirms a rash" in open_tasks(env, h, "provider", pid, "clinical")["detail"]


def test_a_referral_put_off_again_after_three_months_reaches_a_physician(env, h, plan):
    pid, _, ref = plan
    wait = lambda: close(env, h, "frontdesk", ref, outcome="waiting", resolution="Still no visit", check_on=str(dt.date.today() + dt.timedelta(days=60)))
    told = lambda: [t["title"] for t in env["client"].get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]
    assert wait().status_code == 200 and told() == []
    owner_rows(env, "UPDATE tasks SET created_at = now() - interval '91 days' WHERE task_id = %s RETURNING 1", ref["task_id"])
    assert wait().status_code == 200 and told() == [f"Still waiting: {ref['title']}"]
