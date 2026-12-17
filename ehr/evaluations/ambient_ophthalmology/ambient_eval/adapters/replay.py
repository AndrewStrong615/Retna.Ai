"""Offline adapters that read outputs produced elsewhere (no provider is called here).

- PredictionReplayAdapter: canonical predictions (docs/SCHEMA.md), one JSON object per line, keyed by encounter_id.
  Use it for any provider, including a future ambient service run on another machine.
- ScribeReplayAdapter: lines of {"encounter_id", "candidate": <ScribeResult dict>, "review": [<ReviewItem dict>],
  "latency_ms"?} captured from the application's own /process route (e.g. an authorized configured-AI session)."""
import json

from . import scribe_result
from .base import ALL_ACTIONS, ALL_CATEGORIES, Adapter, final_segments


def _lines(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


class PredictionReplayAdapter(Adapter):
    def __init__(self, path, capabilities=None):
        self.name = f"replay of canonical predictions ({path})"
        self.by_id = {p["encounter_id"]: p for p in _lines(path)}
        if capabilities:
            self.capabilities = capabilities
        else:
            self.capabilities = {"categories": ALL_CATEGORIES, "medication_actions": ALL_ACTIONS,
                                 "reports": {"speaker": True, "status": True, "certainty": True, "segments": True}}

    def predict(self, conv):
        p = self.by_id.get(conv["encounter_id"])
        if p is None:
            return {"schema_version": "1.0", "encounter_id": conv["encounter_id"], "facts": [], "warnings": [],
                    "error": "no prediction in the replay file"}
        return p


class ScribeReplayAdapter(Adapter):
    capabilities = scribe_result.CAPABILITIES

    def __init__(self, path, label="captured ScribeResult outputs"):
        self.name = f"replay of {label} ({path})"
        self.by_id = {r["encounter_id"]: r for r in _lines(path)}

    def predict(self, conv):
        r = self.by_id.get(conv["encounter_id"])
        if r is None:
            return {"schema_version": "1.0", "encounter_id": conv["encounter_id"], "facts": [], "warnings": [],
                    "error": "no captured output in the replay file"}
        p = scribe_result.convert(conv["encounter_id"], r["candidate"], r.get("review", []), final_segments(conv))
        if r.get("latency_ms") is not None:
            p["latency_ms"] = r["latency_ms"]
        return p
