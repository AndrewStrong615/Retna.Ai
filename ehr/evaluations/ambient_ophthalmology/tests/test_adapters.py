"""Adapters are read-only, isolated and never make a paid call unless explicitly allowed."""
import json
import sys

import pytest

from ambient_eval import dataset, scoring
from ambient_eval.adapters import ambient_service, configured_ai, mock_scribe

DEV = dataset.load("dev")


def test_configured_ai_refuses_without_flag(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    with pytest.raises(configured_ai.PaidCallsNotAllowed):
        configured_ai.ConfiguredAIAdapter(allow_paid=False)


def test_configured_ai_refuses_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(configured_ai.PaidCallsNotAllowed):
        configured_ai.ConfiguredAIAdapter(allow_paid=True)


def test_service_url_must_be_loopback():
    with pytest.raises(ValueError):
        ambient_service.AmbientServiceAdapter(url="https://example.com/ambient")


def test_backend_files_match_recorded_blobs():
    assert mock_scribe.backend_state()["drift"] == []


def test_worker_refuses_paid_provider_without_gate():
    env = mock_scribe.clean_env({"SCRIBE_PROVIDER": "anthropic"})
    assert "ANTHROPIC_API_KEY" not in env and env.get("AMBIENT_EVAL_PAID") != "1"
    ad = mock_scribe.MockScribeAdapter("labeled")
    ad.extra_env = {"SCRIBE_PROVIDER": "anthropic"}
    with pytest.raises(RuntimeError, match="refused"):
        ad.predict_many([DEV[0][0]])
    ad.close()


def test_mock_gets_credit_when_phrased_its_way():
    """End-to-end fairness check: a dictation-style line the keyword parser understands is credited."""
    conv = {"schema_version": "1.0", "encounter_id": "fair-1", "segments": [
        {"id": "s1", "speaker": "physician", "text": "Lens OD 2+ nuclear sclerosis.", "start_ms": 0, "end_ms": 2000, "final": True}]}
    ref = {"encounter_id": "fair-1", "specialty": "cataract", "complexity": "routine", "features": [], "facts": [{
        "id": "f1", "category": "exam", "key": "lens", "eye": "OD", "value": "2+ nuclear sclerosis",
        "terms": [["nuclear*", "ns"]], "negated": False, "status": "current", "certainty": "certain",
        "speaker": "physician", "support": [{"segment": "s1", "quote": "Lens OD 2+ nuclear sclerosis"}],
        "attributes": {}, "significance": "normal", "optional": False}],
        "must_be_absent": [], "expected_warnings": []}
    ad = mock_scribe.MockScribeAdapter("labeled")
    p = ad.predict_many([conv])[0]
    ad.close()
    s = scoring.score_case(conv, ref, p, ad.capabilities)
    assert s["outcomes"]["f1"]["outcome"] == "correct", (p, s["outcomes"])


def test_null_service_fixture_runs(tmp_path):
    svc = tmp_path / "null_service.py"
    svc.write_text("import json,sys\nc=json.load(sys.stdin)\n"
                   "print(json.dumps({'schema_version':'1.0','encounter_id':c['encounter_id'],'facts':[],'warnings':[]}))\n")
    ad = ambient_service.AmbientServiceAdapter(cmd=f"{sys.executable} -I {svc}")
    p = ad.predict(DEV[0][0])
    assert p["facts"] == [] and "error" not in p
