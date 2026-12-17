"""Task 2: compare accepts only complete, untampered runs made under identical conditions, and decides on safety."""
import copy
import json

import pytest

from ambient_eval import cli, dataset
from helpers import edit_run, flip_eye, oracle_predictions, replay_run, write_jsonl

DEV = oracle_predictions("dev")
LAT_MED = lambda p, f: f["category"] == "medication" and f["eye"] in ("OD", "OS")  # noqa: E731


@pytest.fixture
def two(tmp_path):
    ca, a = replay_run(tmp_path, "a", DEV)
    cb, b = replay_run(tmp_path, "b", DEV)
    assert ca == cb == 0
    return a, b


def test_identical_runs_are_valid(two):
    code, out = cli.compare_runs(*two)
    assert code == 0 and out["status"] == "valid_no_regression"


def test_fake_reference_hash_is_incompatible(two):
    """The reported defect: an invalid 64-character hash used to compare as fine."""
    a, b = two
    edit_run(b, lambda d: d["meta"]["data_fingerprint"]["files_sha256"].__setitem__("dev/references.jsonl", "0" * 64))
    code, out = cli.compare_runs(a, b)
    assert code == 5 and out["status"] == "incompatible" and "references.jsonl" in out["problems"][0]


def test_edit_without_fixing_the_checksum_is_invalid(two):
    a, b = two
    edit_run(b, lambda d: d["meta"]["data_fingerprint"].__setitem__("case_count", 71), redigest=False)
    code, out = cli.compare_runs(a, b)
    assert code == 6 and "checksum" in out["problems"][0]


@pytest.mark.parametrize("field,value", [("scoring_fingerprint.scoring_version", "1.0.0"),
                                         ("scoring_fingerprint.scoring_sources_sha256", "f" * 64),
                                         ("versions.prediction_schema", "2.0"),
                                         ("versions.reference", "1.0.1"),
                                         ("data_fingerprint.case_ids_sha256", "a" * 64),
                                         ("data_fingerprint.heldout_commitment_sha256", "b" * 64),
                                         ("data_fingerprint.manifest_sha256", "c" * 64)])
def test_any_condition_difference_is_incompatible(two, field, value):
    a, b = two
    k, sub = field.split(".")
    edit_run(b, lambda d: d["meta"][k].__setitem__(sub, value))
    assert cli.compare_runs(a, b)[0] == 5


def test_edited_numbers_do_not_survive_rescoring(two):
    a, b = two
    def better(d):
        d["aggregate"]["critical"]["count"] = 3            # any change at all, better or worse
        d["aggregate"]["extraction"]["recall_all"] = 0.99
    edit_run(b, better)
    code, out = cli.compare_runs(a, b)
    assert code == 6 and "re-scoring" in out["problems"][0]


def test_edited_predictions_file_is_invalid(two):
    a, b = two
    pf = b.parent / "predictions.jsonl"
    lines = pf.read_text().splitlines()
    pf.write_text("\n".join(lines[:-1]) + "\n")          # a hard case dropped
    code, out = cli.compare_runs(a, b)
    assert code == 6 and "hash" in out["problems"][0]
    # and with the hash "fixed" too, the dropped case is still caught
    preds = [json.loads(x) for x in pf.read_text().splitlines()]
    edit_run(b, lambda d: d["meta"].__setitem__("predictions_sha256", cli.preds_sha(preds)))
    code, out = cli.compare_runs(a, b)
    assert code == 6 and "cover exactly" in out["problems"][0]


def test_incomplete_run_is_never_compared(tmp_path, two):
    a, _ = two
    bad = copy.deepcopy(DEV)
    bad[3] = {"schema_version": "1.0", "encounter_id": bad[3]["encounter_id"], "facts": "oops", "warnings": []}
    code, run = replay_run(tmp_path, "inc", bad)
    assert code == 3
    doc = json.loads(run.read_text())
    assert doc["meta"]["validity"]["status"] == "incomplete"
    assert "INCOMPLETE RUN" in (run.parent / "REPORT.md").read_text()
    code, out = cli.compare_runs(a, run)
    assert code == 6 and "incomplete" in out["problems"][0]


def test_failed_case_cannot_be_hidden_by_marking_complete(tmp_path, two):
    a, _ = two
    bad = copy.deepcopy(DEV)
    bad[0]["error"] = "timeout"
    code, run = replay_run(tmp_path, "inc2", bad)
    assert code == 3
    edit_run(run, lambda d: (d["meta"]["validity"].update(status="complete", comparable=True, reasons=[]),
                             d["meta"].__setitem__("failures", [])))
    code, out = cli.compare_runs(a, run)
    assert code == 6      # the stored prediction still carries its error: re-scoring finds the failed case


def test_different_split_is_incompatible(tmp_path, two):
    a, _ = two
    code, h = replay_run(tmp_path, "h", oracle_predictions("heldout"), split="heldout")
    assert code == 0 and cli.compare_runs(a, h)[0] == 5


def test_legacy_run_format_is_refused():
    code, out = cli.compare_runs("proposed/mock_baseline_v1/dev_labeled/run.json", "proposed/mock_baseline_v1/dev_labeled/run.json")
    assert code == 6 and "run format" in out["problems"][0]


def test_swapping_which_case_fails_is_a_regression(tmp_path):
    """Same number of critical errors, but a new one in another case: still a regression."""
    pa, ea = flip_eye(DEV, LAT_MED)
    pb, eb = flip_eye(DEV, lambda p, f: LAT_MED(p, f) and p["encounter_id"] != ea)
    _, a = replay_run(tmp_path, "a", pa)
    _, b = replay_run(tmp_path, "b", pb)
    code, out = cli.compare_runs(a, b)
    assert code == 4 and any("new critical" in r for r in out["regressions"])


def test_better_aggregate_with_one_new_critical_error_is_a_regression(tmp_path):
    weak = copy.deepcopy(DEV)
    for p in weak[:30]:
        p["facts"] = [f for f in p["facts"] if f["category"] not in ("exam", "follow_up")]
    strong, _ = flip_eye(DEV, LAT_MED)
    _, a = replay_run(tmp_path, "weak", weak)
    _, b = replay_run(tmp_path, "strong", strong)
    code, out = cli.compare_runs(a, b)
    ext = out["extraction_before_after"]
    assert ext["recall_all"][1] > ext["recall_all"][0]
    assert code == 4


def test_suppressed_uncertainty_and_clarifications_are_regressions(tmp_path):
    quiet = copy.deepcopy(DEV)
    for p in quiet:
        p["warnings"] = []
        for f in p["facts"]:
            if f.get("certainty") == "uncertain":
                f["certainty"] = "confirmed"
    _, a = replay_run(tmp_path, "a", DEV)
    _, b = replay_run(tmp_path, "quiet", quiet)
    code, out = cli.compare_runs(a, b)
    assert code == 4
    text = " ".join(out["regressions"])
    assert "clarifications" in text and "uncertain" in text


def test_different_capabilities_stay_comparable_without_expressible_metrics(tmp_path):
    caps = {"categories": ["exam", "measurement", "symptom", "history", "diagnosis", "medication", "order",
                           "procedure_today", "test_today", "declined", "follow_up"],
            "medication_actions": ["start", "continue", "stop", "change", "hold", "taper"],
            "reports": {"speaker": False, "status": True, "certainty": True, "segments": True}}
    _, a = replay_run(tmp_path, "a", DEV)
    _, b = replay_run(tmp_path, "b", DEV, caps=caps)
    code, out = cli.compare_runs(a, b)
    assert code == 0 and "recall_expressible" not in out["extraction_before_after"]


def test_heldout_regression_names_no_case(tmp_path):
    held = oracle_predictions("heldout")
    worse, _ = flip_eye(held, LAT_MED)
    _, a = replay_run(tmp_path, "ha", held, split="heldout")
    _, b = replay_run(tmp_path, "hb", worse, split="heldout")
    code, out = cli.compare_runs(a, b)
    assert code == 4 and "amb-h-" not in json.dumps(out)
    run = json.loads(b.read_text())
    assert run["cases"] is None and run["critical_list"] is None and "amb-h-" not in json.dumps(run)
    assert not (b.parent / "predictions.jsonl").exists() and (b.parent / "predictions.sealed").exists()
    assert "amb-h-" not in (b.parent / "REPORT.md").read_text()


V2 = "proposed/mock_baseline_v2_scoring_1.1.0"


@pytest.mark.parametrize("name", ["dev_labeled", "dev_physician_only", "heldout"])
def test_committed_proposed_baselines_rescore_exactly(name):
    code, out = cli.compare_runs(f"{V2}/{name}/run.json", f"{V2}/{name}/run.json")
    assert code == 0, out


@pytest.mark.parametrize("adapter,name,split", [("mock", "dev_labeled", "dev"), ("mock-physician-only", "dev_physician_only", "dev"),
                                                ("mock", "heldout", "heldout")])
def test_mock_baselines_reproduce(tmp_path, adapter, name, split):
    assert cli.main(["run", "--adapter", adapter, "--split", split, "--out", str(tmp_path / "r")]) == 0
    new, old = json.loads((tmp_path / "r/run.json").read_text()), json.loads(open(f"{V2}/{name}/run.json").read())
    drop = lambda a: {k: v for k, v in a.items() if k != "latency_ms"}  # noqa: E731
    assert drop(new["aggregate"]) == drop(old["aggregate"])
    assert cli.compare_runs(f"{V2}/{name}/run.json", tmp_path / "r/run.json")[0] == 0
