"""The real provider path (claude.py) with a FAKE Anthropic client. Plumbing only: request shape, de-identification,
incremental batching, quote verification, attribution from labels, error mapping. It measures no AI accuracy and
makes no network call."""
import types

import pytest

from app.ambient import claude
from app.ambient.contracts import EncounterContext, Segment
from app.ambient.privacy import AmbientError
from app.ambient.session import AmbientSession


def pfact(ref, quote, category, **kw):
    base = dict(ref=ref, quote=quote, category=category, structure=None, measure=None, value=None, eye=None,
                certainty="asserted", temporality="current", relayed=False, med_name=None, med_action=None, med_sig=None)
    base.update(kw)
    return claude.PFact(**base)


class FakeClient:
    """Answers like the SDK's beta.messages.parse; `script(text)` decides the parsed output."""
    def __init__(self, script, stop_reason="end_turn"):
        self.script, self.stop_reason, self.requests = script, stop_reason, []
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(parse=self.parse))

    def parse(self, **kw):
        self.requests.append(kw)
        text = kw["messages"][0]["content"]
        out = self.script(text)
        return types.SimpleNamespace(parsed_output=out, stop_reason=self.stop_reason, model=kw["model"],
                                     usage=types.SimpleNamespace(input_tokens=len(text) // 4 + 900, output_tokens=120))


def session(client, deid=None):
    s = AmbientSession("synthetic-claude", claude.ClaudeExtractor(client=client, model="test-model"),
                       EncounterContext(deid=deid or {}))
    s.give_consent("patient", "verbal")
    return s


def refs(text):
    return [line.split(" ", 1)[0] for line in text.split("TARGET:")[1].strip().splitlines()]


def test_request_shape_deid_and_attribution_from_labels():
    def script(text):
        r = refs(text)
        return claude.PBatch(facts=[
            pfact(r[0], "left eye has been blurry", "symptom", eye="OS"),
            pfact(r[1], "Left macula has a small hemorrhage", "exam_finding", structure="macula", value="small hemorrhage", eye="OS"),
            pfact(r[1], "the macula is perfectly normal", "exam_finding", structure="macula", value="normal", eye="OS"),  # not said
        ], signals=[])
    c = FakeClient(script)
    s = session(c, {"first_name": "Zebulon", "last_name": "Quixote", "dob": "1950-02-03"})
    s.ingest([Segment(id="1", speaker="patient", text="Zebulon Quixote here, my left eye has been blurry.", start_ms=0),
              Segment(id="2", speaker="physician", text="Left macula has a small hemorrhage.", start_ms=3000)])
    d = s.draft()
    req = c.requests[0]
    assert req["output_format"] is claude.PBatch and req["fallbacks"] == "default" and req["system"] == claude.PROMPT
    sent = req["messages"][0]["content"]
    assert "Zebulon" not in sent and "Quixote" not in sent and "[PATIENT]" in sent
    assert "[patient]" in sent and "[physician]" in sent        # labels are given, never asked for
    assert d.processing.simulated is False and d.processing.provider == "anthropic" and d.processing.model == "test-model"
    assert d.processing.unverified_facts_dropped == 1            # the invented "perfectly normal" never appears
    assert d.scribe_result.findings.macula_os == "small hemorrhage"
    sym = [f for f in d.facts if f.category == "symptom"][0]
    assert sym.source == "patient_reported"                     # from the label, whatever the model says
    assert d.processing.input_tokens > 0 and d.processing.provider_calls == 1


def test_only_new_utterances_are_sent_and_batched():
    seen = []

    def script(text):
        seen.append(refs(text))
        return claude.PBatch(facts=[], signals=[])
    c = FakeClient(script)
    s = session(c)
    s.ingest([Segment(id=str(i), speaker="physician", text=f"Sentence number {i}.", start_ms=i * 1000) for i in range(12)])
    s.draft()
    assert [len(x) for x in seen] == [claude.BATCH, 12 - claude.BATCH]
    s.ingest([Segment(id="12", speaker="physician", text="One more sentence.", start_ms=20000)])
    s.draft()
    assert seen[-1] == ["u12"] and len(c.requests) == 3
    assert "CONTEXT" in c.requests[-1]["messages"][0]["content"] and "u11" in c.requests[-1]["messages"][0]["content"]


def test_model_fact_for_unknown_speaker_stays_out_of_the_note():
    def script(text):
        return claude.PBatch(facts=[pfact(refs(text)[0], "Start timolol twice a day in both eyes", "prescription", eye="OU",
                                          temporality="planned", med_name="timolol", med_action="start", med_sig="twice a day")],
                             signals=[])
    s = session(FakeClient(script))
    s.ingest([Segment(id="1", speaker="unknown", text="Start timolol twice a day in both eyes.", start_ms=0)])
    d = s.draft()
    assert d.scribe_result.medications == [] and d.attribution and d.attribution[0].blocking


def test_refusal_and_schema_errors_are_typed_and_never_fall_back():
    s = session(FakeClient(lambda t: claude.PBatch(facts=[], signals=[]), stop_reason="refusal"))
    s.ingest([Segment(id="1", speaker="physician", text="Right lens clear.", start_ms=0)])
    with pytest.raises(AmbientError) as e:
        s.draft()
    assert e.value.kind == "refused" and not e.value.retryable
    s2 = session(FakeClient(lambda t: None))
    s2.ingest([Segment(id="1", speaker="physician", text="Right lens clear.", start_ms=0)])
    with pytest.raises(AmbientError) as e2:
        s2.draft()
    assert e2.value.kind == "invalid_output"


def test_prompt_states_the_rules():
    for must in ("Never change, guess or infer a speaker", "No quote, no fact", "no normal findings", "hypothetical"):
        assert must in claude.PROMPT
