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
- **Versioning.** `DATASET_VERSION`, `REFERENCE_VERSION`, `SCORING_VERSION` in `ambient_eval/__init__.py`; file hashes in
  `data/manifest.json` are checked on every run; `compare` refuses runs with different versions.
- **No tuning to flatter.** Scoring rules were fixed before the baseline runs and were changed only to fix bugs found by
  the oracle self-test (a perfect answer must score 100% with no errors). A rule change that helps a provider must come
  with a version bump and a written reason.
- **No self-approval.** Baselines in `proposed/` are PROPOSED. Only the project owner approves one (moving it to
  `baseline/` with their name and date). The benchmark author never does.
