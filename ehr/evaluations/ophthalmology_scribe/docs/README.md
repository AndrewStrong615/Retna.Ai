# Ophthalmology scribe evaluation (offline, synthetic)

A reproducible benchmark and regression suite for `ehr/backend/app/scribe.py`. It reads nothing outside this folder
except a git-blob-verified copy of seven backend files (`data/source_manifest.json`), exported to a temp dir.
No network, no API keys, no database, no real patient data. Real Claude and Whisper accuracy: **not evaluated**.
The mock provider is a keyword parser, so its numbers are a regression baseline, never AI accuracy.

## Setup (once)

POSIX:

    python3 -m venv /tmp/evenv && /tmp/evenv/bin/pip install -r requirements.txt

PowerShell:

    python -m venv $env:TEMP\evenv; & $env:TEMP\evenv\Scripts\pip install -r requirements.txt

## Run (from this folder; POSIX shown, PowerShell identical with `python`)

    python -B -m scribe_eval validate                       # dataset + backend checks, exit 2 if invalid or drifted
    python -B -m scribe_eval all --out out                  # baseline + mutations + final-review sim + transcripts + REPORT.md
    python -B -m scribe_eval compare --baseline baseline/reference_run.json --candidate out/baseline_run.json --out out
    python -B -m scribe_eval compare --baseline baseline/mutation_summary.json --candidate out/mutation_run.json --out out
    python -B -m scribe_eval replay --predictions FILE.jsonl --out out [--strict]
    python -B -m pytest tests -q

Every command writes into `--out` (default `./out`, git-ignored; `compare` writes `compare_report.json` there), so any
order and repetition is safe. Refused: `--out` that is a file, or the `baseline/` folder (unless `--update-baseline`).
Other commands: `baseline`, `mutate`, `final-review`, `transcripts`, `report`, `freeze --update-baseline` (the only way to
write `baseline/`), `backend-status`, `backend-check` (see `BACKEND_BASELINE.md`).

## Exit codes

0 ok. 2 invalid data, incompatible runs, unapproved backend drift. 3 execution failure: **any case missing, malformed,
failed or unscored is exit 3 in every mode**, listed under `failures` in the run file and in `REPORT.md`, and kept in the
coverage numbers. 4 `compare` (rules: `COMPARE_SEMANTICS.md`): a regression (a lost alert or lost blocking status on an existing error, even
when more errors appeared, a new unalerted error, a new
high-priority error, a case missing or no longer scored, dropped coverage, a mutant no longer detected or no longer alerted).
Aggregate F1 never decides. Malformed or incompatible run files exit 2 with reasons. 5 `--strict`: unflagged high-priority errors in a fully scored run.

## Isolation

The worker runs as `python -I -B` with an env allowlist (`APP_MODE=test`, `SCRIBE_PROVIDER=mock`), sockets blocked,
`anthropic` and `httpx` unimportable, and it fails closed otherwise. It never receives references, only id, masked
text and the technician baseline. Exported backend files are re-hashed against the base SHA; drift is a hard error.

## Layout

`authoring/` hand-written cases (`python3 authoring/build_dataset.py` rebuilds `data/cases.jsonl` and the manifest);
`data/` dataset, transcript pairs, source manifest; `scribe_eval/` code; `tests/`; `baseline/` frozen reference;
`docs/`. See `SCHEMA.md`, `METRICS.md`, `FINDINGS.md`, `ENGINEERING_REPORT.md`, `COMPARE_SEMANTICS.md`, `BACKEND_BASELINE.md`, `INTEGRATION_PLAN.md`.
