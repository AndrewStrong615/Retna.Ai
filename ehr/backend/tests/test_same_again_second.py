"""The second reviewers' sentences against app/same_again.py, on nine charts (after surgery, injections, dry eye, two lines of one drug ...), and return visits said in words (app/returns.py).
`known` = what is still wrong; it may only shrink. A case is [what is wanted, the rows that may be ticked, the chart, the words]: "rows" = these and no others, "ask" = somebody is asked, "quiet" = no question of this module."""
import datetime as dt
import json
import pathlib

from app import returns, review_protocol, scribe
from tests.test_same_again import line, review

DATA = json.loads((pathlib.Path(__file__).parent / "same_again_second.json").read_text())
KNOWN = DATA["known"]


def run(chart: dict, words: str):
    """(is somebody asked?, the rows of the question or None, the ticked ones, the others) as letters of chart["rows"]."""
    text = words[1:].strip() if words.startswith("!") else chart["head"] + words
    ai = scribe.offline(text)
    items = [i for i in review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=None, ai=ai, masked=text, on_file={}, findings=ai.findings, billing=ai.billing, orders=ai.orders, medications=ai.medications, follow_up=ai.follow_up,
                                                 stops=[], acks=[], on_list=[line(n, *d) for n, d in enumerate(chart["drops"], 1)], again={"mixed": False, "ordered": {}, "last": {**chart["last"], "on": dt.date(2026, 8, 20), "provider": "Dr. Lee"}})["items"] if i["blocking"]]
    again = next((i["again"] for i in items if i.get("again")), None)
    letters = lambda on: {next(k for k, v in chart["rows"].items() if r["label"].startswith(v)) for r in again["rows"] if r["on"] == on} if again else set()      # noqa: E731
    return bool(items), again, letters(True), letters(False)


def faults() -> dict:
    out = {"silent": [], "ticked": [], "needless": [], "missing": [], "unticked": []}
    for want, may, chart, words in DATA["cases"]:
        asked, again, on, off = run(DATA["charts"][chart], words)
        may = set(may.replace("-", ""))
        for name, wrong in {"needless": want == "quiet" and again, "silent": want != "quiet" and not asked, "ticked": want != "quiet" and on - may, "missing": want == "rows" and again and may - on - off, "unticked": want == "rows" and again and may - on}.items():
            out[name] += [f"{chart}: {words}"] * bool(wrong)
    return out


def test_no_row_is_ticked_that_nobody_asked_for_and_no_order_is_silent():
    found = faults()
    assert not {k: new for k, v in found.items() if (new := set(v) - set(KNOWN[k]))}


def test_return_visits_said_in_words():
    wrong = [w for days, w in DATA["returns"] if {tuple(returns.return_days(*x) or ()) for x in ((w, None), (None, w), (w, w))} != {tuple(days)}]
    assert not set(wrong) - set(KNOWN["returns"])


def asked(words: str, *drops) -> bool:
    """Are these refills, filed exactly as they stand on the list, asked about because the words say other directions?"""
    filed = [scribe.MedDraft(name=name, eye=eye, sig=sig, refill=True) for name, eye, sig in drops]
    on_list = {"active": [line(n, *d) for n, d in enumerate(drops, 1)]} if len(drops) > 2 else {}
    return any(i["blocking"] and i["item_id"].endswith("#refill") for i in review(words, note={"medications": filed}, **on_list)[1]["items"])


def test_other_directions_beside_a_refill_are_asked_about():
    """[the words, are they other directions than the list's?] (app/refill_directions.py)"""
    lat, tim, bri = ("Latanoprost 0.005%", "OU", "1 drop at bedtime"), ("Timolol 0.5%", "OD", "1 drop twice a day"), ("Brimonidine 0.2%", "OU", "1 drop 3 times a day")
    assert not [w for w, other in DATA["directions"] if asked(w, lat, tim) != other]
    assert not {w for w, other in DATA["directions_2"] if asked(w, lat, tim, bri) != other} - set(KNOWN["directions_2"])
