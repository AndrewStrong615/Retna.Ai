"""Billing worker: signed claim -> X12 837P -> clearinghouse. Run: python -m app.worker
Each pass also retries the imaging storage cleanup queue (app/imaging_cleanup.py): files of removed images that the
store has not yet confirmed deleted.

The work list is the database, not Redis (migration 008, a transactional outbox): a claim committed as 'pending' (or
'queued') IS the job. The worker asks Postgres which claims are due (claim_jobs_due) and works each one under that
clinic's RLS. Redis (REDIS_URL) is only a wake-up nudge sent after signing so the claim goes out within a second; if
Redis is down the worker still finds the claim at its next poll (POLL_SECONDS), and the claim never depends on the push.

One attempt = three short steps, so a submission is never repeated by accident:
  1. lease  (one transaction, claim row locked): pending/queued and due -> 'submitting', attempts + 1, lease_until.
  2. send   (no transaction open): build nothing new, hand the 837 to the clearinghouse.
  3. record (one transaction): only if the claim is still 'submitting' with THIS attempt number, store the answer.
A worker that dies between 1 and 3 leaves the claim 'submitting'; when the lease runs out the claim becomes 'error'
with a biller task ("check the clearinghouse before resubmitting"), because the file may have been received. Only a
clearinghouse.NotSent failure (certainly not received) is retried by the worker itself, with back-off, up to
MAX_ATTEMPTS; then it too becomes 'error' for a person. Every step writes one CLAIM audit row (ids, states, attempt).
"""
import json
import os
import time

from psycopg.types.json import Jsonb

from . import clearinghouse, coding, config, db, imaging_cleanup, insured, logsafe, x12

QUEUE = "claims"                                                 # Redis list used only as a wake-up signal
SAVES_SECONDS = 300    # how often the worker erases the kept answers of saves (saves_purge)
PURGE_SECONDS = 3600   # how often the worker deletes old ended sessions (session_purge)
POLL_SECONDS = float(os.environ.get("CLAIM_POLL_SECONDS", "10"))   # longest a claim waits when Redis is down
LEASE_SECONDS = int(os.environ.get("CLAIM_LEASE_SECONDS", "300"))  # a submit() must finish within this
MAX_ATTEMPTS = int(os.environ.get("CLAIM_MAX_ATTEMPTS", "5"))      # "not sent" retries before a person is asked
BACKOFF_SECONDS = float(os.environ.get("CLAIM_BACKOFF_SECONDS", "30"))  # 30 s, 60 s, 2 min, 4 min, ...

CLAIM_SQL = """
SELECT b.*, b.next_attempt_at <= now() AS due, b.lease_until < now() AS lease_over,
       e.date_of_service, e.patient_id, p.first_name, p.last_name, p.dob, p.sex,
       -- the insurer this claim belongs to; the chart's while it is the same one (its member ID may have been fixed) or none is set yet
       CASE WHEN chart THEN payer_key(p.insurance_payer_id) ELSE b.payer_id END AS insurance_payer_id,
       CASE WHEN chart AND NOT (b.frequency_code = '8' AND b.payer_id IS NOT NULL) THEN p.insurance_member_id ELSE b.member_id END AS insurance_member_id,
       CASE WHEN chart AND NOT (b.frequency_code = '8' AND b.payer_id IS NOT NULL) THEN p.insurance_holder ELSE b.plan_holder END AS insurance_holder, c.name AS clinic_name, c.npi AS clinic_npi, c.tax_id, c.address_line,
       c.city, c.state, c.zip, u.full_name AS provider_name, u.npi AS provider_npi
FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id)
JOIN patients p USING (patient_id, clinic_id) JOIN clinics c ON c.clinic_id = b.clinic_id
JOIN users u ON u.user_id = e.provider_id
-- both plans at one insurer: a claim to the plan that the chart names second now stays with that plan
CROSS JOIN LATERAL (SELECT b.payer_id IS NULL OR (b.payer_id IS NOT DISTINCT FROM payer_key(p.insurance_payer_id)
  AND NOT (b.payer_id IS NOT DISTINCT FROM payer_key(p.second_payer_id) AND payer_key(b.member_id) IS NOT DISTINCT FROM payer_key(p.second_member_id))) AS chart) i
WHERE b.claim_id = %s FOR UPDATE OF b"""


def _db():
    """The worker's own role (ehr_worker, migration 009): the only role that may list due claims across clinics
    (claim_jobs_due); every claim it reads or changes is still behind that clinic's RLS."""
    if not config.WORKER_DATABASE_URL:
        raise RuntimeError("WORKER_DATABASE_URL is not set (the billing worker connects as role ehr_worker)")
    if config.mode() == "production" and config.dev_credentials(config.WORKER_DATABASE_URL):
        raise RuntimeError("production cannot use the development password of ehr_worker: set a managed one "
                           "(ALTER ROLE ehr_worker PASSWORD ...) and put it in WORKER_DATABASE_URL")
    return config.WORKER_DATABASE_URL


def redis_client():
    import redis
    return redis.Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
                                  decode_responses=True, socket_timeout=POLL_SECONDS + 5)


def enqueue(clinic_id, claim_id, r=None):
    """Called after the sign/approve/resubmit transaction commits: nudge the worker. The claim is already durable as
    'pending'; if Redis is down nothing is lost, the worker's next poll picks it up."""
    try:
        (r or redis_client()).lpush(QUEUE, json.dumps({"clinic_id": str(clinic_id), "claim_id": str(claim_id)}))
    except Exception as exc:
        print("billing nudge not sent (Redis unavailable); the worker's poll will pick the claim up:", claim_id, logsafe.error(exc))
        return False
    with db.scoped(clinic_id, "") as conn:   # 'queued' = a worker was told; 'pending' = it will find it by polling
        conn.execute("UPDATE billing_claims SET clearinghouse_status = 'queued' WHERE claim_id = %s "
                     "AND clearinghouse_status = 'pending'", (claim_id,))
    return True


def _event(conn, claim_id, frm, to, attempt, table="billing_claims", **extra):
    """One CLAIM audit row per transition. No PHI: states, attempt number, the kind of failure."""
    conn.execute("INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail) "
                 "VALUES (current_clinic(), current_app_user(), 'CLAIM', %s, %s, %s)",
                 (table, str(claim_id), Jsonb({"from": frm, "to": to, "attempt": attempt, **extra})))


def _json(v):
    return Jsonb(v) if v else None


def _task(conn, c, title, detail):
    conn.execute("INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, detail) "
                 "VALUES (current_clinic(), %s, %s, 'claim-rejected', %s, 'biller', %s)",
                 (c["patient_id"], c["encounter_id"], title, detail))


def _fail(conn, c, attempt, detail, kind):
    """Stop: the claim becomes 'error' and a biller task says why. A person resubmits it."""
    conn.execute("UPDATE billing_claims SET clearinghouse_status = 'error', status_detail = %s, last_error = %s, "
                 "lease_until = NULL WHERE claim_id = %s", (detail, detail, c["claim_id"]))
    _event(conn, c["claim_id"], c["clearinghouse_status"], "error", attempt, failure=kind)
    _task(conn, c, "Claim error: needs a person", f"{detail} Fix the cause, then resend or correct it on the Claims page.")


def process(clinic_id, claim_id, house=None):
    """One attempt at one claim (see the module notes). Returns the claim's new status, or None if there was nothing
    to do (unknown, not due, already sent, waiting for review or for a person). The lease step locks the claim row,
    so two workers (or a job seen twice) never both start an attempt: the second waits, then finds it taken."""
    # 1. lease
    with db.scoped(clinic_id, "", _db()) as conn:
        c = conn.execute(CLAIM_SQL, (claim_id,)).fetchone()
        if not c:
            return None
        if c["clearinghouse_status"] == "submitting":
            if not c["lease_over"]:
                return None   # another worker is submitting it right now
            _fail(conn, c, c["attempts"], "The worker stopped during submission (attempt "
                  f"{c['attempts']}); the clearinghouse may or may not have received it. Check there before "
                  "resubmitting.", "lease expired")
            return "error"
        if c["clearinghouse_status"] not in ("pending", "queued") or not c["due"]:
            return None
        if not c["insurance_payer_id"]:   # taken off the chart after signing, or a claim from before migration 037
            to = "error" if c["last_attempt_at"] else "review"
            why = "Not sent: no insurance on file. Add " + ("the insurer that paid this claim to the patient's chart." if c["frequency_code"] == "8" else
                                                           "it to the patient's chart, or bill the patient.")
            conn.execute("UPDATE billing_claims SET clearinghouse_status = %s, status_detail = %s WHERE claim_id = %s", (to, why, claim_id))
            _event(conn, claim_id, c["clearinghouse_status"], to, c["attempts"], failure="no insurer")
            _task(conn, c, "Claim not sent: no insurance on file", why)
            return to
        # the drug was put on the claim for another insurer than the chart names now: whether this one is billed for it too is asked first
        if c["frequency_code"] != "8" and any(x.get("payer") not in (None, c["insurance_payer_id"]) for x in c["cpt_codes"] if "drug" in x):
            to = "error" if c["last_attempt_at"] else "review"
            why = "Not sent: the patient's insurer changed. Look at the drug on this claim again."
            conn.execute("UPDATE billing_claims SET clearinghouse_status = %s, status_detail = %s WHERE claim_id = %s", (to, why, claim_id))
            _event(conn, claim_id, c["clearinghouse_status"], to, c["attempts"], failure="insurer changed")
            _task(conn, c, "Claim not sent: insurer changed", why)
            return to
        # the last check before sending, asked after CLAIM_SQL has the lock: the payer's answer may just have been recorded
        if conn.execute("SELECT claim_outdated(b) AS x FROM billing_claims b WHERE claim_id = %s", (claim_id,)).fetchone()["x"] \
                or c["paid_amount"] is not None:   # decided, then resent before migration 017
            # tried before: 'error' makes the correction ask whether that first attempt arrived
            to = "error" if c["last_attempt_at"] else "review"
            why = "Not sent: the payer already answered a claim for this visit. Correct it so that it names the payer's number, or close it."
            conn.execute("UPDATE billing_claims SET clearinghouse_status = %s, status_detail = %s WHERE claim_id = %s",
                         (to, why, claim_id))
            _event(conn, claim_id, c["clearinghouse_status"], to, c["attempts"], failure="outdated")
            _task(conn, c, "Claim not sent: correct or close it", why)
            return to
        attempt = c["attempts"] + 1
        before = (c["payer_id"], c["member_id"], _json(c["plan_holder"]))   # put back if this attempt certainly does not arrive: an unsent claim follows the chart
        first, _, last = c["provider_name"].partition(" ")
        c.update(provider_first=first, provider_last=last or first)
        control = conn.execute("SELECT nextval('x12_control_seq')").fetchone()["nextval"]
        try:   # a claim that cannot be built (no coding set for its date, bad data) can never succeed: no retry
            c["fees"] = coding.resource(c["date_of_service"])["fees"]   # only for lines from before migration 041, which carry no charge
            # the insurer that comes after this one is named on the claim, so that this one can pass it on (Medicare does)
            plan, sure = insured.other(insured.chart(conn, c["patient_id"]), c["insurance_payer_id"], c["insurance_member_id"])
            c["second"] = plan if sure and c["frequency_code"] != "8" else None      # not sure: next year's plan is nobody's business here
            edi = x12.build_837p(c, control)
        except Exception as exc:
            _fail(conn, c, attempt, f"Claim could not be built: {str(exc)[:400]}", "build")
            return "error"
        conn.execute("UPDATE billing_claims SET clearinghouse_status = 'submitting', attempts = %s, "
                     "last_attempt_at = now(), lease_until = now() + make_interval(secs => %s), payer_id = %s, member_id = %s, plan_holder = %s WHERE claim_id = %s",
                     (attempt, LEASE_SECONDS, c["insurance_payer_id"], c["insurance_member_id"], _json(c["insurance_holder"]), claim_id))
        _event(conn, claim_id, c["clearinghouse_status"], "submitting", attempt)

    # 2. send (nothing locked, no transaction open)
    retry = ambiguous = None
    try:
        res = (house or clearinghouse.get()).submit(str(claim_id), edi)
    except clearinghouse.NotSent as exc:
        retry = str(exc)[:400] or "not sent"
    except Exception as exc:
        ambiguous = f"{type(exc).__name__}: {str(exc)[:400]}"

    # 3. record, only if this attempt still owns the claim
    with db.scoped(clinic_id, "", _db()) as conn:
        # the visit before its claim, as everywhere: an accepted claim marks the visit as billed, and a correction of the note at this moment holds the visit and wants the claim
        conn.execute("SELECT 1 FROM encounters WHERE encounter_id = (SELECT encounter_id FROM billing_claims WHERE claim_id = %s) FOR NO KEY UPDATE", (claim_id,))
        c = conn.execute(CLAIM_SQL, (claim_id,)).fetchone()
        if not c or c["clearinghouse_status"] != "submitting" or c["attempts"] != attempt:
            return None   # the lease ran out and the claim was handed to a person meanwhile: leave it to them
        if ambiguous:
            _fail(conn, c, attempt, f"Submission failed and may have reached the clearinghouse ({ambiguous}). "
                  "Check there before resubmitting.", "ambiguous")
            return "error"
        if retry:
            conn.execute("UPDATE billing_claims SET payer_id = %s, member_id = %s, plan_holder = %s, clearinghouse_status = 'pending', "
                         "lease_until = NULL WHERE claim_id = %s", (*before, claim_id))
            if attempt >= MAX_ATTEMPTS:
                _fail(conn, c, attempt, f"Not sent after {attempt} attempts; last: {retry}.", "gave up")
                return "error"
            wait = BACKOFF_SECONDS * 2 ** (attempt - 1)
            conn.execute("UPDATE billing_claims SET clearinghouse_status = 'pending', lease_until = NULL, "
                         "last_error = %s, status_detail = %s, next_attempt_at = now() + make_interval(secs => %s) "
                         "WHERE claim_id = %s", (retry, f"Not sent (attempt {attempt}): {retry}. Retrying automatically.",
                                                  wait, claim_id))
            _event(conn, claim_id, "submitting", "pending", attempt, failure="not sent", retry_in_s=wait)
            return "pending"
        conn.execute("UPDATE billing_claims SET clearinghouse_status = %s, clearinghouse_ref = %s, status_detail = %s, "
                     "ack_999 = %s, ack_277ca = %s, submitted_at = now(), lease_until = NULL WHERE claim_id = %s",
                     (res.status, res.reference, res.detail, res.ack_999, res.ack_277ca, claim_id))
        _event(conn, claim_id, "submitting", res.status, attempt)
        if res.status == "accepted":
            conn.execute("UPDATE encounters SET status = 'billed' WHERE encounter_id = %s", (c["encounter_id"],))
        elif res.status == "rejected":   # a person must see it, it never just sits in a status column
            _task(conn, c, "Claim rejected by clearinghouse",
                  f"{res.detail or ''} Correct it on the Claims page, or resend it if only the patient's details were wrong.".strip())
    return res.status


def process_second(clinic_id, second_id, house=None):
    """One attempt at a second insurer's claim (second_claims.py): the same three steps as process(). It shows on the Claims page, so it makes no tasks."""
    def put(conn, to, detail, attempt, frm="submitting", wait=0, **extra):
        conn.execute("UPDATE second_claims SET status = %s, status_detail = %s, lease_until = NULL, next_attempt_at = now() + make_interval(secs => %s), "
                     "sent_at = CASE WHEN %s IN ('submitted', 'accepted') OR %s THEN now() ELSE sent_at END WHERE second_id = %s", (to, detail, wait, to, extra.get("failure") in ("lease expired", "ambiguous"), second_id))
        if to != frm:
            _event(conn, second_id, frm, to, attempt, "second_claims", **extra)
        return to

    with db.scoped(clinic_id, "", _db()) as conn:
        s = conn.execute("SELECT claim_id FROM second_claims WHERE second_id = %s", (second_id,)).fetchone()
        c = s and conn.execute(CLAIM_SQL, (s["claim_id"],)).fetchone()      # the first insurer's claim is locked first, as everywhere
        s = c and conn.execute(f"SELECT s.*, s.next_attempt_at <= now() AS due, s.lease_until < now() AS lease_over, {insured.CORRECTING} AS correcting, "
                               "claim_stands(s.encounter_id, s.claim_id) AS stands, "
                               # since it was let go this insurer has got, or answered, another claim of the visit
                               "EXISTS (SELECT 1 FROM second_claims o WHERE o.encounter_id = s.encounter_id AND o.payer_id = s.payer_id AND o.second_id <> s.second_id AND greatest(o.sent_at, o.posted_at) > s.approved_at) OR "
                               "EXISTS (SELECT 1 FROM billing_claims o WHERE o.encounter_id = s.encounter_id AND o.payer_id = s.payer_id AND o.claim_id <> s.claim_id AND o.frequency_code <> '8' "
                               "AND greatest(o.last_attempt_at, o.posted_at) > s.approved_at) AS news FROM second_claims s JOIN billing_claims b USING (claim_id) "
                               "WHERE second_id = %s FOR UPDATE OF s", (second_id,)).fetchone()
        if not s or s["status"] not in ("pending", "submitting") or not (s["due"] if s["status"] == "pending" else s["lease_over"]):
            return None
        if s["status"] == "submitting":
            return put(conn, "error", "The worker stopped during submission; the clearinghouse may or may not have received it. Check there first.", s["attempts"], failure="lease expired")
        if s["correcting"]:
            put(conn, "pending", "Waits: the first insurer's claim is being corrected.", s["attempts"], "pending", 3600)
            return None
        if not s["stands"]:
            return put(conn, "review", "Not sent: the first insurer's claim was replaced or taken back.", s["attempts"], "pending", failure="outdated")
        if s["news"]:
            return put(conn, "review", f"Not sent: {s['payer_id']} has meanwhile got or answered another claim for this visit.", s["attempts"], "pending", failure="outdated")
        plan = insured.other(insured.chart(conn, c["patient_id"]), c["payer_id"], c["member_id"])[0]
        if not plan or (plan["payer"], insured.key(plan["member"]), plan["holder"]) != (s["payer_id"], insured.key(s["member_id"]), s["plan_holder"]):
            return put(conn, "review", "Not sent: the insurance on the patient's chart has changed. Send it again to use what the chart says now.", s["attempts"], "pending", failure="insurer changed")
        attempt = s["attempts"] + 1
        given, _, last = c["provider_name"].partition(" ")
        control = conn.execute("SELECT nextval('x12_control_seq')").fetchone()["nextval"]
        try:
            edi = x12.build_837p({**c, "provider_first": given, "provider_last": last or given, "fees": coding.resource(c["date_of_service"])["fees"], "claim_id": second_id,
                                  "insurance_payer_id": s["payer_id"], "insurance_member_id": s["member_id"], "insurance_holder": s["plan_holder"], "prior_auth_number": None,      # the first insurer's
                                  "original_ref": s["original_ref"], "frequency_code": "7" if s["original_ref"] else "1",
                                  "first": {"payer": c["payer_id"] or c["insurance_payer_id"], "member": c["member_id"] if c["payer_id"] else c["insurance_member_id"],
                                            "holder": c["plan_holder"] if c["payer_id"] else c["insurance_holder"], "paid": c["paid_amount"] or 0, "share": c["patient_responsibility"] or 0,
                                            "adjustment": c["adjustment"] or 0, "day": c["posted_at"].astimezone(conn.info.timezone), "number": c["payer_claim_number"]}}, control)
        except Exception as exc:
            return put(conn, "error", f"Claim could not be built: {str(exc)[:400]}", attempt, "pending", failure="build")
        conn.execute("UPDATE second_claims SET status = 'submitting', attempts = %s, lease_until = now() + make_interval(secs => %s) WHERE second_id = %s", (attempt, LEASE_SECONDS, second_id))
        _event(conn, second_id, "pending", "submitting", attempt, "second_claims")

    retry = ambiguous = None
    try:
        res = (house or clearinghouse.get()).submit(str(second_id), edi)
    except clearinghouse.NotSent as exc:
        retry = str(exc)[:400] or "not sent"
    except Exception as exc:
        ambiguous = f"{type(exc).__name__}: {str(exc)[:400]}"

    with db.scoped(clinic_id, "", _db()) as conn:
        s = conn.execute("SELECT * FROM second_claims WHERE second_id = %s FOR UPDATE", (second_id,)).fetchone()
        if s["status"] != "submitting" or s["attempts"] != attempt:
            return None
        if ambiguous:
            return put(conn, "error", f"Submission failed and may have reached the clearinghouse ({ambiguous}). Check there first.", attempt, failure="ambiguous")
        if retry and attempt >= MAX_ATTEMPTS:
            return put(conn, "error", f"Not sent after {attempt} attempts; last: {retry}.", attempt, failure="gave up")
        if retry:
            return put(conn, "pending", f"Not sent (attempt {attempt}): {retry}. Retrying automatically.", attempt, wait=BACKOFF_SECONDS * 2 ** (attempt - 1), failure="not sent")
        return put(conn, res.status, " ".join(x for x in (res.detail, res.reference and f"Clearinghouse number {res.reference}.") if x), attempt)


def system_task(clinic_id, title, detail):
    """A job failed outside any one claim (e.g. the database was down): admin's system queue. One open task per
    title, so a job retried every few seconds does not flood the queue."""
    try:
        with db.scoped(clinic_id, "", _db()) as conn:
            conn.execute("INSERT INTO tasks (clinic_id, kind, title, role, detail) SELECT current_clinic(), 'system', "
                         "%s, 'admin', %s WHERE NOT EXISTS (SELECT 1 FROM tasks WHERE kind = 'system' AND status = 'open' "
                         "AND title = %s)", (title, detail[:500], title))
    except Exception as exc:
        print("could not record system task:", logsafe.error(exc))


def run_once(house=None, limit=50):
    """Work every claim that is due now, oldest first. Returns [(claim_id, outcome)]. A failure of one job (e.g.
    the database went away mid-step) is logged and left for the next pass: the claim is still in the database."""
    with db.connect(_db()) as conn, conn.transaction():
        jobs = [(process, j["clinic_id"], j["claim_id"]) for j in conn.execute("SELECT * FROM claim_jobs_due(%s)", (limit,)).fetchall()] + \
               [(process_second, j["clinic_id"], j["second_id"]) for j in conn.execute("SELECT * FROM second_jobs_due(%s)", (limit,)).fetchall()]
    out = []
    for work, clinic, claim in jobs:
        try:
            out.append((str(claim), work(clinic, claim, house)))
        except Exception as exc:
            print("retry later:", claim, logsafe.error(exc))
            system_task(clinic, f"Billing job for claim {claim} failed, retrying", str(exc))
            out.append((str(claim), None))
    return out


def wait_for_nudge(r):
    """Sleep until a claim is signed (Redis nudge) or POLL_SECONDS pass. Without Redis: just sleep."""
    try:
        if r.blpop(QUEUE, timeout=POLL_SECONDS):
            r.delete(QUEUE)   # one pass handles every due claim; older nudges are redundant
        return True
    except Exception as exc:
        print("Redis unavailable, polling the database every", POLL_SECONDS, "s:", logsafe.error(exc))
        time.sleep(POLL_SECONDS)
        return False


def purge_ambient(url=None) -> int:
    """Erase the stored transcript of every ambient session past its expiry (definer function, worker role only)."""
    with db.connect(url or _db()) as conn, conn.transaction():
        return conn.execute("SELECT ambient_purge() AS n").fetchone()["n"]


def purge_spoken_words(url=None) -> int:
    """Erase dictated words that got into no note within a day (definer function, worker role only; migration 050)."""
    with db.connect(url or _db()) as conn, conn.transaction():
        return conn.execute("SELECT spoken_words_purge() AS n").fetchone()["n"]


def purge_assistant_kept(url=None) -> int:
    """Erase the visit assistant's reminders and "seen" lines older than a day (definer function, worker role only; migration 058)."""
    with db.connect(url or _db()) as conn, conn.transaction():
        return conn.execute("SELECT assistant_kept_purge() AS n").fetchone()["n"]


def purge_saves(url=None) -> int:
    """Erase the repeated answers of saves older than 10 minutes (definer function, worker role only; migration 055)."""
    with db.connect(url or _db()) as conn, conn.transaction():
        return conn.execute("SELECT saves_purge() AS n").fetchone()["n"]


def run():
    _db()   # refuse to start without the worker's own database role
    r = redis_client()
    print("billing worker: polling Postgres every", POLL_SECONDS, "s, woken early by Redis when available")
    purged_at = saves_at = 0.0
    while True:
        if time.time() - purged_at > PURGE_SECONDS:   # session retention (migration 012); never blocks billing
            try:
                with db.connect(_db()) as conn, conn.transaction():
                    n = conn.execute("SELECT session_purge() AS n").fetchone()["n"]
                print("session purge: removed", n, "ended sessions older than 30 days")
                purged_at = time.time()
            except Exception as exc:
                print("session purge failed, will retry:", type(exc).__name__)
            try:   # ambient transcripts past AMBIENT_RETENTION_HOURS (migration 016); the API refuses them already
                print("ambient purge: erased", purge_ambient(), "expired ambient session transcripts")
            except Exception as exc:
                print("ambient purge failed, will retry:", type(exc).__name__)
            try:
                print("spoken words purge: erased", purge_spoken_words(), "dictations that got into no note within a day")
            except Exception as exc:
                print("spoken words purge failed, will retry:", type(exc).__name__)
            try:
                print("assistant purge: erased", purge_assistant_kept(), "reminders and seen lines older than a day")
            except Exception as exc:
                print("assistant purge failed, will retry:", type(exc).__name__)
        if time.time() - saves_at > SAVES_SECONDS:
            saves_at = time.time()
            try:
                purge_saves()
            except Exception as exc:
                print("saves purge failed, will retry:", type(exc).__name__)
        try:
            done = run_once()
            files = imaging_cleanup.run_due(_db())   # removed images' files still to delete from storage (migration 014)
        except Exception as exc:   # database unreachable: nothing was lost, try again shortly
            print("database unavailable, retrying:", logsafe.error(exc))
            time.sleep(POLL_SECONDS)
            continue
        if files:
            print("imaging cleanup:", sum(v == "done" for v in files.values()), "deleted,",
                  sum(v == "pending" for v in files.values()), "still pending")
        if not any(outcome for _, outcome in done):   # nothing moved: wait instead of spinning
            wait_for_nudge(r)


if __name__ == "__main__":
    run()
