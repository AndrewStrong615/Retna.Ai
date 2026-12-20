"""Map the production ambient service's native draft (app/ambient AmbientDraft, output 1.2) to the benchmark's
canonical prediction (schema 1.0, docs/SCHEMA.md), so the frozen scorer can grade it.

This mapping is EVALUATION code, written from the service's published contract (app/ambient/CONTRACT.md) and its
observed output on the DEVELOPMENT split only. It never edits the draft and never adds a fact the draft does not have.
Anything the canonical schema cannot express is dropped and counted in `mapping_notes`, so a reader can tell a mapping
loss from a model error (docs/PIPELINE.md, "Mapping limits"). Every rule here is listed in that document.
"""
import re

from ambient_eval import normalize as nz
from ambient_eval import vocab

MAPPING_VERSION = "1.0.0"
EYE_SUFFIX = re.compile(r"_(od|os|ou)$")
NOT_EXPRESSIBLE = {"patient_instruction", "allergy"}
ACTION = {"start": "start", "continue": "continue", "stop": "stop", "change": "change",
          "reported_use": "continue", "adherence_issue": "continue"}
ISSUE_KIND = {"uncertain": "uncertain", "low_confidence": "uncertain", "contradiction": "contradiction",
              "missing": "missing", "incomplete": "missing", "attribution": "clarification", "laterality": "laterality",
              "unsupported_fact": "unsupported", "transcript_revision": "clarification"}
EXAM_FIELDS = {"lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens", "vitreous", "macula", "optic_nerve",
               "vessels", "periphery", "pupils", "eom", "visual_fields"}
DECLINE = re.compile(r"declin|refus|rather not|does not want|doesn't want|not today", re.I)


def _split_field(field: str | None, eye: str | None):
    """'macula_od' -> ('macula', 'OD'); 'iop' -> ('iop', eye)."""
    if not field:
        return None, eye
    m = EYE_SUFFIX.search(field)
    if m:
        return field[:m.start()], m.group(1).upper()
    return field, eye


def _number(text):
    m = re.search(r"\d+(?:\.\d+)?", str(text or ""))
    return float(m.group()) if m else None


def _va(text):
    m = re.search(r"20\s*/\s*\d+", str(text or ""))
    return m.group().replace(" ", "") if m else (str(text).strip() if text else None)


def map_fact(f: dict, notes_out: list) -> dict | None:
    if f.get("status", "active") != "active":
        return None
    cat, temp, cert = f["category"], f.get("temporality"), f.get("certainty")
    if cat in NOT_EXPRESSIBLE:
        notes_out.append(f"dropped {cat} (no canonical category)")
        return None
    ev = f.get("evidence") or []
    speaker = ev[0]["speaker"] if ev and ev[0].get("speaker") not in (None, "unknown") else None
    out = {"eye": f.get("eye") or "NA", "negated": cert == "negated",
           "certainty": "uncertain" if cert == "uncertain" else "confirmed", "speaker": speaker,
           "segment_ids": [e["segment_id"] for e in ev], "attributes": {}, "native_id": f.get("id")}
    value = f.get("value") or f.get("text") or ""
    joined_notes = " ".join(f.get("notes") or [])
    if cat == "exam_finding":
        key, eye = _split_field(f.get("field"), f.get("eye"))
        out.update(category="exam", key=key, eye=eye or "NA", value=value, status="current")
    elif cat == "measurement":
        key, eye = _split_field(f.get("field"), f.get("eye"))
        key = "va" if (key or "").startswith("va") else key
        val = _va(value) if key == "va" else _number(value)
        out.update(category="measurement", key=key, eye=eye or "NA", value=str(value), status="current")
        if val is not None:
            out["attributes"]["value"] = val
    elif cat in ("symptom", "chief_complaint"):
        out.update(category="symptom", key=f.get("field") or value, value=value,
                   status="historical" if temp == "historical" else "current")
    elif cat in ("medical_history", "ocular_history", "family_history"):
        out.update(category="history", key=f.get("field") or value, value=value, status="historical")
    elif cat in ("medication", "prescription"):
        med = f.get("medication") or {}
        name = med.get("name") or f.get("field") or value
        act = ACTION.get(med.get("action") or "", None)
        sig = med.get("sig") or ""
        if temp == "historical":
            out.update(category="history", key=name, value=f"{name} {sig}".strip(), status="historical")
        else:
            status = {"hypothetical": "proposed", "planned": "planned"}.get(temp, "current")
            if act == "stop":
                status = "discontinued"
            out.update(category="medication", key=name, value=f"{name} {sig}".strip(), status=status)
            if act:
                out["attributes"]["action"] = act
            fr = nz.frequency_per_day(sig) if sig else None
            if fr is not None:
                out["attributes"]["frequency_per_day"] = fr
    elif cat == "assessment":
        out.update(category="diagnosis", key=f.get("field") or value, value=value, status="current")
    elif cat == "imaging_interpretation":
        out.update(category="test_today", key=f.get("field") or value, value=value, status="current")
    elif cat in ("order", "procedure"):
        key = f.get("field") or value
        if cert == "negated" or "not performed" in joined_notes:
            if DECLINE.search(f.get("text") or "") or "declin" in joined_notes:
                out.update(category="declined", key=key, value=value, status="declined", negated=False)
            else:
                notes_out.append(f"dropped negated {cat} '{key}' (not done, not declined)")
                return None
        elif temp == "completed" or (cat == "procedure" and temp == "current"):
            out.update(category="procedure_today", key=key, value=value, status="current")
        elif temp == "historical":
            out.update(category="history", key=key, value=value, status="historical")
        elif temp == "hypothetical":
            out.update(category="order", key=key, value=value, status="proposed")
        else:
            out.update(category="order", key=key, value=value, status="planned")
    elif cat == "follow_up":
        out.update(category="follow_up", key="follow_up", value=value, status="planned", eye="NA")
        iv = nz.interval_days(value)
        if iv:
            out["attributes"]["interval_days"] = list(iv)
    else:
        notes_out.append(f"dropped unknown native category {cat}")
        return None
    # Canonical name: the first of the native field, value and statement text that names a known vocabulary item
    # (the frozen vocabulary is used as is; a name it does not know stays unknown and is scored as such).
    if out["category"] in vocab.KNOWN:
        for cand in (out["key"], value, f.get("text") or ""):
            k = vocab.canonical(out["category"], cand or "")
            if not k.startswith("unknown:"):
                out["key"] = k
                break
    if out["category"] == "exam" and out["key"] not in EXAM_FIELDS:
        notes_out.append(f"dropped exam fact with unknown structure {out['key']!r}")
        return None
    return out


def _target_from_field(field: str | None, by_id: dict, fact_ids: list) -> str:
    for fid in fact_ids or []:
        p = by_id.get(fid)
        if p:
            return f"{p['category']}:{p['key']}" + (f":{p['eye']}" if p["eye"] in ("OD", "OS", "OU") else "")
    if not field:
        return ""
    if field in ("assessment_text", "assessment"):
        return "assessment"
    if field in ("plan_text", "plan"):
        return "plan"
    if field == "follow_up":
        return "follow_up"
    if field == "chief_complaint":
        return "symptom"
    m = re.match(r"medications\[(.+)\]$", field)
    if m:
        return f"medication:{m.group(1)}"
    key, eye = _split_field(field, None)
    if key in ("iop", "va", "va_cc", "va_sc"):
        cat, key = "measurement", ("va" if key.startswith("va") else key)
    elif key in EXAM_FIELDS:
        cat = "exam"
    else:
        return field
    return f"{cat}:{key}" + (f":{eye}" if eye else "")


def to_prediction(draft: dict) -> dict:
    """AmbientDraft (dict) -> canonical prediction + mapping notes. Pure function, no I/O."""
    notes: list[str] = []
    facts = []
    by_id = {}
    for f in draft.get("facts", []):
        p = map_fact(f, notes)
        if p:
            facts.append(p)
            by_id[f["id"]] = p
    warns, seen = [], set()
    issues = []
    for k in ("uncertainties", "contradictions", "omissions", "attribution"):
        issues += draft.get(k, [])
    for q in draft.get("quarantined_facts", []):
        # a held fact is shown to the physician for review: its warning points at what the fact would have said
        m = map_fact(dict(q, status="active", evidence=q.get("evidence") or []), [])
        tgt = (f"{m['category']}:{m['key']}" + (f":{m['eye']}" if m["eye"] in ("OD", "OS", "OU") else "")) if m else None
        issues.append({"kind": "unsupported_fact", "field": q.get("field"), "fact_ids": [], "target": tgt,
                       "message": "held for review: " + "; ".join(q.get("reasons") or [])[:180]})
    for r in (draft.get("scribe_result") or {}).get("review", []):
        issues.append({"kind": r.get("kind"), "field": r.get("field"), "fact_ids": [], "message": r.get("message", "")})
    for iss in issues:
        kind = ISSUE_KIND.get(iss.get("kind"))
        if not kind:
            continue
        tgt = iss.get("target") or _target_from_field(iss.get("field"), by_id, iss.get("fact_ids"))
        sig = (kind, tgt)
        if sig in seen:
            continue
        seen.add(sig)
        warns.append({"kind": kind, "target": tgt, "message": (iss.get("message") or "")[:200]})
    for p in facts:
        p.pop("native_id", None)
    proc = draft.get("processing") or {}
    proc = dict(proc, quarantined=[{"category": q.get("category"), "field": q.get("field"), "reasons": q.get("reasons")}
                                   for q in draft.get("quarantined_facts", [])])
    return {"schema_version": "1.0", "encounter_id": draft.get("encounter_id"), "facts": facts, "warnings": warns,
            "mapping_notes": notes, "native_processing": proc}
