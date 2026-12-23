"""Phase 3: signed claim -> queue -> X12 837P -> clearinghouse stub."""
import pytest

from app import clearinghouse, worker
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_phase2 import DICTATION


class FakeRedis:
    def __init__(self):
        self.items = []

    def lpush(self, key, value):
        self.items.append((key, value))


def test_claim_to_837(env, tmp_path, monkeypatch):
    queue = FakeRedis()
    monkeypatch.setattr(worker, "redis_client", lambda: queue)
    c = env["client"]
    doc, biller = login(c, "provider@demo.example"), login(c, "biller@demo.example")
    pid = c.post("/patients/search", headers=doc, json={"q": "Placeholder"}).json()[0]["patient_id"]
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=doc,
                  json={"transcript": DICTATION + " Diabetic, no retinopathy OD."}).json()
    claim = c.post(f"/encounters/{eid}/sign", headers=doc, json={"draft_version": note["draft_version"], "findings": note["findings"],
                                                                  "billing": note["billing"]}).json()["claim"]
    cid = claim["claim_id"]
    assert claim["clearinghouse_status"] == "review" and not queue.items  # NCCI pair -> biller reviews first
    assert c.post(f"/claims/{cid}/approve", headers=doc).status_code == 403
    assert c.post(f"/claims/{cid}/approve", headers=biller).status_code == 409   # which drug was injected? (test_clean_claims.py)
    ask = claim["to_do"][0]
    assert ask["kind"] == "drug" and c.post(f"/claims/{cid}/drug", headers=biller, json={"drug": ask["drug"], "not_billed": "a sample"}).status_code == 200
    assert c.post(f"/claims/{cid}/approve", headers=biller).status_code == 200
    assert c.post(f"/claims/{cid}/approve", headers=biller).status_code == 409   # only once
    assert queue.items and cid in queue.items[0][1]                     # queued after commit
    row = next(r for r in c.get("/claims", headers=biller).json() if r["claim_id"] == cid)
    assert row["clearinghouse_status"] == "queued"

    house = clearinghouse.StubClearinghouse(tmp_path)
    assert worker.process(claim["clinic_id"], cid, house) == "accepted"
    assert worker.process(claim["clinic_id"], cid, house) is None        # never submitted twice
    edi = (tmp_path / f"{cid}.837").read_text()
    segs = [s.split("*") for s in edi.rstrip("~").split("~")]
    ids = [s[0] for s in segs]
    assert ids[0] == "ISA" and ids[-1] == "IEA" and len(segs[0]) == 17 and segs[0][15] == "T"
    st, se = ids.index("ST"), ids.index("SE")
    assert int(segs[se][1]) == se - st + 1                               # SE counts ST..SE
    clm = segs[ids.index("CLM")]
    assert clm[2] == "380.00" and clm[5] == "11:B:1"
    assert segs[ids.index("HI")][1:] == ["ABK:H353221", "ABF:E119"]   # principal first
    sv1 = [s for s in segs if s[0] == "SV1"]
    assert [s[1] for s in sv1] == ["HC:92014", "HC:67028:LT", "HC:92134", "HC:92250"]
    assert ["NM1", "IL", "1", "PLACEHOLDER", "BEN"] == segs[ids.index("NM1", ids.index("SBR"))][:5]

    row = next(r for r in c.get("/claims", headers=biller).json() if r["claim_id"] == cid)
    assert row["clearinghouse_status"] == "accepted" and row["clearinghouse_ref"].startswith("STUB-")
    assert row["ack_999"].startswith("A") and "accepted" in row["ack_277ca"]
    assert c.get(f"/encounters/{eid}", headers=doc).json()["status"] == "billed"


@pytest.mark.parametrize("modifiers, points", [
    (["RT"], "2:5:6:1"), (["LT"], "3:4:5:1"), (["25"], "1:2:3:4"), (["50"], "1:2:3:4"), (["RT", "LT"], "1:2:3:4"), (["E1"], "3:4:5:1"),
    (["E3", "59"], "2:5:6:1"), ([], "1:2:3:4")])
def test_a_line_on_one_eye_points_at_that_eyes_diagnoses(modifiers, points):
    from app.x12 import _pointers
    eyes = ["NA", "OD", "OS", "OS", "OU", "OD"]
    assert _pointers({"code": "67028", "modifiers": modifiers}, eyes) == points
    assert _pointers({"code": "67028", "modifiers": ["RT"]}, eyes[2:4]) == "1:2"   # none fits: approved by the biller as it is


@pytest.mark.parametrize("code, picked, eye", [
    ("H35.3211", "OS", "OD"), ("H35.3221", "NA", "OS"), ("H25.13", "OD", "OU"),   # the code decides, not the pick
    ("H04.121", "OS", "OD"), ("H04.122", "OS", "OS"),                            # "of left lacrimal gland"
    ("E11.9", "OD", "NA"),                                                       # diabetes, dictated in a clause about one eye
    ("H33.001", "OD", "OD"), ("H33.001", None, "NA")])                           # a code the set does not know
def test_the_code_says_which_eye_a_diagnosis_is_about(code, picked, eye):
    from app import coding, scribe
    assert coding.eye(coding.resource(), {"code": code, "eye": picked}) == eye
    if picked:
        b = scribe.Billing(visit_code=scribe.Code(code="92012", description="", modifiers=[]), procedures=[], diagnostics=[],
                           icd10_codes=[scribe.Diagnosis(code=code, description="", eye=picked)], ncci_flags=[])
        assert any("picked next to it" in w for w in scribe.claim_warnings(b)) is (code in ("H35.3211", "H25.13", "H04.121"))
