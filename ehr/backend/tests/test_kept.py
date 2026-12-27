"""The note is made again (app/kept.py): what the physician had corrected comes back by itself, or it is one blocking question. Never the old value in silence.
First the comparison alone, then POST /encounters/{id}/process on a real PostgreSQL. Synthetic patients only."""
import os
import random

import pytest

from app import additions as A
from app import kept, scribe
from app import physician_drafts as pd
from app import told as T
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_drafts import content, save, url

BASE = ("Cornea OU clear. Lens OS 2+ NS. Macula OD drusen. Start timolol OU twice daily. Assessment: cataract OS. "
        "Plan: observe. Order OCT macula OU. Return in 4 months.")
MORE = "Vitreous clear both eyes."


def draft(text, told=()):
    ai = scribe.structure(text, {})
    ai.review = scribe.review(ai, text, {})
    return T.file(ai, list(told))


def again(edit, more=MORE, base=BASE, told=(), whole=None, choices=()):
    """(the new note, what was put back, the questions)"""
    was = draft(base)
    mine = pd.DraftContent(**{k: v for k, v in T.file(was, list(told)).model_dump().items() if k in pd.DraftContent.model_fields}, told=list(told))
    edit(mine)
    whole = whole or f"{base}\n{more}"
    now, seen = draft(whole, told), mine.model_dump()
    r = kept.merge(was, mine, now, fresh=kept.fresh_words(whole, base), told=told, open_choices=choices)
    assert mine.model_dump() == seen and now.model_dump() == draft(whole, told).model_dump()      # the notes given in are not changed under the caller
    return r


def left(n):
    n.medications = [m.model_copy(update={"eye": "OS"}) for m in n.medications]


def no_oct(n):
    n.orders = []


def six_weeks(n):
    n.follow_up = "Return in 6 weeks"
    n.findings.plan_text = n.findings.plan_text.replace("4 months", "6 weeks")


def scar(n):
    n.findings.cornea_od = "clear, small scar"


def no_drusen(n):
    n.findings.macula_od = None


def worded(n):
    n.findings.assessment_text = "Visually significant cataract OS"


def drops(n):
    n.medications.append(scribe.MedDraft(name="prednisolone acetate", eye="OD", sig="four times a day"))


def coded(n):
    n.billing.icd10_codes.append(scribe.Diagnosis(code="H04.123", description="Dry eye syndrome of bilateral lacrimal glands", eye="OU"))


HOLDS = {left: lambda n: [m.eye for m in n.medications] == ["OS"], no_oct: lambda n: not n.orders, six_weeks: lambda n: "6 weeks" in n.follow_up and "4 months" not in n.findings.plan_text,
         scar: lambda n: n.findings.cornea_od == "clear, small scar" and n.findings.cornea_os == "clear", no_drusen: lambda n: not n.findings.macula_od,
         worded: lambda n: n.findings.assessment_text == "Visually significant cataract OS", drops: lambda n: len(n.medications) == 2 and n.medications[1].name.startswith("pred"),
         coded: lambda n: "H04.123" in [d.code for d in n.billing.icd10_codes]}
ASKS = {left: "timolol", no_oct: "OCT", six_weeks: "6 weeks", scar: "scar", no_drusen: "macula", worded: "significant", drops: "prednisolone", coded: "H04.123"}


@pytest.mark.parametrize("edit", HOLDS, ids=lambda f: f.__name__)
@pytest.mark.parametrize("more", [MORE, "Also trace cell right eye.", "Continue latanoprost both eyes at bedtime.", "Iris OU normal. Pupils round and reactive."])
def test_a_correction_comes_back_by_itself_when_the_new_words_are_about_something_else(edit, more):
    n, put, asked = again(edit, more)
    assert HOLDS[edit](n) and put and not asked, (n, put, asked)


@pytest.mark.parametrize("edit, more", [(left, "Timolol both eyes twice daily."), (left, "Sorry, right eye."), (left, "Timolol right eye twice daily."), (left, "Both eyes."), (left, "Stop the drops."),
                                        (no_oct, "OCT macula both eyes please."), (no_oct, "Get the scan today."), (six_weeks, "Return in 3 months."), (six_weeks, "Actually make it 4 months."),
                                        (scar, "Cornea edema right eye."), (scar, "Sorry, wrong eye."), (no_drusen, "Macula right eye soft drusen."), (worded, "Sorry, wrong eye."),
                                        (drops, "No steroid drops for her."), (drops, "Prednisolone acetate left eye four times a day."), (coded, "Sorry, wrong eye.")])
def test_what_was_said_since_and_may_mean_it_is_asked_with_both_values(edit, more):
    n, _, asked = again(edit, more)
    assert any(ASKS[edit] in p["message"] for p in asked) or HOLDS[edit](n) and more.startswith("Cornea"), (n, asked)
    for p in asked:
        assert p["kept"] and p["message"].startswith("You had ") and p["say"] in p["message"]


def test_nothing_corrected_changes_nothing():
    n, put, asked = again(lambda n: None)
    assert (put, asked) == ([], []) and n.model_dump() == draft(f"{BASE}\n{MORE}").model_dump()


def test_a_pressed_row_that_was_corrected_is_not_put_back_as_it_was_pressed():
    """Session f2 of the audit of 2026-12-27: timolol pressed for both eyes, corrected to the left one; the note was made again and signed with both."""
    base, told = "Cornea OU clear. Assessment: glaucoma OU. Plan: observe.", ("Start timolol twice daily in both eyes.", "Return in 4 months.")
    assert all(T.rows(s) for s in told)

    def edit(n):
        left(n)
        n.follow_up = "Return in 6 weeks"
    n, put, asked = again(edit, base=base, told=told)
    assert [(m.name, m.eye) for m in n.medications] == [("timolol", "OS")] and n.follow_up == "Return in 6 weeks" and not asked, (n, asked)


def test_a_line_whose_dictated_words_are_gone_is_asked_about():
    n, _, asked = again(left, whole=BASE.replace("Start timolol OU twice daily. ", ""))
    assert not n.medications and [p["old"] for p in asked] == [None] and "not in the new note" in asked[0]["message"]


def test_a_question_nobody_answered_is_asked_again_by_the_next_note():
    n, _, asked = again(left, "Timolol both eyes twice daily.")
    q = asked[0]
    more = scribe.structure(BASE + "\nTimolol both eyes twice daily.\n" + MORE, {})
    mine = pd.DraftContent(**{k: v for k, v in n.model_dump().items() if k in pd.DraftContent.model_fields})
    n2, _, asked2 = kept.merge(n, mine, more, fresh=MORE, open_choices=[q])
    assert [(p["new"], p["old"]) for p in asked2] == [(q["new"], q["old"])]


# ---------- random orders of dictating, correcting, making it again and answering, against a second account of what the physician decided ----------
FRESH = [MORE, "Trace cell right eye.", "Continue latanoprost both eyes at bedtime.", "Iris OU normal.", "Timolol both eyes twice daily.", "Timolol right eye.", "Sorry, right eye.", "Both eyes.", "OCT macula both eyes.", "Order visual field OU.",
         "Return in 3 months.", "Return in 4 months.", "Cornea edema right eye.", "Macula OD drusen.", "Actually make it 4 months.", "Start prednisolone acetate OD four times a day.", "Assessment: dry eye OU.", "Start timolol OU twice daily.",
         "Order OCT macula OU.", "Dry eye syndrome both eyes.", "No drops for her.", "Pressure is fine.", "See him back as planned."]


def holds(n, k, want):
    if k == "timolol":
        return [m.eye for m in n.medications if m.name == "timolol"] == ([want] if want else [])
    if k == "oct":
        return bool([o for o in n.orders if "OCT" in o.title]) == want
    if k == "back":
        return (n.follow_up or None) == want
    return (getattr(n.findings, k) or None) == want


def about(p, k):
    """Is this question about that thing?"""
    if k in ("timolol", "oct"):
        return p.get("list") == {"timolol": "medications", "oct": "orders"}[k] and {"timolol": "timolol", "oct": "OCT"}[k] in p["message"]
    return p.get("field") == {"back": "follow_up"}.get(k, k)


@pytest.mark.parametrize("seed", range(int(os.environ.get("SEED", 0)), int(os.environ.get("SEED", 0)) + int(os.environ.get("KEPT_N", 60))))
def test_no_order_of_steps_brings_an_old_value_back_without_a_question(seed):
    r = random.Random(seed)
    words, told = BASE, []
    ai, choices, decided, log = draft(words), [], {}, []
    mine = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields})
    for _ in range(r.randint(2, 6)):
        # corrections of the copy
        for _ in range(r.randint(0, 3)):
            k = r.choice(["timolol", "oct", "back", "cornea_od", "macula_od"])
            if k == "timolol":
                want = r.choice(["OS", "OD", None])
                mine.medications = [m for m in mine.medications if m.name != "timolol"] + ([scribe.MedDraft(name="timolol", eye=want, sig="twice daily")] if want else [])
            elif k == "oct":
                want = r.random() < .3
                mine.orders = [o for o in mine.orders if "OCT" not in o.title] + ([scribe.Order(kind="imaging", title="OCT macula", eye="OU")] if want else [])
            elif k == "back":
                want = r.choice(["Return in 6 weeks", "Return in 1 year", None])
                mine.follow_up = want
            else:
                want = r.choice(["scar", None])
                setattr(mine.findings, k, want)
            decided[k] = want
            choices = [p for p in choices if not about(p, k)]      # decided by hand, the question is over
            log.append((k, want))
        fresh = " ".join(r.sample(FRESH, r.randint(0, 2)))
        log.append(fresh)
        now = draft(words := f"{words}\n{fresh}", told)
        note, put, asked = kept.merge(ai, mine, now, fresh=fresh, told=told, open_choices=choices)
        assert note.findings.iris_od == now.findings.iris_od and note.findings.assessment_text == now.findings.assessment_text      # what is new stands in the note
        assert ["field" in o.title for o in note.orders].count(True) == ["field" in o.title for o in now.orders].count(True)
        for k, want in list(decided.items()):
            if holds(note, k, want):
                continue
            assert any(about(p, k) for p in asked), (seed, k, want, log, note.medications, note.orders, note.follow_up, [p["message"] for p in asked])
            if r.random() < .5:                                                                # "Keep" the new note's value
                asked = [p for p in asked if not about(p, k)]
                del decided[k]
        ai, choices = now, asked
        mine = pd.DraftContent(**{k: v for k, v in note.model_dump().items() if k in pd.DraftContent.model_fields})


@pytest.mark.parametrize("more", ["Timolol both eyes twice daily.", "Latanoprost at bedtime left eye.", "Lens 2+ NS right eye.", "Pressure 18 right, 17 left."])
def test_another_eye_or_drug_said_since_asks_nothing_about_the_rest(more):
    """An eye named later leaves "Order visual field both eyes" without its eye in the new draft, and "twice daily" is no return visit: neither makes a question."""
    base = "Cornea clear both eyes. Assessment: glaucoma both eyes, mild. Plan: observe. Order OCT optic nerve both eyes. Order visual field both eyes. Return in 4 months."
    ai = draft(base)
    mine = pd.DraftContent(**{k: v for k, v in ai.model_copy(deep=True).model_dump().items() if k in pd.DraftContent.model_fields})
    mine.orders, mine.follow_up = [o for o in mine.orders if "field" not in o.title], "Return in 6 months"
    mine.findings.plan_text = "observe. Order OCT optic nerve both eyes. Return in 6 months."
    note, _, asked = kept.merge(ai, mine, draft(f"{base} {more}"), fresh=more)
    assert (["field" in o.title for o in note.orders], note.follow_up, asked) == ([False], "Return in 6 months", [])


# ---------- the route ----------

def make(c, h, eid, words, revision=None, who="provider"):
    return c.post(f"/encounters/{eid}/process", headers=h[who], json={"transcript": words, **({"working_revision": revision} if revision else {})})


def test_the_new_note_is_stored_with_the_corrections_as_its_first_copy(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    r = save(c, h, eid, body, edit={"cornea_od": "clear, small scar"})
    assert r.status_code == 200, r.text
    r = make(c, h, eid, f"{BASE}\n{MORE}", 1)
    assert r.status_code == 200, r.text
    d, k = r.json(), r.json()["kept"]
    assert d["findings"]["cornea_od"] == "clear" and k["put"] == ["cornea right eye: clear, small scar"]      # the draft as it was made, and beside it the physician's copy
    w = k["working"]
    assert (w["revision"], w["source_draft_version"]) == (2, d["draft_version"]) and w["content"]["findings"]["cornea_od"] == "clear, small scar"
    assert {**w["content"]["findings"], "cornea_od": "clear"} == {**w["content"]["findings"], **d["findings"]}, (w, d)
    assert c.get(url(eid), headers=h["provider"]).json()["working"] == w
    assert "kept" not in owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s ORDER BY version DESC LIMIT 1", eid)[0]["content"]


def test_a_question_about_a_correction_holds_the_signature(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    x = content(body)
    x["medications"][0]["eye"] = "OS"
    assert c.put(url(eid), headers=h["provider"], json={"source_draft_version": body["draft_version"], "expected_revision": 0, "request_id": "7b1c4a52-0f0e-4a56-9a9b-0d1f4f0f0001", "content": x, "review_decisions": []}).status_code == 200
    r = make(c, h, eid, f"{BASE}\nTimolol both eyes twice daily.", 1).json()
    w = r["kept"]["working"]
    q = [i for i in r["kept"]["review"]["open_items"] if i["message"].startswith("You had changed this")]
    assert len(q) == 1 and w["content"]["medications"][0]["eye"] == "OU"
    acks = [{"item_id": i["item_id"], "fingerprint": i["fingerprint"]} for i in r["kept"]["review"]["open_items"] if i is not q[0]]
    s = sign(c, h, eid, {"draft_version": r["draft_version"], "working_revision": w["revision"], "acknowledgements": acks, **{k: w["content"][k] for k in ("findings", "billing", "orders", "medications", "follow_up")}})
    assert s.status_code == 422 and "You had changed this" in s.text, s.text


def test_only_the_note_on_the_screen_is_replaced(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    save(c, h, eid, body, edit={"cornea_od": "clear, small scar"})
    save(c, h, eid, body, expected=1, edit={"cornea_od": "scar"})
    r = make(c, h, eid, f"{BASE}\n{MORE}", 1)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict" and r.json()["detail"]["working"]["revision"] == 2
    assert len(owner_rows(env, "SELECT 1 AS x FROM notes WHERE encounter_id = %s", eid)) == 1


def test_adding_words_does_not_end_the_question(env, h):
    """It ends when it is answered or when the note holds the physician's value, never because something else was added."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    x = content(body)
    x["medications"][0]["eye"] = "OS"
    assert c.put(url(eid), headers=h["provider"], json={"source_draft_version": body["draft_version"], "expected_revision": 0, "request_id": "7b1c4a52-0f0e-4a56-9a9b-0d1f4f0f0002", "content": x, "review_decisions": []}).status_code == 200
    said = f"{BASE}\nTimolol both eyes twice daily."
    first = make(c, h, eid, said, 1).json()
    mine = lambda b: [i for i in b["review"]["open_items"] if i["message"].startswith("You had changed this")]      # noqa: E731
    was = mine(first["kept"])
    for k, more in enumerate(("Lids normal both eyes.", "Pupils round and reactive both eyes.")):
        said += "\n" + more
        now = c.get(url(eid), headers=h["provider"]).json()["working"]
        r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": said, "draft_version": now["source_draft_version"], "working_revision": now["revision"]})
        assert r.status_code == 200, r.text
        assert [(i["item_id"], i["message"]) for i in mine(r.json())] == [(i["item_id"], i["message"]) for i in was], k
