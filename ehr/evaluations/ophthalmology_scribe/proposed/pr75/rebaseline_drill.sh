#!/usr/bin/env bash
# DISPOSABLE DRILL of the approval + re-baseline procedure (README.md, "Exact procedure"). It shows that a correctly approved candidate
# runs the complete suite. It is NOT an approval: the records it writes say "DRILL, not a review" and live only in the checkout you give it.
#
# MODE=approve-only (default): approve the blobs, keep scoring 1.0.0 and the frozen baseline/ unchanged; everything must pass.
# MODE=rebaseline: additionally make 1.1.0 the default and freeze a new baseline; shows which test pins then need a reviewed edit.
# usage: [MODE=...] rebaseline_drill.sh <disposable-checkout-root>      e.g. a throw-away `git worktree add --detach /tmp/x <commit>`
# It MODIFIES data/source_manifest.json, scribe_eval/__init__.py and baseline/ inside that checkout. Never run it in your real
# working tree and never commit its output.
set -euo pipefail
TREE=$(cd "${1:?disposable checkout root}" && pwd)
case "$TREE" in /tmp/*|/var/tmp/*) ;; *) echo "refusing: $TREE is not under /tmp (disposable checkouts only)"; exit 2;; esac
cd "$TREE/ehr/evaluations/ophthalmology_scribe"
PY=${PYTHON:-python}
sha() { sha256sum baseline/reference_run.json | cut -d' ' -f1; }
records() {   # $1 = reference_run_sha256 to bind the records to
ROOT="$TREE" SHA="$1" python3 - <<'P'
import json, os, hashlib
root, sha = os.environ["ROOT"], os.environ["SHA"]
p = "data/source_manifest.json"; m = json.load(open(p)); au = m.setdefault("approved_updates", {})
def blob(rel):
    d = open(os.path.join(root, rel), "rb").read(); return hashlib.sha1(b"blob %d\0" % len(d) + d).hexdigest()
for name in ("config", "scribe", "signing", "scribe_review", "scribe_final"):
    rel = f"ehr/backend/app/{name}.py"; b = blob(rel)
    recs = [r for r in au.get(rel, []) if r["blob"] != b and not r["approved_by"].startswith("DRILL")]   # keep real older records, drop old drill ones
    if b not in [r["blob"] for r in recs] and not any(r["blob"] == b and not r["approved_by"].startswith("DRILL") for r in au.get(rel, [])):
        recs.append({"blob": b, "source": "DRILL", "approved_by": "DRILL, not a review", "approved_on": "drill",
                     "scope": "behavior_changing_rebaselined" if name != "config" else "behavior_neutral_verified",
                     "reason": "disposable drill", "reference_run_sha256": sha})
    au[rel] = recs + [r for r in au.get(rel, []) if r["blob"] == b and not r["approved_by"].startswith("DRILL")]
json.dump(m, open(p, "w"), indent=1)
P
}
echo "== 1. drift is a hard error before any approval"; $PY -B -m scribe_eval validate >/dev/null 2>&1 && { echo "unexpected: validate passed on unapproved files"; exit 1; } || echo "ok (validate refused)"
echo "== 2. approve the current blobs (DRILL records bound to today's baseline)"; records "$(sha)"; $PY -B -m scribe_eval backend-status | tail -1
if [ "${MODE:-approve-only}" = approve-only ]; then
echo "== 3. complete run and both compares against the UNCHANGED frozen baseline"
$PY -B -m scribe_eval validate >/dev/null && echo "validate ok"
$PY -B -m scribe_eval all --out out2 >/dev/null && echo "all ok"
$PY -B -m scribe_eval compare --baseline baseline/reference_run.json --candidate out2/baseline_run.json --out out2 >/dev/null && echo "compare (reference) ok: 0 regressions"
$PY -B -m scribe_eval compare --baseline baseline/mutation_summary.json --candidate out2/mutation_run.json --out out2 >/dev/null && echo "compare (mutations) ok: 0 regressions"
else
echo "== 3. propose scoring 1.1.0 as the default"; sed -i 's/_os.environ.get("SCRIBE_EVAL_SCORING", "1.0.0")/_os.environ.get("SCRIBE_EVAL_SCORING", "1.1.0")/' scribe_eval/__init__.py
echo "== 4. complete run, then freeze the new baseline"; $PY -B -m scribe_eval all --out out >/dev/null; $PY -B -m scribe_eval freeze --update-baseline --out out >/dev/null
echo "== 5. re-pin EVERY record to the new reference_run.json (the old PR 72 config.py record too: freezing invalidates all of them)"
SHA=$(sha) python3 - <<'P'
import json, os
p = "data/source_manifest.json"; m = json.load(open(p))
for rel, recs in m["approved_updates"].items():
    for r in recs:
        if r["reference_run_sha256"] != os.environ["SHA"]:
            print("  re-pinned", rel, r["blob"][:8], "(" + r["approved_by"][:30] + ")"); r["reference_run_sha256"] = os.environ["SHA"]
json.dump(m, open(p, "w"), indent=1)
P
echo "== 6. validate, complete run, both compares against the NEW baseline"; $PY -B -m scribe_eval validate >/dev/null && echo "validate ok"
$PY -B -m scribe_eval all --out out2 >/dev/null && echo "all ok"; ls out2 | tr "\n" " "; echo
$PY -B -m scribe_eval compare --baseline baseline/reference_run.json --candidate out2/baseline_run.json --out out2 >/dev/null && echo "compare (reference) ok"
$PY -B -m scribe_eval compare --baseline baseline/mutation_summary.json --candidate out2/mutation_run.json --out out2 >/dev/null && echo "compare (mutations) ok"
fi
echo "== 4. whole test suite"; $PY -B -m pytest -q -p no:cacheprovider tests 2>&1 | tail -3
grep -m1 "Mutants: 48" out2/REPORT.md | cut -c1-200
