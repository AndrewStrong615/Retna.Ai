"""What is still open while the patient is here (app/before_leaving.py): new floaters and no exam of the retina, a scan or report nobody read, no way back.
Every line says what the record holds, never what somebody said."""
import datetime as dt

import psycopg
import pytest

from app import before_leaving as b
from tests.test_imaging import png, study, up  # noqa: F401
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_needless_questions import VISITS, draft
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_pressure import glaucoma, visit

T = dt.date.today()
D = lambda n: T - dt.timedelta(days=n)      # noqa: E731
EXAM = "Lids normal both eyes. Lens 2+ nuclear sclerosis both eyes. Assessment: cataracts both eyes. Plan: glasses."


# ---------- new flashes, floaters, a curtain ----------

NOTHING = dict.fromkeys(("vitreous_od", "macula_os", "lens_od"))


@pytest.mark.parametrize("reason", ["new floaters left eye", "Flashes and floaters OD since Monday", "curtain over right eye", "seeing flashes of light", "cataract check, new floaters", "floaters OS x 4 days", "f/f OS x 1 week", "new floaters OS, no pain", "black dots left eye x 2 days",
                                    "half my vision is gone, like a curtain", "flashes OS, 1 month post op cataract", "new floaters, headache resolved", "floaters worse, chronic dry eye", "new floaters since cataract surgery 2 weeks ago", "lightning streaks at the side of left eye", "Diabetic exam. New floaters.", "Pt states new floaters since Sunday", "No pain, new floaters OD", "Diabetic, no vision change, new floaters", "walk-in: flashes and floaters OD", "Pt called: new flashes last night",
                                    "Dilated exam for new floaters", "big new floater left eye", "Shower of floaters OD this am", "floaters getting worse since last visit", "Referred by OD for flashes and floaters", "new floaters since fall 2 days ago", "flashes of light when turning head OS", "black spots in vision left eye"])
def test_new_floaters_and_no_word_in_the_boxes_behind(reason):
    got = b.unseen(reason, NOTHING, ["H25.13"])
    assert len(got) == 1 and got[0]["file"] == f"\u201c{reason}\u201d. In the exam the vitreous, macula, vessels and periphery are empty" and got[0]["kind"] == "leaving"


def test_a_filled_box_or_a_diagnosis_of_the_back_of_the_eye_is_enough():
    for box in ("vitreous_od", "periphery_os", "macula_od", "vessels_os"):
        assert b.unseen("new floaters", {box: "normal"}, []) == []
    for code in ("H43.811", "H33.001", "H34.8310", "H35.711", "E11.3311", "G43.109", "H30.23", "D31.31"):
        assert bool(b.unseen("new floaters", {}, [code])) is (code == "D31.31"), code


@pytest.mark.parametrize("reason", ["annual exam", "double vision", "eye pain", "blurry vision", "flash burn from welding last night", "reaction to eye shadow", "eye shadow", "Shadow under eyes, wants bleph", "floaters after eylea", "camera flash hurts eyes", "hot flashes", "flashes from oncoming headlights",
                                    "denies flashes or floaters, diabetic exam", "denies flashes, floaters. IOP check", "no flashes/floaters; dry eye f/u", "cataract eval - neg flashes neg floaters", "(-) flashes (-) floaters", "flashes/floaters: none. annual", "ROS: flashes no, floaters no", "floaters, none", "mom had floaters and RD", "floaters since 2015", "floaters since cataract surgery 2010", "floaters OU, chronic", "floaters, long standing", "floaters, stable", "floaters, no change", "w/o flashes or floaters", "flashes 0, floaters 0",
                                    "F/F -", "denies pain; flashes; floaters", "ROS negative. Flashes, floaters.", "no flashes, floaters", "dark spot on eye", "dark spots in left eye, iris nevus check", "YAG for floaters consult",
                                    "floaters unchanged for years", "long standing floaters", "known floaters OU", "occasional floaters for 10 years", "same floaters as always", "floaters better", "curtain gone after surgery post op week 1", "", None])
def test_reasons_that_bring_no_line(reason):
    assert b.unseen(reason, NOTHING, []) == []


# ---------- the way back ----------

def back(codes=("H40.1132",), problems=(), done=(), plan="Continue latanoprost.", follow=None, ahead=False):
    return bool(b.comes_back(list(codes), list(problems), list(done), plan, follow, ahead))


def test_no_way_back():
    assert back() and back((), ("H35.3211",)) and back(("H25.13",), done=("67028",)) and back(("E11.3311",), plan=None) and back(("H20.011",), plan="Pred Forte four times a day.")
    assert not back(("H25.13",)) and not back(("H04.123",)) and not back((), ("E11.9",)) and not back(ahead=True)


@pytest.mark.parametrize("plan", ["Continue latanoprost. Sent to pharmacy.", "Eylea given right eye today, tolerated well.", "Background diabetic retinopathy, sugar control discussed.", "No retinal tear.", "Start dorzolamide twice a day. Come off timolol.", "Observe.", "Discharge instructions given.",
                                  "Artificial tears as needed.", "Letter to Dr. Patel.", "Surgery today went well.", "Records from hospital requested.", "Cyclopentolate, start tonight."])
def test_words_that_sound_like_a_visit_are_none(plan):
    assert back(plan=plan)


def test_a_visit_that_signing_books_or_that_is_elsewhere():
    for plan in ("Return in 3 months.", "See me in 4 weeks.", "Return tomorrow for a pressure check.", "RTO 4 mo.", "To the ER now.", "Admit to the hospital.", "Return as needed.", "Follow up PRN."):
        assert not back(plan=plan), plan
    for goes in ("Cut back as needed on salt.", "Follow up as needed with her family doctor.", "Records sent to the hospital.", "Continue drops. If severe pain, go to the ER.", "Consent faxed to the hospital."):
        assert back(plan=goes), goes
    for ours in ("Return as needed.", "Come back PRN.", "Send to the ER now.", "Follow up as needed with me."):
        assert not back(plan=ours), ours
    assert not back(follow="PRN only")
    assert not back(follow="3 months") and not back(follow="PRN") and not b.comes_back(["H40.1132"], [], [], "Tube needed.", None, False, referred=True)
    for field in ("in the spring", "Friday", "RTC as scheduled"):      # nothing that signing could book: that return would be lost
        assert back(follow=field), field


@pytest.mark.parametrize("name", list(VISITS))
def test_ordinary_visits_have_no_line(name):
    """38 whole visits with a correct note: nothing about the complaint, a normal pressure or the way back."""
    r = draft(VISITS[name])
    f, said = r.findings, VISITS[name]["say"]
    assert not b.unseen(said.split(".")[0], f.model_dump(), [x.code for x in r.billing.icd10_codes])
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


BACK = ("Return visit", "none can be booked from this note (it would need a time like \u201c3 months\u201d), and no other is due or booked", None)
UNREAD = "not read by a doctor yet"


def with_glaucoma(env, h):
    pid, old = visit(env, h, day=str(D(60)), iop_od=17, iop_os=16)
    glaucoma(env, h, pid)
    return pid, old


def letter(env, h, pid, name="Hospital letter"):
    s = study(env["client"], h, pid, kind="outside_report", eye="NA", description=name)["study_id"]
    r = up(env["client"], h, s, png(), "image/png")
    assert r.status_code == 201, r.text
    return s


def read(env, h, s):
    c = env["client"]
    r = c.put(f"/imaging/{s}", headers=h["provider"], json={"interpretation": "Read, nothing to do.", "image_revision": c.get(f"/imaging/{s}", headers=h["provider"]).json()["image_revision"]})
    assert r.status_code == 200, r.text


def test_a_visit_with_everything_left_open_and_then_answered(env, h):
    c = env["client"]
    pid, old = with_glaucoma(env, h)
    task(env, old, "Visual field")      # stands under "Still open" on the visit already
    study(c, h, pid, kind="outside_report", eye="NA", description="No file yet")
    eid, _, _, body = new_visit(c, h, text=EXAM, tech={"iop_od": 38, "iop_os": 15, "chief_complaint": "new floaters left eye"}, pid=pid)      # the pressure is marked on its card
    before = owner_rows(env, "SELECT (SELECT count(*) FROM tasks) AS t, (SELECT count(*) FROM notes) AS n, (SELECT count(*) FROM recalls) AS r")
    floaters, today = ("Reason for this visit", "\u201cnew floaters left eye\u201d. In the exam the vitreous, macula, vessels and periphery are empty", None), str(owner_rows(env, "SELECT current_date AS d")[0]["d"])
    assert ask(env, h, eid, body) == [floaters, BACK]
    s = letter(env, h, pid)
    assert ask(env, h, eid, body) == [floaters, ("Hospital letter", UNREAD, today), BACK]
    assert owner_rows(env, "SELECT (SELECT count(*) FROM tasks) AS t, (SELECT count(*) FROM notes) AS n, (SELECT count(*) FROM recalls) AS r") == before
    f = {**body["findings"], "periphery_os": "flat, no breaks"}
    assert ask(env, h, eid, body, findings=f, follow_up="3 months") == [("Hospital letter", UNREAD, today)]
    assert ask(env, h, eid, body, findings=f, orders=[{"kind": "referral", "title": "Glaucoma specialist", "eye": "OU"}]) == [("Hospital letter", UNREAD, today)]
    assert ("Return visit" in [a for a, *_ in ask(env, h, eid, body, findings=f, orders=[{"kind": "referral", "title": "Endocrinology", "eye": "NA"}])])
    read(env, h, s)
    assert ask(env, h, eid, body, findings=f, follow_up="3 months") == []


def test_a_read_that_is_out_of_date_is_not_called_unread(env, h):
    pid, old = visit(env, h, day=str(D(60)))
    s = letter(env, h, pid)
    read(env, h, s)
    eid, _, _, body = new_visit(env["client"], h, text=EXAM, pid=pid)
    assert ask(env, h, eid, body, follow_up="3 months") == []
    assert up(env["client"], h, s, png(9), "image/png").status_code == 201      # a second page
    assert [x[:2] for x in ask(env, h, eid, body, follow_up="3 months")] == [("Hospital letter", "changed since a doctor read it")]


def test_a_scan_carries_the_day_it_was_taken(env, h):
    c = env["client"]
    pid, old = visit(env, h, day=str(D(60)))
    s = study(c, h, pid, kind="oct_macula", eye="OD", study_at="2024-03-05T12:00:00+00:00")["study_id"]
    assert up(c, h, s, png(), "image/png", eye="OD").status_code == 201
    eid, _, _, body = new_visit(c, h, text=EXAM, pid=pid)
    assert ask(env, h, eid, body, follow_up="3 months") == [("OCT macula, right eye", UNREAD, "2024-03-05")]


def test_many_unread_scans_are_counted():
    rows = [{"study_id": i, "title": None, "description": None, "kind": "oct_macula", "eye": "OD", "on": T, "outdated": False, "image_revision": 1} for i in range(5)]
    ids = [x["id"] for x in b.unread(rows)]
    assert len(set(ids)) == 3 and [x["id"] for x in b.unread([dict(r) for r in rows])] == ids                  # "Seen" puts away one, and it stays away while nothing changes
    assert b.unread([{**rows[0], "image_revision": 2}, *rows[1:]])[0]["id"] != ids[0] and b.unread([{**rows[0], "outdated": True}, *rows[1:]])[0]["id"] != ids[0]      # one more picture in it, and a read that is out of date now, are news
    more = set(b.unread(rows)[2]["parts"])
    assert len(more) == 3 and not more & set(ids)
    assert set(b.unread(rows[1:])[2]["parts"]) < more                                                         # "3 more" was seen, one was read since: no news
    assert not set(b.unread(rows + [{**rows[0], "study_id": 9}])[2]["parts"]) <= more and not set(b.unread([*rows[:4], {**rows[4], "image_revision": 2}])[2]["parts"]) <= more      # another one is
    got = [(x["about"], x["file"]) for x in b.unread(rows)]
    assert got == [("OCT macula, right eye", "not read by a doctor yet")] * 2 + [("Also not read", "3 more of this patient, or changed since")]
    assert len(b.unread(rows[:2])) == 2


def test_booked_or_due_is_a_way_back(env, h):
    c = env["client"]
    pid, old = with_glaucoma(env, h)
    eid, _, _, body = new_visit(c, h, text=EXAM, pid=pid)
    names = lambda: [x[0] for x in ask(env, h, eid, body)]      # noqa: E731
    assert names() == ["Return visit"]
    owner(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) SELECT clinic_id, patient_id, encounter_id, current_date + 30, 'pressure' FROM encounters WHERE encounter_id = %s", old)
    for days in (30, 10, 0, -30):      # somebody will still call this patient; the signing window asks whether this visit was it
        owner(env, "UPDATE recalls SET due_on = current_date + %s WHERE patient_id = %s", days, pid)
        assert names() == [], days
    owner(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, status, encounter_id, recall_id) SELECT e.clinic_id, e.patient_id, e.provider_id, now(), 'x', 'checked-in', e.encounter_id, r.recall_id "
               "FROM encounters e JOIN recalls r USING (patient_id) WHERE e.encounter_id = %s", eid)
    owner(env, "UPDATE recalls SET due_on = current_date + 3 WHERE patient_id = %s", pid)      # booked from that follow-up, and here three days early: it is this visit
    assert names() == ["Return visit"]
    owner(env, "UPDATE appointments SET status = 'cancelled' WHERE encounter_id = %s", eid)      # the front desk pressed "Left": that follow-up is due again
    assert names() == []
    owner(env, "UPDATE recalls SET status = 'closed', closed_reason = 'x', done_at = now(), done_by = (SELECT user_id FROM users LIMIT 1) WHERE patient_id = %s", pid)
    assert names() == ["Return visit"]
    owner(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) SELECT clinic_id, patient_id, provider_id, now() + interval '40 days', 'x' FROM encounters WHERE encounter_id = %s", old)
    assert names() == []


def test_only_with_a_note_and_only_this_patient(env, h):
    c = env["client"]
    pid, old = visit(env, h, day=str(D(60)))
    letter(env, h, pid)
    other = new_visit(c, h, text=EXAM)
    assert ask(env, h, other[0], other[3], follow_up="3 months") == []
    eid = new_visit(c, h, text=EXAM, pid=pid)[0]
    r = c.post(f"/encounters/{eid}/listen", headers=h["provider"], json={"transcript": EXAM})
    assert r.status_code == 200 and not [x for x in r.json()["facts"] if x.get("kind")]


def test_two_people_on_one_chart_leave_only_what_was_said_today(env, h, monkeypatch):
    c = env["client"]
    pid, old = with_glaucoma(env, h)
    letter(env, h, pid)
    eid, _, _, body = new_visit(c, h, text=EXAM, tech={"chief_complaint": "new floaters"}, pid=pid)
    from app import join_charts
    monkeypatch.setattr(join_charts, "mixed_up", lambda *a: [{"task_id": "x"}])
    assert [x[0] for x in ask(env, h, eid, body)] == ["Reason for this visit"]


def test_a_fault_in_here_costs_nothing_else_and_hides_no_look(env, h, monkeypatch):
    """What was read before the fault was not stored in the access log, so the next answer that shows it must log it."""
    c = env["client"]
    pid, old = visit(env, h, day=str(D(60)))
    s = letter(env, h, pid)
    eid, _, _, body = new_visit(c, h, text="No known drug allergies. " + EXAM, allergy="penicillin", pid=pid)
    looks = lambda: owner_rows(env, "SELECT count(*) AS n FROM audit_logs WHERE action = 'READ' AND table_name = 'imaging_studies' AND record_id = %s AND detail->>'route' = '/encounters/{encounter_id}/listen'", str(s))[0]["n"]      # noqa: E731
    with monkeypatch.context() as m:
        m.setattr(b, "comes_back", lambda *a: 1 / 0)
        note = {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}
        r = c.post(f"/encounters/{eid}/listen", headers=h["provider"], json={"transcript": EXAM, **note})
        assert r.status_code == 200 and not [x for x in r.json()["facts"] if x.get("kind")] and looks() == 0
    assert "Hospital letter" in [x[0] for x in ask(env, h, eid, body)] and looks() == 1
    ask(env, h, eid, body)
    assert looks() == 1      # the same unchanged record, asked again by the page itself
