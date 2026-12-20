# Pipeline evaluation: first results (2026-12-20, PROPOSED, synthetic only)

Full generated report with every number, count and interval: `proposed/pipeline_v1/REPORT.md` (runs in
`proposed/pipeline_v1/*/run.json`). Design and commands: `PIPELINE.md`. Gates: `RELEASE_GATES.md`.

**Nothing here is clinical validation.** 20 development and 12 held-out synthetic conversations, written by the
evaluation author, references pending clinical review, robotic synthetic voices. Intervals are wide (95% Wilson).
Backend measured: `ehr/backend/app/ambient` at the fingerprint recorded in each run (merged PR 78, 4b72b91).

## What was and was not measured

| Part | Status |
|---|---|
| Real Claude extraction (production ambient service, Claude path) | **NOT MEASURED. Blocked: no `ANTHROPIC_API_KEY` in this environment.** The refusal is recorded (`proposed/pipeline_v1/claude_dev/run.json`). Latency, tokens, cost and failure rates of real calls are therefore unmeasured. |
| Real Whisper (`onnx-community/whisper-base.en`, q8, `@huggingface/transformers` 4.3.2, CPU) | **Measured** on synthetic audio: dev, held-out, and dev without speaker labels |
| Review system (production code path, fake client) | Measured (simulated input, real service code) |
| Rule extractor (the service's default, not AI) | Measured, labelled simulated |

## 1. Whisper, on synthetic eSpeak audio (REAL model)

| | Dev (126 windows, 1,653 words) | Held-out (63 windows, 852 words) |
|---|---|---|
| WER | 57.2% | 25.9% |
| Laterality words recognized | 92% of 118 | 93% of 56 |
| Negation words recognized / inserted never said | 79% of 39 / 17 | 62% of 24 / 5 |
| Numbers recognized / inserted | 86% of 102 / 7 | 98% of 54 / 1 |
| Drug names recognized | 37% of 35 | 25% of 12 |
| WER quiet / moderate / loud | 19% / 26% / 249% | 23% / 24% / 52% |
| WER with overlapped speech / without | 65% / 56% | 92% / 21% |
| Real-time factor p50 / p95 (container CPU) | 0.21 / 0.36 | 0.21 / 0.33 |

- In loud noise Whisper hallucinates long repeated text (WER above 100%: more words inserted than said), e.g.
  "I've had a big floater in my right eye for two days" -> "Even if I believe it's not a very big thing, it's not a big
  thing, it's not a big thing...". Drug and procedure names are often lost ("atropine drops" -> "minuteweigot",
  "patent iridotomy at eleven o'clock" -> "pan till you're not going to be happy late at the clock").
- Without speaker labels (12 s windows, as the web app records): WER 48.5%, laterality recognized 65%, drugs 25%.
- The dev / held-out gap mostly reflects which cases have loud noise and robotic accents (dev has more), not a model
  difference. eSpeak voices are much harder than human speech for Whisper; these numbers show WHERE it breaks, not its
  accuracy on real clinic recordings.

## 2. Review system with controlled discrepancies (real service code, no model)

Perfect facts in (clean control), then one injected discrepancy per variant.

| | Dev | Held-out |
|---|---|---|
| Clean control: recall after the service | 0.62 | 0.60 |
| Clean control: false-positive warnings per visit (p50) | 6 | 7 |
| Clean control: share of estimated physician seconds caused by false positives | 36% | 38% |
| Unsupported finding injected: held for review | 20/20 | 12/12 |
| Negation flipped: held or pointed at | 11/11 | 6/6 |
| Medication instruction changed: held | 7/7 | 4/4 |
| Procedure status changed: held | 5/5 | 6/6 |
| Wrong eye: held / eye label silently removed | 8 / 4 of 12 | 5 / 4 of 9 |
| **Important omission: a warning points at it** | **5/13 (38%; CI 18-64%)** | **8/11 (73%; CI 43-90%)** |
| Minor omission: a warning points at it | 2/12 | 0/6 |

Findings (dev only for details; held-out aggregates only):

1. **Omission weakness confirmed and located.** The review catches claims that disagree with their quote, but an
   important fact that is simply missing usually raises nothing. On dev, the important omissions not pointed at were
   prescriptions (moxifloxacin, cyclosporine, valacyclovir, prednisolone: silent) and follow-ups (the warning went to
   another section: misdirected). Minor omissions (a symptom detail, a normal measurement) are rarely warned, which is
   acceptable; important ones are not.
2. **Grounding holds back correct facts.** With perfect input ~40% of reference facts did not reach the note. Main
   reasons on correct facts (dev): follow-ups like "See you in one week" read as past ("current but the words refer to
   the past", 10), measurement values (5), procedure completion not accepted ("Laser done on the right eye", 5), brand
   or partial drug names ("Lumigan" for bimatoprost, 4), "both ... in the right eye" read as both eyes. Also, a
   medication frequency spelled out exactly as spoken ("four times a day") fails the check (the words are compared as
   digits); written as "4 times a day" it passes. These are dev observations for the service's owner, not changes made.
3. **Commission errors are held when the quote contradicts them.** All injected wrong frequencies, negation flips,
   status changes and made-up findings were held. Limit: the injection always cites the right quote; a real model
   that quotes the wrong words would not meet this check.
4. **Review burden is high.** Each held fact produces two warnings (unsupported + uncertain), plus section-level
   "missing assessment" warnings: ~6-7 false positives per visit on perfect input.

## 3. Rule extractor and end to end (simulated extraction)

| | Dev, perfect words | Dev, Whisper words | Held-out, perfect words | Held-out, Whisper words |
|---|---|---|---|---|
| Recall / precision | 0.51 / 0.63 | 0.26 / 0.53 | 0.44 / 0.59 | 0.20 / 0.49 |
| Critical errors (visits with one) | 23 (15/20) | 23 (15/20) | 17 (9/12) | 15 (8/12) |
| Critical errors with a covering warning | 4/23 | 4/23 | 3/17 | 6/15 |
| Estimated physician seconds p50 | 58 | 67 | 58 | 72 |

Without speaker labels (dev, Whisper, chunked): speaker attribution 0/33, estimated seconds p50 110, every routine
visit over 60 s. The rule extractor is not AI; these rows only show how recognition errors propagate.

## Reproduce

See `PIPELINE.md` ("Reproduce"). Real Claude, once a key is available and the owner agrees (dev, ~20 visits; the
service's own estimate is ~$0.09 per visit on Sonnet 5.5, so a $3 cap covers one pass with margin):

    python -B -m pipeline_eval extraction --split dev --mode anthropic --allow-paid-api --max-cost-usd 3 --out out/claude_dev
    python -B -m pipeline_eval e2e --split dev --asr whisper --mode anthropic --allow-paid-api --max-cost-usd 3 --out out/claude_e2e_dev
