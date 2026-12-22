"""Imaging Center (Phase 2A): studies, files in storage, DICOM metadata, signed links, removal / replacement, locks,
roles and clinics, storage failures, the S3 backend (moto) and the 013 -> 014 upgrade. Real PostgreSQL; synthetic
files made here (no real patient data anywhere)."""
import datetime as dt
import io
import re
import shutil
import uuid

import jwt
import psycopg
import pytest

from app import auth, config, dicom, migrate, seed, storage
from tests.test_phase1 import ADMIN, env, login, pytestmark  # noqa: F401

PATIENT = ("Ada", "Synthetic", "19570314")   # seed.py's first demo patient


def png(seed=0, size=16):
    from PIL import Image
    im = Image.new("RGB", (size, size), (seed % 256, (seed * 7) % 256, 40))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def jpeg(seed=0):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (24, 24), (seed % 256, 90, 120)).save(out, "JPEG")
    return out.getvalue()


PNG = png(1)


def dcm(modality="OP", image_lat="R", series_lat=None, study=None, series=None, sop=None, name="Synthetic^Ada",
        dob="19570314", pixels=True, drop=(), accession=None, frames=1):
    """A small synthetic DICOM Part 10 file (8-bit grayscale, explicit VR little endian)."""
    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid
    sop = sop or generate_uid()
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.77.1.5.1"   # Ophthalmic Photography 8 Bit Image
    meta.MediaStorageSOPInstanceUID = sop
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = Dataset()
    ds.file_meta = meta
    ds.SOPClassUID, ds.SOPInstanceUID = meta.MediaStorageSOPClassUID, sop
    ds.StudyInstanceUID, ds.SeriesInstanceUID = study or generate_uid(), series or generate_uid()
    ds.Modality = modality
    if image_lat:
        ds.ImageLaterality = image_lat
    if series_lat:
        ds.Laterality = series_lat
    if name:
        if not name.isascii():
            ds.SpecificCharacterSet = "ISO_IR 192"   # UTF-8, for ideographic / phonetic name representations
        ds.PatientName = name
    if dob:
        ds.PatientBirthDate = dob
    ds.PatientID = "SYN-0001"
    ds.StudyDate, ds.StudyTime = "20261201", "101500"
    ds.Manufacturer, ds.ManufacturerModelName = "SynthCam", "Model 1"
    ds.SeriesNumber = 3
    if accession:
        ds.AccessionNumber = accession
    if pixels:
        ds.Rows = ds.Columns = 32
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 8, 8, 7, 0
        if frames > 1:
            ds.NumberOfFrames = frames
        ds.PixelData = bytes(range(256)) * 4 * frames
    for k in drop:
        delattr(ds, k)
    out = io.BytesIO()
    ds.save_as(out, enforce_file_format=True)
    return out.getvalue()


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    s = storage.LocalStorage(tmp_path_factory.mktemp("imaging-store"))
    storage.use(s)
    yield s
    storage.use(None)


@pytest.fixture(scope="module")
def h(env, store):
    c = env["client"]
    return {f"{r}{'' if clinic == 'demo' else '@other'}": login(c, f"{r}@{clinic}.example")
            for r in ("provider", "technician", "frontdesk", "biller", "admin") for clinic in ("demo", "other")}


@pytest.fixture(scope="module")
def ada(env, h):
    return env["client"].post("/patients/search", headers=h["provider"], json={"q": "Synthetic"}).json()[0]["patient_id"]


def study(c, h, pid, **kw):
    r = c.post(f"/patients/{pid}/imaging", headers=h["technician"], json={"kind": "fundus_photo", "eye": "OD", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def up(c, h, sid, data, ctype="application/dicom", role="technician", **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return c.post(f"/imaging/{sid}/instances" + (f"?{q}" if q else ""),
                  headers={**h[role], "Content-Type": ctype}, content=data)


def fetch(c, h, iid, part="view_url", role="provider"):
    links = c.post(f"/imaging/instances/{iid}/links", headers=h[role])
    assert links.status_code == 200, links.text
    return c.get(links.json()[part])


def owner(env, sql, args=()):
    with psycopg.connect(env["owner"]) as conn:
        cur = conn.execute(sql, args)
        return cur.fetchall() if cur.description else None


# ---------- data model ----------

def test_study_create_list_and_explicit_unknowns(env, h, ada):
    c = env["client"]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": ada}).json()["encounter_id"]
    s = study(c, h, ada, encounter_id=eid, eye="OS", kind="oct_macula", accession_number="ACC-1001")
    assert (s["patient_id"], s["encounter_id"], s["eye"], s["status"], s["read"]) == (ada, eid, "OS", "no_images", False)
    assert s["study_at"] is None and s["study_instance_uid"] is None and s["modality"] is None   # unknown, not guessed
    assert s["provenance"]["created_via"] == "visit" and s["created_by"]
    # no default eye; unknown / not applicable must be said explicitly
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"], json={"kind": "fundus_photo"}).status_code == 422
    assert study(c, h, ada, eye="unknown")["eye"] == "unknown"
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"],
                  json={"kind": "fundus_photo", "eye": "left"}).status_code == 422
    # a visit of another patient, a duplicate accession, a naive or future date: refused
    other_pid = c.post("/patients/search", headers=h["provider"], json={"q": "Placeholder"}).json()[0]["patient_id"]
    assert c.post(f"/patients/{other_pid}/imaging", headers=h["technician"],
                  json={"kind": "fundus_photo", "eye": "OD", "encounter_id": eid}).status_code == 404
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"],
                  json={"kind": "fundus_photo", "eye": "OD", "accession_number": "ACC-1001"}).status_code == 409
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"],
                  json={"kind": "fundus_photo", "eye": "OD", "study_at": "2026-01-01T10:00:00"}).status_code == 422
    future = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3)).isoformat()
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"],
                  json={"kind": "fundus_photo", "eye": "OD", "study_at": future}).status_code == 422
    listed = c.get(f"/patients/{ada}/imaging", headers=h["provider"]).json()
    assert s["study_id"] in [x["study_id"] for x in listed["studies"]]
    assert listed["storage"] == {"backend": "local", "production_ready": False}   # shown, never hidden
    enc = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
    assert [x["study_id"] for x in enc["imaging"]] == [s["study_id"]]
    # the database refuses to move a study to another patient or visit, even for its owner role
    with pytest.raises(psycopg.errors.CheckViolation):
        owner(env, "UPDATE imaging_studies SET patient_id = %s WHERE study_id = %s", (other_pid, s["study_id"]))
    with pytest.raises(psycopg.errors.ForeignKeyViolation):   # a visit must belong to the study's patient
        owner(env, "INSERT INTO imaging_studies (clinic_id, patient_id, encounter_id, kind, eye) "
                   "SELECT clinic_id, %s, encounter_id, 'oct_nerve', 'OD' FROM encounters WHERE encounter_id = %s",
              (other_pid, eid))


def test_dicom_upload_metadata_preview_and_signed_links(env, h, ada, store):
    c = env["client"]
    s = study(c, h, ada)
    r = up(c, h, s["study_id"], dcm(image_lat="R", accession="ACC-D1"))
    assert r.status_code == 201, r.text
    st = r.json()
    i = st["instances"][0]
    assert (st["status"], st["modality"], st["source_device"], st["accession_number"]) == \
        ("available", "OP", "SynthCam Model 1", "ACC-D1")
    assert st["study_local"].startswith("2026-12-01T10:15:00") and st["study_at"] is None   # device time, no zone guessed
    assert st["study_instance_uid"]
    assert (i["laterality"], i["laterality_source"], i["identity_check"], i["format"]) == ("OD", "file", "match", "dicom")
    assert i["has_preview"] and i["status"] == "stored" and "object_key" not in i
    assert st["read"] is False and st["reviewed_by"] is None        # an upload is not a read
    # nothing identifying is kept as metadata
    text = str(i["metadata"])
    assert "Synthetic" not in text and "19570314" not in text and "1957-03-14" not in text and "SYN-0001" not in text
    assert set(i["metadata"]["missing"]) >= {"AcquisitionDateTime", "BodyPartExamined"}
    # preview (PNG) and the untouched original through signed links
    view = fetch(c, h, i["instance_id"])
    assert view.status_code == 200 and view.headers["content-type"] == "image/png" and view.content[:4] == b"\x89PNG"
    assert view.headers["cache-control"] == "private, no-store"
    orig = fetch(c, h, i["instance_id"], "original_url")
    assert orig.headers["content-type"] == "application/dicom" and "attachment" in orig.headers["content-disposition"]
    assert orig.content[128:132] == b"DICM"                                   # the original, byte for byte
    reads = owner(env, "SELECT detail FROM audit_logs WHERE action = 'READ' AND table_name = 'imaging_instances' "
                       "AND record_id = %s AND detail ? 'via'", (i["instance_id"],))
    assert {r[0]["part"] for r in reads} == {"preview", "original"}
    created = owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'CREATE' AND record_id = %s", (i["instance_id"],))
    assert created[0][0] == 1
    # viewer route: the study with its patient banner
    v = c.get(f"/imaging/{s['study_id']}", headers=h["technician"]).json()
    assert v["patient"]["last_name"] == "Synthetic" and v["instances"][0]["instance_id"] == i["instance_id"]
    # same SOP Instance UID again, same series from another study, same DICOM study in another study: refused
    sop = owner(env, "SELECT sop_instance_uid, (SELECT series_instance_uid FROM imaging_series se WHERE "
                     "se.series_id = i.series_id) FROM imaging_instances i WHERE instance_id = %s", (i["instance_id"],))[0]
    assert up(c, h, s["study_id"], dcm(sop=sop[0], study=st["study_instance_uid"])).status_code == 409
    s2 = study(c, h, ada)
    assert up(c, h, s2["study_id"], dcm(study=st["study_instance_uid"])).status_code == 409
    assert up(c, h, s2["study_id"], dcm(series=sop[1])).status_code == 409
    # a different DICOM study into a study that already has its own UID
    assert up(c, h, s["study_id"], dcm()).status_code == 409


def test_laterality_is_never_guessed_or_overridden(env, h, ada):
    c = env["client"]
    od = study(c, h, ada, eye="OD")["study_id"]
    assert up(c, h, od, dcm(image_lat="L")).status_code == 409                    # OS file, OD study
    assert up(c, h, od, dcm(image_lat="R"), eye="OS").status_code == 409          # file says OD, uploader says OS
    assert up(c, h, od, dcm(image_lat="R", series_lat="L")).status_code == 422    # the file contradicts itself
    assert up(c, h, od, dcm(image_lat=None)).status_code == 409                   # unknown eye into an OD study
    r = up(c, h, od, dcm(image_lat=None), eye="OD")                               # stated by the uploader
    assert r.status_code == 201 and r.json()["instances"][0]["laterality_source"] == "uploader"
    assert up(c, h, od, PNG, "image/png").status_code == 422                      # a photo needs its eye stated
    ou = study(c, h, ada, eye="OU")["study_id"]
    a = up(c, h, ou, png(11), "image/png", eye="OS").json()["instances"][0]
    b = up(c, h, ou, dcm(image_lat="R")).json()["instances"]
    assert (a["laterality"], a["laterality_source"]) == ("OS", "uploader") and {x["laterality"] for x in b} == {"OS", "OD"}
    unk = study(c, h, ada, eye="unknown")["study_id"]
    first = up(c, h, unk, dcm(image_lat=None, series_lat=None)).json()
    x = first["instances"][0]
    assert (x["laterality"], x["laterality_source"]) == ("unknown", "none") and "Laterality" in x["metadata"]["missing"]
    y = up(c, h, unk, dcm(image_lat=None, series_lat="L", study=first["study_instance_uid"])).json()["instances"]
    assert [z["laterality"] for z in y if z["instance_id"] != x["instance_id"]] == ["OS"]


def test_identity_mismatch_needs_confirmation_and_names_nothing(env, h, ada):
    c = env["client"]
    sid = study(c, h, ada)["study_id"]
    from pydicom.uid import generate_uid
    u = generate_uid()   # every file of one study shares its Study Instance UID
    f = dcm(name="Otherperson^Zed", study=u)
    r = up(c, h, sid, f)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "identity_mismatch"
    assert "Otherperson" not in r.text and "Synthetic" not in r.text
    assert up(c, h, sid, dcm(dob="19990101", study=u)).status_code == 409
    ok = c.post(f"/imaging/{sid}/instances", content=f, headers={
        **h["technician"], "Content-Type": "application/dicom",
        "X-Identity-Confirmation": r.json()["detail"]["confirmation"],
        "X-Identity-Confirmation-Reason": "operator%20checked%20the%20patient"})   # see test_imaging_review2.py
    assert ok.status_code == 201 and ok.json()["instances"][0]["identity_check"] == "mismatch_confirmed"
    none = up(c, h, sid, dcm(name=None, dob=None, study=u)).json()["instances"]
    assert "not_in_file" in [i["identity_check"] for i in none]
    assert up(c, h, sid, dcm(name="SYNTHETIC^ada", study=u)).status_code == 201         # case is not a mismatch


def test_malformed_unsupported_and_oversized_files(env, h, ada, monkeypatch):
    c = env["client"]
    sid = study(c, h, ada)["study_id"]
    before = owner(env, "SELECT count(*) FROM imaging_instances")[0][0]
    assert up(c, h, sid, b"hello").status_code == 415                            # not DICOM at all
    assert up(c, h, sid, b"\0" * 128 + b"DICM" + b"\x02\x00garbage").status_code == 422
    assert up(c, h, sid, dcm()[:300]).status_code == 422                          # truncated
    assert up(c, h, sid, dcm(drop=("SOPInstanceUID",))).status_code == 422
    assert up(c, h, sid, dcm(drop=("Modality",))).status_code == 422
    r = up(c, h, sid, dcm(modality="CT"))
    assert r.status_code == 415 and "not supported" in r.text
    assert up(c, h, sid, dcm(modality="OPT")).status_code == 409                 # OCT file in a fundus photo study
    assert up(c, h, sid, PNG, "text/plain", eye="OD").status_code == 415
    assert up(c, h, sid, PNG, "image/jpeg", eye="OD").status_code == 415          # PNG bytes declared as JPEG
    assert up(c, h, sid, jpeg(1)[:-40], "image/jpeg", eye="OD").status_code == 422
    assert up(c, h, sid, b"", "image/png", eye="OD").status_code == 422
    monkeypatch.setattr(config, "IMAGING_MAX_BYTES", 20)
    assert up(c, h, sid, PNG, "image/png", eye="OD").status_code == 413
    monkeypatch.undo()
    assert owner(env, "SELECT count(*) FROM imaging_instances")[0][0] == before   # nothing stored for any of these
    # a DICOM object without pixels (e.g. visual field measurements) is stored; the missing preview is said
    vf = c.post(f"/patients/{ada}/imaging", headers=h["technician"], json={"kind": "visual_field", "eye": "OD"}).json()
    i = up(c, h, vf["study_id"], dcm(modality="OPV", pixels=False)).json()["instances"][0]
    assert not i["has_preview"] and "no image" in i["preview_note"]
    links = c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["provider"]).json()
    assert links["view_url"] is None and links["original_url"]
    multi = up(c, h, sid, dcm(frames=3)).json()["instances"]
    assert any("frame 2 of 3" in (x["preview_note"] or "") for x in multi)


# ---------- security ----------

def test_roles_clinics_and_links(env, h, ada):
    c = env["client"]
    s = study(c, h, ada)
    i = up(c, h, s["study_id"], png(21), "image/png", eye="OD").json()["instances"][0]
    for role in ("frontdesk", "biller"):
        assert c.get(f"/patients/{ada}/imaging", headers=h[role]).status_code == 403
        assert c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h[role]).status_code == 403
        assert up(c, h, s["study_id"], png(22), "image/png", role=role, eye="OD").status_code == 403
    assert c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["technician"],
                  json={"reason": "wrong eye"}).status_code == 403
    # another clinic: the same ids answer 404, and say nothing about the patient
    for r in (c.get(f"/patients/{ada}/imaging", headers=h["provider@other"]),
              c.get(f"/imaging/{s['study_id']}", headers=h["provider@other"]),
              c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["provider@other"]),
              up(c, h, s["study_id"], png(23), "image/png", role="technician@other", eye="OD"),
              c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider@other"],
                     json={"reason": "entered in error"})):
        assert r.status_code == 404 and "Synthetic" not in r.text, r.text
    # links: valid once issued; expired, tampered, wrong scope, other clinic, ended session -> refused
    good = c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["provider"]).json()
    assert c.get(good["view_url"]).status_code == 200
    claims = auth.decode(good["view_url"].rsplit("/", 1)[1])
    mint = lambda **kw: "/imaging/content/" + jwt.encode({**claims, **kw}, config.JWT_SECRET, algorithm="HS256")
    assert c.get(mint(exp=int(dt.datetime.now().timestamp()) - 5)).status_code == 403
    assert c.get(good["view_url"][:-3] + "abc").status_code == 403
    assert c.get(mint(scope="access")).status_code == 403
    assert c.get(mint(part="../../etc/passwd")).status_code == 403
    assert c.get("/imaging/content/" + jwt.encode({**claims}, "another-secret-" + "y" * 32, algorithm="HS256")
                 ).status_code == 403
    other_tok = auth.decode(h["provider@other"]["Authorization"].split()[1])
    cross = mint(sub=other_tok["sub"], clinic=other_tok["clinic"], sid=other_tok["sid"], role="provider")
    assert c.get(cross).status_code == 404          # their session, our image id: RLS shows nothing
    assert c.get(mint(role="frontdesk")).status_code == 403
    # the bearer token is not accepted in place of a link, and a link is not a bearer token
    assert c.get(f"/patients/{ada}/imaging", headers={"Authorization": "Bearer " + good["view_url"].rsplit("/", 1)[1]}
                 ).status_code == 401
    # end the session: its links stop working at once
    fresh = login(c, "admin@demo.example", fresh=True)
    link = c.post(f"/imaging/instances/{i['instance_id']}/links", headers=fresh).json()["view_url"]
    assert c.get(link).status_code == 200
    sid = auth.decode(fresh["Authorization"].split()[1])["sid"]
    owner(env, "UPDATE auth_sessions SET revoked_at = now(), revoke_reason = 'logout' WHERE session_id = %s", (sid,))
    assert c.get(link).status_code == 403
    c.__dict__["_ehr_tokens"].pop("admin@demo.example", None)


def test_rls_in_the_database(env, h, ada):
    c = env["client"]
    i = up(c, h, study(c, h, ada)["study_id"], png(31), "image/png", eye="OD").json()["instances"][0]
    other_clinic, other_user = owner(env, "SELECT clinic_id, user_id FROM users WHERE email = 'provider@other.example'")[0]
    host = re.search(r"@([^/]+)/", ADMIN).group(1)
    with psycopg.connect(f"postgresql://ehr_app:ehr_app_dev@{host}/ehr_test") as conn, conn.transaction():
        conn.execute("SELECT set_config('app.clinic_id', %s, true), set_config('app.user_id', %s, true)",
                     (str(other_clinic), str(other_user)))
        assert conn.execute("SELECT count(*) FROM imaging_instances WHERE instance_id = %s",
                            (i["instance_id"],)).fetchone()[0] == 0
        assert conn.execute("UPDATE imaging_instances SET status = 'deleted' WHERE instance_id = %s",
                            (i["instance_id"],)).rowcount == 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(f"postgresql://ehr_app:ehr_app_dev@{host}/ehr_test") as conn:
            conn.execute("DELETE FROM imaging_instances")
    # a stored file's identity cannot be rewritten in the database, even by the owner
    with pytest.raises(psycopg.errors.CheckViolation):
        owner(env, "UPDATE imaging_instances SET laterality = 'OS' WHERE instance_id = %s", (i["instance_id"],))
    with pytest.raises(psycopg.errors.CheckViolation):
        owner(env, "UPDATE imaging_instances SET status = 'uploading' WHERE instance_id = %s", (i["instance_id"],))


# ---------- locks, removal, replacement ----------

def test_signed_visit_images_are_locked(env, h, ada):
    c = env["client"]
    r = c.post("/encounters", headers=h["provider"], json={"patient_id": ada})
    assert r.status_code == 201, r.text
    eid = r.json()["encounter_id"]
    s = study(c, h, ada, encounter_id=eid)
    i = up(c, h, s["study_id"], png(41), "image/png", eye="OD").json()["instances"][0]
    owner(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s", (eid,))
    notes_before = owner(env, "SELECT count(*), coalesce(max(version), 0) FROM notes WHERE encounter_id = %s", (eid,))
    assert up(c, h, s["study_id"], png(42), "image/png", eye="OD").status_code == 409
    with pytest.raises(psycopg.errors.CheckViolation):      # never deleted (only withdrawn: test_imaging_reads.py)
        owner(env, "UPDATE imaging_instances SET status = 'deleted', removed_reason = 'entered in error', removed_at = now(), "
                   "removed_by = created_by WHERE instance_id = %s", (i["instance_id"],))
    assert up(c, h, s["study_id"], png(43), "image/png", eye="OD", replaces=i["instance_id"]).status_code == 409
    assert c.post(f"/patients/{ada}/imaging", headers=h["technician"],
                  json={"kind": "fundus_photo", "eye": "OD", "encounter_id": eid}).status_code == 409
    assert fetch(c, h, i["instance_id"]).status_code == 200                      # still viewable
    assert up(c, h, study(c, h, ada)["study_id"], png(42), "image/png", eye="OD").status_code == 201  # patient level
    assert owner(env, "SELECT count(*), coalesce(max(version), 0) FROM notes WHERE encounter_id = %s", (eid,)) == notes_before
    assert owner(env, "SELECT status FROM encounters WHERE encounter_id = %s", (eid,))[0][0] == "signed"


def test_remove_and_replace(env, h, ada, store):
    c = env["client"]
    sid = study(c, h, ada)["study_id"]
    old = up(c, h, sid, png(51), "image/png", eye="OD").json()["instances"][0]
    old_link = c.post(f"/imaging/instances/{old['instance_id']}/links", headers=h["provider"]).json()["view_url"]
    rep = up(c, h, sid, png(52), "image/png", eye="OD", replaces=old["instance_id"])
    assert rep.status_code == 201
    by = {x["instance_id"]: x for x in rep.json()["instances"]}
    new = next(x for x in by.values() if x["replaces_instance_id"] == old["instance_id"])
    assert by[old["instance_id"]]["status"] == "replaced" and new["status"] == "stored"
    assert c.get(old_link).status_code == 200                                     # history stays viewable
    assert up(c, h, sid, png(53), "image/png", eye="OD", replaces=old["instance_id"]).status_code == 409
    assert up(c, h, sid, png(52), "image/png", eye="OD").status_code == 409       # same file twice in one study
    assert c.post(f"/imaging/instances/{new['instance_id']}/remove", headers=h["provider"],
                  json={"reason": "x"}).status_code == 422
    key = owner(env, "SELECT object_key FROM imaging_instances WHERE instance_id = %s", (new["instance_id"],))[0][0]
    link = c.post(f"/imaging/instances/{new['instance_id']}/links", headers=h["provider"]).json()["view_url"]
    r = c.post(f"/imaging/instances/{new['instance_id']}/remove", headers=h["admin"],
               json={"reason": "uploaded to the wrong patient"})
    assert r.status_code == 200
    with pytest.raises(storage.ObjectMissing):
        store.get(key)                                                            # the file is gone from storage
    row = c.get(f"/imaging/{sid}", headers=h["provider"]).json()["instances"]
    gone = next(x for x in row if x["instance_id"] == new["instance_id"])
    assert (gone["status"], gone["removed_reason"]) == ("deleted", "uploaded to the wrong patient") and gone["removed_by"]
    assert c.get(link).status_code == 404
    assert c.post(f"/imaging/instances/{new['instance_id']}/links", headers=h["provider"]).status_code == 409
    assert c.post(f"/imaging/instances/{new['instance_id']}/remove", headers=h["admin"],
                  json={"reason": "again"}).status_code == 409
    assert up(c, h, sid, png(52), "image/png", eye="OD").status_code == 201        # may be uploaded again after removal
    assert owner(env, "SELECT count(*) FROM audit_logs WHERE action = 'DELETE' AND record_id = %s",
                 (new["instance_id"],))[0][0] == 1


# ---------- storage ----------

class Broken:
    name, production_ready = "s3", True

    def __init__(self, inner, fail=("put",)):
        self.inner, self.fail = inner, fail

    def _go(self, op, *a):
        if op in self.fail:
            raise storage.StorageError("object store write failed (ConnectTimeout)")
        return getattr(self.inner, op)(*a)

    def put(self, *a):
        return self._go("put", *a)

    def get(self, *a):
        return self._go("get", *a)

    def delete(self, *a):
        return self._go("delete", *a)


def test_storage_failures_are_visible_never_successful(env, h, ada, store):
    c = env["client"]
    sid = study(c, h, ada)["study_id"]
    storage.use(Broken(store))
    try:
        r = up(c, h, sid, png(61), "image/png", eye="OD")
        assert r.status_code == 503 and "nothing was stored" in r.text
    finally:
        storage.use(store)
    st = c.get(f"/imaging/{sid}", headers=h["provider"]).json()
    assert st["status"] == "failed" and st["instances"][0]["status"] == "failed" and st["instances"][0]["failure"]
    assert c.post(f"/imaging/instances/{st['instances'][0]['instance_id']}/links", headers=h["provider"]).status_code == 409
    ok = up(c, h, sid, png(61), "image/png", eye="OD")                        # a failed file may be retried
    assert ok.status_code == 201 and ok.json()["status"] == "available"
    i = next(x for x in ok.json()["instances"] if x["status"] == "stored")
    link = c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["provider"]).json()["view_url"]
    storage.use(Broken(store, fail=("get",)))
    try:
        assert c.get(link).status_code == 503
    finally:
        storage.use(store)
    key = owner(env, "SELECT object_key FROM imaging_instances WHERE instance_id = %s", (i["instance_id"],))[0][0]
    store.delete(key)                                                         # the object vanished behind our back
    r = c.get(link)
    assert r.status_code == 404 and "missing from storage" in r.text
    # an upload interrupted between "recorded" and "stored" becomes visible as failed, and its object is cleaned up
    iid = uuid.uuid4()
    clinic, user = owner(env, "SELECT clinic_id, user_id FROM users WHERE email = 'technician@demo.example'")[0]
    k = storage.key_for(clinic, iid, "original")
    store.put(k, b"partial", "image/png")
    owner(env, "INSERT INTO imaging_instances (instance_id, clinic_id, study_id, format, content_type, size_bytes, "
               "sha256, laterality, laterality_source, identity_check, object_key, created_by, created_at) VALUES "
               "(%s, %s, %s, 'png', 'image/png', 7, %s, 'OD', 'uploader', 'not_applicable', %s, %s, now() - interval '1 hour')",
          (iid, clinic, sid, "0" * 64, k, user))
    st = c.get(f"/patients/{ada}/imaging", headers=h["technician"]).json()
    gone = [x for s in st["studies"] for x in s["instances"] if x["instance_id"] == str(iid)][0]
    assert (gone["status"], gone["failure"]) == ("failed", "upload interrupted")
    with pytest.raises(storage.ObjectMissing):
        store.get(k)


def test_local_store_refuses_paths_outside_it(tmp_path):
    s = storage.LocalStorage(tmp_path)
    for bad in ("../x", "/etc/passwd", "a/b/original", f"{uuid.uuid4()}/../../original", f"{uuid.uuid4()}/{uuid.uuid4()}/x"):
        with pytest.raises(storage.StorageError):
            s.put(bad, b"x", "image/png")
        with pytest.raises(storage.StorageError):
            s.get(bad)
    with pytest.raises(ValueError):
        storage.key_for("../..", uuid.uuid4(), "original")


def test_s3_backend_with_moto(env, h, ada):
    """The S3 backend against moto's in-process S3: put / get / delete, missing objects, encryption headers, and the
    whole upload -> link -> content -> remove path through the API."""
    moto = pytest.importorskip("moto")
    import boto3
    with moto.mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="aetheris-imaging-test")
        s3 = storage.S3Storage("aetheris-imaging-test", prefix="ehr", sse="AES256", client=client)
        k = storage.key_for(uuid.uuid4(), uuid.uuid4(), "original")
        s3.put(k, b"abc", "image/png")
        head = client.head_object(Bucket="aetheris-imaging-test", Key="ehr/" + k)
        assert head["ServerSideEncryption"] == "AES256" and s3.get(k) == b"abc"
        s3.delete(k)
        with pytest.raises(storage.ObjectMissing):
            s3.get(k)
        with pytest.raises(storage.StorageError):
            s3.put("../escape", b"x", "image/png")
        assert storage.S3Storage("b", sse="none", client=client).production_ready is False
        with pytest.raises(storage.StorageError):
            storage.S3Storage("", client=client)
        old = storage._store
        storage.use(s3)
        try:
            c = env["client"]
            sid = study(c, h, ada)["study_id"]
            i = up(c, h, sid, dcm(image_lat="R")).json()["instances"][0]
            assert fetch(c, h, i["instance_id"]).content[:4] == b"\x89PNG"
            keys = owner(env, "SELECT object_key, preview_key FROM imaging_instances WHERE instance_id = %s",
                         (i["instance_id"],))[0]
            objs = {o["Key"] for o in client.list_objects_v2(Bucket="aetheris-imaging-test")["Contents"]}
            assert objs == {"ehr/" + keys[0], "ehr/" + keys[1]}                  # original + preview, private keys
            assert c.post(f"/imaging/instances/{i['instance_id']}/remove", headers=h["provider"],
                          json={"reason": "test removal"}).status_code == 200
            assert client.list_objects_v2(Bucket="aetheris-imaging-test").get("KeyCount") == 0
            # an unreachable store: 503, never a silent local copy
            client.delete_bucket(Bucket="aetheris-imaging-test")
            r = up(c, h, study(c, h, ada)["study_id"], png(71), "image/png", eye="OD")
            assert r.status_code == 503
        finally:
            storage.use(old)


def test_production_refuses_the_development_store(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.setenv("IMAGING_STORAGE", "local")
    storage.use(None)
    try:
        assert any("IMAGING_STORAGE=s3" in p for p in config.problems())
        monkeypatch.setenv("IMAGING_STORAGE", "ftp")
        storage.use(None)
        assert any("imaging storage" in p for p in config.problems())
    finally:
        storage.use(None)


# ---------- DICOM unit checks (no database) ----------

def test_dicom_parser_units():
    out = dicom.inspect(dcm(image_lat="L", name="Synthetic^Ada"), "application/dicom")
    assert out["laterality"] == "OS" and out["metadata"]["Modality"] == "OP" and out["preview"][:4] == b"\x89PNG"
    assert dicom.identity(out["identity"], "Ada", "Synthetic", dt.date(1957, 3, 14))[0] == "match"
    assert dicom.identity(out["identity"], "Ada", "Synthetic", dt.date(1957, 3, 15))[0] == "mismatch"
    assert dicom.identity({}, "Ada", "Synthetic", dt.date(1957, 3, 14))[0] == "not_in_file"
    assert dicom._when("20261301") is None and dicom._when("20261201", "2561") == "2026-12-01"
    assert dicom.inspect(dcm(image_lat="B"), "application/dicom")["laterality"] == "OU"
    assert dicom.inspect(dcm(image_lat="U"), "application/dicom")["laterality"] == "unknown"
    with pytest.raises(dicom.Refused):
        dicom.inspect(dcm(image_lat="X"), "application/dicom")
    for bad in (dcm(drop=("StudyInstanceUID",)), dcm(drop=("SeriesInstanceUID",))):
        with pytest.raises(dicom.Refused):
            dicom.inspect(bad, "application/dicom")


# ---------- migration ----------

def test_upgrade_from_013_backfills_patients_and_keeps_locks(env):
    from tests.test_migrations import fresh_db, schema
    url = fresh_db("ehr_imaging_upgrade")
    import pathlib
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        for f in sorted(migrate.DIR.glob("*.sql")):
            if f.name < "014":
                shutil.copy(f, pathlib.Path(d) / f.name)
        real = migrate.DIR
        migrate.DIR = pathlib.Path(d)
        try:
            migrate.migrate(url)
        finally:
            migrate.DIR = real
    seed.seed(url)
    with psycopg.connect(url) as conn:
        pid, clinic, prov = conn.execute("SELECT p.patient_id, p.clinic_id, u.user_id FROM patients p JOIN users u "
                                         "USING (clinic_id) WHERE u.role = 'provider' LIMIT 1").fetchone()
        eid = conn.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id) VALUES (%s, %s, %s) "
                           "RETURNING encounter_id", (clinic, pid, prov)).fetchone()[0]
        sid = conn.execute("INSERT INTO imaging_studies (clinic_id, encounter_id, kind, eye, interpretation) VALUES "
                           "(%s, %s, 'oct_macula', 'OS', 'CME OS') RETURNING study_id", (clinic, eid)).fetchone()[0]
        # a read written before 014 with surrounding whitespace: history, kept exactly as written by the upgrade
        legacy = conn.execute("INSERT INTO imaging_studies (clinic_id, encounter_id, kind, eye, interpretation) VALUES "
                              "(%s, %s, 'fundus_photo', 'OD', '  Legacy read\n') RETURNING study_id",
                              (clinic, eid)).fetchone()[0]
        conn.execute("UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s", (eid,))
    migrate.migrate(url)
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT s.interpretation, r.interpretation FROM imaging_studies s JOIN imaging_reads r "
                            "USING (study_id) WHERE study_id = %s", (legacy,)).fetchone() == ("  Legacy read\n",) * 2
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT patient_id, eye, interpretation, provenance FROM imaging_studies WHERE study_id = %s",
                           (sid,)).fetchone()
        assert row[:3] == (pid, "OS", "CME OS") and row[3]["created_via"] == "order"
        with pytest.raises(psycopg.errors.CheckViolation):   # still locked by the signed visit
            conn.execute("UPDATE imaging_studies SET description = 'x' WHERE study_id = %s", (sid,))
    assert schema(url) == schema(env["owner"])
