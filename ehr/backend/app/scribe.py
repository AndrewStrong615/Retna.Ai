"""Dictation -> structured exam + billing codes.

Two providers behind one function, chosen by SCRIBE_PROVIDER:
- "mock" (default): a small keyword parser, offline, for demos and tests.
- "anthropic": Claude via structured outputs (the reply must validate against ScribeResult).
Only de-identified text and the technician's numbers are ever passed in (see deid.py).
Whatever the provider returns, check() re-applies the coding rules in code, because a
model's billing output is a suggestion until the provider signs it.
"""
import datetime as dt
import os
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator, PrivateAttr, ValidationError

from . import agreement, coding, config, coverage, diagnoses, exam_details, normal_exam, order_details, plan_lines, redness, refraction, said_findings, scribe_review, spoken_headings, test_results, treatments

PROMPT_VERSION = "scribe-prompt 2026-12-24.2"   # stored with every draft; bump when PROMPT changes

PROMPT = """You are an expert Ophthalmic Scribe and Certified Medical Coder (COA/CPC). 
Your task is to convert raw, unstructured physician dictation into a strictly validated JSON object containing the clinical findings and billing codes.

RULES:
1. OD = Right Eye, OS = Left Eye, OU = Both Eyes. Map findings to the correct lateral fields.
2. If a specific anatomical structure is not mentioned, return null. Do not hallucinate normal findings. One sentence for many structures ("slit lamp exam normal both eyes except ...") names none of them: leave them null, the software fills them in. File every exception it names under its own structure and eye.
3. Billing - Visit Code: suggest the E/M (992xx) or Eye Code (920xx) that the documented elements support. Never choose a code because it pays more; the clinic's coding rules re-check it in code.
4. Billing - Procedures: Extract any minor procedures (e.g., Intravitreal injections 67028, lasers). You MUST append the correct -RT or -LT modifier based on the dictation. "Injection" or "injected" said of the conjunctiva or sclera, or with a grade ("3 plus injection"), is redness of the eye: an exam finding, never 67028.
5. Billing - Diagnostics: Extract the imaging and tests done at this visit (e.g., OCT Retina 92134, Fundus Photo 92250) and flag mutually exclusive NCCI edits. Never bill a test that was made elsewhere, brought by the patient or done on another day.

6. Evidence: for every finding you fill in, add an evidence item with the field name and the EXACT words from the dictation that support it. No quote, no finding.
7. Review: list anything unclear (mumbled, hedged like "possibly"/"I think"/"rule out", or ambiguous eye) as kind "uncertain", anything contradicting the technician baseline as "contradiction", and anything a routine eye exam note normally needs but the dictation lacks (e.g. assessment, plan) as "missing". Never resolve these yourself.
8. Orders: future tests, procedures and referrals the physician asks for (not ones done today). Medications: drugs the physician starts or continues, with eye and directions as dictated. Follow-up: the return interval as dictated.
9. Glasses measurements (refraction): always leave refraction_od and refraction_os null and never put lens powers into another field. The software reads those numbers itself.
10. Results of tests (gonioscopy, pachymetry, topography, ultrasound, OCT, Schirmer and others): always leave test_results null and never put them into an exam field. The software asks the physician about those words itself.

Return ONLY the JSON matching the Pydantic schema provided."""

MODEL = os.environ.get("SCRIBE_MODEL", "claude-sonnet-5-5")
EXAM = ["lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens", "vitreous", "macula", "optic_nerve",
        "vessels", "periphery", "pupils", "visual_fields"]


class Exam(BaseModel):
    model_config = ConfigDict(extra="forbid")   # an unknown field is an error, never silently dropped
    lids_od: str | None = None
    lids_os: str | None = None
    conjunctiva_od: str | None = None
    conjunctiva_os: str | None = None
    cornea_od: str | None = None
    cornea_os: str | None = None
    anterior_chamber_od: str | None = None
    anterior_chamber_os: str | None = None
    iris_od: str | None = None
    iris_os: str | None = None
    lens_od: str | None = None
    lens_os: str | None = None
    vitreous_od: str | None = None
    vitreous_os: str | None = None
    macula_od: str | None = None
    macula_os: str | None = None
    optic_nerve_od: str | None = None
    optic_nerve_os: str | None = None
    vessels_od: str | None = None
    vessels_os: str | None = None
    periphery_od: str | None = None
    periphery_os: str | None = None
    pupils_od: str | None = None
    pupils_os: str | None = None
    eom: str | None = None
    visual_fields_od: str | None = None
    visual_fields_os: str | None = None
    refraction_od: Annotated[str | None, AfterValidator(refraction.as_written)] = None      # glasses measurements: read by refraction.py, never by the model
    refraction_os: Annotated[str | None, AfterValidator(refraction.as_written)] = None
    test_results: str | None = None      # what tests measured, in the physician's own words: written by test_results.py, never by the model
    assessment_text: str | None = None
    plan_text: str | None = None


class Code(BaseModel):
    model_config = ConfigDict(extra="forbid")   # an unknown field is an error, never silently dropped
    code: str
    description: str
    modifiers: list[str]          # e.g. ["RT"], ["LT"], ["50"]; empty for codes without laterality


class Diagnosis(BaseModel):
    model_config = ConfigDict(extra="forbid")   # an unknown field is an error, never silently dropped
    code: str                     # ICD-10-CM
    description: str
    eye: Literal["OD", "OS", "OU", "NA"]


class Billing(BaseModel):
    model_config = ConfigDict(extra="forbid")   # an unknown field is an error, never silently dropped
    visit_code: Code
    procedures: list[Code]
    diagnostics: list[Code]
    icd10_codes: list[Diagnosis]
    ncci_flags: list[str]


class Evidence(BaseModel):
    field: str                    # an Exam field, e.g. "lens_os"
    quote: str                    # the exact dictated words behind it


class ReviewItem(BaseModel):
    kind: Literal["uncertain", "missing", "contradiction", "unsupported", "laterality"]
    field: str | None = None
    message: str
    # Machine name(s) of the discrepancy behind a medication / order / procedure item, comma-joined (e.g. "eye_mismatch").
    # Optional and additive: older clients and providers never set it. See scribe_review.list_codes.
    code: str | None = None


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")   # an unknown field is an error, never silently dropped
    kind: Literal["imaging", "procedure", "referral", "test"]
    title: str
    eye: Literal["OD", "OS", "OU", "NA"]

    @model_validator(mode="after")
    def _consult_is_a_referral(self):
        """"Order a retina consult" sends the patient to a colleague, whatever the provider called it. Filed as a test it went to
        the technician, and nobody would have waited for the colleague's answer."""
        if self.kind == "test" and scribe_review.CONSULT.search(self.title):
            self.kind = "referral"
        return self


class MedDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")   # an unknown field is an error, never silently dropped
    name: str
    eye: Literal["OD", "OS", "OU", "NA"]
    sig: str


class ScribeResult(BaseModel):
    _served_by: str | None = PrivateAttr(default=None)   # not part of the schema the model fills in
    findings: Exam
    billing: Billing
    evidence: list[Evidence] = []
    review: list[ReviewItem] = []
    orders: list[Order] = []
    medications: list[MedDraft] = []
    follow_up: str | None = None

    def mask_again(self, mask):
        """The quotes of a stored draft beside words masked today (additions.py): a name corrected since is masked there too."""
        for e in self.evidence:
            e.quote = mask(e.quote)
        return self


BLOCKING = {"uncertain", "contradiction", "unsupported", "laterality"}   # must be resolved before signing
HEDGE = scribe_review.HEDGE   # one hedge vocabulary for the keyword parser and the reviewer


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9/+.%]+", " ", t.lower()).strip()


def _side(quote: str) -> str | None:
    named = scribe_review.sides(quote)       # one reading of "right" everywhere: "stable right now" is not a right eye
    return "OU" if len(named) == 2 else next(iter(named), None)


def item_id(i: ReviewItem) -> str:
    return f"{i.kind}:{i.field or '-'}"


JOINED = (exam_details.CODE, agreement.CODE, order_details.CODE)      # judged on the note as it stands, every time


def add_joined(items: list[ReviewItem], new, code: str) -> None:
    """One id, one question: a confirmation must never cover a message it did not show. The code remembers what was joined
    ("" for an item without one), so unjoined() can take it off again."""
    for k, fld, m in new:
        m = m.replace("|", "/")
        same = next((n for n, i in enumerate(items) if (i.kind, i.field) == (k, fld)), None)
        if same is None:
            items.append(ReviewItem(kind=k, field=fld, message=m, code=code))
        else:
            items[same] = items[same].model_copy(update={"message": f"{items[same].message} | {m}", "code": f"{items[same].code or ''},{code}"})


def unjoined(items: list[ReviewItem]) -> list[ReviewItem]:
    """The items without what add_joined() put there: a stored draft holds what was true of the note at that time."""
    out = []
    for i in items:
        codes, k = (i.code or "").split(","), 0
        while codes and codes[-1] in JOINED:
            codes.pop()
            k += 1
        if codes:
            out.append(i.model_copy(update={"message": " | ".join(i.message.split(" | ")[:-k]), "code": ",".join(codes) or None}) if k else i)
    return out


def review(result: ScribeResult, transcript: str, baseline: dict, *, spoken: str | None = None, flagged=()) -> list[ReviewItem]:
    """Independent checks of any provider's output against the dictation itself (safety rules 1-5):
    every finding needs a quote that is really in the dictation, the quote's eye must match the field's,
    hedged words stay uncertain, dictated pressures must agree with the technician's. Model-reported
    items are kept; duplicates dropped. spoken: the physician's own words when the transcript also holds other people's
    (without it, speaker labels in the transcript are used). flagged: messages of blocking items raised elsewhere."""
    items = unjoined(result.review)      # judged afresh below
    text = _norm(transcript)
    quotes: dict[str, list[str]] = {}
    for e in result.evidence:
        quotes.setdefault(e.field, []).append(e.quote)
    for field, value in result.findings.model_dump().items():
        if value is None or field in scribe_review.OWN_WORDS:
            continue
        qs = [q for q in quotes.get(field, []) if _norm(q) and _norm(q) in text]
        if not qs:
            items.append(ReviewItem(kind="unsupported", field=field,
                                    message=f"{field}: no matching words in the dictation; confirm or clear it"))
            continue
        want = field[-2:].upper() if field[-3:] in ("_od", "_os") else None
        got = {_side(q) for q in qs} - {None}
        if want and got and not any(g in (want, "OU") for g in got):
            items.append(ReviewItem(kind="laterality", field=field,
                                    message=f"{field}: dictated for {'/'.join(sorted(got))}, filed under {want}"))
    # Content checks against the words each fact cites (numbers, negation, eye, history, medications, orders,
    # follow-up, omissions, technician IOP/VA): see scribe_review.py. Deterministic; no model call.
    codes = scribe_review.list_codes(result, transcript)
    plain = normal_exam.covered(result)      # "normal except a possible cataract": the doubt is about the cataract only
    items += [ReviewItem(kind=k, field=fld, message=m, code=codes.get((k, fld)))
              for k, fld, m in scribe_review.draft_checks(result, transcript, baseline)
              if not (fld in plain and m.startswith(f"{fld}: dictation is hedged") and " | " not in m)]
    # Every ICD-10 code against the physician's own words: possible, absent, never said, other eye (diagnoses.py).
    items += [ReviewItem(kind=i["kind"], field=i["field"], message=i["message"], code=i["code"])
              for i in diagnoses.issues(result.billing.icd10_codes, transcript if spoken is None else spoken)]
    # The other direction: what was said and is NOT in the draft (coverage.py).
    asked = [*flagged, *(i.message for i in unjoined(result.review) if i.kind in BLOCKING and i.code != coverage.CODE)]
    lost = [ReviewItem(kind=k, field=fld, message=m, code=coverage.CODE)
            for k, fld, m in coverage.unfiled(result, transcript if spoken is None else spoken, flagged=asked)]
    items += lost
    # Glasses measurements that no box holds (refraction.py).
    items += [ReviewItem(kind=k, field=fld, message=m, code=refraction.CODE) for k, fld, m in refraction.questions(transcript if spoken is None else spoken, result.findings, baseline)]
    # Results of tests that the note does not hold, and tests done today that are not on the claim (test_results.py).
    heard = transcript if spoken is None else spoken
    items += [ReviewItem(kind=k, field=fld, message=m, code=test_results.CODE) for k, fld, m in test_results.questions(heard, result.findings)]
    items += [ReviewItem(kind=k, field=fld, message=m, code=test_results.OFFER) for k, fld, m in test_results.offers(heard, result.billing)]
    # A finding against the words it cites: what it lost or swapped (exam_details.py).
    add_joined(items, exam_details.differences(result.findings.model_dump(), result.evidence, transcript), exam_details.CODE)
    # The note against itself: a normal finding beside an assessment that names a disease there (agreement.py).
    add_joined(items, agreement.conflicts(result.findings.model_dump()), agreement.CODE)
    # What an order lost or exchanged (order_details.py). On the submitted note scribe_final.review_lists asks this itself.
    add_joined(items, order_details.differences(result, transcript), order_details.CODE)
    f = result.findings
    # The rest of the plan: what is no drug, order, visit or letter and nobody is told about (plan_lines.py). After every other question, so that nothing is asked twice.
    items += [ReviewItem(kind=k, field=fld, message=m, code=plan_lines.CODE)
              for k, fld, m in plan_lines.questions(coverage.physician_words(heard), f.plan_text, f.plan_text, result.orders, result.billing,
                                                    [(i.kind, i.field, i.message) for i in items if i.kind in BLOCKING])]
    if not f.assessment_text:
        items.append(ReviewItem(kind="missing", field="assessment_text", message="no assessment dictated"))
    if not f.plan_text and not result.follow_up:
        items.append(ReviewItem(kind="missing", field="plan_text", message="no plan or follow-up dictated"))
    seen, out = set(), []
    for i in items:
        if item_id(i) not in seen:
            seen.add(item_id(i)); out.append(i)
    return out


# ---------- deterministic checks (applied to every provider's output) ----------

def check(billing: Billing, dos: dt.date | None = None, visit_required: bool = True) -> list[str]:
    """Problems that must be fixed before signing; also fills in NCCI flags the model missed.
    Rules come from the coding resource in force on the date of service (coding.py), never from the model."""
    try:
        r = coding.resource(dos)
    except LookupError as exc:
        return [str(exc)]
    problems = []
    lines = [billing.visit_code] + billing.procedures + billing.diagnostics
    problems += [f"{c.code!r} is not a CPT/HCPCS code (5 characters)" for c in lines if not CPT.fullmatch(c.code)]
    problems += [f"{d.code!r} is not an ICD-10-CM code" for d in billing.icd10_codes if not ICD.fullmatch(d.code)]
    problems += [f"{c.code}: modifier {m!r} is not a 2-character modifier" for c in lines for m in c.modifiers
                 if not MOD.fullmatch(m)]
    problems += [f"{c.code}: at most 4 modifiers fit on a claim line" for c in lines if len(c.modifiers) > 4]
    if len(billing.icd10_codes) > 12:   # the 837P holds 12; extra ones would be dropped without a word
        problems.append(f"{len(billing.icd10_codes)} diagnoses: a claim holds at most 12")
    if not billing.icd10_codes:
        problems.append("at least one ICD-10 diagnosis is needed to bill (dictate an assessment)")
    if visit_required and billing.visit_code.code not in r["visit_codes"]:
        problems.append(f"visit code {billing.visit_code.code} is not an eye (920xx), E/M (992xx) or postoperative (99024) code in {r['version']}")
    for p in billing.procedures:
        side = {"RT", "LT", "50"} & set(p.modifiers)
        if p.code in r["lateral_procedures"] and len(side) != 1:
            problems.append(f"procedure {p.code} needs exactly one of -RT / -LT / -50")
    codes = {c.code for c in billing.procedures + billing.diagnostics}
    for pair in r["ncci_pairs"]:
        if set(pair["codes"]) <= codes and pair["message"] not in billing.ncci_flags:
            billing.ncci_flags.append(pair["message"])
    return problems


CPT = re.compile(r"[0-9]{4}[0-9A-Z]|[A-Z][0-9]{4}")
ICD = re.compile(r"[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?")
MOD = re.compile(r"[0-9A-Z]{2}")
SIDE_EYES = {"RT": {"OD", "OU"}, "LT": {"OS", "OU"}, "50": {"OU"}}


def claim_warnings(billing: Billing, dos: dt.date | None = None) -> list[str]:
    """Not blocking for the physician, but a biller must look: a diagnosis code that does not exist on that day, and an eye
    procedure whose side has no diagnosis for that eye (e.g. 67028-RT with only a left-eye diagnosis)."""
    r, names = coding.resource(dos), coding.icd10(dos)
    of = [(d, coding.eye({"icd10": names}, d.model_dump())) for d in billing.icd10_codes]
    eyes = {e for _, e in of}
    eyes |= {"OU"} if {"OD", "OS"} <= eyes else set()
    side = [f"{p.code}-{m} has no diagnosis for that eye" for p in billing.procedures if p.code in r["lateral_procedures"]
            for m in p.modifiers if m in SIDE_EYES and not SIDE_EYES[m] & eyes]
    out = [f"ICD-10 {d.code} is not on the list of eye diagnosis codes valid on {dos or dt.date.today()}: check the code" for d in billing.icd10_codes if d.code not in names]
    out += [f"{d.code} is a code for {e}, but {d.eye} is picked next to it" for d, e in of
            if d.code in names and "NA" not in (e, d.eye) and e != d.eye]
    done = sorted({p.code for p in billing.procedures if treatments.SURGERY.fullmatch(p.code)})
    if billing.visit_code.code in r["visit_codes"] and billing.visit_code.code != "99024" and (m := exam_modifier(done)) and not exam_said(billing.visit_code.modifiers, done):
        out.append(f"{billing.visit_code.code} on the same day as {', '.join(done)}: {EXAM_SEPARATE.format(m)}")
    return out + side


EXAM_SEPARATE = "insurers refuse the exam unless it was separate work. If the physician says it was, add modifier {}; if not, take the exam off"
# Surgery with 90 days of follow-up in its fee: the exam that decided on it takes 57 there, 25 beside everything smaller.
MAJOR = re.compile(r"657(?:[135]0|5[56])|65426|65820|6617[0249]|6618[03]|66250|667(?:10|11)|66821|6698[2-9]|6699[01]|670(?:05|10|15|2[57]|31|36|39|4[0-3])|671(?:07|08|1[03])|67210|67220|6731[1-8]|679(?:0[0-9]|1[4-7]|2[1-4])")


def exam_modifier(codes) -> str | None:
    codes = [c for c in codes if treatments.SURGERY.fullmatch(c)]
    return "57" if any(MAJOR.fullmatch(c) for c in codes) else "25" if codes else None


def exam_said(modifiers, codes) -> bool:
    """The exam carries its modifier. A 57 beside a procedure we do not know by name is the physician's to judge."""
    m = exam_modifier(codes)
    return m in modifiers or m == "25" and "57" in modifiers and not set(codes) <= set(treatments.NAMES)


POST_OP = re.compile(r"\bpost-?\s?op(?:erative)?\b|\b(?:days?|weeks?|months?) (?:after|out from|status post|s/p) (?:\w+ ){0,4}?surgery\b", re.I)


def postop_warning(billing: Billing, assessment: str | None) -> list[str]:
    """A visit after surgery is usually inside the surgeon's global fee: the biller decides, nothing is changed here."""
    if billing.visit_code.code == "99024":
        return ["99024 is a postoperative visit inside the surgery's fee: nothing to charge for the visit. Close the claim if nothing else was done"]
    if POST_OP.search(assessment or ""):
        return [f"the assessment reads as a visit after surgery, billed as {billing.visit_code.code}: check that the surgery's global period is over"]
    return []


def total_charges(billing: Billing, prices: dict) -> float:
    """What the drafted codes come to at the clinic's prices (charges.prices); one without a price is left out here and holds the claim later."""
    return float(sum(prices.get(c.code, 0) for c in [billing.visit_code] + billing.procedures + billing.diagnostics))


# ---------- providers ----------

class ScribeError(Exception):
    """The provider gave no usable result. kind: unavailable | timeout | rate_limited | refused | invalid_output.
    Never answered by falling back to the mock parser: the physician is told and the dictation stays on screen."""
    def __init__(self, kind: str, message: str, retryable: bool):
        super().__init__(message)
        self.kind, self.retryable = kind, retryable


def provider() -> str:
    p = os.environ.get("SCRIBE_PROVIDER", "mock")
    if p not in ("mock", "anthropic"):
        raise RuntimeError(f"SCRIBE_PROVIDER must be mock or anthropic, not {p!r}")
    return p


def simulated() -> bool:
    """True when drafts come from the keyword parser: the UI must say so, and they must never be called AI output."""
    return provider() == "mock"


def label() -> str:
    return MODEL if provider() == "anthropic" else "mock keyword parser (simulated, not AI)"


def structure(text: str, baseline: dict) -> ScribeResult:
    if simulated() and config.mode() == "production":   # second lock behind the startup check (config.problems)
        raise ScribeError("unavailable", "the simulated scribe is refused in production", False)
    return _filled(_claude(text, baseline) if provider() == "anthropic" else _mock(text), text)


def offline(text: str) -> ScribeResult:
    """The dictation as the offline reader understands it, whatever makes the notes here. For listen.py, which compares it with the chart and throws it away: never a note."""
    return _filled(_mock(text), text)


def _filled(result: ScribeResult, text: str) -> ScribeResult:
    said_findings.fill(result, text, Evidence)    # "cornea clear both eyes" that the provider left out
    normal_exam.fill(result, text, Evidence)      # "exam normal except ...": the same for every provider
    refraction.clear(result)                      # glasses measurements: never the model's; refraction.questions asks about the dictated ones
    spoken_headings.fill(result, text)            # "..., assessment, dry eye": an empty assessment or plan, from behind its own heading
    test_results.clear(result)                     # what a test measured is asked about, never written down by a model
    plan_lines.fill(result, text, Order)          # a biopsy or culture taken today: its result is on the list of orders
    return result


TIMEOUT_S = float(os.environ.get("SCRIBE_TIMEOUT_S", "60"))


def _claude(text, baseline):
    import anthropic  # only needed for this provider

    # The SDK retries connection errors, 429 and 5xx itself (max_retries); a timeout is per attempt.
    client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=2)
    try:
        response = _call(client, text, baseline)
    except anthropic.RateLimitError as exc:
        raise ScribeError("rate_limited", f"AI service busy (429) after retries: {exc.message}", True)
    except anthropic.APITimeoutError:
        raise ScribeError("timeout", f"AI service did not answer within {TIMEOUT_S:.0f} s", True)
    except anthropic.APIConnectionError:
        raise ScribeError("unavailable", "AI service unreachable (network)", True)
    except anthropic.AuthenticationError:
        raise ScribeError("unavailable", "AI service rejected the credentials (server configuration)", False)
    except anthropic.APIStatusError as exc:
        raise ScribeError("unavailable", f"AI service error {exc.status_code}", exc.status_code >= 500)
    except ValidationError as exc:   # reply did not match the clinical schema
        raise ScribeError("invalid_output", f"AI reply failed schema validation ({exc.error_count()} errors)", True)
    if response.stop_reason == "refusal":
        raise ScribeError("refused", "AI service declined this dictation", False)
    if response.parsed_output is None:
        raise ScribeError("invalid_output", f"AI reply had no structured result (stop_reason={response.stop_reason})", True)
    out = response.parsed_output
    out.review = [i.model_copy(update={"code": None}) for i in out.review]      # the codes are this software's: a question that carried one of ours was dropped as ours
    out._served_by = response.model   # with a server-side fallback this can differ from MODEL; stored with the draft
    return out


def _call(client, text, baseline):
    return client.beta.messages.parse(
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


# Order matters: the first label that matches a sentence wins (e.g. "vitreous" before "retina").
SYNONYMS = {"lids": r"lids?|lashes", "conjunctiva": r"conj(?:unctiva)?|sclera(?!l depress)", "cornea": r"cornea|k\b",
            "anterior_chamber": r"a/?c\b|anterior chamber|cells?|flare", "iris": r"iris",
            "lens": r"(?<!contact )lens|cataract", "vitreous": r"vitreous|pvd|floaters?", "macula": r"macula|fovea",
            "optic_nerve": r"(?:optic )?nerve|disc|c/d", "vessels": r"vessels?|arteriol|venous",
            "periphery": r"periphery|retina", "pupils": r"pupils?|perrla|apd", "visual_fields": r"(?:visual )?fields?|cvf"}

DX = {  # demo keyword -> ICD-10-CM by eye; the real coder is the LLM (or a person), re-checked in code
    r"wet amd|exudative": ({"OD": "H35.3211", "OS": "H35.3221", "OU": "H35.3231"},
                           "Exudative AMD with active choroidal neovascularization"),
    r"cataract": ({"OD": "H25.11", "OS": "H25.12", "OU": "H25.13"}, "Age-related nuclear cataract"),
    r"glaucoma": ({"OD": "H40.1110", "OS": "H40.1120", "OU": "H40.1130"}, "Primary open-angle glaucoma, stage unspecified"),
    r"dry eye": ({"OD": "H04.121", "OS": "H04.122", "OU": "H04.123"}, "Dry eye syndrome"),
    r"diabet": ({"NA": "E11.9", "OD": "E11.9", "OS": "E11.9", "OU": "E11.9"}, "Type 2 diabetes without complications"),
}
MED = re.compile(r"\b(?:start|begin|prescribe|continue|rx)\s+([^,;]+?)\s+\b(OD|OS|OU)\b\s*([^,;]*)", re.IGNORECASE)
ORDER = re.compile(r"\b(?:order|schedule|get|obtain|refer)\b", re.IGNORECASE)
FOLLOW = re.compile(r"\b(?:return|follow[- ]?up|rtc|recheck|see (?:her|him|them|back))\b", re.IGNORECASE)


_NOT_GIVEN = re.compile(r"\b(?:refus\w*|declin\w*|stopped|deferred|cancel\w*|hold off|on hold|denied|last (?:year|month|week|visit)|previous|ago|history|status post|s/p|if|recommend\w*|consider\w*|needs?|due|here for|"
                        r"every|prior auth\w*|order\w*|sample|elsewhere|did not help|respond\w*|failed|improved|resolved after|on (?:eylea|avastin|lucentis|vabysmo)|after (?:her|his|the|their) last|after \w+ injections|(?:from|near the|at the) intravitreal|(?:mon|tues|wednes|thurs|fri|satur|sun)day|in (?:january|february|march|april|may|june|july|august|september|october|november|december)|gets|return \w+ for|tomorrow|to be (?:given|injected|done)|on \d+/\d+|post\W+(?:\w+\W+)?(?:injection|eylea|avastin|lucentis|vabysmo)|lids?)\b", re.IGNORECASE)


# The eye of an order in words ("Order an OCT of the nerve, both eyes."). "Schedule surgery two weeks after the right eye", "Order an OCT and patch the left eye" and "Order an OCT today and phaco right eye" name one
# that is not (only) the order's, so the whole sentence must be one of this form, with EVERY word known: one request, what for, the eye, when. Any other wording asks, as before; to allow one, add its words.
_ORDER_WORDS = frozenset("""please also we will order get obtain schedule book repeat do an a the another new of for in on and refer referral her him them patient to retina cornea glaucoma oculoplastics specialist
    oct octa octs macula macular nerve nerves optic disc rnfl gcl ganglion cell cells analysis visual field fields vf hvf humphrey goldmann 24-2 10-2 30-2 test tests testing fundus photo photos photograph photographs color colour
    autofluorescence faf fluorescein angiogram angiography icg indocyanine green b-scan a-scan b scan scans ultrasound ubm topography tomography pentacam pachymetry gonioscopy biometry iol master iolmaster specular microscopy
    endothelial count anterior segment external corneal retinal""".split())
_ORDER_CARE = frozenset("cataract surgery phaco yag laser capsulotomy slt lpi prp iridotomy peripheral trabeculectomy vitrectomy injection".split())      # never behind an "and": two things, one eye
_EYE_PART = re.compile(r"\b(?:right|left|both) eyes?\b", re.IGNORECASE)
_ORDER_WHEN = re.compile(r"[\s,]*(?:(?:today|tonight|tomorrow|now|stat|asap|urgently|please|(?:at |by )?(?:the |her |his |their )?next visit|(?:next|this) (?:week|month|year)|in (?:\d{1,2}|an?|one|two|three|four|six|eight|twelve) (?:day|week|month|year)s?)[\s,]*)*[.\s]*", re.IGNORECASE)
# what is said behind the order may take its eye back ("Nope, left eye.", "He wants the left done first.", "Never mind the OCT."). Every eye named there counts, except in a sentence of the exam, of a drug or of another request
_ANY_EYE = re.compile(r"\b(?:right|left|both|other|wrong|eyes?|sides?|o\.?[dsu])\b", re.IGNORECASE)
_TAKEN_BACK = re.compile(r"\b(?:never ?mind|forget|skip|cancel\w*|scratch|hold off|instead|no need|rather|not (?:the|that|an?) (?:oct|field|scan|photo|surgery|laser|one))\b", re.IGNORECASE)
_OWN_TOPIC = re.compile(r"^\W*(?:assessment|impression|plan|follow[- ]?up|return|start|continue|stop|refill|prescribe|order|schedule|refer|get|obtain|iop|pressures?|tensions?|vision|va|visual acuity|exam)\b", re.IGNORECASE)


def _order_eye(sent: str, behind: list[str]) -> str:
    """That eye, named once and surely the order's own; else none, and the review asks. behind: all sentences said after it."""
    m = _EYE_PART.search(sent)
    if not m or len(scribe_review.SIDE.findall(sent)) != 1 or not _ORDER_WHEN.fullmatch(sent[m.end():]) or len(ORDER.findall(sent)) != 1:
        return "NA"
    words = re.findall(r"[a-z0-9][a-z0-9'-]*", sent[:m.start()].lower())
    if not all(w in _ORDER_WORDS or w in _ORDER_CARE for w in words) or ("and" in words and _ORDER_CARE & set(words)):
        return "NA"
    for b in behind:
        if _TAKEN_BACK.search(b) or said_findings.SAID_WRONG.search(b) or said_findings.REVERSED.search(b) or (_ANY_EYE.search(b) and not _OWN_TOPIC.search(b) and not said_findings.STRUCTURE.search(b)):
            return "NA"
    return _side(m[0])


def _needle_side(sent: str, side: str | None) -> str | None:
    """The eye named with the treatment. Beside a red eye ("OD 3 plus injection, Avastin given") the eye of the redness is not taken for it."""
    pieces = [sent[a:b] for a, b in scribe_review.clauses(sent)]
    named = [m.group(1).upper() for p in pieces if redness.needle(p) and (m := re.search(r"\b(OD|OS|OU)\b", redness.without(p), re.IGNORECASE))]
    return named[0] if named else side if redness.without(sent) == sent else None


EOM = re.compile(r"\b(eom|extraocular|motility)\b", re.IGNORECASE)


def _mock(text):
    """Keyword parser: '<structure> <OD|OS|OU> <finding>.' per sentence. Demo only."""
    exam, procs, diags, dx, ev, meds, orders, follow = {}, [], [], [], [], [], [], None
    said = re.split(r"(?<=[.;])(?<!\b[Dd]r\.)\s+|\n", text)
    for n, sent in enumerate(said):
        s = sent.strip().rstrip(".;")
        low = s.lower()
        if not s:
            continue
        eye = re.search(r"\b(OD|OS|OU)\b", s, re.IGNORECASE)
        side = eye.group(1).upper() if eye else None
        if low.startswith(("assessment", "impression")):
            exam["assessment_text"] = s.split(":", 1)[-1].strip()
            continue
        if "plan_text" in exam and not low.startswith("plan"):   # sentences after "Plan:" belong to the plan too
            exam["plan_text"] += ". " + s
        if low.startswith("plan"):
            exam["plan_text"] = s.split(":", 1)[-1].strip()
            if FOLLOW.search(s):
                follow = exam["plan_text"]
            m = MED.search(exam["plan_text"])
            if m:
                meds.append(MedDraft(name=m.group(1).strip(), eye=m.group(2).upper(), sig=m.group(3).strip() or "as directed"))
            continue
        if FOLLOW.search(s) and re.search(r"\d|week|month|year", low):
            follow = s
            continue
        m = MED.search(s)
        if m:
            meds.append(MedDraft(name=m.group(1).strip(), eye=m.group(2).upper(), sig=m.group(3).strip() or "as directed"))
            continue
        if ORDER.search(s):
            kind = "referral" if re.search(r"\brefer", low) else "imaging" if re.search(r"oct|photo|field|topograph", low) else "test"
            orders.append(Order(kind=kind, title=s, eye=side or _order_eye(s, said[n + 1:])))
            continue
        if redness.into_the_eye(s) and not _NOT_GIVEN.search(s) and (side := _needle_side(s, side)):          # not "conjunctiva OD 3 plus injection": that is a red eye
            shot = Code(code="67028", description="Intravitreal injection", modifiers=[{"OD": "RT", "OS": "LT", "OU": "50"}[side]])
            if shot not in procs:
                procs.append(shot)
            continue
        if test_results.not_here(s) and re.search(r"\boct\b|fundus photo", low):      # an OCT from another clinic is not on our claim
            continue
        if re.search(r"\boct\b", low):
            nerve = re.search(r"nerve|rnfl|glaucoma", low)
            diags.append(Code(code="92133" if nerve else "92134",
                              description="OCT optic nerve" if nerve else "OCT retina", modifiers=[]))
            continue
        if re.search(r"fundus photo", low):
            diags.append(Code(code="92250", description="Fundus photography", modifiers=[]))
            continue
        moves = s if normal_exam.says_so(s) or not said_findings.others(s) else said_findings.of_movements(s)      # "pupils equal, motility full": its own part
        if test_results.ANY.search(moves):      # "Hertel 19 right, 24 left, motility full both eyes": a test is no eye movement
            moves = " ".join(p for p in re.split(r"(?<=[,;])\s+", moves) if EOM.search(p) and not test_results.ANY.search(p))
        if EOM.search(moves) and not said_findings.hearsay(s):      # one box for both eyes
            exam["eom"] = re.sub(r"^\s*(eoms?|extraocular( movements)?|motility)\b", "", moves, flags=re.I).strip(" ,:-") or moves
            ev.append(Evidence(field="eom", quote=s))
            if moves == s:
                continue
        if normal_exam.says_so(s) or said_findings.several(s):      # many structures or both eyes at once: left to the two fill()s
            continue
        for key, pat in SYNONYMS.items():
            if side and re.search(rf"\b(?:{pat})", low):
                if re.search(r"\binj", low) and (key != "conjunctiva" or len({m.lower() for m in re.findall(r"\b(?:OD|OS|OU|right|left|both)\b", s, re.IGNORECASE)}) > 1):
                    break          # "conjunctiva quiet OD, 2+ injection OS": not all of it in the first eye; asked about instead
                finding = re.sub(r"\b(?:OD|OS|OU)\b", "", s, flags=re.IGNORECASE)
                finding = re.sub(rf"^\s*(?:{pat})\b", "", finding, flags=re.IGNORECASE)  # leading label only
                finding = re.sub(r"\s+", " ", finding).strip(" ,:-") or "mentioned"
                for e in (["od", "os"] if side == "OU" else [side.lower()]):
                    exam[f"{key}_{e}"] = finding
                    ev.append(Evidence(field=f"{key}_{e}", quote=s))
                break
    for clause in re.split(r"[.,;]\s*|\bexcept\b", text):          # diagnoses, clause by clause so each keeps its eye
        eye = re.search(r"\b(OD|OS|OU)\b", clause, re.IGNORECASE)
        side = eye.group(1).upper() if eye else None
        for pat, (codes, desc) in DX.items():
            if re.search(pat, clause, re.IGNORECASE) and (side or "NA" in codes) and not HEDGE.search(clause):
                code = codes[side or "NA"]
                if all(d.code != code for d in dx):
                    dx.append(Diagnosis(code=code, description=desc, eye=side or "NA"))
    if "assessment_text" in exam:      # all of it: "Assessment: dry AMD. Stable." lost its second sentence
        exam["assessment_text"] = spoken_headings.read(coverage.physician_words(text)).get("assessment_text") or exam["assessment_text"]
    elements = sum(1 for k in exam if k[:-3] in EXAM)
    visit = "92014" if elements >= 6 else "92012"
    return ScribeResult(findings=Exam(**exam), billing=Billing(
        visit_code=Code(code=visit, description="Eye exam, established patient", modifiers=[]),
        procedures=procs, diagnostics=diags, icd10_codes=dx, ncci_flags=[]),
        evidence=ev, medications=meds, orders=orders, follow_up=follow)
