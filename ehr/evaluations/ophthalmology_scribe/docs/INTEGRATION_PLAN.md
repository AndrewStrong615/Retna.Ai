# Integration plan (not done in this PR)

1. **CI**: run `pytest tests` and `compare baseline/reference_run.json` in a path-filtered job; exit 4 blocks.
   Needs an approved workflow change (outside this PR).
2. **Reviewed references**: have an ophthalmologist adjudicate the 136 references, mark ambiguous ones (see FINDINGS,
   reference ambiguity), then bump `DATASET_VERSION`.
3. **Synthetic audio**: record or synthesise reviewed dictations of the same cases (accents, noise, speed), score with
   `transcripts`, then feed Whisper output into the scribe. No real recordings.
4. **Real model evaluation**: an approved, offline-credentialed runner producing the prediction schema, scored by
   `replay`; separate budget, BAA-covered provider, results labelled by model id and prompt version. Not built here.
5. **Fix and re-baseline**: when app defects in FINDINGS are fixed, regenerate with `freeze --update-baseline` in the
   fixing PR so the diff shows the improvement.
