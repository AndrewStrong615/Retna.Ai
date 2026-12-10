"""AI modes, failure handling, de-identification and coding resources. No database needed."""
import datetime as dt
import types

import anthropic
import httpx2 as httpx
import pytest

from app import clearinghouse, coding, config, deid, scribe

REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")


def test_dob_masked_in_every_written_form_on_any_platform():
    dob = dt.date(1957, 3, 4)
    for form in ("3/4/1957", "03/04/1957", "1957-03-04", "March 4, 1957", "Mar 4 1957", "4 March 1957",
                 "4th March 1957", "Mar. 4th 1957", "march 4th, 1957"):
        out = deid.mask(f"Born {form}. IOP 14.", "Ada", "Synthetic", dob)
        assert "1957" not in out and "IOP 14" in out, form


@pytest.fixture
def claude(monkeypatch):
    monkeypatch.setenv("SCRIBE_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")

    def use(result):
        def call(client, text, baseline):
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(scribe, "_call", call)
    return use


@pytest.mark.parametrize("exc,kind,retry", [
    (anthropic.RateLimitError("busy", response=httpx.Response(429, request=REQ), body=None), "rate_limited", True),
    (anthropic.APITimeoutError(request=REQ), "timeout", True),
    (anthropic.APIConnectionError(request=REQ), "unavailable", True),
    (anthropic.AuthenticationError("bad key", response=httpx.Response(401, request=REQ), body=None), "unavailable", False),
    (anthropic.InternalServerError("down", response=httpx.Response(500, request=REQ), body=None), "unavailable", True),
])
def test_provider_failures_are_named_never_mocked(claude, exc, kind, retry):
    claude(exc)
    with pytest.raises(scribe.ScribeError) as e:
        scribe.structure("Lens OU 1+ NS. Assessment: cataract OU.", {})
    assert (e.value.kind, e.value.retryable) == (kind, retry)


def test_refusal_and_bad_schema_are_errors(claude):
    claude(types.SimpleNamespace(stop_reason="refusal", parsed_output=None, model=scribe.MODEL))
    with pytest.raises(scribe.ScribeError, match="declined"):
        scribe.structure("x", {})
    claude(types.SimpleNamespace(stop_reason="max_tokens", parsed_output=None, model=scribe.MODEL))
    with pytest.raises(scribe.ScribeError) as e:
        scribe.structure("x", {})
    assert e.value.kind == "invalid_output"
    try:
        scribe.ScribeResult.model_validate({"findings": {"lens_os": 3}})
    except Exception as bad:
        claude(bad)
    with pytest.raises(scribe.ScribeError) as e:
        scribe.structure("x", {})
    assert e.value.kind == "invalid_output"


def test_real_answer_records_who_served_it(claude):
    good = scribe._mock("Lens OU 1+ NS. Assessment: cataract OU.")
    claude(types.SimpleNamespace(stop_reason="end_turn", parsed_output=good, model="claude-fallback-x"))
    out = scribe.structure("x", {})
    assert out._served_by == "claude-fallback-x" and not scribe.simulated() and scribe.label() == scribe.MODEL


def test_mock_is_labelled_simulated(monkeypatch):
    monkeypatch.setenv("SCRIBE_PROVIDER", "mock")
    assert scribe.simulated() and "simulated" in scribe.label()
    monkeypatch.setenv("SCRIBE_PROVIDER", "openai")
    with pytest.raises(RuntimeError):
        scribe.provider()


def test_production_refuses_simulated_parts(monkeypatch):
    monkeypatch.setattr(config, "JWT_SECRET", "x" * 40)
    monkeypatch.setenv("APP_MODE", "development")
    assert config.problems() == []
    monkeypatch.setenv("APP_MODE", "production")
    bad = " ".join(config.problems())
    for word in ("mock scribe", "AI_PHI_APPROVED", "stub clearinghouse", "demo coding"):
        assert word in bad
    monkeypatch.setattr(config, "JWT_SECRET", "short")
    monkeypatch.setenv("APP_MODE", "test")
    assert "JWT_SECRET" in " ".join(config.problems())


def test_coding_resource_is_versioned_and_bounded():
    r = coding.resource(dt.date(2026, 12, 10))
    assert r["authoritative"] is False and "not authoritative" in coding.label(r)
    with pytest.raises(LookupError):
        coding.resource(dt.date(2019, 1, 1))     # no rule set for that date: refuse, never guess
    b = scribe.Billing(visit_code=scribe.Code(code="92014", description="", modifiers=[]),
                       procedures=[scribe.Code(code="67028", description="", modifiers=[])], diagnostics=[],
                       icd10_codes=[scribe.Diagnosis(code="Z99.999", description="", eye="OS")], ncci_flags=[])
    assert any("67028" in p for p in scribe.check(b, dt.date(2026, 12, 10)))        # no RT/LT
    assert any("Z99.999" in w for w in scribe.claim_warnings(b, dt.date(2026, 12, 10)))   # not in the code list


def test_stub_claims_are_test_claims(monkeypatch):
    monkeypatch.delenv("CLEARINGHOUSE", raising=False)
    assert clearinghouse.name() == "stub" and clearinghouse.environment() == "test"
    monkeypatch.setenv("CLEARINGHOUSE", "nope")
    with pytest.raises(ValueError):
        clearinghouse.name()
