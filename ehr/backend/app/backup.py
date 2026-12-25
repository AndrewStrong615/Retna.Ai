"""Encrypted copies of everything the EHR keeps (database + image files), and getting them back.

    python -m app.backup create  --to DIR --recipient age1...     # e.g. every night; exit code 1 = look at the output
    python -m app.backup drill   --from DIR/ehr-<time> --identity KEY   # really restore into a throwaway database, then drop it
    RESTORE_DATABASE_URL=<an EMPTY database> python -m app.backup restore --from DIR/ehr-<time> --identity KEY

A copy is a folder of three files, each encrypted while it is written (no plain text ever touches the disk):
  database.age   pg_dump of the whole database
  images.age     every image file the database counts on, as a tar
  manifest.age   what must come out again: a fingerprint per table, every policy, trigger, constraint, function and
                 grant, and the sha256 of every image. Restoring compares all of it, so "restored" means "identical".
The dump, the fingerprints and the image list are read from ONE database snapshot, so the clinic can keep working.

Encryption is `age` with a public key (https://age-encryption.org): the machine that makes copies cannot read them. The
private key (`age-keygen`) must be kept somewhere else; without it no copy can be opened, by anyone.

A restored copy is old. What happened after it was made is lost, and the outside world does not know that. So before
the EHR may connect, `restore` signs everyone out, holds claims that were on their way (they may have been sent
since), sends new claims to the biller first (a visit signed since is open again, its claim may be out), erases recordings in progress (consent may have been withdrawn since) and leaves tasks saying what to check.
Until all that is done the EHR's own database users cannot connect to the restored database.
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import uuid

import psycopg
from psycopg import conninfo, sql
from psycopg.types.json import Jsonb

from . import config, migrate, storage

FORMAT = 1
CHUNK = 1 << 20
ROLES = ("ehr_app", "ehr_worker")
KEPT = ("stored", "replaced", "withdrawn")   # image rows whose files must exist ('uploading' has no promise yet)


class BackupError(Exception):
    """Could not be done. The message names files, tables and ids only."""


# ---------- encryption and the PostgreSQL tools ----------

def _tool(name):
    path = shutil.which(name)
    if not path:
        raise BackupError(f"'{name}' is not installed (needed: age, and the PostgreSQL client tools of the server's version)")
    return path


def _same_version(conn, tool):
    """Newer client tools write settings an older server refuses, older ones cannot read a newer server: say so first."""
    said = subprocess.run([_tool(tool), "--version"], capture_output=True, text=True).stdout
    major, server = re.search(r"\) (\d+)", said), conn.info.server_version // 10000
    if not major or int(major[1]) != server:
        raise BackupError(f"{tool} must be version {server} like the server, this one says: {said.strip()} (put version {server}'s bin folder first in PATH)")


def _pg(url):
    """(--dbname argument, environment) for pg_dump / pg_restore: the password never appears in the process list."""
    c = conninfo.conninfo_to_dict(url)
    pw = c.pop("password", None)
    return "--dbname=" + conninfo.make_conninfo(**c), {**os.environ, **({"PGPASSWORD": pw} if pw else {})}


class Sealed:
    """Write-only file object: what is written goes through age into `path`."""

    def __init__(self, path, recipient):
        self.sha = hashlib.sha256()
        self.err = tempfile.TemporaryFile()
        self.p = subprocess.Popen([_tool("age"), "-r", recipient, "-o", str(path)], stdin=subprocess.PIPE, stderr=self.err)

    def write(self, data):
        try:
            self.p.stdin.write(data)
        except BrokenPipeError:
            self._stopped()
        self.sha.update(data)
        return len(data)

    def _stopped(self):
        self.p.wait()
        self.err.seek(0)
        raise BackupError("encryption failed: " + self.err.read(300).decode(errors="replace").strip())

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        try:
            self.p.stdin.close()
        except BrokenPipeError:
            pass
        if kind:
            self.p.kill()
        if self.p.wait() and not kind:
            self._stopped()


class Opened:
    """Read-only file object: the decrypted content of `path`. Leaving it checks that all of it was authentic."""

    def __init__(self, path, identity):
        if not pathlib.Path(path).is_file():
            raise BackupError(f"{pathlib.Path(path).name} is missing: not a complete copy")
        self.name, self.sha = pathlib.Path(path).name, hashlib.sha256()
        self.p = subprocess.Popen([_tool("age"), "-d", "-i", str(identity), str(path)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def read(self, n=-1):
        data = self.p.stdout.read(n)
        self.sha.update(data)
        return data

    def close(self):
        """Read to the end, then ask age whether every byte was authentic."""
        while self.read(CHUNK):
            pass
        err = self.p.stderr.read(300).decode(errors="replace").strip()
        if self.p.wait():
            raise BackupError(f"{self.name} cannot be opened (wrong key, damaged or cut short): {err}")

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if kind:
            self.p.kill()
            self.p.wait()
        else:
            self.close()


# ---------- what must come out again ----------

SCHEMA = {
    "row security": "SELECT concat_ws(' ', relname, relrowsecurity, relforcerowsecurity) FROM pg_class "
                    "WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'",
    "policies": "SELECT concat_ws(' | ', tablename, policyname, permissive, roles::text, cmd, qual, with_check) "
                "FROM pg_policies WHERE schemaname = 'public'",
    "triggers": "SELECT concat_ws(' ', pg_get_triggerdef(t.oid), t.tgenabled) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE NOT t.tgisinternal AND c.relnamespace = 'public'::regnamespace",
    "constraints": "SELECT concat_ws(' ', conrelid::regclass, conname, convalidated, pg_get_constraintdef(oid)) "
                   "FROM pg_constraint WHERE connamespace = 'public'::regnamespace",
    "indexes": "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'",
    "functions": "SELECT pg_get_functiondef(p.oid) FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace "
                 "AND p.prokind = 'f' AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')",
    # what each role may do, "PUBLIC" (everyone) included; the owner's own rights are left out (another owner is fine)
    "table grants": "SELECT concat_ws(' ', grantee, privilege_type, table_name) FROM information_schema.role_table_grants "
                    "WHERE table_schema = 'public' AND grantee IN ('ehr_app', 'ehr_worker', 'PUBLIC')",
    "column grants": "SELECT concat_ws(' ', grantee, privilege_type, table_name, column_name) FROM "
                     "information_schema.column_privileges WHERE table_schema = 'public' AND grantee IN ('ehr_app', 'ehr_worker', 'PUBLIC')",
    "function grants": "SELECT r.name || ' ' || p.oid::regprocedure FROM pg_proc p, unnest(ARRAY['ehr_app', 'ehr_worker', 'public']) r(name) "
                       "WHERE p.pronamespace = 'public'::regnamespace AND has_function_privilege(r.name, p.oid, 'EXECUTE')",
    "sequence grants": "SELECT r.name || ' ' || c.relname FROM pg_class c, unnest(ARRAY['ehr_app', 'ehr_worker']) r(name) "
                       "WHERE c.relkind = 'S' AND c.relnamespace = 'public'::regnamespace AND has_sequence_privilege(r.name, c.oid, 'USAGE')",
}


def counters(conn) -> dict:
    return {n: v or 0 for n, v in conn.execute("SELECT sequencename, last_value FROM pg_sequences WHERE schemaname = 'public'")}


def fingerprint(conn) -> dict:
    """Every table's row count and content hash (independent of row order), every sequence, and the schema's rules."""
    for setting in ("TimeZone = 'UTC'", "DateStyle = 'ISO'", "IntervalStyle = 'postgres'", "row_security = off"):
        conn.execute(f"SET LOCAL {setting}")   # rows are hashed as text: the same text on every server
    tables = {}
    for (name,) in conn.execute("SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' "
                                "ORDER BY relname").fetchall():
        n, h = conn.execute(sql.SQL("SELECT count(*), coalesce(sum(hashtextextended(t::text, 0)::numeric), 0)::text FROM {} t")
                            .format(sql.Identifier(name))).fetchone()
        tables[name] = [n, h]
    schema = {kind: sorted(r[0] for r in conn.execute(q)) for kind, q in SCHEMA.items()}
    return {"tables": tables, "sequences": counters(conn), "schema": schema,
            "migrations": [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]}


def differences(want: dict, got: dict) -> list[str]:
    out = []
    for name in sorted(want["tables"].keys() | got["tables"].keys()):
        a, b = want["tables"].get(name), got["tables"].get(name)
        if a != b:
            out.append(f"table {name}: " + ("missing" if b is None else "unexpected" if a is None else
                       f"{b[0]} rows instead of {a[0]}" if a[0] != b[0] else "the rows differ"))
    # counters are outside the snapshot and move on while the copy is made: they may be ahead, never behind
    out += [f"sequence {n} is behind" for n, v in want["sequences"].items() if got["sequences"].get(n, -1) < v]
    for kind, items in want["schema"].items():
        for word, extra in (("missing", set(items) - set(got["schema"][kind])), ("unexpected", set(got["schema"][kind]) - set(items))):
            out += [f"{kind} {word}: {re.sub(r'\s+', ' ', x)[:120]}" for x in sorted(extra)]
    if want["migrations"] != got["migrations"]:
        out.append("the list of applied migrations")
    return out


# ---------- making a copy ----------

def create(to, recipient, url=None, store=None):
    """Make one copy under `to`. Returns (its folder, problems): images that could not be copied are named, never skipped
    silently, and do not stop the rest from being saved."""
    url, store = url or config.OWNER_DATABASE_URL, store or storage.backend()
    to = pathlib.Path(to)
    to.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    done = to / f"ehr-{now:%Y%m%dT%H%M%S}Z"
    work = to / (done.name + ".partial")   # only a finished copy gets the real name
    if done.exists():
        raise BackupError(f"{done.name} exists already")
    work.mkdir(mode=0o700)
    try:
        with psycopg.connect(url) as conn:
            _same_version(conn, "pg_dump")
            conn.isolation_level, conn.read_only = psycopg.IsolationLevel.REPEATABLE_READ, True
            before = counters(conn)
            snap = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
            arg, env = _pg(url)
            dump = subprocess.Popen([_tool("pg_dump"), "--format=custom", "--no-owner", f"--snapshot={snap}", arg],
                                    stdout=subprocess.PIPE, env=env)
            try:
                with Sealed(work / "database.age", recipient) as f:
                    shutil.copyfileobj(dump.stdout, f, CHUNK)
            except BaseException:
                dump.kill()
                raise
            finally:
                dump.stdout.close()
                code = dump.wait()
            if code:
                raise BackupError("pg_dump failed (its message is above)")
            manifest = {"format": FORMAT, "made_at": now.isoformat(timespec="seconds"), "database_sha256": f.sha.hexdigest(),
                        **fingerprint(conn), "sequences": before}
            rows = conn.execute("SELECT object_key, preview_key, sha256, content_type FROM imaging_instances "
                                "WHERE status = ANY(%s) ORDER BY object_key", (list(KEPT),)).fetchall()
        images, problems, removed = {}, [], []
        with Sealed(work / "images.age", recipient) as f, tarfile.open(fileobj=f, mode="w|") as tar:
            for original, preview, sha, ctype in rows:
                for key, want, kind in ((original, sha, ctype), (preview, None, "image/png")):
                    if key is None:
                        continue
                    try:
                        data = store.get(key)
                    except storage.ObjectMissing as exc:
                        if _removed_since(url, key):   # by a person, while the copy ran: not a fault, but the copy's rows still name it
                            removed.append(key)
                        else:
                            problems.append(f"image {key}: {exc}")
                        continue
                    except storage.StorageError as exc:
                        problems.append(f"image {key}: {exc}")
                        continue
                    got = hashlib.sha256(data).hexdigest()
                    if want and got != want:
                        problems.append(f"image {key}: the stored file is not the one that was uploaded")
                    member = tarfile.TarInfo(key)
                    member.size = len(data)
                    tar.addfile(member, _bytes(data))
                    images[key] = [got, kind]
        manifest |= {"images": images, "problems": problems, "removed": removed}
        with Sealed(work / "manifest.age", recipient) as f:
            f.write(json.dumps(manifest).encode())
        for p in work.iterdir():   # on the disk, not only in the operating system's memory
            with open(p, "rb") as g:
                os.fsync(g.fileno())
        work.rename(done)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)   # our own unfinished folder
        raise
    return done, problems


def _bytes(data):
    import io
    return io.BytesIO(data)


def _removed_since(url, key):
    with psycopg.connect(url) as conn:
        return conn.execute("SELECT 1 FROM imaging_instances WHERE %s IN (object_key, preview_key) AND status = 'deleted'", (key,)).fetchone()


# ---------- getting it back ----------

def read_manifest(src, identity) -> dict:
    with Opened(pathlib.Path(src) / "manifest.age", identity) as f:
        raw = f.read()
    m = json.loads(raw)
    if m.get("format") != FORMAT:
        raise BackupError("this copy was made by another version of the tool")
    newer = set(m["migrations"]) - {f.name for f in migrate.DIR.glob("*.sql")}
    if newer:
        raise BackupError(f"this copy is from a newer version of the EHR (it has {min(newer)}): restore it with that version")
    return m


def _closed(conn, name):
    """Keep the EHR out until the copy is checked and made safe. A failed restore stays closed."""
    for role in ROLES:   # roles belong to the server, not to the database, so a new server has none. No password: set one.
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOBYPASSRLS").format(sql.Identifier(role)))
            print(f"created the database user {role} WITHOUT a password: ALTER ROLE {role} PASSWORD '...' before starting the EHR")
        r = conn.execute("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        if r[0]:
            raise BackupError(f"the database user {role} on this server can bypass the clinic separation: fix it first")
    conn.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
    for role in ROLES:
        if conn.execute("SELECT has_database_privilege(%s, %s, 'CONNECT')", (role, name)).fetchone()[0]:
            raise BackupError(f"cannot keep {role} out of {name} during the restore: restore as the owner of that database")
    if conn.execute("SELECT 1 FROM pg_stat_activity WHERE datname = %s AND usename = ANY(%s)", (name, list(ROLES))).fetchone():
        raise BackupError("the EHR is connected to that database: stop it first")


def restore(src, identity, url, store=None):
    """Restore the copy `src` into the EMPTY database `url` and its images into `store` (None = check them only).
    Raises BackupError if the database is not exactly what was copied (and leaves it closed to the EHR). Returns
    (manifest, problems): images that are missing or damaged do not stop a clinic from getting its records back."""
    src = pathlib.Path(src)
    m = read_manifest(src, identity)
    _probe(store)
    name = conninfo.conninfo_to_dict(url).get("dbname", "")
    with psycopg.connect(url, autocommit=True) as conn:
        _same_version(conn, "pg_restore")
        if conn.execute("SELECT 1 FROM pg_class WHERE relnamespace = 'public'::regnamespace LIMIT 1").fetchone():
            raise BackupError(f"{name} is not empty: restore into a new, empty database (nothing is ever overwritten)")
        _closed(conn, name)
    arg, env = _pg(url)
    load = subprocess.Popen([_tool("pg_restore"), "--no-owner", "--exit-on-error", "--single-transaction", arg],
                            stdin=subprocess.PIPE, env=env)
    with Opened(src / "database.age", identity) as f:
        try:
            while data := f.read(CHUNK):
                load.stdin.write(data)
            load.stdin.close()
        except BrokenPipeError:
            pass   # pg_restore stopped: its exit code decides below
        if load.wait():
            f.close()   # a damaged file explains it better
            raise BackupError("pg_restore failed (its message is above)")
    if f.sha.hexdigest() != m["database_sha256"]:
        raise BackupError("database.age does not belong to this copy")
    with psycopg.connect(url) as conn:
        diff = differences(m, fingerprint(conn))
    if diff:
        raise BackupError("the restored database differs from the original: " + "; ".join(diff[:20]))

    problems = images(src, identity, m, store)
    migrate.migrate(url)   # an older copy catches up with this version of the EHR
    with psycopg.connect(url) as conn:
        _make_safe(conn, m["made_at"], len(problems))
        conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO PUBLIC").format(sql.Identifier(name)))   # open
    return m, problems


def _probe(store):
    """Before anything is touched: a file that cannot exist must be "not there", and one must go in and out again."""
    if store is not None:
        if config.mode() == "production" and not store.production_ready:
            raise BackupError("the image store is not one for real patients: set the IMAGING_* variables as for the EHR itself")
        key = storage.key_for(uuid.uuid4(), uuid.uuid4(), "original")
        try:
            try:
                store.get(key)
            except storage.ObjectMissing:
                pass
            store.put(key, b"probe", "image/png")
            store.delete(key)
        except storage.StorageError as exc:
            raise BackupError(f"the image store does not work: {exc} (S3: the credentials also need s3:ListBucket, "
                              "or a missing file looks like a forbidden one)") from None


def images(src, identity, m, store, skip=()):
    """Every image is hashed; with a store, also written (never over a different file) and read back. A damaged file
    gives back the images before the damage; the others are named."""
    want, seen = m["images"], set()
    problems = [f"already lost when the copy was made: {p}" for p in m["problems"]] + \
        [f"image {key}: removed by a person while the copy was made; its entry is back, its file is not" for key in m.get("removed", [])]
    try:
        with Opened(pathlib.Path(src) / "images.age", identity) as f, tarfile.open(fileobj=f, mode="r|") as tar:
            for member in tar:
                if member.name in skip:
                    continue
                _image(member.name, tar.extractfile(member).read(), want, store, problems)
                seen.add(member.name)
    except (BackupError, tarfile.TarError) as exc:
        problems.append(f"images.age is damaged or cut short: {exc}")
    return problems + [f"image {key}: missing from the copy" for key in sorted(want.keys() - seen)]


def _image(key, data, want, store, problems):
    sha, kind = want.get(key, (None, None))
    if hashlib.sha256(data).hexdigest() != sha:
        problems.append(f"image {key}: not the file that was copied")
        return
    if store is None:
        return
    try:
        try:
            there = store.get(key)
        except storage.ObjectMissing:
            store.put(key, data, kind)
            there = store.get(key)
        if there != data:
            problems.append(f"image {key}: another file is already in the image store under this name; it was left alone")
    except storage.StorageError as exc:
        problems.append(f"image {key}: {exc}")


def images_again(src, identity, url, store):
    """After a restore whose image store failed. Only files the restored database still wants: people may have removed images since."""
    m = read_manifest(src, identity)
    _probe(store)
    with psycopg.connect(url) as conn:
        wanted = {k for row in conn.execute("SELECT object_key, preview_key FROM imaging_instances WHERE status = ANY(%s)", (list(KEPT),)) for k in row}
    skip = m["images"].keys() - wanted
    m["images"] = {k: v for k, v in m["images"].items() if k in wanted}
    return len(m["images"]), images(src, identity, m, store, skip)


HELD = ("Records were restored from a copy made before this claim's result was known: it may have been sent already. "
        "Check at the clearinghouse before sending it again.")


def _make_safe(conn, made_at, lost_images):
    """The copy is old and the world has moved on (see the module notes). One transaction."""
    conn.execute("UPDATE ambient_sessions SET snapshot = NULL, row_version = row_version + 1, "
                 "state = CASE WHEN state IN ('recording', 'paused', 'stopped') THEN 'closed' ELSE state END, "
                 "ended_at = coalesce(ended_at, now()), end_reason = coalesce(end_reason, 'expired') "
                 "WHERE snapshot IS NOT NULL OR state IN ('recording', 'paused')")
    conn.execute("SELECT session_end(session_id, 'logout_all') FROM auth_sessions WHERE revoked_at IS NULL")
    conn.execute("UPDATE saves SET answer = NULL")      # kept for minutes only
    conn.execute("DELETE FROM signin_codes")   # a one-time code used or withdrawn since the copy would work again
    held = conn.execute("UPDATE billing_claims b SET clearinghouse_status = 'error', lease_until = NULL, status_detail = %(why)s, "
                        "last_error = %(why)s, last_attempt_at = coalesce(last_attempt_at, now()) FROM encounters e "
                        "WHERE e.encounter_id = b.encounter_id AND b.clearinghouse_status IN ('pending', 'queued', 'submitting') "
                        "RETURNING b.clinic_id, e.patient_id, b.encounter_id, b.claim_id", {"why": HELD}).fetchall()
    for clinic, patient, encounter, claim in held:
        conn.execute("INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, detail) VALUES "
                     "(%s, %s, %s, 'claim-rejected', 'Claim held after a restore: was it sent?', 'biller', %s)", (clinic, patient, encounter, HELD))
        conn.execute("INSERT INTO audit_logs (clinic_id, action, table_name, record_id, detail) VALUES (%s, 'CLAIM', 'billing_claims', %s, %s)",
                     (clinic, str(claim), Jsonb({"to": "error", "failure": "restored"})))
    conn.execute("UPDATE second_claims SET status = 'error', lease_until = NULL, sent_at = now(), status_detail = %s WHERE status IN ('pending', 'submitting')", (HELD,))      # on the Claims page
    # A visit signed after the copy was made is open again here, and signing it again would send its claim a second time.
    conn.execute("UPDATE clinics SET auto_submit_clean_claims = false")
    # interchange control numbers used since the copy must not be used again: clearinghouses refuse repeats
    conn.execute("SELECT setval('x12_control_seq', nextval('x12_control_seq') + 1000000)")
    since = f"The records were restored from a copy made {made_at[:16].replace('T', ' ')} UTC. Everything entered or changed after that is missing. "
    for (clinic,) in conn.execute("SELECT clinic_id FROM clinics").fetchall():
        for role, title, what in (
                ("admin", "Records restored: check accounts and removed images",
                 "Accounts closed or roles changed since then are back as they were, and so are images removed since then: repeat those changes. "
                 "Passwords and phones are the ones of that day: reset every sign-in again that was reset since then. "
                 "Visits, bookings and tasks since then have to be entered again. Until your biller is sure nothing is billed twice, every new claim "
                 "waits for review (the database owner turns this off: clinics.auto_submit_clean_claims)."
                 + (f" {lost_images} image file(s) could not be restored; the restore's output names them." if lost_images else "")),
                ("biller", "Records restored: check before sending any claim",
                 "A claim shown here as waiting for review, rejected or in error may have been sent since then. A visit signed since then is open again, "
                 "so signing it makes a second claim. Compare with the clearinghouse before sending; every new claim waits for you. "
                 "Payer answers and patient payments since then have to be entered again."),
                ("provider", "Records restored: check your latest visits",
                 "Notes signed since then are not here, and a visit you finished may be open again. Its claim may be with the payer already: tell your biller "
                 "when you sign it again. If a patient withdrew consent to a recording since then, withdraw it again: the draft made from it is back.")):
            conn.execute("INSERT INTO tasks (clinic_id, kind, title, role, detail, urgent) VALUES (%s, 'system', %s, %s, %s, true)",
                         (clinic, title, role, since + what))
        conn.execute("INSERT INTO audit_logs (clinic_id, action, table_name, record_id, detail) VALUES (%s, 'ADMIN', 'clinics', %s, %s)",
                     (clinic, str(clinic), Jsonb({"event": "restored_from_backup", "made_at": made_at, "claims_held": len([h for h in held if h[0] == clinic])})))


_wait = {"now": False, "asked": False}


@contextlib.contextmanager
def _finish_first():
    """A stop that arrives in here takes effect at the end of the block: an interrupted CREATE DATABASE would still be
    carried out by the server, after we had looked for something to clean up."""
    _wait.update(now=True, asked=False)
    try:
        yield
    finally:
        _wait["now"] = False
    if _wait["asked"]:
        raise KeyboardInterrupt


def drill(src, identity, url=None):
    """Restore for real into a throwaway database on the server of `url`, check everything, drop it again."""
    url = url or config.OWNER_DATABASE_URL
    name = "ehr_drill_" + secrets.token_hex(6)
    with psycopg.connect(url, autocommit=True) as conn:
        left = [n for (n,) in conn.execute("SELECT datname FROM pg_database WHERE datname LIKE 'ehr\\_drill\\_%'")]
        if left:   # patient records in a database nobody looks after
            raise BackupError(f"an earlier drill was cut off and left {', '.join(left)} (or one is still running): drop it first")
        try:
            with _finish_first():
                conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
            return restore(src, identity, conninfo.make_conninfo(url, dbname=name))
        finally:
            with _finish_first():
                conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.backup", description="Encrypted copies of the EHR, and restoring them.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="make a copy (OWNER_DATABASE_URL and the IMAGING_* store)")
    c.add_argument("--to", required=True)
    c.add_argument("--recipient", default=os.environ.get("BACKUP_RECIPIENT"), help="age public key (or BACKUP_RECIPIENT)")
    for cmd, text in (("drill", "restore into a throwaway database on OWNER_DATABASE_URL's server and drop it"),
                      ("restore", "restore into an empty database and the IMAGING_* store")):
        p = sub.add_parser(cmd, help=text)
        p.add_argument("--from", dest="src", required=True)
        p.add_argument("--identity", required=True, help="file with the age private key")
        if cmd == "restore":
            p.add_argument("--images-only", action="store_true", help="only put back image files that are missing in the store "
                           "(after a restore whose image store failed)")
    a = ap.parse_args(argv)
    stops = [s for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT) if signal.getsignal(s) != signal.SIG_IGN]   # nohup stays nohup

    def stopped(*_):   # by a scheduler or a closed terminal: clean up like after an error, and let nothing interrupt that
        for s in stops:
            signal.signal(s, signal.SIG_IGN)
        if _wait["now"]:
            _wait["asked"] = True
        else:
            raise KeyboardInterrupt
    before = {s: signal.signal(s, stopped) for s in stops}
    try:
        if a.cmd == "create":
            if not a.recipient:
                raise BackupError("--recipient (or BACKUP_RECIPIENT) is needed: copies are never made without encryption")
            folder, problems = create(a.to, a.recipient)
            print("copy made:", folder)
        else:
            if a.cmd == "drill":
                m, problems = drill(a.src, a.identity)
            else:   # from the environment: a password on the command line is visible to every user of the machine
                url = os.environ.get("RESTORE_DATABASE_URL")
                if not url:
                    raise BackupError("set RESTORE_DATABASE_URL to the owner's URL of a new, empty database")
                if a.images_only:
                    n, problems = images_again(a.src, a.identity, url, storage.backend())
                    print(f"{n} image files checked" + ("" if problems else ", all there"))
                    return _report(problems)
                m, problems = restore(a.src, a.identity, url, storage.backend())
            what = f"the copy of {m['made_at']}: {sum(n for n, _ in m['tables'].values())} rows in {len(m['tables'])} tables came back identical"
            print(f"RECORDS ONLY, some images are missing (listed as PROBLEM). {what}" if problems else
                  f"{'drill passed' if a.cmd == 'drill' else 'restored'}, {what}, and so did all {len(m['images'])} image files")
    except KeyboardInterrupt:
        print("FAILED: stopped", file=sys.stderr)
        return 1
    except (BackupError, storage.StorageError) as exc:
        print("FAILED:", exc, file=sys.stderr)
        return 1
    except psycopg.Error as exc:
        print("FAILED: database:", type(exc).__name__, exc.sqlstate or "", str(exc).splitlines()[0] if config.mode() != "production" else "", file=sys.stderr)
        return 1
    finally:
        for s, h in before.items():
            signal.signal(s, h)
    return _report(problems)


def _report(problems):
    for p in problems:
        print("PROBLEM:", p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
