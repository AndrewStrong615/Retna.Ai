# Results, cost method and known limitations (2026-12-16, updated 2026-12-17 after the independent review)

All numbers come from the **simulated** (rule-based, not AI) extractor on **synthetic** conversations. They measure
the pipeline (contracts, streaming, reconciliation, safety rules), not clinical accuracy of an AI.

## Tests

`python -m pytest tests/ambient -q` → **180 passed** (~4 s, no database). 34 synthetic conversations (192 segments)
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

## Independent review of 7e08401 (2026-12-17): regressions

`tests/ambient/test_review_regressions.py` (75 tests) plus conversations 32-34 cover every reproduced defect. Run
against the old code (7e08401, with a test-only alias for the new `DraftInvalidated` name): **49 failed, 26 passed**.
Against the fixed code: **75 passed**. Some "before" failures are new interface (segment `revision`, `should_stop`)
rather than behaviour; the behavioural ones were reproduced directly too (the four billing statements produced
67028 LT, 67028 RT, 92134 and 92134; the drusen/normal provider fact filled `macula_os`; withdrawal during a two-batch
extraction sent the second request and returned a draft).

| Defect | Root cause | Fix |
|---|---|---|
| 1 Withdrawal during extraction | `draft()` checked consent once, then extracted and wrote to the cache with no way to notice a later withdrawal | generation token + atomic snapshot; lock never held during extraction; extractor asked to stop before each batch; results of a running call discarded; cache replaced (never repopulated) |
| 2 Revision during extraction / stale retries | `transcript_revision` and `received` were read AFTER extraction; same-id segments replaced by arrival order | revision captured in the snapshot, draft rebuilt when it moved; per-segment `revision` (1.1) ordering; unversioned retries of an older final text are stale; conflicts and unversioned replacements reported |
| 3 Negated / conditional procedures and imaging billed | completion was decided by a completion WORD ("performed", "injected") before any negation check; "today" overrode "if/may"; imaging accepted any result verb even in "if the OCT shows" | `safety.py`: per-clause status with negation/refusal/deferral and conditions checked first; billing re-checks the evidence words (`completion_supported`, `interpretation_supported`) and requires `asserted` |
| 4 Provider value not grounded | only the quote's existence was checked | `grounding.py` checks value words, numbers, eye, structure, negation, drug/sig/action, time and completion against the clause; failures quarantined with a blocking issue; invented eyes removed; invented focus/question/answer signals ignored |
| 5 Simulation outside production rule | `AmbientSession()` built a `RuleExtractor` itself; only `default_extractor()` checked the mode | `ensure_allowed()` in the session constructor (covers restore, `process()`, CLI, router) |
| 6 Natural phrasing missed | no rule for overall vision course; drusen without a structure word had no structure | patient "vision ... about the same/better/worse" -> HPI `vision status` fact; a short list of finding words that name their structure (drusen -> macula), noted on the fact; questions and teaching sentences still extract nothing |

## Processing time (simulated extractor, cloud container CPU, `python -m app.ambient bench --repeat 20`)

| Measure | p50 | p95 |
|---|---|---|
| Whole conversation, one shot | 2.6 ms | 5.4 ms (max 15.7) |
| Live: new draft after each segment, incremental | 1.2 ms | 3.3 ms |
| Live: same, reprocessing everything | 1.6 ms | 3.8 ms |

(2026-12-17, 34 conversations; was 2.0 / 3.6 ms on 31 before the review fixes: the extra clause checks cost ~0.5 ms.)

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

* The safety and grounding rules are wording rules. They err toward "not completed / not supported": legitimate work
  phrased unusually ("the shot's in", "OCT: dry") is not billed and paraphrased provider values ("RPE changes" for
  "pigment changes") are quarantined for the physician to confirm. Negations far from the procedure word, or sarcasm,
  are not understood.
* A procedure stated without an eye ("Injection went well") is kept but never billed; the eye is not inferred from an
  earlier sentence.
* Unversioned (1.0) senders that legitimately re-send an OLD text as the newest version will see it treated as stale;
  senders should use `revision`.
* Concurrency is per process (a thread lock). Sessions shared across worker processes need the persistence described
  in INTEGRATION.md, with the same generation check done in the database.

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
