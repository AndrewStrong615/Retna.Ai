"""Timing and provider-cost estimates on the synthetic conversations. No network call is ever made here.

bench(): wall-clock of the SIMULATED pipeline (rule extractor + reconcile + the existing scribe.review/check).
cost():  token and dollar ESTIMATE for the real provider path, computed from the conversations' text with a
         4-characters-per-token approximation (use the API's count_tokens for exact numbers). Output tokens are
         estimated from the facts the simulated extractor found (each ~60 tokens of JSON) plus a fixed overhead,
         so they are a rough proxy until a real run measures them.
"""
import json
import pathlib
import statistics
import time

from . import claude
from .contracts import TranscriptInput
from .session import AmbientSession

CONV = pathlib.Path(__file__).parents[2] / "tests" / "ambient" / "conversations"
PRICES = {"claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00), "claude-haiku-5-5": (0.10, 0.50)}
TOKENS_PER_FACT = 60
OUTPUT_OVERHEAD = 40


def _inputs():
    return [TranscriptInput(**json.loads(p.read_text())["input"]) for p in sorted(CONV.glob("*.json"))]


def _pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 3)


def _session(inp):
    s = AmbientSession(inp.encounter_id, None, inp.context)
    s.give_consent("patient", "verbal")
    return s


def bench(repeat: int = 20) -> dict:
    inputs = _inputs()
    one_shot, live_inc, live_full, segs = [], [], [], 0
    for _ in range(repeat):
        for inp in inputs:
            t = time.perf_counter(); s = _session(inp); s.ingest(inp.segments); s.draft()
            one_shot.append((time.perf_counter() - t) * 1000)
    for inp in inputs:                       # live: a draft after every segment
        s = _session(inp)
        for i, sg in enumerate(inp.segments):
            s.ingest([sg])
            t = time.perf_counter(); s.draft(); live_inc.append((time.perf_counter() - t) * 1000)
            f = _session(inp); f.ingest(inp.segments[:i + 1])          # same moment, no cache: full reprocessing
            t = time.perf_counter(); f.draft(); live_full.append((time.perf_counter() - t) * 1000)
            segs += 1
    return {"extractor": "simulated (rules); timings exclude any provider latency",
            "conversations": len(inputs), "segments": sum(len(i.segments) for i in inputs),
            "one_shot_ms": {"p50": _pct(one_shot, .5), "p95": _pct(one_shot, .95), "max": round(max(one_shot), 3)},
            "live_draft_after_each_segment_ms": {"incremental_p50": _pct(live_inc, .5), "incremental_p95": _pct(live_inc, .95),
                                                 "full_reprocess_p50": _pct(live_full, .5), "full_reprocess_p95": _pct(live_full, .95)},
            "drafts_measured": segs}


def _tok(chars: int) -> int:
    return -(-chars // 4)


def cost(model: str | None = None) -> dict:
    model = model or claude.MODEL
    pin, pout = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    schema_chars = len(json.dumps(claude.PBatch.model_json_schema()))
    fixed = _tok(len(claude.PROMPT) + schema_chars) + 20
    rows = []
    for inp in _inputs():
        s = _session(inp); s.ingest(inp.segments); d = s.draft()
        from .transcript import utterances
        utts = utterances(s.store.usable()[0])
        lines = [_tok(len(f"u{u.index} [{u.speaker}]: {u.text}") + 1) for u in utts]
        out_total = OUTPUT_OVERHEAD + TOKENS_PER_FACT * len(d.facts)
        # A: one call at the end of the visit (batches of BATCH)
        calls_a = max(1, -(-len(utts) // claude.BATCH))
        in_a = calls_a * fixed + sum(lines) + (calls_a - 1) * claude.CONTEXT * (sum(lines) // max(1, len(lines)))
        # B: live, incremental: one call per new utterance, with CONTEXT previous utterances
        in_b = sum(fixed + l + sum(lines[max(0, i - claude.CONTEXT):i]) for i, l in enumerate(lines))
        out_b = len(utts) * OUTPUT_OVERHEAD + TOKENS_PER_FACT * len(d.facts)
        # C: live, naive: the whole conversation re-sent after every utterance
        in_c = sum(fixed + sum(lines[:i + 1]) for i in range(len(lines)))
        out_c = sum(OUTPUT_OVERHEAD + TOKENS_PER_FACT * len(d.facts) * (i + 1) // len(lines) for i in range(len(lines)))
        rows.append((len(utts), in_a, out_total, in_b, out_b, in_c, out_c))
    n = len(rows)

    def usd(i, o):
        return round((i * pin + o * pout) / 1e6, 5)
    avg = lambda k: sum(r[k] for r in rows) / n
    return {"model": model, "price_per_mtok_in_out": [pin, pout], "method": "4 chars/token; output = 40 + 60 per fact; no prompt caching",
            "fixed_prompt_tokens_per_call": fixed, "conversations": n, "avg_utterances": round(avg(0), 1),
            "end_of_visit_one_shot": {"input_tokens": round(avg(1)), "output_tokens": round(avg(2)), "usd_per_visit": usd(avg(1), avg(2))},
            "live_incremental": {"input_tokens": round(avg(3)), "output_tokens": round(avg(4)), "usd_per_visit": usd(avg(3), avg(4))},
            "live_full_reprocess": {"input_tokens": round(avg(5)), "output_tokens": round(avg(6)), "usd_per_visit": usd(avg(5), avg(6))},
            "note": "synthetic visits are short (see avg_utterances); a real 10-minute visit has ~100-200 utterances. "
                    "Scale: per-utterance live cost grows linearly with incremental processing, quadratically with full reprocessing."}
