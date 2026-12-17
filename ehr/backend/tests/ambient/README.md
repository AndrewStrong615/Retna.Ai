# Ambient tests

Run from `ehr/backend`: `python -m pytest tests/ambient -q` (no database, no network).

* `conversations/NN_*.json`: 34 synthetic encounters, each `{"topic", "input" (input schema 1.0), "expect"}`. Generated
  by `conversations/build.py` (edit there, then `python tests/ambient/conversations/build.py`). All names and
  details are invented.
* `test_conversations.py`: per-conversation expectations + shared safety invariants.
* `test_review_regressions.py`: one section per defect from the 2026-12-17 independent review (deterministic
  concurrency with threading.Event-controlled fakes, revisions, procedure/imaging billing, adversarial fake-provider
  grounding, production refusal, natural phrasing).
* `test_stream.py`, `test_consent.py`, `test_privacy_safety.py`, `test_provider_path.py`, `test_interfaces.py`.

These tests exercise the simulated (rule-based) extractor and the shared pipeline. They do not measure the accuracy
of a real AI model.
