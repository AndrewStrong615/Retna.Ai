"""No patient data in the server's log lines, and nothing of an answer kept by a browser (app/logsafe.py)."""
import logging
import re

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import config, logsafe, main, patients
from tests.test_phase1 import env, login, pytestmark  # noqa: F401


def access_line(path):
    seen = []
    h = logging.Handler()
    h.emit = lambda r: seen.append(r.getMessage())
    log = logging.getLogger("uvicorn.access")
    level = log.level
    log.addHandler(h); log.setLevel(logging.INFO)
    try:   # exactly how uvicorn writes its access log
        log.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", path, "1.1", 200)
    finally:
        log.removeHandler(h); log.setLevel(level)
    return seen[0]


def test_access_log_has_no_query_and_no_image_link():
    assert access_line("/patients?q=Quillfeather") == '1.2.3.4:5 - "GET /patients HTTP/1.1" 200'
    assert "tok.en" not in access_line("/imaging/content/tok.en?x=1")


def test_error_text_stays_out_of_a_production_log(monkeypatch):
    name = "Quill" + "feather"   # a traceback prints source lines, so the name must not be in them

    def record():
        try:
            try:
                raise ValueError(name)
            except ValueError as exc:
                raise psycopg.errors.UniqueViolation(f"Key (last_name)=({name}) exists") from exc
        except psycopg.Error:
            import sys
            r = logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1, "Exception in ASGI application\n", (), sys.exc_info())
        for f in logging.getLogger("uvicorn.error").filters:
            f(r)
        return logging.Formatter("%(message)s").format(r)
    monkeypatch.setenv("APP_MODE", "test")
    assert "Quillfeather" in record()                 # synthetic data: developers see everything
    monkeypatch.setenv("APP_MODE", "production")
    out = record()
    assert "Quillfeather" not in out
    assert "UniqueViolation (SQLSTATE 23505)" in out and "ValueError" in out and "test_logsafe.py" in out   # still useful


@pytest.mark.parametrize("q", ["1999-99-99", "Quill\x00feather"])
def test_a_value_the_database_cannot_hold(env, caplog, monkeypatch, q):
    c = env["client"]
    if q[0] == "1":     # the search reads dates itself since C10.1: here one reaches the database as it did before
        monkeypatch.setattr(patients, "search", lambda conn, q: conn.execute("SELECT * FROM patients WHERE dob = %s::date", (q,)).fetchall())
    desk = login(c, "frontdesk@demo.example")
    r = TestClient(main.app, raise_server_exceptions=False).post("/patients/search", headers=desk, json={"q": q})
    assert r.status_code == 422 and "nothing was saved" in r.json()["detail"]     # was an unexplained 500
    assert re.search(r"/patients/search at (main|patients)\.py:\d", caplog.text)     # enough to find it, without the value
    log = c.get("/audit?limit=20", headers=login(c, "admin@demo.example")).json()
    assert [l["detail"]["status"] for l in log if l["action"] == "FAILED"][0] == 422   # what the person was told
    assert "1999" not in r.text + caplog.text and "Quill" not in r.text + caplog.text


def test_no_answer_may_be_cached(env):
    c = env["client"]
    desk = login(c, "frontdesk@demo.example")
    p = c.post("/patients/search", headers=desk, json={}).json()[0]["patient_id"]
    for r in (c.get(f"/patients/{p}", headers=desk), c.get("/appointments", headers=desk), c.get("/tasks", headers=desk),
              c.get("/patients/not-an-id", headers=desk), c.get("/nowhere"), c.post("/auth/login", json={"email": "x", "password": "y"})):
        assert r.headers["cache-control"] == "private, no-store", r.url


def test_names_are_not_searched_by_address(env):
    c = env["client"]
    assert c.get("/patients?q=Synth", headers=login(c, "provider@demo.example")).status_code == 405


def test_production_refuses_the_public_database_password(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://ehr_app:ehr_app_dev@db/ehr")
    assert any("ehr_app" in p for p in config.problems())
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://ehr_app:from-a-secret-store@db/ehr")
    assert not any("ehr_app" in p for p in config.problems())


def test_our_own_bugs_are_still_errors(env, monkeypatch):
    """Only values a person sent are answered with 422: a division by zero in our SQL is a 500, not "a value you sent"."""
    c = env["client"]
    desk = login(c, "frontdesk@demo.example")
    monkeypatch.setattr(main.audit, "read", lambda conn, *a, **k: conn.execute("SELECT 1/0"))
    assert TestClient(main.app, raise_server_exceptions=False).post("/patients/search", headers=desk, json={}).status_code == 500
