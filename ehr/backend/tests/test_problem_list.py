"""The problem list between visits: eyes and stages kept apart, a problem resolved or taken off with a reason (migration 036)."""
import pytest

from app import problem_list as pl
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


@pytest.mark.parametrize("on,new,want", [
    ([("H25.12", "OS")], ("H25.12", "OS"), (False, [])), ([("H52.4", "OD")], ("H52.4", "OS"), (True, [])), ([("H52.4", "OD")], ("H52.4", "OU"), (True, [0])),
    ([("H52.4", "OU")], ("H52.4", "OD"), (False, [])), ([("H25.12", None)], ("H25.12", "OS"), (False, [])), ([], ("H25.12", "OS"), (True, [])),
    ([("H40.1131", "OU")], ("H40.1132", "OU"), (True, [0])), ([("H40.1111", "OD")], ("H40.1122", "OS"), (True, [])), ([("H40.1111", "OD"), ("H40.1121", "OS")], ("H40.1132", "OU"), (True, [0, 1])),
    ([("H40.1131", "OU")], ("H40.1112", "OD"), (True, [])),                       # the left eye still has only this line
    ([("H40.1131", "OU"), ("H40.1112", "OD")], ("H40.1121", "OS"), (True, [])),   # and it stays until a code for both eyes, or the physician, ends it: either half may be a mistake
    ([("H40.1132", "OU")], ("H40.1130", "OU"), (False, [])),                      # "stage unspecified" never replaces a stage
    ([("H40.1130", "OU")], ("H40.1132", "OU"), (True, [0])), ([("H40.1131", "OU")], ("H40.2231", "OU"), (True, [])), ([("H40.013", "OU")], ("H40.1131", "OU"), (True, [])),
    ([("E11.3211", "OD")], ("E11.3311", "OD"), (True, [0])), ([("E11.3291", "OD")], ("E11.3211", "OD"), (True, [0])), ([("E11.3292", "OS")], ("E11.3311", "OD"), (True, [])),
    ([("E11.3511", "OD")], ("E11.3391", "OD"), (True, [])), ([("E11.9", "NA")], ("E11.3293", "OU"), (True, [])), ([("H35.3112", "OD")], ("H35.3211", "OD"), (True, [])),
    # a code without an eye replaces nothing, and is replaced by nothing
    ([("E11.3411", "OD"), ("E11.3312", "OS")], ("E11.3299", "NA"), (True, [])), ([("E11.3499", "NA")], ("E11.3291", "OD"), (True, [])), ([("H40.10X3", "OD")], ("H40.10X1", "NA"), (True, [])),
    # what does not heal is not lowered, and "cannot be determined" takes nothing away
    ([("H40.1113", "OD")], ("H40.1114", "OD"), (True, [])), ([("H40.1113", "OD")], ("H40.1111", "OD"), (True, [])), ([("H35.3114", "OD")], ("H35.3111", "OD"), (True, [])),
    ([("H40.1114", "OD")], ("H40.1111", "OD"), (True, [0])), ([("H40.1112", "OD")], ("H40.1113", "OD"), (True, [0])), ([("H35.3212", "OD")], ("H35.3211", "OD"), (True, [0])),
    ([("H40.1132", "OU"), ("H40.1113", "OD")], ("H40.1121", "OS"), (True, [])),   # the left eye would be lowered
    ([("H40.10X1", "OU"), ("H40.10X2", "OD")], ("H40.10X2", "OU"), (True, [1, 0])), ([("H40.31X1", "OD")], ("H40.33X2", "OU"), (True, [0])),
    ([("H35.3213", "OD")], ("H35.3211", "OD"), (True, [])), ([("H35.3212", "OD")], ("H35.3213", "OD"), (True, [0])),   # a scar stays
    ([("H40.1113", "OD")], ("H40.1113", "OS"), (False, []))])                      # the code itself names the right eye
def test_what_a_signed_diagnosis_does_to_the_list(on, new, want):
    rows = [{"problem_id": i, "code": c, "eye": e} for i, (c, e) in enumerate(on)]
    add, old = pl.step(rows, *new)
    assert (add, [p["problem_id"] for p in old]) == want


def problems(env, h, pid):
    return {p["code"]: p for p in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["problems"]}


def test_a_new_stage_replaces_the_old_one_which_stays_as_history(env, h):
    from tests.review_util import sign_confirming
    eid, pid, _, body = new_visit(env["client"], h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: Return 1 year.")
    c = env["client"]
    assert c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": "POAG mild", "code": "H40.1131", "eye": "OU"}).status_code == 201
    billing = {**body["billing"], "icd10_codes": [*body["billing"]["icd10_codes"], {"code": "H40.1132", "description": "POAG, bilateral, moderate stage", "eye": "OU"}]}
    r = sign_confirming(c, h["provider"], eid, {**body, "billing": billing})
    assert r.status_code == 200, r.text
    was, now = (problems(env, h, pid)[k] for k in ("H40.1131", "H40.1132"))
    assert was["status"] == "replaced" and was["replaced_by"] == now["problem_id"] and "H40.1132" in was["ended_reason"] and now["status"] == "active"
    with pytest.raises(Exception, match="was ended"):
        owner_rows(env, "UPDATE problems SET status = 'active' WHERE problem_id = %s RETURNING 1", was["problem_id"])
    # a signed diagnosis is the physician's to end
    end = lambda role, outcome="resolved": c.post(f"/problems/{now['problem_id']}/end", headers=h[role], json={"outcome": outcome, "reason": "seen by glaucoma service"}).status_code
    assert (end("technician"), end("frontdesk"), end("provider"), end("provider")) == (403, 403, 200, 409)
    assert problems(env, h, pid)["H40.1132"]["status"] == "resolved"


def test_a_stage_signed_by_mistake_gives_the_old_one_back(env, h):
    from tests.review_util import sign_confirming
    eid, pid, _, body = new_visit(env["client"], h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: Return 1 year.")
    c = env["client"]
    for code, eye in (("H40.1112", "OD"), ("H25.12", "OS")):
        assert c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": code, "code": code, "eye": eye}).status_code == 201
    codes = [{"code": f"H40.111{s}", "description": f"POAG, right eye, stage {s}", "eye": "OD"} for s in (3, 4)]
    r = sign_confirming(c, h["provider"], eid, {**body, "billing": {**body["billing"], "icd10_codes": [*body["billing"]["icd10_codes"], *codes]}})
    assert r.status_code == 200, r.text
    now = problems(env, h, pid)
    assert {k: p["status"] for k, p in now.items()} == {"H40.1112": "replaced", "H40.1113": "active", "H40.1114": "active", "H25.12": "active"}
    assert pl.confirms([{"code": "H40.1132", "eye": "OU"}], "H40.1110", "OD") and not pl.confirms([{"code": "H40.1112", "eye": "OD"}], "H40.1130", "OU")
    end = lambda code, role: c.post(f"/problems/{now[code]['problem_id']}/end", headers=h[role], json={"outcome": "mistake", "reason": "wrong stage"})
    assert end("H25.12", "technician").status_code == 403                          # the physician signed what the technician had typed
    assert [p["code"] for p in end("H40.1113", "provider").json()["back_on_list"]] == ["H40.1112"]
    assert problems(env, h, pid)["H40.1112"]["status"] == "active"


def test_a_wrong_entry_no_longer_blocks_a_prescription(env, h):
    c, (eid, pid, _, _) = env["client"], new_visit(env["client"], h, "Assessment: cataract OS.")
    p = c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": "Asthma", "code": "J45.909"}).json()
    check = lambda: c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": [{"name": "timolol", "eye": "OU", "sig": "bid"}]}).json()
    assert len(check()) == 1
    assert c.post(f"/problems/{p['problem_id']}/end", headers=h["technician"], json={"outcome": "mistake", "reason": "  "}).status_code == 422
    assert c.post(f"/problems/{p['problem_id']}/end", headers=h["technician"], json={"outcome": "mistake", "reason": "her sister has it"}).status_code == 200
    assert check() == []
    [t] = owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Problem taken off%%'", pid)
    assert t["role"] == "provider" and "her sister has it" in t["detail"]


def test_the_next_visit_shows_what_was_amended(env, h):
    from tests.review_util import sign_confirming
    c, (eid, pid, _, body) = env["client"], new_visit(env["client"], h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: Return 1 year.")
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The cataract is in the right eye."}).status_code in (200, 201)
    nxt = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    [last] = c.get(f"/encounters/{nxt}", headers=h["provider"]).json()["context"]["previous"]
    assert [a["text"] for a in last["amendments"]] == ["The cataract is in the right eye."]
