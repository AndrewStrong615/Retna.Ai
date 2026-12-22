"""Pipeline suite (pipeline_eval/): independent dataset, opt-in paid calls with a hard cost cap, stage metrics,
review-stage injection. No model is called and no network is used by these tests."""
import json
import pathlib
import subprocess
import sys
import types

import pytest

from ambient_eval import scoring
from ambient_eval.adapters.base import Adapter, OracleAdapter
from pipeline_eval import (HARD_COST_CEILING_USD, PRICES_PER_MTOK, asr, asr_metrics, cli, dataset, extract, inject,
                           metrics, native, numwords, report)
from pipeline_eval import worker

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEV = dataset.load("dev")
HELD = dataset.load("heldout")
CAPS = Adapter.capabilities


# ---------------------------------------------------------------- dataset
def test_dataset_verifies_and_is_independent():
    assert dataset.verify() == []
    sim = dataset.similarity_summary(DEV, HELD)
    assert sim["max_jaccard_vs_frozen_benchmark"] <= 0.20 and sim["max_jaccard_dev_vs_heldout"] <= 0.20
    assert len(DEV) == 20 and len(HELD) == 12


def test_heldout_is_sealed_and_plaintext_never_tracked():
    text = (ROOT / "pipeline_data" / "heldout.sealed").read_text()
    assert text.startswith("PIPELINE-HELDOUT-SEALED v1")
    assert "pipe-h-" not in text and "faricimab" not in text
    tracked = subprocess.run(["git", "ls-files", "pipeline_authoring/_heldout_plain"], cwd=ROOT, capture_output=True, text=True)
    assert tracked.stdout.strip() == ""


@pytest.mark.parametrize("split", ["dev", "heldout"])
def test_oracle_scores_perfectly(split):
    rows = DEV if split == "dev" else HELD
    ad = OracleAdapter({r["encounter_id"]: r for _, r, _ in rows})
    for conv, ref, _ in rows:
        s = scoring.score_case(conv, ref, ad.predict(conv), CAPS)
        assert s["errors"] == [], (ref["encounter_id"], s["errors"][:3])
        assert all(w["class"] != "false_positive" for w in s["warnings"])


def test_every_reference_fact_has_an_omission_class_and_audio_plan():
    for conv, ref, plan in DEV + HELD:
        assert all(f["omission_class"]["class"] in ("important", "minor") for f in ref["facts"])
        finals = {s["id"] for s in conv["segments"] if s["final"]}
        assert {s["id"] for s in plan["segments"]} == finals


# ---------------------------------------------------------------- paid calls are opt-in with a hard cap
def test_paid_refused_without_flag(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    with pytest.raises(extract.PaidCallsRefused, match="opt-in"):
        extract.check_paid(False, 1.0, "claude-sonnet-5-5")


@pytest.mark.parametrize("cap", [None, 0, -1, HARD_COST_CEILING_USD + 0.01])
def test_paid_refused_without_valid_cap(monkeypatch, cap):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    with pytest.raises(extract.PaidCallsRefused):
        extract.check_paid(True, cap, "claude-sonnet-5-5")


def test_paid_refused_for_unpriced_model_and_missing_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    with pytest.raises(extract.PaidCallsRefused, match="no price"):
        extract.check_paid(True, 1.0, "claude-unknown")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(extract.PaidCallsRefused, match="ANTHROPIC_API_KEY"):
        extract.check_paid(True, 1.0, "claude-sonnet-5-5")


def test_cli_blocked_run_writes_record_and_exits_2(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code = cli.main(["extraction", "--split", "dev", "--mode", "anthropic", "--allow-paid-api", "--max-cost-usd", "1",
                     "--out", str(tmp_path / "x")])
    assert code == 2
    run = json.loads((tmp_path / "x" / "run.json").read_text())
    assert run["status"] == "blocked" and run["kind"] == "real" and "ANTHROPIC_API_KEY" in run["blocked_reason"]


def test_worker_refuses_paid_mode_without_parent_authorization():
    req = {"backend_dir": str(extract.BACKEND), "mode": "anthropic", "cases": [], "prices": PRICES_PER_MTOK}
    p = subprocess.run([sys.executable, "-I", "-B", str(pathlib.Path(worker.__file__))], input=json.dumps(req), text=True,
                       capture_output=True, env={"PATH": "/usr/bin:/bin"})
    out = json.loads(p.stdout.splitlines()[-1])
    assert out["summary"]["ok"] is False and "not authorized" in out["summary"]["error"]


def _resp(inp, out, model="claude-sonnet-5-5", cache_read=0):
    return types.SimpleNamespace(model=model, stop_reason="end_turn", usage=types.SimpleNamespace(
        input_tokens=inp, output_tokens=out, cache_read_input_tokens=cache_read, cache_creation_input_tokens=0))


def test_ledger_reserves_worst_case_and_charges_actual():
    led = worker.Ledger(0.50, PRICES_PER_MTOK, "claude-sonnet-5-5")
    kw = {"system": "s" * 3000, "messages": [{"content": "m" * 3000}], "max_tokens": 16000}
    worst = led.reserve(kw)            # 2000 input tokens + 16000 output at the family's highest price
    assert worst == pytest.approx(2000 * 2 / 1e6 + 16000 * 10 / 1e6)
    led.charge(_resp(10_000, 1_000, cache_read=5_000), 12.0)
    assert led.calls[-1]["cost_usd"] == pytest.approx((10_000 * 2 + 1_000 * 10 + 5_000 * 0.10) / 1e6)
    led.spent = 0.40
    with pytest.raises(worker.BudgetExhausted):
        led.reserve(kw)


def test_budgeted_client_records_failures_and_never_exceeds_cap():
    led = worker.Ledger(0.20, PRICES_PER_MTOK, "claude-sonnet-5-5")
    calls = {"n": 0}

    class Inner:
        def parse(self, **kw):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("boom")
            return _resp(1000, 500)
    c = worker.BudgetedClient(types.SimpleNamespace(beta=types.SimpleNamespace(messages=Inner())), led)
    kw = {"system": "x", "messages": [{"content": "y"}], "max_tokens": 16000}
    c.beta.messages.parse(**kw)
    with pytest.raises(RuntimeError):
        c.beta.messages.parse(**kw)
    with pytest.raises(worker.BudgetExhausted):   # 0.007 spent + 0.16 reserve fine; force a near-cap state
        led.spent = 0.05
        c.beta.messages.parse(**kw)
    assert led.calls[1]["ok"] is False and led.spent <= led.cap


# ---------------------------------------------------------------- mapping and stages
def test_native_mapping_basic():
    draft = {"encounter_id": "e", "facts": [
        {"id": "a", "status": "active", "category": "exam_finding", "field": "macula_os", "value": "fluid",
         "certainty": "negated", "temporality": "current", "evidence": [{"segment_id": "s1", "speaker": "physician"}]},
        {"id": "b", "status": "active", "category": "medication", "medication": {"name": "latanoprost", "action": "start",
         "sig": "at bedtime"}, "certainty": "asserted", "temporality": "current", "evidence": []},
        {"id": "c", "status": "active", "category": "patient_instruction", "value": "x", "evidence": []}],
        "quarantined_facts": [{"category": "measurement", "field": "iop", "eye": "OD", "value": "40", "reasons": ["r"]}]}
    p = native.to_prediction(draft)
    ex = next(f for f in p["facts"] if f["category"] == "exam")
    assert (ex["key"], ex["eye"], ex["negated"], ex["speaker"]) == ("macula", "OS", True, "physician")
    med = next(f for f in p["facts"] if f["category"] == "medication")
    assert med["attributes"]["action"] == "start" and med["attributes"]["frequency_per_day"] == 1
    assert p["mapping_notes"] == ["dropped patient_instruction (no canonical category)"]
    assert {"kind": "unsupported", "target": "measurement:iop:OD"} == {k: p["warnings"][0][k] for k in ("kind", "target")}


def test_injection_plan_quotes_exist_and_every_type_is_exercised():
    seen = set()
    for conv, ref, _ in DEV:
        text = {s["id"]: s["text"].lower() for s in conv["segments"]}
        clean, vs = inject.variants(conv, ref)
        for p in clean:
            assert any(p["quote"].lower() in t for t in text.values())
        seen |= {rec["type"] for _, rec in vs}
    assert seen == set(inject.TYPES)


def test_injection_classify_outcomes():
    clean = {"errors": [], "warnings": []}
    rec = {"type": "wrong_eye", "fact": "f1", "target": "exam:macula:OD", "expect": ["laterality"]}
    flagged = {"errors": [{"type": "laterality", "target": "exam:macula:OD", "flagged": True}], "warnings": [
        {"kind": "laterality", "target": "exam:macula:OD", "class": "useful"}]}
    assert inject.classify(rec, clean, flagged)["outcome"] == "targeted"
    silent = {"errors": [{"type": "laterality", "target": "exam:macula:OD", "flagged": False}], "warnings": []}
    assert inject.classify(rec, clean, silent)["outcome"] == "silent"
    other = dict(silent, warnings=[{"kind": "missing", "target": "plan", "class": "false_positive"}])
    assert inject.classify(rec, clean, other)["outcome"] == "misdirected"
    assert inject.classify(rec, clean, clean, [], [{"field": "macula", "reasons": ["x"]}])["outcome"] == "held"
    assert inject.classify(rec, clean, clean)["outcome"] == "dropped"
    lost = {"errors": [{"type": "omission", "target": "exam:macula:OD"}], "warnings": []}
    assert inject.classify(rec, lost, silent)["outcome"] == "already_lost"


def test_review_stage_runs_real_service_path_offline():
    rows = DEV[:2]
    cases = []
    for conv, ref, _ in rows:
        clean, vs = inject.variants(conv, ref)
        cases += [{"conv": conv, "planned": clean}] + [{"conv": conv, "planned": p} for p, _ in vs[:2]]
    out = extract.run(cases, "inject")
    assert out["summary"]["ok"] and out["summary"]["runtime"]["network"] == "disabled"
    assert all(r["ok"] for r in out["results"]) and out["summary"]["spent_usd"] == 0.0


def test_numwords_and_wer_normalization():
    assert numwords.to_digits("twenty forty right, twenty one, one point five, cup to disc point six") == \
        "20 40 right , 21 , 1.5 , cup to disc 0.6"
    assert asr_metrics.normalize("Vision 20/40, um, no pain") == ["vision", "20", "40", "no", "pain"]
    s = asr_metrics.score_segment("twenty forty right eye, no pain", "20/40 left eye know pain")
    assert s["critical"]["number"] == [2, 2] and s["critical"]["laterality"] == [1, 0] and s["critical"]["negation"] == [1, 0]
    s2 = asr_metrics.score_segment("pain in the right eye", "no pain in the right eye")
    assert s2["critical_inserted"] == {"negation": 1} and s2["ins"] == 1


def test_simulated_asr_is_deterministic_and_labelled():
    a = asr.simulate("right eye no pain twenty", "loud", "Spanish-accented (synthetic)", True, "seed")
    assert a == asr.simulate("right eye no pain twenty", "loud", "Spanish-accented (synthetic)", True, "seed")
    with pytest.raises(ValueError):
        asr.transcribe(DEV[:1], "dev", "oracle", "chunked")


def test_whisper_preflight_reports_missing_pieces(tmp_path):
    probs = asr.whisper_preflight(str(tmp_path / "missing"))
    assert any("does not exist" in p for p in probs)


def test_metrics_wilson_and_report_sections():
    assert metrics.wilson(0, 0) is None
    lo, hi = metrics.wilson(5, 10)
    assert lo < 0.5 < hi
    md = report.markdown([{"kind": "real", "stage": "extraction", "split": "dev", "command": "c", "created_utc": "t",
                           "status": "blocked", "blocked_reason": "no key"}])
    assert "## Simulated results (no AI model ran)\n\nNone." in md and "BLOCKED, not measured:** no key" in md
