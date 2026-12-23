"""Target pressure and highest pressure per eye (app/pressure.py, pressure_routes.py, audit C11.2). The app never decides a target: it shows the physician's own signed
words, offers a button where they are plain, and compares only with what a physician set."""
import time

import pytest

from app import pressure
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


BOTH = lambda n: {"OD": n, "OS": n}   # noqa: E731


@pytest.mark.parametrize("text, target", [
    ("Target 18.", BOTH(18)),
    ("Target 18 both eyes.", BOTH(18)),
    ("Target 18 OD and OS.", BOTH(18)),
    ("POAG both eyes, moderate stage, target 18.", BOTH(18)),
    ("POAG both eyes. Target 16. Dry eye OU, artificial tears. Return in 12 weeks.", BOTH(16)),
    ("Target IOP OD 18, OS 15.", {"OD": 18, "OS": 15}),
    ("Target: OD 18, OS 15.", {"OD": 18, "OS": 15}),
    ("Target OD 18 OS 15", {"OD": 18, "OS": 15}),
    ("OD target 18, OS target 15.", {"OD": 18, "OS": 15}),
    ("Right eye target 18, left eye 15.", {"OD": 18, "OS": 15}),
    ("Target pressures are 18 right, 15 left.", {"OD": 18, "OS": 15}),
    ("Target pressure less than 18 right eye and less than 15 left eye.", {"OD": 18, "OS": 15}),
    ("Target 18 OD. Target 14 OS.", {"OD": 18, "OS": 14}),
    ("POAG OD, target 16.", {"OD": 16}),
    ("Target 18, left eye.", {"OS": 18}),
    ("Target 12-14 OU, continue latanoprost, return in 12 weeks.", BOTH(14)),
    ("Target 12 to 14 mmHg OU.", BOTH(14)),
    ("Target of 16 or lower in the right eye.", {"OD": 16}),
    ("Target pressure eighteen in both eyes.", BOTH(18)),
    ("Target twenty-one OU.", BOTH(21)),
    ("Goal IOP under 15 OU.", BOTH(15)),
    ("IOP goal: 14 left eye.", {"OS": 14}),
    ("Aim for IOP of 12 OU.", BOTH(12)),
    ("Lower target to 14 OU.", BOTH(14)),
    ("Target lowered to 14 OU.", BOTH(14)),
    ("IOP above target of 18 OU.", BOTH(18)),
    ("Target 16 OU, RTC 4 mo.", BOTH(16)),
    ("target 18 ou cont latanoprost rtc 4 mo", BOTH(18)),
    ("Set target IOP 16 OU.", BOTH(16)),
    ("POAG OU, moderate, target 18.\nCataract OU.", BOTH(18)),
    ("IOP 24 OD, 22 OS, target 16 OU, add dorzolamide.", BOTH(16)),
])
def test_plain_words_are_offered(text, target):
    words, offer = pressure.said(text)
    assert offer == target and "arget" in words or "oal" in words or "Aim" in words


@pytest.mark.parametrize("text", [
    "IOP at target.", "IOP not at target OS, add timolol.", "Add timolol to reach target.", "Target met both eyes.", "IOP at target, continue latanoprost, return in 4 months.",
    "IOP above target, start timolol 0.5% OU.", "IOP at target on 2 drops.", "Blood pressure target 130/80.", "A1c goal 7.", "Refractive target plano OD.", "Cataract OS, IOL target -0.50.",
    "Goal is comfort.", "Discussed goals of glaucoma treatment.", "Continue latanoprost.", "IOP 14 OU.", "Pressure has been stable.", "No change in target.", "Will reassess target.", "Will set target pressure after the field.", "", None])
def test_words_that_set_no_target_show_nothing(text):
    assert pressure.said(text) is None


@pytest.mark.parametrize("text", [
    "Target low teens.", "Target 30% reduction from 28.", "Previous target 18.", "Lower target from 18 to 15.", "Target 18. New target 15.", "If progression, target 12.", "Target 18, left 15.",
    "Target 18 but 21 is fine.", "Target 45.", "Target 18/15.", "Needs a lower target.", "Target 18 and 15.", "No target pressure set.", "Target 18 right left.",
    # the pressure of today is no target (a reviewer's: 20 of 25 such sentences gave a number)
    "IOP still above target at 24 OU.", "IOP above target at 24 OD, 22 OS, add timolol.", "IOP at target: 14 OD, 15 OS.", "IOP at target 14 OU, continue latanoprost.", "IOP well above target: 28 OU.",
    # what stands behind it, in the same sentence or in a later one
    "Target 21 OU, now low teens.", "Target 18, mid teens left eye.", "Target 18 OU, too high given progression.", "Target 15 OD, lower OS.", "Target 18 OD, same OS.",
    "Target 18 OU. No, 15.", "Target 18. Left eye 15.", "Target 18 OU. Make that 15.", "Target 18 OU. That is too high now.", "Target 18. Sorry, 15.", "Target 18 OU. Continue drops. Sorry, 15.",
    "Target 18 OU. Now 15 with progression.", "Target IOP OD: 18\nOS: 15",
    # if, once, someone else
    "In case of progression, target 12 OU.", "Eventually, target 12 OU.", "Initially, target 18 OU.", "Per Dr. Kim, target 14 OU.", "Her aunt has glaucoma, target 14.", "Dr. Kim's target was 14.",
    # which eye?
    "Cataract OS, POAG OD, target 15.", "Glaucoma left eye. Target 15.", "IOP 24 OD. Target 18.", "Timolol left eye, target 15.", "Right now, target 18.", "Patient left without drops, target 18.",
    # a change without a number
    "Tighten target OU.", "Relax target OS.", "Target should come down.", "Current target too high.", "No longer using a target.", "IOP at target but progressing, needs tighter target.", "Goal lower OU.",
    "Targeting low teens OU.", "Target IOP 12 OU and better blood pressure control.", "Lower the pressure target OU and watch BP."])
def test_unsure_words_are_shown_without_a_button(text):
    words, offer = pressure.said(text)
    assert offer is None and words.split()[-1] == text.split()[-1]            # and the correction that follows is in the quote


@pytest.mark.parametrize("text", ["Target 18 OU. Outdated.", "Target 18 OU. Not realistic.", "Target 18 OU. Set by Dr. Kim, I disagree."])
def test_what_stands_right_behind_it_is_in_the_quote(text):
    assert pressure.said(text)[0] == text


def test_long_text_is_quick():
    t = time.perf_counter()
    for text in ("target " * 3000, "OD target " * 2000, "IOP " * 5000 + "target 18", "target 18" + ", 1" * 4000, "target" + " is of at" * 3000, "IOP " + "24 22 " * 40 + "target 18 OU",
                 "right eye " * 28 + "target 18", "IOP " + "24 od, " * 38 + "target 18", "target " + "- " * 140 + "18", "Target 18. " * 1500, "Glaucoma. Target 18. " * 1000, "target 18 " + "and " * 70):
        words = pressure.said(text)
        assert words is None or len(words[0]) <= 240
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


NONE = {"OD": None, "OS": None}


def test_offered_then_set_with_one_press(env, h):
    c = env["client"]
    pid, old = visit(env, h, day="2025-01-10", plan="Target 18 OU. Start latanoprost.", iop_od=31, iop_os=22)
    visit(env, h, pid, day="2025-06-10", plan="IOP at target. Continue.", iop_od=17, iop_os=24)
    glaucoma(env, h, pid)
    eid, p = today(env, h, pid, iop_od=21)
    assert p["OD"] == {"target": None, "highest": {"mmhg": 31, "on": "2025-01-10", "amended": False}} and p["OS"]["highest"]["mmhg"] == 24    # nothing is taken by itself
    assert p["words"] == {"said": "Target 18 OU.", "on": "2025-01-10", "offer": BOTH(18)}
    assert set_target(env, h, pid, p["words"]["offer"], NONE).json() == BOTH(18)
    p = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["pressure"]
    assert p["words"] is None and p["OD"]["target"]["mmhg"] == p["OS"]["target"]["mmhg"] == 18 and p["OD"]["target"]["by"]
    assert c.get(f"/patients/{pid}", headers=h["provider"]).json()["pressure"] == p
    # in the log: who set it, and that it was read
    row = str(owner_rows(env, "SELECT target_id FROM iop_targets WHERE patient_id = %s AND eye = 'OD'", pid)[0]["target_id"])
    assert {r["action"] for r in owner_rows(env, "SELECT action FROM audit_logs WHERE table_name = 'iop_targets' AND record_id = %s", row)} == {"CREATE", "READ"}
    # an old visit is shown as it was judged then
    assert c.get(f"/encounters/{old}", headers=h["provider"]).json()["context"]["pressure"]["OD"]["target"] is None


def test_newer_words_stand_beside_the_target_and_never_change_it(env, h):
    pid, _ = visit(env, h, day="2025-01-10", plan="Target 18 OU.")
    glaucoma(env, h, pid)
    set_target(env, h, pid, BOTH(18), NONE)
    visit(env, h, pid, day="2025-09-10", plan="Target 14 left eye.")
    p = today(env, h, pid)[1]
    assert p["OS"]["target"]["mmhg"] == 18 and p["words"]["offer"] == {"OS": 14}
    set_target(env, h, pid, {"OS": 14}, BOTH(18))
    visit(env, h, pid, day="2025-10-10", plan="Target low teens both eyes.")
    p = today(env, h, pid)[1]
    assert (p["OD"]["target"]["mmhg"], p["OS"]["target"]["mmhg"]) == (18, 14) and p["words"] == {"said": "Target low teens both eyes.", "on": "2025-10-10", "offer": None}
    assert set_target(env, h, pid, {"OD": 13}, {"OD": 18, "OS": 14}).status_code == 201             # typed after reading them
    assert today(env, h, pid)[1]["words"] is None
    visit(env, h, pid, day="2025-11-10", plan="Target 13 OD, 14 OS.")                                 # the same again: nothing to press
    assert today(env, h, pid)[1]["words"] is None


def test_a_correction_after_signing_is_the_newest_word(env, h):
    pid, eid = visit(env, h, plan="Target 18 OU.", iop_od=20)
    glaucoma(env, h, pid)
    assert env["client"].post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Target 13 OU, not 18."}).status_code == 201
    p = today(env, h, pid)[1]
    assert p["words"]["said"] == "Target 13 OU, not 18." and p["words"]["offer"] is None and p["OD"]["highest"]["amended"]
    note = owner_rows(env, "SELECT note_id FROM notes WHERE encounter_id = %s AND kind = 'amendment'", eid)[0]["note_id"]
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'notes' AND record_id = %s", str(note))
    assert env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["pressure"]["words"] is None     # the visit itself is shown as it was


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
    assert p["OD"]["highest"]["mmhg"] == 19 and p["words"]["offer"] is None


def test_glaucoma_typed_without_a_code_counts(env, h):
    pid, _ = visit(env, h)
    assert env["client"].post(f"/patients/{pid}/problems", headers=h["provider"], json={"description": "Glaucoma, no field loss", "eye": "OU"}).status_code == 201
    assert today(env, h, pid)[1] is not None


def test_a_plain_target_is_enough_and_other_roles_get_nothing(env, h):
    pid, eid = visit(env, h, text="Elevated pressure both eyes.", plan="Target 20 OU.", iop_od=26)
    assert today(env, h, pid)[1]["words"]["offer"] == BOTH(20)
    set_target(env, h, pid, BOTH(20), NONE)
    visit(env, h, pid, day="2026-04-01", text="Elevated pressure both eyes.", plan="Target low teens OU.")
    assert today(env, h, pid)[1]["words"]["said"] == "Target low teens OU."
    for role in ("frontdesk", "biller"):
        assert "pressure" not in env["client"].get(f"/patients/{pid}", headers=h[role]).json()
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s", eid)


def test_a_visit_older_than_the_last_eight_is_still_read_and_logged(env, h):
    pid, eid = visit(env, h, day="2020-01-01", plan="Target 17 OU.", iop_od=33)
    for n in range(9):
        visit(env, h, pid, day=f"2024-0{n % 9 + 1}-01", iop_od=15)
    glaucoma(env, h, pid)
    count = lambda: len(owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s", eid))   # noqa: E731
    before, p = count(), today(env, h, pid)[1]
    assert p["words"]["offer"] == BOTH(17) and p["OD"]["highest"]["mmhg"] == 33 and count() > before
