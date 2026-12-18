"""Preflight: nothing is scored, and no provider is called, until the benchmark itself is proven intact.

Chain of trust (docs/INTEGRITY.md):
  code (this package, reviewed in git)
    -> pins in __init__.py: sha256 of data/manifest.json, of data/backend_manifest.json, of the scoring sources
      -> data/manifest.json: sha256 of every data file + the held-out plaintext commitment + counts + families
        -> the data files, read ONCE as bytes, hashed, and parsed from those same bytes (no second read to swap)

Changing a reference therefore means changing the manifest, which means changing a pin in code: all three show up in
review, and the version numbers must move with them. Every run and every comparison goes through `verify_split`.
This detects accidents and naive edits. It is not protection against someone who edits code and data together:
that is what code review is for."""
import hashlib
import json
import pathlib

from . import (BACKEND_MANIFEST_SHA256, DATASET_VERSION, MANIFEST_SHA256, PREDICTION_SCHEMA, REFERENCE_VERSION,
               SCORING_SOURCES_SHA256, SCORING_VERSION, dataset, schema)

PKG = pathlib.Path(__file__).resolve().parent
SCORING_SOURCES = ("scoring.py", "normalize.py", "vocab.py", "schema.py")


class IntegrityError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def scoring_sources_sha256() -> str:
    """One hash over the files that decide a score. Any edit changes it; preflight refuses until SCORING_VERSION and the
    pin are updated together, so two runs with the same scoring version always used the same rules."""
    h = hashlib.sha256()
    for name in SCORING_SOURCES:
        b = (PKG / name).read_bytes().replace(b"\r\n", b"\n")
        h.update(name.encode() + b"\0" + sha256(b).encode() + b"\n")
    return h.hexdigest()


def case_ids_sha256(ids: list[str]) -> str:
    return sha256("\n".join(sorted(ids)).encode("utf-8"))


def _read(path: pathlib.Path, problems: list[str], label: str) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        problems.append(f"{label}: missing")
    except OSError as exc:
        problems.append(f"{label}: unreadable ({exc})")
    return None


def scoring_fingerprint() -> dict:
    return {"scoring_version": SCORING_VERSION, "scoring_sources_sha256": scoring_sources_sha256(),
            "prediction_schema": PREDICTION_SCHEMA}


def verify_code() -> list[str]:
    got = scoring_sources_sha256()
    if got != SCORING_SOURCES_SHA256:
        return [f"scoring sources changed (sha256 {got[:12]}..., pinned {SCORING_SOURCES_SHA256[:12]}...): bump "
                "SCORING_VERSION, update SCORING_SOURCES_SHA256 in ambient_eval/__init__.py and document the change"]
    return []


def verify_split(split: str) -> tuple[list, dict]:
    """Return (rows, fingerprint) for one split, or raise IntegrityError listing every problem found."""
    if split not in ("dev", "heldout"):
        raise IntegrityError([f"unknown split {split!r}"])
    problems = verify_code()
    raw_man = _read(dataset.DATA / "manifest.json", problems, "data/manifest.json")
    if raw_man is None:
        raise IntegrityError(problems)
    man_sha = sha256(raw_man)
    if man_sha != MANIFEST_SHA256:
        problems.append("data/manifest.json does not match the sha256 pinned in ambient_eval/__init__.py")
    try:
        man = json.loads(raw_man)
    except ValueError:
        raise IntegrityError(problems + ["data/manifest.json is not valid JSON"])
    if man.get("dataset_version") != DATASET_VERSION or man.get("reference_version") != REFERENCE_VERSION:
        problems.append(f"manifest versions {man.get('dataset_version')}/{man.get('reference_version')} differ from the "
                        f"code's {DATASET_VERSION}/{REFERENCE_VERSION}")
    files = man.get("files_sha256") or {}
    need = {"dev": ["dev/conversations.jsonl", "dev/references.jsonl"], "heldout": ["heldout.sealed"]}
    for rel in need["dev"] + need["heldout"]:
        if rel not in files:
            problems.append(f"manifest lists no hash for {rel}")
    blobs = {}
    for rel, want in files.items():          # every file, not only this split's: a broken benchmark is broken
        b = _read(dataset.DATA / rel, problems, f"data/{rel}")
        if b is None:
            continue
        if sha256(b) != want:
            problems.append(f"data/{rel}: sha256 differs from data/manifest.json")
        blobs[rel] = b
    raw_bm = _read(dataset.DATA / "backend_manifest.json", problems, "data/backend_manifest.json")
    if raw_bm is not None and sha256(raw_bm) != BACKEND_MANIFEST_SHA256:
        problems.append("data/backend_manifest.json does not match the sha256 pinned in ambient_eval/__init__.py")
    if problems:
        raise IntegrityError(problems)

    # parse from the bytes that were hashed
    try:
        if split == "dev":
            cs = [json.loads(x) for x in blobs["dev/conversations.jsonl"].decode("utf-8").splitlines() if x.strip()]
            rs = [json.loads(x) for x in blobs["dev/references.jsonl"].decode("utf-8").splitlines() if x.strip()]
            commitment = None
        else:
            held = dataset.unseal(blobs["heldout.sealed"].decode("utf-8"))
            commitment = sha256(dataset._canon(held))
            if commitment != man.get("heldout_plaintext_commitment_sha256"):
                problems.append("held-out plaintext does not match its commitment in data/manifest.json")
            if held.get("canary") != dataset.CANARY:
                problems.append("held-out canary missing or changed")
            cs, rs = held["conversations"], held["references"]
    except (ValueError, KeyError, UnicodeDecodeError) as exc:
        raise IntegrityError(problems + [f"{split}: cannot be parsed ({type(exc).__name__})"])
    ids = [c.get("encounter_id") for c in cs]
    if len(cs) != len(rs) or any(c.get("encounter_id") != r.get("encounter_id") for c, r in zip(cs, rs)):
        problems.append(f"{split}: conversations and references are not aligned")
    if len(set(ids)) != len(ids):
        problems.append(f"{split}: duplicate encounter ids")
    if len(cs) != (man.get("counts") or {}).get(split):
        problems.append(f"{split}: {len(cs)} cases, manifest says {(man.get('counts') or {}).get(split)}")
    if sorted({r.get("family") for r in rs}) != sorted((man.get("families") or {}).get(split, [])):
        problems.append(f"{split}: case families differ from the manifest")
    for c, r in zip(cs, rs):
        bad = schema.check_conversation(c) + schema.check_reference(r, c)
        problems += [f"{split} {c.get('encounter_id')}: {x}" for x in bad[:3]]
    if problems:
        raise IntegrityError(problems)
    fp = {"split": split, "dataset_version": DATASET_VERSION, "reference_version": REFERENCE_VERSION,
          "manifest_sha256": man_sha, "files_sha256": dict(sorted(files.items())),
          "heldout_commitment_sha256": man.get("heldout_plaintext_commitment_sha256"),
          "case_count": len(cs), "case_ids_sha256": case_ids_sha256(ids)}
    return list(zip(cs, rs)), fp
