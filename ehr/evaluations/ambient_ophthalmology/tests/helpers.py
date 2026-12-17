"""Shared helpers for the integrity tests: tampered copies of the benchmark, oracle runs, run-file editing."""
import copy
import json
import pathlib
import shutil
import subprocess
import sys

from ambient_eval import cli, dataset
from ambient_eval.adapters.base import OracleAdapter

ROOT = pathlib.Path(__file__).resolve().parent.parent

# A pretend provider that leaves a mark when it is called, so a test can prove it was NOT called.
SERVICE = """import json, pathlib, sys
pathlib.Path(sys.argv[1]).write_text("called")
c = json.load(sys.stdin)
print(json.dumps({"schema_version": "1.0", "encounter_id": c["encounter_id"], "facts": [], "warnings": []}))
"""


def bench_copy(tmp: pathlib.Path) -> pathlib.Path:
    dst = tmp / "bench"
    shutil.copytree(ROOT / "ambient_eval", dst / "ambient_eval", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "data", dst / "data")
    return dst


def run_copy(bench: pathlib.Path, tmp: pathlib.Path, *extra, split="dev"):
    """Run the CLI of a (possibly tampered) copy with the marker service. Returns (exit code, provider called?, out)."""
    svc, mark, out = tmp / "svc.py", tmp / "called.txt", tmp / "out"
    svc.write_text(SERVICE)
    if mark.exists():
        mark.unlink()
    cmd = [sys.executable, "-B", "-m", "ambient_eval", "run", "--adapter", "service-cmd", "--service-cmd",
           f"{sys.executable} -I {svc} {mark}", "--split", split, "--out", str(out), *extra]
    p = subprocess.run(cmd, cwd=bench, capture_output=True, text=True, timeout=600)
    return p.returncode, mark.exists(), out, p.stderr + p.stdout


def oracle_predictions(split: str) -> list[dict]:
    rows = dataset.load(split)
    o = OracleAdapter({r["encounter_id"]: r for _, r in rows})
    return [o.predict(c) for c, _ in rows]


def write_jsonl(path: pathlib.Path, preds: list[dict]) -> pathlib.Path:
    path.write_text("".join(json.dumps(p) + "\n" for p in preds))
    return path


def replay_run(tmp: pathlib.Path, name: str, preds: list[dict], split="dev", caps: dict | None = None) -> tuple[int, pathlib.Path]:
    f = write_jsonl(tmp / f"{name}.jsonl", preds)
    args = ["run", "--adapter", "replay", "--replay", str(f), "--split", split, "--out", str(tmp / name)]
    if caps:
        (tmp / f"{name}_caps.json").write_text(json.dumps(caps))
        args += ["--replay-capabilities", str(tmp / f"{name}_caps.json")]
    return cli.main(args), tmp / name / "run.json"


def edit_run(path: pathlib.Path, fn, redigest=True):
    doc = json.loads(path.read_text())
    fn(doc)
    if redigest:
        doc["digest"] = cli.digest(doc)
    path.write_text(json.dumps(doc))


def flip_eye(preds, cond):
    preds = copy.deepcopy(preds)
    for p in preds:
        for f in p["facts"]:
            if cond(p, f):
                f["eye"] = "OS" if f["eye"] == "OD" else "OD"
                return preds, p["encounter_id"]
    raise AssertionError("nothing to flip")
