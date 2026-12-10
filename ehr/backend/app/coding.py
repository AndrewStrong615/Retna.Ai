"""Versioned coding resources (visit codes, lateral procedures, NCCI pairs, fees, ICD-10 list), chosen by the
date of service. CODING_RESOURCES names the set; only "demo" ships here, and it says so on every claim.

A rule set is data, not code, so a licensed, current set (CMS NCCI quarterly files, AMA CPT, CDC ICD-10-CM, the
clinic's fee schedule, payer rules) can replace it without touching the checks. The LLM only suggests codes:
check() is what decides, and a biller still approves anything flagged.
"""
import datetime as dt
import functools
import json
import os
import pathlib

DIR = pathlib.Path(__file__).resolve().parent / "coding_data"


@functools.cache
def _sets(name: str) -> list[dict]:
    out = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(DIR.glob(f"{name}-*.json"))]
    if not out:
        raise RuntimeError(f"no coding resources named {name!r} in {DIR}")
    return out


def resource(dos: dt.date | None = None) -> dict:
    """The set in force on the date of service (default today). Raises if none covers it: never guess."""
    from . import config
    dos = dos or dt.date.today()
    try:
        sets = _sets(os.environ.get("CODING_RESOURCES", "demo"))
    except RuntimeError as exc:
        raise LookupError(str(exc))
    for r in sets:
        if dt.date.fromisoformat(r["effective_from"]) <= dos <= dt.date.fromisoformat(r["effective_to"]):
            if config.mode() == "production" and not r["authoritative"]:   # second lock behind config.problems
                raise LookupError(f"{r['version']} is not authoritative and is refused in production")
            return r
    raise LookupError(f"no coding resource covers date of service {dos}")


def all_authoritative() -> bool:
    try:
        return all(r["authoritative"] for r in _sets(os.environ.get("CODING_RESOURCES", "demo")))
    except RuntimeError:
        return False


def label(r: dict) -> str:
    return r["version"] + ("" if r["authoritative"] else " (demo subset, not authoritative)")
