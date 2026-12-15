"""Parent side of the subprocess: clean environment allowlist, private export, one JSON round trip."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile

from . import backend

WORKER = pathlib.Path(__file__).resolve().parent / "worker.py"
ALLOW_FROM_PARENT = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")   # nothing secret, no API keys


def clean_env(extra: dict | None = None) -> dict:
    env = {k: os.environ[k] for k in ALLOW_FROM_PARENT if k in os.environ}
    env.update({"APP_MODE": "test", "SCRIBE_PROVIDER": "mock", "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8"})
    env.update(extra or {})
    return env


class Runtime:
    """Holds one private export for the life of a run (deleted afterwards)."""
    def __init__(self, allow_drift=False, env_extra=None):
        self.tmp = tempfile.TemporaryDirectory(prefix="scribe_eval_")
        self.export_dir = pathlib.Path(self.tmp.name) / "backend"
        self.info = backend.export(self.export_dir, allow_drift=allow_drift)
        self.env_extra = env_extra

    def call(self, op: str, items: list[dict], timeout=600) -> dict:
        req = json.dumps({"export_dir": str(self.export_dir), "op": op, "items": items})
        p = subprocess.run([sys.executable, "-I", "-B", str(WORKER)], input=req, capture_output=True, text=True,
                           env=clean_env(self.env_extra), cwd=self.tmp.name, timeout=timeout)
        if p.returncode != 0 and not p.stdout:
            raise RuntimeError(f"worker crashed (exit {p.returncode}): {p.stderr[-500:]}")
        try:
            out = json.loads(p.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"worker gave unreadable output: {p.stdout[:200]!r} {p.stderr[-300:]!r}")
        if not out.get("ok"):
            raise RuntimeError("worker refused or failed: " + str(out.get("error")))
        return out

    def close(self):
        self.tmp.cleanup()

    def __enter__(self): return self
    def __exit__(self, *a): self.close()
