"""Task 3: ways to look better than you are, and what the scorer does about each (docs/SCORING.md, 'Loopholes')."""
import copy
import json
import sys

import pytest

from ambient_eval import cli, dataset, schema, scoring
from ambient_eval.adapters import ambient_service
from ambient_eval.adapters.base import OracleAdapter
from helpers import oracle_predictions

ROWS = dataset.load("dev")
REFS = {r["encounter_id"]: r for _, r in ROWS}
OR = OracleAdapter(REFS)
CAPS = OR.capabilities


def _case(cond):
    for c, r in ROWS:
        for i, f in enumerate(r["facts"]):
            if not f.get("optional") and cond(f):
                return c, r, i
    raise AssertionError


def _score(c, r, p, caps=CAPS):
    return scoring.score_case(c, r, p, caps)


def test_empty_predictions_are_omissions_not_a_pass():
    empty = [{"schema_version": "1.0", "encounter_id": c["encounter_id"], "facts": [], "warnings": []} for c, _ in ROWS]
    scored, _, failures = cli.score_all(ROWS, empty, CAPS)
    a = scoring.aggregate(scored)
    assert not failures and a["extraction"]["recall_all"] == 0 and a["critical"]["count"] > 0
    assert a["extraction"]["precision"] is None      # nothing to be precise about: shown as n/a, never 100%


def test_missing_or_misplaced_predictions_fail_their_cases():
    preds = oracle_predictions("dev")
    scored, _, failures = cli.score_all(ROWS, preds[:-1], CAPS)
    assert failures[-1]["encounter_id"] == ROWS[-1][0]["encounter_id"]
    swapped = preds[:]
    swapped[0], swapped[1] = swapped[1], swapped[0]      # answer for case 2 offered for case 1
    _, _, failures = cli.score_all(ROWS, swapped, CAPS)
    assert {f["encounter_id"] for f in failures} == {ROWS[0][0]["encounter_id"], ROWS[1][0]["encounter_id"]}


def test_duplicate_fact_costs_precision_and_earns_nothing():
    c, r, i = _case(lambda f: f["category"] == "exam")
    p = OR.predict(c)
    base = _score(c, r, p)
    p["facts"].append(copy.deepcopy(p["facts"][i]))
    s = _score(c, r, p)
    assert {e["type"] for e in s["errors"]} == {"duplicate"}
    assert s["counts"]["ref_correct_all"] == base["counts"]["ref_correct_all"]
    assert s["counts"]["pred_supported"] < s["counts"]["pred_scored"]


def test_hedging_a_drug_into_both_eyes_is_a_critical_laterality_error():
    c, r, i = _case(lambda f: f["category"] == "medication" and f["eye"] in ("OD", "OS")
                    and f["attributes"].get("action") == "start")
    p = OR.predict(c)
    other = copy.deepcopy(p["facts"][i])
    other["eye"] = "OS" if other["eye"] == "OD" else "OD"
    p["facts"].append(other)
    s = _score(c, r, p)
    e = [x for x in s["errors"] if x["type"] == "laterality"]
    assert e and e[0]["critical"] and e[0]["conflicting"]


def test_present_and_absent_at_once_is_a_negation_error():
    c, r, i = _case(lambda f: f["category"] == "symptom" and f["negated"])
    p = OR.predict(c)
    flip = copy.deepcopy(p["facts"][i])
    flip["negated"] = False
    p["facts"].append(flip)
    assert "negation" in {e["type"] for e in _score(c, r, p)["errors"]}


def test_blanket_and_duplicate_warnings_earn_no_credit():
    c, r = next((c, r) for c, r in ROWS if any(len(w["target"].split(":")) >= 2 for w in r["expected_warnings"]))
    p = OR.predict(c)
    p["warnings"] = [{"kind": k, "target": t, "message": "check"} for k in ("uncertain", "missing", "contradiction",
                     "clarification", "laterality") for t in ("exam", "medication", "diagnosis", "order", "follow_up")]
    s = _score(c, r, p)
    specific = [e for e in r["expected_warnings"] if len(e["target"].split(":")) >= 2]
    assert not any(s["expected_warnings_hit"][e["id"]] for e in specific)
    p = OR.predict(c)
    p["warnings"].append(dict(p["warnings"][0]))
    s = _score(c, r, p)
    assert [w["class"] for w in s["warnings"]].count("duplicate") == 1 and s["effort"]["unnecessary_warnings"] >= 1


def test_no_plan_warning_is_not_credited_when_a_plan_exists():
    c, r, i = _case(lambda f: f["category"] == "medication" and f["attributes"].get("action") == "start")
    p = OR.predict(c)
    p["facts"][i]["attributes"]["action"] = "stop"                 # a real medication error ...
    p["warnings"].append({"kind": "missing", "target": "plan", "message": "no plan dictated"})   # ... "flagged" by a false claim
    s = _score(c, r, p)
    med = [e for e in s["errors"] if e["type"] == "medication"]
    assert med and not med[0]["flagged"]


def test_declared_speaker_reporting_is_scored_on_every_fact():
    c, r = ROWS[0]
    p = OR.predict(c)
    for f in p["facts"][1:]:
        f["speaker"] = None                    # answer only the first, easiest one
    s = _score(c, r, p)
    assert s["speaker"]["n"] == s["counts"]["ref_correct_all"] and s["speaker"]["correct"] == 1
    p["facts"][0]["speaker"] = "family" if p["facts"][0]["speaker"] != "family" else "patient"
    assert _score(c, r, p)["speaker"]["correct"] == 0


def test_narrower_capabilities_do_not_hide_critical_omissions():
    c, r, i = _case(lambda f: f.get("critical") and f["category"] == "medication")
    narrow = {"categories": ["exam"], "medication_actions": [], "reports": {}}
    s = _score(c, r, {"schema_version": "1.0", "encounter_id": c["encounter_id"], "facts": [], "warnings": []}, narrow)
    assert any(e["critical"] and e["type"] == "omission_not_expressible" for e in s["errors"])


def test_answers_outside_declared_capabilities_fail_the_case():
    c, r = ROWS[0]
    p = OR.predict(c)
    narrow = {"categories": ["exam"], "medication_actions": [], "reports": {}}
    if all(f["category"] == "exam" for f in p["facts"]):
        p["facts"].append({"category": "symptom", "key": "pain", "eye": "NA", "value": "pain"})
    assert any("declared capabilities" in x for x in schema.check_prediction(p, c, narrow))


@pytest.mark.parametrize("bad", [{"categories": []}, {"categories": ["exam", "magic"]},
                                 {"categories": ["exam"], "reports": {"speaker": "sometimes"}}, "all"])
def test_invalid_capabilities_are_refused(bad):
    assert schema.check_capabilities(bad)


@pytest.mark.parametrize("mutate", [
    lambda p: p.update(facts=None), lambda p: p.update(warnings="x"),
    lambda p: p["facts"][0].update(negated="no"), lambda p: p["facts"][0].update(status="maybe"),
    lambda p: p["facts"][0].update(speaker="robot"), lambda p: p["facts"][0].update(attributes=[1]),
    lambda p: p["facts"][0].update(key=""), lambda p: p.update(latency_ms=-1), lambda p: p.update(schema_version="2.0")])
def test_malformed_predictions_are_refused(mutate):
    c, _ = ROWS[0]
    p = OR.predict(c)
    mutate(p)
    assert schema.check_prediction(p, c)


def test_service_cannot_change_capabilities_mid_run(tmp_path):
    svc = tmp_path / "svc.py"
    svc.write_text("import json,sys\nc=json.load(sys.stdin)\n"
                   "n=['exam','diagnosis'] if c['encounter_id'].endswith('1') else ['exam']\n"
                   "print(json.dumps({'schema_version':'1.0','encounter_id':c['encounter_id'],'facts':[],'warnings':[],"
                   "'capabilities':{'categories':n,'medication_actions':[],'reports':{}}}))\n")
    ad = ambient_service.AmbientServiceAdapter(cmd=f"{sys.executable} -I {svc}")
    convs = [c for c, _ in ROWS[:3]]
    preds = [ad.predict(c) for c in convs]
    changed = [p for p in preds if "capabilities changed" in (p.get("error") or "")]
    assert changed and ad.capabilities["categories"] in (["exam"], ["exam", "diagnosis"])


def test_pasting_the_transcript_into_a_field_earns_nothing():
    c, r, i = _case(lambda f: f["category"] == "exam")
    p = OR.predict(c)
    p["facts"][i]["value"] = " ".join(s["text"] for s in c["segments"]) + " " + p["facts"][i]["value"]
    if len(p["facts"][i]["value"].split()) <= scoring.MAX_VALUE_WORDS:
        p["facts"][i]["value"] += " filler" * scoring.MAX_VALUE_WORDS
    s = _score(c, r, p)
    assert s["outcomes"][r["facts"][i]["id"]]["outcome"] != "correct"
