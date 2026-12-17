# Adapters (all read-only)

An adapter turns one conversation into one prediction. It never writes to the application, database or references, and
never sees a reference answer. `capabilities` says which fact categories its output format can express, so "cannot
represent" is reported apart from "got it wrong".

Every adapter goes through the same preflight (docs/INTEGRITY.md): benchmark integrity first, then the adapter's own
`preflight()` (backend blobs of the exported copies, replay coverage, service command present, valid capabilities),
all before the first prediction. The exact output contract for a new integration is `docs/INTEGRATION_CONTRACT.md`.

| Adapter | What it runs | Notes |
|---|---|---|
| `mock` / `mock-physician-only` | `ehr/backend/app/scribe.py` mock parser, then `scribe.review` | Conversation flattened to text (`Speaker: text` lines, or physician lines only). Backend files are copied to a temp folder only after their git blob ids match `data/backend_manifest.json` (refused on drift unless `--allow-drift`, which is recorded). Worker runs `python -I -B`, environment allow-list, sockets blocked, `anthropic`/`httpx` unimportable, `APP_MODE=test`, `SCRIBE_PROVIDER=mock`. |
| `configured-ai` | same path with `SCRIBE_PROVIDER=anthropic` | Paid. Refused without `--allow-paid-api` and `ANTHROPIC_API_KEY`; the worker refuses a non-mock provider unless the adapter set the paid gate. **Never run in this PR.** |
| `scribe-replay FILE` | captured ScribeResult JSON lines | Score outputs captured elsewhere without calling anything. |
| `replay FILE` | canonical predictions JSON lines | |
| `service-cmd CMD` / `service-url URL` | the future ambient service | See contract below. URL must be loopback. |

The mock and configured-AI adapters can express: exam findings, diagnoses, medications (start/continue/change/taper only),
orders, procedures and tests today, follow-up. They cannot express symptoms, history, measurements (IOP, acuity), declined
items, stopped medications, speaker or certainty.

## Contract for the future ambient service (summary; full version in INTEGRATION_CONTRACT.md)

The benchmark sends one conversation (schema 1.0, `docs/SCHEMA.md`) and expects one prediction (schema 1.0).

- `service-cmd`: the command reads ONE conversation JSON on stdin and prints ONE prediction JSON on stdout, exit 0.
- `service-url`: `POST` the conversation as JSON to a loopback URL, answer 200 with the prediction JSON.
- Optional on the first reply: `"capabilities": {"categories": [...], "medication_actions": [...],
  "reports": {"speaker": bool, "status": bool, "certainty": bool, "segments": bool}}`. Without it, everything is assumed
  expressible (strictest). Fixed for the whole run: a later reply with different capabilities fails its case.
- A failure (non-zero exit, HTTP error, invalid JSON, schema error) is recorded as a failed case scored as an empty
  prediction; the run is incomplete, exits 3 and cannot be compared. Nothing is guessed in its place.
- The service must never receive reference answers or the held-out file; run the held-out split only through this CLI,
  which prints aggregates unless `--reveal-heldout` is given (recorded in run.json).

A thin wrapper around the ambient branch (written in that branch, not here) is all that is needed to connect it.
