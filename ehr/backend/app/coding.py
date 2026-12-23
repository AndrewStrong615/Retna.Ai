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


# General diagnoses that eye claims carry next to the eye's own (names from the CDC's list, October 2026 release). Known here so that they do not hold a claim; the
# diagnosis search does not offer them. Any other one is asked about.
GENERAL = {
    "E78.5": "Hyperlipidemia, unspecified", "Z79.01": "Long term (current) use of anticoagulants", "Z79.02": "Long term (current) use of antithrombotics/antiplatelets", "D35.2": "Benign neoplasm of pituitary gland",
    "I63.9": "Cerebral infarction, unspecified", "I48.91": "Unspecified atrial fibrillation", "I65.21": "Occlusion and stenosis of right carotid artery", "I65.22": "Occlusion and stenosis of left carotid artery",
    "I65.23": "Occlusion and stenosis of bilateral carotid arteries", "I65.29": "Occlusion and stenosis of unspecified carotid artery",
    "I25.10": "Atherosclerotic heart disease of native coronary artery without angina pectoris", "G43.909": "Migraine, unspecified, not intractable, without status migrainosus", "L40.9": "Psoriasis, unspecified",
    "L20.9": "Atopic dermatitis, unspecified", "D57.00": "Hb-SS disease with crisis, unspecified", "D57.1": "Sickle-cell disease without crisis", "B20": "Human immunodeficiency virus [HIV] disease",
    "A52.71": "Late syphilitic oculopathy", "T50.905A": "Adverse effect of unspecified drugs, medicaments and biological substances, initial encounter", "R94.111": "Abnormal electroretinogram [ERG]",
    "Z87.891": "Personal history of nicotine dependence", "E03.9": "Hypothyroidism, unspecified", "M32.9": "Systemic lupus erythematosus, unspecified", "F17.200": "Nicotine dependence, unspecified, uncomplicated",
    "F17.210": "Nicotine dependence, cigarettes, uncomplicated", "J45.909": "Unspecified asthma, uncomplicated", "J44.9": "Chronic obstructive pulmonary disease, unspecified", "N18.9": "Chronic kidney disease, unspecified",
    "K21.9": "Gastro-esophageal reflux disease without esophagitis", "E05.90": "Thyrotoxicosis, unspecified without thyrotoxic crisis or storm", "E05.00": "Thyrotoxicosis with diffuse goiter without thyrotoxic crisis or storm",
    "Z79.85": "Long-term (current) use of injectable non-insulin antidiabetic drugs", "Z79.52": "Long term (current) use of systemic steroids", "Z79.82": "Long term (current) use of aspirin",
    "Z82.1": "Family history of blindness and visual loss", "M31.6": "Other giant cell arteritis", "I95.9": "Hypotension, unspecified", "G47.33": "Obstructive sleep apnea (adult) (pediatric)", "R73.03": "Prediabetes",
    "H54.7": "Unspecified visual loss", "R42": "Dizziness and giddiness", "Z88.2": "Allergy status to sulfonamides", "Z88.0": "Allergy status to penicillin", "G45.9": "Transient cerebral ischemic attack, unspecified",
    "G20.A1": "Parkinson's disease without dyskinesia, without mention of fluctuations",
}


@functools.cache
def _icd10() -> dict[str, str]:
    lines = (DIR / "icd10cm-2026-eye.tsv").read_text(encoding="utf-8").splitlines()
    return {**GENERAL, **{code: name for code, name, _ in (line.split("\t") for line in lines)}}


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
