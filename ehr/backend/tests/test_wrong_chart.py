"""Dictated into the wrong chart (migration 063, app/wrong_chart.py): what is said about the person is compared with the chart before a note is made, and one press moves the
words, whole, to the right visit: never in two charts, never in none. Real PostgreSQL, invented patients only."""
import datetime as dt
import glob
import json
import os
import random
import re
import threading
import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main, scribe, spoken_words, wrong_chart
from tests.review_util import sign_confirming
from tests.test_ambient_ehr import KEY, ROUTINE, act, feed, finalize, second_provider, start
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_physician_draft_races import parallel
from tests.test_physician_drafts import save
from tests.test_phase1 import env, pytestmark  # noqa: F401

HERE = os.path.dirname(__file__)
CASES = json.load(open(os.path.join(HERE, "wrong_chart_sentences.json")))
GARCIA = ("This is Mrs. Garcia, a 45 year old woman with keratoconus, here for her contact lens check. Vision 20/40 right, 20/60 left. Cornea right eye inferior steepening. "
          "Assessment: keratoconus both eyes. Plan: return in 6 months.")
OTTO = "Pressure is fine today. Lens OS 2+ NS. Assessment: cataract left eye. Plan: return in 1 year."


def said(text, chart=CASES["chart"]):
    day = lambda k: dt.date.fromisoformat(chart[k])      # noqa: E731
    return wrong_chart.marks(text, [(chart["first_name"], chart["last_name"]), tuple(chart["doctor"].split())], day("dob"), day("day"))


@pytest.mark.parametrize("text", CASES["asked"])
def test_noticed(text):
    found = said(text)
    assert sorted({m["kind"] for m in found}) == sorted(CASES["asked"][text])
    for m in found:
        assert m["quote"] in " ".join(text.split()) and text[m["at"]:].strip()


@pytest.mark.parametrize("text", CASES["silent"])
def test_silent(text):
    assert said(text) == []


def strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict | list):
        for y in x.values() if isinstance(x, dict) else x:
            yield from strings(y)


def test_ordinary_dictations_never_ask():
    """37,000 invented sentences and dictations of the other tests, none of them about this patient by name: no line, except where an age, "wrong patient" or "the next patient" is said."""
    n, wrong = 0, []
    for f in glob.glob(os.path.join(HERE, "*.json")):
        if "wrong_chart" in f:
            continue
        for t in set(strings(json.load(open(f)))):
            n += 1
            wrong += [(m["kind"], m["quote"], t[:120]) for m in said(t) if not (m["kind"] == "age" and re.search(r"y(ea)?rs? old|year old|-year-old|\d yo ", m["quote"] + " ", re.I) or
                                                                                m["kind"] == "said" and re.search(r"wrong (patient|chart)|(next|previous) patient", m["quote"], re.I))]
    assert n > 30000 and wrong == []


def test_whole_correct_visits_never_ask():
    for v in json.load(open(os.path.join(HERE, "whole_visits.json"))):
        assert said(v["say"]) == [], v["name"]


# ---------- the routes ----------

def visit(c, h, first="Otto", last=None, dob="1951-02-03", who="provider"):
    last = last or "Synth" + uuid.uuid4().hex[:10].translate(str.maketrans("0123456789", "ghijklmnop"))
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": first, "last_name": last, "dob": dob, "insurance_payer_id": "DEMO1", "insurance_member_id": "M" + uuid.uuid4().hex[:6]}).json()["patient_id"]
    return c.post("/encounters", headers=h[who], json={"patient_id": p}).json()["encounter_id"], p


def keep(c, h, eid, words, version=0):
    r = c.put(f"/encounters/{eid}/spoken-words", headers=h["provider"], json={"words": words, "expected_revision": kept(c, h, eid)["revision"], "draft_version": version})
    assert r.status_code == 200, r.text
    return r.json()["revision"]


def kept(c, h, eid):
    return c.get(f"/encounters/{eid}/spoken-words", headers=h["provider"]).json()


def note(c, h, eid, text, ok=None, **more):
    return c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": text, "chart_ok": ok, **more})


def draft(c, h, eid):
    """The dictation of the note this visit shows, or ""."""
    notes = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"]
    return next((n["transcript"] for n in reversed(notes) if n["kind"] == "ai_draft"), "")


def go(c, h, a, b, text, start=0, rev=None, known=None, leave_out=False, whose_note=None, **headers):
    """rev: what that window knows of the kept words; known: how old its text is (a window that was opened just now: neither is old)."""
    rev = kept(c, h, a)["revision"] if rev is None else rev
    return c.post(f"/encounters/{a}/move", headers=h["provider"] | headers, json={"text": text, "start": start, "to": b, "expected_revision": rev, "known": rev if known is None else known, "leave_out": leave_out, "note": whose_note})


def test_no_note_while_it_is_asked(env, h, monkeypatch):
    c = env["client"]
    a, _ = visit(c, h)
    monkeypatch.setattr(scribe, "structure", lambda *x, **k: pytest.fail("the words went to the note maker"))
    r = note(c, h, a, GARCIA, [])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "wrong_chart" and {m["kind"] for m in r.json()["detail"]["marks"]} == {"name", "age"}
    monkeypatch.undo()
    asked = c.post(f"/encounters/{a}/whose", headers=h["provider"], json={"text": GARCIA}).json()["marks"]
    assert [m["id"] for m in asked] == [m["id"] for m in r.json()["detail"]["marks"]] and "Garcia" in asked[0]["quote"]
    assert note(c, h, a, GARCIA, [asked[0]["id"]]).status_code == 409                          # one of two answered
    ok = note(c, h, a, GARCIA, [m["id"] for m in asked])
    assert ok.status_code == 200, ok.text
    # "Yes" is kept for this visit: never asked again there, but asked in another chart
    b, _ = visit(c, h)
    for m in asked:
        assert c.put(f"/encounters/{b}/assistant-kept", headers=h["provider"], json={"kind": "seen", "item": m["id"]}).status_code == 200
    assert c.post(f"/encounters/{b}/whose", headers=h["provider"], json={"text": GARCIA}).json() == {"marks": []}
    assert save(c, h, b, note(c, h, b, GARCIA, []).json()).status_code == 200
    d, _ = visit(c, h)
    assert c.post(f"/encounters/{d}/whose", headers=h["provider"], json={"text": GARCIA}).json()["marks"]
    assert note(c, h, d, GARCIA).status_code == 200                                            # the old visit screen cannot ask: as before
    words = c.post(f"/encounters/{b}/add-words", headers=h["provider"], json={"transcript": GARCIA + " This is Mr. Kowalczyk, 24 years old.", "draft_version": 1, "working_revision": 1, "chart_ok": []})
    assert words.status_code == 409 and words.json()["detail"]["code"] == "wrong_chart"


def test_the_right_name_and_a_former_one_are_silent(env, h):
    c = env["client"]
    a, p = visit(c, h, "Maria", "Garcia" + uuid.uuid4().hex[:4].translate(str.maketrans("0123456789", "ghijklmnop")), "1981-05-05")
    row = owner_rows(env, "SELECT * FROM patients WHERE patient_id = %s", p)[0]
    r = c.post(f"/patients/{p}/correct", headers=h["frontdesk"], json={
        **{k: str(row[k]) for k in ("first_name", "dob")}, "last_name": "Quillfeather", "sex": row["sex"] or "U", "reason": "married", "confirm": True, "was": {**{k: str(row[k]) for k in ("first_name", "last_name", "dob")}, "sex": row["sex"] or "U"}})
    assert r.status_code == 200, r.text
    asks = lambda t: c.post(f"/encounters/{a}/whose", headers=h["provider"], json={"text": t}).json()["marks"]      # noqa: E731
    assert not asks(f"This is Mrs. {row['last_name']}, a 45 year old woman.") and not asks("This is Mrs. Quillfeather here for her check.") and asks("This is Mrs. Bramblewick here for her check.")


def test_the_list_names_the_right_visit_first_and_chooses_nobody(env, h):
    c = env["client"]
    a, _ = visit(c, h)
    b, p = visit(c, h, "Lucia", "Quimberly", "1981-05-05")
    text = GARCIA.replace("Garcia", "Quimberly")
    d, _ = visit(c, h, "Nora", dob="1990-01-01")
    r = c.post(f"/encounters/{a}/move-words", headers=h["provider"], json={"text": text}).json()
    ids = [v["encounter_id"] for v in r["visits"]]
    assert ids[0] == b and d in ids and a not in ids and r["visits"][0]["named"] and not r["visits"][ids.index(d)]["named"] and r["note"] is False and r["entered"] == []
    other = second_provider(env, c)
    q = c.post("/encounters", headers=other, json={"patient_id": p}).json()["encounter_id"]      # a colleague's visit is never offered, nor can the words go there
    assert q not in [v["encounter_id"] for v in c.post(f"/encounters/{a}/move-words", headers=h["provider"], json={"text": text}).json()["visits"]]
    assert go(c, h, a, q, GARCIA).status_code == 403
    assert c.post(f"/encounters/{a}/move-words", headers=other, json={"text": text}).status_code == 403
    # told to the assistant: the name stands in no dictation, and nothing else of the answer depends on it
    for said in ("Lucia Quimberly", "Mrs. Quimberly", "lucia quimberly"):
        got = c.post(f"/encounters/{a}/move-words", headers=h["provider"], json={"text": "Lens clear.", "named": said}).json()
        assert got["visits"][0]["last_name"] == "Quimberly" and got["visits"][0]["named"] and got["missing"] is None and got["marks"] == []
    got = c.post(f"/encounters/{a}/move-words", headers=h["provider"], json={"text": "Lens clear.", "named": "Zebulon Xanthopoulos"}).json()
    assert got["missing"] == "Zebulon Xanthopoulos" and not any(v["named"] for v in got["visits"])


def test_what_was_entered_meanwhile_is_named_and_never_touched(env, h):
    c = env["client"]
    p = visit(c, h)[1]
    c.post(f"/patients/{p}/allergies", headers=h["technician"], json={"substance": "latex"})
    a = c.post("/encounters", headers=h["provider"], json={"patient_id": p}).json()["encounter_id"]
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    assert c.post(f"/patients/{p}/allergies", headers=h["provider"], json={"substance": "penicillin"}).status_code in (200, 201)
    assert c.post(f"/encounters/{a}/next-time", headers=h["provider"], json={"next_id": str(uuid.uuid4()), "words": "do gonioscopy"}).status_code in (200, 201)
    got = c.post(f"/encounters/{a}/move-words", headers=h["provider"], json={"text": GARCIA}).json()["entered"]
    assert [(x["kind"], x["text"]) for x in got] == [("allergies", "penicillin"), ("next-time", "do gonioscopy")]
    assert go(c, h, a, b, GARCIA).status_code == 200
    assert {x["substance"] for x in c.get(f"/patients/{p}", headers=h["provider"]).json()["allergies"]} == {"latex", "penicillin"}


def test_moved_whole_and_once(env, h):
    c = env["client"]
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    keep(c, h, b, "Contact lenses fit well.")
    rev = keep(c, h, a, GARCIA)
    r = go(c, h, a, b, GARCIA + " ", rev=rev)
    assert r.status_code == 200 and r.json()["words"] == "" and r.json()["note_gone"] is False
    assert kept(c, h, a)["words"] == "" and kept(c, h, a)["revision"] == r.json()["revision"] > rev and kept(c, h, b)["words"] == "Contact lenses fit well.\n" + GARCIA
    late = c.put(f"/encounters/{a}/spoken-words", headers=h["provider"], json={"words": GARCIA, "expected_revision": rev, "draft_version": 0})      # a save that was still on its way
    assert late.status_code == 409 and kept(c, h, a)["words"] == ""
    assert not c.post(f"/encounters/{b}/whose", headers=h["provider"], json={"text": kept(c, h, b)["words"]}).json()["marks"]
    log = owner_rows(env, "SELECT action, detail::text FROM audit_logs WHERE table_name = 'spoken_words' AND record_id = %s", b)
    assert log and "keratoconus" not in str(log) and "Garcia" not in str(log)


def test_a_lost_answer_moves_them_once(env, h):
    c = env["client"]
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    rev = keep(c, h, a, GARCIA)
    number = {"X-Aetheris-Save": uuid.uuid4().hex}
    first, again = (go(c, h, a, b, GARCIA, rev=rev, **number) for _ in range(2))
    assert first.status_code == again.status_code == 200 and first.json() == again.json() and kept(c, h, b)["words"] == GARCIA
    # pressed at the same moment in two windows: once
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    rev = keep(c, h, a, GARCIA)
    rs = parallel(h, *[lambda tc: go(tc, h, a, b, GARCIA, rev=rev)] * 2)
    assert {r.status_code for r in rs} <= {200, 409} and kept(c, h, b)["words"] == GARCIA and kept(c, h, a)["words"] == ""


def test_moves_at_the_same_moment_never_wait_for_each_other(env, h):
    c = env["client"]
    for _ in range(6):
        a, _ = visit(c, h)
        b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
        ra, rb = keep(c, h, a, GARCIA), keep(c, h, b, OTTO)
        rs = parallel(h, lambda tc: go(tc, h, a, b, GARCIA, rev=ra), lambda tc: go(tc, h, b, a, OTTO, rev=rb),
                      lambda tc: tc.put(f"/encounters/{a}/spoken-words", headers=h["provider"], json={"words": GARCIA + " More.", "expected_revision": ra, "draft_version": 0}))
        assert all(r.status_code in (200, 409) for r in rs), [r.text for r in rs]
        both = kept(c, h, a)["words"] + "\n" + kept(c, h, b)["words"]
        assert both.count(GARCIA) == both.count(OTTO) == 1


def test_the_note_made_of_them_is_not_shown_here_any_more(env, h):
    c = env["client"]
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    n = note(c, h, a, GARCIA).json()
    assert save(c, h, a, n, edit={"cornea_od": "cone"}).status_code == 200
    r = go(c, h, a, b, GARCIA)
    assert r.status_code == 200 and r.json()["note_gone"], r.text
    page = c.get(f"/encounters/{a}", headers=h["provider"]).json()
    assert not page["notes"] and not page.get("note_started") and draft(c, h, a) == ""
    mine = next(v for v in c.get("/encounters", headers=h["provider"]).json() if v["encounter_id"] == a)
    assert not mine.get("note_started")
    assert owner_rows(env, "SELECT kind, moved_to::text, transcript FROM notes WHERE encounter_id = %s", a) == [{"kind": "moved", "moved_to": b, "transcript": GARCIA}]
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'notes' AND action = 'UPDATE' AND user_id IS NOT NULL AND record_id = (SELECT note_id::text FROM notes WHERE encounter_id = %s)", a)
    chart = json.dumps(c.get(f"/patients/{page['patient_id']}", headers=h["provider"]).json())
    assert "keratoconus" not in chart.lower()
    assert c.get(f"/encounters/{a}/physician-draft", headers=h["provider"]).json()["working"] is None
    # Otto's own note is made, corrected and signed as if nothing had been there
    m = note(c, h, a, OTTO, [])
    assert m.status_code == 200 and m.json()["draft_version"] > n["draft_version"] and draft(c, h, a) == OTTO and "kerato" not in json.dumps(m.json()).lower()
    s = save(c, h, a, m.json())                                    # this window knows of no earlier copy
    assert s.status_code == 200, s.text
    assert save(c, h, a, m.json(), expected=s.json()["working"]["revision"], edit={"cornea_os": "clear"}).status_code == 200
    held = json.dumps(c.get(f"/encounters/{a}/physician-draft", headers=h["provider"]).json())
    assert "cone" not in held and "clear" in held
    assert note(c, h, b, kept(c, h, b)["words"], []).status_code == 200 and draft(c, h, b) == GARCIA


def test_only_the_later_words_go(env, h):
    """Otto's note stands; then the next patient is dictated into it."""
    c = env["client"]
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    v = note(c, h, a, OTTO, []).json()["draft_version"]
    text = f"{OTTO} Next patient. {GARCIA}"
    keep(c, h, a, text, v)
    at = text.index("Next patient")
    r = go(c, h, a, b, text, at)
    assert r.json() | {"revision": 0} == {"to": b, "words": OTTO, "revision": 0, "note_gone": False, "draft_version": v}
    assert draft(c, h, a) == OTTO and kept(c, h, a)["words"] == "" and kept(c, h, b)["words"] == "Next patient. " + GARCIA
    # nothing is asked in her chart: it was answered by moving
    assert c.post(f"/encounters/{b}/whose", headers=h["provider"], json={"text": "Next patient. " + GARCIA}).json()["marks"] == []
    # a note that holds both people goes, and Otto's words stay in the box
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    note(c, h, a, text)
    r = go(c, h, a, b, text, at).json()
    assert r["note_gone"] and r["words"] == OTTO and draft(c, h, a) == "" and kept(c, h, a)["words"] == OTTO


def test_refused_and_nothing_moved(env, h, monkeypatch):
    c = env["client"]
    a, p = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    rev = keep(c, h, a, GARCIA)
    keep(c, h, a, GARCIA + " Newer words.")
    r = go(c, h, a, b, GARCIA, rev=rev)                                                           # another window said more meanwhile
    assert r.status_code == 409 and r.json()["detail"]["code"] == "newer_words" and "Newer" in r.json()["detail"]["kept"]["words"]
    again = c.post("/encounters", headers=h["provider"], json={"patient_id": p}).json()["encounter_id"]
    assert go(c, h, a, a, GARCIA).status_code == go(c, h, a, again, GARCIA).status_code == 422 and go(c, h, a, b, GARCIA, len(GARCIA)).status_code == 422
    assert c.post(f"/encounters/{b}/cancel", headers=h["provider"], json={"reason": "opened by mistake", "seen": []}).status_code == 200
    assert go(c, h, a, b, GARCIA).status_code == 409
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    keep(c, h, b, "x" * 99990)
    assert go(c, h, a, b, GARCIA).status_code == 422
    assert kept(c, h, a)["words"] == GARCIA + " Newer words."


def test_never_the_words_of_a_recorded_conversation(env, h, monkeypatch):
    c = env["client"]
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    monkeypatch.setenv("AMBIENT_ENABLED", "1")
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    assert start(c, h['provider'], b).status_code < 300
    assert go(c, h, a, b, GARCIA).json()["detail"]["code"] == "from_recording" and go(c, h, b, a, GARCIA).json()["detail"]["code"] == "from_recording"


def test_the_database_keeps_the_rules(env, h):
    c = env["client"]
    a, _ = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    note(c, h, a, GARCIA)
    q = c.post("/encounters", headers=second_provider(env, c), json={"patient_id": visit(c, h)[1]}).json()["encounter_id"]
    from app import config, db
    who = owner_rows(env, "SELECT clinic_id::text AS c, provider_id::text AS u FROM encounters WHERE encounter_id = %s", a)[0]
    with psycopg.connect(config.DATABASE_URL) as x:
        db_scope = lambda: x.execute("SELECT set_config('app.clinic_id', %s, false), set_config('app.user_id', %s, false)", (who["c"], who["u"]))      # noqa: E731
        db_scope()
        for sql, args in (("SELECT draft_moved(%s, %s, '{1}')", (a, a)), ("SELECT draft_moved(%s, %s, '{1}')", (a, q)), ("UPDATE notes SET kind = 'moved', moved_to = %s WHERE encounter_id = %s", (b, a))):
            with pytest.raises(psycopg.Error):
                x.execute(sql, args)
            x.rollback()
            db_scope()
    with psycopg.connect(env["owner"]) as o, pytest.raises(psycopg.errors.CheckViolation):
        o.execute("UPDATE notes SET kind = 'moved' WHERE encounter_id = %s", (a,))
    assert draft(c, h, a) == GARCIA and db


SEEDS = [int(os.environ["SEED"])] if "SEED" in os.environ else range(int(os.environ.get("WRONG_N", 12)))


@pytest.mark.parametrize("seed", SEEDS)
def test_any_order_of_steps_loses_no_word(env, h, seed):
    """Two windows of three visits dictate, save (also too late), make notes, correct them, move, and lose answers. Every sentence stands at exactly one visit, where it was last sent."""
    c, r = env["client"], random.Random(seed)
    eids = [visit(c, h, f)[0] for f in ("Otto", "Maria", "Nora")]
    box, rev, made, home, n = {e: "" for e in eids}, dict.fromkeys(eids, 0), dict.fromkeys(eids, 0), {}, 0
    bodies = dict.fromkeys(eids, ({"draft_version": -1}, 0))

    def reload(e):
        k = kept(c, h, e)
        d = draft(c, h, e)
        rev[e], made[e] = k["revision"], owner_rows(env, "SELECT coalesce(max(version) FILTER (WHERE kind = 'ai_draft'), 0) AS v FROM notes WHERE encounter_id = %s", e)[0]["v"]
        box[e] = k["words"] or d

    for _ in range(26):
        e, what = r.choice(eids), r.choice(["say", "say", "save", "note", "correct", "move", "part", "late"])
        if what == "say":
            n += 1
            home[f"Remark {n} noted."] = e
            box[e] = f"{box[e]} Remark {n} noted.".strip()
        elif what in ("save", "late") and box[e]:
            x = c.put(f"/encounters/{e}/spoken-words", headers=h["provider"], json={"words": box[e], "expected_revision": rev[e] if what == "save" else max(0, rev[e] - 1), "draft_version": made[e]})
            if x.status_code == 200:
                rev[e] = x.json()["revision"]
        elif what == "note" and box[e]:
            bodies[e] = (note(c, h, e, box[e], []).json(), 0)
            made[e], rev[e] = owner_rows(env, "SELECT max(version) AS v FROM notes WHERE encounter_id = %s", e)[0]["v"], kept(c, h, e)["revision"]
        elif what == "correct" and made[e] and bodies[e][0]["draft_version"] == made[e]:
            x = save(c, h, e, bodies[e][0], expected=bodies[e][1], edit={"cornea_od": f"scar {r.random()}"})
            assert x.status_code == 200, x.text
            bodies[e] = (bodies[e][0], x.json()["working"]["revision"])
        elif what in ("move", "part") and box[e]:
            starts = [m.start() for m in re.finditer(r"Remark", box[e])]
            at, to = (0 if what == "move" else r.choice(starts)), r.choice([x for x in eids if x != e])
            c.put(f"/encounters/{to}/spoken-words", headers=h["provider"], json={"words": box[to] if box[to] != draft(c, h, to) else "", "expected_revision": kept(c, h, to)["revision"], "draft_version": made[to]})      # leaving that visit saved its words
            number = {"X-Aetheris-Save": uuid.uuid4().hex}
            x = go(c, h, e, to, box[e], at, rev=rev[e], **number)
            assert x.status_code == 200, x.text
            if r.random() < 0.4:
                assert go(c, h, e, to, box[e], at, rev=rev[e], **number).json() == x.json()                    # the answer got lost, it was sent again
            for s in re.findall(r"Remark \d+ noted\.", box[e][at:]):
                home[s] = to
            reload(e)
            reload(to)
            assert box[e] == x.json()["words"]
    for e in eids:
        if box[e] and box[e] != draft(c, h, e):
            assert c.put(f"/encounters/{e}/spoken-words", headers=h["provider"], json={"words": box[e], "expected_revision": kept(c, h, e)["revision"], "draft_version": made[e]}).status_code == 200
        reload(e)
        want = [s for s, x in home.items() if x == e]
        assert sorted(re.findall(r"Remark \d+ noted\.", box[e])) == sorted(want), (seed, e, box[e], want)
        assert not set(re.findall(r"Remark \d+ noted\.", draft(c, h, e))) - set(want)


def test_the_sentences_a_reviewer_wrote_to_break_it():
    """A wrong alarm is worse than a missed one: the first number may only fall, the second only rise."""
    j, wrong, noticed = json.load(open(os.path.join(HERE, "wrong_chart_review.json"))), [], 0
    day = dt.date.fromisoformat(j["day"])
    for chart, said_ in j["charts"].items():
        first, last, dob = chart.split("|")
        ask = lambda t: wrong_chart.marks(t, [(first, last)], dt.date.fromisoformat(dob), day, (("Demo", "Provider"),))      # noqa: E731, B023
        wrong += [t for t in said_["silent"] if ask(t)]
        noticed += sum(bool(ask(t)) for t in said_["asked"])
    assert len(wrong) <= 1 and noticed >= 240, (wrong, noticed)


def test_long_and_odd_texts_are_quick():
    for t in (" " * 4000 + "x", ". " * 3000, "This is Mrs. " + "Garcia " * 3000, "Mrs. Garcia is here " + "today " * 80 + "for", "a 45 year old " * 3000, "Next patient. Macula flat. " * 1000, "This is A' " * 2000):
        start = time.monotonic()
        assert len(said(t)) <= 20 and time.monotonic() - start < 1, t[:30]


GLAUCOMA = "Discs OU cup to disc 0.8. Assessment: glaucoma OU. Plan: return in 6 months."      # nobody is named: only the move itself says whose it is
EXAM = ("Vision 20/30 right eye. Vision 20/40 left eye. Pressure 15 both eyes. Lids normal both eyes. Cornea clear both eyes. Lens OS 2+ NS. Macula flat both eyes. Vessels normal both eyes. "
        "Assessment: cataract OS. Plan: return in 1 year.")
NOTE = ("draft_version", "findings", "billing", "orders", "medications", "follow_up")


def pair(c, h):
    return visit(c, h)[0], visit(c, h, "Maria", "Garcia", "1981-05-05")[0]


def whose(c, h, eid, text, known=None):
    return c.post(f"/encounters/{eid}/whose", headers=h["provider"], json={"text": text, "known": known}).json()["marks"]


def where(c, h, eid, text):
    return c.post(f"/encounters/{eid}/move-words", headers=h["provider"], json={"text": text}).json()


@pytest.mark.parametrize("how", ["process", "add-words"])
def test_moved_while_a_note_was_being_made(env, h, monkeypatch, how):
    """The note maker takes seconds: what was moved away meanwhile must not come back with its answer."""
    c, real, at_work, go_on, out = env["client"], scribe.structure, threading.Event(), threading.Event(), {}
    a, b = pair(c, h)
    text = GLAUCOMA
    if how == "add-words":
        n = note(c, h, a, OTTO, []).json()
        assert save(c, h, a, n).status_code == 200
        text = f"{OTTO} {GLAUCOMA}"
    rev = keep(c, h, a, text)

    def slow(*x, **k):
        at_work.set()
        go_on.wait(20)
        return real(*x, **k)
    monkeypatch.setattr(scribe, "structure", slow)

    def make():
        with TestClient(main.app) as tc:
            out["r"] = note(tc, h, a, text, []) if how == "process" else tc.post(f"/encounters/{a}/add-words", headers=h["provider"], json={"transcript": text, "draft_version": 1, "working_revision": 1, "chart_ok": []})
    t = threading.Thread(target=make)
    t.start()
    assert at_work.wait(15)
    moved = go(c, h, a, b, text, text.index("Discs"), rev=rev)
    go_on.set()
    t.join()
    assert moved.status_code == 200 and out["r"].status_code == 409, out["r"].text
    assert "cup to disc" not in json.dumps(c.get(f"/encounters/{a}", headers=h["provider"]).json()) and kept(c, h, b)["words"] == GLAUCOMA
    # with "Yes, this is Otto" they are his again, and only then
    marks = whose(c, h, a, text)
    assert [m["kind"] for m in marks] == ["moved"]
    monkeypatch.undo()
    assert note(c, h, a, text, [marks[0]["id"]]).status_code == 200


def put(c, h, eid, words, rev=None, known=None, version=0):
    return c.put(f"/encounters/{eid}/spoken-words", headers=h["provider"], json={"words": words, "expected_revision": kept(c, h, eid)["revision"] if rev is None else rev, "known": known, "draft_version": version})


def test_a_second_window_does_not_bring_them_back(env, h):
    c = env["client"]
    a, b = pair(c, h)
    rev = keep(c, h, a, GLAUCOMA)
    assert go(c, h, a, b, GLAUCOMA, rev=rev).status_code == 200
    now = kept(c, h, a)["revision"]
    # the text of that window is from before the move (known=rev), whatever revision it was told since; one that cannot say how old its text is counts as old
    for words in (GLAUCOMA, GLAUCOMA + " Lids normal.", "Lids normal. " + GLAUCOMA, GLAUCOMA.replace("0.8", "0.7"), OTTO + " Discs OU cup to disc 0.8.", f"{OTTO} Assessment: glaucoma OU. Wait a moment."):
        for known in (rev, None):
            r = put(c, h, a, words, now, known)
            assert r.status_code == 409 and r.json()["detail"]["code"] == "moved_away", words
            assert [m["kind"] for m in whose(c, h, a, words, known)] == ["moved"]
            for ok in ([], None):                                    # None: the old visit screen, too
                assert note(c, h, a, words, ok, known=known).status_code == 409
    for words in (OTTO, "Vision 20/30 right eye.", "Lens OS 2+ NS. Assessment: cataract OS. Plan: surgery left eye."):
        assert whose(c, h, a, words, rev) == [], words
    assert put(c, h, a, OTTO, now, rev).status_code == 200
    # pressed once more in the second window: it moves nothing twice, and what was said there since goes along
    assert go(c, h, a, b, GLAUCOMA + " Lids normal.", rev=rev).json()["detail"]["code"] == "newer_words"                     # it does not know of Otto's words
    assert go(c, h, a, b, GLAUCOMA + " Lids normal.", known=rev).json()["words"] == ""
    assert kept(c, h, b)["words"].count("cup to disc") == 1 and kept(c, h, b)["words"].endswith("Lids normal.")


NORMAL = ("Lids normal both eyes. Cornea clear both eyes. Anterior chamber deep and quiet both eyes. Lens clear both eyes. Vitreous clear both eyes. Macula flat both eyes. "
          "Vessels normal both eyes. Periphery attached both eyes. ")


def test_what_is_dictated_after_the_move_is_never_asked_about(env, h):
    """Two patients of one morning have nearly the same normal exam."""
    c = env["client"]
    a, b = pair(c, h)
    her = f"Vision 20/20 both eyes. {NORMAL}Assessment: dry eye. Plan: artificial tears."
    his = f"Vision 20/50 right eye, 20/30 left eye. {NORMAL}Assessment: glaucoma right eye. Plan: start latanoprost right eye at bedtime, return in 4 weeks."
    now = go(c, h, a, b, her).json()["revision"]
    assert kept(c, h, a)["revision"] == now
    for words in ("Vision", "Vision 20/20", "Vision 20/20 both eyes.", her, his):
        r = put(c, h, a, words, known=now)
        assert r.status_code == 200 and whose(c, h, a, words, now) == [], words
        now = r.json()["revision"]
    assert note(c, h, a, his, None, known=now).status_code == 200


@pytest.mark.parametrize("how", ["process", "add-words"])
def test_a_part_of_them_does_not_come_back_with_a_late_note(env, h, monkeypatch, how):
    """The note was being made of his words and the first of hers, when all of hers were moved."""
    c, real, at_work, go_on, out = env["client"], scribe.structure, threading.Event(), threading.Event(), {}
    a, b = pair(c, h)
    half = f"{OTTO} Vision 20/40 right, 20/60 left. Cornea right eye inferior steepening."
    whole = half + " Lens clear both eyes. Assessment: keratoconus both eyes. Plan: contact lens fitting both eyes, return in 6 months. Wrong patient."
    if how == "add-words":
        assert save(c, h, a, note(c, h, a, OTTO, []).json()).status_code == 200
    rev = keep(c, h, a, half)

    def slow(*x, **k):
        at_work.set()
        go_on.wait(20)
        return real(*x, **k)
    monkeypatch.setattr(scribe, "structure", slow)

    def make():
        with TestClient(main.app) as tc:
            out["r"] = note(tc, h, a, half, [], known=rev) if how == "process" else tc.post(f"/encounters/{a}/add-words", headers=h["provider"], json={"transcript": half, "draft_version": 1, "working_revision": 1, "chart_ok": [], "known": rev})
    t = threading.Thread(target=make)
    t.start()
    assert at_work.wait(15)
    moved = go(c, h, a, b, whole, whole.index("Vision 20/40"), rev=rev)
    go_on.set()
    t.join()
    assert moved.status_code == 200 and out["r"].status_code == 409, out["r"].text
    assert "steepening" not in draft(c, h, a) + kept(c, h, a)["words"] and "steepening" in kept(c, h, b)["words"]


@pytest.mark.parametrize("v1, v2", [
    ("Macular hole right eye, needs vitrectomy.", "Full thickness macular hole in the right eye. Plan: vitrectomy."),
    ("Lens three plus NS OD. Cataract OD. Surgery OD.", "Lens OD 3+ nuclear sclerosis. Assessment: cataract right eye. Plan: cataract surgery right eye."),
    ("Discs 0.8, pressure up. Start latanoprost.", "Discs 0.8 both eyes. Pressure is up. Assessment: glaucoma both eyes. Plan: start latanoprost both eyes at bedtime.")])
def test_a_note_that_had_been_replaced_never_comes_back(env, h, v1, v2):
    c = env["client"]
    a, b = pair(c, h)
    note(c, h, a, v1, [])
    assert note(c, h, a, v2, []).status_code == 200
    r = go(c, h, a, b, v2 + " Wrong patient.").json()
    assert r["note_gone"] and r["draft_version"] == 0 and draft(c, h, a) == ""
    assert r["words"] in ("", v1) and kept(c, h, a)["words"] == r["words"]      # what is not surely hers stands in the box, where it is seen, in no note
    # the note of his own words does come back
    a, b = pair(c, h)
    note(c, h, a, OTTO, [])
    note(c, h, a, f"{OTTO} {v2}", [])
    r = go(c, h, a, b, f"{OTTO} {v2}", len(OTTO) + 1).json()
    assert r["note_gone"] and draft(c, h, a) == OTTO and kept(c, h, a)["words"] == ""


def of_note(c, h, a, text, start=0):
    return next(w for w in where(c, h, a, text)["whose_note"] if w["at"] == start)


HIS = "Vision 20/30 right eye, 20/60 left eye. Lens left eye 2+ nuclear sclerosis. Assessment: cataract left eye. Plan: cataract surgery left eye, return in one month."


@pytest.mark.parametrize("her", ["Discs 0.8. Assessment: glaucoma OU. Plan: latanoprost OU.", "Corneal ulcer right eye. Start moxifloxacin hourly.", "Allergic to penicillin. Macular hole right eye. Refer to retina."])
@pytest.mark.parametrize("order", ["{her} {his}", "{his} {her}", "Lids normal both eyes. {her} {his}"])
def test_whose_the_note_is_is_asked_and_never_guessed(env, h, her, order):
    """One note of both people, and his words cut out of the box so that only hers are moved. Whatever share of the note is hers, no rule decides: nothing is moved before the physician said it."""
    c = env["client"]
    made = order.format(his=HIS, her=her)
    a, b = pair(c, h)
    note(c, h, a, made, [])
    w = of_note(c, h, a, her)
    assert w["note"] == "ask" and w["both"] == her and HIS in w["only"] and not set(her.split(". ")) & set(w["only"].split(". "))
    r = go(c, h, a, b, her)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "whose_note" and draft(c, h, a) == made and kept(c, h, b)["words"] == ""
    assert go(c, h, a, b, her, whose_note="goes").json()["note_gone"] and draft(c, h, a) == "" and kept(c, h, a)["words"] == w["only"] and kept(c, h, b)["words"] == her
    a, b = pair(c, h)                                           # all of it is hers
    note(c, h, a, made, [])
    r = go(c, h, a, b, her, whose_note="goes", leave_out=True).json()
    assert r["note_gone"] and r["words"] == "" == draft(c, h, a) == kept(c, h, a)["words"]


@pytest.mark.parametrize("his, hers", [("Allergic to sulfa.", "Allergic to penicillin."), ("Cataract surgery left eye.", "Cataract surgery right eye."), ("No macular edema right eye.", "Macular edema right eye."),
                                       ("Start timolol both eyes.", "Start latanoprost both eyes."), ("Retinal detachment left eye.", "No retinal detachment left eye."), ("Vision 20/20 both eyes.", "Vision 20/25 both eyes.")])
def test_what_differs_between_two_patients_is_no_correction(env, h, his, hers):
    c = env["client"]
    a, b = pair(c, h)
    note(c, h, a, f"{his} {GLAUCOMA}", [])
    text = f"{GLAUCOMA} {hers}"
    assert of_note(c, h, a, text)["only"] == his
    assert go(c, h, a, b, text, whose_note="goes").json()["words"] == his == kept(c, h, a)["words"]


def test_two_patients_with_the_same_disease(env, h):
    """The box was emptied for the next patient. His note may be hers just as well: asked, with what both hold."""
    c = env["client"]
    his = f"Vision 20/30 right eye. {NORMAL}Assessment: glaucoma both eyes. Plan: start timolol both eyes at bedtime, return in 6 months. Allergic to sulfa."
    her = f"Vision 20/20 right eye. {NORMAL}Assessment: glaucoma both eyes. Plan: start latanoprost both eyes at bedtime, return in 6 months. Allergic to penicillin."
    a, b = pair(c, h)
    note(c, h, a, his, [])
    w = of_note(c, h, a, her)
    assert w["note"] == "ask" and w["both"] == "Assessment: glaucoma both eyes." and "timolol" in w["only"] and "sulfa" in w["only"]
    r = go(c, h, a, b, her, whose_note="stays").json()
    assert not r["note_gone"] and draft(c, h, a) == his and kept(c, h, a)["words"] == "" and kept(c, h, b)["words"] == her
    # nothing in common: it stays without a question
    a, b = pair(c, h)
    note(c, h, a, HIS, [])
    assert of_note(c, h, a, "Corneal ulcer right eye. Start moxifloxacin hourly.")["note"] == "stays"
    assert not go(c, h, a, b, "Corneal ulcer right eye. Start moxifloxacin hourly.").json()["note_gone"] and draft(c, h, a) == HIS


@pytest.mark.parametrize("made, text, start, says", [
    ("Corneal ulcer right eye. Start moxifloxacin hourly.", "Corneal ulcer in the right eye. Start moxifloxacin every hour. Return tomorrow.", 0, "ask"),      # every sentence reworded
    ("Assessment: dry eye. Plan: artificial tears.", "Assessment: dry eyes. Plan: artificial tear four times a day.", 0, "ask"),
    (f"Vision 20/20 both eyes. {NORMAL}", f"Assessment: cataract left eye. This is Maria. Vision 20/25 both eyes. {NORMAL}", 31, "ask"),                         # only her normal exam, and his words stay
    (GLAUCOMA, f"Wrong patient. {GLAUCOMA}", 0, "goes"), (GLAUCOMA, GLAUCOMA.replace("Plan:", "Lids normal. Plan:"), 0, "goes"), (GLAUCOMA, GLAUCOMA + " Refer to retina.", 0, "goes"),
    (GLAUCOMA, GLAUCOMA.replace("0.8", "0.9"), 0, "ask"), (OTTO, f"{OTTO} Next patient. {GLAUCOMA}", len(OTTO) + 1, "stays"), (f"{OTTO} {GLAUCOMA}", f"{OTTO} {GLAUCOMA}", len(OTTO) + 1, "goes"),
    (HIS, "Corneal ulcer right eye. Start moxifloxacin hourly. Return in one week.", 0, "stays")])
def test_when_it_is_asked(made, text, start, says):
    assert wrong_chart._whose_note(made, text, start)["note"] == says


def test_the_page_says_whether_the_note_goes_along(env, h):
    c = env["client"]
    a, b = pair(c, h)
    note(c, h, a, GLAUCOMA, [])
    assert [(x["note"], x["whose_note"][0]["note"]) for x in (where(c, h, a, GLAUCOMA), where(c, h, a, "Wrong chart."))] == [(True, "goes"), (True, "stays")]
    assert not go(c, h, a, b, "Wrong chart.").json()["note_gone"]


def test_moved_on_they_are_not_moved_to_the_first_place_again(env, h):
    c = env["client"]
    for third in ("moved on", "another visit"):
        a, b = pair(c, h)
        d = visit(c, h, "Nora")[0]
        rev = keep(c, h, a, GLAUCOMA)
        assert go(c, h, a, b, GLAUCOMA).status_code == 200
        if third == "moved on":
            assert go(c, h, b, d, GLAUCOMA).status_code == 200
        r = go(c, h, a, b if third == "moved on" else d, GLAUCOMA, rev=rev)      # the second window of the first visit
        assert r.status_code == 409 and r.json()["detail"]["code"] == "already_moved" and "Maria Garcia’s visit" in r.json()["detail"]["message"]
        assert sorted(kept(c, h, x)["words"] for x in (a, b, d)) == ["", "", GLAUCOMA]
        # nor is a part of them left here when something else is moved from there
        r = go(c, h, a, d, f"{GLAUCOMA} {EXAM}", len(GLAUCOMA) + 1, rev=rev)
        assert r.status_code == 409 and kept(c, h, a)["words"] == ""


def test_yes_counts_for_one_move(env, h):
    c = env["client"]
    a, b = pair(c, h)
    rev = keep(c, h, a, GLAUCOMA)
    go(c, h, a, b, GLAUCOMA)
    item = whose(c, h, a, GLAUCOMA, rev)[0]["id"]
    assert c.put(f"/encounters/{a}/assistant-kept", headers=h["provider"], json={"kind": "seen", "item": item}).status_code == 200
    second = put(c, h, a, GLAUCOMA, known=rev)
    assert second.status_code == 200
    assert go(c, h, a, b, GLAUCOMA).status_code == 200
    assert put(c, h, a, GLAUCOMA, known=second.json()["revision"]).json()["detail"]["code"] == "moved_away"
    assert note(c, h, a, GLAUCOMA, [item], known=second.json()["revision"]).status_code == 409


def test_when_a_part_comes_back_the_rest_is_still_hers(env, h):
    c = env["client"]
    a, b = pair(c, h)
    text = GLAUCOMA + " Lens OS 2+ nuclear sclerosis."
    rev = keep(c, h, a, text)
    go(c, h, a, b, text)
    assert go(c, h, b, a, text, text.index("Lens")).status_code == 200
    assert kept(c, h, a)["words"] == "Lens OS 2+ nuclear sclerosis." and kept(c, h, b)["words"] == GLAUCOMA
    assert whose(c, h, a, "Lens OS 2+ nuclear sclerosis.", rev) == []
    assert put(c, h, a, text, known=rev).json()["detail"]["code"] == "moved_away"


# --- what the third reviewer found

def test_words_cleared_and_put_back_with_undo_are_asked_about(env, h):
    """The page says how old it is, whatever it has saved since: an old window that emptied its box may bring everything back with Ctrl+Z."""
    c = env["client"]
    a, b = pair(c, h)
    keep(c, h, a, GLAUCOMA)
    old = c.get(f"/encounters/{a}", headers=h["provider"]).json()["words_revision"]
    assert old == kept(c, h, a)["revision"] and go(c, h, a, b, GLAUCOMA).status_code == 200
    assert put(c, h, a, "", known=old).status_code == 200
    assert put(c, h, a, GLAUCOMA, known=old).status_code == 409 and note(c, h, a, GLAUCOMA, [], known=old).status_code == 409 and whose(c, h, a, GLAUCOMA, old)[0]["kind"] == "moved"
    new = c.get(f"/encounters/{a}", headers=h["provider"]).json()["words_revision"]
    assert put(c, h, a, GLAUCOMA, known=new).status_code == 200               # said anew, on a page that was opened since


def test_a_note_of_a_normal_exam(env, h):
    """Every patient's normal exam sounds the same. It goes without a question only while the box still begins with it."""
    c = env["client"]
    normal = "Lids normal both eyes. Cornea clear both eyes. Lens clear both eyes. Macula flat both eyes. Periphery attached both eyes."
    a, b = pair(c, h)
    note(c, h, a, normal, [])
    assert go(c, h, a, b, normal).json()["note_gone"] and draft(c, h, a) == ""
    a, b = pair(c, h)
    note(c, h, a, normal, [])                                    # her dictation begins with the same normal exam as his note
    assert of_note(c, h, a, normal + " Assessment: dry eye.")["note"] == "ask"
    for now in (f"Vision 20/20 both eyes. {normal} Assessment: dry eye.", f"Vision 20/20. {normal.replace('Lids normal', 'Lids mild blepharitis')} Assessment: dry eye."):
        a, b = pair(c, h)
        note(c, h, a, normal, [])
        assert of_note(c, h, a, now)["note"] == "ask" and go(c, h, a, b, now).status_code == 409
        assert go(c, h, a, b, now, whose_note="stays").status_code == 200 and draft(c, h, a) == normal


@pytest.mark.parametrize("before, said", [("No evidence of macular edema right eye.", "Macular edema right eye."), ("Last visit: glaucoma both eyes, worse.", "Glaucoma both eyes."),
                                          ("Refraction right eye +2.00.", "Refraction right eye -2.00."), ("Cell 1-2 right eye.", "Cell 12 right eye.")])
def test_words_that_only_look_as_if_they_stood_there_are_added(env, h, before, said):
    c = env["client"]
    a, b = pair(c, h)
    keep(c, h, b, before)
    assert go(c, h, a, b, said).status_code == 200 and kept(c, h, b)["words"] == f"{before}\n{said}"


@pytest.mark.parametrize("own", ["Allergic to sulfa.", "IOP 31 right eye.", "No drops today.", "Otto had a horseshoe tear in the left eye treated with laser two weeks ago."])
@pytest.mark.parametrize("at", range(6))
def test_a_sentence_only_the_note_holds_is_never_lost(env, h, own, at):
    c = env["client"]
    a, b = pair(c, h)
    parts = ["Vision 20/50 right eye.", "Lens clear both eyes.", "Discs OU cup to disc 0.8.", "Assessment: glaucoma both eyes.", "Plan: latanoprost at bedtime both eyes."]
    note(c, h, a, " ".join([*parts[:at], own, *parts[at:]]), [])
    her = " ".join(parts)
    assert of_note(c, h, a, her)["only"] == own
    r = go(c, h, a, b, her, whose_note="goes").json()
    assert r["note_gone"] and r["words"] == own == kept(c, h, a)["words"] and kept(c, h, b)["words"] == her


def test_the_quote_is_what_stands_in_the_text(env, h):
    c = env["client"]
    a, b = pair(c, h)
    old = keep(c, h, a, GLAUCOMA)
    go(c, h, a, b, GLAUCOMA)
    text = "Pupils round. " + " ".join(GLAUCOMA.split()[2:8]) + " and nothing else."
    m, = whose(c, h, a, text, old)
    assert text[m["at"]:].startswith(m["quote"]) and len(m["quote"].split()) == 6


def test_many_moves_later_the_first_one_still_counts(env, h):
    c = env["client"]
    a, b = pair(c, h)
    old = keep(c, h, a, GLAUCOMA)
    go(c, h, a, b, GLAUCOMA)
    for n in range(7):
        assert go(c, h, a, b, f"Finding number {n} was moved as well.").status_code == 200
    assert note(c, h, a, GLAUCOMA, [], known=old).status_code == 409


@pytest.mark.parametrize("text", ["OU OD. " * 2900, "eye " * 5000, "Lids normal both eyes. Cornea clear both eyes. " * 430, "no no. " * 14000])
def test_an_engine_that_repeats_itself_does_not_hold_the_visit(text):
    t0 = time.perf_counter()
    wrong_chart._made_of(text, text + " Next.", ""), wrong_chart._whose_note(text, "Pupils round. " + text[: len(text) // 2], 9), wrong_chart._without(text, text[7:]), wrong_chart._not_there(text, "Lids. " + text, [text[:9000]])
    assert time.perf_counter() - t0 < 1.5


class Window:
    """One browser window of a visit, as useSpokenWords.ts and useWrongChart.ts work."""

    def __init__(self, c, h, eid):
        self.c, self.h, self.eid = c, h, eid
        self.load()

    def load(self):
        k, e = kept(self.c, self.h, self.eid), self.c.get(f"/encounters/{self.eid}", headers=self.h["provider"]).json()
        d = next((n for n in reversed(e["notes"]) if n["kind"] == "ai_draft"), {"version": 0, "transcript": ""})
        self.made, self.ver, self.text = d["transcript"], d["version"], k["words"] or d["transcript"]
        self.rev = self.known = k["revision"]

    def said(self):
        return "" if self.text == self.made else self.text

    def request(self, what):
        P = self.h["provider"]
        if what == "save":
            body, text = {"words": self.said(), "expected_revision": self.rev, "known": self.known, "draft_version": self.ver}, self.text

            def done(r):
                if r.status_code == 200:
                    self.rev = r.json()["revision"]                   # `known` stays as it was when the page was loaded
                elif r.json()["detail"]["code"] == "newer_words" and not r.json()["detail"]["kept"]["words"]:
                    self.rev = r.json()["detail"]["kept"]["revision"]
            return lambda: self.c.put(f"/encounters/{self.eid}/spoken-words", headers=P, json=body), done
        body, text = {"transcript": self.text, "chart_ok": [], "known": self.known}, self.text

        def made(r):
            if r.status_code == 200:
                self.made, self.ver = text, r.json()["draft_version"]
        return lambda: self.c.post(f"/encounters/{self.eid}/process", headers=P, json=body), made


@pytest.mark.parametrize("seed", range(int(os.environ.get("WRONG_N", "10"))))
def test_two_windows_and_late_answers_never_leave_them_in_two_charts(env, h, seed):
    """Every visit is open in two windows. They dictate, save, make notes, move all or a part to any visit; saves and notes arrive late, answers get lost. Nothing that was moved stands in two charts, and nothing the server ever had is gone."""
    c, r = env["client"], random.Random(seed)
    eids = [visit(c, h, f)[0] for f in ("Otto", "Maria", "Nora")]
    windows, late, had, n = [Window(c, h, e) for e in eids for _ in range(2)], [], set(), 0
    found = lambda text: set(re.findall(r"Finding \w+ \w+ \w+ noted\.", text))      # noqa: E731
    word = lambda n: "".join(chr(97 + (n * k + n // 7 + k) % 26) for k in (3, 5, 7, 11, 17)) + chr(97 + n // 26) + chr(97 + n % 26)      # noqa: E731

    def stands():
        return {e: found(kept(c, h, e)["words"]) | found(draft(c, h, e)) for e in eids}

    def send(call, done, text, lost=False):
        x = call()
        assert x.status_code in (200, 409), x.text
        if x.status_code == 200:
            had.update(found(text))
        if not lost:
            done(x)

    for _ in range(40):
        w, what = r.choice(windows), r.choice(["say", "say", "save", "save", "note", "move", "part", "late", "late", "arrive", "arrive", "reload"])
        if what == "say":
            n += 1
            w.text = f"{w.text} Finding {word(3 * n)} {word(3 * n + 1)} {word(3 * n + 2)} noted.".strip()
        elif what == "save":
            send(*w.request("save"), w.said(), lost=r.random() < .2)
        elif what in ("note", "late") and w.text and (what == "late" or w.ver == Window(c, h, w.eid).ver and found(kept(c, h, w.eid)["words"]) <= found(w.text)):
            kind = "note" if what == "note" else r.choice(["save", "save", "note"])
            if kind == "note" and not found(draft(c, h, w.eid)) <= found(w.text):
                continue                                             # making the note anew without a word of the old one is another matter
            q = (*w.request(kind), w.text if kind == "note" else w.said())
            late.append((w, kind, q)) if what == "late" else send(*q)
        elif what == "arrive" and late:
            v, kind, q = late.pop(r.randrange(len(late)))
            if kind == "save" or found(draft(c, h, v.eid)) <= found(q[2]):
                send(*q, lost=True)
        elif what == "reload" and found(w.text) <= had:
            w.load()
        elif what in ("move", "part") and w.text:
            starts = [m.start() for m in re.finditer("Finding", w.text)]
            to, at = r.choice([e for e in eids if e != w.eid]), 0 if what == "move" else r.choice(starts)
            x = c.post(f"/encounters/{w.eid}/move", headers=h["provider"], json={"text": w.text, "start": at, "to": to, "expected_revision": w.rev, "known": w.known, "draft_version": w.ver, "note": "goes"})
            assert x.status_code in (200, 409), x.text
            if x.status_code == 200:
                had.update(found(w.text))
                w.load()
        at_ = stands()
        assert not any(at_[p] & at_[q] for p in eids for q in eids if p < q), (seed, what, at_)
        assert had <= set().union(*at_.values()), (seed, what, had - set().union(*at_.values()))


def test_moved_back_they_belong_here(env, h):
    c = env["client"]
    a, b = pair(c, h)
    for _ in range(2):
        assert go(c, h, a, b, GLAUCOMA).status_code == go(c, h, b, a, GLAUCOMA).status_code == 200
        assert kept(c, h, a)["words"] == GLAUCOMA and kept(c, h, b)["words"] == "" and whose(c, h, a, GLAUCOMA) == [] and whose(c, h, b, GLAUCOMA)
    assert note(c, h, a, GLAUCOMA, []).status_code == 200


@pytest.mark.parametrize("change", [("20/30", "20/25"), ("Lids normal both eyes. ", ""), ("1 year", "2 years"), ("Macula flat", "Macula is flat")])
def test_a_corrected_text_leaves_no_note_of_both_people(env, h, change):
    c = env["client"]
    a, b = pair(c, h)
    text = f"{EXAM} Next patient. {GLAUCOMA}"
    assert note(c, h, a, text).status_code == 200
    now = text.replace(*change)
    assert of_note(c, h, a, now, now.index("Next patient"))["note"] == "ask"      # the box does not begin with the note's words any more
    r = go(c, h, a, b, now, now.index("Next patient"), whose_note="goes").json()
    assert r["note_gone"] and draft(c, h, a) == "" and "glaucoma" not in json.dumps(c.get(f"/encounters/{a}", headers=h["provider"]).json()).lower()
    # and a note of his own part alone stays, although a word of it was corrected since
    a, b = pair(c, h)
    assert note(c, h, a, EXAM, []).status_code == 200
    r = go(c, h, a, b, now, now.index("Next patient")).json()
    assert not r["note_gone"] and draft(c, h, a) == EXAM and r["words"] == now[:now.index("Next patient")].strip()


@pytest.mark.parametrize("made, moved, rest, gone", [
    ("vision 20/40 right 20/60 left cornea right eye steepening assessment keratoconus both eyes plan return in six months", "vision 20/40 right 20/60 left cornea right eye steepening assessment keratoconus both eyes plan return in four months", "", True),
    (EXAM, GLAUCOMA, "", False),                                                                # the box was cleared, somebody else was dictated: his note stands
    (EXAM, EXAM.replace("cataract OS", "cataract OU"), "", True),
    (EXAM, EXAM, EXAM.replace("cataract OS", "cataract"), True),
    (EXAM, "Next patient. " + EXAM.replace("20/40", "20/50"), EXAM, False),                       # two people with nearly the same normal exam
    (EXAM + " Next patient.", "Next patient. " + GLAUCOMA, EXAM, True),
    ("Lens clear.", "Lens clear.", "", True)])
def test_which_notes_were_made_of_what_goes(made, moved, rest, gone):
    assert wrong_chart._made_of(made, moved, rest) is gone


def test_what_was_told_to_the_note_goes_with_it(env, h):
    """A sentence told to the assistant stands in no dictation: it would be gone with the note."""
    c, sulfa = env["client"], "She is allergic to sulfa."
    a, b = pair(c, h)
    n = note(c, h, a, GLAUCOMA, []).json()
    body = {"source_draft_version": 1, "expected_revision": 0, "request_id": str(uuid.uuid4()), "content": {k: n[k] for k in NOTE[1:]} | {"told": [sulfa]}}
    assert c.put(f"/encounters/{a}/physician-draft", headers=h["provider"], json=body).status_code == 200
    assert where(c, h, a, GLAUCOMA)["pressed"] == [sulfa]
    assert go(c, h, a, b, GLAUCOMA).status_code == 200 and kept(c, h, b)["words"] == f"{GLAUCOMA}\n{sulfa}"
    # when a part stays here, nobody knows whose it was: it stays, as words
    a, b = pair(c, h)
    text = f"{EXAM} {GLAUCOMA}"
    n = note(c, h, a, text, []).json()
    body |= {"request_id": str(uuid.uuid4()), "content": {k: n[k] for k in NOTE[1:]} | {"told": [sulfa]}}
    assert c.put(f"/encounters/{a}/physician-draft", headers=h["provider"], json=body).status_code == 200
    r = go(c, h, a, b, text, text.index("Discs")).json()
    assert r["words"] == f"{EXAM}\n{sulfa}" == kept(c, h, a)["words"] and sulfa not in kept(c, h, b)["words"]


def test_a_note_of_another_window_is_not_moved_unseen(env, h):
    c = env["client"]
    a, b = pair(c, h)
    n = note(c, h, a, GLAUCOMA, []).json()
    save(c, h, a, n)
    assert c.post(f"/encounters/{a}/add-words", headers=h["provider"], json={"transcript": GLAUCOMA + " Stop the timolol drops.", "draft_version": 1, "working_revision": 1}).status_code == 200
    body = {"text": GLAUCOMA, "to": b, "expected_revision": kept(c, h, a)["revision"], "draft_version": 1}
    r = c.post(f"/encounters/{a}/move", headers=h["provider"], json=body)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "newer_note" and "timolol" in draft(c, h, a) and not kept(c, h, b)["words"]
    assert c.post(f"/encounters/{a}/move", headers=h["provider"], json=body | {"text": draft(c, h, a), "draft_version": 2}).status_code == 200


def test_the_next_wrong_patient_is_asked_about_again(env, h):
    c = env["client"]
    a, b = pair(c, h)
    text = f"{OTTO} Next patient. {GARCIA}"
    assert go(c, h, a, b, text, text.index("Next patient")).status_code == 200
    box = kept(c, h, b)["words"]
    assert whose(c, h, b, box) == []
    assert [m["quote"] for m in whose(c, h, b, box + " Next patient. Vision 20/20 both eyes. Lens clear both eyes.")] == ["Next patient."]
    a, b = pair(c, h)
    assert go(c, h, a, b, GARCIA + " Wrong chart.").status_code == 200
    box = kept(c, h, b)["words"]
    assert whose(c, h, b, box) == [] and whose(c, h, b, box + " Lens OS 3+ NS. Wrong chart.")


def test_everything_done_on_this_chart_is_named(env, h):
    c, P = env["client"], h["provider"]
    p = visit(c, h)[1]
    old = c.post(f"/patients/{p}/medications", headers=h["technician"], json={"name": "timolol 0.5%", "eye": "OU", "sig": "BID"}).json()["med_id"]
    a = c.post("/encounters", headers=P, json={"patient_id": p}).json()["encounter_id"]
    assert c.put(f"/encounters/{a}/assistant-kept", headers=P, json={"kind": "reminder", "item": "ab" * 8, "text": "check the angle"}).status_code == 200
    assert c.post(f"/medications/{old}/stop", headers=P, json={"reason": "stopped, burning"}).status_code == 200
    assert c.post(f"/patients/{p}/asked", headers=P, json={"list": "allergies", "shown": []}).status_code == 201
    assert c.post(f"/encounters/{a}/prescriptions", headers=P, json={"kind": "contacts", "od": (cl := {"sph": -2.0, "bc": 8.6, "dia": 14.2}), "os": cl}).status_code == 201
    drop = c.post(f"/patients/{p}/medications", headers=h["technician"], json={"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"}).json()["med_id"]
    assert c.post(f"/medications/{drop}/use", headers=P, json={"kind": "not using", "words": "He stopped latanoprost himself", "seen": None, "encounter_id": a}).status_code == 200
    got = where(c, h, a, GARCIA)["entered"]
    assert {(x["kind"], x["text"]) for x in got} == {("use", "latanoprost 0.005%: \u201cHe stopped latanoprost himself\u201d"), ("lenses", "a contact lens prescription"), ("reminder", "check the angle"), ("off", "timolol 0.5% stopped"), ("asked", "allergies gone through with the patient")}


def test_words_that_were_moved_say_nothing_about_this_patient(env, h):
    c, P = env["client"], h["provider"]
    a, p = visit(c, h)
    b, _ = visit(c, h, "Maria", "Garcia", "1981-05-05")
    assert c.post(f"/patients/{p}/asked", headers=P, json={"list": "allergies", "shown": []}).status_code == 201
    asked = lambda: c.get(f"/encounters/{a}", headers=P).json()["context"]["asked"]["allergies"]      # noqa: E731
    was, text = asked(), "She is allergic to penicillin. " + GLAUCOMA
    note(c, h, a, text, [])
    assert asked() != was
    go(c, h, a, b, text)
    assert asked() == was


def test_a_conversation_can_be_recorded_where_a_note_was_moved_away(env, h, monkeypatch):
    c, P = env["client"], h["provider"]
    a, b = pair(c, h)
    note(c, h, a, GARCIA)
    assert go(c, h, a, b, GARCIA).status_code == 200
    monkeypatch.setenv("AMBIENT_ENABLED", "1")
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    sid = start(c, P, a).json()["session_id"]
    feed(c, P, sid, ROUTINE)
    act(c, P, sid, "stop")
    assert finalize(c, P, sid).status_code in (200, 201)


def test_what_was_moved_away_is_forgotten_when_the_visit_closes_and_after_a_day(env, h):
    c = env["client"]
    a, b = pair(c, h)
    go(c, h, a, b, GLAUCOMA)
    away = lambda e: owner_rows(env, "SELECT away IS NOT NULL AS x, away::text LIKE '%%glaucoma%%' AS plain FROM spoken_words WHERE encounter_id = %s", e)[0]      # noqa: E731
    assert away(a) == {"x": True, "plain": False}
    n = note(c, h, a, EXAM, []).json()
    signed = sign_confirming(c, h["provider"], a, {k: n[k] for k in NOTE})
    assert signed.status_code == 200, signed.text
    assert not away(a)["x"]
    a, b = pair(c, h)
    go(c, h, a, b, GLAUCOMA)
    keep(c, h, a, OTTO)
    with psycopg.connect(env["owner"]) as o:
        o.execute("ALTER TABLE spoken_words DISABLE TRIGGER USER")
        o.execute("UPDATE spoken_words SET away_at = away_at - interval '25 hours' WHERE encounter_id = %s", (a,))
        o.execute("ALTER TABLE spoken_words ENABLE TRIGGER USER")
        o.commit()
        assert whose(c, h, a, GLAUCOMA) == []
        o.execute("SELECT spoken_words_purge()")
    assert not away(a)["x"] and kept(c, h, a)["words"] == OTTO
