"""Migration 015 (physician working drafts) applied over a database that already holds visits: open and signed
encounters, AI drafts, a signed note, an imaging study, audit rows. Nothing existing changes; the schema equals a
fresh install; the new table works on the old rows."""
import pathlib
import shutil
import tempfile
import uuid

import psycopg
import pytest

from app import migrate, seed
from tests.test_migrations import fresh_db, schema, privileges
from tests.test_phase1 import env, pytestmark  # noqa: F401


def test_upgrade_from_014_keeps_existing_visits_and_matches_a_fresh_install(env):
    url = fresh_db("ehr_pd_upgrade")
    with tempfile.TemporaryDirectory() as d:
        for f in sorted(migrate.DIR.glob("*.sql")):
            if f.name < "015":
                shutil.copy(f, pathlib.Path(d) / f.name)
        real, migrate.DIR = migrate.DIR, pathlib.Path(d)
        try:
            migrate.migrate(url)
        finally:
            migrate.DIR = real
    seed.seed(url)
    with psycopg.connect(url) as c:
        pid, clinic, prov = c.execute("SELECT p.patient_id, p.clinic_id, u.user_id FROM patients p JOIN users u "
                                      "USING (clinic_id) WHERE u.role = 'provider' LIMIT 1").fetchone()
        eids = [c.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, status) VALUES (%s, %s, %s, %s) "
                          "RETURNING encounter_id", (clinic, pid, prov, "in-progress")).fetchone()[0] for _ in range(2)]
        for e in eids:
            c.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, content, created_by) VALUES "
                      "(%s, %s, 1, 'ai_draft', '{}', %s)", (clinic, e, prov))
        c.execute("INSERT INTO imaging_studies (clinic_id, patient_id, encounter_id, kind, eye) "
                  "VALUES (%s, %s, %s, 'oct_macula', 'OS')", (clinic, pid, eids[1]))
        c.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, content, created_by) VALUES "
                  "(%s, %s, 2, 'signed', '{}', %s)", (clinic, eids[1], prov))
        c.execute("UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s", (eids[1],))
        before = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                  for t in ("encounters", "notes", "imaging_studies", "audit_logs", "patients", "users")}
    migrate.migrate(url)
    with psycopg.connect(url) as c:
        after = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in before}
        assert after == before                                              # 015 only adds: no row moved or rewritten
        assert c.execute("SELECT count(*) FROM physician_drafts").fetchone() == (0,)
        # the new table works on the old open visit, and the old signed visit stays locked
        c.execute("INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, "
                  "source_draft_version, content, request_id, created_by) VALUES (%s, %s, %s, %s, 1, 1, '{}', %s, %s)",
                  (clinic, eids[0], pid, prov, uuid.uuid4(), prov))
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute("INSERT INTO physician_drafts (clinic_id, encounter_id, patient_id, provider_id, revision, "
                      "source_draft_version, content, request_id, created_by) VALUES (%s, %s, %s, %s, 1, 1, '{}', %s, %s)",
                      (clinic, eids[1], pid, prov, uuid.uuid4(), prov))
    fresh = fresh_db("ehr_pd_fresh")
    migrate.migrate(fresh)
    assert schema(url) == schema(fresh) and privileges(url) == privileges(fresh)
    with psycopg.connect(env["owner"].replace("/ehr_test", "/postgres"), autocommit=True) as c:
        c.execute("DROP DATABASE ehr_pd_fresh WITH (FORCE)")
        c.execute("DROP DATABASE ehr_pd_upgrade WITH (FORCE)")
