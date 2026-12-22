"""PR 72 review, round 3: a read is saved only against the exact image set the physician reviewed (image_revision),
studies left with no images get an explicit, audited resolution, and an unchanged conclusion may be recorded again
for a new image set. Real PostgreSQL; synthetic files and patients only. Written first: these failed on 88e23a4."""
import time
import threading

import psycopg

from tests.test_imaging import ada, dcm, h, owner, png, store, study, up  # noqa: F401
from tests.test_imaging_review2 import sign_api
from tests.test_imaging_safety import Tx, blocked, new_upload, visit
from tests.test_phase1 import env, pytestmark  # noqa: F401


def get(c, h, sid):
    return c.get(f"/imaging/{sid}", headers=h["provider"]).json()


def save(c, h, sid, text, rev, role="provider"):
    return c.put(f"/imaging/{sid}", headers=h[role], json={"interpretation": text, "image_revision": rev})


def resolve(c, h, sid, reason, rev, role="provider"):
    return c.post(f"/imaging/{sid}/resolve-no-images", headers=h[role], json={"reason": reason, "image_revision": rev})


def stored(c, h, sid, seed):
    return up(c, h, sid, png(seed), "image/png", eye="OD").json()["instances"]


def one_image_study(c, h, ada, seed, **kw):
    sid = study(c, h, ada, **kw)["study_id"]
    iid = stored(c, h, sid, seed)[0]["instance_id"]
    return sid, iid


# ---------- 1. snapshot consistency ----------

def test_revision_is_required_and_counts_image_changes(env, h, ada):
    c = env["client"]
    sid, iid = one_image_study(c, h, ada, 501)
    r0 = get(c, h, sid)["image_revision"]
    assert c.put(f"/imaging/{sid}", headers=h["provider"], json={"interpretation": "x"}).status_code == 422
    stored(c, h, sid, 502)
    assert get(c, h, sid)["image_revision"] == r0 + 1


def stale(c, h, sid, rev, what):
    r = save(c, h, sid, "Disc pale OD; typed before the change", rev)
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "images_changed" and d["reviewed_revision"] == rev and d["current_revision"] > rev
    assert any(what in ch["change"] for ch in d["changes"]), d
    assert "not saved" in d["message"]
    return d


def test_upload_during_interpretation(env, h, ada):
    c = env["client"]
    sid, _ = one_image_study(c, h, ada, 511)
    seen = get(c, h, sid)["image_revision"]             # the physician opens the study
    stored(c, h, sid, 512)                              # someone else adds an image
    d = stale(c, h, sid, seen, "added")
    s = get(c, h, sid)
    assert s["interpretation"] is None and s["reads"] == []          # nothing recorded against unseen images
    assert save(c, h, sid, "Disc pale OD", d["current_revision"]).status_code == 200
    assert len(get(c, h, sid)["reads"][0]["instance_ids"]) == 2


def test_an_image_filed_outside_a_visit_is_listed_until_it_is_read(env, h, ada):
    c = env["client"]
    listed = lambda sid: sid in {s["study_id"] for s in c.get("/imaging/unread", headers=h["provider"]).json()}
    empty = study(c, h, ada)["study_id"]
    assert not listed(empty)                                    # no image: nothing to read
    gone, iid = one_image_study(c, h, ada, 514)
    c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "wrong eye"})
    assert not listed(gone)                                     # its only image was removed before any read
    sid, _ = one_image_study(c, h, ada, 515)
    assert listed(sid)
    assert save(c, h, sid, "Macula flat", get(c, h, sid)["image_revision"]).status_code == 200
    assert not listed(sid)
    stored(c, h, sid, 516)                                      # the read no longer covers the images
    assert listed(sid)
    for i in get(c, h, sid)["instances"]:                       # still a physician's to close, with no image left
        c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"], json={"reason": "wrong eye"})
    assert listed(sid)
    assert resolve(c, h, sid, "all images were of the other eye", get(c, h, sid)["image_revision"]).status_code == 200
    assert not listed(sid)


def test_a_visits_own_images_are_not_on_the_list(env, h, ada):
    c = env["client"]
    eid, _, _ = visit(env, c, h, ada)
    sid, _ = one_image_study(c, h, ada, 517, encounter_id=eid)
    listed = lambda: {s["study_id"]: s for s in c.get("/imaging/unread", headers=h["provider"]).json()}.get(sid)
    assert listed() is None
    # signed without a read: no visit brings it up any more, so the list does, until its one late read
    assert sign_api(c, h, eid).status_code == 200
    assert listed()["signed_visit"]
    note = owner(env, "SELECT count(*), max(version) FROM notes WHERE encounter_id = %s", (eid,))
    rev = get(c, h, sid)["image_revision"]
    assert save(c, h, sid, "Drusen OD", rev, role="technician").status_code == 403
    assert resolve(c, h, sid, "no images remain", rev).status_code == 409
    assert up(c, h, sid, png(518), "image/png", eye="OD").status_code == 409          # the images themselves stay as signed
    assert save(c, h, sid, "Drusen OD", rev).status_code == 200
    assert listed() is None
    s = get(c, h, sid)
    assert s["read_status"] == "current" and len(s["reads"]) == 1 and s["reads"][0]["reviewed_by_name"] and s["read_after_signing"]
    assert save(c, h, sid, "Something else", rev).status_code == 409                  # final
    assert owner(env, "SELECT count(*), max(version) FROM notes WHERE encounter_id = %s", (eid,)) == note


def test_a_late_read_changes_nothing_else_of_a_signed_visit(env, h, ada):
    """The database allows exactly the read, whatever the API does."""
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, _ = one_image_study(c, h, ada, 519, encounter_id=eid)
    device = study(c, h, ada, encounter_id=eid)["study_id"]                           # ordered, no image ever stored
    assert sign_api(c, h, eid).status_code == 200
    assert save(c, h, device, "Read at the device", 0).status_code == 409
    read = "interpretation = 'x', read_revision = image_revision, reviewed_at = now(), reviewed_by = current_app_user()"
    for bad in ("description = 'x'", f"{read}, description = 'x'", f"{read}, encounter_id = NULL", "read_revision = image_revision",
                f"{read}, provenance = '{{}}'"):
        t = Tx(clinic, prov).run((f"UPDATE imaging_studies SET {bad} WHERE study_id = %s", (sid,))).finish()
        assert isinstance(t.error, psycopg.errors.CheckViolation), bad
    t = Tx(clinic, prov).run((f"UPDATE imaging_studies SET {read} WHERE study_id = %s", (device,))).finish()
    assert isinstance(t.error, psycopg.errors.CheckViolation)
    t = Tx(clinic, prov).run((f"UPDATE imaging_studies SET {read} WHERE study_id = %s", (sid,))).finish()
    assert t.error is None


def test_replacement_during_interpretation(env, h, ada):
    c = env["client"]
    sid, old = one_image_study(c, h, ada, 521)
    seen = get(c, h, sid)["image_revision"]
    assert up(c, h, sid, png(522), "image/png", eye="OD", replaces=old).status_code == 201
    stale(c, h, sid, seen, "replaced")


def test_removal_during_interpretation(env, h, ada):
    c = env["client"]
    sid, a = one_image_study(c, h, ada, 531)
    stored(c, h, sid, 532)
    seen = get(c, h, sid)["image_revision"]
    assert c.post(f"/imaging/instances/{a}/remove", headers=h["provider"], json={"reason": "wrong eye"}
                  ).status_code == 200
    stale(c, h, sid, seen, "removed")


def test_image_change_racing_a_save(env, h, ada):
    """The image change commits while the save waits on the study row: the save sees the new revision and is refused."""
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, _ = one_image_study(c, h, ada, 541, encounter_id=eid)
    iid, step = new_upload(clinic, prov, sid)
    Tx(clinic, prov).run(step).finish()                                    # an upload in progress
    seen = get(c, h, sid)["image_revision"]
    fin = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'stored' WHERE instance_id = %s", (iid,)),
                               hold=True)
    assert fin.done.wait(10) and fin.error is None
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", save(c, h, sid, "Normal", seen)))
    t.start()
    t.join(0.8)
    assert t.is_alive()                                                    # the save waits for the change
    fin.finish(); t.join(30)
    assert out["r"].status_code == 409 and out["r"].json()["detail"]["code"] == "images_changed"
    assert get(c, h, sid)["read_status"] == "none"


def test_concurrent_saves(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, _ = one_image_study(c, h, ada, 551, encounter_id=eid)
    rev = get(c, h, sid)["image_revision"]
    write = ("UPDATE imaging_studies SET interpretation = %s, reviewed_by = %s, reviewed_at = now(), "
             "read_revision = image_revision WHERE study_id = %s AND image_revision = %s")
    a = Tx(clinic, prov).run((write, ("first", prov, sid, rev)), hold=True)
    assert a.done.wait(10) and a.error is None
    b = Tx(clinic, prov).run((write, ("second", prov, sid, rev)))
    assert blocked(b)
    a.finish(); b.t.join(30)
    assert isinstance(b.error, psycopg.errors.CheckViolation)               # the second review of one revision
    s = get(c, h, sid)
    assert s["interpretation"] == "first" and len(s["reads"]) == 1
    r = save(c, h, sid, "third", rev)                                        # and through the API
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_read"


# ---------- 2. a study with no images left ----------

def test_last_image_removed_needs_an_authorized_resolution(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 561, encounter_id=eid)
    assert save(c, h, sid, "Normal fundus", get(c, h, sid)["image_revision"]).status_code == 200
    rev = get(c, h, sid)["image_revision"]
    assert resolve(c, h, sid, "no images remain", rev).status_code == 409    # images remain: no resolution
    assert c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "wrong patient"}
                  ).status_code == 200
    s = get(c, h, sid)
    assert s["read_status"] == "outdated" and s["status"] == "removed"
    assert save(c, h, sid, "Normal fundus", s["image_revision"]).status_code == 409   # nothing to read
    assert sign_api(c, h, eid).status_code == 409                                     # still blocks signing
    assert resolve(c, h, sid, "image filed to wrong patient", s["image_revision"], role="technician").status_code == 403
    assert resolve(c, h, sid, "x", s["image_revision"]).status_code == 422             # a reason is required
    assert resolve(c, h, sid, "image filed to wrong patient", s["image_revision"] - 1).status_code == 409
    r = resolve(c, h, sid, "image filed to wrong patient; no image of this study remains", s["image_revision"])
    assert r.status_code == 200, r.text
    s = get(c, h, sid)
    assert s["read_status"] == "resolved_no_images" and s["interpretation"] is None    # no read made up
    kinds = [(x["kind"], x["interpretation"], x["reason"]) for x in s["reads"]]
    assert kinds == [("read", "Normal fundus", None),
                     ("no_images", None, "image filed to wrong patient; no image of this study remains")]
    gone = next(i for i in s["instances"] if i["instance_id"] == iid)
    assert gone["removed_reason"] == "wrong patient"                                   # removal reason kept
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE table_name = 'imaging_reads' AND action = 'CREATE' "
                      "AND record_id IN (SELECT read_id::text FROM imaging_reads WHERE study_id = %s)", (sid,))[0][0] == 2
    assert sign_api(c, h, eid).status_code == 200                                      # explicit, not bypassed


def test_resolution_cannot_be_forged_in_the_database(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 571, encounter_id=eid)
    assert save(c, h, sid, "Normal", get(c, h, sid)["image_revision"]).status_code == 200
    # images still there: clearing the read with a "resolution" is refused by the database itself
    t = Tx(clinic, prov).run(("UPDATE imaging_studies SET interpretation = NULL, no_images_reason = 'gone', "
                              "reviewed_by = %s, reviewed_at = now(), read_revision = image_revision + 0 "
                              "WHERE study_id = %s", (prov, sid))).finish()
    assert isinstance(t.error, psycopg.errors.CheckViolation)
    # the API role cannot write review history or image revisions directly
    for sql, args in (("INSERT INTO imaging_reads (clinic_id, study_id, interpretation, image_revision) VALUES "
                       "(current_clinic(), %s, 'forged', 0)", (sid,)),
                      ("UPDATE imaging_studies SET image_revision = image_revision + 5 WHERE study_id = %s", (sid,))):
        assert isinstance(Tx(clinic, prov).run((sql, args)).finish().error,
                          (psycopg.errors.InsufficientPrivilege, psycopg.errors.CheckViolation))


# ---------- 3. the same conclusion for a new image set ----------

def test_identical_text_after_a_genuine_review(env, h, ada):
    c = env["client"]
    sid, _ = one_image_study(c, h, ada, 581)
    r1 = get(c, h, sid)["image_revision"]
    assert save(c, h, sid, "No diabetic retinopathy", r1).status_code == 200
    assert save(c, h, sid, "No diabetic retinopathy", r1).status_code == 409          # same revision: already read
    stored(c, h, sid, 582)
    s = get(c, h, sid)
    assert s["read_status"] == "outdated"
    r = save(c, h, sid, "No diabetic retinopathy", s["image_revision"])               # same words, new review
    assert r.status_code == 200, r.text
    s = get(c, h, sid)
    assert s["read_status"] == "current" and s["read_revision"] == s["image_revision"]
    reads = s["reads"]
    assert [x["interpretation"] for x in reads] == ["No diabetic retinopathy"] * 2
    assert reads[0]["image_revision"] < reads[1]["image_revision"] and reads[0]["read_id"] != reads[1]["read_id"]
    assert len(reads[1]["instance_ids"]) == 2 and reads[1]["reviewed_at"] >= reads[0]["reviewed_at"]


# ---------- signed visits stay as they were ----------

def test_signed_visit_reads_are_immutable(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 591, encounter_id=eid)
    assert save(c, h, sid, "Normal", get(c, h, sid)["image_revision"]).status_code == 200
    assert sign_api(c, h, eid).status_code == 200
    rev = get(c, h, sid)["image_revision"]
    assert save(c, h, sid, "Normal", rev).status_code == 409
    assert resolve(c, h, sid, "no images remain", rev).status_code == 409
    t = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'deleted', removed_reason = 'wrong eye', removed_by = %s, "
                              "removed_at = now() WHERE instance_id = %s", (prov, iid))).finish()
    assert isinstance(t.error, psycopg.errors.CheckViolation)                         # never deleted, only withdrawn (below)
    t = Tx(clinic, prov).run(("UPDATE imaging_studies SET reviewed_at = now(), read_revision = image_revision "
                              "WHERE study_id = %s", (sid,))).finish()
    assert isinstance(t.error, psycopg.errors.CheckViolation)
    s = get(c, h, sid)
    assert s["read_status"] == "current" and len(s["reads"]) == 1


# ---------- an image filed in error, found after signing ----------

def withdraw(c, h, iid, role="provider", reason="wrong patient"):
    return c.post(f"/imaging/instances/{iid}/remove", headers=h[role], json={"reason": reason})


TASK = "Image withdrawn from a signed visit: check the note"


def test_a_misfiled_image_of_a_signed_visit_can_be_withdrawn(env, h, ada, store):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 601, encounter_id=eid)
    assert save(c, h, sid, "Large macular scar", get(c, h, sid)["image_revision"]).status_code == 200
    assert sign_api(c, h, eid).status_code == 200
    link = c.post(f"/imaging/instances/{iid}/links", headers=h["provider"]).json()["view_url"]
    assert c.get(link).status_code == 200
    signed = owner(env, "SELECT count(*), max(version) FROM notes WHERE encounter_id = %s", (eid,))
    assert withdraw(c, h, iid, "technician").status_code == 403 and withdraw(c, h, iid, "admin").status_code == 403
    assert withdraw(c, h, iid, reason="  ").status_code == 422
    r = withdraw(c, h, iid)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn" and r.json()["file_deletion"] is None, r.text
    # nobody can open it, not even through a link given out before
    assert c.get(link).status_code == 404
    assert c.post(f"/imaging/instances/{iid}/links", headers=h["provider"]).status_code == 409
    s = get(c, h, sid)
    i = s["instances"][0]
    assert (s["status"], s["read_status"], s["read"]) == ("removed", "outdated", False) and len(s["reads"]) == 1
    assert i["status"] == "withdrawn" and i["removed_reason"] == "wrong patient" and i["removed_by"] and i["removed_at"]
    listed = lambda: sid in [x["study_id"] for x in c.get("/imaging/unread", headers=h["provider"]).json()]
    assert listed()
    # what was signed did not change, and the file is still there
    assert owner(env, "SELECT count(*), max(version) FROM notes WHERE encounter_id = %s", (eid,)) == signed
    assert owner(env, "SELECT count(*) FROM imaging_object_cleanup WHERE instance_id = %s", (iid,))[0][0] == 0
    from app import storage
    assert storage.backend().get(owner(env, "SELECT object_key FROM imaging_instances WHERE instance_id = %s", (iid,))[0][0])
    # one task for the physicians, and the withdrawal is final
    tasks = owner(env, "SELECT role, status, detail FROM tasks WHERE encounter_id = %s AND title = %s", (eid, TASK))
    assert len(tasks) == 1 and tasks[0][:2] == ("provider", "open") and "wrong patient" in tasks[0][2]
    assert withdraw(c, h, iid).status_code == 409
    for bad in ("status = 'stored', removed_reason = NULL, removed_by = NULL, removed_at = NULL", "removed_reason = 'other'", "removed_at = now()"):
        t = Tx(clinic, prov).run((f"UPDATE imaging_instances SET {bad} WHERE instance_id = %s", (iid,))).finish()
        assert isinstance(t.error, psycopg.errors.CheckViolation), bad
    # nothing is left to read: the study is closed without a read, once; the earlier read stays in the history
    assert save(c, h, sid, "Normal", s["image_revision"]).status_code == 409
    assert resolve(c, h, sid, "only image was another patient's", s["image_revision"]).status_code == 200 and not listed()
    s = get(c, h, sid)
    assert s["read_status"] == "resolved_no_images" and [r["interpretation"] for r in s["reads"]] == ["Large macular scar", None]
    assert resolve(c, h, sid, "once more, please", s["image_revision"]).status_code == 409
    assert owner(env, "SELECT count(*), max(version) FROM notes WHERE encounter_id = %s", (eid,)) == signed


def test_the_images_left_after_a_withdrawal_are_read_again(env, h, ada):
    """One read covered the right image and another patient's: the read no longer stands, and the right image gets a new one."""
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, wrong = one_image_study(c, h, ada, 605, encounter_id=eid)
    stored(c, h, sid, 606)
    assert save(c, h, sid, "Scar OD, drusen OD", get(c, h, sid)["image_revision"]).status_code == 200
    assert sign_api(c, h, eid).status_code == 200
    # the API role cannot mark a signed visit's read out of date by itself, only a withdrawal does
    t = Tx(clinic, prov).run(("UPDATE imaging_studies SET read_outdated_at = now(), read_outdated_reason = 'x' WHERE study_id = %s", (sid,))).finish()
    assert isinstance(t.error, psycopg.errors.CheckViolation)
    assert withdraw(c, h, wrong).status_code == 200
    s = get(c, h, sid)
    assert (s["status"], s["read_status"]) == ("available", "outdated")
    assert sid in [x["study_id"] for x in c.get("/imaging/unread", headers=h["provider"]).json()]
    assert save(c, h, sid, "Drusen OD", s["image_revision"]).status_code == 200
    s = get(c, h, sid)
    assert s["read_status"] == "current" and s["interpretation"] == "Drusen OD" and s["read_after_signing"]
    assert [r["interpretation"] for r in s["reads"]] == ["Scar OD, drusen OD", "Drusen OD"]
    assert save(c, h, sid, "Changed my mind", s["image_revision"]).status_code == 409


def test_withdrawing_before_the_late_read(env, h, ada):
    """Two images, nobody read them before signing: the wrong one is withdrawn, the late read covers only the other."""
    c = env["client"]
    eid, _, _ = visit(env, c, h, ada)
    sid, wrong = one_image_study(c, h, ada, 611, encounter_id=eid)
    right = [i["instance_id"] for i in stored(c, h, sid, 612) if i["instance_id"] != wrong][0]
    assert sign_api(c, h, eid).status_code == 200
    listed = lambda: sid in [s["study_id"] for s in c.get("/imaging/unread", headers=h["provider"]).json()]
    seen = get(c, h, sid)["image_revision"]                 # a viewer opened before the withdrawal
    assert withdraw(c, h, wrong).status_code == 200 and listed()
    stale(c, h, sid, seen, "removed")
    assert save(c, h, sid, "Drusen OD", seen + 1).status_code == 200 and not listed()
    s = get(c, h, sid)
    assert s["read_status"] == "current" and s["reads"][0]["instance_ids"] == [right]
    # the read stood on the right image only; withdrawing that one too marks the read
    assert withdraw(c, h, right).status_code == 200 and get(c, h, sid)["read_status"] == "outdated"
    assert owner(env, "SELECT count(*) FROM tasks WHERE encounter_id = %s AND title = %s", (eid, TASK))[0][0] == 1   # one per visit
    detail = owner(env, "SELECT detail FROM tasks WHERE encounter_id = %s AND title = %s", (eid, TASK))[0][0]
    assert detail.count("fundus photo OD withdrawn: wrong patient") == 2                # naming each withdrawal
    # every image withdrawn and none read: nothing left to read, so not on the list
    eid2, _, _ = visit(env, c, h, ada)
    sid2, only = one_image_study(c, h, ada, 613, encounter_id=eid2)
    assert sign_api(c, h, eid2).status_code == 200 and withdraw(c, h, only).status_code == 200
    assert sid2 not in [s["study_id"] for s in c.get("/imaging/unread", headers=h["provider"]).json()]


def test_a_replaced_image_of_a_signed_visit_can_be_withdrawn_too(env, h, ada):
    """The wrong patient's picture was replaced before signing, but the replaced one can still be opened."""
    c = env["client"]
    eid, _, _ = visit(env, c, h, ada)
    sid, old = one_image_study(c, h, ada, 621, encounter_id=eid)
    assert up(c, h, sid, png(622), "image/png", eye="OD", replaces=old).status_code == 201
    assert save(c, h, sid, "Drusen OD", get(c, h, sid)["image_revision"]).status_code == 200
    assert sign_api(c, h, eid).status_code == 200
    assert withdraw(c, h, old).status_code == 200
    assert c.post(f"/imaging/instances/{old}/links", headers=h["provider"]).status_code == 409
    assert get(c, h, sid)["read_status"] == "current"      # the read was made on the replacement
    assert owner(env, "SELECT count(*) FROM tasks WHERE encounter_id = %s AND title = %s", (eid, TASK))[0][0] == 1


def test_withdrawing_is_only_for_signed_visits(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 631, encounter_id=eid)
    sql = ("UPDATE imaging_instances SET status = 'withdrawn', removed_reason = 'wrong eye', removed_by = %s, removed_at = now() "
           "WHERE instance_id = %s", (prov, iid))
    assert isinstance(Tx(clinic, prov).run(sql).finish().error, psycopg.errors.CheckViolation)
    assert withdraw(c, h, iid).json()["status"] == "deleted"          # an open visit: removed as before
    # nothing but the image trigger moves a signed study's image revision
    sid2, _ = one_image_study(c, h, ada, 632, encounter_id=eid)
    assert save(c, h, sid2, "Normal", get(c, h, sid2)["image_revision"]).status_code == 200
    assert resolve(c, h, sid, "wrong eye filed", get(c, h, sid)["image_revision"]).status_code in (200, 409)
    assert sign_api(c, h, eid).status_code == 200
    t = Tx(clinic, prov).run(("UPDATE imaging_studies SET image_revision = image_revision + 1 WHERE study_id = %s", (sid2,))).finish()
    assert isinstance(t.error, psycopg.errors.CheckViolation)


def test_signing_and_removing_at_once(env, h, ada):
    """The removal holds the visit while it decides, so it is either a removal before signing or a withdrawal after."""
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, iid = one_image_study(c, h, ada, 641, encounter_id=eid)
    from tests.test_imaging_safety import SIGN
    sign = Tx(clinic, prov).run((SIGN, (eid,)), hold=True)
    assert sign.done.wait(10) and sign.error is None
    out = []
    t = threading.Thread(target=lambda: out.append(withdraw(c, h, iid)))
    t.start()
    t.join(1)
    assert t.is_alive()                                               # waits for the signature
    sign.finish()
    t.join(20)
    assert out[0].status_code == 200 and out[0].json()["status"] == "withdrawn"


# ---------- the same scan, filed again where it belongs ----------

def test_a_misfiled_scan_can_be_filed_for_the_right_patient(env, h, ada):
    c = env["client"]
    other = c.post("/patients", headers=h["provider"], json={"first_name": "Right", "last_name": "Person", "dob": "1950-05-05"}).json()["patient_id"]
    for signed in (False, True):
        ids = dict(study=f"1.2.826.9.{int(signed)}.1", series=f"1.2.826.9.{int(signed)}.2", name="Person^Right", dob="19500505")
        files = [dcm(sop=f"1.2.826.9.{int(signed)}.3.{n}", **ids) for n in (1, 2)]
        eid, clinic, prov = visit(env, c, h, ada)
        wrong = study(c, h, ada, encounter_id=eid)["study_id"]
        for f in files:                                    # filed for Ada although the names differ: confirmed by the uploader
            r = up(c, h, wrong, f)
            r = c.post(f"/imaging/{wrong}/instances", content=f, headers={**h["technician"], "Content-Type": "application/dicom",
                       "X-Identity-Confirmation": r.json()["detail"]["confirmation"], "X-Identity-Confirmation-Reason": "sure it is hers"})
            assert r.status_code == 201, r.text
        first, second = [i["instance_id"] for i in r.json()["instances"]]
        if signed:
            assert sign_api(c, h, eid).status_code == 200
        right = study(c, h, other)["study_id"]
        assert up(c, h, right, files[0]).status_code == 409
        assert withdraw(c, h, first).status_code == 200
        r = up(c, h, right, files[0])                      # one image is still in Ada's chart: not in two charts at once
        assert r.status_code == 409 and "already filed" in r.text
        assert withdraw(c, h, second).status_code == 200
        for f in files:
            r = up(c, h, right, f)
            assert r.status_code == 201, r.text
        assert [i["identity_check"] for i in r.json()["instances"]] == ["match", "match"]
        assert get(c, h, wrong)["study_instance_uid"] == ids["study"]          # the old study keeps what it was, as history
        # and it cannot take the scan back while the right patient has it
        if not signed:
            assert up(c, h, wrong, files[0]).status_code == 409
            r = up(c, h, wrong, png(651), "image/png", eye="OD")
            assert r.status_code == 409 and "file a new study" in r.text
        for sql in ("UPDATE imaging_studies SET released = NOT released WHERE study_id = %s",
                    "UPDATE imaging_series SET released = NOT released WHERE study_id = %s"):
            for sid in (wrong, right):
                t = Tx(clinic, prov).run((sql, (sid,))).finish()
                assert isinstance(t.error, psycopg.errors.CheckViolation)


def test_a_removed_scan_can_come_back_to_its_own_study(env, h, ada):
    c = env["client"]
    f = dcm(study="1.2.826.8.1", series="1.2.826.8.2", sop="1.2.826.8.3")
    sid = study(c, h, ada, accession_number="ACC-BACK")["study_id"]
    iid = up(c, h, sid, f).json()["instances"][0]["instance_id"]
    assert withdraw(c, h, iid).json()["status"] == "deleted"
    assert up(c, h, sid, f).status_code == 201
    assert owner(env, "SELECT released FROM imaging_studies WHERE study_id = %s", (sid,)) == [(False,)]
    again = study(c, h, ada)["study_id"]
    assert up(c, h, again, f).status_code == 409
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"], json={"kind": "fundus_photo", "eye": "OD", "accession_number": "ACC-BACK"}).status_code == 409


def test_two_images_leaving_at_once_release_the_study(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid, a = one_image_study(c, h, ada, 661, encounter_id=eid)
    b = [i["instance_id"] for i in stored(c, h, sid, 662) if i["instance_id"] != a][0]
    sql = "UPDATE imaging_instances SET status = 'deleted', removed_reason = 'wrong patient', removed_by = %s, removed_at = now() WHERE instance_id = %s"
    one = Tx(clinic, prov).run((sql, (prov, a)), hold=True)
    assert one.done.wait(10) and one.error is None
    two = Tx(clinic, prov).run((sql, (prov, b)))
    assert blocked(two)
    one.finish(); two.t.join(30)
    assert two.error is None and owner(env, "SELECT released FROM imaging_studies WHERE study_id = %s", (sid,)) == [(True,)]


def test_uploads_at_once_to_one_study_do_not_block_each_other(env, h, ada):
    from concurrent.futures import ThreadPoolExecutor
    c = env["client"]
    for n in range(6):
        sid = study(c, h, ada)["study_id"]
        ids = dict(study=f"1.2.826.7.{n}.1", series=f"1.2.826.7.{n}.2")
        files = [dcm(sop=f"1.2.826.7.{n}.3.{k}", **ids) for k in range(5)]
        assert up(c, h, sid, files.pop()).status_code == 201             # the study and series exist: the four below only insert
        with ThreadPoolExecutor(4) as pool:
            assert [r.status_code for r in pool.map(lambda f: up(c, h, sid, f), files)] == [201] * 4


def test_a_misfiled_scan_that_was_replaced_can_be_removed_and_refiled(env, h, ada):
    c = env["client"]
    f = dcm(study="1.2.826.6.1", series="1.2.826.6.2", sop="1.2.826.6.3")
    sid = study(c, h, ada)["study_id"]
    old = up(c, h, sid, f).json()["instances"][0]["instance_id"]
    new = [i["instance_id"] for i in up(c, h, sid, png(671), "image/png", eye="OD", replaces=old).json()["instances"] if i["instance_id"] != old][0]
    assert withdraw(c, h, new).status_code == 200
    right = study(c, h, ada)["study_id"]
    assert up(c, h, right, f).status_code == 409
    assert withdraw(c, h, old).json()["status"] == "deleted"        # a replaced picture can still be opened, so it can be removed too
    assert c.post(f"/imaging/instances/{old}/links", headers=h["provider"]).status_code == 409
    assert up(c, h, right, f).status_code == 201


def test_a_misfiled_scan_leaves_although_the_patients_own_photo_stays(env, h, ada):
    c = env["client"]
    f = dcm(study="1.2.826.5.1", series="1.2.826.5.2", sop="1.2.826.5.3")
    sid, right = (study(c, h, ada)["study_id"] for _ in range(2))
    scan = up(c, h, sid, f).json()["instances"][0]["instance_id"]
    photo = [i["instance_id"] for i in up(c, h, sid, png(691), "image/png", eye="OD").json()["instances"] if i["instance_id"] != scan][0]
    assert withdraw(c, h, photo).status_code == 200 and up(c, h, right, f).status_code == 409     # a photo leaving does not free the scan
    assert up(c, h, sid, png(692), "image/png", eye="OD").status_code == 201
    assert withdraw(c, h, scan).status_code == 200
    assert up(c, h, right, f).status_code == 201
    assert [i["status"] for i in get(c, h, sid)["instances"] if i["format"] == "png"] == ["deleted", "stored"]


def test_replacing_and_removing_one_image_at_once(env, h, ada):
    from concurrent.futures import ThreadPoolExecutor
    c = env["client"]
    for n in range(30):
        sid, iid = one_image_study(c, h, ada, 700 + n)
        with ThreadPoolExecutor(2) as pool:
            new = pool.submit(up, c, h, sid, png(800 + n), "image/png", eye="OD", replaces=iid)
            time.sleep((n % 10) * .003)
            gone = pool.submit(withdraw, c, h, iid)
        assert new.result().status_code in (201, 409) and gone.result().status_code in (200, 409), (new.result().text, gone.result().text)


def test_the_chart_says_when_an_unread_study_has_no_images_left(env, h, ada):
    c = env["client"]
    sid, iid = one_image_study(c, h, ada, 695)
    left = lambda: [i["no_images_left"] for i in c.get(f"/patients/{ada}", headers=h["provider"]).json()["imaging"] if i["study_id"] == sid]
    assert left() == [False]
    withdraw(c, h, iid)
    assert left() == [True]


def test_a_failed_upload_keeps_the_studys_accession_number(env, h, ada, store, monkeypatch):
    from app import storage
    c = env["client"]
    sid = study(c, h, ada, accession_number="ACC-KEEP")["study_id"]
    with monkeypatch.context() as m:
        def broken(*a, **k):
            raise storage.StorageError("disk full")
        m.setattr(type(storage.backend()), "put", broken)
        assert up(c, h, sid, png(681), "image/png", eye="OD").status_code == 503
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"], json={"kind": "fundus_photo", "eye": "OD", "accession_number": "ACC-KEEP"}).status_code == 409
    assert up(c, h, sid, png(681), "image/png", eye="OD").status_code == 201
