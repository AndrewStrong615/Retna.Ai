# Ambient ophthalmology conversation benchmark

An independent, offline benchmark of how well a system turns a natural ophthalmology visit **conversation**
(physician, patient, family, technician, interpreter, others) into accurate clinical documentation.

It is separate from `ehr/evaluations/ophthalmology_scribe/` (single-speaker dictation, 136 cases) and separate from the
ambient service under development in another branch: nothing here imports that branch. Everything is synthetic.
**All reference answers are synthetic and pending qualified clinical review.**

| | |
|---|---|
| Conversations | 110 (70 development, 40 held-out, sealed) across 10 subspecialties, 3 complexity levels |
| Input format | shared conversation schema 1.0 (`docs/SCHEMA.md`) |
| Scoring | `docs/SCORING.md` (version 1.0.0). Critical errors are reported first and never averaged away |
| Adapters | existing mock parser, configured AI provider (refused unless paid calls are allowed), replay, future ambient service (`docs/ADAPTERS.md`) |
| Integrity | splits, sealing, near-duplicate checks, versioning, no self-approval (`docs/INTEGRITY.md`) |
| First results | mock parser baseline, PROPOSED and unapproved (`docs/RESULTS.md`, `proposed/mock_baseline_v1/`) |

## Reproduce (from this folder)

POSIX shell:

    python3 -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    python -B -m ambient_eval validate                       # schema, splits, near-duplicates, file hashes, backend blobs
    python -B -m pytest -q tests                             # 25 tests: oracle, corruption detection, integrity, adapters
    python -B -m ambient_eval run --adapter mock --split dev --out out/mock_dev
    python -B -m ambient_eval run --adapter mock-physician-only --split dev --out out/mock_po_dev
    python -B -m ambient_eval run --adapter mock --split heldout --out out/mock_heldout   # aggregates only
    python -B -m ambient_eval compare proposed/mock_baseline_v1/dev_labeled/run.json out/mock_dev/run.json

PowerShell:

    py -m venv .venv; .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    python -B -m ambient_eval validate
    python -B -m pytest -q tests
    python -B -m ambient_eval run --adapter mock --split dev --out out\mock_dev

Each run writes `run.json` (everything), `REPORT.md` (human-readable, critical errors first) and, for the development
split only, `predictions.jsonl`. Exit codes: 0 ok, 2 invalid data or refused, 3 a case failed, 4 `compare` found a regression.

Testing the future ambient service (no code from its branch needed):

    python -B -m ambient_eval run --adapter service-cmd --service-cmd "python path/to/service_cli.py" --split dev --out out/svc_dev
    python -B -m ambient_eval run --adapter service-url --service-url http://127.0.0.1:8765/ambient --split dev --out out/svc_dev

The configured AI provider (Claude through `ehr/backend/app/scribe.py`) makes paid calls. It runs only with
`--adapter configured-ai --allow-paid-api` and `ANTHROPIC_API_KEY` set in the shell, after the project owner agrees.
It has **not** been run.

## Layout

    ambient_eval/          scorer, schema, vocabulary, dataset loader, CLI, report, adapters/
    authoring/             case sources (dev/*.py), build.py, sealed held-out sources (heldout.sealed)
    data/                  built dataset: dev/*.jsonl, heldout.sealed, manifest.json (hashes), backend_manifest.json
    docs/                  SCHEMA, SCORING, ADAPTERS, INTEGRITY, RESULTS
    proposed/              runs awaiting the project owner's approval (never approved by the benchmark author)
    tests/                 automated regression suite

Rebuild the dataset after editing a case: `python -B authoring/build.py` (needs the held-out plaintext, kept out of git;
see docs/INTEGRITY.md). A rebuild changes `data/manifest.json` hashes; bump `DATASET_VERSION` / `REFERENCE_VERSION`.
