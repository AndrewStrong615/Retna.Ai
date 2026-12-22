"""Reproducible API timing on synthetic patients (no real PHI). Server-side time only: the API runs in-process
(FastAPI TestClient), so network and browser time are NOT included.

    EHR_TEST_ADMIN_URL=postgresql://postgres:postgres@localhost/postgres python bench.py [--patients 5000] [--visits 20]

Creates (and drops) the database `ehr_bench`, seeds the two demo clinics plus N synthetic patients with one
signed past visit each, then times each step of a routine visit with the mock scribe and prints a JSON summary
(median and 95th percentile, milliseconds). Run before and after a change on the same machine to compare.
"""
import argparse
import datetime as dt
import json
import os
import re
import statistics
import time

import psycopg
import pyotp
from fastapi.testclient import TestClient

from app import config, main, migrate, seed

DICTATION = ("Lids OU normal. Cornea OD clear. Cornea OS clear. Lens OS 2+ NS. Macula OD flat. Macula OS flat. "
             "Assessment: cataract OS. Plan: return 6 months.")


def setup(admin, n):
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute("DROP DATABASE IF EXISTS ehr_bench WITH (FORCE)")
        c.execute("CREATE DATABASE ehr_bench")
    owner = re.sub(r"/[^/]*$", "/ehr_bench", admin)
    migrate.migrate(owner)
    seed.seed(owner)
    with psycopg.connect(owner) as c:   # bulk synthetic patients + one signed past visit each (generate_series)
        cid, prov = c.execute("SELECT clinic_id, user_id FROM users WHERE email = 'provider@demo.example'").fetchone()
        c.execute("INSERT INTO patients (clinic_id, first_name, last_name, dob, insurance_payer_id, insurance_member_id) "
                  "SELECT %s, 'Bench' || g, 'Synth' || lpad(g::text, 5, '0'), date '1950-01-01' + g %% 20000, "
                  "'DEMO-PAYER', 'M-B' || g FROM generate_series(1, %s) g", (cid, n))
        c.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, status, signed_at) "
                  "SELECT clinic_id, patient_id, %s, current_date - 200, 'signed', now() - interval '200 days' "
                  "FROM patients WHERE clinic_id = %s", (prov, cid))
        c.execute("INSERT INTO clinical_findings (encounter_id, clinic_id, iop_od, iop_os, assessment_text, plan_text) "
                  "SELECT encounter_id, clinic_id, 16, 17, 'stable', 'return 6 months' FROM encounters "
                  "WHERE clinic_id = %s", (cid,))
        c.execute("ANALYZE")
    host = re.search(r"@([^/]+)/", admin).group(1)
    config.DATABASE_URL = f"postgresql://ehr_app:ehr_app_dev@{host}/ehr_bench"
    config.JWT_SECRET = "bench-secret-" + "x" * 32


def login(c, email):
    r = c.post("/auth/login", json={"email": email, "password": seed.DEMO_PASSWORD}).json()
    pend = {"Authorization": "Bearer " + r["pending_token"]}
    secret = c.post("/auth/mfa/enroll", headers=pend).json()["secret"]
    tok = c.post("/auth/mfa/verify", headers=pend, json={"code": pyotp.TOTP(secret).now()}).json()["access_token"]
    return {"Authorization": "Bearer " + tok}


def timed(store, key, fn):
    t = time.perf_counter()
    r = fn()
    store.setdefault(key, []).append((time.perf_counter() - t) * 1000)
    assert r.status_code < 300, (key, r.status_code, r.text[:300])
    return r.json()


def main_(args):
    setup(os.environ["EHR_TEST_ADMIN_URL"], args.patients)
    os.environ.setdefault("SCRIBE_PROVIDER", "mock")
    c = TestClient(main.app)
    doc, tech = login(c, "provider@demo.example"), login(c, "technician@demo.example")
    t: dict[str, list[float]] = {}
    for i in range(50):
        timed(t, "patient_search", lambda: c.post("/patients/search", headers=doc, json={"q": f"Synth{i:03d}"}))
    pids = [p["patient_id"] for p in c.post("/patients/search", headers=doc, json={"q": "Synth0"}).json()[: args.visits]]
    for pid in pids:
        e = timed(t, "create_encounter", lambda: c.post("/encounters", headers=doc, json={"patient_id": pid}))
        eid = e["encounter_id"]
        timed(t, "intake_save", lambda: c.put(f"/encounters/{eid}/findings", headers=tech,
                                              json={"va_sc_od": "20/25", "va_sc_os": "20/30", "iop_od": 16, "iop_os": 17}))
        timed(t, "intake_done", lambda: c.post(f"/encounters/{eid}/intake-done", headers=tech))
        timed(t, "worklist", lambda: c.get("/encounters", headers=doc))
        timed(t, "open_encounter_with_context", lambda: c.get(f"/encounters/{eid}", headers=doc))
        d = timed(t, "process_dictation_mock", lambda: c.post(f"/encounters/{eid}/process", headers=doc,
                                                              json={"transcript": DICTATION}))
        body = {"findings": d["findings"], "billing": d["billing"], "orders": d["orders"],
                "medications": d["medications"], "follow_up": d["follow_up"],
                "acknowledged": [f"{x['kind']}:{x['field'] or '-'}" for x in d["review"]]}
        if "draft_version" in main.SignIn.model_fields:
            body["draft_version"] = d["draft_version"]
        timed(t, "sign", lambda: c.post(f"/encounters/{eid}/sign", headers=doc, json=body))
    out = {k: {"n": len(v), "median_ms": round(statistics.median(v), 1),
               "p95_ms": round(sorted(v)[max(0, int(len(v) * .95) - 1)], 1)} for k, v in t.items()}
    print(json.dumps({"patients": args.patients, "visits": len(pids), "at": dt.datetime.now().isoformat(timespec="seconds"),
                      "results": out}, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--patients", type=int, default=5000)
    ap.add_argument("--visits", type=int, default=20)
    main_(ap.parse_args())
