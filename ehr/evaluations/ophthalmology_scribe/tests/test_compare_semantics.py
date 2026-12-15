"""compare_runs semantics (scribe-eval-compare-2): per (class, field) group, alert and blocking judged independently,
unalerted errors may never increase, corrected errors need no alert, malformed runs are exit 2, never a quiet pass.
Errors have no stable id, so errors of one class and field are compared as counts (documented, see docs/COMPARE_SEMANTICS.md)."""
import copy
import json

import pytest
from scribe_eval import cli, runs

X = runs.EXIT


def put(run, cid, spec):
    """Replace a case's errors. spec: [(class, field, alerted, blocking), ...]"""
    c = run["cases"][cid]
    c["errors"] = [{"class": k, "field": f, "detail": "x"} for k, f, a, b in spec]
    c["review"]["errors_alerted"] = [{"class": k, "field": f, "alerted": a, "blocking": b, "by_provider": False} for k, f, a, b in spec]
    return run


def spec_of(run, cid):
    c = run["cases"][cid]
    return [(e["class"], e["field"], a["alerted"], a["blocking"]) for e, a in zip(c["errors"], c["review"]["errors_alerted"])]


@pytest.fixture
def base(baseline_run):
    return baseline_run


def cmp_(base, cand):
    return runs.compare_runs(base, cand)


def types_of(rep):
    return [t for r in rep["regressions"] for t in r.get("types", [r["type"]])]


# ---- the independently reproduced ns07 scenario -------------------------------------------------------------------

AS = ("omission", "assessment_text")


def test_ns07_lost_alert_with_an_added_error_of_the_same_class_and_field(base):
    assert (*AS, True, False) in spec_of(base, "ns07")                         # the alerted omission exists in the baseline
    rest = [x for x in spec_of(base, "ns07") if x[1] != "assessment_text"]
    for extra in ([(*AS, False, False)], [(*AS, True, False)]):                 # A: both extra variants
        cand = put(copy.deepcopy(base), "ns07", rest + [(*AS, False, False)] + extra)
        rep, code = cmp_(base, cand)
        assert code == X["regression"] and rep["regressions"][0]["case_id"] == "ns07", extra
        assert rep["regressions"][0]["class"] == "omission" and rep["regressions"][0]["field"] == "assessment_text"
        assert rep["regressions"][0]["ambiguous"] is True and "why" in rep["regressions"][0]


def test_B_blocking_error_becomes_nonblocking_while_the_error_count_grows(base):
    c = put(copy.deepcopy(base), "hd06", [("definite_on_unresolved", f, True, False) for _, f, *_ in spec_of(base, "hd06")] * 2)
    rep, code = cmp_(base, c)
    assert code == X["regression"] and "lost_blocking" in types_of(rep) and "lost_alert" not in types_of(rep)   # still alerted


def test_C_alert_and_blocking_both_disappear_both_are_reported(base):
    spec = spec_of(base, "hd06")
    cand = put(copy.deepcopy(base), "hd06", [(k, f, False, False) for k, f, *_ in spec] + [(spec[0][0], spec[0][1], False, False)])
    rep, code = cmp_(base, cand)
    r = [x for x in rep["regressions"] if x["case_id"] == "hd06"][0]
    assert code == X["regression"] and r["type"] == "lost_alert_and_blocking" and {"lost_alert", "lost_blocking"} <= set(r["types"])
    assert r["baseline"]["alerted"] == 1 and r["candidate"]["alerted"] == 0 and r["baseline"]["blocking"] == 1 and r["candidate"]["blocking"] == 0


def test_D_one_error_corrected_while_an_unrelated_remaining_error_loses_its_alert(base):
    s = [x for x in spec_of(base, "ns07") if x[1] != "cornea_od"]               # cornea_od omission genuinely corrected
    s = [(k, f, False, False) if f == "assessment_text" else (k, f, a, b) for k, f, a, b in s]
    rep, code = cmp_(base, put(copy.deepcopy(base), "ns07", s))
    assert code == X["regression"] and any(r["field"] == "assessment_text" and "lost_alert" in r["types"] for r in rep["regressions"])
    assert any(r["field"] == "cornea_od" for r in rep["resolved_defects"])      # the improvement is reported, but it does not offset


def test_E_an_additional_alerted_error_cannot_conceal_an_old_lost_alert(base):
    rest = [x for x in spec_of(base, "ns07") if x[1] != "assessment_text"]
    cand = put(copy.deepcopy(base), "ns07", rest + [(*AS, True, False), (*AS, False, False)])    # one alerted + one not: same counts as "old alert lost, new one alerted"
    rep, code = cmp_(base, cand)
    assert code == X["regression"] and "new_unalerted_error" in types_of(rep)


def test_F_multiple_errors_share_class_and_field_repeated_orders_and_procedures(base):
    for cid, cls, field in (("ms09", "omission", "orders"), ("ng08", "unsupported_procedure", "procedures")):
        b = put(copy.deepcopy(base), cid, [(cls, field, True, False), (cls, field, True, False)])
        same = put(copy.deepcopy(b), cid, [(cls, field, True, False), (cls, field, True, False)])
        assert cmp_(b, same)[1] == 0
        one = put(copy.deepcopy(b), cid, [(cls, field, True, False), (cls, field, False, False)])
        rep, code = cmp_(b, one)
        assert code == X["regression"] and rep["regressions"][0]["baseline"]["alerted"] == 2 and rep["regressions"][0]["candidate"]["alerted"] == 1
        fixed = put(copy.deepcopy(b), cid, [(cls, field, True, False)])          # one genuinely corrected, the survivor still alerted
        assert cmp_(b, fixed)[1] == 0
        gone = put(copy.deepcopy(b), cid, [])
        assert cmp_(b, gone)[1] == 0                                              # I: all corrected


def test_repeated_medications_multiple_drugs_one_loses_its_alert(base):
    s = [("medication_instruction_error", "medications", True, True), ("medication_instruction_error", "medications", True, True), ("wrong_eye", "medications", True, True)]
    b = put(copy.deepcopy(base), "md01", s)
    c = put(copy.deepcopy(base), "md01", [s[0], ("medication_instruction_error", "medications", False, False), s[2]])
    rep, code = cmp_(b, c)
    assert code == X["regression"] and rep["regressions"][0]["class"] == "medication_instruction_error" and rep["regressions"][0]["types"][:2] == ["lost_alert", "lost_blocking"]


def test_G_reordering_otherwise_equal_errors_is_not_a_change(base):
    c = copy.deepcopy(base)
    for cid in ("ns07", "rt01", "hd06", "ms09"):
        put(c, cid, list(reversed(spec_of(base, cid))))
    rep, code = cmp_(base, c)
    assert code == 0 and rep["regressions"] == []


def test_H_I_genuinely_corrected_errors_are_not_regressions(base):
    s = spec_of(base, "ns07")
    rep, code = cmp_(base, put(copy.deepcopy(base), "ns07", [x for x in s if x[1] != "assessment_text"]))   # the ALERTED error was corrected
    assert code == 0 and any(r["field"] == "assessment_text" for r in rep["resolved_defects"])
    rep, code = cmp_(base, put(copy.deepcopy(base), "ns07", []))
    assert code == 0 and len(rep["resolved_defects"]) == len(s)


def test_J_higher_f1_and_recall_do_not_hide_a_lost_alert(base):
    s = [(k, f, False, False) if f == "assessment_text" else (k, f, a, b) for k, f, a, b in spec_of(base, "ns07")]
    c = put(copy.deepcopy(base), "ns07", s)
    for split in ("all", "development", "regression"):
        c["summaries"][split]["facts_micro"].update(f1=0.999, recall=0.999, precision=0.999)
    rep, code = cmp_(base, c)
    assert code == X["regression"] and rep["micro_delta"]["all"]["f1"] > 0.1


def test_K_more_errors_with_unchanged_alert_counts(base):
    s = spec_of(base, "ns07")
    rep, code = cmp_(base, put(copy.deepcopy(base), "ns07", s + [("omission", "plan_text", False, False)] * 2))
    assert code == X["regression"] and "new_unalerted_error" in types_of(rep)
    # new errors that DO carry an alert (non-blocking kind) are reported, not failed
    ok, code = cmp_(base, put(copy.deepcopy(base), "ns07", s + [("omission", "lens_od", True, False)]))
    assert code == 0 and ok["new_defects"]


def test_M_high_priority_and_ordinary_errors_behave_the_same_but_are_labelled(base):
    hp = cmp_(base, put(copy.deepcopy(base), "hd06", [(k, f, False, False) for k, f, *_ in spec_of(base, "hd06")]))
    sp = [(k, f, False, False) if f == "assessment_text" else (k, f, a, b) for k, f, a, b in spec_of(base, "ns07")]
    od = cmp_(base, put(copy.deepcopy(base), "ns07", sp))
    assert hp[1] == od[1] == X["regression"]
    assert hp[0]["regressions"][0]["high_priority"] is True and od[0]["regressions"][0]["high_priority"] is False


def test_blocking_masked_by_a_new_nonblocking_error(base):
    c = put(copy.deepcopy(base), "hd06", spec_of(base, "hd06") + [("definite_on_unresolved", "iris_od", True, False)])
    rep, code = cmp_(base, c)                                 # a different field is its own group: only the HP rule fires
    assert code == X["regression"] and types_of(rep) == ["new_high_priority_error"]
    k = spec_of(base, "hd06")[0]
    c = put(copy.deepcopy(base), "hd06", [k, (k[0], k[1], True, False)])
    rep, code = cmp_(base, c)
    assert code == X["regression"] and "blocking_masked" in types_of(rep) and "new_high_priority_error" in types_of(rep)


# ---- L: malformed / incompatible / incomplete data: exit 2, a reason, never an exception or a pass ---------------------

def _mut(fn):
    def go(base):
        c = copy.deepcopy(base)
        fn(c)
        return c
    return go


BAD = {
    "missing alerted": _mut(lambda c: c["cases"]["ns07"]["review"]["errors_alerted"][0].pop("alerted")),
    "missing blocking": _mut(lambda c: c["cases"]["ns07"]["review"]["errors_alerted"][0].pop("blocking")),
    "non-boolean alerted": _mut(lambda c: c["cases"]["ns07"]["review"]["errors_alerted"][0].update(alerted="yes")),
    "blocking but not alerted": _mut(lambda c: c["cases"]["ns07"]["review"]["errors_alerted"][0].update(alerted=False, blocking=True)),
    "short errors_alerted": _mut(lambda c: c["cases"]["ns07"]["review"]["errors_alerted"].pop()),
    "errors_alerted mismatch": _mut(lambda c: c["cases"]["ns07"]["review"]["errors_alerted"][0].update({"field": "iris_od"})),
    "review without errors_alerted": _mut(lambda c: c["cases"]["ns07"]["review"].pop("errors_alerted")),
    "invalid status": _mut(lambda c: c["cases"]["ns07"].update(status="ok")),
    "no errors list": _mut(lambda c: c["cases"]["ns07"].pop("errors")),
    "no coverage": _mut(lambda c: c["summaries"]["all"].pop("coverage")),
    "no n_cases": _mut(lambda c: c["summaries"]["all"].pop("n_cases")),
    "no cases": _mut(lambda c: c.pop("cases")),
    "no meta": _mut(lambda c: c.pop("meta")),
    "scoring version": _mut(lambda c: c["meta"].update(scoring_version="scribe-eval-scoring 9")),
    "dataset version": _mut(lambda c: c["meta"].update(dataset_version="scribe-eval-ds 9")),
    "unverified backend": _mut(lambda c: c["meta"].update(backend_state="unverified_drift")),
    "duplicate error id": _mut(lambda c: [c["cases"]["ns07"]["errors"][i].update(error_id="e1") for i in (0, 1)]),
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_L_malformed_or_incompatible_candidates_exit_2_with_a_reason(base, name):
    rep, code = cmp_(base, BAD[name](base))
    assert code == X["invalid_data"] and rep["compatible"] is False and rep["reasons"], name


@pytest.mark.parametrize("name", ["missing alerted", "invalid status", "no coverage", "short errors_alerted"])
def test_L_a_malformed_BASELINE_is_refused_too(base, name):
    rep, code = cmp_(BAD[name](base), base)
    assert code == X["invalid_data"] and rep["reasons"][0].startswith(("baseline", "candidate"))


def test_O_reduced_execution_coverage(base):
    c = copy.deepcopy(base)
    c["cases"]["ns07"]["status"] = "failed"
    c["summaries"]["all"]["coverage"].update(scored=c["summaries"]["all"]["coverage"]["scored"] - 1, failed=1)
    rep, code = cmp_(base, c)
    assert code == X["regression"] and {"case_not_scored", "coverage_dropped"} <= set(types_of(rep))
    gone = copy.deepcopy(base)
    del gone["cases"]["ns07"]
    gone["summaries"]["all"]["n_cases"] -= 1
    assert {"case_missing", "coverage_dropped"} <= set(types_of(cmp_(base, gone)[0]))


# ---- N: mutation runs ---------------------------------------------------------------------------------------------

def test_N_lost_mutation_detection_with_unchanged_totals(cases):
    m = runs.run_mutations(cases)
    c = copy.deepcopy(m)
    a = next(r for r in c["mutants"] if r["evaluator_detected"] and r["app_caught"])
    b = next(r for r in c["mutants"] if r["evaluator_detected"] and not r["app_caught"])
    a["app_caught"], b["app_caught"] = False, True                                   # one alert moves from a to b
    assert c["totals"] == m["totals"]
    rep, code = cmp_(m, c)
    assert code == X["regression"] and [r["mutant_id"] for r in rep["regressions"]] == [a["mutant_id"]]
    d = copy.deepcopy(m)
    d["mutants"][0]["evaluator_detected"] = False
    rep, code = cmp_(m, d)
    assert code == X["regression"] and rep["regressions"][0]["type"] == "evaluator_lost_detection"


def test_N_mutation_blocking_loss_and_malformed(cases):
    m = runs.run_mutations(cases)
    blocking = next(r for r in m["mutants"] if r["app_blocking_items"])
    c = copy.deepcopy(m)
    next(r for r in c["mutants"] if r["mutant_id"] == blocking["mutant_id"])["app_blocking_items"] = []
    rep, code = cmp_(m, c)
    assert code == X["regression"] and rep["regressions"][0]["type"] == "app_lost_blocking"
    bad = copy.deepcopy(m)
    bad["mutants"][0].pop("app_caught")
    assert cmp_(m, bad)[1] == X["invalid_data"]
    dup = copy.deepcopy(m)
    dup["mutants"].append(copy.deepcopy(dup["mutants"][0]))
    assert cmp_(m, dup)[1] == X["invalid_data"]
    assert cmp_(m, {"meta": m["meta"], "cases": {}, "summaries": {}})[1] == X["invalid_data"]


# ---- CLI end to end -----------------------------------------------------------------------------------------------

def _write(tmp_path, name, obj):
    p = tmp_path / name
    p.write_text(json.dumps(obj))
    return str(p)


def _cli(tmp_path, base_obj, cand_obj):
    out = tmp_path / "o"
    return cli.main(["compare", "--baseline", _write(tmp_path, "b.json", base_obj), "--candidate", _write(tmp_path, "c.json", cand_obj),
                     "--out", str(out)]), json.loads((out / "compare_report.json").read_text())


def test_cli_ns07_scenario_exits_4_and_unchanged_exits_0_and_malformed_exits_2(base, tmp_path):
    rest = [x for x in spec_of(base, "ns07") if x[1] != "assessment_text"]
    cand = put(copy.deepcopy(base), "ns07", rest + [(*AS, False, False), (*AS, False, False)])
    code, rep = _cli(tmp_path, runs.compact(base), cand)                      # against the compact (frozen-style) reference
    assert code == 4 and rep["regressions"][0]["case_id"] == "ns07" and rep["semantics"] == runs.COMPARE_SEMANTICS
    for _ in range(2):                                                         # repeated comparisons are stable
        assert _cli(tmp_path, base, copy.deepcopy(base))[0] == 0
    code, rep = _cli(tmp_path, base, BAD["missing alerted"](base))
    assert code == 2 and rep["compatible"] is False
    assert _cli(tmp_path, base, BAD["scoring version"](base))[0] == 2


def test_cli_unreadable_or_non_json_candidate_exits_2(base, tmp_path):
    out = tmp_path / "o"
    b = _write(tmp_path, "b.json", base)
    (tmp_path / "bad.json").write_text("{not json")
    assert cli.main(["compare", "--baseline", b, "--candidate", str(tmp_path / "bad.json"), "--out", str(out)]) == X["invalid_data"]
    assert cli.main(["compare", "--baseline", b, "--candidate", str(tmp_path / "missing.json"), "--out", str(out)]) == X["invalid_data"]
    (tmp_path / "list.json").write_text("[1, 2]")
    assert cli.main(["compare", "--baseline", b, "--candidate", str(tmp_path / "list.json"), "--out", str(out)]) == X["invalid_data"]


def test_cli_against_the_committed_frozen_reference(base, tmp_path):
    ref = json.loads((cli.BASELINE_DIR / "reference_run.json").read_text())
    assert _cli(tmp_path, ref, base)[0] == 0
    s = [(k, f, False, False) if f == "assessment_text" else (k, f, a, b) for k, f, a, b in spec_of(base, "ns07")]
    cand = put(copy.deepcopy(base), "ns07", s + [("omission", "assessment_text", False, False)])
    assert _cli(tmp_path, ref, cand)[0] == 4
