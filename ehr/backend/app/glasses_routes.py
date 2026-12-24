"""A glasses prescription corrected, confirmed or withdrawn after signing (app/glasses.py): always a new row with a reason, by the physician who signed."""
import datetime as dt
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException

from . import auth, db, glasses, letters, summary
from .main import _amendment, app, conn_for


@app.post("/encounters/{encounter_id}/glasses", status_code=201)
def set_glasses(encounter_id: UUID, body: glasses.Corrected, background: BackgroundTasks, user=Depends(auth.require_role("provider")), conn=conn_for):
    e = conn.execute("SELECT provider_id, status, patient_id, date_of_service FROM encounters WHERE encounter_id = %s FOR NO KEY UPDATE", (encounter_id,)).fetchone()      # one correction after the other
    if not e:
        raise HTTPException(404, "encounter not found")
    if e["status"] not in ("signed", "billed") or str(e["provider_id"]) != user["sub"]:
        raise HTTPException(409, "only the signing physician can change the glasses prescription of a signed visit")
    now = glasses.of_visit(conn, encounter_id)
    note = conn.execute("SELECT max(version) AS v FROM notes WHERE encounter_id = %s", (encounter_id,)).fetchone()["v"]
    if (now and now["rx_id"]) != body.was or note != body.note_version:
        raise HTTPException(409, "the prescription or the note was changed meanwhile: look at it as it is now, then try again")
    left_open = conn.execute("SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed' ORDER BY version DESC LIMIT 1", (encounter_id,)).fetchone()["content"]
    asked = left_open.get("glasses") or {}
    if body.withdrawn and not now and asked.get("od") and asked.get("prescribed") is None and not glasses.none_needed(conn, encounter_id):      # the question of the signing window, answered later
        return _amendment(conn, user, encounter_id, {"text": "No glasses prescription is needed from this visit.", "glasses": "none"})
    if body.withdrawn and (not now or now["withdrawn"]):
        raise HTTPException(409, "there is no glasses prescription to withdraw")
    if not body.withdrawn and e["date_of_service"] + dt.timedelta(days=glasses.VALID_DAYS) < db.today(conn):
        raise HTTPException(409, "the eyes were measured more than a year ago: a prescription from then has expired, measure again")
    signed = conn.execute("SELECT refraction_od AS od, refraction_os AS os FROM clinical_findings WHERE encounter_id = %s", (encounter_id,)).fetchone() or {}
    before = (glasses.plain(now["od"]), glasses.plain(now["os"])) if now and not now["withdrawn"] else None if now else tuple(glasses.signed_eye(x) for x in (signed.get("od"), signed.get("os")))
    if body.withdrawn or (glasses.eye(body.od), glasses.eye(body.os)) != before:      # other numbers than the note's: the note says so too, on the chart, at the next visit and on the patient's page
        text = "Glasses prescription withdrawn: do not use it." if body.withdrawn else f"{'New glasses prescription' if now and now['withdrawn'] else 'Glasses prescription'}: right eye {body.od}, left eye {body.os}."
        # `glasses`: letters and the patient's page leave these numbers out: the sheet alone says what counts
        _amendment(conn, user, encounter_id, {"text": text, "glasses": "withdrawn" if body.withdrawn else "corrected"})
        if letters.names_glasses(conn, encounter_id):                      # a letter that has gone names the old numbers: a corrected one follows
            letters.note_corrected(conn, encounter_id, why="The glasses prescription was changed.")
    row = glasses.withdraw(conn, user, now, body.reason) if body.withdrawn else glasses.write(conn, user, encounter_id, e["date_of_service"], body.od, body.os, body.reason)
    background.add_task(summary.look, user["clinic"], user["sub"], e["patient_id"], [encounter_id], corrected=True, glasses_of=glasses.visits(conn, e["patient_id"]))
    return row
