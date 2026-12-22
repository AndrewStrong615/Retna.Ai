"""Phase 2: de-identification, dictation -> structured note + codes (mock scribe), sign."""
import datetime as dt

import psycopg

from app import deid
from tests.test_phase1 import env, login, pytestmark  # noqa: F401  (shared DB fixture)

DICTATION = ("Ada Synthetic, DOB 3/14/1957, phone 214-555-0199. Lids OU clear. Conj OU white and quiet. "
             "Trace cell OD. Cornea OS clear. Lens OU 2+ NS. Macula OU flat. Nerve OD 0.3 cup. "
             "OCT macula today. Fundus photos taken. Eylea injection OS. "
             "Assessment: wet AMD OS. Plan: return 4 weeks.")


def test_deid_masks_identifiers_keeps_clinical_shorthand():
    out = deid.mask(DICTATION + " Email ada@clinic.example.", "Ada", "Synthetic", dt.date(1957, 3, 14))
    for leak in ("Ada", "Synthetic", "1957", "555-0199", "ada@"):
        assert leak not in out
    for keep in ("Trace cell OD", "2+ NS", "0.3 cup", "Eylea injection OS"):
        assert keep in out


def test_visit_process_and_sign(env):
    c = env["client"]
    doc, tech = login(c, "provider@demo.example"), login(c, "technician@demo.example")
    pid = c.post("/patients/search", headers=doc, json={"q": "Synth"}).json()[0]["patient_id"]
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]
    c.put(f"/encounters/{eid}/findings", headers=tech, json={"va_sc_od": "20/30", "iop_od": 14})
    assert c.post(f"/encounters/{eid}/process", headers=tech,
                  json={"transcript": DICTATION}).status_code == 403

    r = c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": DICTATION})
    assert r.status_code == 200, r.text
    note = r.json()
    assert "Synthetic" not in note["sent_to_llm"] and "[DOB]" in note["sent_to_llm"]
    assert note["baseline"] == {"va_sc_od": "20/30", "iop_od": 14}
    assert note["findings"]["anterior_chamber_od"] == "Trace cell"
    assert note["findings"]["lens_os"] == "2+ NS" and note["findings"]["periphery_od"] is None
    assert note["billing"]["procedures"][0]["modifiers"] == ["LT"]
    assert note["billing"]["ncci_flags"] and not note["problems"]

    bad = {"draft_version": note["draft_version"], "findings": note["findings"], "billing": {**note["billing"], "procedures": [
        {"code": "67028", "description": "Intravitreal injection", "modifiers": []}]}}
    assert c.post(f"/encounters/{eid}/sign", headers=doc, json=bad).status_code == 422  # no -RT/-LT

    r = c.post(f"/encounters/{eid}/sign", headers=doc,
               json={"draft_version": note["draft_version"], "findings": note["findings"], "billing": note["billing"]})
    assert r.status_code == 200, r.text
    claim = r.json()["claim"]
    assert claim["modifiers"] == ["LT"] and float(claim["total_charges"]) == 380.0
    got = c.get(f"/encounters/{eid}", headers=doc).json()
    assert got["status"] == "signed" and got["findings"]["iop_od"] == 14   # tech vitals kept
    # a signed note is locked
    assert c.put(f"/encounters/{eid}/findings", headers=doc, json={"lens_os": "x"}).status_code == 409
    assert c.post(f"/encounters/{eid}/sign", headers=doc,
                  json={"draft_version": note["draft_version"], "findings": note["findings"], "billing": note["billing"]}).status_code == 409
    assert any(e["encounter_id"] == eid for e in c.get("/encounters", headers=doc).json())
    with psycopg.connect(env["owner"]) as conn:
        n = conn.execute("SELECT count(*) FROM audit_logs WHERE table_name = 'billing_claims' "
                         "AND action = 'CREATE'").fetchone()[0]
    assert n == 1
