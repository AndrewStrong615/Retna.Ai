"""Task 1: every run verifies the benchmark first and refuses BEFORE any provider is called."""
import hashlib
import json
import re

import pytest

from ambient_eval import cli, dataset, integrity
from helpers import bench_copy, run_copy, replay_run, oracle_predictions


@pytest.fixture
def bench(tmp_path):
    return bench_copy(tmp_path)


def test_clean_copy_runs_and_calls_the_provider(bench, tmp_path):
    code, called, out, _ = run_copy(bench, tmp_path)
    assert code == 0 and called and (out / "run.json").exists()


def _flip_char(path):
    b = bytearray(path.read_bytes())
    i = b.index(b'"value": "') + 10
    b[i] = ord("X") if b[i] != ord("X") else ord("Y")
    path.write_bytes(bytes(b))


def test_edited_dev_reference_is_refused_before_the_provider(bench, tmp_path):
    _flip_char(bench / "data/dev/references.jsonl")
    code, called, out, err = run_copy(bench, tmp_path)
    assert code == 2 and not called and not out.exists(), err
    assert "references.jsonl: sha256 differs" in err


def test_edited_reference_with_updated_manifest_is_refused(bench, tmp_path):
    ref = bench / "data/dev/references.jsonl"
    _flip_char(ref)
    man = json.loads((bench / "data/manifest.json").read_text())
    man["files_sha256"]["dev/references.jsonl"] = hashlib.sha256(ref.read_bytes()).hexdigest()
    (bench / "data/manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    code, called, out, err = run_copy(bench, tmp_path)
    assert code == 2 and not called and "pinned" in err


@pytest.mark.parametrize("split", ["dev", "heldout"])
def test_corrupt_heldout_refuses_every_split(bench, tmp_path, split):
    p = bench / "data/heldout.sealed"
    p.write_text(p.read_text()[:-20] + "AAAA\n")
    code, called, out, err = run_copy(bench, tmp_path, split=split)
    assert code == 2 and not called and "heldout.sealed" in err


@pytest.mark.parametrize("rel", ["manifest.json", "dev/conversations.jsonl", "backend_manifest.json", "heldout.sealed"])
def test_missing_file_is_refused(bench, tmp_path, rel):
    (bench / "data" / rel).unlink()
    code, called, _, err = run_copy(bench, tmp_path)
    assert code == 2 and not called and "missing" in err


def test_edited_backend_manifest_is_refused(bench, tmp_path):
    p = bench / "data/backend_manifest.json"
    p.write_text(p.read_text().replace('"recorded_at"', '"recorded_at_x"'))
    code, called, _, err = run_copy(bench, tmp_path)
    assert code == 2 and not called and "backend_manifest" in err


def test_edited_scorer_without_version_bump_is_refused(bench, tmp_path):
    p = bench / "ambient_eval/scoring.py"
    p.write_text(p.read_text().replace('"manual_entry": 15', '"manual_entry": 1'))
    code, called, _, err = run_copy(bench, tmp_path)
    assert code == 2 and not called and "scoring sources changed" in err


def test_code_version_mismatch_is_refused(bench, tmp_path):
    p = bench / "ambient_eval/__init__.py"
    p.write_text(p.read_text().replace('REFERENCE_VERSION = "1.0.0"', 'REFERENCE_VERSION = "1.0.1"'))
    code, called, _, err = run_copy(bench, tmp_path)
    assert code == 2 and not called and "versions" in err


def _point_at(monkeypatch, bench):
    monkeypatch.setattr(dataset, "DATA", bench / "data")
    monkeypatch.setattr(integrity, "MANIFEST_SHA256", hashlib.sha256((bench / "data/manifest.json").read_bytes()).hexdigest())


def test_heldout_commitment_is_checked(monkeypatch, bench):
    """Even if someone re-seals edited held-out answers AND updates the manifest file hash and the pin, the plaintext
    commitment exposes it."""
    held = dataset.unseal((bench / "data/heldout.sealed").read_text())
    held["references"][0]["facts"][0]["value"] = "changed"
    sealed = dataset.seal(held)
    (bench / "data/heldout.sealed").write_text(sealed)
    man = json.loads((bench / "data/manifest.json").read_text())
    man["files_sha256"]["heldout.sealed"] = hashlib.sha256(sealed.encode()).hexdigest()
    (bench / "data/manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    _point_at(monkeypatch, bench)
    with pytest.raises(integrity.IntegrityError, match="commitment"):
        integrity.verify_split("heldout")


@pytest.mark.parametrize("change,expect", [(("counts", "dev", 69), "70 cases, manifest says 69"),
                                           (("dataset_version", None, "9.9.9"), "9.9.9"),
                                           (("families", "dev", ["x"]), "families differ")])
def test_manifest_counts_versions_families_are_checked(monkeypatch, bench, change, expect):
    man = json.loads((bench / "data/manifest.json").read_text())
    k, sub, v = change
    if sub:
        man[k][sub] = v
    else:
        man[k] = v
    (bench / "data/manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    _point_at(monkeypatch, bench)
    with pytest.raises(integrity.IntegrityError) as e:
        integrity.verify_split("dev")
    assert expect in " ".join(e.value.problems)


def test_replay_missing_or_duplicate_case_is_refused_before_scoring(tmp_path):
    preds = oracle_predictions("dev")
    code, run = replay_run(tmp_path, "short", preds[:-1])
    assert code == 2 and not run.exists()
    code, run = replay_run(tmp_path, "dup", preds + [preds[0]])
    assert code == 2 and not run.exists()


def test_existing_output_folder_is_never_overwritten(tmp_path):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "x").write_text("x")
    assert cli.main(["run", "--adapter", "mock", "--split", "dev", "--out", str(tmp_path / "taken")]) == 2


def test_mock_backend_drift_refused_before_the_worker(monkeypatch, tmp_path):
    from ambient_eval.adapters import mock_scribe

    def boom(self, convs):
        raise AssertionError("provider must not be called")
    monkeypatch.setattr(mock_scribe.MockScribeAdapter, "predict_many", boom)
    real = mock_scribe.backend_state

    def drifted(root=None):
        s = real(root)
        s["drift"] = [s["files"][0]["path"]]
        return s
    monkeypatch.setattr(mock_scribe, "backend_state", drifted)
    assert cli.main(["run", "--adapter", "mock", "--split", "dev", "--out", str(tmp_path / "o")]) == 2
    assert not (tmp_path / "o").exists()


def test_tampered_exported_backend_copy_is_caught():
    from ambient_eval.adapters import mock_scribe
    ad = mock_scribe.MockScribeAdapter("labeled")
    try:
        (ad.export / "app" / "scribe.py").write_text("# replaced\n")
        pre = ad.preflight([])
        assert pre["problems"] and "scribe.py" in pre["problems"][0]
    finally:
        ad.close()


def test_pins_match_the_committed_files():
    assert integrity.verify_code() == []
    for split in ("dev", "heldout"):
        rows, fp = integrity.verify_split(split)
        assert re.fullmatch(r"[0-9a-f]{64}", fp["case_ids_sha256"]) and fp["case_count"] == len(rows)
