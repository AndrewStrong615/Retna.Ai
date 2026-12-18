"""Adapter for the EXISTING configured AI provider (ehr/backend/app/scribe.py with SCRIBE_PROVIDER=anthropic).

Every call is a paid API request, so this adapter REFUSES to run unless the person running the benchmark passes
--allow-paid-api AND sets ANTHROPIC_API_KEY in their own shell. It was never run while building this benchmark.
The same verified backend export and the same flattening as the mock adapter are used, so the two are comparable;
only SCRIBE_PROVIDER differs. The safer route for most uses: capture the app's own /process outputs during an authorized
session and score them offline with `--adapter scribe-replay FILE` (adapters/replay.py)."""
import os

from .mock_scribe import MockScribeAdapter


class PaidCallsNotAllowed(RuntimeError):
    pass


class ConfiguredAIAdapter(MockScribeAdapter):
    paid = True

    def __init__(self, flatten_mode="labeled", allow_drift=False, allow_paid=False, model=None):
        if not allow_paid:
            raise PaidCallsNotAllowed("the configured AI provider makes paid API calls: pass --allow-paid-api to run it")
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise PaidCallsNotAllowed("ANTHROPIC_API_KEY is not set in this shell")
        super().__init__(flatten_mode, allow_drift)
        self.extra_env = {"SCRIBE_PROVIDER": "anthropic", "AMBIENT_EVAL_PAID": "1", "ANTHROPIC_API_KEY": key}
        if model:
            self.extra_env["SCRIBE_MODEL"] = model
        self.name = f"configured AI provider (anthropic, {model or 'backend default model'}), flatten={flatten_mode}"
