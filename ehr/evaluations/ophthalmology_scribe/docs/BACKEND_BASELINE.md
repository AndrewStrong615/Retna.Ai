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

## Status for PR 72 (open at time of writing)

Its `config.py` blob (`git hash-object`) is not in the manifest. `tests/test_run_modes.py` proves, using a copy of that file
in `tests/fixtures/`, that it is classified as drift today and that `backend-check` reports the scribe behaviour on all 136
cases is identical with it. Real regeneration, meaning committing the approval record, is **pending**: do it after PR 72
merges (its final config.py may still change, and the record must name the merged blob). Until then the suite on the PR 72 branch
fails `validate` by design; run `backend-status` there.

## Exact sequence after PR 72 merges (nothing here has been done or approved yet)

1. Check out the merged default branch with this suite. `python -B -m scribe_eval validate` fails with "backend differs from
   the recorded base and has no approved update": expected, the pinned `config.py` changed.
2. `python -B -m scribe_eval backend-status` and read the diff of `config.py`.
3. `python -B -m scribe_eval backend-check --out out`. A reviewer independently got blob `a66294a9...` (PR 72's head at the time)
   behaving identically on every frozen case. That is evidence, not an approval: the merged blob may differ, so run it on the merged file.
4. Only if it prints "identical ... True": a reviewer adds the printed record to `approved_updates` in `data/source_manifest.json`
   with the real PR/merge commit, their name and date. The framework never fills those in.
5. `validate`, `all --out out`, `compare` against `baseline/reference_run.json` and `baseline/mutation_summary.json` must exit 0.
6. If it printed `False`: backend behaviour changed. Review `out/backend_check.json`, approve with scope
   `behavior_changing_rebaselined`, and run `freeze --update-baseline` in that same reviewed change.
7. Comparison semantics version (`scribe-eval-compare-2`) is independent of backend approvals and needs no regeneration.
