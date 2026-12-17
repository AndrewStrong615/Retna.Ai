"""Incremental processing and stream mechanics: retries, revisions, out-of-order arrival, late corrections,
provisional text, interrupted sessions. Simulated extractor; synthetic text."""
import random

from app.ambient.contracts import Segment
from app.ambient.session import AmbientSession

from .helpers import conversations, load


class CountingExtractor:
    """Wraps the simulated extractor and records which utterances it was asked to read."""
    name, simulated, needs_deid, model, version, prompt_version = "simulated", True, False, "counting (simulated)", "t", None

    def __init__(self):
        from app.ambient.extractors import RuleExtractor
        self.inner, self.seen = RuleExtractor(), []

    def extract_many(self, todo, all_utts, usage):
        self.seen.append([u.text for u in todo])
        return self.inner.extract_many(todo, all_utts, usage)


def started(extractor=None, context=None):
    s = AmbientSession("synthetic-stream", extractor, context)
    s.give_consent("patient", "verbal")
    return s


def seg(i, sp, text, t, **kw):
    return Segment(id=i, speaker=sp, text=text, start_ms=t, end_ms=t + 2000, **kw)


def comparable(d):
    return (d.scribe_result.model_dump(), [(f.id, f.status, f.value, f.eye) for f in d.facts],
            [(i.kind, i.field) for i in d.uncertainties + d.contradictions + d.omissions + d.attribution])


def test_only_new_utterances_are_extracted():
    ex = CountingExtractor()
    s = started(ex)
    s.ingest([seg("1", "patient", "My right eye is blurry.", 0)])
    d1 = s.draft()
    s.ingest([seg("2", "physician", "Right macula has drusen.", 3000)])
    d2 = s.draft()
    s.ingest([seg("3", "physician", "Dry macular degeneration in the right eye.", 6000)])
    d3 = s.draft()
    assert ex.seen == [["My right eye is blurry."], ["Right macula has drusen."], ["Dry macular degeneration in the right eye."]]
    assert (d1.processing.utterances_extracted, d2.processing.utterances_extracted, d3.processing.utterances_extracted) == (1, 1, 1)
    assert d3.processing.cache_hits == 2
    again = s.draft()
    assert again.processing.utterances_extracted == 0 and comparable(again) == comparable(d3)


def test_incremental_equals_one_shot_for_every_conversation():
    for p in conversations():
        inp, _, _ = load(p)
        one = started(context=inp.context)
        one.ingest(inp.segments)
        full = one.draft()
        inc = started(context=inp.context)
        for sgm in inp.segments:
            inc.ingest([sgm])
            inc.draft()
        assert comparable(inc.draft()) == comparable(full), p.stem


def test_out_of_order_arrival_gives_the_same_draft():
    rng = random.Random(7)
    for p in conversations():
        inp, _, _ = load(p)
        if any(s.start_ms is None for s in inp.segments) or p.stem.endswith("stream_revisions"):
            continue
        a = started(context=inp.context); a.ingest(inp.segments)
        shuffled = list(inp.segments); rng.shuffle(shuffled)
        b = started(context=inp.context); b.ingest(shuffled)
        assert comparable(a.draft()) == comparable(b.draft()), p.stem


def test_retries_are_idempotent():
    s = started()
    x = seg("1", "physician", "Left lens has 2+ nuclear sclerosis.", 0)
    assert s.ingest([x, x, x]) == {"added": 1, "replaced": 0, "duplicate": 2, "stale": 0, "conflict": 0, "rejected": 0}
    d = s.draft()
    assert d.scribe_result.findings.lens_os == "2+ nuclear sclerosis"
    assert sum(1 for i in d.ignored_segments if i.reason == "duplicate") == 2


def test_revision_replaces_text_and_late_provisional_is_stale():
    s = started()
    s.ingest([seg("1", "physician", "Left lens has 2+ nuclear", 0, final=False)])
    assert s.draft().facts == []                       # provisional text never reaches the draft
    s.ingest([seg("1", "physician", "Left lens has 2+ nuclear sclerosis.", 0)])
    s.ingest([seg("1", "physician", "Left lens has 2+ nuclear", 0, final=False)])   # a delayed retry of the old version
    d = s.draft()
    assert d.scribe_result.findings.lens_os == "2+ nuclear sclerosis"
    assert any(i.reason == "stale" for i in d.ignored_segments)


def test_engine_correction_arriving_before_the_segment_it_corrects():
    s = started()
    s.ingest([seg("2", "physician", "Right nerve cup is 0.5.", 1000, corrects="1")])
    s.ingest([seg("1", "physician", "Right nerve cup is 0.4.", 1000)])
    d = s.draft()
    assert d.scribe_result.findings.optic_nerve_od == "cup is 0.5"
    assert not d.contradictions


def test_late_correction_after_stop_is_accepted_new_speech_is_not():
    s = started()
    s.ingest([seg("1", "physician", "Right lens has 3+ nuclear sclerosis.", 0)])
    s.stop()
    counts = s.ingest([seg("1", "physician", "Right lens has 2+ nuclear sclerosis.", 0),
                       seg("9", "physician", "Left lens is clear.", 5000)])
    assert counts["replaced"] == 1 and counts["rejected"] == 1
    d = s.draft()
    assert d.scribe_result.findings.lens_od == "2+ nuclear sclerosis" and d.scribe_result.findings.lens_os is None


def test_interrupted_session_resumes_from_snapshot():
    inp, _, _ = load(conversations()[0])
    s = started(context=inp.context)
    s.ingest(inp.segments[:6])
    snap = s.snapshot()
    assert "audio" not in str(snap.keys())
    r = AmbientSession.restore(snap)
    assert r.state == "paused"                       # a restored session never records until resumed
    assert r.ingest(inp.segments[6:])["rejected"] == len(inp.segments[6:])
    r.resume()
    r.ingest(inp.segments[6:])
    whole = started(context=inp.context); whole.ingest(inp.segments)
    assert comparable(r.draft()) == comparable(whole.draft())


def test_sentence_finished_after_an_interruption_is_joined():
    s = started()
    s.ingest([seg("1", "physician", "The left lens has some—", 0), seg("2", "patient", "Is that bad?", 2000),
              seg("3", "physician", "—cortical changes, nothing urgent.", 4000)])
    d = s.draft()
    lens = [f for f in d.facts if f.field == "lens_os"]
    assert d.scribe_result.findings.lens_os.startswith("some cortical changes")
    assert {e.segment_id for e in lens[0].evidence} == {"1", "3"}


def test_unfinished_sentence_is_flagged_and_blocking():
    s = started()
    s.ingest([seg("1", "physician", "The right cornea has a small...", 0), seg("2", "family", "Can he drive?", 2000)])
    d = s.draft()
    inc = [i for i in d.uncertainties if i.kind == "incomplete"]
    assert inc and inc[0].blocking and inc[0].field == "cornea_od"


def test_low_asr_confidence_is_flagged():
    s = started()
    s.ingest([seg("1", "physician", "Right macula has a small hemorrhage.", 0, confidence=0.41)])
    d = s.draft()
    assert any(i.kind == "low_confidence" and i.blocking for i in d.uncertainties)
