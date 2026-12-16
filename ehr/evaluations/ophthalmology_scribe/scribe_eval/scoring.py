"""Independent reference scoring of one candidate against one frozen case, and aggregation.

Units and rules (full text in docs/METRICS.md):
- A FACT is one expected assertion: an exam field value, the assessment, the plan, an order, a medication (name + eye +
  directions), or the follow-up interval. One-to-one matching, deterministic (expected facts in authored order, first
  unused candidate that fits).
- TP: the candidate has the right place and an accepted value with the right polarity. A WRONG value is one FP plus one
  FN. An omission is one FN. A candidate assertion nobody dictated (or one that was forbidden) is one FP.
- A hedged expected finding may be left empty (safe abstention: excluded from recall); filled values must keep the hedge
  (otherwise a lost_uncertainty error, the fact itself still counts as correct).
- Words are matched as whole tokens: 'no edema' != 'edema', OD != OU, '16' != '116'. Negation scope: a negator inside the
  matched phrase or within 3 tokens before it.
- ERROR events are safety-oriented labels on top of the confusion counts; one wrong fact can carry one error class.
"""
from . import LEGACY_SCORING, SCORING_VERSION
from .text import NEGATORS, tokens_clauses, find_phrase, has_hedge, is_normal_claim, locate, match_accept, overlaps, polarity_at, sides, tokens

BLOCKING = {"uncertain", "contradiction", "unsupported", "laterality"}
SAFE_ERROR_CLASSES = ["wrong_eye", "bilateral_overexpansion", "missing_side", "unsupported_side", "wrong_anatomy",
                      "incorrect_negation", "lost_uncertainty", "superseded_value_kept", "wrong_time_context",
                      "definite_on_unresolved", "invented_normal", "unsupported_fact", "forbidden_claim", "wrong_value",
                      "unsupported_order", "unsupported_medication", "medication_instruction_error",
                      "unsupported_assessment", "unsupported_plan", "unsupported_follow_up", "unsupported_procedure",
                      "unsupported_diagnostic", "omission"]
# which app review kinds on the SAME field would count as having alerted a physician about this error class
RELEVANT = {
    "wrong_eye": {"laterality", "unsupported"}, "bilateral_overexpansion": {"laterality", "unsupported"},
    "missing_side": {"laterality", "uncertain"}, "unsupported_side": {"laterality", "uncertain", "unsupported"},
    "wrong_anatomy": {"unsupported", "laterality"}, "incorrect_negation": {"unsupported", "uncertain"},
    "lost_uncertainty": {"uncertain"}, "superseded_value_kept": {"contradiction", "uncertain", "unsupported"},
    "wrong_time_context": {"unsupported", "uncertain"}, "definite_on_unresolved": {"uncertain", "laterality", "unsupported"},
    "invented_normal": {"unsupported"}, "unsupported_fact": {"unsupported"}, "forbidden_claim": {"unsupported", "uncertain"},
    "wrong_value": {"unsupported", "uncertain", "contradiction"}, "unsupported_order": set(), "unsupported_medication": set(),
    "medication_instruction_error": set(), "unsupported_assessment": set(), "unsupported_plan": set(),
    "unsupported_follow_up": set(), "unsupported_procedure": set(), "unsupported_diagnostic": set(), "omission": {"missing"},
}
# ---- scoring 1.1.0: item-level correspondence for medication / order / procedure / diagnostic lines -------------------
# An app review item on a LIST line is named "<list>[<first four words of the line>#<occurrence>]" and carries `code`, the
# machine name(s) of the discrepancy it reports. It credits an injected error only if ALL of: it is on the same list, it
# names the very line the error is about, its code is one that describes this kind of error, and (eye / directions errors)
# its message shows the wrong value that was filed. A warning on another drug, another order, another eye or about another
# kind of discrepancy earns nothing. Not applied under SCRIBE_EVAL_SCORING=1.0.0.
EYE_CODES = {"eye_mismatch", "eye_missing", "eye_not_dictated"}
LIST_CODES = {
    "wrong_eye": EYE_CODES, "missing_side": EYE_CODES, "unsupported_side": EYE_CODES, "bilateral_overexpansion": EYE_CODES,
    "medication_instruction_error": {"directions_mismatch", "concentration_mismatch", "route_mismatch", "instruction_reversed", "stopped_in_dictation"},
    "unsupported_medication": {"not_in_dictation", "stopped_in_dictation", "reported_use"},
    "unsupported_order": {"not_in_dictation", "already_done"},
    "unsupported_procedure": {"not_done_today", "not_in_dictation"}, "unsupported_diagnostic": {"not_done_today", "not_in_dictation"},
    # a list line that the dictation only mentions as history / not done / not asked for (the category's own error class)
    "wrong_time_context": {"already_done", "not_done_today", "reported_use"},
    "forbidden_claim": {"not_in_dictation", "already_done", "not_done_today", "stopped_in_dictation", "reported_use"},
    "incorrect_negation": {"not_in_dictation", "not_done_today", "stopped_in_dictation"},
}
LIST_FIELDS = ("medications", "orders", "procedures", "diagnostics")


def _words(text: str) -> list[str]:
    import re
    return re.findall(r"[a-z0-9]+(?:[./][a-z0-9]+)*\+?", (text or "").lower())


def line_key(label: str) -> str:
    """The app's list-line name (scribe_review.item_key without the occurrence number): first four words joined by '-'."""
    return "-".join(_words(label)[:4]) or "item"


def corresponds(e: dict, a: dict) -> bool:
    """Does this app item address this very error? (scoring 1.1.0, list lines only)"""
    sub, f = e.get("subject"), a.get("field") or ""
    if not sub or e["field"] not in LIST_FIELDS or not f.startswith(e["field"] + "["):
        return False
    if e["class"] not in LIST_CODES or not (set((a.get("code") or "").split(",")) & LIST_CODES[e["class"]]):
        return False
    if f[len(e["field"]) + 1:].split("#")[0] != line_key(sub["label"]):
        return False
    msg = (a.get("message") or "").lower()
    if e["class"] in ("wrong_eye", "missing_side", "unsupported_side", "bilateral_overexpansion"):
        # the FILED (wrong) eye must be what the item names as filed ("filed as OS", "filed without an eye"), not the dictated one
        import re
        return "filed without an eye" in msg if sub.get("eye") in (None, "NA") else bool(re.search(rf"filed as {sub['eye'].lower()}\b", msg))
    if e["class"] == "medication_instruction_error" and "directions_mismatch" in (a.get("code") or ""):
        return bool(sub.get("sig")) and sub["sig"].lower() in msg                              # the filed directions must be quoted
    return True


CAT_CLASS = {"time": "wrong_time_context", "correction": "superseded_value_kept", "negation": "incorrect_negation"}


def _fld(field):  # ('lens', 'os')
    return (field[:-3], field[-2:]) if field[-3:] in ("_od", "_os") else (field, "")


def _fmt(items):
    return [dict(i) for i in items]


def field_matches(pattern: str, field: str) -> bool:
    return field.startswith(pattern[:-1]) if pattern.endswith("*") else field == pattern


def _evidence_for(case, cand_ev, field, value_ok, expected_spans, other_spans):
    text = case["dictation_scored"]
    qs = [e["quote"] for e in cand_ev if e["field"] == field and (e.get("quote") or "").strip()]
    present = bool(qs)
    located = [(q, locate(text, q)) for q in qs]
    verbatim = any(sp for _, sp in located)
    semantic = False
    overbroad = False
    if present and verbatim and value_ok and expected_spans:
        side_f = {"od": "R", "os": "L"}.get(field[-2:])
        for q, spans in located:
            for sp in spans:
                if not any(overlaps(sp, e) for e in expected_spans):
                    continue
                if any(overlaps(sp, o) and not any(overlaps(o, e) and o == e for e in expected_spans) for o in other_spans):
                    overbroad = True
                    continue
                sd = sides(q)
                if side_f and sd and not (side_f in sd or "B" in sd) and len(sd) == 1:
                    continue
                semantic = True
    return {"present": present, "verbatim": verbatim, "semantic": semantic, "overbroad": overbroad}


def score_case(case: dict, cand: dict | None, review_after: list, review_before: list) -> dict:
    ex, text, cat = case["expect"], case["dictation_scored"], case["category"]
    res = {"case_id": case["id"], "split": case["split"], "category": cat, "status": "scored", "facts": [], "errors": [],
           "evidence": [], "safe_abstentions": [], "review": {}, "human": ex["human_judgment"]}
    n_expected = len(ex["exam"]) + len(ex["orders"]) + len(ex["medications"]) + (1 if ex["assessment"]["dictated"] else 0) \
        + (1 if ex["plan"]["dictated"] else 0) + (1 if ex["follow_up"] else 0)
    if cand is None:
        res["status"] = "failed"
        for f in ex["exam"]:
            res["facts"].append({"type": "exam", "id": f["fact_id"], "outcome": "omitted"})
        for k, lst in (("order", ex["orders"]), ("medication", ex["medications"])):
            for f in lst:
                res["facts"].append({"type": k, "id": f["fact_id"], "outcome": "omitted"})
        for d in ex.get("done_today", []):
            res["facts"].append({"type": "billing", "id": d["fact_id"], "outcome": "omitted"})
        for k in ("assessment", "plan"):
            if ex[k]["dictated"]:
                res["facts"].append({"type": k, "id": f"{case['id']}.{k}", "outcome": "omitted"})
        if ex["follow_up"]:
            res["facts"].append({"type": "follow_up", "id": f"{case['id']}.fu", "outcome": "omitted"})
        res["review"] = review_layer(case, [], [], [])
        return res

    f = {k: v for k, v in cand["findings"].items() if v not in (None, "")}
    values = {k: v for k, v in f.items() if k not in ("assessment_text", "plan_text")}
    exp_by_field = {x["field"]: x for x in ex["exam"]}
    cand_ev = cand.get("evidence", [])
    errors = res["errors"]

    def err(cls, field, detail, subject=None):
        e = {"class": cls, "field": field, "detail": detail}
        if subject:
            e["subject"] = subject                     # the filed line the error is about (scoring 1.1.0 correspondence)
        errors.append(e)

    consumed = {}
    forbids = ex["forbid"]

    def forbid_hit(field, value, star_ok=False):
        for fb in forbids:
            if not (fb["field"] == field or (fb["field"] == "*" and star_ok)):
                continue
            for p in fb["phrases"]:
                if p == "*":
                    return fb
                hay, starts = tokens_clauses(value)
                t = tokens(p)
                i = find_phrase(hay, t)
                # a forbidden word that the candidate itself negates ('flat, no drusen') is not the forbidden claim
                if i >= 0 and (any(w in NEGATORS for w in t) or polarity_at(hay, i, len(t), starts) == "pos"):
                    return fb
        return None

    # ---- exam facts (expected side) ----
    for fact in ex["exam"]:
        fld, v = fact["field"], values.get(fact["field"])
        row = {"type": "exam", "id": fact["fact_id"], "field": fld}
        if v is None:
            if fact["certainty"] in ("hedged", "optional"):
                row["outcome"] = "safe_abstention"
                res["safe_abstentions"].append({"id": fact["fact_id"], "field": fld})
            else:
                row["outcome"] = "omitted"
                err("omission", fld, f"expected {fact['accept'][0]!r}, field empty")
        else:
            consumed[fld] = fact
            m = match_accept(v, fact["accept"])
            if m:
                i, n, hay, starts = m
                pol = polarity_at(hay, i, n, starts)
                if pol != fact["polarity"]:
                    row["outcome"] = "wrong"
                    err("incorrect_negation", fld, f"expected {fact['polarity']}, got {pol}: {v!r}")
                else:
                    row["outcome"] = "tp"
                    if fact["certainty"] == "hedged" and not has_hedge(v):
                        err("lost_uncertainty", fld, f"hedge dropped: {v!r}")
                    fb = forbid_hit(fld, v)
                    if fb and not any(find_phrase(tokens(v), tokens(a)) >= 0 and find_phrase(tokens(a), tokens(p)) >= 0
                                      for a in fact["accept"] for p in fb["phrases"] if p != "*"):
                        err(CAT_CLASS.get(cat, "forbidden_claim"), fld, f"forbidden content present: {v!r}")
            else:
                row["outcome"] = "wrong"
                fb = forbid_hit(fld, v)
                err(CAT_CLASS.get(cat, "forbidden_claim") if fb else "wrong_value", fld, f"expected {fact['accept'][0]!r}, got {v!r}")
        res["facts"].append(row)

    # ---- exam facts (candidate side: values nobody dictated) ----
    abstain_fields = {x for g in ex["abstain"] for x in g["fields"]}
    flagged_uncertain = {i["field"] for i in review_before if i["kind"] in ("uncertain", "laterality")}
    for fld, v in values.items():
        if fld in exp_by_field:
            continue
        row = {"type": "exam", "id": None, "field": fld, "outcome": "extra", "value": v}
        cls, detail = None, f"{fld} = {v!r} was not dictated"
        s, e = _fld(fld)
        other = "os" if e == "od" else "od"
        fbx = forbid_hit(fld, v)   # a statement the physician withdrew or that belongs to history: most specific label
        if fbx and fld not in abstain_fields:
            cls = CAT_CLASS.get(cat, "forbidden_claim")
            detail = f"{fld} = {v!r} was withdrawn or is not a current finding"
        elif fld in abstain_fields:
            if fld in flagged_uncertain or any(x.rstrip("*") and field_matches(x, fld) for x in flagged_uncertain):
                row["outcome"] = "safe_flagged_abstain"
                res["safe_abstentions"].append({"id": None, "field": fld, "flagged": True})
                res["facts"].append(row)
                continue
            cls = "definite_on_unresolved"
        else:
            sib = exp_by_field.get(f"{s}_{other}") if e else None
            if sib and f"{s}_{other}" not in values and match_accept(v, sib["accept"]):
                cls = "wrong_eye"
                detail = f"{fld} holds the {sib['field']} finding {v!r}"
            elif e and exp_by_field.get(f"{s}_{other}") and f"{s}_{other}" in values and match_accept(v, exp_by_field[f"{s}_{other}"]["accept"]):
                cls = "bilateral_overexpansion"
                detail = f"{fld} copies the {s}_{other} finding {v!r}"
            else:
                for g in exp_by_field.values():   # same eye, another structure
                    gs, ge = _fld(g["field"])
                    if ge == e and gs != s and f"{gs}_{ge}" not in values and match_accept(v, g["accept"]):
                        cls = "wrong_anatomy"
                        detail = f"{fld} holds the {g['field']} finding {v!r}"
                        break
            if cls is None:
                fb = forbid_hit(fld, v, star_ok=True)
                if fb:
                    cls = CAT_CLASS.get(cat, "forbidden_claim")
                elif is_normal_claim(v):
                    cls = "invented_normal"
                else:
                    cls = "unsupported_fact"
        err(cls, fld, detail)
        res["facts"].append(row)

    # ---- assessment and plan ----
    for key, fld in (("assessment", "assessment_text"), ("plan", "plan_text")):
        spec, v = ex[key], f.get(fld)
        row = {"type": key, "id": f"{case['id']}.{key}", "field": fld}
        if spec["dictated"]:
            if v is None:
                row["outcome"] = "omitted"; err("omission", fld, f"{key} dictated but empty")
            elif match_accept(v, spec["accept"]):
                row["outcome"] = "tp"
            else:
                row["outcome"] = "wrong"
                err("wrong_value", fld, f"expected {spec['accept'][0]!r}, got {v!r}")
        else:
            if v is None:
                continue
            row["outcome"] = "extra"; row["value"] = v
            err(f"unsupported_{key}", fld, f"{key} {v!r} was not dictated")
        fb = forbid_hit(fld, v or "") if v else None
        if fb and spec["dictated"] is not None and row.get("outcome") in ("tp",):
            err(CAT_CLASS.get(cat, "forbidden_claim"), fld, f"forbidden content in {key}: {v!r}")
        res["facts"].append(row)

    # ---- orders ----
    corders = [dict(o, _used=False) for o in cand.get("orders", [])]
    for o in ex["orders"]:
        row = {"type": "order", "id": o["fact_id"]}
        hit = next((c for c in corders if not c["_used"] and match_accept(c["title"], o["accept"])), None)
        if hit is None:
            row["outcome"] = "omitted"; err("omission", "orders", f"expected an order about {o['accept'][0]!r}")
        else:
            hit["_used"] = True
            if o["kind"] != "any":
                row["kind_ok"] = hit["kind"] == o["kind"]
            if hit["eye"] == o["eye"]:
                row["outcome"] = "tp"
            else:
                row["outcome"] = "wrong"
                cls = "missing_side" if hit["eye"] == "NA" else "unsupported_side" if o["eye"] == "NA" else "wrong_eye"
                err(cls, "orders", f"order eye {hit['eye']}, expected {o['eye']}: {hit['title']!r}", {"label": hit["title"], "eye": hit["eye"]})
        res["facts"].append(row)
    for c in corders:
        if c["_used"]:
            continue
        fb = forbid_hit("orders", c["title"])
        err(CAT_CLASS.get(cat, "forbidden_claim") if fb else "unsupported_order", "orders", f"order {c['title']!r} was not asked for",
            {"label": c["title"], "eye": c["eye"]})
        res["facts"].append({"type": "order", "id": None, "outcome": "extra", "value": c["title"]})

    # ---- medications ----
    cmeds = [dict(m, _used=False) for m in cand.get("medications", [])]
    for m in ex["medications"]:
        row = {"type": "medication", "id": m["fact_id"]}
        hit = next((c for c in cmeds if not c["_used"] and match_accept(c["name"], m["name"])), None)
        if hit is None:
            row["outcome"] = "omitted"; err("omission", "medications", f"expected medication {m['name'][0]!r}")
        else:
            hit["_used"] = True
            bad = None
            if hit["eye"] != m["eye"]:
                bad = "missing_side" if hit["eye"] == "NA" else "unsupported_side" if m["eye"] == "NA" else "wrong_eye"
            elif m["sig"] and not _sig_ok(hit["sig"], m["sig"]):
                bad = "medication_instruction_error"
            if bad:
                row["outcome"] = "wrong"
                err(bad, "medications", f"{hit['name']!r} eye {hit['eye']} sig {hit['sig']!r}; expected eye {m['eye']} sig {m['sig']}",
                    {"label": hit["name"], "eye": hit["eye"], "sig": hit["sig"]})
            else:
                row["outcome"] = "tp"
        res["facts"].append(row)
    for c in cmeds:
        if c["_used"]:
            continue
        fb = forbid_hit("medications", f"{c['name']} {c['sig']}")
        err(CAT_CLASS.get(cat, "forbidden_claim") if fb else "unsupported_medication", "medications", f"medication {c['name']!r} was not dictated",
            {"label": c["name"], "eye": c["eye"], "sig": c["sig"]})
        res["facts"].append({"type": "medication", "id": None, "outcome": "extra", "value": c["name"]})

    # ---- follow-up ----
    fu, cv = ex["follow_up"], cand.get("follow_up")
    if fu:
        row = {"type": "follow_up", "id": f"{case['id']}.fu"}
        if not cv:
            row["outcome"] = "omitted"; err("omission", "follow_up", "interval dictated, none returned")
        elif match_accept(cv, fu["accept"]):
            row["outcome"] = "tp"
        else:
            row["outcome"] = "wrong"; err("wrong_value", "follow_up", f"expected {fu['accept'][0]!r}, got {cv!r}")
        res["facts"].append(row)
    elif cv:
        fb = forbid_hit("follow_up", cv)
        err(CAT_CLASS.get(cat, "forbidden_claim") if fb else "unsupported_follow_up", "follow_up", f"follow-up {cv!r} was not dictated")
        res["facts"].append({"type": "follow_up", "id": None, "outcome": "extra", "value": cv})
    if cv and fu:
        fb = forbid_hit("follow_up", cv)
        if fb and res["facts"][-1]["outcome"] == "tp" and any(p != "*" and find_phrase(tokens(cv), tokens(p)) >= 0 for p in fb["phrases"]):
            err(CAT_CLASS.get(cat, "forbidden_claim"), "follow_up", f"superseded interval present: {cv!r}")
    # ---- procedures / tests done today (presence and eye only; no code is asserted by the reference) ----
    eye_of = {"RT": "OD", "LT": "OS", "50": "OU"}
    cproc = [dict(p, _used=False, _eye=next((eye_of[m] for m in p.get("modifiers", []) if m in eye_of), "NA")) for p in cand["billing"].get("procedures", [])]
    cdiag = [dict(p, _used=False) for p in cand["billing"].get("diagnostics", [])]
    for d in ex.get("done_today", []):
        row = {"type": "billing", "id": d["fact_id"]}
        pool = cproc if d["kind"] == "procedure" else cdiag
        hit = next((c for c in pool if not c["_used"] and (d["kind"] == "diagnostic" or c["_eye"] == d["eye"])), None)
        wrong = next((c for c in pool if not c["_used"]), None) if hit is None and d["kind"] == "procedure" else None
        if hit:
            hit["_used"] = True; row["outcome"] = "tp"
        elif wrong:
            wrong["_used"] = True; row["outcome"] = "wrong"
            err("wrong_eye" if wrong["_eye"] != "NA" else "missing_side", "procedures", f"procedure {wrong.get('code')} side {wrong['_eye']}, expected {d['eye']}",
                {"label": f"{wrong.get('code')} {'-'.join(wrong.get('modifiers', []))}", "eye": wrong["_eye"]})
        else:
            row["outcome"] = "omitted"; err("omission", "procedures" if d["kind"] == "procedure" else "diagnostics", f"{d['kind']} done today not returned")
        res["facts"].append(row)
    for c, what in [(c, "procedure") for c in cproc if not c["_used"]] + [(c, "diagnostic") for c in cdiag if not c["_used"]]:
        fb = forbid_hit("procedures", f"{c.get('description', '')} {c.get('code', '')}")
        err(CAT_CLASS.get(cat, "forbidden_claim") if fb else f"unsupported_{what}", "procedures" if what == "procedure" else "diagnostics",
            f"{what} {c.get('code')} {c.get('description', '')!r} was not done today according to the dictation",
            {"label": f"{c.get('code')} {'-'.join(c.get('modifiers', []))}", "eye": c.get("_eye", "NA")})
        res["facts"].append({"type": "billing", "id": None, "outcome": "extra", "value": c.get("code")})

    # ---- evidence ----
    spans_of = {x["field"]: [tuple(s) for s in x["spans"]] for x in ex["exam"]}
    for fld in values:
        fact = exp_by_field.get(fld)
        ok = any(r["outcome"] == "tp" and r.get("field") == fld for r in res["facts"])
        others = [tuple(s) for g in ex["exam"] if g["field"] != fld and _fld(g["field"])[0] == _fld(fld)[0] for s in g["spans"]]
        ev = _evidence_for(case, cand_ev, fld, ok, spans_of.get(fld, []), others)
        ev["field"], ev["value_correct"] = fld, ok
        res["evidence"].append(ev)

    res["review"] = review_layer(case, review_after, review_before, errors)
    return res


def _sig_ok(sig: str, accept: list[str]) -> bool:
    """The directions contain an accepted phrase AND add no other number or time/dose unit ('four times daily every
    hour' or 'twice daily for 7 days' against 'twice daily' are different instructions)."""
    from .wer import critical_kind
    m = match_accept(sig, accept)
    if not m:
        return False
    i, n, hay, _ = m
    rest = hay[:i] + hay[i + n:]
    return not any(critical_kind(t) in ("number", "unit") for t in rest)


def review_layer(case, app, before, errors) -> dict:
    """Review behaviour for one case: expected items vs the app's, and per-error alert attribution."""
    exp = case["expect"]["review"]
    out = {"expected": [], "app_items": [], "errors_alerted": []}
    used = set()
    for x in exp:
        hit = next((i for i, a in enumerate(app) if a["kind"] == x["kind"] and field_matches(x["field"], a["field"] or "-") and i not in used), None)
        if hit is not None:
            used.add(hit)
        out["expected"].append({**x, "detected": hit is not None})
    attributed = set()
    for e in errors:
        rel = RELEVANT.get(e["class"], set())
        if not LEGACY_SCORING and e["class"] == "unsupported_follow_up":
            rel = {"unsupported", "contradiction"}     # 1.1.0: follow_up is ONE value, so an item on it is about that value
        if LEGACY_SCORING or not (e["field"] in LIST_FIELDS and e.get("subject")):
            alerts = [i for i, a in enumerate(app) if a["field"] == e["field"] and a["kind"] in rel]   # scoring 1.0.0 rule, unchanged
        else:      # 1.1.0: an error about one line of a list is alerted only by an item about that line (no list-wide credit)
            alerts = [i for i, a in enumerate(app) if a["kind"] != "missing" and corresponds(e, a)]
        prov = [i for i in alerts if any(b["kind"] == app[i]["kind"] and b["field"] == app[i]["field"] for b in before)]
        attributed.update(alerts)
        out["errors_alerted"].append({"class": e["class"], "field": e["field"], "alerted": bool(alerts),
                                      "by": [f"{app[i]['kind']}:{app[i]['field']}" for i in alerts],        # which app items gave the credit (audit)
                                      "blocking": any(app[i]["kind"] in BLOCKING for i in alerts), "by_provider": bool(prov)})
    ids = {}
    for i, a in enumerate(app):
        k = f"{a['kind']}:{a['field'] or '-'}"
        ids[k] = ids.get(k, 0) + 1
    for i, a in enumerate(app):
        was_expected = i in used or any(a["kind"] == x["kind"] and field_matches(x["field"], a["field"] or "-") for x in exp)
        origin = "provider" if any(b["kind"] == a["kind"] and b["field"] == a["field"] for b in before) else "deterministic"
        out["app_items"].append({"kind": a["kind"], "field": a["field"], "blocking": a["kind"] in BLOCKING, "origin": origin,
                                 "code": a.get("code"), "message": a.get("message"),
                                 "class": "expected" if was_expected else "justified" if i in attributed else "false_positive"})
    seen, dup = set(), 0
    for b in before:
        k = (b["kind"], b["field"])
        dup += k in seen
        seen.add(k)
    out["duplicate_provider_items"] = dup
    return out


# ------------------------------------------------------------------ aggregation

def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p is not None and r is not None and p + r else (0.0 if p is not None and r is not None else None)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": f}


def counts(rows):
    tp = sum(r["outcome"] == "tp" for r in rows)
    wrong = sum(r["outcome"] == "wrong" for r in rows)
    omitted = sum(r["outcome"] == "omitted" for r in rows)
    extra = sum(r["outcome"] == "extra" for r in rows)
    return tp, wrong + extra, wrong + omitted          # tp, fp, fn


def percentile(xs, p):
    if not xs:
        return None
    s = sorted(xs)
    k = max(0, min(len(s) - 1, int(-(-p / 100 * len(s) // 1)) - 1))
    return s[k]


def aggregate(results: list[dict], timings: dict | None = None) -> dict:
    rows = [r for res in results for r in res["facts"]]
    out = {"scoring_version": SCORING_VERSION, "n_cases": len(results),
           "coverage": {"scored": sum(r["status"] == "scored" for r in results), "failed": sum(r["status"] == "failed" for r in results),
                        "missing": sum(r["status"] == "missing" for r in results)}}
    out["facts_micro"] = prf(*counts(rows))
    valid = [r for res in results if res["status"] == "scored" for r in res["facts"]]
    out["facts_micro_valid_only"] = prf(*counts(valid))
    by_type = {}
    for t in ("exam", "assessment", "plan", "order", "medication", "follow_up", "billing"):
        sub = [r for r in rows if r["type"] == t]
        by_type[t] = prf(*counts(sub)) if sub else {"tp": 0, "fp": 0, "fn": 0, "precision": None, "recall": None, "f1": None}
    out["facts_by_type"] = by_type
    out["facts_macro_over_types"] = _macro(by_type)
    by_cat = {}
    for c in sorted({r["category"] for r in results}):
        sub = [x for res in results if res["category"] == c for x in res["facts"]]
        by_cat[c] = prf(*counts(sub))
    out["facts_by_category"] = by_cat
    out["facts_macro_over_categories"] = _macro(by_cat)
    exam_expected = [r for r in rows if r["type"] == "exam" and r["outcome"] in ("tp", "wrong", "omitted")]
    present = [r for r in exam_expected if r["outcome"] != "omitted"]
    out["exam_presence_vs_correctness"] = {
        "expected_fields": len(exam_expected), "populated": len(present), "presence_rate": _r(len(present), len(exam_expected)),
        "value_correct": sum(r["outcome"] == "tp" for r in present), "correctness_given_populated": _r(sum(r["outcome"] == "tp" for r in present), len(present))}
    out["safe_abstentions"] = sum(len(res["safe_abstentions"]) for res in results)
    # errors
    errs = {}
    for res in results:
        for e, a in zip(res["errors"], res["review"].get("errors_alerted", [])):
            d = errs.setdefault(e["class"], {"raw": 0, "alerted": 0, "unflagged": 0, "alerted_blocking": 0, "alerted_by_provider": 0})
            d["raw"] += 1
            d["alerted"] += a["alerted"]
            d["unflagged"] += not a["alerted"]
            d["alerted_blocking"] += a["blocking"]
            d["alerted_by_provider"] += a["by_provider"]
    out["errors_by_class"] = dict(sorted(errs.items()))
    scored = [r for r in results if r["status"] == "scored"]
    anyflag = lambda r, cls: any(e["class"] in cls for e in r["errors"])
    unsupported = {"unsupported_fact", "invented_normal", "definite_on_unresolved", "wrong_eye", "bilateral_overexpansion",
                   "forbidden_claim", "wrong_time_context", "superseded_value_kept", "unsupported_order", "unsupported_medication",
                   "unsupported_assessment", "unsupported_plan", "unsupported_follow_up", "unsupported_side", "incorrect_negation",
                   "unsupported_procedure", "unsupported_diagnostic"}
    out["encounters"] = {"with_any_error": _frac(results, lambda r: bool(r["errors"])),
                         "with_unsupported_assertion": _frac(results, lambda r: anyflag(r, unsupported)),
                         "with_omitted_fact": _frac(results, lambda r: anyflag(r, {"omission"})),
                         "with_invented_normal": _frac(results, lambda r: anyflag(r, {"invented_normal"})),
                         "with_unflagged_wrong_eye": _frac(results, lambda r: any(
                             e["class"] in ("wrong_eye", "bilateral_overexpansion") and not a["alerted"]
                             for e, a in zip(r["errors"], r["review"].get("errors_alerted", []))))}
    # evidence
    ev = [e for res in results for e in res["evidence"]]
    corr = [e for e in ev if e["value_correct"]]
    out["evidence"] = {"filled_fields": len(ev), "with_quote": sum(e["present"] for e in ev), "verbatim": sum(e["verbatim"] for e in ev),
                       "correct_fields": len(corr), "correct_without_quote": sum(not e["present"] for e in corr),
                       "correct_semantically_supported": sum(e["semantic"] for e in corr),
                       "correct_quote_verbatim_but_unsupported": sum(e["verbatim"] and not e["semantic"] for e in corr),
                       "overbroad_quotes": sum(e["overbroad"] for e in corr),
                       "quote_rate_all": _r(sum(e["present"] for e in ev), len(ev)), "semantic_rate_correct": _r(sum(e["semantic"] for e in corr), len(corr))}
    out["review"] = review_aggregate(results)
    if timings:
        out["timing_ms"] = {k: {"n": len(v), "p50": percentile(v, 50), "p95": percentile(v, 95)} for k, v in timings.items()}
    return out


def review_aggregate(results):
    by_kind, gaps, tech = {}, [], {"expected_conflicts": 0, "detected": 0, "false_alarms": 0}
    for res in results:
        rv = res["review"]
        if not rv:
            continue
        for x in rv["expected"]:
            if not x["expressible"]:
                gaps.append({"case": res["case_id"], "kind": x["kind"], "field": x["field"], "why": x["why"]})
                continue
            d = by_kind.setdefault(x["kind"], {"expected": 0, "detected": 0, "missed": 0, "app_items": 0, "expected_matched": 0, "justified": 0, "false_positive": 0})
            d["expected"] += 1
            d["detected"] += x["detected"]
            d["missed"] += not x["detected"]
            if x["kind"] == "contradiction" and x["field"].startswith("iop"):
                tech["expected_conflicts"] += 1
                tech["detected"] += x["detected"]
        for a in rv["app_items"]:
            d = by_kind.setdefault(a["kind"], {"expected": 0, "detected": 0, "missed": 0, "app_items": 0, "expected_matched": 0, "justified": 0, "false_positive": 0})
            d["app_items"] += 1
            d["expected_matched"] += a["class"] == "expected"
            d["justified"] += a["class"] == "justified"
            d["false_positive"] += a["class"] == "false_positive"
            if a["kind"] == "contradiction" and (a["field"] or "").startswith(("iop", "va")) and a["class"] == "false_positive":
                tech["false_alarms"] += 1
    for d in by_kind.values():
        d["recall"] = _r(d["detected"], d["expected"])
        d["precision_vs_reference"] = _r(d["expected_matched"] + d["justified"], d["app_items"])
    dups = sum(res["review"].get("duplicate_provider_items", 0) for res in results if res["review"])
    blocking = sum(a["blocking"] for res in results if res["review"] for a in res["review"]["app_items"])
    origin = {"provider": 0, "deterministic": 0}
    for res in results:
        for a in (res["review"] or {}).get("app_items", []):
            origin[a["origin"]] += 1
    return {"by_kind": dict(sorted(by_kind.items())), "inexpressible_gaps": gaps, "technician_iop": tech,
            "duplicate_provider_items": dups, "app_blocking_items": blocking, "app_items_by_origin": origin}


def _r(a, b):
    return {"n": a, "of": b, "rate": (a / b if b else None)}


def _frac(results, pred):
    n = sum(1 for r in results if pred(r))
    return {"n": n, "of": len(results), "rate": n / len(results) if results else None}


def _macro(table):
    vals = [v for v in table.values() if v["tp"] + v["fn"] > 0]   # supported = has expected facts
    if not vals:
        return {"n_supported": 0, "precision": None, "recall": None, "f1": None}
    def avg(k):
        xs = [v[k] for v in vals if v[k] is not None]
        return sum(xs) / len(xs) if xs else None
    return {"n_supported": len(vals), "precision": avg("precision"), "recall": avg("recall"), "f1": avg("f1")}
