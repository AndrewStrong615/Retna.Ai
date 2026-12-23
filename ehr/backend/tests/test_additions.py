"""Words said after the note was made ADD to it (app/additions.py): what comes in, what stays, what is asked.
First the merge alone (no database), then POST /encounters/{id}/add-words on a real PostgreSQL. Synthetic patients only."""
import uuid

import pytest

from app import additions as A
from app import physician_drafts as pd
from app import scribe
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_drafts import content, save, url
from tests.review_util import confirm_items

BASE = ("Cornea OU clear. Lens OS 2+ NS. Macula OD drusen. Order OCT macula OU. Start timolol OD twice daily. Assessment: cataract OS. "
        "Plan: continue latanoprost OU at bedtime. Return 6 months.")


# ---------- the merge ----------

def add(added, base=BASE, edit=None):
    """(draft, physician's copy, what came in, the questions that were not there before)."""
    ai = scribe.structure(base, {})
    ai.review = scribe.review(ai, base, {})
    mine = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields})
    if edit:
        edit(mine)
    before = {(i.kind, i.field, i.message) for i in ai.review}
    was = mine.model_dump()
    n, m, came = A.merge(ai, mine, scribe.structure(added, {}), earlier=base, added=added, whole=base + "\n" + added, baseline={}, before={})
    assert mine.model_dump() == was                                      # the notes given in are not changed under the caller
    return n, m, came, [i for i in n.review if (i.kind, i.field, i.message) not in before and i.kind in scribe.BLOCKING]


@pytest.mark.parametrize("words, where", [
    ("Macula OS drusen.", ("fields", "macula_os")),
    ("Conjunctiva OU white and quiet.", ("fields", "conjunctiva_od")),
    ("Also refer her to low vision services.", ("lines", "low vision")),
    ("Order visual field OU.", ("lines", "visual field")),
    ("Assessment: dry eye OU.", ("fields", "assessment_text")),
])
def test_a_forgotten_sentence_lands_in_a_free_place_without_a_question(words, where):
    _, mine, came, asked = add(words)
    assert not asked, asked
    if where[0] == "fields":
        assert where[1] in came["fields"] and getattr(mine.findings, where[1])
    else:
        assert any(where[1] in x["say"].lower() for x in came["lines"]), came


@pytest.mark.parametrize("words", ["Okay, thank you.", "Cornea OU clear.", "Order OCT macula OU."])
def test_what_the_note_already_says_changes_nothing_and_asks_nothing(words):
    ai, mine, came, asked = add(words)
    assert not asked and not came["fields"] and not came["lines"]
    assert len(ai.orders) == 1 and len(mine.orders) == 1


@pytest.mark.parametrize("words, old, new", [
    ("Lens OS 3+ NS.", "2+ NS", "3+ NS"),
    ("Actually, lens OS 3+ NS.", "2+ NS", "3+ NS"),
    ("Start timolol OD once daily.", "twice daily", "once daily"),
    ("Order OCT macula OS.", "OCT macula OU", "OCT macula OS"),
    ("Return 3 months.", "6 months", "3 months"),
])
def test_a_contradiction_shows_both_asks_once_and_overwrites_nothing(words, old, new):
    ai0 = scribe.structure(BASE, {})
    ai, mine, came, asked = add(words)
    for note in (ai, mine):
        assert note.findings.lens_os == "2+ NS" and len(note.medications) == len(ai0.medications) and len(note.orders) == 1
        assert note.follow_up == ai0.follow_up and note.medications[0].sig == ai0.medications[0].sig
    assert not came["fields"] and not came["lines"]
    (choice,) = came["choices"]                                          # what the buttons offer
    assert old in str(choice["old"]) and new in str(choice["new"])
    assert len(asked) == 1, asked                                        # one contradiction, one question
    assert [asked[0].kind, asked[0].field] == choice["item"]


@pytest.mark.parametrize("words", [
    "Sorry, the left eye.", "Actually, no cataract.", "Scratch that.", "Cancel the OCT.", "Skip the referral.", "Stop latanoprost.", "It was the other eye.",
    "We can hold off on the drops.", "Increase it to three times a day.", "She smokes.", "Lens OD 2+ NS too.", "Sorry, lens OD 2+ NS.", "Patient wants to wait with timolol.",
    "Make that three times a day.", "The left one is worse."])
def test_words_that_point_back_or_found_no_place_are_asked_about(words):
    ai, mine, _, asked = add(words)
    assert asked, words
    assert any(words.strip(".") in i.message for i in asked), asked      # in the physician's own words
    assert mine.findings.lens_os == "2+ NS" and mine.orders and mine.medications


# Sentences of the first independent review: each has a part that lands plainly and a part that does not, or changes something without naming a line.
@pytest.mark.parametrize("words", """Plan: stop the drops.
Plan: hold the steroid.
Plan: defer SLT.
Plan: come back sooner.
Plan: cut the drops to once daily.
Plan: skip the injection.
Start brimonidine OD twice daily in place of timolol.
start brimonidine OD twice a day and stop the timolol
Order visual field OU and drop the OCT.
Order an MRI of the brain, no OCT needed.
Lens OD 2+ NS, not OS.
Macula OS drusen, hold the drops
OCT looks worse on the left.
Return in 6 months, sooner if flashes.
Assessment: pseudophakia OS.
Assessment: no cataract.
Assessment: macular degeneration OU, cataract resolved.
She stopped the timolol herself last week.
Injected Avastin OS today and gave her samples of Xiidra.
Iris OS normal but lens worse.
Continue latanoprost only in the right eye.""".splitlines())
def test_a_part_that_did_not_land_is_never_silent(words):
    assert add(words)[3], words


@pytest.mark.parametrize("words", """Refer to low vision.
Order OCT optic nerve OU.
Lens OD 1+ NS. Iris OS normal.
No cells or flare OU.
Iris OU normal. Vitreous OU clear.
Injected Avastin OS today.
Start prednisolone OS four times daily.
Plan: start prednisolone OS four times daily.
Also note, lens OD trace NS.
Periphery OU flat, no tears.
Assessment: cataract OD.
Return 6 months.""".splitlines())
def test_a_plain_sentence_is_not_asked_about(words):
    assert not add(words)[3], words


def test_a_question_another_check_no_longer_asks_does_not_swallow_ours():
    def later(n):
        n.follow_up = "Return 8 months"
    ai, mine, came, asked = add("Return 1 week for pressure check.", edit=later)      # the omission check is silent: the physician changed that field
    assert mine.follow_up == "Return 8 months" and came["choices"][0]["old"] == "Return 8 months" and asked

    def removed(n):
        n.medications = [m for m in n.medications if m.name != "latanoprost"]
    _, _, _, asked = add("Stop latanoprost.", edit=removed)
    assert any((i.field or "").startswith("added_words[") for i in asked), asked


def reported(quotes, review=(), **k):
    """What a model could answer for the new words (the parser of the tests never repeats the earlier dictation)."""
    more = scribe.structure("", {})
    more.review = [scribe.ReviewItem(**x) for x in review]
    more.evidence = [scribe.Evidence(field=f, quote=q) for f, q in quotes]
    for f, v in k.pop("findings", {}).items():
        setattr(more.findings, f, v)
    for f, v in k.items():
        setattr(more, f, v)
    return more


def add_reported(added, more, edit=None):
    ai = scribe.structure(BASE, {})
    ai.review = scribe.review(ai, BASE, {})
    mine = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields})
    if edit:
        edit(mine)
    old = {(i.kind, i.field, i.message) for i in ai.review}
    n, m, came = A.merge(ai, mine, more, earlier=BASE, added=added, whole=BASE + "\n" + added, baseline={}, before={})
    return m, came, [i for i in n.review if (i.kind, i.field, i.message) not in old and i.kind in scribe.BLOCKING]


def test_what_was_taken_out_does_not_come_back_because_a_model_repeats_it():
    def edit(n):
        n.medications, n.orders, n.follow_up, n.findings.lens_os = [], [], None, None
    ai = scribe.structure(BASE, {})
    more = reported([("iris_os", "Iris OS normal.")], findings={"iris_os": "normal", "lens_os": "2+ NS", "assessment_text": "cataract OS", "plan_text": "continue latanoprost OU at bedtime. Return 6 months"},
                    medications=ai.medications, orders=[scribe.Order(kind="imaging", title="Macular OCT both eyes", eye="OU")], follow_up="Return 6 months")
    mine, came, asked = add_reported("Iris OS normal.", more, edit)
    assert came["fields"] == ["iris_os"] and not came["lines"] and not came["choices"] and not asked
    assert mine.medications == [] and mine.orders == [] and mine.follow_up is None and mine.findings.lens_os is None
    # named again: not filed, not lost, asked
    more = reported([], medications=[ai.medications[0]])
    mine, came, asked = add_reported("Start timolol OD twice daily.", more, edit)
    assert mine.medications == [] and came["choices"][0]["old"] is None and asked


def test_a_question_the_model_reports_itself_is_never_dropped():
    w = "Lens OS is worse, three plus."
    more = reported([("lens_os", w)], [dict(kind="uncertain", field="lens_os", message="Is it 3+ or 2+?"), dict(kind="uncertain", field=None, message="Which eye?")], findings={"lens_os": "3+ NS"})
    _, came, asked = add_reported(w, more)
    said = " ".join(i.message for i in asked)
    assert "Is it 3+ or 2+?" in said and "Which eye?" in said and "3+ NS" in said and len({(i.kind, i.field) for i in asked}) == len(asked)


def test_an_order_the_model_worded_otherwise_is_filed():
    _, came, _ = add_reported("Get an MRI of the brain and orbits.", reported([], orders=[scribe.Order(kind="imaging", title="MRI brain/orbits", eye="NA")]))
    assert came["lines"] == [{"list": "orders", "say": "MRI brain/orbits"}]


def test_the_same_contradiction_said_again_asks_again():
    note, mine, first, asked = add("Lens OS 3+ NS.")
    words = BASE + "\nLens OS 3+ NS."
    n, _, came = A.merge(note, mine, scribe.structure("Lens OS 3+ NS.", {}), earlier=words, added="Lens OS 3+ NS.", whole=words + "\nLens OS 3+ NS.", baseline={}, before=first)
    was = {i.message for i in note.review}
    assert [i for i in n.review if i.message not in was and "3+ NS" in i.message] and len(came["choices"]) == 1


@pytest.mark.parametrize("words, plan, new", [
    ("Return 3 months.", "Return 6 months", "Return 3 months"),
    ("Start latanoprost OU twice daily.", "continue latanoprost OU at bedtime", "continue latanoprost OU twice daily"),
])
def test_a_choice_says_what_the_plan_still_says(words, plan, new):
    _, _, came, _ = add(words)
    assert (came["choices"][0]["plan"], came["choices"][0]["plan_new"]) == (plan, new)


@pytest.mark.parametrize("plan", [
    "return 6 months with visual field and dilation", "continue latanoprost OU qHS, return 6 months", "warm compresses and return in 6 months for dilation",
    "Return in 1.5 years", "Return in a year and a half", "Return 6 months, recheck left eye"])
def test_a_sentence_that_says_more_than_the_interval_is_never_rewritten(plan):
    def edit(n):
        n.findings.plan_text = n.follow_up = plan
    c = add("Return in 3 months.", edit=edit)[2]["choices"][0]
    assert (c["new"], c["plan_new"]) == ("Return in 3 months", None) and c["item"][1].startswith("added_words[")      # and the question outlives the new value


def test_an_interval_that_stands_twice_in_the_plan_is_left_to_the_physician():
    def edit(n):
        n.findings.plan_text = "Return 6 months. Follow up 6 months."
    c = add("Return 3 months.", edit=edit)[2]["choices"][0]
    assert c["plan"] and c["plan_new"] is None and c["item"][1].startswith("added_words[")


def test_the_return_visit_is_changed_not_the_test_with_the_same_interval():
    def edit(n):
        n.findings.plan_text = "Repeat OCT nerve OU in 6 months. Return 6 months."
    c = add("Return 3 months.", edit=edit)[2]["choices"][0]
    assert (c["plan"], c["plan_new"]) == ("Return 6 months", "Return 3 months")


def twice(first, second, base=BASE, answered=()):
    note, mine, came, _ = add(first, base=base)
    words = base + "\n" + first
    n, m, again = A.merge(note, mine, scribe.structure(second, {}), earlier=words, added=second, whole=words + "\n" + second, baseline={}, before=came, answered={":".join(came["choices"][0]["item"]) + "|" + came["choices"][0]["message"]} if answered else set())
    return n, m, again


@pytest.mark.parametrize("first, second, kept", [("Cornea OD 2+ SPK.", "Cornea OD pterygium.", "2+ SPK"), ("Lens OS 3+ NS.", "Lens OS 1+ PSC.", "3+ NS")])
def test_a_second_finding_does_not_erase_the_question_about_the_first(first, second, kept):
    n, _, came = twice(first, second)
    assert any(kept in i.message for i in n.review) and len(came["choices"]) == 2 and len({tuple(c["item"]) for c in came["choices"]}) == 2


def test_a_drug_question_survives_the_next_drug():
    n, _, came = twice("Start timolol OD three times daily.", "Start timolol OS once daily.")
    assert any("three times daily" in i.message for i in n.review) and any("three times daily" in c["say"] for c in came["choices"])
    n, _, _ = twice("Start timolol OD three times daily.", "Start timolol OS once daily.", answered=True)      # answered: not asked again in our name
    assert not any((i.field or "").startswith("added_words[") and "three times daily" in i.message for i in n.review)


def steps(*said, base=BASE, edits=None, answered=()):
    """Several additions in a row, each on the note the one before left. edits: {step: change made by hand before it}; answered: steps whose questions were answered."""
    ai = scribe.structure(base, {})
    mine, came, words, done = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields}), {}, base, set()
    for n, s in enumerate(said):
        if edits and n in edits:
            edits[n](mine)
        if n - 1 in answered:
            done |= {":".join(c["item"]) + "|" + c["message"] for c in came["choices"]}
        ai, mine, came = A.merge(ai, mine, scribe.structure(s, {}), earlier=words, added=s, whole=words + "\n" + s, baseline={}, before=came, answered=done)
        words += "\n" + s
    return ai, mine, came


def test_the_newest_directions_replace_the_older_question():
    n, _, came = steps("Start timolol OD three times daily.", "Start timolol OD once daily.")
    assert ["once daily" in c["say"] for c in came["choices"]] == [True] and not any("say \"timolol OD three times daily" in i.message for i in n.review)


def sig(name, new):
    def edit(m):
        m.medications = [x.model_copy(update={"sig": new}) if x.name == name else x for x in m.medications if new or x.name != name]
    return edit


@pytest.mark.parametrize("by_hand, was", [(None, "nothing"), ("1 drop twice daily", "timolol OD 1 drop twice daily"), ("three times a day", None)])
def test_an_open_drug_question_outlives_an_edit_and_says_what_stands_there_now(by_hand, was):
    n, _, came = steps("Start timolol OD three times daily.", "Start timolol OS once daily.", edits={1: sig("timolol", by_hand)})
    assert [c["was"] for c in came["choices"] if "three times daily" in c["say"]] == ([was] if was else [])      # None: typed by hand already, in other words
    assert not any("the note says \"timolol OD twice daily" in i.message for i in n.review)


def test_an_eye_whose_drug_is_open_is_not_forgotten_when_the_old_line_is_replaced():
    def left(m):
        m.medications = [x.model_copy(update={"eye": "OS", "sig": "twice daily"}) if x.name == "prednisolone" else x for x in m.medications]
    n, _, came = steps("Start prednisolone OD three times daily.", "Start prednisolone OS twice daily.", base=BASE + " Start prednisolone OU four times daily.", edits={1: left})
    assert any("prednisolone OD three times daily" in i.message for i in n.review)


@pytest.mark.parametrize("first, second, value, third", [("Lens OS 1+ PSC.", "Lens OS 3+ NS.", "3+ NS", "Lens OS 4+ NS."), ("Lens OS 1+ PSC.", "Iris OD normal.", "2+ NS dense", "Lens OS 4+ NS.")])
def test_an_open_finding_outlives_a_change_of_the_field(first, second, value, third):
    def change(m):
        m.findings.lens_os = value
    n, _, _ = steps(first, second, third, edits={2: change})
    assert any("1+ PSC" in i.message for i in n.review if i.kind in scribe.BLOCKING)


@pytest.mark.parametrize("first", ["Start timolol OD twice daily for two weeks.", "Start timolol 0.5% OD twice daily.", "Start timolol OD twice daily as needed."])
def test_a_length_strength_or_as_needed_is_not_taken_for_the_same_directions(first):
    n, _, came = steps(first, "Start timolol OS once daily.")
    assert any(i.field.startswith("added_words[") for i in n.review) and any(c["say"].startswith("timolol") and "OD" in c["say"] for c in came["choices"])


def test_one_answer_does_not_close_another_question_about_the_same_line():
    ai, mine, came = steps("Stop timolol.")
    one = {"contradiction:medications[timolol#1]|timolol: filed directions differ from the dictation"}
    n, _, _ = A.merge(ai, mine, scribe.structure("Start timolol OS once daily.", {}), earlier=BASE + "\nStop timolol.", added="Start timolol OS once daily.", whole=BASE + "\nStop timolol.\nStart timolol OS once daily.", baseline={}, before=came, answered=one)
    assert any("stops or holds it" in i.message for i in n.review)


def test_the_same_stop_for_two_lines_needs_two_answers():
    base = BASE + " Start timolol OS once daily."
    ai, mine, came = steps("Stop timolol.", base=base)
    stops = [f"{i.kind}:{i.field}|{i.message}" for i in ai.review if "stops or holds" in i.message]
    n, _, _ = A.merge(ai, mine, scribe.structure("Start timolol OU three times daily.", {}), earlier=base + "\nStop timolol.", added="Start timolol OU three times daily.",
                      whole=base + "\nStop timolol.\nStart timolol OU three times daily.", baseline={}, before=came, answered={stops[0]})
    assert len(stops) == 2 and any("stops or holds it" in i.message for i in n.review)


@pytest.mark.parametrize("words", ["The rest of the exam is normal.", "Exam otherwise unremarkable.", "Everything else normal both eyes."])
def test_the_rest_is_normal_fills_what_is_empty_and_asks_nothing(words):
    n, m, came = steps(words)
    f = m.findings
    assert (f.lens_os, f.macula_od, f.cornea_od, f.lens_od, f.optic_nerve_os) == ("2+ NS", "drusen", "clear", "normal", "normal")
    assert not came["choices"] and not [i.message for i in n.review if i.kind in scribe.BLOCKING]


@pytest.mark.parametrize("words", ["Dilated exam otherwise normal.", "Anterior segment otherwise normal both eyes.", "All other findings normal."])
def test_otherwise_normal_leaves_what_stands_there(words):
    assert not steps(words)[2]["choices"]


def test_a_finding_beside_the_rest_does_not_bring_back_what_stands_there():
    assert not steps("Pupils OD 4 mm, the rest of the exam is normal.")[2]["choices"]


def test_exam_normal_is_asked_about_only_where_the_note_says_something_abnormal():
    _, m, came = steps("Exam normal both eyes.")
    assert {c["field"] for c in came["choices"]} == {"lens_os", "macula_od"} and m.findings.cornea_od == "clear" and m.findings.iris_od == "normal"


@pytest.mark.parametrize("base, field", [("Trace cell right eye. Assessment: iritis OD. Plan: observe.", "anterior_chamber_od"),
                                          ("There is an infiltrate in the left cornea. Assessment: corneal ulcer OS. Plan: Return 1 day.", "cornea_os"),
                                          ("Dot hemorrhages in both maculas. Assessment: diabetic retinopathy OU. Plan: observe.", "macula_od")])
def test_normal_is_not_written_over_something_said_before_that_the_note_lacks(base, field, monkeypatch):
    monkeypatch.setattr(scribe.said_findings, "fill", lambda *a: None)      # it files these by itself since 2026-12-23; here the note must lack them
    n, m, _ = steps("The rest of the exam is normal.", base=base)
    assert getattr(m.findings, field) is None and m.findings.iris_od == "normal" and [i for i in n.review if i.kind in scribe.BLOCKING]


@pytest.mark.parametrize("words, field", [("Macula OD normal and the rest of the exam is normal.", "macula_od"), ("Lens OS normal, otherwise exam normal.", "lens_os"), ("The rest of the exam is normal, macula OD normal.", "macula_od")])
def test_a_structure_named_beside_the_rest_is_not_the_rest(words, field):
    n, m, came = steps(words)
    assert field in {c.get("field") for c in came["choices"]} | {i.field for i in n.review} and getattr(m.findings, field) != "normal"


@pytest.mark.parametrize("base, words, field", [("Anterior chamber OD flat. Assessment: PVD OS. Plan: Return 1 day.", "Slit lamp exam normal both eyes.", "anterior_chamber_od"),
                                                ("Optic nerve OS 0.9 cup. Assessment: glaucoma OS. Plan: observe.", "Dilated exam normal both eyes.", "optic_nerve_os")])
def test_a_flat_chamber_or_a_large_cup_is_not_plainly_normal(base, words, field):
    assert field in {c.get("field") for c in steps(words, base=base)[2]["choices"]}


def test_normal_for_a_finding_taken_out_by_hand_or_against_a_typed_assessment_is_asked_about():
    def out(m):
        m.findings.macula_od = None
    def typed(m):
        m.findings.assessment_text = "wet AMD OS"
    _, m, came = steps("Dilated exam normal right eye.", edits={0: out})
    assert m.findings.macula_od is None and [(c["was"], c["new"]) for c in came["choices"] if c["field"] == "macula_od"] == [("nothing", "normal")]
    _, m, came = steps("The rest of the exam is normal.", base="Cornea OU clear. Return 6 months.", edits={0: typed})
    assert m.findings.macula_os is None and "macula_os" in {c["field"] for c in came["choices"]} and m.findings.iris_os == "normal"


def test_exam_normal_except_keeps_its_exception():
    _, m, came = steps("The rest of the exam is normal except 3+ NS OD.")
    assert m.findings.lens_od and "3+ NS" in m.findings.lens_od and m.findings.lens_os == "2+ NS"
    n, m, came = steps("Exam otherwise normal except 4+ NS OS.")
    assert m.findings.lens_os == "2+ NS" and any(c["field"] == "lens_os" and "4+ NS" in c["new"] for c in came["choices"])


def test_answers_are_read_by_the_words_of_the_question():
    state = {"items": [{"item_id": "a#1", "kind": "k", "field": "a", "message": "x | y"}, {"item_id": "b", "kind": "k", "field": "b", "message": "z"}], "decisions": [{"item_id": "a#1", "status": "resolved"}, {"item_id": "gone", "status": "reopened"}, {"item_id": "b", "status": "reopened"}]}
    assert A._answered(state) == {"k:a|x", "k:a|y", "gone"}


def test_a_line_filed_after_all_is_not_asked_about_as_missing():
    n, m, _ = steps("Start timolol OD three times daily.", "Start timolol OS once daily.", "Start timolol OD three times daily.", "Iris OD normal.", edits={1: sig("timolol", None)})
    assert [x.sig for x in m.medications if x.name == "timolol" and x.eye == "OD"] == ["three times daily"] and not any('says "nothing"' in i.message or 'says \\"nothing' in i.message for i in n.review)


def test_a_stop_is_not_asked_about_a_line_that_came_after_it():
    n, m, _ = steps("Stop timolol.", "Start timolol OD once daily.", edits={1: sig("timolol", None)})
    assert not any("stops or holds" in i.message for i in n.review) and len(m.medications) == 2


def test_an_answered_finding_is_not_asked_about_again():
    n, _, came = steps("Macula OD hemorrhage.", "Macula OD edema.", answered=(0,))
    assert not any("hemorrhage\"" in i.message for i in n.review if i.field == "macula_od") and [c["new"] for c in came["choices"]] == ["edema"]


def test_a_third_finding_has_a_question_of_its_own():
    _, _, came = steps("Cornea OD 2+ SPK.", "Cornea OD pterygium.", "Cornea OD scar.")
    assert len(came["choices"]) == 3 == len({tuple(c["item"]) for c in came["choices"]})


@pytest.mark.parametrize("answered", [(), (0,)])
def test_an_open_stop_survives_the_next_drug(answered):
    ai, mine, came = steps("Stop timolol.")
    ids = {f"{i.kind}:{i.field}|{i.message}" for i in ai.review} if answered else set()
    n, m, _ = A.merge(ai, mine, scribe.structure("Start timolol OS once daily.", {}), earlier=BASE + "\nStop timolol.", added="Start timolol OS once daily.", whole=BASE + "\nStop timolol.\nStart timolol OS once daily.",
                      baseline={}, before=came, answered=ids)
    assert any("the dictation stops or holds it" in i.message for i in n.review) is not bool(answered) and len(m.medications) == 3


def test_a_deleted_code_never_comes_back_by_itself():
    base = "Assessment: glaucoma suspect OD. Plan: observe."
    ai = scribe.structure(base, {})
    ai.billing.icd10_codes = [scribe.Diagnosis(code="H40.001", description="Preglaucoma, unspecified, right eye", eye="OD")]
    ai.billing.procedures = [scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT"])]
    mine = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields})
    mine.billing.icd10_codes, mine.billing.procedures = [], []
    more = scribe.structure("Iris OD normal.", {})
    more.billing.icd10_codes = [scribe.Diagnosis(code="H40.011", description="Open angle with borderline findings, right eye", eye="OD")]
    more.billing.procedures = [scribe.Code(code="67028", description="Intravitreal injection", modifiers=["RT", "59"])]
    _, m, came = A.merge(ai, mine, more, earlier=base, added="Iris OD normal.", whole=base + "\nIris OD normal.", baseline={}, before={})
    assert not m.billing.icd10_codes and not m.billing.procedures and {c["list"] for c in came["choices"]} == {"icd10_codes", "procedures"}


@pytest.mark.parametrize("words, field, value", [("Papilloma both lids OU.", "lids_od", "papilloma"), ("Chalazion on both lids OS.", "lids_od", "chalazion"), ("Cornea guttata both sides.", "cornea_od", "guttata")])
def test_both_still_says_which_eye(words, field, value):
    assert add_reported(words, reported([(field, words)], findings={field: value}))[2]


def test_one_day_that_got_lost_is_asked_about():
    assert add_reported("Plan: patch right eye for one day.", reported([], findings={"plan_text": "Patch right eye"}))[2]


def test_a_code_the_words_do_not_spell_out_is_asked_about_not_dropped():
    base = "Assessment: glaucoma suspect OD. Plan: observe."
    ai = scribe.structure(base, {})
    ai.billing.icd10_codes = [scribe.Diagnosis(code="H40.001", description="Preglaucoma, unspecified, right eye", eye="OD")]
    mine = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields})
    more = reported([], findings={"assessment_text": "POAG OD"})
    more.billing.icd10_codes = [scribe.Diagnosis(code="H40.1111", description="Primary open-angle glaucoma, right eye, mild stage", eye="OD")]
    _, m, came = A.merge(ai, mine, more, earlier=base, added="Assessment: POAG OD.", whole=base + "\nAssessment: POAG OD.", baseline={}, before={})
    assert any(c.get("list") == "icd10_codes" and c["new"]["code"] == "H40.1111" for c in came["choices"]) and len(m.billing.icd10_codes) == 1


def test_a_sentence_of_the_plan_that_says_more_is_shown_but_never_rewritten():
    def edit(n):
        n.findings.plan_text = "Return 6 months with a visual field."
    _, mine, came, asked = add("Return 1 week for a pressure check.", edit=edit)
    c = came["choices"][0]
    assert c["plan"].startswith("Return 6 months with") and c["plan_new"] is None and c["item"][1].startswith("added_words[")      # a question that stays until it is answered
    assert mine.findings.plan_text == "Return 6 months with a visual field."


def test_the_plan_sentence_shown_is_the_one_that_says_the_old_value():
    def edit(n):
        n.findings.plan_text = "Dr. Smith will see in 2 weeks. Return 6 months."
    c = add("Return in 6 weeks.", edit=edit)[2]["choices"][0]
    assert (c["plan"], c["plan_new"]) == ("Return 6 months", "Return 6 weeks")


FULL = "Conjunctiva OU white. Iris OU normal. Macula OS flat. Lens OU 1+ NS. Assessment: cataract OU. Plan: observe. Return 2 months."


# Second independent review
@pytest.mark.parametrize("words", """Vitreous OU clear with macula edema OS.
Cornea OU clear with dense cataract OS.
Cornea OU clear and lens OU clear.
Lids OU clear with lens opacity OS.
Assessment: sarcoidosis, lens OS PSC.
Order chest x-ray and start Diamox 250 mg.
Refer to retina OS and start acyclovir.
Start brimonidine OS twice daily and valacyclovir 1 gram three times daily.
Plan: no treatment.""".splitlines())
def test_one_structure_in_the_field_of_another_and_two_instructions_in_one_line_are_asked_about(words):
    assert add(words, base=FULL)[3], words


@pytest.mark.parametrize("base, words", [(FULL.replace("Conjunctiva OU white. ", ""), "Conjunctiva OU white, iris rubeosis OS."), ("Lens OD PCIOL. Assessment: pseudophakia right eye.", "Schedule cataract surgery OD.")])
def test_what_the_other_fields_of_the_note_say_counts(base, words):
    assert add(words, base=base)[3], words


@pytest.mark.parametrize("base, words", [
    (FULL, "Assessment: dry eye both eyes."), (FULL, "Start prednisolone OD four times daily for one week."), (FULL, "Return in 8 weeks."), (BASE, "Continue latanoprost OU at bedtime."),
    (FULL, "Plan: observe."), (BASE, "Schedule cataract surgery OS.")])
def test_everyday_words_are_not_asked_about(base, words):
    assert not add(words, base=base)[3], words


def test_what_was_taken_out_does_not_come_back_in_other_words():
    base = "Cornea OU clear. Assessment: iritis OD. Plan: observe. Refer to rheumatology. Return in 3 months."
    ai = scribe.structure(base, {})
    mine = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields})
    mine.orders, mine.follow_up, mine.findings.plan_text = [], None, "Observe."
    more = reported([("iris_od", "Iris OD normal.")], findings={"iris_od": "normal"}, orders=[scribe.Order(kind="referral", title="Rheumatology referral", eye="NA")], follow_up="3 month follow-up")
    _, m, came = A.merge(ai, mine, more, earlier=base, added="Iris OD normal.", whole=base + "\nIris OD normal.", baseline={}, before={})
    assert m.orders == [] and m.follow_up is None and came["fields"] == ["iris_od"]


def test_an_order_the_new_words_do_not_name_is_not_filed_by_itself():
    mine, came, asked = add_reported("Iris OD normal.", reported([("iris_od", "Iris OD normal.")], findings={"iris_od": "normal"}, orders=[scribe.Order(kind="imaging", title="Chest CT", eye="NA")]))
    assert len(mine.orders) == 1 and came["choices"][0]["old"] is None and asked


def test_a_word_that_only_begins_like_a_small_one_is_not_small():
    w = "Conjunctiva OS ulcer, perforated."
    assert add_reported(w, reported([("conjunctiva_os", w)], findings={"conjunctiva_os": "ulcer"}))[2]


def test_a_newer_value_takes_the_place_of_the_older_question():
    words = BASE + "\nLens OS 3+ NS."
    note, mine, first, _ = add("Lens OS 3+ NS.")
    n, _, came = A.merge(note, mine, scribe.structure("Lens OS 4+ NS.", {}), earlier=words, added="Lens OS 4+ NS.", whole=words + "\nLens OS 4+ NS.", baseline={}, before=first)
    (item,) = [i for i in n.review if i.field == "lens_os"]
    assert "4+ NS" in item.message and "3+ NS" not in item.message and [c["say"] for c in came["choices"]] == ["4+ NS"]


def test_only_words_without_a_place_are_offered_for_the_plan():
    assert A.NO_PLACE in add("She smokes.")[3][0].message
    assert not any(A.NO_PLACE in i.message for i in add("Stop the drops.")[3])


def test_new_words_keep_their_lines():
    assert A.new_words("a b.\nPlan:\n- start x\n- y", "a  b.") == "Plan:\n- start x\n- y"
    assert A.new_words("a c. more", "a b.") is None and A.new_words("a b.", "a b.") is None


def test_corrections_stay_and_a_corrected_finding_is_compared_with_the_correction():
    def edit(n):
        n.findings.lens_os, n.findings.assessment_text = "3+ NS", "Dense cataract, left eye."
    _, mine, came, asked = add("Macula OS drusen.", edit=edit)
    assert mine.findings.lens_os == "3+ NS" and mine.findings.assessment_text == "Dense cataract, left eye." and came["fields"] == ["macula_os"] and not asked
    _, mine, came, _ = add("Lens OS 4+ NS.", edit=edit)
    assert mine.findings.lens_os == "3+ NS" and came["choices"][0]["old"] == "3+ NS"
    _, mine, came, _ = add("Lens OS 3+ NS.", edit=edit)                  # the correction, now also dictated
    assert mine.findings.lens_os == "3+ NS" and not came["choices"]


def test_what_the_physician_took_out_stays_out():
    def edit(n):
        n.findings.macula_od, n.orders, n.medications = None, [], []
    ai, mine, came, _ = add("Macula OS drusen.", edit=edit)
    assert mine.findings.macula_od is None and mine.orders == [] and mine.medications == [] and came["fields"] == ["macula_os"]


def test_the_texts_get_the_words_at_the_end():
    def edit(n):
        n.findings.plan_text = "My own plan."
    _, mine, _, _ = add("Plan: start artificial tears OU four times daily.", edit=edit)
    assert mine.findings.plan_text.startswith("My own plan. ") and "artificial tears" in mine.findings.plan_text


def test_a_finding_that_is_already_in_question_stays_one_question():
    base = BASE.replace("Lens OS 2+ NS", "Lens OS possibly 2+ NS")
    ai, _, came, asked = add("Lens OS 3+ NS.", base=base)
    assert [i.field for i in asked] == ["lens_os"] and "hedged" in asked[0].message and "later say \"3+ NS\"" in asked[0].message
    assert came["choices"][0]["item"] == ["uncertain", "lens_os"]
    again = scribe.review(ai, base + "\nLens OS 3+ NS.", {})              # what every save and /sign compute: the same question, with the same words
    assert [i.message for i in again if i.field == "lens_os"] == [asked[0].message]


def test_several_lines_of_one_drug_offer_no_replacement():
    base = "Start prednisolone OS four times daily. Start prednisolone OD twice daily. Assessment: iritis."
    _, mine, came, asked = add("Start prednisolone OU once daily.", base=base)
    assert len(mine.medications) == 2 and asked and all(c["old"] is None for c in came["choices"])


def test_a_dictation_that_broke_off_is_still_broken_there():
    base = "Cornea OU clear. Assessment: glauc"
    ai0 = scribe.structure(base, {})
    first = {(i.kind, i.field) for i in scribe.review(ai0, base, {}) if i.kind in scribe.BLOCKING}
    ai, *_ = add("Lens OS 2+ NS.", base=base)
    assert first <= {(i.kind, i.field) for i in ai.review}


def test_only_words_after_the_earlier_ones_count():
    assert A.new_words("a b c", "a b") == "c"
    assert A.new_words("a  b\nc d", "a b") == "c d"
    for now, was in (("a b", "a b"), ("a x c", "a b"), ("a", "a b"), ("a bc", "a b"), ("c", "")):
        assert not A.new_words(now, was)


# ---------- the route ----------

def post(c, h, eid, body, words, revision=1, who="provider", first=BASE, version=None):
    return c.post(f"/encounters/{eid}/add-words", headers=h[who], json={"transcript": f"{first}\n{words}", "draft_version": version or body["draft_version"], "working_revision": revision})


def visit(c, h, edit=None, confirm=True, **kw):
    """A drafted visit whose physician has corrected `edit` and answered every question."""
    eid, pid, _, body = new_visit(c, h, text=BASE, **kw)
    r = save(c, h, eid, body, edit=edit)
    assert r.status_code == 200, r.text
    if confirm and r.json()["review"]["open_items"]:
        r = save(c, h, eid, body, expected=1, edit=edit, decisions=[{**a, "decision": "confirm"} for a in confirm_items(r.json()["review"]["open_items"])])
        assert r.status_code == 200 and not r.json()["review"]["open_items"], r.text
    return eid, pid, body, r.json()["working"]["revision"]


def signable(w, version, review):
    acks = [{"item_id": d["item_id"], "fingerprint": d["fingerprint"]} for d in review["decisions"] if d["status"] == "resolved" and d["decision"] != "remove"]
    return {"draft_version": version, "working_revision": w["revision"], "acknowledgements": acks,
            **{k: w["content"][k] for k in ("findings", "billing", "orders", "medications", "follow_up")}}


def test_one_forgotten_sentence_keeps_corrections_and_answers_and_can_be_signed(env, h):
    c = env["client"]
    eid, _, body, rev = visit(c, h, edit={"macula_od": "Few hard drusen", "cornea_od": "clear, small scar"}, tech={"iop_od": 14})
    answered = {d["item_id"] for d in c.get(url(eid), headers=h["provider"]).json()["review"]["decisions"]}
    r = post(c, h, eid, body, "Also refer her to low vision services.", rev)
    assert r.status_code == 200, r.text
    d, w = r.json()["draft"], r.json()["working"]
    assert d["draft_version"] == 2 and w["source_draft_version"] == 2 and w["revision"] == rev + 1 and not r.json()["stale_source"]
    assert w["content"]["findings"]["macula_od"] == "Few hard drusen" and w["content"]["findings"]["cornea_od"] == "clear, small scar"
    assert [o["title"] for o in w["content"]["orders"]][-1].lower().count("low vision") == 1 and len(w["content"]["orders"]) == 2
    assert d["added"]["words"] == "Also refer her to low vision services." and d["added"]["from"] == 1 and not d["added"]["choices"]
    assert r.json()["review"]["open_items"] == []                        # nothing has to be answered again
    assert answered == {x["item_id"] for x in r.json()["review"]["decisions"]}
    # the whole dictation is stored with the new version, the first version is untouched
    notes = owner_rows(env, "SELECT version, transcript, content FROM notes WHERE encounter_id = %s ORDER BY version", eid)
    assert [n["version"] for n in notes] == [1, 2] and notes[0]["transcript"] == BASE and "added" not in notes[0]["content"]
    assert notes[1]["transcript"] == BASE + "\nAlso refer her to low vision services."
    # resume shows the same; signing works with the carried answers and files the referral
    assert c.get(url(eid), headers=h["provider"]).json()["working"] == w
    s = sign(c, h, eid, signable(w, 2, r.json()["review"]))
    assert s.status_code == 200, s.text
    assert owner_rows(env, "SELECT count(*) AS n FROM tasks WHERE encounter_id = %s AND kind = 'referral'", eid)[0]["n"] == 1


def test_a_contradiction_blocks_the_signature_until_it_is_answered(env, h):
    c = env["client"]
    eid, _, body, rev = visit(c, h)
    r = post(c, h, eid, body, "Lens OS 3+ NS.", rev).json()
    w, choice = r["working"], r["draft"]["added"]["choices"][0]
    assert w["content"]["findings"]["lens_os"] == "2+ NS" and choice["new"] == "3+ NS"
    s = sign(c, h, eid, signable(w, 2, r["review"]))
    assert s.status_code == 422 and [":".join(choice["item"])] == [i["item_id"] for i in s.json()["detail"]["review"]["items"] if i["field"] == "lens_os"]
    # taking the new value (what the button does) and answering is enough
    findings = {**w["content"]["findings"], "lens_os": "3+ NS"}
    p = c.put(url(eid), headers=h["provider"], json={"source_draft_version": 2, "expected_revision": w["revision"], "request_id": str(uuid.uuid4()),
                                                     "content": {**w["content"], "findings": findings}, "review_decisions": [
        {k: d[k] for k in ("item_id", "decision", "fingerprint")} for d in r["review"]["decisions"]]}).json()
    open_ = p["review"]["open_items"]
    assert [i["field"] for i in open_] == ["lens_os"]
    done = signable(p["working"], 2, p["review"])
    assert sign(c, h, eid, done).status_code == 422
    done["acknowledgements"] += confirm_items(open_)
    assert sign(c, h, eid, done).status_code == 200


def test_an_answer_about_something_the_new_words_touch_opens_again(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text="Lens OS possibly 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year.")
    first = "Lens OS possibly 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year."
    r = save(c, h, eid, body).json()
    r = save(c, h, eid, body, expected=1, decisions=[{**a, "decision": "confirm"} for a in confirm_items(r["review"]["open_items"])]).json()
    assert not r["review"]["open_items"] and any(d["item_id"] == "uncertain:lens_os" for d in r["review"]["decisions"])
    r = post(c, h, eid, body, "Lens OS 3+ NS.", 2, first=first).json()
    assert "lens_os" in [i["field"] for i in r["review"]["open_items"]]


def test_a_second_addition_keeps_the_question_of_the_first(env, h):
    c = env["client"]
    eid, _, body, rev = visit(c, h)
    a = post(c, h, eid, body, "Sorry, the left eye.", rev).json()
    q = {i["item_id"] for i in a["review"]["open_items"]}
    assert q
    b = post(c, h, eid, body, "Sorry, the left eye. Macula OS drusen.", rev + 1, version=2)
    assert b.status_code == 200, b.text
    b = b.json()
    assert q == {i["item_id"] for i in b["review"]["open_items"]} and b["draft"]["draft_version"] == 3 and b["working"]["content"]["findings"]["macula_os"]
    again = post(c, h, eid, body, "Sorry, the left eye. Macula OS drusen. Sorry, the left eye.", rev + 2, version=3).json()
    new = {i["item_id"] for i in again["review"]["open_items"]} - q       # the same words said again are asked about again, as their own question
    assert "uncertain:added_words[sorry-the-left-eye#2]" in new and q <= {i["item_id"] for i in again["review"]["open_items"]}


def test_an_answered_contradiction_is_not_asked_again_by_the_next_addition(env, h):
    """Also on a finding that was in question from the start (hedged): only what the new words bring is asked."""
    c, first = env["client"], BASE.replace("Lens OS 2+", "Lens OS possibly 2+")
    eid, _, _, body = new_visit(c, h, text=first)
    r = save(c, h, eid, body).json()
    said, rev, version = "", 1, 1
    for words, open_field in (("Lens OS 3+ NS.", "lens_os"), ("Return 3 months.", "follow_up"), ("Macula OS drusen.", None), ("Lens OS 4+ NS.", "lens_os")):
        r = save(c, h, eid, {**body, **r["working"]["content"]}, expected=rev, src=version, decisions=[
            {**a, "decision": "confirm"} for a in confirm_items([i for i in r["review"]["items"] if i["blocking"]])]).json()
        assert not r["review"]["open_items"]
        said = f"{said} {words}".strip()
        r = post(c, h, eid, body, said, rev + 1, first=first, version=version).json()
        rev, version = rev + 2, version + 1
        assert [i["field"] for i in r["review"]["open_items"]] == ([open_field] if open_field else []), (words, r["review"]["open_items"])
    assert "4+ NS" in r["review"]["open_items"][0]["message"]


def test_the_same_request_after_a_lost_answer_adds_nothing_twice(env, h):
    c = env["client"]
    eid, _, body, rev = visit(c, h)
    a, b = (post(c, h, eid, body, "Order visual field OU.", rev).json() for _ in range(2))
    assert a == b and len(b["working"]["content"]["orders"]) == 2
    assert len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid)) == 2


def test_words_are_only_added_to_what_the_physician_has_in_front_of_them(env, h):
    c = env["client"]
    eid, _, body, rev = visit(c, h)
    x = post(c, h, eid, body, "Order visual field OU.", rev + 1)
    assert x.status_code == 409 and x.json()["detail"]["code"] == "revision_conflict"
    x = post(c, h, eid, body, "Order visual field OU.", rev, version=7)
    assert x.status_code == 409 and x.json()["detail"]["code"] == "source_draft_changed"
    for first in (BASE.replace("2+", "3+"), "Lens OS clear."):           # the earlier dictation itself was changed: that is a new note
        x = post(c, h, eid, body, "Order visual field OU.", rev, first=first)
        assert x.status_code == 422 and x.json()["detail"]["code"] == "dictation_changed"
    x = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": BASE, "draft_version": 1, "working_revision": rev})
    assert x.status_code == 422
    assert len(owner_rows(env, "SELECT 1 FROM notes WHERE encounter_id = %s", eid)) == 1 and len(owner_rows(env, "SELECT 1 FROM physician_drafts WHERE encounter_id = %s", eid)) == rev


def test_a_scribe_that_fails_leaves_everything_as_it_was(env, h, monkeypatch):
    c = env["client"]
    eid, _, body, rev = visit(c, h)
    before = c.get(url(eid), headers=h["provider"]).json()

    def fail(*a, **k):
        raise scribe.ScribeError("timeout", "The AI service did not answer in time.", True)
    monkeypatch.setattr(scribe, "structure", fail)
    x = post(c, h, eid, body, "Order visual field OU.", rev)
    assert x.status_code == 503 and x.json()["detail"]["retryable"]
    assert c.get(url(eid), headers=h["provider"]).json() == before


def test_not_before_a_note_after_signing_or_from_a_recording(env, h):
    c = env["client"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Test", "last_name": "Synth" + uuid.uuid4().hex[:6], "dob": "1960-01-01"}).json()
    fresh = c.post("/encounters", headers=h["provider"], json={"patient_id": p["patient_id"]}).json()["encounter_id"]
    assert post(c, h, fresh, {"draft_version": 1}, "Order visual field OU.").status_code == 404
    eid, _, body, rev = visit(c, h)
    w = c.get(url(eid), headers=h["provider"]).json()
    assert sign(c, h, eid, signable(w["working"], 1, w["review"])).status_code == 200
    assert post(c, h, eid, body, "Order visual field OU.", rev).status_code == 409
    eid, _, body, rev = visit(c, h)
    owner_rows(env, "UPDATE notes SET content = content || '{\"ambient\": {\"session_id\": \"x\"}}' WHERE encounter_id = %s RETURNING 1", eid)
    x = post(c, h, eid, body, "Order visual field OU.", rev)
    assert x.status_code == 409


def test_a_name_in_the_new_words_never_reaches_the_scribe(env, h, monkeypatch):
    c = env["client"]
    eid, pid, body, rev = visit(c, h)
    name = owner_rows(env, "SELECT last_name FROM patients WHERE patient_id = %s", pid)[0]["last_name"]
    seen = []
    real = scribe.structure
    monkeypatch.setattr(scribe, "structure", lambda text, baseline: seen.append(text + str(baseline)) or real(text, baseline))
    assert post(c, h, eid, body, f"Refer {name} to low vision services.", rev).status_code == 200
    assert seen and name not in seen[0] and "Lens OS 2+ NS" in seen[0]   # the earlier dictation goes along as context


def test_the_content_is_what_a_save_would_accept(env, h):
    """The working copy the server writes is one the screen can save again unchanged."""
    c = env["client"]
    eid, _, body, rev = visit(c, h)
    r = post(c, h, eid, body, "Start prednisolone OS four times daily. Return 3 months.", rev).json()
    w = r["working"]
    x = c.put(url(eid), headers=h["provider"], json={"source_draft_version": 2, "expected_revision": w["revision"], "request_id": str(uuid.uuid4()), "content": w["content"],
                                                     "review_decisions": [{k: d[k] for k in ("item_id", "decision", "fingerprint")} for d in w["review_decisions"]]})
    assert x.status_code == 200 and x.json()["working"]["content"] == w["content"]
    assert content(w["content"])


def test_no_words_are_added_from_a_text_with_a_gap(env, h):  # noqa: F811
    """The page marks speech that got no words (web/lib/speech/open.ts): added to a note, the gap would be hidden."""
    c = env["client"]
    eid, _, _, _ = new_visit(c, h)
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": "Lens clear.\nMacula flat. [words missing 09:04:07]", "draft_version": 1, "working_revision": 1})
    assert r.status_code == 422 and "not written down" in r.json()["detail"]
