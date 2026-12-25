"""What the record holds, over the years, beside a drug or a disease that needs a yearly test (app/watching.py): a line with two dates, never that something is due, and silence whenever the test may have been done."""
import datetime as dt
import json
import pathlib
import random
import re
import uuid

import psycopg
import pytest

from app import watching
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_demo_engine import confirm_items
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_recap import D, T, back, lines, listed, open_visit, owner

HCQ = {"name": "Plaquenil 200 mg", "since": D(6 * 365)}
POAG = {"code": "H40.1132", "description": "Primary open-angle glaucoma, bilateral, moderate stage", "since": D(900)}
DM = {"code": "E11.9", "description": "Type 2 diabetes", "since": D(900)}


def v(n, words="Stable.", codes=(), behind=False):
    return watching.entry(D(n), words, [watching.CODES[c] for c in codes if c in watching.CODES] + ["retina"] * behind)


def say(meds=(), problems=(), studies=(), visits=(), orders=(), blind=False):
    return [x["text"] for x in watching.lines(T, list(meds), list(problems), [*visits, *(watching.entry(D(n), "", [k], k == "outside_report") for k, n in studies), *(watching.entry(T, o) for o in orders)], blind)]


def day(n):
    return f"{D(n):%b} {D(n).day}, {D(n).year}"


def test_a_line_says_what_is_on_file_with_its_day():
    assert say([HCQ]) == [f"Plaquenil 200 mg on the medication list at least since {day(2190)}. Stored scans, exams and billed tests here: no OCT of the macula or visual field"]
    assert say([HCQ], studies=[("oct_macula", 900), ("visual_field", 1500)]) == [f"Plaquenil 200 mg on the medication list at least since {day(2190)}. Stored scans, exams and billed tests here: OCT of the macula or visual field, the last of {day(900)}"]
    assert say(problems=[POAG], visits=[v(800, codes=["92083"])]) == [f"Glaucoma on the problem list at least since {day(900)}. Stored scans, exams and billed tests here: visual field, the last of {day(800)}"]
    assert say(problems=[DM], visits=[v(700, behind=True)]) == [f"Diabetes on the problem list at least since {day(900)}. Stored scans, exams and billed tests here: exam or photo of the retina, the last of {day(700)}"]


def test_the_first_years_of_hydroxychloroquine():
    """A first examination in the first year; the yearly ones begin after five."""
    young = {**HCQ, "since": D(3 * 365)}
    assert say([young]) and not say([young], studies=[("oct_macula", 1000)]) and not say([{**HCQ, "since": D(300)}])
    assert say([{**HCQ, "since": D(1900)}], studies=[("oct_macula", 1800)])


@pytest.mark.parametrize("kw", [
    dict(studies=[("oct_macula", 30)]), dict(studies=[("visual_field", 500)]), dict(studies=[("outside_report", 200)]), dict(visits=[v(200, codes=["92134"])]),
    dict(visits=[v(100, "OCT macula both eyes normal, no toxicity.")]), dict(visits=[v(100, "HVF 10-2 full.")]), dict(visits=[v(400, "Had her scan at the rheumatologist.")]), dict(visits=[v(100, "FAF today.")]),
    dict(orders=["OCT macula, both eyes"]), dict(orders=["Visual field 10-2"])])
def test_silent_when_the_test_was_done_ordered_or_may_have_been(kw):
    assert say([HCQ], **kw) == []


@pytest.mark.parametrize("kw", [dict(studies=[("oct_nerve", 100)]), dict(studies=[("fundus_photo", 100)]), dict(visits=[v(100, "Doing well, no complaints.")]), dict(orders=["Refraction"])])
def test_another_test_is_not_this_one(kw):
    assert say([HCQ], **kw)


@pytest.mark.parametrize("problem, line", [
    (POAG, 1), ({**POAG, "code": "H40.013"}, 0), ({**POAG, "code": "H40.053"}, 0), ({**POAG, "code": "H40.2231"}, 1), ({**POAG, "code": None, "description": "POAG"}, 1), ({**POAG, "code": None, "description": "glaucoma suspect"}, 0),
    ({**POAG, "code": None, "description": "mother had glaucoma"}, 0), ({**POAG, "code": None, "description": "Primary open-angle glaucoma, both eyes"}, 1), ({**POAG, "since": D(200)}, 0),
    (DM, 1), ({**DM, "code": "E10.3293"}, 1), ({**DM, "code": "R73.03"}, 0), ({**DM, "code": None, "description": "Type 2 diabetes mellitus"}, 1), ({**DM, "code": None, "description": "prediabetes"}, 0),
    ({**DM, "code": None, "description": "gestational diabetes"}, 0), ({**DM, "code": "E23.2", "description": "Diabetes insipidus"}, 0), ({**DM, "code": None, "description": "diabetes insipidus"}, 0), ({**DM, "code": "E66.9"}, 0)])
def test_which_problems(problem, line):
    assert len(say(problems=[problem])) == line


def test_glaucoma_and_diabetes_stay_silent_when_unsure():
    assert not say(problems=[POAG], blind=True) and say(problems=[DM], blind=True)
    assert not say(problems=[POAG], visits=[v(300, "Visual fields unreliable, skip.")]) and not say(problems=[POAG], orders=["Visual field 24-2, both eyes"])
    assert not say(problems=[DM], visits=[v(100, "Dilated exam, no retinopathy.")]) and not say(problems=[DM], studies=[("fundus_photo", 100)]) and not say(problems=[DM], visits=[v(100, behind=True)])
    assert not say(problems=[DM], studies=[("outside_report", 100)])


def test_what_older_words_may_mean():
    """'None on file here' only when nothing in the record speaks of it; an examination of that kind in the first years is enough."""
    old = v(700, "Baseline OCT macula and 10-2 normal.")
    assert not say([{**HCQ, "since": D(1000)}], studies=[("outside_report", 700)])
    # a baseline that is only spoken of may have been a plan: the line stands, and names the entry
    assert say([{**HCQ, "since": D(1000)}], visits=[v(700, "Schedule baseline OCT macula and 10-2.")])[0].endswith(f"an entry of {day(700)} may speak of one")
    assert say([HCQ], visits=[old]) == [f"Plaquenil 200 mg on the medication list at least since {day(2190)}. Stored scans, exams and billed tests here: no OCT of the macula or visual field; an entry of {day(700)} may speak of one"]
    assert say([HCQ], visits=[old], studies=[("oct_macula", 900)])[0].endswith(f"the last of {day(900)}; an entry of {day(700)} may speak of one")
    assert say([HCQ], visits=[old], studies=[("oct_macula", 600)])[0].endswith(f"the last of {day(600)}")


def test_kidney_disease_or_tamoxifen_ends_the_five_years():
    young = {**HCQ, "since": D(1000)}
    for kw in (dict(problems=[{"code": "N18.31", "description": "Chronic kidney disease", "since": D(100)}]), dict(problems=[{"code": None, "description": "CKD", "since": D(100)}])):
        assert say([young], studies=[("oct_macula", 700)], **kw) == [f"Plaquenil 200 mg on the medication list at least since {day(1000)}, kidney disease on file too. Stored scans, exams and billed tests here: OCT of the macula or visual field, the last of {day(700)}"]
    assert "tamoxifen on file too" in say([young, {"name": "tamoxifen 20 mg", "since": D(100)}], studies=[("oct_macula", 700)])[0]
    assert not say([young], studies=[("oct_macula", 700)], problems=[{"code": None, "description": "kidney stones", "since": D(9)}])


def test_the_day_belongs_to_the_drug_that_is_named():
    assert say([{"name": "Plaquenil 200 mg", "since": D(20)}, {"name": "hydroxychloroquine 200 mg", "since": D(2190)}])[0].startswith(f"hydroxychloroquine 200 mg on the medication list at least since {day(2190)}")


SENTENCES = json.loads((pathlib.Path(__file__).parent / "watching_sentences.json").read_text())


@pytest.mark.parametrize("which", ["dm", "g", "h"])
def test_what_an_ordinary_note_says(which):
    """Two reviewers' sentences. done = the test or exam was done or spoken of: a line would be needless (missed = the ones still not understood). other = nothing about it: the line must stay (silent = the ones
    that keep it away all the same, most of them a test that was planned or refused). Both lists may only shrink."""
    kw = {"dm": dict(problems=[DM]), "g": dict(problems=[POAG]), "h": dict(meds=[HCQ])}[which]
    s = SENTENCES[which]
    assert [x for x in s["done"] if say(**kw, visits=[v(100, x)])] == s["missed"]
    assert [x for x in s["done"] if x not in s["missed"] and f"an entry of {day(700)} may speak of one" not in "".join(say(**kw, visits=[v(700, x)]))] == []
    assert sorted(x for x in s["other"] if not say(**kw, visits=[v(100, x)])) == sorted(s["silent"])


@pytest.mark.parametrize("which", ["glaucoma", "diabetes"])
def test_problems_without_a_code(which):
    is_a = lambda d: watching.is_a(which, {"code": None, "description": d})      # noqa: E731
    assert [d for d in SENTENCES["problems"][which]["yes"] if not is_a(d)] == SENTENCES["problems"][which]["missed"] and [d for d in SENTENCES["problems"][which]["no"] if is_a(d)] == []


@pytest.mark.parametrize("name, n", [("hydroxychloroquine 400 mg daily", 1), ("plaquinil 200", 1), ("hydroxychlorquine", 1), ("Hydroxychloroquin 200", 1), ("chloroprocaine", 0), ("hydroxycloroquine 200", 1), ("Plaqunil", 1), ("plaquanil", 1), ("Elmeron", 1), ("Vigpoder", 1), ("hydroquinone cream", 0), ("Plaquenil (stopped 2021)", 0), ("Never took hydroxychloroquine", 0), ("Sovuna", 1), ("chloroquine", 1), ("Elmiron 100 mg", 1), ("vigabatrin", 1), ("Sabril", 1), ("hydroxyzine", 0), ("hydrochlorothiazide", 0), ("quinine", 0), ("latanoprost", 0)])
def test_which_drugs(name, n):
    assert len(say([{**HCQ, "name": name}])) == n


def test_against_a_second_account_of_the_dates():
    """Random charts of one patient on hydroxychloroquine: a line exactly when no test of these kinds lies in the last year and a half and the time on the list asks for one."""
    r, seen = random.Random(7), set()
    for _ in range(4000):
        since = r.randrange(0, 4000)
        studies = [(r.choice(["oct_macula", "visual_field", "oct_nerve", "fundus_photo"]), r.randrange(0, 3000)) for _ in range(r.randrange(4))]
        coded = [(r.randrange(1, 3000), r.sample(["92134", "92083", "92133", "92014", "67028"], r.randrange(3))) for _ in range(r.randrange(4))]
        visits, done = [v(n, codes=c) for n, c in coded], [n for k, n in studies if k in ("oct_macula", "visual_field")] + [n for n, c in coded if {"92134", "92083"} & set(c)]
        want = min(done, default=None) is None and since >= 365 or bool(done) and min(done) > 548 and since >= 1825
        got = say([{**HCQ, "since": D(since)}], studies=studies, visits=visits)
        assert bool(got) is want, (since, studies, visits)
        assert not got or (day(min(done)) in got[0] if done else "no OCT of the macula or visual field" in got[0])
        seen.add(want)
    assert seen == {True, False}


# ---------- the real chart ----------

def watch(env, h, pid, eid=None):
    return [t for _, t, _ in lines(env, h, eid or open_visit(env, h, pid), "watch")]


def problem(env, pid, code, name, n):
    owner(env, "INSERT INTO problems (clinic_id, patient_id, code, description, recorded_at) SELECT clinic_id, patient_id, %s, %s, %s FROM patients WHERE patient_id = %s", code, name, D(n), pid)


def test_on_a_real_chart(env, h):
    pid, _ = back(env, h, 700, text="Dry eye.", plan="Artificial tears.")
    listed(env, pid, "Plaquenil 200 mg", None, 2200, source="patient")
    eid = open_visit(env, h, pid)
    assert watch(env, h, pid, eid) == [f"Plaquenil 200 mg on the medication list at least since {day(2200)}. Stored scans, exams and billed tests here: no OCT of the macula or visual field"]
    owner(env, "INSERT INTO tasks (clinic_id, patient_id, kind, title, role) SELECT clinic_id, patient_id, 'order', 'OCT macula, both eyes', 'technician' FROM patients WHERE patient_id = %s", pid)
    assert watch(env, h, pid, eid) == []


def test_a_stopped_drug_and_an_amended_note(env, h):
    pid, old = back(env, h, 100, text="Dry eye.", plan="Artificial tears.")
    listed(env, pid, "Plaquenil 200 mg", None, 2200, until=50)
    problem(env, pid, "H40.1132", "Primary open-angle glaucoma", 900)
    assert len(watch(env, h, pid)) == 1
    owner(env, "INSERT INTO notes (encounter_id, clinic_id, version, kind, content, created_by) SELECT encounter_id, clinic_id, 9, 'amendment', '{\"text\": \"Visual field today was full.\"}', provider_id FROM encounters WHERE encounter_id = %s", old)
    assert watch(env, h, pid) == []


def test_a_new_frequency_does_not_start_the_years_again(env, h):
    pid, _ = back(env, h, 100, text="Dry eye.", plan="Artificial tears.")
    listed(env, pid, "Plaquenil 200 mg", None, 30, source="patient")
    owner(env, "INSERT INTO medications (clinic_id, patient_id, name, sig, erx_status, source, recorded_at, status, stopped_at, stopped_reason, replaced_by) SELECT clinic_id, patient_id, name, 'once daily', 'n/a', 'patient', %s, 'stopped', %s, 'new directions', med_id "
          "FROM medications WHERE patient_id = %s", D(2500), D(30), pid)
    assert [day(2500) in t for t in watch(env, h, pid)] == [True]


def signed(env, h, n, words, pid=None, change=None, amend=None, tech=None):
    """A really signed note, n days ago: its content is what /sign stores."""
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, text=words, tech=tech, pid=pid)
    if change:
        change(body)
    body["billing"]["icd10_codes"] = body["billing"]["icd10_codes"] or [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}]
    for _ in range(4):
        r = sign(c, h, eid, body)
        if r.status_code != 422 or not isinstance(r.json()["detail"], dict) or not r.json()["detail"].get("review"):
            break
        body["acknowledgements"] = body.get("acknowledgements", []) + confirm_items(r.json()["detail"]["review"]["items"])
    assert r.status_code < 300, r.text
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        for t in ("encounters", "notes", "tasks"):
            conn.execute(f"ALTER TABLE {t} DISABLE TRIGGER USER")
        conn.execute("UPDATE encounters SET date_of_service = %s, created_at = %s, signed_at = %s WHERE encounter_id = %s", (D(n), D(n), D(n), eid))
        conn.execute("UPDATE notes SET created_at = %s WHERE encounter_id = %s", (D(n), eid))
        conn.execute("UPDATE tasks SET created_at = %s, status = 'done', done_at = %s, resolution = 'x' WHERE encounter_id = %s", (D(n), D(n), eid))
        for t in ("encounters", "notes", "tasks"):
            conn.execute(f"ALTER TABLE {t} ENABLE TRIGGER USER")
    return pid, eid


DRY = "Lens clear both eyes. Assessment: dry eye both eyes. Plan: artificial tears. Return in 1 year."


def test_a_test_billed_at_a_signed_visit_is_on_file(env, h):
    pid, _ = signed(env, h, 700, "Lens clear both eyes. OCT macula today both eyes normal. Assessment: dry eye both eyes. Plan: artificial tears. Return in 1 year.")
    listed(env, pid, "Plaquenil 200 mg", None, 1000, source="patient")
    assert watch(env, h, pid) == []
    owner(env, "UPDATE medications SET recorded_at = %s WHERE patient_id = %s", D(2200), pid)
    assert watch(env, h, pid) == [f"Plaquenil 200 mg on the medication list at least since {day(2200)}. Stored scans, exams and billed tests here: OCT of the macula or visual field, the last of {day(700)}"]


def test_codes_of_an_amendment(env, h):
    pid, old = signed(env, h, 700, DRY)
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    owner(env, "INSERT INTO notes (encounter_id, clinic_id, version, kind, content, created_by) SELECT encounter_id, clinic_id, 9, 'amendment', '{\"text\": \"Codes confirmed.\", \"billing_codes\": [\"92012\", \"92134-LT\"]}', provider_id FROM encounters WHERE encounter_id = %s", old)
    assert f"an entry of {day(700)} may speak of one" in watch(env, h, pid)[0]      # confirmed, and on no claim yet
    owner(env, "ALTER TABLE billing_claims DISABLE TRIGGER USER")
    owner(env, """UPDATE billing_claims SET cpt_codes = cpt_codes || '[{"code": "92134", "modifiers": ["LT"], "units": 1, "charge": 50}]' WHERE encounter_id = %s""", old)
    owner(env, "ALTER TABLE billing_claims ENABLE TRIGGER USER")
    assert watch(env, h, pid)[0].endswith(f"the last of {day(700)}")


@pytest.mark.parametrize("od, os, n", [("superior arcuate defect, MD -6.2", "full, MD -0.8", 0), ("full to confrontation", "full to confrontation", 1), ("full", "full", 0), ("inferior defect", "full", 0)])
def test_the_visual_field_boxes(env, h, od, os, n):
    pid, _ = signed(env, h, 100, DRY, change=lambda b: b["findings"].update(visual_fields_od=od, visual_fields_os=os))
    problem(env, pid, "H40.1132", "Primary open-angle glaucoma", 900)
    assert len(watch(env, h, pid)) == n


def test_the_fields_of_the_technician_are_no_machine(env, h):
    for od, n in (("full", 1), ("full x4", 1), ("WNL", 1), ("HVF 24-2 reliable, MD -2", 0)):
        pid, _ = signed(env, h, 100, DRY, tech={"visual_fields_od": od, "visual_fields_os": "full"})
        problem(env, pid, "H40.1132", "Primary open-angle glaucoma", 900)
        assert len(watch(env, h, pid)) == n, od


def test_words_that_the_note_did_not_take(env, h):
    """What was dictated and is in no box still counts as spoken."""
    pid, _ = signed(env, h, 100, "Lens clear both eyes. Humphrey 10-2 clear. Assessment: dry eye both eyes. Plan: artificial tears. Return in 1 year.")
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    assert watch(env, h, pid) == []


def test_treatments_and_bookings_count(env, h):
    pid, _ = signed(env, h, 700, DRY)
    problem(env, pid, "E11.9", "Type 2 diabetes", 900)
    problem(env, pid, "H40.1132", "POAG", 900)
    assert len(watch(env, h, pid)) == 2
    owner(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, status) SELECT p.clinic_id, patient_id, (SELECT user_id FROM users u WHERE u.clinic_id = p.clinic_id AND role = 'provider' LIMIT 1), now() + interval '5 days', 'Visual field 24-2', 'scheduled' FROM patients p WHERE patient_id = %s", pid)
    assert len(watch(env, h, pid)) == 1
    owner(env, "INSERT INTO treatments (clinic_id, patient_id, name, eye, done_on, source, recorded_by) SELECT p.clinic_id, patient_id, 'Panretinal laser (PRP)', 'OD', %s, 'history', (SELECT user_id FROM users u WHERE u.clinic_id = p.clinic_id LIMIT 1) FROM patients p WHERE patient_id = %s", D(60), pid)
    assert watch(env, h, pid) == []


def test_a_code_that_was_taken_back(env, h):
    pid, old = signed(env, h, 700, "Lens clear both eyes. OCT macula today both eyes normal. Assessment: dry eye both eyes. Plan: artificial tears. Return in 1 year.")
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    owner(env, "INSERT INTO notes (encounter_id, clinic_id, version, kind, content, created_by, created_at) SELECT encounter_id, clinic_id, 9, 'amendment', '{\"text\": \"Codes corrected.\", \"billing_codes\": [\"92012\"]}', provider_id, %s FROM encounters WHERE encounter_id = %s", D(690), old)
    assert "no OCT of the macula" in watch(env, h, pid)[0]


def test_a_code_that_was_taken_off_the_claim(env, h):
    pid, old = signed(env, h, 700, "Lens clear both eyes. OCT macula today both eyes normal. Assessment: dry eye both eyes. Plan: artificial tears. Return in 1 year.")
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    assert "the last of" in watch(env, h, pid)[0]
    owner(env, "ALTER TABLE billing_claims DISABLE TRIGGER USER")
    owner(env, "UPDATE billing_claims SET cpt_codes = (SELECT coalesce(jsonb_agg(c), '[]') FROM jsonb_array_elements(cpt_codes) c WHERE c->>'code' <> '92134') WHERE encounter_id = %s", old)
    owner(env, "ALTER TABLE billing_claims ENABLE TRIGGER USER")
    assert watch(env, h, pid)[0].endswith(f"no OCT of the macula or visual field; an entry of {day(700)} may speak of one")


def test_an_amendment_has_its_own_day(env, h):
    pid, old = signed(env, h, 700, DRY)
    problem(env, pid, "H40.1132", "Primary open-angle glaucoma", 900)
    assert watch(env, h, pid)
    assert env["client"].post(f"/encounters/{old}/amend", headers=h["provider"], json={"text": "Outside visual field of last week received: full in both eyes."}).status_code < 300
    assert watch(env, h, pid) == []


def test_an_order_closed_lately_and_the_reason_of_today(env, h):
    pid, _ = signed(env, h, 700, DRY)
    problem(env, pid, "H40.1132", "Primary open-angle glaucoma", 900)
    eid = open_visit(env, h, pid)
    assert watch(env, h, pid, eid)
    owner(env, "UPDATE encounters SET chief_complaint = 'Here for visual field test and IOP check' WHERE encounter_id = %s", eid)
    assert watch(env, h, pid, eid) == []
    owner(env, "UPDATE encounters SET chief_complaint = 'IOP check' WHERE encounter_id = %s", eid)
    owner(env, "INSERT INTO tasks (clinic_id, patient_id, kind, title, role, status, created_at, done_at, resolution) SELECT clinic_id, patient_id, 'order', 'Visual field 24-2', 'technician', 'done', %s, %s, 'done' FROM patients WHERE patient_id = %s", D(600), D(10), pid)
    assert watch(env, h, pid, eid) == []


def test_the_retina_that_was_not_seen(env, h):
    no = lambda b: b["findings"].update(macula_od="no view, dense cataract", macula_os="not examined", vitreous_od="not examined")      # noqa: E731
    pid, _ = signed(env, h, 700, DRY, change=no)
    problem(env, pid, "E11.9", "Type 2 diabetes", 900)
    assert "the last of" not in watch(env, h, pid)[0]
    pid, _ = signed(env, h, 700, DRY, change=lambda b: b["findings"].update(macula_od="flat", macula_os="flat"))
    problem(env, pid, "E11.9", "Type 2 diabetes", 900)
    assert watch(env, h, pid)[0].endswith(f"the last of {day(700)}")


@pytest.mark.parametrize("text, seen", [("drusen, not changed", 1), ("dot hemorrhages, not involving the center", 1), ("few MAs, cannot exclude mild edema", 1), ("mild ERM, stable, see OCT", 1), ("flat", 1), ("CWS, limited to the inferior arcade", 1),
                                        ("no view, dense cataract", 0), ("undilated", 0), ("no fundus detail, dense cataract", 0), ("view blocked by cataract", 0), ("n.a.", 0), ("see OCT", 0), ("not examined", 0)])
def test_a_box_of_the_retina(text, seen):
    assert (watching._of_a_visit(T, {"macula_od": text}, None)["kinds"] == {"retina"}) is bool(seen)


def test_drops_and_a_visit_that_is_not_signed(env, h):
    pid, _ = signed(env, h, 100, "Lens clear both eyes. Assessment: cataract both eyes. Plan: observe. Return in 1 year.", tech={"dilation_time": "2026-09-10T10:00:00Z"})
    problem(env, pid, "E11.9", "Type 2 diabetes", 900)
    assert watch(env, h, pid) == []
    pid, _ = signed(env, h, 700, DRY)
    problem(env, pid, "E11.9", "Type 2 diabetes", 900)
    last = open_visit(env, h, pid)
    assert watch(env, h, pid)
    assert env["client"].post(f"/encounters/{last}/process", headers=h["provider"], json={"transcript": "Dilated exam. Macula flat both eyes. Assessment: diabetes without retinopathy. Plan: return 1 year."}).status_code == 200
    owner(env, "UPDATE encounters SET date_of_service = %s WHERE encounter_id = %s", D(5), last)
    assert watch(env, h, pid) == []


def test_the_name_of_a_billed_diagnosis_is_no_exam(env, h):
    pid, _ = signed(env, h, 100, DRY, change=lambda b: b["billing"].update(icd10_codes=[{"code": "E11.3293", "description": "Type 2 diabetes mellitus with mild nonproliferative diabetic retinopathy without macular edema, bilateral", "eye": "OU"}]))
    problem(env, pid, "E11.3293", "Type 2 diabetes with mild NPDR", 900)
    assert len(watch(env, h, pid)) == 1


def test_all_three_after_ordinary_signed_notes(env, h):
    for words in ("Lens OS 2 plus nuclear sclerosis. Assessment: cataract left eye. Plan: observe. Return in 1 year.", "Cornea clear both eyes. Pressure 15 both eyes. Assessment: dry eye both eyes. Plan: start Restasis twice a day both eyes. Return in 6 months."):
        pid, _ = signed(env, h, 100, words)
        listed(env, pid, "hydroxychloroquine 200 mg", None, 2200, source="patient")
        problem(env, pid, "H40.1132", "POAG", 900)
        problem(env, pid, "E11.9", "Type 2 diabetes", 900)
        assert len(watch(env, h, pid)) == 3


def study(env, pid, kind, created, at=None, status="stored", image=True, desc=None):
    s, i = uuid.uuid4(), uuid.uuid4()
    for t in ("imaging_studies", "imaging_instances"):
        owner(env, f"ALTER TABLE {t} DISABLE TRIGGER USER")
    owner(env, "INSERT INTO imaging_studies (study_id, clinic_id, patient_id, kind, eye, study_at, created_at, description) SELECT %s, clinic_id, patient_id, %s, 'OU', %s, %s, %s FROM patients WHERE patient_id = %s", s, kind, at, created, desc, pid)
    if image:
        owner(env, "INSERT INTO imaging_instances (instance_id, clinic_id, study_id, format, content_type, size_bytes, sha256, object_key, laterality, laterality_source, identity_check, created_by, status) "
              "SELECT %s, p.clinic_id, %s, 'png', 'image/png', 10, %s, %s, 'OU', 'uploader', 'not_applicable', (SELECT user_id FROM users u WHERE u.clinic_id = p.clinic_id LIMIT 1), %s FROM patients p WHERE patient_id = %s", i, s, "a" * 64, f"x/{i}", status, pid)
    for t in ("imaging_studies", "imaging_instances"):
        owner(env, f"ALTER TABLE {t} ENABLE TRIGGER USER")


@pytest.mark.parametrize("kw, ends", [
    (dict(kind="oct_macula", created=D(700)), f"OCT of the macula or visual field, the last without a date, filed {day(700)}"),
    (dict(kind="oct_macula", created=D(700), at=D(900)), f"the last of {day(900)}"),
    (dict(kind="oct_macula", created=D(100), image=False), None), (dict(kind="oct_macula", created=D(5), at=D(5)), None), (dict(kind="outside_report", created=D(100)), None),
    (dict(kind="oct_nerve", created=D(100), at=D(100), desc="Macular cube and RNFL, both eyes"), None), (dict(kind="oct_nerve", created=D(100), at=D(100)), "no OCT of the macula or visual field")])
def test_scans(env, h, kw, ends):
    pid, _ = signed(env, h, 700, DRY)
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    study(env, pid, **kw)
    w = watch(env, h, pid)
    assert w[0].endswith(ends) if ends else w == []


def test_the_vision_of_a_cancelled_visit(env, h):
    pid, _ = back(env, h, 700, text="Dry eye.", plan="Artificial tears.", va_cc_od="20/20", va_cc_os="20/25")
    problem(env, pid, "H40.1132", "POAG", 900)
    x = open_visit(env, h, pid, va_cc_od="HM", va_cc_os="HM")
    assert env["client"].post(f"/encounters/{x}/cancel", headers=h["provider"], json={"reason": "wrong patient on the machine", "seen": ["measurements"]}).status_code == 200
    assert len(watch(env, h, pid)) == 1


def test_a_look_at_a_possible_second_chart_that_fails(env, h, monkeypatch):
    from app import join_charts
    pid, _ = back(env, h, 30, iop_od=16)
    listed(env, pid, "Durezol", "OD", 20)
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    eid = open_visit(env, h, pid, iop_od=29)

    def broken(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(join_charts, "others", broken)
    assert lines(env, h, eid) and not lines(env, h, eid, "watch")


def test_a_fault_never_takes_the_recap_away(env, h, monkeypatch):
    pid, _ = back(env, h, 30, iop_od=16)
    listed(env, pid, "Durezol", "OD", 20)
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    eid = open_visit(env, h, pid, iop_od=29)
    assert len(lines(env, h, eid)) >= 2

    def broken(*a):
        a[0].execute("SELECT 1/0")
    monkeypatch.setattr(watching, "of", broken)
    assert lines(env, h, eid) and not lines(env, h, eid, "watch")


def test_never_that_something_is_due():
    said = " ".join(say([HCQ, {**HCQ, "name": "Elmiron"}, {**HCQ, "name": "Sabril"}], [POAG, DM])).lower()
    assert not re.search(r"\b(due|overdue|late|should|need|needs|recommend\w*|missing|risk|toxic\w*|never|not done)\b", said)
