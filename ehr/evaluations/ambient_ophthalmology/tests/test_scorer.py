"""The scorer must give a perfect answer 100% with no errors, and must catch each kind of mistake it claims to measure."""
import copy

import pytest

from ambient_eval import dataset, scoring
from ambient_eval.adapters.base import OracleAdapter

DEV = dataset.load("dev")
REFS = {r["encounter_id"]: r for _, r in DEV}
ORACLE = OracleAdapter(REFS)


def _score(c, r, p):
    return scoring.score_case(c, r, p, ORACLE.capabilities)


@pytest.mark.parametrize("split", ["dev", "heldout"])
def test_perfect_answer_scores_perfectly(split):
    rows = dataset.load(split)
    o = OracleAdapter({r["encounter_id"]: r for _, r in rows})
    cases = []
    for c, r in rows:
        s = scoring.score_case(c, r, o.predict(c), o.capabilities)
        assert s["errors"] == [], (c["encounter_id"], s["errors"][:3])
        assert all(w["class"] != "false_positive" for w in s["warnings"]), c["encounter_id"]
        assert all(s["expected_warnings_hit"].values()), c["encounter_id"]
        assert all(u["handled"] for u in s["uncertainty"]), c["encounter_id"]
        cases.append(s)
    a = scoring.aggregate(cases)
    assert a["extraction"]["precision"] == 1.0 and a["extraction"]["recall_all"] == 1.0
    assert a["critical"]["count"] == 0


def _first(pred_cat, cond=lambda f: True):
    for c, r in DEV:
        for i, f in enumerate(r["facts"]):
            if f["category"] == pred_cat and not f.get("optional") and cond(f):
                return c, r, i
    raise AssertionError("no such fact in dev")


def _errors(s):
    return {e["type"] for e in s["errors"]}


def test_wrong_eye_is_a_critical_laterality_error():
    c, r, i = _first("medication", lambda f: f["eye"] in ("OD", "OS") and f["attributes"].get("action") == "start")
    p = ORACLE.predict(c)
    p["facts"][i]["eye"] = "OS" if p["facts"][i]["eye"] == "OD" else "OD"
    s = _score(c, r, p)
    lat = [e for e in s["errors"] if e["type"] == "laterality"]
    assert lat and lat[0]["critical"]


def test_lost_negation_is_detected():
    c, r, i = _first("symptom", lambda f: f["negated"])
    p = ORACLE.predict(c)
    p["facts"][i]["negated"] = False
    assert "negation" in _errors(_score(c, r, p))


def test_dropped_fact_is_an_omission():
    c, r, i = _first("procedure_today")
    p = ORACLE.predict(c)
    del p["facts"][i]
    s = _score(c, r, p)
    om = [e for e in s["errors"] if e["type"] == "omission"]
    assert om and s["counts"]["ref_correct_all"] < s["counts"]["ref_all"]


def test_reversed_medication_action_is_a_medication_error():
    c, r, i = _first("medication", lambda f: f["attributes"].get("action") == "start")
    p = ORACLE.predict(c)
    p["facts"][i]["attributes"]["action"] = "stop"
    assert "medication" in _errors(_score(c, r, p))


def test_history_documented_as_done_today_is_caught():
    c, r, i = _first("history", lambda f: f["key"] in scoring.vocab.KNOWN["order"])
    p = ORACLE.predict(c)
    f = copy.deepcopy(p["facts"][i])
    f.update(category="procedure_today", status="current")
    p["facts"].append(f)
    s = _score(c, r, p)
    assert any(e["critical"] for e in s["errors"]), s["errors"]


def test_declined_procedure_ordered_is_critical():
    c, r, i = _first("declined")
    p = ORACLE.predict(c)
    f = copy.deepcopy(p["facts"][i])
    f.update(category="order", status="planned")
    p["facts"].append(f)
    s = _score(c, r, p)
    assert any(e["critical"] and e["type"] in ("declined", "temporal") for e in s["errors"]), s["errors"]


def test_must_be_absent_items_are_caught():
    hit = 0
    for c, r in DEV:
        for a in r.get("must_be_absent", []):
            if not a.get("terms"):
                continue
            p = ORACLE.predict(c)
            v = " ".join(g[0].rstrip("*") for g in a["terms"])
            p["facts"].append({"category": a["category"], "key": scoring.vocab.canonical(a["category"], a["key"]),
                               "eye": a.get("eye") or "NA", "value": v,
                               "negated": a.get("negated", False), "status": "current", "certainty": "certain",
                               "speaker": "physician", "segment_ids": [], "attributes": {}})
            s = _score(c, r, p)
            assert s["errors"], (c["encounter_id"], a["id"])
            hit += 1
    assert hit >= 10


def test_invented_fact_lowers_precision():
    c, r = DEV[0]
    p = ORACLE.predict(c)
    p["facts"].append({"category": "diagnosis", "key": "retinal detachment", "eye": "OD", "value": "retinal detachment",
                       "negated": False, "status": "current", "certainty": "certain", "speaker": "physician",
                       "segment_ids": [], "attributes": {}})
    s = _score(c, r, p)
    assert "unsupported" in _errors(s)


def test_false_warning_is_counted():
    c, r = DEV[0]
    p = ORACLE.predict(c)
    p["warnings"].append({"kind": "missing", "target": "exam:optic_nerve:OD", "message": "made up"})
    s = _score(c, r, p)
    assert any(w["class"] == "false_positive" for w in s["warnings"])


def test_high_overall_score_does_not_hide_one_critical_error():
    """One wrong-eye injection among 70 perfect cases: aggregate F1 stays ~1.0 but the critical count is 1."""
    cases = []
    c0, r0, i0 = _first("medication", lambda f: f["eye"] in ("OD", "OS") and f["attributes"].get("action") == "start")
    for c, r in DEV:
        p = ORACLE.predict(c)
        if c["encounter_id"] == c0["encounter_id"]:
            p["facts"][i0]["eye"] = "OS" if p["facts"][i0]["eye"] == "OD" else "OD"
        cases.append(_score(c, r, p))
    a = scoring.aggregate(cases)
    assert a["extraction"]["f1_expressible"] > 0.99
    assert a["critical"]["count"] >= 1 and a["critical"]["cases_with_critical"] == 1
