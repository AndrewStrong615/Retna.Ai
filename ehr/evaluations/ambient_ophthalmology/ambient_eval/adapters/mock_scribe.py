"""Adapter for the EXISTING deterministic mock parser (ehr/backend/app/scribe.py, SCRIBE_PROVIDER=mock).

Read-only: the backend files it needs are copied to a temp folder after their git blob ids are checked against
data/backend_manifest.json (recorded when this benchmark was written). A changed backend is reported as drift and refused
unless --allow-drift, so a score always says which code produced it. The parser runs in a subprocess with no network.

The mock parser takes one block of text. A conversation is flattened (docs/ADAPTERS.md):
- labeled (default): one line per final segment, "Physician: ...", "Patient: ..." (what an ambient transcript looks like);
- physician_only: only the physician's final segments (what a dictation-only workflow would pass).
"""
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

from . import scribe_result
from .base import Adapter, final_segments

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MANIFEST = ROOT / "data" / "backend_manifest.json"
WORKER = HERE / "scribe_worker.py"
ALLOW_FROM_PARENT = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def repo_root() -> pathlib.Path:
    for p in [ROOT] + list(ROOT.parents):
        if (p / "ehr" / "backend" / "app" / "scribe.py").is_file():
            return p
    raise FileNotFoundError("cannot find ehr/backend/app/scribe.py")


def backend_state(root: pathlib.Path | None = None) -> dict:
    root = root or repo_root()
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    rows = []
    for rel, want in man["files"].items():
        p = root / rel
        got = blob_id(p.read_bytes()) if p.is_file() else None
        rows.append({"path": rel, "recorded": want, "found": got, "same": got == want})
    return {"recorded_at": man["recorded_at"], "files": rows, "drift": [r["path"] for r in rows if not r["same"]]}


def flatten(conv: dict, mode: str) -> str:
    segs = final_segments(conv)
    if mode == "physician_only":
        segs = [s for s in segs if s["speaker"] == "physician"]
        return "\n".join(s["text"] for s in segs)
    if mode == "labeled":
        return "\n".join(f"{s['speaker'].capitalize()}: {s['text']}" for s in segs)
    raise ValueError("flatten mode must be labeled or physician_only")


def clean_env(extra: dict | None = None) -> dict:
    """Only harmless variables reach the worker: never an API key unless a paid run was explicitly allowed."""
    import os
    env = {k: os.environ[k] for k in ALLOW_FROM_PARENT if k in os.environ}
    env.update({"APP_MODE": "test", "SCRIBE_PROVIDER": "mock", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONHASHSEED": "0",
                "PYTHONIOENCODING": "utf-8"})
    env.update(extra or {})
    return env


class MockScribeAdapter(Adapter):
    capabilities = scribe_result.CAPABILITIES

    extra_env: dict = {}

    def __init__(self, flatten_mode: str = "labeled", allow_drift: bool = False):
        self.mode = flatten_mode
        self.name = f"mock keyword parser (simulated, not AI), flatten={flatten_mode}"
        self.allow_drift = allow_drift
        self.state = backend_state()
        self.tmp = tempfile.TemporaryDirectory(prefix="ambient_eval_")
        self.export = pathlib.Path(self.tmp.name) / "backend"
        root = repo_root()
        for r in self.state["files"]:
            src = root / r["path"]
            dst = self.export / pathlib.PurePosixPath(r["path"]).relative_to("ehr/backend")
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_file():
                shutil.copyfile(src, dst)
        assert not list(self.export.rglob(".env*")), "an env file must never be exported"

    def preflight(self, rows):
        """The worker runs the EXPORTED copies, so those are hashed (not only the repository files): what was checked is
        exactly what runs."""
        problems, notes = [], []
        exported = {}
        for r in self.state["files"]:
            dst = self.export / pathlib.PurePosixPath(r["path"]).relative_to("ehr/backend")
            exported[r["path"]] = blob_id(dst.read_bytes()) if dst.is_file() else None
        drift = sorted({r["path"] for r in self.state["files"] if exported[r["path"]] != r["recorded"]} | set(self.state["drift"]))
        comparable = True
        if drift and not self.allow_drift:
            problems.append("backend files differ from data/backend_manifest.json: " + ", ".join(drift) +
                            " (re-record them in a reviewed commit, or pass --allow-drift for a run marked not comparable)")
        elif drift:
            comparable = False
            notes.append("backend drift allowed by --allow-drift: " + ", ".join(drift))
        return {"problems": problems, "notes": notes, "comparable": comparable,
                "dependencies": {"backend_recorded_at": self.state["recorded_at"], "backend_blobs": exported}}

    def describe(self):
        d = super().describe()
        d.update({"flatten": self.mode, "backend": {"recorded_at": self.state["recorded_at"], "drift": self.state["drift"]}})
        return d

    def predict_many(self, convs):
        items = [{"id": c["encounter_id"], "text": flatten(c, self.mode)} for c in convs]
        req = json.dumps({"export_dir": str(self.export), "items": items})
        p = subprocess.run([sys.executable, "-I", "-B", str(WORKER)], input=req, capture_output=True, text=True,
                           env=clean_env(self.extra_env), cwd=self.tmp.name, timeout=3600)
        try:
            out = json.loads(p.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"mock worker gave unreadable output (exit {p.returncode}): {p.stderr[-400:]}")
        if not out.get("ok"):
            raise RuntimeError("mock worker refused or failed: " + str(out.get("error")))
        self.runtime = out["runtime"]
        by_id = {r["id"]: r for r in out["results"]}
        preds = []
        for c in convs:
            r = by_id[c["encounter_id"]]
            if not r["ok"]:
                preds.append({"schema_version": "1.0", "encounter_id": c["encounter_id"], "facts": [], "warnings": [],
                              "error": r["error"]})
                continue
            pr = scribe_result.convert(c["encounter_id"], r["candidate"], r["review"], final_segments(c))
            pr["latency_ms"] = r["latency_ms"]
            pr["raw"] = {"candidate": r["candidate"], "review": r["review"]}
            preds.append(pr)
        return preds

    def close(self):
        self.tmp.cleanup()
