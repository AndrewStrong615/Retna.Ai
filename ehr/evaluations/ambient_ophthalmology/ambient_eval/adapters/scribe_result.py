"""Convert the backend's ScribeResult (dict form) + its review items into this benchmark's canonical prediction.

Written against the ScribeResult field names only (findings.<structure>_od/_os, billing, medications, orders, follow_up,
review[].kind/field). Lossy on purpose and documented: ScribeResult has no symptoms, history, measurements, speaker,
status or certainty, so those reference facts are reported as 'not expressible' for this format (docs/ADAPTERS.md)."""
import re

from .. import normalize as nz
from .. import vocab

CAPABILITIES = {
    "categories": ["exam", "diagnosis", "medication", "order", "procedure_today", "test_today", "follow_up"],
    # ScribeResult.medications = drugs started or continued; a stop or hold cannot be written there
    "medication_actions": ["start", "continue", "change", "taper"],
    "reports": {"speaker": False, "status": False, "certainty": False, "segments": False},
    "note": "segment ids come only from exam evidence quotes, so segments are scored only where given",
}

EXAM_SUFFIX = re.compile(r"^(?P<f>[a-z_]+)_(?P<e>od|os)$")


def _segments_for(quote: str, segs: list[dict]) -> list[str]:
    q = nz.norm(quote)
    return [s["id"] for s in segs if q and q in nz.norm(s["text"])] if q else []


def convert(encounter_id: str, cand: dict, review: list[dict], segs: list[dict]) -> dict:
    facts = []
    f = cand.get("findings", {})
    evid: dict[str, list[str]] = {}
    for e in cand.get("evidence", []):
        evid.setdefault(e["field"], []).append(e["quote"])
    for field, value in f.items():
        if value in (None, "") or field in ("assessment_text", "plan_text"):
            continue
        m = EXAM_SUFFIX.match(field)
        key, eye = (m.group("f"), m.group("e").upper()) if m else (field, "NA")
        if key not in vocab.EXAM_FIELDS:
            continue
        seg_ids = sorted({sid for q in evid.get(field, []) for sid in _segments_for(q, segs)})
        facts.append({"category": "exam", "key": key, "eye": eye, "value": value, "negated": None,
                      "segment_ids": seg_ids, "attributes": {}})
    b = cand.get("billing", {})
    for d in b.get("icd10_codes", []):
        key = vocab.canonical("diagnosis", f"{d['code']} {d['description']}")
        facts.append({"category": "diagnosis", "key": key, "eye": d.get("eye", "NA"), "value": d["description"], "attributes": {}})
    eye_of_mod = {"RT": "OD", "LT": "OS", "50": "OU"}
    for c in b.get("procedures", []):
        eye = next((eye_of_mod[m] for m in c.get("modifiers", []) if m in eye_of_mod), "NA")
        facts.append({"category": "procedure_today", "key": vocab.canonical("procedure_today", f"{c['code']} {c['description']}"),
                      "eye": eye, "value": c["description"], "attributes": {}})
    for c in b.get("diagnostics", []):
        eye = next((eye_of_mod[m] for m in c.get("modifiers", []) if m in eye_of_mod), "NA")
        facts.append({"category": "test_today", "key": vocab.canonical("test_today", f"{c['code']} {c['description']}"),
                      "eye": eye, "value": c["description"], "attributes": {}})
    for m in cand.get("medications", []):
        facts.append({"category": "medication", "key": vocab.canonical("medication", m["name"]), "eye": m.get("eye", "NA"),
                      "value": f"{m['name']} {m.get('sig', '')}",
                      "attributes": {"frequency_per_day": nz.frequency_per_day(m.get("sig", ""))}})
    for o in cand.get("orders", []):
        keys = vocab.canonical_all("order", o["title"]) or [vocab.canonical("order", o["title"])]
        for k in keys:
            facts.append({"category": "order", "key": k, "eye": o.get("eye", "NA"), "value": o["title"], "attributes": {}})
    if cand.get("follow_up"):
        facts.append({"category": "follow_up", "key": "follow_up", "eye": "NA", "value": cand["follow_up"],
                      "attributes": {"interval_days": nz.interval_days(cand["follow_up"])}})
    warnings = []
    for it in review:
        warnings.append({"kind": it["kind"], "target": target_of_field(it.get("field") or "", cand), "message": it.get("message", "")})
    return {"schema_version": "1.0", "encounter_id": encounter_id, "facts": facts, "warnings": warnings}


def target_of_field(field: str, cand: dict) -> str:
    m = EXAM_SUFFIX.match(field)
    if m and m.group("f") in vocab.EXAM_FIELDS:
        return f"exam:{m.group('f')}:{m.group('e').upper()}"
    if field == "eom":
        return "exam:eom"
    if field in ("assessment_text", "plan_text"):
        return field.split("_")[0]
    if field == "follow_up":
        return "follow_up"
    if re.match(r"(iop|va)_(od|os)$", field):
        k, e = field.split("_")
        return f"measurement:{k}:{e.upper()}"
    if field == "chief_complaint":
        return "symptom"
    m = re.match(r"(medications|orders|procedures|diagnostics)\[(.*)\]$", field)
    if m:
        cat = {"medications": "medication", "orders": "order", "procedures": "procedure_today", "diagnostics": "test_today"}[m.group(1)]
        words = re.sub(r"#\d+$", "", m.group(2)).replace("-", " ")
        return f"{cat}:{vocab.canonical(cat, words)}"
    return field or "note"
