"""Clinical safety at /sign (the brief's priority one): the server decides what may be signed, never the browser."""
import psycopg
import pytest

from app import config, scribe
from tests.review_util import acks_for  # noqa: E402
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

TEXT = "Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year."


@pytest.fixture
def risky(monkeypatch):
    """A scribe that makes the mistakes an LLM can make: a finding put on the wrong eye ("cornea clear OD" -> OS),
    one copied to the wrong eye from an OS quote, and one invented with no quote at all."""
    real = scribe.structure

    def fake(masked, baseline):
        r = real(masked, baseline)
        r.findings.cornea_os = "clear"
        r.evidence.append(scribe.Evidence(field="cornea_os", quote="Cornea OD clear"))
        r.findings.lens_od = "2+ NS"
        r.evidence.append(scribe.Evidence(field="lens_od", quote="Lens OS 2+ NS"))
        r.findings.macula_os = "drusen"                      # nothing dictated about the macula
        return r
    monkeypatch.setattr(scribe, "structure", fake)


def visit(c, doc, text=TEXT):
    pid = c.post("/patients/search", headers=doc, json={"q": "Mockridge"}).json()[0]["patient_id"]
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": text}).json()
    body = {k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    return eid, note, body


def ids(note):
    return {scribe.item_id(scribe.ReviewItem(**i)) for i in note["review"]}


def test_wrong_laterality_and_missing_evidence_are_caught(env, risky):
    c = env["client"]
    doc = login(c, "provider@demo.example")
    eid, note, body = visit(c, doc)
    assert {"laterality:cornea_os", "laterality:lens_od", "unsupported:macula_os"} <= ids(note)
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json=body)
    assert r.status_code == 422
    text = " ".join(r.json()["detail"]["problems"])
    assert "cornea_os" in text and "lens_od" in text and "macula_os" in text


def test_manipulated_request_cannot_bypass_review(env, risky):
    c = env["client"]
    doc = login(c, "provider@demo.example")
    eid, note, body = visit(c, doc)
    # made-up acknowledgements, a client-side "review: []" and a "safe" flag are not accepted
    for extra in ({"acknowledged": ["anything", "laterality:lens_os", "unsupported:-"]},
                  {"review": []}, {"safe_to_sign": True}):
        r = c.post(f"/encounters/{eid}/sign", headers=doc, json={**body, **extra})
        assert r.status_code == 422, extra
    # signing an older draft than the latest, or with no draft at all, is refused
    c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": TEXT})
    assert c.post(f"/encounters/{eid}/sign", headers=doc, json=body).status_code == 409
    pid = c.post("/patients/search", headers=doc, json={"q": "Mockridge"}).json()[0]["patient_id"]
    empty = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]
    r = c.post(f"/encounters/{empty}/sign", headers=doc, json={**body, "draft_version": 1})
    assert r.status_code == 422 and "no draft" in r.text
    # the assessment cannot be acknowledged away
    eid, note, body = visit(c, doc)
    body["findings"]["assessment_text"] = ""
    body["acknowledgements"] = acks_for(c, doc, eid, body)
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json=body)
    assert r.status_code == 422 and "assessment is required" in r.text


def test_edit_does_not_clear_warnings(env, risky):
    c = env["client"]
    doc = login(c, "provider@demo.example")
    eid, note, body = visit(c, doc)
    body["findings"]["lens_od"] = "1+ NS"              # edited, but the edit is not a confirmation
    body["findings"]["cornea_os"] = None               # removed: its own item no longer applies
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json=body).json()["detail"]["problems"]
    assert any("lens_od" in p for p in r) and any("macula_os" in p for p in r)   # unrelated item untouched
    assert not any("cornea_os" in p for p in r)
    body["acknowledgements"] = acks_for(c, doc, eid, body, {"laterality:lens_od"})
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json=body).json()["detail"]["problems"]
    assert len(r) == 1 and "macula_os" in r[0]          # one ack clears one item only
    body["acknowledgements"] += acks_for(c, doc, eid, body, {"unsupported:macula_os"})
    s = c.post(f"/encounters/{eid}/sign", headers=doc, json=body)
    assert s.status_code == 200, s.text
    signed = next(n for n in c.get(f"/encounters/{eid}", headers=doc).json()["notes"] if n["kind"] == "signed")
    content = signed["content"]
    assert content["provenance"]["lens_od"]["source"] == "physician"
    assert content["provenance"]["lens_os"] == {"source": "dictation", "quotes": ["Lens OS 2+ NS"]}
    changes = {(x["field"], x["change"]) for x in content["corrections"]}
    assert ("lens_od", "changed") in changes and ("cornea_os", "removed") in changes
    assert {a["id"] for a in content["acknowledged"]} == {"laterality:lens_od", "unsupported:macula_os"}
    assert content["draft_simulated"] is True and content["prompt_version"]


def test_signed_record_is_locked_and_amendments_keep_versions(env):
    c = env["client"]
    doc, tech = login(c, "provider@demo.example"), login(c, "technician@demo.example")
    eid, note, body = visit(c, doc)
    assert c.post(f"/encounters/{eid}/sign", headers=doc, json=body).status_code == 200
    before = c.get(f"/encounters/{eid}", headers=doc).json()["notes"]
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"iop_od": 30}).status_code == 409
    assert c.post(f"/encounters/{eid}/process", headers=doc, json={"transcript": TEXT}).status_code == 409
    assert c.post(f"/encounters/{eid}/amend", headers=doc, json={"text": "Addendum: dilated OU."}).status_code == 201
    after = c.get(f"/encounters/{eid}", headers=doc).json()["notes"]
    assert after[:len(before)] == before and after[-1]["kind"] == "amendment"
    # below the API too: the app role cannot rewrite notes, and nobody can change a signed visit's findings or reopen it
    with psycopg.connect(config.DATABASE_URL) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE notes SET content = '{}'")
    with psycopg.connect(env["owner"]) as conn:
        for stmt in (f"UPDATE clinical_findings SET lens_os = 'x' WHERE encounter_id = '{eid}'",
                     f"DELETE FROM clinical_findings WHERE encounter_id = '{eid}'",
                     f"UPDATE encounters SET status = 'in-progress' WHERE encounter_id = '{eid}'"):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(stmt)
            conn.rollback()


def test_only_the_encounters_provider_can_sign(env):
    c = env["client"]
    doc = login(c, "provider@demo.example")
    eid, note, body = visit(c, doc)
    for role in ("technician", "frontdesk", "biller", "admin"):
        assert c.post(f"/encounters/{eid}/sign", headers=login(c, f"{role}@demo.example"), json=body).status_code == 403
    assert c.post(f"/encounters/{eid}/sign", headers=login(c, "provider@other.example"), json=body).status_code == 404
    assert c.post(f"/encounters/{eid}/sign", json=body).status_code == 401


def test_provisional_draft_never_reaches_the_record(env):
    c = env["client"]
    doc = login(c, "provider@demo.example")
    pid = c.post("/patients/search", headers=doc, json={"q": "Mockridge"}).json()[0]["patient_id"]
    eid = c.post("/encounters", headers=doc, json={"patient_id": pid}).json()["encounter_id"]
    p = c.post(f"/encounters/{eid}/process?provisional=true", headers=doc, json={"transcript": TEXT}).json()
    assert p["provisional"] is True and p["draft_version"] is None and p["simulated"] is True
    assert c.get(f"/encounters/{eid}", headers=doc).json()["notes"] == []
    body = {"draft_version": 1, **{k: p[k] for k in ("findings", "billing")}}
    r = c.post(f"/encounters/{eid}/sign", headers=doc, json=body)
    assert r.status_code == 422 and "no draft" in r.text
