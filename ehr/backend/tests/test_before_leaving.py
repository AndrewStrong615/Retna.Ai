"""What is still open while the patient is here (app/before_leaving.py): a complaint nobody spoke about, a high pressure nobody mentioned, a result nobody read, a test nobody did, no way back.
Mostly nothing: any word that may be about it means silence."""
import datetime as dt

import psycopg
import pytest

from app import before_leaving as b
from tests.test_imaging import png, study, up  # noqa: F401
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_needless_questions import VISITS, draft
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_pressure import glaucoma, set_target, visit

T = dt.date.today()
D = lambda n: T - dt.timedelta(days=n)      # noqa: E731
EXAM = "Lids normal both eyes. Lens 2+ nuclear sclerosis both eyes. Assessment: cataracts both eyes. Plan: glasses."


# ---------- flashes, floaters, a curtain ----------

NOTHING = dict.fromkeys(("vitreous_od", "macula_os", "lens_od"))
UNSEEN = "Lids normal both eyes, tear film poor. Lens 2+ nuclear sclerosis both eyes. Assessment: cataracts both eyes. Plan: artificial tears, new glasses."


@pytest.mark.parametrize("reason", ["new floaters left eye", "Flashes and floaters OD since Monday", "curtain over right eye", "seeing flashes of light", "cataract check, new floaters"])
def test_they_came_for_floaters_and_nobody_looked_behind(reason):
    got = b.unseen(reason, NOTHING, UNSEEN)
    assert len(got) == 1 and got[0]["file"] == f"\u201c{reason}\u201d. Nothing about the vitreous or the retina is in the note" and got[0]["kind"] == "leaving"


@pytest.mark.parametrize("said", [
    "Vitreous clear both eyes.", "DFE both eyes, no holes or breaks.", "Scleral depression negative 360. RD precautions.", "Vit syneresis both eyes.", "PVD OS with Weiss ring.", "B scan left eye, no RD.", "Fundus normal both eyes.",
    "Lattice at 6 o'clock.", "Assessment: ocular migraine.", "Macula off RD left eye from 1 to 5 o'clock.", "Amaurosis, carotid Doppler.", "No tears on exam.", "Dilated today.", "Assessment: VH right eye from PDR.", "PCO left, YAG today.",
])
def test_any_word_about_the_back_of_the_eye_is_enough(said):
    assert b.unseen("new floaters left eye", NOTHING, f"{UNSEEN} {said}") == []


def test_a_box_that_was_filled_is_enough():
    for box in ("vitreous_od", "periphery_os", "macula_od", "vessels_os"):
        assert b.unseen("new floaters", {box: "normal"}, UNSEEN) == []


@pytest.mark.parametrize("reason", ["annual exam", "double vision", "eye pain", "red eye", "blurry vision", "denies flashes or floaters, diabetic exam", "flash burn from welding last night", "reaction to eye shadow", "floaters after eylea",
                                    "floaters unchanged for years", "curtain gone after surgery post op week 1", "", None])
def test_reasons_that_bring_no_line(reason):
    assert b.unseen(reason, NOTHING, UNSEEN) == []


def test_the_reason_alone_brings_no_line_before_anything_was_said():
    assert b.unseen("new floaters", NOTHING, " ") == []


# ---------- the pressure ----------

high = lambda od, os, t=None, said="Primary open angle glaucoma both eyes. Continue latanoprost.", **more: [(x["about"], x["file"]) for x in b.high({"OD": od, "OS": os}, t or {}, said, **more)]      # noqa: E731


def test_a_high_pressure_that_nobody_mentioned():
    assert high(33, 16) == [("Right eye, pressure", "33. Nobody has mentioned it")]
    assert high(29, 19, {"OD": 18, "OS": 18}) == [("Right eye, pressure", "29, target 18. Nobody has mentioned it")]      # "glaucoma" and "continue" are no word about it
    assert high(30, None) == [] and high(20, 20, {"OD": 18, "OS": 20}) == [] and high(35, 35, said="") == []
    assert high(21, 12, {"OD": 18, "OS": None}) != [] and high(38, 12, said="Tension headache. Reading glasses.") != [] and high(38, 12, said="Blood pressure 150 over 90.") != []


@pytest.mark.parametrize("said", ["Pressure high.", "Pressure 29 and 18.", "IOP elevated", "Ocular hypertension", "SLT next week", "Goldmann repeated, 17 right eye.", "Above target today.", "Add dorzolamide right eye.", "Glaucoma. Switch timolol to Cosopt.", "Tube right eye next week."])
def test_mentioned_or_acted_on(said):
    assert high(35, 35, said=said) == []


def test_a_new_drop_against_pressure_is_an_answer():
    assert high(35, 35, new_drop=True) == [] and high(35, 35, said="Start artificial tears, new glasses.") != []


# ---------- the way back ----------

def back(codes=("H40.1132",), problems=(), done=(), plan="Continue latanoprost.", follow=None, ahead=False):
    return bool(b.comes_back(list(codes), list(problems), list(done), plan, follow, ahead))


def test_no_way_back():
    assert back() and back((), ("H35.3211",)) and back(("H25.13",), done=("67028",)) and back(("E11.3311",), plan=None) and back(("H20.011",), plan="Pred Forte four times a day.")
    assert not back(("H25.13",)) and not back(("H04.123",)) and not back((), ("E11.9",)) and not back(ahead=True)


@pytest.mark.parametrize("plan", ["Continue latanoprost. Sent to pharmacy.", "Eylea given right eye today, tolerated well.", "Background diabetic retinopathy, sugar control discussed.", "No retinal tear.", "Start dorzolamide twice a day. Come off timolol.", "Observe.", "Discharge instructions given."])
def test_words_that_sound_like_a_visit_are_none(plan):
    assert back(plan=plan)


def test_a_visit_that_signing_books_or_that_is_elsewhere():
    for plan in ("Return in 3 months.", "See me in 4 weeks.", "Return tomorrow for a pressure check.", "RTO 4 mo.", "To the ER now.", "Admit to the hospital.", "Transferred to Mass Eye.", "Continue care with Dr. Patel.", "Return as needed."):
        assert not back(plan=plan), plan
    assert not back(follow="3 months") and not back(follow="PRN") and back(follow="sometime in spring")      # nothing that anybody could book


@pytest.mark.parametrize("name", list(VISITS))
def test_ordinary_visits_have_no_line(name):
    """38 whole visits with a correct note: nothing about the complaint, a normal pressure or the way back."""
    r = draft(VISITS[name])
    f, said = r.findings, VISITS[name]["say"]
    assert not b.unseen("new floaters", f.model_dump(), said) or not any(getattr(f, f"{x}_{e}") for x in b.BEHIND for e in ("od", "os"))
    assert b.comes_back([x.code for x in r.billing.icd10_codes], [], [x.code for x in r.billing.procedures], f.plan_text, r.follow_up, False) == []


# ---------- the route, with a real database ----------

def ask(env, h, eid, body, who="provider", transcript=EXAM, **change):
    note = {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")} | change
    r = env["client"].post(f"/encounters/{eid}/listen", headers=h[who], json={"transcript": transcript, **note})
    assert r.status_code == 200, r.text
    return [(x["about"], x["file"], x["on"]) for x in r.json()["facts"] if x.get("kind") == "leaving"]


def owner(env, sql, *args):
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        return conn.execute(sql, args)


def task(env, eid, title, kind="order", eye="OU", role="technician", **more):
    cols = {"kind": kind, "title": title, "eye": eye, "role": role, **more}
    owner(env, f"INSERT INTO tasks (clinic_id, patient_id, encounter_id, {', '.join(cols)}) SELECT clinic_id, patient_id, encounter_id, {', '.join(['%s'] * len(cols))} FROM encounters WHERE encounter_id = %s", *cols.values(), eid)


def signed_with_target(env, h):
    pid, old = visit(env, h, day=str(D(60)), iop_od=17, iop_os=16)
    glaucoma(env, h, pid)
    assert set_target(env, h, pid, {"OD": 18, "OS": 18}, {"OD": None, "OS": None}).status_code in (200, 201)
    return pid, old


def test_a_visit_with_everything_left_open_and_then_answered(env, h):
    c = env["client"]
    pid, old = signed_with_target(env, h)
    task(env, old, "Visual field")      # stands under "Still open" on the visit already
    s = study(c, h, pid, kind="outside_report", eye="NA", description="Hospital letter")
    eid, _, _, body = new_visit(c, h, text=EXAM, tech={"iop_od": 26, "iop_os": 15, "chief_complaint": "new floaters left eye"}, pid=pid)
    before = owner_rows(env, "SELECT (SELECT count(*) FROM tasks) AS t, (SELECT count(*) FROM notes) AS n, (SELECT count(*) FROM recalls) AS r")
    floaters, back_ = ("Reason for this visit", "\u201cnew floaters left eye\u201d. Nothing about the vitreous or the retina is in the note", None), ("Return visit", "none can be booked from this note, and none is on file", None)
    iop = ("Right eye, pressure", "26, target 18. Nobody has mentioned it", None)
    assert ask(env, h, eid, body) == [floaters, iop, back_]      # no file in that report yet
    assert up(c, h, s["study_id"], png(), "image/png").status_code == 201
    letter = ("Hospital letter", "not read by a doctor yet", str(owner_rows(env, "SELECT current_date AS d")[0]["d"]))
    assert ask(env, h, eid, body) == [floaters, iop, letter, back_]
    assert owner_rows(env, "SELECT (SELECT count(*) FROM tasks) AS t, (SELECT count(*) FROM notes) AS n, (SELECT count(*) FROM recalls) AS r") == before
    # each line goes when it is answered: in a box, in words said after the note was made, by reading, by a date
    f = {**body["findings"], "periphery_os": "flat, no breaks"}
    assert ask(env, h, eid, body, findings=f) == [iop, letter, back_]
    assert ask(env, h, eid, body, findings=f, transcript=EXAM + " Goldmann pressure repeated by me, 17 right eye.") == [letter, back_]
    assert ask(env, h, eid, body, findings=f, transcript=EXAM + " Pressure 17.", follow_up="3 months") == [letter]
    r = c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "Letter read, nothing to do.", "image_revision": c.get(f"/imaging/{s['study_id']}", headers=h["provider"]).json()["image_revision"]})
    assert r.status_code == 200, r.text
    assert ask(env, h, eid, body, findings=f, transcript=EXAM + " Pressure 17.", follow_up="3 months") == []


def test_a_corrected_measurement_takes_the_line_away(env, h):
    pid, old = signed_with_target(env, h)
    eid, _, _, body = new_visit(env["client"], h, text=EXAM, tech={"iop_od": 26, "iop_os": 15}, pid=pid)
    assert [x[0] for x in ask(env, h, eid, body, follow_up="3 months")] == ["Right eye, pressure"]
    owner(env, "UPDATE clinical_findings SET iop_od = 16 WHERE encounter_id = %s", eid)
    assert ask(env, h, eid, body, follow_up="3 months") == []


def test_many_unread_scans_are_counted():
    row = {"title": None, "description": None, "kind": "oct_macula", "eye": "OD", "on": T}
    got = [(x["about"], x["file"]) for x in b.unread([row] * 5)]
    assert got == [("OCT macula, right eye", "not read by a doctor yet")] * 2 + [("Also not read", "3 more of this patient")]
    assert len(b.unread([row] * 2)) == 2


def test_booked_or_due_is_a_way_back(env, h):
    c = env["client"]
    pid, old = visit(env, h, day=str(D(60)))
    glaucoma(env, h, pid)
    eid, _, _, body = new_visit(c, h, text=EXAM, pid=pid)
    names = lambda: [x[0] for x in ask(env, h, eid, body)]      # noqa: E731
    assert names() == ["Return visit"]
    owner(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) SELECT clinic_id, patient_id, encounter_id, current_date + 30, 'pressure' FROM encounters WHERE encounter_id = %s", old)
    assert names() == []
    for days in (-1, 0, 3):      # due about now: that one is this visit, also when the patient comes a few days early
        owner(env, "UPDATE recalls SET due_on = current_date + %s WHERE patient_id = %s", days, pid)
        assert names() == ["Return visit"], days
    owner(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) SELECT clinic_id, patient_id, provider_id, now() + interval '40 days', 'x' FROM encounters WHERE encounter_id = %s", old)
    assert names() == []


def test_only_with_a_note_and_only_this_patient(env, h):
    c = env["client"]
    pid, old = visit(env, h, day=str(D(60)))
    s = study(c, h, pid, kind="outside_report", eye="NA", description="Hospital letter")
    assert up(c, h, s["study_id"], png(), "image/png").status_code == 201
    other = new_visit(c, h, text=EXAM)
    assert ask(env, h, other[0], other[3], follow_up="3 months") == []
    eid = new_visit(c, h, text=EXAM, pid=pid)[0]
    r = c.post(f"/encounters/{eid}/listen", headers=h["provider"], json={"transcript": EXAM})
    assert r.status_code == 200 and not [x for x in r.json()["facts"] if x.get("kind")]


def test_two_people_on_one_chart_leave_only_what_was_said_today(env, h, monkeypatch):
    c = env["client"]
    pid, old = signed_with_target(env, h)
    eid, _, _, body = new_visit(c, h, text=EXAM, tech={"chief_complaint": "new floaters", "iop_od": 26}, pid=pid)
    from app import join_charts
    monkeypatch.setattr(join_charts, "mixed_up", lambda *a: [{"task_id": "x"}])
    assert [x[0] for x in ask(env, h, eid, body)] == ["Reason for this visit"]


def test_a_fault_in_here_costs_nothing_else_and_hides_no_look(env, h, monkeypatch):
    """What was read before the fault was not stored in the access log, so the next answer that shows it must log it."""
    c = env["client"]
    pid, old = visit(env, h, day=str(D(60)))
    s = study(c, h, pid, kind="outside_report", eye="NA", description="Hospital letter")
    assert up(c, h, s["study_id"], png(), "image/png").status_code == 201
    eid, _, _, body = new_visit(c, h, text="No known drug allergies. " + EXAM, allergy="penicillin", pid=pid)
    looks = lambda: owner_rows(env, "SELECT count(*) AS n FROM audit_logs WHERE action = 'READ' AND table_name = 'imaging_studies' AND record_id = %s AND detail->>'route' = '/encounters/{encounter_id}/listen'", str(s["study_id"]))[0]["n"]      # noqa: E731
    with monkeypatch.context() as m:
        m.setattr(b, "comes_back", lambda *a: 1 / 0)
        note = {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}
        r = c.post(f"/encounters/{eid}/listen", headers=h["provider"], json={"transcript": EXAM, **note})
        assert r.status_code == 200 and not [x for x in r.json()["facts"] if x.get("kind")] and looks() == 0
    assert "Hospital letter" in [x[0] for x in ask(env, h, eid, body)] and looks() == 1
    ask(env, h, eid, body)
    assert looks() == 1      # the same unchanged record, asked again by the page itself
