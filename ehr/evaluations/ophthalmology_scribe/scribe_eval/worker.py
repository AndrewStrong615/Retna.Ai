"""The ONLY place the scribe code runs. Started as `python -I -B worker.py` with a clean environment allowlist.

Input (stdin, JSON): {"export_dir": ..., "op": "structure"|"review"|"final", "items": [...]}.
It never receives reference answers: items carry only case id, scored text, the technician baseline and (for review /
final) a candidate. No network: sockets are closed off before the scribe is imported, and the Anthropic SDK is made
unimportable, so even a mis-set SCRIBE_PROVIDER cannot reach a provider."""
import json
import os
import sys
import time


def _lock_down():
    import socket

    def refuse(*a, **k):
        raise OSError("network disabled in the offline scribe evaluation")
    socket.socket.connect = refuse          # type: ignore
    socket.socket.connect_ex = refuse       # type: ignore
    socket.create_connection = refuse       # type: ignore
    socket.getaddrinfo = refuse             # type: ignore
    for name in ("anthropic", "httpx", "httpx2", "requests", "urllib3"):
        sys.modules[name] = None            # `import anthropic` now raises ImportError


def _ms(t0):
    return (time.perf_counter() - t0) * 1000.0


def main():
    req = json.loads(sys.stdin.read())
    out = {"ok": False}
    try:
        if os.environ.get("APP_MODE") != "test":
            raise RuntimeError("APP_MODE must be test")
        _lock_down()
        sys.path.insert(0, req["export_dir"])
        from app import config, scribe, signing   # noqa: E402  (the exported copy, not the repo)
        # Fail closed: only the verified mock keyword parser may run here.
        if scribe.provider() != "mock" or not scribe.simulated() or config.mode() != "test":
            raise RuntimeError(f"offline evaluation refuses provider={os.environ.get('SCRIBE_PROVIDER')!r}")
        out["runtime"] = {"provider": scribe.provider(), "label": scribe.label(), "simulated": scribe.simulated(),
                          "prompt_version": scribe.PROMPT_VERSION, "app_mode": config.mode(),
                          "network": "disabled", "exam_fields": sorted(scribe.Exam.model_fields), "review_kinds": sorted(scribe.ReviewItem.model_fields["kind"].annotation.__args__), "anthropic_importable": False, "blocking": sorted(scribe.BLOCKING)}
        res = []
        for it in req["items"]:
            r = {"id": it["id"]}
            try:
                if req["op"] == "structure":
                    t0 = time.perf_counter()
                    cand = scribe.structure(it["text"], it["baseline"])
                    r["parse_ms"] = _ms(t0)
                    r["candidate"] = cand.model_dump(mode="json")
                    raw_review = [i.model_dump() for i in cand.review]
                    t0 = time.perf_counter()
                    r["review"] = [i.model_dump() for i in scribe.review(cand, it["text"], it["baseline"])]
                    r["review_ms"] = _ms(t0)
                    r["review_before"] = raw_review
                elif req["op"] == "review":
                    t0 = time.perf_counter()
                    cand = scribe.ScribeResult.model_validate(it["candidate"])
                    r["validate_ms"] = _ms(t0)
                    t0 = time.perf_counter()
                    r["review"] = [i.model_dump() for i in scribe.review(cand, it["text"], it["baseline"])]
                    r["review_ms"] = _ms(t0)
                    r["review_before"] = [i.model_dump() for i in cand.review]
                    r["candidate"] = cand.model_dump(mode="json")
                elif req["op"] == "final":
                    cand = scribe.ScribeResult.model_validate(it["candidate"])
                    final = scribe.Exam.model_validate(it["final"])
                    rep = signing.review_final(cand, final, it["text"], it["on_file"], it.get("acknowledged", []))
                    r["report"] = rep
                else:
                    raise ValueError("unknown op " + str(req["op"]))
                r["ok"] = True
            except Exception as exc:   # a failure is a visible outcome, never swallowed or replaced
                r["ok"] = False
                r["error"] = f"{type(exc).__name__}: {str(exc)[:600]}"
            res.append(r)
        out["results"] = res
        out["ok"] = True
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    main()
