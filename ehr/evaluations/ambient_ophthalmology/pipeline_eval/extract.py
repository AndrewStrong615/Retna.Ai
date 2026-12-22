"""Stage 2 (clinical extraction) and stage 3 (review) runner: sends conversations to the production ambient service
through pipeline_eval/worker.py (a separate process with an environment allowlist) and maps each native draft to the
canonical prediction the frozen scorer grades (pipeline_eval/native.py)."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys

from . import HARD_COST_CEILING_USD, PRICES_PER_MTOK, native

HERE = pathlib.Path(__file__).resolve().parent
REPO_EHR = HERE.parent.parent.parent          # ehr/
BACKEND = REPO_EHR / "backend"
BACKEND_SOURCES = ["app/ambient", "app/scribe.py", "app/deid.py", "app/config.py"]
DEFAULT_MODEL = "claude-sonnet-5-5"           # app/scribe.py default; recorded per run, never silently changed


class PaidCallsRefused(RuntimeError):
    pass


def backend_fingerprint() -> dict:
    """sha256 over the production code this suite measures, so every result says exactly which code produced it."""
    h, files = hashlib.sha256(), 0
    for rel in BACKEND_SOURCES:
        p = BACKEND / rel
        for f in sorted(p.rglob("*.py")) if p.is_dir() else [p]:
            h.update(str(f.relative_to(BACKEND)).encode() + b"\0" + f.read_bytes() + b"\0")
            files += 1
    return {"sha256": h.hexdigest(), "files": files, "paths": BACKEND_SOURCES}


def check_paid(allow: bool, cap, model: str) -> float:
    """Every condition for a real model call. Raises PaidCallsRefused with the reason; returns the cap."""
    if not allow:
        raise PaidCallsRefused("real model calls are opt-in: pass --allow-paid-api")
    if cap is None:
        raise PaidCallsRefused("a paid run needs an explicit --max-cost-usd")
    cap = float(cap)
    if not (0 < cap <= HARD_COST_CEILING_USD):
        raise PaidCallsRefused(f"--max-cost-usd must be > 0 and <= {HARD_COST_CEILING_USD}")
    if model not in PRICES_PER_MTOK:
        raise PaidCallsRefused(f"no price on file for {model!r}: add it to pipeline_eval.PRICES_PER_MTOK first")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise PaidCallsRefused("blocked: ANTHROPIC_API_KEY is not set in this shell (no real model credentials)")
    return cap


def _env(mode: str) -> dict:
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LANG") if k in os.environ}
    env.update(APP_MODE="test", PYTHONHASHSEED="0", AMBIENT_PROVIDER="simulated")
    if mode == "anthropic":
        env.update(AMBIENT_PROVIDER="anthropic", AMBIENT_ALLOW_PAID_CALLS="1", PIPELINE_EVAL_PAID="1",
                   ANTHROPIC_API_KEY=os.environ["ANTHROPIC_API_KEY"])
        for k in ("HTTPS_PROXY", "https_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"):
            if k in os.environ:
                env[k] = os.environ[k]
    return env


def run(cases: list[dict], mode: str, model: str | None = None, cap_usd: float = 0.0, timeout_s: int = 3600) -> dict:
    """cases: [{"conv": conversation (segments may use speaker 'unknown'), "planned": [...] (inject mode only)}].
    Returns {"results": [{encounter_id, ok, prediction, latency_ms, calls, error, mapping_notes}], "summary": {...}}."""
    req = {"backend_dir": str(BACKEND), "mode": mode, "cases": cases, "model": model, "cap_usd": cap_usd,
           "prices": PRICES_PER_MTOK}
    p = subprocess.run([sys.executable, "-I", "-B", str(HERE / "worker.py")], input=json.dumps(req), text=True,
                       capture_output=True, env=_env(mode), cwd=str(BACKEND), timeout=timeout_s)
    results, summary = [], None
    for line in p.stdout.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if "summary" in row:
            summary = row["summary"]
            continue
        if row.get("ok"):
            pred = native.to_prediction(row.pop("draft"))
            row["mapping_notes"] = pred.pop("mapping_notes")
            row["native_processing"] = pred.pop("native_processing")
            row["prediction"] = pred
        else:
            row["prediction"] = {"schema_version": "1.0", "encounter_id": row["encounter_id"], "facts": [], "warnings": []}
            row["mapping_notes"] = []
        row["prediction"]["latency_ms"] = row.get("latency_ms")
        results.append(row)
    if summary is None:
        summary = {"ok": False, "error": f"worker exited {p.returncode}: {p.stderr[-800:]}"}
    return {"results": results, "summary": summary, "backend": backend_fingerprint(), "mapping_version": native.MAPPING_VERSION}
