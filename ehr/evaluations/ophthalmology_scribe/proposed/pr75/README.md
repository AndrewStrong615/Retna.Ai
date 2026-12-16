# PR 75: approval of the backend files (committed 2026-12-16) and the still-proposed re-baseline

**Status 2026-12-16:** the project owner (andrew) approved the five independently reviewed blobs (scribe.py `1b672d9f`, signing.py `76a1f37c`,
scribe_review.py `4fc244c8`, scribe_final.py `1921f86e`, and PR 76's config.py `c1ed8a99`) after an independent Codex review, and the records are committed under
`approved_updates` in `data/source_manifest.json` (procedure A below, done). **Not done, still proposed:** procedure B (scoring 1.1.0 as default + new baseline). `baseline/` is
untouched and the default scoring is still 1.0.0. The `config.py` `c1ed8a99` record only applies where that exact blob exists (the combined tree); its `source`
still needs the final merge commit after integration. Results with the approval in place: `validate` 0 problems, `all`, both `compare` (0 regressions, 22 cases changed, 0 new defects), 113 tests pass.
Original text follows. Evidence for a reviewer: `baseline/` is untouched and the `approved_updates` were empty until that approval. The text files in this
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
| `verify_blobs.sh` | read-only: recomputes every blob in `PROPOSED_APPROVAL.json` from the repo (PR 76's `config.py` from the ref you pass) and says ok / MISMATCH |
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

## Exact procedure for the reviewer

Everything below is for a person; nothing in this PR performs it. Rehearse it first in a throw-away checkout (the drill is not an approval):
`git worktree add --detach /tmp/x <commit>` then `MODE=approve-only bash proposed/pr75/rebaseline_drill.sh /tmp/x` (and `MODE=rebaseline`).

**A. Approve the backend files (no baseline change).** Result of the drill on the combined PR 75 + 76 + 77 tree: `validate`, `all`, both `compare`
commands (0 regressions) and the **whole test suite (113 passed)** pass with the five blobs approved. Steps:
1. `backend-status` and `backend-check --out out`; read `ehr/backend/SCRIBE_REVIEW.md`, the diffs and `combined_tree_check.json`.
2. Copy the records of `PROPOSED_APPROVAL.json` into `approved_updates` of `data/source_manifest.json`, filling `approved_by`, `approved_on`,
   `source` (merge commit). Compute every blob yourself (`bash proposed/pr75/verify_blobs.sh <the PR 76 ref being merged>`, or `git hash-object <file>` on the merged tree): the blobs are bound to the files, and
   `config.py` depends on whichever PR 76 head is merged (currently `c1ed8a99…`).
3. `validate`, `all`, `compare` x2, `pytest tests`.

**B. Re-baseline with scoring 1.1.0 (a separate, deliberate change).** Set the default in `scribe_eval/__init__.py` to `1.1.0`, `all --out out`,
`freeze --update-baseline --out out`, then **re-pin `reference_run_sha256` of EVERY record, including the existing PR 72 `config.py` record**
(freezing changes the hash; `validate` fails until this is done; the drill found this). The drill also showed that four tests pin today's
behaviour and must be edited by the reviewer in that same change, because under 1.1.0 no mutant and no unflagged error is left for them to use:
`test_compare_semantics.py::test_N_lost_mutation_detection_with_unchanged_totals` (needs an uncaught mutant), `test_run_modes.py::test_cli_exit_codes` and
`::test_strict_policy_still_fails_a_clean_run_with_unflagged_defects` (`--strict` now passes), and
`::test_backend_check_reports_behaviour_identity_with_the_pr72_config` (the frozen reference is the new scribe). I did not edit them: changing
what they assert is part of the baseline decision.

## What remains undetected and what is not evidence (unchanged by this round)

* 57 of 80 omitted facts (dictated but missing from the note) are not alerted: an omission has no text to check. Only the 23 that touch a
  checkable item are.
* Only dictation cut off inside a finding word is recognised (`check_truncated`).
* The numbers here are a **keyword parser (mock) on 136 synthetic, clinician-unreviewed cases**. Real Claude extraction and real Whisper
  transcription were NOT evaluated; the 89.3% F1 and 48/48 are not AI accuracy and not clinical validation.
