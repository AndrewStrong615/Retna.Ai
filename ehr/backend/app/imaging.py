"""Imaging Center (Phase 2A): studies per patient (and optionally per visit), image files in object storage, DICOM
metadata, short-lived signed image links, removal and replacement. Routes:

  GET  /patients/{patient_id}/imaging      the patient's studies, newest first, with their images      view roles
  POST /patients/{patient_id}/imaging      new study (optionally for one of this patient's visits)     provider, technician
  GET  /imaging/{study_id}                 one study + the patient banner (viewer)                      view roles
  POST /imaging/{study_id}/instances       upload one file (raw body: DICOM, JPEG or PNG)               provider, technician
  POST /imaging/instances/{id}/links       signed links to view / download one image (IMAGING_LINK_SECONDS)  view roles
  GET  /imaging/content/{token}            the bytes, for a valid link of a still-open session          (the link)
  POST /imaging/instances/{id}/remove      entered in error: file deleted from storage, row kept        provider, admin

Safety rules (also enforced by the database, migration 014): the patient always comes from the study row, never from
the client; a file's eye is the file's own laterality when it has one, never overridden; an image must fit its study's
eye; identifiers are unique per clinic, so a DICOM study can never be filed under two patients; a file whose patient
name or birth date disagrees with the chart is refused unless the uploader confirms; nothing is added to or removed
from a signed visit's study. An upload is not a read: studies stay "not read" until a provider records one.
"""
import datetime as dt
import uuid
from typing import Literal
from uuid import UUID

import jwt
import psycopg
from fastapi import Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, config, db, dicom, storage
from .main import app as router, conn_for   # routes are registered on the app itself (one route table)

VIEW = ("provider", "technician", "admin")
UPLOAD = ("provider", "technician")
REMOVE = ("provider", "admin")
EYES = Literal["OD", "OS", "OU", "unknown", "NA"]
KINDS = Literal["oct_macula", "oct_nerve", "fundus_photo", "visual_field"]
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
    return "no_images"


def _public(i):
    out = {k: v for k, v in i.items() if k not in INTERNAL}
    out["has_preview"] = i["preview_key"] is not None or i["format"] in ("jpeg", "png")
    return out


def sweep(conn):
    """Uploads that never finished (process died between 'uploading' and 'stored') become 'failed' after
    config.IMAGING_STALE_MINUTES, so they are visible; their objects (if any were written) are returned for deletion."""
    rows = conn.execute("UPDATE imaging_instances SET status = 'failed', failure = 'upload interrupted', "
                        "updated_at = now() WHERE status = 'uploading' AND created_at < now() - make_interval(mins => %s) "
                        "RETURNING object_key, preview_key", (config.IMAGING_STALE_MINUTES,)).fetchall()
    return [k for r in rows for k in (r["object_key"], r["preview_key"]) if k]


def _purge(keys):
    """Best effort: delete objects nothing points to any more. Returns False if any delete failed."""
    ok = True
    for k in keys:
        try:
            storage.backend().delete(k)
        except storage.StorageError as exc:
            ok = False
            auth.log.error("imaging: object cleanup failed (%s)", type(exc).__name__)
    return ok


def studies(conn, where, params):
    rows = conn.execute(
        "SELECT s.*, e.date_of_service, e.status AS encounter_status, u.full_name AS ordering_provider, "
        "c.full_name AS created_by_name, r.full_name AS reviewed_by_name FROM imaging_studies s "
        "LEFT JOIN encounters e ON e.encounter_id = s.encounter_id "
        "LEFT JOIN users u ON u.user_id = s.ordering_provider_id LEFT JOIN users c ON c.user_id = s.created_by "
        "LEFT JOIN users r ON r.user_id = s.reviewed_by "
        f"WHERE {where} ORDER BY coalesce(s.study_at, s.study_local AT TIME ZONE 'UTC', s.created_at) DESC, "
        "s.created_at DESC", params).fetchall()   # device times have no zone: their order vs zoned ones is approximate
    audit.read(conn, "imaging_studies", rows, "study_id")
    inst = conn.execute(
        "SELECT i.*, se.series_instance_uid, se.series_number, se.description AS series_description, "
        "u.full_name AS created_by_name FROM imaging_instances i LEFT JOIN imaging_series se USING (series_id) "
        "LEFT JOIN users u ON u.user_id = i.created_by WHERE i.study_id = ANY(%s) ORDER BY i.created_at",
        ([r["study_id"] for r in rows],)).fetchall()
    audit.read(conn, "imaging_instances", inst, "instance_id")
    by = {}
    for i in inst:
        by.setdefault(i["study_id"], []).append(_public(i))
    return [{**s, "instances": by.get(s["study_id"], []), "status": _status(by.get(s["study_id"], [])),
             "read": s["interpretation"] is not None} for s in rows]


def _patient(conn, patient_id):
    p = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = %s",
                     (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")   # also what another clinic's id gives
    return audit.read(conn, "patients", [p], "patient_id")[0]


@router.get("/patients/{patient_id}/imaging", dependencies=[Depends(auth.require_role(*VIEW))])
def patient_imaging(patient_id: UUID, conn=conn_for):
    p = _patient(conn, patient_id)
    stale = sweep(conn)
    out = {"patient": p, "studies": studies(conn, "s.patient_id = %s", (patient_id,)),
           "storage": storage.describe()}
    conn._after = stale   # objects of interrupted uploads: deleted once this request has committed
    return out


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
    if body.encounter_id:
        e = conn.execute("SELECT status FROM encounters WHERE encounter_id = %s AND patient_id = %s",
                         (body.encounter_id, patient_id)).fetchone()
        if not e:
            raise HTTPException(404, "visit not found for this patient")
        if e["status"] in ("signed", "billed"):
            raise HTTPException(409, "visit is signed: file the study under the patient instead")
    if body.ordering_provider_id and not conn.execute(
            "SELECT 1 FROM users WHERE user_id = %s AND role = 'provider'", (body.ordering_provider_id,)).fetchone():
        raise HTTPException(422, "ordering provider not found")
    if body.accession_number and conn.execute("SELECT 1 FROM imaging_studies WHERE accession_number = %s",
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


@router.get("/imaging/{study_id}", dependencies=[Depends(auth.require_role(*VIEW))])
def get_study(study_id: UUID, conn=conn_for):
    found = studies(conn, "s.study_id = %s", (study_id,))
    if not found:
        raise HTTPException(404, "study not found")
    return {**found[0], "patient": _patient(conn, found[0]["patient_id"]), "storage": storage.describe()}


# ---------- upload ----------

def _db(step):
    return auth.db_required("imaging " + step)


def _upload(user, study_id, ctype, data, eye, confirm_identity, replaces):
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
        s = conn.execute(
            "SELECT s.*, p.last_name, p.dob, e.status AS encounter_status FROM imaging_studies s "
            "JOIN patients p USING (patient_id, clinic_id) LEFT JOIN encounters e ON e.encounter_id = s.encounter_id "
            "WHERE s.study_id = %s", (study_id,)).fetchone()
        if not s:
            raise HTTPException(404, "study not found")
        if s["encounter_status"] in ("signed", "billed"):
            raise HTTPException(409, "this study belongs to a signed visit: images cannot be added to it "
                                     "(file a new study under the patient)")
        # The eye. A file that states its laterality decides it; the uploader may only fill in a file that does not.
        file_eye = info["laterality"]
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
        ident = "not_applicable"
        if info["format"] == "dicom":
            mod = meta["Modality"]
            if mod not in dicom.KIND_MODALITIES[s["kind"]]:
                raise HTTPException(409, f"a {mod} file does not belong in a {s['kind'].replace('_', ' ')} study")
            ident = dicom.identity(info["identity"], s["last_name"], s["dob"])
            if ident == "mismatch":
                if not confirm_identity:
                    raise HTTPException(409, {"code": "identity_mismatch",
                                              "message": "the patient name or birth date in this file does not match "
                                                         "this chart. Check the file is this patient's; nothing was stored."})
                ident = "mismatch_confirmed"
            uid = meta["StudyInstanceUID"]
            if s["study_instance_uid"] and s["study_instance_uid"] != uid:
                raise HTTPException(409, "this file belongs to a different DICOM study than this one")
            if not s["study_instance_uid"]:
                if conn.execute("SELECT 1 FROM imaging_studies WHERE study_instance_uid = %s AND study_id <> %s",
                                (uid, study_id)).fetchone():
                    raise HTTPException(409, "this file's DICOM study is already filed as another study")
                acc = meta.get("AccessionNumber")
                if acc and (s["accession_number"] or conn.execute(
                        "SELECT 1 FROM imaging_studies WHERE accession_number = %s", (acc,)).fetchone()):
                    acc = None   # keep the study's own (or the other study's) accession: never overwritten
                when = meta.get("StudyDateTime")
                conn.execute(   # fill blanks only (the database refuses to change a known identifier)
                    "UPDATE imaging_studies SET study_instance_uid = %s, accession_number = coalesce(accession_number, %s), "
                    "study_local = coalesce(study_local, %s::timestamp), modality = coalesce(modality, %s), "
                    "body_part = coalesce(body_part, %s), source_device = coalesce(source_device, %s), "
                    "updated_at = now(), updated_by = %s WHERE study_id = %s",
                    (uid, acc, when, mod, meta.get("BodyPartExamined"), meta.get("Device"), user["sub"], study_id))
            ser = conn.execute("SELECT series_id, study_id FROM imaging_series WHERE series_instance_uid = %s",
                               (meta["SeriesInstanceUID"],)).fetchone()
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
                "identity_check, metadata, object_key, preview_key, preview_note, replaces_instance_id, created_by) "
                "VALUES (%s, current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s::timestamp, %s, %s, %s, %s, %s, %s, %s)",
                (iid, study_id, ser["series_id"] if info["format"] == "dicom" else None, meta.get("SOPInstanceUID"),
                 meta.get("SOPClassUID"), info["format"], info["content_type"], info["size"], info["sha256"], lat,
                 source, meta.get("AcquisitionDateTime"), ident, Jsonb(meta), key, pkey, info["preview_note"],
                 replaces, user["sub"]))
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "this image is already stored (same identifier or same file)") from None
    _purge(stale)
    try:   # the row is committed as 'uploading' first, so an interruption here leaves a visible, sweepable record
        store.put(key, data, info["content_type"])
        if pkey:
            store.put(pkey, info["preview"], "image/png")
    except storage.StorageError as exc:
        with _db("failure record"), db.scoped(user["clinic"], user["sub"]) as conn:
            conn.execute("UPDATE imaging_instances SET status = 'failed', failure = %s, updated_at = now() "
                         "WHERE instance_id = %s", (str(exc)[:300], iid))
        _purge([k for k in (key, pkey) if k])
        raise HTTPException(503, f"image storage failed, nothing was stored: {exc}") from None
    with _db("finish"), db.scoped(user["clinic"], user["sub"]) as conn:
        if replaces:
            conn.execute("UPDATE imaging_instances SET status = 'replaced', updated_at = now() "
                         "WHERE instance_id = %s AND status = 'stored'", (replaces,))
            audit.event(conn, "UPDATE", "imaging_instances", replaces, {"replaced_by": str(iid)})
        conn.execute("UPDATE imaging_instances SET status = 'stored', updated_at = now() WHERE instance_id = %s", (iid,))
        return studies(conn, "s.study_id = %s", (study_id,))[0]


@router.post("/imaging/{study_id}/instances", status_code=201)
async def upload(study_id: UUID, request: Request, eye: EYES | None = None, confirm_identity: bool = False,
                 replaces: UUID | None = None, user=Depends(auth.require_role(*UPLOAD))):
    """The file is the raw request body (Content-Type application/dicom, image/jpeg or image/png), at most
    IMAGING_MAX_BYTES. The client's file name is never used."""
    try:
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > config.IMAGING_MAX_BYTES:
            raise HTTPException(413, f"file is larger than {config.IMAGING_MAX_BYTES // 1_000_000} MB")
        chunks, total = [], 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > config.IMAGING_MAX_BYTES:
                raise HTTPException(413, f"file is larger than {config.IMAGING_MAX_BYTES // 1_000_000} MB")
            chunks.append(chunk)
        return await run_in_threadpool(_upload, user, study_id, ctype, b"".join(chunks), eye, confirm_identity,
                                       replaces)
    except Exception as exc:
        await run_in_threadpool(audit.failed, user, request, exc, [])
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
    ext = {"application/dicom": "dcm", "image/jpeg": "jpg", "image/png": "png"}[ctype]
    disp = "attachment" if ctype == "application/dicom" else "inline"
    return Response(data, media_type=ctype, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Content-Disposition": f'{disp}; filename="{i["instance_id"]}.{ext}"'})


# ---------- removal ----------

class RemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=500)


@router.post("/imaging/instances/{instance_id}/remove")
def remove(instance_id: UUID, body: RemoveIn, user=Depends(auth.require_role(*REMOVE)), conn=conn_for):
    """Entered in error (wrong patient, wrong eye, unusable): the row stays as history (who, when, why, checksum) and
    the file is deleted from storage. A signed visit's images cannot be removed (the database refuses)."""
    i = conn.execute("SELECT status, object_key, preview_key FROM imaging_instances WHERE instance_id = %s",
                     (instance_id,)).fetchone()
    if not i:
        raise HTTPException(404, "image not found")
    if i["status"] != "stored":
        raise HTTPException(409, f"only a stored image can be removed (this one is {i['status']})")
    conn.execute("UPDATE imaging_instances SET status = 'deleted', removed_reason = %s, removed_by = %s, "
                 "removed_at = now(), updated_at = now() WHERE instance_id = %s", (body.reason, user["sub"], instance_id))
    audit.event(conn, "DELETE", "imaging_instances", instance_id, {"file_deleted_from_storage": True})
    conn._after = [k for k in (i["object_key"], i["preview_key"]) if k]
    return {"instance_id": instance_id, "status": "deleted"}
