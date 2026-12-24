"""Backup and restore (app/backup.py), proven by restoring: a real PostgreSQL, real image files, real encryption, and the
real API running on what came back. Synthetic patients only. Needs `age` and the PostgreSQL client tools."""
import hashlib
import os
import re
import subprocess
import sys

import psycopg
import pytest

from app import backup, config, db, migrate, seed, storage
from tests.test_imaging import png, study, up
from tests.test_phase1 import ADMIN, env, login  # noqa: F401  (env is a fixture)


def dburl(name):
    return re.sub(r"/[^/]*$", f"/{name}", ADMIN)


def run(url, sql, args=()):
    with psycopg.connect(url) as conn:
        cur = conn.execute(sql, args)
        return cur.fetchall() if cur.description else None


@pytest.fixture
def empty():
    """Makes empty databases, and drops them afterwards."""
    names = []

    def make(name):
        with psycopg.connect(ADMIN, autocommit=True) as c:
            c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
            c.execute(f"CREATE DATABASE {name}")
        names.append(name)
        return dburl(name)
    yield make
    db.close_all()
    with psycopg.connect(ADMIN, autocommit=True) as c:
        for name in names:
            c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


def keypair(folder, name="key.txt"):
    made = subprocess.run(["age-keygen", "-o", str(folder / name)], capture_output=True, text=True, check=True)
    return folder / name, re.search(r"age1\w+", made.stderr).group(0)


@pytest.fixture(scope="module")
def clinic(env, tmp_path_factory):  # noqa: F811
    """A clinic with a visit, two images (one since replaced), a recording in progress and claims in every sending state."""
    folder = tmp_path_factory.mktemp("backup")
    store = storage.LocalStorage(folder / "images")
    storage.use(store)
    c = env["client"]
    h = {"technician": login(c, "technician@demo.example")}
    pid = c.post("/patients/search", headers=h["technician"], json={"q": "Synthetic"}).json()[0]["patient_id"]
    sid = study(c, h, pid)["study_id"]
    first = up(c, h, sid, png(1), "image/png", eye="OD").json()["instances"][0]
    second = up(c, h, sid, png(2), "image/png", eye="OD", replaces=first["instance_id"])
    assert second.status_code == 201, second.text
    cid, provider = run(env["owner"], "SELECT clinic_id, user_id FROM users WHERE email = 'provider@demo.example'")[0]
    claims = {}
    for status in ("pending", "submitting", "review", "accepted", None):   # None: a visit being recorded
        enc = run(env["owner"], "INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, status) "
                                "VALUES (%s, %s, %s, current_date, 'queued') RETURNING encounter_id", (cid, pid, provider))[0][0]
        if status:
            claims[status] = run(env["owner"], "INSERT INTO billing_claims (clinic_id, encounter_id, clearinghouse_status, lease_until) VALUES "
                                 "(%s, %s, %s, CASE WHEN %s = 'submitting' THEN now() + interval '5 min' END) RETURNING claim_id",
                                 (cid, enc, status, status))[0][0]
            run(env["owner"], "INSERT INTO second_claims (clinic_id, encounter_id, claim_id, payer_id, status, lease_until, open_since) VALUES (%s, %s, %s, 'PLAN-B', %s, "
                "CASE WHEN %s = 'submitting' THEN now() + interval '5 min' END, CASE WHEN %s = 'accepted' THEN now() END)", (cid, enc, claims[status], status, status, status))
        else:
            run(env["owner"], "INSERT INTO ambient_sessions (clinic_id, encounter_id, patient_id, provider_id, state, consent_given_by, consent_method, "
                "consent_recorded_by, request_id, provider_kind, expires_at, snapshot) VALUES (%s, %s, %s, %s, 'recording', 'patient', 'verbal', %s, "
                "gen_random_uuid(), 'simulated', now() + interval '12 hours', 'words of the visit')", (cid, enc, pid, provider, provider))
    key, recipient = keypair(folder)
    yield {**env, "store": store, "folder": folder, "key": key, "recipient": recipient, "h": h["technician"], "pid": pid, "claims": claims,
           "instance": next(i["instance_id"] for i in second.json()["instances"] if i["status"] == "stored")}
    storage.use(None)


def copy(clinic, name, **kw):
    return backup.create(clinic["folder"] / name, clinic["recipient"], clinic["owner"], kw.get("store", clinic["store"]))


def test_records_and_images_come_back_and_the_ehr_runs_on_them(clinic, empty):
    c = clinic["client"]
    folder, problems = copy(clinic, "main")
    assert problems == [] and sorted(p.name for p in folder.iterdir()) == ["database.age", "images.age", "manifest.age"]
    before = run(clinic["owner"], "SELECT patient_id, first_name, dob FROM patients ORDER BY 1")
    url, new_store = empty("ehr_restored"), storage.LocalStorage(clinic["folder"] / "new-images")
    m, problems = backup.restore(folder, clinic["key"], url, new_store)
    assert problems == [] and len(m["images"]) == 2 and m["tables"]["patients"][0] == len(before)
    assert run(url, "SELECT patient_id, first_name, dob FROM patients ORDER BY 1") == before

    host = re.search(r"@([^/]+)/", ADMIN).group(1)
    old = config.DATABASE_URL, config.WORKER_DATABASE_URL
    db.close_all()
    config.DATABASE_URL, config.WORKER_DATABASE_URL = (f"postgresql://{r}:{r}_dev@{host}/ehr_restored" for r in ("ehr_app", "ehr_worker"))
    storage.use(new_store)
    try:
        # everyone was signed out; signing in again works, and the image is the file that was uploaded
        assert c.get(f"/patients/{clinic['pid']}/imaging", headers=clinic["h"]).status_code == 401
        doc = login(c, "provider@demo.example")
        links = c.post(f"/imaging/instances/{clinic['instance']}/links", headers=doc)
        assert links.status_code == 200, links.text
        assert c.get(links.json()["view_url"]).content == png(2)
        # another clinic still sees nothing of it, and the audit log still cannot be changed
        assert c.get(f"/patients/{clinic['pid']}/context", headers=login(c, "provider@other.example")).status_code == 404
        with pytest.raises(psycopg.errors.RaiseException):
            run(url, "DELETE FROM audit_logs")
        # a claim that was on its way is not sent again by itself; the others are as they were
        status = {k: run(url, "SELECT clearinghouse_status FROM billing_claims WHERE claim_id = %s", (v,))[0][0] for k, v in clinic["claims"].items()}
        assert status == {"pending": "error", "submitting": "error", "review": "review", "accepted": "accepted"}
        second = {k: run(url, "SELECT status FROM second_claims WHERE claim_id = %s", (v,))[0][0] for k, v in clinic["claims"].items()}
        assert second == status and run(config.WORKER_DATABASE_URL, "SELECT * FROM second_jobs_due(10)") == []
        assert run(config.WORKER_DATABASE_URL, "SELECT * FROM claim_jobs_due(10)") == []
        tasks = c.get("/tasks", headers=login(c, "biller@demo.example")).json()
        assert sum(t["title"] == "Claim held after a restore: was it sent?" for t in tasks) == 2
        assert sum(t["title"].startswith("Records restored") for t in tasks) == 1
        assert any(t["title"].startswith("Records restored") for t in c.get("/tasks", headers=doc).json())
    finally:
        db.close_all()
        config.DATABASE_URL, config.WORKER_DATABASE_URL = old
        storage.use(clinic["store"])
    # the recording's words are gone, and control numbers do not repeat
    assert run(url, "SELECT state, snapshot FROM ambient_sessions") == [("closed", None)]
    assert run(url, "SELECT nextval('x12_control_seq')")[0][0] > 1_000_000
    assert run(url, "SELECT count(*) FROM audit_logs WHERE detail->>'event' = 'restored_from_backup'")[0][0] == 2
    # a visit signed after the copy is open again: its second claim must not leave by itself
    assert run(url, "SELECT DISTINCT auto_submit_clean_claims FROM clinics") == [(False,)]
    # the original was only read
    assert run(clinic["owner"], "SELECT count(*) FROM billing_claims WHERE clearinghouse_status = 'error'")[0][0] == 0
    assert run(clinic["owner"], "SELECT state FROM ambient_sessions") == [("recording",)]


def test_a_copy_shows_nothing_without_the_key(clinic):
    folder, _ = copy(clinic, "sealed")
    raw = b"".join(p.read_bytes() for p in folder.iterdir())
    for secret in (b"Placeholder", b"patients", b"provider@demo.example", clinic["instance"].encode(), png(2)):
        assert secret not in raw
    other, _ = keypair(clinic["folder"], "other.txt")
    with pytest.raises(backup.BackupError, match="wrong key"):
        backup.read_manifest(folder, other)
    assert backup.main(["create", "--to", str(clinic["folder"] / "none"), "--recipient", ""]) == 1
    with pytest.raises(backup.BackupError, match="encryption failed"):
        backup.create(clinic["folder"] / "bad", "age1notakey", clinic["owner"], clinic["store"])
    assert list((clinic["folder"] / "bad").iterdir()) == []   # no half-made copy is left lying around


def test_people_can_keep_working_while_the_copy_is_made(clinic, monkeypatch):
    real = backup.fingerprint

    def busy(conn):
        run(clinic["owner"], "INSERT INTO patients (clinic_id, first_name, last_name, dob) SELECT clinic_id, 'Late', 'Arrival', '1980-01-01' FROM clinics LIMIT 1")
        monkeypatch.setattr(backup, "fingerprint", real)
        return real(conn)
    n = run(clinic["owner"], "SELECT count(*) FROM patients")[0][0]
    monkeypatch.setattr(backup, "fingerprint", busy)
    folder, _ = copy(clinic, "busy")
    m, problems = backup.drill(folder, clinic["key"], clinic["owner"])
    assert problems == [], problems
    assert m["tables"]["patients"][0] == n and run(clinic["owner"], "SELECT count(*) FROM patients")[0][0] == n + 1
    assert run(ADMIN, "SELECT 1 FROM pg_database WHERE datname LIKE 'ehr_drill_%%'") == []   # the drill cleans up


def damaged(clinic, name, change):
    folder, _ = copy(clinic, name)
    change(folder)
    return folder


def flip(name, at):
    def change(folder):
        raw = bytearray((folder / name).read_bytes())
        raw[int(len(raw) * at)] ^= 1
        (folder / name).write_bytes(raw)
    return change


def cut(name):
    return lambda folder: (folder / name).write_bytes((folder / name).read_bytes()[:-100])


@pytest.mark.parametrize("name, change", [
    ("flip-db", flip("database.age", 0.5)), ("cut-db", cut("database.age")), ("flip-manifest", flip("manifest.age", 0.9)),
    ("no-db", lambda f: (f / "database.age").unlink())])
def test_a_damaged_copy_is_refused_and_the_ehr_stays_out(clinic, empty, name, change):
    url = empty("ehr_damaged")
    with pytest.raises(backup.BackupError):
        backup.restore(damaged(clinic, name, change), clinic["key"], url)
    if name != "flip-manifest":   # refused before the database was touched
        with pytest.raises(psycopg.OperationalError, match="permission denied"):
            run(re.sub(r"//[^@]*@", "//ehr_app:ehr_app_dev@", url), "SELECT 1")


@pytest.mark.parametrize("name, change", [("cut-images", cut("images.age")), ("no-images", lambda f: (f / "images.age").unlink())])
def test_damaged_images_do_not_keep_the_records_back(clinic, empty, name, change):
    url = empty("ehr_noimages")
    m, problems = backup.restore(damaged(clinic, name, change), clinic["key"], url)
    assert "images.age" in problems[0] and len(problems) > 1
    assert run(url, "SELECT count(*) FROM patients")[0][0] == m["tables"]["patients"][0]


def test_a_database_file_of_another_copy_is_noticed(clinic, empty):
    one, _ = copy(clinic, "one")
    run(clinic["owner"], "SET app.correction_reason = 'test'; UPDATE patients SET last_name = 'Renamed' WHERE first_name = 'Ben'")
    two, _ = copy(clinic, "two")
    (one / "database.age").write_bytes((two / "database.age").read_bytes())
    with pytest.raises(backup.BackupError, match="does not belong"):
        backup.restore(one, clinic["key"], empty("ehr_mixed"))


def test_a_database_in_use_is_never_overwritten(clinic):
    folder, _ = copy(clinic, "again")
    n = run(clinic["owner"], "SELECT count(*) FROM audit_logs")
    with pytest.raises(backup.BackupError, match="not empty"):
        backup.restore(folder, clinic["key"], clinic["owner"])
    assert run(clinic["owner"], "SELECT count(*) FROM audit_logs") == n
    assert clinic["client"].get(f"/patients/{clinic['pid']}/imaging", headers=clinic["h"]).status_code == 200   # still open


@pytest.mark.parametrize("change, seen", [
    ("SET app.correction_reason = 'test'; UPDATE patients SET dob = dob + 1 WHERE first_name = 'Cleo'", "table patients: the rows differ"),
    ("DELETE FROM chart_reviews; DELETE FROM patients WHERE first_name = 'Eve'", "rows instead of"),
    ("ALTER TABLE notes DISABLE ROW LEVEL SECURITY", "row security missing"),
    ("DROP POLICY tenant ON tasks", "policies missing"),
    ("DROP TRIGGER audit ON patients", "triggers missing"),
    ("ALTER TABLE billing_claims DISABLE TRIGGER claim_content_fixed", "triggers missing"),
    ("GRANT DELETE ON notes TO ehr_app", "table grants unexpected"),
    ("GRANT EXECUTE ON FUNCTION claim_jobs_due(integer) TO ehr_app", "function grants unexpected"),
    ("ALTER TABLE billing_claims DROP CONSTRAINT submitting_has_lease", "constraints missing")])
def test_the_comparison_sees_a_change(clinic, change, seen):
    with psycopg.connect(clinic["owner"]) as conn:
        want = backup.fingerprint(conn)
        assert backup.differences(want, backup.fingerprint(conn)) == []
        conn.execute(change)
        found = backup.differences(want, backup.fingerprint(conn))
        conn.rollback()
    assert any(seen in d for d in found), found


def test_a_lost_or_changed_image_is_named_and_the_rest_is_saved(clinic, empty, capsys):
    broken = storage.LocalStorage(clinic["folder"] / "broken")
    keys = [r[0] for r in run(clinic["owner"], "SELECT object_key FROM imaging_instances ORDER BY status")]   # replaced, stored
    broken.put(keys[0], png(9), "image/png")   # another picture under the first name; the second file is gone
    folder, problems = copy(clinic, "broken-copy", store=broken)
    assert len(problems) == 2 and "not the one that was uploaded" in " ".join(problems) and "not found" in " ".join(problems)
    m, problems = backup.drill(folder, clinic["key"], clinic["owner"])
    assert len(problems) == 2 and m["tables"]["patients"][0] > 0
    # a file already in the store is not replaced by the restore
    good, _ = copy(clinic, "good-copy")
    _, problems = backup.restore(good, clinic["key"], empty("ehr_kept"), broken)
    assert len(problems) == 1 and "left alone" in problems[0] and broken.get(keys[0]) == png(9)
    assert hashlib.sha256(broken.get(keys[1])).hexdigest() == m_sha(clinic, keys[1])
    assert "1 image file" in run(dburl("ehr_kept"), "SELECT detail FROM tasks WHERE role = 'admin' AND title LIKE 'Records restored%%'")[0][0]
    capsys.readouterr()
    config.OWNER_DATABASE_URL, old = clinic["owner"], config.OWNER_DATABASE_URL
    storage.use(broken)
    try:
        (broken.root / keys[1]).unlink()
        assert backup.main(["create", "--to", str(clinic["folder"] / "cli"), "--recipient", clinic["recipient"]]) == 1   # a scheduler sees it
        out = capsys.readouterr()
        assert "copy made" in out.out and out.err.count("PROBLEM") == 2
        copy_dir = next((clinic["folder"] / "cli").iterdir())
        assert backup.main(["drill", "--from", str(copy_dir), "--identity", str(clinic["key"])]) == 1
        out = capsys.readouterr().out
        assert "RECORDS ONLY" in out and "passed" not in out
    finally:
        config.OWNER_DATABASE_URL = old
        storage.use(clinic["store"])


def m_sha(clinic, key):
    return run(clinic["owner"], "SELECT sha256 FROM imaging_instances WHERE object_key = %s", (key,))[0][0]


def test_an_older_copy_is_brought_up_to_date_and_a_newer_one_refused(clinic, empty, monkeypatch, tmp_path):
    real = migrate.DIR
    files = sorted(real.glob("*.sql"))
    for f in files[:-2]:
        (tmp_path / f.name).write_text(f.read_text())
    monkeypatch.setattr(migrate, "DIR", tmp_path)
    url = empty("ehr_older")
    migrate.migrate(url)
    seed.seed(url)
    folder, _ = backup.create(clinic["folder"] / "older", clinic["recipient"], url, clinic["store"])
    monkeypatch.setattr(migrate, "DIR", real)
    new = empty("ehr_newer")
    backup.restore(folder, clinic["key"], new)
    assert [r[0] for r in run(new, "SELECT name FROM schema_migrations ORDER BY 1")] == [f.name for f in files]
    today, _ = copy(clinic, "today")
    monkeypatch.setattr(migrate, "DIR", tmp_path)
    with pytest.raises(backup.BackupError, match="newer version"):
        backup.restore(today, clinic["key"], empty("ehr_newer"))


def test_an_image_removed_while_the_copy_is_made_is_named_later(clinic, monkeypatch):
    gone = storage.LocalStorage(clinic["folder"] / "gone")
    monkeypatch.setattr(backup, "_removed_since", lambda url, key: True)
    folder, problems = copy(clinic, "removed", store=gone)
    assert problems == []   # nothing wrong with the copy
    _, problems = backup.drill(folder, clinic["key"], clinic["owner"])
    assert len(problems) == 2 and all("removed by a person" in p for p in problems)


class NoList(storage.LocalStorage):
    """S3 with credentials that may not list: a missing file is answered 403, not 404."""
    allowed = False

    def get(self, key):
        try:
            return super().get(key)
        except storage.ObjectMissing:
            raise storage.ObjectMissing("no") if self.allowed else storage.StorageError("object store read failed (AccessDenied)") from None


def test_a_store_that_does_not_work_is_noticed_first_and_images_can_be_put_back_later(clinic, empty, capsys, monkeypatch):
    folder, _ = copy(clinic, "store")
    store = NoList(clinic["folder"] / "nolist")
    url = empty("ehr_store")
    monkeypatch.setenv("RESTORE_DATABASE_URL", url)
    storage.use(store)
    args = ["restore", "--from", str(folder), "--identity", str(clinic["key"])]
    try:
        assert backup.main(args) == 1 and "ListBucket" in capsys.readouterr().err
        assert run(url, "SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace") == [(0,)]   # untouched
        store.allowed = True
        assert backup.main(args) == 0
        out = capsys.readouterr().out
        assert "restored" in out and "all 2 image files" in out
        key = run(url, "SELECT object_key FROM imaging_instances WHERE status = 'stored'")[0][0]
        store.delete(key)
        assert backup.main([*args, "--images-only"]) == 0 and store.get(key) == png(2)
        # an image a person removed after the restore does not come back
        run(url, "UPDATE imaging_instances SET status = 'deleted', removed_at = now(), removed_by = created_by, removed_reason = 'wrong patient' WHERE object_key = %s", (key,))
        store.delete(key)
        assert backup.main([*args, "--images-only"]) == 0
        with pytest.raises(storage.ObjectMissing):
            store.get(key)
        # real patients' images never go to the development folder
        monkeypatch.setenv("APP_MODE", "production")
        capsys.readouterr()
        assert backup.main(args) == 1 and "IMAGING_" in capsys.readouterr().err
        monkeypatch.setenv("APP_MODE", "test")
        monkeypatch.delenv("RESTORE_DATABASE_URL")
        assert backup.main(args) == 1
    finally:
        storage.use(clinic["store"])


@pytest.mark.parametrize("where", ["twice, while making it safe", "inside CREATE DATABASE"])
def test_a_stopped_drill_leaves_nothing_readable(clinic, where):
    folder, _ = copy(clinic, "stopped" + where[:3])
    hook = ("backup._make_safe = lambda *a: (os.kill(os.getpid(), signal.SIGHUP), os.kill(os.getpid(), signal.SIGTERM))\n" if "twice" in where else
            "real = backup.secrets.token_hex\n"
            "backup.secrets.token_hex = lambda n: (threading.Timer(float(sys.argv[1]), os.kill, (os.getpid(), signal.SIGTERM)).start(), real(n))[1]\n")
    code = ("import os, signal, sys, threading\nfrom app import backup\n" + hook +
            f"sys.exit(backup.main(['drill', '--from', {str(folder)!r}, '--identity', {str(clinic['key'])!r}]))")
    for delay in ["0"] if "twice" in where else ["0.001", "0.003", "0.005", "0.008", "0.012", "0.02"]:
        done = subprocess.run([sys.executable, "-c", code, delay], env={**os.environ, "OWNER_DATABASE_URL": clinic["owner"]}, capture_output=True, text=True)
        assert done.returncode == 1 and "passed" not in done.stdout and "FAILED: stopped" in done.stderr, done.stderr
        assert run(ADMIN, "SELECT 1 FROM pg_database WHERE datname LIKE 'ehr_drill_%%'") == []


def test_a_drill_names_what_an_earlier_one_left_behind(clinic, empty):
    folder, _ = copy(clinic, "leftover")
    empty("ehr_drill_left")
    with pytest.raises(backup.BackupError, match="ehr_drill_left"):
        backup.drill(folder, clinic["key"], clinic["owner"])


def test_client_tools_of_another_version_are_refused_by_name(clinic, monkeypatch, tmp_path):
    fake = tmp_path / "pg_dump"
    fake.write_text("#!/bin/sh\necho 'pg_dump (PostgreSQL) 99.1'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    with pytest.raises(backup.BackupError, match="like the server"):
        copy(clinic, "version")
