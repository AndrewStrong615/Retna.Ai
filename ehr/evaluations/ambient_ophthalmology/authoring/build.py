"""Build the dataset from the hand-written cases: `python3 authoring/build.py` (from the benchmark folder).

Writes data/dev/{conversations,references}.jsonl and data/heldout.sealed (held-out conversations + references, gzip +
base64: obfuscated so nobody reads them by accident, NOT encrypted), and data/manifest.json with sha256 of every file and
a commitment hash of the held-out plaintext. Held-out source lives in authoring/heldout.sealed (same encoding); edit it
with `python3 authoring/heldout_tool.py unpack` / `pack` (plaintext goes to a git-ignored folder)."""
import importlib.util
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import dsl  # noqa: E402
from ambient_eval import dataset  # noqa: E402


def load_sources():
    for p in sorted((HERE / "dev").glob("*.py")):
        _exec(p.read_text(encoding="utf-8"), str(p), split="dev")
    for name, src in dataset.read_sealed_sources(HERE / "heldout.sealed").items():
        _exec(src, "heldout/" + name, split="heldout")


def _exec(src, name, split):
    before = len(dsl.CASES)
    exec(compile(src, name, "exec"), {"__name__": "case_source"})
    for c in dsl.CASES[before:]:
        c["split"] = split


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
        built[c["split"]].append((conv, ref))
    dataset.write_all(built)
    print({k: len(v) for k, v in built.items()})


if __name__ == "__main__":
    main()
