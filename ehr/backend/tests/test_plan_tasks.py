"""What the plan question (app/plan_lines.py) leaves behind after signing: who gets which task, how urgent it is, and what its end tells the doctor."""
import pytest

from tests.review_util import sign_confirming
from tests.test_additions import add
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_task_outcomes import close


def signed(env, h, plan, press=True):
    """A visit whose plan is `plan`, every line of the question made a task (as the button does), signed: (patient, its open tasks)."""
    c = env["client"]
    eid, pid, note, body = new_visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: " + plan)
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    if press and r.status_code == 422:
        items = r.json()["detail"]["review"]["items"]
        body["orders"] = body["orders"] + [{"kind": t["kind"], "title": t["words"], "eye": t["eye"]} for i in items for t in i.get("tasks") or []]
    if r.status_code == 422:
        r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return pid, {t["title"]: t for t in owner_rows(env, "SELECT *, task_id::text AS id FROM tasks WHERE encounter_id = %s", eid)}


def later(env, pid):
    """What the doctor is told after a task was closed."""
    return {t["title"] for t in owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND role = 'provider' AND status = 'open'", pid)}


@pytest.mark.parametrize("plan, title, kind, role, urgent", [
    ("CT orbits now. Return in 2 months.", "CT orbits now", "order", "technician", True),
    ("Acetylcholine receptor antibodies. Return in 2 months.", "Acetylcholine receptor antibodies", "order", "technician", False),
    ("Send to the emergency room for IV methylprednisolone. Return in 2 months.", "Send to the emergency room for IV methylprednisolone", "referral", "frontdesk", True),
    ("Obtain records from her retina doctor. Return in 2 months.", "Obtain records from her retina doctor", "clinical", "frontdesk", False),
])
def test_one_press_gives_the_line_to_the_right_people(env, h, plan, title, kind, role, urgent):
    _, tasks = signed(env, h, plan)
    t = tasks[title]
    assert (t["kind"], t["role"], t["urgent"]) == (kind, role, urgent), t


def test_nobody_needs_to_be_told_is_an_answer(env, h):
    _, tasks = signed(env, h, "CT orbits now. Return in 2 months.", press=False)
    assert "CT orbits now" not in tasks


def test_a_biopsy_waits_until_its_result_was_read(env, h):
    pid, tasks = signed(env, h, "Shave biopsy taken today left lower lid. Return in 2 months.", press=False)
    [t] = [t for title, t in tasks.items() if title.startswith("Result of the")]
    assert (t["kind"], t["role"], t["urgent"], t["status"]) == ("order", "technician", False, "open")
    assert close(env, h, "technician", {"task_id": t["id"]}, resolution="report is here").status_code == 200
    assert any(x.startswith("Read the result:") and "biopsy" in x and "Result of" not in x for x in later(env, pid)), later(env, pid)


def test_a_phone_call_has_no_report_to_read(env, h):
    pid, tasks = signed(env, h, "Call her pharmacy about the drops. Return in 2 months.")
    [t] = [t for title, t in tasks.items() if title.startswith("Call her pharmacy")]
    before = later(env, pid)
    assert close(env, h, "frontdesk", {"task_id": t["id"]}, resolution="spoke to them").status_code == 200
    assert later(env, pid) == before                                       # "Read the report: Call her pharmacy" would make no sense


@pytest.mark.parametrize("words", ["CT orbits now.", "Send to the emergency room now.", "Sleep study.", "Plan: CT orbits now."])
def test_words_said_after_the_note_are_asked_about_once(words):
    _, _, _, asked = add(words)
    assert [i.field for i in asked] == ["plan[tasks]"], asked
