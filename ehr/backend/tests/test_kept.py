"""The note is made again (additions.keep): what the physician corrected stays as it stands, and only words that are plainly new are read. An old value never comes back in silence.
First the comparison alone, with drafts that say old things in other words, then POST /encounters/{id}/process on a real PostgreSQL. Synthetic patients only."""
import os
import random
from uuid import uuid4

import pytest

from app import additions as A
from app import physician_drafts as pd
from app import scribe
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_drafts import HEDGED, content, save, url

BASE = ("Cornea OU clear. Lens OS 2+ NS. Macula OD drusen. Start timolol OU twice daily. Assessment: cataract OS. "
        "Plan: observe. Order OCT macula OU. Return in 4 months.")
MORE = "Vitreous clear both eyes."
LISTS = {"medications": lambda c: c["medications"], "orders": lambda c: c["orders"], "icd10_codes": lambda c: c["billing"]["icd10_codes"], "procedures": lambda c: c["billing"]["procedures"]}


# ---------- which words are read ----------

@pytest.mark.parametrize("now, want", [
    (BASE, ("", [])),
    (BASE.replace(". ", ".\n"), ("", [])),                                                          # other line breaks
    (f"{BASE}\n{MORE}", (MORE, [])),
    (f"{BASE}\nOrder visual field OU\nLens OD clear", ("Order visual field OU\nLens OD clear", [])),    # lines without full stops stay lines
    (f"{BASE} Cornea OU clear.", ("", [("", "Cornea OU clear.")])),                                  # said twice: it may have been corrected since
    (f"{BASE} {BASE}", ("", [("", BASE)])),
    (BASE[:-1] + " unless worse.", ("", [("Return in 4 months.", "Return in 4 months unless worse.")])),        # the last sentence goes on
    (BASE.replace("clear.", "clear"), ("", [("Cornea OU clear. Lens OS 2+ NS.", "Cornea OU clear Lens OS 2+ NS.")])),
    (BASE.replace("OU twice", "OS twice"), ("", [("Start timolol OU twice daily.", "Start timolol OS twice daily.")])),
    (BASE.replace("Order OCT", "Order an OCT"), ("", [("Order OCT macula OU.", "Order an OCT macula OU.")])),
    (BASE.replace(" Macula OD drusen.", ""), ("", [("Macula OD drusen.", "")])),
    (BASE.replace("cataract OS", "glaucoma OS"), ("", [("cataract OS.", "glaucoma OS.")])),                       # nothing in common, and still the same place
    (BASE.replace("4 months.", "5 months. Pupils round OU."), ("", [("Return in 4 months.", "Return in 5 months. Pupils round OU.")])),        # where the one ends nobody can tell
    (BASE.replace("Start timolol OU twice daily.", "Drops needed. Begin Timoptic OU at bedtime."), ("", [("Start timolol OU twice daily.", "Drops needed. Begin Timoptic OU at bedtime.")])),
    (BASE.replace("cataract OS.", "cataract vs. glaucoma OS."), ("", [("cataract OS.", "cataract vs. glaucoma OS.")])),
    (BASE.replace("Plan: observe.", "Plan: Take vitamins. observe."), ("", [("", "Take vitamins.")])),
    (BASE.replace("cataract", "? cataract"), ("", [("cataract OS.", "? cataract OS.")])), ("? " + BASE, ("", [("Cornea OU clear.", "? Cornea OU clear.")])),
    (BASE.replace("OU twice", "OS twice") + f" {MORE} Start latanoprost OD at bedtime.", (f"{MORE} Start latanoprost OD at bedtime.", [("Start timolol OU twice daily.", "Start timolol OS twice daily.")])),
    (BASE.replace(" Macula OD drusen.", "") + " Macula OD drusen.", ("", [("Macula OD drusen.", ""), ("", "Macula OD drusen.")])),       # moved
    (BASE.replace("OU clear.", "OU clear, tears.") + " Start timolol OU twice daily.", ("", [("Cornea OU clear.", "Cornea OU clear, tears."), ("", "Start timolol OU twice daily.")])),      # said again
    (f"{MORE} {BASE}", ("", [("", MORE)])),
])
def test_only_what_was_said_after_the_end_is_read(now, want):
    assert A.changed_words(now, BASE) == want


EYES = "Right eye. Macula drusen. Cornea clear. Left eye. Macula flat. Cornea scar. Assessment: cataract OS. Plan: Return in 4 months."


@pytest.mark.parametrize("now", [
    EYES.replace("Macula drusen", "x").replace("Macula flat", "Macula drusen").replace("x", "Macula flat"),
    EYES.replace("Right eye", "x").replace("Left eye", "Right eye").replace("x", "Left eye"),
    EYES.replace("Left eye. ", "Left eye. Macula drusen. "), EYES.replace("Left eye. Macula flat", "Left eye"), EYES.replace("clear. Left eye.", "clear. Lens clear. Left eye."),
])
def test_what_stands_under_an_eye_is_never_read_alone(now):
    added, changed = A.changed_words(now, EYES)
    assert not added and changed


def test_no_edit_of_an_old_sentence_is_ever_read():
    """Any edit of any dictation: what is read stands word for word behind all of the old text, and everything that differs stands in one of the two answers."""
    rnd, parts = random.Random(5), [*(x + "." for x in BASE.rstrip(".").split(". ")), MORE, "Right eye.", "Left eye:", "Lens clear b.i.d. vs. scar", "? POAG", "-2.00 OD.", "Refer to Dr. Kim."]
    for _ in range(4000):
        was = [rnd.choice(parts) for _ in range(rnd.randrange(1, 9))]
        now, tail = list(was), [rnd.choice(parts) for _ in range(rnd.randrange(0, 3))]
        for _ in range(rnd.randrange(0, 4)):
            k, i = rnd.randrange(5), rnd.randrange(len(now) + 1)
            if k == 0: now.insert(i, rnd.choice(parts))                                      # noqa: E701
            elif now and i < len(now):
                now[i:i + 1] = [[], [now[i].replace(" ", ". ", 1)], ["Drops. " + now[i]], [now[i].replace("O", "0")]][k - 1]
        join = rnd.choice([" ", "\n"])
        a, b = join.join(was), join.join(now + tail)
        new, changed = A.changed_words(b, a)
        assert b.endswith(new) and (not new or not {k for k, *_ in A._pieces(new) if k[-1] != ":" and set(k.split()) - A._NO_LINK} & {k for k, *_ in A._pieces(a)}), (a, b, new)
        got = " ".join([new, *(y for _, y in changed)]).lower()
        old = " ".join(A._flat(a).lower().split())
        for k, *_ in A._pieces(b):
            assert k in old or k in " ".join(got.split()), (a, b, k)
        assert (not new and not changed) == ([k for k, *_ in A._pieces(a)] == [k for k, *_ in A._pieces(b)]), (a, b)


def test_a_sign_counts():
    was = "Refraction right eye 2.00 -0.50 x 90. " + BASE
    assert A.changed_words(was.replace("eye 2", "eye -2"), was)[1] == [("Refraction right eye 2.00 -0.50 x 90.", "Refraction right eye -2.00 -0.50 x 90.")]


# ---------- a model says the old dictation once more, in other words ----------

def bill(**k):
    return scribe.structure("", {}).billing.model_copy(update=k)


REPEATS = {
    "the drop under its brand name": {"medications": [scribe.MedDraft(name="Timoptic", eye="OU", sig="BID")]},
    "the drop, one line per eye": {"medications": [scribe.MedDraft(name="timolol 0.5%", eye=e, sig="1 drop twice daily") for e in ("OD", "OS")]},
    "the scan": {"orders": [scribe.Order(title="Macular OCT", kind="imaging", eye="OU")]},
    "another code": {"billing": bill(icd10_codes=[scribe.Diagnosis(code="H26.9", description="Unspecified cataract", eye="OS")])},
    "the visit": {"follow_up": "RTC 4 mo"},
    "the assessment": {"findings": scribe.Exam(assessment_text="Senile cataract left eye.")},
    "the plan": {"findings": scribe.Exam(plan_text="Begin Timoptic OU BID.")},
    "the finding": {"findings": scribe.Exam(macula_od="a few drusen")},
}


@pytest.mark.parametrize("what", REPEATS)
def test_what_was_taken_out_does_not_come_back_in_other_words(what):
    ai = scribe.structure(BASE, {})
    ai.review = scribe.review(ai, BASE, {})
    mine = pd.DraftContent(**{k: v for k, v in ai.model_dump().items() if k in pd.DraftContent.model_fields})
    mine.medications, mine.orders, mine.follow_up, mine.billing.icd10_codes = [], [], None, []
    mine.findings.macula_od = mine.findings.plan_text = None
    mine.findings.assessment_text = "Cataract, right eye"
    more = scribe.ScribeResult(**{"findings": scribe.Exam(), "billing": bill(), **REPEATS[what]})
    _, new, came = A.merge(ai, mine, more, earlier=BASE, added=MORE, whole=f"{BASE}\n{MORE}", baseline={}, before={})
    assert new.model_dump() == mine.model_dump()
    assert not came["fields"] and not came["lines"]


# ---------- the route ----------

def make(c, h, eid, words, revision=None):
    return c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": words, **({"working_revision": revision} if revision else {})})


def put(c, h, eid, version, revision, x, decisions=()):
    r = c.put(url(eid), headers=h["provider"], json={"source_draft_version": version, "expected_revision": revision, "request_id": str(uuid4()), "content": x, "review_decisions": list(decisions)})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_new_note_holds_the_corrections(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    x = content(body)
    x["findings"]["cornea_od"] = "clear, small scar"
    x["medications"][0]["eye"] = "OS"
    x["orders"], x["follow_up"] = [], "Return in 6 weeks"
    put(c, h, eid, body["draft_version"], 0, x)
    r = make(c, h, eid, f"{BASE}\n{MORE}", 1)
    assert r.status_code == 200, r.text
    d, k = r.json(), r.json()["kept"]
    w = k["working"]
    assert (w["revision"], w["source_draft_version"], d["draft_version"]) == (2, 2, 2) and d["transcript"] == f"{BASE}\n{MORE}"
    assert w["content"]["findings"] == {**x["findings"], "vitreous_od": "clear", "vitreous_os": "clear"}
    assert [w["content"][f] for f in ("medications", "orders", "follow_up")] == [x["medications"], [], "Return in 6 weeks"]
    assert c.get(url(eid), headers=h["provider"]).json()["working"] == w
    stored = owner_rows(env, "SELECT content, transcript FROM notes WHERE encounter_id = %s ORDER BY version DESC LIMIT 1", eid)[0]
    assert "kept" not in stored["content"] and stored["transcript"] == f"{BASE}\n{MORE}"


def test_nothing_new_said_changes_nothing(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    save(c, h, eid, body, edit={"cornea_od": "clear, small scar"})
    r = make(c, h, eid, BASE, 1).json()
    assert r["draft_version"] == 1 and r["kept"]["working"]["revision"] == 1
    assert len(owner_rows(env, "SELECT 1 AS x FROM notes WHERE encounter_id = %s", eid)) == 1


def test_a_note_nobody_touched_is_made_anew(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    put(c, h, eid, body["draft_version"], 0, content(body))
    r = make(c, h, eid, BASE.replace("drusen", "flat"), 1)
    assert r.status_code == 200 and "kept" not in r.json() and r.json()["findings"]["macula_od"] == "flat"


def test_an_answer_alone_is_kept_too(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=HEDGED)
    w = put(c, h, eid, body["draft_version"], 0, content(body))
    i = next(i for i in w["review"]["open_items"] if i["kind"] == "uncertain")
    put(c, h, eid, body["draft_version"], 1, content(body), [{"item_id": i["item_id"], "decision": "confirm", "fingerprint": i["fingerprint"]}])
    k = make(c, h, eid, f"{HEDGED}\n{MORE}", 2).json()["kept"]
    assert i["item_id"] not in [x["item_id"] for x in k["review"]["open_items"]]


def test_the_old_eye_said_again_is_a_question_and_holds_the_signature(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    x = content(body)
    x["medications"][0]["eye"] = "OS"
    put(c, h, eid, body["draft_version"], 0, x)
    r = make(c, h, eid, f"{BASE}\nTimolol both eyes twice daily.", 1).json()
    w = r["kept"]["working"]
    q = [i for i in r["kept"]["review"]["open_items"] if "imolol" in i["message"]]
    assert any("(OD/OS), filed as OS" in i["message"] for i in q) and [m["eye"] for m in w["content"]["medications"]] == ["OS"], r["kept"]["review"]["open_items"]
    acks = [{"item_id": i["item_id"], "fingerprint": i["fingerprint"]} for i in r["kept"]["review"]["open_items"] if i not in q]
    s = sign(c, h, eid, {"draft_version": r["draft_version"], "working_revision": w["revision"], "acknowledgements": acks, **{k: w["content"][k] for k in ("findings", "billing", "orders", "medications", "follow_up")}})
    assert s.status_code == 422 and "filed as OS" in s.text, s.text


@pytest.mark.parametrize("change, said", [
    ((" Macula OD drusen.", ""), "“Macula OD drusen.” was taken out"),
    (("Start timolol OU twice daily.", "Start latanoprost OU at bedtime."), "“Start timolol OU twice daily.” now reads “Start latanoprost OU at bedtime.”"),
    (("Order OCT", "Order an OCT"), "“Order OCT macula OU.” now reads “Order an OCT macula OU.”"),                 # the order had been taken out
    (("cataract OS", "cataract OD"), "“cataract OS.” now reads “cataract OD.”")])
def test_a_change_inside_the_dictated_text_is_one_question_and_changes_nothing(env, h, change, said):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    x = content(body)
    x["findings"]["cornea_od"], x["orders"] = "clear, small scar", []
    x = put(c, h, eid, body["draft_version"], 0, x)["working"]["content"]
    now = BASE.replace(*change)
    r = make(c, h, eid, now, 1).json()
    open_ = [i["message"] for i in r["kept"]["review"]["open_items"]]
    assert r["kept"]["working"]["content"] == x and r["transcript"] == now
    assert sum(said in m for m in open_) == 1 and sum("the dictated text was changed, the note was not" in m for m in open_) == 1, open_
    r = make(c, h, eid, f"{now}\n{MORE}", 2).json()["kept"]                                             # nobody answered: it stays open, and what is new is filed
    assert sum(said in i["message"] for i in r["review"]["open_items"]) == 1 and r["working"]["content"]["findings"]["vitreous_od"] == "clear"


@pytest.mark.parametrize("now", [
    BASE.replace("Start timolol OU twice daily.", "Drops needed. Begin Timoptic OU at bedtime."), BASE.replace("cataract OS.", "cataract vs. macular hole OS."),
    BASE.replace("Lens OS", "Injected Eylea OD today. Lens OS"), f"{BASE} Macula OD drusen.", f"{BASE} {BASE}", BASE.replace("Lens OS", "Vitreous hemorrhage, left eye. I mixed up the eyes. Lens OS")])
def test_what_is_not_said_at_the_end_is_asked_in_full(env, h, now):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    x = content(body)
    x["findings"]["macula_od"], x["medications"][0]["eye"] = None, "OS"
    x = put(c, h, eid, body["draft_version"], 0, x)["working"]["content"]
    r = make(c, h, eid, now, 1).json()["kept"]
    assert r["working"]["content"] == x and sum("the dictated text was changed, the note was not" in i["message"] for i in r["review"]["open_items"]) == 1
    [(_, put_in)] = A.changed_words(now, BASE)[1]
    assert any(put_in in i["message"] for i in r["review"]["open_items"]), r["review"]["open_items"]


@pytest.mark.parametrize("change, field", [((" Macula OD drusen.", " Macula OD drusen. Anterior chamber OS 2+ cell."), "anterior_chamber_os"), (("Macula OD drusen", "Macula OS drusen"), "macula_os")])
def test_the_rest_is_not_normal_where_the_changed_text_says_something(env, h, change, field):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    save(c, h, eid, body, edit={"cornea_od": "clear, small scar"})
    k = make(c, h, eid, f"{BASE.replace(*change)} The rest of the exam is normal.", 1).json()["kept"]
    f, q = k["working"]["content"]["findings"], " ".join(i["message"] for i in k["review"]["open_items"])
    assert f[field] is None and f["iris_od"] == "normal" and change[1].split(". ")[-1].strip(" .") in q, (f, q)


def test_the_corrected_eye_of_a_drug_is_asked_about_once(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text="Cornea OU clear. Start timolol OD twice daily.")
    put(c, h, eid, body["draft_version"], 0, content(body))
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": "Cornea OU clear. Start timolol OD twice daily.\nSorry, the left eye.", "draft_version": body["draft_version"], "working_revision": 1}).json()
    items = [i for i in r["review"]["open_items"] if "Sorry, the left eye." in i["message"]]
    assert len(items) == 1 and items[0]["message"].startswith("timolol"), r["review"]["open_items"]


def test_words_taken_out_again_are_not_offered(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    put(c, h, eid, body["draft_version"], 0, content(body))
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": f"{BASE}\nReturn in 6 weeks.", "draft_version": body["draft_version"], "working_revision": 1}).json()
    assert r["draft"]["added"]["choices"], r["draft"]["added"]
    put(c, h, eid, r["draft"]["draft_version"], 2, {**r["working"]["content"], "findings": {**r["working"]["content"]["findings"], "cornea_od": "scar"}})
    d = make(c, h, eid, f"{BASE} Return.", 3).json()
    assert not d["added"]["choices"] and any("Return in 6 weeks" in i["message"] for i in d["kept"]["review"]["open_items"]), d["added"]


def test_a_correction_made_in_another_window_meanwhile_is_never_left_behind(env, h, monkeypatch):
    """The note was untouched when it was asked for; while it is being made, another window corrects it."""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    put(c, h, eid, body["draft_version"], 0, content(body))
    from app import main
    real = main.run_scribe

    def slow(*a):
        monkeypatch.setattr(main, "run_scribe", real)
        save(c, h, eid, body, expected=1, edit={"cornea_od": "scar"})
        return real(*a)
    monkeypatch.setattr(main, "run_scribe", slow)
    r = make(c, h, eid, f"{BASE}\n{MORE}", 1)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict"
    assert len(owner_rows(env, "SELECT 1 AS x FROM notes WHERE encounter_id = %s", eid)) == 1


def test_only_the_note_on_the_screen_is_replaced(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    save(c, h, eid, body, edit={"cornea_od": "clear, small scar"})
    save(c, h, eid, body, expected=1, edit={"cornea_od": "scar"})
    r = make(c, h, eid, f"{BASE}\n{MORE}", 1)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "revision_conflict" and r.json()["detail"]["working"]["revision"] == 2
    assert len(owner_rows(env, "SELECT 1 AS x FROM notes WHERE encounter_id = %s", eid)) == 1


# ---------- any order of steps ----------

SAY = ["Vitreous clear both eyes.", "Timolol both eyes twice daily.", "Timolol right eye twice daily.", "Order OCT macula both eyes.", "Return in 4 months.", "Trace cell right eye.", "Lens 2+ NS left eye.", "Sorry, right eye.",
       "Start latanoprost both eyes at bedtime.", "No other complaints.", "Macula drusen right eye.", "Order visual field both eyes.", "Stop timolol.", "She should call if there is pain.", "Cornea clear both eyes."]


def change(rnd, x):
    """What a physician may do to the note by hand or by a press."""
    k = rnd.randrange(8)
    if k == 0 and x["medications"]:
        rnd.choice(x["medications"])["eye"] = rnd.choice(["OD", "OS", "OU"])
    elif k == 1 and x["medications"]:
        x["medications"].pop(rnd.randrange(len(x["medications"])))
    elif k == 2 and x["orders"]:
        x["orders"].pop(rnd.randrange(len(x["orders"])))
    elif k == 3:
        x["follow_up"] = rnd.choice(["Return in 6 weeks", "Return in 6 months", None])
    elif k == 4:
        x["findings"][rnd.choice(["macula_od", "cornea_os", "lens_os", "cornea_od"])] = rnd.choice(["scar", "3+ NS", None])
    elif k == 5:
        x["findings"][rnd.choice(["assessment_text", "plan_text"])] = rnd.choice(["Written by hand", None])
    elif k == 6 and x["billing"]["icd10_codes"]:
        x["billing"]["icd10_codes"].pop()
    elif k == 7:
        x["medications"].append({**scribe.MedDraft(name="prednisolone acetate", eye="OD", sig="four times a day").model_dump()})


@pytest.mark.parametrize("seed", range(int(os.environ.get("SEED", 0)), int(os.environ.get("SEED", 0)) + int(os.environ.get("KEPT_N", 25))))
def test_no_order_of_steps_changes_what_the_physician_wrote(env, h, seed):
    """Correct, dictate, change the dictated text, make the note again, in any order. After every new note: each value of the note before stands there still, and what is new in it was said
    since. A drop or test that was taken out is back only if its name was said since."""
    rnd, c = random.Random(seed), env["client"]
    eid, _, _, body = new_visit(c, h, text=BASE)
    text, version, revision, x = BASE, body["draft_version"], 0, content(body)
    touched = False
    for _ in range(rnd.randrange(3, 7)):
        for _ in range(rnd.randrange(0 if touched else 1, 3)):
            change(rnd, x)
        touched = True
        saved = put(c, h, eid, version, revision, x)
        x, revision = saved["working"]["content"], saved["working"]["revision"]
        since = []
        if rnd.random() < .8:
            since = rnd.sample(SAY, rnd.randrange(1, 3))
            text += "\n" + "\n".join(since)
        if rnd.random() < .25:
            text = text.replace(rnd.choice(["Macula OD drusen. ", "OU twice", "Order OCT macula OU. "]), rnd.choice(["", "Order an OCT macula OU. ", "OS twice"]))
        if rnd.random() < .25:
            a, b = text.split(". ", 1)
            text = f"{b}\n{a}."                                      # the first sentence moves to the end
        r = make(c, h, eid, text, revision)
        assert r.status_code == 200, r.text
        if "kept" not in r.json():                                   # the steps undid each other: nobody's words stand there
            ai = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s ORDER BY version DESC LIMIT 1 OFFSET 1", eid)[0]["content"]
            assert all(ai["findings"][k] == x["findings"][k] for k in x["findings"]) and ai["medications"] == x["medications"] and ai["orders"] == x["orders"]
            text, version, x, touched = r.json().get("transcript", text), r.json()["draft_version"], content(r.json()), False
            continue
        w = r.json()["kept"]["working"]
        now, said = w["content"], A.changed_words(text, owner_rows(env, "SELECT transcript FROM notes WHERE encounter_id = %s AND version = %s", eid, version)[0]["transcript"])[0].lower()
        for k, v in x["findings"].items():
            assert now["findings"][k] == v or not v and said or k in A.TEXTS and v and now["findings"][k].startswith(v.rstrip(".;")), (k, v, now["findings"][k], said)
        for n, of in LISTS.items():
            assert [y for y in of(x) if y not in of(now)] == [], (n, of(x), of(now))
            for y in of(now):
                if y not in of(x):
                    assert said and (n not in ("medications", "orders") or set((y.get("name") or y["title"]).lower().split()) & set(said.replace(".", "").split())), (n, y, said)
        assert now["follow_up"] == x["follow_up"] or not x["follow_up"] and "return" in said, (x["follow_up"], now["follow_up"], said)
        version, revision, x = w["source_draft_version"], w["revision"], now
