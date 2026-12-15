"""Physician working drafts (migration 015): save and resume, conflicts, signing interaction, database rules, audit.
Real PostgreSQL, synthetic patients only. Races with real concurrent connections are in test_physician_draft_races."""
import uuid

import psycopg
import pytest

from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

HEDGED = "Lens OS possibly 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year."


def url(eid):
    return f"/encounters/{eid}/physician-draft"


def content(body):
    return {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}


def save(c, h, eid, body, expected=0, src=None, decisions=(), req=None, edit=None, who="provider"):
    cont = content(body)
    if edit:
        cont = {**cont, "findings": {**cont["findings"], **edit}}
    return c.put(url(eid), headers=h[who], json={
        "source_draft_version": src or body["draft_version"], "expected_revision": expected,
        "request_id": req or str(uuid.uuid4()), "content": cont, "review_decisions": list(decisions)})


def rows(env, eid):
    return owner_rows(env, "SELECT * FROM physician_drafts WHERE encounter_id = %s ORDER BY revision", eid)


def test_first_save_resume_and_update(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    g = c.get(url(eid), headers=h["provider"])
    assert g.status_code == 200 and g.json()["working"] is None and g.json()["latest_source_draft_version"] == 1
    assert g.headers["cache-control"] == "private, no-store"
    r = save(c, h, eid, body, edit={"lens_os": "3+ NS", "plan_text": "return 6 months"})
    assert r.status_code == 200, r.text
    w = r.json()["working"]
    assert w["revision"] == 1 and w["source_draft_version"] == 1 and w["content"]["findings"]["lens_os"] == "3+ NS"
    assert r.json()["replayed"] is False
    # resume: the same state comes back, with server-stamped author and time
    again = c.get(url(eid), headers=h["provider"]).json()
    assert again["working"] == w and again["stale_source"] is False
    # partial correction: only what changed differs; history keeps both revisions, the AI draft is untouched
    r2 = save(c, h, eid, body, expected=1, edit={"lens_os": "4+ NS"})
    assert r2.status_code == 200 and r2.json()["working"]["revision"] == 2
    rs = rows(env, eid)
    assert [x["revision"] for x in rs] == [1, 2] and rs[0]["content"]["findings"]["lens_os"] == "3+ NS"
    ai = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'ai_draft'", eid)[0]["content"]
    assert ai["findings"]["lens_os"] == "2+ NS"


def test_saving_creates_nothing_clinical(env, h):
    """A working draft is not a note: no finding, signed note, claim, medication, order, task or status change."""
    c = env["client"]
    eid, pid, _, body = new_visit(c, h)
    body["medications"] = [{"name": "prednisolone", "eye": "OS", "sig": "1 drop qid"}]
    body["orders"] = [{"kind": "test", "title": "OCT macula", "eye": "OU"}]

    def snap():
        q = ("SELECT (SELECT count(*) FROM clinical_findings WHERE encounter_id = %(e)s), (SELECT count(*) FROM notes "
             "WHERE encounter_id = %(e)s), (SELECT count(*) FROM billing_claims WHERE encounter_id = %(e)s), "
             "(SELECT count(*) FROM medications WHERE patient_id = %(p)s), (SELECT count(*) FROM tasks WHERE "
             "encounter_id = %(e)s), (SELECT status FROM encounters WHERE encounter_id = %(e)s)")
        with psycopg.connect(env["owner"]) as conn:
            return conn.execute(q, {"e": eid, "p": pid}).fetchone()
    before = snap()
    assert save(c, h, eid, body).status_code == 200
    assert snap() == before


def test_missing_technician_data_stays_missing(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)                       # no technician values
    assert owner_rows(env, "SELECT * FROM clinical_findings WHERE encounter_id = %s", eid) == []
    assert save(c, h, eid, body).status_code == 200
    assert owner_rows(env, "SELECT * FROM clinical_findings WHERE encounter_id = %s", eid) == []
    got = c.get(url(eid), headers=h["provider"]).json()["working"]["content"]["findings"]
    assert not any(k.startswith(("iop", "va_")) for k in got)       # the draft never invents a measurement
    eid2, _, _, body2 = new_visit(c, h, tech={"iop_od": 14})
    assert save(c, h, eid2, body2).status_code == 200
    f = owner_rows(env, "SELECT iop_od, iop_os FROM clinical_findings WHERE encounter_id = %s", eid2)[0]
    assert f == {"iop_od": 14, "iop_os": None}


def test_review_decisions_are_checked_and_reopen_when_the_value_changes(env, h):
    c = env["client"]
    eid, _, note, body = new_visit(c, h, text=HEDGED)
    item = next(i for i in note["review"] if i["kind"] == "uncertain")
    iid, field = f"uncertain:{item['field']}", item["field"]
    first = save(c, h, eid, body)
    assert first.status_code == 200 and [i["field"] for i in first.json()["review"]["open_items"]] == [field]
    fp = next(i["fingerprint"] for i in first.json()["review"]["items"] if i["item_id"] == iid)
    dec = {"item_id": iid, "decision": "confirm", "fingerprint": fp}
    # confirming the value they saw resolves it, decided by the server
    r = save(c, h, eid, body, expected=1, decisions=[dec])
    assert r.status_code == 200 and r.json()["review"]["open_items"] == []
    assert r.json()["review"]["decisions"][0]["status"] == "resolved"
    assert c.get(url(eid), headers=h["provider"]).json()["review"]["open_items"] == []
    # a decision about an item that does not exist, or a 'remove' of a field still filled, is refused; nothing saved
    for bad in ({**dec, "item_id": "uncertain:lens_od"}, {**dec, "decision": "remove"}):
        x = save(c, h, eid, body, expected=2, decisions=[bad])
        assert x.status_code == 422 and x.json()["detail"]["code"] == "invalid_review_decisions"
    assert len(rows(env, eid)) == 2
    # the value changes but the decision was about the old value: it is reopened, the item is open again
    ed = save(c, h, eid, body, expected=2, edit={field: "4+ NS"}, decisions=[dec])
    assert ed.status_code == 200
    assert ed.json()["review"]["decisions"][0]["status"] == "reopened" and ed.json()["review"]["open_items"]
    # deciding again about the NEW value resolves it
    fp2 = next(i["fingerprint"] for i in ed.json()["review"]["items"] if i["item_id"] == iid)
    assert fp2 != fp
    ok = save(c, h, eid, body, expected=3, edit={field: "4+ NS"}, decisions=[{**dec, "decision": "correct", "fingerprint": fp2}])
    assert ok.json()["review"]["open_items"] == [] and ok.json()["review"]["decisions"][0]["status"] == "resolved"
    # removing the finding: 'remove' is valid once the field is empty
    probe = save(c, h, eid, body, expected=4, edit={field: None})
    fp3 = next((i["fingerprint"] for i in probe.json()["review"]["items"] if i["item_id"] == iid), None)
    assert fp3 is None and probe.json()["review"]["open_items"] == []      # removed: nothing about it can be wrong
    rm = save(c, h, eid, body, expected=5, edit={field: None},
              decisions=[{"item_id": iid, "decision": "remove", "fingerprint": _fp_none()}])
    assert rm.status_code == 200 and rm.json()["review"]["decisions"][0]["status"] == "resolved"


def _fp_none():
    from app.physician_drafts import _fingerprint
    return _fingerprint({"x": None}, "uncertain:x")


def test_stale_revision_changed_source_and_unknown_fields(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    assert save(c, h, eid, body).status_code == 200
    # a second window still on revision 0
    r = save(c, h, eid, body, expected=0, edit={"lens_os": "other"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict"
    assert r.json()["detail"]["current_revision"] == 1 and r.json()["detail"]["working"]["revision"] == 1
    assert len(rows(env, eid)) == 1                                   # nothing merged, nothing stored
    # a newer AI draft: saves against the old one are refused, GET says the working draft is stale
    c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Lens OS 3+ NS."})
    r = save(c, h, eid, body, expected=1)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "source_draft_changed"
    assert r.json()["detail"]["latest_source_draft_version"] == 2
    g = c.get(url(eid), headers=h["provider"]).json()
    assert g["stale_source"] is True and g["working"]["revision"] == 1
    fresh = save(c, h, eid, body, expected=1, src=2)                  # starting from the new draft: next revision
    assert fresh.status_code == 200 and fresh.json()["working"]["source_draft_version"] == 2
    # invalid content: unknown fields are refused (nothing is silently dropped)
    bad = c.put(url(eid), headers=h["provider"], json={"source_draft_version": 2, "expected_revision": 2,
                "request_id": str(uuid.uuid4()), "content": {**content(body), "claim_status": "paid"}})
    assert bad.status_code == 422 and len(rows(env, eid)) == 2


def test_no_ai_draft_missing_encounter_and_other_roles(env, h):
    c = env["client"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={
        "first_name": "Test", "last_name": "Synth" + uuid.uuid4().hex[:6], "dob": "1960-01-01",
        "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}).json()
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    _, _, _, body = new_visit(c, h)
    r = save(c, h, eid, {**body, "draft_version": 1})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "no_ai_draft"
    assert save(c, h, str(uuid.uuid4()), body).status_code == 404
    assert c.get(url(uuid.uuid4()), headers=h["provider"]).status_code == 404
    for who in ("technician", "frontdesk", "biller", "admin"):
        assert save(c, h, eid, body, who=who).status_code == 403
        assert c.get(url(eid), headers=h[who]).status_code == 403


def test_only_the_encounters_provider_and_own_clinic(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    assert save(c, h, eid, body).status_code == 200
    other = login(c, "provider@other.example")
    assert c.get(url(eid), headers=other).status_code == 404                  # another clinic: same as not existing
    assert c.put(url(eid), headers=other, json={}).status_code in (404, 422)
    admin = owner_rows(env, "SELECT user_id FROM users WHERE email = 'admin@demo.example'")[0]["user_id"]
    owner_rows(env, "UPDATE encounters SET provider_id = %s WHERE encounter_id = %s RETURNING 1", admin, eid)
    assert c.get(url(eid), headers=h["provider"]).status_code == 403          # not their visit any more
    assert save(c, h, eid, body, expected=1).status_code == 403


def test_retry_after_a_lost_answer_stores_one_revision(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    req = str(uuid.uuid4())
    a = save(c, h, eid, body, req=req, edit={"lens_os": "3+ NS"})
    b = save(c, h, eid, body, req=req, edit={"lens_os": "3+ NS"})            # the browser never saw a's answer
    assert a.status_code == b.status_code == 200 and b.json()["replayed"] is True
    assert b.json()["working"] == a.json()["working"] and len(rows(env, eid)) == 1
    nxt = save(c, h, eid, body, expected=1)
    assert nxt.status_code == 200
    again = save(c, h, eid, body, req=req, edit={"lens_os": "3+ NS"})        # an old retry arriving late: still the same
    assert again.json()["replayed"] is True and len(rows(env, eid)) == 2
    reuse = save(c, h, eid, body, req=req, edit={"lens_os": "different"})    # same id, other content: refused
    assert reuse.status_code == 409 and reuse.json()["detail"]["code"] == "request_id_reused"


# ---------- signing ----------

def test_signing_needs_the_saved_revision_and_records_it(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    assert save(c, h, eid, body, edit={"lens_os": "3+ NS"}).status_code == 200
    assert save(c, h, eid, body, expected=1, edit={"lens_os": "4+ NS"}).status_code == 200
    for bad in ({}, {"working_revision": 1}):                                 # legacy client, or an old window
        r = sign(c, h, eid, {**body, **bad})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "working_revision_stale", r.text
    assert owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"] != "signed"
    ok = sign(c, h, eid, {**body, "findings": {**body["findings"], "lens_os": "4+ NS"}, "working_revision": 2})
    assert ok.status_code == 200, ok.text
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert signed["working_revision"] == 2 and signed["working_matches_signed"] is True and signed["draft_version"] == 1
    # after the signature the working draft is frozen, through the API and in the database
    late = save(c, h, eid, body, expected=2)
    assert late.status_code == 409 and late.json()["detail"]["code"] == "already_signed"
    assert len(rows(env, eid)) == 2
    assert c.get(url(eid), headers=h["provider"]).json()["encounter_status"] == "signed"
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, "
                        "source_draft_version, content, request_id, created_by) SELECT clinic_id, encounter_id, "
                        "patient_id, provider_id, 3, 1, '{}', gen_random_uuid(), provider_id FROM encounters "
                        "WHERE encounter_id = %s", eid)


def test_without_a_working_draft_or_with_an_older_source_signing_is_unchanged(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    assert sign(c, h, eid, body).status_code == 200                           # legacy flow, no draft saved
    eid2, _, _, body2 = new_visit(c, h)
    assert save(c, h, eid2, body2).status_code == 200
    n = c.post(f"/encounters/{eid2}/process", headers=h["provider"], json={"transcript": "Lens OS 3+ NS. Cornea OD clear. "
               "Assessment: cataract OS. Plan: return 1 year."}).json()
    new_body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    r = sign(c, h, eid2, new_body)       # the saved edits belong to AI draft 1; draft 2 is what is signed
    assert r.status_code == 200, r.text
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid2)[0]["content"]
    assert signed["working_revision"] is None and signed["draft_version"] == 2


# ---------- database rules, grants, audit ----------

def test_the_database_enforces_the_invariants(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    other_eid, other_pid, _, _ = new_visit(c, h)
    assert save(c, h, eid, body).status_code == 200
    ins = ("INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, source_draft_version, "
           "content, request_id, created_by) SELECT e.clinic_id, e.encounter_id, {pid}, e.provider_id, {rev}, {src}, '{{}}', "
           "gen_random_uuid(), e.provider_id FROM encounters e WHERE e.encounter_id = %s")
    own = owner_rows(env, "SELECT patient_id FROM encounters WHERE encounter_id = %s", eid)[0]["patient_id"]
    cases = {"another patient's identity": ins.format(pid=f"'{other_pid}'", rev=2, src=1),
             "revision gap": ins.format(pid="e.patient_id", rev=5, src=1),
             "duplicate revision": ins.format(pid="e.patient_id", rev=1, src=1),
             "unknown source draft": ins.format(pid="e.patient_id", rev=2, src=9)}
    for name, q in cases.items():
        with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.ForeignKeyViolation,
                            psycopg.errors.UniqueViolation)):
            owner_rows(env, q, eid)
    # revisions are history, even for the owner
    for q in ("UPDATE physician_drafts SET content = '{}' WHERE encounter_id = %s",
              "DELETE FROM physician_drafts WHERE encounter_id = %s"):
        with pytest.raises(psycopg.errors.CheckViolation):
            owner_rows(env, q, eid)
    assert len(rows(env, eid)) == 1 and own


def test_the_api_role_has_no_update_delete_and_sees_only_its_clinic(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    assert save(c, h, eid, body).status_code == 200
    app_url = env["owner"].replace("postgres:postgres", "ehr_app:ehr_app_dev")
    with psycopg.connect(app_url) as conn:
        assert conn.execute("SELECT count(*) FROM physician_drafts").fetchone() == (0,)       # no clinic set: RLS hides all
        for q in ("UPDATE physician_drafts SET content = '{}'", "DELETE FROM physician_drafts"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(q)
            conn.rollback()


def test_saves_reads_and_rejections_are_audited(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    assert save(c, h, eid, body).status_code == 200
    c.get(url(eid), headers=h["provider"])
    assert save(c, h, eid, body, expected=0).status_code == 409
    did = rows(env, eid)[0]["draft_id"]
    acts = {r["action"] for r in owner_rows(env, "SELECT action FROM audit_logs WHERE table_name = 'physician_drafts' "
                                                 "AND record_id = %s", str(did))}
    assert {"CREATE", "READ"} <= acts
    failed = owner_rows(env, "SELECT detail FROM audit_logs WHERE action = 'FAILED' AND detail->'path_params'->>'encounter_id' "
                             "= %s", eid)
    assert any(f["detail"]["status"] == 409 for f in failed)
    assert "lens" not in str(failed).lower()        # ids and status only, never clinical content
