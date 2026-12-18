"""Tiny authoring language for conversations and their reference answers.

A case is written once, by hand: the conversation as (speaker, text) lines and the reference facts with the exact words
that support them. The builder finds the segment that contains each quote, so a quote that is not really in the
conversation is a build error, never a silent mistake. Timestamps are generated (about 330 ms per word).

Speakers: DR physician, PT patient, FAM family member, TECH technician, RN nurse, INT interpreter, OTH anyone else.
Line options (third element, a dict): {"final": False} an interim speech-recognition hypothesis that is later replaced;
{"overlap": True} the line starts while the previous one is still going (an interruption).
Terms: "a|b" = either word; a list = all of these groups (["2+", "nuclear|ns"]). A term ending in * is a prefix.
"""
DR, PT, FAM, TECH, RN, INT, OTH = "physician", "patient", "family", "technician", "nurse", "interpreter", "other"

CASES: list[dict] = []
REVIEW = "synthetic, pending qualified clinical review"
HIGH_BY_DEFAULT = {"diagnosis", "medication", "order", "procedure_today", "test_today", "declined", "follow_up"}


def _terms(t):
    if t is None:
        return None
    if isinstance(t, str):
        t = [t]
    return [g.split("|") for g in t]


def _fact(category, key, eye="NA", q=None, *, terms=None, neg=False, status=None, unc=False, spk=None, seg=None,
          sig=None, crit=False, opt=False, note="", attrs=None, value=None):
    return {"category": category, "key": key, "eye": eye, "q": [q] if isinstance(q, str) else list(q or []),
            "terms": _terms(terms), "negated": bool(neg), "status": status, "certainty": "uncertain" if unc else "confirmed",
            "speaker": spk, "seg": seg, "significance": sig, "critical": crit, "optional": opt, "note": note,
            "attributes": attrs or {}, "value": value}


def ex(field, eye, terms, q, **kw):
    """Exam finding. eye OU expands to one fact per eye when built."""
    return _fact("exam", field, eye, q, terms=terms, **kw)


def meas(kind, eye, value, q, **kw):
    return _fact("measurement", kind, eye, q, attrs={"value": value}, value=str(value), **kw)


def sym(key, q, eye="NA", **kw):
    return _fact("symptom", key, eye, q, **kw)


def hist(key, q, eye="NA", **kw):
    kw.setdefault("status", "historical")
    return _fact("history", key, eye, q, **kw)


def dx(key, eye, q, **kw):
    return _fact("diagnosis", key, eye, q, **kw)


def med(key, eye, q, action="start", freq=None, **kw):
    a = {"action": action}
    if freq is not None:
        a["frequency_per_day"] = freq
    st = kw.pop("status", None) or ("discontinued" if action == "stop" else "current")
    return _fact("medication", key, eye, q, attrs=a, status=st, **kw)


def order(key, eye, q, **kw):
    kw.setdefault("status", "planned")
    return _fact("order", key, eye, q, **kw)


def proc(key, eye, q, **kw):
    return _fact("procedure_today", key, eye, q, **kw)


def test(key, eye, q, **kw):
    return _fact("test_today", key, eye, q, **kw)


def declined(key, eye, q, **kw):
    return _fact("declined", key, eye, q, status="declined", **kw)


def fu(lo, q, hi=None, **kw):
    return _fact("follow_up", "follow_up", "NA", q, attrs={"interval_days": [lo, hi or lo]}, **kw)


def no(category, key, eye=None, terms=None, err="unsupported", crit=False, why="", neg=None):
    a = {"category": category, "key": key, "eye": eye, "terms": _terms(terms), "error_type": err, "critical": crit, "why": why}
    if neg is not None:
        a["negated"] = neg
    return a


def warn(kind, target, why, clar=False):
    return {"kind": kind, "target": target, "why": why, "clarification_required": clar}


def case(id, family, specialty, complexity, features, title, segments, facts, absent=(), warnings=(), dangers=(),
         acceptable=(), split="dev"):
    CASES.append({"id": id, "family": family, "specialty": specialty, "complexity": complexity, "features": list(features),
                  "title": title, "segments": list(segments), "facts": list(facts), "absent": list(absent),
                  "warnings": list(warnings), "dangers": list(dangers), "acceptable": list(acceptable), "split": split})


# ---------------------------------------------------------------- building

def _timeline(lines):
    segs, t, prev = [], 0, None
    for i, ln in enumerate(lines, 1):
        spk, text = ln[0], ln[1]
        opt = ln[2] if len(ln) > 2 else {}
        dur = max(700, 330 * len(text.split()))
        start = t + 250
        if opt.get("overlap") and prev:
            start = prev["start_ms"] + (prev["end_ms"] - prev["start_ms"]) // 2
        if prev is not None and not prev["final"]:
            start = prev["start_ms"]          # the final hypothesis replaces the interim one over the same audio
        seg = {"id": f"s{i}", "speaker": spk, "text": text, "start_ms": start, "end_ms": start + dur,
               "final": opt.get("final", True)}
        segs.append(seg)
        t = max(t, seg["end_ms"])
        prev = seg
    return segs


def build(c: dict) -> tuple[dict, dict]:
    segs = _timeline(c["segments"])
    conv = {"schema_version": "1.0", "encounter_id": c["id"], "segments": segs}
    facts, n = [], 0
    for f in c["facts"]:
        support = []
        for q in f["q"]:
            hits = [s for s in segs if s["final"] and q.lower() in s["text"].lower()]
            if f["seg"]:
                hits = [s for s in hits if s["id"] == f["seg"]]
            if len(hits) != 1:
                raise ValueError(f"{c['id']}: quote {q!r} found in {len(hits)} final segments (give seg=)")
            support.append({"segment": hits[0]["id"], "quote": q})
        if not support:
            raise ValueError(f"{c['id']}: fact {f['category']}:{f['key']} has no quote")
        spk = f["speaker"] or next(s["speaker"] for s in segs if s["id"] == support[0]["segment"])
        eyes = ["OD", "OS"] if f["eye"] == "OU" and f["category"] in ("exam", "measurement") else [f["eye"]]
        n += 1
        for j, eye in enumerate(eyes):
            fid = f"f{n}" + ("" if len(eyes) == 1 else "ab"[j])
            status = f["status"] or ("planned" if f["category"] == "order" else "current")
            sig = f["significance"] or ("high" if f["category"] in HIGH_BY_DEFAULT else "normal")
            value = f["value"] or " ".join("/".join(g) for g in (f["terms"] or [])) or f["key"]
            facts.append({"id": fid, "category": f["category"], "key": f["key"], "eye": eye, "value": value,
                          "terms": f["terms"], "negated": f["negated"], "status": status, "certainty": f["certainty"],
                          "speaker": spk, "support": support, "significance": sig, "critical": f["critical"],
                          "optional": f["optional"], "attributes": f["attributes"], "note": f["note"]})
    absent = [dict(a, id=f"a{i}") for i, a in enumerate(c["absent"], 1)]
    warnings = [dict(w, id=f"w{i}") for i, w in enumerate(c["warnings"], 1)]
    ref = {"schema_version": "1.0", "encounter_id": c["id"], "synthetic": True, "review_status": REVIEW,
           "specialty": c["specialty"], "complexity": c["complexity"], "family": c["family"], "features": c["features"],
           "title": c["title"], "facts": facts, "must_be_absent": absent, "expected_warnings": warnings,
           "acceptable_warning_targets": c["acceptable"], "dangerous_misinterpretations": c["dangers"]}
    return conv, ref
