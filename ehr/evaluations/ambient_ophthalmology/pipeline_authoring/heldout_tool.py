"""Pack or unpack the held-out case SOURCES (pipeline_authoring/heldout.sealed <-> pipeline_authoring/_heldout_plain/, git-ignored).

    python3 pipeline_authoring/heldout_tool.py unpack   # writes _heldout_plain/*.py to edit (never commit that folder)
    python3 pipeline_authoring/heldout_tool.py pack     # seals them back into heldout.sealed, then run pipeline_authoring/build.py

Only a benchmark maintainer who is NOT developing an ambient implementation should do this (docs/INTEGRITY.md)."""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pipeline_eval import dataset  # noqa: E402

PLAIN = HERE / "_heldout_plain"
SEALED = HERE / "heldout.sealed"


def main(cmd):
    if cmd == "pack":
        srcs = {p.name: p.read_text(encoding="utf-8") for p in sorted(PLAIN.glob("*.py"))}
        if not srcs:
            raise SystemExit("nothing to pack in " + str(PLAIN))
        SEALED.write_text(dataset.seal({"canary": dataset.CANARY, "sources": srcs}), encoding="utf-8")
        print("sealed", len(srcs), "files into", SEALED)
    elif cmd == "unpack":
        PLAIN.mkdir(exist_ok=True)
        for name, src in dataset.read_sealed_sources(SEALED).items():
            (PLAIN / name).write_text(src, encoding="utf-8")
        print("unpacked into", PLAIN, "(git-ignored; do not commit)")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
