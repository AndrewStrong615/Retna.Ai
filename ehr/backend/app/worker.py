"""Billing worker: signed claim -> X12 837P -> clearinghouse. Run: python -m app.worker

Queue in Redis (REDIS_URL). Jobs move atomically from "claims" to "claims:processing" while being
worked on (BLMOVE), so a crash leaves them there instead of losing them; restart re-runs them.
Each job carries its clinic_id, and the worker reads the claim through RLS for that clinic only.
"""
import json
import os
import time

from . import clearinghouse, coding, db, x12

QUEUE, PROCESSING = "claims", "claims:processing"
CLAIM_SQL = """
SELECT b.*, e.date_of_service, e.patient_id, p.first_name, p.last_name, p.dob, p.sex, p.insurance_payer_id,
       p.insurance_member_id, c.name AS clinic_name, c.npi AS clinic_npi, c.tax_id, c.address_line,
       c.city, c.state, c.zip, u.full_name AS provider_name, u.npi AS provider_npi
FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id)
JOIN patients p USING (patient_id, clinic_id) JOIN clinics c ON c.clinic_id = b.clinic_id
JOIN users u ON u.user_id = e.provider_id WHERE b.claim_id = %s FOR UPDATE OF b"""


def redis_client():
    import redis
    return redis.Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
                                  decode_responses=True, socket_timeout=30)  # longer than the 5 s BLMOVE wait


def enqueue(clinic_id, claim_id, r=None):
    """Called after the sign transaction commits. If Redis is down the claim stays 'pending'."""
    try:
        (r or redis_client()).lpush(QUEUE, json.dumps({"clinic_id": str(clinic_id), "claim_id": str(claim_id)}))
    except Exception as exc:
        print("billing queue unavailable, claim stays pending:", claim_id, exc)
        return False
    with db.scoped(clinic_id, "") as conn:
        conn.execute("UPDATE billing_claims SET clearinghouse_status = 'queued' WHERE claim_id = %s "
                     "AND clearinghouse_status = 'pending'", (claim_id,))
    return True


def process(clinic_id, claim_id, house=None):
    """Build and submit one claim; record the outcome on the claim.
    The claim row is locked (FOR UPDATE) for the whole attempt, so two workers, or a job queued twice, can never
    submit it twice: the second one waits, then sees it is no longer pending and stops. 'error' is not retried
    here: a person resubmits it (the clearinghouse may have received a file before the error)."""
    with db.scoped(clinic_id, "") as conn:
        c = conn.execute(CLAIM_SQL, (claim_id,)).fetchone()
        if not c or c["clearinghouse_status"] not in ("pending", "queued"):
            return None   # unknown, already sent, in review, or failed and waiting for a person: never submit twice
        first, _, last = c["provider_name"].partition(" ")
        c.update(provider_first=first, provider_last=last or first)
        control = conn.execute("SELECT nextval('x12_control_seq')").fetchone()["nextval"]
        try:   # anything that goes wrong for THIS claim (no coding set for its date, adapter refused) is its error
            c["fees"] = coding.resource(c["date_of_service"])["fees"]
            edi = x12.build_837p(c, control)
            res = (house or clearinghouse.get()).submit(str(claim_id), edi)
            status, ref, detail, a999, a277 = res.status, res.reference, res.detail, res.ack_999, res.ack_277ca
        except Exception as exc:
            status, ref, detail, a999, a277 = "error", None, str(exc)[:500], None, None
        conn.execute("UPDATE billing_claims SET clearinghouse_status = %s, clearinghouse_ref = %s, "
                     "status_detail = %s, ack_999 = %s, ack_277ca = %s, "
                     "submitted_at = CASE WHEN %s = 'error' THEN submitted_at ELSE now() END WHERE claim_id = %s",
                     (status, ref, detail, a999, a277, status, claim_id))
        if status == "accepted":
            conn.execute("UPDATE encounters SET status = 'billed' WHERE encounter_id = %s", (c["encounter_id"],))
        elif status in ("rejected", "error"):   # a person must see it, it never just sits in a status column
            conn.execute("INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, detail) "
                         "VALUES (current_clinic(), %s, %s, 'claim-rejected', %s, 'biller', %s)",
                         (c["patient_id"], c["encounter_id"], f"Claim {status} by clearinghouse",
                          f"{detail or ''} Fix the claim, then resubmit it from Claims.".strip()))
    return status


def system_task(clinic_id, title, detail):
    """A job failed outside any one claim (e.g. the database was down): admin's system queue. One open task per
    title, so a job retried every few seconds does not flood the queue."""
    try:
        with db.scoped(clinic_id, "") as conn:
            conn.execute("INSERT INTO tasks (clinic_id, kind, title, role, detail) SELECT current_clinic(), 'system', "
                         "%s, 'admin', %s WHERE NOT EXISTS (SELECT 1 FROM tasks WHERE kind = 'system' AND status = 'open' "
                         "AND title = %s)", (title, detail[:500], title))
    except Exception as exc:
        print("could not record system task:", exc)


def run():
    r = redis_client()
    for job in r.lrange(PROCESSING, 0, -1):      # left over from a crash: put back in the queue
        r.lmove(PROCESSING, QUEUE, "RIGHT", "LEFT")
    print("billing worker waiting for claims")
    while True:
        job = r.blmove(QUEUE, PROCESSING, 5, "RIGHT", "LEFT")
        if not job:
            continue
        j = json.loads(job)
        try:
            print(j["claim_id"], process(j["clinic_id"], j["claim_id"]))
        except Exception as exc:   # DB down etc.: keep the job, retry shortly
            print("retry later:", j["claim_id"], exc)
            system_task(j["clinic_id"], f"Billing job for claim {j['claim_id']} failed, retrying", str(exc))
            r.lmove(PROCESSING, QUEUE, "RIGHT", "LEFT")
            time.sleep(5)
            continue
        r.lrem(PROCESSING, 1, job)


if __name__ == "__main__":
    run()
