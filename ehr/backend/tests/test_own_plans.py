"""A doctor's own plans (app/own_plans.py, migration 060): what is kept, what is never kept, and what happens at the next patient. Synthetic patients only."""
import datetime as dt
import json
import pathlib
import uuid

import pytest

from app import main, own_plans as op, scribe, told  # noqa: F401   (main first: it imports the rest in the right order)
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_drafts import save, url
from tests.test_told import asked

E = {"first_name": "Ruth", "last_name": "Okafor-Field\nMarsh", "dob": dt.date(1950, 3, 4)}      # a former name too
O, M = scribe.Order, scribe.MedDraft
VISITS = json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text(encoding="utf-8"))
NOTE = ("draft_version", "findings", "billing", "orders", "medications", "follow_up")


def keep(plan="", meds=(), orders=(), back=None):
    return op.keep(op.Note(medications=list(meds), orders=list(orders), follow_up=back, plan_text=plan), E)


def labels(k):
    return [r["label"] for r in k["rows"]]


def test_a_dry_eye_plan_is_kept_without_its_eye():
    k = keep("Restasis twice a day both eyes, warm compresses twice a day. Return in 3 months.", [M(name="Restasis", eye="OU", sig="twice a day in both eyes")], [O(kind="test", title="Schirmer test", eye="OU")], "3 months")
    assert labels(k) == ["Prescribe Restasis: twice a day", "Order: Schirmer test", "Return visit: 3 months", "Warm compresses twice a day"]
    assert [r.get("eyed", False) for r in k["rows"]] == [True, True, False, False] and not k["left"] and all(r["tick"] for r in k["rows"])
    assert "OU" not in json.dumps(k["rows"])


@pytest.mark.parametrize("plan, why", [
    ("Ruth will use warm compresses.", "name"), ("Compresses as discussed with Mrs. Marsh.", "Marsh"), ("Ask Field about compresses.", "name"), ("Her daughter helps with the compresses.", "one person"),
    ("Warm compresses until March.", "day"), ("Warm compresses to the left lid.", "eye"), ("Call 555-201-3344 with questions.", "number"), ("Compresses, she is 74 years old.", "one person"),
    ("Pressure goal under 18.", "number"), ("No asthma.", "this patient"), ("Avastin injected without complication.", "treatments"), ("Discussed cataract surgery.", "treatments"),
    ("Cultures taken.", "this patient"), ("Continue timolol.", "drug"), ("Refer to retina.", "told about it"), ("Get a chest x-ray.", "told about it"), ("Refer to Dr. Smith.", "told about it"),
])
def test_what_belongs_to_one_patient_is_left_out_and_named(plan, why):
    k = keep(plan)
    assert not k["rows"] and len(k["left"]) == 1 and why in k["left"][0]["why"], k


def test_no_treatment_refill_or_line_without_directions_is_kept():
    k = keep(meds=[M(name="timolol", eye="OU", sig="twice a day", refill=True), M(name="AREDS", eye="NA", sig="continue"), M(name="atropine", eye="OD", sig="")],
             orders=[O(kind="procedure", title="Cataract surgery", eye="OD"), O(kind="referral", title="Vitrectomy at the retina clinic", eye="OD"), O(kind="referral", title="Eylea injection", eye="OS")])
    assert not k["rows"] and len(k["left"]) == 6


def test_none_of_the_38_visits_puts_a_treatment_an_eye_or_a_day_into_a_plan():
    kept = 0
    for x in VISITS:
        k = op.keep(op.Note(medications=[M(name=n, eye=e, sig=s) for n, e, s in x["meds"]], orders=[O(kind=a, title=t, eye=e) for a, t, e in x["orders"]], follow_up=x["fu"], plan_text=x["p"]), E)
        kept += len(k["rows"])
        for r in k["rows"]:
            row = op.Row(**{a: b for a, b in r.items() if a not in ("label", "tick", "new")})
            assert not op.why_not(row, E) and told.own_row(op.token(row.line("OD"))) == row.line("OD")      # the entry says exactly the row
            assert not told._CARED.search(r["label"]) and not any(w in r["label"].lower() for w in ("right eye", "left", "today", "eylea", "avastin")), r
    assert kept >= 70


@pytest.mark.parametrize("said, name", [("my usual dry eye plan", "dry eye"), ("Dry eye", "Dry eye"), ("the post-op cataract drops", "post-op cataract drops"), ("my plan", ""), ("  my own  POAG  protocol. ", "POAG")])
def test_the_name(said, name):
    assert op.cleaned(said) == name


# ---------- at the next patient ----------
DRY = [op.Row(list="medications", name="Restasis", sig="twice a day", eyed=True), op.Row(list="medications", name="Pred Forte", sig="four times a day", eyed=True), op.Row(list="orders", kind="test", title="Schirmer test", eyed=True),
       op.Row(list="follow_up", text="3 months"), op.Row(list="plan", text="Warm compresses twice a day.")]


def beside(said="", lists=None, rows=DRY, eye="OU", **note):
    chart = {"allergies": [], "problems": [], "medications": [], **(lists or {})}
    return op.beside(rows, "dry eye", eye, op.Note(**note), said, chart, note.get("plan_text") or "", dt.date(1950, 3, 4), dt.date(2026, 12, 27))


def test_with_nothing_against_it_every_row_is_ticked():
    c = beside("Cornea clear both eyes. Assessment: dry eye both eyes.")
    assert [r["label"] for r in c["rows"]] == ["Prescribe Restasis, both eyes: twice a day", "Prescribe Pred Forte, both eyes: four times a day", "Order: Schirmer test, both eyes", "Return visit: 3 months", "Warm compresses twice a day"]
    assert all(r["tick"] for r in c["rows"]) and not c["out"] and c["eyed"]


@pytest.mark.parametrize("said, unticked", [
    ("Restasis burned.", ["Restasis"]), ("She wants no drops.", ["Restasis", "Pred Forte"]), ("She is a steroid responder.", ["Restasis", "Pred Forte"]), ("Schirmer done last week.", ["Schirmer"]), ("No tests today.", ["Schirmer"]),
    ("See me in 6 weeks.", ["Return visit"]), ("Return tomorrow.", ["Return visit"]), ("Warm compresses did not help.", ["Warm compresses"]), ("Cyclosporine did nothing for her.", ["Restasis"]),
    ("She cannot have prednisolone.", ["Pred Forte"]), ("No missed drops. Medications reviewed.", []),
])
def test_what_was_said_today_wins_and_is_shown(said, unticked):
    c = beside("Assessment: dry eye. " + said)
    off = [r for r in c["rows"] if not r["tick"]]
    assert len(off) == len(unticked) and all(any(u in r["label"] for r in off) for u in unticked), [(r["label"], r["said"]) for r in off]
    assert all(r["said"] for r in off) and not any(r["said"] for r in c["rows"] if r["tick"])


def test_what_the_patient_takes_what_a_label_rules_out_and_what_the_note_holds_is_not_offered():
    c = beside(lists={"medications": [{"med_id": "1", "name": "cyclosporine 0.05%", "eye": "OU", "sig": "bid", "status": "active"}], "allergies": [{"allergy_id": "2", "substance": "prednisolone", "reaction": "swelling", "severity": None}]},
               orders=[{"kind": "test", "title": "Schirmer test", "eye": "OU"}], follow_up="6 weeks", plan_text="Warm compresses twice a day.")
    assert not c["rows"]
    why = [o["why"] for o in c["out"]]
    assert "medication list already: cyclosporine" in why[0] and "allergy" in why[1].lower() and why[2] == "In this note already." and "6 weeks" in why[3] and why[4] == "In this note already."


def test_an_allergy_said_today_counts_too():
    assert "Pred Forte" in beside("Allergic to prednisolone.")["out"][0]["label"]


# ---------- the reviewers' sentences ----------
SAID = json.loads((pathlib.Path(__file__).parent / "own_plans_sentences.json").read_text(encoding="utf-8"))
ROWS = {p: [op.Row(**r) for r in rows] for p, rows in SAID["plans"].items()}


def test_lines_about_one_patient_are_never_kept_without_a_look():
    who = {"first_name": "Margaret", "last_name": "Delacroix", "dob": dt.date(1948, 6, 9)}
    got = {r["label"] for t in SAID["personal"] for r in op.keep(op.Note(plan_text=t), who)["rows"] if r["tick"]}
    assert got <= set(SAID["personal_fine"]), got - set(SAID["personal_fine"])


def test_ordinary_advice_is_kept():
    lost = [t for t in SAID["advice"] if not any(r["tick"] for r in keep(t)["rows"])]
    assert not lost


def test_what_was_said_against_a_line_unticks_it():
    missed = []
    for plan, said, bad in SAID["against"]:
        c = beside("Assessment: as above. " + said, rows=ROWS[plan], eye="OD")
        missed += [[plan, said, r["label"], said in c["also"]] for r in c["rows"] if r["tick"] and any(b in r["label"] for b in bad)]
    known = [x[:3] for x in SAID["missed"]]
    assert not [m for m in missed if m[:3] not in known]
    assert not [m for m in missed if not m[3] and m not in SAID["missed"]]      # nor does a sentence that stood beside the card leave it


THIRD = {p: [op.Row(**r) for r in rows] for p, rows in SAID["third_plans"].items()}


def test_a_remark_is_seen_before_the_press_and_asked_about_after_it():
    """The third reviewer: 52 of 103 remarks left the line ticked, 16 of them shown nowhere, and 52 were silent when they came after the press."""
    ticked, silent = [], []
    for plan, said, bad in SAID["third"]:
        base = SAID["third_base"][plan]
        card, before = (beside(base + x, rows=THIRD[plan], eye="OD") for x in (said, ""))
        if any(r["tick"] for r in card["rows"] if bad.lower() in r["label"].lower()):
            ticked.append([plan, said])
            assert said in card["also"] or any(said in (r["said"] or "") for r in card["rows"]) or [plan, said] in SAID["third_silent"], said
        rows = [r["told"] for r in before["rows"] if bad.lower() in r["label"].lower()]
        if rows and not op.contradicted(rows, lambda r: True, base + said):
            silent.append([plan, said])
        assert not op.contradicted([r["told"] for r in card["rows"]], lambda r: True, base + said)      # what stood on the card is not asked about again
    assert len(ticked) <= SAID["third_ticked"], ticked
    assert silent == SAID["third_silent"], silent


def test_plain_remarks_untick_little_and_never_ask_twice():
    off, asked_ = set(), set()
    for plan, rows in THIRD.items():
        base = SAID["third_base"][plan]
        before = [r["told"] for r in beside(base, rows=rows, eye="OD")["rows"]]
        for said in SAID["third_plain"]:
            if any(not r["tick"] for r in beside(base + said, rows=rows, eye="OD")["rows"]):
                off.add(said)
            if op.contradicted(before, lambda r: True, base + said):
                asked_.add(said)
    # among them "Pressure went up from last visit." (a steroid) and "Will treat both eyes." (one eye was chosen): a fourth reviewer asked for these two
    assert len(off) <= SAID["third_plain_unticked"], off
    assert len(asked_) <= SAID["third_plain_asked"], asked_


def test_one_question_holds_all_that_was_said_later():
    rows = [op.token(r.line("OD")) for r in THIRD["dry"]]
    q = op.contradicted(rows, lambda r: True, "", None, "Skip the Restasis. The right eye is prosthetic. Return tomorrow.")
    assert q["said"] == ["Skip the Restasis.", "The right eye is prosthetic.", "Return tomorrow."] and "Restasis" in q["message"] and q["message"].count("Return in 3 months") == 1
    assert op.contradicted(rows, lambda r: "Restasis" not in str(r), "", None, "Skip the Restasis.") is None      # the line is out of the note


def test_a_refused_sentence_never_loses_its_no():
    """"Avoid heavy lifting, eye rubbing, contact lenses, she understands." became the line "Eye rubbing"."""
    for t in ("Avoid heavy lifting, eye rubbing, contact lenses, she understands.", "Stop artificial tears, warm compresses, they did not help her.", "She does not need lid scrubs, warm compresses, artificial tears.",
              "Tried warm compresses, lid scrubs twice daily, artificial tears, all failed for him.", "Hold off on warm compresses, lid scrubs, timolol.", "No timolol, warm compresses twice a day.", "Discontinue eye makeup, warm compresses, timolol."):
        k = keep(t)
        assert not k["rows"] and k["left"], (t, k)
    assert labels(keep("Restasis twice a day both eyes, warm compresses twice a day.")) == ["Warm compresses twice a day"]


@pytest.mark.parametrize("plan", ["1. Warm compresses twice a day.\n2. Lid scrubs daily.", "1) Warm compresses twice a day\n2) Lid scrubs daily", "- Warm compresses twice a day\n- Lid scrubs daily", "Plan: warm compresses twice a day. Lid scrubs daily."])
def test_a_list_is_kept_line_by_line(plan):
    k = keep(plan)
    assert labels(k) == ["Warm compresses twice a day", "Lid scrubs daily"] and all(r["tick"] for r in k["rows"]) and not k["left"]


@pytest.mark.parametrize("plan, kept", [
    ("Do not\nwear contact lenses.", ["x Do not wear contact lenses"]), ("Avoid sun, wind and\ncontact lens wear.", ["x Avoid sun, wind and contact lens wear"]),
    ("Do not:\n- wear contact lenses\n- swim", ["Do not: wear contact lenses", "Do not: swim"]), ("Stop:\nWarm compresses\nLid scrubs", ["Stop: Warm compresses", "Stop: Lid scrubs"]),
    ("Hold\n- warm compresses\n- lid scrubs", ["Hold: warm compresses", "Hold: lid scrubs"]), ("Hold\nWarm compresses\nLid scrubs", ["Hold: Warm compresses", "Hold: Lid scrubs"]),
    ("If worse:\nPatch at night\n\nLid scrubs daily", ["x Lid scrubs daily", "If worse: Patch at night"]), ("Left eye:\n- Wear a shield at night", []), ("She declined:\nlid scrubs daily", []),
    ("Plan:\n- Lid scrubs daily\n  for two weeks\n- Warm compresses twice a day", ["x Lid scrubs daily for two weeks", "x Warm compresses twice a day"])])
def test_a_heading_belongs_to_every_line_below_it(plan, kept):
    """A fourth reviewer: "Do not:" and "Wear contact lenses" became two lines, and the second was ticked."""
    assert [("x " if r["tick"] else "") + r["label"] for r in keep(plan)["rows"]] == kept


def test_a_sentence_is_only_cut_into_parts_that_stand_by_themselves():
    for t in ("Limit computer work, contact lens wear, artificial tears four times a day.", "Rest from reading, contact lens wear, timolol twice a day.", "Dislikes warm compresses, lid scrubs, artificial tears.", "Struggles with warm compresses daily, lid scrubs daily, timolol daily."):
        assert not keep(t)["rows"], t


@pytest.mark.parametrize("said, eye, shown_", [("Will treat the left eye.", "OD", True), ("Left eye with 1 mm hypopyon.", "OD", True), ("Left eye quiet.", "OD", False), ("Left eye with 1 mm hypopyon.", "OU", False)])
def test_what_is_said_of_the_other_eye_stands_beside_the_card(said, eye, shown_):
    assert (said in beside(said, eye=eye)["also"]) is shown_


@pytest.mark.parametrize("said, off", [("Discharge patient.", True), ("Discharge.", True), ("No change at this time.", True), ("No changes were made.", True), ("No change in current management.", True), ("No change in vision.", False), ("Vision 20/30 right, 20/40 left with correction.", False), ("Mucous discharge both eyes.", False)])
def test_nothing_new_and_no_visit_untick_the_plan(said, off):
    assert all(r["tick"] is not off for r in beside(said)["rows"])


@pytest.mark.parametrize("line", ["High blood pressure.", "Smoking 30 years.", "Vision not good enough for driving.", "Baby at home, wash hands.", "School note given.", "Only one good eye.", "Low compliance, education again.", "High risk of vision loss."])
def test_words_all_known_may_still_tell_of_a_patient(line):
    assert not any(r["tick"] for r in keep(line)["rows"])


def test_an_ordinary_dictation_leaves_the_plan_alone():
    off = [(said[:60], r["label"], r["said"]) for plan, said in SAID["ordinary"] for r in beside(said, rows=ROWS[plan], eye="OD")["rows"] if not r["tick"]]
    assert len(off) <= SAID["ordinary_unticked"], off


@pytest.mark.parametrize("lists, note, unticked", [
    ({"medications": [{"med_id": "1", "name": "Miebo", "eye": "OU", "sig": "qid", "status": "active"}]}, {}, "of the same kind: Miebo"),
    ({"medications": [{"med_id": "1", "name": "white pill for the heart", "eye": "NA", "sig": "bid", "status": "active"}]}, {}, "cannot be read"),
    ({}, {"medications": [M(name="Xiidra", eye="OU", sig="twice a day")]}, "of the same kind: Xiidra"),
])
def test_a_drug_of_the_same_kind_or_one_nobody_can_read(lists, note, unticked):
    r = beside(lists=lists, **note)["rows"][0]
    assert not r["tick"] and unticked in r["tips"][0]


# ---------- the routes ----------
PLAN = "Cornea 1+ SPK both eyes. Assessment: dry eye both eyes. Plan: Restasis twice a day both eyes. Order Schirmer test both eyes. Warm compresses twice a day. Return in 3 months."


def rows_of(k):
    return [{a: b for a, b in r.items() if a not in ("label", "tick", "new")} for r in k["rows"] if r["tick"]]


def shown(note, **more):
    return {**{k: note[k] for k in ("orders", "medications", "follow_up")}, **{k: note["findings"].get(k) for k in ("plan_text", "assessment_text")}, **more}


def visit(c, h, words, allergy=None):  # noqa: F811
    """A patient of their own: the usual one is called Test, and "Schirmer test" would hold their name."""
    pid = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Rosalind", "last_name": "Synth" + uuid.uuid4().hex, "dob": "1960-01-01", "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}).json()["patient_id"]
    eid, _, _, _ = new_visit(c, h, allergy=allergy, pid=pid)
    r = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": words})
    assert r.status_code == 200, r.text
    return eid, pid, r.json()


def save_plan(c, h, name="dry eye", who="provider"):  # noqa: F811
    eid, pid, note = visit(c, h, PLAN)
    note["medications"] = [{"name": "Restasis", "eye": "OU", "sig": "twice a day"}]      # by the button "Prescribe Restasis"
    note["orders"][0]["eye"] = "OU"
    k = c.post(f"/encounters/{eid}/keep-plan", headers=h[who], json=shown(note))
    assert k.status_code == 200, k.text
    assert len(k.json()["rows"]) == 4, k.json()
    r = c.post("/own-plans", headers=h[who], json={"encounter_id": eid, "name": f"my {name} plan", "rows": rows_of(k.json())})
    assert r.status_code == 201, r.text
    return r.json()["plan_id"], eid


def put_in(note, card):
    """What the page does with the pressed rows."""
    for r in [x for x in card["rows"] if x["tick"]]:
        row = {k: v for k, v in r["row"].items() if k != "list"}
        if r["row"]["list"] in ("orders", "medications"):
            note[r["row"]["list"]].append(row)
        elif r["row"]["list"] == "follow_up":
            note["follow_up"] = row["text"]
        else:
            note["findings"]["plan_text"] = f"{note['findings'].get('plan_text') or ''} {row['text']}".strip()
        note.setdefault("told", []).append(r["told"])


@pytest.fixture
def clean(env):  # noqa: F811
    yield
    import psycopg
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("UPDATE own_plans SET gone_at = now() WHERE gone_at IS NULL")


def test_saved_at_one_visit_and_used_at_another_it_files_the_same_rows(env, h, clean):  # noqa: F811
    c = env["client"]
    assert c.get("/own-plans", headers=h["provider"]).json() == []                 # nothing before one was saved
    plan, _ = save_plan(c, h)
    assert [p["name"] for p in c.get("/own-plans", headers=h["provider"]).json()] == ["dry eye"]
    eid, pid, note = visit(c, h, "Cornea clear both eyes. Lens clear both eyes. Assessment: dry eye right eye.")
    plain = asked(c, h, eid, note)
    card = c.post(f"/encounters/{eid}/use-plan", headers=h["provider"], json=shown(note, plan_id=plan, eye="OD")).json()
    assert [r["label"] for r in card["rows"] if r["tick"]] == ["Prescribe Restasis, right eye: twice a day", "Order: Schirmer test, right eye", "Return visit: Return in 3 months", "Warm compresses twice a day"], card
    put_in(note, card)
    assert not set(asked(c, h, eid, note, 1, told=note["told"])) - set(plain)      # nobody asks who dictated it
    note["billing"]["icd10_codes"] = [{"code": "H04.121", "description": "Dry eye syndrome of right lacrimal gland", "eye": "OD"}]
    r = sign_confirming(c, h["provider"], eid, {"working_revision": 2, **{k: note[k] for k in NOTE}, "told": note["told"]})
    assert r.status_code == 200, r.text
    assert [(m["name"], m["eye"], m["sig"]) for m in owner_rows(env, "SELECT name, eye, sig FROM medications WHERE patient_id = %s", pid)] == [("Restasis", "OD", "twice a day")]
    assert ("Schirmer test", "OD") in [(t["title"], t["eye"]) for t in owner_rows(env, "SELECT title, eye FROM tasks WHERE patient_id = %s", pid)]
    assert len(owner_rows(env, "SELECT 1 FROM recalls WHERE patient_id = %s", pid)) == 1
    signed = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    assert [json.loads(t)["own_plan"] for t in signed["told"]] == [""] * 4 and "Warm compresses twice a day." in signed["findings"]["plan_text"]


def test_the_note_made_again_keeps_the_rows(env, h, clean):  # noqa: F811
    c = env["client"]
    plan, _ = save_plan(c, h)
    base = "Cornea clear both eyes. Assessment: dry eye both eyes."
    eid, pid, note = visit(c, h, base)
    card = c.post(f"/encounters/{eid}/use-plan", headers=h["provider"], json=shown(note, plan_id=plan, eye="OU")).json()
    put_in(note, card)
    r = save(c, h, eid, {**note, "told": note["told"]})
    assert r.status_code == 200, r.text
    again = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": base + " Lens clear both eyes.", "told": note["told"]})
    assert again.status_code == 200, again.text
    new = again.json()
    assert [m["name"] for m in new["medications"]] == ["Restasis"] and [o["title"] for o in new["orders"]] == ["Schirmer test"] and "3 months" in new["follow_up"]
    assert "Warm compresses twice a day." in new["findings"]["plan_text"] and sorted(new["told"]) == sorted(note["told"])
    assert "transcript" not in new and "own_plan" not in owner_rows(env, "SELECT transcript FROM notes WHERE encounter_id = %s ORDER BY version DESC LIMIT 1", eid)[0]["transcript"]      # the dictated words stay as they are


@pytest.mark.parametrize("line, then", [
    ({"list": "medications", "name": "timolol 0.5%", "eye": "OD", "sig": "twice a day"}, "Start timolol twice a day left eye."), ({"list": "medications", "name": "timolol 0.5%", "eye": "OD", "sig": "twice a day"}, "Skip the timolol."),
    ({"list": "medications", "name": "timolol 0.5%", "eye": "OD", "sig": "twice a day"}, "Sorry, left eye."), ({"list": "orders", "kind": "test", "title": "Schirmer test", "eye": "OU"}, "Schirmer was done last week."),
    ({"list": "orders", "kind": "referral", "title": "Refer to retina", "eye": "OD"}, "Refer to Dr. Kim."), ({"list": "follow_up", "text": "Return in 3 months"}, "See me tomorrow."), ({"list": "plan", "text": "Warm compresses twice a day."}, "No warm compresses, she has rosacea."),
])
def test_words_said_after_the_press_ask_before_the_signature(env, h, clean, line, then):  # noqa: F811
    """A filed line answers no question about what was dictated beside it: it asks one, and seen beside the card it does not ask again."""
    c, base = env["client"], "Cornea clear both eyes. Assessment: dry eye both eyes."
    eid, _, note = visit(c, h, base)
    put_in(note, {"rows": [{"tick": True, "row": line, "told": op.token(line)}]})
    assert not [q for q in asked(c, h, eid, note, told=note["told"]) if "own plan" in q]
    new = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": f"{base} {then}", "told": note["told"]}).json()
    assert len(new["told"]) == 1      # the line stands
    assert [q for q in asked(c, h, eid, new, 1, told=new["told"]) if q.startswith("Said today and not seen beside your own plan: ") and then.strip(".") in q and op.label(line) in q]
    # the same words read beside the card, and pressed all the same
    eid, _, note = visit(c, h, f"{base} {then}")
    note |= {"orders": [], "medications": [], "follow_up": None}
    r = op.beside([op.Row(**{k: v for k, v in line.items() if k != "eye"}, **({"eyed": True} if "eye" in line else {}))], "x", line.get("eye"), op.Note(), f"{base} {then}", {"allergies": [], "problems": [], "medications": []}, "", dt.date(1960, 1, 1), dt.date(2026, 12, 27))["rows"][0]
    assert not r["tick"] and r["said"]
    put_in(note, {"rows": [r | {"tick": True}]})
    assert not [q for q in asked(c, h, eid, note, told=note["told"]) if "own plan" in q]


def test_a_line_taken_out_or_changed_by_hand_does_not_come_back(env, h, clean):  # noqa: F811
    c, base = env["client"], "Cornea clear both eyes. Assessment: dry eye both eyes."
    eid, _, note = visit(c, h, base)
    lines = [{"list": "orders", "kind": "imaging", "title": t, "eye": "OU"} for t in ("OCT optic nerve", "OCT macula")] + [{"list": "medications", "name": "prednisolone acetate 1%", "eye": "OU", "sig": s} for s in ("four times a day for 1 week", "twice a day for 1 week")]
    put_in(note, {"rows": [{"tick": True, "row": x, "told": op.token(x)} for x in lines]})
    keep_ = lambda n, rev: c.put(url(eid), headers=h["provider"], json={"source_draft_version": n["draft_version"], "expected_revision": rev, "request_id": str(uuid.uuid4()), "review_decisions": [], "content": {k: n[k] for k in (*NOTE[1:], "told")}})      # noqa: E731
    again = lambda: c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": base + " Lens clear both eyes.", "told": []}).json()      # noqa: E731
    assert keep_(note, 0).status_code == 200
    new = again()
    assert [o["title"] for o in new["orders"]] == ["OCT optic nerve", "OCT macula"] and len(new["medications"]) == 2      # two scans, two steps: none swallows the other
    del new["orders"][0]
    new["medications"][0]["sig"] = "once a day"
    r = keep_(new, 1)
    assert r.status_code == 200, r.text
    new = again()
    assert [o["title"] for o in new["orders"]] == ["OCT macula"] and [m["sig"] for m in new["medications"]] == ["twice a day for 1 week"]


def test_an_allergy_stops_it_at_signing_as_well(env, h, clean):  # noqa: F811
    c = env["client"]
    plan, _ = save_plan(c, h)
    eid, pid, note = visit(c, h, allergy="cyclosporine", words="Cornea clear both eyes. Assessment: dry eye both eyes.")
    body = shown(note, plan_id=plan, eye="OU")
    card = c.post(f"/encounters/{eid}/use-plan", headers=h["provider"], json=body).json()
    assert "Restasis" in card["out"][0]["label"] and "allergy" in card["out"][0]["why"].lower() and not any("Restasis" in r["label"] for r in card["rows"])
    # pressed on an older screen all the same: the signature is held
    line = {"list": "medications", "name": "Restasis", "eye": "OU", "sig": "twice a day"}
    note["billing"]["icd10_codes"] = [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}]
    put_in(note, {"rows": [{"tick": True, "row": line, "told": op.token(line)}]})
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**{k: note[k] for k in NOTE}, "told": note["told"]})
    assert r.status_code == 422 and "cyclosporine" in r.text


def test_each_doctor_has_their_own_and_nobody_else_has_any(env, h, clean):  # noqa: F811
    c = env["client"]
    plan, eid = save_plan(c, h)
    for who in ("technician", "frontdesk", "biller", "admin"):
        assert c.get("/own-plans", headers=h[who]).status_code == 403
    import psycopg
    other = owner_rows(env, "SELECT user_id, clinic_id FROM users WHERE role = 'provider' AND email <> 'provider@demo.example' LIMIT 1")
    mine = owner_rows(env, "SELECT provider_id, clinic_id FROM own_plans WHERE plan_id = %s", plan)[0]
    with psycopg.connect(env["owner"]) as conn:       # as the API sees it: another doctor of the same clinic
        conn.execute("SET ROLE ehr_app")
        see = lambda user: [conn.execute("SELECT set_config('app.clinic_id', %s, true), set_config('app.user_id', %s, true)", (str(mine["clinic_id"]), str(user))), conn.execute("SELECT count(*) FROM own_plans").fetchone()[0]][1]      # noqa: E731
        assert see(mine["provider_id"]) >= 1
        assert see(other[0]["user_id"] if other else "00000000-0000-4000-8000-000000000001") == 0


def test_rename_remove_and_a_name_twice(env, h, clean):  # noqa: F811
    c, doc = env["client"], h["provider"]
    plan, eid = save_plan(c, h)
    rows = [{"list": "plan", "text": "Lid scrubs twice a day."}]
    r = c.post("/own-plans", headers=doc, json={"encounter_id": eid, "name": "Dry Eye", "rows": rows})
    assert r.status_code == 409 and r.json()["detail"]["plan_id"] == plan
    new = c.post("/own-plans", headers=doc, json={"encounter_id": eid, "name": "Dry Eye", "rows": rows, "replaces": plan})
    assert new.status_code == 201 and [p["rows"] for p in c.get("/own-plans", headers=doc).json()] == [["Lid scrubs twice a day"]]
    lids = c.post("/own-plans", headers=doc, json={"encounter_id": eid, "name": "lids", "rows": rows}).json()["plan_id"]
    assert c.post(f"/own-plans/{lids}/rename", headers=doc, json={"name": "dry eye"}).status_code == 409
    assert c.post(f"/own-plans/{lids}/rename", headers=doc, json={"name": "my lid plan"}).json()["name"] == "lid"
    assert c.post(f"/own-plans/{lids}/rename", headers=doc, json={"name": "my plan"}).status_code == 422
    assert c.post(f"/own-plans/{lids}/remove", headers=doc).status_code == 200
    assert c.post(f"/own-plans/{lids}/remove", headers=doc).status_code == 404 and c.post(f"/own-plans/{plan}/rename", headers=doc, json={"name": "x y"}).status_code == 404
    assert [p["name"] for p in c.get("/own-plans", headers=doc).json()] == ["Dry Eye"]
    assert {r["name"]: r["gone"] for r in owner_rows(env, "SELECT name, gone_at IS NOT NULL AS gone FROM own_plans WHERE plan_id = ANY(%s::uuid[])", [plan, lids])} == {"dry eye": True, "lid": True}      # kept, only out of use


def test_the_same_name_from_two_windows_at_once_is_one_plan(env, h, clean):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor
    c, doc = env["client"], h["provider"]
    eid, _, _ = visit(c, h, PLAN)
    for i in range(4):
        spelled = [f"race {'abcd'[i]} eye", f"Race-{'abcd'[i]} eyes", f"RACE {'abcd'[i]}  Eye", f"race, {'abcd'[i]} eye"]
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda n: c.post("/own-plans", headers=doc, json={"encounter_id": eid, "name": n, "rows": [{"list": "plan", "text": "Lid scrubs twice a day."}]}).status_code, spelled))
        assert sorted(got) == [201, 409, 409, 409], got


def test_a_patients_name_cannot_be_saved_even_by_another_program(env, h, clean):  # noqa: F811
    c, doc = env["client"], h["provider"]
    _, eid = save_plan(c, h)
    for body in ({"name": "lids", "rows": [{"list": "plan", "text": "Rosalind will use compresses."}]}, {"name": "Rosalind", "rows": [{"list": "plan", "text": "Warm compresses."}]},
                 {"name": "lids", "rows": [{"list": "orders", "kind": "referral", "title": "Eylea injection", "eyed": True}]}, {"name": "lids", "rows": [{"list": "plan", "text": "Warm compresses.", "code": "67028"}]},
                 {"name": "lids", "rows": []}, {"name": "lids", "rows": [{"list": "follow_up", "text": "3 months"}, {"list": "follow_up", "text": "1 year"}]}):
        assert c.post("/own-plans", headers=doc, json={"encounter_id": eid, **body}).status_code == 422, body


def test_the_database_keeps_the_rows_of_a_plan_as_they_were_saved(env, h, clean):  # noqa: F811
    import psycopg
    plan, _ = save_plan(env["client"], h)
    with psycopg.connect(env["owner"]) as conn:
        with pytest.raises(psycopg.Error):
            conn.execute("UPDATE own_plans SET rows = '[]' WHERE plan_id = %s", (plan,))


@pytest.mark.parametrize("entry", ['{"own_plan":"x","list":"orders","kind":"procedure","title":"Cataract surgery","eye":"OD"}', '{"own_plan":"x","list":"medications","name":"timolol","eye":"OD","sig":"twice a day","refill":true}', '{"own_plan": "x"}', '{"own_plan":"x","list":"medications","name":"timolol"}', '{"own_plan":"x","list":"billing","code":"67028"}', '{"own_plan":"x","list":"plan","text":7}', '{"own_plan":', '{"own_plan":"x","list":"plan","text":"a","eye":"OD"}'])
def test_a_made_up_entry_is_no_row(entry):
    assert told.own_row(entry) is None and told.look(told.Told(words=entry))["rows"] == []


def test_one_name_however_it_is_written():      # the same list as flat() in web/e2e/assistant_unit.mjs
    assert [op.key(n) for n in ("Dry-eye", "dry eyes", "Sjögren’s", "step 1.5", "step 15", "post-op step 2")] == ["dryeye", "dryeye", "sjogren", "step1.5", "step15", "postopstep2"]


def test_a_sentence_is_one_with_and_without_its_heading():      # quoted beside a row that was ticked all the same: the same words in the plan are no news and ask nothing
    said = op.spoken("Cornea clear. Plan: she wants to wait with new tests.", None, "She wants to wait with new tests. Rest.")
    assert said == ["Cornea clear.", "Plan: she wants to wait with new tests.", "Rest."] or said == ["Cornea clear.", "Plan: she wants to wait with new tests.", "Rest"]
    row = {"list": "orders", "kind": "test", "title": "Visual field", "eye": "OU"}
    entry = op.token(row, "Plan: she wants to wait with new tests.")
    assert op.contradicted([op.token(row)], lambda r: True, "", None, "She wants to wait with new tests.")
    assert not op.contradicted([entry], lambda r: True, "", None, "She wants to wait with new tests.")
