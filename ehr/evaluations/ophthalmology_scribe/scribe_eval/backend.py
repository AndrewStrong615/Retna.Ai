"""Disposable export of the tracked backend modules the evaluation imports, verified against recorded git blob ids.

Why an export: ehr/backend/app/__init__.py reads ehr/backend/.env if it exists. Importing from a private copy that
contains ONLY the files listed in data/source_manifest.json (never .env, never main.py) means no secret can be read
and the code under test is byte-for-byte the recorded base (checked by git blob id, so a drift is a hard error)."""
import hashlib
import json
import pathlib
import shutil

HERE = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = HERE / "data" / "source_manifest.json"


def blob_id(data: bytes) -> str:
    """Git's blob object id for these bytes (what `git rev-parse <sha>:<path>` prints)."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def repo_root() -> pathlib.Path:
    for p in [HERE] + list(HERE.parents):
        if (p / "ehr" / "backend" / "app" / "scribe.py").is_file():
            return p
    raise FileNotFoundError("cannot find ehr/backend/app/scribe.py above " + str(HERE))


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def verify(root: pathlib.Path | None = None) -> list[str]:
    """Differences between the working tree and the recorded base blobs (empty list = identical)."""
    root = root or repo_root()
    bad = []
    for rel, want in manifest()["imported"].items():
        p = root / rel
        if not p.is_file():
            bad.append(f"missing: {rel}")
        elif blob_id(p.read_bytes()) != want:
            bad.append(f"changed since base: {rel}")
    return bad


def export(dest: pathlib.Path, allow_drift: bool = False, root: pathlib.Path | None = None) -> dict:
    """Copy the imported files into dest/app/ (package name 'app', as the backend imports itself)."""
    root = root or repo_root()
    drift = verify(root)
    if drift and not allow_drift:
        raise RuntimeError("backend differs from the recorded base: " + "; ".join(drift))
    dest = pathlib.Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    for rel in manifest()["imported"]:
        sub = pathlib.PurePosixPath(rel).relative_to("ehr/backend")
        out = dest / sub
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, out)
    assert not list(dest.rglob(".env*")), "an env file must never be exported"
    return {"export_dir": str(dest), "drift": drift}
