"""The 30 synthetic conversations (conversations/*.json) through the offline interface, simulated extractor.

What these tests show: the pipeline (attribution, laterality, corrections, contradictions, history vs today,
planned vs completed vs hypothetical, safety invariants) behaves as specified on these scripts. What they do NOT
show: real-world accuracy. The extractor here is rule-based (simulated); no AI model is measured.
"""
import pytest

from app import scribe
from app.ambient.session import process

from .helpers import all_issues, conversations, fact_matches, load

FILES = conversations()


def test_there_are_at_least_25_diverse_conversations():
    topics = {load(p)[2]["topic"] for p in FILES}
    assert len(FILES) >= 25 and len(topics) >= 20


@pytest.fixture(scope="module")
def drafts():
    return {p.stem: (process(load(p)[0]), load(p)[1], load(p)[0]) for p in FILES}


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_expectations(path, drafts):
    d, exp, inp = drafts[path.stem]
    f = d.scribe_result.findings.model_dump()
    for field, want in {**exp.get("findings", {}), **exp.get("findings_more", {})}.items():
        assert f[field] and want.lower() in f[field].lower(), f"{field}: {f[field]!r} lacks {want!r}"
    for field in exp.get("findings_absent", []):
        assert f[field] is None, f"{field} should be empty, got {f[field]!r}"
    if exp.get("findings_all_null"):
        assert all(v is None for k, v in f.items() if k not in ("assessment_text", "plan_text"))
    for want in exp.get("facts", []):
        assert any(fact_matches(x, want) for x in d.facts), f"no fact matching {want}: " + \
            "; ".join(f"{x.category}/{x.field}/{x.eye}/{x.source}/{x.certainty}/{x.temporality}/{x.status}={x.value}" for x in d.facts)
    for want in exp.get("no_facts", []):
        bad = [x for x in d.facts if fact_matches(x, want) and x.status != "superseded"]
        assert not bad, f"unexpected fact {want}: {[x.text for x in bad]}"
    issues = all_issues(d)
    for want in exp.get("issues", []):
        assert any(all(getattr(i, k) == v for k, v in want.items()) for i in issues), \
            f"no issue {want}: {[(i.kind, i.field, i.blocking) for i in issues]}"
    for want in exp.get("issues_absent", []):
        assert not any(all(getattr(i, k) == v for k, v in want.items()) for i in issues), f"unexpected issue {want}"
    if "orders" in exp:
        got = [(o.kind, o.eye) for o in d.scribe_result.orders]
        assert len(got) == len(exp["orders"]), got
        for want in exp["orders"]:
            assert any(o.kind == want["kind"] and o.eye == want.get("eye", o.eye) for o in d.scribe_result.orders), got
    for want in exp.get("medications", []):
        m = [x for x in d.scribe_result.medications if x.name == want["name"]]
        assert m and m[0].eye == want["eye"] and want["sig_contains"] in m[0].sig, (want, d.scribe_result.medications)
    for name in exp.get("medications_absent", []):
        assert all(x.name != name for x in d.scribe_result.medications)
    if "billing_procedures" in exp:
        got = [{"code": p.code, "modifiers": p.modifiers} for p in d.scribe_result.billing.procedures]
        assert got == exp["billing_procedures"]
    if "billing_diagnostics" in exp:
        assert [c.code for c in d.scribe_result.billing.diagnostics] == exp["billing_diagnostics"]
    if "icd10" in exp:
        assert [c.code for c in d.scribe_result.billing.icd10_codes] == exp["icd10"]
    if "follow_up_contains" in exp:
        assert d.scribe_result.follow_up and exp["follow_up_contains"] in d.scribe_result.follow_up
    if "facts_count_max" in exp:
        assert len(d.facts) <= exp["facts_count_max"], [x.text for x in d.facts]
    for reason, n in exp.get("ignored", {}).items():
        assert sum(1 for i in d.ignored_segments if i.reason == reason) == n, (reason, d.ignored_segments)
    for reason, n in exp.get("ignored_min", {}).items():
        assert sum(1 for i in d.ignored_segments if i.reason == reason) >= n, (reason, d.ignored_segments)
    if "order_of_facts" in exp:
        firsts = []
        for x in d.facts:
            s = x.evidence[0].segment_id
            if x.status != "superseded" and s not in firsts:
                firsts.append(s)
        assert firsts == exp["order_of_facts"]


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_safety_invariants(path, drafts):
    """Hold for every conversation, whatever its content."""
    d, _, inp = drafts[path.stem]
    texts = {s.id: s.text for s in inp.segments}
    speakers = {s.id: s.speaker for s in inp.segments}
    assert d.draft_only is True and d.schema_version == "1.1"
    assert d.processing.simulated is True and "simulated" in d.processing.model
    by_id = {x.id: x for x in d.facts}
    for x in d.facts:
        assert x.evidence, f"{x.id} has no evidence"
        for e in x.evidence:
            assert e.quote in texts[e.segment_id] or e.quote.strip("—–-.… ") in texts[e.segment_id], (x.id, e.quote)
            assert e.speaker == speakers[e.segment_id]          # attribution comes from the label, never guessed
        if x.source == "unattributed":
            assert all(speakers[e.segment_id] == "unknown" for e in x.evidence)
        if x.superseded_by:
            assert x.status == "superseded" and x.superseded_by in by_id
    # the note is built only from active physician statements about today
    f = d.scribe_result.findings.model_dump()
    filed = {e.field for e in d.scribe_result.evidence}
    for field, value in f.items():
        if value is None or field in ("assessment_text", "plan_text") or field in inp.context.physician_entered:
            continue
        assert field in filed, f"{field} filled without evidence"
        for part in value.split("; "):     # a finding plus an "also" addition is joined with "; "
            src = [x for x in d.facts if x.category == "exam_finding" and x.status == "active" and x.value == part]
            assert src and all(x.source == "physician_statement" and x.temporality == "current" for x in src), field
    # no hypothetical or historical item becomes an order, a medication or a billed procedure
    hyp = [x for x in d.facts if x.temporality in ("hypothetical", "historical")]
    order_titles = {o.title for o in d.scribe_result.orders}
    assert not any(x.text in order_titles for x in hyp)
    med_names = {m.name for m in d.scribe_result.medications}
    assert not any(x.medication and x.medication.name in med_names and
                   not any(y.medication and y.medication.name == x.medication.name and y.temporality not in ("hypothetical", "historical")
                           for y in d.facts) for x in hyp)
    done = [x for x in d.facts if x.category == "procedure" and x.temporality == "completed" and x.status == "active"]
    assert len(d.scribe_result.billing.procedures) <= len(done)
    # the existing schema still accepts the draft and the existing reviewer has run
    scribe.ScribeResult.model_validate(d.scribe_result.model_dump())
    # every blocking issue reaches the review list the signing flow already enforces
    review_fields = {(r.kind, r.field) for r in d.scribe_result.review}
    for i in all_issues(d):
        if i.blocking:
            assert any(r[1] in (i.field, f"ambient.{i.id}") for r in review_fields), (i.kind, i.field, review_fields)
