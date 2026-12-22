"""PR 72 review: DICOM identity (structured names), durable deletion of removed images' files, and signing racing
with uploads / replacements / removals. Real PostgreSQL (the races use two real connections as the API role, so the
database's own locks and triggers decide); synthetic files and patients only."""
import datetime as dt
import os
import re
import subprocess
import sys
import threading
import time
import uuid

import psycopg
import pytest

from app import config, db, dicom, imaging_cleanup, storage
from tests.test_imaging import (PATIENT, Broken, ada, dcm, fetch, h, owner, png, store,  # noqa: F401
                                study, up)
from tests.test_phase1 import env, pytestmark  # noqa: F401

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADA = dict(first_name="Ada", last_name="Synthetic", dob=dt.date(1957, 3, 14))   # seed.py's first demo patient


# ---------- 1. identity ----------

def ident(name, dob="19570314"):
    return dicom.identity(dicom.inspect(dcm(name=name, dob=dob), "application/dicom")["identity"],
                          ADA["first_name"], ADA["last_name"], ADA["dob"])


@pytest.mark.parametrize("name, dob, status, conflict, missing", [
    ("Synthetic^Ada", "19570314", "match", [], []),                                    # family + given + DOB
    ("Synthetic^Zed", "19570314", "mismatch", ["given_name"], []),                     # right family, wrong given
    ("Otherperson^Ada", "19570314", "mismatch", ["family_name"], []),                  # wrong family
    ("Synthetic^Ada", "19990101", "mismatch", ["birth_date"], []),                     # wrong DOB
    ("^Ada", "19570314", "incomplete", [], ["family_name"]),                           # family missing
    ("Synthetic", "19570314", "incomplete", [], ["given_name"]),                       # given missing
    ("Synthetic^Ada", None, "incomplete", [], ["birth_date"]),                         # DOB missing
    (None, None, "not_in_file", [], ["family_name", "given_name", "birth_date"]),      # nothing at all
    ("Synthetic^Ada", "19571399", "incomplete", [], ["birth_date"]),                   # DOB present but invalid
    ("Synthetic^", "19990101", "mismatch", ["birth_date"], ["given_name"]),            # one agrees, one conflicts
    ("Otherperson^Zed", None, "mismatch", ["family_name", "given_name"], ["birth_date"]),
    # formatting differences and representations
    ("SYNTHETIC^ADA^^^", "19570314", "match", [], []),                                 # case, empty components
    (" synthetic ^ ada ", "19570314", "match", [], []),                                # spaces
    ("Synthetic, Ada", "19570314", "match", [], []),                                   # "family, given" without ^
    ("Synthetic^Ada Marie", "19570314", "mismatch", [], []),                           # extra given words: uncertain
    ("Synthetic^Ada^Marie^Dr^III", "19570314", "match", [], []),                       # middle, prefix, suffix
    ("Sÿnthetic^Àda", "19570314", "mismatch", [], []),                                 # accents only: uncertain
    ("Synthetic Ada", "19570314", "mismatch", ["family_name"], ["given_name"]),        # unsplittable: never guessed
    ("Synthetic^Ada=合成^エイダ=ごうせい^えいだ", "19570314", "match", [], []),            # alphabetic + ideographic + phonetic
    ("Synthetic^Zed=合成^エイダ", "19570314", "mismatch", ["given_name"], []),            # alphabetic given disagrees
    ("=合成^エイダ", "19570314", "incomplete", [], ["family_name", "given_name"]),       # only a script the chart lacks
    ("Ada^Synthetic", "19570314", "mismatch", ["family_name", "given_name"], []),       # swapped components
])
def test_identity_cases(name, dob, status, conflict, missing):
    got, detail = ident(name, dob)
    assert (got, detail["conflict"], detail["missing"]) == (status, conflict, missing)
    if status == "match":   # a full match needs all three, each agreeing
        assert detail["agree"] == ["family_name", "given_name", "birth_date"]


def test_one_agreeing_component_is_never_a_match():
    for name in ("Synthetic^Zed", "Otherperson^Ada", "Synthetic", "^Ada"):
        assert ident(name)[0] != "match"


def test_identity_through_the_api_is_stored_without_values(env, h, ada):
    c = env["client"]
    from pydicom.uid import generate_uid
    u = generate_uid()
    sid = study(c, h, ada)["study_id"]
    f = dcm(name="Synthetic^Zed", study=u)   # the same file is confirmed below (the confirmation is bound to its checksum)
    r = up(c, h, sid, f)
    body = r.json()["detail"]
    assert r.status_code == 409 and body["code"] == "identity_mismatch" and body["conflicts"] == ["given_name"]
    assert "given name" in body["message"] and "Zed" not in r.text and "Ada" not in r.text
    ok = c.post(f"/imaging/{sid}/instances", content=f, headers={
        **h["technician"], "Content-Type": "application/dicom", "X-Identity-Confirmation": body["confirmation"],
        "X-Identity-Confirmation-Reason": "checked%20with%20the%20operator"}).json()["instances"][0]
    assert ok["identity_check"] == "mismatch_confirmed"
    conf = ok["identity_detail"].pop("confirmation")
    assert conf["reason"] == "checked with the operator" and conf["by"] and conf["at"]
    assert ok["identity_detail"] == {"agree": ["family_name", "birth_date"], "conflict": ["given_name"],
                                     "uncertain": [], "missing": []}
    part = up(c, h, sid, dcm(name="Synthetic", study=u)).json()["instances"]
    assert "incomplete" in [i["identity_check"] for i in part]                  # stored, flagged, no confirmation
    rows = owner(env, "SELECT identity_detail::text, metadata::text FROM imaging_instances WHERE study_id = %s", (sid,))
    # the file's random UIDs may contain any digits, "1957" too: they are not the birth date
    text = [re.sub(r"\d+(?:\.\d+){4,}", "<uid>", a + b) for a, b in rows]
    assert rows and not any("Zed" in t or "Synthetic" in t or "1957" in t for t in text)


# ---------- 2. durable deletion ----------

def jobs(env, iid):
    return owner(env, "SELECT status, attempts, last_error, alerted FROM imaging_object_cleanup WHERE instance_id = %s "
                      "ORDER BY part", (iid,))


def stored_dicom(c, h, ada):
    sid = study(c, h, ada)["study_id"]
    i = up(c, h, sid, dcm(image_lat="R")).json()["instances"][0]               # original + preview: two objects
    return sid, i


def keys(env, iid):
    return owner(env, "SELECT object_key, preview_key FROM imaging_instances WHERE instance_id = %s", (iid,))[0]


def test_successful_deletion_is_confirmed_and_audited(env, h, ada, store):
    c = env["client"]
    sid, i = stored_dicom(c, h, ada)
    k = keys(env, i["instance_id"])
    link = c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["provider"]).json()["view_url"]
    r = c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"], json={"reason": "wrong eye"})
    assert r.status_code == 200 and r.json()["file_deletion"] == "done" and "was deleted" in r.json()["message"]
    for key in k:
        with pytest.raises(storage.ObjectMissing):
            store.get(key)
    assert [j[:2] for j in jobs(env, i["instance_id"])] == [("done", 1), ("done", 1)]
    st = c.get(f"/imaging/{sid}", headers=h["provider"]).json()
    gone = st["instances"][0]
    assert (gone["status"], gone["file_deletion"], st["status"]) == ("deleted", "done", "removed")
    assert c.get(link).status_code == 404                                         # links die with the removal
    audit = owner(env, "SELECT action, table_name, detail FROM audit_logs WHERE record_id = %s OR record_id IN "
                       "(SELECT cleanup_id::text FROM imaging_object_cleanup WHERE instance_id = %s) ORDER BY log_id",
                  (i["instance_id"], i["instance_id"]))
    acts = [(a, t) for a, t, _ in audit]
    assert ("DELETE", "imaging_instances") in acts and acts.count(("CREATE", "imaging_object_cleanup")) == 2
    assert acts.count(("UPDATE", "imaging_object_cleanup")) == 2                  # one recorded attempt per object
    ev = next(d for a, t, d in audit if a == "DELETE")
    assert ev["file_deletion"] == "queued" and ev["objects"] == 2                 # never claims the file is gone


def test_storage_delete_failure_is_reported_and_kept_queued(env, h, ada, store):
    c = env["client"]
    sid, i = stored_dicom(c, h, ada)
    k = keys(env, i["instance_id"])
    link = c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["provider"]).json()["view_url"]
    storage.use(Broken(store, fail=("delete",)))
    try:
        r = c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["admin"], json={"reason": "wrong patient"})
    finally:
        storage.use(store)
    assert r.status_code == 200 and r.json()["status"] == "deleted" and r.json()["file_deletion"] == "pending"
    assert "did not succeed yet" in r.json()["message"]
    assert store.get(k[0]) and store.get(k[1])                                    # still there: and we say so
    assert c.get(link).status_code == 404                                         # but never served again
    assert c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["provider"]).status_code == 409
    got = next(x for x in c.get(f"/imaging/{sid}", headers=h["provider"]).json()["instances"])
    assert got["file_deletion"] == "pending"
    q = c.get("/imaging/storage/cleanup", headers=h["admin"])
    assert q.status_code == 200
    mine = [p for p in q.json()["pending"] if p["instance_id"] == i["instance_id"]]
    assert len(mine) == 2 and all(p["attempts"] == 1 and p["last_error"].startswith("storage:") for p in mine)
    assert "object_key" not in q.text and k[0] not in q.text                     # no storage keys exposed
    for role in ("provider", "technician", "biller", "frontdesk"):
        assert c.get("/imaging/storage/cleanup", headers=h[role]).status_code == 403
    assert c.get("/imaging/storage/cleanup", headers=h["admin@other"]).json()["pending"] == []   # other clinic
    # admin retries after the store is fixed
    r = c.post("/imaging/storage/cleanup/retry", headers=h["admin"])
    assert r.status_code == 200 and r.json()["still_pending"] == 0 and r.json()["done"] >= 2
    with pytest.raises(storage.ObjectMissing):
        store.get(k[0])
    assert [j[0] for j in jobs(env, i["instance_id"])] == ["done", "done"]


def test_retry_backoff_alert_and_repeated_attempts(env, h, ada, store, monkeypatch):
    c = env["client"]
    _, i = stored_dicom(c, h, ada)
    k = keys(env, i["instance_id"])
    clinic = owner(env, "SELECT clinic_id FROM imaging_instances WHERE instance_id = %s", (i["instance_id"],))[0][0]
    storage.use(Broken(store, fail=("delete",)))
    try:
        assert c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"],
                      json={"reason": "duplicate"}).json()["file_deletion"] == "pending"
        # not due yet (back-off): the worker leaves it
        assert not {j for j in imaging_cleanup.run_due(config.WORKER_DATABASE_URL) if str(j) in
                    [str(x[0]) for x in owner(env, "SELECT cleanup_id FROM imaging_object_cleanup WHERE instance_id = %s",
                                              (i["instance_id"],))]}
        assert [j[1] for j in jobs(env, i["instance_id"])] == [1, 1]
        for _ in range(2):   # two more failing attempts once due
            owner(env, "UPDATE imaging_object_cleanup SET next_attempt_at = now() WHERE instance_id = %s",
                  (i["instance_id"],))
            imaging_cleanup.run_due(config.WORKER_DATABASE_URL)
    finally:
        storage.use(store)
    js = jobs(env, i["instance_id"])
    assert [(s, n, a) for s, n, _, a in js] == [("pending", 3, True), ("pending", 3, True)]
    tasks = owner(env, "SELECT role, detail FROM tasks WHERE kind = 'system' AND title = %s AND status = 'open' "
                       "AND clinic_id = %s", (imaging_cleanup.ALERT_TITLE, clinic))
    assert len(tasks) == 1 and tasks[0][0] == "admin" and k[0] not in tasks[0][1]   # one task, no keys
    # temporary failure over: the next due pass deletes, and says so
    owner(env, "UPDATE imaging_object_cleanup SET next_attempt_at = now() WHERE instance_id = %s", (i["instance_id"],))
    imaging_cleanup.run_due(config.WORKER_DATABASE_URL)
    assert [(s, n) for s, n, _, _ in jobs(env, i["instance_id"])] == [("done", 4), ("done", 4)]
    with pytest.raises(storage.ObjectMissing):
        store.get(k[0])
    # repeated attempts are harmless: a done job is not tried again, two racing tries both succeed (idempotent)
    assert imaging_cleanup.run_clinic(clinic, "", config.WORKER_DATABASE_URL, now=True) == {}
    ids = [r[0] for r in owner(env, "SELECT cleanup_id FROM imaging_object_cleanup WHERE instance_id = %s",
                               (i["instance_id"],))]
    store.delete(k[0])                                                            # already gone: still fine
    with pytest.raises(psycopg.errors.CheckViolation):                            # a confirmed delete is final
        owner(env, "UPDATE imaging_object_cleanup SET status = 'pending', done_at = NULL WHERE cleanup_id = %s",
              (ids[0],))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):                     # the API cannot drop a job
        with db.scoped(clinic, "") as conn:
            conn.execute("DELETE FROM imaging_object_cleanup WHERE cleanup_id = %s", (ids[0],))


def test_two_workers_on_the_same_job(env, h, ada, store):
    c = env["client"]
    _, i = stored_dicom(c, h, ada)
    k = keys(env, i["instance_id"])
    storage.use(Broken(store, fail=("delete",)))
    try:
        c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"], json={"reason": "duplicate"})
    finally:
        storage.use(store)
    owner(env, "UPDATE imaging_object_cleanup SET next_attempt_at = now() WHERE instance_id = %s", (i["instance_id"],))
    out = []
    ts = [threading.Thread(target=lambda: out.append(imaging_cleanup.run_due(config.WORKER_DATABASE_URL)))
          for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [s for s, *_ in jobs(env, i["instance_id"])] == ["done", "done"]
    with pytest.raises(storage.ObjectMissing):
        store.get(k[1])


def test_pending_cleanup_survives_a_restart(env, h, ada, store, tmp_path):
    """The API 'crashes' right after committing a removal (the deletion attempt never ran): nothing is lost. A fresh
    worker PROCESS (python -m app.worker, its own store object) finds the job in the database and deletes the file."""
    c = env["client"]
    _, i = stored_dicom(c, h, ada)
    k = keys(env, i["instance_id"])
    import app.imaging as imaging
    orig = imaging._cleanup_now
    imaging._cleanup_now = lambda *a, **kw: {}                                    # the process died before trying
    try:
        r = c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"], json={"reason": "crash test"})
    finally:
        imaging._cleanup_now = orig
    assert r.json()["file_deletion"] == "pending" and store.get(k[0])
    log = open(tmp_path / "worker.log", "w")
    wenv = {**os.environ, "WORKER_DATABASE_URL": config.WORKER_DATABASE_URL, "APP_MODE": "test",
            "IMAGING_STORAGE": "local", "IMAGING_LOCAL_DIR": str(store.root), "REDIS_URL": "redis://127.0.0.1:1/0",
            "CLAIM_POLL_SECONDS": "0.5"}
    p = subprocess.Popen([sys.executable, "-m", "app.worker"], cwd=BACKEND, env=wenv, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            if [s for s, *_ in jobs(env, i["instance_id"])] == ["done", "done"]:
                break
            time.sleep(0.2)
    finally:
        p.terminate()
        p.wait(10)
        log.close()
    assert [s for s, *_ in jobs(env, i["instance_id"])] == ["done", "done"], open(tmp_path / "worker.log").read()
    for key in k:
        with pytest.raises(storage.ObjectMissing):
            store.get(key)


# ---------- 3. signing vs uploads, replacements, removals ----------

def visit(env, c, h, ada):
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": ada}).json()["encounter_id"]
    clinic, prov = owner(env, "SELECT clinic_id, provider_id FROM encounters WHERE encounter_id = %s", (eid,))[0]
    return eid, clinic, prov


SIGN = "UPDATE encounters SET status = 'signed', signed_at = now(), signed_by = provider_id WHERE encounter_id = %s"
INSERT = ("INSERT INTO imaging_instances (instance_id, clinic_id, study_id, format, content_type, size_bytes, sha256, "
          "laterality, laterality_source, identity_check, object_key, created_by, replaces_instance_id) VALUES "
          "(%s, current_clinic(), %s, 'png', 'image/png', 3, %s, 'OD', 'uploader', 'not_applicable', %s, %s, %s)")


class Tx:
    """One open transaction as the API role, in its own thread, so the test can hold it while another waits."""

    def __init__(self, clinic, user):
        self.clinic, self.user, self.go, self.done = clinic, user, threading.Event(), threading.Event()
        self.result = self.error = None

    def run(self, *steps, hold=False):
        def body():
            try:
                with psycopg.connect(config.DATABASE_URL, autocommit=False) as conn:
                    conn.execute("SET lock_timeout = '20s'")
                    conn.execute("SELECT set_config('app.clinic_id', %s, true), set_config('app.user_id', %s, true)",
                                 (str(self.clinic), str(self.user)))
                    for sql, args in steps:
                        conn.execute(sql, args)
                    self.result = "executed"
                    self.done.set()
                    if hold:
                        self.go.wait(30)
                    conn.commit()
                    self.result = "committed"
            except Exception as exc:
                self.error = exc
                self.done.set()
        self.t = threading.Thread(target=body)
        self.t.start()
        return self

    def finish(self):
        self.go.set()
        self.t.join(30)
        return self


def blocked(tx, secs=0.6):
    time.sleep(secs)
    return tx.t.is_alive() and not tx.done.is_set()


def new_upload(clinic, user, sid, replaces=None):
    iid = uuid.uuid4()
    return iid, (INSERT, (iid, sid, uuid.uuid4().hex + uuid.uuid4().hex, storage.key_for(clinic, iid, "original"),
                          user, replaces))


def state(env, eid, *iids):
    enc = owner(env, "SELECT status FROM encounters WHERE encounter_id = %s", (eid,))[0][0]
    return enc, [(owner(env, "SELECT status FROM imaging_instances WHERE instance_id = %s", (i,)) or [[None]])[0][0]
                 for i in iids]


def test_race_upload_start_vs_signing(env, h, ada):
    c = env["client"]
    # a) the upload's record commits first: signing waits for it, then refuses (an image is uploading)
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    iid, step = new_upload(clinic, prov, sid)
    up_tx = Tx(clinic, prov).run(step, hold=True)
    assert up_tx.done.wait(10) and up_tx.error is None
    sign = Tx(clinic, prov).run((SIGN, (eid,)))
    assert blocked(sign)                                                            # the encounter row is locked
    up_tx.finish(); sign.t.join(30)
    assert isinstance(sign.error, psycopg.errors.CheckViolation) and "still uploading" in str(sign.error)
    enc, st = state(env, eid, iid)
    assert enc not in ("signed", "billed") and st == ["uploading"]
    # b) signing commits first: the upload's record waits, then is refused; nothing joins the signed visit
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    sign = Tx(clinic, prov).run((SIGN, (eid,)), hold=True)
    assert sign.done.wait(10) and sign.error is None
    iid, step = new_upload(clinic, prov, sid)
    up_tx = Tx(clinic, prov).run(step)
    assert blocked(up_tx)
    sign.finish(); up_tx.t.join(30)
    assert isinstance(up_tx.error, psycopg.errors.CheckViolation) and "signed" in str(up_tx.error)
    assert state(env, eid, iid) == ("signed", [None])


def test_race_upload_completion_vs_signing(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    iid, step = new_upload(clinic, prov, sid)
    Tx(clinic, prov).run(step).finish()                                          # recorded as 'uploading'
    # signing while it is uploading: refused at once, also through the API (with a reason the user can act on)
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "IOP 15 right eye, 16 left eye. Cornea clear both eyes."})
    assert note.status_code == 200, note.text
    body = {k: note.json()[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert r.status_code == 409 and "still uploading" in r.text
    s = Tx(clinic, prov).run((SIGN, (eid,))).finish()
    assert isinstance(s.error, psycopg.errors.CheckViolation)
    # completion holds the encounter: signing waits, then succeeds WITH the stored image (it was there first)
    fin = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'stored' WHERE instance_id = %s", (iid,)),
                               hold=True)
    assert fin.done.wait(10) and fin.error is None
    sign = Tx(clinic, prov).run((SIGN, (eid,)))
    assert blocked(sign)
    fin.finish(); sign.t.join(30)
    assert sign.error is None and state(env, eid, iid) == ("signed", ["stored"])
    # the backstop: if a visit were ever signed with an upload pending (forced as the owner, bypassing triggers),
    # completing it is refused and the API tells the user; the image never joins the signed record
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    iid, step = new_upload(clinic, prov, sid)
    Tx(clinic, prov).run(step).finish()
    with psycopg.connect(env["owner"]) as o:
        o.execute("SET session_replication_role = replica")
        o.execute(SIGN, (eid,))
    s = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'stored' WHERE instance_id = %s", (iid,))).finish()
    assert isinstance(s.error, psycopg.errors.CheckViolation)
    assert state(env, eid, iid) == ("signed", ["uploading"])


def test_api_upload_finishing_after_a_forced_signature_is_refused_and_explained(env, h, ada, store, monkeypatch):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    import app.imaging as imaging

    class SignDuringPut(Broken):
        def put(self, *a):
            with psycopg.connect(env["owner"]) as o:   # the signature lands while the bytes are being written
                o.execute("SET session_replication_role = replica")
                o.execute(SIGN, (eid,))
            return self.inner.put(*a)
    storage.use(SignDuringPut(store, fail=()))
    try:
        r = up(c, h, sid, png(301), "image/png", eye="OD")
    finally:
        storage.use(store)
    assert r.status_code == 409 and "not added to the signed record" in r.text
    row = owner(env, "SELECT status, failure, instance_id FROM imaging_instances WHERE study_id = %s", (sid,))[0]
    assert row[0] == "failed" and row[1] == imaging.SIGNED_DURING_UPLOAD
    assert [s for s, *_ in jobs(env, row[2])] == ["done"]                        # its bytes were removed again


def test_race_replacement_vs_signing(env, h, ada, store):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    old = up(c, h, sid, png(311), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    # replacement recorded first: signing refused until it is done; then old 'replaced', new 'stored', then signed
    new, step = new_upload(clinic, prov, sid, replaces=old)
    Tx(clinic, prov).run(step).finish()
    assert isinstance(Tx(clinic, prov).run((SIGN, (eid,))).finish().error, psycopg.errors.CheckViolation)
    fin = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'replaced' WHERE instance_id = %s", (old,)),
                               ("UPDATE imaging_instances SET status = 'stored' WHERE instance_id = %s", (new,)),
                               hold=True)
    assert fin.done.wait(10) and fin.error is None
    sign = Tx(clinic, prov).run((SIGN, (eid,)))
    assert blocked(sign)
    fin.finish(); sign.t.join(30)
    assert sign.error is None and state(env, eid, old, new) == ("signed", ["replaced", "stored"])
    # signing first: the replacement waits and is refused; the signed image stays as it was
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    old = up(c, h, sid, png(312), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    sign = Tx(clinic, prov).run((SIGN, (eid,)), hold=True)
    assert sign.done.wait(10)
    new, step = new_upload(clinic, prov, sid, replaces=old)
    rep = Tx(clinic, prov).run(step, ("UPDATE imaging_instances SET status = 'replaced' WHERE instance_id = %s", (old,)))
    assert blocked(rep)
    sign.finish(); rep.t.join(30)
    assert isinstance(rep.error, psycopg.errors.CheckViolation)
    assert state(env, eid, old, new) == ("signed", ["stored", None])
    assert up(c, h, sid, png(313), "image/png", eye="OD", replaces=old).status_code == 409   # and via the API


def test_race_removal_vs_signing(env, h, ada, store):
    c = env["client"]
    # removal commits first: signing waits, then signs a visit without that image; its file is queued for deletion
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    iid = up(c, h, sid, png(321), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    rm = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'deleted', removed_reason = 'wrong eye', "
                               "removed_by = %s, removed_at = now() WHERE instance_id = %s", (prov, iid)), hold=True)
    assert rm.done.wait(10) and rm.error is None
    sign = Tx(clinic, prov).run((SIGN, (eid,)))
    assert blocked(sign)
    rm.finish(); sign.t.join(30)
    assert sign.error is None and state(env, eid, iid) == ("signed", ["deleted"])
    assert [s for s, *_ in jobs(env, iid)] == ["pending"]                        # queued with the removal
    # signing commits first: the removal waits, then is refused; the signed image stays, nothing is queued
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    iid = up(c, h, sid, png(322), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    sign = Tx(clinic, prov).run((SIGN, (eid,)), hold=True)
    assert sign.done.wait(10)
    rm = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'deleted', removed_reason = 'wrong eye', "
                               "removed_by = %s, removed_at = now() WHERE instance_id = %s", (prov, iid)))
    assert blocked(rm)
    sign.finish(); rm.t.join(30)
    assert isinstance(rm.error, psycopg.errors.CheckViolation)
    assert state(env, eid, iid) == ("signed", ["stored"]) and jobs(env, iid) == []
    assert fetch(c, h, iid).status_code == 200
