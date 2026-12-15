import copy
import json

from scribe_eval import dataset
from scribe_eval.runner import Runtime


def test_dataset_valid_and_minimums(cases):
    assert dataset.validate(cases) == []
    distinct = [c for c in cases if c["counts_toward_minimum"]]
    assert len(distinct) >= 120
    for cat, need in dataset.CATEGORIES.items():
        assert sum(c["category"] == cat for c in distinct) >= need
    assert len({c["pair"] for c in cases if c["pair"]}) >= 15


def test_manifest_and_digest_are_current():
    man = json.loads((dataset.DATA / "manifest.json").read_text())
    assert man["content_sha256"] == dataset.digest()
    assert man["split_counts"]["development"] > 80 and 25 <= man["split_counts_distinct"]["regression"] <= 35


def test_split_integrity_families_and_pairs_stay_together(cases):
    fam = {}
    for c in cases:
        fam.setdefault(c["family"], set()).add(c["split"])
    assert all(len(s) == 1 for s in fam.values())
    pairs = {}
    for c in cases:
        if c["pair"]:
            pairs.setdefault(c["pair"], []).append(c)
    for p, mem in pairs.items():
        assert len(mem) == 2 and mem[0]["split"] == mem[1]["split"] and mem[0]["family"] == mem[1]["family"], p


def test_quote_offsets_are_inside_the_scored_text(cases):
    for c in cases:
        t = c["dictation_scored"]
        for group in ("exam", "orders", "medications", "done_today"):
            for f in c["expect"][group]:
                for s in f["spans"]:
                    assert 0 <= s[0] < s[1] <= len(t) and t[s[0]:s[1]].strip(), (c["id"], f["fact_id"])


def test_scored_text_is_masked_text(cases):
    tm02 = next(c for c in cases if c["id"] == "tm02")
    assert "3/14/2025" in tm02["dictation_raw"] and "[DATE]" in tm02["dictation_scored"]


def test_validator_catches_planted_defects(cases):
    base = [copy.deepcopy(c) for c in cases]
    def bad(edit):
        rows = copy.deepcopy(base)
        edit(rows)
        return dataset.validate(rows, check_minimums=False)
    assert any("duplicate id" in e for e in bad(lambda r: r[1].update(id=r[0]["id"])))
    assert any("unknown exam field" in e for e in bad(lambda r: r[0]["expect"]["exam"][0].update(field="lens_ox")))
    assert any("outside the text" in e for e in bad(lambda r: r[0]["expect"]["exam"][0].update(spans=[[0, 9999]])))
    assert any("bad enum" in e for e in bad(lambda r: r[0]["expect"]["exam"][0].update(polarity="maybe")))
    assert any("bad review kind" in e for e in bad(lambda r: r[0]["expect"]["review"].append({"kind": "bogus", "field": "lens_os", "blocking": False, "expressible": True, "why": "", "auto": False})))
    def leak(rows):   # one member of a family moves to the other split
        c = next(x for x in rows if x["partner"])
        c["split"] = "regression" if c["split"] == "development" else "development"
    assert any("spans splits" in e for e in bad(leak))
    # wrong-side label: a right-eye sentence filed as an OS finding
    def wrong_side(rows):
        c = next(x for x in rows if any(f["field"] == "cornea_od" for f in x["expect"]["exam"]))
        f = next(f for f in c["expect"]["exam"] if f["field"] == "cornea_od")
        f["field"] = "cornea_os"
    assert any("names only the other eye" in e or "expected twice" in e for e in bad(wrong_side))
    def contradiction(rows):
        c = rows[0]; f = c["expect"]["exam"][0]
        c["expect"]["abstain"].append({"fields": [f["field"]], "why": ""})
    assert any("contradiction" in e for e in bad(contradiction))
    # polarity must agree with the accepted words
    assert any("disagrees with polarity" in e for e in bad(lambda r: r[0]["expect"]["exam"][0].update(accept=["no clear"])))
    # near-duplicate in another family
    def dup(rows):
        a = rows[0]; b = rows[5]
        b["dictation_scored"] = a["dictation_scored"] + " ok"
    assert any("too similar" in e or "duplicate of" in e for e in bad(dup))


def test_exam_fields_and_review_kinds_match_the_scribe():
    with Runtime() as rt:
        info = rt.call("structure", [])["runtime"]
    assert info["exam_fields"] == sorted(set(dataset.EXAM_KEYS) | {"assessment_text", "plan_text"})
    assert set(info["review_kinds"]) == dataset.REVIEW_KINDS
    from scribe_eval import scoring
    assert set(info["blocking"]) == scoring.BLOCKING
