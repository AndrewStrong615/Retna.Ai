"""Target pressure and highest pressure per eye (app/pressure.py, audit C11.2): read from signed words, never from a box, and never an old one
once newer words name another."""

import pytest

from app import pressure
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def said(text):
    got, unsure = pressure.stated(text)
    return "unsure" if unsure else {e: v["mmhg"] for e, v in (got or {}).items()}


BOTH = lambda n: {"OD": n, "OS": n}   # noqa: E731


@pytest.mark.parametrize("text, target", [
    ("Target 18.", BOTH(18)),
    ("Target 18 both eyes.", BOTH(18)),
    ("Target 18 OD and OS.", BOTH(18)),
    ("POAG both eyes, moderate stage, target 18.", BOTH(18)),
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
def test_a_target_is_read(text, target):
    assert said(text) == target


@pytest.mark.parametrize("text", [
    "IOP at target.", "IOP not at target OS, add timolol.", "Add timolol to reach target.", "Target met both eyes.", "IOP at target, continue latanoprost, return in 4 months.",
    "IOP above target, start timolol 0.5% OU.", "IOP at target on 2 drops.", "Blood pressure target 130/80.", "A1c goal 7.", "Refractive target plano OD.", "Cataract OS, IOL target -0.50.",
    "Goal is comfort.", "Discussed goals of glaucoma treatment.", "Continue latanoprost.", "IOP 14 OU.", "", None])
def test_words_that_set_no_target(text):
    assert said(text) == {}


@pytest.mark.parametrize("text", [
    "Target low teens.", "Target 30% reduction from 28.", "Previous target 18.", "Lower target from 18 to 15.", "Target 18. New target 15.", "If progression, target 12.", "Target 18, left 15.",
    "Target 18 but 21 is fine.", "Target 45.", "Target 18/15.", "Needs a lower target.", "Will set target pressure after the field.", "Target 18 and 15.", "No target pressure set.", "Target 18 right left.",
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
    "Targeting low teens OU.", "Want IOP under 14 OU.", "Keep IOP below 12 OU.", "IOP should be 14 or less OU.", "Target IOP 12 OU and better blood pressure control.", "Lower the pressure target OU and watch BP."])
def test_an_unsure_target_is_never_a_number(text):
    got, unsure = pressure.stated(text)
    assert got is None and unsure and unsure.split()[0] in text


def test_long_text_is_quick():
    import time
    t = time.perf_counter()
    for text in ("target " * 3000, "OD target " * 2000, "IOP " * 5000 + "target 18", "target 18" + ", 1" * 4000, "target" + " is of at" * 3000, "IOP " + "24 22 " * 40 + "target 18 OU",
                 "right eye " * 28 + "target 18", "IOP " + "24 od, " * 38 + "target 18", "target " + "- " * 140 + "18", "Target 18. " * 1500, "target 18 " + "and " * 70):
        pressure.stated(text)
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


def test_target_and_highest_at_the_next_visits(env, h):
    pid, old = visit(env, h, day="2025-01-10", plan="Target 18 OU. Start latanoprost.", iop_od=31, iop_os=22)
    visit(env, h, pid, day="2025-06-10", plan="IOP at target. Continue.", iop_od=17, iop_os=24)
    glaucoma(env, h, pid)
    _, p = today(env, h, pid, iop_od=21)
    assert p["OD"] == {"target": {"mmhg": 18, "text": "18", "said": "Target 18 OU.", "on": "2025-01-10"}, "unsure": None, "highest": {"mmhg": 31, "on": "2025-01-10", "amended": False}}
    assert p["OS"]["highest"]["mmhg"] == 24 and p["OS"]["target"]["mmhg"] == 18
    assert env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["pressure"] == p
    # one eye changed later: the other keeps its own
    visit(env, h, pid, day="2025-09-10", plan="Target 14 left eye.")
    _, p = today(env, h, pid)
    assert (p["OD"]["target"]["mmhg"], p["OS"]["target"]["mmhg"], p["OS"]["target"]["on"]) == (18, 14, "2025-09-10")
    # newer words that cannot be read stand beside the old number, and nothing may be compared
    visit(env, h, pid, day="2025-10-10", plan="Target low teens both eyes.")
    _, p = today(env, h, pid)
    assert p["OD"]["unsure"] == p["OS"]["unsure"] == {"said": "Target low teens both eyes.", "on": "2025-10-10"} and p["OD"]["target"]["mmhg"] == 18
    # a later clear word ends that for its eye
    visit(env, h, pid, day="2025-11-10", plan="Target 13 OS.")
    _, p = today(env, h, pid)
    assert p["OD"]["unsure"] and p["OS"]["unsure"] is None and p["OS"]["target"]["mmhg"] == 13


def test_a_correction_after_signing_is_the_last_word(env, h):
    pid, eid = visit(env, h, plan="Target 18 OU.", iop_od=20)
    glaucoma(env, h, pid)
    assert env["client"].post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Target 13 OU, not 18."}).status_code == 201
    _, p = today(env, h, pid)
    assert p["OD"]["unsure"]["said"] == "Target 13 OU, not 18." and p["OD"]["highest"]["amended"]
    assert env["client"].post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Target 13 OU."}).status_code == 201
    _, p = today(env, h, pid)
    assert p["OS"]["target"]["mmhg"] == 13 and p["OS"]["unsure"] is None
    note = owner_rows(env, "SELECT note_id FROM notes WHERE encounter_id = %s AND kind = 'amendment' ORDER BY version DESC LIMIT 1", eid)[0]["note_id"]
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'notes' AND record_id = %s", str(note))


def test_corrections_without_the_word_and_corrections_of_older_visits(env, h):
    pid, old = visit(env, h, day="2026-01-05", plan="Target 18 OU.")
    glaucoma(env, h, pid)
    assert env["client"].post(f"/encounters/{old}/amend", headers=h["provider"], json={"text": "The 18 should be 13 OU."}).status_code == 201
    assert today(env, h, pid)[1]["OD"]["unsure"]["said"] == "The 18 should be 13 OU."
    # a newer visit, then the older one corrected today: what was written last counts
    visit(env, h, pid, day="2026-02-05", plan="Target 16 OU.")
    p = today(env, h, pid)[1]["OD"]
    assert p["target"]["mmhg"] == 16 and p["unsure"] is None              # the corrected 18 is no longer the one that counts
    assert env["client"].post(f"/encounters/{old}/amend", headers=h["provider"], json={"text": "Target 12 OU."}).status_code == 201
    assert today(env, h, pid)[1]["OD"]["target"]["mmhg"] == 12


def test_only_for_glaucoma_and_only_signed_visits_before_this_one(env, h):
    pid, _ = visit(env, h, text="Dry eye both eyes.", plan="Target low teens is not our aim.", iop_od=19)
    first, p = today(env, h, pid, iop_od=48)
    assert p is None                                                    # no glaucoma: nothing extra on the page
    assert env["client"].post(f"/patients/{pid}/problems", headers=h["provider"], json={"code": "Z83.511", "description": "Family history of glaucoma", "eye": "NA"}).status_code == 201
    assert today(env, h, pid)[1] is None
    glaucoma(env, h, pid)
    _, p = today(env, h, pid)
    assert p["OD"]["highest"]["mmhg"] == 19                             # the open visit's 48 is not signed
    visit(env, h, pid, day="2099-01-01", plan="Target 9 OU.", iop_od=55)
    assert env["client"].get(f"/encounters/{first}", headers=h["provider"]).json()["context"]["pressure"]["OD"]["highest"]["mmhg"] == 19


def test_a_target_alone_is_enough_and_other_roles_get_nothing(env, h):
    pid, eid = visit(env, h, text="Elevated pressure both eyes.", plan="Target 20 OU.", iop_od=26)
    new, p = today(env, h, pid)
    assert p["OD"]["target"]["mmhg"] == 20
    visit(env, h, pid, day="2026-04-01", text="Elevated pressure both eyes.", plan="Target low teens OU.")
    assert today(env, h, pid)[1]["OD"]["unsure"]                       # and newer words are not lost without a glaucoma on the list
    for role in ("frontdesk", "biller"):
        assert "pressure" not in env["client"].get(f"/patients/{pid}", headers=h[role]).json()
    # reading an old visit's words is in the audit log
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s", eid)


def test_a_visit_older_than_the_last_eight_is_still_read_and_logged(env, h):
    pid, eid = visit(env, h, day="2020-01-01", plan="Target 17 OU.", iop_od=33)
    for n in range(9):
        visit(env, h, pid, day=f"2024-0{n % 9 + 1}-01", iop_od=15)
    glaucoma(env, h, pid)
    before = len(owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s", eid))
    _, p = today(env, h, pid)
    assert p["OD"]["target"]["mmhg"] == 17 and p["OD"]["highest"]["mmhg"] == 33
    assert len(owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s", eid)) == before + 1


