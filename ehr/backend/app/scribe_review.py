"""Deterministic clinical cross-checks of a scribe draft against the dictation itself.

Why this file exists: scribe.review() used to check only that a quote exists, that its eye matches the field's
eye, hedged words, and the first IOP number. A draft whose quote was real but whose VALUE did not follow from it
(a changed number, a dropped "no", a medication filed under the wrong eye, a history sentence turned into an
order) passed unseen. The checks below compare every structured fact with the words it claims to come from.

Rules of this module:
- Pure functions on plain text and plain values: no model call, no network, no database, no clinical thresholds.
  Same input, same answer, microseconds per note. They work on ANY provider's output (mock or Claude).
- They never fix anything. Each returns (kind, field, message): the reviewer sees the conflicting words and the
  physician decides. A check fires only when the dictation gives clear evidence; where the text is merely worded
  differently it stays silent (a physician is not interrupted for a paraphrase).
- Kinds are the existing ones, so API schemas do not change: laterality / contradiction / unsupported (blocking,
  high priority), uncertain (blocking, an open ambiguity), missing (not blocking, something dictated but not filed).
- Technician values are never replaced: a dictated value that differs becomes a "contradiction" to acknowledge.
"""
import re
from functools import lru_cache

from . import redness

Item = tuple[str, str | None, str]     # (kind, field, message)

# ---------------------------------------------------------------- words, numbers, sentences

WORDNUM = {w: str(n) for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split())}
WORDNUM.update({"thirty": "30", "forty": "40", "fifty": "50", "twice": "2", "once": "1", "half": "0.5"})
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?|(?<![\w.])\.\d+")
EYE_WORDS = {"od", "os", "ou", "right", "left", "both", "eye", "eyes", "bilateral", "bilaterally", "each", "ocular"}
NEG = {"no", "not", "without", "negative", "absent", "denies", "none", "neither", "nor", "free", "never"}
STOP = set("a an the of in on at is are was were be been with and or to for by from as it its this that there has have "
           "had shows show showing noted seen some few mild? today uh um hmm i we he she they patient".split()) | EYE_WORDS | NEG
SEVERITY = {"trace", "mild", "moderate", "severe", "dense", "mature", "advanced", "early", "minimal", "large", "small"}


def words(text: str) -> list[str]:
    return list(_words(text))


@lru_cache(2048)      # _words, _numbers, _sides, _clauses: every check asks them about the same few clauses, again after every edit
def _words(text: str) -> tuple[str, ...]:
    """Lower-case tokens; keeps 0.5, 20/40 and 2+ together. Spoken numbers become digits."""
    t = re.findall(r"[a-z0-9]+(?:[./][a-z0-9]+)*\+?|\+", text.lower())
    return tuple(WORDNUM.get(w, w) if w in WORDNUM and w not in ("once", "twice", "half") else w for w in t)


def numbers(text: str) -> set[float]:
    return set(_numbers(text))


@lru_cache(2048)
def _numbers(text: str) -> frozenset[float]:
    out = set()
    for w in words(text):
        w = w.rstrip("+")
        if re.fullmatch(r"\d+(?:\.\d+)?|\.\d+", w):
            out.add(float(w))
    return frozenset(out)


def content(text: str) -> list[str]:
    return [w for w in words(text) if w not in STOP and w != "plus"]


def sentences(text: str) -> list[tuple[int, int]]:
    return list(_sentences(text))


@lru_cache(8)
def _sentences(text: str) -> tuple[tuple[int, int], ...]:
    """Every check asks this of the same dictation, some once per item: a review of a long one spent most of its time here."""
    out, start = [], 0
    for m in re.finditer(r"(?<=[.!?;])\s+|\n+", text):
        out.append((start, m.start()))
        start = m.end()
    out.append((start, len(text)))
    return tuple((s, e) for s, e in out if text[s:e].strip())


SIDE = re.compile(r"\b(od|os|ou|(?:(?<=the )|(?<=on )|(?<=in )|(?<=of ))right|right(?! (?:away|now|after|before)\b)|left|both eyes?|both|bilateral(?:ly)?|each eye|ocular)\b", re.I)


def sides(text: str) -> set[str]:
    return set(_sides(text))


@lru_cache(2048)
def _sides(text: str) -> frozenset[str]:
    out = set()
    for m in SIDE.finditer(text):
        w = m.group(1).lower()
        if w in ("od", "right"):
            out.add("OD")
        elif w in ("os", "left"):
            out.add("OS")
        elif w != "ocular":
            out |= {"OD", "OS"}
    return frozenset(out)


CLAUSE_SPLIT = re.compile(r"[,;]|\.(?=\s|$)|\b(?:but|while|whereas|however|except)\b|\band\b(?=[^,;.]*\b(?:od|os|ou|right|left|both)\b)", re.I)


def clauses(text: str) -> list[tuple[int, int]]:
    return list(_clauses(text))


@lru_cache(2048)
def _clauses(text: str) -> tuple[tuple[int, int], ...]:
    out, start = [], 0
    for m in CLAUSE_SPLIT.finditer(text):
        out.append((start, m.start()))
        start = m.end()
    out.append((start, len(text)))
    return tuple((s, e) for s, e in out if text[s:e].strip())


def locate(text: str, quote: str) -> tuple[int, int] | None:
    """Where the quote sits in the dictation (tolerates case and punctuation), or None."""
    parts = re.findall(r"[A-Za-z0-9/+.%]+", quote)
    if not parts:
        return None
    m = re.search(r"[^A-Za-z0-9]*".join(re.escape(p.strip(".")) if p.strip(".") else re.escape(p) for p in parts), text, re.I)
    return (m.start(), m.end()) if m else None


def _sentence_at(text: str, pos: int) -> tuple[int, int]:
    for s, e in sentences(text):
        if s <= pos <= e:
            return s, e
    return 0, len(text)


# ---------------------------------------------------------------- hedging, history, planning, corrections

HEDGE = re.compile(
    r"\b(possibl[ey]|maybe|probabl[ey]|likely|questionabl[ey]|i think|i believe|i suspect|suspect(?:ed)?|suspicious|"
    r"not sure|unclear|r/o|rule out|cannot (?:be )?(?:rule[d]? out|exclude[d]?)|can ?not (?:be )?(?:rule[d]? out|exclude[d]?)|"
    r"can'?t (?:rule out|exclude|tell)|not excluded|unable to (?:exclude|tell)|appears?|seems?|suggestive|equivocal|"
    r"borderline|could be|might|may be|question of|versus|vs\.?)\b|\?", re.I)
HIST = re.compile(
    r"\b(history of|hx of|h/o|s/p|status post|previously|previous visit|prior(?! auth)|last (?:visit|year|week|month)|"
    r"\w+ (?:days?|weeks?|months?|years?) ago|(?:days?|weeks?|months?|years?) ago|was (?:done|performed|taken|placed|lasered|"
    r"treated|stopped)|were (?:stopped|done|taken)|had|resolved|already|earlier)\b", re.I)
NOW = re.compile(r"\b(today|now|currently|present(?:ly)?|this visit)\b", re.I)
PLANNED = re.compile(
    r"\b(will|plan(?:ned|s)?|schedule[d]?|order|repeat|next visit|again|recheck|then|needs?|should|consider|recommend\w*|"
    r"upcoming|future|overdue|has not|have not|not (?:been )?done|due|after|in (?:\d+|a|an|one|two|three|four|five|six|"
    r"seven|eight|nine|ten|twelve) (?:day|week|month|year)s?|annual\w*)\b", re.I)
NEGATED = re.compile(r"\b(no|not|without|declined|deferred|didn'?t|never)\b", re.I)
CORRECTION = re.compile(
    r"\b(correction|correct that|actually|scratch that|i meant|i mean|make that|no wait|wait|sorry|let me recheck(?: that)?|"
    r"recheck that|on second look|rather|that'?s the (?:left|right)|no,)", re.I)


TO_WAIT = re.compile(r"\b(?:to|can|will|would rather|'ll) wait\b", re.I)      # "she wants to wait": a decision about surgery, no correction


SENT_FOR = re.compile(r"\W*(?:(?:she|he|they|patient|pt|new patient) )?(?:is |was )?(?:here|referred|sent|seen)\b[^,;]*\bfor\b", re.I)


def _about_the_disease(scope: str, clause: tuple[int, int], finding: str, at: int) -> bool:
    """"Macula flat both eyes, assessment: possible glaucoma": the doubt is about a disease that the finding (at that place) does not name, and stands behind
    the spoken heading; or it is why the patient was sent ("Referred for suspicious nerves, cornea clear"). Any other doubt counts for the whole sentence."""
    from . import diagnoses, spoken_headings      # they import this module
    a, b = clause
    if at >= b and SENT_FOR.match(scope[a:b]):
        return True
    if not any(at < m.end() <= b and "plan" not in m[0].lower() for m in spoken_headings.INSIDE.finditer(scope)):
        return False
    stems = lambda t: {w[:5] for w in content(t) if len(w) > 4}      # noqa: E731       "macula edema": the same thing as "possible macular edema"
    named = [rx for _, rx, _ in diagnoses.CONCEPTS if rx.search(scope[a:b])]
    return bool(named) and not any(rx.search(finding) for rx in named) and not stems(finding) & stems(scope[a:b])


def hedged(text: str, quote: str, eye: str | None) -> str | None:
    """A hedge word that applies to this finding: in the quote or in its dictated sentence, not one aimed at the other eye."""
    spot = locate(text, quote)
    s, e = _sentence_at(text, spot[0]) if spot else (0, 0)
    scope = text[s:e] + " " + quote
    for m in HEDGE.finditer(scope):
        c = next(((a, b) for a, b in clauses(scope) if a <= m.start() <= b), (0, len(scope)))
        cs = sides(scope[c[0]:c[1]])
        if eye and cs and eye not in cs:
            continue                          # "... possibly OS 1+": the hedge is about the other eye
        if spot and spot[1] <= e and not HEDGE.search(quote) and _about_the_disease(scope, c, quote, spot[0] - s):
            continue
        return m.group(0)
    return None


def superseded_regions(text: str) -> list[tuple[int, int, set]]:
    """Spans of the dictation the physician took back: the words before "actually/correction/scratch that" in the same
    sentence, or the whole previous sentence when the correction opens its own sentence. The third item is the eyes the
    correcting words name (empty if none), so a correction aimed at one eye does not undo the other."""
    out, spans = [], sentences(text)
    for m in CORRECTION.finditer(text):
        for i, (s, e) in enumerate(spans):
            if s <= m.start() <= e:
                lead = text[s:m.start()].strip(" ,;")
                after = sides(text[m.end():e])
                if len(words(lead)) >= 2:
                    out.append((s, m.start(), after))
                elif i > 0:
                    out.append((*spans[i - 1], after))
                break
    return out


def _inside(span, regions) -> bool:
    return any(a <= span[0] and span[1] <= b + 1 for a, b, *_ in regions)


# ---------------------------------------------------------------- structures

STRICT = {  # unmistakable names: a quote that holds one of these is about that structure
    "lids": r"lids?|lashes|eyelids?",
    "conjunctiva": r"conj(?:unctiva)?|sclera",
    "cornea": r"cornea|corneal",
    "anterior_chamber": r"anterior chamber|a/c|ac|cells?|flare",
    "iris": r"iris",
    "lens": r"lens|iol|cataract|pseudophak\w*",
    "vitreous": r"vitreous|pvd|floaters?",
    "macula": r"macula|macular|fovea\w*",
    "optic_nerve": r"optic|nerve|discs?|disks?|c/d|cup",
    "vessels": r"vessels?|arteriol\w*|venous",
    "periphery": r"periphery|peripheral",
    "pupils": r"pupils?|perrla|rapd|apd",
    "visual_fields": r"visual fields?|fields?|cvf",
}
BROAD = {  # words that may stand for a structure when the name itself is not repeated
    "lens": r"nuclear|sclerosis|cortical|psc|capsul\w*|pcio|posterior chamber",
    "cornea": r"kpd|keratitis|epithel\w*|infiltrate|edema|ulcer|stromal|k",
    "macula": r"drusen|cme|edema|fluid|subretinal|rpe|retina|retinal",
    "optic_nerve": r"rnfl|pallor|cupping|ratio",
    "vitreous": r"hemorrhage|cells?",
    "periphery": r"retina|retinal|tear|detachment|lattice|holes?",
    "iris": r"rubeosis|synech\w*|transillumination",
    "vessels": r"av|nicking|retina|retinal",
    "conjunctiva": r"injection|injected|pterygium|follicles?|chemosis|erythema|white",
    "anterior_chamber": r"hyphema|hypopyon|quiet|deep",
    "lids": r"ptosis|blephar\w*|chalazion",
    "pupils": r"reactive|round|equal",
    "visual_fields": r"constricted|defect|scotoma|full",
}
STRICT_RE = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in STRICT.items()}
OWN_RE = {k: re.compile(rf"\b(?:{v}{'|' + BROAD[k] if k in BROAD else ''})\b", re.I) for k, v in STRICT.items()}


def family(field: str) -> str:
    return field[:-3] if field[-3:] in ("_od", "_os") else field


def eye_of(field: str) -> str | None:
    return field[-2:].upper() if field[-3:] in ("_od", "_os") else None


def _other(eye: str) -> str:
    return "OS" if eye == "OD" else "OD"


# ---------------------------------------------------------------- exam findings against their quotes

def check_finding(field: str, value: str, quotes: list[str], transcript: str) -> list[Item]:
    """Everything that can be wrong between ONE finding and the words it cites (the quote must already exist)."""
    out: list[Item] = []
    fam, eye = family(field), eye_of(field)
    if fam not in STRICT:
        return out
    qtext = " ".join(quotes)
    vt_all = set(content(value))
    vt = [w for w in content(value) if w not in ("normal", "clear")]
    # 1. the quote must be about this structure (a correct quote attached to the wrong field)
    named = [k for k, rx in STRICT_RE.items() if k != fam and rx.search(qtext)]
    if named and not OWN_RE[fam].search(qtext):
        out.append(("unsupported", field, f"{field}: its quote is about {named[0].replace('_', ' ')}, not {fam.replace('_', ' ')}"))
        return out
    # 2. numbers: every number in the finding must be in the quote
    extra = sorted(numbers(value) - numbers(qtext))
    if extra:
        shown = ", ".join(f"{n:g}" for n in extra)
        out.append(("unsupported", field, f"{field}: value has {shown}, but its quote says "
                    f"{', '.join(f'{n:g}' for n in sorted(numbers(qtext))) or 'no number'}"))
    # 2b. several quotes for one field, and a measurement in one of them that the value does not carry
    if len(quotes) > 1:
        lost = [q for q in quotes if numbers(q) - numbers(value)]
        if lost and not extra:
            out.append(("uncertain", field, f"{field}: cites \"{' '.join(lost[0].split())}\" but the value \"{value}\" does not carry its number"))
    # 3. a severity word that the quote contradicts
    vs, qs = SEVERITY & set(words(value)), SEVERITY & set(words(qtext))
    if vs - qs and qs and not extra:
        out.append(("unsupported", field, f"{field}: value says {sorted(vs - qs)[0]}, quote says {sorted(qs)[0]}"))
    # 4. negation: the value must say what the quote says, present or absent
    qw, vw = words(CORRECTION.sub(" ", qtext)), words(value)
    anchor = next((w for w in vw if w in vt_all and w in qw), None)
    if anchor and not extra:
        qi, vi = qw.index(anchor), vw.index(anchor)
        q_neg = any(w in NEG for w in qw[max(0, qi - 4):qi])
        v_neg = any(w in NEG for w in vw[max(0, vi - 4):vi])
        if q_neg != v_neg:
            out.append(("unsupported", field, f"{field}: value says \"{value}\" but the dictation says "
                        f"\"{qtext.strip()}\" ({'absent' if q_neg else 'present'})"))
    # 5. eye: the words that support this value must belong to this eye (several eyes in one quote)
    if eye and sides(qtext) == {"OD", "OS"} and vt and not CORRECTION.search(qtext):
        sup = [sides(qtext[a:b]) for a, b in clauses(qtext) if set(vt) & set(words(qtext[a:b]))]
        if sup and all(s and eye not in s for s in sup):
            out.append(("laterality", field, f"{field}: the words supporting \"{value}\" are dictated for {_other(eye)}"))
    return out


def check_time(field: str, value: str, quotes: list[str], transcript: str) -> list[Item]:
    """A finding whose supporting words are all history (not today's exam)."""
    vt = set(content(value)) - {"normal", "clear"}
    for q in quotes:
        spot = locate(transcript, q)
        if not spot or not vt:
            continue
        s, e = _sentence_at(transcript, spot[0])
        sup = [transcript[s + a:s + b] for a, b in clauses(transcript[s:e]) if vt & set(words(transcript[s + a:s + b]))]
        if sup and all(HIST.search(c) and not NOW.search(c) for c in sup):
            return [("uncertain", field, f"{field}: the dictation reads as history (\"{sup[0].strip()}\"), not today's finding")]
    return []


# ---------------------------------------------------------------- measurements

IOP_SENT = re.compile(r"\b(iop|pressures?|intraocular(?! (?:lens|implant|foreign)\b)|tension|tonometry)\b", re.I)
# "Phaco right eye on January 14.": a number right behind the name of a month is a date, no pressure. "may" is mostly a verb: only as "May" or "on may".
MONTH_DAY = re.compile(r"\b(?:(?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|(?<=on )may)|May)\.? (?:the )?(?:[12]?\d|3[01])\b(?!\.\d)(?!,? ?(?:in |on )?(?:the )?(?i:right|left|od|os|ou|both|and|/)\b)(?! ?/)")
UNIT_AFTER = re.compile(r"^\s*(?:days?|weeks?|wks?|months?|mos?|years?|yrs?|hours?|hrs?|percent|%|times|drops?|mg|minutes)\b", re.I)
GRADE_AFTER = re.compile(r"^\s*(?:\+|plus\b)", re.I)        # "15 left, cornea clear, lens 1 plus": 1 is a grade, no pressure
CUP = re.compile(r"\b(?:nerves?|discs?|cups?|cupping|cup[- ]to[- ]disc|c ?/ ?d|c ?: ?d)\b", re.I)
LASER = re.compile(r"\b(?:laser|slt|alt|prp|yag|photocoagulation|trabeculoplasty)\b", re.I)
SPOTS = re.compile(r"^\s*(?:laser )?(?:spots|shots|burns|applications)\b", re.I)
BEYOND = re.compile(r"\b(?:vice versa|mix(?:ed)? up|wrong|opposite|exchang\w*|sixty|seventy|eighty|ninety|hundred)\b", re.I)     # a correction no other word gives away, or a pressure WORDNUM does not hold
COMPARE = re.compile(r"\b(higher|lower|more|less|than|difference|above|below|greater|compared)\b", re.I)


def _near(sent: str, a: int, b: int) -> bool:
    """At most 3 plain words (no digits, no sentence break) between two positions."""
    gap = sent[a:b]
    return not re.search(r"\d|[.;]", gap) and len(re.findall(r"[A-Za-z]+", gap)) <= 3


SWAPPED = re.compile(CORRECTION.pattern + r"|\b(?:other way|revers\w+|swap\w*|switch\w*|backwards?|flip\w*|other order|first)\b", re.I)


def _no_pressure(sent: str, n: re.Match) -> bool:
    """"Pressure 23 right, 22 left, optic nerve 0.4 both eyes", "SLT left eye, 100 spots": a cup below 1 behind its nerve, a count of laser spots."""
    since = sent[max([m.end() for m in IOP_SENT.finditer(sent[:n.start()])], default=0):n.start()]
    return float(n.group()) < 1 and "." in n.group() and bool(CUP.search(since) or re.match(r"\s*cups?\b", sent[n.end():], re.I)) \
        or bool(SPOTS.match(sent[n.end():])) and (float(n.group()) > 80 or bool(LASER.search(since)))


def _pressures(sent: str, nums: list) -> tuple[dict[str, list[float]], list[float]]:
    """These numbers of a sentence, each to the eye next to it: ({'OD': [23], 'OS': [22]}, the numbers without an eye)."""
    got: dict[str, list[float]] = {"OD": [], "OS": []}
    marks, claimed, unsided, prev_end = [(m.start(), m.end(), sides(m.group(0))) for m in SIDE.finditer(sent)], set(), [], 0
    for n in nums:
        before = [x for x in marks if prev_end <= x[0] and x[1] <= n.start() and x[0] not in claimed and _near(sent, x[1], n.start())]
        after = [x for x in marks if n.end() <= x[0] and x[0] not in claimed and _near(sent, n.end(), x[0])]
        # a grade still takes its eye ("4+ injection OD, pressure 9 right"), but not the pressure's ("lens 4 plus, pressure right 30")
        grade = float(n.group()) <= 4 and GRADE_AFTER.match(sent[n.end():])
        if grade:
            after = [x for x in after if not IOP_SENT.search(sent[n.end():x[0]])]
        pick = before[-1] if before else after[0] if after else None
        if pick:
            claimed.add(pick[0])
            for eye in () if grade else pick[2]:
                got[eye].append(float(n.group()))
        elif not grade:
            unsided.append(float(n.group()))
        prev_end = n.end()
    return got, unsided


def dictated_iop(transcript: str) -> dict[str, list[float]]:
    """Every pressure the physician says, per eye, in the order said ({'OD': [18, 16]}). A short sentence right after a
    pressure sentence ("Correction, OD 16.") is read as more pressure."""
    got: dict[str, list[float]] = {"OD": [], "OS": []}
    prev_iop = False
    for s, e in sentences(transcript):
        sent = transcript[s:e]
        lead = len([w for w in content(CORRECTION.sub(" ", sent)) if not re.fullmatch(r"[\d.]+", w)])
        is_iop = bool(IOP_SENT.search(sent)) or (prev_iop and lead <= 1 and NUMBER.search(sent) is not None)
        prev_iop = is_iop
        if not is_iop or COMPARE.search(sent):
            continue
        sent = re.sub(r"\b(" + "|".join(k for k in WORDNUM if k not in ("once", "twice", "half")) + r")\b",
                      lambda m: WORDNUM[m.group(1).lower()], sent, flags=re.I)
        sent = MONTH_DAY.sub(lambda m: " " * len(m[0]), sent)
        nums = [m for m in NUMBER.finditer(sent) if not UNIT_AFTER.match(sent[m.end():])
                and not re.match(r"\s*(?:/|over|slash)\s*\d", sent[m.end():])
                and not re.search(r"\d\s*(?:/|over|slash)\s*$", sent[:m.start()])]
        marks = [(m.start(), m.end(), sides(m.group(0))) for m in SIDE.finditer(sent)]
        # "both eyes, pressure 25 and 24": one value per eye, the right one first as it is charted, not 25 in both
        if len(nums) == 2 and len(marks) == 1 and marks[0][2] == {"OD", "OS"} and marks[0][1] <= nums[0].start() \
                and re.fullmatch(r"\s+and\s+", sent[nums[0].end():nums[1].start()], re.I) and all(float(n.group()) <= 80 for n in nums) \
                and not SWAPPED.search(sent + " " + (near := next((transcript[a:b] for a, b in sentences(transcript) if a >= e), ""))) and len(sides(near)) != 1:
            got["OD"].append(float(nums[0].group()))
            got["OS"].append(float(nums[1].group()))
            continue
        # A cup or a count of laser spots at the end is left out only when both eyes have a pressure without it and nothing is said behind it: else it is asked about.
        kept = list(nums)
        while kept and _no_pressure(sent, kept[-1]):
            kept.pop()
        near = sent + " " + next((transcript[a:b] for a, b in sentences(transcript) if a >= e), "")
        if kept != nums and not IOP_SENT.search(sent[nums[len(kept)].start():]) and not SWAPPED.search(near) and not BEYOND.search(near) and not re.search(r"\d", sent[nums[-1].end():]):
            own, loose = _pressures(sent, kept)
            nums = kept if all(got[x] or own[x] for x in own) and not loose else nums
        own, unsided = _pressures(sent, nums)
        for eye in own:
            got[eye] += own[eye]
        if len(unsided) >= 2 and not any(got.values()):
            got.setdefault("?", []).extend(unsided)
    return got


def check_iop(transcript: str, baseline: dict) -> list[Item]:
    out, said = [], dictated_iop(transcript)
    for eye in ("OD", "OS"):
        tech = baseline.get(f"iop_{eye.lower()}")
        if tech is None:
            continue
        mine = said.get(eye)
        if mine:
            if abs(mine[-1] - float(tech)) > 1e-9:      # the LAST value said wins (corrections), decimals count
                extra = f" (said {', '.join(f'{v:g}' for v in mine)})" if len(mine) > 1 else ""
                out.append(("contradiction", f"iop_{eye.lower()}",
                            f"IOP {eye}: dictated {mine[-1]:g}{extra}, technician measured {tech}"))
        elif said.get("?") and float(tech) not in said["?"]:
            out.append(("contradiction", f"iop_{eye.lower()}",
                        f"IOP: dictated {' and '.join(f'{v:g}' for v in said['?'])} without saying which eye; technician measured {eye} {tech}"))
    return out


VA_RE = re.compile(r"\b(\d{2,3})\s*(?:/|over|slash)\s*(\d{2,3})\b", re.I)
VA_CTX = (("sc", re.compile(r"uncorrected|without (?:correction|glasses)|unaided|\bsc\b|naked", re.I)),
          ("cc", re.compile(r"with (?:correction|glasses)|corrected|\bcc\b", re.I)),
          ("ph", re.compile(r"pinhole|\bph\b", re.I)))


# Vision too poor for the letter chart, as said -> as charted. "Full to finger counting" is the visual field test, not an acuity.
# LP is also a lumbar puncture and CF cystic fibrosis: the letters count only next to the vision or the eye.
_VISION = r"(?:(?<=\bvision )|(?<=\bva )|(?<=\bacuity )|(?<=\beye )|(?<=\bis )|(?<=\bo[dsu] )|(?<=\bo[dsu]: )|(?<=\bright )|(?<=\bleft )|(?<=\b[sc]c )|(?<=\beye: )|(?<=\bright: )|(?<=\bleft: )|(?<=\bjust )|(?<=\bnow ))\b{0}\b(?! (?:recommended|ordered|today|tomorrow|for)\b)" \
          r"|\b{0}\b(?= (?:vision|o[dsu]|(?:in |on )?(?:the |her |his )?(?:right|left)(?: eye)?)\b)|^\W*{0}\W*$"
LOW_VA = (("NLP", re.compile(r"\bno light perception\b|\bnlp\b", re.I)),
          ("LP", re.compile(r"(?<!\bno )\blight perception\b|" + _VISION.format("lp"), re.I)),
          ("HM", re.compile(r"\bhand[- ]?(?:motions?|movements?)\b|\bhm\b", re.I)),
          ("CF", re.compile(r"\bcount(?:ing|s)? (?:the )?fingers?\b|\bfinger[- ]counting\b|" + _VISION.format("cf"), re.I)))
PART = re.compile(r"[,;]|\band\b|\bbut\b", re.I)
FIELD_TEST = re.compile(r"\bfields?\b|\bconfrontation\b|\bfull to\b|\bcvf\b|\bquadrants?\b|\bperipheral\b", re.I)


ENDS = re.compile(r"(?:right|left|o[dsu]|both)(?: eyes?)?\s*(?:$|[.,;:)]|(?:and|but|while|right|left|o[dsu]|uncorrected|corrected)\b)", re.I)
FOLLOWS = re.compile(r"\W*(?:(?:in|on|for|from|with|the|his|her|is|vision)\W+)*", re.I)


def low_va(text: str) -> str | None:
    """The one chart code the words name, else None."""
    said = {code for code, rx in LOW_VA if rx.search(text)}
    return said.pop() if len(said) == 1 else None


def check_va(transcript: str, baseline: dict) -> list[Item]:
    """Each dictated acuity against the technician's. Its eye is the one named in its own part of the sentence ("20/40 right, 20/60 left"),
    else the nearest one named before it, else after it. An eye named before it that no earlier value took is compared too: "right eye,
    20/60 looking left" could be either, and a question too many costs one click."""
    out = []
    for s, e in sentences(transcript):
        sent = transcript[s:e]
        marks = [(p.start(), sides(p.group(0))) for p in SIDE.finditer(sent)]
        ctx = next((k for k, rx in VA_CTX if rx.search(sent)), None)
        low = [] if FIELD_TEST.search(sent) else [(m, code) for code, rx in LOW_VA for m in rx.finditer(sent)]
        values, taken = sorted([(m, None) for m in VA_RE.finditer(sent)] + low, key=lambda v: v[0].start()), set()
        for m, code in values:
            before = [x for x in marks if x[0] < m.start() and m.start() - x[0] < 45]
            after = [x for x in marks if x[0] >= m.end() and x[0] - m.end() < 30]
            nearest = before[-1] if before else after[0] if after else None
            lo = max((c.end() for c in PART.finditer(sent, 0, m.start())), default=0)
            hi = next((c.start() for c in PART.finditer(sent, m.end())), len(sent))
            own_after = [x for x in after if x[0] < hi]
            first = min(v.start() for v, _ in values if v.start() >= lo)
            if own_after and not any(lo <= x[0] < first for x in marks):        # "20/40 right eye 20/25 left eye": the eye follows its value
                pick = own_after[0]
            else:
                pick = nearest
            picks = [pick] if pick else []
            plainly_its = nearest is not pick and FOLLOWS.fullmatch(sent, m.end(), pick[0]) and ENDS.match(sent, pick[0])     # "20/60 left", not "20/60 worse than the left"
            if nearest and nearest is not pick and not (nearest[0] in taken and plainly_its):
                picks.append(nearest)
            taken.update(x[0] for x in picks[:1])
            said = code or f"{int(m.group(1))}/{int(m.group(2))}"
            for eye in sorted(set().union(*(x[1] for x in picks))):
                keys = [k for k in baseline if re.fullmatch(rf"va_(sc|cc|ph)_{eye.lower()}", k)]
                key = f"va_{ctx}_{eye.lower()}" if ctx else keys[0] if len(keys) == 1 else None
                if key and key in baseline and said != str(baseline[key]).partition(" ")[0]:
                    out.append(("contradiction", key, f"VA {eye}: dictated {said}, technician recorded {baseline[key]}"))
    return out


def check_chief_complaint(transcript: str, baseline: dict) -> list[Item]:
    cc = baseline.get("chief_complaint")
    if not cc:
        return []
    for s, e in sentences(transcript):
        if re.search(r"\bchief complaint\b", transcript[s:e], re.I):
            said, tech = sides(transcript[s:e]), sides(str(cc))
            if said and tech and said != tech:
                return [("contradiction", "chief_complaint",
                         f"chief complaint: dictated {'/'.join(sorted(said))}, technician recorded \"{cc}\"")]
    return []


# ---------------------------------------------------------------- medications

FREQ = re.compile(
    r"(?P<f4>\b(?:four|4) times(?: a| per)? ?(?:day|daily)?|\bqid\b)|(?P<f3>\b(?:three|3) times(?: a| per)? ?(?:day|daily)?|\btid\b)|"
    r"(?P<f2>\btwice(?: a| per)? ?(?:day|daily)?|\b(?:two|2) times(?: a| per)? ?(?:day|daily)?|\bbid\b)|"
    r"(?P<q>\bevery (?:(?P<qn>\d+|\w+) )?hours?|\bhourly\b|\bq(?P<qn2>\d+)h\b)|(?P<hs>at bedtime|\bqhs\b|nightly)|"
    r"(?P<prn>as needed|\bprn\b)|(?P<f1>\bonce(?: a| per)? ?(?:day|daily)?|\bdaily\b|\bqd\b|\bevery day\b|\bonce weekly\b)|"
    r"(?P<dur>\bfor (?P<dn>\d+|\w+) (?P<du>days?|weeks?|months?))|(?P<dose>\b(?P<don>\d+|one|two|a) drops?\b)", re.I)


CONC = re.compile(r"(\d+(?:\.\d+)?)\s*(percent|%|mg/ml|milligrams?|mg|mcg|units?)", re.I)
ROUTES = (("drops", re.compile(r"\b(?:drops?|gtts?|eye ?drops?)\b", re.I)), ("ointment", re.compile(r"\b(?:ointment|oint)\b", re.I)),
          ("oral", re.compile(r"\b(?:oral|po|by mouth|tablets?|pills?|capsules?)\b", re.I)),
          ("injection", re.compile(r"\b(?:injection|injected|intravitreal|subconjunctival)\b", re.I)))


def concentrations(text: str) -> set[str]:
    return {f"{float(m.group(1)):g}{'%' if m.group(2).lower() in ('percent', '%') else 'mg' if m.group(2).lower().startswith('milli') else m.group(2).lower()}" for m in CONC.finditer(text)}


def routes(text: str) -> set[str]:
    return {k for k, rx in ROUTES if rx.search(text)}


def sig_tokens(text: str) -> set[str]:
    out = set()
    for m in FREQ.finditer(text):
        g = m.lastgroup
        if m.group("q"):
            n = WORDNUM.get((m.group("qn") or "").lower(), m.group("qn") or m.group("qn2") or "1")
            out.add(f"q{n}h")
        elif m.group("dur"):
            n = WORDNUM.get(m.group("dn").lower(), m.group("dn"))
            out.add(f"for{n}{m.group('du').lower().rstrip('s')}")
        elif m.group("dose"):
            n = WORDNUM.get(m.group("don").lower(), "1" if m.group("don").lower() == "a" else m.group("don"))
            out.add(f"{n}drop")
        else:
            out.add(g)
    return out


SIG_WORDS = {"f4": "four times daily", "f3": "three times daily", "f2": "twice daily", "f1": "once daily", "hs": "at bedtime",
             "prn": "as needed", "q": "every hour"}


def sig_phrase(token: str) -> str:
    """A sig_tokens() name in the words a physician would say ("q1h" -> "every 1 hour"); the message must not show internals."""
    if token in SIG_WORDS:
        return SIG_WORDS[token]
    if m := re.fullmatch(r"q(\d+)h", token):
        return f"every {m.group(1)} hour" + ("s" if m.group(1) != "1" else "")
    if m := re.fullmatch(r"for(\w+?)(day|week|month)", token):
        return f"for {m.group(1)} {m.group(2)}" + ("s" if m.group(1) != "1" else "")
    if m := re.fullmatch(r"(\w+)drop", token):
        return f"{m.group(1)} drop" + ("s" if m.group(1) not in ("1", "one", "a") else "")
    return token


# "Cut the prednisolone to once a day for a week and then stop.": a course with its end, not a stopped drug. "Keep using the latanoprost": an
# instruction, not what she uses. The whole sentence is the physician's order about one drug (_one_drug), or the question stays.
THEN_STOP = re.compile(r"\s*(?:plan\W+)?(?:cut|reduce|decrease|lower) (?:the |her |his )?[^.;?]* for (?:another )?(?:\d+|[a-z]+) (?:more )?(?:days?|weeks?)\W+(?:and )?then stop\W*", re.I)
KEEP_USING = re.compile(r"\s*(?:(?:(?:mild|moderate|severe)\W+)?plan\W+)?(?:please )?keep (?:using|taking) (?:the |your |her |his )?(?!.*\?)", re.I)
STOP_MED = re.compile(r"\b(stop(?:ped)?|discontinue[d]?|d/c|hold|held|no longer|no new|off)\b", re.I)
START_MED = re.compile(r"\b(start|begin|prescribe|continue|rx|add|resume|restart|increase|decrease|taper|switch|change)\b", re.I)
REPORTED = re.compile(r"\b(taking|using|uses|reports|on|currently|has been|been using|compliant)\b", re.I)


def item_key(label: str, taken: dict) -> str:
    """Stable name of one list item: its words plus which occurrence of them it is ("timolol#2"). Two identical lines in a
    list therefore stay two items, and reordering the list does not change what an item is called."""
    base = "-".join(words(label)[:4]) or "item"
    taken[base] = taken.get(base, 0) + 1
    return f"{base}#{taken[base]}"


def _brand(name: str):
    """The pattern of every known name of this drug, when the list files it under its generic name ("Xalatan" -> latanoprost)."""
    from .ambient.lexicon import MED_RE           # here, not at the top: lexicon imports this module
    return next((rx for n, rx in MED_RE if n.lower() == name.lower()), None)


def _one_drug(sent: str) -> bool:
    from .ambient.lexicon import MED_RE           # here, not at the top: lexicon imports this module
    return len({m.start() for _, rx in MED_RE for m in rx.finditer(sent)}) == 1 and not NEGATED.search(sent)


_THEN_EYE = re.compile(r"\W*(?:(?:oh|and|well|but|i|we)\W+)*(?:sorry|oops|whoops|(?:no|nope|wait)(?=\s*[,.;:!\u2013\u2014-])|actually|correction|(?:i|we) (?:mean|meant)|make that|rather|my mistake|scratch that)\b"
                       r"(?:\W+(?:sorry|no|wait|actually|i|we|mean|meant|make that|the|in|for|to|not|only|patient's|his|her))*\W+(?:(?:right|left|both) eyes?|right|left|od|os|ou)"
                       r"(?:\W+(?:only|not|the|right|left|eye|od|os|sorry|please))*\W*", re.I)
_NOT_THAT = re.compile(r"\bnot\W+(?:(?:in|for|on|to|the|his|her|patient's)\W+)*(?:(?:right|left|both) eyes?|right|left|od|os|ou)\b", re.I)


def medication_issues(meds, transcript: str) -> list[dict]:
    """Every discrepancy between each listed medication and the dictation. One dict per issue:
    kind, field ("medications[<key>]"), code (machine name of the discrepancy), message, bound (the values it is about)."""
    out, taken = [], {}
    sents = [transcript[s:e] for s, e in sentences(transcript)]
    from .directions import lost, only_other_words                      # here, not at the top: directions imports this module
    gone = lost(meds, transcript)
    for at, m in enumerate(meds):
        field = f"medications[{item_key(m.name, taken)}]"
        base = {"drug": m.name, "eye": m.eye, "directions": m.sig}

        def add(kind, code, msg, **more):
            out.append({"kind": kind, "field": field, "code": code, "message": msg, "bound": {**base, **more}})
        name = [w for w in words(m.name) if len(w) > 3 and w not in ("drop", "drops", "ointment", "tablet", "eye")] or words(m.name)
        mine = [t for t in sents if any(re.search(rf"\b{re.escape(w)}", t, re.I) for w in name)]
        if not mine and (alias := _brand(m.name)):        # only when the filed name was never spoken
            mine = [t for t in sents if alias.search(t)]
        if not mine:
            add("unsupported", "not_in_dictation", f"{m.name}: not mentioned in the dictation")
            continue
        last = mine[-1]                                   # a later sentence is a correction of an earlier one
        want, quote = sides(last), " ".join(last.split())
        after = " ".join(sents[k + 1].split()) if (k := max(i for i, t in enumerate(sents) if t is last)) + 1 < len(sents) else ""
        then = sides(_NOT_THAT.sub(" ", after)) if _THEN_EYE.fullmatch(after) else set()      # "Start timolol OD twice daily. Sorry, left eye."
        if m.eye == "NA" and want:
            add("laterality", "eye_missing", f"{m.name}: dictated for {'/'.join(sorted(want))}, filed without an eye", dictated=quote)
        elif m.eye != "NA":
            have = {"OD"} if m.eye == "OD" else {"OS"} if m.eye == "OS" else {"OD", "OS"}
            if want and want != have:
                add("laterality", "eye_mismatch", f"{m.name}: dictated \"{quote}\" ({'/'.join(sorted(want))}), filed as {m.eye}", dictated=quote)
            elif want and then and then != have:      # it only adds a question: whatever was asked without that sentence is asked still
                add("laterality", "eye_mismatch", f"{m.name}: dictated \"{quote} {after}\", filed as {m.eye}", dictated=f"{quote} {after}")
            elif not want and not any(sides(t) for t in mine):
                add("uncertain", "eye_not_dictated", f"{m.name}: no eye in the dictation, filed as {m.eye}")
        said_all = " ".join(mine)
        said, filed = sig_tokens(said_all), sig_tokens(m.sig)
        new = filed - said
        if new and not (len(new) == 1 and not next(iter(new)).endswith("drop") and only_other_words(m.sig, said_all)):      # "BID" for "every twelve hours"
            add("contradiction", "directions_mismatch",
                f"{m.name}: filed directions \"{m.sig}\" differ from the dictation \"{quote}\" ({', '.join(sig_phrase(t) for t in sorted(new))} not dictated)"
                + (f". Also, {gone[at]['message']}" if at in gone else ""), dictated=quote, **({"lines": gone[at]["lines"], "lost": gone[at]["message"]} if at in gone else {}))
        elif at in gone:
            add("contradiction", "directions_lost", f"{m.name}: {gone[at]['message']}", dictated=gone[at]["quote"], lines=gone[at]["lines"])
        fc, dc = concentrations(f"{m.name} {m.sig}"), concentrations(said_all)
        if fc - dc and not only_other_words(" ; ".join(x[0] for x in CONC.finditer(f"{m.name} {m.sig}")), said_all):               # "1000 mg" for "one gram"
            add("contradiction", "concentration_mismatch",
                f"{m.name}: filed strength {', '.join(sorted(fc))}, dictation says {', '.join(sorted(dc)) or 'no strength'}", dictated=quote)
        fr, dr = routes(f"{m.name} {m.sig}"), routes(said_all)
        if fr and dr and not fr & dr:
            add("contradiction", "route_mismatch", f"{m.name}: filed as {'/'.join(sorted(fr))}, dictated as {'/'.join(sorted(dr))}", dictated=quote)
        stopped = STOP_MED.search(last) and not (STOP_MED.search(m.sig) and THEN_STOP.fullmatch(last) and len(STOP_MED.findall(last)) == 1 and _one_drug(last))
        if stopped and not START_MED.search(last):
            add("contradiction", "stopped_in_dictation", f"{m.name}: the dictation stops or holds it (\"{quote}\"), the list has it as a medication", dictated=quote)
        elif START_MED.search(last) and not STOP_MED.search(last) and STOP_MED.search(f"{m.sig}"):
            add("contradiction", "instruction_reversed", f"{m.name}: filed directions say stop/hold, the dictation starts or continues it (\"{quote}\")", dictated=quote)
        elif REPORTED.search(last) and not START_MED.search(last) and not ((k := KEEP_USING.match(last)) and last[k.end():].lower().startswith(tuple(name)) and _one_drug(last) and not re.search(r"\bif\b", last, re.I)):
            add("uncertain", "reported_use", f"{m.name}: reads as current use, no start/continue instruction dictated")
    return out


def check_medications(meds, transcript: str) -> list[Item]:
    return [(i["kind"], i["field"], i["message"]) for i in medication_issues(meds, transcript)]


# ---------------------------------------------------------------- orders, procedures, follow-up, plan text

# "Order a retina consult", "schedule consultation with cornea": the visit to a colleague is what is asked for. Only a specialty and
# plain adjectives may stand before "consult": "Order ESR CRP with rheumatology consult" asks for a test.
_SERVICE = (r"(?:(?:vitreo)?retinal?|corneal?|glaucoma|uveitis|neuro[\w-]*|oculoplastics?|plastics|pediatric\w*|rheumatology|neurology|endocrin\w*|dermatology|"
            r"cardiology|oncology|genetics|ent|low vision|ophthalmology|strabismus)")
_CONSULT = (rf"(?:(?:an?|the|urgent|stat|same|day|routine|outside|new|formal|second|specialist|{_SERVICE}) ){{0,6}}consult(?:ation)?s?\b"
            r"(?!'s| (?:back|patient|completed|done|cancel\w*|declined|deferred|not|labs?|lens|forms?|paperwork|oct|received|reports?|notes?|letters?|records?|results?|recommend\w*))")
ASK_CONSULT = (rf"(?:(?:\b(?:order|schedule|get|obtain|arrange|request|place|set up|book|needs?|refer(?:ral)? for|recommend|like|want|arrange for|get (?:her|him|them)|put in|up for|plan:?) ){_CONSULT}"
               rf"|\bconsult (?:with )?(?:the )?{_SERVICE}\b(?! (?:notes?|reports?|guidelines?)))")
SENT_TO = re.compile(rf"\b(?:to|see|with|from) (?:an? |the |our )?({_SERVICE})\b|\b({_SERVICE}) consult|\bconsult (?:the )?({_SERVICE})\b", re.I)
CONSULT = re.compile(rf"^\W*(?:plan\b\W*)?(?:please )?(?:{ASK_CONSULT}|{_CONSULT})"
                     r"(?=\W*$|\W+(?:o[dsu]|with|to|for|of|from|today|tomorrow|this|next|in|within|before|prior|and|asap|urgent\w*|stat|please|right|left|both)\b)", re.I)

# A plain request is a verb, the order's own words, an eye and perhaps when or what for; one word more ("Order OCT OS was declined",
# "Repeat OCT OS stable", "Send retina records OS") and it is not proof that this eye was asked for: the physician is still asked.
_LEAD = r"^\W*(?:(?:plan|please|also|then|and|sorry|actually|correction|no wait|wait|we will|we'll|i will|i'll|let's)\b\W*|no,\s*)*"
REQUEST = {True: re.compile(_LEAD + r"(?:refer|send|" + ASK_CONSULT + ")\\b", re.I),                    # a referral
           False: re.compile(_LEAD + r"(?:order|schedule|repeat|get|obtain|request|book)\b", re.I)}
FOR_WHAT = re.compile(r"\bfor (?!now\b)[a-z-]+(?: [a-z-]+)?\W*$", re.I)
PLAIN = set("""order schedule repeat get obtain request book refer send consult consultation evaluation eval please plan also then too well both
    sorry actually correction wait will let's again now next week weeks month months year years day days visit tomorrow urgent urgently
    asap stat routine soon her him them back me my""".split())
RESULT = re.compile(r"\b(?:shows?|showed|clear|normal|stable|flat|attached|dry|unchanged|intact|healthy|within normal)\b", re.I)
REFERS = re.compile(r"\b(?:refer\w*|send|consult\w*|arrange|request|schedule|book|see|needs?|urgent|eval\w*|now|today|next|weeks?|months?|rule|repeat|order|recheck|again|laser|days?|going|call|emergent\w*)\b", re.I)
# The next sentence limits what was just asked for: "Actually only right.", "Hold off on the left.", "Patient declined the left."
LIMITS = re.compile(rf"(?=.*\b(?:left|right|o[ds]|that|one|other)\b)(?=.*(?:{CORRECTION.pattern}|\b(?:only|just|instead|hold|declin\w*|refus\w*|"
                    r"defer\w*|disregard|delete|done|already|skip|cancel\w*|not|no|don't|doesn't|won't)\b))", re.I | re.S)
TAKEN_BACK = re.compile(r"\b(?:scratch that|never ?mind|strike that|cancel that|forget that)\b", re.I)      # "that" may be any order
# A whole sentence that cancels or takes something out ("Cancel the OCT.", "No visual field, just the OCT.", "Take out the timolol."): it names a test or a drug and asks for none, so
# no code, order or prescription may come from it. One short thing behind the verb; anything more ("Skip dilation, OCT done today") is read like every other sentence.
_TEST_NAMED = r"(?:(?:repeat )?(?:octs?|visual fields?|fields?|hvfs?|fundus photo\w*|photos?|topography|mri|imaging)(?: (?:of (?:the )?)?(?:macula|optic nerves?|nerves?|discs?|retina|cornea))?)"
_ITS_EYE = r"(?: (?:in |of |for )?(?:the )?(?:right eye|left eye|both eyes|od|os|ou))?"
# A second instruction in the sentence, or a time or a condition: then it asks for something after all ("We don't need to see him back for one year.", "Do not order the OCT until next month.")
_ONE_THING = r"(?!(?:start|begin|order|get|use|add|continue|switch|prescribe|give|change|do|did|done|and|then|but|instead|put|keep|repeat|schedule|refer|return|see|recheck|back|visits?|appointments?|until|till|before|after|" \
             r"unless|except|if|when|with|without|only|just|next|this|tonight|(?:mon|tues|wednes|thurs|fri|satur|sun)day|morning|days?|weeks?|months?|years?|wks?|mos?|soon|yet|follow[ -]?ups?)\b)"
# "Do not get the eye wet.", "Do not get makeup in the eye.": advice, unless a test or a referral is named right behind it
_A_TEST = r"(?:(?:the|an?|any|her|his|their|another|repeat|more|new|dilated|fundus|disc|external|humphrey|goldmann|optic|nerve|macul\w*|blood|corneal|anterior|segment|brain|retina\w*|glaucoma|cataract|\d\d-\d) )*" \
          r"(?:octa?s?|octs|(?:visual )?fields?|hvfs?|photo\w*|pictures?|topography|pachymetry|gonioscopy|mr[iav]|cta?|imaging|scans?|b-?scans?|ultrasounds?|angiogra\w+|icg|autofluorescence|faf|biometry|erg|labs?|(?:blood)?work|esr|crp|cbc|a1c|tests?|testing|refraction|referrals?|consults?|orders?|surgery|laser|injections?|biops\w+|cultures?)\b"
TAKES_OUT = re.compile(r"\W*(?:(?:please|actually|sorry|oh|wait|okay|ok|and|then|also|no(?=,)|i mean|let'?s|we (?:can|will))\b[\s,]*)*(?:"
                       rf"(?:take out|leave out|remove|delete|cancel|scratch|strike|never ?mind|forget|skip|no need for|(?:we )?(?:don'?t|do not) (?:start|prescribe|need|order|(?:get|do)(?= {_A_TEST}))) (?!that\b|it\b|this\b)(?:{_ONE_THING}[\w./%-]+ ?){{1,7}}"
                       rf"|take (?:{_ONE_THING}[\w./%-]+ ){{1,6}}out"
                       rf"|no (?:more |new )?{_TEST_NAMED}{_ITS_EYE}(?: (?:today|now|needed|necessary|please))?)(?:,? (?:please|thanks|thank you|instead))?\W*", re.I)
# "No visual field, just the OCT.": one test is taken out, the other one is wanted. Neither was done, so no code comes from it; the wanted one is asked about if the note lacks it (coverage.py).
_NOW_OR_NOT = r"(?: (?:today|now|needed|necessary|please))?"
JUST_THAT = re.compile(rf"\W*(?:(?:please|actually|sorry|oh|okay|ok)\b[\s,]*)*(?:no (?:more |new )?{_TEST_NAMED}{_ITS_EYE}{_NOW_OR_NOT},? (?:just|only) (?:the |an? )?(?P<a>{_TEST_NAMED}{_ITS_EYE}){_NOW_OR_NOT}"
                       rf"|(?:just|only) (?:the |an? )?(?P<b>{_TEST_NAMED}{_ITS_EYE}){_NOW_OR_NOT},? (?:and )?no {_TEST_NAMED}{_ITS_EYE}{_NOW_OR_NOT})\W*", re.I)
DISEASE = re.compile(r"\b(?:suspect|scar\w*|ulcer\w*|tears?|torn|holes?|detach\w*|haz[ey]|edema\w*|abrasion|thin\w*|trace|abnormal|dystrophy|h[ae]*morrhages?)\b", re.I)
ALSO = re.compile(r"\b(?:also|too|as well|both)\b", re.I)


def _wanted(order) -> set:
    return set(content(order.title)) - {"order", "repeat", "schedule", "obtain", "get", "refer"}


def _same_words(spans, transcript: str, want: set) -> list[str]:
    """The sentences sharing most words with an order. Several can tie: "Cornea clear OD. Refer to cornea OS." both hold "cornea"."""
    best, score = [], 0
    for s, e in spans:
        t = transcript[s:e]
        sc = len(want & set(content(t)))
        if sc > score:
            best, score = [t], sc
        elif sc and sc == score:
            best.append(t)
    return best


def _requests(o, said: list[str]) -> list[str]:
    plain = _wanted(o) | PLAIN
    return [t for t in said if REQUEST[o.kind == "referral"].search(t) and not re.search(r"\bno\b(?!,| wait)|\bnot\b|n't\b|\?", t, re.I)
            and all(w in plain or w[0].isdigit() for w in content(FOR_WHAT.sub("", t)))]


def _is_finding(o, sentence: str) -> bool:
    """An exam sentence that only shares the order's word: "Cornea clear OD", "Glaucoma suspect OD"; for a test, a result."""
    if REFERS.search(sentence):
        return False
    starts = (content(sentence)[:1] or [""])[0] in _wanted(o)
    if o.kind != "referral":
        return starts and bool(RESULT.search(sentence))
    return bool(HIST.search(sentence)) or starts and bool(RESULT.search(sentence) or DISEASE.search(sentence))


def _corrected(said: list[str]) -> bool:
    return any(CORRECTION.search(t) and not ALSO.search(t) for t in said)


def _eye_settled(o, said: list[str], filed: set, after: str) -> bool:
    """The first sentence with this order's words names another eye. The warning is dropped only when a plain request names this
    very eye, and the first sentence is accounted for: its eye is filed too, or it is a finding ("Cornea clear OD") and no request.
    after: the sentence following the last of them, which may take one eye back."""
    asks = _requests(o, said)
    named = sides(o.title)
    if named and named != ({"OD", "OS"} if o.eye == "OU" else {o.eye}) or LIMITS.search(after) and after not in said:
        return False
    if _corrected(said):
        return bool(asks) and asks[-1] is said[-1] and sides(said[-1]) == {o.eye}
    if o.eye == "OU":
        timed = any(intervals(t) or re.search(r"\bnext\b", t, re.I) for t in asks)      # one eye today, the other in six months: two orders
        return set().union(*map(sides, asks)) == {"OD", "OS"} and len(asks) == len(said) and not timed
    first = said[0]
    finding = first not in asks and _is_finding(o, first)
    if any(sides(t) - filed for t in asks):                 # an eye asked for that no order holds
        return False
    return any(sides(t) == {o.eye} for t in asks) and (finding or sides(first) <= filed and all(t in asks or not sides(t) - {o.eye} for t in said))


NO_EYE = re.compile(r"\b(?:mri|mra|ct|cta|x-?ray|carotid|doppler|chest)\b", re.I)      # images of the patient, not of one eye


# "Result of the corneal culture": the order plan_lines.taken() writes when something was taken today and sent away
SPECIMEN_RESULT = re.compile(r"\W*result of the (?=(?:.*\W)?(biops|cultur|patholog|swab|pcr))", re.I)


def order_issues(orders, transcript: str) -> list[dict]:
    from . import plan_lines      # imports this module, so not at the top
    out, taken = [], {}
    spans = [(s, e) for s, e in sentences(transcript)]
    filed: dict = {}                                      # the eyes each request is filed for ("OCT OD" and "OCT OS" are one request)
    for o in orders:
        filed.setdefault(frozenset(_wanted(o)), set()).update({"OD", "OS"} if o.eye == "OU" else {o.eye})
    for o in orders:
        field = f"orders[{item_key(o.title, taken)}]"
        base = {"order": o.title, "eye": o.eye, "kind": o.kind}

        def add(kind, code, msg, **more):
            out.append({"kind": kind, "field": field, "code": code, "message": msg, "bound": {**base, **more}})
        if (m := SPECIMEN_RESULT.match(o.title)) and re.search(rf"\b{m[1]}|\bhistolog|\bspecimen|\bpath\b|\bplated", transcript, re.I):      # its words are ours; that something was taken was said
            continue
        ot = _wanted(o)
        # a title without the heading it was dictated under ("Plan: OCT left eye." -> "OCT left eye") still belongs to that sentence, not to an earlier one;
        # that only told a result ("OCT right eye showed fluid.", "... went well."). One that asks for something or says it was done is still compared, and
        # a bare "Plan: refer to retina." names no eye and answers for none.
        planned = (sides(o.title) or o.kind == "test") and re.search(r"\bplan\s*(?:[:,]|is\b)\s*" + r"\s+".join(map(re.escape, o.title.rstrip(" .;").split())) + r"\s*(?:[.;\n]|$)", transcript, re.I)
        said = _same_words(spans, transcript, ot)
        if planned and _is_finding(o, re.sub(r"\bwent (?:very )?well\b", "normal", said[0], flags=re.I)):
            said = _same_words(spans, transcript, ot | {"plan"})
        best = said[0] if said else None
        if ot and best is None:
            add("unsupported", "not_in_dictation", f"order \"{o.title}\": nothing like it in the dictation")
            continue
        if best is None:
            continue
        cl = " ".join(best.split())
        done = re.search(r"earlier today|this morning|\b(?:was|were) (?:done|taken|performed|completed)\b", best, re.I)
        if (HIST.search(best) and not PLANNED.search(best) and not NOW.search(best)) or (done and not PLANNED.search(best)):
            add("unsupported", "already_done", f"order \"{o.title}\": the dictation says it was already done or is history (\"{cl}\")", dictated=cl)
        eyes, asks = filed[frozenset(ot)], _requests(o, said)
        look = [best]
        if _corrected(said[-1:]) and said[-1] in asks:       # "Order OCT OD. Sorry, order OCT OS.": what was said last counts
            look.append(said[-1])
        if best not in asks:                                       # "Cornea clear OD. Refer to cornea OS.", and nothing filed for OS
            finding = _is_finding(o, best) and not any(o.eye in sides(t) for t in asks)       # or: the only request is for the other eye
            look += [t for t in asks if finding or sides(t) - eyes][:1]
        rest = transcript[transcript.rfind(said[-1]) + len(said[-1]):] if said else ""
        after = next((rest[x:y] for x, y in sentences(rest)), "")
        for t in dict.fromkeys(look if o.eye != "NA" or not plan_lines.no_eye(o.title) else ()):
            sd = sides(t)
            if (o.eye == "NA" and (len(sd) == 1 or sd and o.kind == "imaging" and not NO_EYE.search(o.title)) or (o.eye in ("OD", "OS") and sd and sd != {o.eye}) or (o.eye == "OU" and len(sd) == 1)) \
                    and (TAKEN_BACK.search(transcript) or not _eye_settled(o, said, eyes, after)):
                cl = " ".join(t.split())
                add("laterality", "eye_mismatch", f"order \"{o.title}\": dictated for {'/'.join(sorted(sd))}, "
                    f"{'filed without an eye' if o.eye == 'NA' else 'filed as ' + o.eye}", dictated=cl)
                break
    return out


def check_orders(orders, transcript: str) -> list[Item]:
    return [(i["kind"], i["field"], i["message"]) for i in order_issues(orders, transcript)]


PROC_WORDS = {
    # "conjunctiva injected" is a red eye, not an injection: the verb needs a drug, "intravitreal", "inject today" or "was injected"
    "67028": re.compile(r"\binject\b|\binjections?\b|intravitreal|avastin|eylea|lucentis|vabysmo|bevacizumab|aflibercept|"
                        r"ranibizumab|\b(?:was|were|been) injected\b|\binjected (?:with|today)\b", re.I),
    "92134": re.compile(r"\boct\b", re.I), "92133": re.compile(r"\boct\b", re.I),
    "92250": re.compile(r"fundus photo", re.I),
}


# What physicians call a laser whose official name uses other words. It counts only in a clause that plainly says "done today" (_plainly_done):
# "we talked about LPI" is still asked about.
SPOKEN = {"66761": re.compile(r"\blpi\b|\biridotomy\b", re.I), "65855": re.compile(r"\bslt\b|\btrabeculoplasty\b", re.I),
          "67228": re.compile(r"\bprp\b|\bpan-?\s?retinal (?:laser|photocoagulation)\b", re.I)}
# only for the wording of the question: said under another name, so never "not mentioned"
OTHER_NAME = {**SPOKEN, **dict.fromkeys(("66821", "66761"), re.compile(r"\byag\b|\blpi\b|\biridotomy\b", re.I)), **dict.fromkeys(("67028", "68200", "67515"), re.compile(r"\binject\w*|\bkenalog\b|\btriamcinolone\b", re.I))}
# The whole clause may hold nothing else: "pressure check done today after SLT left eye", "consent for SLT done today" bill no laser
LASER_WORDS = set("""selective laser peripheral panretinal pan retinal photocoagulation trabeculoplasty iridotomy slt lpi prp fill performed done completed was
    we i the a in on to of today successfully uneventfully degrees spots shots at o clock""".split()) | EYE_WORDS - {"ocular"}
NOT_THE_LASER = re.compile(r"\b(?:non-?\s?)?(?:retinopath\w*|progressive|proliferative|extensive|diabetic)\b|\b(?:open|patent) (?:iridotomy|lpi)\b", re.I)      # a disease, an old opening


PLAN_LABEL = re.compile(r"(?:^|[.;\n])\s*(?:physician:\s*)?((?:(?:assessment|impression|a)\s*(?:and|&|/)\s*|treatment )?plan(?: for today)?|a\s*[/&]\s*p)\s*(?:is\b|[:.\n-])", re.I)
OTHER_LABEL = re.compile(r"(?:^|[.;\n])\s*(?:physician:\s*)?(?:exam\w*|(?:in[- ]office )?procedures?(?: note)?|findings|imaging|tests?|testing|diagnostics|results|interpretation|assessment|impression|hpi|history)\s*[:.\n]", re.I)
NOT_TODAYS = re.compile(r"\bafter \w+ injections\b|\bto be (?:given|injected|done)\b|\breturn \w+ for\b|\b(?:given|injected|administered|injection)\b[^,;.]*\b(?:tomorrow|on \d+/\d+)|\bpost\W+(?:eylea|avastin|lucentis|vabysmo)\b"
                        r"|\b(?:eylea|avastin|lucentis|vabysmo)\W+(?:(?!today)\w+\W+){0,2}?(?:postponed|rescheduled|withheld|deferred|on hold|can wait|elsewhere|related|(?:mon|tues|wednes|thurs|fri|satur|sun)day|in (?:january|february|march|april|may|june|july|august|september|october|november|december))\b"
                        r"|\b(?:from|reaction to|gets|receives) (?:eylea|avastin|lucentis|vabysmo)\b(?! to\b)", re.I)      # of a needle treatment
DONE = re.compile(r"\b(did|taken|captured|acquired|performed|done|completed|given|injected|administered|obtained|reviewed|show(?:s|ed|ing)?|reveal(?:s|ed)|demonstrate[sd]|tolerated)\b", re.I)


@lru_cache(8)
def _headings(text: str) -> tuple[list[int], list[int]]:   # once per dictation: in_plan is asked about every clause of it
    return [m.start(1) for m in PLAN_LABEL.finditer(text)], [m.end() for m in OTHER_LABEL.finditer(text)]


def in_plan(text: str, at: int) -> bool:
    """Is this place (the end of a clause) under a dictated "Plan:" heading? There, "OCT retina." is something wanted, not something done."""
    plans, others = _headings(text)
    start = max((x for x in plans if x <= at), default=None)
    return start is not None and not any(start < x <= at for x in others)


# "performed without complication" is done; "can be done without pain" is not
WENT_WELL = re.compile(r"(?<=\W)(?:without|with no|no)(?: any| a| an)?(?: immediate| obvious| apparent)? (?:complications?|difficult(?:y|ies)|incidents?|issues?|problems?)\b", re.I)
WAS_DONE = re.compile(r"\b(?:performed|done|completed|injected|given|administered|placed|inserted|removed)\b", re.I)
# "Avastin injection given OD without complication" says it was done, also without "today": only this wording, with nothing else in it
_EYE_SAID = r"(?:(?:in |to )?(?:the )?(?:od|os|ou|right eye|left eye|both eyes),? )"
JUST_DONE = re.compile(rf"^\W*(?:an? |the )?{_EYE_SAID}?(?:(?:{redness.EYE_DRUG}) )?(?:intra-?vitreal )?(?:(?:{redness.EYE_DRUG}) )?injections? {_EYE_SAID}?(?:was |were )?(?:performed|done|completed|given|administered) "
                       rf"{_EYE_SAID}?(?:without|with no) (?:any )?(?:complications?|difficulty|incident|problems?)\W*$", re.I)
NOT_YET = re.compile(r"\b(?:can|could|will|would|to be|should|may|might|if|when|usually|typically|often|not|want\w*|explain\w*|elsewhere|yesterday|tomorrow|(?:by|at) (?:the|her|his|an?|another|outside))\b", re.I)


# Only talk, papers or another day: "consent signed today for cataract surgery" is no surgery done today
CALLED_OFF = re.compile(r"\b(?:yesterday|last (?:mon|tues|wednes|thurs|fri|satur|sun)day|cancel\w*|holding(?! pressure)|on hold|held for|skip\w*)\b", re.I)
PAPERS = re.compile(r"\b(?:biometry|pre-?op\w*|approved|authoriz\w*|recommend\w*|consent\w*|discuss\w*|talked|counsel\w*|clearance)\b", re.I)
PAPERS_DONE = re.compile(r"^\W*(?:the )?(?:biometry|consent|counsel\w*|discussion|pre-?op (?:visit|exam|testing|measurements?))\b(?!.*\bthen\b)", re.I)


def _not_today(clause: str) -> bool:
    """"Avastin injected today" and "Eylea today as discussed" are plainly done today, whatever else the clause says."""
    now = NOW.search(clause)
    if now and WAS_DONE.search(clause):
        return bool(PAPERS_DONE.search(clause))
    talk = PAPERS.search(re.sub(r"\b(?:as|with|after) (?:\w+ )?(?:recommended|discussed|consent\w*)\b", " ", clause, flags=re.I))
    return bool(CALLED_OFF.search(clause) or now and talk and not (clause[:now.start()].strip(" .,;:") and now.start() < talk.start()))


def went_well(clause: str) -> str:
    """The clause without its "without complication", when it plainly says that something was done today; otherwise unchanged."""
    today = re.search(r"\btoday\b", clause, re.I) or JUST_DONE.match(clause)
    return WENT_WELL.sub(" ", clause) if today and WAS_DONE.search(clause) and not NOT_YET.search(clause) else clause


def _plainly_done(c, own, transcript: str) -> bool:
    """Is this laser said, under its everyday name, to be done today in exactly the billed eye, with no word about treating the other eye
    (own: the words of the code's description) and nothing corrected in or right after that sentence?"""
    rx, eye = SPOKEN.get(c.code), next((e for m, e in (("RT", {"OD"}), ("LT", {"OS"}), ("50", {"OD", "OS"})) if m in c.modifiers), None)
    if not rx or not eye:
        return False
    done, treated, spans = False, set(), sentences(transcript)
    unsure = re.compile(CORRECTION.pattern + r"|\b(?:oops|misspoke|mistake|fix that|i said|unable|strike|change|too|also|as well|stopped|could(?:n'?t| not)|did(?:n'?t| not))\b", re.I)
    for i, (s, e) in enumerate(spans):
        sent, after = transcript[s:e], transcript[slice(*spans[i + 1])] if i + 1 < len(spans) else ""
        for a, b in clauses(sent):
            cl = sent[a:b]
            if rx.search(cl) and "today" in words(cl) and WAS_DONE.search(cl) and all(w in LASER_WORDS or re.fullmatch(r"[\d.]+", w) for w in words(went_well(cl))) \
                    and not re.search(r"\?|\bif\b|\boops\b|\bmisspoke\b", sent + after, re.I) and not unsure.search(sent + " " + " ".join(transcript[x:y] for x, y in spans[i + 1:i + 3])) \
                    and not (sides(after) and len(words(after)) <= 5) and (re.match(r"\W*(?:assessment|impression|plan|oct)\b", after, re.I) or not sides(after) - eye):
                done = True
            if any(r.search(NOT_THE_LASER.sub(" ", cl)) for r in (rx, own)):
                treated |= sides(cl)
    return done and treated == eye


def procedure_issues(billing, transcript: str) -> list[dict]:
    """A procedure or test is billed only if some sentence says it was done today (not history, not planned, not refused)."""
    from . import order_details      # it is built on this module
    out = []
    for lines, name in ((billing.procedures, "procedures"), (billing.diagnostics, "diagnostics")):
        taken: dict = {}
        for c in lines:
            field = f"{name}[{item_key(c.code + ' ' + '-'.join(c.modifiers), taken)}]"
            base = {"code": c.code, "description": c.description, "modifiers": list(c.modifiers)}

            def add(kind, code, msg, **more):
                out.append({"kind": kind, "field": field, "code": code, "message": msg, "bound": {**base, **more}})
            rx = PROC_WORDS.get(c.code)
            if not rx:                      # a code with no built-in words: use the words of its own description
                dw = [w for w in content(c.description) if len(w) > 3]
                if not dw:
                    continue
                rx = re.compile(r"\b(?:" + "|".join(re.escape(w) for w in dw) + r")", re.I)
            if _plainly_done(c, rx, transcript):
                continue
            spots = [(s + a, s + b) for s, e in sentences(transcript) for a, b in clauses(transcript[s:e])
                     if rx.search(redness.within(transcript[s + a:s + b], transcript[s:e]))]
            mine = [transcript[a:b] for a, b in spots]
            by_needle = bool(re.search(r"inject|intravitreal", c.description, re.I))
            if mine and not any((NOW.search(t) or not (HIST.search(t) or PLANNED.search(t) or in_plan(transcript, z) and not DONE.search(t)))
                                and not NEGATED.search(went_well(t)) and not NOT_TODAYS.search(t) and not (name == "procedures" and _not_today(t)) for t, (_, z) in zip(mine, spots)):
                add("unsupported", "not_done_today", f"{c.code} {c.description}: the dictation only mentions it as history, plan or not done (\"{mine[0].strip()}\")",
                    dictated=mine[0].strip())
            elif by_needle and mine and not redness.prepared(transcript) and not any(redness.plain(t := transcript[a:b]) or redness.then_done(transcript[b:]) or redness.said_today(t, transcript) for a, b in spots) \
                    and not any(redness.plain(t) and not HIST.search(t) and not PLANNED.search(t) for s, e in sentences(transcript) for a, b in clauses(transcript[s:e]) if (t := transcript[s + a:s + b])):
                add("unsupported", "not_in_dictation", f"{c.code} {c.description}: \"{mine[0].strip()}\" may mean redness of the eye; no words say that a treatment was given",
                    dictated=mine[0].strip())
            elif by_needle and not mine and (red := redness.first(transcript[s + a:s + b] for s, e in sentences(transcript) for a, b in clauses(transcript[s:e]))):
                add("unsupported", "not_in_dictation", f"{c.code} {c.description}: \"{red}\" is redness of the eye; no treatment with a needle was dictated", dictated=red)
            elif not mine:
                add("unsupported", "not_in_dictation", f"{c.code} {c.description}: "
                    + ("dictated under another name, please check that it was done today in this eye" if c.code in OTHER_NAME and OTHER_NAME[c.code].search(transcript) else "not mentioned in the dictation"))
            if mine:                        # also next to "not done today": confirming that one must not hide a wrong side
                eye = next((e for m_, e in (("RT", "OD"), ("LT", "OS"), ("50", "OU")) if m_ in c.modifiers), None)
                said = set().union(*(sides(t) for t in mine))
                if eye and said and said != ({"OD", "OS"} if eye == "OU" else {eye}):
                    add("laterality", "eye_mismatch", f"{c.code}-{'/'.join(c.modifiers)}: dictated for {'/'.join(sorted(said))}",
                        dictated=mine[0].strip())
    return out + order_details.code_issues(billing, transcript, out)


def check_billed_today(billing, transcript: str) -> list[Item]:
    return [(i["kind"], i["field"], i["message"]) for i in procedure_issues(billing, transcript)]


UNIT = {"day": "day", "days": "day", "week": "week", "weeks": "week", "wk": "week", "wks": "week", "month": "month",
        "months": "month", "mo": "month", "mos": "month", "year": "year", "years": "year", "yr": "year", "yrs": "year"}
INTERVAL = re.compile(r"\b(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(days?|weeks?|wks?|months?|mos?|years?|yrs?)\b|"
                      r"\b(annual(?:ly)?|yearly)\b", re.I)


def intervals(text: str) -> list[tuple[int, tuple[float, str]]]:
    out = []
    for m in INTERVAL.finditer(text):
        if m.group(3):
            out.append((m.start(), (1.0, "year")))
        else:
            n = m.group(1).lower()
            out.append((m.start(), (float(WORDNUM.get(n, "1" if n in ("a", "an") else n)), UNIT[m.group(2).lower()])))
    return out


# The whole field says "only if needed". Whole wordings on purpose: "if it comes back in 2 weeks" names an interval and is read as one.
AS_NEEDED = re.compile(r"\W*(?:(?:follow[- ]?up|f/?u|return|come back|back|rtc|see (?:me|us)) )?(?:only )?(?:as needed|prn|if (?:needed|necessary|worse|"
                       r"(?:it|this|(?:the )?(?:symptoms?|redness|pain|problem)) (?:comes? back|returns?|recurs?|gets? worse|worsens?)))\W*", re.I)

SAID_AS_NEEDED = re.compile(r"\b(?:follow[- ]?up|f/?u|return|come back|back|rtc|see (?:me|us)) (?:only )?(?:as needed|prn|(?:only )?if)\b", re.I)
# "It should clear in two weeks", "red for three days", "two years ago": an interval that is no visit
SHOULD_CLEAR = re.compile(r"\b(?:should|will|usually) (?:\w+ )?(?:clear|resolve|heal|fade|improve|settle|go away)(?: up)?(?: on its own)?(?: in| within| over)?(?: about)? (?:\d+|[a-z]+) (?:days?|weeks?|months?)\b", re.I)
NO_VISIT = re.compile(SHOULD_CLEAR.pattern + r"|\b(?:for|over|last|past)(?: about| the last| the past)? (?:\d+|[a-z]+) (?:days?|weeks?|months?|years?)\b|\b(?:\d+|[a-z]+) (?:days?|weeks?|months?|years?) ago\b", re.I)
WEEKDAY = re.compile(r"\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|tomorrow|next (?:week|month|year))\b", re.I)


VISIT = re.compile(r"\b(?:return|come (?:in|back)|back|follow[- ]?up|f/?u|rtc|re-?check\w*|look at|see (?:me|us|you|her|him|them|it)|appointment|visit|check|removal|surgery|"
                   r"\d+(?:st|nd|rd|th)|january|february|march|april|may|june|july|august|september|october|november|december)\b", re.I)


def names_a_visit(text: str) -> bool:
    """Words for a return visit besides "follow up only if it comes back": "should heal in 2 days, recheck then"."""
    return bool(VISIT.search(re.sub(SAID_AS_NEEDED.pattern + r"[^.;,\n]*", " ", text, flags=re.I)))


def _only_as_needed(follow_up: str, transcript: str) -> bool:
    """The field says "only if needed", the physician said so of the visit, and no day or interval was dictated that could be a visit."""
    return bool(AS_NEEDED.fullmatch(follow_up) and SAID_AS_NEEDED.search(transcript)) and not intervals(NO_VISIT.sub(" ", transcript)) \
        and not WEEKDAY.search(transcript) and not names_a_visit(transcript)


def check_follow_up(follow_up: str | None, transcript: str) -> list[Item]:
    if not follow_up or _only_as_needed(follow_up, transcript):
        return []
    from . import paper_words                            # paper_words reads this module first
    if paper_words.only_a_paper(follow_up):              # "Return to work note for Monday": no visit
        return []
    mine = [v for _, v in intervals(follow_up)]
    if not mine:
        if re.search(r"tomorrow|next (?:week|month|visit|year)|prn|as needed|few|soon|call|when|morning|afternoon|"
                     r"weekly|monthly|daily|bedtime|annual|year", follow_up, re.I):
            return []
        return [("unsupported", "follow_up", f"follow-up \"{follow_up}\": no return interval in it")]
    said = intervals(transcript)
    kinds = {v for _, v in said}
    for v in mine:
        if v not in kinds:
            return [("unsupported", "follow_up", f"follow-up \"{follow_up}\": the dictation never says {v[0]:g} {v[1]}(s)")]
    cut = [m.start() for m in CORRECTION.finditer(transcript)] + [m.start() for m in re.finditer(r"\bno,", transcript)]
    late = [v for p, v in said if any(c < p for c in cut)]
    if late and not any(v in late for v in mine) and any(c for c in cut):
        return [("contradiction", "follow_up", f"follow-up \"{follow_up}\" was corrected later in the dictation to {late[-1][0]:g} {late[-1][1]}(s)")]
    return []


def check_superseded(field: str, value: str, quotes: list[str], transcript: str) -> list[Item]:
    """The physician took the words behind this value back ("actually", "correction", "scratch that")."""
    regions, out = superseded_regions(transcript), []
    spots = [loc for q in quotes if (loc := locate(transcript, q))]
    eye, said = eye_of(field), sides(" ".join(quotes))
    # "Vitreous OU clear. Actually vitreous OS ...": the correction names one eye, so the other eye's finding stands
    hit = [r for r in regions if any(_inside(sp, [r]) for sp in spots)]
    aimed_elsewhere = bool(eye) and len(said) > 1 and all(r[2] and eye not in r[2] for r in hit)
    if regions and spots and all(_inside(sp, regions) for sp in spots) and not aimed_elsewhere:
        out.append(("contradiction", field, f"{field}: the dictation corrects this afterwards (\"{' '.join(quotes[0].split())}\")"))
    m = CORRECTION.search(TO_WAIT.sub(lambda w: "-" * len(w[0]), value))
    # A bare leading marker ("Correction, wet AMD left eye") over words that are themselves the last, standing statement is
    # only a stray label: the content is right, so it is not worth a blocking interruption. A marker in the middle of a
    # value, or one whose value also carries the retracted words, still is.
    tail = value[m.end():].strip(" ,.:;-") if m else ""
    where = locate(transcript, tail) if tail else None
    stray_label = bool(m) and not value[:m.start()].strip() and bool(where) and not _inside(where, regions)
    if m and not stray_label:
        out.append(("contradiction", field, f"{field}: the value still contains a self-correction (\"{m.group(0)}\"); keep only the corrected words"))
    return out


def check_text(field: str, text: str | None, transcript: str, evidence=()) -> list[Item]:
    """Assessment / plan: numbers must be dictated, most content words must come from the dictation, it must not hold
    an exam finding's sentence, and it must not be words the physician took back."""
    if not text:
        return []
    out = check_superseded(field, text, [text], transcript) if locate(transcript, text) else []
    for fld, q in evidence:
        if fld not in ("assessment_text", "plan_text") and len(words(q)) >= 3 and _same(q, text) is False \
                and " ".join(words(q)) in " ".join(words(text)) and any(r.search(q) for r in STRICT_RE.values()):
            out.append(("unsupported", field, f"{field}: contains the exam sentence \"{' '.join(q.split())}\" (filed under {fld})"))
    bad = sorted(numbers(text) - numbers(transcript))
    if bad:
        out.append(("unsupported", field, f"{field}: contains {', '.join(f'{n:g}' for n in bad)}, which is not in the dictation"))
    ct = content(text)
    known = set(words(transcript))
    miss = [w for w in ct if w not in known and not any(w[:5] == k[:5] for k in known if len(k) >= 5 and len(w) >= 5)]
    if len(ct) >= 4 and len(miss) >= 3 and len(miss) / len(ct) >= 0.5:
        out.append(("unsupported", field, f"{field}: most of it is not in the dictation (new: {', '.join(miss[:4])})"))
    return out


# ---------------------------------------------------------------- facts dictated but not filed

PRIMARY = {k: re.compile(rf"\b(?:{v})\b", re.I) for k, v in STRICT.items() if k not in ("anterior_chamber", "visual_fields")}
PRIMARY["lens"] = re.compile(r"(?<!contact )\blens\b", re.I)         # "cataract surgery" / "IOL" talk is often history or plan
PRIMARY["anterior_chamber"] = re.compile(r"\b(?:anterior chamber|a/c)\b", re.I)
PRIMARY["optic_nerve"] = re.compile(r"\b(?:optic nerve|nerve|discs?|disks?|c/d|cup to disc)\b", re.I)
WHO = r"(?:physician:\s*)?"     # an ambient transcript names the speaker; under another name a finding is still asked about
PATIENT_LINE = re.compile(r"(?:^|\n)(patient|family|interpreter):[^\n]*\Z", re.I)
NOT_EXAM = re.compile(r"^\s*" + WHO + r"(?:assessment|impression|plan|chief complaint)\b|\b(?:start|begin|prescribe|continue|order|schedule|return|refer)\b|\bpressures?\b|\biop\b", re.I)
# "Bump on the left upper lid for three weeks": what the patient noticed and since when, not a second description of the lid
COMPLAINT = re.compile(r"\W*(?:(?:s?he|they|patient|pt) (?:has|had|noticed|reports) )?(?:an? )?(?:(?:small|painful|tender|sore|red) )?(?:bump|lump|stye)"
                       r"(?: (?:on|of|in|the|her|his|my|right|left|upper|lower|eye|lid|eyelid))+ for (?:about )?(?:\d+|[a-z]+) (?:days?|weeks?|months?|years?)\W*", re.I)
A_LUMP = re.compile(r"chalazi|hordeol|\bstye|\bcyst|lesion|\bmass\b|nodule|papilloma|\bbump|\blump", re.I)
FLOATERS = re.compile(r"\bfloaters?\b", re.I)


def _quoted(message: str) -> str:
    return m[1] if (m := re.search(r'"(.*)"', message, re.S)) else ""


def filed_as_said(field: str | None, message: str, ai: dict, final: dict, transcript: str) -> bool:
    """Does the field now hold nothing but the words that question of check_omissions quotes, their doubt included?"""
    if not field or ai.get(field) or not final.get(field) or not message.startswith(f"{field}: hedged, dictated (") or " | " in message:
        return False
    said, have = _quoted(message), words(str(final[field]))
    doubt = hedged(transcript, said, eye_of(field))
    return bool(doubt) and set(have) <= set(words(said)) and set(words(doubt)) <= set(have)


def check_omissions(findings: dict, evidence: list, transcript: str) -> list[Item]:
    """A structure dictated for an eye, today, that appears nowhere in the draft. Hedged words make it an open
    question (uncertain) rather than a plain omission (missing)."""
    out, seen = [], set()
    gone = superseded_regions(transcript)
    cited = [(loc, eye_of(fld)) for fld, q in evidence if (loc := locate(transcript, q))]
    for s, e in sentences(transcript):
        sent = transcript[s:e]
        if NOT_EXAM.search(sent):
            continue
        sent_sides = sides(sent)
        for a, b in clauses(sent):
            cl = sent[a:b]
            if (HIST.search(cl) and not NOW.search(cl)) or PLANNED.search(cl) or _inside((s + a, s + b), gone):
                continue
            cs = sides(cl) or sent_sides
            # "floaters in my right eye" is a complaint, not the vitreous examined; anything else under that label may be mislabelled
            look = FLOATERS.sub(" ", cl) if PATIENT_LINE.search(transcript[:s + b]) else cl
            for fam, rx in PRIMARY.items():
                if not cs or not rx.search(look):
                    continue
                for eye in sorted(cs):
                    f = f"{fam}_{eye.lower()}"
                    covered = any(s + a < hi and lo < s + b and (ce in (None, eye)) for (lo, hi), ce in cited)
                    have = findings.get(f)
                    if fam == "lids" and have and COMPLAINT.fullmatch(cl) and A_LUMP.search(str(have)) and not NEGATED.search(str(have)):
                        continue
                    if have not in (None, "") and not covered and numbers(cl) - numbers(str(have)) and f not in seen:
                        seen.add(f)
                        out.append(("uncertain", f, f"{f}: also dictated \"{' '.join(cl.split())}\", which the note does not show"))
                        continue
                    if f in seen or covered or have not in (None, ""):
                        continue
                    seen.add(f)
                    why = "hedged, " if hedged(transcript, cl, eye) else ""
                    out.append(("uncertain" if why else "missing", f,
                                f"{f}: {why}dictated (\"{' '.join(cl.split())}\") but not in the note"))
    return out


# ---------------------------------------------------------------- entry points

PRIORITY = {"contradiction": 0, "laterality": 1, "unsupported": 2, "uncertain": 3, "missing": 4}


def merge(items: list[Item]) -> list[Item]:
    """One item per (kind, field), most urgent first; messages about the same issue are joined, never repeated."""
    by: dict[tuple, list[str]] = {}
    for k, f, m in items:
        msgs = by.setdefault((k, f), [])
        if m not in msgs:
            msgs.append(m)
    return [(k, f, " | ".join(ms)) for (k, f), ms in sorted(by.items(), key=lambda kv: PRIORITY[kv[0][0]])]


def list_codes(result, transcript: str) -> dict[tuple, str]:
    """{(kind, field): "code1,code2"}: the machine names of the discrepancies behind each medication / order / procedure item
    that draft_checks reports (merge() joins their messages; this keeps the names, so a consumer can tell WHICH discrepancy)."""
    by: dict[tuple, list[str]] = {}
    for i in (medication_issues(result.medications, transcript) + order_issues(result.orders, transcript)
              + procedure_issues(result.billing, transcript)):
        cs = by.setdefault((i["kind"], i["field"]), [])
        if i["code"] not in cs:
            cs.append(i["code"])
    return {k: ",".join(v) for k, v in by.items()}


# Words an exam finding typically ends on. Only used to recognise a dictation that stops in the MIDDLE of one of them.
ENDINGS = ("quiet", "clear", "deep", "shallow", "flat", "normal", "round", "reactive", "sharp", "pink", "healthy", "attached", "intact",
           "edema", "edematous", "cataract", "opacity", "sclerosis", "atrophy", "hemorrhage", "hemorrhages", "exudates", "drusen", "cells",
           "cell", "flare", "formed", "reflex", "present", "absent", "symmetric", "symmetrical", "elevated", "detached", "thickened",
           "pallor", "swelling", "staining", "scarring", "scarred", "infiltrate", "injection", "dry", "moist", "white", "red", "mild",
           "moderate", "severe", "trace", "centered", "dilated", "constricted", "tortuous", "perfused", "unremarkable", "within", "limits",
           "cupping", "pigmentation", "peripheral", "central", "macular", "foveal", "stable", "improved", "worse", "resolved")


def check_truncated(result, transcript: str) -> list[Item]:
    """A dictation that stops in the middle of a word ("... deep and qui") cannot be trusted at its end: a value built on the
    cut-off words is reported as uncertain. Needs all of: no sentence ending after the last word, the last word is at least
    three letters, is not itself a word of the dictation's own vocabulary, and is the beginning of a typical finding word."""
    t = transcript.rstrip()
    m = re.search(r"([A-Za-z]{3,})$", t)
    if not m or t.endswith((".", "!", "?")):
        return []
    last = m.group(1).lower()
    others = set(words(t[:m.start()])) | set(ENDINGS)
    if last in others or not any(w.startswith(last) and w != last for w in ENDINGS):
        return []
    out: list[Item] = []
    for e in result.evidence:
        loc = locate(transcript, e.quote)
        if loc and loc[1] >= len(t) - 1 and e.field in result.findings.model_dump() and e.field not in ("assessment_text", "plan_text"):
            out.append(("uncertain", e.field, f"{e.field}: the dictation stops in the middle of a word (\"{last}\"); confirm or clear the value"))
    return out


# Boxes that hold the physician's own words, or numbers with a check of their own: not compared with a quote word by word
OWN_WORDS = {"assessment_text", "plan_text", "refraction_od", "refraction_os", "test_results"}


def draft_checks(result, transcript: str, baseline: dict) -> list[Item]:
    """All checks on a provider's draft (a scribe.ScribeResult). Used by scribe.review()."""
    from . import refraction, test_results, unchanged      # they import this module
    from .coverage import physician_words
    f = result.findings.model_dump()
    quotes: dict[str, list[str]] = {}
    for e in result.evidence:
        quotes.setdefault(e.field, []).append(e.quote)
    items: list[Item] = []
    ev = [(e.field, e.quote) for e in result.evidence]
    for field, value in f.items():
        qs = [q for q in quotes.get(field, []) if locate(transcript, q)]
        if value is None or field in OWN_WORDS or not qs:
            continue
        items += check_finding(field, value, qs, transcript)
        items += check_superseded(field, value, qs, transcript)
        items += check_time(field, value, qs, transcript)
        m = hedged_all(transcript, qs, eye_of(field))
        if m:
            items.append(("uncertain", field, f"{field}: dictation is hedged (\"{m}\"); confirm the finding"))
    measured = refraction.without(transcript)      # "add 2.50, 20/20" is neither a pressure nor the vision the technician measured
    items += check_iop(measured, baseline) + check_va(measured, baseline) + check_chief_complaint(transcript, baseline)
    items += check_medications(result.medications, transcript)
    items += check_orders(result.orders, transcript)
    items += check_billed_today(result.billing, transcript)
    items += check_follow_up(result.follow_up, transcript)
    items += check_text("assessment_text", f.get("assessment_text"), transcript, ev) + check_text("plan_text", f.get("plan_text"), transcript, ev)
    items += [i for i in check_omissions(f, ev, transcript) if not (test_results.covers(transcript, f, _quoted(i[2])) or unchanged.is_claim(physician_words(transcript), _quoted(i[2])))]      # "corneal thickness 510" is no finding of the cornea
    items += check_truncated(result, transcript)
    return merge(items)


def hedged_all(transcript: str, quotes: list[str], eye: str | None) -> str | None:
    for q in quotes:
        h = hedged(transcript, q, eye)
        if h:
            return " ".join(q.split())
    return None


def final_note_checks(ai_findings: dict, final: dict, transcript: str, on_file: dict) -> list[Item]:
    """What the PHYSICIAN's own edits introduced. An edit is allowed to differ from the dictation: these fire only when
    the edit looks like a slip (finding moved to the other eye, a number nobody said, assessment and plan about different
    eyes), never for new wording."""
    out: list[Item] = []
    known = numbers(transcript) | {float(v) for v in on_file.values() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    for field, fv in final.items():
        if fv in (None, "") or field in OWN_WORDS or fv == ai_findings.get(field):
            continue
        eye, av = eye_of(field), ai_findings.get(field)
        if eye:
            opp = f"{family(field)}_{_other(eye).lower()}"
            named = sides(str(fv))
            if named and eye not in named:
                out.append(("laterality", field, f"{field}: the note text names {'/'.join(sorted(named))}"))
            elif av in (None, "") and ai_findings.get(opp) and _same(str(fv), str(ai_findings[opp])):
                gone = superseded_regions(transcript)          # a sentence the physician took back is no support
                said_here = [transcript[s:e] for s, e in sentences(transcript)
                             if not _inside((s, e), gone) and eye in sides(transcript[s:e]) and OWN_RE.get(family(field), re.compile("$^")).search(transcript[s:e])]
                from . import agreement, normal_exam      # they import this module
                if not said_here and not (agreement.is_normal(str(fv), family(field)) and normal_exam.covers(transcript, field)):
                    out.append(("laterality", field, f"{field}: \"{fv}\" is the finding dictated for {_other(eye)}; the dictation has nothing for {eye}"))
        new = numbers(str(fv)) - numbers(str(av or "")) - known
        if av and new:
            out.append(("uncertain", field, f"{field}: changed from \"{av}\" to \"{fv}\"; {', '.join(f'{n:g}' for n in sorted(new))} is not in the dictation or the chart"))
    def clash(src: dict) -> tuple[bool, set, set]:
        a, p = sides(str(src.get("assessment_text") or "")), sides(str(src.get("plan_text") or ""))
        return len(a) == 1 and len(p) == 1 and a != p, a, p
    bad, a, p = clash(final)
    if bad and not clash(ai_findings)[0]:              # only a clash the EDIT created; the draft's own is not the physician's slip
        out.append(("uncertain", "plan_text", f"assessment is about {'/'.join(a)} but the plan is about {'/'.join(p)}"))
    return merge(out)


def _same(a: str, b: str) -> bool:
    return " ".join(words(a)) == " ".join(words(b))
