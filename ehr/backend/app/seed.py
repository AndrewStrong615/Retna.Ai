"""Synthetic demo data (NPIs are made-up placeholders, not real providers): two clinics, four staff each, made-up patients. No real PHI.

python -m app.seed   (owner URL). Every account's password is DEMO_PASSWORD; MFA is
enrolled on first login.
"""
import datetime as dt
import os

import psycopg

from . import config
from .auth import hasher

DEMO_PASSWORD = "demo-password-1234"
CLINICS = {
    "Demo Eye Clinic": ("demo", [("Ada", "Synthetic", "1957-03-14"), ("Ben", "Placeholder", "1949-11-02"),
                                 ("Cleo", "Mockridge", "1968-06-21"), ("Dev", "Fakeworth", "1975-01-30"),
                                 ("Eve", "Testova", "1983-09-09")]),
    "Other Eye Clinic": ("other", [("Finn", "Dummyson", "1961-04-04"), ("Gia", "Samplewood", "1990-12-12")]),
}
DEMO_TIME_ZONE = os.environ.get("EHR_DEMO_TIME_ZONE", "America/Chicago")   # tests use UTC, the test machine's own day
ROLES = ["provider", "technician", "frontdesk", "biller", "admin"]


def seed(url=None):
    pw = hasher.hash(DEMO_PASSWORD)
    with psycopg.connect(url or config.OWNER_DATABASE_URL) as conn:
        # a new clinic must name its time zone (migration 024); the upgrade test seeds an older schema without the column
        has_zone, has_phone = (conn.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'clinics' AND column_name = %s", (x,)).fetchone() for x in ("time_zone", "phone"))
        for name, (slug, patients) in CLINICS.items():
            cid = conn.execute("INSERT INTO clinics (name, npi, tax_id, address_line, city, state, zip" + (", phone" if has_phone else "") + (", time_zone" if has_zone else "") + ") "
                               "VALUES (%s, '1234567893', '00-0000000', '1 Demo Way', 'Dallas', 'TX', '75201'" + (", '(214) 555-0100'" if has_phone else "") + (", %s" if has_zone else "") + ") "
                               "RETURNING clinic_id", (name, DEMO_TIME_ZONE) if has_zone else (name,)).fetchone()[0]
            for role in ROLES:
                conn.execute("INSERT INTO users (clinic_id, email, full_name, role, password_hash, npi) "
                             "VALUES (%s, %s, %s, %s, %s, %s)",
                             (cid, f"{role}@{slug}.example", f"Demo {role.title()}", role, pw,
                              "1234567893" if role == "provider" else None))
            for first, last, dob in patients:
                conn.execute("INSERT INTO patients (clinic_id, first_name, last_name, dob, "
                             "insurance_payer_id, insurance_member_id) VALUES (%s, %s, %s, %s, %s, %s)",
                             (cid, first, last, dt.date.fromisoformat(dob), "DEMO-PAYER", "M-000-" + first))
    print("seeded; log in as e.g. provider@demo.example /", DEMO_PASSWORD)


if __name__ == "__main__":
    seed()
