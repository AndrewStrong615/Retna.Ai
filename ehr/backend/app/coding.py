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
import re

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


# The CDC's eye codes (coding_data/icd10cm-2026-eye.tsv, April 2026 release). Compared code by code with the CDC's release for October 2026: no eye code was
# added, removed or renamed, so the list holds until that release ends. Afterwards build_icd10.py must be run on the next one; until then codes are asked about.
ICD10_FROM, ICD10_TO = dt.date(2025, 10, 1), dt.date(2027, 9, 30)


@functools.cache
def _icd10() -> dict[str, str]:
    lines = (DIR / "icd10cm-2026-eye.tsv").read_text(encoding="utf-8").splitlines()
    return {code: name for code, name, _ in (line.split("\t") for line in lines)}


def icd10(dos: dt.date | None = None) -> dict[str, str]:
    """Diagnosis codes a claim of this day may carry, with their official names: the CDC's eye codes and the few others of the loaded set."""
    dos = dos or dt.date.today()
    return {**resource(dos)["icd10"], **(_icd10() if ICD10_FROM <= dos <= ICD10_TO else {})}


def eye(r: dict, d: dict) -> str:
    """The eye a claim diagnosis is about: what the code itself says (its official name) before the eye picked next to it,
    so a wrong pick cannot hide the right diagnosis. A known code that names no eye (diabetes): NA."""
    name = r["icd10"].get(d["code"])
    if name is None:
        return d.get("eye") or "NA"
    said = set(re.findall(r"\b(right|left|bilateral|both)\b", name.lower()))   # also "right lacrimal gland", "left upper eyelid"
    return "NA" if not said else "OD" if said == {"right"} else "OS" if said == {"left"} else "OU"


def all_authoritative() -> bool:
    try:
        return all(r["authoritative"] for r in _sets(os.environ.get("CODING_RESOURCES", "demo")))
    except RuntimeError:
        return False


def label(r: dict) -> str:
    return r["version"] + ("" if r["authoritative"] else " (demo subset, not authoritative)")
