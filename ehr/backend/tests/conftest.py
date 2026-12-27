"""The demo clinics of the tests live in UTC, like the machines the tests run on, so `dt.date.today()` in a test is the clinic's day.
test_clinic_day.py moves a clinic to other zones."""
import os

os.environ.setdefault("EHR_DEMO_TIME_ZONE", "UTC")

import app.main  # noqa: E402,F401   # the server starts with it, and its parts import each other: a test file that loads one of them first cannot be run alone
