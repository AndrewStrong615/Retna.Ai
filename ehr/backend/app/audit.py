"""Read auditing. Writes are logged by database triggers (001_init.sql); reads cannot
fire triggers, so every query that returns PHI goes through read() below."""
import psycopg
from psycopg.types.json import Jsonb


def track(conn, reads: list):
    """Also remember this request's reads outside the transaction, so failed() can re-log them after a rollback."""
    conn._audit_reads = reads


def read(conn, table, rows, key):
    """Log one READ per returned record, in the same transaction, then return the rows."""
    if rows:
        pairs = [(table, str(r[key])) for r in rows]
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
                "VALUES (current_clinic(), current_app_user(), 'READ', %s, %s)", pairs)
        getattr(conn, "_audit_reads", []).extend(pairs)
    return rows


def event(conn, action, table, record_id, detail=None):
    """Log a named action (SIGN, AMEND, APPROVE, ADMIN) with non-PHI metadata: ids, counts, versions,
    endpoint. Never names, dates of birth or note text."""
    conn.execute("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail) "
                 "VALUES (current_clinic(), current_app_user(), %s, %s, %s, %s)",
                 (action, table, str(record_id), Jsonb(detail or {})))


def failed(user, request, exc, reads):
    """A request failed and its transaction was rolled back (its writes did not happen). Record, in a new transaction:
    the reads it made before failing (the data was read, and may be in the error message or have gone to the AI
    service) and one FAILED row with the route, path ids and status. No PHI: ids and status codes only."""
    from fastapi import HTTPException

    from . import db, logsafe
    # the status the caller gets: main._unusable answers 422, main._locked 409
    status = (exc.status_code if isinstance(exc, HTTPException) else 409 if isinstance(exc, psycopg.errors.CheckViolation)
              else 422 if logsafe.unusable(exc) else 500)
    route = getattr(request.scope.get("route"), "path", request.url.path)
    detail = {"method": request.method, "status": status, "path_params": dict(request.path_params)}
    if isinstance(exc, HTTPException) and isinstance(exc.detail, dict) and "scribe_error" in exc.detail:
        detail["scribe_error"] = exc.detail["scribe_error"]   # the masked dictation went to the AI service
    try:
        with db.scoped(user["clinic"], user["sub"]) as conn:
            if reads:
                with conn.cursor() as cur:
                    cur.executemany("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id) "
                                    "VALUES (current_clinic(), current_app_user(), 'READ', %s, %s)", reads)
            event(conn, "FAILED", "api", route, detail)
    except Exception as err:   # never hide the original error behind an audit failure
        print("audit of a failed request could not be written:", logsafe.error(err))
