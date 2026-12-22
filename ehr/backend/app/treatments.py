"""Treatments given: injections, lasers and other procedures per eye, with the drug, and the history the physician needs at the door (migration 038).

A signed visit's rows come from the procedures the physician signed, eye included, so the chart and the claim cannot disagree and nothing that was only
planned is recorded. The one thing a code cannot say is the drug. suggest() reads it from the dictation, only out of a sentence that says nothing but
"this drug was given" (a whitelist of words); the physician sees it on the note and can change it. Not said: it stays unknown, visibly, and a
technician is asked. Nothing here blocks signing.
"""
import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from . import audit
from . import scribe_review as sr
from .textcheck import trim

NAMES = {"67028": "Intravitreal injection", "67210": "Focal laser", "67228": "Panretinal laser (PRP)", "66821": "YAG capsulotomy", "66761": "Laser iridotomy",
         "65855": "Laser trabeculoplasty (SLT)", "68200": "Subconjunctival injection", "67500": "Retrobulbar injection", "67515": "Sub-Tenon injection"}
NEEDS_DRUG = {"67028", "68200", "67515"}
SURGERY = re.compile(r"6[5-8]\d{3}|0\d{3}T")          # CPT's eye surgery section: a gonioscopy or an ultrasound billed as a procedure is no treatment
EYES = {"RT": ["OD"], "LT": ["OS"], "50": ["OD", "OS"]}
EYE = {"OD": "right eye", "OS": "left eye"}

# What was said -> what is written down. The brand only when the brand was said; a strength only when it is certain. Longer names first.
DRUGS = [(re.compile(rf"\b(?:{said})\b", re.I), label) for said, label in [
    (r"eylea h\.?d\.?|high[- ]dose eylea|(?:eylea|aflibercept) 8 ?(?:mg|milligrams?)", "aflibercept 8 mg (Eylea HD)"), (r"eylea", "aflibercept 2 mg (Eylea)"),
    (r"aflibercept 2 ?(?:mg|milligrams?)", "aflibercept 2 mg"), (r"aflibercept", "aflibercept"), (r"vabysmo", "faricimab (Vabysmo)"), (r"faricimab", "faricimab"),
    (r"avastin", "bevacizumab (Avastin)"), (r"bevacizumab", "bevacizumab"), (r"lucentis", "ranibizumab (Lucentis)"), (r"byooviz", "ranibizumab (Byooviz)"),
    (r"cimerli", "ranibizumab (Cimerli)"), (r"ranibizumab", "ranibizumab"), (r"beovu", "brolucizumab (Beovu)"), (r"brolucizumab", "brolucizumab"),
    (r"syfovre", "pegcetacoplan (Syfovre)"), (r"pegcetacoplan", "pegcetacoplan"), (r"izervay", "avacincaptad pegol (Izervay)"), (r"avacincaptad(?: pegol)?", "avacincaptad pegol"),
    (r"ozurdex", "dexamethasone implant (Ozurdex)"), (r"iluvien", "fluocinolone implant (Iluvien)"), (r"yutiq", "fluocinolone implant (Yutiq)"),
    (r"triesence", "triamcinolone (Triesence)"), (r"kenalog", "triamcinolone (Kenalog)"), (r"triamcinolone", "triamcinolone"),
    (r"vancomycin", "vancomycin"), (r"ceftazidime", "ceftazidime"), (r"ganciclovir", "ganciclovir"), (r"foscarnet", "foscarnet"), (r"methotrexate", "methotrexate")]]
_GIVEN = re.compile(r"\b(?:injected|given|gave|administered|performed)\b|\breceived\b(?=.*\btoday\b)", re.I)       # "received Eylea" alone may be last month
# Every other word such a sentence may hold. One unknown word ("last", "weeks", "plan", "if", "not", "switched") and the physician is asked instead.
_PLAIN = set("""a an the in into to of with was were is and we i he she they patient this today visit injection injections injected intravitreal given gave administered performed
    received done completed uneventfully successfully well tolerated procedure sterile technique under standard fashion mg ml milligrams dose number first second third fourth
    fifth sixth loading right left both eye eyes od os ou her his their through via pars plana quadrant superotemporal inferotemporal superonasal inferonasal""".split())
_WELL = re.compile(r"\b(?:without|with no|no|and no)(?: any| a| an)?(?: immediate| obvious| apparent)? (?:complications?|difficult(?:y|ies)|incidents?|issues?|problems?)\b", re.I)
_TAKEN_BACK = re.compile(sr.CORRECTION.pattern + "|" + sr.TAKEN_BACK.pattern + r"|\b(?:oops|misspoke|mistake|instead|that was)\b", re.I)
_ABOUT_IT = re.compile(r"\b(?:inject\w*|given|gave|giving|used?|using|administered|received|switch\w*|chang\w*)\b", re.I)


def heard(text: str) -> list[str]:
    """Every drug the words name, in order: the one-click answers when the physician is asked which one it was."""
    at, taken = [], []
    for rx, label in DRUGS:
        for m in rx.finditer(text):
            if not any(m.start() < e and s < m.end() for s, e in taken):
                taken.append(m.span())
                at.append((m.start(), label))
    return list(dict.fromkeys(label for _, label in sorted(at)))


def done(procedures) -> list[dict]:
    """One line per eye for each treatment among the signed (or drafted) procedure codes."""
    out = []
    for p in procedures:
        if SURGERY.fullmatch(p.code):
            for eye in next((EYES[m] for m in p.modifiers if m in EYES), ["NA"]):
                out.append({"code": p.code, "name": NAMES.get(p.code) or trim(p.description)[:200] or f"Procedure {p.code}", "eye": eye})
    return out


def suggest(procedures, text: str) -> list[dict]:
    """done() plus the drug, where the dictation plainly says which one was given in that eye."""
    rows = done(procedures)
    billed = {r["eye"] for r in rows if r["code"] in NEEDS_DRUG}
    given, doubt = [], False                                  # given: (drug, eyes, the words)
    for s, e in sr.sentences(text):
        said = " ".join(text[s:e].split())
        plain, named = _WELL.sub(" ", said), heard(said)
        for rx, _ in DRUGS:
            plain = rx.sub(" ", plain)
        if len(named) != 1 or not _GIVEN.search(plain) or "?" in said or set(re.findall(r"[a-z]+", plain.lower())) - _PLAIN:
            # after a plain sentence: another drug, or a "not", in one breath with giving it may be the correction
            doubt = doubt or bool(given and _ABOUT_IT.search(said) and (set(named) - {g[0] for g in given} or re.search(r"\bnot\b|n't\b", said, re.I)))
            continue
        eyes = {"OD", "OS"} if re.search(r"\b(?:both|ou)\b", plain, re.I) else {eye for eye, rx in (("OD", r"\b(?:right|od)\b"), ("OS", r"\b(?:left|os)\b")) if re.search(rx, plain, re.I)}
        given.append((named[0], eyes or (billed if len(billed) == 1 else set()), said))
        doubt = doubt or bool(_TAKEN_BACK.search(text[e:]))
    for r in rows:
        fits = [g for g in given if r["eye"] in g[1]]
        one = r["code"] in NEEDS_DRUG and len({g[0] for g in fits}) == 1 and not doubt
        r["drug"], r["said"] = (fits[0][0], fits[0][2]) if one else (None, None)
    return rows


def _said(v):
    if v and "\0" in v:
        raise ValueError("contains a character that cannot be stored")
    return trim(v or "") or None


Said = AfterValidator(_said)       # trimmed; blank = nobody said


class Detail(BaseModel):
    """What the physician adds to a procedure of the note: which drug, and the lot number if at hand. Named by the procedure's own code and eye."""
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=10)
    eye: str = Field(max_length=2)
    drug: Annotated[str | None, Field(max_length=120), Said] = None
    lot: Annotated[str | None, Field(max_length=60), Said] = None


def ask_title(r) -> str:
    return f"Which drug was given? {r['name']}, {EYE.get(r['eye'], 'eye not recorded')}, {r['done_on']}"


def record(conn, user, pid, encounter_id, dos, procedures, details, task) -> list[dict]:
    """At /sign: the treatments of this visit. `details` None = this client never showed the drug, so none is recorded and a technician asks."""
    known, out = {(d.code, d.eye): d for d in details or []}, []
    for r in done(procedures):
        d = known.get((r["code"], r["eye"]))
        row = conn.execute("INSERT INTO treatments (clinic_id, patient_id, encounter_id, code, name, eye, drug, lot, done_on, source, recorded_by) "
                           "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, 'signed visit', %s) RETURNING *",
                           (pid, encounter_id, r["code"], r["name"], r["eye"], d and d.drug, d and d.lot, dos, user["sub"])).fetchone()
        if r["code"] in NEEDS_DRUG and not row["drug"]:
            task("clinical", ask_title(row), r["eye"] if r["eye"] != "NA" else None, "technician",
                 "The signed note does not say which drug it was. Look it up in the injection log or ask the physician, then add it on the patient's chart under Treatments.")
        out.append({k: row[k] for k in ("name", "eye", "drug", "lot")})
    return out


HISTORY = ("SELECT t.*, u.full_name AS recorded_by_name, r.full_name AS removed_by_name, "
           "CASE t.eye WHEN 'OD' THEN coalesce(f.va_cc_od, f.va_sc_od) WHEN 'OS' THEN coalesce(f.va_cc_os, f.va_sc_os) END AS va, "
           "CASE t.eye WHEN 'OD' THEN f.iop_od WHEN 'OS' THEN f.iop_os END AS iop FROM treatments t JOIN users u ON u.user_id = t.recorded_by "
           "LEFT JOIN users r ON r.user_id = t.removed_by LEFT JOIN clinical_findings f ON f.encounter_id = t.encounter_id WHERE t.patient_id = %s ")


def history(conn, pid, removed=False) -> list[dict]:
    """Newest first, with that eye's vision and pressure measured at the visit it was given (NULL = not measured, or given elsewhere)."""
    rows = conn.execute(HISTORY + ("" if removed else "AND t.removed_at IS NULL ") + "ORDER BY t.done_on DESC, t.recorded_at DESC, t.eye", (pid,)).fetchall()
    return audit.read(conn, "treatments", rows, "treatment_id")
