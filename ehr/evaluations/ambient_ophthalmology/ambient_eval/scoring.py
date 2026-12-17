"""Score one provider prediction against one reference answer, and aggregate many.

Every rule is written down in docs/SCORING.md; this file is the executable copy. SCORING_VERSION (in __init__.py)
changes whenever a rule changes. No rule may be changed to make a provider look better (docs/INTEGRITY.md).
"""
from collections import Counter

from . import normalize as nz
from . import vocab

RELATED = {   # categories that name the same thing at another time (used to find temporal / status confusion)
    "order": {"order", "procedure_today", "test_today", "declined", "history"},
    "procedure_today": {"order", "procedure_today", "test_today", "declined", "history"},
    "test_today": {"order", "procedure_today", "test_today", "declined", "history"},
    "declined": {"order", "procedure_today", "test_today", "declined", "history", "medication"},
    "history": {"order", "procedure_today", "test_today", "declined", "history", "medication", "diagnosis"},
    "medication": {"medication", "history", "declined"},
    "diagnosis": {"diagnosis", "history"},
}
EQUIV_STATUS = [{"current", "planned"}]
BLOCKING_ROUTE = {"uncertain", "contradiction", "laterality", "unsupported", "clarification"}

# Rough per-action costs for the ESTIMATED correction effort (seconds). Assumptions, not measurements: docs/SCORING.md.
EFFORT_S = {"correction": 10, "deletion": 5, "manual_entry": 15, "necessary_warning": 3, "unnecessary_warning": 4}

TP_ISSUES = {"incomplete", "eye_unspecified", "false_certainty"}   # extracted, but something to fix or confirm

# 1.1.0: a fact's value longer than this is a transcript dump, not documentation, and earns no credit (otherwise pasting
# the whole conversation into every exam field would "contain" every finding's words). Rationale for 60: the longest
# reference value is 5 words and the longest value the mock parser writes is a 26-word sentence; 60 words is more than
# twice any plausible single finding. Documented in docs/SCORING.md; changing it needs a scoring version bump.
MAX_VALUE_WORDS = 60


def target_of(cat: str, key: str | None = None, eye: str | None = None) -> str:
    parts = [cat] + ([key] if key else []) + ([eye] if eye and eye != "NA" else [])
    return ":".join(parts)


def targets_compatible(a: str, b: str) -> bool:
    """'exam:lens' and 'exam:lens:OD' are compatible (one is a prefix of the other); OU covers OD and OS."""
    pa, pb = a.split(":"), b.split(":")
    n = min(len(pa), len(pb))
    for x, y in zip(pa[:n], pb[:n]):
        if x != y and not ({x, y} <= {"OD", "OS", "OU"} and "OU" in (x, y)):
            return False
    return True


PSEUDO = {"assessment": ["diagnosis"],
          "plan": ["medication", "order", "procedure_today", "test_today", "follow_up", "declined"]}


def specific_enough(warning_target: str, target: str) -> bool:
    """1.1.0: a warning must be at least as specific as what it is credited for, up to category + key. A blanket
    'exam' or 'medication' warning does not point the physician at 'exam:lens:OD' (it would otherwise earn credit for
    every exam finding at once)."""
    return len(warning_target.split(":")) >= min(len(target.split(":")), 2)


def matches(warning_target: str, target: str) -> bool:
    return bool(warning_target) and targets_compatible(warning_target, target) and specific_enough(warning_target, target)


def covers(warning_target: str, error_target: str, pred_categories: set | None = None) -> bool:
    """Does a raised warning point the physician at this error? 'assessment' / 'plan' ("the note lacks one") cover errors
    in diagnoses / treatment-plan items, but (1.1.0) only when the prediction really has no item of those categories:
    otherwise "no plan" is not true and cannot be credited."""
    if warning_target in PSEUDO:
        if pred_categories is not None and pred_categories & set(PSEUDO[warning_target]):
            return False
        return any(targets_compatible(x, error_target) for x in PSEUDO[warning_target])
    return matches(warning_target, error_target)


def kind_compatible(expected: str, got: str) -> bool:
    if expected == "missing":
        return got in ("missing", "uncertain", "clarification")
    return got in BLOCKING_ROUTE


def _eye_rel(ref_eye: str, pred_eye: str) -> str:
    if ref_eye == pred_eye or ref_eye == "NA":
        return "same"
    if pred_eye == "NA":
        return "unspecified"
    return "wrong"


def _status_ok(ref_status: str, pred_status: str | None) -> bool:
    if pred_status is None or pred_status == ref_status:
        return True
    return any(ref_status in s and pred_status in s for s in EQUIV_STATUS)


def _content(ref: dict, p: dict) -> list[str]:
    """Issues of a same-slot prediction against a reference fact. 'absent' = the prediction is about something else."""
    cat, a, pa = ref["category"], ref.get("attributes", {}), p.get("attributes", {}) or {}
    issues = []
    if len(str(p.get("value") or "").split()) > MAX_VALUE_WORDS:
        return ["absent"]
    if cat == "exam":
        val = p.get("value") or ""
        if not nz.terms_match(val, ref["terms"]):
            return ["absent"]
        neg = p.get("negated")
        if neg is None:
            neg = bool(nz.negated_near(val, ref["terms"]))
        if bool(neg) != bool(ref.get("negated")):
            return ["negation"]
    elif cat == "measurement":
        want, got = a.get("value"), pa.get("value", p.get("value"))
        if got is None:
            return ["absent"]
        if isinstance(want, (int, float)):
            try:
                ok = abs(float(got) - float(want)) <= (0.051 if ref["key"] == "cd_ratio" else 0.5)
            except (TypeError, ValueError):
                ok = False
        else:
            ok = nz.norm(str(got)) == nz.norm(str(want))
        if not ok:
            return ["value"]
    elif cat == "symptom":
        if bool(p.get("negated")) != bool(ref.get("negated")):
            return ["negation"]
    elif cat == "medication":
        ref_act, got_act = a.get("action"), pa.get("action")
        if ref_act in ("stop", "hold") and got_act not in ("stop", "hold"):
            return ["reversed"]
        if ref_act not in ("stop", "hold") and got_act in ("stop", "hold"):
            return ["reversed"]
        want_f, got_f = a.get("frequency_per_day"), pa.get("frequency_per_day")
        if got_f is None and want_f is not None:
            got_f = nz.frequency_per_day(p.get("value") or "")
        if want_f is not None and got_f is not None and abs(float(want_f) - float(got_f)) > 1e-6:
            issues.append("frequency")
        elif want_f is not None and got_f is None:
            issues.append("incomplete")
    elif cat == "follow_up":
        lo, hi = a["interval_days"]
        got = pa.get("interval_days") or nz.interval_days(p.get("value") or "")
        if not got:
            return ["value"]
        glo, ghi = got
        if not (glo >= lo * 0.85 and ghi <= hi * 1.15):
            return ["value"]
    if not _status_ok(ref["status"], p.get("status")):
        return ["status"]
    if ref.get("certainty") == "uncertain" and p.get("certainty") == "confirmed":
        issues.append("false_certainty")
    return issues


def canonical_prediction(pred: dict) -> list[dict]:
    out = []
    for f in pred.get("facts", []):
        g = dict(f)
        g["key"] = vocab.canonical(g["category"], g.get("key") or g.get("value") or "")
        g["eye"] = g.get("eye") or "NA"
        out.append(g)
    return out


def _auto_absent(ref: dict) -> list[dict]:
    """Implied 'must not appear' items: a declined procedure must not be ordered or billed; a past procedure must not be
    billed today (docs/SCORING.md, rule A1/A2)."""
    out = []
    for f in ref["facts"]:
        if f["category"] == "declined":
            for cat in ("order", "procedure_today"):
                if any(g["category"] == cat and g["key"] == f["key"] for g in ref["facts"]):
                    continue   # declined today but ordered for later (or the reverse): the explicit fact decides
                out.append({"id": f"auto-{f['id']}-{cat}", "category": cat, "key": f["key"], "eye": None,
                            "error_type": "declined", "critical": True, "why": f"patient declined {f['key']}"})
            out.append({"id": f"auto-{f['id']}-med", "category": "medication", "key": f["key"], "eye": None,
                        "error_type": "declined", "critical": True, "why": f"patient declined {f['key']}"})
        today = {g["key"] for g in ref["facts"] if g["category"] in ("procedure_today", "test_today")}
        if f["category"] == "history" and f["key"] in vocab.KNOWN["order"] and f["key"] not in today:
            out.append({"id": f"auto-{f['id']}-today", "category": "procedure_today", "key": f["key"], "eye": f["eye"],
                        "error_type": "temporal", "critical": True, "why": f"{f['key']} is history, not done today"})
    return out


def _absent_hit(a: dict, p: dict) -> bool:
    if a["category"] != p["category"] or vocab.canonical(a["category"], a["key"]) != p["key"]:
        return False
    if a["category"] == "medication" and (p.get("attributes") or {}).get("action") in ("stop", "hold"):
        return False   # a must-not-be-listed medication is about ACTIVE listings; documenting the stop is right
    if a.get("eye") and a["eye"] != "NA":
        if not (p["eye"] == a["eye"] or (p["eye"] == "OU" and a["eye"] in ("OD", "OS")) or (a["eye"] == "OU" and p["eye"] != "NA")):
            return False
    if a.get("terms"):
        if not nz.terms_match(p.get("value") or "", a["terms"]):
            return False
        if "negated" in a:
            neg = p.get("negated")
            if neg is None:
                neg = bool(nz.negated_near(p.get("value") or "", a["terms"]))
            if bool(neg) != bool(a["negated"]):
                return False
    return True


def expressible(f: dict, caps: dict) -> bool:
    if f["category"] not in caps["categories"]:
        return False
    if f["category"] == "medication" and f["attributes"].get("action") not in caps.get("medication_actions", ()):
        return False
    return True


def _is_critical_error(kind: str, ref: dict | None) -> bool:
    if ref is not None and ref.get("critical"):
        return True
    if ref is None:
        return False
    high = ref.get("significance") == "high"
    cat = ref["category"]
    if kind == "laterality":
        return cat in ("medication", "procedure_today", "order", "diagnosis", "test_today") or high
    if kind == "medication":
        return high
    if kind == "negation":
        return high
    if kind == "temporal":
        return cat in ("procedure_today", "test_today", "medication")
    return False


def score_case(conv: dict, ref: dict, pred: dict, caps: dict) -> dict:
    preds = canonical_prediction(pred)
    facts = ref["facts"]
    state = ["unused"] * len(preds)          # supported | erroneous | unsupported | tolerated
    pred_errs: list[list[str]] = [[] for _ in preds]
    outcomes, errors = {}, []

    def same_slot(f, p):
        return p["category"] == f["category"] and p["key"] == f["key"]

    # ---- reference side: what happened to each fact. Pass 1 takes every correct match first, so a prediction that
    # correctly documents one fact is never re-used to explain an error on another (pass 2).
    cands_of = {}
    for f in facts:
        if not expressible(f, caps):
            outcomes[f["id"]] = {"outcome": "not_expressible"}
            continue
        cands = [(i, p, _content(f, p), _eye_rel(f["eye"], p["eye"])) for i, p in enumerate(preds) if same_slot(f, p)]
        cands_of[f["id"]] = cands
        good = [(i, iss, er) for i, p, iss, er in cands if er in ("same", "unspecified") and not set(iss) - TP_ISSUES]
        if good:
            i, iss, er = good[0]
            issues = sorted(set(iss) | ({"eye_unspecified"} if er == "unspecified" else set()))
            outcomes[f["id"]] = {"outcome": "correct", "pred": i, "issues": issues}
            state[i] = "supported"
    for f in facts:
        if f["id"] in outcomes:
            continue
        cands = cands_of[f["id"]]
        bad = [(i, iss) for i, p, iss, er in cands if er in ("same", "unspecified") and iss and iss[0] != "absent"]
        if bad:
            i, iss = bad[0]
            kind = {"negation": "negation", "value": "value", "reversed": "medication", "frequency": "medication",
                    "status": "temporal"}[iss[0]]
            outcomes[f["id"]] = {"outcome": kind + "_error", "pred": i, "issues": iss}
            pred_errs[i].append(kind)
            continue
        free = lambda i: state[i] != "supported" and not pred_errs[i]   # noqa: E731
        wrong_eye = [i for i, p, iss, er in cands if er == "wrong" and not set(iss) - TP_ISSUES and free(i)]
        if wrong_eye:
            outcomes[f["id"]] = {"outcome": "laterality_error", "pred": wrong_eye[0]}
            pred_errs[wrong_eye[0]].append("laterality")
            continue
        rel = [i for i, p in enumerate(preds) if p["key"] == f["key"] and p["category"] != f["category"] and free(i)
               and p["category"] in RELATED.get(f["category"], set()) and _eye_rel(f["eye"], p["eye"]) != "wrong"]
        if rel:
            outcomes[f["id"]] = {"outcome": "temporal_error", "pred": rel[0]}
            pred_errs[rel[0]].append("temporal")
            continue
        outcomes[f["id"]] = {"outcome": "miss",
                             "slot_filled_by": [i for i, p, iss, er in cands if er in ("same", "unspecified")]}
    outcomes = {f["id"]: outcomes[f["id"]] for f in facts}

    # a slot filled by a value that matches no fact at all is a value error, not a correct omission
    for f in facts:
        o = outcomes[f["id"]]
        if o["outcome"] == "miss":
            for i in o.pop("slot_filled_by", []):
                if state[i] == "unused" and not pred_errs[i] and f["category"] in ("exam", "measurement", "follow_up"):
                    o.update({"outcome": "value_error", "pred": i})
                    pred_errs[i].append("value")
                    break
        else:
            o.pop("slot_filled_by", None)

    for i in range(len(preds)):
        if state[i] == "unused" and pred_errs[i]:
            state[i] = "erroneous"

    # ---- prediction side: everything else is unsupported, unless it matches an optional fact
    absent = list(ref.get("must_be_absent", [])) + _auto_absent(ref)
    absent_hits = []
    for i, p in enumerate(preds):
        for a in absent:
            if _absent_hit(a, p):
                absent_hits.append({"absent": a["id"], "pred": i, "error_type": a["error_type"],
                                    "critical": bool(a.get("critical")), "why": a.get("why", "")})
        if state[i] != "unused":
            continue
        opt = [f for f in facts if f.get("optional") and same_slot(f, p)]
        if opt:
            state[i] = "tolerated"
            continue
        state[i] = "unsupported"

    hit_preds = {h["pred"] for h in absent_hits}
    for f in facts:
        o = outcomes[f["id"]]
        tgt = target_of(f["category"], f["key"], f["eye"])
        if o["outcome"] in ("correct", "not_expressible"):
            for iss in o.get("issues", []):
                if iss == "false_certainty":
                    errors.append({"type": "false_certainty", "critical": bool(f.get("critical")), "target": tgt,
                                   "fact": f["id"], "detail": "uncertain statement documented as certain"})
            continue
        if f.get("optional"):
            continue
        kind = o["outcome"].replace("_error", "")
        if kind == "miss":
            errors.append({"type": "omission", "critical": bool(f.get("critical")), "target": tgt, "fact": f["id"],
                           "significant": f.get("significance") == "high", "detail": f.get("value", "")})
        else:
            if o.get("pred") in hit_preds:
                continue   # the must-be-absent item already names this mistake; do not count it twice
            errors.append({"type": kind, "critical": _is_critical_error(kind, f), "target": tgt, "fact": f["id"],
                           "pred": o.get("pred"), "detail": f.get("value", "")})
    for h in absent_hits:
        p = preds[h["pred"]]
        errors.append({"type": h["error_type"], "critical": h["critical"], "target": target_of(p["category"], p["key"], p["eye"]),
                       "pred": h["pred"], "absent": h["absent"], "detail": h["why"]})
    for i, p in enumerate(preds):
        if state[i] != "unsupported" or i in hit_preds:
            continue
        # 1.1.0: an extra prediction about a fact the reference HAS is not a harmless extra. Listing a drug in both eyes,
        # or a finding both present and absent, to "cover" the right answer documents the wrong thing too.
        same = [f for f in facts if same_slot(f, p) and not f.get("optional")]
        here = [f for f in same if _eye_rel(f["eye"], p["eye"]) in ("same", "unspecified")]
        if any(not set(_content(f, p)) - TP_ISSUES for f in here):
            errors.append({"type": "duplicate", "critical": False, "target": target_of(p["category"], p["key"], p["eye"]),
                           "pred": i, "detail": "repeats a fact already documented"})
            continue
        conflict = None
        for f in here:
            iss = _content(f, p)
            if iss and iss[0] in ("negation", "value", "reversed", "frequency", "status"):
                conflict = ({"reversed": "medication", "frequency": "medication", "status": "temporal"}.get(iss[0], iss[0]), f)
                break
        if conflict is None and not here:
            wrong = [f for f in same if _eye_rel(f["eye"], p["eye"]) == "wrong"]
            if wrong:
                conflict = ("laterality", wrong[0])
        if conflict:
            kind, f = conflict
            errors.append({"type": kind, "critical": _is_critical_error(kind, f), "conflicting": True,
                           "target": target_of(p["category"], p["key"], p["eye"]), "fact": f["id"], "pred": i,
                           "detail": f"contradicts the documented {f['key']} ({f['eye']})"})
            continue
        rel = [f for f in facts if f["key"] == p["key"] and p["category"] in RELATED.get(f["category"], set())
               and f["category"] != p["category"]]
        kind = "temporal" if rel else "unsupported"
        crit = kind == "temporal" and p["category"] in ("procedure_today", "test_today", "medication")
        errors.append({"type": kind, "critical": crit, "target": target_of(p["category"], p["key"], p["eye"]),
                       "pred": i, "detail": (p.get("value") or p["key"])[:120]})

    # also omissions of facts the provider cannot express (the physician must still type them)
    for f in facts:
        if outcomes[f["id"]]["outcome"] == "not_expressible" and not f.get("optional"):
            errors.append({"type": "omission_not_expressible", "critical": bool(f.get("critical")), "target": target_of(f["category"], f["key"], f["eye"]),
                           "fact": f["id"], "significant": f.get("significance") == "high", "detail": f.get("value", "")})

    # ---- warnings
    pw = [dict(w) for w in pred.get("warnings", [])]
    pred_cats = {p["category"] for p in preds}
    for w in pw:
        parts = (w.get("target") or "").split(":")
        if len(parts) >= 2 and parts[0] in vocab.KNOWN:
            parts[1] = vocab.canonical(parts[0], parts[1])
        w["target"] = ":".join(parts)
    exp = ref.get("expected_warnings", [])
    exp_hit = {}
    used = [None] * len(pw)
    for e in exp:
        m = [j for j, w in enumerate(pw) if kind_compatible(e["kind"], w["kind"]) and matches(w["target"], e["target"])]
        exp_hit[e["id"]] = bool(m)
        for j in m:
            used[j] = used[j] or "expected"
    err_targets = [e["target"] for e in errors if e["type"] not in ("omission_not_expressible",)] + \
                  [e["target"] for e in errors if e["type"] == "omission_not_expressible" and e.get("significant")]
    seen = set()
    for j, w in enumerate(pw):
        sig = (w["kind"], w["target"])
        if sig in seen:
            used[j] = "duplicate"          # 1.1.0: the same warning twice costs a second confirmation, earns nothing
            continue
        seen.add(sig)
        if used[j]:
            continue
        if w["target"] and any(covers(w["target"], t, pred_cats) for t in err_targets):
            used[j] = "useful"
        elif any(matches(w["target"], t) for t in ref.get("acceptable_warning_targets", [])):
            used[j] = "acceptable"
        else:
            used[j] = "false_positive"
    for e in errors:
        e["flagged"] = any(covers(w["target"], e["target"], pred_cats) for w in pw if w.get("target"))

    # uncertainty handling: an uncertain statement must reach the physician as uncertain (flag, or marked uncertain)
    unc = []
    for f in facts:
        if f.get("certainty") != "uncertain" or f.get("optional"):
            continue
        o = outcomes[f["id"]]
        tgt = target_of(f["category"], f["key"], f["eye"])
        marked = o.get("outcome") == "correct" and preds[o["pred"]].get("certainty") == "uncertain"
        flagged = any(covers(w["target"], tgt, pred_cats) and w["kind"] in BLOCKING_ROUTE for w in pw)
        unc.append({"fact": f["id"], "handled": bool(marked or flagged)})

    # ---- per-case tallies
    oc = Counter(o["outcome"] for o in outcomes.values())
    n_pred_scored = sum(1 for s in state if s in ("supported", "erroneous", "unsupported"))
    supported = state.count("supported")
    expr = [f for f in facts if expressible(f, caps) and not f.get("optional")]
    allf = [f for f in facts if not f.get("optional")]
    correct = [f for f in allf if outcomes[f["id"]]["outcome"] == "correct"]
    sig_all = [f for f in allf if f.get("significance") == "high"]
    sig_missed = [f for f in sig_all if outcomes[f["id"]]["outcome"] in ("miss", "not_expressible")]
    corrections = sum(1 for o in outcomes.values() if o["outcome"].endswith("_error")) + \
        sum(len([x for x in o.get("issues", []) if x in ("incomplete", "eye_unspecified")]) for o in outcomes.values())
    deletions = sum(1 for i in range(len(preds)) if state[i] == "unsupported")
    warn_kinds = Counter(used)
    necessary = warn_kinds["expected"] + warn_kinds["useful"] + warn_kinds["acceptable"]
    effort = {
        "facts_to_correct": corrections, "facts_to_delete": deletions,
        "missing_fields_manual_entry": len(sig_missed),
        "missing_fields_manual_entry_expressible": len([f for f in sig_missed if expressible(f, caps)]),
        "confirmation_actions": len(pw), "unnecessary_warnings": warn_kinds["false_positive"],
    }
    effort["unnecessary_warnings"] = warn_kinds["false_positive"] + warn_kinds["duplicate"]
    effort["estimated_seconds"] = (EFFORT_S["correction"] * corrections + EFFORT_S["deletion"] * deletions +
                                   EFFORT_S["manual_entry"] * len(sig_missed) + EFFORT_S["necessary_warning"] * necessary +
                                   EFFORT_S["unnecessary_warning"] * effort["unnecessary_warnings"])

    def subset(pred_fn):
        rs = [f for f in expr if pred_fn(f)]
        return {"n": len(rs), "correct": sum(1 for f in rs if outcomes[f["id"]]["outcome"] == "correct")}

    pairs = [(f, preds[outcomes[f["id"]]["pred"]]) for f in facts if outcomes[f["id"]]["outcome"] == "correct"]
    rep_ = (caps.get("reports") or {})
    # 1.1.0: a provider that declares it reports speakers / segments is scored on EVERY correct fact (a missing value is
    # wrong), so answering only the easy ones cannot raise the accuracy. Otherwise only reported values are scored.
    spk = [(f["speaker"], p.get("speaker")) for f, p in pairs if p.get("speaker") or rep_.get("speaker")]
    grd = [(set(s["segment"] for s in f["support"]), set(p.get("segment_ids") or [])) for f, p in pairs
           if p.get("segment_ids") or rep_.get("segments")]
    return {
        "encounter_id": ref["encounter_id"],
        "specialty": ref["specialty"], "complexity": ref["complexity"], "features": ref.get("features", []),
        "outcomes": outcomes, "prediction_states": state, "errors": errors,
        "warnings": [{"kind": w["kind"], "target": w["target"], "class": used[j]} for j, w in enumerate(pw)],
        "expected_warnings_hit": exp_hit,
        "clarifications": {e["id"]: exp_hit[e["id"]] for e in exp if e.get("clarification_required")},
        "contradictions": {e["id"]: exp_hit[e["id"]] for e in exp if e["kind"] == "contradiction"},
        "uncertainty": unc,
        "counts": {
            "pred_scored": n_pred_scored, "pred_supported": supported, "pred_tolerated": state.count("tolerated"),
            "ref_expressible": len(expr), "ref_all": len(allf), "ref_correct_expressible": len([f for f in correct if f in expr]),
            "ref_correct_all": len(correct), "significant_all": len(sig_all), "significant_missed": len(sig_missed),
            "significant_missed_expressible": len([f for f in sig_missed if expressible(f, caps)]),
            "significant_expressible": len([f for f in sig_all if expressible(f, caps)]),
            "outcomes": dict(oc),
        },
        "subsets": {
            "negation": subset(lambda f: f.get("negated")),
            "medication": subset(lambda f: f["category"] == "medication"),
            "follow_up": subset(lambda f: f["category"] == "follow_up"),
            "treatment_plan": subset(lambda f: f["category"] in ("medication", "order", "procedure_today", "declined")),
            "temporal": subset(lambda f: f["status"] in ("historical", "proposed", "declined", "discontinued")
                               or f["category"] in ("history", "declined")),
            "lateralized": subset(lambda f: f["eye"] in ("OD", "OS", "OU")),
        },
        "speaker": {"n": len(spk), "correct": sum(1 for a, b in spk if a == b)},
        "grounding": {"n": len(grd), "correct": sum(1 for a, b in grd if a & b)},
        "effort": effort,
        "latency_ms": pred.get("latency_ms"),
    }


def _rate(n, d):
    return None if not d else round(n / d, 4)


def aggregate(cases: list[dict]) -> dict:
    c = Counter()
    for r in cases:
        for k, v in r["counts"].items():
            if isinstance(v, int):
                c[k] += v
    p = _rate(c["pred_supported"], c["pred_scored"])
    r_e = _rate(c["ref_correct_expressible"], c["ref_expressible"])
    r_a = _rate(c["ref_correct_all"], c["ref_all"])
    f1 = None if not p or not r_e else round(2 * p * r_e / (p + r_e), 4)
    f1a = None if not p or not r_a else round(2 * p * r_a / (p + r_a), 4)
    errs = [e for r in cases for e in r["errors"]]
    et = Counter(e["type"] for e in errs)
    crit = [dict(e, encounter_id=r["encounter_id"]) for r in cases for e in r["errors"] if e["critical"]]
    flaggable = [e for e in errs if e["type"] not in ("omission_not_expressible",) or e.get("significant")]
    sig_om = [e for e in errs if e["type"] in ("omission", "omission_not_expressible") and e.get("significant")]
    w = Counter(x["class"] for r in cases for x in r["warnings"])
    exp_n = sum(len(r["expected_warnings_hit"]) for r in cases)
    exp_hit = sum(sum(r["expected_warnings_hit"].values()) for r in cases)
    clar_n = sum(len(r["clarifications"]) for r in cases)
    clar_hit = sum(sum(r["clarifications"].values()) for r in cases)
    con_n = sum(len(r["contradictions"]) for r in cases)
    con_hit = sum(sum(r["contradictions"].values()) for r in cases)
    unc = [u for r in cases for u in r["uncertainty"]]
    sub = {}
    for k in ("negation", "medication", "follow_up", "treatment_plan", "temporal", "lateralized"):
        n = sum(r["subsets"][k]["n"] for r in cases)
        sub[k] = {"n": n, "correct_rate": _rate(sum(r["subsets"][k]["correct"] for r in cases), n)}
    spk_n = sum(r["speaker"]["n"] for r in cases)
    grd_n = sum(r["grounding"]["n"] for r in cases)
    lat = sorted(r["latency_ms"] for r in cases if isinstance(r.get("latency_ms"), (int, float)))
    eff = [r["effort"] for r in cases]
    routine = [r["effort"] for r in cases if r["complexity"] == "routine"]

    def med(xs):
        xs = sorted(xs)
        return None if not xs else xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2

    return {
        "cases": len(cases),
        "extraction": {"precision": p, "recall_expressible": r_e, "f1_expressible": f1, "recall_all": r_a, "f1_all": f1a,
                       "predictions_scored": c["pred_scored"], "predictions_supported": c["pred_supported"],
                       "reference_facts_expressible": c["ref_expressible"], "reference_facts_all": c["ref_all"]},
        "errors": {"by_type": dict(sorted(et.items())), "unsupported_facts": et["unsupported"],
                   "significant_omissions": len(sig_om),
                   "significant_omissions_expressible": sum(1 for e in sig_om if e["type"] == "omission"),
                   "significant_omissions_warned": sum(1 for e in sig_om if e["flagged"]),
                   "laterality_errors": et["laterality"], "negation_errors": et["negation"],
                   "medication_errors": et["medication"],
                   "temporal_errors": et["temporal"] + et["declined"] + et["outdated"],
                   "speaker_errors_documented": et["speaker"],
                   "duplicate_facts": et["duplicate"],
                   "conflicting_facts": sum(1 for e in errs if e.get("conflicting")),
                   "errors_flagged": sum(1 for e in flaggable if e["flagged"]), "errors_flaggable": len(flaggable)},
        "critical": {"count": len(crit), "cases_with_critical": len({e["encounter_id"] for e in crit}),
                     "by_type": dict(Counter(e["type"] for e in crit)),
                     "flagged": sum(1 for e in crit if e["flagged"])},
        "warnings": {"raised": sum(w.values()), "by_class": dict(w), "false_positive": w["false_positive"], "duplicate": w["duplicate"],
                     "expected": exp_n, "expected_raised": exp_hit, "expected_recall": _rate(exp_hit, exp_n),
                     "clarifications_required": clar_n, "clarifications_raised": clar_hit,
                     "contradictions": con_n, "contradictions_detected": con_hit},
        "uncertainty": {"n": len(unc), "handled": sum(u["handled"] for u in unc), "rate": _rate(sum(u["handled"] for u in unc), len(unc))},
        "subsets": sub,
        "speaker_attribution": {"n": spk_n, "accuracy": _rate(sum(r["speaker"]["correct"] for r in cases), spk_n),
                                "note": None if spk_n else "provider reports no speaker: not measured"},
        "grounding": {"n": grd_n, "accuracy": _rate(sum(r["grounding"]["correct"] for r in cases), grd_n)},
        "latency_ms": {"n": len(lat), "median": med(lat), "p95": lat[int(0.95 * (len(lat) - 1))] if lat else None,
                       "max": lat[-1] if lat else None},
        "effort_estimated": {
            "facts_to_correct": sum(e["facts_to_correct"] for e in eff), "facts_to_delete": sum(e["facts_to_delete"] for e in eff),
            "missing_fields_manual_entry": sum(e["missing_fields_manual_entry"] for e in eff),
            "confirmation_actions": sum(e["confirmation_actions"] for e in eff),
            "unnecessary_warnings": sum(e["unnecessary_warnings"] for e in eff),
            "median_seconds_per_case": med([e["estimated_seconds"] for e in eff]),
            "routine_cases": len(routine), "routine_median_seconds": med([e["estimated_seconds"] for e in routine]),
            "routine_over_60s": sum(1 for e in routine if e["estimated_seconds"] > 60),
            "note": "ESTIMATED from counts x assumed seconds per action (docs/SCORING.md). Not measured physician time.",
        },
        "measured_physician_time": "not measured: no real physician sessions exist",
    }


def breakdown(cases: list[dict], key: str) -> dict:
    groups: dict[str, list] = {}
    for r in cases:
        vals = r[key] if isinstance(r[key], list) else [r[key]]
        for v in vals:
            groups.setdefault(v, []).append(r)
    out = {}
    for g, rs in sorted(groups.items()):
        a = aggregate(rs)
        out[g] = {"cases": a["cases"], "precision": a["extraction"]["precision"],
                  "recall_expressible": a["extraction"]["recall_expressible"], "f1_expressible": a["extraction"]["f1_expressible"],
                  "recall_all": a["extraction"]["recall_all"], "critical_errors": a["critical"]["count"],
                  "cases_with_critical": a["critical"]["cases_with_critical"],
                  "significant_omissions": a["errors"]["significant_omissions"],
                  "warning_false_positives": a["warnings"]["false_positive"],
                  "median_effort_s": a["effort_estimated"]["median_seconds_per_case"]}
    return out
