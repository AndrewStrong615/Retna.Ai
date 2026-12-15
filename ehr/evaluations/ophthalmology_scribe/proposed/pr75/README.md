# PR 75: proposed behaviour-changing re-baseline (nothing here is approved)

Evidence for a reviewer. `baseline/` and the `approved_updates` of `data/source_manifest.json` are untouched. The text files in this
folder were produced with the PR 75 backend while its four changed files were unverified drift (`backend_state` in the
candidate files says so); `compare_vs_frozen_baseline_scoring_1_0_0.txt` needed a throw-away LOCAL approval to run `compare`
(its `approved_update` state comes from that, it is not a review).

| File | What |
|---|---|
| `backend_check_scoring_1_0_0.json` | `backend-check` on the frozen scoring: not identical, 0 regressions, 22 changed cases (30+ errors newly alerted, 0 lost) |
| `compare_vs_frozen_baseline_scoring_1_0_0.txt` | `compare` of the candidate (scored 1.0.0) with `baseline/reference_run.json` and `baseline/mutation_summary.json` |
| `candidate_scoring_1_0_0/` | the candidate under the frozen semantics (mutants 39/48; list lines cannot be credited, see `docs/SCORING_1_1.md`) |
| `candidate_scoring_1_1_0/` | the candidate under the proposed scoring 1.1.0 (mutants 48/48, each by an item on its own line) |
| `PROPOSED_APPROVAL.json` | the approval records a reviewer would commit, with `approved_by` empty (blobs are of the head that produced these files) |
| `COMBINED_TREE.md` | PR 75 + PR 76 + PR 77 integration findings (local only) and the proposed `config.py` record |
| `reproduce.sh` | every command that produced the files, with the exit codes to expect |
| `with_local_approval.sh` | throw-away LOCAL approval so the live audit tests run; not a review, restores the manifest |

## What passes now and what waits for a person

| Passes now (reproducible with `reproduce.sh`) | Waits for an independent reviewer |
|---|---|
| backend tests; 0 regressions vs the frozen baseline (22 cases changed, none worse); 9 newly credited mutants audited one by one, negative tests mutation-tested; evaluation of the combined PR 75+76+77 tree identical to PR 75 alone | approval of the five backend blobs (`approved_by`, `approved_on`, `source`) |
| `baseline/` and the manifest's `approved_updates` untouched, drift detection on | the decision to make scoring 1.1.0 the default, then `freeze --update-baseline` and re-pinning `reference_run_sha256` |
| the suite fails closed on this tree until approval, by design | any real-AI (Claude) or speech (Whisper) accuracy: not evaluated here at all |

Blobs: scribe.py `1b672d9f`, signing.py `76a1f37c`, scribe_review.py `4fc244c8`, scribe_final.py `1921f86e` (full ids in `PROPOSED_APPROVAL.json`).
The blobs are bound to the files: if any of them changes, regenerate the files here.

## What remains for the reviewer

1. Read `ehr/backend/SCRIBE_REVIEW.md` and the diffs (`backend-status`).
2. Decide whether scoring 1.1.0 is acceptable (`docs/SCORING_1_1.md`, `tests/test_scorer_lists.py`). If not, stop: the frozen scorer stays.
3. If the backend change is accepted: fill `approved_by`, `approved_on`, `source` (the merge commit) in `PROPOSED_APPROVAL.json` and copy
   the four records under `approved_updates` in `data/source_manifest.json` (scope `behavior_changing_rebaselined`). Re-run
   `backend-check` first if any backend file changed after this folder was made (the blobs are bound to the files).
4. In the same reviewed change: set the default in `scribe_eval/__init__.py` to `1.1.0`, run
   `python -B -m scribe_eval all --out out`, then `freeze --update-baseline --out out` so `baseline/` shows exactly what moved, and
   re-pin `reference_run_sha256` in the records (the new reference file changes it; `validate` enforces this).
5. `validate`, `all`, both `compare` commands and the tests must pass.
Until then the suite fails closed on the PR 75 tree ("backend differs from the recorded base"), by design.
