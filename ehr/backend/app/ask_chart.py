"""The visit assistant's questions where no visit is open: on the patient's chart, beside a phone call that waits for an answer, on a signed visit.
The same code answers as in the visit (look_up.py, over_time.py, and the page's own answer.ts), so a question gets the same answer everywhere.

  GET  /patients/{id}/ask         what the page needs for the known wordings ("last pressure, right eye?"): the chart as a visit of today would show it
  POST /patients/{id}/look-up     a question in the doctor's own words
  GET  /patients/{id}/over-time   one eye over the years

Doctors only, any patient of their own clinic, like the chart itself. Reads only: nothing is written but the access log, each time.
"""
from uuid import UUID

from fastapi import Depends

from . import audit, auth, db, look_up, over_time
from .main import _patient_exists, app, conn_for, context

NO_VISIT = UUID(int=0)      # `context` leaves the visit it is made for out of the earlier ones: here every signed visit is an earlier one


def _patient(conn, pid) -> dict:
    _patient_exists(conn, pid)
    row = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = %s", (pid,)).fetchone()
    return audit.read(conn, "patients", [row], "patient_id")[0]


@app.get("/patients/{patient_id}/ask")
def about(patient_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    p, today = _patient(conn, patient_id), db.today(conn)
    e = {**p, "encounter_id": NO_VISIT, "provider_id": user["sub"], "date_of_service": today, "signed_at": None, "status": "queued"}
    unsigned = audit.read(conn, "encounters", conn.execute(
        "SELECT encounter_id, date_of_service FROM encounters WHERE patient_id = %s AND status IN ('queued','in-progress') ORDER BY date_of_service, encounter_id",
        (patient_id,)).fetchall(), "encounter_id")      # named beside the answer: their numbers are not in it
    return {**p, "encounter_id": None, "date_of_service": today, "findings": None, "unsigned": sorted({r["date_of_service"] for r in unsigned}),
            "context": context(conn, e)}


@app.post("/patients/{patient_id}/look-up")
def look(patient_id: UUID, body: look_up.Ask, user=Depends(auth.require_role("provider")), conn=conn_for):
    p = _patient(conn, patient_id)
    return look_up.of_patient(conn, p["patient_id"], p["dob"], user, body)


@app.get("/patients/{patient_id}/over-time")
def years(patient_id: UUID, user=Depends(auth.require_role("provider")), conn=conn_for):
    return over_time.of_patient(conn, _patient(conn, patient_id)["patient_id"])
