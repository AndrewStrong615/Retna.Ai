"""Versioned contracts, the CLI and the optional HTTP router (mounted on a throw-away FastAPI app)."""
import json
import pathlib
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.ambient.__main__ import HERE, write_schema
from app.ambient.contracts import AmbientDraft, TranscriptInput
from app.ambient.router import make_router

from .helpers import conversations, load

BACKEND = pathlib.Path(__file__).parents[2]
EXAMPLE = {"schema_version": "1.0", "encounter_id": "synthetic-001", "segments": [
    {"id": "s1", "speaker": "physician", "text": "Example statement", "start_ms": 0, "end_ms": 1800, "final": True}]}


def test_committed_schemas_match_the_models():
    for name, model in (("input-1.1.json", TranscriptInput), ("output-1.1.json", AmbientDraft)):
        on_disk = json.loads((HERE / "schema" / name).read_text())
        assert on_disk == json.loads(json.dumps(model.model_json_schema(), sort_keys=True)), f"run python -m app.ambient schema ({name})"


def test_evaluation_example_validates_and_unknown_versions_are_refused():
    TranscriptInput(**EXAMPLE)
    import pytest
    with pytest.raises(Exception):
        TranscriptInput(**{**EXAMPLE, "schema_version": "2.0"})


def test_cli_process(tmp_path):
    src = tmp_path / "in.json"; out = tmp_path / "out.json"
    src.write_text(json.dumps(load(conversations()[0])[2]["input"]))
    subprocess.run([sys.executable, "-m", "app.ambient", "process", str(src), "--out", str(out)], cwd=BACKEND, check=True,
                   env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(BACKEND)})
    d = AmbientDraft.model_validate_json(out.read_text())
    assert d.processing.simulated and d.scribe_result.findings.macula_od


def test_router_flow():
    app = FastAPI()
    app.include_router(make_router())
    c = TestClient(app)
    r = c.post("/ambient/sessions", json={"encounter_id": "synthetic-r", "consent_given_by": "patient", "consent_method": "verbal"})
    assert r.status_code == 200 and r.json()["recording"] is True
    sid = r.json()["session_id"]
    segs = load(conversations()[0])[2]["input"]["segments"]
    r = c.post(f"/ambient/sessions/{sid}/segments", json={"segments": segs[:5]})
    assert r.json()["counts"]["added"] == 5
    assert c.post(f"/ambient/sessions/{sid}/pause").json()["recording"] is False
    assert c.post(f"/ambient/sessions/{sid}/segments", json={"segments": segs[5:]}).json()["counts"]["rejected"] == len(segs) - 5
    c.post(f"/ambient/sessions/{sid}/resume")
    c.post(f"/ambient/sessions/{sid}/segments", json={"segments": segs[5:]})
    d = c.get(f"/ambient/sessions/{sid}/draft").json()
    assert d["draft_only"] is True and d["scribe_result"]["findings"]["macula_od"]
    assert c.post(f"/ambient/sessions/{sid}/withdraw-consent").json()["state"] == "withdrawn"
    assert c.get(f"/ambient/sessions/{sid}/draft").status_code == 409
    bad = c.post("/ambient/sessions", json={"encounter_id": "x", "consent_given_by": "nobody", "consent_method": "verbal"})
    assert bad.status_code == 409
    one = c.post("/ambient/process", json=EXAMPLE)
    assert one.status_code == 200 and one.json()["facts"] == []


def test_bench_and_cost_run_without_network():
    from app.ambient.bench import bench, cost
    b = bench(repeat=1)
    assert b["conversations"] >= 25 and b["one_shot_ms"]["p50"] > 0
    c = cost("claude-sonnet-5-5")
    assert c["price_per_mtok_in_out"] == [2.0, 10.0]
    assert c["live_full_reprocess"]["input_tokens"] >= c["live_incremental"]["input_tokens"] * 0.9
    assert c["end_of_visit_one_shot"]["usd_per_visit"] > 0
