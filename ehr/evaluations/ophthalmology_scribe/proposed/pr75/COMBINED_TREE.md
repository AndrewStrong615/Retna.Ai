# PR 75 together with PR 76 and PR 77 (temporary local integration, nothing here was pushed or merged)

Method (re-done in round 5 on the LATEST heads): a scratch `git worktree` made from PR 75's head `bf2cb77`, with
`origin/claude/project-thread-6mglv0` (PR 76, head `7f4e2ce`) and `origin/claude/project-thread-zfmxoi` (PR 77, head `f559784`) merged into
it (result `3bd1df1`; the default branch `98aa7f3` was already in PR 75). No conflicts. Machine-readable evidence: `combined_tree_check.json`. PR 76 and PR 77 were not modified, and the
worktree was deleted afterwards. PR 75's published branch contains none of their code.

What PR 76 changes in files PR 75's evaluation tracks: only `ehr/backend/app/config.py` (blob **`c1ed8a9971e14d08c452d5dc7e92cb0735dba341`** at PR 76 `4245754` and still at `7f4e2ce`,
computed with `git ls-tree` / `git hash-object`, not copied; an earlier proposal named `4c540759…`, PR 76's previous head `7aacef7`, and is
withdrawn). Its `LEGACY_UNBOUND_ACK` setting now defaults to OFF. It does not touch `scribe.py`, `signing.py`, `scribe_review.py` or `scribe_final.py`. `main.py` is read-only
reviewed by the suite, not drift-checked.

## Results on the integrated tree

| Check | Result |
|---|---|
| Backend `pytest` (PR 75 + 76 + 77, latest heads) | 404 passed (PR 76's `test_review_binding.py` included) |
| Evaluation, scoring 1.0.0 and 1.1.0 (136 cases, mock parser) | alert maps, extraction F1 89.3%, mutants 39/48 and 48/48 identical to PR 75 alone (SHA-256 of every case's review, errors and alerts and of the mutation and final-review runs: `combined_tree_check.json`; only timings and run meta differ): PR 76's `config.py` change is neutral for what the scribe suite measures on all 136 cases and 48 mutants. It is NOT neutral for signing (bare acknowledgements are refused by default), which this suite does not measure |
| `backend-status` | unverified drift on `config.py` (PR 76 blob), `scribe.py`, `signing.py`, `scribe_review.py`, `scribe_final.py`; a reviewer must approve all five on the merged tree. The other six registered files are at base (`__init__.py`, `coding.py`, `deid.py`, `coding_data/demo-2026.json`) or are the four PR 75 files at the blobs in `PROPOSED_APPROVAL.json` |
| Web e2e on the combined stack, `encounter_combined.js` with `E2E_DRAFT_API=1` (real FastAPI + Postgres + `next start`, workspace build) | ALL OK, 42 checks, incl. edit of a medication/finding to a value nobody dictated opens a NEW value-bound warning, confirm-my-correction enables signing, editing a confirmed value invalidates the confirmation, stale window cannot sign |

A first e2e attempt failed with "review items did not settle". Cause: wrong invocation (the single-stack script `encounter_real.js` run
without `E2E_DRAFT_API=1` against a backend that has PR 76's draft API, so the page used server drafts while the script waited for
the non-draft flow). The correct script passes. It was not a review-logic problem.

## Protocol fit (PR 76's physician-draft + acknowledgement protocol)

PR 76's `review_protocol.evaluate` calls `signing.review_submission(..., [])` (no bare acknowledgements) and builds its own items with a
fingerprint over (encounter, source draft version, item id, bound content, technician value, message). Checked with temporary tests
on the integrated tree (not committed, they live in PR 76's area):

* draft OD, physician edits a medication to OS: item `laterality:medications[timolol#1]` is open, bound to the OS value, blocks signing;
* a confirmation of OS does not cover OU; explicit `{item_id, fingerprint}` confirmation of the OS value signs;
* a correct physician fix (OS, as dictated) needs no confirmation; a wrong frequency is flagged; an unrelated edit signs.

Interface names and tuple shapes of `scribe_review.check_medications/check_orders/check_billed_today/check_follow_up` and `signing.review_final`
are unchanged from what PR 76 was told in round 2.

## If PR 76 merges first or together

The approval for `config.py` needs a record for `c1ed8a99…` next to the existing PR 72 record `a66294a9…`. `PROPOSED_APPROVAL.json` carries a proposed,
unapproved record under `combined_with_pr76_only_if_pr76_merges`. A reviewer must re-run `reproduce.sh` on the real merged tree first.

Web e2e on the latest heads (PR 76 `7f4e2ce`, PR 77 `f559784`): `encounter_combined.js` with `E2E_DRAFT_API=1` (real FastAPI + Postgres + `next start`, workspace build), ALL OK, 73 checks. (An earlier attempt in a fresh checkout failed only because `node_modules` was missing: `npm ci` first.)
