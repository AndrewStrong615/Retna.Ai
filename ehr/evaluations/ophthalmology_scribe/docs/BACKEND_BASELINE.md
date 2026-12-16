# Backend baseline: pinned files, drift, and approved updates

The suite runs the real scribe code from a disposable export of seven backend files (`imported` in
`data/source_manifest.json`, recorded as git blob ids at base SHA 8b2a1f2). Any difference is **unverified drift** and a hard
error everywhere (`validate`, `baseline`, `mutate`, ...), so a result can never silently come from different code.

## Why a process is needed (PR 72)

PR 72 changes `ehr/backend/app/config.py` (imaging settings and a lazy `storage` import inside `problems()`), a file in the
pinned set, so the suite correctly refuses to run on a tree that contains it. That is expected, but the answer is not to
paste a new hash. The suite does not touch PR 72.

## States of an imported file

`base` (blob equals the recorded one), `approved_update` (blob listed under `approved_updates` in the manifest by a reviewed
commit), `unverified_drift` (anything else), `missing`. Only the last two fail. Approving one file approves nothing else.

## Steps after an approved backend change lands (for PR 72: after it merges, or on a branch that contains it)

1. `python -B -m scribe_eval backend-status`: lists each file's state and prints a diff against the base blob. Read the
   diff: is it unrelated to the scribe (settings, new imports it does not call)?
2. `python -B -m scribe_eval backend-check --out out`: runs the baseline on the current files (drift allowed only for this
   command), compares every case with `baseline/reference_run.json`, writes `out/backend_check.json`, prints
   "behaviour identical to the frozen reference on every case: True/False" and the approval record(s) to commit. It never edits
   the manifest.
3. If **identical**: a reviewer commits the record under `approved_updates[<path>]` with real `source`, `approved_by`,
   `approved_on`, `reason`; scope `behavior_neutral_verified`. Then `validate`, `all`, `compare` must pass unchanged.
4. If **not identical**: the backend change altered scribe behaviour. That is a deliberate re-baseline: review
   `backend_check.json`, record scope `behavior_changing_rebaselined`, and run `all` then `freeze --update-baseline` in the same
   reviewed change, so the diff of `baseline/` shows exactly what moved.
5. Each record stores `reference_run_sha256`. `validate` fails if `baseline/reference_run.json` later changes, forcing a fresh
   `backend-check` and re-approval; an old approval can never vouch for a new baseline.
6. Runs record `backend_state` (`base` | `approved_update` | `unverified_drift`). `compare` refuses a candidate on
   unverified drift (exit 2).

## Status for PR 72 (merged 2026-12-15, squash commit e0328b860026408b8e897fae94e33a03f6404d13)

PR 74 (physician encounter prototype) also merged; it touches no pinned backend file. Of the seven pinned files only
`config.py` changed since base 8b2a1f2; its merged blob is `a66294a956bf016d0d22d1d95fdcd20313af034e`, identical to the blob
reviewed earlier on the PR 72 branch (checked with `git rev-parse <merge commit>:ehr/backend/app/config.py`).

Evidence, with who produced it:
- This suite (`backend-check`, run on the merged tree): behaviour identical to the frozen reference on all 136 cases, with
  `reference_run_sha256` c90296453c59a98d9c5889ddb4919aee792f936211ae30ebb6250d619604ac01.
- An independent Codex review (reported by the project owner, not re-run by this suite): identical behaviour across all 136
  cases, zero baseline and zero mutation regressions.
- With a temporary local approval record (never committed): `validate`, `all`, both `compare` commands and all 91 tests pass
  on the merged backend.

**Approval committed 2026-12-15** in `data/source_manifest.json` (`approved_updates`): approver andrew (project owner, via
a decision card in the PR 73 thread), scope `behavior_neutral_verified`, bound to `reference_run_sha256` above. The independent
Codex result is cited in the record's `reason` as the owner's report. With it, `validate`, `backend-status`, `all`, both
`compare` commands and all 91 tests pass on the merged backend; runs record `backend_state: approved_update`. The approval covers
exactly blob `a66294a9` of `config.py`: any other `config.py` (or any other pinned file) is unverified drift again, and changing
`baseline/reference_run.json` invalidates the record until `backend-check` is rerun.

Record as committed:

    {"blob": "a66294a956bf016d0d22d1d95fdcd20313af034e",
     "source": "PR 72 squash merge e0328b860026408b8e897fae94e33a03f6404d13",
     "approved_by": "andrew (project owner; approved via decision card in the PR 73 thread)", "approved_on": "2026-12-15",
     "scope": "behavior_neutral_verified",
     "reason": "PR 72 adds imaging settings and an imaging storage check to config.py; scribe behaviour identical on all 136 cases (this suite's backend-check; an independent Codex review reported by the project owner also found identical behaviour, zero baseline and mutation regressions)",
     "reference_run_sha256": "c90296453c59a98d9c5889ddb4919aee792f936211ae30ebb6250d619604ac01"}

## Exact sequence after a backend merge (all steps were done for PR 72 on 2026-12-15)

1. Check out the merged default branch with this suite. `python -B -m scribe_eval validate` fails with "backend differs from
   the recorded base and has no approved update": expected, the pinned `config.py` changed.
2. `python -B -m scribe_eval backend-status` and read the diff of `config.py`.
3. `python -B -m scribe_eval backend-check --out out`. The merged blob `a66294a9...` equals the one reviewed earlier and behaves identically on every frozen case. That is evidence, not an approval.
4. Only if it prints "identical ... True": a reviewer adds the printed record to `approved_updates` in `data/source_manifest.json`
   with the real PR/merge commit, their name and date. The framework never fills those in.
5. `validate`, `all --out out`, `compare` against `baseline/reference_run.json` and `baseline/mutation_summary.json` must exit 0.
6. If it printed `False`: backend behaviour changed. Review `out/backend_check.json`, approve with scope
   `behavior_changing_rebaselined`, and run `freeze --update-baseline` in that same reviewed change.
7. Comparison semantics version (`scribe-eval-compare-2`) is independent of backend approvals and needs no regeneration.

## Files added after the base (PR 75: `scribe_review.py`, `scribe_final.py`)

`scribe.py` and `signing.py` now import two new modules. The manifest lists them with a `null` blob ("absent at base"):
they are exported when present, are `absent_at_base` (fine) when not, and when present are `approved_update` only with an
approval record naming their exact blob, else `unverified_drift`. So registering them approves nothing.

## Status for PR 75 (behaviour-changing, NOT approved)

The four changed files (`scribe.py`, `signing.py`, `scribe_review.py`, `scribe_final.py`) are unverified drift until a person
approves them. `proposed/pr75/` holds the evidence and `PROPOSED_APPROVAL.json` (approved_by empty: nothing here is an approval).
`backend-check` (frozen scoring 1.0.0): not identical to the frozen reference; 0 regressions, 21 cases changed, 30 errors newly
alerted, 0 lost, extraction (facts, F1 89.3%) unchanged. Steps left for the reviewer are in `proposed/pr75/README.md`.

### Test isolation of the approval-process tests (PR 75, round 4)
`test_pr72_style_config_change_is_unverified_drift_until_a_reviewed_approval` and its sibling simulate ONE approval at a time from the recorded
base, but their test-local manifest used to drop only the `config.py` record. Once a person approves the scribe files (each record bound to the real
`reference_run.json`), `check_approvals` in the test compared those records with the test's own reference hash and failed. The helper now drops
every record of the real manifest for the test's lifetime; no assertion was changed. Drill (`proposed/pr75/rebaseline_drill.sh`): with all five
blobs approved on the combined tree, `validate`, `all`, both `compare` commands and all 113 tests pass.

### PR 75 approval committed (2026-12-16)
Approver andrew (project owner), on the independent Codex review of PRs 75, 76, 77. Five records under `approved_updates`: `scribe.py`, `signing.py`,
`scribe_review.py`, `scribe_final.py` (scope `behavior_changing_rebaselined`, approved WITHOUT freezing a new baseline) and PR 76's `config.py` `c1ed8a99`
(scope `behavior_neutral_verified`: neutral for this suite only; it changes signing behaviour, which the suite does not measure). All bound to `reference_run_sha256`
`c9029645…`, which is still the frozen reference; scoring 1.1.0 is not the default. Drift detection is unchanged: any other blob of these files is unverified drift again.
After PR 76 merges, add its merge commit to the `source` of the `config.py` record.
