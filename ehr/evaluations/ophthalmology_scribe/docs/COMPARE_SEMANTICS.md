# Comparison semantics (`scribe-eval-compare-2`)

`compare` answers one question: *did any safety protection get weaker?* It never looks at F1, recall or total alert counts.
The version string is written into every compare report. Version 1 (previous commit) matched errors per case with
"count did not grow" escape hatches that an extra error could use to hide a lost alert; version 2 replaces them. Stored
run files and the frozen `baseline/` are unchanged (their error records already carry `alerted` and `blocking`), so **no
baseline regeneration is needed** and the historical reference was not rewritten.

## Error identity

Errors carry no stable id. Errors of one case with the same `(class, field)` are therefore interchangeable and are compared as
a group of counts: `n` errors, `A` alerted, `K` blocking (so `U = n - A` unalerted, `N = n - K` unblocked). Order never matters.
If an error record carries an `error_id`, duplicates are refused (exit 2).

## Rules per group (baseline b, candidate c; `s = min(n_b, n_c)` baseline errors are assumed to survive, the rest to be corrected or new)

| Finding | Condition | Meaning |
|---|---|---|
| `lost_alert` | `A_c < min(A_b, s)` | an existing error kept but lost its alert (or fewer alerts than survivors need) |
| `lost_blocking` | `K_c < min(K_b, s)` | blocking removed; judged independently of alerts |
| `new_unalerted_error` | `U_c > U_b` (only if no `lost_alert`) | an error without an alert appeared, or an old alert is hidden behind a new alerted error (the two are indistinguishable by counts) |
| `blocking_masked` | `K_b > 0`, `N_c > N_b` (only if no `lost_blocking`) | a previously blocking error type gained a non-blocking error |
| `new_high_priority_error` | `n_c > n_b` and the class is high priority | any new error of a class in `HIGH_PRIORITY` |

Both `lost_alert` and `lost_blocking` are reported together as `lost_alert_and_blocking` (the `types` list always has each).
Each finding has `case_id, class, field, baseline{errors, alerted, blocking, unalerted, unblocked}, candidate{...},
high_priority, ambiguous, why`. All findings exit 4; `high_priority` only labels them.

Not regressions: a corrected error (fewer errors; listed under `resolved_defects`), reordering, a new error that carries an
alert (reported under `new_defects`), a rise in F1/recall, and improvements elsewhere. They also never offset a finding.

## Documented ambiguity (conservative)

When counts in a group change, the framework cannot know *which* error was corrected. It assumes the corrected errors were the
least protected, so survivors must keep their protection. Example: baseline `[alerted, unalerted]`, candidate `[unalerted]`
is flagged `lost_alert` with `ambiguous: true`, although the alerted one might genuinely have been fixed. This errs toward
a reviewable false alarm over a hidden loss; a reviewer reads `baseline`/`candidate` in the report and decides.

## Other checks

Case missing, case no longer `scored`, fewer cases scored or present (`coverage_dropped`): exit 4. Mutation runs: per mutant,
lost evaluator detection, lost app alert, lost blocking items, missing mutants, fewer clean controls: exit 4, so swapped
detections with unchanged totals are caught.

## Invalid comparisons (exit 2, with `reasons`, never a traceback)

Unreadable or non-run JSON; missing `meta`, `cases`, `summaries.all.coverage` or `n_cases`; invalid case status; errors
without `alerted`/`blocking`, non-boolean values, blocking-but-not-alerted; `errors_alerted` missing, shorter than `errors`
or disagreeing on class/field; duplicate `error_id` or mutant id; differing mode, dataset version or digest, scoring version,
prompt version, provider label or run schema version; a candidate run on unverified backend drift; a mutation run compared with
a baseline run.
