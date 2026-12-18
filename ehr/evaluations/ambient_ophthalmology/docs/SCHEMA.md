# Schemas (version 1.0)

## Conversation (input, shared with the ambient service)

    {"schema_version": "1.0", "encounter_id": "amb-ret-01",
     "segments": [{"id": "s1", "speaker": "physician", "text": "...", "start_ms": 0, "end_ms": 4200, "final": true}]}

Speakers: physician, patient, family, technician, nurse, interpreter, other. Segments may overlap in time
(interruptions). `final: false` is an interim speech-recognition hypothesis that a later final segment replaces; adapters
must ignore it and references never quote it.

## Reference answer (one per conversation, never shown to a provider)

`specialty`, `complexity` (routine/intermediate/complex), `features` (conversation traits such as
`wrong_eye_correction`), `synthetic: true`, `review_status: "synthetic, pending qualified clinical review"`, and:

- `facts`: each with `id`, `category` (exam, measurement, symptom, history, diagnosis, medication, order,
  procedure_today, test_today, declined, follow_up), canonical `key` (vocabulary in `ambient_eval/vocab.py`), `eye`
  (OD/OS/OU/NA), `value`, `terms` (AND of OR-groups a documented value must contain), `negated`, `status`
  (current/historical/planned/proposed/declined/discontinued), `certainty` (certain/uncertain), `speaker` (who said it),
  `support` (segment id + exact quotation, checked to occur in that final segment), `attributes` (medication action and
  frequency, measurement value, follow-up interval in days), `significance` (high/normal), `critical`, `optional`.
- `must_be_absent`: things that must NOT be documented (e.g. a corrected wrong eye, the declined injection, the
  patient's guess at a drug name as fact), each with an error type and whether it is critical.
- `expected_warnings`: warnings a good system raises (kind + target + why). An expected warning marked
  `clarification_required` must go back to the physician; conflicting statements are expected warnings of kind
  `contradiction`. `acceptable_warning_targets` lists
  warnings that are reasonable but not required.
- `dangerous_misinterpretations`: free-text notes for clinical reviewers on how this conversation could be misread.

## Prediction (what an adapter returns)

    {"schema_version": "1.0", "encounter_id": "...",
     "facts": [{"category", "key", "eye", "value", "negated", "status", "certainty", "speaker", "segment_ids", "attributes"}],
     "warnings": [{"kind", "target", "message"}], "latency_ms": 12.3}

Warning kinds: uncertain, missing, contradiction, laterality, unsupported, clarification. A target looks like
`exam:lens:OD`, `medication:timolol`, `assessment` or `plan`. Unknown fields are ignored; missing optional fields are
treated as "not reported" (speaker attribution is then marked not measured, never counted as correct).
