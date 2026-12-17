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


def _coverage(lines, rows, label):
    ids = [x.get("encounter_id") for x in lines]
    want = {c["encounter_id"] for c, _ in rows}
    problems = []
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        problems.append(f"{label}: {len(dup)} encounter id(s) appear more than once")
    missing, extra = want - set(ids), set(ids) - want
    if missing:
        problems.append(f"{label}: {len(missing)} case(s) of this split have no output")
    if extra:
        problems.append(f"{label}: {len(extra)} output(s) for cases not in this split")
    return problems


class PredictionReplayAdapter(Adapter):
    def __init__(self, path, capabilities=None):
        self.name = f"replay of canonical predictions ({path})"
        self.lines = _lines(path)
        self.by_id = {p.get("encounter_id"): p for p in self.lines}
        if capabilities:
            self.capabilities = capabilities
        else:
            self.capabilities = {"categories": ALL_CATEGORIES, "medication_actions": ALL_ACTIONS,
                                 "reports": {"speaker": True, "status": True, "certainty": True, "segments": True}}

    def preflight(self, rows):
        return {"problems": _coverage(self.lines, rows, "replay file"), "notes": [], "comparable": True, "dependencies": {}}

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
        self.lines = _lines(path)
        self.by_id = {r.get("encounter_id"): r for r in self.lines}

    def preflight(self, rows):
        return {"problems": _coverage(self.lines, rows, "replay file"), "notes": [], "comparable": True, "dependencies": {}}

    def predict(self, conv):
        r = self.by_id.get(conv["encounter_id"])
        if r is None:
            return {"schema_version": "1.0", "encounter_id": conv["encounter_id"], "facts": [], "warnings": [],
                    "error": "no captured output in the replay file"}
        p = scribe_result.convert(conv["encounter_id"], r["candidate"], r.get("review", []), final_segments(conv))
        if r.get("latency_ms") is not None:
            p["latency_ms"] = r["latency_ms"]
        return p
