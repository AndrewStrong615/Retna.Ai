"""Loading, writing, sealing and integrity checks of the benchmark data.

Splits: `dev` (readable, for anyone developing an ambient implementation) and `heldout` (sealed: gzip + base64 with a
warning header, so it is not read or indexed by accident; this is obfuscation, not encryption, see docs/INTEGRITY.md).
A case family (variants of one scenario) never crosses splits, and a near-duplicate check runs across splits."""
import base64
import gzip
import hashlib
import json
import pathlib
import re

from . import DATASET_VERSION, REFERENCE_VERSION, SCORING_VERSION, schema

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
HEADER = ("AMBIENT-HELDOUT-SEALED v1. Held-out benchmark material. Do not decode, read, paste into prompts or train on it "
          "while developing an ambient conversation implementation. Score it only through `python -m ambient_eval run "
          "--split heldout`. See docs/INTEGRITY.md.\n")
CANARY = "AMBIENT-OPH-HELDOUT-CANARY-4207f473-052e-45df-b7a8-70d293803749"


def _canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def seal(obj) -> str:
    return HEADER + base64.b64encode(gzip.compress(_canon(obj), mtime=0)).decode("ascii") + "\n"


def unseal(text: str):
    if not text.startswith("AMBIENT-HELDOUT-SEALED v1"):
        raise ValueError("not a sealed held-out file")
    body = text.split("\n", 1)[1].strip()
    return json.loads(gzip.decompress(base64.b64decode(body)).decode("utf-8"))


def read_sealed_sources(path: pathlib.Path) -> dict:
    """Held-out case SOURCES (python, written with authoring/dsl.py) stored sealed: {file name: source text}."""
    if not path.exists():
        return {}
    return unseal(path.read_text(encoding="utf-8"))["sources"]


def write_all(built: dict):
    """built = {"dev": [(conv, ref)], "heldout": [(conv, ref)]} -> data/ files + manifest."""
    (DATA / "dev").mkdir(parents=True, exist_ok=True)
    files = {}
    convs = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c, _ in built["dev"])
    refs = "".join(json.dumps(r, ensure_ascii=False) + "\n" for _, r in built["dev"])
    (DATA / "dev" / "conversations.jsonl").write_text(convs, encoding="utf-8")
    (DATA / "dev" / "references.jsonl").write_text(refs, encoding="utf-8")
    files["dev/conversations.jsonl"] = sha256_bytes(convs.encode("utf-8"))
    files["dev/references.jsonl"] = sha256_bytes(refs.encode("utf-8"))
    held = {"canary": CANARY, "conversations": [c for c, _ in built["heldout"]], "references": [r for _, r in built["heldout"]]}
    sealed = seal(held)
    (DATA / "heldout.sealed").write_text(sealed, encoding="utf-8")
    files["heldout.sealed"] = sha256_bytes(sealed.encode("utf-8"))
    man = {
        "dataset_version": DATASET_VERSION, "reference_version": REFERENCE_VERSION, "scoring_version": SCORING_VERSION,
        "synthetic": True, "review_status": "synthetic, pending qualified clinical review",
        "counts": {k: len(v) for k, v in built.items()},
        "families": {k: sorted({r["family"] for _, r in v}) for k, v in built.items()},
        "files_sha256": files,
        "heldout_plaintext_commitment_sha256": sha256_bytes(_canon(held)),
        "note": "Changing any case changes these hashes: bump DATASET_VERSION / REFERENCE_VERSION (docs/INTEGRITY.md).",
    }
    (DATA / "manifest.json").write_text(json.dumps(man, indent=1) + "\n", encoding="utf-8")


def manifest() -> dict:
    return json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))


def load(split: str) -> list[tuple[dict, dict]]:
    if split == "dev":
        cs = [json.loads(x) for x in (DATA / "dev" / "conversations.jsonl").read_text(encoding="utf-8").splitlines() if x]
        rs = [json.loads(x) for x in (DATA / "dev" / "references.jsonl").read_text(encoding="utf-8").splitlines() if x]
    elif split == "heldout":
        h = unseal((DATA / "heldout.sealed").read_text(encoding="utf-8"))
        cs, rs = h["conversations"], h["references"]
    else:
        raise ValueError("split must be dev or heldout")
    if len(cs) != len(rs) or any(c["encounter_id"] != r["encounter_id"] for c, r in zip(cs, rs)):
        raise ValueError(f"{split}: conversations and references are not aligned")
    return list(zip(cs, rs))


def file_hashes_ok() -> list[str]:
    man, bad = manifest(), []
    for rel, want in man["files_sha256"].items():
        got = sha256_bytes((DATA / rel).read_bytes())
        if got != want:
            bad.append(f"{rel}: sha256 differs from data/manifest.json (rebuild and bump versions)")
    return bad


# ---------------------------------------------------------------- integrity

def _shingles(conv: dict, n: int = 4) -> set:
    words = re.findall(r"[a-z0-9']+", " ".join(s["text"] for s in conv["segments"] if s["final"]).lower())
    return {" ".join(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


NEAR_DUP_CROSS = 0.20    # max word-4-gram Jaccard between any dev and any held-out conversation
NEAR_DUP_WITHIN = 0.35   # max between two conversations of the same split and different families

REQUIRED_FEATURES = ["multi_speaker", "interruption", "physician_correction", "irrelevant_talk", "medication_uncertainty",
                     "different_eyes", "historical_procedure", "ambiguous_language", "missing_information",
                     "negated_symptoms", "plan_change", "declined_procedure", "family_history",
                     "wrong_eye_correction", "reversed_medication", "historical_as_present", "missing_exam",
                     "misattribution_risk", "outdated_information", "contradictory_findings", "interrupted_statement",
                     "manipulation_attempt", "assumed_normal_risk"]


def integrity(dev, held) -> list[str]:
    """Problems that make the benchmark invalid (empty = fine)."""
    errs = []
    for split, rows in (("dev", dev), ("heldout", held)):
        for c, r in rows:
            errs += [f"{split} {c.get('encounter_id')}: {x}" for x in schema.check_conversation(c)]
            errs += [f"{split} {c.get('encounter_id')}: {x}" for x in schema.check_reference(r, c)]
    fam_d, fam_h = {r["family"] for _, r in dev}, {r["family"] for _, r in held}
    for f in sorted(fam_d & fam_h):
        errs.append(f"family {f} appears in both splits")
    ids = [c["encounter_id"] for c, _ in dev + held]
    if len(ids) != len(set(ids)):
        errs.append("duplicate encounter ids")
    sh = {c["encounter_id"]: _shingles(c) for c, _ in dev + held}
    fam = {r["encounter_id"]: r["family"] for _, r in dev + held}
    for cd, _ in dev:
        for ch, _ in held:
            j = jaccard(sh[cd["encounter_id"]], sh[ch["encounter_id"]])
            if j > NEAR_DUP_CROSS:
                errs.append(f"near-duplicate across splits: {cd['encounter_id']} ~ {ch['encounter_id']} ({j:.2f})")
    for rows in (dev, held):
        for i, (a, _) in enumerate(rows):
            for b, _ in rows[i + 1:]:
                if fam[a["encounter_id"]] == fam[b["encounter_id"]]:
                    continue
                j = jaccard(sh[a["encounter_id"]], sh[b["encounter_id"]])
                if j > NEAR_DUP_WITHIN:
                    errs.append(f"near-duplicate within split: {a['encounter_id']} ~ {b['encounter_id']} ({j:.2f})")
    for split, rows, need in (("dev", dev, 2), ("heldout", held, 1)):
        have = {}
        for _, r in rows:
            for f in r["features"]:
                have[f] = have.get(f, 0) + 1
        for f in REQUIRED_FEATURES:
            if have.get(f, 0) < need:
                errs.append(f"{split}: feature {f} appears {have.get(f, 0)} times, need >= {need}")
        specs = {r["specialty"] for _, r in rows}
        for s in schema.SPECIALTIES:
            if s not in specs:
                errs.append(f"{split}: no {s} case")
    return errs


def max_similarities(dev, held) -> dict:
    sh = {c["encounter_id"]: _shingles(c) for c, _ in dev + held}
    cross = max((jaccard(sh[a["encounter_id"]], sh[b["encounter_id"]]) for a, _ in dev for b, _ in held), default=0)
    within = 0.0
    for rows in (dev, held):
        for i, (a, ra) in enumerate(rows):
            for b, rb in rows[i + 1:]:
                if ra["family"] != rb["family"]:
                    within = max(within, jaccard(sh[a["encounter_id"]], sh[b["encounter_id"]]))
    return {"max_cross_split_jaccard": round(cross, 3), "max_within_split_jaccard": round(within, 3)}
