"""Runs the PRODUCTION ambient service (ehr/backend/app/ambient) on pipeline conversations. Started by
pipeline_eval/extract.py as `python -I -B worker.py` with an environment allowlist; the only place backend code runs in
the pipeline suite. It imports the service read-only and never writes to it.

Modes (stdin JSON {"backend_dir", "mode", "cases": [...], ...}):
- simulated: the service's default rule extractor (labelled simulated, not AI). Network disabled.
- inject:    the service's REAL Claude code path (ClaudeExtractor -> quote check -> grounding -> reconciliation ->
             review) with a FAKE client that returns facts written by the evaluation from the reference answer, with
             known errors injected (pipeline_eval/inject.py). No model, no network, no cost. This measures the review
             stage on its own: which injected discrepancies it catches and how many warnings it raises on clean input.
- anthropic: the service's real Claude path with a real client wrapped in a hard cost cap. Only when the parent passed
             every paid-call check (--allow-paid-api, --max-cost-usd, ANTHROPIC_API_KEY, synthetic suite data).

Output: one JSON line per case as it finishes (so a stopped run keeps what it paid for), then a summary line."""
import json
import os
import sys
import time
import types


def _lock_down(block_sdk=True):
    import socket

    def refuse(*a, **k):
        raise OSError("network disabled in the offline pipeline evaluation")
    socket.socket.connect = refuse          # type: ignore
    socket.socket.connect_ex = refuse       # type: ignore
    socket.create_connection = refuse       # type: ignore
    socket.getaddrinfo = refuse             # type: ignore
    if block_sdk:   # inject mode keeps the SDK importable (ClaudeExtractor imports it for its error types); sockets stay refused
        for name in ("anthropic", "httpx", "requests", "urllib3"):
            sys.modules[name] = None


class BudgetExhausted(Exception):
    pass


class Ledger:
    """Hard cost cap. Before every request the WORST-CASE cost (estimated input at 1 token per 3 characters, plus
    max_tokens of output, at the most expensive price of the model and its fallback) is reserved; the request is refused
    if spent + reservation would pass the cap. After the reply the actual usage is charged."""

    def __init__(self, cap, prices, model):
        self.cap, self.prices, self.model = float(cap), prices, model
        self.spent, self.calls = 0.0, []
        fam = [p for m, p in prices.items() if m == model or (model.startswith("claude-sonnet") and m.startswith("claude-sonnet"))]
        self.worst = {"input": max(p["input"] for p in fam), "output": max(p["output"] for p in fam)}

    def price_of(self, model):
        return self.prices.get(model) or self.worst | {"cache_read": self.worst["input"], "cache_write": self.worst["input"] * 1.25}

    def reserve(self, kw):
        chars = len(str(kw.get("system", ""))) + sum(len(str(m.get("content", ""))) for m in kw.get("messages", []))
        worst = (chars / 3) * self.worst["input"] / 1e6 + kw.get("max_tokens", 16000) * self.worst["output"] / 1e6
        if self.spent + worst > self.cap:
            raise BudgetExhausted(f"cost cap ${self.cap:.2f} reached (spent ${self.spent:.4f}, next call may cost up to ${worst:.4f})")
        return worst

    def charge(self, resp, latency_ms):
        u = getattr(resp, "usage", None)
        g = lambda k: int(getattr(u, k, 0) or 0)  # noqa: E731
        model = getattr(resp, "model", None) or self.model
        p = self.price_of(model)
        rec = {"ok": True, "model": model, "latency_ms": latency_ms, "input_tokens": g("input_tokens"),
               "output_tokens": g("output_tokens"), "cache_read_input_tokens": g("cache_read_input_tokens"),
               "cache_creation_input_tokens": g("cache_creation_input_tokens"), "stop_reason": getattr(resp, "stop_reason", None)}
        rec["cost_usd"] = round((rec["input_tokens"] * p["input"] + rec["output_tokens"] * p["output"] +
                                 rec["cache_read_input_tokens"] * p.get("cache_read", p["input"]) +
                                 rec["cache_creation_input_tokens"] * p.get("cache_write", p["input"] * 1.25)) / 1e6, 6)
        self.spent += rec["cost_usd"]
        self.calls.append(rec)


class _Msgs:
    def __init__(self, inner, ledger):
        self.inner, self.ledger = inner, ledger

    def parse(self, **kw):
        self.ledger.reserve(kw)
        t0 = time.perf_counter()
        try:
            r = self.inner.parse(**kw)
        except Exception as exc:
            self.ledger.calls.append({"ok": False, "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                                      "error": type(exc).__name__, "cost_usd": 0.0})
            raise
        self.ledger.charge(r, round((time.perf_counter() - t0) * 1000, 1))
        return r


class BudgetedClient:
    """Wraps anthropic.Anthropic so that ClaudeExtractor's `client().beta.messages.parse(...)` goes through the Ledger."""

    def __init__(self, real, ledger):
        self.beta = types.SimpleNamespace(messages=_Msgs(real.beta.messages, ledger))


class FakeClient:
    """Answers ClaudeExtractor's requests with facts planned by the evaluation (inject mode). Each planned fact carries
    the exact quote it cites; it is returned for the first TARGET utterance whose words contain that quote."""

    def __init__(self, planned, PBatch, PFact, ledger):
        self.planned, self.PBatch, self.PFact, self.ledger = list(planned), PBatch, PFact, ledger
        self.used = set()
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(parse=self.parse))

    def parse(self, **kw):
        t0 = time.perf_counter()
        text = kw["messages"][0]["content"]
        target = text.split("\nTARGET:\n", 1)[1] if "\nTARGET:\n" in text else ""
        facts = []
        for line in target.splitlines():
            if not line.startswith("u") or "]: " not in line:
                continue
            ref = line.split(" ", 1)[0]
            words = line.split("]: ", 1)[1] if "]: " in line else line.split(": ", 1)[1]
            low = words.lower()
            for i, p in enumerate(self.planned):
                if i in self.used or p["quote"].lower() not in low:
                    continue
                self.used.add(i)
                facts.append(self.PFact(ref=ref, **{k: v for k, v in p.items() if k in self.PFact.model_fields and k != "ref"}))
        resp = types.SimpleNamespace(parsed_output=self.PBatch(facts=facts, signals=[]), stop_reason="end_turn",
                                     model="fake (evaluation injection, no model)",
                                     usage=types.SimpleNamespace(input_tokens=0, output_tokens=0))
        self.ledger.calls.append({"ok": True, "model": resp.model, "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
                                  "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
        return resp


def main():
    req = json.loads(sys.stdin.read())
    mode = req["mode"]
    paid = mode == "anthropic" and os.environ.get("PIPELINE_EVAL_PAID") == "1" and \
        os.environ.get("AMBIENT_ALLOW_PAID_CALLS") == "1" and os.environ.get("ANTHROPIC_API_KEY")
    if mode == "anthropic" and not paid:
        print(json.dumps({"summary": {"ok": False, "error": "paid mode not authorized by the parent process"}}))
        return
    if not paid:
        _lock_down(block_sdk=(mode == "simulated"))
    sys.path.insert(0, req["backend_dir"])
    from app.ambient.contracts import TranscriptInput
    from app.ambient.session import process
    from app.ambient import claude as amb_claude
    from app.ambient.extractors import RuleExtractor, ensure_allowed

    ledger = Ledger(req.get("cap_usd", 0.0), req.get("prices", {}), req.get("model") or amb_claude.MODEL)
    runtime = {"mode": mode, "network": "enabled (paid run)" if paid else "disabled", "prompt_version": amb_claude.PROMPT_VERSION,
               "claude_model": req.get("model") or amb_claude.MODEL}
    stop = False
    for case in req["cases"]:
        conv = case["conv"]
        row = {"encounter_id": conv["encounter_id"]}
        if stop:
            row.update(ok=False, error="not run: cost cap reached earlier", skipped=True)
            print(json.dumps(row), flush=True)
            continue
        n_calls = len(ledger.calls)
        t0 = time.perf_counter()
        try:
            if mode == "simulated":
                ext = ensure_allowed(RuleExtractor())
            elif mode == "inject":
                ext = amb_claude.ClaudeExtractor(client=FakeClient(case["planned"], amb_claude.PBatch, amb_claude.PFact, ledger),
                                                 model="fake")
            else:
                import anthropic
                real = anthropic.Anthropic(timeout=amb_claude.TIMEOUT_S, max_retries=2)
                ext = amb_claude.ClaudeExtractor(client=BudgetedClient(real, ledger), model=req.get("model") or None)
            segs = [{k: s[k] for k in ("id", "speaker", "text", "start_ms", "end_ms", "final")} for s in conv["segments"]]
            inp = TranscriptInput(schema_version="1.2", encounter_id=conv["encounter_id"], segments=segs)
            draft = process(inp, ext)
            row.update(ok=True, draft=json.loads(draft.model_dump_json()))
        except Exception as exc:   # a failure is reported and counted, never replaced by a guess
            row.update(ok=False, error=f"{type(exc).__name__}: {str(exc)[:300]}")
            if type(exc).__name__ == "BudgetExhausted" or "cost cap" in str(exc):
                stop, row["budget_exhausted"] = True, True
        row["latency_ms"] = round((time.perf_counter() - t0) * 1000, 3)
        row["calls"] = ledger.calls[n_calls:]
        print(json.dumps(row), flush=True)
    print(json.dumps({"summary": {"ok": True, "runtime": runtime, "spent_usd": round(ledger.spent, 6),
                                  "cap_usd": ledger.cap, "budget_exhausted": stop}}), flush=True)


if __name__ == "__main__":
    main()
