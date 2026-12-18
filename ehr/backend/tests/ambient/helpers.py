"""Shared helpers for the ambient tests. Synthetic data only; no database, no network, no paid call."""
import json
import pathlib

from app.ambient.contracts import TranscriptInput

CONV = pathlib.Path(__file__).parent / "conversations"


def conversations():
    return sorted(CONV.glob("*.json"))


def load(path):
    body = json.loads(pathlib.Path(path).read_text())
    return TranscriptInput(**body["input"]), body["expect"], body


def fact_matches(f, want: dict) -> bool:
    for k, v in want.items():
        if k == "value_contains":
            if v.lower() not in (f.value or "").lower():
                return False
        elif k == "notes_contains":
            if not any(v.lower() in n.lower() for n in f.notes):
                return False
        elif k == "med_action":
            if not f.medication or f.medication.action != v:
                return False
        elif getattr(f, k) != v:
            return False
    return True


def all_issues(d):
    return d.uncertainties + d.contradictions + d.omissions + d.attribution + d.physician_entered_kept
