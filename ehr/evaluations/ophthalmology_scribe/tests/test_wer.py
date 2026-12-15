import json

from scribe_eval import dataset, wer


def test_hand_verified_pairs():
    pairs = wer.load_pairs(dataset.DATA / "transcript_pairs.jsonl")
    assert len(pairs) >= 20
    for p in pairs:
        r, h = wer.score_pair(p["ref"], p["hyp"]), p["hand_verified"]
        got = (r["substitutions"], r["deletions"], r["insertions"], r["ref_words"], r["n_critical"], (r["final_clause"] or {}).get("lost"))
        assert got == (h["substitutions"], h["deletions"], h["insertions"], h["ref_words"], h["n_critical"], h["final_clause_lost"]), p["id"]


def test_empty_reference_and_low_wer_hides_critical_change():
    assert wer.score_pair("", "")["wer"] == 0.0
    r = wer.score_pair("", "hello")
    assert r["wer"] is None and r["insertions"] == 1
    r = wer.score_pair("Macula OD flat. Vessels OD normal. Optic nerve OD sharp. Lens OD clear. Cornea OD clear. Pressure OD no 16.", "Macula OD flat. Vessels OD normal. Optic nerve OD sharp. Lens OD clear. Cornea OD clear. Pressure OD 16.")
    assert r["wer"] == 0.05 and r["n_critical"] == 1                    # tiny WER, a negation lost
    agg = wer.score_pairs(wer.load_pairs(dataset.DATA / "transcript_pairs.jsonl"))
    assert agg["pairs_with_critical_change_and_wer_below_20pct"] >= 1 and "not a Whisper" in agg["label"]
