"""Dataset integrity: sizes, splits, near-duplicates, sealing, hashes, labels."""
import json

from ambient_eval import dataset, schema

DEV, HELD = dataset.load("dev"), dataset.load("heldout")


def test_sizes_and_integrity():
    assert len(DEV) + len(HELD) >= 100
    assert dataset.integrity(DEV, HELD) == []
    assert dataset.file_hashes_ok() == []


def test_no_near_duplicates_across_splits():
    s = dataset.max_similarities(DEV, HELD)
    assert s["max_cross_split_jaccard"] <= 0.20 and s["max_within_split_jaccard"] <= 0.35


def test_every_specialty_and_complexity_in_both_splits():
    for rows in (DEV, HELD):
        assert {r["specialty"] for _, r in rows} == set(schema.SPECIALTIES)
        assert {r["complexity"] for _, r in rows} == set(schema.COMPLEXITY)


def test_references_are_labeled_synthetic_and_pending_review():
    for _, r in DEV + HELD:
        assert r["synthetic"] is True and "pending" in r["review_status"]


def test_heldout_is_sealed_with_canary_and_commitment():
    raw = (dataset.DATA / "heldout.sealed").read_text(encoding="utf-8")
    assert "heldout" not in raw.split("\n", 3)[-1][:200]   # body is not plain JSON
    plain = json.dumps([c for c, _ in HELD])
    assert "amb-h-" in plain
    assert dataset.CANARY not in raw                       # not readable without unsealing
    assert dataset.unseal(raw)["canary"] == dataset.CANARY
    assert dataset.manifest()["heldout_plaintext_commitment_sha256"]


def test_conversations_follow_shared_input_format():
    for c, _ in DEV + HELD:
        assert schema.check_conversation(c) == []
        assert set(c) >= {"schema_version", "encounter_id", "segments"}
        for s in c["segments"]:
            assert set(s) == {"id", "speaker", "text", "start_ms", "end_ms", "final"}
