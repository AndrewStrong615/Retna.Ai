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


APPROVAL_FIELDS = ("blob", "source", "approved_by", "approved_on", "scope", "reason", "reference_run_sha256")
SCOPES = ("behavior_neutral_verified", "behavior_changing_rebaselined")


def classify(root: pathlib.Path | None = None) -> list[dict]:
    """One row per imported file: state is base | approved_update | unverified_drift | missing | absent_at_base.

    A manifest value of null means "this file did not exist at the recorded base" (a module the scribe imports that a later,
    reviewed change added: scribe_review.py, scribe_final.py). Such a file is registered so it is exported and verified, but it
    can never count as the base: when present it is `approved_update` only with an approval record naming its exact blob,
    otherwise `unverified_drift`. Absent, it is `absent_at_base` (fine: the base scribe does not import it)."""
    root = root or repo_root()
    man = manifest()
    rows = []
    for rel, want in man["imported"].items():
        p = root / rel
        if not p.is_file():
            rows.append({"path": rel, "state": "absent_at_base" if want is None else "missing", "base": want, "blob": None})
            continue
        got = blob_id(p.read_bytes())
        if got == want:
            st, appr = "base", None
        else:
            appr = next((x for x in man.get("approved_updates", {}).get(rel, []) if x["blob"] == got), None)
            st = "approved_update" if appr else "unverified_drift"
        rows.append({"path": rel, "state": st, "base": want, "blob": got, "approval": appr})
    return rows


def verify(root: pathlib.Path | None = None) -> list[str]:
    """Unverified differences between the working tree and the recorded base (empty = base or approved updates only).
    An approved update (data/source_manifest.json `approved_updates`, added by a reviewed commit) is NOT drift."""
    bad = []
    for r in classify(root):
        if r["state"] == "missing":
            bad.append(f"missing: {r['path']}")
        elif r["state"] == "unverified_drift":
            bad.append(f"changed since base: {r['path']}")
    return bad


def state(root: pathlib.Path | None = None) -> str:
    st = {r["state"] for r in classify(root)}
    return "unverified_drift" if st & {"unverified_drift", "missing"} else "approved_update" if "approved_update" in st else "base"


def check_approvals(reference_sha256: str) -> list[str]:
    """Problems with the approved_updates records themselves (called by `validate`)."""
    errs = []
    imported = manifest()["imported"]
    for rel, lst in manifest().get("approved_updates", {}).items():
        if rel not in imported:
            errs.append(f"approved_updates names {rel}, which is not an imported file")
        for x in lst:
            miss = [k for k in APPROVAL_FIELDS if not x.get(k)]
            if miss:
                errs.append(f"approved update of {rel}: missing {', '.join(miss)}")
            elif x["scope"] not in SCOPES:
                errs.append(f"approved update of {rel}: scope must be one of {SCOPES}")
            elif x["reference_run_sha256"] != reference_sha256:
                errs.append(f"approved update of {rel} was verified against another baseline/reference_run.json: "
                            "run `backend-check` again and re-approve")
    return errs


def export(dest: pathlib.Path, allow_drift: bool = False, root: pathlib.Path | None = None) -> dict:
    """Copy the imported files into dest/app/ (package name 'app', as the backend imports itself)."""
    root = root or repo_root()
    drift = verify(root)
    approved = [r["path"] for r in classify(root) if r["state"] == "approved_update"]
    if drift and not allow_drift:
        raise RuntimeError("backend differs from the recorded base: " + "; ".join(drift))
    dest = pathlib.Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    for rel in manifest()["imported"]:
        if not (root / rel).is_file():
            continue                      # only a file registered as absent at base can be missing here (verify() refuses others)
        sub = pathlib.PurePosixPath(rel).relative_to("ehr/backend")
        out = dest / sub
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, out)
    assert not list(dest.rglob(".env*")), "an env file must never be exported"
    return {"export_dir": str(dest), "drift": drift, "approved_updates": approved,
            "backend_state": "unverified_drift" if drift else "approved_update" if approved else "base"}
