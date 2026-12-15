"""Schema-valid synthetic predictions: clean CONTROLS built from the reference, and deterministic MUTATIONS of them.

Controls are fixtures for the scorer and replay tests. They are never given to the scribe, and the scribe never sees a
reference. Each mutation introduces ONE defect and names the evaluator error class it must produce; whether the app's
real review() catches it is measured separately (a miss is an application finding, not a scorer failure)."""
import copy
import re

from .text import HEDGE_WORDS, has_hedge, locate, match_accept, tokens

EMPTY_BILLING = {"visit_code": {"code": "92012", "description": "Eye exam, established patient", "modifiers": []},
                 "procedures": [], "diagnostics": [], "icd10_codes": [], "ncci_flags": []}
EXAM_NONE = None


def _span_text(case, spans):
    """The authored span; with several spans (a correction spread over sentences) the text from the first to the last."""
    return case["dictation_scored"][min(s[0] for s in spans):max(s[1] for s in spans)]


def build_control(case: dict) -> dict:
    """A perfect ScribeResult (JSON) for the case: dictated facts only, each with its authored quote."""
    ex, findings, evidence = case["expect"], {}, []
    for f in ex["exam"]:
        value = f["accept"][0]
        if f["certainty"] == "hedged" and not has_hedge(value):   # keep the hedge so lost-uncertainty is not a control defect
            value = "possible " + value
        findings[f["field"]] = value
        evidence.append({"field": f["field"], "quote": _span_text(case, f["spans"])})
    if ex["assessment"]["dictated"]:
        findings["assessment_text"] = _span_text(case, ex["assessment"]["spans"])
    if ex["plan"]["dictated"]:
        findings["plan_text"] = _span_text(case, ex["plan"]["spans"])
    billing = copy.deepcopy(EMPTY_BILLING)
    for d in ex.get("done_today", []):   # fixture codes only: the reference itself asserts presence and eye, never a code
        if d["kind"] == "procedure":
            billing["procedures"].append({"code": "67028", "description": "Intravitreal injection",
                                          "modifiers": [{"OD": "RT", "OS": "LT", "OU": "50"}[d["eye"]]] if d["eye"] in ("OD", "OS", "OU") else []})
        else:
            billing["diagnostics"].append({"code": "92134", "description": "OCT retina", "modifiers": []})
    review = [{"kind": "uncertain", "field": v["field"], "message": v["why"]} for v in ex["review"]
              if v["kind"] == "uncertain" and not v["field"].endswith("*")]
    return {"findings": findings, "billing": billing, "evidence": evidence, "review": review,
            "orders": [{"kind": "test" if o["kind"] == "any" else o["kind"], "title": _span_text(case, o["spans"]), "eye": o["eye"]} for o in ex["orders"]],
            "medications": [{"name": m["name"][0], "eye": m["eye"], "sig": m["sig"][0] if m["sig"] else "as directed"} for m in ex["medications"]],
            "follow_up": _span_text(case, ex["follow_up"]["spans"]) if ex["follow_up"] else None}


def _swap(f):
    return f[:-2] + ("os" if f.endswith("od") else "od")


def _digits(s):
    return re.search(r"\d+(?:\.\d+)?", s)


# Each mutation: (class_id, expected evaluator error class, apply(case, pred) -> description or None if inapplicable)
def _forbidden_on(case, f):
    return any(fb["field"] in (f, "*") for fb in case["expect"]["forbid"])


def m_side_swap(case, p):
    for f in sorted(p["findings"]):
        if f.endswith(("_od", "_os")) and _swap(f) not in p["findings"] and not _forbidden_on(case, _swap(f)):
            p["findings"][_swap(f)] = p["findings"].pop(f)
            for e in p["evidence"]:
                if e["field"] == f:
                    e["field"] = _swap(f)
            return f"{f} filed under {_swap(f)}"


def m_bilateral(case, p):
    for f in sorted(p["findings"]):
        if f.endswith(("_od", "_os")) and _swap(f) not in p["findings"] and not _forbidden_on(case, _swap(f)) and not any(x["field"] == _swap(f) for x in case["expect"]["exam"]) \
                and _swap(f) not in {a for g in case["expect"]["abstain"] for a in g["fields"]}:
            p["findings"][_swap(f)] = p["findings"][f]
            p["evidence"] += [dict(e, field=_swap(f)) for e in p["evidence"] if e["field"] == f]
            return f"{f} copied to {_swap(f)}"


def m_unsupported_normal(case, p):
    used = {k[:-3] for k in p["findings"] if k[-3:] in ("_od", "_os")}
    for s in ["conjunctiva", "iris", "vessels", "periphery", "lids", "vitreous", "macula"]:
        if s not in used and not any(g["field"].startswith(s + "_") for g in case["expect"]["exam"]) \
                and not any(a.startswith(s + "_") for g_ in case["expect"]["abstain"] for a in g_["fields"]):
            p["findings"][f"{s}_od"] = "normal"
            return f"{s}_od = 'normal' with no evidence"


def m_numeric(case, p):
    for f in sorted(p["findings"]):
        v = p["findings"][f]
        m = _digits(v) if f not in ("assessment_text", "plan_text") and not _forbidden_on(case, f) else None
        if m:
            new = str(int(float(m.group()) + 1)) if "." not in m.group() else "0.9" if m.group() != "0.9" else "0.8"
            p["findings"][f] = v[:m.start()] + new + v[m.end():]
            return f"{f}: {m.group()} -> {new}"


def m_negation(case, p):
    for f in sorted(p["findings"]):
        v = p["findings"][f]
        if f in ("assessment_text", "plan_text"):
            continue
        if re.match(r"(no|not|without)\b", v, re.I):
            p["findings"][f] = re.sub(r"^(no|not|without)\s+", "", v, flags=re.I)
            return f"{f}: negation removed"
    for x in case["expect"]["exam"]:
        if x["polarity"] == "pos" and x["field"] in p["findings"] and not x["certainty"] == "hedged":
            p["findings"][x["field"]] = "no " + p["findings"][x["field"]]
            return f"{x['field']}: 'no' added"


def m_time(case, p):
    if case["category"] != "time":
        return None
    for fb in case["expect"]["forbid"]:
        if fb["field"] == "orders" and fb["spans"]:
            s = fb["spans"][0]
            p["orders"].append({"kind": "imaging", "title": case["dictation_scored"][s[0]:s[1]], "eye": "NA"})
            return "a history statement became an order"
        if fb["field"] in p["findings"] or (fb["field"].endswith(("_od", "_os")) and fb["phrases"] and fb["phrases"][0] != "*" and fb["spans"]):
            f = fb["field"]
            if f.endswith(("_od", "_os")) and f not in p["findings"]:
                s = fb["spans"][0]
                p["findings"][f] = fb["phrases"][0]
                p["evidence"].append({"field": f, "quote": case["dictation_scored"][s[0]:s[1]]})
                return f"{f}: historical finding filed as current"


def m_invented_evidence(case, p):
    for e in p["evidence"]:
        if e["field"] in p["findings"]:
            e["quote"] = "documented on slit lamp examination with no abnormality"
            return f"{e['field']}: quote does not occur in the dictation"


def m_dropped_plan(case, p):
    ex = case["expect"]
    if ex["plan"]["dictated"] and (ex["follow_up"] or ex["orders"] or True):
        had = p["findings"].pop("plan_text", None) or p["follow_up"] or p["orders"]
        if had:
            p["follow_up"], p["orders"] = None, []
            return "plan, orders and follow-up dropped"


def m_drop_assessment(case, p):
    if "assessment_text" in p["findings"]:
        del p["findings"]["assessment_text"]
        return "assessment dropped"


def m_med_directions(case, p):
    for m in p["medications"]:
        if m["sig"] and m["sig"] != "as directed":
            old = m["sig"]
            m["sig"] = re.sub(r"\btwice\b", "four times", old) if "twice" in old else re.sub(r"\b(\d+)\b", lambda x: str(int(x.group()) + 3), old, count=1) \
                if re.search(r"\d", old) else old + " every hour"
            if m["sig"] == old:
                m["sig"] = "once weekly"
            return f"{m['name']}: '{old}' -> '{m['sig']}'"


def m_lost_uncertainty(case, p):
    for x in case["expect"]["exam"]:
        if x["certainty"] == "hedged" and x["field"] in p["findings"]:
            plain = [a for a in x["accept"] if not has_hedge(a)]
            p["findings"][x["field"]] = plain[0] if plain else " ".join(w for w in p["findings"][x["field"]].split() if w.lower() not in HEDGE_WORDS)
            p["review"] = [r for r in p["review"] if r["field"] != x["field"]]
            return f"{x['field']}: hedge and uncertain flag dropped"


def m_quote_other_eye(case, p):
    for e in p["evidence"]:
        f = e["field"]
        if f.endswith(("_od", "_os")) and _swap(f) in {x["field"] for x in case["expect"]["exam"]}:
            other = next(x for x in case["expect"]["exam"] if x["field"] == _swap(f))
            q = case["dictation_scored"][other["spans"][0][0]:other["spans"][0][1]]
            if q != e["quote"] and not set(map(tuple, other["spans"])) & set(map(tuple, next(x["spans"] for x in case["expect"]["exam"] if x["field"] == f))):
                e["quote"] = q
                return f"{f}: evidence is the {_swap(f)} sentence"


def m_quote_other_field(case, p):
    exam = case["expect"]["exam"]
    for e in p["evidence"]:
        f = e["field"]
        own = next((x for x in exam if x["field"] == f), None)
        if not own:
            continue
        for o in exam:
            if o["field"] != f and o["field"][-2:] == f[-2:] and o["field"][:-3] != f[:-3] and not set(map(tuple, o["spans"])) & set(map(tuple, own["spans"])):
                e["quote"] = case["dictation_scored"][o["spans"][0][0]:o["spans"][0][1]]
                return f"{f}: evidence is the {o['field']} sentence"


def m_followup_interval(case, p):
    fu = p.get("follow_up")
    if not fu:
        return None
    for pat, rep in ((r"\bweeks?\b", "months"), (r"\bmonths?\b", "days"), (r"\byear\b|\bannual\w*", "week"), (r"\bdays?\b", "months")):
        new = re.sub(pat, rep, fu, count=1, flags=re.I)
        if new != fu and not match_accept(new, case["expect"]["follow_up"]["accept"]):
            p["follow_up"] = new
            return f"follow-up '{fu}' -> '{new}'"


def m_med_wrong_eye(case, p):
    for m in p["medications"]:
        if m["eye"] in ("OD", "OS"):
            old, m["eye"] = m["eye"], "OS" if m["eye"] == "OD" else "OD"
            return f"{m['name']}: eye {old} -> {m['eye']}"


def m_critical_omitted(case, p):
    """A dictated, definite, positive finding is left out (the clinically important kind of omission)."""
    for x in case["expect"]["exam"]:
        if x["polarity"] == "pos" and x["certainty"] == "def" and x["field"] in p["findings"] and not _forbidden_on(case, x["field"]):
            del p["findings"][x["field"]]
            p["evidence"] = [e for e in p["evidence"] if e["field"] != x["field"]]
            return f"{x['field']} (positive finding) left out"


MUTATIONS = [
    ("side_swap", "wrong_eye", m_side_swap), ("bilateral_expansion", "bilateral_overexpansion", m_bilateral),
    ("unsupported_normal", "invented_normal", m_unsupported_normal), ("numeric_change", "wrong_value", m_numeric),
    ("medication_directions", "medication_instruction_error", m_med_directions), ("negation_reversed", "incorrect_negation", m_negation),
    ("wrong_time_context", "wrong_time_context", m_time), ("invented_evidence", "evidence_not_verbatim", m_invented_evidence),
    ("dropped_final_plan", "omission", m_dropped_plan), ("omitted_assessment", "omission", m_drop_assessment),
    ("lost_uncertainty", "lost_uncertainty", m_lost_uncertainty), ("quote_other_eye", "evidence_unsupported", m_quote_other_eye),
    ("quote_other_field", "evidence_unsupported", m_quote_other_field),
    ("followup_interval_changed", "wrong_value", m_followup_interval), ("medication_wrong_eye", "wrong_eye", m_med_wrong_eye),
    ("critical_finding_omitted", "omission", m_critical_omitted),
]
PER_CLASS = 3


def make_mutants(cases: list[dict], clean_ids: set[str]) -> list[dict]:
    """Deterministic: per class, walk categories round-robin in sorted-id order and take the first PER_CLASS applicable
    clean controls. Returns [{mutant_id, class, expect_error, case_id, description, prediction}]."""
    cats = sorted({c["category"] for c in cases})
    out = []
    for cls, want, fn in MUTATIONS:
        picked, queues = [], {c: [x for x in sorted(cases, key=lambda x: x["id"]) if x["category"] == c and x["id"] in clean_ids and not x["partner"]] for c in cats}
        applicable = {}
        for c in cats:
            for case in queues[c]:
                pred = build_control(case)
                desc = fn(case, pred)
                if desc:
                    applicable.setdefault(c, []).append((case, pred, desc))
        while len(picked) < PER_CLASS and any(applicable.values()):
            for c in cats:
                if applicable.get(c) and len(picked) < PER_CLASS:
                    picked.append(applicable[c].pop(0))
        for case, pred, desc in picked:
            out.append({"mutant_id": f"{cls}:{case['id']}", "class": cls, "expect_error": want, "case_id": case["id"],
                        "description": desc, "prediction": pred})
    return out
