"""Regression tests for the independent review of commit 7e08401 (2026-12-17). One section per reported defect.

Synthetic data only. Provider tests use a FAKE client (no network, no paid call). Concurrency tests are deterministic:
the fake provider / extractor blocks on threading.Event objects that the test controls, so the interleaving is fixed.
"""
import threading
import types

import pytest

from app.ambient import claude, rules
from app.ambient.contracts import EncounterContext, Segment, TranscriptInput
from app.ambient.extractors import RuleExtractor
from app.ambient.privacy import AmbientError, ConsentError
from app.ambient.session import AmbientSession, DraftInvalidated, process

WAIT = 5        # seconds; only reached if the code under test deadlocks


# ------------------------------------------------------------------------------------------------ helpers

def seg(i, speaker, text, **kw):
    return Segment(id=str(i), speaker=speaker, text=text, start_ms=kw.pop("start_ms", int(i) * 3000 if str(i).isdigit() else 0),
                   **kw)


def pfact(ref, quote, category, **kw):
    base = dict(ref=ref, quote=quote, category=category, structure=None, measure=None, value=None, eye=None,
                certainty="asserted", temporality="current", relayed=False, med_name=None, med_action=None, med_sig=None)
    base.update(kw)
    return claude.PFact(**base)


def refs(text):
    return [line.split(" ", 1)[0] for line in text.split("TARGET:")[1].strip().splitlines()]


class FakeClient:
    """Like the SDK's beta.messages.parse. `script(text)` gives the parsed output; `gate(n)` may block call n."""
    def __init__(self, script, gate=None):
        self.script, self.gate, self.requests = script, gate, []
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(parse=self.parse))

    def parse(self, **kw):
        self.requests.append(kw)
        if self.gate:
            self.gate(len(self.requests))
        return types.SimpleNamespace(parsed_output=self.script(kw["messages"][0]["content"]), stop_reason="end_turn",
                                     usage=types.SimpleNamespace(input_tokens=1000, output_tokens=100))


def claude_session(client, **ctx):
    s = AmbientSession("synthetic-review", claude.ClaudeExtractor(client=client, model="test-model"), EncounterContext(**ctx))
    s.give_consent("patient", "verbal")
    return s


def rule_session():
    s = AmbientSession("synthetic-review", RuleExtractor())
    s.give_consent("patient", "verbal")
    return s


def one_shot(*lines):
    segs = [{"id": f"s{i}", "speaker": sp, "text": t, "start_ms": i * 3000, "final": True} for i, (sp, t) in enumerate(lines)]
    return process(TranscriptInput(schema_version="1.0", encounter_id="synthetic-review", segments=segs))


def in_thread(fn):
    box = {}

    def run():
        try:
            box["value"] = fn()
        except BaseException as exc:          # noqa: BLE001 - the test inspects it
            box["error"] = exc
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, box


# ================================================================================================ 1. consent + concurrency

def _blocking_two_batch_client(started: threading.Event, release: threading.Event):
    def script(text):
        return claude.PBatch(facts=[pfact(r, "macula has drusen", "exam_finding", structure="macula", value="drusen", eye="OS")
                                    for r in refs(text)], signals=[])

    def gate(n):
        if n == 1:
            started.set()
            assert release.wait(WAIT)
    return FakeClient(script, gate)


@pytest.mark.parametrize("action", ["withdraw_consent", "discard"])
def test_withdrawal_during_multi_batch_extraction_stops_and_discards(monkeypatch, action):
    monkeypatch.setattr(claude, "BATCH", 1)                     # two utterances = two provider requests
    started, release = threading.Event(), threading.Event()
    client = _blocking_two_batch_client(started, release)
    s = claude_session(client)
    s.ingest([seg(1, "physician", "Left macula has drusen."), seg(2, "physician", "Right macula has drusen.")])
    t, box = in_thread(s.draft)
    assert started.wait(WAIT)                                   # request 1 is in flight
    done = threading.Event()
    w, wbox = in_thread(lambda: (getattr(s, action)(), done.set()))
    assert done.wait(WAIT), "withdrawal waited for the provider call (lock held across the network call)"
    release.set()
    t.join(WAIT)
    assert not t.is_alive()
    assert isinstance(box.get("error"), DraftInvalidated), box   # no draft returned
    assert "value" not in box
    assert len(client.requests) == 1                            # no second provider request after withdrawal
    assert s.cache == {}                                        # the cleared cache was not repopulated
    assert s.store.segments == {}
    with pytest.raises(ConsentError):
        s.draft()


def test_withdrawal_while_rule_extraction_runs_returns_nothing():
    started, release = threading.Event(), threading.Event()

    class Slow(RuleExtractor):
        def extract_many(self, todo, all_utts, usage, should_stop=None):
            out = {}
            for n, u in enumerate(todo):
                if should_stop():
                    raise __import__("app.ambient.extractors", fromlist=["Cancelled"]).Cancelled()
                if n == 0:
                    started.set()
                    assert release.wait(WAIT)
                out[u.key] = rules.extract(u.speaker, u.text)
            return out
    s = AmbientSession("synthetic-review", Slow())
    s.give_consent("patient", "verbal")
    s.ingest([seg(1, "physician", "Left macula has drusen."), seg(2, "physician", "Right macula has drusen.")])
    t, box = in_thread(s.draft)
    assert started.wait(WAIT)
    s.withdraw_consent()
    release.set()
    t.join(WAIT)
    assert isinstance(box.get("error"), DraftInvalidated) and s.cache == {}


def test_result_of_running_request_is_thrown_away_even_without_a_cancel_hook():
    """An extractor that ignores should_stop: its finished result must still be discarded."""
    started, release = threading.Event(), threading.Event()

    class Deaf(RuleExtractor):
        def extract_many(self, todo, all_utts, usage):          # old interface, no should_stop
            started.set()
            assert release.wait(WAIT)
            return {u.key: rules.extract(u.speaker, u.text) for u in todo}
    s = AmbientSession("synthetic-review", Deaf())
    s.give_consent("patient", "verbal")
    s.ingest([seg(1, "physician", "Left macula has drusen.")])
    t, box = in_thread(s.draft)
    assert started.wait(WAIT)
    s.discard()
    release.set()
    t.join(WAIT)
    assert isinstance(box.get("error"), DraftInvalidated) and s.cache == {}


def test_draft_still_works_after_pause_during_extraction():
    """Pause is not withdrawal: the transcript recorded with consent may still be drafted."""
    started, release = threading.Event(), threading.Event()
    client = _blocking_two_batch_client(started, release)
    s = claude_session(client)
    s.ingest([seg(1, "physician", "Left macula has drusen.")])
    t, box = in_thread(s.draft)
    assert started.wait(WAIT)
    s.pause()
    release.set()
    t.join(WAIT)
    assert box["value"].scribe_result.findings.macula_os == "drusen"


# ================================================================================================ 2. transcript revisions

def test_correction_during_extraction_is_not_labelled_with_the_new_revision():
    """Left -> right correction arrives while the extractor works on the left-eye text."""
    started, release = threading.Event(), threading.Event()
    calls = []

    class Slow(RuleExtractor):
        def extract_many(self, todo, all_utts, usage, should_stop=None):
            calls.append([u.text for u in todo])
            if len(calls) == 1:
                started.set()
                assert release.wait(WAIT)
            return {u.key: rules.extract(u.speaker, u.text) for u in todo}
    s = AmbientSession("synthetic-review", Slow())
    s.give_consent("patient", "verbal")
    s.ingest([seg(1, "physician", "Left macula has drusen.", revision=1)])
    t, box = in_thread(s.draft)
    assert started.wait(WAIT)
    s.ingest([seg(1, "physician", "Right macula has drusen.", revision=2)])
    release.set()
    t.join(WAIT)
    d = box["value"]
    f = d.scribe_result.findings
    assert f.macula_od == "drusen" and f.macula_os is None          # the corrected eye, not the old one
    assert d.processing.transcript_revision == s.store.revision
    assert d.processing.regenerations == 1
    assert calls == [["Left macula has drusen."], ["Right macula has drusen."]]


def test_transcript_that_never_settles_fails_retryably():
    s = None

    class Moving(RuleExtractor):
        n = 0

        def extract_many(self, todo, all_utts, usage, should_stop=None):
            Moving.n += 1
            s.ingest([seg(1, "physician", f"Left macula has drusen {Moving.n}.", revision=Moving.n + 1)])
            return {u.key: rules.extract(u.speaker, u.text) for u in todo}
    s = AmbientSession("synthetic-review", Moving())
    s.give_consent("patient", "verbal")
    s.ingest([seg(1, "physician", "Left macula has drusen.", revision=1)])
    with pytest.raises(AmbientError) as e:
        s.draft()
    assert e.value.kind == "transcript_changed" and e.value.retryable


def test_versioned_stale_retry_never_overwrites_newer_correction():
    s = rule_session()
    assert s.ingest([seg(1, "physician", "Left macula has drusen.", revision=1)])["added"] == 1
    assert s.ingest([seg(1, "physician", "Right macula has drusen.", revision=2)])["replaced"] == 1
    assert s.ingest([seg(1, "physician", "Left macula has drusen.", revision=1)])["stale"] == 1   # delayed retry
    f = s.draft().scribe_result.findings
    assert f.macula_od == "drusen" and f.macula_os is None


def test_out_of_order_revisions_keep_the_highest():
    s = rule_session()
    s.ingest([seg(1, "physician", "Right macula has drusen.", revision=2)])
    assert s.ingest([seg(1, "physician", "Left macula has drusen.", revision=1)])["stale"] == 1
    assert s.draft().scribe_result.findings.macula_od == "drusen"


def test_equal_revision_with_different_words_is_a_blocking_conflict():
    s = rule_session()
    s.ingest([seg(1, "physician", "Right macula has drusen.", revision=3)])
    assert s.ingest([seg(1, "physician", "Left macula has drusen.", revision=3)])["conflict"] == 1
    d = s.draft()
    assert d.scribe_result.findings.macula_od == "drusen" and d.scribe_result.findings.macula_os is None
    iss = [i for i in d.uncertainties if i.kind == "transcript_revision"]
    assert iss and iss[0].blocking
    assert any(r.field == iss[0].field for r in d.scribe_result.review)
    assert any(i.reason == "conflict" for i in d.ignored_segments)


def test_unversioned_delayed_retry_of_an_older_final_text_is_stale():
    s = rule_session()
    s.ingest([seg(1, "physician", "Left macula has drusen.")])
    assert s.ingest([seg(1, "physician", "Right macula has drusen.")])["replaced"] == 1
    assert s.ingest([seg(1, "physician", "Left macula has drusen.")])["stale"] == 1
    d = s.draft()
    assert d.scribe_result.findings.macula_od == "drusen" and d.scribe_result.findings.macula_os is None
    # the unversioned replacement itself is reported, not silent
    assert any(i.kind == "transcript_revision" and not i.blocking for i in d.uncertainties)


def test_unversioned_copy_after_versioned_one_is_held_back():
    s = rule_session()
    s.ingest([seg(1, "physician", "Right macula has drusen.", revision=2)])
    assert s.ingest([seg(1, "physician", "Left macula has drusen.")])["conflict"] == 1
    assert s.draft().scribe_result.findings.macula_os is None


def test_duplicate_delivery_and_provisional_corrections():
    s = rule_session()
    x = seg(1, "physician", "Left macula has drusen.", revision=2)
    assert s.ingest([x, x])["duplicate"] == 1
    # a provisional copy (even with a higher revision) never replaces the final text
    assert s.ingest([seg(1, "physician", "Right macula has", revision=3, final=False)])["stale"] == 1
    # a provisional correction is not used until its final version arrives
    s.ingest([seg(2, "physician", "Sorry, right macula", final=False, corrects="1")])
    d = s.draft()
    assert d.scribe_result.findings.macula_os == "drusen"
    assert any(i.reason == "provisional" for i in d.ignored_segments)
    s.ingest([seg(2, "physician", "Right macula has drusen.", final=True, corrects="1")])
    f = s.draft().scribe_result.findings
    assert f.macula_od == "drusen" and f.macula_os is None


def test_input_1_1_accepted_and_1_0_unchanged():
    TranscriptInput(schema_version="1.1", encounter_id="x", segments=[seg(1, "physician", "Hi.", revision=0)])
    TranscriptInput(schema_version="1.0", encounter_id="x", segments=[seg(1, "physician", "Hi.")])
    with pytest.raises(Exception):
        TranscriptInput(schema_version="2.0", encounter_id="x")


# ================================================================================================ 3. procedures + imaging

NOT_DONE = [
    "No injection was performed in the left eye today.",
    "We did not inject Eylea into the right eye today.",
    "We may inject Eylea OD today if the OCT is worse.",
    "If the OCT shows fluid, we should discuss treatment.",
    "The patient declined the injection in the right eye today.",
    "We canceled the YAG capsulotomy for the left eye today.",
    "We deferred the right eye injection until next month.",
    "We discussed SLT for the left eye.",
    "We injected the right eye last month.",
    "We will inject the left eye next week.",
    "Should the pressure stay high, we could do SLT in the right eye.",
    "We did not get an OCT today.",
    "The OCT could not be done today.",
    "We will repeat the OCT of the left eye next visit.",
    "Last year the OCT showed fluid in the left eye.",
    "Unless the OCT is dry, we will inject the right eye.",
]


@pytest.mark.parametrize("text", NOT_DONE)
def test_nothing_completed_or_interpreted_means_no_billing(text):
    d = one_shot(("physician", text))
    b = d.scribe_result.billing
    assert b.procedures == [] and b.diagnostics == [], (text, b)
    assert not [f for f in d.facts if f.category == "procedure" and f.temporality == "completed"]
    assert not [f for f in d.facts if f.category == "imaging_interpretation" and f.temporality == "current"]


@pytest.mark.parametrize("text,code,mod", [
    ("I injected Eylea in the right eye today, no complications.", "67028", "RT"),
    ("Injection given in the left eye today, it went well.", "67028", "LT"),
    ("We did the YAG capsulotomy on the left eye today.", "66821", "LT"),
    ("SLT was performed in the right eye today.", "65855", "RT"),
])
def test_completed_procedures_still_billed(text, code, mod):
    b = one_shot(("physician", text)).scribe_result.billing
    assert [(p.code, p.modifiers) for p in b.procedures] == [(code, [mod])]


@pytest.mark.parametrize("text,code", [
    ("Today's OCT of the left eye shows subretinal fluid.", "92134"),
    ("The visual field today is stable compared with last year.", "92083"),
    ("The OCT of the optic nerve shows thinning of the RNFL in the right eye.", "92133"),
])
def test_real_interpretations_still_billed(text, code):
    assert [c.code for c in one_shot(("physician", text)).scribe_result.billing.diagnostics] == [code]


@pytest.mark.parametrize("text,codes", [
    ("We injected the right eye today, but not the left eye.", [("67028", ["RT"])]),
    ("We injected the right eye today, and if the left eye gets worse we will inject it too.", [("67028", ["RT"])]),
    ("If the left eye leaks we may inject it; the right eye was injected today.", [("67028", ["RT"])]),
    ("The right eye was injected today. The left eye was not injected.", [("67028", ["RT"])]),
    ("We did not inject the right eye today, but the left eye was injected.", [("67028", ["LT"])]),
])
def test_mixed_statements_bill_only_the_treated_eye(text, codes):
    d = one_shot(("physician", text))
    assert [(p.code, p.modifiers) for p in d.scribe_result.billing.procedures] == codes
    assert all(not (f.temporality == "completed" and f.eye == "OU") for f in d.facts)


def test_billing_gate_rechecks_the_words_even_if_the_extractor_mislabels():
    """Defence in depth: an extractor that labels a negated sentence 'completed' still produces no code."""
    class Wrong(RuleExtractor):
        def extract_many(self, todo, all_utts, usage, should_stop=None):
            out = {}
            for u in todo:
                out[u.key] = rules.Extraction([rules.RawFact("procedure", 0, len(u.text), u.text, field="intravitreal injection",
                                                             value="intravitreal injection", eye="OS", temporality="completed")],
                                              rules.Signals())
            return out
    s = AmbientSession("synthetic-review", Wrong())
    s.give_consent("patient", "verbal")
    s.ingest([seg(1, "physician", "No injection was performed in the left eye today.")])
    assert s.draft().scribe_result.billing.procedures == []


# ================================================================================================ 4. provider grounding

def _provider_draft(lines, facts_for, signals_for=None):
    def script(text):
        r = refs(text)
        return claude.PBatch(facts=facts_for(r), signals=(signals_for(r) if signals_for else []))
    s = claude_session(FakeClient(script))
    s.ingest([seg(i + 1, sp, t) for i, (sp, t) in enumerate(lines)])
    return s.draft()


def _held(d, reason_part):
    return [q for q in d.quarantined_facts if any(reason_part in r for r in q.reasons)]


def test_reported_case_drusen_quoted_but_normal_claimed():
    d = _provider_draft([("physician", "Left macula has drusen.")], lambda r: [
        pfact(r[0], "Left macula has drusen", "exam_finding", structure="macula", value="normal", eye="OS")])
    assert d.scribe_result.findings.macula_os is None
    assert _held(d, "value words not in the quote")
    iss = [i for i in d.uncertainties if i.kind == "unsupported_fact"]
    assert iss and iss[0].blocking and "normal" in iss[0].message
    assert any(r.field == iss[0].field for r in d.scribe_result.review)
    assert d.processing.facts_quarantined == 1


@pytest.mark.parametrize("line,fact,reason", [
    ("Right macula has drusen.", dict(quote="Right macula has drusen", category="exam_finding", structure="macula",
                                      value="drusen", eye="OS"), "eye OS but the words say OD"),
    ("No hemorrhage in the left macula.", dict(quote="No hemorrhage in the left macula", category="exam_finding",
                                               structure="macula", value="hemorrhage", eye="OS"), "negate"),
    ("Left macula has a hemorrhage.", dict(quote="Left macula has a hemorrhage", category="exam_finding", structure="macula",
                                           value="hemorrhage", eye="OS", certainty="negated"), "not negated"),
    ("Left lens is clear.", dict(quote="Left lens is clear", category="exam_finding", structure="macula", value="clear",
                                 eye="OS"), "not named"),
    ("Pressure is 18 in the right eye.", dict(quote="Pressure is 18 in the right eye", category="measurement", measure="iop",
                                              value="21", eye="OD"), "measurement value"),
    ("Continue latanoprost at night in both eyes.", dict(quote="Continue latanoprost at night", category="prescription",
                                                         med_name="timolol", med_action="continue", eye="OU"), "drug name"),
    ("Continue latanoprost at night in both eyes.", dict(quote="Continue latanoprost at night", category="prescription",
                                                         med_name="latanoprost", med_action="continue",
                                                         med_sig="twice daily", eye="OU"), "dose/frequency"),
    ("Continue latanoprost at night in both eyes.", dict(quote="Continue latanoprost at night", category="medication",
                                                         med_name="latanoprost", med_action="stop", eye="OU"), "stop not stated"),
    ("We may inject Eylea OD today if the OCT is worse.", dict(quote="inject Eylea OD today", category="procedure",
                                                               value="intravitreal injection", eye="OD",
                                                               temporality="completed"), "conditional"),
    ("No injection was performed in the left eye today.", dict(quote="injection was performed in the left eye today",
                                                                category="procedure", value="intravitreal injection",
                                                                eye="OS", temporality="completed"), "not done"),
    ("If the OCT shows fluid, we should discuss treatment.", dict(quote="the OCT shows fluid", category="imaging_interpretation",
                                                                  value="OCT shows fluid", temporality="current"), "conditional"),
    ("Last year the OCT showed fluid in the left eye.", dict(quote="the OCT showed fluid in the left eye",
                                                             category="imaging_interpretation", value="OCT showed fluid",
                                                             eye="OS", temporality="current"), "past"),
    ("The right eye has drusen.", dict(quote="The right eye has drusen", category="assessment",
                                       value="wet macular degeneration", eye="OD"), "value words"),
])
def test_adversarial_provider_values_are_quarantined(line, fact, reason):
    q = fact.pop("quote")
    cat = fact.pop("category")
    d = _provider_draft([("physician", line)], lambda r: [pfact(r[0], q, cat, **fact)])
    assert _held(d, reason), [x.reasons for x in d.quarantined_facts]
    assert not [f for f in d.facts if f.category == cat]
    b = d.scribe_result.billing
    assert b.procedures == [] and b.diagnostics == [] and d.scribe_result.medications == []


def test_invented_eye_is_removed_not_trusted():
    d = _provider_draft([("physician", "Macula has drusen.")], lambda r: [
        pfact(r[0], "Macula has drusen", "exam_finding", structure="macula", value="drusen", eye="OD")])
    f = [x for x in d.facts if x.category == "exam_finding"][0]
    assert f.eye is None and any("removed" in n for n in f.notes)
    assert d.scribe_result.findings.macula_od is None
    assert any(i.kind == "laterality" for i in d.uncertainties)
    assert d.processing.eye_labels_removed == 1


def test_invented_signals_are_ignored():
    def signals(r):
        return [claude.PSignal(ref=r[0], focus_eye="OS", eye_correction=None, corrects_previous=False,
                               question_symptoms=["flashes"], answer=None),
                claude.PSignal(ref=r[1], focus_eye=None, eye_correction=None, corrects_previous=False,
                               question_symptoms=[], answer="no")]
    d = _provider_draft([("physician", "Now the macula, let me look."), ("patient", "Well, it has been a long week.")],
                        lambda r: [], signals)
    assert not [f for f in d.facts if f.category == "symptom"]           # no invented "denies flashes"


def test_supported_provider_facts_still_pass():
    d = _provider_draft([("physician", "Left macula has drusen."), ("physician", "I injected Eylea in the right eye today."),
                         ("physician", "Pressure is 18 in the right eye.")], lambda r: [
        pfact(r[0], "Left macula has drusen", "exam_finding", structure="macula", value="drusen", eye="OS"),
        pfact(r[1], "injected Eylea in the right eye today", "procedure", value="intravitreal injection (Eylea)", eye="OD",
              temporality="completed"),
        pfact(r[2], "Pressure is 18 in the right eye", "measurement", measure="iop", value="18", eye="OD")])
    assert d.quarantined_facts == []
    assert d.scribe_result.findings.macula_os == "drusen"
    assert [(p.code, p.modifiers) for p in d.scribe_result.billing.procedures] == [("67028", ["RT"])]


# ================================================================================================ 5. production restrictions

@pytest.fixture
def production(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.delenv("AMBIENT_PROVIDER", raising=False)


def test_session_without_extractor_refused_in_production(production):
    with pytest.raises(AmbientError) as e:
        AmbientSession("synthetic-prod")
    assert e.value.kind == "not_authorized"


def test_explicit_simulated_extractor_refused_in_production(production):
    with pytest.raises(AmbientError):
        AmbientSession("synthetic-prod", RuleExtractor())


def test_process_refused_in_production(production):
    inp = TranscriptInput(schema_version="1.0", encounter_id="synthetic-prod", segments=[seg(1, "physician", "Hi.")])
    with pytest.raises(AmbientError):
        process(inp)
    with pytest.raises(AmbientError):
        process(inp, RuleExtractor())


def test_restore_refused_in_production(monkeypatch):
    s = rule_session()
    snap = s.snapshot()
    monkeypatch.setenv("APP_MODE", "production")
    with pytest.raises(AmbientError):
        AmbientSession.restore(snap)
    with pytest.raises(AmbientError):
        AmbientSession.restore(snap, RuleExtractor())


def test_router_refuses_simulation_in_production(production):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.ambient.router import make_router
    for factory in (None, RuleExtractor):
        app = FastAPI()
        app.include_router(make_router(**({"extractor_factory": factory} if factory else {})))
        c = TestClient(app)
        r = c.post("/ambient/sessions", json={"encounter_id": "e", "consent_given_by": "patient", "consent_method": "verbal"})
        assert r.status_code == 502 and r.json()["detail"]["error"] == "not_authorized"
        r = c.post("/ambient/process", json={"schema_version": "1.0", "encounter_id": "e", "segments": []})
        assert r.status_code == 502


def test_cli_refuses_simulation_in_production(production, tmp_path, capsys):
    from app.ambient.__main__ import main
    p = tmp_path / "in.json"
    p.write_text('{"schema_version": "1.0", "encounter_id": "synthetic-cli", "segments": []}')
    with pytest.raises(AmbientError):
        main(["process", str(p)])


def test_real_provider_allowed_in_production(production):
    s = AmbientSession("synthetic-prod", claude.ClaudeExtractor(client=FakeClient(lambda t: claude.PBatch(facts=[], signals=[]))))
    assert s.status()["simulated"] is False


# ================================================================================================ 6. natural conversation

def test_review_conversation_vision_and_drusen():
    d = one_shot(("patient", "My vision seems about the same."),
                 ("physician", "The right eye still has those deposits called drusen."),
                 ("physician", "The left macula looks normal."),
                 ("physician", "This is dry AMD in the right eye."),
                 ("physician", "We will order an OCT of the right macula and I want to see you in six months."))
    f = d.scribe_result.findings
    assert "drusen" in f.macula_od and f.macula_os == "normal"
    vs = [x for x in d.facts if x.field == "vision status"]
    assert vs and vs[0].source == "patient_reported" and "unchanged" in vs[0].value
    assert vs[0].id in d.sections.history_of_present_illness and vs[0].id not in d.sections.pertinent_positives
    assert d.scribe_result.billing.procedures == [] and d.scribe_result.billing.diagnostics == []


@pytest.mark.parametrize("lines,check", [
    ([("patient", "Honestly my eyesight is a little worse lately.")],
     lambda d: any(x.field == "vision status" and "worse" in x.value for x in d.facts)),
    ([("patient", "I think my sight has gotten better since the drops.")],
     lambda d: any(x.field == "vision status" and "better" in x.value for x in d.facts)),
    ([("physician", "The left eye has some drusen too.")], lambda d: d.scribe_result.findings.macula_os is not None),
    ([("physician", "No drusen in the right eye.")],
     lambda d: any(x.field == "macula_od" and x.certainty == "negated" for x in d.facts)),
    # a question or teaching about drusen is not a finding, and the structure is never guessed without an eye
    ([("physician", "Do you know what drusen are?")], lambda d: not [x for x in d.facts if x.category == "exam_finding"]),
    ([("physician", "Drusen can sometimes turn into wet AMD.")],
     lambda d: d.scribe_result.findings.macula_od is None and d.scribe_result.findings.macula_os is None),
    # patient talk about vision without a status word extracts nothing new
    ([("patient", "My vision is why I came.")], lambda d: not [x for x in d.facts if x.field == "vision status"]),
])
def test_natural_variants_without_overreach(lines, check):
    assert check(one_shot(*lines))
