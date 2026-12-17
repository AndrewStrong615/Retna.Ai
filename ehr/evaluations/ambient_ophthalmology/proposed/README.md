# Proposed baselines (NOT approved)

Every run here is PROPOSED. Only the project owner approves a baseline; the benchmark author never does.

| Folder | Scoring | Format | Comparable with today's `compare` |
|---|---|---|---|
| `mock_baseline_v2_scoring_1.1.0/` | 1.1.0 | ambient-run/2 (fingerprints, checksum, stored predictions; held-out predictions sealed) | yes |
| `mock_baseline_v1/` | 1.0.0 | legacy (2026-12-16, before the integrity review) | no: kept unchanged for the record |

The mock parser's predictions are identical in both (checked field by field, latency aside); only the scoring rules
changed. What moved and why: docs/SCORING.md, "Changes in 1.1.0". To reproduce v1's numbers exactly, check out commit
d28714c and run its CLI; to reproduce v2, run the commands in the README of this folder's parent.
