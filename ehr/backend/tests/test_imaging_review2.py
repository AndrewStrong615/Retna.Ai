"""PR 72 review, round 2: Unicode-safe identity matching, identity confirmation bound to one file on the server,
concurrent replacements, and reads that go out of date when a study's images change. Real PostgreSQL; synthetic
files and patients only. Each test was written first and failed on 61a974c."""
import datetime as dt
from urllib.parse import quote

import psycopg
import pytest

from app import dicom, storage
from tests.test_imaging import (Broken, ada, dcm, h, owner, png, store, study, up)  # noqa: F401
from tests.test_imaging_safety import SIGN, Tx, jobs, new_upload, visit
from tests.test_phase1 import env, pytestmark  # noqa: F401

DOB = dt.date(1957, 3, 14)


# ---------- 1. identity: Unicode, one representation at a time, nothing ambiguous becomes a match ----------

def ident(name, first="Ada", last="Synthetic"):
    return dicom.identity(dicom.inspect(dcm(name=name), "application/dicom")["identity"], first, last, DOB)


def test_vowel_signs_are_part_of_a_name():
    """सीता (Sita) and सती (Sati) differ only in combining vowel signs, which the old normalisation dropped."""
    status, detail = ident("शर्मा^सती", first="सीता", last="शर्मा")
    assert status == "mismatch" and detail["conflict"] == ["given_name"] and detail["agree"] == ["family_name",
                                                                                                    "birth_date"]
    assert ident("शर्मा^सीता", first="सीता", last="शर्मा")[0] == "match"


def test_names_from_different_representations_never_combine():
    # the family name agrees in one representation and the given name in another: never a full match
    assert ident("Synthetic^Zed=Otherperson^Ada")[0] == "mismatch"
    status, detail = ident("Synthetic=^Ada")             # family alone in one group, given alone in another
    assert status == "mismatch" and detail["uncertain"] == ["family_name", "given_name"]
    # two Latin representations that disagree with each other: a conflict, even though one agrees fully
    assert ident("Synthetic^Ada=Synthetic^Zed")[1]["conflict"] == ["given_name"]


@pytest.mark.parametrize("name, uncertain", [
    ("Sÿnthetic^Àda", ["family_name", "given_name"]),    # accents differ from the chart: not silently equal
    ("Synthetic^Ada Marie", ["given_name"]),              # extra words in the given name: maybe a middle name, maybe not
])
def test_near_matches_need_a_person(name, uncertain):
    status, detail = ident(name)
    assert status == "mismatch" and detail["uncertain"] == uncertain and detail["conflict"] == []


def test_formatting_alone_still_matches():
    for name in ("SYNTHETIC^ADA", " synthetic ^ ada ", "Synthetic, Ada", "Synthetic^Ada^Marie^Dr^III",
                 "Synthetic^Ada=合成^エイダ", "Ｓｙｎｔｈｅｔｉｃ^Ａｄａ"):          # full-width letters are the same letters
        assert ident(name)[0] == "match", name
    assert ident("O'Brien-Smith^Ada", last="OBrien Smith")[0] == "match"   # punctuation and spaces only


# ---------- 2. identity confirmation is bound to one file, patient, study, user and finding ----------

def mismatch(c, h, sid, data, role="technician"):
    r = up(c, h, sid, data, role=role)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "identity_mismatch", r.text
    return r.json()["detail"]["confirmation"]


def confirm(c, h, sid, data, token, reason="Checked with the device operator: same patient", role="technician"):
    hd = {**h[role], "Content-Type": "application/dicom", "X-Identity-Confirmation": token}
    if reason is not None:
        hd["X-Identity-Confirmation-Reason"] = quote(reason)
    return c.post(f"/imaging/{sid}/instances", headers=hd, content=data)


def test_confirmation_is_bound_on_the_server(env, h, ada):
    from pydicom.uid import generate_uid
    c = env["client"]
    sid, other_sid = study(c, h, ada)["study_id"], study(c, h, ada)["study_id"]
    u = generate_uid()
    a, b = dcm(name="Synthetic^Zed", study=u), dcm(name="Synthetic^Zed", study=u)   # same finding, different files
    # the old browser boolean alone stores nothing any more
    assert up(c, h, sid, a, confirm_identity="true").status_code == 409
    tok = mismatch(c, h, sid, a)
    assert confirm(c, h, sid, b, tok).status_code == 409                       # another file
    assert confirm(c, h, other_sid, a, tok).status_code == 409                 # another study
    assert confirm(c, h, sid, a, tok, role="provider").status_code == 409      # another user
    assert confirm(c, h, sid, a, tok, reason=None).status_code == 422          # no reason
    assert confirm(c, h, sid, a, tok, reason="ok").status_code == 422          # too short to mean anything
    assert confirm(c, h, sid, a, "not-a-token").status_code == 409
    # a token issued for a different finding (given name) cannot confirm a file whose finding differs (birth date)
    tok_b = mismatch(c, h, sid, b)
    wrong_dob = dcm(name="Synthetic^Ada", dob="19990101", study=u)
    assert confirm(c, h, sid, wrong_dob, tok_b).status_code == 409
    assert owner(env, "SELECT count(*) FROM imaging_instances WHERE study_id = %s", (sid,))[0][0] == 0
    # the right file, study, user and finding, with a reason: stored, and the confirmation is on record
    r = confirm(c, h, sid, a, tok, reason="Checked with the device operator: same patient, typo")
    assert r.status_code == 201, r.text
    i = r.json()["instances"][0]
    assert i["identity_check"] == "mismatch_confirmed"
    conf = i["identity_detail"]["confirmation"]
    assert conf["reason"] == "Checked with the device operator: same patient, typo" and conf["by"] and conf["at"]
    log = owner(env, "SELECT detail->>'identity_confirmed', detail->>'reason', detail->>'sha256' FROM audit_logs "
                     "WHERE table_name = 'imaging_instances' AND record_id = %s AND detail ? 'identity_confirmed'",
                (i["instance_id"],))
    assert log and log[0][0] == "true" and log[0][1].endswith("same patient, typo") and log[0][2] == i["sha256"]


# ---------- 3. concurrent replacements ----------

class DuringPut(Broken):
    """Runs `then` once, while the first upload's bytes are being written (between its record and its finish)."""

    def __init__(self, inner, then):
        super().__init__(inner, fail=())
        self.then, self.results = then, []

    def put(self, *a):
        if self.then:
            go, self.then = self.then, None
            self.results.append(go())
        return self.inner.put(*a)


def statuses(env, sid):
    return dict(owner(env, "SELECT instance_id::text, status FROM imaging_instances WHERE study_id = %s", (sid,)))


def test_replacement_vs_replacement(env, h, ada, store):
    c = env["client"]
    sid = study(c, h, ada)["study_id"]
    old = up(c, h, sid, png(401), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    hook = DuringPut(store, lambda: up(c, h, sid, png(403), "image/png", eye="OD", replaces=old))
    storage.use(hook)
    try:
        first = up(c, h, sid, png(402), "image/png", eye="OD", replaces=old)
    finally:
        storage.use(store)
    second = hook.results[0]
    assert sorted([first.status_code, second.status_code]) == [201, 409], (first.text, second.text)
    st = statuses(env, sid)
    assert st[old] == "replaced" and sorted(st.values()).count("stored") == 1
    news = owner(env, "SELECT instance_id::text FROM imaging_instances WHERE replaces_instance_id = %s "
                      "AND status <> 'failed'", (old,))
    assert len(news) == 1                                                       # one successor, never two
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE record_id = %s AND detail ? 'replaced_by'",
                 (old,))[0][0] == 1                                             # one truthful audit row


def test_replacement_vs_replacement_in_the_database(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    old = up(c, h, sid, png(404), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    one, step1 = new_upload(clinic, prov, sid, replaces=old)
    two, step2 = new_upload(clinic, prov, sid, replaces=old)
    a = Tx(clinic, prov).run(step1, hold=True)
    assert a.done.wait(10) and a.error is None
    b = Tx(clinic, prov).run(step2)
    a.finish(); b.t.join(30)
    assert isinstance(b.error, psycopg.errors.UniqueViolation)
    # and a replacement can only become 'stored' once its original really was replaced
    bad = Tx(clinic, prov).run(("UPDATE imaging_instances SET status = 'stored' WHERE instance_id = %s", (one,))).finish()
    assert isinstance(bad.error, psycopg.errors.CheckViolation)


def test_replacement_vs_removal(env, h, ada, store):
    c = env["client"]
    sid = study(c, h, ada)["study_id"]
    old = up(c, h, sid, png(405), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    hook = DuringPut(store, lambda: c.post(f"/imaging/instances/{old}/remove", headers=h["provider"],
                                          json={"reason": "wrong patient"}))
    storage.use(hook)
    try:
        r = up(c, h, sid, png(406), "image/png", eye="OD", replaces=old)
    finally:
        storage.use(store)
    assert hook.results[0].status_code == 200                                   # the removal won
    assert r.status_code == 409 and "removed" in r.text, r.text                  # the replacement says so
    new = owner(env, "SELECT instance_id, status FROM imaging_instances WHERE replaces_instance_id = %s", (old,))[0]
    assert new[1] == "failed" and statuses(env, sid)[old] == "deleted"
    assert [s for s, *_ in jobs(env, new[0])] == ["done"]                        # its bytes were deleted again
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE record_id = %s AND detail ? 'replaced_by'",
                 (old,))[0][0] == 0                                             # no false 'replaced' record


# ---------- 4. a read goes out of date when the images change ----------

def sign_api(c, h, eid):
    note = c.post(f"/encounters/{eid}/process", headers=h["provider"],
                  json={"transcript": "Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 1 year."})
    assert note.status_code == 200, note.text
    body = {k: note.json()[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    return c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)


def read(c, h, sid, text):
    rev = c.get(f"/imaging/{sid}", headers=h["provider"]).json()["image_revision"]   # the set the viewer showed
    return c.put(f"/imaging/{sid}", headers=h["provider"], json={"interpretation": text, "image_revision": rev})


def test_read_goes_out_of_date_and_needs_a_new_read(env, h, ada):
    c = env["client"]
    eid, clinic, prov = visit(env, c, h, ada)
    sid = study(c, h, ada, encounter_id=eid)["study_id"]
    first = up(c, h, sid, png(411), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    assert read(c, h, sid, "Cup-to-disc 0.3, no haemorrhages").status_code == 200
    s = c.get(f"/imaging/{sid}", headers=h["provider"]).json()
    assert s["read_status"] == "current"
    assert read(c, h, sid, "overwrite attempt").status_code == 409                # a current read is never overwritten
    # the images change after the read (a new image; replacing or removing one works the same way)
    assert up(c, h, sid, png(412), "image/png", eye="OD").status_code == 201
    s = c.get(f"/imaging/{sid}", headers=h["provider"]).json()
    assert s["read_status"] == "outdated" and s["read_outdated_reason"]
    assert [r["interpretation"] for r in s["reads"]] == ["Cup-to-disc 0.3, no haemorrhages"]
    assert s["reads"][0]["instance_ids"] == [first]                               # what that read actually covered
    tasks = owner(env, "SELECT role, kind, status FROM tasks WHERE encounter_id = %s AND title LIKE 'Imaging changed%%'",
                  (eid,))
    assert tasks == [("provider", "clinical", "open")]
    # the visit cannot be signed on an outdated read (API and database)
    r = sign_api(c, h, eid)
    assert r.status_code == 409 and "re-review" in r.text, r.text
    assert isinstance(Tx(clinic, prov).run((SIGN, (eid,))).finish().error, psycopg.errors.CheckViolation)
    # the provider re-reads: the new read is current, the old one stays in the history
    assert read(c, h, sid, "Cup-to-disc 0.3, no haemorrhages; second photo agrees").status_code == 200
    s = c.get(f"/imaging/{sid}", headers=h["provider"]).json()
    assert s["read_status"] == "current" and len(s["reads"]) == 2
    assert s["reads"][0]["interpretation"] == "Cup-to-disc 0.3, no haemorrhages"
    assert len(s["reads"][1]["instance_ids"]) == 2
    # the database itself refuses to overwrite a current read, also bypassing the API
    t = Tx(clinic, prov).run(("UPDATE imaging_studies SET interpretation = 'changed' WHERE study_id = %s", (sid,)))
    assert isinstance(t.finish().error, psycopg.errors.CheckViolation)
    t = Tx(clinic, prov).run(("UPDATE imaging_studies SET interpretation = 'changed', read_revision = image_revision "
                              "WHERE study_id = %s", (sid,)))                 # nor as a new review of the same set
    assert isinstance(t.finish().error, psycopg.errors.CheckViolation)
    r = sign_api(c, h, eid)
    assert r.status_code == 200, r.text
    # signed: images and reads of the visit stay as they were
    assert up(c, h, sid, png(413), "image/png", eye="OD").status_code == 409
    assert read(c, h, sid, "after signing").status_code == 409
    assert c.get(f"/imaging/{sid}", headers=h["provider"]).json()["read_status"] == "current"


def test_patient_level_read_goes_out_of_date_on_removal(env, h, ada):
    c = env["client"]
    sid = study(c, h, ada)["study_id"]
    a = up(c, h, sid, png(421), "image/png", eye="OD").json()["instances"][0]["instance_id"]
    assert read(c, h, sid, "Normal fundus").status_code == 200
    assert c.post(f"/imaging/instances/{a}/remove", headers=h["provider"], json={"reason": "wrong patient"}
                  ).status_code == 200
    s = c.get(f"/imaging/{sid}", headers=h["provider"]).json()
    assert s["read_status"] == "outdated"
    rows = owner(env, "SELECT patient_id IS NOT NULL, role FROM tasks WHERE title LIKE 'Imaging changed%%' "
                      "AND detail LIKE %s", (f"%{sid}%",))
    assert rows == [(True, "provider")]
