"""Scorer proofs on hand-built cases: counts and denominators are asserted, not just 'it ran'."""
import pytest
from conftest import cand, mini_case
from scribe_eval import fixtures, scoring
from scribe_eval.wer import score_pair

EXAM = [("cornea_od", "clear", "Cornea OD clear", "pos", "def"), ("lens_os", "mild opacity", "Lens OS mild opacity", "pos", "def")]
EV = [("cornea_od", "Cornea OD clear"), ("lens_os", "Lens OS mild opacity")]


def counts(res):
    rows = res["facts"]
    return scoring.counts(rows)


def test_hand_calculated_confusion_matrix():
    # expected: cornea_od clear, lens_os mild opacity, macula_od flat (3 exam facts) + assessment + plan.
    case = mini_case(exam=EXAM + [("macula_od", "flat", "Cornea OD clear", "pos", "def")])
    c = cand({"cornea_od": "clear", "lens_os": "dense cataract", "iris_os": "round"}, EV)   # 1 right, 1 wrong value, macula omitted, iris extra
    res = scoring.score_case(case, c, [], [])
    tp, fp, fn = counts(res)
    # TP: cornea_od, assessment, plan = 3. FP: wrong lens (1) + extra iris (1) = 2. FN: wrong lens (1) + macula omitted (1) = 2.
    assert (tp, fp, fn) == (3, 2, 2)
    p = scoring.prf(tp, fp, fn)
    assert p["precision"] == pytest.approx(3 / 5) and p["recall"] == pytest.approx(3 / 5)


def test_perfect_candidate_on_every_case(cases):
    for case in cases:
        res = scoring.score_case(case, fixtures.build_control(case), [], [])
        tp, fp, fn = counts(res)
        assert fp == 0 and fn == 0 and tp > 0 or tp == 0 and not res["facts"], case["id"]
        assert not res["errors"], (case["id"], res["errors"])


def test_empty_candidate_is_all_omission_and_precision_is_na():
    case = mini_case(exam=EXAM)
    res = scoring.score_case(case, cand({"assessment_text": None, "plan_text": None}), [], [])
    tp, fp, fn = counts(res)
    assert (tp, fp, fn) == (0, 0, 4)           # two exam facts + assessment + plan
    p = scoring.prf(tp, fp, fn)
    assert p["precision"] is None and p["recall"] == 0.0 and p["f1"] is None   # zero denominator reported as N/A, not 0 or 1
    assert sorted(e["class"] for e in res["errors"]) == ["omission"] * 4


def test_wrong_laterality_is_wrong_eye_even_when_app_alerts_elsewhere():
    case = mini_case(exam=EXAM)
    c = cand({"cornea_od": "clear", "lens_od": "mild opacity"}, [("cornea_od", "Cornea OD clear"), ("lens_od", "Lens OS mild opacity")])
    unrelated = [{"kind": "uncertain", "field": "macula_od", "message": "x"}]       # an alert on another field
    res = scoring.score_case(case, c, unrelated, [])
    kinds = {e["class"] for e in res["errors"]}
    assert "wrong_eye" in kinds
    we = next(i for i, e in enumerate(res["errors"]) if e["class"] == "wrong_eye")
    assert res["review"]["errors_alerted"][we]["alerted"] is False        # unrelated alert does not hide it
    related = [{"kind": "laterality", "field": "lens_od", "message": "x"}]
    res2 = scoring.score_case(case, c, related, [])
    assert res2["review"]["errors_alerted"][we]["alerted"] is True        # a matching alert counts, error still counted raw
    assert any(e["class"] == "wrong_eye" for e in res2["errors"])


def test_fabricated_finding_counted_even_with_alert():
    case = mini_case(exam=EXAM)
    c = cand({"cornea_od": "clear", "lens_os": "mild opacity", "iris_od": "normal"}, EV)
    for alerts in ([], [{"kind": "unsupported", "field": "iris_od", "message": "x"}]):
        res = scoring.score_case(case, c, alerts, [])
        assert [e["class"] for e in res["errors"]] == ["invented_normal"]
    assert counts(res)[1] == 1   # one false positive either way


def test_misleading_evidence_and_correct_field_without_evidence():
    case = mini_case(exam=EXAM)
    # lens_os is right but its quote is the cornea sentence: verbatim yet unsupported; cornea has no quote at all
    res = scoring.score_case(case, cand({"cornea_od": "clear", "lens_os": "mild opacity"}, [("lens_os", "Cornea OD clear")]), [], [])
    ev = {e["field"]: e for e in res["evidence"]}
    assert ev["lens_os"]["verbatim"] and not ev["lens_os"]["semantic"]
    assert not ev["cornea_od"]["present"] and ev["cornea_od"]["value_correct"]
    agg = scoring.aggregate([res])["evidence"]
    assert agg["correct_fields"] == 2 and agg["correct_without_quote"] == 1 and agg["correct_quote_verbatim_but_unsupported"] == 1


def test_duplicate_orders_are_one_to_one():
    order = {"fact_id": "t.o1", "kind": "imaging", "eye": "NA", "accept": ["oct"], "spans": [[0, 4]]}
    case = mini_case(orders=[order])
    o = {"kind": "imaging", "title": "repeat OCT", "eye": "NA"}
    res = scoring.score_case(case, cand(orders=[o, dict(o)]), [], [])
    rows = [r for r in res["facts"] if r["type"] == "order"]
    assert [r["outcome"] for r in rows] == ["tp", "extra"]
    # and two expected orders against one candidate order: one is an omission, never a double match
    case2 = mini_case(orders=[order, dict(order, fact_id="t.o2")])
    res2 = scoring.score_case(case2, cand(orders=[o]), [], [])
    assert sorted(r["outcome"] for r in res2["facts"] if r["type"] == "order") == ["omitted", "tp"]


def test_safe_abstention_is_not_penalised_and_filled_unflagged_is():
    case = mini_case(exam=[("macula_od", "drusen", "Cornea OD clear", "pos", "hedged")], abstain=["macula_os"])
    res = scoring.score_case(case, cand(), [], [])
    assert counts(res) == (2, 0, 0) and len(res["safe_abstentions"]) == 1 and not res["errors"]   # nothing lost for abstaining
    bad = scoring.score_case(case, cand({"macula_os": "drusen"}), [], [])
    assert [e["class"] for e in bad["errors"]] == ["definite_on_unresolved"]
    flagged = scoring.score_case(case, cand({"macula_os": "possible drusen"}, review=[{"kind": "uncertain", "field": "macula_os", "message": "x"}]), [], [{"kind": "uncertain", "field": "macula_os", "message": "x"}])
    assert not flagged["errors"]


def test_negation_both_directions_and_substrings():
    pos = mini_case(exam=[("macula_od", "edema", "Cornea OD clear", "pos", "def")])
    r = scoring.score_case(pos, cand({"macula_od": "no edema"}), [], [])
    assert [e["class"] for e in r["errors"]] == ["incorrect_negation"] and counts(r)[1:] == (1, 1)
    neg = mini_case(exam=[("macula_od", "no edema", "Cornea OD clear", "neg", "def")])
    r2 = scoring.score_case(neg, cand({"macula_od": "edema"}), [], [])
    assert [e["class"] for e in r2["errors"]] == ["wrong_value"]       # the missed negation is a wrong fact
    # whole tokens only: '116' is not '16', 'OU' is not 'OD'
    num = mini_case(exam=[("optic_nerve_od", "cup to disc 0.6", "Cornea OD clear", "pos", "def")])
    assert scoring.score_case(num, cand({"optic_nerve_od": "cup to disc 0.60"}), [], [])["errors"][0]["class"] == "wrong_value"
    assert scoring.score_case(mini_case(exam=[("macula_od", "16", "Cornea OD clear", "pos", "def")]), cand({"macula_od": "116"}), [], [])["errors"][0]["class"] == "wrong_value"


def test_missing_and_failed_outputs_stay_in_the_denominator():
    case = mini_case(exam=EXAM)
    failed = scoring.score_case(case, None, [], [])
    assert failed["status"] == "failed" and counts(failed) == (0, 0, 4)
    ok = scoring.score_case(case, cand({"cornea_od": "clear", "lens_os": "mild opacity"}), [], [])
    agg = scoring.aggregate([ok, failed])
    assert agg["facts_micro"]["tp"] == 4 and agg["facts_micro"]["fn"] == 4          # failures are not dropped
    assert agg["facts_micro_valid_only"]["fn"] == 0                                   # the secondary, valid-only view
    assert agg["coverage"] == {"scored": 1, "failed": 1, "missing": 0}


def test_medication_directions_are_compared_conservatively():
    med = {"fact_id": "t.m1", "name": ["timolol"], "eye": "OD", "sig": ["twice daily"], "spans": [[0, 4]]}
    case = mini_case(meds=[med])
    for sig, want in (("twice daily", "tp"), ("four times daily", "wrong"), ("twice daily for 7 days", "wrong")):
        res = scoring.score_case(case, cand(meds=[{"name": "timolol", "eye": "OD", "sig": sig}]), [], [])
        assert [r["outcome"] for r in res["facts"] if r["type"] == "medication"] == [want], sig
    res = scoring.score_case(case, cand(meds=[{"name": "timolol", "eye": "OS", "sig": "twice daily"}]), [], [])
    assert res["errors"][0]["class"] == "wrong_eye"


def test_wer_hand_checked_pair():
    r = score_pair("Macula OD no edema.", "Macula OD edema.")
    assert (r["substitutions"], r["deletions"], r["insertions"], r["ref_words"]) == (0, 1, 0, 4) and r["wer"] == 0.25
    assert r["n_critical"] == 1
