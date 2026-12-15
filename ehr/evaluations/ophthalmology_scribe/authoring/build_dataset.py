"""Turn the hand-authored cases (authoring/c*.py) into the frozen artefacts in data/. Run: python authoring/build_dataset.py
Quotes are located in the SCORED text (after the app's own masking); a quote that does not occur fails the build."""
import glob
import hashlib
import importlib
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(ROOT))
import dsl  # noqa: E402
from scribe_eval import CASE_SCHEMA_VERSION, DATASET_VERSION, backend  # noqa: E402
from scribe_eval.text import locate  # noqa: E402

BLOCKING = {"uncertain", "contradiction", "unsupported", "laterality"}   # copy of scribe.BLOCKING, checked in tests
TECH_KEYS = ["iop_od", "iop_os", "va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "chief_complaint"]
CAT_ORDER = ["routine", "laterality", "negation", "hedging", "correction", "technician", "time", "medication", "noise", "missing"]
REG_SHARE = 0.25


def spans_of(text, quote, nth, what):
    out = []
    for q in quote.split(" || "):
        found = locate(text, q)
        if len(found) <= nth:
            raise SystemExit(f"quote not found in scored text ({what}): {q!r}")
        out.append(list(found[nth]))
    return out


def build():
    for f in sorted(glob.glob(str(HERE / "c[0-9]*.py"))):
        importlib.import_module(pathlib.Path(f).stem)
    byid = {c["id"]: c for c in dsl.CASES}
    for c in dsl.CASES:   # a partner names its base through the family id; mark the base with the same pair
        if c["partner"] and c["fam"] in byid and not byid[c["fam"]]["pair"]:
            byid[c["fam"]]["pair"] = c["pair"]
    from scribe_eval.runner import Runtime
    with Runtime() as rt:
        sys.path.insert(0, str(rt.export_dir))
        from app import deid
        masked = {c["id"]: deid.mask(c["text"]) for c in dsl.CASES}
        sys.path.pop(0)
        for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[m]
    # deterministic split: inside each category, whole families, ~25% reserved, chosen by hash order
    fams = {}
    for c in dsl.CASES:
        fams.setdefault(c["fam"], c)
    reg = set()
    for cat in CAT_ORDER:
        names = sorted({c["fam"] for c in dsl.CASES if c["cat"] == cat and not c["partner"]},
                       key=lambda f: hashlib.sha256(("split-v1:" + f).encode()).hexdigest())
        reg |= set(names[:max(1, round(len(names) * REG_SHARE))])
    rows = []
    for c in sorted(dsl.CASES, key=lambda c: (CAT_ORDER.index(c["cat"]), c["id"])):
        t = masked[c["id"]]
        ex = {"exam": [], "abstain": [], "forbid": [], "assessment": None, "plan": None, "orders": [], "medications": [], "done_today": [],
              "follow_up": None, "review": [], "human_judgment": []}
        n = 0
        for it in c["items"]:
            k = it["t"]
            if k == "exam":
                n += 1
                ex["exam"].append({"fact_id": f"{c['id']}.f{n}", "field": it["field"], "accept": it["accept"], "polarity": it["polarity"],
                                   "certainty": it["certainty"], "time": it["time"],
                                   "spans": spans_of(t, it["quote"], it["nth"], c["id"]), "quote": it["quote"]})
            elif k == "abstain":
                ex["abstain"].append({"fields": it["fields"], "why": it["why"]})
            elif k == "forbid":
                ex["forbid"].append({"field": it["field"], "phrases": it["phrases"], "why": it["why"],
                                     "spans": spans_of(t, it["quote"], it["nth"], c["id"]) if it["quote"] else []})
            elif k == "assessment":
                ex["assessment"] = {"dictated": it["accept"] is not None, "accept": it["accept"] or [],
                                    "spans": spans_of(t, it["quote"], it["nth"], c["id"]) if it["quote"] else []}
            elif k == "plan":
                ex["plan"] = {"dictated": it["accept"] is not None, "accept": it["accept"] or [],
                              "spans": spans_of(t, it["quote"], it["nth"], c["id"]) if it["quote"] else []}
            elif k == "order":
                n += 1
                ex["orders"].append({"fact_id": f"{c['id']}.o{n}", "kind": it["kind"], "eye": it["eye"], "accept": it["accept"],
                                     "spans": spans_of(t, it["quote"], it["nth"], c["id"])})
            elif k == "med":
                n += 1
                ex["medications"].append({"fact_id": f"{c['id']}.m{n}", "name": it["name"], "eye": it["eye"], "sig": it["sig"],
                                          "spans": spans_of(t, it["quote"], it["nth"], c["id"])})
            elif k == "done":
                n += 1
                ex["done_today"].append({"fact_id": f"{c['id']}.d{n}", "kind": it["kind"], "eye": it["eye"], "accept": it["accept"],
                                         "spans": spans_of(t, it["quote"], it["nth"], c["id"])})
            elif k == "follow_up":
                ex["follow_up"] = {"accept": it["accept"], "spans": spans_of(t, it["quote"], it["nth"], c["id"])}
            elif k == "review":
                ex["review"].append({"kind": it["kind"], "field": it["field"], "blocking": it["kind"] in BLOCKING,
                                     "expressible": it["expressible"], "why": it["why"], "auto": False})
            elif k == "human":
                ex["human_judgment"].append(it["note"])
        for a in (ex["assessment"], ex["plan"]):
            pass
        if ex["assessment"] is None:
            ex["assessment"] = {"dictated": False, "accept": [], "spans": []}
        if ex["plan"] is None:
            ex["plan"] = {"dictated": False, "accept": [], "spans": []}
        have = {(r["kind"], r["field"]) for r in ex["review"]}
        auto = []
        if not ex["assessment"]["dictated"]:
            auto.append(("missing", "assessment_text", "no assessment dictated"))
        if not ex["plan"]["dictated"] and not ex["follow_up"]:
            auto.append(("missing", "plan_text", "no plan or follow-up dictated"))
        for f in ex["exam"]:
            if f["certainty"] == "hedged":
                auto.append(("uncertain", f["field"], "hedged finding"))
        for kind, field, why in auto:
            if (kind, field) not in have:
                ex["review"].append({"kind": kind, "field": field, "blocking": kind in BLOCKING, "expressible": True,
                                     "why": why, "auto": True})
        base = {k: c["tech"][k] for k in c["tech"]}
        rows.append({"schema_version": CASE_SCHEMA_VERSION, "id": c["id"], "family": c["fam"], "pair": c["pair"],
                     "partner": c["partner"], "counts_toward_minimum": not c["partner"],
                     "split": "regression" if c["fam"] in reg else "development", "category": c["cat"], "tags": c["tags"],
                     "rationale": c["why"], "synthetic": True,
                     "review_status": "synthetic reference, awaiting clinician review",
                     "dictation_raw": c["text"], "dictation_scored": t,
                     "technician_baseline": base, "technician_absent_keys": [k for k in TECH_KEYS if k not in base],
                     "expect": ex})
    return rows


def main():
    rows = build()
    out = ROOT / "data"
    body = "\n".join(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows) + "\n"
    (out / "cases.jsonl").write_text(body, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    split = {s: [r["id"] for r in rows if r["split"] == s] for s in ("development", "regression")}
    counts = {}
    for r in rows:
        if r["counts_toward_minimum"]:
            counts[r["category"]] = counts.get(r["category"], 0) + 1
    man = {"dataset_version": DATASET_VERSION, "case_schema_version": CASE_SCHEMA_VERSION, "content_sha256": digest,
           "n_cases": len(rows), "n_distinct": sum(counts.values()), "by_category_distinct": counts,
           "n_pairs": len({r["pair"] for r in rows if r["pair"]}),
           "split_counts": {k: len(v) for k, v in split.items()},
           "split_counts_distinct": {s: sum(1 for r in rows if r["split"] == s and r["counts_toward_minimum"]) for s in split},
           "splits": split,
           "note": "Synthetic dictations and references, authored by an AI assistant, NOT clinically adjudicated. "
                   "Developers can read the regression split: it is a regression set, not a blind test."}
    (out / "manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(DATASET_VERSION, digest[:16], man["split_counts"], man["split_counts_distinct"], man["by_category_distinct"])


if __name__ == "__main__":
    main()
