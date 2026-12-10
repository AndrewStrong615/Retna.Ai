"""Dictation -> structured exam + billing codes.

Two providers behind one function, chosen by SCRIBE_PROVIDER:
- "mock" (default): a small keyword parser, offline, for demos and tests.
- "anthropic": Claude via structured outputs (the reply must validate against ScribeResult).
Only de-identified text and the technician's numbers are ever passed in (see deid.py).
Whatever the provider returns, check() re-applies the coding rules in code, because a
model's billing output is a suggestion until the provider signs it.
"""
import os
import re
from typing import Literal

from pydantic import BaseModel

PROMPT = """You are an expert Ophthalmic Scribe and Certified Medical Coder (COA/CPC). 
Your task is to convert raw, unstructured physician dictation into a strictly validated JSON object containing the clinical findings and billing codes.

RULES:
1. OD = Right Eye, OS = Left Eye, OU = Both Eyes. Map findings to the correct lateral fields.
2. If a specific anatomical structure is not mentioned, return null. Do not hallucinate normal findings.
3. Billing - Visit Code: Choose the highest appropriate E/M (992xx) or Eye Code (920xx) based on the number of elements examined.
4. Billing - Procedures: Extract any minor procedures (e.g., Intravitreal injections 67028, lasers). You MUST append the correct -RT or -LT modifier based on the dictation.
5. Billing - Diagnostics: Extract any imaging mentioned (e.g., OCT Retina 92134, Fundus Photo 92250) and flag mutually exclusive NCCI edits.

Return ONLY the JSON matching the Pydantic schema provided."""

MODEL = os.environ.get("SCRIBE_MODEL", "claude-sonnet-5-5")
EXAM = ["lids", "conjunctiva", "cornea", "anterior_chamber", "lens", "macula", "optic_nerve", "periphery"]


class Exam(BaseModel):
    lids_od: str | None = None
    lids_os: str | None = None
    conjunctiva_od: str | None = None
    conjunctiva_os: str | None = None
    cornea_od: str | None = None
    cornea_os: str | None = None
    anterior_chamber_od: str | None = None
    anterior_chamber_os: str | None = None
    lens_od: str | None = None
    lens_os: str | None = None
    macula_od: str | None = None
    macula_os: str | None = None
    optic_nerve_od: str | None = None
    optic_nerve_os: str | None = None
    periphery_od: str | None = None
    periphery_os: str | None = None
    assessment_text: str | None = None
    plan_text: str | None = None


class Code(BaseModel):
    code: str
    description: str
    modifiers: list[str]          # e.g. ["RT"], ["LT"], ["50"]; empty for codes without laterality


class Diagnosis(BaseModel):
    code: str                     # ICD-10-CM
    description: str
    eye: Literal["OD", "OS", "OU", "NA"]


class Billing(BaseModel):
    visit_code: Code
    procedures: list[Code]
    diagnostics: list[Code]
    icd10_codes: list[Diagnosis]
    ncci_flags: list[str]


class ScribeResult(BaseModel):
    findings: Exam
    billing: Billing


# ---------- deterministic checks (applied to every provider's output) ----------

VISIT_CODES = {"92002", "92004", "92012", "92014", "99202", "99203", "99204", "99205",
               "99212", "99213", "99214", "99215"}
LATERAL_PROCEDURES = {"67028", "67210", "67228", "66821", "65855", "68200"}
# Demo subset of NCCI pairs that come up in eye clinics; not the full CMS table.
NCCI_PAIRS = {frozenset({"92134", "92250"}): "92134 (OCT retina) + 92250 (fundus photo) same day: NCCI pair, "
                                               "usually only one is paid",
              frozenset({"92133", "92134"}): "92133 (OCT nerve) + 92134 (OCT retina) same day: mutually exclusive"}
DEMO_FEES = {"92002": 120, "92004": 210, "92012": 110, "92014": 165, "99202": 75, "99203": 115,
             "99204": 170, "99205": 225, "99212": 60, "99213": 95, "99214": 135, "99215": 185,
             "67028": 110, "67210": 520, "67228": 560, "66821": 310, "92134": 45, "92133": 42, "92250": 60}


def check(billing: Billing) -> list[str]:
    """Problems that must be fixed before signing; also fills in NCCI flags the model missed."""
    problems = []
    if not billing.icd10_codes:
        problems.append("at least one ICD-10 diagnosis is needed to bill (dictate an assessment)")
    if billing.visit_code.code not in VISIT_CODES:
        problems.append(f"visit code {billing.visit_code.code} is not an eye (920xx) or E/M (992xx) code")
    for p in billing.procedures:
        side = {"RT", "LT", "50"} & set(p.modifiers)
        if p.code in LATERAL_PROCEDURES and len(side) != 1:
            problems.append(f"procedure {p.code} needs exactly one of -RT / -LT / -50")
    codes = {c.code for c in billing.procedures + billing.diagnostics}
    for pair, msg in NCCI_PAIRS.items():
        if pair <= codes and msg not in billing.ncci_flags:
            billing.ncci_flags.append(msg)
    return problems


def total_charges(billing: Billing) -> float:
    return float(sum(DEMO_FEES.get(c.code, 0)
                     for c in [billing.visit_code] + billing.procedures + billing.diagnostics))


# ---------- providers ----------

def structure(text: str, baseline: dict) -> ScribeResult:
    if os.environ.get("SCRIBE_PROVIDER", "mock") == "anthropic":
        return _claude(text, baseline)
    return _mock(text)


def _claude(text, baseline):
    import anthropic  # only needed for this provider

    client = anthropic.Anthropic()
    response = client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        system=PROMPT,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",       # a declined request is retried server-side on Anthropic's fallback model
        output_format=ScribeResult,
        messages=[{"role": "user", "content":
                   f"Technician baseline (already recorded, do not repeat in findings): {baseline}\n\n"
                   f"Physician dictation (de-identified):\n{text}"}],
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError(f"scribe model returned no result (stop_reason={response.stop_reason})")
    return response.parsed_output


SYNONYMS = {"lids": r"lids?|lashes", "conjunctiva": r"conj(?:unctiva)?|sclera", "cornea": r"cornea|k\b",
            "anterior_chamber": r"a/?c\b|anterior chamber|cells?|flare",
            "lens": r"lens|cataract", "macula": r"macula|fovea", "optic_nerve": r"(?:optic )?nerve|disc|c/d",
            "periphery": r"periphery|retina"}


DX = {  # demo keyword -> ICD-10-CM by eye; the real coder is the LLM (or a person)
    r"wet amd|exudative": ({"OD": "H35.3211", "OS": "H35.3221", "OU": "H35.3231"},
                           "Exudative AMD with active choroidal neovascularization"),
    r"cataract": ({"OD": "H25.11", "OS": "H25.12", "OU": "H25.13"}, "Age-related nuclear cataract"),
    r"diabet": ({"NA": "E11.9", "OD": "E11.9", "OS": "E11.9", "OU": "E11.9"}, "Type 2 diabetes without complications"),
}


def _mock(text):
    """Keyword parser: '<structure> <OD|OS|OU> <finding>.' per sentence. Demo only."""
    exam, procs, diags, dx = {}, [], [], []
    for sent in re.split(r"(?<=[.;])\s+|\n", text):
        s = sent.strip().rstrip(".;")
        low = s.lower()
        if low.startswith(("assessment", "impression")):
            exam["assessment_text"] = s.split(":", 1)[-1].strip()
            continue
        if low.startswith("plan"):
            exam["plan_text"] = s.split(":", 1)[-1].strip()
            continue
        eye = re.search(r"\b(OD|OS|OU)\b", s, re.IGNORECASE)
        side = eye.group(1).upper() if eye else None
        if re.search(r"inject|avastin|eylea|lucentis|vabysmo", low) and side:
            procs.append(Code(code="67028", description="Intravitreal injection",
                              modifiers=[{"OD": "RT", "OS": "LT", "OU": "50"}[side]]))
            continue
        if re.search(r"\boct\b", low):
            nerve = re.search(r"nerve|rnfl|glaucoma", low)
            diags.append(Code(code="92133" if nerve else "92134",
                              description="OCT optic nerve" if nerve else "OCT retina", modifiers=[]))
            continue
        if re.search(r"fundus photo", low):
            diags.append(Code(code="92250", description="Fundus photography", modifiers=[]))
            continue
        for key, pat in SYNONYMS.items():
            if side and re.search(rf"\b(?:{pat})", low):
                finding = re.sub(r"\b(?:OD|OS|OU)\b", "", s, flags=re.IGNORECASE)
                finding = re.sub(rf"^\s*(?:{pat})\b", "", finding, flags=re.IGNORECASE)  # leading label only
                finding = re.sub(r"\s+", " ", finding).strip(" ,:-") or "mentioned"
                for e in (["od", "os"] if side == "OU" else [side.lower()]):
                    exam[f"{key}_{e}"] = finding
                break
    for clause in re.split(r"[.,;]\s*", text):          # diagnoses, clause by clause so each keeps its eye
        eye = re.search(r"\b(OD|OS|OU)\b", clause, re.IGNORECASE)
        side = eye.group(1).upper() if eye else None
        for pat, (codes, desc) in DX.items():
            if re.search(pat, clause, re.IGNORECASE) and (side or "NA" in codes):
                code = codes[side or "NA"]
                if all(d.code != code for d in dx):
                    dx.append(Diagnosis(code=code, description=desc, eye=side or "NA"))
    elements = sum(1 for k in exam if k[:-3] in EXAM)
    visit = "92014" if elements >= 6 else "92012"
    return ScribeResult(findings=Exam(**exam), billing=Billing(
        visit_code=Code(code=visit, description="Eye exam, established patient", modifiers=[]),
        procedures=procs, diagnostics=diags, icd10_codes=dx, ncci_flags=[]))
