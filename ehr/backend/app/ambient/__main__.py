"""CLI: python -m app.ambient <command>

  process <input.json> [--out draft.json]   offline input 1.0|1.1 -> draft 1.1 (simulated unless AMBIENT_PROVIDER=anthropic)
  schema                                    rewrite schema/input-1.2.json and schema/output-1.2.json
  bench [--repeat N]                        timing on the synthetic conversations (simulated extractor)
  cost [--model M]                          provider token/cost estimate for the synthetic conversations (no call made)
"""
import argparse
import json
import pathlib
import sys

from .contracts import AmbientDraft, IdentityResolution, TranscriptInput
from .extractors import default_extractor
from .session import process

HERE = pathlib.Path(__file__).parent


def write_schema():
    d = HERE / "schema"
    d.mkdir(exist_ok=True)
    for name, model in (("input-1.2.json", TranscriptInput), ("output-1.2.json", AmbientDraft),
                        ("identity-resolution-1.2.json", IdentityResolution)):
        (d / name).write_text(json.dumps(model.model_json_schema(), indent=2, sort_keys=True) + "\n")
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m app.ambient")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("process"); p.add_argument("input"); p.add_argument("--out")
    sub.add_parser("schema")
    b = sub.add_parser("bench"); b.add_argument("--repeat", type=int, default=20)
    c = sub.add_parser("cost"); c.add_argument("--model", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "process":
        raw = json.loads(pathlib.Path(a.input).read_text())
        if "schema_version" not in raw and isinstance(raw.get("input"), dict):
            raw = raw["input"]          # a test conversation file: {"topic", "input", "expect"}
        inp = TranscriptInput(**raw)
        out = process(inp, default_extractor()).model_dump_json(indent=2)
        if a.out:
            pathlib.Path(a.out).write_text(out)
        else:
            sys.stdout.write(out + "\n")
    elif a.cmd == "schema":
        print(write_schema())
    elif a.cmd == "bench":
        from .bench import bench
        print(json.dumps(bench(a.repeat), indent=2))
    elif a.cmd == "cost":
        from .bench import cost
        print(json.dumps(cost(a.model), indent=2))


if __name__ == "__main__":
    main()
