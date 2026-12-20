"""Privacy (no transcript words in logs, errors or repr) and safety (drafts only, nothing executed)."""
import ast
import logging
import pathlib

import pytest

from app.ambient.contracts import Segment, TranscriptInput
from app.ambient.privacy import AmbientError
from app.ambient.session import AmbientSession, process

from .helpers import conversations, load

PKG = pathlib.Path(__file__).parents[2] / "app" / "ambient"
SECRET = "Zebulon Quixote reports his left eye is blurry"


def test_segment_repr_never_shows_words():
    s = Segment(id="x", speaker="patient", text=SECRET)
    assert "Zebulon" not in repr(s) and "Zebulon" not in str(s) and "chars=" in repr(s)


def test_logs_never_contain_transcript_words(caplog):
    caplog.set_level(logging.DEBUG)
    for p in conversations():
        inp, _, _ = load(p)
        process(inp)
    s = AmbientSession("synthetic-log"); s.give_consent("patient", "verbal")
    s.ingest([Segment(id="1", speaker="patient", text=SECRET, start_ms=0)]); s.draft(); s.discard()
    words = {w for p in conversations() for sg in load(p)[0].segments for w in sg.text.split() if len(w) > 6}
    joined = caplog.text
    assert "Zebulon" not in joined and "Quixote" not in joined
    assert not [w for w in words if w in joined]
    assert "ambient.draft" in joined                      # logging does happen, with counts only


def test_errors_do_not_echo_content():
    class Boom:
        name, simulated, needs_deid, model, version, prompt_version = "x", True, False, "x", "x", None

        def extract_many(self, todo, all_utts, usage):
            return {}                                     # forgets everything
    s = AmbientSession("synthetic-err", Boom()); s.give_consent("patient", "verbal")
    s.ingest([Segment(id="1", speaker="patient", text=SECRET, start_ms=0)])
    with pytest.raises(AmbientError) as e:
        s.draft()
    assert "Zebulon" not in str(e.value) and e.value.__cause__ is None


def test_no_audio_field_exists():
    assert not any("audio" in k for k in Segment.model_fields) and not any("audio" in k for k in TranscriptInput.model_fields)
    with pytest.raises(Exception):
        Segment(id="1", text="x", audio_b64="AAAA")


FORBIDDEN = {"signing", "erx", "clearinghouse", "db", "physician_drafts", "worker", "x12", "imaging", "storage", "audit",
             "main", "auth", "review_protocol"}


def test_ambient_package_cannot_reach_signing_orders_billing_or_the_database():
    """Static check: no module of the ambient package imports anything that signs, submits, orders, prescribes or writes."""
    for py in PKG.glob("*.py"):
        tree = ast.parse(py.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            for n in names:
                parts = set(n.replace("app.", "").split("."))
                assert not parts & FORBIDDEN, f"{py.name} imports {n}"
        src = py.read_text()
        assert "psycopg" not in src and "requests." not in src and "httpx" not in src, py.name


def test_drafts_carry_no_action_and_orders_are_proposals():
    for p in conversations():
        d = process(load(p)[0])
        dumped = d.model_dump_json()
        assert '"draft_only":true' in dumped.replace(" ", "")
        for word in ('"sent"', '"signed"', '"submitted"', '"placed"'):
            assert word not in dumped


def test_physician_entered_values_are_never_overwritten():
    inp = TranscriptInput(schema_version="1.0", encounter_id="synthetic-pe", segments=[
        Segment(id="1", speaker="physician", text="Right lens has 3+ nuclear sclerosis.", start_ms=0),
        Segment(id="2", speaker="physician", text="Cataract in the right eye, plan surgery. Follow up in 2 weeks.", start_ms=3000)],
        context={"physician_entered": {"lens_od": "2+ NS (typed)", "plan_text": "typed plan"}})
    d = process(inp)
    assert d.scribe_result.findings.lens_od == "2+ NS (typed)"
    assert d.scribe_result.findings.plan_text == "typed plan"
    assert d.physician_entered_kept and not d.physician_entered_kept[0].blocking


def test_production_refuses_the_simulated_extractor(monkeypatch):
    from app.ambient.extractors import default_extractor
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.delenv("AMBIENT_PROVIDER", raising=False)
    with pytest.raises(AmbientError) as e:
        default_extractor()
    assert e.value.kind == "not_authorized"


def test_real_provider_needs_explicit_permission_for_paid_calls(monkeypatch):
    from app.ambient.extractors import default_extractor
    monkeypatch.setenv("AMBIENT_PROVIDER", "anthropic")
    monkeypatch.delenv("AMBIENT_ALLOW_PAID_CALLS", raising=False)
    with pytest.raises(AmbientError) as e:
        default_extractor()
    assert e.value.kind == "not_authorized"
