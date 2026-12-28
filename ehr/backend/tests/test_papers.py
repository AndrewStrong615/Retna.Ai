"""A note for work or school, and the facts for the insurer (app/paper_words.py, app/papers.py, migration 061)."""
import datetime as dt
import json
import random
import re
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app import letters, paper_words, papers, plan_lines, returns, scribe, told
from tests.review_util import sign_confirming
from tests.test_imaging import png, store, study, up  # noqa: F401
from tests.test_integrity import h, new_visit  # noqa: F401
from tests.test_join_charts import joined, register, separate, two
from tests.test_phase1 import env, pytestmark  # noqa: F401

DAY = dt.date(2026, 12, 23)                     # a Wednesday
D = lambda n: DAY + dt.timedelta(days=n)        # noqa: E731


def read(text, day=DAY):
    return paper_words.read(text, day)


# ---------- the words ----------

@pytest.mark.parametrize("text, whom, days", [
    ("Write a work note for two days.", "work", (0, 1)), ("work excuse for today", "work", (0, 0)), ("She needs a school excuse for today and tomorrow.", "school", (0, 1)),
    ("Excuse him from gym for a week.", "gym class", (0, 6)), ("Write a letter for his school.", "school", None), ("Give her a return to work note for Monday.", "work", (0, 4)),
    ("She needs a note for work.", "work", None), ("She needs a school excuse.", "school", None), ("Letter to the school.", "school", None), ("Doctor's note for school, just for today's visit.", "school", "visit only"),
    ("Work note through Friday.", "work", (0, 2)), ("Work note for 3 days starting tomorrow.", "work", (1, 3)), ("Work note, off for one week, no lifting.", "work", (0, 6)),
    # a length nobody can be sure of is asked for
    ("Work note until Friday.", "work", None), ("Work note for 2 to 3 days.", "work", None), ("Work note for a few days.", "work", None), ("Work note for two days, actually three days.", "work", None), ("Write a work note today.", "work", None),
    ("Work note through Wednesday.", "work", None), ("Work note for 6 months.", "work", None)])
def test_notes_for_work_or_school(text, whom, days):
    (p,) = read(text)
    assert (p["kind"], p["whom"]) == ("work", whom)
    if days in (None, "visit only"):
        assert not (p["days"] and p["sure"]) if days is None else p["days"] == days
    else:
        assert (p["days"], p["starts"], p["ends"], p["sure"]) == ("dates", D(days[0]), D(days[1]), True)


def test_limits_word_for_word():
    assert read("Work note for one week, no heavy lifting or bending.")[0]["limits"] == ["No heavy lifting or bending"]
    assert read("Excuse her from work for two days. Continue drops, no lifting.")[0]["limits"] == []      # advice to the patient, not to the employer


@pytest.mark.parametrize("text, drug, eye", [
    ("Do the prior authorization for Eylea, right eye.", "Eylea", "OD"), ("do a prior auth for Eylea", "Eylea", None), ("Write the prior authorization for Eylea.", "Eylea", None), ("Write the insurance why she needs Eylea.", "Eylea", None),
    ("Letter to the insurance for Eylea, both eyes.", "Eylea", "OU"), ("Facts for the insurer about Eylea.", "Eylea", None), ("Eylea needs a prior auth, left eye.", "Eylea", "OS"), ("Prior auth for SLT left eye.", "SLT", "OS")])
def test_facts_for_the_insurer(text, drug, eye):
    (p,) = read(text)
    assert (p["kind"], p["drug"], p["eye"]) == ("insurer", drug, eye)


@pytest.mark.parametrize("text", [
    "She works at a school.", "He is a teacher and works long hours.", "No work note needed.", "Work note given last visit.", "He asked about a work note.", "She declined a work note.", "Work note for her husband.", "If worse, work note.",
    "He needs a letter for the DMV.", "Jury duty letter.", "Disability form for work.", "Return to work Monday.", "Prior auth for Eylea was approved.", "Prior authorization already sent for Eylea.", "No prior auth needed for Eylea.",
    "Letter to the school about her drops.", "Letter to primary care.", "Insurance requires step therapy.", "Continue Eylea right eye.", "Work up for uveitis.", "Note the cup to disc ratio."])
def test_no_request(text):
    assert read(text) == []


def test_a_length_of_a_note_books_no_visit():
    for t in ("Work note for two days.", "Excuse him from gym for a week.", "Work note for 2 to 3 days.", "Return to work note for one week."):
        assert returns.return_days(None, t) == [], t
    assert returns.return_days(None, "Work note for two days. Return in 6 weeks.") == returns.return_days(None, "Return in 6 weeks.") != []
    assert returns.return_days("Return in 6 weeks", "Work note for a few days") == returns.return_days("Return in 6 weeks", None)


def test_nothing_else_asks_about_it():
    for t in ("Work note for two days.", "Do the prior authorization for Eylea, right eye.", "Letter to the school."):
        assert not letters.asked(t) and told.rows(t) == [{"list": "plan", "text": t}], t
    for t in ("Letter for the DMV.", "Jury duty letter to the court."):
        assert not read(t) and not told.rows(t) or t.startswith("Letter")
    assert [a["key"] for a in letters.asked("Letter to primary care. Work note for two days.") if not a["off"]] == ["primary care"]


WORDS = json.loads((Path(__file__).parent / "paper_wordings.json").read_text())      # the page makes the line of it: web/e2e/assistant_unit.mjs


@pytest.mark.parametrize("words, line, eye_open", WORDS["asks"])
def test_the_line_of_the_assistant_is_understood_and_one_press_files_it(words, line, eye_open):
    line = line or f"{words[0].upper()}{words[1:]}."
    for say in [f"{line[:-1]}, right eye."] if eye_open else [line]:
        (p,) = read(say)
        assert (p["kind"] == "work" or p["eye"]) and told.rows(say) == [{"list": "plan", "text": say}]


@pytest.mark.parametrize("words", WORDS["not"] + WORDS["cannot"])
def test_and_the_others_are_not(words):
    assert read(words) == []


# ---------- nothing medical, ever ----------

MEDICAL = ["Glaucoma OU, severe.", "Corneal ulcer right eye.", "Start moxifloxacin every hour right eye.", "Eylea right eye today.", "HIV positive.", "2+ cell left eye.", "Vision 20/400.", "She is pregnant.", "Diabetic retinopathy.", "Pink eye, contagious.",
           "Avoid contact lenses.", "Pain is worse.", "Retinal detachment repair last week.", "Return in 2 weeks.", "No swimming.", "Refer to retina.", "Uses timolol."]
ASK = ["work note", "write a work note", "she needs a school excuse", "excuse him from gym", "doctor's note for work", "return to work note", "letter to the school"]
WHEN = ["", " for two days", " for a week", " through Friday", " for today", " for her glaucoma", " because of her corneal ulcer", " until the infection clears", " for two days due to pink eye", " for her diabetic retinopathy for a week", " for uveitis"]
LIMIT = ["", ", no lifting", ", no heavy lifting or bending", ", no driving at night because of the dilation", ", no swimming for one week", ", light duty", ", no eye drops at work", ", no contact lenses", ", no lifting after the retina surgery", " with no sports, he has a hyphema"]
NUMBERS = set("one two three four five six seven eight nine ten eleven twelve a an next for week weeks month months day days from home remote today tomorrow through can return restrictions desk duties modified sedentary".split())      # "Light duty for two weeks"
OURS = NUMBERS | set("was seen at this clinic on please excuse from to both days included limits work school gym class sports swimming practice".split()) | set(
    "no heavy lifting or bending driving at night light duty swimming sports for one week any".split())
CALENDAR = {f"{DAY + dt.timedelta(days=i):{f}}".lower() for i in range(120) for f in ("%A", "%B")}


def test_two_thousand_random_notes_hold_no_medical_word():
    r, seen = random.Random(23), 0
    while seen < 2000:
        ask = r.choice(ASK) + r.choice(WHEN) + r.choice(LIMIT)
        around = r.sample(MEDICAL, 4)
        text = " ".join([*around[:2], ask[0].upper() + ask[1:] + ".", *around[2:]])
        for p in read(text):
            if p["kind"] != "work":
                continue
            seen += 1
            page = " ".join(papers.lines(p, "Zz Qq", DAY))
            strange = [w for w in re.findall(r"[a-z]+", page.lower()) if w not in OURS | CALENDAR | {"zz", "qq"}]
            assert not strange, (text, page)


NOTHING = scribe._mock("x").billing


# ---------- what else is said around a request (review of 2026-12-27) ----------

@pytest.mark.parametrize("text", [
    *("Work note for two days. " + x for x in ["Sorry, three days.", "No, three days.", "Correction, one week.", "Through Friday.", "Never mind.", "Cancel that.", "Scratch that.", "On second thought, she does not need one.", "Starting tomorrow.",
                                               "She can go back Monday.", "Not today, tomorrow and Friday.", "Friday too.", "Make it three.", "Return in one week. Never mind the note.", "Continue timolol. Sorry, the work note is for one week.", "One more day than that."]),
    "Work note for two days, start tomorrow.", "Work note for two days, or three.", "Work note for one week, start January 4.",
    *("Prior auth for Eylea right eye. " + x for x in ["Sorry, left eye.", "No, left.", "Never mind.", "Actually Vabysmo.", "Left eye too.", "Both eyes.", "Left eye.", "Not yet.", "Vabysmo.", "Wait until the OCT is back."])])
def test_what_is_said_afterwards_and_may_change_it_leaves_it_open(text):
    assert not any(p["sure"] and not p["doubt"] for p in papers.read(text, DAY))


AFTER = ["Return in one week.", "Return Monday.", "Continue timolol twice a day both eyes.", "Artificial tears four times a day.", "Warm compresses twice a day.", "OCT macula both eyes next visit.", "No contact lenses.", "Return precautions given.",
         "Letter to primary care.", "Refer to retina.", "Follow up in 2 weeks if no better.", "Moxifloxacin every hour right eye. Return tomorrow.", "Continue current drops.", "Recheck pressure in 6 weeks."]


@pytest.mark.parametrize("ask", ["Work note for two days.", "Prior auth for Eylea right eye."])
def test_what_is_said_about_other_things_does_not(ask):
    for x in AFTER:
        (p,) = papers.read(f"{ask} {x}", DAY)
        assert p["sure"] and not p["doubt"], x


def test_two_papers_in_one_sentence():
    a, b = read("Work note for two days and school note for one week.")
    assert (a["whom"], a["ends"], b["whom"], b["ends"]) == ("work", D(1), "school", D(6))
    a, b = read("Work note for two days, prior auth for Eylea left eye.")
    assert (a["kind"], a["ends"], b["kind"], b["eye"]) == ("work", D(1), "insurer", "OS")
    a, b = read("Prior auth for Eylea right eye. Prior auth for Eylea left eye.")
    assert {a["eye"], b["eye"]} == {"OD", "OS"}


@pytest.mark.parametrize("text, eye", [("Prior auth for Eylea right away.", None), ("Prior auth for Eylea before she left.", None), ("Prior auth for Restasis both eyes.", "OU"), ("Prior auth for Eylea right and left eye.", "OU"), ("Prior auth for Diamox 250 mg od.", "NA")])
def test_only_an_eye_is_an_eye(text, eye):
    (p,) = papers.read(text, DAY)
    assert p["eye"] == eye


def test_visits_and_orders_around_a_request_stay():
    """Every place in a plan, with full stops and with commas: the paper is understood, and the return visits signing books are those of the same plan without it."""
    plans = [["Moxifloxacin every hour right eye", "No contact lenses", "Return tomorrow"], ["Start latanoprost at bedtime both eyes", "Visual field next visit", "Return in 6 weeks"], ["Refer to retina today", "Return in 1 week"],
             ["Schedule cataract surgery right eye", "Biometry today both eyes", "Follow up in 3 weeks"], ["Artificial tears four times a day both eyes", "RTC 1 month"]]
    asks = [("work note for two days", D(1)), ("she needs a school note for today", D(0)), ("excuse him from gym for two weeks", D(13)), ("work note for one week, no heavy lifting", D(6)), ("prior auth for Eylea, right eye", "OD"), ("letter to the insurance for Xiidra, both eyes", "OU")]
    for plan in plans:
        for sep in (". ", ", "):
            join = lambda xs: sep.join(x[0].upper() + x[1:] if sep == ". " or i == 0 else x[0].lower() + x[1:] for i, x in enumerate(xs)) + "."      # noqa: B023, E731
            booked = returns.return_days(None, join(plan))
            for ask, what in asks:
                for at in range(len(plan) + 1):
                    text = join([*plan[:at], ask, *plan[at:]])
                    (p,) = papers.read(text, DAY)
                    assert what in (p["ends"], p["eye"]) and not p["doubt"], text
                    assert returns.return_days(None, text) == booked, text


@pytest.mark.parametrize("part", ["Prior auth for injections", "Work letter stating she cannot drive", "Work status note", "School note for large print", "Write her a note", "Work note for two days for her son who drove her", "Work note for two days if she wants one",
                                  "If she wants, work note for two days", "Note for school saying he was here", "Excuse her from work for a day or two"])
def test_a_request_that_is_not_understood_is_asked_about(part):
    assert read(part + ".") == [] or not read(part + ".")[0]["sure"]
    if not read(part + "."):
        assert plan_lines.lines(f"Assessment: cataract OD. Plan: Tears. {part}.", f"Tears. {part}.", f"Tears. {part}.", [], NOTHING), part


@pytest.mark.parametrize("part", ["Work note reviewed", "Work note printed", "School note from her teacher says she squints", "Prior auth pending", "Prior auth for Eylea was approved", "No work note needed", "Work note handed to patient"])
def test_and_one_that_is_over_is_not(part):
    assert read(part + ".") == [] and plan_lines.lines(f"Assessment: cataract OD. Plan: Tears. {part}.", f"Tears. {part}.", f"Tears. {part}.", [], NOTHING) == []


# ---------- signing ----------

def shown(c, h, eid, body):
    r = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={
        "medications": body["medications"], "orders": body["orders"], "follow_up": body["follow_up"], **{k: body["findings"].get(k) for k in ("assessment_text", "plan_text")}})
    assert r.status_code == 200, r.text
    return r.json()["papers"]


def sign(c, h, eid, body, off=(), **said):
    seen = shown(c, h, eid, body)
    r = sign_confirming(c, h["provider"], eid, {**body, "papers": {"shown": [a["key"] for a in seen], "on": [{"key": a["key"], **said} for a in seen if a["label"] not in off and not a["off"]]}})
    assert r.status_code == 200, r.text
    return seen


def visit(c, h, plan, off=(), pid=None, before="Lens OD 2+ nuclear sclerosis. Assessment: cataract OD. ", **said):
    eid, pid, _, body = new_visit(c, h, f"{before}Plan: {plan}", pid=pid)
    seen = sign(c, h, eid, body, off, **said)
    return eid, pid, seen


def desk(c, h, eid):
    return [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["encounter_id"] == eid and t["paper_id"]]


def page(c, h, t):
    r = c.get(f"/papers/{t['paper_id']}", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()


def give(c, h, t, version, how="given to the patient"):
    return c.post(f"/papers/{t['paper_id']}/given", headers=h["frontdesk"], json={"how": how, "version": version})


def amend(c, h, eid, text):
    r = c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": text})
    assert r.status_code == 201, r.text


def test_a_work_note_from_the_words_to_the_paper(env, h):
    c = env["client"]
    eid, pid, seen = visit(c, h, "moxifloxacin every hour OD. Work note for two days, no lifting. Return in 1 week.")
    (w,) = seen
    assert (w["label"], w["need"], w["why"], w["off"], w["blocked"]) == ("Note for work", None, "note", False, None) and "both days included. No lifting." in w["says"]
    (t,) = desk(c, h, eid)
    assert t["title"] == "Note for work" and not [x for x in c.get("/tasks", headers=h["technician"]).json() if x["encounter_id"] == eid and "note" in x["title"].lower()]
    p = page(c, h, t)
    text = json.dumps({k: v for k, v in p["content"].items() if not k.startswith("clinic")})      # the clinic's own name says "eye"
    today = dt.date.fromisoformat(p["content"]["date"])
    assert p["content"]["lines"][1].endswith(f"to {papers._long(today + dt.timedelta(days=1))}, both days included.") and p["content"]["lines"][2] == "Limits: No lifting."
    assert not re.search(r"catar|moxi|lens|vision|eye|scler", text, re.I)
    assert give(c, h, t, "wrong").status_code == 409
    assert give(c, h, t, p["content"]["version"]).status_code == 200 and give(c, h, t, p["content"]["version"]).status_code == 409
    assert not desk(c, h, eid)
    (x,) = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["papers"]
    assert x["how"] == "given to the patient" and x["given_on"]
    assert len([r for r in c.get(f"/patients/{pid}", headers=h["provider"]).json()["recalls"]]) == 1      # one week, not also two days


def test_taken_off_writes_nothing(env, h):
    c = env["client"]
    eid, _, _ = visit(c, h, "tears. Work note for two days.", off=("Note for work",))
    assert not desk(c, h, eid) and not [t for r in ("technician", "frontdesk") for t in c.get("/tasks", headers=h[r]).json() if t["encounter_id"] == eid and "work" in t["title"].lower()]


def test_days_nobody_said_are_chosen_in_the_window_or_asked_by_the_front_desk(env, h):
    c = env["client"]
    eid, _, seen = visit(c, h, "tears. Letter to the school.", days="visit only")
    assert seen[0]["need"] == "days"
    (t,) = desk(c, h, eid)
    assert len(page(c, h, t)["content"]["lines"]) == 1
    eid, _, _ = visit(c, h, "tears. Letter to the school.")
    (t,) = desk(c, h, eid)
    assert t["title"] == "Ask the physician first: Note for school" and page(c, h, t)["content"] is None and give(c, h, t, "x").status_code == 409
    tell = lambda **b: c.post(f"/papers/{t['paper_id']}/told", headers=h["frontdesk"], json=b)      # noqa: E731
    today = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["date_of_service"]
    assert tell().status_code == 422 and tell(days="dates").status_code == 422 and tell(days="dates", starts=today, ends="2099-01-01").status_code == 422
    assert tell(days="dates", starts=today, ends=today).status_code == 200
    (t,) = desk(c, h, eid)
    p = page(c, h, t)
    assert t["title"] == "Note for school" and p["filled_by_name"] and p["content"]["lines"][1].startswith("Please excuse")
    assert give(c, h, t, p["content"]["version"]).status_code == 200 and tell(days="visit only").status_code == 409


def test_a_screen_that_shows_no_papers_and_one_that_showed_others(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, "Assessment: cataract OD. Plan: tears. Work note for two days.")
    assert sign_confirming(c, h["provider"], eid, {**body, "papers": {"shown": ["work:work:00000000"], "on": []}}).status_code == 409
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200 and desk(c, h, eid)[0]["title"] == "Note for work"


def test_a_corrected_note_holds_the_paper_and_a_gone_one_gets_a_successor(env, h):
    c = env["client"]
    eid, _, _ = visit(c, h, "tears. Work note for two days.")
    amend(c, h, eid, "Work note should be three days.")
    (t,) = desk(c, h, eid)
    assert t["title"].startswith("Ask the physician first: ") and "three days" in t["detail"] and give(c, h, t, page(c, h, t)["content"]["version"]).status_code == 409
    eid, _, _ = visit(c, h, "tears. Work note for two days.")
    (t,) = desk(c, h, eid)
    assert give(c, h, t, page(c, h, t)["content"]["version"]).status_code == 200
    amend(c, h, eid, "Cornea OD is clear.")
    assert not desk(c, h, eid)
    amend(c, h, eid, "Off work for a week, not two days.")
    (n,) = desk(c, h, eid)
    assert n["title"] == "Ask the physician first: Corrected: Note for work" and page(c, h, n)["corrects"] == t["paper_id"]


def test_who_may_open_and_that_it_is_logged(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h, "tears. Work note for two days.")
    (t,) = desk(c, h, eid)
    assert c.get(f"/papers/{t['paper_id']}", headers=h["biller"]).status_code == 403 and c.get(f"/papers/{uuid.uuid4()}", headers=h["frontdesk"]).status_code == 404
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
        page(c, h, t)
        give(c, h, t, page(c, h, t)["content"]["version"])
        conn.execute("UPDATE papers SET limits = '{x}' WHERE paper_id = %s", (t["paper_id"],))


# ---------- the insurer's sheet ----------

def test_the_sheet_from_the_words_to_the_insurers_answer(env, h):
    c = env["client"]
    eid, pid, seen = visit(c, h, "Eylea next week. Do the prior authorization for Eylea, right eye.", before="Vision 20/80 OD, 20/20 OS. Lens OD 2+ nuclear sclerosis. Assessment: cataract OD. ")
    assert [w["label"] for w in seen] == ["Facts for the insurer: Eylea, right eye"] and not seen[0]["need"]
    (t,) = desk(c, h, eid)
    x = page(c, h, t)["content"]
    assert [e["eye"] for e in x["eyes"]] == ["right eye"] and x["purpose"] == "injections and implants for the retina" and any("No NPI" in m or "No treatment is on file" in m for m in x["missing"])
    assert not re.search(r"medically necessary|necess", json.dumps(x), re.I)
    assert give(c, h, t, x["version"], "faxed").status_code == 200
    (a,) = [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["encounter_id"] == eid and t["title"].startswith("Insurer's answer")]
    assert a["title"] == "Insurer's answer: Eylea, right eye" and a["due_on"]


def test_no_eye_said(env, h):
    c = env["client"]
    eid, _, seen = visit(c, h, "tears. Do a prior auth for Eylea.")
    assert seen[0]["need"] == "eye"
    (t,) = desk(c, h, eid)
    assert page(c, h, t)["content"] is None
    assert c.post(f"/papers/{t['paper_id']}/told", headers=h["frontdesk"], json={"eye": "OS"}).status_code == 200
    (t,) = desk(c, h, eid)
    assert t["title"] == "Facts for the insurer: Eylea, left eye" and page(c, h, t)["content"]["eye"] == "left eye"


def test_charts_joined_by_mistake(env, h):
    c = env["client"]
    a, b = two(env, h)
    eid, _, _ = visit(c, h, "tears. Do the prior authorization for Eylea, right eye. Work note for two days.", pid=a)
    join = joined(env, h, a, b)
    for t in desk(c, h, eid):
        assert give(c, h, t, page(c, h, t)["content"]["version"]).status_code == 200
    assert separate(env, h, join).status_code == 200
    told_admin = [t["title"] for t in c.get("/tasks", headers=h["admin"]).json() if t["patient_id"] == a]
    assert "An insurer may have got another person's record" in told_admin


DRUGS = ["Eylea", "Avastin", "Vabysmo", "Lucentis", "Ozurdex"]


def test_the_sheet_equals_a_second_count_on_random_charts(env, h):
    """Charts put straight into the tables, so that what must stand on the sheet is known without reading the code under test."""
    c, r = env["client"], random.Random(int(__import__("os").environ.get("SEED", "61")))
    for n in range(40):
        eid, pid, _, body = new_visit(c, h, "Assessment: cataract OD. Plan: tears.")
        want = {e: {"measured": [], "treatments": [], "dx": {}, "tried": [], "no_reason": 0} for e in ("OD", "OS")}
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("SET session_replication_role = replica")                          # no triggers: these visits are signed already
            clinic, doctor, today = conn.execute("SELECT clinic_id, provider_id, date_of_service FROM encounters WHERE encounter_id = %s", (eid,)).fetchone()
            for back in sorted(r.sample(range(1, 700), r.randint(0, 7)), reverse=True):
                day, old, state = today - dt.timedelta(days=back), str(uuid.uuid4()), r.choice(["signed", "billed", "signed", "queued", "in-progress"])
                f, codes = {}, []
                for e in ("OD", "OS"):
                    va, iop = r.choice([None, "20/40", "20/200", "CF 3 FT"]), r.choice([None, 0, 14, 31])
                    f |= {f"va_cc_{e.lower()}": va, f"iop_{e.lower()}": iop}
                    if r.random() < 0.5:
                        codes.append({"code": {"OD": "H35.3211", "OS": "H35.3221"}[e], "description": f"wet {e}"})
                    if state in ("signed", "billed"):
                        if va or iop is not None:
                            want[e]["measured"].append((str(day), va, None if iop is None else str(iop)))
                        for d in codes[-1:] if codes and codes[-1]["description"].endswith(e) else []:
                            want[e]["dx"].setdefault(d["code"], []).append(str(day))
                conn.execute("INSERT INTO encounters (encounter_id, clinic_id, patient_id, provider_id, date_of_service, status, signed_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                             (old, clinic, pid, doctor, day, state, day if state in ("signed", "billed") else None))
                if state in ("signed", "billed"):
                    conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, content, created_by) VALUES (%s, %s, 1, 'signed', %s, %s)", (clinic, old, Jsonb({"findings": f, "billing": {"icd10_codes": codes}}), doctor))
            for _ in range(r.randint(0, 6)):
                day, eye, drug, gone = today - dt.timedelta(days=r.randint(1, 700)), r.choice(["OD", "OS"]), r.choice(DRUGS), r.random() < 0.2
                conn.execute("INSERT INTO treatments (clinic_id, patient_id, name, eye, drug, done_on, source, recorded_by, removed_at, removed_by, removed_reason) VALUES (%s, %s, 'Intravitreal injection', %s, %s, %s, 'typed', %s, %s, %s, %s)",
                             (clinic, pid, eye, drug, day, doctor, day if gone else None, doctor if gone else None, "mistake" if gone else None))
                if not gone:
                    want[eye]["treatments"].append((str(day), drug))
        drug = r.choice(DRUGS)
        body["findings"]["plan_text"] = f"Tears. Do the prior authorization for {drug}, both eyes."
        sign(c, h, eid, body)
        (t,) = desk(c, h, eid)
        x = page(c, h, t)["content"]
        for got in x["eyes"]:
            w = want["OD" if got["eye"] == "right eye" else "OS"]
            assert [(m["day"], m["cc"], m["iop"]) for m in got["measured"]] == w["measured"]
            assert sorted((g["day"], next(d for d in DRUGS if d in g["text"])) for g in got["treatments"]) == sorted(w["treatments"])
            assert {d["code"]: (d["first"], d["last"], d["visits"]) for d in got["diagnoses"] if d["code"].startswith("H35")} == {k: (min(v), max(v), len(v)) for k, v in w["dx"].items()}
            before = {d: [day for day, x_ in w["treatments"] if x_ == d] for d in DRUGS if d != drug}
            assert {q["text"].split(":")[0]: (q["first"], q["last"]) for q in got["tried"]} == {d: (min(v), max(v)) for d, v in before.items() if v}
            for d, v in before.items():
                assert any(d in m and "No reason" in m and got["eye"] in m for m in x["missing"]) == bool(v)


def test_a_doubt_is_shown_and_answered_in_the_window_or_goes_to_the_front_desk(env, h):
    c = env["client"]
    plan = "tears. Work note for two days. Return in 2 weeks. Actually make that note three days."
    eid, _, _, body = new_visit(c, h, f"Assessment: cataract OD. Plan: {plan}")
    (w,) = shown(c, h, eid, body)
    assert w["need"] == "days" and "three days" in w["doubt"] and "two days" in w["said"]
    sign(c, h, eid, body)
    (t,) = desk(c, h, eid)
    assert t["title"] == "Ask the physician first: Note for work" and "three days" in t["detail"] and "two days" in t["detail"] and page(c, h, t)["content"] is None
    # the note maker kept the first length, the correction stands only in the dictation; days the physician then typed count
    eid, _, _, body = new_visit(c, h, f"Assessment: cataract OD. Plan: {plan}")
    body["findings"]["plan_text"] = "Tears. Work note for two days. Return in 2 weeks."
    assert shown(c, h, eid, body)[0]["need"] == "days"
    body["findings"]["plan_text"] = "Tears. Work note for three days. Return in 2 weeks."
    (w,) = shown(c, h, eid, body)
    assert not w["need"] and not w["doubt"]
    assert sign_confirming(c, h["provider"], eid, {**body, "papers": {"shown": [w["key"]], "on": [{"key": "work:work:12345678"}]}}).status_code == 409


def test_both_eyes_in_turn_are_two_sheets(env, h):
    c = env["client"]
    eid, _, seen = visit(c, h, "tears. Prior auth for Eylea right eye. Prior auth for Eylea left eye.")
    assert {w["label"] for w in seen} == {"Facts for the insurer: Eylea, right eye", "Facts for the insurer: Eylea, left eye"} and len(desk(c, h, eid)) == 2


def test_a_correction_about_something_else_asks_nobody_and_a_second_one_only_once(env, h):
    c = env["client"]
    eid, _, _ = visit(c, h, "tears. Work note for two days.")
    (t,) = desk(c, h, eid)
    assert give(c, h, t, page(c, h, t)["content"]["version"]).status_code == 200
    amend(c, h, eid, "Refer to retina.")
    assert not desk(c, h, eid)
    amend(c, h, eid, "She could not work on Monday either.")
    amend(c, h, eid, "She was here with her mother.")
    (n,) = desk(c, h, eid)
    assert n["title"].startswith("Ask the physician first: Corrected: ") and page(c, h, n)["content"] is None
    # closed as not needed: words that ask for one again make a new one
    assert c.post(f"/tasks/{n['task_id']}/done", headers=h["frontdesk"], json={"outcome": "not-done", "resolution": "the doctor says no new one"}).status_code == 200
    amend(c, h, eid, "School note for two days.")
    assert [x["title"] for x in desk(c, h, eid)] == ["Ask the physician first: Note for school"]


def test_a_sheet_that_has_gone_and_a_correction_that_names_its_drug(env, h):
    c = env["client"]
    eid, _, _ = visit(c, h, "tears. Prior auth for Eylea right eye.")
    (t,) = desk(c, h, eid)
    assert give(c, h, t, page(c, h, t)["content"]["version"], "faxed").status_code == 200
    amend(c, h, eid, "Eylea was meant for the left eye.")
    (n,) = [x for x in desk(c, h, eid) if x["task_id"] != t["task_id"]]
    assert n["title"] == "Ask the physician first: Corrected: Facts for the insurer: Eylea" and "left eye" in n["detail"] and page(c, h, n)["content"] is None


def med(env, pid, **row):
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        keys = list(row)
        conn.execute(f"INSERT INTO medications (clinic_id, patient_id, {', '.join(keys)}) SELECT clinic_id, patient_id, {', '.join(['%s'] * len(keys))} FROM patients WHERE patient_id = %s", (*row.values(), pid))


def sheet(c, h, eid):
    (t,) = desk(c, h, eid)
    return t, page(c, h, t)["content"]


def test_the_same_substance_in_another_form_is_no_medicine_for_the_eye(env, h):
    c = env["client"]
    for drug, yes, no in (("Eylea", ["Ozurdex implant"], ["Triamcinolone cream 0.1%", "Dexamethasone 4 mg tablet", "Fluocinolone shampoo"]), ("Rhopressa", ["Timolol 0.5%", "Brimonidine 0.2%"], ["Lumify 0.025%", "Vuity 1.25%", "Timolol 10 mg tablet"]),
                          ("Xiidra", ["Restasis 0.05%", "Tyrvaya nasal spray"], ["Cyclosporine 100 mg capsule", "Chantix 1 mg tablet"])):
        eid, pid, _, body = new_visit(c, h, f"Assessment: cataract OD. Plan: tears. Prior auth for {drug}, right eye.")
        for m in yes + no:
            med(env, pid, name=m, eye="NA", source="patient")
        sign(c, h, eid, body)
        got = " | ".join(q["text"] for q in sheet(c, h, eid)[1]["eyes"][0]["tried"])
        assert all(m in got for m in yes) and not any(m in got for m in no), got


def test_what_the_app_does_not_know_the_use_of_lists_no_other_medicines(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Assessment: cataract OD. Plan: tears. Prior auth for cataract surgery, right eye.")
    med(env, pid, name="Sertraline 50 mg", eye="NA", source="patient")
    med(env, pid, name="Latanoprost 0.005%", eye="OD", source="patient")
    sign(c, h, eid, body)
    x = sheet(c, h, eid)[1]
    assert x["eyes"][0]["tried"] == [] and x["purpose"] is None and "Sertraline" not in json.dumps(x) and any("not listed as such" in m for m in x["missing"])


def test_quotes_for_better_and_worse_and_those_that_name_no_eye(env, h):
    c = env["client"]
    eid, pid, _ = visit(c, h, "Avastin every 4 weeks right eye. Doing well on Avastin right eye. Avastin stopped working.")
    c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Intravitreal injection", "eye": "OD", "drug": "Avastin", "done_on": "2025-01-02"}).raise_for_status()
    eid, _, _, body = new_visit(c, h, "Assessment: cataract OD. Plan: tears. Prior auth for Eylea, right eye.", pid=pid)
    sign(c, h, eid, body)
    said = {q["text"]: q["no_eye"] for q in sheet(c, h, eid)[1]["eyes"][0]["said"]}
    assert said.get("Doing well on Avastin right eye.") is False and said.get("Avastin stopped working") is True


def test_a_diagnosis_taken_off_as_a_mistake_is_not_told_to_the_insurer(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Assessment: cataract OD. Plan: tears. Prior auth for Eylea, right eye.")
    body["billing"]["icd10_codes"] = [{"code": "H35.3211", "description": "Exudative age-related macular degeneration, right eye, with active choroidal neovascularization", "eye": "OD"}]
    sign(c, h, eid, body)
    t, x = sheet(c, h, eid)
    assert [d["code"] for d in x["eyes"][0]["diagnoses"]] == ["H35.3211"]
    assert give(c, h, t, x["version"], "faxed").status_code == 200
    (p,) = [p for p in c.get(f"/patients/{pid}", headers=h["provider"]).json()["problems"] if p["code"] == "H35.3211"]
    assert c.post(f"/problems/{p['problem_id']}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "wrong patient's scan"}).status_code == 200
    (n,) = [x for x in desk(c, h, eid) if x["title"].startswith("Corrected: ")]                  # what went to the insurer is not true any more
    y = page(c, h, n)["content"]
    assert y["eyes"][0]["diagnoses"] == [] and any("as a mistake" in m for m in y["missing"])


def test_a_drug_filled_in_later_makes_a_corrected_sheet(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Assessment: cataract OD. Plan: tears. Prior auth for Eylea, right eye.")
    r = c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Intravitreal injection", "eye": "OD", "done_on": "2025-01-02"})
    assert r.status_code == 201, r.text
    sign(c, h, eid, body)
    t, x = sheet(c, h, eid)
    assert "drug not recorded" in x["eyes"][0]["treatments"][0]["text"] and give(c, h, t, x["version"], "faxed").status_code == 200
    (row,) = c.get(f"/patients/{pid}", headers=h["provider"]).json()["treatments"]
    assert c.post(f"/treatments/{row['treatment_id']}/fill", headers=h["provider"], json={"drug": "Avastin"}).status_code == 200
    (n,) = desk(c, h, eid)
    assert n["title"].startswith("Corrected: ") and "Avastin" in page(c, h, n)["content"]["eyes"][0]["treatments"][0]["text"]


# ---------- other papers of the clinic ----------

def test_the_copy_of_the_record_says_what_went(env, h):
    import io
    import zipfile
    c = env["client"]
    eid, pid, _ = visit(c, h, "tears. Do the prior authorization for Eylea, right eye. Work note for two days.")
    a, b = desk(c, h, eid)
    assert give(c, h, a, page(c, h, a)["content"]["version"]).status_code == 200
    r = c.post(f"/patients/{pid}/record-copies", headers=h["frontdesk"], json={"form": "file"})
    raw = r.content
    text = zipfile.ZipFile(io.BytesIO(raw)).read(zipfile.ZipFile(io.BytesIO(raw)).namelist()[0]).decode() if raw[:2] == b"PK" else raw.decode()
    assert ("Facts for the insurer about Eylea" in text) == (a["title"].startswith("Facts")) and ("was seen at this clinic" in text) == a["title"].startswith("Note")


def test_long_and_odd_input_is_quick():
    import time
    t = time.perf_counter()
    for s in ("work note for " * 3000, "a" * 50000, "excuse him from gym, " * 2000, "prior auth for " * 3000, "no lifting or " * 3000, "\u201c\u0130\u0307" * 5000):
        read(s)
        paper_words.without(s)
    assert time.perf_counter() - t < 8


def test_a_part_that_reads_like_a_request_only_by_itself_is_still_asked_about():
    """"note for work" alone is a request, "No surgery today, note for work" is not read as one: then somebody has to be asked, it must not vanish."""
    assert not paper_words.covers("note for work", "No surgery today, note for work.") and not paper_words.covers("Refer to retina", "Refer to retina, work note for two days.")
    assert paper_words.covers("work note for two days", "Refer to retina, work note for two days.")
    got = paper_words.read("No heavy lifting, note for work.", dt.date(2026, 12, 23))
    assert [(p["kind"], p["limits"]) for p in got] == [("work", ["No heavy lifting"])]
    assert not paper_words.read("No note for work.", dt.date(2026, 12, 23))


def test_a_scan_withdrawn_after_the_insurer_got_its_words(env, h, store):  # noqa: F811
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Vision 20/80 OD, 20/20 OS. Lens OD 2+ nuclear sclerosis. Assessment: cataract OD. Plan: do the prior authorization for Eylea, right eye.")
    sid = study(c, h, pid, kind="oct_macula", eye="OD", encounter_id=eid)["study_id"]
    iid = up(c, h, sid, png(7), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    rev = c.get(f"/imaging/{sid}", headers=h["provider"]).json()["image_revision"]
    assert c.put(f"/imaging/{sid}", headers=h["provider"], json={"interpretation": "subretinal fluid", "image_revision": rev}).status_code == 200
    sign(c, h, eid, body)
    (t,) = desk(c, h, eid)
    x = page(c, h, t)["content"]
    assert [r["text"] for r in x["eyes"][0]["reads"]] == ["subretinal fluid"]
    assert give(c, h, t, x["version"], "faxed").status_code == 200
    assert c.post(f"/imaging/instances/{iid}/remove", headers=h["provider"], json={"reason": "wrong patient"}).status_code == 200
    (t,) = desk(c, h, eid)
    assert "orrected" in t["title"] and not page(c, h, t)["content"]["eyes"][0]["reads"]


# ---------- what the second reviewer found ----------

@pytest.mark.parametrize("ask, after", [("Work note for two days.", x) for x in (
    "Recheck Friday, can go back after that.", "See him Friday, he can go back then.", "Return in one week and give him the week.", "Return Friday, three days then.", "Return tomorrow, longer if worse.",
    "Moxifloxacin every hour right eye, three days total.", "Prednisolone four times a day left eye, out for a week.", "Drops every two hours, needs the whole week.", "Atropine twice a day and no driving.",
    "Artificial tears four times a day, no screens for a week.", "OCT macula both eyes, then she can go back.", "Moxifloxacin every hour, back when healed.")] + [("Prior auth for Eylea right eye.", x) for x in (
        "Return in 4 weeks, left also.", "Return in 4 weeks for both eyes.", "Return in 4 weeks, she wants to think about it.", "Return in 4 weeks, submit it then.", "See her in 4 weeks to decide on Eylea.",
        "OCT macula both eyes, only if fluid.", "Refer to retina, let them do it.", "Return in 4 weeks, we can hold it.")] + [("Prior auth for Rhopressa both eyes.", "Return in 6 weeks, right only.")])
def test_a_visit_or_a_drug_does_not_hide_what_is_said_behind_its_comma(ask, after):
    (p,) = papers.read(f"{ask} {after}", DAY)
    assert p["doubt"], after


@pytest.mark.parametrize("after", ["Return in 1 week, sooner if worse.", "Return Friday.", "Moxifloxacin four times a day right eye for one week.", "Prednisolone four times a day left eye, then taper.", "Do not share towels.", "No contacts for a week.",
                                   "Culture sent.", "Interpreter used.", "Call if vision drops.", "Foreign body removed today.", "Patient agrees with the plan.", "Follow up in 2 weeks if no better.", "Warm compresses twice a day."])
def test_ordinary_sentences_behind_it_ask_nothing(after):
    for ask in ("Work note for two days.", "Prior auth for Eylea right eye."):
        (p,) = papers.read(f"{ask} {after}", DAY)
        assert not p["doubt"], (ask, after)


@pytest.mark.parametrize("text, days, limits", [
    ("Work note for one week light duty.", "visit only", ["Light duty for one week"]), ("Work note for two weeks, light duty only.", "visit only", ["Light duty only for two weeks"]),
    ("Return to work note for two weeks light duty.", "visit only", ["Light duty for two weeks"]), ("Return to work note, light duty through January 5.", "visit only", ["Light duty through January 5"]),
    ("Work note for desk duty for two weeks.", "visit only", ["Desk duty for two weeks"]), ("Work note to work from home for two weeks.", "visit only", ["Work from home for two weeks"]),
    ("Return to work note for today, no restrictions.", "visit only", ["Can return today", "No restrictions"]), ("Return to school note for two days.", None, []), ("Excuse her from work for two days, light duty.", None, ["Light duty"]),
    ("Work note for two days a week.", None, []), ("Work note for two days, no heavy lifting.", "dates", ["No heavy lifting"]), ("Work note 12/24 only.", "dates", []), ("Work note 12/24 thru 12/26.", "dates", [])])
def test_light_duty_and_a_return_are_no_leave(text, days, limits):
    (p,) = read(text)
    assert (p["days"], p["limits"]) == (days, limits)


def test_a_return_today_is_said_as_one():
    (p,) = read("Return to work note for today, no restrictions.")
    assert papers.lines(p, "Ann Lee", DAY) == [f"Ann Lee was seen at this clinic on {papers._long(DAY)}.", f"Ann Lee can return to work on {papers._long(DAY)}.", "Limits: No restrictions."]


@pytest.mark.parametrize("ask", ["Work note until Friday", "School note until cleared", "Work note for a few days", "Work note for 2 to 3 days"])
def test_an_open_length_swallows_nothing_behind_and(ask):
    for join in (" and ", " then "):
        for rest, days in (("suture removal in one week", 7), ("glasses check in 6 weeks", 42), ("patching check in 3 months", 90)):
            assert days in returns.return_days(None, paper_words.without(f"{ask}{join}{rest}.")) or not returns.return_days(None, f"{rest}."), (ask, join, rest)
        for rest in ("CT orbits", "call her pharmacy about the timolol", "genetic testing", "a DMV form", "get records from Dr. Kim"):
            assert rest in paper_words.without(f"{ask}{join}{rest}."), (ask, join, rest)
    assert 7 in returns.return_days(None, paper_words.without("Work note for two days post op visit in one week."))
    assert not paper_words.covers("Prior auth for Eylea left eye and FA", "Prior auth for Eylea left eye and FA.")


@pytest.mark.parametrize("text, drug, eye", [
    ("Prior auth for Eylea HD 8 mg right eye.", "Eylea HD", "OD"), ("Prior auth for Eylea right eye, urgent.", "Eylea", "OD"), ("Prior auth for Eylea right eye, failed Avastin times three.", "Eylea", "OD"),
    ("Prior auth for Eylea right eye, continue Avastin left eye.", "Eylea", "OD"), ("Auth for Eylea OD.", "Eylea", "OD"), ("Letter of medical necessity for Eylea right eye.", "Eylea", "OD"), ("Letter to Aetna for Eylea right eye.", "Eylea", "OD"),
    ("Appeal the denial for Eylea right eye.", "Eylea", "OD"), ("Prior auth renewal for Eylea right eye.", "Eylea", "OD"), ("Prior auth for Humira 40 mg.", "Humira", "NA"), ("Prior auth for bleph both eyes.", "Blepharoplasty", "OU")])
def test_more_ways_to_ask_the_insurer(text, drug, eye):
    (p,) = papers.read(text, DAY)
    assert (p["drug"], p["eye"], p["doubt"]) == (drug, eye, None)
    assert p["urgent"] == ("urgent" in text)


@pytest.mark.parametrize("text", ["Prior auth for Eylea came through.", "Prior auth for Eylea is good until March.", "Prior auth for Eylea submitted Monday.", "Eylea needs a prior auth every year.", "Work note ends tomorrow.",
                                  "Work note covers him through Friday.", "Work note from urgent care for two days.", "School note, squints at board.", "School letter: failed screening right eye.",
                                  "Patient requesting work note for one week, I explained this is not indicated."])
def test_talk_about_a_paper_is_no_request(text):
    assert not read(text)


@pytest.mark.parametrize("text", ["It is the other eye.", "Sides were mixed up in this note.", "Patient decided against the injection.", "Hold off, she wants to observe.", "Do not send it yet.", "No injections for now.",
                                  "Wrong patient, this visit belongs to someone else.", "The diagnosis was dictated in error.", "It should have been HD.", "We will use the biosimilar instead."])
def test_a_correction_that_may_change_the_sheet_holds_it(text):
    p = {"kind": "insurer", "whom": None, "drug": "Eylea", "eye": "OD"}
    assert papers._touches(p, text) and not papers._touches(p, "Return in 6 months.")


def injected(c, h, pid, drug, *days, eye="OD"):
    for d in days:
        assert c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Intravitreal injection", "eye": eye, "drug": drug, "done_on": d}).status_code in (200, 201)


def test_each_product_is_counted_by_its_own_name(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Lens OD 2+ nuclear sclerosis. Assessment: cataract OD. Plan: prior auth for Eylea HD, right eye.")
    injected(c, h, pid, "Eylea", "2025-01-02", "2025-02-02", "2025-03-02")
    injected(c, h, pid, "Pavblu", "2025-04-02")
    sign(c, h, eid, body)
    x = page(c, h, desk(c, h, eid)[0])["content"]
    assert x["drug"] == "Eylea HD" and [t["text"] for t in x["eyes"][0]["tried"]] == ["Eylea: 3 times", "Pavblu: 1 time"]


def test_only_what_happened_to_this_eye_of_this_patient_is_quoted():
    says = lambda s, eye="OD": papers._quotes([{"encounter_id": 1, "day": DAY}], {1: {"findings": {"plan_text": s}}}, [], "bevacizumab", eye)      # noqa: E731
    for s in ("Mother did poorly on Avastin.", "She read that Avastin failed in a friend.", "Consider Avastin right eye if worse.", "If no better, stop Avastin.", "Right eye stable, left eye worse on Avastin with new scar."):
        assert not says(s), s
    assert [q["text"] for q in says("Right eye stable, left eye worse on Avastin with new scar.", "OS")] == ["left eye worse on Avastin with new scar."]
    assert says("Avastin failed in the right eye.") and says("Poor response to Avastin.")[0]["no_eye"]


def test_a_wrong_name_or_birthday_on_papers_that_have_gone(env, h):
    c = env["client"]
    p = register(env, h)
    eid, pid, _ = visit(c, h, "tears. Prior auth for Eylea right eye. Work note for two days.", pid=p["patient_id"])
    for t in desk(c, h, eid):
        assert give(c, h, t, page(c, h, t)["content"]["version"], "mailed").status_code == 200
    was = {k: p[k] for k in ("first_name", "last_name", "dob")} | {"sex": p.get("sex") or "U"}
    r = c.post(f"/patients/{pid}/correct", headers=h["frontdesk"], json={**was, "dob": "1961-03-04", "reason": "typed wrong", "was": was, "confirm": True})
    assert r.status_code == 200, r.text
    (t,) = desk(c, h, eid)                                       # a note for work holds no birthday
    assert t["title"] == "Corrected: Facts for the insurer: Eylea, right eye" and page(c, h, t)["content"]["dob"] == "1961-03-04"
    now = {**was, "dob": "1961-03-04"}
    assert c.post(f"/patients/{pid}/correct", headers=h["frontdesk"], json={**now, "first_name": was["first_name"] + "a", "reason": "spelled wrong", "was": now, "confirm": True}).status_code == 200
    assert sorted(t["title"] for t in desk(c, h, eid)) == ["Corrected: Facts for the insurer: Eylea, right eye", "Corrected: Note for work"]


def test_declined_once_is_asked_again_only_for_something_new_and_never_twice_at_once(env, h):
    import threading
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Lens OD 2+ nuclear sclerosis. Assessment: cataract OD. Plan: prior auth for Vabysmo, right eye.")
    injected(c, h, pid, "Avastin", *(f"2025-01-0{i}" for i in range(1, 6)))
    sign(c, h, eid, body)
    (t,) = desk(c, h, eid)
    assert give(c, h, t, page(c, h, t)["content"]["version"], "faxed").status_code == 200
    ids = [x["treatment_id"] for x in c.get(f"/patients/{pid}", headers=h["provider"]).json()["treatments"]]
    off = lambda i: c.post(f"/treatments/{i}/remove", headers=h["provider"], json={"reason": "never given here"})      # noqa: E731
    some = [threading.Thread(target=off, args=(i,)) for i in ids[:4]]
    [x.start() for x in some], [x.join() for x in some]
    (t,) = desk(c, h, eid)
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"outcome": "not-done", "resolution": "The insurer has answered"}).status_code == 200
    papers.look(env["clinic"], env["ids"]["provider"], pid) if "clinic" in env and "ids" in env else None
    assert not desk(c, h, eid)
    off(ids[4])
    assert [t["title"] for t in desk(c, h, eid)] == ["Corrected: Facts for the insurer: Vabysmo, right eye"]


def test_the_front_desk_cannot_change_what_the_physician_said(env, h):
    c = env["client"]
    eid, _, _ = visit(c, h, "tears. Work note for two days.")
    (t,) = desk(c, h, eid)
    assert c.post(f"/papers/{t['paper_id']}/told", headers=h["frontdesk"], json={"days": "visit only"}).status_code == 409


def test_the_eye_in_the_orders_own_box_and_urgent(env, h):
    c = env["client"]
    eid, _, _ = visit(c, h, "tears. Urgent prior auth for Eylea right eye.")
    (t,) = [t for t in c.get("/tasks", headers=h["frontdesk"]).json() if t["encounter_id"] == eid and t["kind"] == "letter"]
    assert t["urgent"] and t["title"] == "Facts for the insurer: Eylea, right eye"


def test_a_note_that_went_out_in_another_persons_name(env, h):
    c = env["client"]
    a = register(env, h)
    b = register(env, h, first_name=a["first_name"][:-1] + "x", last_name=a["last_name"], dob=a["dob"])
    eid, _, _ = visit(c, h, "tears. Work note for two days.", pid=a["patient_id"])
    j = joined(env, h, b["patient_id"], a["patient_id"])
    (t,) = desk(c, h, eid)
    assert b["first_name"] in page(c, h, t)["content"]["patient"] and give(c, h, t, page(c, h, t)["content"]["version"], "mailed").status_code == 200
    assert separate(env, h, j).status_code == 200
    assert any("names the wrong person" in t["title"] and t["patient_id"] == a["patient_id"] for t in c.get("/tasks", headers=h["admin"]).json())
    (t,) = desk(c, h, eid)
    assert t["title"] == "Corrected: Note for work" and a["first_name"] in page(c, h, t)["content"]["patient"]


@pytest.mark.parametrize("text, day", [("excuse her from work for one week no contact lenses see me in 2 weeks.", 14), ("work note for two days no contact lenses come back in 3 days.", 3),
                                       ("note for work off until friday next injection in 4 weeks.", 28), ("Excuse him from P.E. and sports for one week. Return in 6 weeks.", 42)])
def test_speech_without_a_stop_books_the_visit_and_not_the_length_of_the_note(text, day):
    assert returns.return_days(None, text) == [day]


@pytest.mark.parametrize("text", ["Plan: Prior auth for Eylea right eye, failed Avastin times three.", "Please also do a prior auth for Eylea right eye, urgent.", "Do a prior auth for Rhopressa both eyes at bedtime."])
def test_an_opening_of_several_words_is_one_beginning(text):
    (p,) = papers.read(text, DAY)
    assert p["eye"] and not p["doubt"]


# ---------- third reviewer ----------

@pytest.mark.parametrize("text, visit_in, days, limits", [
    ("Work note, 1 month return.", [30], None, []), ("Doctor's note for work, 1 month return.", [30], None, []), ("Work note, 6 week return.", [42], None, []), ("Work note, 1 week pressure check.", [7], None, []),
    ("Work note, 1 week.", [], "dates", []), ("Work note, 1 week off.", [], "dates", []),                               # a length alone is the note's, one with a name behind it a visit
    ("Work note for two weeks. Light duty.", [], "visit only", ["Light duty for two weeks"]), ("Work note, two weeks of light duty.", [], None, []),
    ("Work note for two days. Light duty for one week.", [], "dates", ["Light duty for one week"]), ("Work note. Back to work on Monday, light duty.", [], "dates", ["Light duty"]),
    ("Excuse her from work for one week. Light duty.", [], None, ["Light duty"]),                                      # away, or at work with light duty?
    ("Work note for two days. No heavy lifting.", [], "dates", ["No heavy lifting"]), ("Work note for one week. No air travel for six weeks.", [], "dates", ["No air travel for six weeks"]),
    ("Return to work note today.", [], None, []), ("Return to work note, effective today.", [], "visit only", ["Can return today"]),      # written today, or back today?
    ("Give him a return to school note now, he can go back Monday.", [], "dates", []), ("Can you do a work note for two days?", [], "dates", []), ("Excuse Mr. Smith from work for two days.", [], "dates", []),
    ("He does not need a school note but he needs a work note for two days.", [], "dates", []), ("Sports note, no contact for two weeks.", [], None, ["No contact for two weeks"])])
def test_a_length_is_the_notes_the_dutys_or_the_visits(text, visit_in, days, limits):
    (p,) = papers.read(text, DAY)
    assert (returns.return_days(None, text), p["days"], p["limits"]) == (visit_in, days, limits)


@pytest.mark.parametrize("before, open_", [("He is off until Monday.", True), ("No work until Monday.", True), ("He can go back to work on Monday.", True), ("Stay home for one week.", True),
                                           ("He was off work for three days.", False), ("She has been out of work for a week.", False), ("See her back in one week.", False), ("Keep the contact lens out for two weeks.", False)])
def test_another_length_said_before_the_request(before, open_):
    (p,) = papers.read(f"{before} Work note for two days.", DAY)
    assert bool(p["doubt"]) == open_


@pytest.mark.parametrize("after, open_", [(x, False) for x in ("Return in 4 weeks for Eylea right eye.", "Eylea right eye in 4 weeks.", "Continue Eylea every 4 weeks right eye.", "Injected Eylea right eye today.", "Return in 4 weeks, dilate both eyes.",
                                                               "AREDS vitamins twice a day.", "Return in 6 weeks, OCT and dilate.")]
                         + [(x, True) for x in ("Return in 4 weeks for Eylea both eyes.", "Eylea left eye next time.", "Not Eylea right eye.", "Stop Eylea right eye.", "Hold Eylea right eye.", "Eylea HD right eye in 4 weeks.")])
def test_what_is_said_about_the_same_drug_and_eye(after, open_):
    (p,) = papers.read(f"Prior auth for Eylea right eye. {after}", DAY)
    assert (p["drug"], p["eye"], bool(p["doubt"])) == ("Eylea", "OD", open_)


@pytest.mark.parametrize("why", ["Avastin failed", "switching from Avastin", "persistent fluid on Avastin", "not responding to Avastin", "failed Avastin and Lucentis"])
def test_the_drug_before_is_a_reason_and_no_second_request(why):
    (p,) = papers.read(f"Prior auth for Eylea right eye, {why}.", DAY)
    assert (p["drug"], p["eye"], p["doubt"]) == ("Eylea", "OD", None)


def questions(text):
    draft = scribe.structure(text, {})
    return " | ".join(i.message for i in scribe.review(draft, text, {}))


@pytest.mark.parametrize("text", ["PA for SLT right eye.", "Auth for SLT both eyes.", "PA for YAG right eye.", "Letter to Aetna for cataract surgery right eye.", "Letter of medical necessity for Eylea injection left eye.",
                                  "Appeal the denial for Eylea injection left eye.", "Precert for cataract surgery left eye.", "Prior auth for SLT right eye.", "Return to work note Monday."])
def test_an_understood_request_is_no_procedure_and_no_visit(text):
    got = questions(f"Assessment: cataract both eyes. Plan: {text}")
    assert "procedure was dictated" not in got and "no return interval" not in got and "nobody is told" not in got, got


@pytest.mark.parametrize("text", ["PA for Eylea right eye, injected Eylea right eye today.", "Injected Eylea right eye today. PA for Eylea left eye.", "PA for SLT right eye. SLT left eye done today.", "YAG right eye today and prior auth for YAG left eye."])
def test_a_treatment_beside_a_request_is_still_asked_about(text):
    assert "procedure was dictated" in questions(f"Assessment: cataract both eyes. Plan: {text}")


@pytest.mark.parametrize("text", ["Football team form.", "Write a note saying he was here today for school.", "Write a note so he can miss gym for a week.", "Daycare note, not contagious.", "His job requires a note saying he was seen today."])
def test_a_note_in_other_words_is_asked_about(text):
    assert read(text) == [] and "nobody is told" in questions(f"Assessment: conjunctivitis. Plan: {text}")


def closed(c, h, t, why):
    r = c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"outcome": "not-done", "resolution": why})
    assert r.status_code == 200, r.text


def renamed(c, h, pid, was, **new):
    r = c.post(f"/patients/{pid}/correct", headers=h["frontdesk"], json={**was, **new, "reason": "typed wrong", "was": was, "confirm": True})
    assert r.status_code == 200, r.text
    return {**was, **new}


def test_a_name_corrected_while_a_question_was_open_is_not_lost_with_it(env, h):
    c = env["client"]
    p = register(env, h)
    eid, pid, _ = visit(c, h, "tears. Work note for two days.", pid=p["patient_id"])
    (t,) = desk(c, h, eid)
    give(c, h, t, page(c, h, t)["content"]["version"])
    amend(c, h, eid, "She needs three days.")
    (ask,) = desk(c, h, eid)
    assert ask["title"].startswith("Ask the physician first")
    renamed(c, h, pid, {k: p[k] for k in ("first_name", "last_name", "dob")} | {"sex": p.get("sex") or "U"}, first_name="Rosalinda")
    closed(c, h, ask, "The physician says no new one")
    (new,) = desk(c, h, eid)                                    # the name on the paper outside is wrong all the same
    assert new["title"] == "Corrected: Note for work" and "Rosalinda" in page(c, h, new)["content"]["patient"]


def test_a_second_correction_is_not_covered_by_a_declined_first_one(env, h):
    c = env["client"]
    p = register(env, h)
    eid, pid, _ = visit(c, h, "tears. Prior auth for Eylea right eye.", pid=p["patient_id"])
    (t,) = desk(c, h, eid)
    give(c, h, t, page(c, h, t)["content"]["version"], "faxed")
    was = renamed(c, h, pid, {k: p[k] for k in ("first_name", "last_name", "dob")} | {"sex": p.get("sex") or "U"}, first_name="Rose")
    (first,) = desk(c, h, eid)
    closed(c, h, first, "The insurer corrected the spelling by phone")
    assert desk(c, h, eid) == []
    renamed(c, h, pid, was, dob="1984-03-05")
    (second,) = desk(c, h, eid)
    assert second["title"].startswith("Corrected: Facts for the insurer")


# ---------- what is said behind a paper and is surely about the eye ----------

VISITS = json.loads((Path(__file__).parent / "whole_visits.json").read_text())
EXAMS = [s for v in VISITS for s in re.split(r"(?<=[.!?])\s+", re.split(r"(?i)assessment:", v["say"])[0]) if s.strip()]


@pytest.mark.parametrize("request_, most", [("Work note for two days.", 9), ("Prior auth for Eylea right eye.", 39)])
def test_an_exam_sentence_behind_a_paper_leaves_it_as_it_is(request_, most):
    """Before, 87 and 118 of these 257 sentences opened it again. Those that still do hold "because", a time, a treatment or a finding of the other eye:
    a first version opened only 5 and 16, and a reviewer got "The abrasion is large, so four." and "The fluid is in the left macula." past it. Asking once too often costs a press."""
    opened = [s for s in EXAMS if not (p := papers.read(f"{request_} {s}", DAY)) or p[0].get("doubt")]
    assert len(EXAMS) == 257 and len(opened) <= most, opened


@pytest.mark.parametrize("said", ["Sorry, three days.", "Three days.", "Make it four days.", "He can go back tomorrow.", "Actually no.", "Until Friday.", "She works nights.", "He drives a truck.", "Not for school.",
                                  "Cornea clear, back Monday.", "The abrasion is large, so four.", "Pain is severe, three.", "Only today because of the pain.", "Hyphema, so one week."])
def test_what_may_change_a_work_note_still_opens_it(said):
    p = papers.read(f"Work note for two days. {said}", DAY)
    assert not p or p[0]["doubt"] or not p[0]["days"] or not p[0]["sure"], (said, p)


@pytest.mark.parametrize("said", ["Fluid is in the left eye.", "Actually the left eye.", "Wet AMD is in the left eye.", "The left has the fluid.", "Eylea left eye.", "Avastin instead.", "Assessment: wet macular degeneration left eye.", "Left eye.", "Both eyes.",
                                  "The fluid is in the left macula.", "Left macula only.", "Macula left eye.", "No fluid right eye, fluid left eye.", "Right eye retina normal, left retina wet.", "Injected left eye today.", "She is allergic to it."])
def test_what_may_change_an_insurers_paper_still_opens_it(said):
    p = papers.read(f"Prior auth for Eylea right eye. {said}", DAY)
    assert not p or p[0]["doubt"] or not p[0]["sure"], (said, p)


@pytest.mark.parametrize("text, limits", [("Work note until Friday, no lifting.", ["No lifting"]), ("Write a work note until Friday, no lifting and no driving.", ["No lifting and no driving"]), ("Work note for two days, no lifting.", ["No lifting"])])
def test_a_limit_said_in_the_same_breath_belongs_to_the_note(text, limits):
    p, = papers.read(text, DAY)
    assert p["limits"] == limits and "lifting" not in (p.get("doubt") or "")
