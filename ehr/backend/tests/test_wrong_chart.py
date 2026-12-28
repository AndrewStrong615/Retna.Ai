"""Dictated into the wrong chart (migration 063, app/wrong_chart.py): what is said about the person is compared with the chart before a note is made, and one press moves the
words, whole, to the right visit: never in two charts, never in none. Real PostgreSQL, invented patients only."""
import datetime as dt
import glob
import json
import os
import random
import re
import uuid

import psycopg
import pytest

from app import scribe, spoken_words, wrong_chart
from tests.test_ambient_ehr import KEY, second_provider, start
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


def go(c, h, a, b, text, start=0, rev=None, **headers):
    return c.post(f"/encounters/{a}/move", headers=h["provider"] | headers, json={"text": text, "start": start, "to": b, "expected_revision": kept(c, h, a)["revision"] if rev is None else rev})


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
    assert sorted(r.status_code for r in rs) == [200, 409] and kept(c, h, b)["words"] == GARCIA and kept(c, h, a)["words"] == ""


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
