"""Every sentence that two reviewers wrote against app/same_again.py. A row that is ticked goes into the note with one press, so a wrong tick is a wrong refill; an order nobody is asked about is lost."""
import json
import pathlib

from app import returns
from tests.test_same_again import line, review

CORPUS = json.loads((pathlib.Path(__file__).parent / "same_again_sentences.json").read_text())
D = [line(1, "Latanoprost 0.005%"), line(2, "Timolol 0.5%", sig="1 drop twice a day")]
LISTS = {"D": dict(zip("LT", D)), "S": dict(zip("LTPA", [*D, line(3, "Prednisolone acetate 1%", "OD", "1 drop four times a day"), line(4, "Artificial tears", sig="1 drop four times a day")])),
         "E": {"L": line(1, "Latanoprost 0.005%", "OD"), "T": line(2, "Timolol 0.5%", "OS", "1 drop twice a day")}, "W": {"M": line(1, "Timolol 0.5%", "OD", "1 drop twice a day"), "N": line(2, "Timolol 0.5%", "OS", "1 drop once a day")},
         "C": {"C": line(1, "Cosopt", sig="1 drop twice a day"), "B": line(2, "Combigan", sig="1 drop twice a day")}, "G": {"L": D[0], "B": line(2, "Brimonidine 0.2%", sig="1 drop twice a day"), "D": line(3, "Dorzolamide 2%", sig="1 drop twice a day")},
         "P": {"L": D[0], "M": line(2, "Metformin 500 mg", "NA", "1 tablet twice a day"), "D": line(3, "Acetazolamide 250 mg", "NA", "1 tablet twice a day")}, "N": {}}


def letter(row, drops) -> str:
    if row["kind"] == "return":
        return "R"
    if row["kind"] == "test":
        return "O" if "OCT" in row["order"]["title"] else "V"
    return next(k for k, m in drops.items() if (m["name"], m["eye"]) == (row["med"]["name"], row["med"]["eye"]))


def test_no_sentence_ticks_a_row_nobody_asked_for_and_none_is_silent():
    silent, wrong, needless, unticked = [], [], [], 0
    for want, may, kind, words in CORPUS["cases"]:
        drops = LISTS[kind[0]]
        rv = review(words, active=list(drops.values()), **({"last": None} if kind[1:] else {}))[1]
        asked = [i for i in rv["items"] if i["blocking"]]
        again = next((i["again"] for i in asked if i.get("again")), None)
        on = {letter(r, drops) for r in again["rows"] if r["on"]} if again else set()
        if want == "quiet":
            needless += [words] * bool(again)
            continue
        silent += [words] * (not asked)
        wrong += [words] * bool(on - set(may))
        unticked += want == "rows" and again is not None and on < set(may)
    assert not set(silent) - set(CORPUS["silent"]), "nobody is asked"
    assert not set(wrong) - set(CORPUS["wrong"]), "ticked, and nobody asked for it"
    assert not set(needless) - set(CORPUS["needless"])
    assert unticked <= CORPUS["unticked"]


def test_a_change_of_the_interval_is_no_interval():
    """"Two weeks longer" once booked a visit in two weeks."""
    for plan in ("Extend two weeks.", "Extend by two weeks.", "Two weeks longer.", "A month sooner this time.", "Go up by two weeks.", "Same interval plus two weeks."):
        assert not returns.return_days(plan, None) and not returns.return_days(None, plan), plan
    assert returns.return_days("Extend to 10 weeks", None) == [70] and returns.return_days("Return in 2 weeks", None) == [14]
