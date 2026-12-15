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

## Run (from this folder)

    python -B -m scribe_eval validate                 # dataset checks, exit 2 if invalid
    python -B -m scribe_eval all --out out            # baseline + mutations + final-review sim + transcripts + report
    python -B -m scribe_eval compare baseline/reference_run.json out/baseline_run.json   # exit 4 on a new high-priority regression
    python -B -m pytest tests -q

Other commands: `baseline`, `replay --predictions FILE` (score someone else's predictions without the worker),
`mutate`, `final-review`, `transcripts`, `report`, `freeze --update-baseline` (the only way to write `baseline/`).
`--strict` adds the policy failures (exit 5). Exit codes: 0 ok, 2 invalid data, 3 execution failure, 4 regression, 5 strict.

## Isolation

The worker runs as `python -I -B` with an env allowlist (`APP_MODE=test`, `SCRIBE_PROVIDER=mock`), sockets blocked,
`anthropic` and `httpx` unimportable, and it fails closed otherwise. It never receives references, only id, masked
text and the technician baseline. Exported backend files are re-hashed against the base SHA; drift is a hard error.

## Layout

`authoring/` hand-written cases (`python3 authoring/build_dataset.py` rebuilds `data/cases.jsonl` and the manifest);
`data/` dataset, transcript pairs, source manifest; `scribe_eval/` code; `tests/`; `baseline/` frozen reference;
`docs/`. See `SCHEMA.md`, `METRICS.md`, `FINDINGS.md`, `INTEGRATION_PLAN.md`.
