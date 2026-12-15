"""Deleting removed images' files from object storage, reliably (migration 014, table imaging_object_cleanup).

A removed image (or a failed upload) keeps its database row as clinical history; the bytes must leave storage. The
database writes one cleanup job per stored object IN THE SAME TRANSACTION as the status change (trigger
imaging_queue_cleanup), so no crash or restart can lose one. Then:
  - the API tries the new jobs at once, after its transaction commits (run_clinic(..., ids=...)), and reports
    truthfully: "file deleted from storage" only when every job of the image is 'done';
  - the worker (app.worker, role ehr_worker) retries every pending job that is due (run_due), with back-off
    (BACKOFF_SECONDS doubling, at most MAX_BACKOFF_SECONDS), forever: a deleted patient image is never left behind
    silently. After ALERT_AFTER failed attempts an admin task is opened (one open task per clinic), and admins can
    list the queue and retry it now (GET / POST /imaging/cleanup).
Deleting is idempotent: S3 DeleteObject and the local store both treat a missing object as deleted, so a job tried
twice (two workers, a retry after an unclear failure) is harmless. 'done' is written only after the store answered.
Failures are recorded as the kind of error only (no object keys, no patient data).
"""
import os

from . import db, storage

BACKOFF_SECONDS = float(os.environ.get("IMAGING_CLEANUP_BACKOFF_SECONDS", "30"))   # 30 s, 1 min, 2 min, ...
MAX_BACKOFF_SECONDS = float(os.environ.get("IMAGING_CLEANUP_MAX_BACKOFF_SECONDS", "3600"))
ALERT_AFTER = int(os.environ.get("IMAGING_CLEANUP_ALERT_AFTER", "3"))
ALERT_TITLE = "Image files waiting to be deleted from storage"


def _attempt(store, key):
    """None if the store confirmed the delete, else the kind of failure (never the key or the message's details)."""
    try:
        store.delete(key)
        return None
    except storage.StorageError as exc:
        return f"storage: {str(exc).split('(')[0].strip()[:80]}"
    except Exception as exc:   # anything unexpected: still a failure to retry, never a success
        return f"unexpected: {type(exc).__name__}"


def run_clinic(clinic_id, user_id="", dsn=None, ids=None, limit=50, now=False):
    """Try this clinic's pending jobs: the given ids (right after a removal, or an admin's retry with now=True), else
    every job that is due. Returns {cleanup_id: 'done' | 'pending'}. Each result is recorded in its own short
    transaction; nothing is held open while the store is called."""
    with db.scoped(clinic_id, user_id, dsn) as conn:
        jobs = conn.execute(
            "SELECT cleanup_id, object_key, attempts FROM imaging_object_cleanup WHERE status = 'pending' "
            "AND (%s::uuid[] IS NULL OR cleanup_id = ANY(%s::uuid[])) AND (%s OR next_attempt_at <= now()) "
            "ORDER BY created_at LIMIT %s",
            (ids, ids, bool(ids) or now, limit)).fetchall()
    if not jobs:
        return {}
    try:
        store = storage.backend()
    except storage.StorageError as exc:
        store, config_error = None, f"storage: {str(exc)[:80]}"
    out = {}
    for j in jobs:
        err = _attempt(store, j["object_key"]) if store else config_error
        n = j["attempts"] + 1
        with db.scoped(clinic_id, user_id, dsn) as conn:
            if err is None:
                conn.execute("UPDATE imaging_object_cleanup SET status = 'done', done_at = now(), attempts = %s, "
                             "last_attempt_at = now(), last_error = NULL WHERE cleanup_id = %s AND status = 'pending'",
                             (n, j["cleanup_id"]))
                out[j["cleanup_id"]] = "done"
                continue
            wait = min(BACKOFF_SECONDS * 2 ** (n - 1), MAX_BACKOFF_SECONDS)
            row = conn.execute(
                "UPDATE imaging_object_cleanup SET attempts = %s, last_attempt_at = now(), last_error = %s, "
                "next_attempt_at = now() + make_interval(secs => %s) WHERE cleanup_id = %s AND status = 'pending' "
                "RETURNING alerted", (n, err[:200], wait, j["cleanup_id"])).fetchone()
            out[j["cleanup_id"]] = "pending"
            if row and n >= ALERT_AFTER and not row["alerted"]:
                conn.execute("UPDATE imaging_object_cleanup SET alerted = true WHERE cleanup_id = %s", (j["cleanup_id"],))
                conn.execute(
                    "INSERT INTO tasks (clinic_id, kind, title, role, detail) SELECT current_clinic(), 'system', %s, "
                    "'admin', %s WHERE NOT EXISTS (SELECT 1 FROM tasks WHERE kind = 'system' AND status = 'open' "
                    "AND title = %s)",
                    (ALERT_TITLE, "Removed images' files could not be deleted from image storage after several "
                     "attempts. They are retried automatically; see GET /imaging/cleanup for the list and the kind of "
                     "error, fix the storage problem, then retry (POST /imaging/cleanup/retry).", ALERT_TITLE))
    return out


def run_due(dsn, limit=200):
    """Worker pass: every clinic's due jobs. Returns {cleanup_id: outcome}."""
    with db.connect(dsn) as conn, conn.transaction():
        due = conn.execute("SELECT * FROM imaging_cleanup_due(%s)", (limit,)).fetchall()
    by = {}
    for r in due:
        by.setdefault(r["clinic_id"], []).append(r["cleanup_id"])
    out = {}
    for clinic, ids in by.items():
        try:
            out.update(run_clinic(clinic, "", dsn, ids=ids, now=True))
        except Exception as exc:   # e.g. the database went away: the jobs are still pending, the next pass retries
            print("imaging cleanup: retry later:", type(exc).__name__)
    return out
