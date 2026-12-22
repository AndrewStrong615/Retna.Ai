"""Treatments given: injections, lasers and other procedures per eye, with the drug, and the history the physician needs at the door (migration 038).

A signed visit's rows come from the procedures the physician signed, eye included, so the chart and the claim cannot disagree and nothing that was only
planned is recorded. The one thing a code cannot say is the drug. suggest() fills it in only when the whole dictation leaves no other reading; an empty box costs
the physician one click (the drugs that were named are offered), a wrong one is a wrong record. They see it on the note and before signing. Not said: it stays unknown, visibly, and a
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
NEEDS_DRUG = {"67028", "68200", "67515", "67500", "67027", "0465T"}
SURGERY = re.compile(r"6[5-8]\d{3}|0253T|0449T|0465T|0671T")          # CPT's eye surgery section, eye implants: a gonioscopy or an ultrasound billed as a procedure is no treatment
EYES = {"RT": ["OD"], "LT": ["OS"], "50": ["OD", "OS"], "E1": ["OS"], "E2": ["OS"], "E3": ["OD"], "E4": ["OD"]}       # E1-E4: the lids
EYE = {"OD": "right eye", "OS": "left eye"}

# What was said -> what is written down. The brand only when the brand was said; a strength only when it is certain. Longer names first.
DRUGS = [(re.compile(rf"\b(?:{said})\b", re.I), label) for said, label in [
    (r"eylea[- ]h\.?d\b\.?|high[- ]dose (?:eylea|aflibercept)|(?:eylea|aflibercept)[- ]high[- ]dose|(?:eylea|aflibercept),? 8[ -]?(?:mg|milligrams?)", "aflibercept 8 mg (Eylea HD)"), (r"eylea", "aflibercept 2 mg (Eylea)"),
    (r"aflibercept 2 ?(?:mg|milligrams?)", "aflibercept 2 mg"), (r"aflibercept", "aflibercept"), (r"vabysmo", "faricimab (Vabysmo)"), (r"faricimab", "faricimab"),
    (r"avastin", "bevacizumab (Avastin)"), (r"bevacizumab", "bevacizumab"), (r"lucentis", "ranibizumab (Lucentis)"), (r"byooviz", "ranibizumab (Byooviz)"),
    (r"cimerli", "ranibizumab (Cimerli)"), (r"ranibizumab", "ranibizumab"), (r"beovu", "brolucizumab (Beovu)"), (r"brolucizumab", "brolucizumab"),
    (r"syfovre", "pegcetacoplan (Syfovre)"), (r"pegcetacoplan", "pegcetacoplan"), (r"izervay", "avacincaptad pegol (Izervay)"), (r"avacincaptad(?: pegol)?", "avacincaptad pegol"),
    (r"ozurdex", "dexamethasone implant (Ozurdex)"), (r"iluvien", "fluocinolone implant (Iluvien)"), (r"yutiq", "fluocinolone implant (Yutiq)"),
    (r"triesence", "triamcinolone (Triesence)"), (r"kenalog", "triamcinolone (Kenalog)"), (r"triamcinolone", "triamcinolone"),
    (r"pavblu", "aflibercept (Pavblu)"), (r"yesafili", "aflibercept (Yesafili)"), (r"opuviz", "aflibercept (Opuviz)"), (r"ahzantive", "aflibercept (Ahzantive)"),
    (r"enzeevu", "aflibercept (Enzeevu)"), (r"susvimo", "ranibizumab implant (Susvimo)"), (r"xipere", "triamcinolone (Xipere)"), (r"dexamethasone", "dexamethasone"),
    (r"vancomycin", "vancomycin"), (r"ceftazidime", "ceftazidime"), (r"ganciclovir", "ganciclovir"), (r"foscarnet", "foscarnet"), (r"methotrexate", "methotrexate")]]
_GIVEN = re.compile(r"\b(?:injected|given|gave|administered|performed)\b|\breceived\b(?=.*\btoday\b)", re.I)      # "received Eylea" alone may be last month
# Every other word such a sentence may hold. One unknown word or any number ("last", "11/10", "8 mg", "plan", "if", "not") and the physician is asked instead.
_PLAIN = set("""a an the in into to of with was were is and we i he she they patient this today visit injection injections injected intravitreal given gave administered performed
    received done completed uneventfully successfully well tolerated procedure sterile technique under standard fashion
    right left both eye eyes od os ou her his their through via pars plana quadrant superotemporal inferotemporal superonasal inferonasal""".split())
_WELL = re.compile(r"\b(?:without|with no|no|and no)(?: any| a| an)?(?: immediate| obvious| apparent)? (?:complications?|difficult(?:y|ies)|incidents?|issues?|problems?)\b", re.I)
_SIDE = {"OD": re.compile(r"\bod\b|\bright eye\b", re.I), "OS": re.compile(r"\bos\b|\bleft eye\b", re.I)}
_BOTH = re.compile(r"\bou\b|\bboth eyes\b", re.I)
_SHOT = re.compile(r"\binject\w*|\bimplant\w*|\bshots?\b|\bsub-?\s?(?:tenon|conj)\w*", re.I)
_LATER = re.compile(r"\W*(?:(?:(?:patient|she|he) )?(?:is )?here (?:today )?for\b|(?:plan\W+)?(?:continue|return|follow[- ]?up|f/?u|rtc|recheck|see (?:her|him|them|back))\b)", re.I)      # "return in 6 weeks for injection": the same drug, or none
_HISTORY = re.compile(r"\b(?:last visit|(?:interval |past )?history(?! of)|hpi|previous visit|prior visit)\b", re.I)
# Said anywhere, these can turn a plain sentence around, even without a verb: "The HD one." "Not done." "Wrong eye."
_DOUBT = re.compile(sr.CORRECTION.pattern + "|" + sr.TAKEN_BACK.pattern + r"|\b(?:oops|misspoke|mistake|instead|excuse me|my bad|hold on|strike|correct|i should say|was that|that was|"
                    r"wrong|hd|high[- ]dose|\d+ ?mg|biosimilar|sample|generic|other one|only the|not (?:done|given|performed|injected)|(?:was|is|did|could|were) ?n[o']t|"
                    r"abort\w*|cancel\w*|postpon\w*|declin\w*|refus\w*|defer\w*|held|unable|used|switch\w*|changed (?:to|from|the drug))\b", re.I)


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
            for eye in sorted({eye for m in p.modifiers for eye in EYES.get(m, [])}) or ["NA"]:
                out.append({"code": p.code, "name": NAMES.get(p.code) or trim(p.description)[:200] or f"Procedure {p.code}", "eye": eye})
    return out


def _given(text: str) -> dict[str, tuple[str, str]]:
    """{eye: (drug, the words)} when the whole dictation has one reading: every sentence that names a drug or an injection says only that this drug was
    given in this eye, once per eye. Anything else that touches it (history, a second injection, a correction, a dose) leaves everything empty."""
    out, later, rest, spans = {}, set(), text, sr.sentences(text)
    for n, (s, e) in enumerate(spans):
        said = " ".join(text[s:e].split())
        plain, named = _WELL.sub(" ", said), heard(said)
        if not named and not _SHOT.search(said):
            if len(re.findall(r"\w+", said)) <= 3 and (_BOTH.search(said) or any(rx.search(said) for rx in _SIDE.values())) and n and _SHOT.search(text[slice(*spans[n - 1])]):
                return {}                                       # "Injected Eylea OD today. OS."
            continue
        if _LATER.match(said) and not _GIVEN.search(said):
            later |= set(named)
            continue
        for rx, _ in DRUGS:
            plain = rx.sub(" ", plain)
        if len(named) != 1 or not _GIVEN.search(plain) or re.search(r"[?\d]", plain) or set(re.findall(r"[a-z]+", plain.lower())) - _PLAIN:
            return {}
        eyes = {"OD", "OS"} if _BOTH.search(plain) else {eye for eye, rx in _SIDE.items() if rx.search(plain)}
        if re.search(r"\b(?:right|left|both)\b(?! eyes?\b)", plain, re.I) or not eyes and out or None in out or eyes & set(out):
            return {}                                           # "patient left"; two injections that cannot be told apart
        out.update({eye: (named[0], said) for eye in eyes or {None}})
        rest = rest.replace(text[s:e], " ")
    return {} if later - {drug for drug, _ in out.values()} or _DOUBT.search(rest) or _HISTORY.search(text) and not all(re.search(r"\btoday\b", w, re.I) for _, w in out.values()) else out


def suggest(procedures, text: str) -> list[dict]:
    """done() plus the drug, where the dictation leaves no doubt which one was given in that eye."""
    rows, given = done(procedures), _given(text)
    need = [r["eye"] for r in rows if r["code"] in NEEDS_DRUG]
    if None in given:                                          # no eye said: only when one eye was billed
        given = {need[0]: given[None]} if len(need) == 1 else {}
    for r in rows:
        r["drug"], r["said"] = given.get(r["eye"], (None, None)) if r["code"] in NEEDS_DRUG and need.count(r["eye"]) == 1 else (None, None)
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
    left, out = list(details or []), []
    for r in done(procedures):
        d = next((d for d in left if (d.code, d.eye) == (r["code"], r["eye"])), None)
        if d:
            left.remove(d)                                     # the second of two alike gets the second answer
        row = conn.execute("INSERT INTO treatments (clinic_id, patient_id, encounter_id, code, name, eye, drug, lot, done_on, source, recorded_by) "
                           "VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, 'signed visit', %s) RETURNING *",
                           (pid, encounter_id, r["code"], r["name"], r["eye"], d and d.drug, d and d.lot, dos, user["sub"])).fetchone()
        if r["code"] in NEEDS_DRUG and not row["drug"]:
            task("clinical", ask_title(row), r["eye"] if r["eye"] != "NA" else None, "technician",
                 "The signed note does not say which drug it was. Look it up in the injection log or ask the physician, then add it on the patient's chart under Treatments.")
        out.append({k: row[k] for k in ("name", "eye", "drug", "lot")})
    return out


def drug_unknown(conn, task) -> bool:
    """Does this task ask for a drug the chart still lacks? Then a sentence in the task is not the answer: nobody would see it at the next visit."""
    return task["title"].startswith("Which drug was given?") and any(ask_title(r)[:300] == task["title"] for r in conn.execute(
        "SELECT * FROM treatments WHERE encounter_id = %s AND drug IS NULL AND removed_at IS NULL", (task["encounter_id"],)).fetchall())


HISTORY = ("SELECT t.*, u.full_name AS recorded_by_name, r.full_name AS removed_by_name, "
           "CASE t.eye WHEN 'OD' THEN coalesce(f.va_cc_od, f.va_sc_od) WHEN 'OS' THEN coalesce(f.va_cc_os, f.va_sc_os) END AS va, "
           "CASE t.eye WHEN 'OD' THEN f.iop_od WHEN 'OS' THEN f.iop_os END AS iop FROM treatments t JOIN users u ON u.user_id = t.recorded_by "
           "LEFT JOIN users r ON r.user_id = t.removed_by LEFT JOIN clinical_findings f ON f.encounter_id = t.encounter_id WHERE t.patient_id = %s ")


def history(conn, pid, removed=False) -> list[dict]:
    """Newest first, with that eye's vision and pressure measured at the visit it was given (NULL = not measured, or given elsewhere)."""
    rows = conn.execute(HISTORY + ("" if removed else "AND t.removed_at IS NULL ") + "ORDER BY t.done_on DESC, t.recorded_at DESC, t.eye", (pid,)).fetchall()
    return audit.read(conn, "treatments", rows, "treatment_id")
