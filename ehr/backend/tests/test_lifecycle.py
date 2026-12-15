"""The brief's end-to-end scenario (section 23), steps 1-24, plus its failure cases, on synthetic patients."""
import datetime as dt

import jwt

from app import auth, clearinghouse, config, erx, main, scribe, worker
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_phase3 import FakeRedis

DICTATION = ("Lids OU normal. Cornea OD clear. Lens OS possibly early cataract. Macula OS flat. IOP OD 24. "
             "Assessment: primary open angle glaucoma OU. Plan: start timolol 0.5% OU bid. "
             "Order visual field OU. Return 6 weeks.")


def test_review_checks_catch_unsupported_and_wrong_eye():
    r = scribe.ScribeResult(
        findings=scribe.Exam(lens_od="2+ NS", macula_os="drusen", assessment_text="x", plan_text="y"),
        billing=scribe.Billing(visit_code=scribe.Code(code="92012", description="", modifiers=[]),
                               procedures=[], diagnostics=[], icd10_codes=[], ncci_flags=[]),
        evidence=[scribe.Evidence(field="lens_od", quote="lens OS 2+ NS")])
    items = {scribe.item_id(i) for i in scribe.review(r, "Lens OS 2+ NS. Macula clear.", {"iop_os": 15})}
    assert "laterality:lens_od" in items          # quote says OS, field is OD
    assert "unsupported:macula_os" in items       # no quote at all: never invent a finding


def test_patient_day_end_to_end(env, tmp_path, monkeypatch):
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))
    queue = FakeRedis()
    monkeypatch.setattr(worker, "redis_client", lambda: queue)
    c = env["client"]
    desk, tech, doc, biller, admin = (login(c, f"{r}@demo.example")
                                      for r in ("frontdesk", "technician", "provider", "biller", "admin"))

    # 1. register; the same name + DOB again is caught as a possible duplicate
    new = {"first_name": "Hal", "last_name": "Testcase", "dob": "1960-05-05", "phone": "214-555-0100",
           "insurance_payer_id": "DEMO-PAYER", "insurance_member_id": "M-HAL"}
    pid = c.post("/patients", headers=desk, json=new).json()["patient_id"]
    dup = c.post("/patients", headers=desk, json=new)
    assert dup.status_code == 409 and dup.json()["detail"]["possible_duplicates"][0]["patient_id"] == pid
    assert c.get("/patients?q=1960-05-05", headers=desk).json()[0]["patient_id"] == pid
    assert c.post(f"/patients/{pid}/allergies", headers=desk, json={"substance": "sulfa", "reaction": "rash"}).status_code == 201
    assert c.post(f"/patients/{pid}/problems", headers=tech,
                  json={"description": "Asthma", "code": "J45.909"}).status_code == 201
    assert c.post(f"/patients/{pid}/medications", headers=tech, json={"name": "Albuterol inhaler"}).status_code == 201

    # 2-5. book, check in (eligibility through the test clearinghouse), visit opens
    prov = c.get("/providers", headers=desk).json()[0]["user_id"]
    appt = c.post("/appointments", headers=desk, json={"patient_id": pid, "provider_id": prov, "reason": "glaucoma check",
                                                        "starts_at": dt.datetime.now(dt.timezone.utc).isoformat()}).json()
    ci = c.post(f"/appointments/{appt['appointment_id']}/check-in", headers=desk).json()
    assert ci["eligibility"]["active"] and "stub" in ci["eligibility"]["detail"]
    eid = ci["encounter"]["encounter_id"]

    # 6-7. technician: VA + IOP; a different second value is refused unless confirmed
    assert c.post(f"/encounters/{eid}/intake-done", headers=tech).status_code == 422   # nothing entered yet
    assert c.put(f"/encounters/{eid}/findings", headers=tech,
                 json={"va_sc_od": "20/25", "va_sc_os": "20/40", "iop_od": 18, "iop_os": 17}).status_code == 200
    clash = c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_od": 21})
    assert clash.status_code == 409 and clash.json()["detail"]["conflicts"]["iop_od"] == {"on_file": "18", "new": "21"}
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_od": 18}).status_code == 200   # same value ok
    assert c.post(f"/encounters/{eid}/intake-done", headers=tech).json()["intake_done_at"]

    # 8-9. physician opens a prepared encounter: measurements, allergies, problems, meds, insurance
    e = c.get(f"/encounters/{eid}", headers=doc).json()
    ctx = e["context"]
    assert e["findings"]["iop_od"] == 18 and ctx["allergies"][0]["substance"] == "sulfa"
    assert ctx["problems"][0]["code"] == "J45.909" and ctx["medications"][0]["name"] == "Albuterol inhaler"
    assert ctx["eligibility"]["active"] and ctx["rules_version"]

    # 10-16. dictation -> structured draft with evidence and review items, nothing saved to the chart yet
    note = c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": DICTATION}).json()
    f = note["findings"]
    assert f["lids_od"] == f["lids_os"] == "normal" and f["cornea_od"] == "clear" and f["cornea_os"] is None
    assert f["periphery_od"] is None                                      # never filled with an assumed normal
    review = {scribe.item_id(scribe.ReviewItem(**i)) for i in note["review"]}
    assert "uncertain:lens_os" in review and "contradiction:iop_od" in review
    assert [d["code"] for d in note["billing"]["icd10_codes"]] == ["H40.1130"]   # hedged cataract not coded
    assert note["medications"][0]["name"] == "timolol 0.5%" and note["orders"][0]["eye"] == "OU"
    assert any(a["id"] == "cds:disease:timolol 0.5%" for a in note["alerts"])  # timolol + asthma
    assert e["findings"]["lens_os"] is None                               # draft did not touch the record

    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json=body)
    assert r.status_code == 422 and len(r.json()["detail"]["problems"]) == 3   # 2 review items + timolol alert

    # 17-18. physician corrects / confirms, swaps to a safer drug, signs
    body["findings"]["lens_os"] = "early nuclear sclerosis"
    body["medications"] = [{"name": "dorzolamide 2%", "eye": "OU", "sig": "tid"}]   # sulfa allergy -> stop
    body["acknowledged"] = ["uncertain:lens_os", "contradiction:iop_od"]
    live = c.post(f"/encounters/{eid}/check-meds", headers=doc, json={"medications": body["medications"]}).json()
    assert live[0]["id"] == "cds:allergy:dorzolamide 2%"
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json=body)
    assert r.status_code == 422 and "sulfa" in r.text
    body["medications"] = [{"name": "latanoprost 0.005%", "eye": "OU", "sig": "1 drop qHS"}]
    body["telemetry"] = {"active_seconds": 48, "edits": 2}
    from tests.review_util import sign_confirming
    s = sign_confirming(c, doc, eid, body).json()
    assert s["status"] == "signed" and s["claim"]["clearinghouse_status"] == "pending" and not s["claim_review"]
    assert c.post(f"/encounters/{eid}/sign", headers=doc, json=body).status_code == 409   # double click: no 2nd claim

    # 19. downstream work: problems, medication (eRx not live -> not-sent + task), order, follow-up recall
    chart = c.get(f"/patients/{pid}", headers=doc).json()
    assert {p["code"] for p in chart["problems"]} == {"J45.909", "H40.1130"}
    rx = next(m for m in chart["medications"] if m["name"].startswith("latanoprost"))
    assert rx["erx_status"] == "not-sent"
    kinds = {t["kind"]: t for t in chart["tasks"]}
    assert set(kinds) == {"rx", "order", "follow-up"} and kinds["order"]["role"] == "technician"
    assert chart["recalls"][0]["due_on"] == str(dt.date.today() + dt.timedelta(days=42))
    versions = [(n["kind"], n["version"]) for n in c.get(f"/encounters/{eid}", headers=doc).json()["notes"]]
    assert versions == [("ai_draft", 1), ("signed", 2)]
    desk_tasks = c.get("/tasks", headers=desk).json()
    assert any(t["patient_id"] == pid and t["kind"] == "follow-up" for t in desk_tasks)

    # 20-23. clean claim went straight to the queue (clinic policy); 837 -> test clearinghouse -> 999 + 277CA
    cid = s["claim"]["claim_id"]
    assert any(cid in v for _, v in queue.items)
    assert worker.process(s["claim"]["clinic_id"], cid, clearinghouse.StubClearinghouse(tmp_path)) == "accepted"
    row = next(x for x in c.get("/claims", headers=biller).json() if x["claim_id"] == cid)
    assert row["ack_999"] and "A1" in row["ack_277ca"]

    # 24. record stays readable; corrections are new versions, the signed one is untouched
    amend = c.post(f"/encounters/{eid}/amend", headers=doc, json={"text": "Gonioscopy: open angles OU."})
    assert amend.status_code == 201 and amend.json()["version"] == 3
    assert c.post(f"/encounters/{eid}/amend", headers=tech, json={"text": "x"}).status_code == 403
    m = c.get("/reports/metrics", headers=admin).json()
    assert m["visits"]["timed"] >= 1 and m["visits"]["median_seconds"] is not None


def test_failures(env, tmp_path, monkeypatch):
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))
    c = env["client"]
    doc, desk, biller = login(c, "provider@demo.example"), login(c, "frontdesk@demo.example"), login(c, "biller@demo.example")
    pid = c.post("/patients", headers=desk, json={"first_name": "Ivy", "last_name": "Nomember",
                                                   "dob": "1970-01-01"}).json()["patient_id"]
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]

    # AI unavailable: 502 with a clear message, nothing stored
    def down(*a):
        raise scribe.ScribeError("unavailable", "AI service unavailable", retryable=True)
    monkeypatch.setattr(scribe, "structure", down)
    r = c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": DICTATION})
    assert r.status_code == 503 and "kept on screen" in r.text
    assert c.get(f"/encounters/{eid}", headers=doc).json()["notes"] == []
    monkeypatch.undo()
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))

    # missing medical information: no assessment -> flagged, and no diagnosis -> cannot sign
    note = c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": "Lids OU normal."}).json()
    assert any(i["kind"] == "missing" and i["field"] == "assessment_text" for i in note["review"])
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json={"draft_version": note["draft_version"], "findings": note["findings"], "billing": note["billing"]})
    assert r.status_code == 422 and "ICD-10" in r.text

    # clearinghouse rejection: no member ID -> 277CA rejects -> biller can resubmit after fixing
    note = c.post(f"/encounters/{eid}/process", headers=doc,
                  json={"transcript": "Lens OU 1+ NS. Assessment: cataract OU. Plan: return 1 year."}).json()
    s = c.post(f"/encounters/{eid}/sign", headers=doc, json={k: note[k] for k in ("draft_version", "findings", "billing")}).json()
    cid = s["claim"]["claim_id"]
    assert worker.process(s["claim"]["clinic_id"], cid, clearinghouse.StubClearinghouse(tmp_path)) == "rejected"
    assert c.patch(f"/patients/{pid}", headers=desk, json={"insurance_member_id": "M-IVY"}).status_code == 200
    assert c.post(f"/claims/{cid}/resubmit", headers=biller).status_code == 200

    # failed prescription transmission never reports "sent"
    net = erx.FakeNetwork(fail=True)
    monkeypatch.setattr(erx, "get", lambda: net)
    eid2 = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid2}/process", headers=doc, json={"transcript":
                  "Lens OU 1+ NS. Assessment: cataract OU. Plan: start artificial tears OU qid."}).json()
    c.post(f"/encounters/{eid2}/sign", headers=doc, json={k: note[k] for k in ("draft_version", "findings", "billing", "medications")})
    meds = c.get(f"/patients/{pid}", headers=doc).json()["medications"]
    assert meds[0]["erx_status"] == "failed"

    # expired session and another clinic
    old = jwt.encode({"sub": "x", "clinic": "y", "role": "provider", "typ": "access",
                      "exp": dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)}, config.JWT_SECRET, "HS256")
    assert c.get("/patients", headers={"Authorization": "Bearer " + old}).status_code == 401
    other = login(c, "provider@other.example")
    assert c.get(f"/encounters/{eid}", headers=other).status_code == 404
    assert c.post(f"/patients/{pid}/allergies", headers=login(c, "frontdesk@other.example"),
                  json={"substance": "x"}).status_code == 404
