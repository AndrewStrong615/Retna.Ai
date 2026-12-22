"""The report a specialist sends back is filed with its referral and stays on the physicians' unread list until it is read."""
import pytest
from fastapi import HTTPException

from tests.test_imaging import PNG, store  # noqa: F401
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_task_outcomes import close, open_tasks, plan  # noqa: F401

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


@pytest.fixture(autouse=True)
def files(store):  # noqa: F811
    pass


def send(env, h, ref, data=PDF, ctype="application/pdf", role="frontdesk"):
    return env["client"].post(f"/tasks/{ref['task_id']}/report", headers={**h[role], "Content-Type": ctype}, content=data)


def unread(env, h, pid):
    return [s for s in env["client"].get("/imaging/unread", headers=h["provider"]).json() if s["patient_id"] == pid]


def titles(env, h, pid):
    return [t["title"] for t in env["client"].get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]


def test_a_filed_report_is_read_from_the_unread_list(env, h, plan):
    c, (pid, _, ref) = env["client"], plan
    first = send(env, h, ref)
    assert first.status_code == 201, first.text
    assert send(env, h, ref).json() == {"study_id": first.json()["study_id"], "stored": "already"}    # sent again: not twice
    assert send(env, h, ref, PNG, "image/png").json()["study_id"] == first.json()["study_id"]         # a second page
    assert close(env, h, "frontdesk", ref, resolution="Dr. Lee: no tear").status_code == 200
    [s] = unread(env, h, pid)
    assert (s["kind"], s["description"], s["note"], s["eye"]) == ("outside_report", ref["title"], "Dr. Lee: no tear", ref["eye"])
    assert titles(env, h, pid) == []                                  # one item for the physicians, not two
    study = c.get(f"/imaging/{s['study_id']}", headers=h["provider"]).json()
    pdf = next(i for i in study["instances"] if i["format"] == "pdf")
    link = c.post(f"/imaging/instances/{pdf['instance_id']}/links", headers=h["provider"]).json()
    got = c.get(link["original_url"])
    assert link["view_url"] is None and got.content == PDF and got.headers["content-type"] == "application/pdf"
    assert c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "Agree", "image_revision": study["image_revision"]}).status_code == 200
    assert unread(env, h, pid) == []


def test_a_report_removed_from_the_chart_opens_its_referral_again(env, h, plan):
    c, (pid, _, ref) = env["client"], plan
    sid = send(env, h, ref).json()["study_id"]
    send(env, h, ref, PNG, "image/png")
    close(env, h, "frontdesk", ref, resolution="Dr. Lee: no tear")
    pages = c.get(f"/imaging/{sid}", headers=h["provider"]).json()["instances"]
    remove = lambda i: c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"], json={"reason": "another patient's"}).status_code
    assert remove(pages[0]) == 200
    assert not [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["task_id"] == ref["task_id"]]   # a page is left
    assert remove(pages[1]) == 200
    t = open_tasks(env, h, "frontdesk", pid, "referral")
    assert t["task_id"] == ref["task_id"] and t["due_on"] and t["resolution"] is None and t["done_at"] is None
    assert "closed with: Dr. Lee: no tear" in t["detail"] and t["detail"].endswith("get it again: another patient's")
    # closed now without a report on file, it reaches the physicians as before
    assert close(env, h, "frontdesk", ref, resolution="on paper").status_code == 200
    assert titles(env, h, pid) == [f"Read the report: {ref['title']}"]


@pytest.mark.parametrize("data, ctype, code", [(PDF[:40], "application/pdf", 422), (b"hello", "application/pdf", 415), (PDF, "image/png", 415), (b"", "application/pdf", 422)])
def test_a_refused_file_leaves_nothing_behind(env, h, plan, data, ctype, code):
    pid, _, ref = plan
    assert send(env, h, ref, data, ctype).status_code == code
    assert owner_rows(env, "SELECT 1 FROM imaging_studies WHERE patient_id = %s", pid) == []


def test_only_an_open_referral_takes_a_report_and_only_reports_take_a_pdf(env, h, plan):
    c, (pid, order, ref) = env["client"], plan
    assert send(env, h, order).status_code == 409
    assert send(env, h, ref, role="biller").status_code == 403
    close(env, h, "frontdesk", ref, outcome="not-done", resolution="declined")
    assert send(env, h, ref).status_code == 409
    for kind, want in (("fundus_photo", 409), ("outside_report", 201)):   # a report nobody asked for: from the chart
        s = c.post(f"/patients/{pid}/imaging", headers=h["technician"], json={"kind": kind, "eye": "NA"}).json()
        r = c.post(f"/imaging/{s['study_id']}/instances", headers={**h["technician"], "Content-Type": "application/pdf"}, content=PDF)
        assert r.status_code == want, r.text
    in_visit = c.post(f"/patients/{pid}/imaging", headers=h["technician"], json={"kind": "outside_report", "eye": "NA", "encounter_id": ref["encounter_id"]})
    assert in_visit.status_code == 422                   # signing the visit would take it off the unread list
    assert c.get(f"/imaging/{s['study_id']}", headers=h["frontdesk"]).status_code == 403


def test_a_referral_is_not_closed_while_a_page_is_still_being_stored(env, h, plan, monkeypatch):
    _, _, ref = plan
    send(env, h, ref, PNG, "image/png")
    with monkeypatch.context() as m:   # the server stops between storing the file and recording it
        m.setattr("app.imaging._finish", lambda *a: (_ for _ in ()).throw(HTTPException(503, "stopped")))
        assert send(env, h, ref).status_code == 503
    for r in (send(env, h, ref), close(env, h, "frontdesk", ref, resolution="Dr. Lee: no tear")):
        assert r.status_code == 409 and "still being stored" in r.json()["detail"]
    assert open_tasks(env, h, "frontdesk", ref["patient_id"], "referral")["resolution"] is None
    # cut off for good: after a while the page can be sent again and the referral closed
    monkeypatch.setattr("app.config.IMAGING_STALE_MINUTES", 0)
    assert send(env, h, ref).json()["stored"] == "now"
    assert close(env, h, "frontdesk", ref, resolution="Dr. Lee: no tear").status_code == 200


def test_a_finished_order_tells_a_physician_to_read_its_result(env, h, plan):
    pid, order, _ = plan
    assert close(env, h, "technician", order, resolution="ESR 80, CRP 40").status_code == 200
    [t] = [t for t in env["client"].get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid]
    assert (t["title"], t["urgent"]) == (f"Read the result: {order['title']}", order["urgent"]) and "ESR 80, CRP 40" in t["detail"]


def test_an_urgent_order_keeps_its_urgency_in_the_result(env, h, plan):
    pid, order, ref = plan
    owner_rows(env, "UPDATE tasks SET urgent = true WHERE task_id = %s RETURNING 1", order["task_id"])
    send(env, h, ref)                                                          # filed first, not urgent
    assert send(env, h, order, role="technician").status_code == 201
    assert [(s["description"], s["urgent"]) for s in unread(env, h, pid)] == [(order["title"], True), (ref["title"], False)]
    assert close(env, h, "technician", order, resolution="ESR 80", result_to_read=False).status_code == 409   # a report is there to read
    assert close(env, h, "technician", order, resolution="ESR 80").status_code == 200
    assert titles(env, h, pid) == []                                           # filed: on the unread list, not twice


def test_an_urgent_result_without_a_file_is_an_urgent_task(env, h, plan):
    pid, order, _ = plan
    owner_rows(env, "UPDATE tasks SET urgent = true WHERE task_id = %s RETURNING 1", order["task_id"])
    close(env, h, "technician", order, resolution="ESR 80")
    assert [t["urgent"] for t in env["client"].get("/tasks", headers=h["provider"]).json() if t["patient_id"] == pid] == [True]


def test_nothing_left_to_read_is_said_and_kept_on_file(env, h, plan):
    pid, order, ref = plan
    assert close(env, h, "frontdesk", ref, resolution="back", result_to_read=False).status_code == 422       # a referral always has a report
    assert open_tasks(env, h, "frontdesk", pid, "referral")
    assert close(env, h, "technician", order, resolution="machine down", outcome="not-done", result_to_read=False).status_code == 422
    done = close(env, h, "technician", order, resolution="glasses handed over", result_to_read=False)
    assert done.status_code == 200 and done.json()["resolution"] == "glasses handed over (closed as: no result left to read)"
    assert titles(env, h, pid) == []


def test_each_desk_files_only_what_its_own_task_brought_back(env, h, plan):
    pid, order, ref = plan
    assert send(env, h, ref, role="technician").status_code == 409
    assert send(env, h, order).status_code == 409                              # the front desk, an order
    assert unread(env, h, pid) == []
