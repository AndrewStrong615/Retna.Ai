"""Imaging Center (Phase 2A): studies per patient (and optionally per visit), image files in object storage, DICOM
metadata, short-lived signed image links, removal and replacement. Routes:

  GET  /patients/{patient_id}/imaging      the patient's studies, newest first, with their images      view roles
  POST /patients/{patient_id}/imaging      new study (optionally for one of this patient's visits)     provider, technician
  GET  /imaging/{study_id}                 one study + the patient banner (viewer)                      view roles
  POST /imaging/{study_id}/instances       upload one file (raw body: DICOM, JPEG or PNG)               provider, technician
  POST /tasks/{task_id}/report             what came back for a referral or an order (raw body: PDF, JPEG or PNG), a page or file at a time  frontdesk, technician, admin
  POST /imaging/instances/{id}/links       signed links to view / download one image (IMAGING_LINK_SECONDS)  view roles
  GET  /imaging/content/{token}            the bytes, for a valid link of a still-open session          (the link)
  POST /imaging/instances/{id}/remove      entered in error: row kept, file deletion queued + tried      provider, admin
                                           on a signed visit: withdrawn (hidden, file kept, note untouched)  provider
  POST /imaging/{study_id}/resolve-no-images   every image of a read study removed: close without a read  provider
  (PUT /imaging/{study_id}, the read, is in main.py: both go through review() below)
  GET  /imaging/storage/cleanup            files not yet confirmed deleted from storage                 admin
  POST /imaging/storage/cleanup/retry      retry those deletions now                                    admin

Safety rules (also enforced by the database, migration 014): the patient always comes from the study row, never from
the client; a file's eye is the file's own laterality when it has one, never overridden; an image must fit its study's
eye; identifiers are unique per clinic, so a DICOM study can never be filed under two patients (once its
last image is removed or withdrawn, the same file may be filed where it belongs, migration 030); a file whose patient
name or birth date disagrees with the chart (or only nearly matches) is refused unless the uploader confirms THAT file
with a reason (a server-signed confirmation bound to file, patient, study, user and finding); nothing is added to or
deleted from a signed visit's study (an image filed in error is withdrawn: hidden from everyone, file kept), and a visit
cannot be signed while one of its images is still uploading. An image has at most one replacement. An upload is
not a read: studies stay "not read" until a provider records one, and a read goes out of date (re-review needed, signing refused) when the study's images change after it. A review is saved only
against the image revision the viewer showed (stale -> 409 naming the changes).
"""
import datetime as dt
import uuid
from typing import Literal
from urllib.parse import unquote
from uuid import UUID

import jwt
import psycopg
from fastapi import Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, config, db, dicom, imaging_cleanup, scan_orders, storage
from .textcheck import required_text, trim
from .main import app as router, conn_for   # routes are registered on the app itself (one route table)

VIEW = ("provider", "technician", "admin")
UPLOAD = ("provider", "technician")
REMOVE = ("provider", "admin")
EYES = Literal["OD", "OS", "OU", "unknown", "NA"]
KINDS = Literal["oct_macula", "oct_nerve", "fundus_photo", "visual_field", "outside_report"]
FITS = {"OD": {"OD"}, "OS": {"OS"}, "OU": {"OD", "OS", "OU"}}   # study eye -> image eyes allowed; unknown/NA: any
LINK_INVALID = "image link is invalid or has expired"
INTERNAL = ("object_key", "preview_key")


def _status(instances):
    """A study's status, computed from its files (never stored, so it cannot drift)."""
    live = [i["status"] for i in instances]
    if "stored" in live:
        return "available"
    if "uploading" in live:
        return "processing"
    if "failed" in live:
        return "failed"
    if "deleted" in live or "withdrawn" in live:
        return "removed"
    return "no_images"


def _public(i):
    out = {k: v for k, v in i.items() if k not in INTERNAL and k != "cleanup_jobs"}
    out["file_deletion"] = _deletion(i.get("cleanup_jobs"))
    out["has_preview"] = i["preview_key"] is not None or i["format"] in ("jpeg", "png")
    return out


def sweep(conn):
    """Uploads that never finished (process died between 'uploading' and 'stored') become 'failed' after
    config.IMAGING_STALE_MINUTES, so they are visible; the database queues their objects (if any were written) for
    deletion (imaging_object_cleanup). Returns how many were marked."""
    return len(conn.execute("UPDATE imaging_instances SET status = 'failed', failure = 'upload interrupted', "
                            "updated_at = now() WHERE status = 'uploading' AND created_at < now() - "
                            "make_interval(mins => %s) RETURNING instance_id", (config.IMAGING_STALE_MINUTES,)).fetchall())


def _cleanup_now(clinic_id, user_id, ids=None):
    """Try queued storage deletions right away (after the change committed). Never raises: whatever fails stays
    queued for the worker, and the caller reports what really happened."""
    try:
        return imaging_cleanup.run_clinic(clinic_id, user_id, ids=ids)
    except Exception as exc:
        auth.log.error("imaging: cleanup attempt failed, left queued (%s)", type(exc).__name__)
        return {}


def _deletion(jobs):
    """An image's file deletion as shown: None (nothing to delete), 'done' (the store confirmed every object),
    'pending' (queued or being retried)."""
    if not jobs:
        return None
    return "done" if all(j == "done" for j in jobs) else "pending"


def studies(conn, where, params):
    rows = conn.execute(
        "SELECT s.*, e.date_of_service, e.status AS encounter_status, "
        "coalesce(s.reviewed_at > e.signed_at, false) AS read_after_signing, u.full_name AS ordering_provider, "
        "c.full_name AS created_by_name, r.full_name AS reviewed_by_name FROM imaging_studies s "
        "LEFT JOIN encounters e ON e.encounter_id = s.encounter_id "
        "LEFT JOIN users u ON u.user_id = s.ordering_provider_id LEFT JOIN users c ON c.user_id = s.created_by "
        "LEFT JOIN users r ON r.user_id = s.reviewed_by "
        f"WHERE {where} ORDER BY coalesce(s.study_at, s.study_local AT TIME ZONE 'UTC', s.created_at) DESC, "
        "s.created_at DESC", params).fetchall()   # device times have no zone: their order vs zoned ones is approximate
    audit.read(conn, "imaging_studies", rows, "study_id")
    inst = conn.execute(
        "SELECT i.*, se.series_instance_uid, se.series_number, se.description AS series_description, "
        "u.full_name AS created_by_name, (SELECT array_agg(c.status) FROM imaging_object_cleanup c "
        "WHERE c.instance_id = i.instance_id) AS cleanup_jobs FROM imaging_instances i "
        "LEFT JOIN imaging_series se USING (series_id) "
        "LEFT JOIN users u ON u.user_id = i.created_by WHERE i.study_id = ANY(%s) ORDER BY i.created_at",
        ([r["study_id"] for r in rows],)).fetchall()
    audit.read(conn, "imaging_instances", inst, "instance_id")
    by = {}
    for i in inst:
        by.setdefault(i["study_id"], []).append(_public(i))
    reads = {}
    for r in conn.execute("SELECT r.*, u.full_name AS reviewed_by_name FROM imaging_reads r LEFT JOIN users u "
                          "ON u.user_id = r.reviewed_by WHERE r.study_id = ANY(%s) ORDER BY r.image_revision, r.read_id",
                          ([r["study_id"] for r in rows],)).fetchall():
        reads.setdefault(r["study_id"], []).append(r)
    audit.read(conn, "imaging_reads", [r for v in reads.values() for r in v], "read_id")
    return [{**s, "instances": by.get(s["study_id"], []), "status": _status(by.get(s["study_id"], [])),
             "read": read_status(s) == "current",   # a CURRENT read
             "read_status": read_status(s), "reads": reads.get(s["study_id"], [])} for s in rows]


def read_status(s):
    """'none' (never reviewed), 'current' (a read covers the images stored now), 'outdated' (the images changed after
    the last review: re-review needed; it stays in the history but is not current), 'resolved_no_images' (no image
    is left and a provider closed the study without a read, with a reason)."""
    if s["read_revision"] is None:
        return "none"
    if s["read_outdated_at"] is not None:
        return "outdated"
    return "current" if s["interpretation"] is not None else "resolved_no_images"


def review(conn, user, study_id, revision, interpretation=None, reason=None):
    """Record one review event (a read, or a 'no images' resolution) against image revision `revision`. The study row
    is locked first; an image change locks the same row, so the revision checked here is the one saved."""
    s = conn.execute("SELECT s.*, e.status AS encounter_status FROM imaging_studies s LEFT JOIN encounters e "
                     "ON e.encounter_id = s.encounter_id WHERE s.study_id = %s FOR UPDATE OF s", (study_id,)).fetchone()
    if not s:
        raise HTTPException(404, "study not found")
    # after signing only the first read of stored images may still be added (migration 025), or a new review once an image was
    # withdrawn (029); neither changes anything that was signed
    if s["encounter_status"] in ("signed", "billed") and read_status(s) != "outdated" and (
            read_status(s) != "none" or interpretation is None or not s["image_revision"]):
        raise HTTPException(409, "visit signed and this study already reviewed or without images: its review cannot change (reload "
                                 "to see it; add an amendment to the note)")
    if s["encounter_status"] == "cancelled":
        raise HTTPException(409, "visit was cancelled: its imaging review cannot change")
    if revision != s["image_revision"]:
        changes = conn.execute("SELECT revision, instance_id, change, changed_at FROM imaging_revisions WHERE "
                               "study_id = %s AND revision > %s ORDER BY revision", (study_id, revision)).fetchall()
        words = ", ".join(f"an image {c['change']}" for c in changes) or "the images changed"
        raise HTTPException(409, {
            "code": "images_changed", "reviewed_revision": revision, "current_revision": s["image_revision"],
            "changes": jsonable_encoder(changes),
            "message": f"The images changed after you opened this study ({words}). Your review was not saved. Review the "
                       "images as they are now, then save again; your text is kept."})
    if read_status(s) in ("current", "resolved_no_images"):
        raise HTTPException(409, {"code": "already_read", "message": "This image set was already reviewed by "
                                  "another save; nothing was saved. Reload to see the current review."})
    live = {r["status"] for r in conn.execute("SELECT status FROM imaging_instances WHERE study_id = %s",
                                              (study_id,)).fetchall()}
    if interpretation is not None and "stored" not in live and revision > 0:   # revision 0: read at the device
        raise HTTPException(409, {"code": "no_images", "message": "No image of this study is left to read. If the "
                                  "study has no valid images, close it without a read, giving the reason."})
    if reason is not None and live & {"stored", "uploading"}:
        raise HTTPException(409, {"code": "images_remain", "message": "This study still has images: read them "
                                  "instead of closing it."})
    if reason is not None and read_status(s) != "outdated":
        raise HTTPException(409, {"code": "nothing_to_resolve", "message": "Only a study whose earlier review went "
                                  "out of date can be closed without a read."})
    conn.execute("UPDATE imaging_studies SET interpretation = %s, no_images_reason = %s, reviewed_by = %s, "
                 "reviewed_at = now(), read_revision = image_revision WHERE study_id = %s AND image_revision = %s",
                 (interpretation, reason, user["sub"], study_id, revision))
    return studies(conn, "s.study_id = %s", (study_id,))[0]


class ResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(5, 500)   # trimmed, then at least 5 characters (textcheck.py)
    image_revision: int = Field(ge=0)


@router.post("/imaging/{study_id}/resolve-no-images")
def resolve_no_images(study_id: UUID, body: ResolveIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    """A study whose earlier read went out of date because every image was removed: the provider closes it without a
    read, giving the reason (recorded as its own review event; the earlier read and the removal reasons stay). No
    interpretation is made up, and signing stays blocked until this is done."""
    return review(conn, user, study_id, body.image_revision, reason=body.reason)


def _patient(conn, patient_id):
    p = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = %s",
                     (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")   # also what another clinic's id gives
    return audit.read(conn, "patients", [p], "patient_id")[0]


@router.get("/patients/{patient_id}/imaging")
def patient_imaging(patient_id: UUID, user=Depends(auth.require_role(*VIEW)), conn=conn_for):
    p = _patient(conn, patient_id)
    if sweep(conn):   # objects of interrupted uploads: deletion tried once this request has committed
        conn._after = lambda: _cleanup_now(user["clinic"], user["sub"])
    return {"patient": p, "studies": studies(conn, "s.patient_id = %s", (patient_id,)),
            "storage": storage.describe()}


class StudyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: KINDS
    eye: EYES                                   # required: there is no default eye
    encounter_id: UUID | None = None
    study_at: dt.datetime | None = None         # unknown if not given; never guessed
    accession_number: str | None = Field(None, min_length=1, max_length=64, pattern=r"^[\x21-\x7e]+$")
    ordering_provider_id: UUID | None = None
    performing_organization: str | None = Field(None, min_length=1, max_length=200)
    source_device: str | None = Field(None, min_length=1, max_length=200)
    body_part: str | None = Field(None, min_length=1, max_length=64)
    description: str | None = Field(None, min_length=1, max_length=500)


@router.post("/patients/{patient_id}/imaging", status_code=201)
def create_study(patient_id: UUID, body: StudyIn, user=Depends(auth.require_role(*UPLOAD)), conn=conn_for):
    _patient(conn, patient_id)
    if body.study_at and body.study_at.tzinfo is None:
        raise HTTPException(422, "study date/time needs a time zone")
    if body.study_at and body.study_at > dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1):
        raise HTTPException(422, "study date/time is in the future")
    if body.encounter_id and body.kind == "outside_report":   # signing would close it unread: it belongs on the unread list
        raise HTTPException(422, "an outside report is filed under the patient, not under a visit")
    if body.encounter_id:
        e = conn.execute("SELECT status FROM encounters WHERE encounter_id = %s AND patient_id = %s",
                         (body.encounter_id, patient_id)).fetchone()
        if not e:
            raise HTTPException(404, "visit not found for this patient")
        if e["status"] in ("signed", "billed"):
            raise HTTPException(409, "visit is signed: file the study under the patient instead")
        if e["status"] == "cancelled":
            raise HTTPException(409, "visit was cancelled: file the study under the patient instead")
    if body.ordering_provider_id and not conn.execute(
            "SELECT 1 FROM users WHERE user_id = %s AND role = 'provider'", (body.ordering_provider_id,)).fetchone():
        raise HTTPException(422, "ordering provider not found")
    if body.accession_number and conn.execute("SELECT 1 FROM imaging_studies WHERE accession_number = %s AND NOT released",
                                              (body.accession_number,)).fetchone():
        raise HTTPException(409, "accession number already used by another study")
    from psycopg.types.json import Jsonb
    s = conn.execute(
        "INSERT INTO imaging_studies (clinic_id, patient_id, encounter_id, kind, eye, study_at, accession_number, "
        "ordering_provider_id, performing_organization, source_device, body_part, description, provenance, created_by) "
        "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING study_id",
        (patient_id, body.encounter_id, body.kind, body.eye, body.study_at, body.accession_number,
         body.ordering_provider_id, body.performing_organization, body.source_device, body.body_part, body.description,
         Jsonb({"created_via": "visit" if body.encounter_id else "chart", "entered_by_role": user["role"]}),
         user["sub"])).fetchone()
    return studies(conn, "s.study_id = %s", (s["study_id"],))[0]


@router.get("/imaging/unread", dependencies=[Depends(auth.require_role("provider"))])
def unread(conn=conn_for):
    """Images no open visit will bring up: studies filed under the patient (taken after the visit was signed, or sent from
    outside) or of a visit that was signed without reading them, that have an image and no read, or whose read went out of
    date. What came back for an urgent task first, then oldest first; a study leaves only when a provider reviews it.
    Images of an open visit are reviewed in that visit."""
    rows = conn.execute(
        "SELECT s.study_id, s.patient_id, s.kind, s.eye, s.created_at, s.read_outdated_at, s.description, p.first_name, p.last_name, "
        "t.resolution AS note, coalesce(t.urgent, false) AS urgent, e.date_of_service AS signed_visit, s.encounter_id "
        "FROM imaging_studies s JOIN patients p USING (patient_id, clinic_id) "
        "LEFT JOIN tasks t ON t.report_study_id = s.study_id LEFT JOIN encounters e ON e.encounter_id = s.encounter_id "
        "WHERE (s.encounter_id IS NULL OR e.status IN ('signed', 'billed')) AND "
        "(s.read_outdated_at IS NOT NULL OR (s.read_revision IS NULL AND EXISTS (SELECT 1 FROM imaging_instances i "
        "WHERE i.study_id = s.study_id AND i.status = 'stored'))) ORDER BY urgent DESC, s.created_at").fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "imaging_studies", rows, "study_id")


@router.get("/imaging/{study_id}", dependencies=[Depends(auth.require_role(*VIEW))])
def get_study(study_id: UUID, conn=conn_for):
    found = studies(conn, "s.study_id = %s", (study_id,))
    if not found:
        raise HTTPException(404, "study not found")
    return {**found[0], "patient": _patient(conn, found[0]["patient_id"]), "storage": storage.describe()}


# ---------- upload ----------

def _db(step):
    return auth.db_required("imaging " + step)


IDENTITY_CONFIRM_SECONDS = 900


def _confirmation_token(user, s, sha256, findings):
    """What a person is asked to confirm, signed by the server: THIS file (checksum), patient, study, user (and their
    session) and THESE findings. Sent back with the upload as X-Identity-Confirmation; anything that differs (another
    file, study, user, or a different finding) is refused."""
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=IDENTITY_CONFIRM_SECONDS)
    return jwt.encode({"scope": "identity_confirm", "sub": user["sub"], "sid": user["sid"], "clinic": user["clinic"],
                       "patient": str(s["patient_id"]), "study": str(s["study_id"]), "sha256": sha256,
                       "findings": findings, "exp": exp}, auth._secret(), algorithm="HS256")


def _confirmation_ok(token, user, s, sha256, findings):
    try:
        c = auth.decode(token)
    except jwt.PyJWTError:
        return False
    return (c.get("scope") == "identity_confirm" and c.get("sub") == user["sub"] and c.get("sid") == user["sid"]
            and c.get("clinic") == user["clinic"] and c.get("patient") == str(s["patient_id"])
            and c.get("study") == str(s["study_id"]) and c.get("sha256") == sha256 and c.get("findings") == findings)


class ReplacedMeanwhile(Exception):
    pass


REPLACED_MEANWHILE = ("the original image was removed or replaced by someone else while this replacement was "
                      "uploading, so this file was not stored (nothing changed); look at the study again")


def _upload(user, study_id, ctype, data, eye, confirmation, replaces):
    """Validate, record as 'uploading' (committed), write to storage, then mark 'stored' (or 'failed')."""
    from psycopg.types.json import Jsonb
    try:
        info = dicom.inspect(data, ctype)
    except dicom.Refused as exc:
        raise HTTPException(exc.status, str(exc)) from None
    try:
        store = storage.backend()
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable: {exc}") from None
    meta = info["metadata"]
    iid = uuid.uuid4()
    with _db("record"), db.scoped(user["clinic"], user["sub"]) as conn:
        stale = sweep(conn)
        # the visit before the study, the order a cancellation takes them in: otherwise the two could deadlock
        conn.execute("SELECT 1 FROM encounters WHERE encounter_id = (SELECT encounter_id FROM imaging_studies WHERE study_id = %s) "
                     "FOR SHARE", (study_id,))
        s = conn.execute(
            "SELECT s.*, p.first_name, p.last_name, p.dob, e.status AS encounter_status FROM imaging_studies s "
            "JOIN patients p USING (patient_id, clinic_id) LEFT JOIN encounters e ON e.encounter_id = s.encounter_id "
            "WHERE s.study_id = %s FOR UPDATE OF s", (study_id,)).fetchone()   # before any insert: the image triggers need this lock,
        # and two uploads to one study that each inserted first would wait for each other
        if not s:
            raise HTTPException(404, "study not found")
        if s["encounter_status"] == "cancelled":
            raise HTTPException(409, "this study's visit was cancelled: file a new study under the patient")
        if s["encounter_status"] in ("signed", "billed"):
            raise HTTPException(409, "this study belongs to a signed visit: images cannot be added to it "
                                     "(file a new study under the patient)")
        if info["format"] != "dicom" and s["released"] and s["study_instance_uid"]:
            raise HTTPException(409, "the scan of this study was removed, so nothing else is added to it: file a new study")
        # The eye. A file that states its laterality decides it; the uploader may only fill in a file that does not.
        file_eye = info["laterality"]
        report = s["kind"] == "outside_report"
        if info["format"] == "pdf" and not report:
            raise HTTPException(409, "a PDF can only be filed as an outside report")
        if report and eye is None:
            eye = s["eye"]   # a letter is not a picture of an eye: it goes with the study's
        if info["format"] != "dicom":
            if eye is None:
                raise HTTPException(422, "state which eye this photo shows (OD, OS, OU, unknown or NA)")
            lat, source = eye, "uploader"
        elif file_eye in ("OD", "OS", "OU"):
            if eye is not None and eye != file_eye:
                raise HTTPException(409, f"the file says {file_eye}, the upload said {eye}: nothing was stored")
            lat, source = file_eye, "file"
        else:
            lat, source = (eye, "uploader") if eye else ("unknown", "none")
        if s["eye"] in FITS and lat not in FITS[s["eye"]]:
            raise HTTPException(409, f"this image is {lat} but the study is {s['eye']}: nothing was stored")
        ident, ident_detail = "not_applicable", None
        if info["format"] == "dicom":
            mod = meta["Modality"]
            if mod not in dicom.KIND_MODALITIES[s["kind"]]:
                raise HTTPException(409, f"a {mod} file does not belong in a {s['kind'].replace('_', ' ')} study")
            ident, ident_detail = dicom.identity(info["identity"], s["first_name"], s["last_name"], s["dob"])
            if ident == "mismatch":
                findings = {k: ident_detail[k] for k in ("conflict", "uncertain", "missing")}
                token, reason = confirmation
                if not token or not _confirmation_ok(token, user, s, info["sha256"], findings):
                    words = [dicom.FIELD_WORDS[f] for f in ident_detail["conflict"] + ident_detail["uncertain"]]
                    raise HTTPException(409, {
                        "code": "identity_mismatch", "conflicts": ident_detail["conflict"],
                        "uncertain": ident_detail["uncertain"], "missing": ident_detail["missing"],
                        "confirmation": _confirmation_token(user, s, info["sha256"], findings),
                        "message": ("The confirmation given does not apply to this file, study or finding. " if token
                                    else "") +
                                   f"The {' and '.join(words)} in this file do{'es' if len(words) == 1 else ''} not "
                                   "exactly match this chart. Nothing was stored. Check that the file is this "
                                   "patient's; store it only if you are sure, giving the reason (it will be marked as "
                                   "stored despite a mismatch)."})
                ident = "mismatch_confirmed"
                ident_detail["confirmation"] = {"by": user["sub"], "at": dt.datetime.now(dt.timezone.utc).isoformat(),
                                                "reason": reason}
            uid = meta["StudyInstanceUID"]
            if s["study_instance_uid"] and s["study_instance_uid"] != uid:
                raise HTTPException(409, "this file belongs to a different DICOM study than this one")
            # a study whose images, or whose scan's images, were all removed or withdrawn no longer holds its identifiers (released, migration 030)
            if conn.execute("SELECT 1 FROM imaging_studies WHERE study_instance_uid = %s AND study_id <> %s AND NOT released",
                            (uid, study_id)).fetchone():
                raise HTTPException(409, "this file's DICOM study is already filed as another study (if that was a mistake, its "
                                         "images have to be removed there first)")
            if not s["study_instance_uid"]:
                acc = meta.get("AccessionNumber")
                if acc and (s["accession_number"] or conn.execute(
                        "SELECT 1 FROM imaging_studies WHERE accession_number = %s AND NOT released", (acc,)).fetchone()):
                    acc = None   # keep the study's own (or the other study's) accession: never overwritten
                when = meta.get("StudyDateTime")
                try:
                    conn.execute(   # fill blanks only (the database refuses to change a known identifier)
                        "UPDATE imaging_studies SET study_instance_uid = %s, accession_number = coalesce(accession_number, %s), "
                        "study_local = coalesce(study_local, %s::timestamp), modality = coalesce(modality, %s), "
                        "body_part = coalesce(body_part, %s), source_device = coalesce(source_device, %s), "
                        "updated_at = now(), updated_by = %s WHERE study_id = %s",
                        (uid, acc, when, mod, meta.get("BodyPartExamined"), meta.get("Device"), user["sub"], study_id))
                except psycopg.errors.UniqueViolation:   # filed elsewhere at the same moment
                    raise HTTPException(409, "this file's DICOM study was just filed as another study") from None
            ser = conn.execute("SELECT series_id, study_id FROM imaging_series WHERE series_instance_uid = %s AND "
                               "(study_id = %s OR NOT released) ORDER BY released", (meta["SeriesInstanceUID"], study_id)).fetchone()
            if ser and ser["study_id"] != study_id:
                raise HTTPException(409, "this file's DICOM series is already filed in another study")
            if not ser:
                ser = conn.execute(
                    "INSERT INTO imaging_series (clinic_id, study_id, series_instance_uid, modality, laterality, "
                    "series_number, description) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s) RETURNING series_id",
                    (study_id, meta["SeriesInstanceUID"], mod, dicom.LATERALITY.get(meta.get("Laterality") or "U"),
                     meta.get("SeriesNumber"), meta.get("SeriesDescription"))).fetchone()
            if conn.execute("SELECT 1 FROM imaging_instances WHERE sop_instance_uid = %s AND status IN "
                            "('uploading', 'stored')", (meta["SOPInstanceUID"],)).fetchone():
                raise HTTPException(409, "this DICOM image (SOP Instance UID) is already stored")
        if conn.execute("SELECT 1 FROM imaging_instances WHERE study_id = %s AND sha256 = %s AND status IN "
                        "('uploading', 'stored')", (study_id, info["sha256"])).fetchone():
            raise HTTPException(409, "this exact file is already in this study")
        if replaces and not conn.execute("SELECT 1 FROM imaging_instances WHERE instance_id = %s AND study_id = %s "
                                         "AND status = 'stored'", (replaces, study_id)).fetchone():
            raise HTTPException(409, "only a stored image of this same study can be replaced")
        key = storage.key_for(user["clinic"], iid, "original")
        pkey = storage.key_for(user["clinic"], iid, "preview") if info["preview"] else None
        try:
            conn.execute(
                "INSERT INTO imaging_instances (instance_id, clinic_id, study_id, series_id, sop_instance_uid, "
                "sop_class_uid, format, content_type, size_bytes, sha256, laterality, laterality_source, acquired_local, "
                "identity_check, identity_detail, metadata, object_key, preview_key, preview_note, replaces_instance_id, "
                "created_by) VALUES (%s, current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s::timestamp, %s, %s, %s, %s, %s, %s, %s, %s)",
                (iid, study_id, ser["series_id"] if info["format"] == "dicom" else None, meta.get("SOPInstanceUID"),
                 meta.get("SOPClassUID"), info["format"], info["content_type"], info["size"], info["sha256"], lat,
                 source, meta.get("AcquisitionDateTime"), ident, Jsonb(ident_detail) if ident_detail else None, Jsonb(meta), key, pkey, info["preview_note"],
                 replaces, user["sub"]))
        except psycopg.errors.UniqueViolation as exc:
            if exc.diag.constraint_name == "imaging_instances_one_successor":
                raise HTTPException(409, "this image is already being replaced (or was replaced) by another upload: "
                                         "nothing was stored") from None
            if exc.diag.constraint_name in ("imaging_studies_uid", "imaging_studies_accession", "imaging_series_uid"):
                raise HTTPException(409, "this study's images were removed and its scan has been filed as another study since: "
                                         "nothing was stored (file a new study)") from None
            raise HTTPException(409, "this image is already stored (same identifier or same file)") from None
        if ident == "mismatch_confirmed":   # who confirmed, why, for which file and finding: in the audit history
            audit.event(conn, "CREATE", "imaging_instances", iid, {
                "identity_confirmed": True, "reason": ident_detail["confirmation"]["reason"], "sha256": info["sha256"],
                "patient_id": str(s["patient_id"]), "findings": {k: ident_detail[k] for k in ("conflict", "uncertain",
                                                                                              "missing")}})
    if stale:
        _cleanup_now(user["clinic"], user["sub"])
    try:   # the row is committed as 'uploading' first, so an interruption here leaves a visible, sweepable record
        store.put(key, data, info["content_type"])
        if pkey:
            store.put(pkey, info["preview"], "image/png")
    except storage.StorageError as exc:
        with _db("failure record"), db.scoped(user["clinic"], user["sub"]) as conn:
            conn.execute("UPDATE imaging_instances SET status = 'failed', failure = %s, updated_at = now() "
                         "WHERE instance_id = %s", (str(exc)[:300], iid))   # queues deletion of any partial object
        _cleanup_now(user["clinic"], user["sub"])
        raise HTTPException(503, f"image storage failed, nothing was stored: {exc}") from None
    try:
        return _finish(user, study_id, iid, replaces)
    except ReplacedMeanwhile:
        with _db("failure record"), db.scoped(user["clinic"], user["sub"]) as conn:
            conn.execute("UPDATE imaging_instances SET status = 'failed', failure = %s, updated_at = now() "
                         "WHERE instance_id = %s AND status = 'uploading'", (REPLACED_MEANWHILE[:300], iid))
        _cleanup_now(user["clinic"], user["sub"])
        raise HTTPException(409, REPLACED_MEANWHILE) from None
    except psycopg.errors.CheckViolation:
        # Backstop only: signing refuses while an image is uploading, so this should not happen. If the visit was
        # signed anyway, the image does NOT join the signed record: it is marked failed (objects queued for deletion)
        # and the user is told plainly. The signed note is untouched.
        with _db("failure record"), db.scoped(user["clinic"], user["sub"]) as conn:
            conn.execute("UPDATE imaging_instances SET status = 'failed', failure = %s, updated_at = now() "
                         "WHERE instance_id = %s AND status = 'uploading'", (SIGNED_DURING_UPLOAD, iid))
        _cleanup_now(user["clinic"], user["sub"])
        raise HTTPException(409, SIGNED_DURING_UPLOAD) from None


SIGNED_DURING_UPLOAD = ("the visit was signed while this image was uploading, so it was not added to the signed "
                        "record; upload it again to the patient (a study without a visit)")


def _finish(user, study_id, iid, replaces):
    with _db("finish"), db.scoped(user["clinic"], user["sub"]) as conn:
        if replaces:   # retire the original in the SAME transaction; if it is no longer 'stored', nothing changes
            if conn.execute("UPDATE imaging_instances SET status = 'replaced', updated_at = now() "
                            "WHERE instance_id = %s AND status = 'stored'", (replaces,)).rowcount != 1:
                raise ReplacedMeanwhile()
            audit.event(conn, "UPDATE", "imaging_instances", replaces, {"replaced_by": str(iid)})
        conn.execute("UPDATE imaging_instances SET status = 'stored', updated_at = now() WHERE instance_id = %s", (iid,))
        s = studies(conn, "s.study_id = %s", (study_id,))[0]
        try:
            with conn.transaction():
                scan_orders.settle(conn, s["patient_id"], user["sub"])
        except psycopg.errors.DeadlockDetected:
            pass   # the order stays open for a person; the image must not be lost over it
        return s


@router.post("/imaging/{study_id}/instances", status_code=201)
async def upload(study_id: UUID, request: Request, eye: EYES | None = None, replaces: UUID | None = None,
                 user=Depends(auth.require_role(*UPLOAD))):
    """The file is the raw request body (Content-Type application/dicom, image/jpeg or image/png), at most
    IMAGING_MAX_BYTES. The client's file name is never used. A file whose identity does not match the chart is
    stored only with X-Identity-Confirmation (the token from the 409, bound to this file, patient, study, user and
    finding) and X-Identity-Confirmation-Reason (percent-encoded, 5-500 characters; in a header, not the URL, so it
    stays out of access logs)."""
    try:
        token = request.headers.get("x-identity-confirmation")
        reason = trim(unquote(request.headers.get("x-identity-confirmation-reason") or ""))
        if token and not 5 <= len(reason) <= 500:
            raise HTTPException(422, "say why you are sure this file is this patient's (5 to 500 characters)")
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        return await run_in_threadpool(_upload, user, study_id, ctype, await _body(request), eye, (token, reason),
                                       replaces)
    except Exception as exc:
        await run_in_threadpool(audit.failed, user, request, exc, None)
        raise


async def _body(request):
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > config.IMAGING_MAX_BYTES:
        raise HTTPException(413, f"file is larger than {config.IMAGING_MAX_BYTES // 1_000_000} MB")
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > config.IMAGING_MAX_BYTES:
            raise HTTPException(413, f"file is larger than {config.IMAGING_MAX_BYTES // 1_000_000} MB")
        chunks.append(chunk)
    return b"".join(chunks)


STILL_STORING = "a page of this report is still being stored: try again in a few minutes"


def _report(user, task_id, ctype, data):
    try:
        info = dicom.inspect(data, ctype)   # before the study is made: a refused file leaves nothing behind
    except dicom.Refused as exc:
        raise HTTPException(exc.status, str(exc)) from None
    if info["format"] == "dicom":
        raise HTTPException(415, "a report is a PDF, or JPEG or PNG photos of its pages")
    from psycopg.types.json import Jsonb
    with _db("report"), db.scoped(user["clinic"], user["sub"]) as conn:
        sweep(conn)
        t = conn.execute("SELECT * FROM tasks WHERE task_id = %s AND kind IN ('referral', 'order') AND status = 'open' AND (role = %s OR %s = 'admin') FOR UPDATE",
                         (task_id, user["role"], user["role"])).fetchone()
        if not t:
            raise HTTPException(409, "referral or order not found, not yours, or already closed")
        sid = t["report_study_id"]
        if not sid:
            sid = conn.execute("INSERT INTO imaging_studies (clinic_id, patient_id, kind, eye, description, provenance, created_by) VALUES "
                               "(current_clinic(), %s, 'outside_report', %s, %s, %s, %s) RETURNING study_id",
                               (t["patient_id"], t["eye"] or "NA", t["title"], Jsonb({"created_via": t["kind"], "task_id": str(task_id),
                                "entered_by_role": user["role"]}), user["sub"])).fetchone()["study_id"]
            conn.execute("UPDATE tasks SET report_study_id = %s WHERE task_id = %s", (sid, task_id))
        else:
            same = conn.execute("SELECT status FROM imaging_instances WHERE study_id = %s AND sha256 = %s AND status IN ('stored', 'uploading')",
                                (sid, info["sha256"])).fetchone()
            if same and same["status"] == "uploading":
                raise HTTPException(409, STILL_STORING)
            if same:
                return {"study_id": sid, "stored": "already"}   # sent again after a later page or the closing failed
    _upload(user, sid, ctype, data, None, (None, ""), None)
    return {"study_id": sid, "stored": "now"}


@router.post("/tasks/{task_id}/report", status_code=201)
async def file_report(task_id: UUID, request: Request, user=Depends(auth.require_role("frontdesk", "technician", "admin"))):
    """The report that came back for a referral (front desk) or an order (technician: a blood test, an MRI), filed under its
    patient. The front desk may send it in but not open the chart's images. It is on the physicians' unread list from now
    on; the task itself is closed with /done."""
    try:
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        return await run_in_threadpool(_report, user, task_id, ctype, await _body(request))
    except Exception as exc:
        await run_in_threadpool(audit.failed, user, request, exc, None)
        raise


# ---------- signed links and content ----------

@router.post("/imaging/instances/{instance_id}/links")
def links(instance_id: UUID, user=Depends(auth.require_role(*VIEW)), conn=conn_for):
    """Short-lived links for <img src> (which cannot send the Authorization header). Each names one image and one part,
    is bound to this user's session, and expires after IMAGING_LINK_SECONDS; the content route re-checks the session,
    the clinic (RLS) and the image's status on every use, and audits it."""
    i = conn.execute("SELECT instance_id, status, format, preview_key FROM imaging_instances WHERE instance_id = %s",
                     (instance_id,)).fetchone()
    if not i:
        raise HTTPException(404, "image not found")
    if i["status"] not in ("stored", "replaced"):
        raise HTTPException(409, f"image is not available ({i['status']})")
    audit.read(conn, "imaging_instances", [i], "instance_id")
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=config.IMAGING_LINK_SECONDS)

    def tok(part):
        return "/imaging/content/" + jwt.encode(
            {"scope": "image", "sub": user["sub"], "clinic": user["clinic"], "role": user["role"], "sid": user["sid"],
             "iid": str(instance_id), "part": part, "exp": exp}, auth._secret(), algorithm="HS256")
    view = "preview" if i["preview_key"] else ("original" if i["format"] in ("jpeg", "png") else None)
    return {"view_url": tok(view) if view else None, "original_url": tok("original"), "expires_at": exp}


@router.get("/imaging/content/{token}")
def content(token: str):
    try:
        c = auth.decode(token)
    except jwt.PyJWTError:
        raise HTTPException(403, LINK_INVALID) from None
    if (c.get("scope") != "image" or c.get("part") not in ("original", "preview") or not c.get("sid")
            or c.get("role") not in VIEW):
        raise HTTPException(403, LINK_INVALID)
    with _db("link session check"), db.connect() as conn:
        why = conn.execute("SELECT session_check(%s, %s, %s, %s, false, make_interval(secs => %s)) AS why",
                           (c["sid"], c["sub"], c["clinic"], c["role"], config.SESSION_ACTIVITY_WRITE_SECONDS)
                           ).fetchone()["why"]
    if why is not None:
        raise HTTPException(403, LINK_INVALID)
    with _db("content"), db.scoped(c["clinic"], c["sub"]) as conn:
        i = conn.execute("SELECT instance_id, object_key, preview_key, content_type, format FROM imaging_instances "
                         "WHERE instance_id = %s AND status IN ('stored', 'replaced')", (c["iid"],)).fetchone()
        if not i:
            raise HTTPException(404, "image not available")
        key = i["preview_key"] if c["part"] == "preview" else i["object_key"]
        if key is None:
            raise HTTPException(404, "image not available")
        audit.event(conn, "READ", "imaging_instances", i["instance_id"], {"part": c["part"], "via": "signed_link"})
    try:
        data = storage.backend().get(key)
    except storage.ObjectMissing:
        raise HTTPException(404, "the image file is missing from storage") from None
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable: {exc}") from None
    ctype = "image/png" if c["part"] == "preview" else i["content_type"]
    ext = {"application/dicom": "dcm", "image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf"}[ctype]
    disp = "attachment" if ctype == "application/dicom" else "inline"
    return Response(data, media_type=ctype, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Content-Disposition": f'{disp}; filename="{i["instance_id"]}.{ext}"'})


# ---------- removal ----------

class RemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 500)   # trimmed, then at least 3 characters (textcheck.py)


@router.post("/imaging/instances/{instance_id}/remove")
def remove(instance_id: UUID, body: RemoveIn, request: Request, user=Depends(auth.require_role(*REMOVE))):
    """Entered in error (wrong patient, wrong eye, unusable). Two separate facts, reported separately:
    1. removal from the record: one transaction marks the row 'deleted' (who, when, why; the row and its audit stay
       as history), which also queues deletion of its stored objects (imaging_object_cleanup). From this commit on,
       no link serves the image (the content route only serves stored/replaced images).
    2. deletion from storage: tried right after the commit; file_deletion is 'done' only if the store confirmed
       every object, else 'pending' (retried by the worker until it succeeds; admins see the queue).
    A signed visit's images are never deleted. There a provider withdraws the image instead (migration 029): no link
    serves it any more, the file is kept because the signed note may rest on it, and a task asks to check the note. If
    it was read, that read goes out of date like any other: re-read what is left, or close the study without a read.
    When the last page of a referral's or order's report is removed (filed for the wrong patient, unreadable), that task opens again:
    its report is still missing."""
    try:
        with _db("remove"), db.scoped(user["clinic"], user["sub"]) as conn:
            # the visit before the image, and held: signing cannot slip in between the check and the change
            visit = conn.execute("SELECT status FROM encounters WHERE encounter_id = (SELECT s.encounter_id FROM imaging_studies s "
                                 "JOIN imaging_instances i USING (study_id) WHERE i.instance_id = %s) FOR SHARE", (instance_id,)).fetchone()
            signed = bool(visit) and visit["status"] in ("signed", "billed")
            if signed and user["role"] != "provider":
                raise HTTPException(403, "this visit is signed: only a provider can withdraw its images")
            i = conn.execute("SELECT status, study_id FROM imaging_instances WHERE instance_id = %s FOR NO KEY UPDATE",
                             (instance_id,)).fetchone()   # not FOR UPDATE: a replacement being uploaded refers to this row while it holds the study
            if not i:
                raise HTTPException(404, "image not found")
            if i["status"] not in ("stored", "replaced"):
                raise HTTPException(409, f"only a stored image can be removed (this one is {i['status']})")
            conn.execute("UPDATE imaging_instances SET status = %s, removed_reason = %s, removed_by = %s, "
                         "removed_at = now(), updated_at = now() WHERE instance_id = %s",
                         ("withdrawn" if signed else "deleted", body.reason, user["sub"], instance_id))
            conn.execute("UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL, due_on = current_date, "
                         "detail = concat_ws(E'\n', detail, concat(current_date, ' closed with: ', resolution), concat(current_date, "
                         "' the report was removed from the chart, get it again: ', %s::text)) WHERE report_study_id = %s AND status = 'done' "
                         "AND NOT EXISTS (SELECT 1 FROM imaging_instances WHERE study_id = %s AND status = 'stored')",
                         (" ".join(body.reason.split()), i["study_id"], i["study_id"]))
            pid = conn.execute("SELECT patient_id FROM imaging_studies WHERE study_id = %s", (i["study_id"],)).fetchone()["patient_id"]
            scan_orders.settle(conn, pid, user["sub"])   # an order that this scan had closed opens again too
            jobs = [r["cleanup_id"] for r in conn.execute(
                "SELECT cleanup_id FROM imaging_object_cleanup WHERE instance_id = %s", (instance_id,)).fetchall()]
            if not signed:
                audit.event(conn, "DELETE", "imaging_instances", instance_id,
                            {"removed_from_record": True, "file_deletion": "queued", "objects": len(jobs)})
    except Exception as exc:
        audit.failed(user, request, exc, None)
        raise
    from . import papers      # late: main reads this module first
    papers.look(user["clinic"], user["sub"], pid)      # the words read from this image may stand on a sheet that an insurer has
    if signed:
        return {"instance_id": instance_id, "status": "withdrawn", "file_deletion": None,
                "message": "Withdrawn: nobody can open this image any more. The file and your reason are kept with the signed visit. "
                           "The signed note has not changed; if it relied on this image, add an amendment."}
    done = _cleanup_now(user["clinic"], user["sub"], ids=jobs)
    state = _deletion([done.get(j, "pending") for j in jobs])
    return {"instance_id": instance_id, "status": "deleted", "file_deletion": state,
            "message": "Removed from the record. " + (
                "The file was deleted from image storage." if state == "done" else
                "Deleting the file from image storage did not succeed yet; it is queued and retried automatically.")}


# ---------- storage cleanup queue (admins) ----------

@router.get("/imaging/storage/cleanup", dependencies=[Depends(auth.require_role("admin"))])
def cleanup_queue(conn=conn_for):
    """Files of removed images (and failed uploads) that image storage has not yet confirmed deleted, oldest first,
    with attempts and the kind of the last error. No object keys, no patient data."""
    rows = conn.execute(
        "SELECT c.cleanup_id, c.instance_id, i.study_id, c.part, c.reason, c.attempts, c.last_error, c.last_attempt_at, "
        "c.next_attempt_at, c.created_at FROM imaging_object_cleanup c JOIN imaging_instances i USING (instance_id) "
        "WHERE c.status = 'pending' ORDER BY c.created_at").fetchall()
    done = conn.execute("SELECT count(*) AS n FROM imaging_object_cleanup WHERE status = 'done'").fetchone()["n"]
    return {"pending": rows, "done": done}


@router.post("/imaging/storage/cleanup/retry")
def cleanup_retry(user=Depends(auth.require_role("admin"))):
    """Try every pending deletion of this clinic now (after fixing the storage problem), ignoring the back-off."""
    with _db("cleanup retry"):
        out = imaging_cleanup.run_clinic(user["clinic"], user["sub"], now=True, limit=500)
    return {"tried": len(out), "done": sum(v == "done" for v in out.values()),
            "still_pending": sum(v == "pending" for v in out.values())}


from . import scan_reads  # noqa: E402,F401   GET /encounters/{id}/scan-words: what was already said about today's scans
