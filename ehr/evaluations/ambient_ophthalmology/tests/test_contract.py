"""Task 5: the synthetic integration examples meet the contract, and the contract's edge rules hold."""
import copy
import json
import pathlib

from ambient_eval import cli, schema

EX = pathlib.Path(__file__).resolve().parent.parent / "docs" / "examples"


def _load(name):
    return json.loads((EX / name).read_text())


def test_examples_pass_check_prediction():
    assert cli.main(["check-prediction", "--conversation", str(EX / "conversation.json"), "--prediction",
                     str(EX / "prediction.json"), "--capabilities", str(EX / "capabilities.json")]) == 0


def test_interim_segment_is_never_evidence():
    conv, pred = _load("conversation.json"), _load("prediction.json")
    bad = copy.deepcopy(pred)
    bad["facts"][7]["segment_ids"] = ["s5"]          # the interim "injection in the right" hypothesis
    assert any("non-final" in x for x in schema.check_prediction(bad, conv))


def test_example_capabilities_are_valid_and_match_the_prediction():
    caps, pred = _load("capabilities.json"), _load("prediction.json")
    assert schema.check_capabilities(caps) == [] and pred["capabilities"] == caps
