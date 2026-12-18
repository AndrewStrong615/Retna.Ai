"""Maintainers only: rewrite the pins in ambient_eval/__init__.py after an INTENDED change to the data manifest, the
backend manifest or the scoring sources. The change, the new pins and the version bump must go in the same reviewed
commit (docs/INTEGRITY.md). Prints what changed; never run it to make a refused run pass."""
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ambient_eval import integrity  # noqa: E402

pins = {"MANIFEST_SHA256": hashlib.sha256((ROOT / "data/manifest.json").read_bytes()).hexdigest(),
        "BACKEND_MANIFEST_SHA256": hashlib.sha256((ROOT / "data/backend_manifest.json").read_bytes()).hexdigest(),
        "SCORING_SOURCES_SHA256": integrity.scoring_sources_sha256()}
init = ROOT / "ambient_eval/__init__.py"
text = init.read_text(encoding="utf-8")
for k, v in pins.items():
    old = re.search(rf'^{k} = "([^"]*)"', text, re.M).group(1)
    if old != v:
        print(f"{k}: {old[:12]}... -> {v[:12]}...")
    text = re.sub(rf'^{k} = "[^"]*"', f'{k} = "{v}"', text, flags=re.M)
init.write_text(text, encoding="utf-8")
