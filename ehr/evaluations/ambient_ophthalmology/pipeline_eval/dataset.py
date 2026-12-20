"""Pipeline cases: load, write, seal, verify (same sealing scheme as ambient_eval/dataset.py, its own canary).

Splits: dev (readable) and heldout (sealed: obfuscated so nobody reads or tunes on it by accident; NOT encrypted).
Production logic must never be tuned against the held-out split; this suite only measures it (docs/PIPELINE.md)."""
import base64
import gzip
import hashlib
import json
import pathlib

from ambient_eval import dataset as base_dataset
from ambient_eval import schema

from . import PIPELINE_DATASET_VERSION

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "pipeline_data"
HEADER = ("PIPELINE-HELDOUT-SEALED v1. Held-out pipeline benchmark material. Do not decode, read, paste into prompts or "
          "tune on it. Score it only through `python -m pipeline_eval run --split heldout`. See docs/PIPELINE.md.\n")
CANARY = "PIPELINE-OPH-HELDOUT-CANARY-9c1e2b54-6f0d-4f6a-a3d2-55b0e1c7d418"

# Conversation traits the pipeline suite must cover (the user's list), with the minimum number of cases per split.
REQUIRED = {"multi_speaker": (6, 3), "interruption": (3, 2), "accent": (4, 2), "background_noise": (4, 2),
            "different_eyes": (6, 3), "negated_symptoms": (5, 3), "medication_change": (5, 3),
            "numeric_measurement": (5, 3), "historical_finding": (4, 2), "hypothetical_treatment": (4, 2),
            "explicit_correction": (4, 2)}


def _canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def seal(obj) -> str:
    return HEADER + base64.b64encode(gzip.compress(_canon(obj), mtime=0)).decode("ascii") + "\n"


def unseal(text: str):
    if not text.startswith("PIPELINE-HELDOUT-SEALED v1"):
        raise ValueError("not a sealed pipeline held-out file")
    return json.loads(gzip.decompress(base64.b64decode(text.split("\n", 1)[1].strip())).decode("utf-8"))


def read_sealed_sources(path: pathlib.Path) -> dict:
    return unseal(path.read_text(encoding="utf-8"))["sources"] if path.exists() else {}


def _jsonl(rows) -> str:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def write_all(built: dict):
    """built = {"dev": [(conv, ref, audio)], "heldout": [...]} -> pipeline_data/ + manifest.json."""
    (DATA / "dev").mkdir(parents=True, exist_ok=True)
    files = {}
    for name, idx in (("conversations", 0), ("references", 1), ("audio_plan", 2)):
        txt = _jsonl(t[idx] for t in built["dev"])
        (DATA / "dev" / f"{name}.jsonl").write_text(txt, encoding="utf-8")
        files[f"dev/{name}.jsonl"] = sha256_bytes(txt.encode("utf-8"))
    held = {"canary": CANARY, "conversations": [t[0] for t in built["heldout"]],
            "references": [t[1] for t in built["heldout"]], "audio_plan": [t[2] for t in built["heldout"]]}
    sealed = seal(held)
    (DATA / "heldout.sealed").write_text(sealed, encoding="utf-8")
    files["heldout.sealed"] = sha256_bytes(sealed.encode("utf-8"))
    man = {"suite": "pipeline", "dataset_version": PIPELINE_DATASET_VERSION, "synthetic": True,
           "review_status": "synthetic, pending qualified clinical review",
           "counts": {k: len(v) for k, v in built.items()},
           "families": {k: sorted({t[1]["family"] for t in v}) for k, v in built.items()},
           "files_sha256": files, "heldout_plaintext_commitment_sha256": sha256_bytes(_canon(held))}
    (DATA / "manifest.json").write_text(json.dumps(man, indent=1) + "\n", encoding="utf-8")


def manifest() -> dict:
    return json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))


def load(split: str) -> list[tuple[dict, dict, dict]]:
    if split == "dev":
        rd = lambda n: [json.loads(x) for x in (DATA / "dev" / f"{n}.jsonl").read_text(encoding="utf-8").splitlines() if x]  # noqa: E731
        cs, rs, aus = rd("conversations"), rd("references"), rd("audio_plan")
    elif split == "heldout":
        h = unseal((DATA / "heldout.sealed").read_text(encoding="utf-8"))
        cs, rs, aus = h["conversations"], h["references"], h["audio_plan"]
    else:
        raise ValueError("split must be dev or heldout")
    if not (len(cs) == len(rs) == len(aus)) or any(not (c["encounter_id"] == r["encounter_id"] == a["encounter_id"])
                                                    for c, r, a in zip(cs, rs, aus)):
        raise ValueError(f"{split}: conversations, references and audio plans are not aligned")
    return list(zip(cs, rs, aus))


def verify() -> list[str]:
    """Every problem that makes the pipeline suite invalid (empty = fine). Run before every evaluation."""
    errs = []
    try:
        man = manifest()
    except FileNotFoundError:
        return ["pipeline_data/manifest.json missing: run pipeline_authoring/build.py"]
    for rel, want in man["files_sha256"].items():
        p = DATA / rel
        if not p.exists() or sha256_bytes(p.read_bytes()) != want:
            errs.append(f"pipeline_data/{rel}: missing or sha256 differs from manifest (rebuild and bump the version)")
    if man.get("dataset_version") != PIPELINE_DATASET_VERSION:
        errs.append("manifest dataset_version differs from pipeline_eval.PIPELINE_DATASET_VERSION")
    if errs:
        return errs
    dev, held = load("dev"), load("heldout")
    h = unseal((DATA / "heldout.sealed").read_text(encoding="utf-8"))
    if h.get("canary") != CANARY or sha256_bytes(_canon(h)) != man["heldout_plaintext_commitment_sha256"]:
        errs.append("held-out commitment or canary mismatch")
    for split, rows in (("dev", dev), ("heldout", held)):
        for c, r, a in rows:
            eid = c["encounter_id"]
            errs += [f"{split} {eid}: {x}" for x in schema.check_conversation(c) + schema.check_reference(r, c)]
            if r.get("suite") != "pipeline" or not r.get("synthetic"):
                errs.append(f"{split} {eid}: not marked as a synthetic pipeline case")
            if any("omission_class" not in f for f in r["facts"]):
                errs.append(f"{split} {eid}: fact without omission_class")
            if {s["id"] for s in a["segments"]} != {s["id"] for s in c["segments"] if s["final"]}:
                errs.append(f"{split} {eid}: audio plan does not cover exactly the final segments")
    fam_d, fam_h = {r["family"] for _, r, _ in dev}, {r["family"] for _, r, _ in held}
    errs += [f"family {f} appears in both splits" for f in sorted(fam_d & fam_h)]
    ids = [c["encounter_id"] for c, _, _ in dev + held]
    if len(ids) != len(set(ids)):
        errs.append("duplicate encounter ids")
    for split, rows, k in (("dev", dev, 0), ("heldout", held, 1)):
        have = {}
        for _, r, _ in rows:
            for f in r["features"]:
                have[f] = have.get(f, 0) + 1
        for f, mins in REQUIRED.items():
            if have.get(f, 0) < mins[k]:
                errs.append(f"{split}: feature {f} in {have.get(f, 0)} cases, need >= {mins[k]}")
        cx = {r["complexity"] for _, r, _ in rows}
        if not {"routine", "complex"} <= cx:
            errs.append(f"{split}: needs both routine and complex visits")
    errs += independence_problems(dev, held)
    return errs


# Independence from the frozen conversation benchmark: no pipeline case may be a near-copy of one of its 110
# conversations (word 4-gram Jaccard, computed without printing any text), and dev/held-out must not overlap.
CROSS_SUITE_MAX = 0.20
CROSS_SPLIT_MAX = 0.20


def independence_problems(dev, held) -> list[str]:
    errs = []
    sh = lambda c: base_dataset._shingles(c)  # noqa: E731
    try:
        frozen = [c for c, _ in base_dataset.load("dev")] + [c for c, _ in base_dataset.load("heldout")]
    except Exception as exc:   # the frozen benchmark must be present: this suite extends it
        return [f"cannot read the frozen conversation benchmark: {exc}"]
    fs = [sh(c) for c in frozen]
    for c, _, _ in dev + held:
        s = sh(c)
        worst = max((base_dataset.jaccard(s, f) for f in fs), default=0)
        if worst > CROSS_SUITE_MAX:
            errs.append(f"{c['encounter_id']}: near-copy of a frozen benchmark conversation (Jaccard {worst:.2f})")
    for a, _, _ in dev:
        for b, _, _ in held:
            j = base_dataset.jaccard(sh(a), sh(b))
            if j > CROSS_SPLIT_MAX:
                errs.append(f"near-duplicate across pipeline splits: {a['encounter_id']} ~ {b['encounter_id']} ({j:.2f})")
    return errs


def similarity_summary(dev, held) -> dict:
    frozen = [c for c, _ in base_dataset.load("dev")] + [c for c, _ in base_dataset.load("heldout")]
    fs = [base_dataset._shingles(c) for c in frozen]
    mine = [base_dataset._shingles(c) for c, _, _ in dev + held]
    return {"max_jaccard_vs_frozen_benchmark": round(max(base_dataset.jaccard(a, b) for a in mine for b in fs), 3),
            "max_jaccard_dev_vs_heldout": round(max((base_dataset.jaccard(base_dataset._shingles(a), base_dataset._shingles(b))
                                                     for a, _, _ in dev for b, _, _ in held), default=0), 3)}
