"""Object storage for imaging files (Phase 2A). One small interface, two backends:

- S3Storage (IMAGING_STORAGE=s3): any S3-compatible store (AWS S3, MinIO, ...). Bucket, prefix, endpoint, region and
  server-side encryption come from environment variables; credentials from the standard AWS chain (env, profile,
  instance role), never from this code. Objects are private: this server never hands out a public or presigned S3
  URL. Images are read through the API (short-lived signed links, app/imaging.py), so every view is authorized and
  audited.
- LocalStorage (IMAGING_STORAGE=local): a folder on this machine, for development and tests ONLY. It is reported as
  not production-ready (/status, the imaging screens), and production refuses to start with it (config.problems).

There is no fallback: if the configured store fails, the operation fails (StorageError -> 503). Keys are built by
the server from ids only (key_for), so a client value can never become a path or another patient's object.
"""
import os
import pathlib
import re
import tempfile

KEY = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/"
                 r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/(original|preview)$")
BACKENDS = ("s3", "local")


class StorageError(Exception):
    """The store could not do it (unreachable, refused, misconfigured). The message is safe to show: no keys, no PHI."""


class ObjectMissing(StorageError):
    """The store answered, and the object is not there."""


def key_for(clinic_id, instance_id, part) -> str:
    """The only way keys are made: <clinic>/<instance>/<original|preview>, all from server-side ids."""
    key = f"{clinic_id}/{instance_id}/{part}"
    if not KEY.match(key):
        raise ValueError("bad storage key")
    return key


def _checked(key):
    if not isinstance(key, str) or not KEY.match(key):   # no "..", no absolute paths, no other shapes
        raise StorageError("refused: not a storage key")
    return key


class LocalStorage:
    name = "local"
    production_ready = False

    def __init__(self, root):
        self.root = pathlib.Path(root).resolve()

    def _path(self, key):
        p = (self.root / _checked(key)).resolve()
        if not p.is_relative_to(self.root):
            raise StorageError("refused: outside the store")
        return p

    def put(self, key, data: bytes, content_type: str):
        p = self._path(key)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".part-")   # whole file or nothing (atomic rename)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, p)
        except OSError as exc:
            raise StorageError(f"local store write failed ({type(exc).__name__})") from None

    def get(self, key) -> bytes:
        p = self._path(key)
        try:
            return p.read_bytes()
        except FileNotFoundError:
            raise ObjectMissing("image file not found in storage") from None
        except OSError as exc:
            raise StorageError(f"local store read failed ({type(exc).__name__})") from None

    def delete(self, key):
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise StorageError(f"local store delete failed ({type(exc).__name__})") from None


class S3Storage:
    name = "s3"

    def __init__(self, bucket, prefix="", endpoint=None, region=None, sse="aws:kms", kms_key_id=None, client=None):
        if not bucket:
            raise StorageError("IMAGING_S3_BUCKET is not set")
        if sse not in ("aws:kms", "AES256", "none"):
            raise StorageError("IMAGING_S3_SSE must be aws:kms, AES256 or none")
        self.bucket, self.prefix, self.sse, self.kms = bucket, prefix.strip("/"), sse, kms_key_id
        self.production_ready = sse != "none"
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("s3", endpoint_url=endpoint or None, region_name=region or None,
                                  config=Config(connect_timeout=5, read_timeout=30, retries={"max_attempts": 3}))
        self.s3 = client

    def _k(self, key):
        return f"{self.prefix}/{_checked(key)}" if self.prefix else _checked(key)

    def _fail(self, exc, what):
        from botocore.exceptions import ClientError
        code = exc.response.get("Error", {}).get("Code", "") if isinstance(exc, ClientError) else ""
        if code in ("NoSuchKey", "404", "NotFound"):
            raise ObjectMissing("image file not found in storage") from None
        raise StorageError(f"object store {what} failed ({code or type(exc).__name__})") from None

    def put(self, key, data: bytes, content_type: str):
        extra = {}
        if self.sse == "aws:kms":
            extra["ServerSideEncryption"] = "aws:kms"
            if self.kms:
                extra["SSEKMSKeyId"] = self.kms
        elif self.sse == "AES256":
            extra["ServerSideEncryption"] = "AES256"
        try:
            self.s3.put_object(Bucket=self.bucket, Key=self._k(key), Body=data, ContentType=content_type, **extra)
        except Exception as exc:   # botocore errors, connection errors: never reported as success
            self._fail(exc, "write")

    def get(self, key) -> bytes:
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()
        except Exception as exc:
            self._fail(exc, "read")

    def delete(self, key):
        try:
            self.s3.delete_object(Bucket=self.bucket, Key=self._k(key))
        except Exception as exc:
            self._fail(exc, "delete")


_store = None


def backend():
    """The configured store (made once). A bad configuration raises StorageError; nothing falls back to another store."""
    global _store
    if _store is None:
        name = os.environ.get("IMAGING_STORAGE", "local")
        if name == "local":
            _store = LocalStorage(os.environ.get("IMAGING_LOCAL_DIR") or
                                  pathlib.Path(__file__).resolve().parent.parent / "imaging-dev-store")
        elif name == "s3":
            _store = S3Storage(os.environ.get("IMAGING_S3_BUCKET", ""), os.environ.get("IMAGING_S3_PREFIX", ""),
                               os.environ.get("IMAGING_S3_ENDPOINT"), os.environ.get("IMAGING_S3_REGION"),
                               os.environ.get("IMAGING_S3_SSE", "aws:kms"), os.environ.get("IMAGING_S3_KMS_KEY_ID"))
        else:
            raise StorageError(f"IMAGING_STORAGE must be one of {BACKENDS}, not {name!r}")
    return _store


def use(store):
    """Tests: put a specific store in place (or None to re-read the environment)."""
    global _store
    _store = store


def describe() -> dict:
    """What the screens show next to imaging: which store, and whether it is meant for real patients."""
    try:
        s = backend()
        return {"backend": s.name, "production_ready": s.production_ready}
    except StorageError as exc:
        return {"backend": os.environ.get("IMAGING_STORAGE", "local"), "production_ready": False, "error": str(exc)}
