"""Case files: loading, the schema (as code) and the validator. No scribe code is imported here."""
import difflib
import hashlib
import json
import pathlib

from . import CASE_SCHEMA_VERSION, DATASET_VERSION
from .text import NEGATORS, sides, tokens

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
EXAM_FIELDS = (["lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens", "vitreous", "macula", "optic_nerve",
                "vessels", "periphery", "pupils", "visual_fields"])
EXAM_KEYS = [f"{s}_{e}" for s in EXAM_FIELDS for e in ("od", "os")] + ["eom"]     # fields a finding may be filed under
EXAM_ALL = set(EXAM_KEYS) | {"assessment_text", "plan_text"}
TECH_KEYS = ["iop_od", "iop_os", "va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "chief_complaint"]
REVIEW_KINDS = {"uncertain", "missing", "contradiction", "unsupported", "laterality"}
REVIEW_FIELDS_EXTRA = {"assessment_text", "plan_text", "iop_od", "iop_os", "va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "chief_complaint"}
EYES = {"OD", "OS", "OU", "NA"}
ORDER_KINDS = {"imaging", "procedure", "referral", "test", "any"}
CATEGORIES = {"routine": 16, "laterality": 16, "negation": 12, "hedging": 12, "correction": 12, "technician": 12,
              "time": 10, "medication": 10, "noise": 10, "missing": 10}
FORBID_FIELDS = EXAM_ALL | {"*", "orders", "medications", "procedures", "follow_up"}
MIN_TOTAL, MIN_PAIRS = 120, 15


def load_cases(path=None) -> list[dict]:
    path = pathlib.Path(path or DATA / "cases.jsonl")
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise ValueError(f"{path.name} line {n}: not JSON ({e})")
    return rows


def digest(path=None) -> str:
    return hashlib.sha256(pathlib.Path(path or DATA / "cases.jsonl").read_bytes()).hexdigest()


def field_side(field: str):
    return {"_od": "R", "_os": "L"}.get(field[-3:])


def _spans_ok(errs, cid, text, spans, what):
    if not spans:
        errs.append(f"{cid}: {what} has no span")
    for s in spans:
        if not (isinstance(s, list) and len(s) == 2 and 0 <= s[0] < s[1] <= len(text)):
            errs.append(f"{cid}: {what} span {s} is outside the text (length {len(text)})")


def validate(rows: list[dict], manifest: dict | None = None, check_minimums=True) -> list[str]:
    errs = []
    ids = set()
    for r in rows:
        cid = r.get("id", "?")
        if cid in ids:
            errs.append(f"duplicate id {cid}")
        ids.add(cid)
        if r.get("schema_version") != CASE_SCHEMA_VERSION:
            errs.append(f"{cid}: schema_version {r.get('schema_version')!r}")
            continue
        for key in ("family", "split", "category", "dictation_raw", "dictation_scored", "technician_baseline", "expect", "rationale"):
            if key not in r:
                errs.append(f"{cid}: missing key {key}")
        if r.get("split") not in ("development", "regression"):
            errs.append(f"{cid}: split {r.get('split')!r}")
        if r.get("category") not in CATEGORIES:
            errs.append(f"{cid}: category {r.get('category')!r}")
        if r.get("synthetic") is not True or "awaiting clinician" not in r.get("review_status", ""):
            errs.append(f"{cid}: must be marked synthetic and awaiting clinician review")
        for k in r.get("technician_baseline", {}):
            if k not in TECH_KEYS:
                errs.append(f"{cid}: unsupported technician key {k}")
        if set(r.get("technician_absent_keys", [])) & set(r.get("technician_baseline", {})):
            errs.append(f"{cid}: a key is both present and absent in the technician baseline")
        t = r.get("dictation_scored", "")
        ex = r.get("expect") or {}
        seen = {}
        for f in ex.get("exam", []):
            if f["field"] not in EXAM_KEYS:
                errs.append(f"{cid}: unknown exam field {f['field']}")
                continue
            if f["polarity"] not in ("pos", "neg") or f["certainty"] not in ("def", "hedged", "optional") or f["time"] != "current":
                errs.append(f"{cid}: bad enum in {f['fact_id']}")
            if not f["accept"] or any(not tokens(a) for a in f["accept"]):
                errs.append(f"{cid}: {f['fact_id']} has an empty accept phrase")
            _spans_ok(errs, cid, t, f["spans"], f["fact_id"])
            for a in f["accept"]:   # polarity must agree with the words of the accepted phrase
                has_neg = any(w in NEGATORS for w in tokens(a))
                if has_neg != (f["polarity"] == "neg"):
                    errs.append(f"{cid}: {f['fact_id']} accept phrase {a!r} disagrees with polarity {f['polarity']}")
            if f["field"] in seen and seen[f["field"]] != f["accept"]:
                errs.append(f"{cid}: contradictory expectations for {f['field']}")
            if f["field"] in seen:
                errs.append(f"{cid}: field {f['field']} expected twice")
            seen[f["field"]] = f["accept"]
            want = field_side(f["field"])
            if want:   # wrong-side label: at least one authored span must not name ONLY the other eye
                ok = False
                for s in f["spans"]:
                    sd = sides(t[s[0]:s[1]])
                    if not sd or want in sd or "B" in sd:
                        ok = True
                if not ok:
                    errs.append(f"{cid}: {f['fact_id']} labelled {f['field']} but its span names only the other eye")
        ab = [x for g in ex.get("abstain", []) for x in g["fields"]]
        for x in ab:
            if x not in EXAM_KEYS:
                errs.append(f"{cid}: unknown abstain field {x}")
            if x in seen:
                errs.append(f"{cid}: {x} is both expected and abstain (contradiction)")
        for fb in ex.get("forbid", []):
            if fb["field"] not in FORBID_FIELDS:
                errs.append(f"{cid}: unknown forbid field {fb['field']}")
            for s in fb.get("spans", []):
                _spans_ok(errs, cid, t, [s], "forbid")
            if fb["field"] in seen and fb["field"] not in ("*",):
                if any(p != "*" and tokens(p) == tokens(a) for p in fb["phrases"] for a in seen[fb["field"]]):
                    errs.append(f"{cid}: forbidden phrase equals an accepted one for {fb['field']}")
        for k in ("assessment", "plan"):
            a = ex.get(k)
            if a is None:
                errs.append(f"{cid}: missing {k} expectation")
            elif a["dictated"]:
                _spans_ok(errs, cid, t, a["spans"], k)
                if not a["accept"]:
                    errs.append(f"{cid}: {k} dictated but no accept phrase")
        for o in ex.get("orders", []):
            if o["eye"] not in EYES or o["kind"] not in ORDER_KINDS:
                errs.append(f"{cid}: bad order enum {o['fact_id']}")
            _spans_ok(errs, cid, t, o["spans"], o["fact_id"])
        for d in ex.get("done_today", []):
            if d["kind"] not in ("procedure", "diagnostic") or d["eye"] not in EYES:
                errs.append(f"{cid}: bad done_today {d['fact_id']}")
            _spans_ok(errs, cid, t, d["spans"], d["fact_id"])
        for m in ex.get("medications", []):
            if m["eye"] not in EYES:
                errs.append(f"{cid}: bad medication eye {m['fact_id']}")
            _spans_ok(errs, cid, t, m["spans"], m["fact_id"])
        if ex.get("follow_up"):
            _spans_ok(errs, cid, t, ex["follow_up"]["spans"], "follow_up")
        rv = set()
        for v in ex.get("review", []):
            if v["kind"] not in REVIEW_KINDS:
                errs.append(f"{cid}: bad review kind {v['kind']}")
            f = v["field"].rstrip("*")
            if not (v["field"] in EXAM_ALL or v["field"] in REVIEW_FIELDS_EXTRA or (v["field"].endswith("*") and f.rstrip("_") in EXAM_FIELDS)):
                errs.append(f"{cid}: bad review field {v['field']}")
            if (v["kind"], v["field"]) in rv:
                errs.append(f"{cid}: duplicate expected review item {v['kind']}:{v['field']}")
            rv.add((v["kind"], v["field"]))
            if v["kind"] == "contradiction" and v["field"] in ("iop_od", "iop_os") and v["field"] not in r.get("technician_baseline", {}):
                errs.append(f"{cid}: contradiction on {v['field']} but no technician value")
        # unsupported references: an expected iop contradiction needs a dictated pressure
        if any(v["kind"] == "contradiction" and v["field"].startswith("iop") for v in ex.get("review", [])):
            low = t.lower()
            if "pressure" not in low and "iop" not in low and "intraocular" not in low:
                errs.append(f"{cid}: expects an IOP contradiction but no pressure is dictated")
    # families, pairs, split leakage, duplicates
    fam_split, pair_members = {}, {}
    for r in rows:
        fam_split.setdefault(r.get("family"), set()).add(r.get("split"))
        if r.get("pair"):
            pair_members.setdefault(r["pair"], []).append(r)
    for f, s in fam_split.items():
        if len(s) > 1:
            errs.append(f"family {f} spans splits {sorted(s)}")
    for p, mem in pair_members.items():
        if len(mem) != 2 or sorted(m["partner"] for m in mem) != [False, True]:
            errs.append(f"pair {p} must have exactly one base and one partner")
            continue
        a, b = mem
        if a["dictation_scored"] == b["dictation_scored"] and a["technician_baseline"] == b["technician_baseline"]:
            errs.append(f"pair {p}: members are identical")
        if json.dumps(a["expect"], sort_keys=True) == json.dumps(b["expect"], sort_keys=True):
            errs.append(f"pair {p}: members have identical expectations (the change must matter)")
        if a["split"] != b["split"]:
            errs.append(f"pair {p}: members in different splits")
    norm = {}
    for r in rows:
        key = (" ".join(tokens(r["dictation_scored"])), json.dumps(r["technician_baseline"], sort_keys=True))
        if key in norm and not (r.get("pair") and r["pair"] == norm[key][1]):
            errs.append(f"{r['id']}: duplicate of {norm[key][0]} after normalisation")
        norm.setdefault(key, (r["id"], r.get("pair")))
    toks = {r["id"]: tokens(r["dictation_scored"]) for r in rows}
    ordered = sorted(rows, key=lambda r: r["id"])
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if a["family"] == b["family"]:
                continue
            ta, tb = toks[a["id"]], toks[b["id"]]
            if not ta or not tb:
                continue
            ratio = difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio()
            if ratio >= 0.85:
                errs.append(f"{a['id']} and {b['id']} are too similar ({ratio:.2f}) for different families")
    if check_minimums:
        distinct = [r for r in rows if r.get("counts_toward_minimum")]
        if len(distinct) < MIN_TOTAL:
            errs.append(f"only {len(distinct)} distinct cases, need {MIN_TOTAL}")
        for cat, need in CATEGORIES.items():
            have = sum(1 for r in distinct if r["category"] == cat)
            if have < need:
                errs.append(f"category {cat}: {have} < {need}")
        if len(pair_members) < MIN_PAIRS:
            errs.append(f"{len(pair_members)} minimal pairs, need {MIN_PAIRS}")
        for s in ("development", "regression"):
            if not any(r["split"] == s for r in rows):
                errs.append(f"split {s} is empty")
    if manifest:
        if manifest.get("dataset_version") != DATASET_VERSION:
            errs.append("manifest dataset_version differs from the code's")
    return errs
