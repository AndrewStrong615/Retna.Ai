# Results, cost method and known limitations (2026-12-16)

All numbers come from the **simulated** (rule-based, not AI) extractor on **synthetic** conversations. They measure
the pipeline (contracts, streaming, reconciliation, safety rules), not clinical accuracy of an AI.

## Tests

`python -m pytest tests/ambient -q` → **99 passed** (~3 s, no database). 31 synthetic conversations (176 segments)
covering wet and dry AMD, injections planned vs done, NPDR/PDR, DME, POAG with adherence problems, SLT discussed vs
done, cataract evaluation, post-op day 1, corneal abrasion, keratoconus referral, dry eye, pediatric amblyopia and
conjunctivitis, uveitis, comprehensive exam, interpreter and family speakers, unknown speakers, small talk,
interruptions and fragments, hedged findings, history vs current, spoken eye corrections, inline value corrections,
patient self-corrections, streaming revisions, exam and cross-speaker contradictions, technician-vs-physician VA,
missing laterality, and physician-entered values kept. Each conversation has explicit expectations plus shared
safety invariants (nothing hypothetical/planned becomes completed billing, no patient/unknown speech in
`scribe_result`, every fact quotes its segment, draft_only, no fact without evidence, no normal finding invented).

Other suites: streaming (duplicates, retries, out-of-order = same digest, late `corrects`, provisional text,
incremental cache), consent state machine (refusals before consent, while paused, after stop; discard and withdrawal
wipe text), privacy (transcript text absent from logs, errors, `repr`, `status()`; de-id before the provider; production
refuses simulated), provider path (fake Anthropic client: request shape, quote verification drops invented facts,
error mapping without text, paid-call guard), interfaces (JSON schemas match code, the brief's example input, CLI,
router via FastAPI TestClient, bench/cost).

## Processing time (simulated extractor, cloud container CPU, `python -m app.ambient bench --repeat 20`)

| Measure | p50 | p95 |
|---|---|---|
| Whole conversation, one shot | 2.0 ms | 3.6 ms (max 9.9) |
| Live: new draft after each segment, incremental | 0.8 ms | 2.4 ms |
| Live: same, reprocessing everything | 1.1 ms | 2.9 ms |

With the real provider the time is dominated by model latency (seconds per call), not by this code.

## Provider usage and cost: method and estimate (`python -m app.ambient cost`; **no call was made**)

Method: input tokens ≈ characters / 4 of the fixed system prompt + output JSON schema (1,289 tokens per call) plus the
rendered utterances (`u<n> [speaker]: text`) and `AMBIENT_CONTEXT` (4) earlier utterances of context per batch;
output tokens ≈ 40 per call + 60 per extracted fact (fact count from the simulated extractor). Prices (Anthropic list,
per million tokens in/out): Sonnet 5.5 $2/$10 (the configured default), Opus 5.5 $4/$20, Haiku 5.5 $0.10/$0.50. No prompt
caching assumed. For exact counts use the API's `count_tokens` on `claude.render()` output; real output tokens must be
measured.

Synthetic visits (5.5 utterances on average):

| Strategy | Input tok | Output tok | Sonnet 5.5 | Opus 5.5 | Haiku 5.5 |
|---|---|---|---|---|---|
| End of visit, one shot (batches of 10) | 1,423 | 385 | $0.0067 | $0.013 | $0.0003 |
| Live, one call per new utterance | 7,365 | 564 | $0.020 | $0.041 | $0.0010 |
| Live, whole transcript re-sent each time | 7,402 | 1,472 | $0.030 | $0.059 | $0.0015 |

Scaled by hand to a realistic 10-minute visit (~150 utterances, ~25 tokens each, ~60 facts) with Sonnet 5.5: one shot
≈ 15 calls ≈ 24k in + 4k out ≈ **$0.09 per visit**; live per-utterance ≈ 150 calls ≈ 210k in + 10k out ≈ **$0.52**;
full re-send grows with the square of the length (several dollars). Recommendation: live drafts every ~10 utterances
or ~30 s (cost close to one shot), plus a final pass at Stop; prompt caching of the fixed prompt would cut the
repeated 1,289 tokens per call further where the model's minimum cacheable length allows.

## Known limitations

* **The default extractor is keyword rules.** It handles the phrasings in the test corpus and close variants; it will
  miss or mis-read many real conversations. Its passing tests are not evidence of AI understanding.
* **The Claude path has never run on a real model** (no paid calls were authorized). Its accuracy, latency, token use
  and failure modes are unmeasured. It should be scored with the evaluation harness owned by the AI-evaluation work
  (`ehr/evaluations/`), not by these tests.
* No diarization: speakers come from the caller. Wrong labels lead to wrong attribution; `unknown` is handled
  conservatively (kept out of the note, flagged).
* De-identification is the existing pattern-based `app.deid.mask`; names not given in `context.deid` and unusual
  identifiers can pass through.
* Router sessions live in process memory (lost on restart, not shared across workers); not mounted.
* Cross-utterance logic covers the patterns tested (eye corrections, restatements, "also", yes/no answers within the
  next utterance); longer-range references ("the same as last time") are not resolved and stay as text.
* Billing in `scribe_result.billing` is a suggestion re-checked by `scribe.check`; procedures are coded only when the
  conversation states they were done today.
* No audio handling; the service receives text segments only.
