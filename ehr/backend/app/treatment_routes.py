"""Treatments on the patient's chart: one given elsewhere is typed in, a missing drug or lot number is filled in, a mistake is taken off (app/treatments.py)."""
import datetime as dt
from typing import Annotated
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import auth, charges, db, drug_check, told as told_mod
from .main import CLINICAL, _latest_draft, _task, app, chart_lists, conn_for
from . import letters, papers, summary  # noqa: E402   # after main: it hangs its routes on `app` too
from .textcheck import required_text
from .treatments import EYE, Said, ask_title


class TreatmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: required_text(2, 200)
    eye: str = Field(pattern="^(OD|OS|OU|NA)$")
    done_on: dt.date
    drug: Annotated[str | None, Field(max_length=120), Said] = None
    lot: Annotated[str | None, Field(max_length=60), Said] = None
    note: Annotated[str | None, Field(max_length=300), Said] = None


@app.post("/patients/{patient_id}/treatments", status_code=201)
def add_treatment(patient_id: UUID, body: TreatmentIn, background: BackgroundTasks, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    """One given elsewhere, or before this system. Today's own treatments come with the signed note, never from here twice."""
    born = conn.execute("SELECT dob FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone()   # two clicks on Save wait for each other
    if not born:
        raise HTTPException(404, "patient not found")
    if body.done_on > db.today(conn):
        raise HTTPException(422, "the date is in the future: a treatment is recorded once it was given")
    if body.done_on < (born["dob"] or dt.date(1900, 1, 1)):
        raise HTTPException(422, f"the date {body.done_on} is before the patient was born: check the year")
    eyes = ["OD", "OS"] if body.eye == "OU" else [body.eye]
    same = conn.execute("SELECT eye, drug FROM treatments WHERE patient_id = %s AND done_on = %s AND eye = ANY(%s) AND lower(name) = lower(%s) AND (drug IS NULL OR drug = coalesce(%s, drug)) "
                        "AND removed_at IS NULL ORDER BY eye", (patient_id, body.done_on, eyes, body.name, body.drug)).fetchall()
    if same:
        which = " and the ".join(dict.fromkeys(EYE.get(r["eye"], "one without an eye") for r in same))
        raise HTTPException(409, f"already on the list for that day: the {which}" + (". It has no drug yet: add the drug there" if body.drug and any(r["drug"] is None for r in same) else ""))
    rows = [conn.execute("INSERT INTO treatments (clinic_id, patient_id, name, eye, drug, lot, done_on, note, source, recorded_by) "
                         "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                         (patient_id, body.name, eye, body.drug, body.lot, body.done_on, body.note, user["role"], user["sub"])).fetchone()
            for eye in eyes]
    charges.chart_changed(conn, rows[0])                      # one entered again after a mistake: the claim of that day, if it waits, takes its drug
    background.add_task(summary.look, user["clinic"], user["sub"], patient_id, [r["encounter_id"] for r in conn.execute("SELECT encounter_id FROM encounters WHERE patient_id = %s AND date_of_service = %s AND status IN ('signed', 'billed')",
                                                                               (patient_id, body.done_on)).fetchall()])
    return rows


class FillIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drug: Annotated[str | None, Field(max_length=120), Said] = None
    lot: Annotated[str | None, Field(max_length=60), Said] = None


@app.post("/treatments/{treatment_id}/fill")
def fill_treatment(treatment_id: UUID, body: FillIn, background: BackgroundTasks, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    """Add the drug or lot number nobody had recorded. What is on record is never changed here."""
    if not (body.drug or body.lot):
        raise HTTPException(422, "nothing to add")
    t = conn.execute("UPDATE treatments SET drug = coalesce(drug, %(drug)s), lot = coalesce(lot, %(lot)s), filled_by = %(u)s, filled_at = now() WHERE treatment_id = %(t)s "
                     "AND removed_at IS NULL AND (%(drug)s::text IS NULL OR drug IS NULL) AND (%(lot)s::text IS NULL OR lot IS NULL) RETURNING *",
                     {"drug": body.drug, "lot": body.lot, "u": user["sub"], "t": treatment_id}).fetchone()
    if not t:
        raise HTTPException(409, "not found, or already recorded: if it is wrong, take the treatment off with a reason and enter it again")
    if body.drug:
        _asked(conn, user, t, f"recorded on the chart: {t['drug']}")
        # nobody could compare it before the signature: the physician hears of a clash with the chart now
        draft = _latest_draft(conn, t)
        wrong = drug_check.filled_in(chart_lists(conn, t["patient_id"], active_only=True), told_mod.said(draft["transcript"], draft["content"].get("told")), t, db.today(conn))
        if wrong:
            _task(conn, t["patient_id"], t["encounter_id"], "clinical", f"Drug warning after the injection: {t['drug']}", t["eye"] if t["eye"] != "NA" else None, "provider",
                  detail=f"The drug was recorded after the visit was signed. {'. '.join(wrong)}."[:2000], urgent=True)
    # the claim that waits gets its drug line, or its question: "SAMPLE A123" is a lot number too
    if charges.chart_changed(conn, t) and body.lot and not charges._plain_lot(t["lot"]):
        _task(conn, t["patient_id"], t["encounter_id"], "claim-review", "Claim bills a drug whose lot number needs a look", t["eye"] if t["eye"] != "NA" else None, "biller",
              detail=f"{t['name']}, {t['drug']}, {t['done_on']}: the lot number added later reads \u201c{t['lot']}\u201d. If the clinic did not pay for the drug, correct the claim or take it back.")
    if body.drug:
        background.add_task(papers.look, user["clinic"], user["sub"], t["patient_id"])      # a sheet that has gone to an insurer says "drug not recorded"
    return t


class RemoveTreatment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/treatments/{treatment_id}/remove")
def remove_treatment(treatment_id: UUID, body: RemoveTreatment, background: BackgroundTasks, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    """Recorded by mistake. The row stays on file with who and why. One a physician signed is a physician's to take off."""
    t = conn.execute("SELECT source FROM treatments WHERE treatment_id = %s AND removed_at IS NULL FOR UPDATE", (treatment_id,)).fetchone()
    if not t:
        raise HTTPException(409, "treatment not found or already taken off")
    if t["source"] == "signed visit" and user["role"] != "provider":
        raise HTTPException(403, "this treatment is part of a signed note: only a physician can take it off")
    t = conn.execute("UPDATE treatments SET removed_at = now(), removed_by = %s, removed_reason = %s WHERE treatment_id = %s RETURNING *",
                     (user["sub"], body.reason, treatment_id)).fetchone()
    _asked(conn, user, t, f"taken off the chart: {body.reason}")
    if t["encounter_id"]:
        letters.note_corrected(conn, t["encounter_id"])   # a letter that named it has gone out
    background.add_task(summary.look, user["clinic"], user["sub"], t["patient_id"], [t["encounter_id"]] if t["encounter_id"] else [r["encounter_id"] for r in conn.execute(
        "SELECT encounter_id FROM encounters WHERE patient_id = %s AND date_of_service = %s AND status IN ('signed', 'billed')", (t["patient_id"], t["done_on"])).fetchall()])
    if any(str(treatment_id) in x["drug"] for x in charges.chart_changed(conn, t)):
        _task(conn, t["patient_id"], t["encounter_id"], "claim-review", "Claim bills a drug that was taken off the chart", t["eye"] if t["eye"] != "NA" else None, "biller",
              detail=f"{t['name']}, {t['drug']}, {t['done_on']}: taken off the chart as wrong ({body.reason}), but the visit's claim had already been approved with that drug. Correct the claim, or take it back.")
    return t


def _asked(conn, user, t, how):
    """The technician's question about this treatment is answered. One question: another treatment with the same words keeps its own."""
    conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = (SELECT task_id FROM tasks WHERE encounter_id = %s AND title = ANY(%s) AND status = 'open' LIMIT 1)",
                 (user["sub"], how, t["encounter_id"], [ask_title(t)[:300], f"Not done: {ask_title(t)}"[:300]]))
