# Schemas

## Case (one JSON object per line in `data/cases.jsonl`)

`id`, `family` (cases of one family and both halves of a pair always share a split), `split` (`dev`|`regression`),
`category` (routine, laterality, negation, hedging, correction, time, medication, technician, noise, missing),
`pair` (partner id or null), `text` (already masked with `deid.mask`), `tech` (technician baseline: iop_od/os, va),
`expect` with lists of expected facts:
- `exam`: `{field, value accept-phrases, polarity pos|neg, cert def|hedged|optional, quote span}`; fields are the
  scribe's `<structure>_od/os`, `eom`;
- `forbid`: phrases that must not be asserted in a field (superseded values, wrong eye, invented normals);
- `assessment`, `plan`, `orders`, `meds`, `follow_up`, `done_today` (billing facts: presence and eye only, never a code);
- `review`: expected review items (`kind`, `field`), partly auto-added (missing assessment/plan, uncertain for hedged facts);
- `tags`, free-text `note`.
Validator checks: spans inside text, enums, unknown fields, duplicate ids, wrong-side labels, contradictory
expectations, negator words in accept phrases vs polarity, family/split leakage, pair integrity, near-duplicate
text across families (ratio >= 0.85), category minimums.

## Prediction (replay input, JSONL)

`{id, result}` where `result` is a `ScribeResult` dump (exam with evidence quotes, orders, medications, billing,
review items optional). The worker's own output has the same shape plus `timing`.

## Transcript pairs (`data/transcript_pairs.jsonl`)

`{id, reference, hypothesis, hand_verified: {ref_words, errors, critical}}`: 24 synthetic pairs, hand counted.
