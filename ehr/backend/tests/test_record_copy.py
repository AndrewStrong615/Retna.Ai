"""A copy of the record for the patient (app/record_copy.py, migration 054): everything signed is in it, word for word; drafts, mistakes and other people are not; every
copy is on file with who asked and to whom it was given. Synthetic patients, real PostgreSQL."""
import datetime as dt
import io
import json
import re
import uuid
import zipfile
from html import unescape
from pathlib import Path

import psycopg
import pytest

from app import letters, record_copy, scribe, storage
from tests.review_util import sign_confirming
from tests.test_calls import answer, call
from tests.test_claim_corrections import finish
from tests.test_glasses import change, signed as signed_with_glasses
from tests.test_imaging import dcm, jpeg, png, store, study, up  # noqa: F401
from tests.test_integrity import clean_claim, new_visit, owner_rows, queue  # noqa: F401
from tests.test_join_charts import joined, register, separate, two
from tests.test_letters import letter, of, send, sign as sign_with_letters
from tests.test_patient_payments import pay
from tests.test_patients import correct as correct_name
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_unanswered_claims import put, remit

SAY = "Cornea OD clear. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year."


@pytest.fixture(scope="module")
def h(env, store):  # noqa: F811
    return {r: login(env["client"], f"{r}@demo.example") for r in ("provider", "technician", "frontdesk", "biller", "admin")}


def make(env, h, pid, form="paper", role="frontdesk", **body):
    """The answer, with what its last words say (record_copy.py): `copy_id` of a copy that is on file, or `failed` = why there is none."""
    r = env["client"].post(f"/patients/{pid}/record-copies", headers=h[role], json={"form": form, **body})
    r.copy_id = r.failed = None
    if r.status_code == 200:
        end = r.content[-1000:].decode("utf-8", "replace")
        if m := re.search(r"record-copy:([0-9a-f-]{36})(?:-->)?$", end):
            r.copy_id = m[1]
        else:
            r.failed = re.search(r"record-copy-failed:(.*)$", end, re.S)[1]
    return r


def paper(env, h, pid, **body):
    r = make(env, h, pid, **body)
    assert r.copy_id, r.text
    return r.text


def words(page):
    """The page as a reader sees it."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", page, flags=re.S))))


def unzip(r):
    assert r.copy_id, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    return {n: z.read(n) for n in z.namelist()}


def visit(env, h, text=SAY, pid=None, tech=None, **over):
    eid, pid, _, body = new_visit(env["client"], h, text, tech=tech, pid=pid)
    if not body["billing"]["icd10_codes"]:      # the offline note maker found none: the physician picks one
        body["billing"]["icd10_codes"] = [{"code": "H25.12", "description": "Age-related nuclear cataract, left eye", "eye": "OS"}]
    r = sign_confirming(env["client"], h["provider"], eid, {**body, **over})
    assert r.status_code == 200, r.text
    return eid, pid


def state(env, h, pid, role="frontdesk"):
    r = env["client"].get(f"/patients/{pid}/record-copies", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def listed(env, h, pid, what, **b):
    r = env["client"].post(f"/patients/{pid}/{what}", headers=h["technician"], json=b)
    assert r.status_code == 201, r.text
    return r.json()


# ---------- what is in it ----------

def test_a_whole_chart_is_in_it(env, h):
    c = env["client"]
    pid = register(env, h, first_name="Ines", phone="555-0142", address_line="4 Elm Street")["patient_id"]
    listed(env, h, pid, "allergies", substance="sulfa", reaction="hives")
    listed(env, h, pid, "medications", name="latanoprost 0.005%", eye="OU", sig="qhs")
    old = listed(env, h, pid, "medications", name="ketorolac 0.5%", eye="OS", sig="qid")
    listed(env, h, pid, "problems", description="Asthma")
    listed(env, h, pid, "treatments", name="Intravitreal injection", eye="OD", done_on="2025-03-01", drug="Eylea")
    eid, _ = visit(env, h, SAY + " Order visual field OU.", pid=pid, tech={"va_cc_od": "20/40", "va_cc_os": "20/25", "iop_od": 17, "iop_os": 19})
    owner(env, "UPDATE medications SET status = 'stopped', stopped_at = now(), stopped_by = (SELECT user_id FROM users WHERE email = 'technician@demo.example'), stopped_reason = 'burned too much', encounter_id = %s WHERE med_id = %s", eid, old["med_id"])
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The cataract is in the left eye only."}).status_code == 201
    said = call(c, h["frontdesk"], pid, "Itchy right eye since Monday")
    assert answer(c, h["provider"], said["call_id"], "line", words="Cold compresses are fine.").status_code < 300
    t = words(paper(env, h, pid))
    for piece in ("Ines Marchetti", "born March 5, 1948", "4 Elm Street", "555-0142", "sulfa (hives)", "latanoprost 0.005% both eyes qhs", "ketorolac 0.5% left eye qid", "burned too much", "Asthma", "Vision with correction 20/40 20/25", "Eye pressure (mmHg) 17 19",
                  "Lens", "2+ nuclear sclerosis", "Assessment cataract OS", "Correction, added on", "The cataract is in the left eye only.", "isual field", "Intravitreal injection right eye Eylea", "Itchy right eye since Monday", "Cold compresses are fine.",
                  "Codes of this visit", "92012", "Bills and payments", "It holds the whole record.", "End of the copy"):
        assert piece in t, (piece, t)
    assert "None" not in t.replace("None are", "") and "null" not in t and "{" not in t


def owner(env, q, *args):
    with psycopg.connect(env["owner"]) as conn:
        conn.execute(q, args)


@pytest.mark.parametrize("v", json.loads((Path(__file__).parent / "whole_visits.json").read_text())[::4], ids=lambda v: v["name"])
def test_every_word_of_a_signed_note_is_in_the_copy(env, h, v):
    eid, pid = visit(env, h, v["say"])
    c = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
    t = words(paper(env, h, pid))
    b = c["billing"]
    for piece in [*c["findings"].values(), c["follow_up"], b["visit_code"]["code"], *(x["code"] for k in ("procedures", "diagnostics", "icd10_codes") for x in b[k]), *(o["title"] for o in c["orders"]), *(m[k] for m in c["medications"] for k in ("name", "sig"))]:
        assert not piece or re.sub(r"\s+", " ", str(piece)).strip() in t, (piece, t)


def test_every_box_of_the_exam_has_a_place():
    """A new box in the note must have a label here, or at least come out under its own name."""
    known = {f"{k}_{s}" for k, _ in [*record_copy.PAIRS, *letters.EXAM] for s in ("od", "os")} | set(record_copy.WHOLE)
    assert set(scribe.Exam.model_fields) <= known, set(scribe.Exam.model_fields) - known


def test_glasses_letters_and_bills(env, h, tmp_path):
    c = env["client"]
    eid, pid = signed_with_glasses(c, h)
    t = words(paper(env, h, pid))
    assert re.search(r"Glasses -2\.25 -0\.50 x 0?90 add \+2\.00", t) and "until" in t
    assert change(c, h, eid, withdrawn=True).status_code < 300
    assert "withdrawn" in words(paper(env, h, pid))
    # a letter counts when it has gone, not before
    eid, pid, _, body = new_visit(c, h, SAY.replace("monitor,", "monitor, letter to primary care,"))
    sign_with_letters(c, h, eid, body)
    [x] = of(c, h, eid)
    assert "Letters to other doctors" not in words(paper(env, h, pid))
    assert send(c, h, x["letter_id"], letter(c, h, x["letter_id"])["content"]["version"]).status_code == 200
    t = words(paper(env, h, pid))
    assert "to Dr. Ann Lee, mailed" in t and "1 Main St" not in part(t, "Letters to other doctors", "Bills and payments")
    # what the insurer paid, what is left and what was paid, in the numbers of the patient's account
    eid, claim = clean_claim(env, h)
    pid = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    assert "not sent to the insurer yet" in words(paper(env, h, pid))
    finish(env, h, claim, tmp_path, to="accepted")
    assert remit(env, h, claim["claim_id"]).status_code == 200
    put(env, claim["claim_id"], "patient_responsibility = 40")
    assert pay(env, h, pid, 15).status_code == 201
    slip = pay(env, h, pid, 333).json()
    assert c.post(f"/payments/{slip['payment_id']}/void", headers=h["biller"], json={"payment_id": str(uuid.uuid4()), "reason": "typed twice"}).status_code == 201
    t = words(paper(env, h, pid))
    assert "$40.00 decided by the insurer" in t and "Payment $15.00 cash" in t and re.search(r"Still to pay on \w+ \d+, \d{4}: \$25\.00", t) and "333" not in t and "typed twice" not in t


def test_the_file_holds_every_picture_as_it_was_stored(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid, eye="OS")
    scan, photo = dcm(image_lat="L", name=None, dob=None), jpeg(9)
    assert up(c, h, s["study_id"], scan, confirm_identity="true").status_code in (201, 409)
    p = study(c, h, pid)
    assert up(c, h, p["study_id"], photo, "image/jpeg", eye="OD").status_code == 201
    r = make(env, h, pid, "file")
    files = unzip(r)
    page = files.pop("record.html").decode()
    assert photo in files.values() and all(n.startswith("pictures/") and n.split("/")[1] in page for n in files)
    assert page.count("<img ") == len(files) and "src='data:image/jpeg;base64," in page and "http" not in page          # whole wherever it is opened, and it asks nobody for anything
    assert r.headers["content-disposition"] == 'attachment; filename="record.zip"'      # no name of a patient in a file's name
    assert paper(env, h, pid).count("<img ") == len(files)


# ---------- what is not in it ----------

def test_drafts_open_and_cancelled_visits_are_not_in_it(env, h):
    c = env["client"]
    eid, pid = visit(env, h, "Lens OS 2+ nuclear sclerosis. Between us she is difficult. Assessment: cataract OS. Plan: monitor.")
    note = owner_rows(env, "SELECT transcript FROM notes WHERE encounter_id = %s AND transcript IS NOT NULL", eid)
    assert any("Between us" in n["transcript"] for n in note)
    open_eid = new_visit(c, h, "Lens OD 4+ brunescent. Assessment: dense cataract OD.", pid=pid)[0]
    assert "is not signed yet and will not be in the copy" in " ".join(state(env, h, pid)["tell"])
    cancel = lambda seen: c.post(f"/encounters/{open_eid}/cancel", headers=h["provider"], json={"reason": "OPENED FOR SOMEBODY ELSE", "seen": seen})      # noqa: E731
    r = cancel([])
    if r.status_code == 409:
        r = cancel(r.json()["detail"]["has"])
    assert r.status_code == 200, r.text
    assert not state(env, h, pid)["tell"]
    t = words(paper(env, h, pid))
    assert "brunescent" not in t and "SOMEBODY ELSE" not in t and "Between us" not in t and t.count("Visit on") == 1


def test_what_was_taken_off_as_a_mistake_is_not_in_it(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    wrong = listed(env, h, pid, "allergies", substance="penicillin")
    assert c.post(f"/allergies/{wrong['allergy_id']}/remove", headers=h["technician"], json={"reason": "other patient"}).status_code == 200
    p = listed(env, h, pid, "problems", description="Myasthenia gravis")
    assert c.post(f"/problems/{p['problem_id']}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "other patient"}).status_code == 200
    m = listed(env, h, pid, "medications", name="pilocarpine 1%", eye="OD", sig="qid")
    assert c.post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "wrong chart", "mistake": True}).status_code == 200
    t0 = listed(env, h, pid, "treatments", name="Cataract surgery", eye="OD", done_on="2020-01-02")[0]
    assert c.post(f"/treatments/{t0['treatment_id']}/remove", headers=h["provider"], json={"reason": "other patient"}).status_code == 200
    said = call(c, h["frontdesk"], pid, "Lost her contact lens")
    assert c.post(f"/calls/{said['call_id']}/mistake", headers=h["provider"], json={"reason": "wrong chart"}).status_code < 300
    s = study(c, h, pid)
    i = up(c, h, s["study_id"], png(77), "image/png", eye="OD").json()["instances"][0]
    assert c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"], json={"reason": "photo of somebody else"}).status_code == 200
    t = words(paper(env, h, pid))
    for piece in ("penicillin", "Myasthenia", "pilocarpine", "Cataract surgery", "contact lens", "somebody else", "Photo of the retina", "wrong chart"):
        assert piece not in t, piece
    assert [n for n in unzip(make(env, h, pid, "file"))] == ["record.html"]


def test_words_about_a_picture_that_was_withdrawn_are_not_in_it(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    first = up(c, h, s["study_id"], png(5), "image/png", eye="OD").json()["instances"][0]
    st = up(c, h, s["study_id"], png(6), "image/png", eye="OD").json()
    assert c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "Melanoma of the choroid.", "image_revision": st["image_revision"]}).status_code == 200
    assert "Melanoma of the choroid." in words(paper(env, h, pid))
    assert c.post(f"/imaging/instances/{first['instance_id']}/remove", headers=h["provider"], json={"reason": "photo of somebody else"}).status_code == 200
    page = paper(env, h, pid)
    assert "Melanoma" not in page and "Earlier words of the doctor are not in this copy" in page and page.count("<img ") == 1


def test_nobody_else_is_in_it_and_text_stays_text(env, h):
    mine, other = register(env, h, first_name="Zelda", last_name="<script>alert(1)</script>")["patient_id"], register(env, h, first_name="Quintus")["patient_id"]
    listed(env, h, other, "allergies", substance="latex")
    listed(env, h, mine, "allergies", substance="\"><img src=x onerror=alert(1)>")
    visit(env, h, pid=other)
    visit(env, h, SAY + " Told her pressure < 21 & stable.", pid=mine)
    page = paper(env, h, mine)
    assert "Quintus" not in page and "latex" not in page and "<script" not in page and "<img src=x" not in page and "&lt;script&gt;" in page and "&lt;img src=x" in page
    r = make(env, h, mine)
    assert r.headers["content-security-policy"] == "sandbox" and r.headers["x-content-type-options"] == "nosniff" and "no-store" in r.headers["cache-control"]


def test_from_a_day_on(env, h):
    c = env["client"]
    eid, pid = visit(env, h, "Lens OS 1+ nuclear sclerosis. Assessment: early cataract OS. Plan: monitor.")
    owner(env, "ALTER TABLE encounters DISABLE TRIGGER USER")
    owner(env, "UPDATE encounters SET date_of_service = '2024-02-03', signed_at = '2024-02-03T20:00Z' WHERE encounter_id = %s", eid)
    owner(env, "ALTER TABLE encounters ENABLE TRIGGER USER")
    listed(env, h, pid, "allergies", substance="sulfa")
    t0 = listed(env, h, pid, "treatments", name="Laser iridotomy", eye="OD", done_on="2023-05-01")[0]
    backdate(env, "treatments", "treatment_id", t0["treatment_id"], "recorded_at = '2024-02-03T20:00Z'")
    backdate(env, "billing_claims", "encounter_id", eid, "created_at = '2024-02-03T20:00Z'")
    visit(env, h, pid=pid)
    whole, late = words(paper(env, h, pid)), words(paper(env, h, pid, since="2025-01-01"))
    assert "early cataract" in whole and "February 3, 2024" in whole and "iridotomy" in whole
    assert "early cataract" not in late and "2024" not in late and "iridotomy" not in late and "sulfa" in late and "It holds what happened or was written down on January 1, 2025 or later" in late
    assert make(env, h, pid, since="2999-01-01").status_code == make(env, h, pid, since="0202-01-01").status_code == 422
    assert [x["since"] for x in state(env, h, pid)["copies"]] == ["2025-01-01", None]


# ---------- when something cannot be read ----------

def test_a_picture_that_is_gone_is_named_and_storage_that_is_down_makes_no_copy(env, h, monkeypatch):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    assert up(c, h, s["study_id"], png(41), "image/png", eye="OD").status_code == 201
    real = storage.backend().get

    def gone(key):
        raise storage.ObjectMissing("x")

    def down(key):
        raise storage.StorageError("x")
    monkeypatch.setattr(storage.backend(), "get", gone)
    for form in ("paper", "file"):
        r = make(env, h, pid, form)
        page = r.text if form == "paper" else unzip(r)["record.html"].decode()
        assert "This picture is missing here" in page
    assert [x["contents"]["missing"] for x in state(env, h, pid)["copies"]] == [1, 1]
    monkeypatch.setattr(storage.backend(), "get", down)
    for form in ("paper", "file"):
        assert "cannot be reached" in make(env, h, pid, form).failed
    assert len(state(env, h, pid)["copies"]) == 2
    monkeypatch.setattr(storage.backend(), "get", real)
    assert "This picture is missing" not in paper(env, h, pid)


def test_a_picture_taken_off_while_it_is_copied_does_not_go_out(env, h, monkeypatch):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    i = up(c, h, s["study_id"], png(43), "image/png", eye="OD").json()["instances"][0]
    real = storage.backend().get

    def meanwhile(key):
        data = real(key)
        assert c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"], json={"reason": "photo of somebody else"}).status_code == 200
        return data
    monkeypatch.setattr(storage.backend(), "get", meanwhile)
    assert "was changed while the copy was being made" in make(env, h, pid).failed and not state(env, h, pid)["copies"]


# ---------- on file ----------

def test_who_asked_who_made_it_and_who_got_it(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    assert make(env, h, pid, asked_by="doctor").status_code == 422 and make(env, h, pid, asked_by="other", asked_name="  ").status_code == 422
    r = make(env, h, pid, asked_by="doctor", asked_name="Dr. Alvarez")
    cid = r.copy_id
    [x] = state(env, h, pid)["copies"]
    assert (x["copy_id"], x["asked_by"], x["asked_name"], x["form"], x["given_to"]) == (cid, "doctor", "Dr. Alvarez", "paper", None) and x["made_by_name"] and x["contents"]["visits"] == 1
    give = lambda **b: c.post(f"/record-copies/{cid}/given", headers=h["frontdesk"], json={"to": "Dr. Alvarez", "how": "mailed", **b})      # noqa: E731
    assert give(to=" ").status_code == 422 and give(how="e-mailed").status_code == 422
    assert give().status_code == 200 and give(to="Somebody").status_code == 409
    [x] = state(env, h, pid)["copies"]
    assert (x["given_to"], x["given_how"]) == ("Dr. Alvarez", "mailed") and x["given_by_name"] and x["given_at"]
    assert c.post(f"/record-copies/{uuid.uuid4()}/given", headers=h["frontdesk"], json={"to": "Nobody"}).status_code == 404
    with pytest.raises(psycopg.errors.CheckViolation):      # the database holds it too
        owner(env, "UPDATE record_copies SET given_to = 'Somebody' WHERE copy_id = %s", cid)
    log = c.get(f"/patients/{pid}/access", headers=h["admin"]).json()
    assert "record_copies" in json.dumps(log)
    rows = owner_rows(env, "SELECT action, table_name, detail::text AS d FROM audit_logs WHERE table_name = 'record_copies' AND record_id = %s", cid)
    assert {"CREATE", "UPDATE"} <= {a["action"] for a in rows}
    # what went into the copy was read, and that is on file
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'READ' AND table_name = 'notes' AND detail ->> 'route' LIKE '%%record-copies' LIMIT 1")


def test_what_the_front_desk_sees_is_not_the_chart(env, h):
    eid, pid = visit(env, h)
    listed(env, h, pid, "problems", description="Asthma")
    r = env["client"].get(f"/patients/{pid}/record-copies", headers=h["frontdesk"])
    assert "Asthma" not in r.text and "cataract" not in r.text
    assert make(env, h, pid, role="biller").status_code == 403


# ---------- joined and separated charts ----------

def test_joined_charts_are_one_copy_and_a_second_chart_is_named(env, h):
    a, b = two(env, h)
    visit(env, h, pid=a)
    visit(env, h, "Lens OD 3+ cortical changes. Assessment: cortical cataract OD. Plan: monitor.", pid=b)
    assert "second chart of this person" in state(env, h, a)["tell"][0]
    make(env, h, b)
    joined(env, h, a, b)
    t = words(paper(env, h, a))
    assert "cortical cataract OD" in t and "cataract OS" in t and not state(env, h, a)["tell"] and len(state(env, h, a)["copies"]) == 2


def test_a_copy_made_while_two_people_shared_a_chart_is_told(env, h):
    a, b = two(env, h)
    visit(env, h, pid=a)
    visit(env, h, pid=b)
    make(env, h, a)
    join = joined(env, h, a, b)
    cid = make(env, h, a, asked_by="representative", asked_name="Paolo Marchetti").copy_id
    assert env["client"].post(f"/record-copies/{cid}/given", headers=h["frontdesk"], json={"to": "Paolo Marchetti"}).status_code == 200
    assert separate(env, h, join).status_code == 200
    tasks = [t for t in owner_rows(env, "SELECT detail, role FROM tasks WHERE title = 'A copy of the record holds another person''s record too' AND patient_id IN (%s, %s)", a, b)]
    assert len(tasks) == 1 and tasks[0]["role"] == "admin" and "Paolo Marchetti" in tasks[0]["detail"]
    assert "joined with another person's by mistake" in " ".join(state(env, h, a)["tell"])


# ---------- what two reviewers found ----------

def backdate(env, table, key, value, sets):
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute(f"UPDATE {table} SET {sets} WHERE {key} = %s", (value,))


def part(t, a, b):
    assert a in t, (a, t)
    return t[t.index(a):].split(b)[0]


def test_from_a_day_on_holds_what_was_written_since_about_older_visits(env, h):
    c = env["client"]
    eid, pid = visit(env, h, "Lens OS 1+ nuclear sclerosis. Assessment: early cataract OS. Plan: monitor.")
    s = study(c, h, pid)
    i = up(c, h, s["study_id"], png(5), "image/png", eye="OD").json()
    backdate(env, "encounters", "encounter_id", eid, "date_of_service = '2024-02-03', signed_at = '2024-02-03T20:00Z'")
    backdate(env, "imaging_studies", "study_id", s["study_id"], "study_at = '2024-02-03T15:00Z', created_at = '2024-02-03T15:00Z'")
    backdate(env, "imaging_instances", "study_id", s["study_id"], "created_at = '2024-02-03T15:00Z'")
    t = words(paper(env, h, pid, since="2026-01-01"))
    assert "early cataract" not in t and "Photo of the retina" not in t
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "It was the RIGHT eye."}).status_code == 201
    assert c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "Suspicious nevus.", "image_revision": i["image_revision"]}).status_code == 200
    t = words(paper(env, h, pid, since="2026-01-01"))
    assert "It was the RIGHT eye." in t and "early cataract" in t and "Suspicious nevus." in t


def test_what_came_of_an_order_is_in_it(env, h):
    c = env["client"]
    eid, pid = visit(env, h, "Lids OD nodule. Assessment: lesion right lower lid. Plan: biopsy taken today, refer to retina.")
    for t in owner_rows(env, "SELECT task_id, title, kind FROM tasks WHERE encounter_id = %s AND kind IN ('order', 'referral')", eid):
        assert c.post(f"/tasks/{t['task_id']}/done", headers=h["technician" if t["kind"] == "order" else "frontdesk"], json={"resolution": f"{t['kind']}: basal cell carcinoma"}).status_code == 200
    t = words(paper(env, h, pid))
    got = part(t, "Tests and referrals: what came of them", "Phone calls")
    assert "basal cell carcinoma" in got and "biopsy" in got.lower(), t


def test_how_a_glasses_prescription_stands(env, h):
    c = env["client"]
    eid, pid = signed_with_glasses(c, h)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The patient also mentioned a dry mouth."}).status_code == 201
    t = words(paper(env, h, pid))
    assert "ask whether this still holds" in t and "no longer" not in t
    e2, _, _, body = new_visit(c, h, SAY, pid=pid)
    r = c.post(f"/encounters/{e2}/prescriptions", headers=h["provider"], json={"kind": "contacts", "od": {"sph": 2.0, "cyl": -0.75, "axis": 5, "bc": 8.6, "dia": 14.2}, "os": {"sph": -1.5, "bc": 8.6, "dia": 14.2}, "notes": "monthly"})
    assert r.status_code == 201, r.text
    assert "base curve" not in words(paper(env, h, pid))      # that visit is not signed
    assert sign_confirming(c, h["provider"], e2, body).status_code == 200
    assert "sphere +2.00, cylinder -0.75, axis 5, base curve 8.6, diameter 14.2" in words(paper(env, h, pid))


def test_a_refill_that_was_taken_back_is_not_ordered(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    m = listed(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="bid")
    said = call(c, h["frontdesk"], pid, "Needs more drops")
    line = next(x for x in c.get("/calls", headers=h["provider"]).json() if x["call_id"] == said["call_id"])["beside"]["medicines"][0]["line"]
    assert answer(c, h["provider"], said["call_id"], "refill", refills=[{"med_id": m["med_id"], "line": line, "despite": []}]).status_code < 300
    assert "The doctor ordered a refill. timolol 0.5%" in (t := words(paper(env, h, pid))) and "cancelled later" not in t
    backdate(env, "patient_calls", "call_id", said["call_id"], "taken_at = '2024-02-04T15:00Z'")
    backdate(env, "call_answers", "call_id", said["call_id"], "answered_at = '2024-02-04T15:00Z'")
    assert "Needs more drops" not in words(paper(env, h, pid, since=str(dt.date.today())))
    assert c.post(f"/calls/{said['call_id']}/refills/{m['med_id']}/take-back", headers=h["provider"]).status_code < 300
    assert "(this refill was cancelled later)" in words(paper(env, h, pid))
    assert "(this refill was cancelled later)" in words(paper(env, h, pid, since=str(dt.date.today())))


def test_a_bill_shows_what_was_decided_not_a_change_that_was_given_up(env, h, tmp_path):
    from tests.test_claim_corrections import body_of, correct
    eid, claim = clean_claim(env, h)
    pid = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    finish(env, h, claim, tmp_path, to="accepted")
    assert remit(env, h, claim["claim_id"]).status_code == 200
    put(env, claim["claim_id"], "patient_responsibility = 40")
    old, b = claim["cpt_codes"][0]["code"], body_of(claim)
    r = correct(env, h, claim["claim_id"], **{**b, "cpt_codes": [{**b["cpt_codes"][0], "code": "92014"}]})
    assert r.status_code < 300, r.text
    t = part(words(paper(env, h, pid)), "Bills and payments", "End of the copy")
    assert old != "92014" and f"{old} " in t and "92014" not in t and "A change of this bill is being worked on" in t
    assert env["client"].post(f"/claims/{r.json()['claim_id']}/close", headers=h["biller"], json={"reason": "it was right after all"}).status_code == 200
    t = part(words(paper(env, h, pid)), "Bills and payments", "End of the copy")
    assert f"{old} " in t and "92014" not in t and "being worked on" not in t and "$40.00 decided by the insurer" in t


def test_a_medicine_of_another_person_and_one_that_was_stopped_for_a_reason(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    stop = lambda m, who, why, **k: c.post(f"/medications/{m['med_id']}/stop", headers=h[who], json={"reason": why, **k})      # noqa: E731
    wrong = listed(env, h, pid, "medications", name="methotrexate 15 mg", eye="NA", sig="weekly")
    backdate(env, "medications", "med_id", wrong["med_id"], "recorded_at = now() - interval '1 day'")
    assert stop(wrong, "technician", "wrong chart, belongs to another patient", mistake=True).status_code == 200
    assert stop(listed(env, h, pid, "medications", name="prednisolone 1%", eye="OD", sig="qid"), "provider", "pressure went up").status_code == 200
    t = words(paper(env, h, pid))
    assert "methotrexate" not in t and "prednisolone 1% right eye qid" in t and state(env, h, pid)["copies"][0]["contents"]["slips"] == 1
    # the reason alone hides nothing, whatever it says: only the person who takes it off knows
    assert stop(listed(env, h, pid, "medications", name="Lumigan", eye="OU", sig="qhs"), "technician", "Duplicate with new Rx, entered wrong eye by mistake").status_code == 200
    eid, _ = visit(env, h, "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: start prednisolone 1% qid OS. Return in 1 month.", pid=pid)
    [rx] = owner_rows(env, "SELECT med_id FROM medications WHERE encounter_id = %s", eid)
    assert stop(rx, "provider", "never took it", mistake=True).status_code == 409 and stop(rx, "provider", "never took it").status_code == 200      # what a visit prescribed was this patient's
    t = words(paper(env, h, pid))
    assert "Lumigan" in t and "Duplicate with new Rx" in t and "never took it" in t and "methotrexate" not in t


def test_every_read_of_the_doctor_is_in_it(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    read = lambda text, rev: c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": text, "image_revision": rev})      # noqa: E731
    assert read("Disc hemorrhage at 5 o'clock.", up(c, h, s["study_id"], png(5), "image/png", eye="OD").json()["image_revision"]).status_code == 200
    rev = up(c, h, s["study_id"], png(6), "image/png", eye="OD").json()["image_revision"]
    t = words(paper(env, h, pid))
    assert "Disc hemorrhage at 5 o'clock." in t and "A picture was added after that" in t
    assert read("The hemorrhage is gone.", rev).status_code == 200
    t = words(paper(env, h, pid))
    assert "Disc hemorrhage at 5 o'clock." in t and "The hemorrhage is gone." in t and "was added after" not in t


def test_an_answer_to_the_biller_is_no_correction_and_what_was_given_here_is_not_from_elsewhere(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    eid, _, _, body = new_visit(c, h, "Macula OS subretinal fluid. Eylea injection OS given today. Assessment: wet AMD OS. Plan: return 4 weeks.", pid=pid)
    r = sign_confirming(c, h["provider"], eid, {**body, "treatments": [{"code": "67028", "eye": "OS", "drug": "Eylea", "lot": "LOT77"}]})
    assert r.status_code == 200, r.text
    assert "Eylea, lot LOT77" in words(paper(env, h, pid))
    owner(env, "INSERT INTO notes (clinic_id, encounter_id, version, kind, content, created_by) SELECT clinic_id, encounter_id, 90, 'amendment', %s::jsonb, provider_id FROM encounters WHERE encounter_id = %s", json.dumps({"text": "Yes, bill it, you asked me twice.", "billing_codes": []}), eid)
    t = words(paper(env, h, pid))
    assert "asked me twice" in part(t, "About the bill, written on", "Treatments at") and "Correction, added" not in t and "(see the correction)" not in t
    [t0] = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)
    assert c.post(f"/treatments/{t0['treatment_id']}/remove", headers=h["provider"], json={"reason": "wrong drug, typed again"}).status_code == 200
    listed(env, h, pid, "treatments", name="Intravitreal injection", eye="OS", done_on=str(dt.date.today()), drug="Vabysmo")
    t = words(paper(env, h, pid))
    assert "another clinic said" not in t and "Vabysmo" in t and "taken off the chart on" in t and "LOT77" not in t


def test_who_the_patient_is_and_what_is_coming(env, h):
    c = env["client"]
    p = register(env, h, first_name="Ines", dob="1948-03-05")
    pid = p["patient_id"]
    assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"email": "ines@example.org", "language": "Spanish", "needs_interpreter": True, "primary_care_name": "Dr. Ann Lee"}).status_code == 200
    correct_name(env, h, p, last_name="Marchetti-Ruiz", confirm=True, seen=[x["patient_id"] for x in correct_name(env, h, p, ok=409, last_name="Marchetti-Ruiz")["possible_duplicates"]])
    visit(env, h, pid=pid)
    t = words(paper(env, h, pid))
    for piece in ("ines@example.org", "Spanish, interpreter needed", "Dr. Ann Lee", f"On file before as Ines {p['last_name']}, born", "To come back around"):
        assert piece in t, (piece, t)


# pictures as they come out of cameras and disks

def deep_grey():
    from PIL import Image
    out = io.BytesIO()
    im = Image.new("I;16", (256, 64))      # 16 bits of grey, as an OCT writes them
    im.putdata([x * 16 for _ in range(64) for x in range(256)])
    im.save(out, "PNG")
    return out.getvalue()


def test_a_dark_grey_scan_is_not_a_white_page():
    import base64
    from PIL import Image, ImageStat
    shown, deep = record_copy._shown(deep_grey())
    im = Image.open(io.BytesIO(base64.b64decode(shown.split(",")[1]))).convert("L")
    assert deep and 100 < ImageStat.Stat(im).mean[0] < 155 and im.getextrema()[0] < 10 and im.getextrema()[1] > 245


def test_a_picture_that_cannot_be_shown_or_is_damaged_keeps_nobody_from_the_record(env, h, monkeypatch):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    photo = jpeg(12)
    assert up(c, h, s["study_id"], photo, "image/jpeg", eye="OD").status_code == 201

    def breaks(im):
        raise TypeError("bad operand type for abs(): 'str'")
    with monkeypatch.context() as m:      # what Pillow says to a photo with a malformed tag
        m.setattr(record_copy.ImageOps, "exif_transpose", breaks)
        files = unzip(make(env, h, pid, "file"))
        assert photo in files.values() and b"this page cannot show" in files["record.html"]
        assert "ask the clinic for the file" in words(paper(env, h, pid))
    for bad in (b"", photo[:300], b"<html>gateway</html>"):      # storage answers, but not with what was stored
        with monkeypatch.context() as m:
            m.setattr(storage.backend(), "get", lambda key, bad=bad: bad)
            assert list(unzip(make(env, h, pid, "file"))) == ["pictures/001_missing.txt", "record.html"]
            assert "This picture is missing here" in words(paper(env, h, pid))
        assert state(env, h, pid)["copies"][0]["contents"]["missing"] == 1


def test_a_long_copy_leaves_piece_by_piece_and_holds_nothing(env, h, monkeypatch):
    """The first bytes come before the last picture is read, no connection of the pool is taken meanwhile, and a payment does not wait."""
    from app import db
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    for n in range(3):
        assert up(c, h, s["study_id"], jpeg(20 + n), "image/jpeg", eye="OD").status_code == 201
    real, free = storage.backend().get, []

    def get(key):
        st = db.pool().get_stats()
        free.append(st["pool_size"] - st["pool_available"])
        assert pay(env, h, pid, 1).status_code == 201
        return real(key)
    monkeypatch.setattr(storage.backend(), "get", get)
    assert make(env, h, pid).copy_id and free == [0, 0, 0]
    with db.scoped(*owner_ids(env)) as conn:
        d = record_copy.gather(conn, pid, None)
    out = record_copy._leave(d, record_copy.CopyIn(form="file"), None, None)
    first = next(out)
    assert len(free) == 4 and first.startswith(b"PK")
    before = len(state(env, h, pid)["copies"])
    out.close()      # the browser went away: nobody has a copy, and none is on file
    assert len(state(env, h, pid)["copies"]) == before


def owner_ids(env):
    [u] = owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'frontdesk@demo.example'")
    return u["clinic_id"], u["user_id"]


def test_a_join_while_it_is_copied_ends_the_copy(env, h, monkeypatch):
    a, b = two(env, h)
    visit(env, h, pid=a)
    s = study(env["client"], h, a)
    assert up(env["client"], h, s["study_id"], jpeg(31), "image/jpeg", eye="OD").status_code == 201
    real = storage.backend().get

    def meanwhile(key):
        monkeypatch.setattr(storage.backend(), "get", real)
        joined(env, h, a, b)
        return real(key)
    monkeypatch.setattr(storage.backend(), "get", meanwhile)
    assert "joined with another one" in make(env, h, a).failed and not state(env, h, a)["copies"]
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE action = 'FAILED' AND record_id LIKE '%%record-copies' AND detail -> 'path_params' ->> 'patient_id' = %s", str(a))
    assert make(env, h, a).copy_id


def test_nobody_writes_another_name_or_day_into_the_list(env, h):
    from app import db
    eid, pid = visit(env, h)
    cid = make(env, h, pid).copy_id
    clinic, me = owner_ids(env)
    [boss] = owner_rows(env, "SELECT user_id FROM users WHERE email = 'admin@demo.example'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.scoped(clinic, me) as conn:
        conn.execute("INSERT INTO record_copies (patient_id, form, asked_by, contents, sha256, made_by) VALUES (%s, 'paper', 'patient', '{}', 'x', %s)", (pid, boss["user_id"]))
    with db.scoped(clinic, me) as conn:
        conn.execute("UPDATE record_copies SET given_to = 'Her', given_how = 'in person', given_by = %s, given_at = '2019-01-01' WHERE copy_id = %s", (boss["user_id"], cid))
    [row] = owner_rows(env, "SELECT given_by, given_at > now() - interval '1 minute' AS now FROM record_copies WHERE copy_id = %s", cid)
    assert row == {"given_by": me, "now": True}


# ---------- what a third reviewer found: what is left out must not look like "there is none" ----------

def test_a_reaction_to_a_medicine_is_not_taken_for_a_mistake(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    for name, who, why, off in (("prednisolone 1%", "provider", "used it six times a day by mistake, pressure 42: steroid responder", False), ("bromfenac", "technician", "red, itchy eye: allergic reaction", False),
                           ("brimonidine 0.2%", "technician", "finished the bottle", False), ("digoxin", "technician", "another patient's", True), ("warfarin", "provider", "typed here by me", True)):
        m = listed(env, h, pid, "medications", name=name, eye="OD", sig="qid")
        assert c.post(f"/medications/{m['med_id']}/stop", headers=h[who], json={"reason": why, "mistake": off}).status_code == 200
    t = part(words(paper(env, h, pid)), "Medicines", "Problems")
    for piece in ("steroid responder", "bromfenac right eye", "allergic reaction", "finished the bottle", "2 medicines that had been put on this list by mistake are not shown"):
        assert piece in t, (piece, t)
    assert "digoxin" not in t and "warfarin" not in t


def test_an_allergy_that_nobody_entered_yet_is_said(env, h):
    eid, pid = visit(env, h, "Allergic to sulfa. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor.")
    t = part(words(paper(env, h, pid)), "Allergies", "Medicines")
    assert "sulfa" in t and "not settled yet whether it belongs on this list" in t and "None are written down" not in t
    tell = " ".join(state(env, h, pid)["tell"])
    assert "allergy that was mentioned" in tell and "sulfa" not in tell      # the desk is not shown what it is
    listed(env, h, pid, "allergies", substance="sulfa")
    t = part(words(paper(env, h, pid)), "Allergies", "Medicines")
    assert "sulfa" in t and "not settled yet" not in t and not state(env, h, pid)["tell"]


def test_a_medicine_the_plan_may_have_stopped_is_not_shown_as_settled(env, h):
    pid = register(env, h)["patient_id"]
    listed(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="bid")
    visit(env, h, "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS, asthma attack from the drops. Plan: stop timolol. Return in 1 month.", pid=pid)
    t = words(paper(env, h, pid))
    assert "Not settled yet" in part(t, "Medicines", "Problems") and "timolol 0.5% OU bid" in part(t, "Not settled yet", "Problems")
    assert "Not settled when the visit was signed, whether the plan stops it: timolol 0.5% OU bid" in t
    tell = " ".join(state(env, h, pid)["tell"])
    assert "stopped one of the medicines" in tell and "timolol" not in tell


def test_a_diagnosis_taken_back_as_a_mistake_says_so_in_the_visit(env, h):
    c = env["client"]
    eid, pid = visit(env, h, "Optic nerve OD cup 0.8. Assessment: primary open angle glaucoma OD, severe stage. Plan: monitor.")
    [p] = c.get(f"/patients/{pid}", headers=h["provider"]).json()["problems"]
    assert "it was a mistake" not in words(paper(env, h, pid))
    assert c.post(f"/problems/{p['problem_id']}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "wrong diagnosis"}).status_code == 200
    backdate(env, "encounters", "encounter_id", eid, "date_of_service = '2024-02-03', signed_at = '2024-02-03T20:00Z'")
    for since in (None, str(dt.date.today())):
        assert f"({p['code']}): taken off the list of problems on" in words(paper(env, h, pid, since=since))


def test_the_older_contact_lens_prescription_is_not_the_good_one(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    for sph in (2.0, 4.0):
        eid, _, _, body = new_visit(c, h, SAY, pid=pid)
        r = c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"], json={"kind": "contacts", "od": {"sph": sph, "bc": 8.6, "dia": 14.2}, "os": {"sph": sph, "bc": 8.6, "dia": 14.2}})
        assert r.status_code == 201, r.text
        assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    t = part(words(paper(env, h, pid)), "Glasses and contact lens", "Bills")
    new, old = t.index("+4.00"), t.index("+2.00")
    assert new < old and "until" in t[new:old] and "there is a newer one" in t[old:] and "until" not in t[old:]


def test_words_about_a_scan_whose_pictures_are_all_gone_are_not_missing_in_silence(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    i = up(c, h, s["study_id"], png(5), "image/png", eye="OD").json()
    assert c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "Disc hemorrhage.", "image_revision": i["image_revision"]}).status_code == 200
    assert c.post(f"/imaging/instances/{i['instances'][0]['instance_id']}/remove", headers=h["provider"], json={"reason": "blurred"}).status_code == 200
    t = words(paper(env, h, pid))
    assert "hemorrhage" not in t and "Earlier words of the doctor are not in this copy" in t and "All its pictures were taken off the chart." in t and "No doctor's words are on file" not in t


def test_from_a_day_on_holds_what_was_only_written_down_since(env, h):
    """Signed late, a treatment told today, an answer given today, a treatment taken back today, a picture added today, a bill decided today."""
    c, today = env["client"], str(dt.date.today())
    old = "date_of_service = '2024-02-03', signed_at = '2024-02-03T20:00Z'"

    def aged(say, sets=old):
        eid, pid = visit(env, h, say)
        backdate(env, "encounters", "encounter_id", eid, sets)
        backdate(env, "billing_claims", "encounter_id", eid, "created_at = '2024-02-03T20:00Z'")
        return eid, pid
    late = lambda pid: words(paper(env, h, pid, since=today))      # noqa: E731
    eid, pid = aged("Lens OS 1+ nuclear sclerosis. Assessment: early cataract OS. Plan: monitor.", "date_of_service = '2024-02-03'")
    assert "early cataract" in late(pid)
    eid, pid = aged("Lens OS 1+ nuclear sclerosis. Assessment: early cataract OS. Plan: monitor.")
    assert "early cataract" not in late(pid) and "Bills and payments" not in late(pid)
    listed(env, h, pid, "treatments", name="Laser iridotomy", eye="OD", done_on="2023-05-01")
    assert "iridotomy" in late(pid)
    said = call(c, h["frontdesk"], pid, "Drops burn")
    backdate(env, "patient_calls", "call_id", said["call_id"], "taken_at = '2024-02-04T15:00Z'")
    assert "Drops burn" not in late(pid)
    assert answer(c, h["provider"], said["call_id"], "line", words="Stop the drops at once.").status_code == 201
    assert "Drops burn" in late(pid) and "Stop the drops at once." in late(pid)
    s = study(c, h, pid)
    assert up(c, h, s["study_id"], png(5), "image/png", eye="OD").status_code == 201
    backdate(env, "imaging_studies", "study_id", s["study_id"], "study_at = '2024-02-03T15:00Z', created_at = '2024-02-03T15:00Z'")
    assert "Photo of the retina" in late(pid)
    owner(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 60, patient_responsibility = 40, adjustment = 0, posted_at = now() WHERE encounter_id = %s", eid)
    t = late(pid)
    assert "Bills and payments" in t and "$40.00" in part(t, "Bills and payments", "End of the copy") and "Still to pay" in t and "early cataract" not in t


def test_what_changes_while_it_is_copied_ends_the_copy_and_so_does_a_closed_account(env, h, monkeypatch):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    assert up(c, h, s["study_id"], jpeg(41), "image/jpeg", eye="OD").status_code == 201
    a = listed(env, h, pid, "allergies", substance="penicillin")
    real, reads = storage.backend().get, lambda: owner_rows(env, "SELECT count(*) AS n FROM audit_logs WHERE action = 'READ' AND table_name = 'allergies' AND record_id = %s", str(a["allergy_id"]))[0]["n"]
    before = reads()
    assert make(env, h, pid).copy_id and reads() == before + 1      # looking twice is one reading in the log

    def while_it_runs(do):
        def get(key):
            monkeypatch.setattr(storage.backend(), "get", real)
            do()
            return real(key)
        monkeypatch.setattr(storage.backend(), "get", get)
        return make(env, h, pid)
    assert "was changed while" in while_it_runs(lambda: c.post(f"/allergies/{a['allergy_id']}/remove", headers=h["technician"], json={"reason": "other patient"})).failed
    assert make(env, h, pid).copy_id
    assert "ession" in while_it_runs(lambda: owner(env, "UPDATE auth_sessions SET revoked_at = now(), revoke_reason = 'logout' WHERE user_id = (SELECT user_id FROM users WHERE email = 'frontdesk@demo.example') AND revoked_at IS NULL")).failed
    backdate(env, "auth_sessions", "user_id", owner_ids(env)[1], "revoked_at = NULL, revoke_reason = NULL")      # the other tests go on with this session
    assert len(owner_rows(env, "SELECT 1 FROM record_copies WHERE patient_id = %s", pid)) == 2


def test_a_file_with_missing_pictures_is_never_silent(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid)
    for k in range(3):
        assert up(c, h, s["study_id"], jpeg(50 + k), "image/jpeg", eye="OD").status_code == 201
    for f in owner_rows(env, "SELECT object_key FROM imaging_instances WHERE study_id = %s", s["study_id"]):
        storage.backend().delete(f["object_key"])
    from app import record_copy as rc
    got = make(env, h, pid, "file")
    assert [n for n in unzip(got) if n.endswith("_missing.txt")] == ["pictures/001_missing.txt", "pictures/002_missing.txt", "pictures/003_missing.txt"]
    assert rc.e("Rosa\u202e123") == "Rosa123"      # a sign that turns the rest of the line round


def test_nobody_without_a_name_writes_a_copy_down_as_given(env, h):
    from app import db
    eid, pid = visit(env, h)
    cid = make(env, h, pid).copy_id
    clinic, me = owner_ids(env)
    with pytest.raises(psycopg.errors.CheckViolation), db.scoped(clinic, me) as conn:
        conn.execute("SELECT set_config('app.user_id', '', true)")
        conn.execute("UPDATE record_copies SET given_to = 'Her', given_how = 'in person', given_by = %s, given_at = '2019-01-01' WHERE copy_id = %s", (me, cid))


# ---------- what a fourth reviewer found ----------

def test_a_reminder_sent_on_as_not_done_is_still_said(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    m = listed(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="bid")
    visit(env, h, "Allergic to sulfa. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: stop timolol. Return in 1 month.", pid=pid)
    for t in owner_rows(env, "SELECT task_id, title FROM tasks WHERE patient_id = %s AND status = 'open' AND (title LIKE 'Allergy mentioned%%' OR title LIKE 'Medication list:%%')", pid):
        assert c.post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"outcome": "not-done", "resolution": "could not reach the doctor"}).status_code == 200
    t = words(paper(env, h, pid))
    assert "sulfa" in part(t, "Allergies", "Medicines") and "None are written down" not in t and "timolol 0.5% OU bid" in part(t, "Not settled yet", "Problems") and len(state(env, h, pid)["tell"]) == 2
    # the chart settles it, whoever still has to close the task
    assert c.post(f"/medications/{m['med_id']}/stop", headers=h["provider"], json={"reason": "asthma"}).status_code == 200
    listed(env, h, pid, "allergies", substance="sulfa")
    t = words(paper(env, h, pid))
    assert "Not settled yet:" not in t and "not settled yet whether it belongs" in t and len(state(env, h, pid)["tell"]) == 1      # an allergy is said until its task is closed


# ---------- what a fifth reviewer found ----------

def test_a_stop_that_nobody_settled_is_said_however_the_line_is_written(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    m = listed(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="bid")
    long = listed(env, h, pid, "medications", name="prednisolone acetate 1% ophthalmic suspension shaken well before every use", eye="OD", sig="one drop " + "then less " * 18)
    visit(env, h, "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: stop timolol. Stop prednisolone. Return in 1 month.", pid=pid)
    listed(env, h, pid, "medications", name="Timolol 0.5%", eye="OU", sig="once daily")
    assert c.post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "uses it once daily, line corrected"}).status_code == 200
    t = part(words(paper(env, h, pid)), "Not settled yet", "Problems")
    assert "timolol 0.5% OU bid" in t and "prednisolone acetate 1%" in t
    assert c.post(f"/medications/{long['med_id']}/stop", headers=h["provider"], json={"reason": "finished"}).status_code == 200
    t = part(words(paper(env, h, pid)), "Not settled yet", "Problems")
    assert "timolol" in t and "is it stopped? prednisolone" not in t


def test_hives_are_not_hidden_behind_nausea(env, h):
    pid = register(env, h)["patient_id"]
    listed(env, h, pid, "allergies", substance="ciprofloxacin", reaction="nausea")
    visit(env, h, "Patient says Cipro gave her hives. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Return in 1 month.", pid=pid)
    [t] = owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND status = 'open' AND title LIKE 'Allergy mentioned%%'", pid)
    assert "not settled yet whether it belongs" in part(words(paper(env, h, pid)), "Allergies", "Medicines") and state(env, h, pid)["tell"]


def test_a_double_line_ended_as_a_mistake_says_nothing_about_the_diagnosis(env, h):
    eid, pid = visit(env, h)
    owner(env, "INSERT INTO problems (clinic_id, patient_id, code, description, eye, status, ended_at, ended_by, ended_reason) SELECT clinic_id, patient_id, code, description, eye, 'mistake', now(), "
               "(SELECT user_id FROM users WHERE email = 'technician@demo.example'), 'typed twice' FROM problems WHERE patient_id = %s AND status = 'active'", pid)
    assert "it was a mistake" not in words(paper(env, h, pid))


def test_a_report_filed_for_the_wrong_patient_leaves_no_name(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    s = study(c, h, pid, description="Report about Mrs. Agnes Smith")
    i = up(c, h, s["study_id"], png(5), "image/png", eye="OD").json()
    assert "Agnes" in paper(env, h, pid)
    assert c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "Read.", "image_revision": i["image_revision"]}).status_code == 200
    assert c.post(f"/imaging/instances/{i['instances'][0]['instance_id']}/remove", headers=h["provider"], json={"reason": "another patient's"}).status_code == 200
    page = paper(env, h, pid)
    assert "Agnes" not in page and "All its pictures were taken off the chart." in page


def test_from_a_day_on_holds_what_was_filled_in_or_taken_back_since(env, h):
    c, today = env["client"], str(dt.date.today())
    pid = register(env, h)["patient_id"]
    late = lambda: words(paper(env, h, pid, since=today))      # noqa: E731
    eid, _, _, body = new_visit(c, h, "Macula OS subretinal fluid. Eylea injection OS given today. Assessment: wet AMD OS. Plan: return 4 weeks.", pid=pid)
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    s = study(c, h, pid)
    pictures = [up(c, h, s["study_id"], png(k), "image/png", eye="OD").json()["instances"][-1] for k in (5, 6)]
    for table, key, value, sets in (("encounters", "encounter_id", eid, "date_of_service = '2024-02-03', signed_at = '2024-02-03T20:00Z'"), ("billing_claims", "encounter_id", eid, "created_at = '2024-02-03T20:00Z'"),
                                    ("treatments", "encounter_id", eid, "done_on = '2024-02-03', recorded_at = '2024-02-03T20:00Z'"), ("imaging_studies", "study_id", s["study_id"], "study_at = '2024-02-03T15:00Z', created_at = '2024-02-03T15:00Z'"),
                                    ("imaging_instances", "study_id", s["study_id"], "created_at = '2024-02-03T15:00Z'"), ("imaging_revisions", "study_id", s["study_id"], "changed_at = '2024-02-03T15:00Z'")):
        backdate(env, table, key, value, sets)
    t = late()
    assert "Treatments Day" not in t and "Photo of the retina" not in t and "Bills and payments" not in t
    assert c.post(f"/imaging/instances/{pictures[0]['instance_id']}/remove", headers=h["provider"], json={"reason": "blurred"}).status_code == 200
    assert "Photo of the retina" in late()
    owner(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 60, patient_responsibility = 40, adjustment = 0, posted_at = '2024-02-20T20:00Z' WHERE encounter_id = %s", eid)
    assert "Your part" not in late()
    r = c.post(f"/patients/{pid}/write-offs", headers=h["biller"], json={"amount": 15, "reason": "hardship", "payment_id": str(uuid.uuid4()), "claim_id": str(owner_rows(env, "SELECT claim_id FROM billing_claims WHERE encounter_id = %s", eid)[0]["claim_id"])})
    assert r.status_code == 201, r.text
    assert "of which $15.00 is not charged" in late()
    [t0] = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)
    r = c.post(f"/treatments/{t0['treatment_id']}/fill", headers=h["technician"], json={"drug": "Eylea", "lot": "LOT77"})
    assert r.status_code == 200, r.text
    assert "LOT77" in late()


# ---------- what a sixth reviewer found ----------

def off(env, h, m, why="another patient's", who="technician"):
    return env["client"].post(f"/medications/{m['med_id']}/stop", headers=h[who], json={"reason": why, "mistake": True})


def test_a_medicine_prescribed_or_refilled_here_was_this_patients(env, h):
    c = env["client"]
    pid = register(env, h)["patient_id"]
    typed = listed(env, h, pid, "medications", name="latanoprost 0.005%", eye="OU", sig="at bedtime")
    eid, _ = visit(env, h, pid=pid)
    owner(env, "UPDATE notes SET content = content || '{\"medications\": [{\"name\": \"Latanoprost 0.005%%\", \"eye\": \"OU\", \"sig\": \"at bedtime\"}]}' WHERE encounter_id = %s AND kind = 'signed'", eid)
    assert off(env, h, typed).status_code == 409 and env["client"].post(f"/medications/{typed['med_id']}/stop", headers=h["technician"], json={"reason": "finished"}).status_code == 200
    m = listed(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="bid")
    said = call(c, h["frontdesk"], pid, "Needs more drops")
    line = next(x for x in c.get("/calls", headers=h["provider"]).json() if x["call_id"] == said["call_id"])["beside"]["medicines"][0]["line"]
    assert answer(c, h["provider"], said["call_id"], "refill", refills=[{"med_id": m["med_id"], "line": line, "despite": []}]).status_code < 300
    assert off(env, h, m).status_code == 409


def test_not_hers_said_while_two_people_shared_a_chart_hides_nothing(env, h):
    a, b = two(env, h)
    visit(env, h, pid=a)
    m = listed(env, h, b, "medications", name="digoxin", eye="NA", sig="daily")
    join = joined(env, h, a, b)
    assert off(env, h, m, "not hers").status_code == 200
    assert "digoxin" not in words(paper(env, h, a))
    assert separate(env, h, join).status_code == 200
    t = words(paper(env, h, b))
    assert "digoxin" in part(t, "Earlier medicines", "Problems") and "by mistake is not shown" not in t


def test_a_diagnosis_that_was_over_is_not_called_a_mistake(env, h):
    eid, pid = visit(env, h)
    line = "INSERT INTO problems (clinic_id, patient_id, encounter_id, code, description, eye, status, ended_at, ended_by, ended_reason) SELECT clinic_id, patient_id, encounter_id, code, description, 'OU', 'mistake', now(), " \
           "(SELECT user_id FROM users WHERE email = 'provider@demo.example'), 'not that' FROM problems WHERE patient_id = %s AND code = 'H25.12'"
    [p] = owner_rows(env, "SELECT problem_id FROM problems WHERE patient_id = %s AND code = 'H25.12'", pid)
    assert env["client"].post(f"/problems/{p['problem_id']}/end", headers=h["provider"], json={"outcome": "resolved", "reason": "cataract removed"}).status_code == 200
    owner(env, line, pid)
    assert "it was a mistake" not in words(paper(env, h, pid))
    owner(env, "DELETE FROM problems WHERE patient_id = %s AND status = 'resolved'", pid)      # the line for both eyes was the only one: then it was this one
    assert "it was a mistake" in words(paper(env, h, pid))


def test_a_corrected_spelling_does_not_answer_the_question(env, h):
    pid = register(env, h)["patient_id"]
    m = listed(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="bid")
    visit(env, h, "Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: stop timolol. Return in 1 month.", pid=pid)
    owner(env, "UPDATE tasks SET title = replace(title, 'timolol', 'timilol') WHERE patient_id = %s", pid)
    owner(env, "UPDATE medications SET name = 'timilol 0.5%%' WHERE med_id = %s", m["med_id"])
    listed(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="bid")
    assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "spelling corrected"}).status_code == 200
    t = words(paper(env, h, pid))
    assert "timilol" in part(t, "Not settled yet", "Problems")
    owner(env, "UPDATE medications SET recorded_at = now() + interval '3 hours' WHERE patient_id = %s AND status = 'active'", pid)      # typed at another time: no correction
    assert "Not settled yet" not in words(paper(env, h, pid))


def test_a_finding_taken_over_from_an_earlier_exam_says_so(env, h):
    eid, pid = visit(env, h)
    owner(env, "UPDATE notes SET content = content || '{\"unchanged\": {\"lens_os\": \"2026-06-02\"}}' WHERE encounter_id = %s AND kind = 'signed'", eid)
    assert "nuclear sclerosis (unchanged since June 2, 2026)" in words(paper(env, h, pid))
