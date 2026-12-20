# Ambient tests

Run from `ehr/backend`: `python -m pytest tests/ambient -q` (no database, no network).

* `conversations/NN_*.json`: 34 synthetic encounters, each `{"topic", "input" (input schema 1.0), "expect"}`. Generated
  by `conversations/build.py` (edit there, then `python tests/ambient/conversations/build.py`). All names and
  details are invented.
* `test_conversations.py`: per-conversation expectations + shared safety invariants.
* `test_review_regressions.py`: one section per defect from the 2026-12-17 independent review (deterministic
  concurrency with threading.Event-controlled fakes, revisions, procedure/imaging billing, adversarial fake-provider
  grounding, production refusal, natural phrasing).
* `test_review_round3.py`: the third review (2026-12-17): procedure temporality (the three reported statements,
  other providers, almost / attempted / considered / declined / canceled / scheduled, undated completion, two events
  and dates in one sentence, mixed eyes, spoken corrections, interruptions) with positive controls, the same checks on
  the fake provider, restore safety (a draft's blocking issues, review items, findings, billing, quarantined facts and
  sections compared before and after restore; old and edited snapshots), and the nurse speaker.
* `test_review_round6.py`: the sixth review (2026-12-18): negated eyes, historical and wrong-patient corrections, contradictory imaging, conflicting prescriptions, bilateral retractions.
* `test_review_round7.py`: the seventh review (2026-12-18): conflicts among several statements, prescription reconciliation, wrong patient with numbers, persistent holds, randomized conversations.
* `test_review_round8.py`: the eighth review (2026-12-18): identity questions and hedges never release, partial prescription corrections, unrelated findings, contextual numbers and dates.
* `test_review_round9.py`: the ninth review (2026-12-18): fail-closed identity release, later actionable statements held, fragments, restore, provider path.
* `test_review_round10.py` (+ helpers in `identity_util.py`): the tenth review (2026-12-18): spoken words never release a wrong-patient hold; the explicit physician action `resolve_identity` does.
* `test_review_round5.py`: the fifth review (2026-12-18): wrong-eye corrections, repeated events, retractions, segmentation equivalence (rules + fake provider).
* `test_review_round4.py`: the fourth review (2026-12-18): billing eligibility for procedures, imaging and diagnoses
  (historical / outside / hearsay / counterfactual / other provider / later cancellation / comparison with an old study),
  speaker versus performer, provider-output validation, with positive controls.
* `test_review_round11.py`: identity holds kept apart from the transcript (revisions, deletions, regeneration, restore), identity version, in-flight drafts, simultaneous physician actions.
* `test_review_round12.py`: identity warnings spoken in fragments (arrival-time registration, out of order, restore, races), sorted index, stored draft, flood cap, patient attribution.
* `test_stream.py`, `test_consent.py`, `test_privacy_safety.py`, `test_provider_path.py`, `test_interfaces.py`.

These tests exercise the simulated (rule-based) extractor and the shared pipeline. They do not measure the accuracy
of a real AI model.
