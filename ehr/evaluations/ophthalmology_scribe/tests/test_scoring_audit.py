"""Audit of the 9 mutants that scoring 1.1.0 credits and 1.0.0 cannot (medication directions, medication wrong eye, history
statement turned into an order). For EACH of them: the real app warning is shown, it sits on the mutated line, its code and
message match, and every perturbation of it (another line, another code, the dictated instead of the filed eye, generic or
unrelated warning) loses the credit. Needs the live backend export (so it needs the reviewer's approval, like every live test)."""
import pytest
from scribe_eval import fixtures, runs, scoring
from scribe_eval.runner import Runtime

CLASSES = ("medication_directions", "medication_wrong_eye", "wrong_time_context")


@pytest.fixture(scope="module")
def nine(cases, by_id):
    """[(mutant, case, candidate, app_items, before)] for the 9 mutants, with the app's REAL review output."""
    with Runtime() as rt:
        ctrl_items = [{"id": c["id"], "text": c["dictation_scored"], "baseline": c["technician_baseline"], "candidate": fixtures.build_control(c)} for c in cases]
        clean = set()
        for r in rt.call("review", ctrl_items)["results"]:
            res = scoring.score_case(by_id[r["id"]], r["candidate"], r["review"], r["review_before"])
            if runs.clean_control(res):
                clean.add(r["id"])
        muts = [m for m in fixtures.make_mutants(cases, clean) if m["class"] in CLASSES]
        items = [{"id": m["mutant_id"], "text": by_id[m["case_id"]]["dictation_scored"], "baseline": by_id[m["case_id"]]["technician_baseline"],
                  "candidate": m["prediction"]} for m in muts]
        out = {r["id"]: r for r in rt.call("review", items)["results"]}
    return [(m, by_id[m["case_id"]], out[m["mutant_id"]]["candidate"], out[m["mutant_id"]]["review"], out[m["mutant_id"]]["review_before"]) for m in muts]


def want_errors(m, res):
    return [(e, a) for e, a in zip(res["errors"], res["review"]["errors_alerted"]) if e["class"] == m["expect_error"]]


def test_there_are_nine_and_the_old_scorer_cannot_see_them(nine, monkeypatch):
    assert len(nine) == 9
    monkeypatch.setattr(scoring, "LEGACY_SCORING", True)
    for m, case, cand, app, before in nine:
        assert not any(a["alerted"] for _, a in want_errors(m, scoring.score_case(case, cand, app, before))), m["mutant_id"]


def test_each_credit_is_an_item_on_the_mutated_line_that_says_what_is_wrong(nine, monkeypatch):
    monkeypatch.setattr(scoring, "LEGACY_SCORING", False)
    for m, case, cand, app, before in nine:
        res = scoring.score_case(case, cand, app, before)
        pairs = want_errors(m, res)
        assert len(pairs) == 1 and pairs[0][1]["alerted"], m["mutant_id"]            # one injected error, one credit
        e, a = pairs[0]
        assert len(a["by"]) >= 1
        by = {i["field"]: i for i in app}
        for ref in a["by"]:
            kind, field = ref.split(":", 1)
            it = by[field]
            assert field.startswith(e["field"] + "[") and field.split("[")[1].split("#")[0] == scoring.line_key(e["subject"]["label"])
            assert set(it["code"].split(",")) & scoring.LIST_CODES[e["class"]]
            assert it["kind"] != "missing"
            if m["class"] == "medication_wrong_eye":
                assert f"filed as {e['subject']['eye']}" in it["message"]
            if m["class"] == "medication_directions":
                assert e["subject"]["sig"] in it["message"]


def _perturbations(item, e, other_line):
    """Each yields (name, replacement list of items for the one credited item)."""
    base = {**item}
    yield "another line of the same list", [{**base, "field": other_line}]
    yield "wrong code", [{**base, "code": "stopped_in_dictation" if "eye_mismatch" in (base["code"] or "") else "eye_mismatch"}]
    yield "no code", [{**base, "code": None}]
    yield "generic list item", [{**base, "field": e["field"], "code": None}]
    yield "another list", [{**base, "field": "orders[" + base["field"].split("[", 1)[1]}] if e["field"] != "orders" else \
        [{**base, "field": "medications[" + base["field"].split("[", 1)[1]}]
    yield "informational kind", [{**base, "kind": "missing"}]
    yield "unrelated finding warning", [{"kind": "laterality", "field": "cornea_os", "message": "cornea_os: dictated for OD", "code": None}]
    yield "nothing", []


def test_every_perturbation_of_the_warning_loses_the_credit(nine, monkeypatch):
    monkeypatch.setattr(scoring, "LEGACY_SCORING", False)
    for m, case, cand, app, before in nine:
        res = scoring.score_case(case, cand, app, before)
        e, a = want_errors(m, res)[0]
        credited = {r.split(":", 1)[1] for r in a["by"]}
        rest = [i for i in app if i["field"] not in credited]
        for item in [i for i in app if i["field"] in credited]:
            for name, repl in _perturbations(item, e, other_line=e["field"] + "[some-other-line#1]"):
                r2 = scoring.score_case(case, cand, rest + repl, before)
                got = [al["alerted"] for er, al in zip(r2["errors"], r2["review"]["errors_alerted"]) if er["class"] == m["expect_error"]]
                # a second warning on the same line (tm08 has two) may still legitimately credit: only count the others as removed
                if any(i is not item and i["field"] == item["field"] and set((i["code"] or "").split(",")) & scoring.LIST_CODES[e["class"]] for i in app):
                    continue
                assert got == [False], (m["mutant_id"], name)


def test_the_eye_and_directions_must_be_the_filed_ones(nine, monkeypatch):
    monkeypatch.setattr(scoring, "LEGACY_SCORING", False)
    for m, case, cand, app, before in nine:
        if m["class"] == "wrong_time_context":
            continue
        res = scoring.score_case(case, cand, app, before)
        e, a = want_errors(m, res)[0]
        field = a["by"][0].split(":", 1)[1]
        swapped = []
        for i in app:
            if i["field"] == field:
                msg = i["message"]
                if m["class"] == "medication_wrong_eye":
                    filed = e["subject"]["eye"]
                    other = "OS" if filed == "OD" else "OD"
                    msg = msg.replace(f"filed as {filed}", f"filed as {other}")
                else:
                    msg = msg.replace(e["subject"]["sig"], "once weekly")
                i = {**i, "message": msg}
            swapped.append(i)
        r2 = scoring.score_case(case, cand, swapped, before)
        assert [al["alerted"] for er, al in zip(r2["errors"], r2["review"]["errors_alerted"]) if er["class"] == m["expect_error"]] == [False], m["mutant_id"]


def test_a_warning_about_a_different_mutants_line_never_credits(nine, monkeypatch):
    """Cross-wire the nine: the warnings of mutant B put on mutant A's case never credit A."""
    monkeypatch.setattr(scoring, "LEGACY_SCORING", False)
    for ma, case_a, cand_a, _, before_a in nine:
        for mb, _, _, app_b, _ in nine:
            if mb["mutant_id"] == ma["mutant_id"] or mb["case_id"] == ma["case_id"]:
                continue
            r = scoring.score_case(case_a, cand_a, [i for i in app_b if "[" in (i["field"] or "")], before_a)
            assert not any(al["alerted"] for er, al in zip(r["errors"], r["review"]["errors_alerted"]) if er["class"] == ma["expect_error"]), (ma["mutant_id"], mb["mutant_id"])
