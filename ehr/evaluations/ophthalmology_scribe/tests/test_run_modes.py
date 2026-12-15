"""Offline contract, replay, determinism, mutations, comparison, CLI exit codes."""
import copy
import json
import os

import pytest
from scribe_eval import backend, cli, fixtures, runs
from scribe_eval.runner import Runtime


def test_offline_mode_refuses_live_provider_even_if_parent_selects_one(monkeypatch, cases):
    monkeypatch.setenv("SCRIBE_PROVIDER", "anthropic")          # dummy settings only
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-real")
    with Runtime() as rt:                                       # the allowlist drops the parent's values
        out = rt.call("structure", runs.inputs_for(cases[:1]))
    assert out["runtime"]["provider"] == "mock" and out["runtime"]["simulated"] is True
    assert out["runtime"]["anthropic_importable"] is False and out["runtime"]["network"] == "disabled"
    # and a worker that IS started with a live provider fails closed
    with Runtime(env_extra={"SCRIBE_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "dummy-not-real"}) as rt:
        with pytest.raises(RuntimeError, match="refuses provider"):
            rt.call("structure", runs.inputs_for(cases[:1]))
    with Runtime(env_extra={"APP_MODE": "production"}) as rt:
        with pytest.raises(RuntimeError, match="APP_MODE must be test"):
            rt.call("structure", runs.inputs_for(cases[:1]))


def test_network_is_closed_inside_the_worker():
    import subprocess, sys
    from scribe_eval import worker
    src = open(worker.__file__).read().split("def main")[0]
    code = src + "\n_lock_down()\nimport socket\ntry:\n    socket.socket().connect(('127.0.0.1', 9))\nexcept OSError:\n    print('blocked')\ntry:\n    import anthropic\nexcept ImportError:\n    print('nosdk')\n"
    p = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True)
    assert p.stdout.split() == ["blocked", "nosdk"], p.stderr


def test_backend_drift_is_a_hard_error(tmp_path):
    root = backend.repo_root()
    fake = tmp_path / "repo"
    for rel in backend.manifest()["imported"]:
        (fake / rel).parent.mkdir(parents=True, exist_ok=True)
        (fake / rel).write_bytes((root / rel).read_bytes())
    assert backend.verify(fake) == []
    (fake / "ehr/backend/app/scribe.py").write_text("# patched to pass\n")
    assert backend.verify(fake) and "scribe.py" in backend.verify(fake)[0]
    with pytest.raises(RuntimeError, match="differs from the recorded base"):
        backend.export(tmp_path / "x", root=fake)
    assert not list((tmp_path / "x").rglob(".env*")) if (tmp_path / "x").exists() else True


def test_inputs_never_carry_reference_answers(cases):
    for item in runs.inputs_for(cases):
        assert set(item) == {"id", "text", "baseline"}


def test_baseline_deterministic_across_two_runs(cases, baseline_run):
    second = runs.run_baseline(cases)
    assert runs.deterministic_view(baseline_run) == runs.deterministic_view(second)
    assert baseline_run["meta"]["provider_label"].startswith("mock keyword parser")
    assert baseline_run["meta"]["real_claude_accuracy"] == "not evaluated"
    assert baseline_run["summaries"]["all"]["coverage"] == {"scored": len(cases), "failed": 0, "missing": 0}


def test_eye_swap_and_fabrication_visible_when_app_review_misses_them(cases, by_id):
    """quote_other_field and an evidenced fabricated finding pass the app's review; the evaluator must still see them."""
    c = by_id["rt01"]
    p = fixtures.build_control(c)
    p["findings"]["iris_od"] = "normal"
    p["evidence"].append({"field": "iris_od", "quote": "Cornea OD clear"})          # verbatim, right eye, wrong structure
    with Runtime() as rt:
        res, _ = runs._evaluate(rt, by_id, {"x": ("rt01", p)})
    r = res["x"]
    assert [e["class"] for e in r["errors"]] == ["invented_normal"]
    assert r["review"]["errors_alerted"][0]["alerted"] is False and not any(i["field"] == "iris_od" for i in r["review"]["app_items"])
    # isolated eye swap in a clean control, app silent on a swap that keeps its quote's side
    p2 = fixtures.build_control(by_id["lt01"])
    p2["findings"]["lens_od"], p2["findings"]["lens_os"] = p2["findings"]["lens_os"], p2["findings"]["lens_od"]
    with Runtime() as rt:
        res2, _ = runs._evaluate(rt, by_id, {"y": ("lt01", p2)})
    kinds = {e["class"] for e in res2["y"]["errors"]}
    assert "wrong_value" in kinds or "wrong_eye" in kinds


def test_mutations_all_visible(cases):
    m = runs.run_mutations(cases)
    assert m["controls"]["clean"] == m["controls"]["cases"]
    assert m["totals"]["mutants"] >= 30 and m["totals"]["evaluator_detected"] == m["totals"]["mutants"]
    assert len(m["by_class"]) >= 12
    assert m["totals"]["app_missed_of_detected"] > 0     # the app does not catch everything: that is the finding


def test_replay_rejects_bad_files(tmp_path, cases):
    good = tmp_path / "p.jsonl"
    runs.predictions_file_from_controls(cases, good)
    run = runs.run_replay(cases, good)
    assert run["summaries"]["all"]["facts_micro"]["fn"] == 0 and run["meta"]["mode"] == "replay"
    lines = good.read_text().splitlines()
    def write(rows, name="q.jsonl"):
        p = tmp_path / name
        p.write_text("\n".join(rows) + "\n")
        return p
    with pytest.raises(runs.DataError, match="missing predictions"):
        runs.run_replay(cases, write(lines[:-1]))
    with pytest.raises(runs.DataError, match="duplicate prediction"):
        runs.run_replay(cases, write(lines + [lines[0]]))
    extra = json.loads(lines[0]); extra["case_id"] = "nope"
    with pytest.raises(runs.DataError, match="unexpected case_id"):
        runs.run_replay(cases, write(lines + [json.dumps(extra)]))
    wrong = json.loads(lines[0]); wrong["dataset_version"] = "scribe-eval-ds 0.0"
    with pytest.raises(runs.DataError, match="dataset_version"):
        runs.run_replay(cases, write([json.dumps(wrong)] + lines[1:]))
    wrong = json.loads(lines[0]); wrong["schema_version"] = "old"
    with pytest.raises(runs.DataError, match="schema_version"):
        runs.run_replay(cases, write([json.dumps(wrong)] + lines[1:]))
    with pytest.raises(runs.DataError, match="not JSON"):
        runs.run_replay(cases, write(["{oops"] + lines[1:]))


def test_schema_invalid_prediction_is_a_visible_failed_case(tmp_path, cases):
    p = tmp_path / "p.jsonl"
    runs.predictions_file_from_controls(cases, p)
    rows = [json.loads(l) for l in p.read_text().splitlines()]
    rows[0]["prediction"]["findings"]["lens_ox"] = "x"          # field the schema does not have
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    run = runs.run_replay(cases, p)
    bad = run["cases"][rows[0]["case_id"]]
    assert bad["status"] == "failed" and "ValidationError" in bad["error"]
    s = run["summaries"]["all"]
    assert s["coverage"]["failed"] == 1 and s["facts_micro"]["fn"] > 0     # kept in the denominator


def test_compare_refuses_incompatible_runs_and_reports_changes(baseline_run, cases, tmp_path):
    other = copy.deepcopy(baseline_run)
    other["meta"]["dataset_digest"] = "0" * 64
    rep, code = runs.compare_runs(baseline_run, other)
    assert not rep["compatible"] and "dataset_digest" in rep["reasons"][0] and code == runs.EXIT["invalid_data"]
    p = tmp_path / "p.jsonl"
    runs.predictions_file_from_controls(cases, p)
    replay = runs.run_replay(cases, p)
    rep, code = runs.compare_runs(baseline_run, replay)
    assert not rep["compatible"] and any(r.startswith("mode") for r in rep["reasons"])   # mock vs replay are never comparable
    same, code = runs.compare_runs(baseline_run, copy.deepcopy(baseline_run))
    assert same["compatible"] and same["changed_cases"] == [] and code == 0
    worse = copy.deepcopy(baseline_run)
    r = worse["cases"]["rt01"]
    r["errors"].append({"class": "wrong_eye", "field": "lens_od", "detail": "x"})
    rep, code = runs.compare_runs(baseline_run, worse)
    assert rep["changed_cases"] == ["rt01"] and rep["new_high_priority_defects"] and code == runs.EXIT["regression"]
    better = copy.deepcopy(baseline_run)
    victim = next(c for c, v in better["cases"].items() if v["errors"])
    better["cases"][victim]["errors"] = []
    rep, code = runs.compare_runs(baseline_run, better)
    assert rep["resolved_defects"] and code == 0


def test_cli_exit_codes(tmp_path, capsys):
    out = tmp_path / "o"
    assert cli.main(["baseline", "--out", str(out)]) == 0
    assert (out / "baseline_run.json").exists()
    assert cli.main(["baseline", "--out", str(out), "--strict"]) == runs.EXIT["strict_policy"]   # a faithful baseline with app defects
    assert cli.main(["replay", "--out", str(out), "--predictions", str(tmp_path / "missing.jsonl")]) == runs.EXIT["execution_failure"]
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{nope\n")
    assert cli.main(["replay", "--out", str(out), "--predictions", str(bad)]) == runs.EXIT["invalid_data"]
    assert cli.main(["baseline", "--out", str(cli.BASELINE_DIR)]) == runs.EXIT["invalid_data"]    # never overwrite the reference
    assert cli.main(["compare", "--baseline", str(out / "baseline_run.json"), "--candidate", str(out / "baseline_run.json")]) == 0


def test_final_review_simulation_finds_the_wrong_side_gap(cases):
    f = runs.run_final_sim(cases)
    by = f["by_scenario"]
    assert by["physician_correction"]["as_desired"] == by["physician_correction"]["n"] > 0
    assert by["missing_assessment"]["as_desired"] == by["missing_assessment"]["n"] > 0
    assert by["wrong_side_entry"]["n"] > 0 and by["wrong_side_entry"]["as_desired"] == 0     # known gap in the base
