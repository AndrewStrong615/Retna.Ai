"""Offline evaluation suite for the Aetheris ophthalmology scribe (synthetic data only; not clinical validation)."""
import os as _os
# 1.0.0 = the frozen baseline's semantics (an alert counts when an app item of a relevant kind is on the SAME field; the
# medication/order/procedure/follow-up "unsupported_*" and medication_instruction_error classes can never be alerted).
# 1.1.0 = adds item-level correspondence for those list fields (docs/SCORING_1_1.md). Select with SCRIBE_EVAL_SCORING.
# The DEFAULT stays 1.0.0 because baseline/ is frozen under it and `compare` refuses to mix versions; the reviewed
# re-baseline (proposed/pr75/README.md) flips this default to 1.1.0 in the same change as `freeze --update-baseline`.
SCORING_CHOICES = ("1.0.0", "1.1.0")
_sv = _os.environ.get("SCRIBE_EVAL_SCORING", "1.0.0")
if _sv not in SCORING_CHOICES:
    raise SystemExit(f"SCRIBE_EVAL_SCORING must be one of {SCORING_CHOICES}, got {_sv!r}")
SCORING_VERSION = "scribe-eval-scoring " + _sv
LEGACY_SCORING = _sv == "1.0.0"
DATASET_VERSION = "scribe-eval-ds 1.0.0"
CASE_SCHEMA_VERSION = "scribe-eval-case-1"
PRED_SCHEMA_VERSION = "scribe-eval-pred-1"
RUN_SCHEMA_VERSION = "scribe-eval-run-1"
# The base the references and adapter were written against (default branch tip when the work started).
BASE_SHA = "8b2a1f2f46d79ce1fde587be31eed40891d3741f"
