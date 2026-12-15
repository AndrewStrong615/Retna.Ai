"""Offline contract, replay, determinism, mutations, comparison, CLI exit codes."""
import copy
import json
import os
import pathlib
import subprocess

import pytest
from scribe_eval import SCORING_VERSION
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
    fake = _fake_repo(tmp_path)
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
    # at base the app was silent (alerted False); PR 75's evidence check reports it. Either way the flag must equal what the app printed.
    assert r["review"]["errors_alerted"][0]["alerted"] == any(i["field"] == "iris_od" for i in r["review"]["app_items"])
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
    t = m["totals"]
    assert t["app_caught"] + t["app_missed_of_detected"] == t["evaluator_detected"]     # every detected defect is either caught or listed as missed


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


def add_error(case, cls, field, alerted):
    case["errors"].append({"class": cls, "field": field, "detail": "x"})
    case["review"].setdefault("errors_alerted", []).append({"class": cls, "field": field, "alerted": alerted, "blocking": alerted, "by_provider": False})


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
    add_error(r, "wrong_eye", "lens_od", alerted=False)
    rep, code = runs.compare_runs(baseline_run, worse)
    assert rep["changed_cases"] == ["rt01"] and rep["new_high_priority_defects"] and code == runs.EXIT["regression"]
    better = copy.deepcopy(baseline_run)
    victim = next(c for c, v in better["cases"].items() if v["errors"])
    better["cases"][victim]["errors"] = []
    better["cases"][victim]["review"]["errors_alerted"] = []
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


def test_final_review_simulation_wrong_side_entry_is_pinned(cases):
    f = runs.run_final_sim(cases)
    by = f["by_scenario"]
    assert by["physician_correction"]["as_desired"] == by["physician_correction"]["n"] > 0
    assert by["missing_assessment"]["as_desired"] == by["missing_assessment"]["n"] > 0
    # base: 0/3 (production gap, baseline/final_review_summary.json); PR 75's final-note check closes it
    assert by["wrong_side_entry"]["n"] > 0 and by["wrong_side_entry"]["as_desired"] == by["wrong_side_entry"]["n"]


# ---------------------------------------------------------------- reliability regressions (independent review)

def _alerted_hp(run):
    for cid, c in run["cases"].items():
        for i, (e, a) in enumerate(zip(c["errors"], c["review"]["errors_alerted"])):
            if e["class"] in runs.HIGH_PRIORITY and a["alerted"] and a["blocking"]:
                return cid, i
    raise AssertionError("the baseline has no alerted blocking high-priority error")


def test_compare_catches_a_lost_alert_even_when_aggregate_metrics_improve(baseline_run):
    cid, i = _alerted_hp(baseline_run)
    lost = copy.deepcopy(baseline_run)
    lost["cases"][cid]["review"]["errors_alerted"][i]["alerted"] = False
    lost["cases"][cid]["review"]["errors_alerted"][i]["blocking"] = False
    lost["summaries"]["all"]["facts_micro"]["f1"] = 0.99            # a better headline must not hide it
    rep, code = runs.compare_runs(baseline_run, lost)
    assert code == runs.EXIT["regression"]
    assert any("lost_alert" in r.get("types", []) and r["case_id"] == cid and r["high_priority"] for r in rep["regressions"])


def test_compare_catches_lost_blocking_status_and_coverage(baseline_run):
    cid, i = _alerted_hp(baseline_run)
    soft = copy.deepcopy(baseline_run)
    soft["cases"][cid]["review"]["errors_alerted"][i]["blocking"] = False     # still alerted, no longer blocks signing
    rep, code = runs.compare_runs(baseline_run, soft)
    assert code == runs.EXIT["regression"] and rep["regressions"][0]["type"] == "lost_blocking"
    failed = copy.deepcopy(baseline_run)
    failed["cases"][cid]["status"] = "failed"
    rep, code = runs.compare_runs(baseline_run, failed)
    assert code == runs.EXIT["regression"] and {r["type"] for r in rep["regressions"]} >= {"case_not_scored"}
    gone = copy.deepcopy(baseline_run)
    del gone["cases"][cid]
    rep, code = runs.compare_runs(baseline_run, gone)
    assert code == runs.EXIT["regression"] and any(r["type"] == "case_missing" for r in rep["regressions"])
    fewer = copy.deepcopy(baseline_run)
    fewer["summaries"]["all"]["coverage"]["scored"] -= 1
    rep, code = runs.compare_runs(baseline_run, fewer)
    assert code == runs.EXIT["regression"] and any(r["type"] == "coverage_dropped" for r in rep["regressions"])


def test_compare_new_alerted_low_priority_error_is_reported_not_failed(baseline_run):
    c = copy.deepcopy(baseline_run)
    add_error(c["cases"]["rt01"], "omission", "lens_od", alerted=True)
    c["cases"]["rt01"]["review"]["errors_alerted"][-1]["blocking"] = False
    rep, code = runs.compare_runs(baseline_run, c)
    assert code == 0 and rep["new_defects"] and not rep["regressions"]
    add_error(c["cases"]["rt01"], "omission", "lens_os", alerted=False)       # a new error with no alert IS a regression (semantics 2)
    rep, code = runs.compare_runs(baseline_run, c)
    assert code == runs.EXIT["regression"] and rep["regressions"][0]["type"] == "new_unalerted_error"


def test_compare_works_against_the_frozen_compact_reference(baseline_run):
    frozen = runs.compact(baseline_run)
    rep, code = runs.compare_runs(frozen, baseline_run)
    assert code == 0, rep
    cid, i = _alerted_hp(baseline_run)
    lost = copy.deepcopy(baseline_run)
    lost["cases"][cid]["review"]["errors_alerted"][i].update(alerted=False, blocking=False)
    assert runs.compare_runs(frozen, lost)[1] == runs.EXIT["regression"]
    committed = json.loads((cli.BASELINE_DIR / "reference_run.json").read_text())
    assert runs.compare_runs(committed, baseline_run)[1] == 0     # the committed reference matches a fresh run


def test_compare_mutation_runs(cases):
    m = runs.run_mutations(cases)
    assert runs.compare_runs(m, copy.deepcopy(m))[1] == 0
    worse = copy.deepcopy(m)
    caught = next(r for r in worse["mutants"] if r["app_caught"])
    caught["app_caught"] = False
    rep, code = runs.compare_runs(m, worse)
    assert code == runs.EXIT["regression"] and rep["regressions"][0]["type"] == "app_lost_alert"
    worse = copy.deepcopy(m)
    worse["mutants"][0]["evaluator_detected"] = False
    assert runs.compare_runs(m, worse)[1] == runs.EXIT["regression"]


def _bad_predictions(cases, tmp_path):
    p = tmp_path / "p.jsonl"
    runs.predictions_file_from_controls(cases, p)
    rows = [json.loads(l) for l in p.read_text().splitlines()]
    rows[5]["prediction"]["findings"]["lens_ox"] = "x"           # one invalid prediction among all the cases
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return p, rows[5]["case_id"]


@pytest.mark.parametrize("flags", [[], ["--strict"]])
def test_one_invalid_prediction_never_exits_zero(cases, tmp_path, flags):
    p, bad_id = _bad_predictions(cases, tmp_path)
    out = tmp_path / "o"
    code = cli.main(["replay", "--out", str(out), "--predictions", str(p)] + flags)
    assert code == runs.EXIT["execution_failure"]
    run = json.loads((out / "replay_run.json").read_text())
    assert run["failures"][0]["case_id"] == bad_id and run["summaries"]["all"]["coverage"]["failed"] == 1   # kept in coverage


def test_failures_are_listed_in_the_report(baseline_run, cases):
    from scribe_eval import report
    broken = copy.deepcopy(baseline_run)
    broken["failures"] = [{"case_id": "rt01", "status": "failed", "error": "ValidationError"}]
    md = report.render(broken, None, None, None)
    assert "INCOMPLETE, 1 case(s) not scored" in md and "| rt01 | failed | ValidationError |" in md


def test_strict_policy_still_fails_a_clean_run_with_unflagged_defects(tmp_path):
    out = tmp_path / "o"
    assert cli.main(["baseline", "--out", str(out), "--strict"]) == runs.EXIT["strict_policy"]


def test_every_documented_command_runs_twice_in_any_order_with_default_style_out(tmp_path):
    out = tmp_path / "o"
    run_json = out / "baseline_run.json"
    seq = [["compare", "--baseline", str(cli.BASELINE_DIR / "reference_run.json"), "--candidate", "{r}"],
           ["baseline"], ["compare", "--baseline", str(cli.BASELINE_DIR / "reference_run.json"), "--candidate", "{r}"],
           ["compare", "--baseline", str(cli.BASELINE_DIR / "reference_run.json"), "--candidate", "{r}"],
           ["mutate"], ["final-review"], ["transcripts"], ["report"], ["validate"], ["all"], ["report"], ["baseline"]]
    for rounds in range(2):
        for i, cmd in enumerate(seq):
            if cmd[0] == "compare" and not run_json.exists():
                continue      # compare needs a candidate; the documented order runs baseline first
            argv = [a.replace("{r}", str(run_json)) for a in cmd] + (["--out", str(out)] if cmd[0] != "validate" else [])
            assert cli.main(argv) == 0, (rounds, argv)
    assert (out / "compare_report.json").is_file() and (out / "REPORT.md").is_file()


def test_out_that_is_a_file_is_refused_not_crashed(tmp_path):
    f = tmp_path / "out"
    f.write_text("x")
    assert cli.main(["baseline", "--out", str(f)]) == runs.EXIT["invalid_data"]


# ---------------------------------------------------------------- backend baseline process (PR 72 changes config.py)

def _fake_repo(tmp_path):
    """A repo holding exactly the RECORDED BASE files (git blobs), whatever the working tree has: these tests are about the
    approval process, not about today's scribe. Files registered as absent at base are left out."""
    root = backend.repo_root()
    fake = tmp_path / "repo"
    for rel, want in backend.manifest()["imported"].items():
        if want is None:
            continue
        (fake / rel).parent.mkdir(parents=True, exist_ok=True)
        cur = (root / rel).read_bytes()
        (fake / rel).write_bytes(cur if backend.blob_id(cur) == want else
                                 subprocess.check_output(["git", "cat-file", "blob", want], cwd=root))
    return fake


def _manifest_without_config_approval(monkeypatch):
    """Test-local manifest: the real one's approved_updates (config.py, and once a human approves a candidate also the scribe
    files, each bound to the real baseline/reference_run.json) must not change what these tests simulate. They simulate the approval
    process from the recorded base with ONE approval at a time, so every record of the real manifest is dropped here. Without
    this, approving a candidate would break them (check_approvals compares every record with the test's own reference hash).
    The real manifest file is never touched; no assertion of the tests is relaxed."""
    man = copy.deepcopy(backend.manifest())
    man["approved_updates"] = {}
    monkeypatch.setattr(backend, "manifest", lambda: man)
    return man


def test_pr72_style_config_change_is_unverified_drift_until_a_reviewed_approval(tmp_path, monkeypatch):
    _manifest_without_config_approval(monkeypatch)
    fake = _fake_repo(tmp_path)
    cfg = fake / "ehr/backend/app/config.py"
    cfg.write_bytes((pathlib.Path(__file__).parent / "fixtures" / "pr72_config.py.txt").read_bytes())   # PR 72's config.py (imaging settings)
    rows = {r["path"]: r for r in backend.classify(fake)}
    assert rows["ehr/backend/app/config.py"]["state"] == "unverified_drift" and backend.state(fake) == "unverified_drift"
    assert backend.verify(fake)                                        # still a hard error: no blind hash acceptance
    man = copy.deepcopy(backend.manifest())
    man["approved_updates"] = {**man.get("approved_updates", {}), "ehr/backend/app/config.py": [{"blob": rows["ehr/backend/app/config.py"]["blob"], "source": "PR 72",
                               "approved_by": "reviewer", "approved_on": "2026-12-15", "scope": "behavior_neutral_verified",
                               "reason": "imaging settings only", "reference_run_sha256": "abc"}]}
    monkeypatch.setattr(backend, "manifest", lambda: man)
    assert backend.verify(fake) == [] and backend.state(fake) == "approved_update"
    (fake / "ehr/backend/app/scribe.py").write_text("# unrelated drift\n")           # approving one file approves nothing else
    assert backend.verify(fake) == ["changed since base: ehr/backend/app/scribe.py"]
    assert backend.check_approvals("abc") == [] and "another baseline" in backend.check_approvals("zzz")[0]
    man["approved_updates"]["ehr/backend/app/config.py"][0]["scope"] = "whatever"
    assert "scope must be" in backend.check_approvals("abc")[0]


def test_backend_check_reports_behaviour_identity_with_the_pr72_config(tmp_path, monkeypatch, capsys):
    _manifest_without_config_approval(monkeypatch)
    fake = _fake_repo(tmp_path)
    (fake / "ehr/backend/app/config.py").write_bytes((pathlib.Path(__file__).parent / "fixtures" / "pr72_config.py.txt").read_bytes())
    monkeypatch.setattr(backend, "repo_root", lambda: fake)
    assert cli.main(["backend-status", "--out", str(tmp_path / "o")]) == runs.EXIT["invalid_data"]
    code = cli.main(["backend-check", "--out", str(tmp_path / "o")])
    out = capsys.readouterr().out
    assert code == 0 and "behaviour identical to the frozen reference on every case: True" in out and "behavior_neutral_verified" in out
    assert backend.verify(fake)            # check printed a proposal; nothing was accepted automatically
    assert cli.main(["baseline", "--out", str(tmp_path / "o")]) == runs.EXIT["execution_failure"]   # and normal runs still refuse drift


def test_every_required_safety_topic_has_injected_defects_the_evaluator_detects(cases, baseline_run):
    from scribe_eval import report
    mut = runs.run_mutations(cases)
    rows = {t["topic"]: t for t in report.targeted(baseline_run, mut)}
    assert set(rows) == {"wrong eye", "reversed negation", "medication directions", "incorrect measurements", "unsupported normal",
                         "missing critical findings", "follow-up interval"}
    for topic, t in rows.items():
        assert t["mutants"] >= 3 and t["evaluator_detected"] == t["mutants"], topic      # the evaluator sees every injected defect
    assert mut["totals"]["mutants"] == 48 and mut["totals"]["evaluator_detected"] == 48
    # honest app numbers, pinned so an improvement or a regression in the app shows up as a deliberate baseline change.
    # Base backend (baseline/mutation_summary.json): follow-up 0, critical 6, negation 0, measurements 0, wrong eye 3, directions 0.
    # PR 75 backend, scoring 1.0.0 (a medication LINE can never be credited there) and 1.1.0 (item-level correspondence):
    pinned = {"1.0.0": {"wrong eye": 6, "medication directions": 0}, "1.1.0": {"wrong eye": 9, "medication directions": 6}}[SCORING_VERSION.split()[-1]]
    assert rows["follow-up interval"]["app_caught"] == 3 and rows["missing critical findings"]["app_caught"] == 9
    assert rows["reversed negation"]["app_caught"] == 3 and rows["incorrect measurements"]["app_caught"] == 3
    assert {k: rows[k]["app_caught"] for k in pinned} == pinned


def test_technician_conflict_and_wrong_side_numbers_are_pinned(baseline_run, cases):
    t = baseline_run["summaries"]["all"]["review"]["technician_iop"]
    assert (t["expected_conflicts"], t["detected"], t["false_alarms"]) == (11, 11, 0)   # base: 5 of 11 with 2 false alarms (baseline/reference_run.json)
    fin = runs.run_final_sim(cases)["by_scenario"]
    assert fin["changed_technician_value"]["as_desired"] == fin["changed_technician_value"]["n"] > 0
    assert fin["wrong_side_entry"]["as_desired"] == fin["wrong_side_entry"]["n"]         # base 0/3 (documented gap); PR 75 3/3


def test_cli_compare_exit_4_when_a_safety_alert_is_removed_from_a_run_file(baseline_run, tmp_path):
    cid, i = _alerted_hp(baseline_run)
    lost = copy.deepcopy(baseline_run)
    lost["cases"][cid]["review"]["errors_alerted"][i].update(alerted=False, blocking=False)
    lost["summaries"]["all"]["facts_micro"]["f1"] = 0.999
    cand = tmp_path / "cand.json"
    cand.write_text(json.dumps(lost))
    out = tmp_path / "o"
    assert cli.main(["compare", "--baseline", str(cli.BASELINE_DIR / "reference_run.json"), "--candidate", str(cand), "--out", str(out)]) == runs.EXIT["regression"]
    rep = json.loads((out / "compare_report.json").read_text())
    assert "lost_alert" in rep["regressions"][0]["types"] and rep["regressions"][0]["case_id"] == cid


@pytest.mark.parametrize("flags", [[], ["--strict"]])
def test_truncated_or_incomplete_prediction_files_are_invalid_data(cases, tmp_path, flags):
    p = tmp_path / "p.jsonl"
    runs.predictions_file_from_controls(cases, p)
    lines = p.read_text().splitlines()
    short = tmp_path / "short.jsonl"
    short.write_text("\n".join(lines[:-3]) + "\n")
    assert cli.main(["replay", "--out", str(tmp_path / "o"), "--predictions", str(short)] + flags) == runs.EXIT["invalid_data"]
    cut = tmp_path / "cut.jsonl"
    cut.write_text("\n".join(lines[:4] + [lines[4][:30]] + lines[5:]) + "\n")
    assert cli.main(["replay", "--out", str(tmp_path / "o"), "--predictions", str(cut)] + flags) == runs.EXIT["invalid_data"]
