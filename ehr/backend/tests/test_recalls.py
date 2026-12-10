"""Phase 0.1: signing a visit completes only the recalls the physician names (MASTER_ROADMAP.md C-1).

Before migration 007, /sign closed EVERY due recall of the patient, so a cataract visit silently closed a glaucoma
follow-up. Each test uses its own synthetic patient."""
import datetime as dt
import threading

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from tests.test_integrity import h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

FIELDS = "recall_id, patient_id, due_on, reason, status, fulfilled_by_encounter, done_at, done_by"


def add_recall(env, pid, reason, status="due", days=-1):
    return owner_rows(env, "INSERT INTO recalls (clinic_id, patient_id, due_on, reason, status) SELECT clinic_id, "
                           "patient_id, current_date + %s, %s, %s FROM patients WHERE patient_id = %s RETURNING recall_id",
                      days, reason, status, pid)[0]["recall_id"]


def recalls(env, pid):
    return owner_rows(env, f"SELECT {FIELDS} FROM recalls WHERE patient_id = %s ORDER BY reason", pid)


def provider_id(env):
    return owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"]


def test_only_the_named_recall_is_completed(env, h):
    c = env["client"]
    eid, pid, note, body = new_visit(c, h)
    glaucoma, cataract = add_recall(env, pid, "a POAG OU"), add_recall(env, pid, "b cataract OS", "scheduled", 10)
    before = {r["recall_id"]: r for r in recalls(env, pid)}
    # the visit screen sees both open recalls; nothing is pre-marked for a visit not booked from a recall
    ctx = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["recalls"]
    assert {r["recall_id"] for r in ctx} == {str(glaucoma), str(cataract)}
    assert not any(r["booked_for_this_visit"] for r in ctx)
    r = sign(c, h, eid, {**body, "fulfilled_recalls": [str(cataract), str(cataract)]})   # duplicate id: once
    assert r.status_code == 200, r.text
    assert r.json()["recalls_fulfilled"] == [str(cataract)]
    after = {x["recall_id"]: x for x in recalls(env, pid) if x["recall_id"] in before}
    assert after[glaucoma] == before[glaucoma]                                  # unrelated recall: untouched, still due
    done = after[cataract]
    assert done["status"] == "done" and str(done["fulfilled_by_encounter"]) == eid
    assert done["done_by"] == provider_id(env) and done["done_at"] is not None
    assert {k: done[k] for k in ("patient_id", "due_on", "reason")} == \
        {k: before[cataract][k] for k in ("patient_id", "due_on", "reason")}  # history kept, nothing rescheduled
    # the visit's own new recall ("return 1 year") is added, due
    new = [x for x in recalls(env, pid) if x["recall_id"] not in before]
    assert len(new) == 1 and new[0]["status"] == "due"
    # the signed note records which recall it fulfilled; the change is in the audit trail under the signer
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]
    assert signed["content"]["recalls_fulfilled"] == [str(cataract)]
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'recalls' AND action = 'UPDATE' "
                           "AND record_id = %s AND user_id = %s", str(cataract), provider_id(env))


def test_signing_without_a_recall_changes_none(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    add_recall(env, pid, "a POAG OU"), add_recall(env, pid, "b wet AMD OD", "scheduled", 5)
    before = recalls(env, pid)
    assert sign(c, h, eid, body).status_code == 200
    assert [x for x in recalls(env, pid) if x["recall_id"] in {b["recall_id"] for b in before}] == before


def test_other_patients_and_clinics_recalls_cannot_be_touched(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    _, other_pid, _, _ = new_visit(c, h)
    theirs = add_recall(env, other_pid, "other patient")
    foreign_pid = owner_rows(env, "SELECT p.patient_id FROM patients p JOIN clinics c USING (clinic_id) "
                                  "WHERE c.name = 'Other Eye Clinic' LIMIT 1")[0]["patient_id"]
    foreign = add_recall(env, foreign_pid, "other clinic")
    mine = add_recall(env, pid, "mine")
    before = owner_rows(env, f"SELECT {FIELDS} FROM recalls WHERE recall_id IN (%s, %s, %s) ORDER BY reason",
                        theirs, foreign, mine)
    for bad in (theirs, foreign, "00000000-0000-0000-0000-000000000000"):
        r = sign(c, h, eid, {**body, "fulfilled_recalls": [str(mine), str(bad)]})
        assert r.status_code == 422 and "not an open recall of this patient" in r.text, r.text
    # nothing of the refused signatures was written: visit still open, no note, no claim, all three recalls unchanged
    assert owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"] != "signed"
    assert not owner_rows(env, "SELECT 1 FROM billing_claims WHERE encounter_id = %s", eid)
    assert owner_rows(env, f"SELECT {FIELDS} FROM recalls WHERE recall_id IN (%s, %s, %s) ORDER BY reason",
                      theirs, foreign, mine) == before
    # the patient's own open recall alone signs normally
    assert sign(c, h, eid, {**body, "fulfilled_recalls": [str(mine)]}).status_code == 200


def test_repeated_and_concurrent_requests_stay_consistent(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    rid = add_recall(env, pid, "POAG OU")
    req = {**body, "fulfilled_recalls": [str(rid)]}
    assert sign(c, h, eid, req).status_code == 200
    first = recalls(env, pid)
    assert sign(c, h, eid, req).status_code == 409                           # same request again: already signed
    eid2, _, _, body2 = new_visit_for(c, h, pid)
    r = sign(c, h, eid2, {**body2, "fulfilled_recalls": [str(rid)]})          # a later visit cannot re-close it
    assert r.status_code == 422
    assert [x for x in recalls(env, pid) if x["recall_id"] in {f["recall_id"] for f in first}] == first
    # two visits of one patient signed at the same moment, both naming the same recall: exactly one completes it
    rid = add_recall(env, pid, "zz race")
    visits = [new_visit_for(c, h, pid) for _ in range(2)]
    out = []

    def go(v):
        with TestClient(main.app) as tc:
            out.append(sign(tc, h, v[0], {**v[3], "fulfilled_recalls": [str(rid)]}).status_code)
    ts = [threading.Thread(target=go, args=(v,)) for v in visits]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert sorted(out) == [200, 422], out
    row = owner_rows(env, "SELECT * FROM recalls WHERE recall_id = %s", rid)[0]
    winner = [v[0] for v in visits if owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s",
                                                    v[0])[0]["status"] == "signed"]
    assert row["status"] == "done" and [str(row["fulfilled_by_encounter"])] == winner


def test_completed_recall_is_final_in_the_database(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    rid = add_recall(env, pid, "POAG OU")
    assert sign(c, h, eid, {**body, "fulfilled_recalls": [str(rid)]}).status_code == 200
    for q in ("UPDATE recalls SET status = 'due' WHERE recall_id = %s",
              "UPDATE recalls SET fulfilled_by_encounter = NULL WHERE recall_id = %s",
              "DELETE FROM recalls WHERE recall_id = %s"):
        with pytest.raises(psycopg.errors.CheckViolation):
            owner_rows(env, q, rid)                                           # not even the owner
    # and a recall cannot be closed without saying by which visit, who and when
    open_ = add_recall(env, pid, "bare close")
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "UPDATE recalls SET status = 'done' WHERE recall_id = %s", open_)


def test_recall_booked_appointment_is_suggested_not_closed(env, h):
    """Front desk books the recall -> appointment remembers it -> check-in -> the visit screen marks it; it is
    completed only when the physician sends it at /sign."""
    c = env["client"]
    _, pid, _, _ = new_visit(c, h)
    rid = add_recall(env, pid, "POAG OU")
    when = (dt.datetime.now() + dt.timedelta(hours=1)).isoformat()
    appt = c.post(f"/recalls/{rid}/schedule", headers=h["frontdesk"], json={"starts_at": when}).json()
    assert appt["recall_id"] == str(rid)
    eid = c.post(f"/appointments/{appt['appointment_id']}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    ctx = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["recalls"]
    assert [(r["recall_id"], r["status"], r["booked_for_this_visit"]) for r in ctx] == [(str(rid), "scheduled", True)]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert sign(c, h, eid, {**body, "fulfilled_recalls": [str(rid)]}).status_code == 200
    row = owner_rows(env, "SELECT status, fulfilled_by_encounter FROM recalls WHERE recall_id = %s", rid)[0]
    assert row["status"] == "done" and str(row["fulfilled_by_encounter"]) == eid


def new_visit_for(c, h, pid):
    """Another visit with one draft for an existing patient."""
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    return eid, pid, note, {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications",
                                                 "follow_up")}
