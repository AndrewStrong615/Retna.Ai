"""Read auditing. Writes are logged by database triggers (001_init.sql); reads cannot
fire triggers, so every query that returns PHI goes through read() below."""
import contextlib
import re
import threading
import time

import psycopg
from psycopg.types.json import Jsonb

READ = ("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail) "
        "VALUES (current_clinic(), current_app_user(), 'READ', %s, %s, %s)")

# A screen left open asks for the same list again every 20 s (requests marked X-Aetheris-Background). Logging each answer
# buried the real views: thousands of rows a day per person who did nothing. So on the routes in REPEATED a background request
# logs a record only if this session has not been shown exactly the same content of it there within the last REPEAT_SECONDS.
# Anything new or changed, any other route, and everything a person asks for is always logged. Kept in this process only: after a restart, or
# in another process, it is logged once more, never less.
REPEAT_SECONDS = 1800
_shown: dict[tuple, tuple] = {}
_lock = threading.Lock()

# A page whose answer got lost asks again by itself (web/lib/api.ts), and every try is logged. All tries of one read carry the same number in this
# header, so that the report below can count them as one look: the first one's. Only tries this close together: a number used again
# later is a new look, so nobody can hide a look behind an old number.
READ_HEADER = "x-aetheris-read"
SAME_READ_SECONDS = 90


class Request:
    """What read() needs to know about the request a connection serves."""

    def __init__(self, session, route, background, number=None):
        self.session, self.route, self.background = session, route, background
        self.number = number if re.fullmatch("[0-9a-f]{16}", number or "") else None
        self.logged = {}
        self.a_line = False
        self.again = False
        self.reads = []   # outside the transaction, so failed() can log them again after a rollback

    def new(self, pairs, rows, key):
        if not self.again and (not self.background or self.route not in REPEATED):
            return pairs
        content = {}
        for r in rows:
            content[str(r[key])] = hash((content.get(str(r[key])), repr(r)))
        now, out = time.monotonic(), []
        with _lock:
            for table, record in pairs:
                k = (self.session, self.route, table, record)
                was, at = _shown.get(k, (None, 0))
                if was != content[record] or now - at >= REPEAT_SECONDS:
                    self.logged[k] = (content[record], now)
                    out.append((table, record))
        return out

    def committed(self):
        """The rows are safely stored: only now may a repeat be left out."""
        if not self.logged:
            return
        now = time.monotonic()
        with _lock:
            if len(_shown) > 200_000:
                for k in [k for k, (_, t) in _shown.items() if now - t >= REPEAT_SECONDS]:
                    del _shown[k]
            _shown.update(self.logged)

    def detail(self):
        return Jsonb({"route": self.route, **({"background": True} if self.background else {}), **({"line": True} if self.a_line else {}), **({"number": self.number} if self.number else {})})


def track(conn, request: Request | None):
    conn._audit_request = request


@contextlib.contextmanager
def a_line(conn):
    """What is read in here stands as one line on another patient's page: that is like a list, nobody opened this chart."""
    request = getattr(conn, "_audit_request", None) or Request(None, "part of a change", False)
    request.a_line = True
    try:
        yield
    finally:
        request.a_line = False


@contextlib.contextmanager
def again(conn):
    """What is read in here is read anew with every save of an open draft, and the open visit shows it already: the same unchanged record is logged once per
    REPEAT_SECONDS, session and route, like a screen that refreshes by itself."""
    request = getattr(conn, "_audit_request", None) or Request(None, "part of a change", False)
    request.again = True
    try:
        yield
    finally:
        request.again = False


@contextlib.contextmanager
def apart(conn):
    """A part of an answer that may fail by itself: its queries are undone, and what it logged as read was never stored, so the next look at it is logged again."""
    request = getattr(conn, "_audit_request", None)
    logged = dict(request.logged) if request else None
    try:
        with conn.transaction():
            yield
    except BaseException:
        if request:
            request.logged = logged
        raise


def read(conn, table, rows, key):
    """Log one READ per returned record with the route that showed it, in the same transaction, then return the rows."""
    if rows:
        request = getattr(conn, "_audit_request", None)
        pairs = list(dict.fromkeys((table, str(r[key])) for r in rows))   # a patient twice on a list was seen once
        if request:
            pairs = request.new(pairs, rows, key)
            request.reads.extend(pairs)
        detail = request.detail() if request else Jsonb({"route": "part of a change"})   # e.g. the study an upload answers with
        with conn.cursor() as cur:
            cur.executemany(READ, [(*p, detail) for p in pairs])
    return rows


def event(conn, action, table, record_id, detail=None):
    """Log a named action (SIGN, AMEND, APPROVE, ADMIN) with non-PHI metadata: ids, counts, versions,
    endpoint. Never names, dates of birth or note text."""
    conn.execute("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail) "
                 "VALUES (current_clinic(), current_app_user(), %s, %s, %s, %s)",
                 (action, table, str(record_id), Jsonb(detail or {})))


def failed(user, request, exc, tracked: Request | None):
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
            if tracked and tracked.reads:
                with conn.cursor() as cur:
                    cur.executemany(READ, [(*p, tracked.detail()) for p in tracked.reads])
            event(conn, "FAILED", "api", route, detail)
    except Exception as err:   # never hide the original error behind an audit failure
        print("audit of a failed request could not be written:", logsafe.error(err))


# ---------- who opened or changed one patient's chart ----------

# Every audited table that belongs to a patient: which record_id its audit rows carry, and how it leads to the patient.
_VISITS = "encounter_id IN (SELECT encounter_id FROM encounters WHERE patient_id = %(p)s)"
_STUDIES = "study_id IN (SELECT study_id FROM imaging_studies WHERE patient_id = %(p)s)"
# a chart that was joined into this one (join_charts.py): who opened it before, and what stayed behind on it
_JOINED = "SELECT other FROM chart_joins WHERE kept = %(p)s AND undone_at IS NULL"
_OWN = f"(patient_id = %(p)s OR patient_id IN ({_JOINED}))"
CHART = {"patients": ("patient_id", _OWN), "patient_corrections": ("correction_id", _OWN), "encounters": ("encounter_id", _OWN), "clinical_findings": ("encounter_id", _VISITS),
         "notes": ("note_id", _VISITS), "spoken_words": ("encounter_id", _VISITS), "assistant_kept": ("encounter_id", _VISITS), "physician_drafts": ("draft_id", _OWN), "prescriptions": ("rx_id", _VISITS),
         "billing_claims": ("claim_id", _VISITS), "second_claims": ("second_id", _VISITS), "patient_payments": ("payment_id", _OWN), "allergies": ("allergy_id", _OWN),
         "medications": ("med_id", _OWN), "treatments": ("treatment_id", _OWN), "letters": ("letter_id", _OWN), "papers": ("paper_id", _OWN), "visit_summaries": ("summary_id", _OWN), "record_copies": ("copy_id", _OWN), "patient_statements": ("statement_id", _OWN), "iop_targets": ("target_id", _OWN), "patient_calls": ("call_id", _OWN), "call_answers": ("answer_id", "call_id IN (SELECT call_id FROM patient_calls WHERE patient_id = %(p)s)"), "problems": ("problem_id", _OWN), "chart_reviews": ("review_id", _OWN),
         "eligibility_checks": ("check_id", _OWN), "prior_auths": ("auth_id", _OWN), "appointments": ("appointment_id", _OWN),
         "recalls": ("recall_id", _OWN), "next_time_notes": ("next_id", _OWN), "tasks": ("task_id", _OWN), "imaging_studies": ("study_id", _OWN),
         "chart_joins": ("join_id", "%(p)s IN (kept, other)"), "charts_apart": ("pair_id", "%(p)s IN (chart_a, chart_b)"),
         "imaging_series": ("series_id", _STUDIES), "imaging_instances": ("instance_id", _STUDIES), "imaging_reads": ("read_id", _STUDIES),
         # these three are logged under the recording's session id
         "ambient_sessions": ("session_id", _OWN), "ambient_finalizations": ("session_id", _VISITS), "ambient_identity_holds": ("session_id", _VISITS)}

# Routes that show many patients at once: the name was on a screen, nobody opened this chart.
LISTS = ("/patients", "/patients/search", "/encounters", "/encounters/unsigned", "/tasks", "/tasks/overlooked", "/appointments", "/appointments/to-move",
         "/recalls", "/calls", "/imaging/unread", "/claims", "/second-claims", "/balances", "/statements", "/chart-doubles", "/ask-all", "/encounters/{encounter_id}/move-words")
REPEATED = (*LISTS, "/encounters/{encounter_id}", "/encounters/{encounter_id}/spoken-words")   # the worklist's "up next" card fetches its visit with every refresh


def chart_access(conn, patient_id, days):
    """Per day and person: how often they opened the chart, had it on a screen that
    fetched it by itself (`shown`: the "up next" card, an open visit refreshing), saw the patient on a list, and what they changed. Days are the
    clinic's. READ rows from before migration 034 do not say which route showed them, so they are counted as `unknown`."""
    records = " UNION ALL ".join(f"SELECT '{t}' AS table_name, {key}::text AS record_id FROM {t} WHERE {where}" for t, (key, where) in CHART.items()) + \
        f" UNION ALL SELECT 'patients', other::text FROM ({_JOINED}) j"      # hidden from every query on patients
    return conn.execute(
        f"""WITH mine AS (SELECT DISTINCT * FROM ({records}) r),
        rows AS (SELECT a.*, CASE WHEN detail ? 'number' AND a.timestamp < min(a.timestamp) OVER same + make_interval(secs => %(same)s)
                                  THEN min(a.timestamp) OVER same ELSE a.timestamp END AS at,
                             CASE WHEN action <> 'READ' THEN 'changed' WHEN detail->>'route' = ANY(%(lists)s) OR detail->>'line' = 'true' THEN 'listed'
                                  WHEN detail->>'background' = 'true' THEN 'shown'
                                  WHEN detail ?| ARRAY['route', 'via'] THEN 'opened' ELSE 'unknown' END AS how
                 FROM audit_logs a JOIN mine USING (table_name, record_id)
                 WHERE a.clinic_id = current_clinic() AND a.timestamp > now() - make_interval(days => %(days)s)
                 WINDOW same AS (PARTITION BY a.user_id, detail->>'route', detail->>'number'))
        SELECT r.at::date AS day, r.user_id, u.full_name, u.role, min(r.timestamp) AS first_at, max(r.timestamp) AS last_at,
               -- one look at a chart is several requests and many rows: count the minutes in which it happened
               count(DISTINCT date_trunc('minute', r.at)) FILTER (WHERE how = 'opened') AS opened,
               count(DISTINCT date_trunc('minute', r.at)) FILTER (WHERE how = 'shown') AS shown,
               count(DISTINCT date_trunc('minute', r.at)) FILTER (WHERE how = 'listed') AS listed,
               count(DISTINCT date_trunc('minute', r.at)) FILTER (WHERE how = 'unknown') AS unknown,
               coalesce(array_agg(DISTINCT r.table_name) FILTER (WHERE how = 'changed'), '{{}}') AS changed
        FROM rows r LEFT JOIN users u USING (user_id)
        GROUP BY 1, 2, 3, 4 ORDER BY 1 DESC, last_at DESC""", {"p": patient_id, "days": days, "lists": list(LISTS), "same": SAME_READ_SECONDS}).fetchall()
