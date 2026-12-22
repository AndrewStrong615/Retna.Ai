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
