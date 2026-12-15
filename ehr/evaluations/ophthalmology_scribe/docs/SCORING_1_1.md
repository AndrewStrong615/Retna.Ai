# Scoring 1.1.0: item-level credit for list lines (proposed with PR 75)

`SCRIBE_EVAL_SCORING=1.0.0` (the default until the reviewed re-baseline) is the frozen scorer, byte for byte. `1.1.0` changes
ONE thing: how an app review item is credited for an injected error about one LINE of the medication, order, procedure or
diagnostic list.

## Why

In 1.0.0 an error about `medications` was alerted when any app item on the exact field `medications` had a kind in `RELEVANT`.
Two consequences:
1. `medication_instruction_error`, `unsupported_order`, `unsupported_medication`, `unsupported_procedure`,
   `unsupported_diagnostic`, `unsupported_follow_up` map to an empty set, so they could never be alerted. The 3 "medication
   directions" mutants were uncatchable by construction, whatever the app said.
2. A wrong-eye error on drug A was credited by any laterality warning on the list, even one about drug B.
PR 75 names list items per line (`medications[timolol#1]`) so repeated lines are distinguishable. The exact-field rule cannot
see them (this is why a 1.0.0 run of the PR 75 backend shows `medication_wrong_eye` 0/3 even though it warns).

## The rule (scoring.corresponds)

A list-line error carries `subject` = the line as filed (name or title, eye, directions). An app item credits it only if ALL hold:
1. it is on the same list and names the same line (`<list>[<first four words of the line>#n]`);
2. its `code` (the discrepancy it reports) is one that describes this class (`scoring.LIST_CODES`: eye errors need an eye code,
   instruction errors a directions/strength/route/stop code, unsupported lines `not_in_dictation`/`already_done`/`not_done_today`...);
3. eye errors: its message names the FILED eye ("filed as OS" / "filed without an eye"), not the dictated one;
4. directions errors reported as `directions_mismatch`: its message quotes the filed directions;
5. its kind is not the informational `missing`.
For list errors with a subject the old same-field rule is NOT used, so a generic `medications` item credits nothing.
`unsupported_follow_up` (one value, no lines) is credited by an `unsupported`/`contradiction` item on `follow_up`.
Every other class and every non-list field: unchanged.

## Negative controls (tests/test_scorer_lists.py)

Another drug, another discrepancy code, the dictated eye named instead of the filed one, another list, a generic list item
without code, an unrelated finding warning, an informational item: none earns credit. One item credits one error only.

## Reporting

Each run records `scoring_version`. `compare` refuses to mix versions (exit 2), so the frozen baseline is compared with candidates
scored under 1.0.0 (historical semantics) and the re-baseline scores both. Results for PR 75 (mock parser, synthetic):

| | frozen base app, 1.0.0 | PR 75 app, 1.0.0 | PR 75 app, 1.1.0 |
|---|---|---|---|
| injected defects the app flagged | 23/48 | 39/48 | 48/48 |

The 1.0.0 to 1.1.0 step (39 to 48) is evaluation credit, not app behaviour: the same warnings, now creditable. The 23 to 39
step is app behaviour (identical scorer). Of the 9 newly creditable mutants (3 medication directions, 3 medication wrong eye,
3 history statement turned into an order) each is matched by an item on that very line with the matching code.
