# Metrics

- **Matching**: whole tokens, lower-cased; negation scope = up to 3 tokens before the phrase inside the same clause
  (a negator inside the phrase counts). A candidate fact is a TP when it matches an expected fact in the same field
  with the same polarity.
- **Counting**: wrong value = 1 FP + 1 FN; omission = 1 FN; extra assertion = 1 FP. Hedged/optional expected facts
  may be left empty (safe abstention, excluded from recall, counted separately).
- **Precision / recall / F1** = tp/(tp+fp), tp/(tp+fn), harmonic mean; zero denominator prints `N/A`, never 0 or 100.
  "micro" pools facts; "macro" averages the 10 categories (each category equal weight).
- **Error classes** (safety table): wrong_eye, bilateral_overexpansion, missing_side, unsupported_side, wrong_anatomy,
  incorrect_negation, lost_uncertainty, superseded_value_kept, wrong_time_context, definite_on_unresolved,
  invented_normal, unsupported_{procedure,diagnostic,follow_up,...}, forbidden_claim, wrong_value, omission.
  "Alerted" = the real `scribe.review()` produced an item of a relevant kind on the same field; "blocking" = that kind is in
  `BLOCKING`.
- **Evidence**: present, verbatim in the text, and semantically supporting (overlap with the authored span plus side
  consistency).
- **Review layer**: per kind, expected vs detected, items matched, items justified by an evaluator-found error, false
  positives. Technician IOP conflicts are reported separately with unmatched contradiction alerts.
- **Mutations**: built only from clean controls (control must score zero errors). "Evaluator detected" = scorer sees the
  injected defect; "app alerted" = `review()` flagged it.
- **Final review**: `signing.review_final` simulation, five scenarios, 3 cases each.
- **WER**: Levenshtein over whole words; critical-token changes (laterality, negation, hedge, number, unit, severity) and
  lost final clause are reported next to WER. Corpus WER = total edits / total reference words.
- **Timing**: mock parse and review calls inside the worker, p50/p95. Not model or speech latency.
- **Coverage**: every dataset case is always in the denominator. A failed or missing case counts its facts as omissions,
  is listed under `failures`, and makes the command exit 3. `facts_micro_valid_only` is reported next to it, never instead.
- **Compare**: decisions use per-error alert and blocking flags, case status and coverage, never aggregate metrics.
