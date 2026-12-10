"""Load ehr/backend/.env (if present) into the environment before any module reads it.

Hand-written so it works the same in PowerShell, Command Prompt and bash (no `set -a`, no extra package).
Variables already set in the shell win over the file.
"""
import os
import pathlib

_env = pathlib.Path(__file__).resolve().parent.parent / ".env"
if _env.is_file():
    for line in _env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
