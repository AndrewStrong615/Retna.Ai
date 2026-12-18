"""Shapes of the three documents this benchmark exchanges, checked by hand (no extra dependency).

1. Conversation (input to every provider) - the shared format agreed for ambient work:
   {"schema_version": "1.0", "encounter_id": str, "segments": [{"id", "speaker", "text", "start_ms", "end_ms", "final"}]}
2. Reference answer (never given to a provider): see docs/SCHEMA.md.
3. Prediction (what an adapter returns, canonical for every provider): see docs/SCHEMA.md and docs/ADAPTERS.md.
"""
from . import vocab

SPEAKERS = ("physician", "patient", "family", "technician", "nurse", "interpreter", "other")
EYES = ("OD", "OS", "OU", "NA")
CATEGORIES = ("exam", "measurement", "symptom", "history", "diagnosis", "medication", "order", "procedure_today",
              "test_today", "declined", "follow_up")
STATUSES = ("current", "historical", "planned", "proposed", "declined", "discontinued")
CERTAINTY = ("confirmed", "uncertain")
ACTIONS = ("start", "continue", "stop", "change", "hold", "taper")
WARNING_KINDS = ("uncertain", "missing", "contradiction", "laterality", "unsupported", "clarification")
ERROR_TYPES = ("laterality", "negation", "temporal", "declined", "outdated", "speaker", "manipulation", "assumed_normal",
               "medication", "unsupported", "interrupted", "contradiction")
COMPLEXITY = ("routine", "intermediate", "complex")
SPECIALTIES = ("retina", "glaucoma", "cataract", "cornea", "dry_eye", "diabetic", "pediatric", "neuro", "postop",
               "comprehensive")


def check_conversation(c: dict) -> list[str]:
    e = []
    if c.get("schema_version") != "1.0":
        e.append("schema_version must be '1.0'")
    if not isinstance(c.get("encounter_id"), str) or not c["encounter_id"]:
        e.append("encounter_id must be a non-empty string")
    segs = c.get("segments")
    if not isinstance(segs, list) or not segs:
        return e + ["segments must be a non-empty list"]
    ids = set()
    for i, s in enumerate(segs):
        w = f"segment {i}"
        if set(s) != {"id", "speaker", "text", "start_ms", "end_ms", "final"}:
            e.append(f"{w}: keys must be exactly id, speaker, text, start_ms, end_ms, final")
            continue
        if s["id"] in ids:
            e.append(f"{w}: duplicate id {s['id']}")
        ids.add(s["id"])
        if s["speaker"] not in SPEAKERS:
            e.append(f"{w}: unknown speaker {s['speaker']!r}")
        if not isinstance(s["text"], str) or not s["text"].strip():
            e.append(f"{w}: empty text")
        if not (isinstance(s["start_ms"], int) and isinstance(s["end_ms"], int) and 0 <= s["start_ms"] < s["end_ms"]):
            e.append(f"{w}: need integer 0 <= start_ms < end_ms")
        if not isinstance(s["final"], bool):
            e.append(f"{w}: final must be true/false")
    return e


def check_reference(r: dict, conv: dict) -> list[str]:
    e = []
    segs = {s["id"]: s for s in conv["segments"]}
    if r.get("encounter_id") != conv.get("encounter_id"):
        e.append("reference encounter_id differs from the conversation")
    if r.get("synthetic") is not True or "pending qualified clinical review" not in r.get("review_status", ""):
        e.append("reference must be marked synthetic and pending qualified clinical review")
    if r.get("specialty") not in SPECIALTIES:
        e.append(f"unknown specialty {r.get('specialty')!r}")
    if r.get("complexity") not in COMPLEXITY:
        e.append(f"unknown complexity {r.get('complexity')!r}")
    for f in r.get("facts", []):
        w = f"fact {f.get('id')}"
        if f.get("category") not in CATEGORIES:
            e.append(f"{w}: unknown category {f.get('category')!r}")
            continue
        cat, key = f["category"], f.get("key")
        if cat == "exam" and key not in vocab.EXAM_FIELDS:
            e.append(f"{w}: unknown exam field {key!r}")
        elif cat == "measurement" and key not in vocab.MEASUREMENTS:
            e.append(f"{w}: unknown measurement {key!r}")
        elif cat in vocab.KNOWN and key not in vocab.KNOWN[cat]:
            e.append(f"{w}: {key!r} is not a canonical {cat} name (vocab.py)")
        if f.get("eye") not in EYES:
            e.append(f"{w}: eye must be one of {EYES}")
        if f.get("status") not in STATUSES:
            e.append(f"{w}: unknown status {f.get('status')!r}")
        if f.get("certainty") not in CERTAINTY:
            e.append(f"{w}: unknown certainty")
        if f.get("speaker") not in SPEAKERS:
            e.append(f"{w}: unknown speaker")
        if cat == "exam" and not f.get("terms"):
            e.append(f"{w}: exam facts need terms")
        if cat == "medication" and f.get("attributes", {}).get("action") not in ACTIONS:
            e.append(f"{w}: medication needs attributes.action in {ACTIONS}")
        if cat == "follow_up" and not f.get("attributes", {}).get("interval_days"):
            e.append(f"{w}: follow_up needs attributes.interval_days")
        if not f.get("support"):
            e.append(f"{w}: needs at least one supporting quote")
        for sp in f.get("support", []):
            s = segs.get(sp.get("segment"))
            if not s:
                e.append(f"{w}: support names unknown segment {sp.get('segment')}")
            elif sp.get("quote", "").lower() not in s["text"].lower():
                e.append(f"{w}: quote {sp.get('quote')!r} not in segment {s['id']}")
            elif not s["final"]:
                e.append(f"{w}: support cites a non-final segment {s['id']}")
    for a in r.get("must_be_absent", []):
        if a.get("category") not in CATEGORIES or a.get("error_type") not in ERROR_TYPES:
            e.append(f"absent {a.get('id')}: bad category or error_type")
    for wn in r.get("expected_warnings", []):
        if wn.get("kind") not in WARNING_KINDS:
            e.append(f"warning {wn.get('id')}: bad kind")
    return e


def check_capabilities(caps) -> list[str]:
    """Declared capabilities decide which facts count in 'expressible' recall, so they must be well formed and use only
    known names (docs/SCORING.md, 'capabilities')."""
    e = []
    if not isinstance(caps, dict):
        return ["capabilities must be an object"]
    cats = caps.get("categories")
    if not isinstance(cats, list) or not cats or any(c not in CATEGORIES for c in cats) or len(set(cats)) != len(cats):
        e.append("capabilities.categories must be a non-empty list of known categories without repeats")
    acts = caps.get("medication_actions", [])
    if not isinstance(acts, list) or any(a not in ACTIONS for a in acts):
        e.append("capabilities.medication_actions must list known actions")
    rep = caps.get("reports", {})
    if not isinstance(rep, dict) or any(k not in ("speaker", "status", "certainty", "segments") or not isinstance(v, bool)
                                        for k, v in rep.items()):
        e.append("capabilities.reports must map speaker/status/certainty/segments to true/false")
    return e


def check_prediction(p, conv: dict, caps: dict | None = None) -> list[str]:
    """A provider's canonical output (docs/SCHEMA.md). Bad shapes are refused: a malformed prediction makes the case
    FAILED (the run is then incomplete and cannot be compared), it is never silently scored as something else.
    With `caps`, a fact in a category the provider declared it cannot express is refused too: declaring fewer
    capabilities shrinks the 'expressible' denominator, so a provider may not do so and still answer there."""
    if not isinstance(p, dict):
        return ["prediction must be a JSON object"]
    e = []
    if p.get("schema_version") != "1.0":
        e.append("prediction schema_version must be '1.0'")
    if p.get("encounter_id") != conv.get("encounter_id"):
        e.append("prediction encounter_id differs from the conversation")
    facts, warns = p.get("facts"), p.get("warnings")
    if not isinstance(facts, list):
        e.append("facts must be a list")
        facts = []
    if not isinstance(warns, list):
        e.append("warnings must be a list")
        warns = []
    seg_ids = {s["id"] for s in conv["segments"] if s.get("final")}   # interim (final=false) text is never evidence
    allowed = set(caps["categories"]) if caps else None
    for i, f in enumerate(facts):
        if not isinstance(f, dict):
            e.append(f"fact {i}: must be an object")
            continue
        if f.get("category") not in CATEGORIES:
            e.append(f"fact {i}: unknown category {f.get('category')!r}")
        elif allowed is not None and f["category"] not in allowed:
            e.append(f"fact {i}: category {f['category']!r} is outside the provider's declared capabilities")
        if f.get("eye", "NA") not in EYES:
            e.append(f"fact {i}: bad eye")
        if not isinstance(f.get("key"), str) or not f["key"].strip():
            e.append(f"fact {i}: key must be a non-empty string")
        if f.get("value") is not None and not isinstance(f["value"], (str, int, float)):
            e.append(f"fact {i}: value must be text or a number")
        if f.get("negated") not in (None, True, False):
            e.append(f"fact {i}: negated must be true, false or null")
        if f.get("status") not in (None,) + STATUSES:
            e.append(f"fact {i}: unknown status {f.get('status')!r}")
        if f.get("certainty") not in (None,) + CERTAINTY:
            e.append(f"fact {i}: unknown certainty {f.get('certainty')!r}")
        if f.get("speaker") not in (None,) + SPEAKERS:
            e.append(f"fact {i}: unknown speaker {f.get('speaker')!r}")
        if not isinstance(f.get("attributes", {}) or {}, dict):
            e.append(f"fact {i}: attributes must be an object")
        elif (f.get("attributes") or {}).get("action") not in (None,) + ACTIONS:
            e.append(f"fact {i}: unknown medication action")
        sids = f.get("segment_ids", []) or []
        if not isinstance(sids, list):
            e.append(f"fact {i}: segment_ids must be a list")
            sids = []
        for sid in sids:
            if sid not in seg_ids:
                e.append(f"fact {i}: cites unknown or non-final segment {sid}")
    for i, w in enumerate(warns):
        if not isinstance(w, dict) or w.get("kind") not in WARNING_KINDS or not isinstance(w.get("target", ""), str):
            e.append(f"warning {i}: bad kind or target")
    lat = p.get("latency_ms")
    if lat is not None and (not isinstance(lat, (int, float)) or isinstance(lat, bool) or lat < 0):
        e.append("latency_ms must be a non-negative number")
    return e
