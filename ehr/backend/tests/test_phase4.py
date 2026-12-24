"""Phase 4: schedule -> check-in (270/271) -> Rx + imaging -> prior auth -> claim -> 835 paid/denied -> recall."""
import datetime as dt

from app import clearinghouse, main, worker
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_phase2 import DICTATION
from tests.test_phase3 import FakeRedis


def test_recall_due_parses_plans():
    d = dt.date(2026, 1, 1)
    assert main.recall_due("Plan: return 4 weeks", d) == dt.date(2026, 1, 29)
    assert main.recall_due("RTC 6 months for DFE", d) == d + dt.timedelta(days=180)
    assert main.recall_due("follow up 1 year", d) == dt.date(2027, 1, 1)
    assert main.recall_due("as needed", d) is None
    for said, days in (("See you in six weeks.", 42), ("Come back in a month", 30), ("Return in twelve months", 360), ("see you in 2 weeks", 14),
                       ("Use the drops for two weeks and come back in three months", 90), ("Finish the taper over ten days, then see me in six weeks", 42),
                       ("Use the drops for two weeks before you come back in three months", 90), ("Surgery was one week ago, come back in two months.", 60), ("Come back in twenty four weeks", 168),
                       ("See you in twenty-four months", 720), ("in thirty six weeks", 252), ("six-month follow up", 180),
                       # a near visit named first stays the next one, and "if ..." is not a visit
                       ("1 week, then follow up in 6 months", 7), ("2 weeks, then return in 3 months", 14), ("1 week, 1 month follow up", 7),
                       ("1 day, 1 week and 1 month follow up", 1), ("6 months. Recheck in 1 week if pain", 180), ("3 months; return in 2 days if worse", 90),
                       ("1 year, sooner return in 2 weeks if flashes", 365), ("Drops for 1 week; RTC 3 months", 90), ("Use drops 2 weeks, return 6 weeks", 42),
                       ("Return in 1 week to see if the pressure is down, follow up in 6 months for visual field.", 7),
                       ("Come back in 2 days to check if the ulcer is healing, then return in 3 months.", 2), ("IOP check 1 week, return 3 months.", 7),
                       ("See me in 3 days to see if the defect has closed, and see me in 6 months for dilated exam", 3),
                       ("Return in 2 weeks if still red, return in 1 year for annual exam", 14), ("Follow up in 2 weeks if no better, 6 months otherwise", 14),
                       ("Return in 1 week if pressure still high, otherwise return in 4 months", 7), ("Return in 4 weeks if possible, return in 6 months for photos", 28),
                       ("Pressure check in 1 week with the technician, return in 4 months to see me", 7), ("Suture removal in 1 week, return in 1 month", 7),
                       ("Wound check 2 days then follow up 1 month", 2), ("Bandage lens removal 3 days, follow up 1 month", 3),
                       ("Continue timolol for 2 weeks, return in 3 months", 90), ("Continue timolol for 1 month and follow up at 3 months", 90),
                       ("Your last visit was 6 months ago, return in 12 months", 360), ("Follow up on your 2 week drops in 3 months", 90),
                       ("Continue the drops and follow up in 4 weeks", 28), ("follow up for a pressure check in 1 week", 7),
                       ("1 month IOP check, 6 months follow up with visual field", 30), ("3 weeks then recheck in 6 months", 21),
                       ("Pressure check for the left eye in 1 week, return in 4 months", 7),
                       ("IOP check for steroid response 1 week, return 3 months", 7),
                       ("Post-op check for cataract surgery in 1 day, 1 week, 1 month", 1),
                       ("Check for infection in 2 days, return in 1 month", 2),
                       ("Eylea injection for wet AMD in 4 weeks, OCT in 8 weeks", 28),
                       ("Schedule for cataract surgery in 1 week, post op 1 day", 7),
                       ("Visual field for glaucoma in 6 months, sees me in 12 months", 180),
                       ("Start latanoprost with pressure check in 1 month, return in 6 months", 30),
                       ("Start latanoprost and see in 1 month, then 4 months", 30),
                       ("Continue drops and pressure check in 2 weeks, return in 3 months", 14),
                       ("Taper prednisolone and check in 2 weeks, follow up in 3 months", 14),
                       ("Suture removal over at the surgery center in 2 weeks, return in 3 months", 14),
                       ("Return in 2 weeks for drops check, then 6 months", 14),
                       ("2 weeks drops check, 3 months return", 14),
                       ("Doxycycline for 1 month, return in 3 months", 90),
                       ("Taper prednisolone over 4 weeks, return in 3 months", 90),
                       ("2 weeks of drops, return in 3 months", 90)):
        assert main.recall_due(main.spoken_interval(said), d) == d + dt.timedelta(days=days)
    assert main.recall_due(main.spoken_interval("use the drops four times a day"), d) is None
    assert main.recall_due(main.spoken_interval("Taper over the next week, return in 3 months"), d) == d + dt.timedelta(days=90)
    for said, days in (("Repeat OCT next year, return in 4 weeks", 28), ("Cataract surgery OD next month, return in 1 week", 7),
                       ("Taper Pred Forte next week, return in 3 months", 90), ("Refer to retina next week, return 6 months", 180),
                       ("We'll do the field next year and see you back in six months", 180),
                       ("Follow up with retina next week, return 6 months", 180)):
        assert main.recall_due(main.spoken_interval(said), d) == d + dt.timedelta(days=days), said


def test_next_day_returns_have_a_date():
    d = dt.date(2026, 1, 1)
    for said, days in (("Return tomorrow for pressure check", 1), ("Start drops. Come back tomorrow", 1), ("RTC in 24 hours", 1),
                       ("See me in 48 hours", 2), ("Recheck IOP in the morning", 1), ("follow-up the next day", 1),
                       ("Return in forty-eight hours, or tomorrow if worse", 2), ("Return for recheck of IOP 48 tomorrow", 1), ("Recheck pressure 48 OD tomorrow", 1),
                       ("See you tomorrow, then return in 1 week", 1), ("I'll see you tomorrow", 1), ("F/u tomorrow", 1), ("F/U 24 hours", 1),
                       ("Follow up the next day for pressure", 1), ("Pressure check tomorrow, return 4 weeks", 1), ("RTC 24-hour pressure check", 1),
                       ("Tomorrow, then 4 weeks", 1), ("48 hours", 2), ("Come in tomorrow, then return 4 weeks", 1), ("Check IOP tomorrow", 1)):
        assert main.next_day_return(said, d) == d + dt.timedelta(days=days), said
    for said in ("Return in 4 weeks", "Drops in the morning, return 4 weeks", "Return 4 weeks. Surgery tomorrow",
                 "Return 4 weeks, drops in the morning", "Patient returns today for follow up", "",
                 "Return in 6 months for IOP check in the morning", "Return 1 year or sooner with flashes lasting over 24 hours",
                 "Follow up in 1 year call if flashes within 24 hours", "Return in 3 months and continue timolol in the morning",
                 "Return 1 week after surgery tomorrow", "Return to clinic if symptoms do not improve in 48 hours", "Return to work tomorrow", "Return to driving tomorrow",
                 "May return to contact lens wear in 48 hours", "We will call you back tomorrow with results", "Cut back drops tomorrow",
                 "RTC 3m and timolol in the morning", "Return 6-month IOP check in the morning", "To be seen by retina tomorrow",
                 "Go back on timolol in the morning", "Return for any vision loss lasting over 24 hours"):
        assert main.next_day_return(said, d) is None, said


def test_270_segments():
    edi = __import__("app.x12", fromlist=["x"]).build_270(
        {"first_name": "Ben", "last_name": "Placeholder", "dob": dt.date(1949, 11, 2), "insurance_payer_id": "P1",
         "insurance_member_id": "M1", "clinic_name": "Demo", "clinic_npi": "1234567893"}, 7)
    segs = [s.split("*") for s in edi.rstrip("~").split("~")]
    ids = [s[0] for s in segs]
    assert ids[0] == "ISA" and segs[0][15] == "T" and segs[ids.index("ST")][1] == "270"
    assert int(segs[ids.index("SE")][1]) == ids.index("SE") - ids.index("ST") + 1
    assert segs[ids.index("EQ")] == ["EQ", "30"]


def test_full_patient_trip(env, tmp_path, monkeypatch):
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))
    queue = FakeRedis()
    monkeypatch.setattr(worker, "redis_client", lambda: queue)
    c = env["client"]
    doc, tech, biller = (login(c, f"{r}@demo.example") for r in ("provider", "technician", "biller"))
    pid = c.post("/patients/search", headers=doc, json={"q": "Synthetic"}).json()[0]["patient_id"]
    prov = c.get("/providers", headers=tech).json()[0]["user_id"]

    # 1. schedule, 2. check-in: insurance verified (stub 271), visit opened
    when = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    appt = c.post("/appointments", headers=tech, json={"patient_id": pid, "provider_id": prov,
                                                         "starts_at": when, "reason": "blurry vision OS"}).json()
    day = c.get("/appointments", headers=tech).json()
    assert any(a["appointment_id"] == appt["appointment_id"] for a in day)
    ci = c.post(f"/appointments/{appt['appointment_id']}/check-in", headers=tech).json()
    assert ci["eligibility"]["active"] and float(ci["eligibility"]["copay"]) == 40
    assert (tmp_path / f"elig-{pid}.270").read_text().startswith("ISA")
    eid = ci["encounter"]["encounter_id"]
    assert c.post(f"/appointments/{appt['appointment_id']}/check-in", headers=tech).status_code == 409

    # 3. technician orders OCT, provider reads it; contact lens Rx with validation (glasses are written by the signature: test_glasses)
    st = c.post(f"/encounters/{eid}/imaging", headers=tech, json={"kind": "oct_macula", "eye": "OS"}).json()
    assert c.put(f"/imaging/{st['study_id']}", headers=tech, json={"interpretation": "x", "image_revision": 0}).status_code == 403
    assert c.put(f"/imaging/{st['study_id']}", headers=doc,
                 json={"interpretation": "Subretinal fluid OS", "image_revision": 0}).json()["reviewed_by"]
    bad = {"kind": "contacts", "od": {"sph": -2.25, "cyl": -0.5, "bc": 8.6, "dia": 14.2}, "os": {"sph": -2.0, "bc": 8.6, "dia": 14.2}}
    assert c.post(f"/encounters/{eid}/prescriptions", headers=doc, json=bad).status_code == 422   # cyl without axis
    rx = {"kind": "contacts", "od": {"sph": -2.25, "cyl": -0.5, "axis": 90, "add": 2.0, "bc": 8.6, "dia": 14.2},
          "os": {"sph": -2.0, "add": 2.0, "bc": 8.6, "dia": 14.2}, "pd_mm": 63}
    assert c.post(f"/encounters/{eid}/prescriptions", headers=doc, json=rx).status_code == 201
    e = c.get(f"/encounters/{eid}", headers=doc).json()
    assert c.post(f"/encounters/{eid}/prescriptions", headers=doc, json={**rx, "kind": "glasses"}).status_code == 422
    assert len(e["prescriptions"]) == 1 and e["imaging"][0]["interpretation"]

    # 4. sign with an injection but NO prior auth -> claim accepted, then the 835 denies it CO-197
    note = c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": DICTATION}).json()
    claim = c.post(f"/encounters/{eid}/sign", headers=doc,
                   json={"draft_version": note["draft_version"], "findings": note["findings"], "billing": note["billing"]}).json()["claim"]
    cid, house = claim["claim_id"], clearinghouse.StubClearinghouse(tmp_path)
    drug = claim["to_do"][0]["drug"]                                              # nobody said which drug: the biller is asked (test_clean_claims.py)
    assert c.post(f"/claims/{cid}/drug", headers=biller, json={"drug": drug, "not_billed": "a sample"}).status_code == 200
    assert c.post(f"/claims/{cid}/approve", headers=biller).status_code == 200   # NCCI pair: reviewed first
    assert worker.process(claim["clinic_id"], cid, house) == "accepted"
    r = c.post(f"/claims/{cid}/remit", headers=biller).json()
    assert r["clearinghouse_status"] == "denied" and r["denial_code"] == "CO-197"

    # 5. biller gets the prior auth, replaces the denied claim, payment posts
    pa = c.post(f"/patients/{pid}/prior-auths", headers=biller,
                json={"cpt_code": "67028", "drug": "Avastin", "eye": "OS"}).json()
    assert pa["status"] == "approved" and pa["auth_number"].startswith("PA-STUB")
    assert c.post(f"/patients/{pid}/prior-auths", headers=biller,
                  json={"cpt_code": "67028", "drug": "Vabysmo"}).json()["status"] == "denied"
    assert c.post(f"/claims/{cid}/resubmit", headers=biller).status_code == 409   # the payer has it: replace, never repeat
    old = c.get(f"/claims/{cid}", headers=biller).json()
    assert old["auth_on_file"] == pa["auth_number"]
    fixed = c.post(f"/claims/{cid}/correct", headers=biller, json={
        "reason": "prior authorization obtained", "cpt_codes": [{k: v for k, v in x.items() if k != "charge"} for x in old["cpt_codes"]], "icd10_codes": old["icd10_codes"],
        "prior_auth_number": pa["auth_number"]}).json()
    cid = fixed["claim_id"]
    assert c.post(f"/claims/{cid}/approve", headers=biller).status_code == 200
    assert worker.process(claim["clinic_id"], cid, house) == "accepted"
    paid = c.post(f"/claims/{cid}/remit", headers=biller).json()
    assert paid["clearinghouse_status"] == "paid" and float(paid["paid_amount"]) == round(380 * 0.8 - 40, 2)
    assert float(paid["patient_responsibility"]) == 40

    # 6. the plan "return 4 weeks" became a recall; scheduling it books the next appointment
    rec = [x for x in c.get("/recalls", headers=tech).json() if x["patient_id"] == pid]
    assert rec and rec[0]["due_on"] == str(dt.date.today() + dt.timedelta(days=28))
    nxt = c.post(f"/recalls/{rec[0]['recall_id']}/schedule", headers=tech,
                 json={"starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=28)).isoformat()})
    assert nxt.status_code == 201
    chart = c.get(f"/patients/{pid}", headers=doc).json()
    assert len(chart["appointments"]) == 2 and chart["recalls"][0]["status"] == "scheduled"
    assert chart["prior_auths"] and chart["prescriptions"] and chart["imaging"] and chart["eligibility"]

    # other clinic sees none of it
    other = login(c, "provider@other.example")
    assert c.get(f"/patients/{pid}", headers=other).status_code == 404
    assert c.post(f"/claims/{cid}/remit", headers=login(c, "biller@other.example")).status_code == 409
