"""Runs the backend's scribe on flattened conversations. Started as `python -I -B scribe_worker.py` with a clean
environment allowlist by adapters/mock_scribe.py (and, only when paid calls were explicitly allowed, by
adapters/configured_ai.py); the only place backend code runs in this benchmark.

Input (stdin JSON): {"export_dir": str, "items": [{"id": str, "text": str}]}. It never receives a reference answer.
The pipeline mirrors the application's /process route: deid.mask -> scribe.structure -> scribe.review (empty technician
baseline, since the shared conversation format carries none). No network: sockets are refused and HTTP clients made
unimportable before the backend is imported, and the provider must be the simulated mock. The ONE exception is
AMBIENT_EVAL_PAID=1 with SCRIBE_PROVIDER=anthropic, which only configured_ai.py sets after an explicit --allow-paid-api."""
import json
import os
import sys
import time


def _lock_down():
    import socket

    def refuse(*a, **k):
        raise OSError("network disabled in the offline ambient evaluation")
    socket.socket.connect = refuse          # type: ignore
    socket.socket.connect_ex = refuse       # type: ignore
    socket.create_connection = refuse       # type: ignore
    socket.getaddrinfo = refuse             # type: ignore
    for name in ("anthropic", "httpx", "requests", "urllib3"):
        sys.modules[name] = None


def main():
    req = json.loads(sys.stdin.read())
    out = {"ok": False}
    try:
        paid = os.environ.get("AMBIENT_EVAL_PAID") == "1" and os.environ.get("SCRIBE_PROVIDER") == "anthropic"
        if os.environ.get("APP_MODE") != "test" or (os.environ.get("SCRIBE_PROVIDER") != "mock" and not paid):
            raise RuntimeError("worker requires APP_MODE=test and SCRIBE_PROVIDER=mock (or an explicitly allowed paid run)")
        if not paid:
            _lock_down()
        sys.path.insert(0, req["export_dir"])
        from app import config, deid, scribe   # noqa: E402 (the verified export, not the repo)
        if config.mode() != "test" or (not paid and (scribe.provider() != "mock" or not scribe.simulated())):
            raise RuntimeError("refusing: not the simulated mock parser in test mode")
        out["runtime"] = {"provider": scribe.provider(), "label": scribe.label(), "prompt_version": scribe.PROMPT_VERSION,
                          "network": "enabled (paid run)" if paid else "disabled"}
        res = []
        for it in req["items"]:
            r = {"id": it["id"]}
            try:
                t0 = time.perf_counter()
                masked = deid.mask(it["text"])
                cand = scribe.structure(masked, {})
                rev = scribe.review(cand, masked, {})
                r["latency_ms"] = round((time.perf_counter() - t0) * 1000, 3)
                r["candidate"] = cand.model_dump(mode="json")
                r["review"] = [i.model_dump() for i in rev]
                r["ok"] = True
            except Exception as exc:   # a failure is reported, never replaced by a guess
                r["ok"], r["error"] = False, f"{type(exc).__name__}: {str(exc)[:400]}"
            res.append(r)
        out["results"], out["ok"] = res, True
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
