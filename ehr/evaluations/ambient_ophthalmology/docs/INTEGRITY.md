# Integrity rules

- **Synthetic only.** Every conversation and name was written for this benchmark. No real patient data.
- **Not clinically reviewed.** References carry `synthetic: true` and `review_status: "synthetic, pending qualified
  clinical review"`. Treat all numbers as provisional until a qualified clinician has reviewed them.
- **Splits.** 70 development and 40 held-out conversations, written as separate families of scenarios; a family never
  crosses splits. Every specialty and complexity is in both splits; every required conversation feature appears at least
  twice in development and once in held-out (`dataset.integrity`).
- **No near-duplicates.** Word 4-gram Jaccard similarity across splits must stay <= 0.20 and within a split <= 0.35
  (measured: 0.058 across, 0.05 within).
- **Held-out sealing.** `data/heldout.sealed` and `authoring/heldout.sealed` are gzip + base64 with a warning header.
  This is **obfuscation, not encryption**: it keeps the answers out of casual reading, search results, diffs and prompts.
  The plaintext sources live only in the git-ignored `authoring/_heldout_plain/`. A canary string inside the sealed data
  lets anyone detect leakage into training data or prompts. `data/manifest.json` records a sha256 commitment of the
  held-out plaintext, so later edits are detectable.
- **Independence.** The held-out cases were written and sealed before any provider ran on them. Implementation sessions
  should use the development split only, never open the held-out file, and run held-out only through the CLI.
- **Versioning.** `DATASET_VERSION`, `REFERENCE_VERSION`, `SCORING_VERSION` in `ambient_eval/__init__.py`, pinned hashes
  and the full preflight below on every run; `compare` refuses runs made under different conditions.
- **No tuning to flatter.** Scoring rules were fixed before the baseline runs and were changed only to fix bugs found by
  the oracle self-test (a perfect answer must score 100% with no errors) and, in 1.1.0, to close loopholes found by the
  independent review (docs/SCORING.md, "Changes in 1.1.0", with before/after numbers). A rule change must come with a
  version bump, a written reason and the previous results kept.
- **No self-approval.** Baselines in `proposed/` are PROPOSED. Only the project owner approves one (moving it to
  `baseline/` with their name and date). The benchmark author never does.

## Preflight on every run (since the 2026-12-17 review)

`run` (every adapter) and `compare` first call `integrity.verify_split`. Chain of trust:

1. Code pins in `ambient_eval/__init__.py`: sha256 of `data/manifest.json`, of `data/backend_manifest.json`, and of the
   scoring sources (`scoring.py`, `normalize.py`, `vocab.py`, `schema.py`).
2. The manifest's sha256 of every data file (all of them, whatever the split), the held-out plaintext commitment,
   counts, families, and dataset/reference versions equal to the code's.
3. Data read once as bytes, hashed, and parsed from those same bytes; the held-out file is unsealed and its plaintext
   checked against the commitment and the canary; cases aligned, unique, counted, families as listed, schema-valid.
4. The adapter's own preflight: the mock and configured-AI adapters hash the EXPORTED backend copies that will actually
   run against `backend_manifest.json`; replay files must cover every case of the split exactly once; a service command
   must exist; capabilities must be valid.

Any failure exits 2 before an adapter predicts anything, and writes nothing. `--out` must be a new or empty folder.
`--allow-drift` lets a drifted backend run, but the run is marked `not_comparable`.

A finished run is `complete` only if every case produced a valid prediction. A failed, missing, misplaced or malformed
case is scored as empty (never a free pass), the run is `incomplete`, exits 3, and its REPORT.md opens with
"INCOMPLETE RUN: NOT VALID FOR COMPARISON OR REPORTING AS A RESULT".

Run files (format `ambient-run/2`) record the data fingerprint (manifest hash, every file hash, held-out commitment,
split, case count, hash of the case ids), the scoring fingerprint, versions, capabilities, adapter dependencies, validity,
the stored predictions' hash and a checksum. Held-out predictions are stored sealed (`predictions.sealed`); held-out runs
print aggregates only unless `--reveal-heldout` (recorded).

Maintainers who change data, the backend manifest or the scorer ON PURPOSE run `python -B authoring/update_pins.py`
and commit the change, the new pins and the version bump together. `.gitattributes` keeps data files byte-exact on
Windows checkouts (no line-ending conversion), since their hashes are checked.

## Comparison outcomes (`compare A B`)

| Exit | Status | Meaning |
|---|---|---|
| 0 | `valid_no_regression` | both runs complete and intact, same conditions, no safety regression |
| 4 | `regression` | valid comparison, the candidate is worse on a safety measure (docs/SCORING.md) |
| 5 | `incompatible` | different split, data, references, held-out commitment, case set, scoring version or sources, or prediction schema (checked field by field against today's verified benchmark, not only version strings) |
| 6 | `invalid` | a run is incomplete or not comparable, a legacy format, edited (checksum), its stored predictions are missing, edited or do not cover exactly the split, or its recorded numbers do not come out of re-scoring its own predictions |
| 2 | `benchmark_integrity_failed` | today's benchmark files failed preflight |

Re-scoring is what makes edits pointless: the checksum alone can be recomputed by anyone, but the recorded numbers must
equal what today's verified scorer gives on the stored predictions. Providers with different capabilities remain
comparable; capability-dependent metrics are then left out.

## Limits of these checks

They catch accidents and naive edits. Someone who changes code, pins and data together defeats them; that change is
visible in review, which is the control. Sealing is obfuscation. Nothing here detects a provider trained on the held-out
answers, except the canary if it is ever reproduced.
