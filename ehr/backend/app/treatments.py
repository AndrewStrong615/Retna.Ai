"""Treatments given: injections, lasers and other procedures per eye, with the drug, and the history the physician needs at the door (migration 038).

A signed visit's rows come from the procedures the physician signed, eye included, so the chart and the claim cannot disagree and nothing that was only
planned is recorded. The one thing a code cannot say is the drug, and it is never filled in from the dictation: two reviews found ordinary wordings
("She was given Avastin. ... Second dose today.") that every rule read wrongly. The drugs that were named are offered instead, one click each. Nobody
answers: it stays unknown, visibly, and a technician is asked. Nothing here blocks signing, except the same injection billed twice.
"""
import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from . import audit
from . import scribe_review as sr
from .textcheck import trim

NAMES = {"67028": "Intravitreal injection", "67210": "Focal laser", "67228": "Panretinal laser (PRP)", "66821": "YAG capsulotomy", "66761": "Laser iridotomy",
         "65855": "Laser trabeculoplasty (SLT)", "68200": "Subconjunctival injection", "67500": "Retrobulbar injection", "67027": "Intravitreal implant", "67515": "Sub-Tenon injection",
         "66984": "Cataract surgery", "66982": "Cataract surgery, complex"}
NEEDS_DRUG = {"67028", "68200", "67515", "67516", "67500", "67027", "0465T"}
SURGERY = re.compile(r"6[5-8]\d{3}|0253T|0449T|0465T|0671T")          # CPT's eye surgery section, eye implants: a gonioscopy or an ultrasound billed as a procedure is no treatment
EYES = {"RT": ["OD"], "LT": ["OS"], "50": ["OD", "OS"], "E1": ["OS"], "E2": ["OS"], "E3": ["OD"], "E4": ["OD"]}       # E1-E4: the lids
EYE = {"OD": "right eye", "OS": "left eye"}

# What was said -> the button. The brand only when the brand was said, a strength only when it was said. Longer names first.
DRUGS = [(re.compile(rf"\b(?:{said})\b", re.I), label) for said, label in [
    (r"eylea[- ]h\.? ?d\b\.?|high[- ]dose (?:eylea|aflibercept)|(?:eylea|aflibercept)[- ]high[- ]dose|(?:eylea|aflibercept),? (?:8|eight)[ -]?(?:mgs?|milligrams?)", "aflibercept 8 mg (Eylea HD)"),
    (r"eylea", "aflibercept (Eylea)"), (r"aflibercept", "aflibercept"), (r"vabysmo", "faricimab (Vabysmo)"), (r"faricimab", "faricimab"),
    (r"avastin", "bevacizumab (Avastin)"), (r"bevacizumab", "bevacizumab"), (r"lucentis", "ranibizumab (Lucentis)"), (r"byooviz", "ranibizumab (Byooviz)"),
    (r"cimerli", "ranibizumab (Cimerli)"), (r"ranibizumab", "ranibizumab"), (r"beovu", "brolucizumab (Beovu)"), (r"brolucizumab", "brolucizumab"),
    (r"syfovre", "pegcetacoplan (Syfovre)"), (r"pegcetacoplan", "pegcetacoplan"), (r"izervay", "avacincaptad pegol (Izervay)"), (r"avacincaptad(?: pegol)?", "avacincaptad pegol"),
    (r"ozurdex", "dexamethasone implant (Ozurdex)"), (r"iluvien", "fluocinolone implant (Iluvien)"), (r"yutiq", "fluocinolone implant (Yutiq)"),
    (r"triesence", "triamcinolone (Triesence)"), (r"kenalog", "triamcinolone (Kenalog)"), (r"triamcinolone", "triamcinolone"),
    (r"pavblu", "aflibercept (Pavblu)"), (r"yesafili", "aflibercept (Yesafili)"), (r"opuviz", "aflibercept (Opuviz)"), (r"ahzantive", "aflibercept (Ahzantive)"),
    (r"enzeevu", "aflibercept (Enzeevu)"), (r"susvimo", "ranibizumab implant (Susvimo)"), (r"xipere", "triamcinolone (Xipere)"), (r"dexamethasone", "dexamethasone"),
    (r"vancomycin", "vancomycin"), (r"ceftazidime", "ceftazidime"), (r"ganciclovir", "ganciclovir"), (r"foscarnet", "foscarnet"), (r"methotrexate", "methotrexate")]]


def _mentions(text: str) -> list[tuple[int, int, str]]:
    """Every place a drug is named: (start, end, button), in order."""
    at = []
    for rx, label in DRUGS:
        for m in rx.finditer(text):
            if not any(m.start() < e and s < m.end() for s, e, _ in at):
                at.append((*m.span(), label))
    return sorted(at)


def heard(text: str) -> list[str]:
    """Every drug the words name, in order: the one-click answers to "which one was it?"."""
    return list(dict.fromkeys(label for *_, label in _mentions(text)))


# Words around a drug's name that speak of another day's drug. They only decide which button stands LAST: nothing is hidden, nothing is chosen.
_BEFORE_IT = re.compile(r"\b(?:from|gave up on|giving up on|done with|out of|post|refractory to|reacted to|cost of|instead of|in place of|rather than|despite|response to|allerg\w* to|(?:inflammation|reaction|uveitis|vasculitis) (?:with|to|from)|no longer|used to be|treated with|status post|s/p|(?:stop|discontinu|fail)\w*|off|last (?:injection|treatment|one|dose|shot)(?: was| with| of)?|last|previous\w*|prior|after|since|history of|was on|not?|never|declin\w*|refus\w*)\W+(?:(?:the|her|his|their|on|of|with|to|monthly|several|multiple|more|\d+|one|two|three|four|five|six)\W+)*$", re.I)
_SWAPPED = re.compile(r"\b(?:switch|chang|replac|swap|transition|convert)\w*\W+(?:(?!(?:to|with|for|by)\b)\w+\W+){0,4}$", re.I)
_AFTER_IT = re.compile(r"^\W*(?:\w+[^\w,;]+){0,8}?(?:ago|fail(?:ed|ing)|(?:was |were |is )?(?:stopped|discontinued)|did(?: not|n'?t) (?:work|help)|last (?:visit|time|week|month|year)|in (?:19|20)\d\d|before|previously|denied|not covered|expired|not approved|ran out|stopped working|no longer|or rather|make that|that was|caused|sorry|wait|correction|scratch that|i mean|i meant)\b", re.I)
_GIVEN = re.compile(r"\b(?:inject\w*|gave(?! up)|given(?! (?:its|the|her|his|their|that|how|low|high)\b)|got|used(?! (?:to|in)\b)|administered|performed|placed)\b", re.I)
_TOOK_BACK = re.compile(r"^\W*(?:correction|wait|no,? wait|sorry|i mean|i meant|scratch that|actually)\b", re.I)


def drug_quotes(text: str) -> list[dict]:
    """The sentences that name a drug, shown above the buttons, with how each name stands in them: {"text", "drugs": [{"drug", "eyes", "past", "given"}]}.
    `eyes`, `past` and `given` only sort the buttons (web/lib/encounter/treatments.ts drugOffers), so that the drug just stopped is not the first one offered."""
    out, named = [], _mentions(text)
    for a, b in sr.sentences(text):
        here, drugs = [m for m in named if a <= m[0] < b], []
        parts = [(a + x, a + y) for x, y in sr.clauses(text[a:b])]
        for n, (s, e, label) in enumerate(here):
            before, after = text[here[n - 1][1] if n else a:s], text[e:here[n + 1][0] if n + 1 < len(here) else b]
            part = next((text[x:y] for x, y in parts if x <= s < y), text[a:b])
            past = _BEFORE_IT.search(before) or _AFTER_IT.match(after) or _SWAPPED.search(before) and re.match(r"\W*(?:(?:od|os|ou|the|in|right|left|both|eyes?)\W+)*(?:to|with|for|by)\b", after, re.I)
            drugs.append({"drug": label, "eyes": sorted(sr.sides(part) or sr.sides(text[a:b])), "past": bool(past), "given": not past and bool(_GIVEN.search(part))})
        if drugs and out and _TOOK_BACK.match(text[a:b]):             # "Eylea injected. Correction, that was Avastin."
            for d in out[-1]["drugs"]:
                d.update(past=True, given=False)
        if drugs:
            out.append({"text": text[a:b].strip()[:400], "drugs": drugs})
    return out


def done(procedures) -> list[dict]:
    """One line per eye for each treatment among the signed (or drafted) procedure codes."""
    out = []
    for p in procedures:
        if SURGERY.fullmatch(p.code):
            for eye in sorted({eye for m in p.modifiers for eye in EYES.get(m, [])}) or ["NA"]:
                out.append({"code": p.code, "name": NAMES.get(p.code) or trim(p.description)[:200] or f"Procedure {p.code}", "eye": eye})
    return out


def billed_twice(procedures) -> list[str]:
    """In a note the same treatment of the same eye is there once: a sentence about the last injection must not become a second one today. A line with
    another modifier (-59, -76, a lid) says why it is there again, and a biller may still bill one twice with the physician's yes (claims.py)."""
    eyes = [(p.code, eye) for p in procedures if p.code in NAMES and set(p.modifiers) <= {"RT", "LT", "50"} for eye in {eye for m in p.modifiers for eye in EYES[m]}]
    return [f"procedure {code} is listed twice for the {EYE[eye]}: remove one of the two" for code, eye in sorted(set(eyes)) if eyes.count((code, eye)) > 1]


def _said(v):
    if v and "\0" in v:
        raise ValueError("contains a character that cannot be stored")
    v = trim(v or "")
    return None if re.fullmatch(r"\W*(?:unknown(?: drug)?|not (?:known|recorded|said|sure|given|documented)|unsure|unclear|same|(?:don['\u2019]?t|do not) (?:know|remember|recall)|can(?:['\u2019]?t|not) (?:remember|recall)|none(?: given)?|no drug|nil|tbd|n[/.]?a)?[\W_]*", v, re.I) else v


Said = AfterValidator(_said)       # trimmed; blank or "unknown" = nobody said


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
        out.append({k: row[k] for k in ("code", "name", "eye", "drug", "lot")})
    return out


def drug_unknown(conn, task) -> bool:
    """Does this task ask for a drug the chart still lacks? Then a sentence in the task is not the answer: nobody would see it at the next visit."""
    return task["title"].startswith("Which drug was given?") and any(ask_title(r)[:300] == task["title"] for r in conn.execute(
        "SELECT * FROM treatments WHERE encounter_id = %s AND drug IS NULL AND removed_at IS NULL", (task["encounter_id"],)).fetchall())


HISTORY = ("SELECT t.*, u.full_name AS recorded_by_name, r.full_name AS removed_by_name, "
           "CASE t.eye WHEN 'OD' THEN coalesce(f.va_cc_od, f.va_sc_od) WHEN 'OS' THEN coalesce(f.va_cc_os, f.va_sc_os) END AS va, "
           "CASE t.eye WHEN 'OD' THEN f.iop_od WHEN 'OS' THEN f.iop_os END AS iop FROM treatments t JOIN users u ON u.user_id = t.recorded_by "
           "LEFT JOIN users r ON r.user_id = t.removed_by LEFT JOIN clinical_findings f ON f.encounter_id = coalesce(t.encounter_id, "   # corrected by hand: that day's visit
           "(SELECT e.encounter_id FROM encounters e WHERE e.patient_id = t.patient_id AND e.date_of_service = t.done_on AND e.status IN ('signed', 'billed') ORDER BY e.created_at DESC LIMIT 1)) WHERE t.patient_id = %s ")


def history(conn, pid, removed=False) -> list[dict]:
    """Newest first, with that eye's vision and pressure measured at the visit it was given (NULL = not measured here)."""
    rows = conn.execute(HISTORY + ("" if removed else "AND t.removed_at IS NULL ") + "ORDER BY t.done_on DESC, t.recorded_at DESC, t.eye", (pid,)).fetchall()
    return audit.read(conn, "treatments", rows, "treatment_id")
