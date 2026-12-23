"""Setting the target pressure of an eye (app/pressure.py): one press on the physician's own signed words, or a number typed once."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import auth, pressure
from .main import app, conn_for

Eyes = dict[Literal["OD", "OS"], Annotated[int, Field(ge=pressure.LOWEST, le=pressure.HIGHEST, strict=True)] | None]


class TargetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    targets: Annotated[Eyes, Field(min_length=1)]      # None takes the target of that eye away
    was: Eyes                                          # the targets that stood on the screen


@app.post("/patients/{patient_id}/iop-target", status_code=201)
def set_target(patient_id: UUID, body: TargetIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone():   # two physicians at once: one after the other
        raise HTTPException(404, "patient not found")
    now = {eye: row["mmhg"] for eye, row in pressure.current(conn, patient_id).items()}
    if any(now.get(eye) != body.was.get(eye) for eye in body.targets):
        raise HTTPException(409, "the target was changed meanwhile: look at the new one first")
    for eye, mmhg in body.targets.items():
        conn.execute("INSERT INTO iop_targets (patient_id, eye, mmhg, set_by) VALUES (%s, %s, %s, %s)", (patient_id, eye, mmhg, user["sub"]))
    return {eye: row["mmhg"] for eye, row in pressure.current(conn, patient_id).items()}
