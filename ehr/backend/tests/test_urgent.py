"""Urgent measurements (app/urgent.py, audit C11.2): a pressure of 58 stood at place 11 of 15 with nothing marking it. And (C16.2) the words
of a call or a booking: once checked in, "sudden loss of vision" stood behind the routine visits."""
import datetime as dt
import json
import pathlib

import psycopg
import pytest
from psycopg.rows import dict_row

from app import urgent
from app.call_words import strongest, worrying
from tests.test_calls import _reason, answer, call, new_patient
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

DAY = dt.date(2026, 11, 3)


def was(**values):
    return {"encounter_id": "x", "date_of_service": DAY, **values}


def texts(now, *earlier):
    return [r["text"] for r in urgent.reasons(now, list(earlier))]


def test_pressure_limit():
    assert texts({"iop_od": 58, "iop_os": 16}) == ["pressure 58 right eye"]
    assert texts({"iop_od": 35, "iop_os": 36}) == ["pressure 36 left eye"]
    assert texts({"iop_od": 0, "iop_os": None}) == [] and texts(None) == []


@pytest.mark.parametrize("now, before, says", [
    # far worse than last time, measured the same way
    ({"va_sc_od": "HM"}, {"va_sc_od": "20/40"}, "vision HM right eye, was 20/40 on Nov 3, 2026"),
    ({"va_cc_os": "20/100"}, {"va_cc_os": "20/25 -2"}, "vision 20/100 left eye, was 20/25 -2 on Nov 3, 2026"),
    ({"va_cc_os": "20/80"}, {"va_cc_os": "20/20"}, "vision 20/80 left eye, was 20/20 on Nov 3, 2026"),
    ({"va_cc_od": "20/70"}, {"va_cc_od": "20/20"}, None),
    ({"va_sc_od": "20/50"}, {"va_sc_od": "20/25"}, None),          # three lines: within what a Snellen chart varies
    ({"va_sc_od": "CF 3 FT"}, {"va_sc_od": "20/200"}, "vision CF 3 FT right eye, was 20/200 on Nov 3, 2026"),
    ({"va_sc_od": "HM"}, {"va_sc_od": "HM"}, None),                # an old blind eye is not news every time
    ({"va_sc_od": "HM"}, {"va_sc_od": "CF 1 FT"}, None),
    ({"va_sc_od": "NLP"}, {"va_sc_od": "LP"}, "vision NLP right eye, was LP on Nov 3, 2026"),
    ({"va_sc_od": "NLP"}, {"va_sc_od": "NLP"}, None),
    ({"va_sc_od": "20/20"}, {"va_sc_od": "HM"}, None),
    # with and without glasses are not the same
    ({"va_sc_od": "20/200"}, {"va_cc_od": "20/20"}, None),
    ({"va_sc_od": "HM"}, {"va_cc_od": "20/20"}, "vision HM right eye, was 20/20 with glasses on Nov 3, 2026"),
    ({"va_sc_od": "CF"}, {"va_cc_od": "20/400"}, None),
    ({"va_cc_od": "20/200"}, {"va_sc_od": "20/40"}, "vision 20/200 right eye, was 20/40 without glasses on Nov 3, 2026"),
    ({"va_sc_od": "20/200", "va_cc_od": "20/20"}, {"va_sc_od": "20/30"}, None),   # reads 20/20 with glasses
    ({"va_sc_od": "20/200", "va_cc_od": "20/100"}, {"va_sc_od": "20/200", "va_cc_od": "20/20"}, "vision 20/100 right eye, was 20/20 on Nov 3, 2026"),
    # nothing to compare with
    ({"va_sc_od": "HM"}, {"va_sc_os": "20/20"}, "vision HM right eye, no earlier signed vision to compare"),
    ({"va_sc_od": "20/400"}, {}, None),
])
def test_vision_limits(now, before, says):
    assert texts(now, was(**before)) == ([says] if says else [])


def test_the_newest_comparable_visit_counts():
    old, new = was(va_sc_od="20/20"), was(va_sc_od="20/400")
    assert texts({"va_sc_od": "CF"}, new, old) == []
    assert texts({"va_sc_od": "CF"}, was(iop_od=12), old) == ["vision CF right eye, was 20/20 on Nov 3, 2026"]   # not measured in between
    assert texts({"va_sc_od": "CF"}) == ["vision CF right eye, no earlier signed vision to compare"]


@pytest.mark.parametrize("now, newer, older, says", [
    # after cataract surgery: bad years ago, good since, bad today (the old visit was measured the same way, the newer one was not)
    ({"va_cc_od": "20/200"}, {"va_sc_od": "20/20"}, {"va_cc_od": "20/200"}, "vision 20/200 right eye, was 20/20 without glasses on Nov 3, 2026"),
    ({"va_sc_od": "CF"}, {"va_cc_od": "20/20"}, {"va_sc_od": "20/400"}, "vision CF right eye, was 20/20 with glasses on Nov 3, 2026"),
    ({"va_sc_od": "HM"}, {"va_cc_od": "20/20"}, {"va_sc_od": "HM"}, "vision HM right eye, was 20/20 with glasses on Nov 3, 2026"),
    # bad without glasses last week says nothing about today with them: a short-sighted patient, measured once without
    ({"va_cc_od": "20/200"}, {"va_sc_od": "20/200"}, {"va_cc_od": "20/20"}, "vision 20/200 right eye, was 20/20 on Nov 3, 2026"),
    ({"va_cc_od": "CF 3 FT"}, {"va_sc_od": "20/400"}, {"va_cc_od": "20/20"}, "vision CF 3 FT right eye, was 20/20 on Nov 3, 2026"),
    ({"va_cc_od": "HM"}, {"va_sc_od": "CF"}, {"va_cc_od": "20/20"}, "vision HM right eye, was 20/20 on Nov 3, 2026"),
    ({"va_cc_od": "20/200", "va_sc_od": "20/400"}, {"va_sc_od": "20/400"}, {"va_cc_od": "20/20", "va_sc_od": "20/400"}, "vision 20/200 right eye, was 20/20 on Nov 3, 2026"),
    # known since last week: a better value years ago is not news
    ({"va_cc_od": "20/200"}, {"va_cc_od": "20/200"}, {"va_cc_od": "20/20"}, None),
    ({"va_sc_od": "20/200"}, {"va_sc_od": "20/200", "va_cc_od": "20/20"}, {"va_sc_od": "20/20"}, None),
    ({"va_cc_od": "HM"}, {"va_sc_od": "HM"}, {}, None),
    ({"va_cc_od": "CF"}, {"va_sc_od": "20/400"}, {}, "vision CF right eye, no earlier signed vision with glasses to compare"),
    ({"va_cc_od": "NLP"}, {"va_sc_od": "NLP"}, {"va_cc_od": "20/20"}, None),
    ({"va_cc_od": "HM"}, {"va_sc_od": "LP"}, {"va_cc_od": "20/20"}, None),
    ({"va_sc_od": "20/200"}, {"va_cc_od": "20/200"}, {"va_sc_od": "20/20"}, None),
    # after cataract surgery: good without glasses, blurred through the old ones
    ({"va_sc_od": "20/200", "va_cc_od": "20/200"}, {"va_sc_od": "20/20", "va_cc_od": "20/100"}, {}, "vision 20/200 right eye, was 20/20 without glasses on Nov 3, 2026"),
    ({"va_cc_od": "CF"}, {"va_sc_od": "20/20", "va_cc_od": "20/400"}, {}, "vision CF right eye, was 20/20 without glasses on Nov 3, 2026"),
    ({"va_sc_od": "20/20", "va_cc_od": "20/100"}, {"va_sc_od": "20/20", "va_cc_od": "20/100"}, {}, None),
    ({"va_sc_od": "HM"}, {"va_cc_od": "HM"}, {"va_sc_od": "20/40"}, None),
])
def test_an_old_visit_never_hides_a_newer_one(now, newer, older, says):
    assert texts(now, was(**newer), was(**older)) == ([says] if says else [])


def test_an_amended_note_is_said():
    assert texts({"va_sc_od": "HM"}, was(va_sc_od="20/40", amended=True)) == ["vision HM right eye, was 20/40 on Nov 3, 2026 (that note was amended later)"]


def test_ordinary_visits_are_not_urgent():
    visits = json.loads((pathlib.Path(__file__).parent / "whole_visits.json").read_text())
    assert {v["name"]: texts(v["base"]) for v in visits if texts(v["base"])} == {}


@pytest.mark.parametrize("p", [{"code": "H40.033", "description": "x"}, {"code": "H40.2231", "description": "x"}, {"code": None, "description": "Narrow angles OU"},
                               {"description": "narrow (occludable) angles"}, {"description": "Primary angle-closure suspect"}, {"description": "angle closure glaucoma"},
                               {"description": "anatomically narrow anterior chamber angles"}, {"description": "Angles are narrow"}, {"description": "PACG left eye"}, {"description": "plateau iris"},
                               *({"description": d} for d in ("Closed angle glaucoma", "closed angles", "closed-angle glaucoma", "Shallow anterior chamber", "NAG OS", "ACG", "PACS", "PAC OU", "AACG OS", "CACG", "APAC", "PACD", "Acute glaucoma attack left eye", "iris bombe", "narrow A/C", "shallow AC", "Dilate? No - narrow angles OU", "LPI done? No\nNarrow angles OU", "narrow angles. TMJ jaw pain",
                                                                    "Shallow angles", "slit angles", "AC shallow OU", "Anterior chamber is shallow", "Pupillary block glaucoma", "Acute angle glaucoma", "Narrow angels", "narow angles",
                                                                    "DO NOT DILATE OU", "Van Herick 1 OU", "Shaffer 0", "angel closure", "APACG", "CNAG", "narrow (Shaffer 1) iridocorneal angles", "occludable angles", "Narrow angles, no symptoms"))])
def test_narrow_angles_are_said_before_drops(p):
    assert len(urgent.before_drops([], [p])) == 1


def test_drops_say_nothing_for_ordinary_charts():
    problems = [{"code": "H40.1132", "description": "Primary open-angle glaucoma, bilateral, moderate stage"}, {"code": None, "description": "Open angle glaucoma"}, {"code": "H25.13", "description": "Age-related nuclear cataract"},
                {"code": "H40.013", "description": "Open angle with borderline findings, low risk"},
                *({"description": d} for d in ("PAC (premature atrial contractions)", "PAC - premature atrial contractions", "PACS images reviewed", "Van Herick 4", "Shaffer 3-4 OU", "No narrow angles", "not narrow", "Non occludable", "Acute glaucomatocyclitic crisis", "PACs", "Right angle of mandible fracture, closed", "Angles open, not narrow", "Non-occludable angles", "Angle recession glaucoma", "deep anterior chamber"))]
    assert urgent.before_drops([{"substance": s} for s in ("sulfa", "Penicillin", "latex", "Dilantin", "Dilaudid", "povidone-iodine", "pseudoephedrine", "ipratropium", "timolol", "phenytoin", "phenobarbital", "diphenhydramine", "Midol", "midazolam", "lidocaine", "ephedrine")], problems) == []
    assert urgent.before_drops([{"substance": s} for s in ("Tropicamide", "phenylephrine", "Cyclogyl", "atropine", "dilating drops")], []) == [
        "Allergy to Tropicamide", "Allergy to phenylephrine", "Allergy to Cyclogyl", "Allergy to atropine", "Allergy to dilating drops"]


@pytest.mark.parametrize("name", ["Mydfrin", "Altafrin", "Tropicacyl", "Mydcombi", "AK-Pentolate", "Pentolair", "Isopto Hyoscine", "phenylepherine", "Phenylephrin", "tropicimide",
                                  "Tropic-amide", "dilated drops", "pupil drops", "mydriatics", "cyclopentalate", "Neosynephrin", "drops for dilation", "dialating drops", "dilitation", "eye drop", "eye-drops", "Mydrin-P", "cyclogel", "tropicomide", "tropacamide", "phenyl ephrine", "Omidria", "Neofrin", "Ocu-Phrin", "cycloplegics", "midriatics", "Midriacyl", "phenylephedrine", "phenilephrine", "fenylephrine",
                                  "phenylefrine", "cyclogil", "homotropine", "Scopalamine", "belladonna", "hydroxyamfetamine", "ophthalmic drops", "eye gtts"])
def test_names_of_dilating_drops(name):
    assert urgent.before_drops([{"substance": name}], []) == [f"Allergy to {name}"]


# ---------- the routes ----------

def visit(c, h, pid, tech=None, day=None):
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid, **({"date_of_service": day} if day else {})}).json()["encounter_id"]
    if tech:
        assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json=tech).status_code == 200
    return eid


def row(c, h, eid, who="provider"):
    return next(e for e in c.get("/encounters", headers=h[who]).json() if e["encounter_id"] == eid)


def test_the_list_the_visit_and_the_technician_hear_of_it(env, h):
    c = env["client"]
    first, pid, _, body = new_visit(c, h, tech={"va_sc_od": "20/30", "va_sc_os": "20/25", "iop_od": 15})
    assert row(c, h, first)["urgent"] is None and row(c, h, first)["provider"]
    assert sign(c, h, first, body).status_code == 200
    eid = visit(c, h, pid)
    check = lambda **v: c.post(f"/encounters/{eid}/urgent-check", headers=h["technician"], json=v)   # noqa: E731
    # typed, nothing saved
    assert [r["text"] for r in check(iop_od=58).json()["urgent"]] == ["pressure 58 right eye"]
    assert row(c, h, eid)["urgent"] is None and c.get(f"/encounters/{eid}", headers=h["provider"]).json()["findings"] is None
    # a box that cannot be read never silences the others
    assert [r["text"] for r in check(iop_od="70", iop_os="16 ta").json()["urgent"]] == ["pressure 70 right eye"] and check(iop_od="5o").json()["urgent"] == []
    assert [r["text"] for r in check(iop_od="85", va_sc_od="nonsense").json()["urgent"]] == ["pressure 85 right eye"]
    assert check(pupils_od="x").status_code == 422
    # saved: the technician's answer, the list and the visit say the same, also before the intake is sent
    r = c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_od": 58, "va_sc_od": "HM"}).json()
    say = ["pressure 58 right eye", f"vision HM right eye, was 20/30 on {dt.date.today():%b} {dt.date.today().day}, {dt.date.today().year}"]
    assert [x["text"] for x in r["urgent"]] == say and r["iop_od"] == 58
    assert check(iop_od=16).json()["urgent"][0]["text"] == say[1]              # the typed value counts, the rest is on file
    for u in (row(c, h, eid)["urgent"], c.get(f"/encounters/{eid}", headers=h["provider"]).json()["urgent"]):
        assert u["first"] and [x["text"] for x in u["reasons"]] == say and u["noted_by"] is None
    # whoever is shown the earlier vision has read that visit
    for record, route in ((first, "/encounters"), (eid, "/encounters"), (eid, "/encounters/{encounter_id}/urgent-check")):   # and this one's
        assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'clinical_findings' AND record_id = %s AND detail->>'route' = %s", record, route)

    # the physician notes it: usual order again, still visible, with a name
    note = lambda seen, who="provider": c.post(f"/encounters/{eid}/urgent-noted", headers=h[who], json={"seen": seen})   # noqa: E731
    assert note(say, "technician").status_code == 403
    assert note(say[:1]).status_code == 409                                     # did not see all of it
    assert note(say).status_code == 200
    u = row(c, h, eid)["urgent"]
    assert not u["first"] and u["noted_by"] and u["noted_at"] and len(u["reasons"]) == 2
    # one of the two values is normal again: what is left is already known
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"iop_od": 30})
    assert not row(c, h, eid)["urgent"]["first"]
    # another urgent value is news
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"iop_od": 61})
    assert row(c, h, eid)["urgent"]["first"] and note(say).status_code == 409
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"iop_od": 15, "va_sc_od": "20/30"})
    assert row(c, h, eid)["urgent"] is None and note(["pressure 61 right eye"]).status_code == 409


def test_what_counts_as_known(env, h):
    c = env["client"]
    eid = new_visit(c, h, tech={"iop_od": 58, "va_sc_os": "HM"})[0]
    note = lambda: c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json={"seen": [r["text"] for r in row(c, h, eid)["urgent"]["reasons"]]}).status_code   # noqa: E731
    put = lambda **v: c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json=v)   # noqa: E731
    first = lambda: row(c, h, eid)["urgent"]["first"]   # noqa: E731
    assert first() and note() == 200 and not first()
    at = row(c, h, eid)["urgent"]["noted_at"]
    assert note() == 200 and row(c, h, eid)["urgent"]["noted_at"] == at      # pressed twice: the first time stays
    put(va_cc_os="HM")
    assert not first()                                                        # the same vision, now with glasses too
    put(iop_od=48)
    assert not first()                                                        # better than what was noted
    put(iop_od=59)
    assert first()
    put(iop_od=20)
    assert not first() and row(c, h, eid)["urgent"]["reasons"][0]["field"] == "va_cc_os"
    put(iop_od=48)
    assert first()                                                            # it was normal in between: news
    put(iop_od=20, va_sc_os="20/20", va_cc_os="20/20")
    assert row(c, h, eid)["urgent"] is None and owner_rows(env, "SELECT urgent_noted, urgent_noted_by, urgent_noted_at FROM encounters WHERE encounter_id = %s", eid)[0] == {
        "urgent_noted": None, "urgent_noted_by": None, "urgent_noted_at": None}


def test_only_the_visits_own_doctor_can_note_it(env, h):
    c = env["client"]
    eid = new_visit(c, h, tech={"iop_od": 58})[0]
    mine = owner_rows(env, "SELECT provider_id, clinic_id FROM encounters WHERE encounter_id = %s", eid)[0]
    seen = {"seen": ["pressure 58 right eye"]}
    assert c.get(f"/encounters/{eid}", headers=h["provider"]).json()["urgent"]["for"] is None
    with psycopg.connect(env["owner"], row_factory=dict_row) as conn:
        other = conn.execute("INSERT INTO users (clinic_id, email, full_name, role, password_hash) VALUES (%s, 'urgent-other@demo.example', 'Dr. Other', 'provider', 'x') RETURNING user_id",
                             (mine["clinic_id"],)).fetchone()["user_id"]
        conn.execute("UPDATE encounters SET provider_id = %s WHERE encounter_id = %s", (other, eid))
    assert c.get(f"/encounters/{eid}", headers=h["provider"]).json()["urgent"]["for"] == "Dr. Other"
    r = c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json=seen)
    assert r.status_code == 403 and "Dr. Other" in r.json()["detail"] and row(c, h, eid)["urgent"]["first"]
    with psycopg.connect(env["owner"], row_factory=dict_row) as conn:
        conn.execute("UPDATE users SET disabled_at = now() WHERE user_id = %s", (other,))
    assert c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json=seen).status_code == 200   # nobody else is left


def test_the_list_and_the_visit_agree_on_a_day_with_several_visits(env, h):
    c = env["client"]
    _, pid, _, _ = new_visit(c, h)
    eids = []
    for i in range(24):   # enough rows for the database to lose an order it was not asked for
        p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Same", "last_name": f"Day{i}", "dob": "1950-01-01"}).json()["patient_id"]
        e = visit(c, h, p, {"va_sc_od": "20/200"})
        eids.append(e)
        with psycopg.connect(env["owner"], row_factory=dict_row) as conn:
            for hour, va in ((10, "20/200"), (11, "20/200"), (12, "20/20")):
                old = conn.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service) SELECT clinic_id, patient_id, provider_id, '2026-03-01' "
                                   "FROM encounters WHERE encounter_id = %s RETURNING encounter_id", (e,)).fetchone()["encounter_id"]
                conn.execute("INSERT INTO clinical_findings (encounter_id, clinic_id, va_sc_od) SELECT encounter_id, clinic_id, %s FROM encounters WHERE encounter_id = %s", (va, old))
                conn.execute("UPDATE encounters SET status = 'signed', signed_at = '2026-03-01'::date + make_interval(hours => %s) WHERE encounter_id = %s", (hour, old))
    rows = {e["encounter_id"]: e for e in c.get("/encounters", headers=h["provider"]).json()}
    assert all(rows[e]["urgent"] and "was 20/20 on" in rows[e]["urgent"]["reasons"][0]["text"] for e in eids)


def test_the_front_desk_never_sees_the_noted_measurement(env, h):
    c = env["client"]
    eid, pid, _, _ = new_visit(c, h, tech={"iop_od": 58})
    doctor = str(owner_rows(env, "SELECT provider_id FROM encounters WHERE encounter_id = %s", eid)[0]["provider_id"])
    assert c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json={"seen": ["pressure 58 right eye"]}).status_code == 200
    a = c.post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": pid, "provider_id": doctor, "starts_at": dt.datetime.now(dt.timezone.utc).isoformat(), "reason": "x"})
    r = c.post(f"/appointments/{a.json()['appointment_id']}/check-in", headers=h["frontdesk"])
    assert r.status_code == 200 and r.json()["encounter"]["encounter_id"] == eid and "58" not in json.dumps({k: v for k, v in r.json()["encounter"].items() if "id" not in k and "_at" not in k}) and "urgent_noted" not in r.text


def test_a_signed_or_earlier_visit(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, tech={"iop_od": 48})
    assert row(c, h, eid)["urgent"]["first"]
    assert sign(c, h, eid, body).status_code == 200
    assert row(c, h, eid)["urgent"] is None
    assert c.post(f"/encounters/{eid}/urgent-check", headers=h["technician"], json={"iop_od": 50}).status_code == 409
    # an unsigned visit from an earlier day keeps its reason; a later visit is never its comparison
    old = visit(c, h, pid, {"va_sc_od": "20/20", "iop_od": 44}, "2026-03-02")
    late = next(e for e in c.get("/encounters/unsigned", headers=h["provider"]).json() if e["encounter_id"] == old)
    assert [r["text"] for r in late["urgent"]["reasons"]] == ["pressure 44 right eye"]


def test_another_clinic_cannot_ask(env, h):
    c = env["client"]
    eid = new_visit(c, h, tech={"iop_od": 48})[0]
    other = login(c, "provider@other.example")
    assert c.post(f"/encounters/{eid}/urgent-check", headers=other, json={"iop_od": 50}).status_code == 404
    assert c.post(f"/encounters/{eid}/urgent-noted", headers=other, json={"seen": ["pressure 48 right eye"]}).status_code == 404


def test_what_to_say_before_drops_is_on_the_visit(env, h):
    c = env["client"]
    eid, pid, _, _ = new_visit(c, h, allergy="Tropicamide")
    assert c.post(f"/patients/{pid}/problems", headers=h["technician"], json={"description": "Narrow angles", "eye": "OU"}).status_code == 201
    assert c.get(f"/encounters/{eid}", headers=h["technician"]).json()["context"]["before_drops"] == ["Problem list: Narrow angles", "Allergy to Tropicamide"]


# ---------- the words they came with, once they are here (audit C16.2) ----------

@pytest.mark.parametrize("said, why", [
    ("sudden loss of vision left eye an hour ago, like a curtain", ["loss of vision", "a curtain or shadow"]),
    ("says a curtain came down OS", ["a curtain or shadow"]),
    ("glaucoma check; booked for: sudden loss of vision left eye", ["loss of vision"]),
    ("flashes and floaters since last night", ["flashes"]),
    ("sudden double vision", ["double vision"]),
    ("excruciating eye pain, vomiting", ["pain", "feels ill"]),
    ("eye pain and can't see", ["loss of vision", "pain"]),
    ("injection 2 days ago, pain since last night", ["pain"]),
    ("bleach splashed in both eyes", ["an injury or something in the eye"]),
    ("hit in the eye with a baseball", ["an injury or something in the eye"]),
    ("grinding metal yesterday, eye scratchy", ["an injury or something in the eye"]),
    ("RD OS per optometrist", ["an eye emergency by name"]),
    ("retinal detachment follow up, now cannot see", ["loss of vision"]),
    ("hx RD other eye, same curtain now", ["a curtain or shadow"]),
    # who is calling, how old the patient is and what they had before say nothing against it (all of these were missed at first)
    ("mom says son got hit in the eye with a baseball", ["an injury or something in the eye"]),
    ("78 year old with curtain over left eye", ["a curtain or shadow"]),
    ("8 year old hit in eye with a stick", ["an injury or something in the eye"]),
    ("hx of glaucoma with severe eye pain and nausea", ["pain", "feels ill"]),
    ("had sudden vision loss last year, now sudden vision loss again", ["loss of vision"]),
    ("suden loss of vison OD", ["loss of vision"]),
    ("no pain, sudden blurry vision OD", ["change in vision"]),
    ("post op day 2 pain getting worse", ["pain"]),
    # a second reviewer: the patient is somebody's mother; a word of the past or a harmless one beside today's emergency
    ("mom has sudden vision loss OS, daughter calling", ["loss of vision"]), ("my dad has a curtain over his right eye", ["a curtain or shadow"]), ("diabetic for 20 years sudden loss of vision OD", ["loss of vision"]),
    ("RD OS needs surgery asap", ["an eye emergency by name"]), ("woke up blind in left eye, here for exam", ["loss of vision"]), ("suddenly can't see even with glasses", ["loss of vision"]),
    ("hit in eye while working with hammer", ["an injury or something in the eye"]), ("history of glaucoma sudden severe eye pain", ["pain"]), ("stable until sudden vision loss OD", ["loss of vision"]), ("prior RD OD sudden curtain OS", ["a curtain or shadow"]),
    ("vision in rt eye is just gone", ["loss of vision"]), ("IOP 17/55", ["an eye emergency by name"]), ("R.D. right eye", ["an eye emergency by name"]), ("perdió la visión de repente", ["loss of vision"]), ("le entró cemento en el ojo", ["an injury or something in the eye"]),
    ("vitrectomy 3 days ago, more pain", ["pain"]),
    # a third: the history typed behind the complaint without a comma, weeks ago, a mother who is the patient, a follow-up that is none
    ("sudden vision loss OD hx of diabetes", ["loss of vision"]), ("severe eye pain OD hx glaucoma", ["pain"]), ("severe pain s/p cataract surgery OD", ["pain"]), ("black curtain left eye started 2 weeks ago", ["a curtain or shadow"]),
    ("lost vision left eye 2 weeks ago", ["loss of vision"]), ("mom lost vision in left eye, wants her checked", ["loss of vision"]), ("blind in left eye since last night, needs exam", ["loss of vision"]), ("ER f/u retinal detachment", ["an eye emergency by name"]),
    ("glaucoma f/u lost vision in left eye", ["loss of vision"]), ("intense eye pain", ["pain"]), ("double vision started sunday", ["double vision"]), ("avastin yesterday, eye pain", ["pain"]),
    ("no pain, vision loss OD today", ["loss of vision"]), ("no flashes, floaters, sudden curtain OD now", ["a curtain or shadow"]), ("denies pain, sudden loss of vision OD", ["loss of vision"]),
])
def test_the_strongest_words(said, why):
    assert strongest(said) == why


@pytest.mark.parametrize("said", [
    "red eye", "red eye since yesterday", "corneal ulcer, follow-up", "corneal ulcer", "blurry vision OD", "blurry since last night", "new floaters", "eye pain", "irritation, contact lens wearer", "trouble reading small print",
    "can't see far, wants new glasses today", "retinal detachment f/u", "s/p RD repair OS 2024", "history of retinal tear, annual exam", "mother had a detachment, wants a check", "BRVO injection OD", "post op day 1 cataract OD", "1 day post op, a little sore",
    "no pain, no flashes, no vision loss", "gradual loss of vision over 2 years", "wet AMD, Eylea OD", "dry eyes, burning", "double vision for years, stable", "diabetic exam", "needs to be seen today", "cataract evaluation", "headache, blurry since last night", "", None,
    # what was, what is denied, somebody else's, and "and" is not "an d(ay)"
    "annual eye exam, had sudden vision loss last year", "history of sudden vision loss, routine", "mother had sudden vision loss, wants to be checked", "sudden vision loss 3 yrs ago, stable", "denies sudden vision loss",
    "no sudden vision loss, just blurry with old glasses", "no flashes no floaters no curtain", "flashes and floaters", "RD surgery today", "6 month f/u after retinal detachment", "works in chemical plant, annual", "can't see without my glasses, lost them today",
    # known for long, or harmless words that look like others
    "cataract eval, trouble seeing out of right eye", "wet AMD eval, 20/200 OS", "blind right eye, needs new rx", "acid reflux, eye exam", "on blood thinners, eyes watering", "asks which makeup remover is safe", "hay fever, itchy eyes", "stye, very painful",
    "vitreous detachment follow up", "asks about pain relief after surgery", "no flashes/floaters/curtain", "curtain rod store owner, annual", "can't see 20/20 with new glasses", "scratched eye 3 days ago feels better",
    "LOV 2 days ago OD, wants copy of rx", "HST results from sleep clinic", "denies flashes, floaters, or curtain", "glaucoma check, denies flashes, floaters, curtain", "(-) flashes (-) floaters (-) curtain", "no flashes, floaters, or vision loss, just blurry x 2 days",
    "lost readers yesterday, cant read", "broke glasses last night, trouble seeing", "on prednisone for GCA, eye check", "retinal tear s/p laser 2019, yearly", "T:wet amd inj OS, cant see well as usual", "T:dry eye discomfort"])
def test_words_that_leave_everybody_in_their_place(said):
    assert strongest(said and said.removeprefix("T:"), bool(said) and said.startswith("T:")) == []


def test_the_reviewers_ordinary_reasons_move_nobody():
    """Sentences written for the words of calls (test_calls.py): an errand never goes first, and the clear alarms among the reasons of bookings do."""
    known = json.loads((pathlib.Path(__file__).parent / "call_sentences.json").read_text())
    assert [s for k in ("ordinary", "booking_routine", "booking_errands") for s in known[k] if strongest(s)] == []
    assert sum(bool(strongest(s)) for s in known["booking_first"]) >= 33 and sum(bool(strongest(s)) for s in known["first"]) >= 100


def test_a_second_reviewers_reasons():
    """1,890 reasons of checked-in patients by three reviewers, sorted into first / colour / ordinary before anything was run. The numbers may only get better."""
    known = json.loads((pathlib.Path(__file__).parent / "here_sentences.json").read_text())
    first = {k: [s for s in known[k] if (strongest(s[2:], True) if s.startswith("T:") else strongest(s))] for k in known if k != "_"}
    assert len(first["second_first"]) >= 365 and len(first["second_colour"]) <= 4 and len(first["second_ordinary"]) <= 2, (len(first["second_first"]), first["second_colour"], first["second_ordinary"])
    assert len(first["third_first"]) >= 229 and not first["third_colour"] and len(first["third_ordinary"]) <= 7, (len(first["third_first"]), first["third_colour"], first["third_ordinary"])
    silent = [s for s in known["first"] if s not in first["first"] and not worrying(s.removeprefix("T:"), booked=True, treated=s.startswith("T:"))]
    assert len(first["first"]) >= 339 and not first["colour"] and len(first["ordinary"]) <= 2 and len(silent) <= 1, (len(first["first"]), first["colour"], first["ordinary"], silent)


def _in(c, h, pid, reason, **more):
    """Booked by the desk and checked in: the visit's id."""
    a = _reason(c, h["frontdesk"], pid, reason, **more).json()
    return c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]


def reasons_of(c, h, eid, who="provider"):
    u = row(c, h, eid, who)["urgent"]
    return u and [r["text"] for r in u["reasons"]]


def test_checked_in_with_urgent_words(env, h):
    c = env["client"]
    eid, routine, red = (_in(c, h, new_patient(c, h["frontdesk"]), r) for r in ("sudden loss of vision left eye an hour ago, like a curtain", "glaucoma follow-up", "red eye since yesterday"))
    for who in ("technician", "provider"):
        assert row(c, h, eid, who)["urgent"]["first"] and reasons_of(c, h, eid, who) == ["loss of vision, a curtain or shadow, left eye"] and row(c, h, eid, who)["worry"] == []
        assert row(c, h, routine, who)["urgent"] is None and row(c, h, routine, who)["worry"] == []
        assert row(c, h, red, who)["urgent"] is None and row(c, h, red, who)["worry"] == ["red eye since yesterday"]      # in colour, in its place
    call_id = c.get(f"/patients/{row(c, h, eid)['patient_id']}", headers=h["provider"]).json()["calls"][0]["call_id"]
    note = lambda seen: c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json={"seen": seen}).status_code      # noqa: E731
    assert note(["loss of vision"]) == 409 and note(reasons_of(c, h, eid)) == 200
    u = row(c, h, eid)["urgent"]
    assert not u["first"] and u["noted_by"] and u["reasons"][0]["field"] == "said"                     # nothing was measured yet
    # what is measured later is news, and what was noted about the words stays noted when it was a slip
    c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_os": 52})
    assert row(c, h, eid)["urgent"]["first"] and reasons_of(c, h, eid) == ["pressure 52 left eye", "loss of vision, a curtain or shadow, left eye"]
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"iop_os": 15})
    assert not row(c, h, eid)["urgent"]["first"] and row(c, h, eid)["urgent"]["noted_by"]
    # the same in the technician's words is no news; other urgent words are
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": "curtain over the left eye, lost vision this morning"})
    assert not row(c, h, eid)["urgent"]["first"] and len(reasons_of(c, h, eid)) == 1
    # nor can the words of the booking be typed away
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": "blurry"})
    assert reasons_of(c, h, eid) == ['booked for: "sudden loss of vision left eye an hour ago, like a curtain"']
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": "sudden loss of vision left eye, a curtain, severe pain"})
    assert row(c, h, eid)["urgent"]["first"]
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'patient_calls' AND record_id = %s", call_id)


def test_the_doctors_note_takes_over_from_the_words(env, h):
    """Once there is a note the words stand in it: a measurement still counts."""
    c = env["client"]
    eid = _in(c, h, new_patient(c, h["frontdesk"]), "sudden loss of vision left eye")
    other = _in(c, h, new_patient(c, h["frontdesk"]), "new floaters")
    assert row(c, h, eid)["urgent"]["first"] and row(c, h, other)["worry"]
    for e in (eid, other):
        assert c.post(f"/encounters/{e}/process", headers=h["provider"], json={"transcript": "Vision 20/20 both eyes. Assessment: dry eye. Plan: artificial tears."}).status_code == 200
        assert row(c, h, e)["urgent"] is None and row(c, h, e)["worry"] == []


def test_come_today_stays_with_the_visit(env, h):
    c, desk, doc = env["client"], h["frontdesk"], h["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "eye feels odd since the weekend")["call_id"]
    assert answer(c, doc, cid, "today").status_code == 201
    eid = c.post("/encounters", headers=h["technician"], json={"patient_id": pid, "chief_complaint": "walk-in", "provider_id": c.get("/providers", headers=desk).json()[0]["user_id"]}).json()["encounter_id"]      # nobody booked them
    text, = reasons_of(c, h, eid, "technician")
    assert text.endswith('said "come today", on the phone: "eye feels odd since the weekend"') and row(c, h, eid)["urgent"]["first"]
    assert reasons_of(c, h, _in(c, h, pid, "eye feels odd since the weekend")) and len(row(c, h, eid)["urgent"]["reasons"]) == 1
    # seen for it: a later visit is an ordinary one
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE patient_id = %s RETURNING 1", pid)
    assert row(c, h, _in(c, h, pid, "glaucoma follow-up"))["urgent"] is None


@pytest.mark.parametrize("what, first, worry", [
    (None, False, True), ("callback", False, True), ("week", False, True), ("booked", False, True), ("today", True, False),
    ("line", False, False), ("spoke", False, False), ("mistake", False, False)])
def test_what_the_doctor_answered_on_the_phone(env, h, what, first, worry):
    c, desk, doc = env["client"], h["frontdesk"], h["provider"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "red eye, sticky")["call_id"]
    a = _reason(c, desk, pid, "glaucoma follow-up").json()
    if what == "mistake":
        assert c.post(f"/calls/{cid}/mistake", headers=desk, json={"reason": "another patient"}).status_code < 300
    elif what:
        assert answer(c, doc, cid, what, **({"words": "use tears"} if what == "line" else {})).status_code == 201
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    r = row(c, h, eid, "technician")
    assert bool(r["urgent"]) is first and r["worry"] == (['on the phone: "red eye, sticky"'] if worry else [])


def test_strong_words_on_the_phone_that_the_booking_does_not_repeat(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    call(c, desk, pid, "right eye went black an hour ago")
    eid = _in(c, h, pid, "check-up")
    assert reasons_of(c, h, eid) == ['on the phone: "right eye went black an hour ago"'] and row(c, h, eid)["urgent"]["first"]
    other = _in(c, h, new_patient(c, desk), "check right eye", eye_problem=True)                       # no known word: the desk pressed "Eye problem"
    assert row(c, h, other)["urgent"] is None and row(c, h, other)["worry"] == ["check right eye"]


def test_pain_soon_after_a_treatment_on_the_chart(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid, plain = new_patient(c, desk), new_patient(c, desk)
    c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "drug": "aflibercept (Eylea)", "eye": "OD", "done_on": str(dt.date.today() - dt.timedelta(days=2))})
    assert reasons_of(c, h, _in(c, h, pid, "eye pain, getting worse")) == ["pain"] and reasons_of(c, h, _in(c, h, plain, "eye pain, getting worse")) is None


def _answered(env, c, doc, cid, *whats):
    for w in whats:
        was = owner_rows(env, "SELECT answer_id FROM call_answers WHERE call_id = %s ORDER BY answered_at DESC LIMIT 1", cid)
        assert answer(c, doc, cid, w, was=str(was[0]["answer_id"]) if was else None, **({"words": "Go to the ER"} if w == "line" else {})).status_code == 201


@pytest.mark.parametrize("whats, first", [(["callback", "spoke"], True), (["today", "spoke"], True), (["today", "callback", "spoke"], True), (["today"], True), (["line"], False), (["today", "line"], False), (["today", "week"], False), (["booked"], False)])
def test_a_talk_on_the_phone_never_wipes_out_the_strongest_words(env, h, whats, first):
    """The doctor calls back, says come, and the patient arrives as "check-up": the technician must not let them wait."""
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "lost all vision in the right eye suddenly an hour ago")["call_id"]
    a = _reason(c, desk, pid, "check-up").json()
    _answered(env, c, h["provider"], cid, *whats)
    r = row(c, h, c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"], "technician")
    assert bool(r["urgent"] and r["urgent"]["first"]) is first and (first or len(r["worry"]) == 1 and "lost all vision" in r["worry"][0])


@pytest.mark.parametrize("days, said, whats, first, worry", [
    (10, "eye feels odd", ["today"], False, True), (2, "eye feels odd", ["today"], True, False), (10, "sudden loss of vision", [], True, False), (10, "sudden loss of vision", ["spoke"], False, True),
    (10, "red eye, sticky", [], False, True), (15, "sudden loss of vision", ["today"], False, False)])
def test_an_older_call_says_its_day_and_come_today_wears_off(env, h, days, said, whats, first, worry):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, said)["call_id"]
    _answered(env, c, h["provider"], cid, *whats)
    owner_rows(env, "UPDATE patient_calls SET taken_at = taken_at - %s * interval '1 day' WHERE call_id = %s RETURNING 1", days, cid)
    owner_rows(env, "UPDATE call_answers SET answered_at = answered_at - %s * interval '1 day' WHERE call_id = %s RETURNING 1", days, cid) if whats else None
    r = row(c, h, _in(c, h, pid, "glaucoma follow-up"))
    assert (bool(r["urgent"]), bool(r["worry"])) == (first, worry)
    on = dt.date.today() - dt.timedelta(days=days)
    assert not (first or worry) or f" on {on:%b} {on.day}" in ((r["urgent"] or {"reasons": [{"text": ""}]})["reasons"][0]["text"] + "".join(r["worry"]))


def test_another_doctors_visit_that_day_is_not_the_visit_for_the_call(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "lost all vision in the right eye suddenly")["call_id"]
    _answered(env, c, h["provider"], cid, "today")
    field, retina = _in(c, h, pid, "visual field"), _in(c, h, pid, "retina, per Dr")
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now(), provider_id = (SELECT user_id FROM users WHERE email = 'admin@demo.example') WHERE encounter_id = %s RETURNING 1", field)
    assert row(c, h, retina)["urgent"]["first"]


def test_seen_yesterday_and_not_signed_yet(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "sudden loss of vision")["call_id"]
    eid = _in(c, h, pid, "check-up")
    assert c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Assessment: dry eye. Plan: tears."}).status_code == 200
    owner_rows(env, "UPDATE encounters SET created_at = created_at - interval '1 day', date_of_service = date_of_service - 1 WHERE encounter_id = %s RETURNING 1", eid)
    owner_rows(env, "UPDATE patient_calls SET taken_at = taken_at - interval '25 hours' WHERE call_id = %s RETURNING 1", cid)
    r = row(c, h, _in(c, h, pid, "glasses check"))
    assert r["urgent"] is None and r["worry"] == []


def test_the_other_eye_is_news(env, h):
    c = env["client"]
    eid = _in(c, h, new_patient(c, h["frontdesk"]), "sudden loss of vision right eye")
    assert c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json={"seen": reasons_of(c, h, eid)}).status_code == 200 and not row(c, h, eid)["urgent"]["first"]
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": "now sudden loss of vision LEFT eye as well"})
    assert row(c, h, eid)["urgent"]["first"] and "loss of vision, left eye" in reasons_of(c, h, eid)


def test_a_treatment_long_ago_or_taken_off_the_chart_does_not_count(env, h):
    c, desk = env["client"], h["frontdesk"]
    for days, off in ((40, False), (2, True)):
        pid = new_patient(c, desk)
        c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "drug": "aflibercept (Eylea)", "eye": "OD", "done_on": str(dt.date.today() - dt.timedelta(days=days))})
        if off:
            tid, = owner_rows(env, "SELECT treatment_id FROM treatments WHERE patient_id = %s", pid)
            assert c.post(f"/treatments/{tid['treatment_id']}/remove", headers=h["provider"], json={"reason": "wrong patient"}).status_code < 300
        assert reasons_of(c, h, _in(c, h, pid, "eye pain")) is None


def _older(env, cid, days, said=True):
    owner_rows(env, "UPDATE patient_calls SET taken_at = taken_at - %s * interval '1 day' WHERE call_id = %s RETURNING 1", days, cid) if said else None
    owner_rows(env, "UPDATE call_answers SET answered_at = answered_at - %s * interval '1 day' WHERE call_id = %s RETURNING 1", days, cid)


@pytest.mark.parametrize("days, first", [(2, True), (3, True), (4, False)])
@pytest.mark.parametrize("what, said", [("today", "eye feels odd"), ("spoke", "suddenly lost vision left eye")])
def test_come_today_counts_whole_days(env, h, days, first, what, said):
    """Friday at 9 to Monday at 10 is more than 72 hours."""
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, said)["call_id"]
    _answered(env, c, h["provider"], cid, what)
    owner_rows(env, "UPDATE call_answers SET answered_at = date_trunc('day', answered_at) - %s * interval '1 day' + interval '1 minute' WHERE call_id = %s RETURNING 1", days, cid)      # early that morning
    owner_rows(env, "UPDATE patient_calls SET taken_at = taken_at - 9 * interval '1 day' WHERE call_id = %s RETURNING 1", cid)                                                            # the talk counts, not the call
    r = row(c, h, _in(c, h, pid, "check-up"))
    assert bool(r["urgent"]) is first and bool(r["worry"]) is not first


@pytest.mark.parametrize("what", ["week", "booked", "line"])
def test_a_booking_the_doctor_has_answered_is_not_judged_again_by_its_own_words(env, h, what):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "sudden loss of vision left eye").json()
    cid = c.get(f"/patients/{pid}", headers=desk).json()["calls"][0]["call_id"]
    _answered(env, c, h["provider"], cid, what)
    _older(env, cid, 20)
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    assert row(c, h, eid)["urgent"] is None and row(c, h, eid)["worry"] == ["sudden loss of vision left eye"]
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": "sudden loss of vision, both eyes now"})      # said today
    assert row(c, h, eid)["urgent"]["first"]


def test_a_booking_nobody_answered_stays_first_and_says_its_day(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "sudden loss of vision left eye").json()
    cid = c.get(f"/patients/{pid}", headers=desk).json()["calls"][0]["call_id"]
    _older(env, cid, 20)      # booked more than two weeks ahead
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"]
    assert row(c, h, eid)["urgent"]["first"]
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": "check"})
    on = dt.date.today() - dt.timedelta(days=20)
    assert reasons_of(c, h, eid) == [f'booked on {on:%b} {on.day} for: "sudden loss of vision left eye"']


def test_noted_words_and_worse_ones(env, h):
    """The same words are no news wherever they stand; blurred vision that became lost vision is."""
    c, desk = env["client"], h["frontdesk"]
    note = lambda eid: c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json={"seen": reasons_of(c, h, eid)}).status_code      # noqa: E731
    say = lambda eid, w: c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": w})      # noqa: E731
    pid = new_patient(c, desk)
    call(c, desk, pid, "suddenly lost vision left eye")
    eid = _in(c, h, pid, "check-up")
    assert note(eid) == 200
    say(eid, "sudden loss of vision left eye")
    assert not row(c, h, eid)["urgent"]["first"]
    eid = _in(c, h, new_patient(c, desk), "sudden blurry vision left eye")
    assert reasons_of(c, h, eid) == ["change in vision, left eye"] and note(eid) == 200
    say(eid, "sudden blurry vision left eye, now cannot see anything")
    assert row(c, h, eid)["urgent"]["first"]


@pytest.mark.parametrize("what", ["booked", "week", "line"])
def test_a_new_call_after_an_answered_booking(env, h, what):
    """The booking says it and a doctor has answered it; then the patient calls that it is worse, and nobody answers: that call must not hide behind the first."""
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "sudden loss of vision left eye").json()
    _answered(env, c, h["provider"], c.get(f"/patients/{pid}", headers=desk).json()["calls"][0]["call_id"], what)
    call(c, desk, pid, "sudden loss of vision left eye, now totally gone")
    r = row(c, h, c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"])
    assert r["urgent"]["first"] and [x["text"] for x in r["urgent"]["reasons"]] == ['on the phone: "sudden loss of vision left eye, now totally gone"']


def test_a_refill_does_not_wipe_out_what_was_said(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    cid = call(c, desk, pid, "right eye very red and sticky")["call_id"]
    a = _reason(c, desk, pid, "check-up").json()
    _answered(env, c, h["provider"], cid, "today")
    owner_rows(env, "INSERT INTO call_answers (answer_id, clinic_id, call_id, answer, refills, answered_by, answered_at) SELECT gen_random_uuid(), clinic_id, call_id, 'refill', '[{\"line\": \"x\"}]', answered_by, now() FROM call_answers WHERE call_id = %s RETURNING 1", cid)
    assert row(c, h, c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"])["urgent"]["first"]


def test_come_today_never_takes_the_booking_s_own_words_away(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)
    a = _reason(c, desk, pid, "sudden loss of vision left eye").json()
    cid = c.get(f"/patients/{pid}", headers=desk).json()["calls"][0]["call_id"]
    _answered(env, c, h["provider"], cid, "today")
    _older(env, cid, 5)
    assert row(c, h, c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"])["urgent"]["first"]


def test_noted_with_both_eyes_does_not_hide_the_other_one(env, h):
    c = env["client"]
    eid = _in(c, h, new_patient(c, h["frontdesk"]), "sudden loss of vision left eye, severe pain right eye")
    assert c.post(f"/encounters/{eid}/urgent-noted", headers=h["provider"], json={"seen": reasons_of(c, h, eid)}).status_code == 200 and not row(c, h, eid)["urgent"]["first"]
    c.put(f"/encounters/{eid}/findings?confirm=true", headers=h["technician"], json={"chief_complaint": "now sudden loss of vision right eye too"})
    assert row(c, h, eid)["urgent"]["first"]


def test_which_calls_do_not_count(env, h):
    c, desk = env["client"], h["frontdesk"]
    pid = new_patient(c, desk)                      # taken off as a mistake
    cid = call(c, desk, pid, "suddenly lost vision left eye")["call_id"]
    a = _reason(c, desk, pid, "check-up").json()
    assert c.post(f"/calls/{cid}/mistake", headers=desk, json={"reason": "another patient"}).status_code < 300
    r = row(c, h, c.post(f"/appointments/{a['appointment_id']}/check-in", headers=desk).json()["encounter"]["encounter_id"])
    assert r["urgent"] is None and r["worry"] == []
    pid = new_patient(c, desk)                      # a cancelled visit has not seen anybody
    cid = call(c, desk, pid, "suddenly lost vision left eye")["call_id"]
    eid = _in(c, h, pid, "check-up")
    assert c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "wrong day chosen"}).status_code < 300
    assert row(c, h, _in(c, h, pid, "glaucoma check"))["urgent"]["first"]
    pid = new_patient(c, desk)                      # seen by another doctor on an earlier day
    cid = call(c, desk, pid, "suddenly lost vision left eye")["call_id"]
    eid = _in(c, h, pid, "check-up")
    owner_rows(env, "UPDATE encounters SET status = 'signed', signed_at = now(), date_of_service = date_of_service - 1, provider_id = (SELECT user_id FROM users WHERE email = 'admin@demo.example') WHERE encounter_id = %s RETURNING 1", eid)
    assert row(c, h, _in(c, h, pid, "glaucoma check"))["urgent"] is None
    pid = new_patient(c, desk)                      # nothing but quotation marks
    call(c, desk, pid, '""""')
    assert "" not in row(c, h, _in(c, h, pid, "glaucoma check"))["worry"]


@pytest.mark.parametrize("days, first", [(30, True), (31, False)])
def test_how_long_a_treatment_counts(env, h, days, first):
    c = env["client"]
    pid = new_patient(c, h["frontdesk"])
    c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "drug": "aflibercept (Eylea)", "eye": "OD", "done_on": str(dt.date.today() - dt.timedelta(days=days))})
    assert bool(reasons_of(c, h, _in(c, h, pid, "eye pain"))) is first
