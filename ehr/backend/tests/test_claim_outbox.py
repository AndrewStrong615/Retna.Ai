"""Phase 0.2 (MASTER_ROADMAP.md C-3): claim work is durable in Postgres; Redis and the worker may fail at any moment.

Before migration 008 a claim signed while Redis was down (or while the API stopped between commit and push) stayed
'pending' forever. Synthetic patients only; each test makes its own. The last test runs the real worker process
(`python -m app.worker`) against this Postgres, with Redis down, then up, then the worker killed and restarted."""
import json
import os
import pathlib
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import clearinghouse, config, db, main, worker
from tests.test_integrity import CountingHouse, clean_claim, h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

BACKEND = pathlib.Path(__file__).resolve().parent.parent


class DownRedis:
    def lpush(self, *a):
        raise ConnectionError("Redis is down")

    blpop = lpush


class FlakyHouse(CountingHouse):
    """Says "not sent" for the first `fails` submissions of each claim (or always), then behaves like the stub."""
    def __init__(self, outbox, fails=10 ** 9, delay=0.0):
        super().__init__(outbox)
        self.fails, self.delay = fails, delay

    def submit(self, claim_id, edi):
        self.calls.append(claim_id)
        time.sleep(self.delay)
        if self.calls.count(claim_id) <= self.fails:
            raise clearinghouse.NotSent("connection refused (pretend)")
        return clearinghouse.StubClearinghouse.submit(self, claim_id, edi)


def claim_row(env, cid):
    return owner_rows(env, "SELECT * FROM billing_claims WHERE claim_id = %s", cid)[0]


def events(env, cid):
    return [(r["detail"]["from"], r["detail"]["to"], r["detail"]["attempt"], r["detail"].get("failure"), r["user_id"])
            for r in owner_rows(env, "SELECT detail, user_id FROM audit_logs WHERE action = 'CLAIM' AND record_id = %s "
                                     "ORDER BY log_id", str(cid))]


def mine(results, cid):
    return [o for c, o in results if c == str(cid)]


def biller_tasks(env, eid):
    return owner_rows(env, "SELECT * FROM tasks WHERE encounter_id = %s AND kind = 'claim-rejected'", eid)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(worker, "BACKOFF_SECONDS", 0.0)
    monkeypatch.setattr(worker, "POLL_SECONDS", 0.05)


# 1. normal processing + 11. audit of a success
def test_normal_claim_is_processed_and_audited(env, h, tmp_path, queue):
    eid, claim = clean_claim(env, h)
    cid = claim["claim_id"]
    assert claim_row(env, cid)["clearinghouse_status"] == "queued"            # nudge sent after commit
    house = CountingHouse(tmp_path)
    assert mine(worker.run_once(house), cid) == ["accepted"]
    row = claim_row(env, cid)
    assert (row["clearinghouse_status"], row["attempts"], row["lease_until"], row["last_error"]) == ("accepted", 1, None, None)
    assert row["submitted_at"] and row["last_attempt_at"] and house.calls == [cid]
    assert owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"] == "billed"
    assert events(env, cid) == [("queued", "submitting", 1, None, None), ("submitting", "accepted", 1, None, None)]
    assert mine(worker.run_once(house), cid) == [] and house.calls == [cid]   # nothing left to do


# 2. Redis unavailable while the claim is created; 4. API restart (and API death right after commit) while pending
def test_redis_down_or_api_gone_at_signing_loses_nothing(env, h, tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "redis_client", lambda: DownRedis())
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    r = sign(c, h, eid, body)
    assert r.status_code == 200                                              # signing never depends on Redis
    a = r.json()["claim"]["claim_id"]
    assert claim_row(env, a)["clearinghouse_status"] == "pending"
    # the API process dies after the commit, before its after-commit nudge runs: the nudge never happens.
    # (Raising SystemExit inside the TestClient's background task instead can deadlock its event-loop thread.)
    monkeypatch.setattr(worker, "enqueue", lambda *a, **k: None)
    eid2, _, _, body2 = new_visit(c, h)
    assert sign(c, h, eid2, body2).status_code == 200
    b = owner_rows(env, "SELECT claim_id FROM billing_claims WHERE encounter_id = %s", eid2)[0]["claim_id"]
    assert claim_row(env, b)["clearinghouse_status"] == "pending"           # committed before the crash
    # restart: fresh connection pools, fresh app; the worker finds both claims in Postgres
    db.close_all()
    TestClient(main.app)
    house = CountingHouse(tmp_path)
    out = worker.run_once(house)
    assert mine(out, a) == ["accepted"] and mine(out, b) == ["accepted"]
    assert sorted(x for x in house.calls if x in (str(a), str(b))) == sorted([str(a), str(b)])


# 3. Redis comes back after an outage
def test_worker_polls_through_a_redis_outage_and_uses_redis_again(env, h, tmp_path, monkeypatch, fast):
    redis_up = {"on": False}
    nudges = []

    class SometimesRedis:
        def lpush(self, key, value):
            if not redis_up["on"]:
                raise ConnectionError("Redis is down")
            nudges.append(value)

        def blpop(self, key, timeout):
            if not redis_up["on"]:
                raise ConnectionError("Redis is down")
            return (key, nudges.pop()) if nudges else None

        def delete(self, key):
            nudges.clear()

    r = SometimesRedis()
    monkeypatch.setattr(worker, "redis_client", lambda: r)
    _, during = clean_claim_any(env, h)
    assert claim_row(env, during)["clearinghouse_status"] == "pending"
    assert worker.wait_for_nudge(r) is False                                 # worker falls back to sleeping + polling
    house = CountingHouse(tmp_path)
    assert mine(worker.run_once(house), during) == ["accepted"]
    redis_up["on"] = True                                                    # Redis is back
    _, after = clean_claim_any(env, h)
    assert claim_row(env, after)["clearinghouse_status"] == "queued" and len(nudges) == 1
    assert worker.wait_for_nudge(r) is True and not nudges                   # woken by the nudge
    assert mine(worker.run_once(house), after) == ["accepted"]
    assert [x for x in house.calls if x in (str(during), str(after))] == [str(during), str(after)]


def clean_claim_any(env, h):
    """A clean claim signed with whatever Redis the test installed (clean_claim asserts the Redis-up path)."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    return eid, r.json()["claim"]["claim_id"]


# 5. worker restart: one claim mid-submission, one never started
def test_worker_killed_mid_submission_goes_to_a_person_not_resent(env, h, tmp_path, monkeypatch):
    eid, claim = clean_claim(env, h)
    cid = claim["claim_id"]

    class Crash(CountingHouse):
        def submit(self, claim_id, edi):
            self.calls.append(claim_id)
            raise KeyboardInterrupt("worker process killed")                 # not an Exception: nothing records it
    crash = Crash(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        worker.process(claim["clinic_id"], cid, crash)
    row = claim_row(env, cid)
    assert row["clearinghouse_status"] == "submitting" and row["lease_until"] is not None
    _, waiting = clean_claim(env, h)                                         # signed while the worker was down
    house = CountingHouse(tmp_path)
    out = worker.run_once(house)                                             # restarted worker, lease still running
    assert mine(out, cid) == [] and mine(out, waiting["claim_id"]) == ["accepted"]
    owner_rows(env, "UPDATE billing_claims SET lease_until = now() - interval '1 second' WHERE claim_id = %s "
                    "RETURNING 1", cid)                                      # ... the lease runs out
    assert mine(worker.run_once(house), cid) == ["error"]
    row = claim_row(env, cid)
    assert row["clearinghouse_status"] == "error" and "may or may not have received" in row["last_error"]
    assert row["lease_until"] is None and str(cid) not in house.calls       # never resent by itself
    assert len(biller_tasks(env, eid)) == 1
    assert events(env, cid)[-1] == ("submitting", "error", 1, "lease expired", None)


# 6. temporary failure, then success; back-off respected
def test_not_sent_is_retried_after_back_off(env, h, tmp_path, monkeypatch):
    eid, claim = clean_claim(env, h)
    cid = claim["claim_id"]
    house = FlakyHouse(tmp_path, fails=1)
    monkeypatch.setattr(worker, "BACKOFF_SECONDS", 60.0)
    assert mine(worker.run_once(house), cid) == ["pending"]
    row = claim_row(env, cid)
    assert row["attempts"] == 1 and "connection refused" in row["last_error"] and "Retrying" in row["status_detail"]
    assert mine(worker.run_once(house), cid) == [] and house.calls.count(cid) == 1   # not due for 60 s
    owner_rows(env, "UPDATE billing_claims SET next_attempt_at = now() WHERE claim_id = %s RETURNING 1", cid)
    assert mine(worker.run_once(house), cid) == ["accepted"]
    row = claim_row(env, cid)
    assert (row["clearinghouse_status"], row["attempts"]) == ("accepted", 2) and house.calls.count(cid) == 2
    assert not biller_tasks(env, eid)                                        # nobody bothered for a blip
    assert [e[:4] for e in events(env, cid)] == [("queued", "submitting", 1, None), ("submitting", "pending", 1, "not sent"),
                                                 ("pending", "submitting", 2, None), ("submitting", "accepted", 2, None)]


# 7. repeated passes and a late finisher never submit twice
def test_no_duplicate_submission_on_repeats_or_after_lease_loss(env, h, tmp_path, monkeypatch):
    eid, claim = clean_claim(env, h)
    cid, clinic = claim["claim_id"], claim["clinic_id"]
    house = CountingHouse(tmp_path)
    for _ in range(3):
        worker.run_once(house)
        worker.process(clinic, cid, house)
    assert house.calls.count(cid) == 1 and (tmp_path / f"{cid}.837").exists()

    # a slow worker loses its lease mid-call; another pass hands the claim to a person; the slow answer is ignored
    eid, claim = clean_claim(env, h)
    cid = claim["claim_id"]

    class Slow(CountingHouse):
        def submit(self, claim_id, edi):
            self.calls.append(claim_id)
            owner_rows(env, "UPDATE billing_claims SET lease_until = now() - interval '1 second' WHERE claim_id = %s "
                            "RETURNING 1", claim_id)
            assert worker.process(clinic, claim_id, CountingHouse(tmp_path)) == "error"
            return clearinghouse.StubClearinghouse.submit(self, claim_id, edi)
    slow = Slow(tmp_path)
    assert worker.process(clinic, cid, slow) is None                         # its answer arrives too late
    assert claim_row(env, cid)["clearinghouse_status"] == "error" and slow.calls == [cid]
    assert len(biller_tasks(env, eid)) == 1


# 8. permanent failure -> visible to staff, then recovered by a person
def test_gives_up_after_max_attempts_and_staff_can_recover(env, h, tmp_path, monkeypatch, fast):
    monkeypatch.setattr(worker, "MAX_ATTEMPTS", 3)
    eid, claim = clean_claim(env, h)
    cid = claim["claim_id"]
    house = FlakyHouse(tmp_path)
    assert [mine(worker.run_once(house), cid) for _ in range(4)] == [["pending"], ["pending"], ["error"], []]
    assert house.calls.count(cid) == 3                                       # never retried forever
    c = env["client"]
    listed = next(x for x in c.get("/claims", headers=h["biller"]).json() if x["claim_id"] == cid)
    assert listed["clearinghouse_status"] == "error" and listed["attempts"] == 3
    assert "Not sent after 3 attempts" in listed["last_error"]
    t = biller_tasks(env, eid)
    assert len(t) == 1 and t[0]["role"] == "biller" and t[0]["status"] == "open"
    assert events(env, cid)[-1][:4] == ("submitting", "error", 3, "gave up")
    assert c.post(f"/claims/{cid}/resubmit", headers=h["biller"]).status_code == 200
    row = claim_row(env, cid)
    assert (row["clearinghouse_status"], row["attempts"], row["last_error"]) == ("queued", 0, None)
    assert mine(worker.run_once(CountingHouse(tmp_path)), cid) == ["accepted"]


# 9. concurrent workers on the same claims
def test_concurrent_workers_submit_each_claim_once(env, h, tmp_path, monkeypatch):
    claims = [clean_claim(env, h)[1]["claim_id"] for _ in range(4)]
    house = FlakyHouse(tmp_path, fails=0, delay=0.2)   # slow answers keep the workers overlapping
    errors = []

    def go():
        try:
            worker.run_once(house)
        except Exception as exc:   # pragma: no cover
            errors.append(exc)
    ts = [threading.Thread(target=go) for _ in range(3)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert not errors
    mine_calls = [c for c in house.calls if c in claims]
    assert sorted(mine_calls) == sorted(claims)                              # each exactly once
    assert {claim_row(env, c)["clearinghouse_status"] for c in claims} == {"accepted"}


# 10. tenant isolation and authorization
def test_claim_work_stays_inside_its_clinic(env, h, tmp_path):
    eid, claim = clean_claim(env, h)
    cid = claim["claim_id"]
    other = owner_rows(env, "SELECT clinic_id FROM clinics WHERE name = 'Other Eye Clinic'")[0]["clinic_id"]
    house = CountingHouse(tmp_path)
    assert worker.process(other, cid, house) is None and not house.calls     # RLS: another clinic cannot touch it
    with db.scoped(other, "") as conn:                                       # nor see it
        assert not conn.execute("SELECT 1 FROM billing_claims WHERE claim_id = %s", (cid,)).fetchall()
    c = env["client"]
    obiller = login(c, "biller@other.example")
    assert all(x["claim_id"] != cid for x in c.get("/claims", headers=obiller).json())
    worker.run_once(house)
    assert house.calls.count(cid) == 1
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'error' WHERE claim_id = %s RETURNING 1", cid)
    for who in (h["provider"], h["technician"], h["frontdesk"]):
        assert c.post(f"/claims/{cid}/resubmit", headers=who).status_code == 403
    assert c.post(f"/claims/{cid}/resubmit", headers=obiller).status_code == 409


# 10b. job discovery across clinics belongs to the worker's own role (migration 009), never to the API's
def test_only_the_worker_role_lists_claims_across_clinics(env, h, tmp_path):
    c = env["client"]
    h_other = {r: login(c, f"{r}@other.example") for r in ("provider", "technician", "frontdesk", "biller", "admin")}
    _, a = clean_claim(env, h)
    _, b = clean_claim(env, h_other)
    assert a["clinic_id"] != b["clinic_id"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):               # API role (ehr_app)
        with db.connect() as conn, conn.transaction():
            conn.execute("SELECT * FROM claim_jobs_due(100)")
    assert owner_rows(env, "SELECT has_function_privilege('ehr_app', 'claim_jobs_due(integer)', 'EXECUTE') AS x, "
                           "has_function_privilege('public', 'claim_jobs_due(integer)', 'EXECUTE') AS y")[0] == \
        {"x": False, "y": False}
    with db.connect(config.WORKER_DATABASE_URL) as conn, conn.transaction():   # worker role (ehr_worker)
        cur = conn.execute("SELECT * FROM claim_jobs_due(1000)")
        jobs = {str(r["claim_id"]): str(r["clinic_id"]) for r in cur.fetchall()}
    assert [d.name for d in cur.description] == ["clinic_id", "claim_id", "stale"]   # ids only, no claim content
    assert jobs[str(a["claim_id"])] == str(a["clinic_id"]) and jobs[str(b["claim_id"])] == str(b["clinic_id"])
    house = CountingHouse(tmp_path)
    out = worker.run_once(house, limit=1000)                                 # one worker serves both clinics
    assert mine(out, a["claim_id"]) == ["accepted"] and mine(out, b["claim_id"]) == ["accepted"]
    assert claim_row(env, b["claim_id"])["clearinghouse_status"] == "accepted"


def test_worker_role_cannot_reach_another_clinic_or_more_than_it_needs(env, h, tmp_path):
    c = env["client"]
    h_other = {r: login(c, f"{r}@other.example") for r in ("provider", "frontdesk", "biller")}
    _, a = clean_claim(env, h)
    _, b = clean_claim(env, h_other)
    W = config.WORKER_DATABASE_URL
    with db.scoped(a["clinic_id"], "", W) as conn:                           # scoped to clinic A: B is invisible
        assert not conn.execute("SELECT 1 FROM billing_claims WHERE claim_id = %s", (b["claim_id"],)).fetchall()
        assert conn.execute("UPDATE billing_claims SET last_error = 'x' WHERE claim_id = %s",
                            (b["claim_id"],)).rowcount == 0
        assert conn.execute("UPDATE billing_claims SET last_error = 'x' WHERE clinic_id = %s",
                            (b["clinic_id"],)).rowcount == 0
    with db.connect(W) as conn, conn.transaction():                          # no clinic set: nothing at all
        assert not conn.execute("SELECT 1 FROM billing_claims").fetchall()
        assert not conn.execute("SELECT 1 FROM patients").fetchall()
    assert claim_row(env, b["claim_id"])["last_error"] is None
    denied = [                                                               # outside what the worker does
        "SELECT password_hash FROM users", "SELECT mfa_secret FROM users", "SELECT * FROM notes",
        "SELECT chief_complaint FROM encounters", "SELECT * FROM clinical_findings",
        "UPDATE billing_claims SET cpt_codes = cpt_codes", "UPDATE billing_claims SET clinic_id = clinic_id",
        "DELETE FROM billing_claims", "INSERT INTO billing_claims (clinic_id) VALUES (current_clinic())",
        "UPDATE audit_logs SET detail = NULL", "DELETE FROM audit_logs", "UPDATE tasks SET status = 'done'",
        "UPDATE encounters SET patient_id = patient_id",
    ]
    for q in denied:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with db.scoped(a["clinic_id"], "", W) as conn:
                conn.execute(q)
    worker.run_once(CountingHouse(tmp_path), limit=1000)                    # leave no due claims to later tests


# 11. audit of failures (successes: test 1)
def test_failures_are_audited_without_phi(env, h, tmp_path, monkeypatch, fast):
    _, claim = clean_claim(env, h)
    cid = claim["claim_id"]
    bad = CountingHouse(tmp_path, fail=True)                                 # TimeoutError: may have been received
    assert worker.process(claim["clinic_id"], cid, bad) == "error"
    assert events(env, cid) == [("queued", "submitting", 1, None, None), ("submitting", "error", 1, "ambiguous", None)]
    assert "Check there before resubmitting" in claim_row(env, cid)["last_error"]
    details = owner_rows(env, "SELECT detail::text AS d FROM audit_logs WHERE action = 'CLAIM' AND record_id = %s", cid)
    assert not any("Synth" in d["d"] or "timed out" in d["d"] for d in details)   # states only, no names or messages


def test_production_worker_refuses_the_development_password(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.setattr(config, "WORKER_DATABASE_URL", "postgresql://ehr_worker:ehr_worker_dev@db/ehr")
    with pytest.raises(RuntimeError, match="development password of ehr_worker"):
        worker.run()                                                         # refuses before any connection
    monkeypatch.setattr(config, "WORKER_DATABASE_URL", "postgresql://ehr_worker:s3cret-from-vault@db/ehr")
    assert worker._db().endswith("@db/ehr")


# the real thing: worker process + Postgres, Redis down, then up, then the worker killed and restarted
def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(pred, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.2)
    return False


@pytest.mark.skipif(not shutil.which("redis-server"), reason="needs redis-server")
def test_real_worker_process_survives_redis_outage_and_restart(env, h, tmp_path, monkeypatch):
    port = _free_port()
    url = f"redis://127.0.0.1:{port}/0"
    monkeypatch.setenv("REDIS_URL", url)                                     # the API's nudges go here too
    monkeypatch.setattr(worker, "redis_client", lambda: __import__("redis").Redis.from_url(url, socket_timeout=2))
    wenv = {**os.environ, "WORKER_DATABASE_URL": config.WORKER_DATABASE_URL, "REDIS_URL": url, "APP_MODE": "test",
            "CLEARINGHOUSE": "stub", "OUTBOX_DIR": str(tmp_path), "CLAIM_POLL_SECONDS": "0.5", "PYTHONUNBUFFERED": "1"}
    log = open(tmp_path / "worker.log", "w")
    start = lambda: subprocess.Popen([sys.executable, "-m", "app.worker"], cwd=BACKEND, env=wenv,  # noqa: E731
                                     stdout=log, stderr=subprocess.STDOUT)
    status = lambda cid: claim_row(env, cid)["clearinghouse_status"]           # noqa: E731
    w = start()
    redis = None
    try:
        _, a = clean_claim_any(env, h)                                       # Redis down: stays pending ...
        assert _wait(lambda: status(a) == "accepted"), (tmp_path / "worker.log").read_text()   # ... found by polling
        redis = subprocess.Popen(["redis-server", "--port", str(port), "--save", "", "--appendonly", "no"],
                                 stdout=subprocess.DEVNULL)
        assert _wait(lambda: _ping(url))
        _, b = clean_claim_any(env, h)                                       # Redis back: nudged
        assert _wait(lambda: status(b) == "accepted"), (tmp_path / "worker.log").read_text()
        w.send_signal(signal.SIGKILL)
        w.wait(10)
        _, c = clean_claim_any(env, h)                                       # signed while no worker runs
        time.sleep(1.0)
        assert status(c) == "queued"
        w = start()                                                          # worker restarted
        assert _wait(lambda: status(c) == "accepted"), (tmp_path / "worker.log").read_text()
        assert sorted(p.stem for p in tmp_path.glob("*.837")) == sorted(map(str, (a, b, c)))   # each file once
        for cid in (a, b, c):
            assert claim_row(env, cid)["attempts"] == 1
    finally:
        w.kill()
        if redis:
            redis.kill()
        log.close()


def _ping(url):
    try:
        return __import__("redis").Redis.from_url(url, socket_timeout=1).ping()
    except Exception:
        return False
