"""Every "today" is the clinic's own day (migration 024), not the server's UTC day: from 6 pm in Chicago UTC is already tomorrow, so a
walk-in got tomorrow's date of service, on the note and on the claim. UTC+14 and UTC-12 never share a date, so at any hour of the day
one of the two zones differs from the test machine's."""
import datetime as dt
import pathlib
import re
from zoneinfo import ZoneInfo

import psycopg
import pytest

from app import db
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

ZONES = ["Pacific/Kiritimati", "Etc/GMT+12", "America/Chicago"]


@pytest.fixture(params=ZONES)
def zone(env, request):
    set_zone = lambda z: owner_rows(env, "UPDATE clinics SET time_zone = %s WHERE name = 'Demo Eye Clinic' RETURNING 1", z)
    set_zone(request.param)
    yield ZoneInfo(request.param)
    set_zone("UTC")


def test_a_walk_in_is_filed_and_billed_under_the_clinics_day(env, h, zone):
    c, today = env["client"], str(dt.datetime.now(zone).date())
    eid, _, _, body = new_visit(c, h)
    row = {e["encounter_id"]: e for e in c.get("/encounters", headers=h["provider"]).json()}[eid]
    assert row["date_of_service"] == today
    assert {c.get(f"/patients/{row['patient_id']}", headers=h[who]).json()["today"] for who in ("provider", "frontdesk")} == {today}   # the chart counts from it
    assert eid not in {e["encounter_id"] for e in c.get("/encounters/unsigned", headers=h["provider"]).json()}
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    assert r.json()["recall_due"] == str(dt.date.fromisoformat(today) + dt.timedelta(days=365))
    # what the worker puts on the 837 as the date of service
    assert str(owner_rows(env, "SELECT date_of_service FROM encounters WHERE encounter_id = %s", eid)[0]["date_of_service"]) == today


def test_an_evening_appointment_is_on_the_clinics_day(env, h, zone):
    c, day = env["client"], dt.datetime.now(zone).date() + dt.timedelta(days=3)
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Late", "last_name": "Slot", "dob": "1960-01-01"}).json()
    provider = str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"])
    made = []
    for hour in (0, 23):
        at = dt.datetime.combine(day, dt.time(hour, 30), zone)
        r = c.post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": p["patient_id"], "provider_id": provider, "starts_at": at.isoformat()})
        assert r.status_code == 201, r.text
        assert dt.datetime.fromisoformat(r.json()["starts_at"]) == at          # the instant itself never moves
        made.append(r.json()["appointment_id"])
    listed = lambda d: {a["appointment_id"] for a in c.get(f"/appointments?day={d}", headers=h["frontdesk"]).json()}
    assert set(made) <= listed(day)
    assert not set(made) & (listed(day - dt.timedelta(days=1)) | listed(day + dt.timedelta(days=1)))


def test_the_zone_ends_with_the_request(env, h, zone):
    """Pooled connections: the next clinic, or a request without one, must not inherit this clinic's day."""
    ids = {r["name"]: r["clinic_id"] for r in owner_rows(env, "SELECT name, clinic_id FROM clinics")}
    nobody = "00000000-0000-0000-0000-000000000000"
    for _ in range(3):
        for name, want in (("Demo Eye Clinic", zone), ("Other Eye Clinic", ZoneInfo("UTC"))):
            with db.scoped(ids[name], nobody) as conn:
                assert db.today(conn) == conn.execute("SELECT current_date AS d").fetchone()["d"] == dt.datetime.now(want).date()
        with db.connect() as conn:
            assert conn.info.timezone.key != zone.key


def test_a_clinic_needs_a_real_time_zone(env):
    with psycopg.connect(env["owner"]) as conn:
        for bad in ("Mars/Olympus", "", None, "CST", "PST", "-05", "UTC-5", "Foo5", "CST6CDT,M3.2.0,M11.1.0", "america/chicago"):
            with pytest.raises(psycopg.Error), conn.transaction():
                conn.execute("UPDATE clinics SET time_zone = %s", (bad,))
        with pytest.raises(psycopg.errors.NotNullViolation), conn.transaction():
            conn.execute("INSERT INTO clinics (name) VALUES ('No zone')")
        with conn.transaction(force_rollback=True):
            for good in ("UTC", "America/New_York", "America/Port-au-Prince", "America/North_Dakota/New_Salem", "America/Indiana/Indianapolis", "Pacific/Honolulu", "Etc/GMT+12"):
                conn.execute("UPDATE clinics SET time_zone = %s", (good,))


def test_routes_never_use_the_servers_day():
    """The server's day is allowed only as the default of helpers that a route calls with the visit's or the clinic's day."""
    app = pathlib.Path(db.__file__).parent
    found = {f"{f.name}: {line.strip()}" for f in app.rglob("*.py") for line in f.read_text().splitlines()
             if re.search(r"date\.today\(\)", line) and not re.search(r"\b(today|dos) or dt\.date\.today\(\)", line) and '"""' not in line}
    assert {x for x in found if "PA-STUB" not in x} == set(), "use db.today(conn)"
