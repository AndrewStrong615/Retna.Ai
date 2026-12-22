# Pipeline evaluation: speech recognition, clinical extraction and review, measured separately

The conversation benchmark (`ambient_eval`, frozen: data, scoring 1.1.0, baselines unchanged) grades a canonical
prediction. Until now nothing measured the **actual** pipeline: Whisper turning audio into words, Claude turning words
into clinical facts inside the production ambient service (`ehr/backend/app/ambient`), and the service's review layer
(quote check, grounding, reconciliation, warnings). `pipeline_eval/` adds that, on a new, independent synthetic set,
reusing the frozen scorer as is.

Everything here is synthetic. Nothing here is clinical validation.

## Stages

| Stage | Input | What runs | Measures |
|---|---|---|---|
| `asr` | synthetic audio | Whisper (`onnx-community/whisper-base.en`, q8, the web app's model and library, `@huggingface/transformers` 4.3.2 in Node) | WER, recall of clinically loaded words (laterality, negation, numbers, drugs, procedures, correction cues), words inserted that were never said, by noise / accent / overlap; latency and real-time factor |
| `extraction` | the written conversation (perfect words) | the production ambient service: `--mode simulated` = its keyword rules (not AI); `--mode anthropic` = its real Claude path | per-category errors, warning targeting, review burden, latency, tokens, cost, failures |
| `review` | perfect facts, then the same with ONE injected discrepancy | the service's real Claude code path with a fake client (no model): quote check -> grounding -> reconciliation -> review | whether each discrepancy is held, pointed at by a warning, misdirected, or reaches the note silently; false-positive warnings on clean input |
| `e2e` | synthetic audio | ASR, then extraction | everything above, end to end; `--cut chunked` = 12 s windows without speaker labels (no diarization) |

Every run records `kind`: `simulated` (no AI model ran), `oracle`, or `real` (a real model ran). Reports keep them in
separate sections. A run that could not reach a real model writes a `blocked` record with the reason and measures
nothing.

## Dataset (`pipeline_data/`, built from `pipeline_authoring/`)

- 20 development + 12 held-out conversations, written for this suite (`pipeline_authoring/dev/*.py`, held-out sources
  sealed in `pipeline_authoring/heldout.sealed`, plaintext only in the git-ignored `_heldout_plain/`). Same schema and
  case language (`authoring/dsl.py`) as the frozen benchmark, so the frozen scorer grades them unchanged.
- Independence is checked on every run: word-set Jaccard <= 0.20 against all 110 frozen conversations (max 0.12) and
  between dev and held-out (max 0.06); families are disjoint between splits.
- Coverage minimums are enforced per split (`dataset.REQUIRED`): multiple speakers, interruptions, accents, background
  noise, laterality differences between eyes, negated symptoms, medication changes, numeric measurements, historical
  findings, hypothetical treatments, explicit corrections; routine and complex visits.
- Every reference fact carries `omission_class`: `important` (critical or high significance: would change care or
  billing if missing) or `minor` (normal-significance detail). This is how omissions are split into clinically
  important and irrelevant.
- Audio (`pipeline_eval/audio.py`, cache `pipeline_audio/`, git-ignored, rebuilt on demand, ~10 s): every final segment
  spoken by eSpeak NG 1.51 (US, British, Scottish, Caribbean, West Midlands voices; Spanish, Hindi, German and
  Vietnamese voices reading English as synthetic accents; a child voice; a TV in the room), interruptions overlapped
  in time, and synthetic noise at 35 / 15 / 6 dB speech-to-noise (hum, monitor beeps, reversed babble, a door). The
  manifest records the eSpeak version and a sha256 per file.

**Synthetic audio caveat:** eSpeak is a formant synthesizer. Its speech is robotic and its "accents" are crude. Whisper
results on it show where recognition breaks (numbers, eye words, negations, overlap, noise); they do NOT estimate
accuracy on real clinic recordings, which needs consented human recordings.

## Review-stage injection (`pipeline_eval/inject.py`)

For each conversation the evaluation writes the facts an ideal extractor would return (reference facts, with values in
the words of the quote) and feeds them through the service's real Claude code path with a fake client. Then one
variant per applicable discrepancy type: `wrong_eye`, `negation_flip`, `medication_instruction` (frequency taken from
another drug in the same sentence when there is one, else made up; or action reversed), `procedure_status` (planned
<-> done today), `temporal` (historical / proposed shown as current), `omission_important`, `omission_minor`,
`unsupported` (a peripheral retinal tear nobody mentioned, citing a real quote). Outcomes:

- `held`: the service held the fact back from the note and listed it for review with a reason (quarantine);
- `targeted`: it reached the note and a warning covers its target;
- `misdirected`: it reached the note; new warnings appeared but none covers it;
- `silent`: it reached the note and nothing new was raised;
- `dropped`: it did not reach the note and nothing told the physician;
- `already_lost`: the clean run already got that fact wrong, so the injection measures nothing (excluded).

Limit: the injected facts always cite a correct quote, so this measures the service's checks of a claim against its
quote. A real model that also quotes the wrong words would not be caught by those checks. Attribution is not injected:
the speaker comes from the transcript, so it is measured with chunked (unlabelled) transcripts instead.

## Mapping limits (`pipeline_eval/native.py`, version 1.0.0)

The service's native draft (output 1.2) is mapped to the frozen schema 1.0. Written from the service's contract and its
output on DEVELOPMENT conversations only. `patient_instruction` and `allergy` facts have no canonical category and are
dropped (counted as `mapping_drops`). Negated orders become `declined` only when the words say declined / refused /
not today; other negated orders are dropped. Historical medications become `history`. A quarantined fact becomes an
`unsupported` warning pointing at what the fact would have said. Measured mapping loss: see `clean` in each review run.

## Metrics (`pipeline_eval/metrics.py`)

- Categories: unsupported facts, omitted important / minor, wrong eye, medication instruction, procedure, temporal,
  attribution (speaker), negation; each with error counts, critical errors, share warned, and an error rate per at-risk
  reference fact. Every rate carries its count and a 95% Wilson interval.
- Warnings: share on target (covers a real error or an expected review item), false-positive share, errors and
  critical errors with a covering warning, false positives per visit (p50 / p95).
- Burden: estimated physician seconds per visit and the part caused by false-positive warnings, using the frozen
  scorer's ASSUMED weights (correction 10 s, deletion 5 s, manual entry 15 s, necessary warning 3 s, unnecessary 4 s).
  Not measured time.
- Runtime: visit and per-call latency p50 / p95, provider calls, tokens (input, output, cache read / write), cost,
  case and call failure rates, stop reasons, models actually used (server-side fallback included).

## Real model calls: opt-in, capped, synthetic only

`--mode anthropic` runs only with `--allow-paid-api`, an explicit `--max-cost-usd` (> 0 and <= 50, the hard ceiling)
and `ANTHROPIC_API_KEY` in the shell; otherwise the run is refused before any call (exit 2) and a `blocked` record is
written. Inside the worker every request first reserves its WORST-CASE cost (input estimated at 1 token per 3
characters plus `max_tokens` of output, at the highest price of the model family) and is refused if that would pass
the cap; actual usage is then charged, cache tokens included. Once the cap is reached the remaining visits are marked
`skipped` (the run is incomplete, never silently partial). Only this suite's synthetic conversations are ever sent.
Whisper runs locally and costs nothing; it needs the model files from huggingface.co once (or `--whisper-model-dir`).

## Held-out rules

The held-out split is reported as aggregates only (no per-case text, no failure examples, no injection rows), and must
never be used to change production logic or this suite's planning code. Failure examples come from dev only.
Changing a held-out case means unpacking with `pipeline_authoring/heldout_tool.py`, rebuilding, and saying so.

## Reproduce (from `ehr/evaluations/ambient_ophthalmology`)

POSIX shell:

    pip install -r requirements.txt -r requirements-pipeline.txt
    sudo apt-get install espeak-ng            # synthetic voices (1.51 used here)
    (cd pipeline_eval/whisper_node && npm ci) # Whisper runner (Node 22), same library version as ehr/web
    python -B -m pipeline_eval validate
    python -B -m pytest -q tests
    python -B -m pipeline_eval audio --split dev
    python -B -m pipeline_eval review --split dev --out out/review_dev
    python -B -m pipeline_eval extraction --split dev --mode simulated --out out/extract_dev
    python -B -m pipeline_eval asr --split dev --engine whisper --out out/asr_whisper_dev
    python -B -m pipeline_eval e2e --split dev --asr whisper --mode simulated --out out/e2e_whisper_dev
    python -B -m pipeline_eval e2e --split dev --asr whisper --cut chunked --mode simulated --out out/e2e_whisper_chunked_dev
    export ANTHROPIC_API_KEY=...              # only with the project owner's agreement
    python -B -m pipeline_eval extraction --split dev --mode anthropic --allow-paid-api --max-cost-usd 3 --out out/claude_dev
    python -B -m pipeline_eval report out/* --md out/REPORT.md

PowerShell (same commands with `out\...` paths; set the key with `$env:ANTHROPIC_API_KEY = "..."`). Repeat with
`--split heldout` for aggregates. Expected cost of one Claude extraction pass on dev: see `docs/PIPELINE_RESULTS.md`.
