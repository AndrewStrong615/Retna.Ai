"""A copy of the record for the patient (app/record_copy.py, migration 054): everything signed is in it, word for word; drafts, mistakes and other people are not; every
copy is on file with who asked and to whom it was given. Synthetic patients, real PostgreSQL."""
import io
import json
import re
import uuid
import zipfile
from html import unescape
from pathlib import Path

import psycopg
import pytest

from app import record_copy, scribe, storage
from tests.review_util import sign_confirming
from tests.test_calls import answer, call
from tests.test_claim_corrections import finish
from tests.test_glasses import change, signed as signed_with_glasses
from tests.test_imaging import dcm, jpeg, png, store, study, up  # noqa: F401
from tests.test_integrity import clean_claim, new_visit, owner_rows, queue  # noqa: F401
from tests.test_join_charts import joined, register, separate, two
from tests.test_letters import letter, of, send, sign as sign_with_letters
from tests.test_patient_payments import pay
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_unanswered_claims import put, remit

SAY = "Cornea OD clear. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year."


@pytest.fixture(scope="module")
def h(env, store):  # noqa: F811
    return {r: login(env["client"], f"{r}@demo.example") for r in ("provider", "technician", "frontdesk", "biller", "admin")}


def make(env, h, pid, form="paper", role="frontdesk", **body):
    return env["client"].post(f"/patients/{pid}/record-copies", headers=h[role], json={"form": form, **body})


def paper(env, h, pid, **body):
    r = make(env, h, pid, **body)
    assert r.status_code == 201, r.text
    return r.text


def words(page):
    """The page as a reader sees it."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", page, flags=re.S))))


def unzip(r):
    assert r.status_code == 201, r.text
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
    owner(env, "UPDATE medications SET status = 'stopped', stopped_at = now(), stopped_by = (SELECT user_id FROM users WHERE email = 'technician@demo.example'), stopped_reason = 'STAFF REMARK', encounter_id = %s WHERE med_id = %s", eid, old["med_id"])
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The cataract is in the left eye only."}).status_code == 201
    said = call(c, h["frontdesk"], pid, "Itchy right eye since Monday")
    assert answer(c, h["provider"], said["call_id"], "line", words="Cold compresses are fine.").status_code < 300
    t = words(paper(env, h, pid))
    for piece in ("Ines Marchetti", "born March 5, 1948", "4 Elm Street", "555-0142", "sulfa (hives)", "latanoprost 0.005% both eyes qhs", "ketorolac 0.5% left eye qid", "Asthma", "Vision with correction 20/40 20/25", "Eye pressure (mmHg) 17 19",
                  "Lens", "2+ nuclear sclerosis", "Assessment cataract OS", "Correction, added on", "The cataract is in the left eye only.", "isual field", "Intravitreal injection right eye Eylea", "Itchy right eye since Monday", "Cold compresses are fine.",
                  "Codes of this visit", "92012", "Bills and payments", "It holds the whole record.", "End of the copy"):
        assert piece in t, (piece, t)
    assert "STAFF REMARK" not in t and "None" not in t.replace("None are", "") and "null" not in t and "{" not in t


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
    known = {f"{k}_{s}" for k, _ in record_copy.PAIRS for s in ("od", "os")} | set(record_copy.WHOLE)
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
    assert "to Dr. Ann Lee, mailed" in t and "1 Main St" not in t
    # what the insurer paid, what is left and what was paid, in the numbers of the patient's account
    eid, claim = clean_claim(env, h)
    pid = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["patient_id"]
    assert "not billed yet" in words(paper(env, h, pid))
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
    assert r.headers["content-disposition"] == 'attachment; filename="record.zip"' and int(r.headers["content-length"]) == len(r.content)      # no name of a patient in a file's name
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
    assert c.post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "wrong chart"}).status_code == 200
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
    assert "Melanoma" not in page and "have not been read again yet" in page and page.count("<img ") == 1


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
    owner(env, "UPDATE encounters SET date_of_service = '2024-02-03' WHERE encounter_id = %s", eid)
    owner(env, "ALTER TABLE encounters ENABLE TRIGGER USER")
    listed(env, h, pid, "allergies", substance="sulfa")
    listed(env, h, pid, "treatments", name="Laser iridotomy", eye="OD", done_on="2023-05-01")
    visit(env, h, pid=pid)
    whole, late = words(paper(env, h, pid)), words(paper(env, h, pid, since="2025-01-01"))
    assert "early cataract" in whole and "February 3, 2024" in whole and "iridotomy" in whole
    assert "early cataract" not in late and "2024" not in late and "iridotomy" not in late and "sulfa" in late and "It holds what is dated January 1, 2025 or later" in late
    assert make(env, h, pid, since="2999-01-01").status_code == 422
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
        assert make(env, h, pid, form).status_code == 503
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
    assert make(env, h, pid).status_code == 409 and not state(env, h, pid)["copies"]


# ---------- on file ----------

def test_who_asked_who_made_it_and_who_got_it(env, h):
    c = env["client"]
    eid, pid = visit(env, h)
    assert make(env, h, pid, asked_by="doctor").status_code == 422 and make(env, h, pid, asked_by="other", asked_name="  ").status_code == 422
    r = make(env, h, pid, asked_by="doctor", asked_name="Dr. Alvarez")
    cid = r.headers["X-Record-Copy"]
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
    cid = make(env, h, a, asked_by="representative", asked_name="Paolo Marchetti").headers["X-Record-Copy"]
    assert env["client"].post(f"/record-copies/{cid}/given", headers=h["frontdesk"], json={"to": "Paolo Marchetti"}).status_code == 200
    assert separate(env, h, join).status_code == 200
    tasks = [t for t in owner_rows(env, "SELECT detail, role FROM tasks WHERE title = 'A copy of the record holds another person''s record too' AND patient_id IN (%s, %s)", a, b)]
    assert len(tasks) == 1 and tasks[0]["role"] == "admin" and "Paolo Marchetti" in tasks[0]["detail"]
    assert "joined with another person's by mistake" in " ".join(state(env, h, a)["tell"])
