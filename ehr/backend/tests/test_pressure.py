"""Target pressure and highest pressure per eye (app/pressure.py, pressure_routes.py, audit C11.2). The app never decides or offers a number: it shows the physician's own
signed words, and compares only with the target a physician typed."""
import time

import pytest

from app import pressure
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


@pytest.mark.parametrize("text", [
    "Target 18.",
    "Target 18 both eyes.",
    "Target 18 OD and OS.",
    "POAG both eyes, moderate stage, target 18.",
    "POAG both eyes. Target 16. Dry eye OU, artificial tears. Return in 12 weeks.",
    "Target IOP OD 18, OS 15.",
    "Target: OD 18, OS 15.",
    "Target OD 18 OS 15",
    "OD target 18, OS target 15.",
    "Right eye target 18, left eye 15.",
    "Target pressures are 18 right, 15 left.",
    "Target pressure less than 18 right eye and less than 15 left eye.",
    "Target 18 OD. Target 14 OS.",
    "POAG OD, target 16.",
    "Target 18, left eye.",
    "Target 12-14 OU, continue latanoprost, return in 12 weeks.",
    "Target 12 to 14 mmHg OU.",
    "Target of 16 or lower in the right eye.",
    "Target pressure eighteen in both eyes.",
    "Target twenty-one OU.",
    "Goal IOP under 15 OU.",
    "IOP goal: 14 left eye.",
    "Aim for IOP of 12 OU.",
    "Lower target to 14 OU.",
    "Target lowered to 14 OU.",
    "IOP above target of 18 OU.",
    "Target 16 OU, RTC 4 mo.",
    "target 18 ou cont latanoprost rtc 4 mo",
    "Set target IOP 16 OU.",
    "POAG OU, moderate, target 18.\nCataract OU.",
    "IOP 24 OD, 22 OS, target 16 OU, add dorzolamide.",
    "Progressing. Need to keep IOP under 14 OU.", "Want IOP under 14 OU.", "IOP should be 12 to 14 OU.", "Low teens OS given split fixation.", "Goal 14 OU.",
])
def test_words_about_the_target_are_shown(text):
    assert pressure.said(text)


@pytest.mark.parametrize("text", [
    "Target low teens.", "Target 30% reduction from 28.", "Previous target 18.", "Lower target from 18 to 15.", "Target 18. New target 15.", "If progression, target 12.", "Target 18, left 15.",
    "Target 18 but 21 is fine.", "Target 45.", "Target 18/15.", "Needs a lower target.", "Target 18 and 15.", "Target 18 right left.",
    # a number beside it that is not surely the pressure of today
    "IOP at target: 14 OD, 15 OS.", "IOP well above target: 28 OU.",
    # what stands behind it, in the same sentence or in a later one
    "Target 21 OU, now low teens.", "Target 18, mid teens left eye.", "Target 18 OU, too high given progression.", "Target 15 OD, lower OS.", "Target 18 OD, same OS.",
    "Target 18 OU. No, 15.", "Target 18. Left eye 15.", "Target 18 OU. Make that 15.", "Target 18 OU. That is too high now.", "Target 18. Sorry, 15.", "Target 18 OU. Continue drops. Sorry, 15.", "Target 18 both eyes. Continue latanoprost. Return in 3 months. Sorry, right eye only.", "Target 18 OU. Tears. Scratch that.",
    "Target 18 OU. Now 15 with progression.", "Target IOP OD: 18\nOS: 15",
    # if, once, someone else
    "In case of progression, target 12 OU.", "Eventually, target 12 OU.", "Initially, target 18 OU.", "Per Dr. Kim, target 14 OU.", "Her aunt has glaucoma, target 14.", "Dr. Kim's target was 14.",
    # which eye?
    "Cataract OS, POAG OD, target 15.", "Glaucoma left eye. Target 15.", "IOP 24 OD. Target 18.", "Timolol left eye, target 15.", "Right now, target 18.", "Patient left without drops, target 18.",
    # a change without a number
    "Tighten target OU.", "Relax target OS.", "Target should come down.", "Current target too high.", "No longer using a target.", "IOP at target but progressing, needs tighter target.", 
    "Targeting low teens OU.", "Target IOP 12 OU and better blood pressure control.", "Lower the pressure target OU and watch BP."])
def test_and_what_may_change_it_right_behind(text):
    words, _, _ = pressure.said(text)
    assert words.split()[-1] == text.split()[-1]


@pytest.mark.parametrize("text", [
    "IOP at target.", "No target pressure set.", "IOP above target at 24 OD, 22 OS, add timolol.", "IOP still above target at 24 OU.", "IOP not at target OS, add timolol.", "Add timolol to reach target.", "Target met both eyes.", "IOP at target, continue latanoprost, return in 4 months.",
    "IOP above target, start timolol 0.5% OU.", "IOP at target on 2 drops.", "Blood pressure target 130/80.", "A1c goal 7.", "Refractive target plano OD.", "Cataract OS, IOL target -0.50.",
    "Goal is comfort.", "Discussed goals of glaucoma treatment.", "Continue latanoprost.", "IOP 14 OU.", "Pressure has been stable.", "No change in target.", "Will reassess target.", "Will set target pressure after the field.", "", None])
def test_words_that_set_no_target_show_nothing(text):
    assert pressure.said(text) is None


@pytest.mark.parametrize("text, eyes", [("Target 18 OU.", "OD OS"), ("Target 18.", "OD OS"), ("Target 14 left eye.", "OS"), ("Target 14 OD.", "OD"), ("Target 18 OD, 15 OS.", "OD OS"), ("Right now, target 18.", "OD OS")])
def test_which_eye_the_words_are_about(text, eyes):
    assert pressure.said(text)[1] == set(eyes.split())


FORCE = {"OD": {"mmhg": 18}, "OS": {"mmhg": 18}}


@pytest.mark.parametrize("text", [
    "Progressing. Target now 14 OU, was 18. Add timolol.",
    "Target was 18 OU, now 14. Add timolol.",
    "Target currently 15 OU, previously 18.",
    "Prior target 18, now 15 OU.",
    "Target changed from 18, now 15 OU.",
    "Target today 15 OU, 18 before.",
    "Target 18. Want pressure 15 OU.",
    "Would like IOP 14 OU, target 18 previously.",
    "Target IOP 20/14. Add timolol OS.",
    "Target 20/18.",
    "Goal IOP 20/18.",
    "Targets 20/15 OD/OS.",
    "Target 18 OU. Continue latanoprost. Left eye should be 14.",
    "Target 18 OU. Continue latanoprost. OS 14.",
    "Target 18 OU. Continue latanoprost. For the left eye 14.",
    "Target 18 OU. Continue latanoprost. No wait, 14.",
    "Target 18 OU. Continue latanoprost. My mistake, 14.",
    "Target 18 OU. Continue latanoprost. Let's make it 14.",
    "Target 18 OU. Left eye fourteen.",
    "Keep IOP under 14mmHg OU.",
    "Goal <15.",
    "Goal 15 or lower.",
    "Goal mid-teens OU.",
    "Maintain IOP below 15 OU.",
    "IOP should stay below 15.",
    "Target 15mmHg OU, was 18.",
    "Target 18 OD, 15 OS.",
    "Target 18 OU, lower if possible.",
])
def test_anything_but_the_target_in_force_is_shown(text):
    words, _, _ = pressure.said(text)
    assert words and not pressure._in_force(words, FORCE)


@pytest.mark.parametrize("text", [
    "Target 18 OU. IOP 16 OD, 17 OS today.",
    "Target 18 OU. IOP 16/17 today. Continue latanoprost.",
    "Target 18 mmHg OU. HVF 24-2 stable.",
    "POAG OU, moderate, target 18. Continue latanoprost.",
    "Target 18.",
    "Goal IOP 18 OU. No change.",
    "Vision 20/14.",
    "Discussed sugar control. Goal under 7.",
    "Target 18 OD, 18 OS.",
])
def test_the_same_target_said_again_is_no_news(text):
    found = pressure.said(text)
    assert not found or pressure._in_force(found[0], FORCE)


def test_two_targets_are_compared_eye_by_eye():
    two = {"OD": {"mmhg": 18}, "OS": {"mmhg": 15}}
    assert pressure._in_force("Target 18 OD, 15 OS.", two) and not pressure._in_force("Target 15 OD, 18 OS.", two)
    assert pressure._in_force("Target 18 OD.", {"OD": {"mmhg": 18}}) and not pressure._in_force("Target 18 OU.", {"OD": {"mmhg": 18}})


def test_a_long_run_on_sentence_keeps_the_target_in_sight():
    text = "Patient seen today, " + "doing well with the drops, " * 20 + "target pressure lowered to 14, thank you"
    assert "lowered to 14" in pressure._cut(*[pressure.said(text)[0], text.index("target")])


def test_long_text_is_quick():
    t = time.perf_counter()
    for text in ("target " * 3000, "OD target " * 2000, "IOP " * 5000 + "target 18", "target 18" + ", 1" * 4000, "target" + " is of at" * 3000, "IOP " + "24 22 " * 40 + "target 18 OU",
                 "target " + "- " * 140 + "18", "Target 18. " * 1500, "Glaucoma. Target 18. " * 1000, "target " + "1" * 5000, "target" + " " * 5000 + "18"):
        words = pressure.said(text)
        assert words is None or len(pressure._cut(words[0])) <= 402 and pressure._in_force(words[0], FORCE) in (True, False)
    assert time.perf_counter() - t < 2


def visit(env, h, pid=None, day="2026-03-01", text="Primary open angle glaucoma both eyes, moderate stage.", plan="Continue latanoprost.", **tech):
    """A signed visit of that day, its assessment and plan as given."""
    c = env["client"]
    eid, pid, note, body = new_visit(c, h, tech=tech or None, pid=pid)
    import psycopg
    with psycopg.connect(env["owner"], autocommit=True) as conn:       # the words and the day are all that matters here
        conn.execute("UPDATE clinical_findings SET assessment_text = %s, plan_text = %s WHERE encounter_id = %s", (text, plan, eid))
        if not conn.execute("SELECT 1 FROM clinical_findings WHERE encounter_id = %s", (eid,)).fetchone():
            conn.execute("INSERT INTO clinical_findings (encounter_id, clinic_id, assessment_text, plan_text) SELECT encounter_id, clinic_id, %s, %s FROM encounters WHERE encounter_id = %s", (text, plan, eid))
        conn.execute("UPDATE encounters SET date_of_service = %s, status = 'signed', signed_at = now(), signed_by = provider_id WHERE encounter_id = %s", (day, eid))
    return pid, eid


def today(env, h, pid, **tech):
    eid = new_visit(env["client"], h, tech=tech or None, pid=pid)[0]
    return eid, env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["pressure"]


def glaucoma(env, h, pid):
    assert env["client"].post(f"/patients/{pid}/problems", headers=h["provider"], json={"code": "H40.1132", "description": "Primary open-angle glaucoma, moderate stage", "eye": "OU"}).status_code == 201


def set_target(env, h, pid, targets, was, role="provider"):
    return env["client"].post(f"/patients/{pid}/iop-target", headers=h[role], json={"targets": targets, "was": was})


def quotes(p):
    return [w["said"] for w in p["words"]]


NONE, BOTH = {"OD": None, "OS": None}, lambda n: {"OD": n, "OS": n}


def test_words_shown_then_the_target_typed_once(env, h):
    c = env["client"]
    pid, old = visit(env, h, day="2025-01-10", plan="Target 18 OU. Start latanoprost.", iop_od=31, iop_os=22)
    visit(env, h, pid, day="2025-06-10", plan="IOP at target. Continue.", iop_od=17, iop_os=24)
    glaucoma(env, h, pid)
    eid, p = today(env, h, pid, iop_od=21)
    assert p["OD"] == {"target": None, "highest": {"mmhg": 31, "on": "2025-01-10", "amended": False}} and p["OS"]["highest"]["mmhg"] == 24    # nothing is taken by itself
    assert p["words"] == [{"said": "Target 18 OU.", "on": "2025-01-10", "amended": False}]
    assert set_target(env, h, pid, BOTH(18), NONE).json() == BOTH(18)
    p = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["pressure"]
    assert p["words"] == [] and p["OD"]["target"]["mmhg"] == p["OS"]["target"]["mmhg"] == 18 and p["OD"]["target"]["by"]
    assert c.get(f"/patients/{pid}", headers=h["provider"]).json()["pressure"] == p
    # in the log: who set it, and that it was read
    row = str(owner_rows(env, "SELECT target_id FROM iop_targets WHERE patient_id = %s AND eye = 'OD'", pid)[0]["target_id"])
    assert {r["action"] for r in owner_rows(env, "SELECT action FROM audit_logs WHERE table_name = 'iop_targets' AND record_id = %s", row)} == {"CREATE", "READ"}
    # an old visit is shown as it was judged then
    assert c.get(f"/encounters/{old}", headers=h["provider"]).json()["context"]["pressure"]["OD"] == {"target": None, "highest": None}


def back(env, pid, day="2025-01-15"):
    """The targets set so far were set on that day."""
    import psycopg
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("ALTER TABLE iop_targets DISABLE TRIGGER USER")
        conn.execute("UPDATE iop_targets SET set_at = %s::date WHERE patient_id = %s", (day, pid))
        conn.execute("ALTER TABLE iop_targets ENABLE TRIGGER USER")


def test_newer_words_stand_beside_the_target_and_never_change_it(env, h):
    pid, _ = visit(env, h, day="2025-01-10", plan="Target 18 OU.")
    glaucoma(env, h, pid)
    set_target(env, h, pid, BOTH(18), NONE)
    back(env, pid)
    visit(env, h, pid, day="2025-08-10", plan="Target 18 OU. IOP 16/17 today.")                       # the same again: nothing new
    assert today(env, h, pid)[1]["words"] == []
    visit(env, h, pid, day="2025-09-10", plan="Target 15 right eye.")
    visit(env, h, pid, day="2025-10-10", plan="Low teens left eye.")
    p = today(env, h, pid)[1]
    assert p["OS"]["target"]["mmhg"] == p["OD"]["target"]["mmhg"] == 18 and quotes(p) == ["Low teens left eye.", "Target 15 right eye."]      # the newest words about each eye
    set_target(env, h, pid, {"OD": 15}, BOTH(18))
    assert quotes(today(env, h, pid)[1]) == ["Low teens left eye."]                                   # one eye done: the other one's words stay
    set_target(env, h, pid, {"OS": 13}, {"OD": 15, "OS": 18})
    visit(env, h, pid, day="2025-06-01", plan="Target 21 OU.")                                         # an older visit signed late is no news
    p = today(env, h, pid)[1]
    assert (p["OD"]["target"]["mmhg"], p["OS"]["target"]["mmhg"], p["words"]) == (15, 13, [])


def test_words_signed_after_the_target_was_typed_and_words_that_are_not_about_it(env, h):
    """A reviewer's cases: each of these newer targets was hidden while the old one stood there alone."""
    pid, _ = visit(env, h, day="2025-01-10", plan="Target 18 OU.")
    glaucoma(env, h, pid)
    set_target(env, h, pid, BOTH(18), NONE)
    back(env, pid)
    visit(env, h, pid, day="2025-08-10", plan="Progressing. Target now 14 OU, was 18. Add timolol.")
    visit(env, h, pid, day="2025-11-10", plan="IOP controlled at 18 OU, keep drops.")
    assert "Target now 14 OU, was 18." in quotes(today(env, h, pid)[1])
    set_target(env, h, pid, BOTH(16), BOTH(18))                               # typed at the start of today's visit, then today's note says something else
    from app.db import today as day
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(env["owner"], row_factory=dict_row) as conn:
        now = str(day(conn))
    visit(env, h, pid, day=now, plan="Lower target to 14 OU, add timolol.")
    assert quotes(today(env, h, pid)[1]) == ["Lower target to 14 OU, add timolol."]


def test_a_correction_after_signing_is_the_newest_word(env, h):
    pid, eid = visit(env, h, plan="Target 18 OU.", iop_od=20)
    glaucoma(env, h, pid)
    amend = lambda text: env["client"].post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": text}).status_code   # noqa: E731
    assert amend("Correction: 15, not 18.") == 201                        # does not say what it corrects: the words are marked
    p = today(env, h, pid)[1]
    assert quotes(p) == ["Correction: 15, not 18.", "Target 18 OU."] and [w["amended"] for w in p["words"]] == [False, True] and p["OD"]["highest"]["amended"]
    assert amend("Target 13 OU, not 18.") == 201
    assert quotes(today(env, h, pid)[1]) == ["Target 13 OU, not 18."]
    note = owner_rows(env, "SELECT note_id FROM notes WHERE encounter_id = %s AND kind = 'amendment' ORDER BY version DESC LIMIT 1", eid)[0]["note_id"]
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'notes' AND record_id = %s", str(note))
    assert env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["pressure"]["words"] == []     # the visit itself is shown as it was


def test_setting_changing_and_taking_away(env, h):
    pid, _ = visit(env, h)
    glaucoma(env, h, pid)
    assert set_target(env, h, pid, {"OD": 18}, NONE).json() == {"OD": 18}
    assert set_target(env, h, pid, {"OD": 15}, NONE).status_code == 409                                # the screen showed no target: somebody else set one
    assert set_target(env, h, pid, {"OS": 15}, NONE).status_code == 201                                # the other eye is not in question
    assert set_target(env, h, pid, {"OD": None}, {"OD": 18, "OS": 15}).json() == {"OD": None, "OS": 15}
    p = today(env, h, pid)[1]
    assert p["OD"]["target"] is None and p["OS"]["target"]["mmhg"] == 15
    for bad in ({"OD": 4}, {"OD": 31}, {"OD": "18"}, {"OD": 18.5}, {"OU": 18}, {}):
        assert set_target(env, h, pid, bad, {"OD": None, "OS": 15}).status_code == 422, bad
    for role in ("technician", "admin", "frontdesk", "biller"):
        assert set_target(env, h, pid, {"OD": 18}, {}, role).status_code == 403
    assert env["client"].post("/patients/00000000-0000-0000-0000-000000000000/iop-target", headers=h["provider"], json={"targets": {"OD": 18}, "was": {}}).status_code == 404
    import psycopg

    from app import config
    with psycopg.connect(config.DATABASE_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):      # nothing is rewritten, not even by the API's own role
        conn.execute("UPDATE iop_targets SET mmhg = 30")


def test_only_for_glaucoma_and_only_signed_visits_before_this_one(env, h):
    pid, _ = visit(env, h, text="Dry eye both eyes.", plan="Target low teens is not our aim.", iop_od=19)
    first, p = today(env, h, pid, iop_od=48)
    assert p is None                                                    # no glaucoma: nothing extra on the page
    for code, words in (("Z83.511", "Family history of glaucoma"), (None, "FH glaucoma"), (None, "No glaucoma")):
        assert env["client"].post(f"/patients/{pid}/problems", headers=h["provider"], json={"code": code, "description": words, "eye": "NA"}).status_code == 201
    assert today(env, h, pid)[1] is None
    glaucoma(env, h, pid)
    assert today(env, h, pid)[1]["OD"]["highest"]["mmhg"] == 19         # the open visit's 48 is not signed
    visit(env, h, pid, day="2099-01-01", plan="Target 9 OU.", iop_od=55)
    p = env["client"].get(f"/encounters/{first}", headers=h["provider"]).json()["context"]["pressure"]
    assert p["OD"]["highest"]["mmhg"] == 19 and quotes(p) == ["Target low teens is not our aim."]


def test_glaucoma_typed_without_a_code_counts(env, h):
    pid, _ = visit(env, h)
    assert env["client"].post(f"/patients/{pid}/problems", headers=h["provider"], json={"description": "Glaucoma, no field loss", "eye": "OU"}).status_code == 201
    assert today(env, h, pid)[1] is not None


def test_nothing_without_glaucoma_and_other_roles_get_nothing(env, h):
    pid, eid = visit(env, h, text="Dry eye both eyes.", plan="Discussed sugar control. Goal under 7. Target 20 OU.", iop_od=26)
    assert today(env, h, pid)[1] is None
    glaucoma(env, h, pid)
    assert quotes(today(env, h, pid)[1])
    for role in ("frontdesk", "biller"):
        assert "pressure" not in env["client"].get(f"/patients/{pid}", headers=h[role]).json()
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s", eid)
    # a target counts on when the diagnosis is taken off the list; a cancelled visit is not compared with anything
    set_target(env, h, pid, BOTH(12), NONE)
    for row in owner_rows(env, "SELECT problem_id FROM problems WHERE patient_id = %s AND code LIKE 'H40%%'", pid):
        assert env["client"].post(f"/problems/{row['problem_id']}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "wrong patient"}).status_code in (200, 201)
    new, p = today(env, h, pid, iop_od=17)
    assert p["OD"]["target"]["mmhg"] == 12
    cancel = lambda seen: env["client"].post(f"/encounters/{new}/cancel", headers=h["provider"], json={"reason": "opened by mistake", "seen": seen})   # noqa: E731
    assert cancel(cancel([]).json()["detail"]["has"]).status_code == 200
    assert env["client"].get(f"/encounters/{new}", headers=h["provider"]).json()["context"]["pressure"] is None


def test_a_visit_older_than_the_last_eight_is_still_read_and_logged(env, h):
    pid, eid = visit(env, h, day="2020-01-01", plan="Target 17 OU.", iop_od=33)
    for n in range(9):
        visit(env, h, pid, day=f"2024-0{n % 9 + 1}-01", iop_od=15)
    glaucoma(env, h, pid)
    count = lambda: len(owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s", eid))   # noqa: E731
    before, p = count(), today(env, h, pid)[1]
    assert quotes(p) == ["Target 17 OU."] and p["OD"]["highest"]["mmhg"] == 33 and count() > before
