"""PR 72 review, round 3: a read is saved only against the exact image set the physician reviewed (image_revision),
studies left with no images get an explicit, audited resolution, and an unchanged conclusion may be recorded again
for a new image set. Real PostgreSQL; synthetic files and patients only. Written first: these failed on 88e23a4."""
import threading

import psycopg

from tests.test_imaging import ada, h, owner, png, store, study, up  # noqa: F401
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
    assert c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "wrong eye"}
                  ).status_code == 409
    t = Tx(clinic, prov).run(("UPDATE imaging_studies SET reviewed_at = now(), read_revision = image_revision "
                              "WHERE study_id = %s", (sid,))).finish()
    assert isinstance(t.error, psycopg.errors.CheckViolation)
    s = get(c, h, sid)
    assert s["read_status"] == "current" and len(s["reads"]) == 1
