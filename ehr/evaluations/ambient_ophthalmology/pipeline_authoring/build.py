"""Build the pipeline dataset: `python3 -B pipeline_authoring/build.py` (from the benchmark folder).

Writes pipeline_data/dev/{conversations,references,audio_plan}.jsonl, pipeline_data/heldout.sealed (held-out
conversations + references + audio plans, gzip + base64 with a warning header: obfuscated, NOT encrypted) and
pipeline_data/manifest.json (sha256 of every file + a commitment hash of the held-out plaintext).
Held-out SOURCES live sealed in pipeline_authoring/heldout.sealed; edit them only with
`python3 -B pipeline_authoring/heldout_tool.py unpack|pack` (plaintext goes to a git-ignored folder)."""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import pdsl  # noqa: E402
from pdsl import dsl  # noqa: E402
from pipeline_eval import dataset  # noqa: E402


def load_sources():
    for p in sorted((HERE / "dev").glob("*.py")):
        _exec(p.read_text(encoding="utf-8"), str(p), "dev")
    for name, src in dataset.read_sealed_sources(HERE / "heldout.sealed").items():
        _exec(src, "heldout/" + name, "heldout")


def _exec(src, name, split):
    before = len(dsl.CASES)
    exec(compile(src, name, "exec"), {"__name__": "case_source"})
    for c in dsl.CASES[before:]:
        c["split"] = split


def omission_class(f: dict) -> dict:
    """Clinically important vs minor omission, fixed by the author through `significance` / `critical`
    (docs/PIPELINE.md): important = would change care, safety or billing if missing from the note."""
    if f["critical"]:
        return {"class": "important", "why": "critical fact (wrong or missing changes treatment or safety)"}
    if f["significance"] == "high":
        return {"class": "important", "why": f"high-significance {f['category']}"}
    return {"class": "minor", "why": f"normal-significance {f['category']} detail"}


def audio_plan(c: dict, conv: dict) -> dict:
    a = c["audio"]
    voices = dict(pdsl.DEFAULT_VOICES, **a.get("voices", {}))
    return {"encounter_id": c["id"], "noise": a["noise"], "seed": sum(map(ord, c["id"])),
            "segments": [{"id": s["id"], "speaker": s["speaker"], "voice": voices[s["speaker"]],
                          "overlap": bool(ln[2].get("overlap")) if len(ln) > 2 else False}
                         for s, ln in zip(conv["segments"], c["segments"]) if s["final"]]}


def main():
    load_sources()
    built = {"dev": [], "heldout": []}
    seen = set()
    for c in dsl.CASES:
        if c["id"] in seen:
            raise SystemExit(f"duplicate case id {c['id']}")
        seen.add(c["id"])
        conv, ref = dsl.build(c)
        ref["split"] = c["split"]
        ref["suite"] = "pipeline"
        for f in ref["facts"]:
            f["omission_class"] = omission_class(f)
        built[c["split"]].append((conv, ref, audio_plan(c, conv)))
    dataset.write_all(built)
    print({k: len(v) for k, v in built.items()})


if __name__ == "__main__":
    main()
