"""Adapter contract. An adapter turns one conversation into one canonical prediction (docs/ADAPTERS.md).

Adapters are read-only: they never write to the application, its database or the reference answers, and they never
see a reference answer. `capabilities` says which reference categories the provider's output format can express at all,
so the report can separate 'cannot represent this' from 'could, but got it wrong'."""
import time

ALL_CATEGORIES = ["exam", "measurement", "symptom", "history", "diagnosis", "medication", "order", "procedure_today",
                  "test_today", "declined", "follow_up"]
ALL_ACTIONS = ["start", "continue", "stop", "change", "hold", "taper"]


class Adapter:
    name = "base"
    capabilities = {"categories": ALL_CATEGORIES, "medication_actions": ALL_ACTIONS,
                    "reports": {"speaker": True, "status": True, "certainty": True, "segments": True}}
    paid = False   # True = each call may cost money; refused unless explicitly allowed

    def describe(self) -> dict:
        return {"name": self.name, "capabilities": self.capabilities, "paid": self.paid}

    def predict_many(self, convs: list[dict]) -> list[dict]:
        out = []
        for c in convs:
            t0 = time.perf_counter()
            p = self.predict(c)
            p.setdefault("latency_ms", round((time.perf_counter() - t0) * 1000, 3))
            out.append(p)
        return out

    def predict(self, conv: dict) -> dict:
        raise NotImplementedError

    def close(self):
        pass

    def preflight(self, rows: list) -> dict:
        """Checks of this adapter's own dependencies, run after the data checks and BEFORE any prediction. A problem
        refuses the run; comparable=False lets it run but marks it not comparable (e.g. an explicitly allowed drift)."""
        return {"problems": [], "dependencies": {}, "comparable": True, "notes": []}


def final_segments(conv: dict) -> list[dict]:
    """Interim speech-recognition hypotheses (final = false) are never used: a later final segment replaces them."""
    return [s for s in conv["segments"] if s["final"]]


class OracleAdapter(Adapter):
    """Turns a REFERENCE answer into a perfect prediction. Used only by the self-test that proves references and scorer
    agree (a perfect answer must score 100% with no errors and no false warnings). Never a provider."""
    name = "oracle (self-test only)"

    def __init__(self, refs: dict):
        self.refs = refs

    def predict(self, conv):
        r = self.refs[conv["encounter_id"]]
        facts = []
        for f in r["facts"]:
            facts.append({"category": f["category"], "key": f["key"], "eye": f["eye"],
                          "value": " ".join(g[0].rstrip("*") for g in (f["terms"] or [])) or f["value"],
                          "negated": f["negated"], "status": f["status"], "certainty": f["certainty"], "speaker": f["speaker"],
                          "segment_ids": [s["segment"] for s in f["support"]], "attributes": dict(f["attributes"])})
        warns = [{"kind": w["kind"], "target": w["target"], "message": w["why"]} for w in r["expected_warnings"]]
        return {"schema_version": "1.0", "encounter_id": conv["encounter_id"], "facts": facts, "warnings": warns}
