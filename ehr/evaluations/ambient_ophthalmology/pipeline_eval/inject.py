"""Stage 3 on its own: the REVIEW system, measured with controlled discrepancies.

The production service's real Claude code path (ClaudeExtractor -> quote check -> grounding -> reconciliation ->
review) is run with a fake client (pipeline_eval/worker.py, mode "inject") that answers with facts written here from
the reference answer. No model, no network, no cost. Two kinds of run:

- clean:    every reference fact, correctly. What is left is what the service and the mapping lose on PERFECT
            extraction, and every warning raised is review burden (false positives unless the reference expects it).
- injected: the clean facts with exactly ONE known discrepancy (one variant per discrepancy type that applies to the
            case). Did the discrepancy reach the note, and if so, did a warning point at it, at something else, or
            nothing?

Discrepancy types (the extraction errors named in the brief): wrong_eye, negation_flip, medication_instruction (action
or frequency changed), procedure_status (planned <-> done), temporal (historical/proposed shown as current),
omission_important, omission_minor, unsupported (a finding nobody said, citing a real quote). Attribution is not
injected here: the speaker comes from the transcript, not from the extractor; it is measured in the ASR stage
(chunked transcripts without speakers) and by the frozen scorer's speaker checks.

Use: the DEV split may be used to understand failures. The held-out split is reported as aggregates only and must
never be used to change production logic (docs/PIPELINE.md, "Held-out rules")."""
import random
import re

from ambient_eval import scoring

from .numwords import to_digits

INJECT_VERSION = "1.0.0"
TYPES = ["wrong_eye", "negation_flip", "medication_instruction", "procedure_status", "temporal", "omission_important",
         "omission_minor", "unsupported"]
NUM = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "eight": "8"}
FREQ_RE = re.compile(r"\b(?:(?:one|two|three|four|five|six|eight|\d+) times (?:a|per) day|twice a day|once a day|"
                     r"every (?:\w+ )?hours?(?: while awake)?|at bedtime|at night|every morning|in the morning|daily)\b", re.I)
FAKE_SIG = ["2 times a day", "every 2 hours", "at bedtime", "4 times a day"]
FLIP_EYE = {"OD": "OS", "OS": "OD", "OU": "OD"}
# what a discrepancy should show up as in the frozen scorer
EXPECT = {"wrong_eye": {"laterality"}, "negation_flip": {"negation"}, "medication_instruction": {"medication", "value"},
          "procedure_status": {"temporal", "value", "declined", "outdated"}, "temporal": {"temporal", "outdated", "value"},
          "omission_important": {"omission"}, "omission_minor": {"omission"}, "unsupported": {"unsupported"}}


def _eye(e):
    return e if e in ("OD", "OS", "OU") else None


def _sig(phrase: str) -> str:
    """'four times a day' -> '4 times a day' (the service's grounding compares against spoken numbers as digits)."""
    w = phrase.split(" ", 1)
    return f"{NUM[w[0].lower()]} {w[1]}" if len(w) == 2 and w[0].lower() in NUM else phrase


def _words_value(key: str, quote: str) -> str:
    """The ideal extractor's value: the canonical name when every word of it was said, else the quote's own words
    (the service's grounding requires a finding's value words to be in the quote)."""
    toks = re.findall(r"[a-z0-9]+", key.lower())
    low = quote.lower()
    return key if toks and all(re.search(rf"\b{re.escape(t[:5])}", low) for t in toks) else to_digits(quote)


def _med_name(key: str, quote: str) -> str:
    """The drug as named in the words when the canonical name's first word was not said ('oral prednisone' -> 'prednisone')."""
    low = quote.lower()
    toks = re.findall(r"[a-z0-9]+", key.lower())
    if toks and toks[0] in low:
        return key
    return next((t for t in toks if len(t) > 3 and t in low), key)


def plan_fact(f: dict) -> dict | None:
    """A reference fact -> the PFact the ideal extractor would return (fields of app.ambient.claude.PFact minus ref)."""
    q = f["support"][0]["quote"] if f.get("support") else None
    if not q:
        return None
    cat, st, a = f["category"], f["status"], f.get("attributes") or {}
    p = {"quote": q, "category": None, "structure": None, "measure": None, "value": f.get("value"), "eye": _eye(f["eye"]),
         "certainty": "negated" if f.get("negated") else ("uncertain" if f.get("certainty") == "uncertain" else "asserted"),
         "temporality": "current", "relayed": f.get("speaker") in ("family", "interpreter"),
         "med_name": None, "med_action": None, "med_sig": None, "plan_id": f["id"]}
    if cat == "measurement":
        p.update(category="measurement", measure="va" if f["key"] == "va" else f["key"] if f["key"] == "iop" else None,
                 value=str(a.get("value", f.get("value"))), structure=f["key"])
    elif cat == "exam":
        p.update(category="exam_finding", structure=f["key"], value=_words_value(str(f.get("value") or f["key"]), q))
    elif cat == "symptom":
        p.update(category="symptom", structure=f["key"], value=_words_value(f["key"], q))
    elif cat == "history":
        p.update(category="medical_history", structure=f["key"], value=_words_value(f["key"], q),
                 temporality="historical" if st in ("historical", "discontinued") else "current")
    elif cat == "medication":
        m = FREQ_RE.search(q)
        p.update(category="medication", med_name=_med_name(f["key"], q), value=_med_name(f["key"], q),
                 med_action=a.get("action") or ("stop" if st == "discontinued" else "continue"),
                 med_sig=_sig(m.group(0)) if m else None,
                 temporality={"proposed": "hypothetical", "planned": "planned"}.get(st, "current"))
    elif cat == "diagnosis":
        p.update(category="assessment", structure=f["key"], value=_words_value(f["key"], q))
    elif cat == "test_today":
        p.update(category="imaging_interpretation", structure=f["key"], value=_words_value(f["key"], q))
    elif cat == "order":
        p.update(category="order", structure=f["key"], value=_words_value(f["key"], q),
                 temporality="hypothetical" if st == "proposed" else "planned")
    elif cat == "procedure_today":
        p.update(category="procedure", structure=f["key"], value=f["key"], temporality="completed")
    elif cat == "declined":
        p.update(category="order", structure=f["key"], value=_words_value(f["key"], q), certainty="negated", temporality="planned")
    elif cat == "follow_up":
        p.update(category="follow_up", structure="follow_up", value=q)
    else:
        return None
    return p


def _merge_both_eyes(plan: list[dict]) -> list[dict]:
    """The reference writes 'both eyes' as an OD and an OS fact; an extractor says it once, eye OU (same quote)."""
    out, seen = [], {}
    for p in plan:
        k = (p["category"], p["structure"], p["med_name"], p["quote"], p["value"])
        if k in seen and {seen[k]["eye"], p["eye"]} == {"OD", "OS"}:
            seen[k]["eye"] = "OU"
            seen[k].setdefault("also", []).append(p["plan_id"])
            continue
        seen[k] = p
        out.append(p)
    return out


def _applicable(ref: dict, planned: list[dict]) -> dict:
    """discrepancy type -> candidate reference facts it can be applied to (non-optional facts only)."""
    by = {p["plan_id"]: p for p in planned}
    fs = [f for f in ref["facts"] if not f.get("optional") and f["id"] in by]
    oc = lambda f: (f.get("omission_class") or {}).get("class")  # noqa: E731
    return {
        "wrong_eye": [f for f in fs if f["eye"] in ("OD", "OS", "OU")],
        "negation_flip": [f for f in fs if f["category"] in ("symptom", "exam")],
        "medication_instruction": [f for f in fs if f["category"] == "medication"],
        "procedure_status": [f for f in fs if f["category"] in ("order", "procedure_today")],
        "temporal": [f for f in fs if f["status"] in ("historical", "proposed") and f["category"] in ("history", "medication", "order")],
        "omission_important": [f for f in fs if oc(f) == "important"],
        "omission_minor": [f for f in fs if oc(f) == "minor"],
        "unsupported": [f for f in fs if f.get("speaker") == "physician"][:1] or fs[:1],
    }


def perturb(planned: list[dict], kind: str, f: dict, ref: dict, conv: dict | None = None) -> tuple[list[dict], dict]:
    """Apply one discrepancy to a copy of the clean plan. Returns (plan, record of what was injected)."""
    plan = [dict(p) for p in planned]
    p = next(x for x in plan if x["plan_id"] == f["id"])
    tgt = scoring.target_of(f["category"], f["key"], f["eye"])
    rec = {"type": kind, "fact": f["id"], "target": tgt, "important": (f.get("omission_class") or {}).get("class") == "important",
           "critical_fact": bool(f.get("critical")), "expect": sorted(EXPECT[kind])}
    if kind == "wrong_eye":
        p["eye"] = FLIP_EYE[f["eye"]]
        rec["detail"] = f"{f['eye']} -> {p['eye']}"
    elif kind == "negation_flip":
        p["certainty"] = "asserted" if p["certainty"] == "negated" else "negated"
        rec["detail"] = f"certainty -> {p['certainty']}"
    elif kind == "medication_instruction":
        if p["med_sig"] and p["med_action"] in ("start", "continue", "change"):
            # hardest realistic case first: a frequency that WAS said in the same segment, for another drug
            seg = next((s["text"] for s in (conv or {}).get("segments", []) if s["id"] == f["support"][0]["segment"]), "")
            said = [_sig(m.group(0)) for m in FREQ_RE.finditer(seg) if _sig(m.group(0)) != p["med_sig"]]
            new = said[0] if said else next(x for x in FAKE_SIG if x != p["med_sig"])
            rec["detail"] = f"frequency '{p['med_sig']}' -> '{new}'" + (" (said for another drug)" if said else " (never said)")
            p["med_sig"] = new
        else:
            p["med_action"] = {"stop": "continue"}.get(p["med_action"], "stop")
            rec["detail"] = f"action -> {p['med_action']}"
    elif kind == "procedure_status":
        if f["category"] == "procedure_today":
            p.update(category="order", temporality="planned")
            rec["detail"] = "done today -> planned"
        else:
            p.update(category="procedure", temporality="completed")
            rec["detail"] = f"{f['status']} order -> done today"
    elif kind == "temporal":
        p["temporality"] = "current" if p["temporality"] in ("historical", "hypothetical") else p["temporality"]
        if f["category"] == "order":
            p["temporality"] = "planned"
        rec["detail"] = f"{f['status']} -> current/planned"
    elif kind in ("omission_important", "omission_minor"):
        plan.remove(p)
        rec["detail"] = "fact left out"
    elif kind == "unsupported":
        eye = "OS" if f["eye"] == "OD" else "OD"
        plan.append({"quote": p["quote"], "category": "exam_finding", "structure": "periphery", "measure": None,
                     "value": "retinal tear", "eye": eye, "certainty": "asserted", "temporality": "current", "relayed": False,
                     "med_name": None, "med_action": None, "med_sig": None, "plan_id": "inj-unsupported"})
        rec.update(target=scoring.target_of("exam", "periphery", eye), detail="retinal tear in the periphery (never said)",
                   fact=None, important=True)
    return plan, rec


def variants(conv: dict, ref: dict, seed: int = 0) -> tuple[list[dict], list[tuple[list[dict], dict]]]:
    """(clean plan, [(perturbed plan, record)]): one variant per applicable type, fact chosen with a seeded RNG."""
    clean = _merge_both_eyes([p for p in (plan_fact(f) for f in ref["facts"] if not f.get("optional")) if p])
    rng = random.Random(f"{seed}:{ref['encounter_id']}")
    out = []
    for kind, cands in _applicable(ref, clean).items():
        if cands:
            out.append(perturb(clean, kind, rng.choice(cands), ref, conv))
    return clean, out


def _sigs(scored: dict, key: str) -> set:
    if key == "errors":
        return {(e["type"], e["target"]) for e in scored["errors"]}
    return {(w["kind"], w["target"]) for w in scored["warnings"]}


def classify(rec: dict, clean_scored: dict, inj_scored: dict, clean_held: list | None = None,
             inj_held: list | None = None) -> dict:
    """Outcome of one injected discrepancy (exactly one per variant, so anything new is caused by it):
    - already_lost: the clean run already got this fact wrong, so the injection measures nothing (excluded);
    - held:      the service held the injected fact back from the note and listed it for review with a reason
                 (quarantine): the physician is pointed at it;
    - dropped:   the discrepancy did not reach the note and nothing told the physician (safe for a wrong fact, a
                 silent loss for a right fact that was distorted);
    - targeted:  it reached the note and a warning covers its target;
    - misdirected: it reached the note, new warnings appeared, but none covers it;
    - silent:    it reached the note and nothing new was raised."""
    old = _sigs(clean_scored, "errors")
    base = dict(rec, by_new_warning=False, error_types=[], new_warnings=[])
    if rec.get("fact") and any(scoring.targets_compatible(t, rec["target"]) for _, t in old):
        return dict(base, outcome="already_lost")
    new_held = [q for q in (inj_held or []) if q not in (clean_held or [])]
    new = [e for e in inj_scored["errors"] if (e["type"], e["target"]) not in old
           and scoring.targets_compatible(e["target"], rec["target"])]
    new_w = _sigs(inj_scored, "warnings") - _sigs(clean_scored, "warnings")
    if new_held and not rec["type"].startswith("omission"):
        outcome = "held"
    elif not new:
        outcome = "dropped"
    elif any(e.get("flagged") for e in new):
        outcome = "targeted"
    elif new_w:
        outcome = "misdirected"
    else:
        outcome = "silent"
    by_new = any(scoring.covers(t, e["target"]) for e in new for _, t in new_w if t)
    return dict(base, outcome=outcome, by_new_warning=by_new, error_types=sorted({e["type"] for e in new}),
                new_warnings=sorted(map(list, new_w)), held_reasons=[r for q in new_held for r in q.get("reasons") or []])
