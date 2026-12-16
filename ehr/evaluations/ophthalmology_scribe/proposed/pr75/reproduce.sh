#!/usr/bin/env bash
# Reproduce the PR 75 evidence. Run from ehr/evaluations/ophthalmology_scribe on the PR 75 head, with the suite's requirements installed.
# Nothing here approves anything: every command below runs on the UNAPPROVED backend files, so the suite is told to accept the drift
# (--allow-backend-drift) and every output records backend_state = unverified_drift.
set -euo pipefail
cd "$(dirname "$0")/../.."
OUT=${1:-/tmp/pr75_repro}
# 1. what differs from the recorded base (git blob ids; the four PR 75 files + nothing else)
python -B -m scribe_eval backend-status || true
# 2. frozen scoring (1.0.0): does anything the old baseline caught get lost? expected: 0 regressions, 22 changed cases
SCRIBE_EVAL_SCORING=1.0.0 python -B -m scribe_eval backend-check --allow-backend-drift --out "$OUT/check_1_0_0" || echo "(exit code 4 = behaviour differs from the frozen reference: expected for a behaviour-changing PR)"
# 3. the candidate under both scorers (reference run, mutants, final review, transcripts, report)
for v in 1.0.0 1.1.0; do
  for c in baseline mutate final-review transcripts report; do
    SCRIBE_EVAL_SCORING=$v python -B -m scribe_eval $c --allow-backend-drift --out "$OUT/s_$v"
  done
done
# 4. independent audit of the 9 mutants only scoring 1.1.0 credits, and the negative controls (needs the backend files exported:
#    these tests refuse an unapproved backend; with_local_approval.sh adds a throw-away LOCAL approval for the run and restores the manifest)
bash proposed/pr75/with_local_approval.sh python -B -m pytest tests/test_scoring_audit.py tests/test_scorer_lists.py -q
# 5. headline numbers of each scorer's run (compare with candidate_scoring_*/REPORT.md, which is the report of exactly these runs)
for v in 1.0.0 1.1.0; do echo "== scoring $v"; grep -m2 "Mutants: 48\|Clean controls" "$OUT/s_$v/REPORT.md"; done
# 6. NOT run here (needs an approval record, see README.md): compare against baseline/ and freeze --update-baseline.
