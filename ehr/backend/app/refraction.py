"""Glasses measurements (refraction). "Manifest refraction right eye minus 2.25 minus 0.50 axis 90, 20/20" used to vanish: there was no field for it
and no question about it.

- One line per eye in one written form, `-2.25 -0.50 x 090 add +2.00 prism 2 BO 20/20 -1 J1`, in the exam fields refraction_od / refraction_os. `parse`
  reads what somebody types and names what is impossible (axis 190, a cylinder without its axis, no plus or minus).
- Nothing dictated goes into the note by itself. Two versions filed what was "surely" today's; two reviewers filed the target of an operation, the numbers of
  another person and numbers corrected later with ordinary wordings. So everything dictated is ONE question that quotes the words (CODE), and one press files
  exactly the lines it shows. Numbers that cannot be read without doubt, old glasses, an autorefraction and contact lenses are only quoted.
- It closes when the physician has put numbers into the note that say the same, when the technician's say all of it already, when the words stand in the
  assessment or the plan, or when the physician leaves them out.
- The software reads these numbers, never the model: what a provider puts into the two fields is taken out.
"""
import logging
import re
from itertools import accumulate
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from functools import lru_cache

from . import audit, coverage, logsafe, said_findings
from . import scribe_review as sr

I = re.I
FIELD, CODE = "refraction", "refraction"
FIELDS = {"OD": "refraction_od", "OS": "refraction_os"}
log = logging.getLogger("aetheris.refraction")
HOW = "write it like -2.25 -0.50 x 090 add +2.00 20/20"


@dataclass(frozen=True)
class Lens:
    sphere: float
    cyl: float = 0.0
    axis: int | None = None
    add: float | None = None
    prism: tuple = ()             # ((2.0, "BO"), (1.0, "BU"))
    va: str | None = None         # 20/25 -2
    near: str | None = None       # J1+
    balance: bool = False         # an eye that cannot be corrected gets a lens that only matches the other one

    def __str__(self):
        if self.balance:
            return "balance" + (f" {self.va}" if self.va else "")
        out = ["plano" if not self.sphere else f"{self.sphere:+.2f}", f"{self.cyl:+.2f} x {self.axis:03d}" if self.cyl else "" if not self.sphere else "sphere"]
        out += [f"add {self.add:+.2f}"] if self.add else []
        out += ["prism " + " ".join(f"{a:g} {b}" for a, b in self.prism)] if self.prism else []
        return " ".join(x for x in [*out, self.va, self.near] if x)


def fault(x: Lens) -> str | None:
    """What is impossible about these numbers, in words."""
    if x.cyl and x.axis is None:
        return "a cylinder needs its axis (1 to 180)"
    if x.axis is not None and not x.cyl:
        return "an axis needs a cylinder"
    if x.axis is not None and not 1 <= x.axis <= 180:
        return f"axis {x.axis}: an axis is 1 to 180"
    for name, v, most in (("sphere", x.sphere, 30), ("cylinder", x.cyl, 10)):
        if abs(v) > most:
            return f"{name} {v:+.2f}: more than {most} is not possible"
        if v * 4 % 1:
            return f"{name} {v:+g}: powers go in steps of 0.25"
    if x.add is not None and (not 0.25 <= x.add <= 6 or x.add * 4 % 1):
        return f"add {x.add:+g}: an add is +0.25 to +6.00 in steps of 0.25"
    if any(not 0 < a <= 40 for a, _ in x.prism):
        return "prism: 0.5 to 40"
    return None


# ---------------------------------------------------------------- numbers

_ONES = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())} | {"oh": 0}
_TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_NW = rf"(?:{'|'.join([*_ONES, *_TENS])}|hundred)"
WORDS_NUM = rf"(?:(?:a|one) )?(?:half|quarter)|three quarters|hundred and {_NW}(?:[ -]{_NW})*|{_NW} hundred and {_NW}(?:[ -]{_NW})*|{_NW}(?:[ -]{_NW})*(?: point {_NW}(?:[ -]{_NW})*)?(?: and (?:a |one )?(?:half|quarter|three quarters))?|point {_NW}(?:[ -]{_NW})*"
DIGITS = r"(?>\d{1,2} [13]/[24](?![\d/])|(?<=add )[1-4] (?:00|25|50|75)\b|(?<=add plus )[1-4] (?:00|25|50|75)\b|point \d{1,3}|\d{1,3}\.\d{1,3}|\.\d{1,3}|\d{1,4}(?: point \d{1,3})?(?: and (?:a |one )?(?:half|quarter|three quarters))?)"
_FRACTION = {"half": .5, "quarter": .25, "three quarters": .75}


def _ints(ws: list[str]) -> list[int]:
    """["one", "eighty"] -> [1, 80]; ["twenty", "five"] -> [25]; ["one", "hundred", "five"] -> [105]."""
    out: list[int] = []
    for k, w in enumerate(ws):
        if w == "hundred" and not out:                                     # "a hundred"
            out.append(100)
        elif w == "hundred":
            if len(out) != 1 or not 1 <= out[0] <= 9:
                return []
            out[0] *= 100
        elif w in _TENS:
            if out and out[-1] >= 100:
                out[-1] += _TENS[w]
            else:
                out.append(_TENS[w])
        elif out and out[-1] >= 20 and out[-1] % 10 == 0 and ws[k - 1] != "oh" and (ws[k - 1] in _TENS and _ONES[w] < 10 or ws[k - 1] == "hundred"):
            out[-1] += _ONES[w]
        else:
            out.append(_ONES[w])
    return out


def _number(t: str) -> tuple[float | None, int | None]:
    """(as a lens power, as an axis) of a number as written or spoken; None where it cannot be that. "225" is 2.25, "two fifty" 2.50, "one eighty" 180."""
    t = t.lower().replace("-", " ").strip()
    part = 0.0
    if m := re.fullmatch(r"(?:(\d+) )?([13])/([24])", t):                  # "2 1/4"
        return int(m[1] or 0) + int(m[2]) / int(m[3]), None
    if re.match(r"[1-4] \d\d$", t):                                        # "add 2 50"
        t = t.replace(" ", ".")
    if re.match(r"0\d$", t):                                             # "-05": 0.50 or 5.00?
        return None, int(t) or None
    if m := re.search(r"(?:^| and )(?:(?:a|one) )?(half|quarter|three quarters)$", t):
        part, t = _FRACTION[m[1]], t[:m.start()].strip()
        if not t:
            return part, None
    if re.match(r"[\d.]|point \d", t):
        t = re.sub(r" ?point ", ".", t)
        if "." in t:
            return (None if part else float(t)), None
        n = int(t)
        if part:
            return n + part, None
        return (n / 100 if n % 25 == 0 and (n > 20 or len(t) == 3) and n else float(n) if n <= 20 and len(t) < 3 or not n else None), n
    whole, _, dec = t.replace("hundred and", "hundred").partition("point")
    a, d = _ints(whole.split()), _ints(dec.split())
    if dec:
        if part or len(a) > 1 or not d:
            return None, None
        return float(f"{a[0] if a else 0}.{''.join(map(str, d))}"), None
    if part:
        return (a[0] + part if len(a) == 1 else None), None
    if len(a) == 1:
        return (float(a[0]) if a[0] <= 20 else a[0] / 100 if a[0] % 25 == 0 else None), a[0]
    if len(a) == 2 and max(a) < 10 or len(a) == 3 and max(a) < 10 and a[0] < 2:       # digit by digit: "nine zero", "one eight zero"
        return None, int("".join(map(str, a))) or None
    if len(a) == 2:
        return (a[0] + a[1] / 100 if a[0] <= 20 and a[1] in (25, 50, 75) else None), (a[0] * 100 + a[1] if a[0] == 1 and a[1] >= 10 else None)
    return None, a[2] if len(a) == 3 and a[:2] == [0, 0] else None


# ---------------------------------------------------------------- the words of a refraction

VA = r"20 ?/ ?\d{2,3}\b(?:-(?=\W*$)| ?(?:[+-]|\b(?:minus|plus) )?[1-5](?!\d|[./]\d| (?:point|and|sphere|cyl\w*|axis|x|at|add|half)\b)(?=\W|$))?"
_BASE = r"(?:base[ -](?:in|out|up|down)|b[ioud]\b)"
KINDS = [
    # other numbers of the same kind that are no refraction of today: contact lenses, the glasses in use, a machine's reading
    ("other", r"auto ?-?refract\w*|auto ?-?rx|retinoscop\w*|lensomet\w*|wearing|wears|(?:current|present|old|older|previous|prior|existing) (?:pair of )?(?:glasses|spectacles?|eyeglass(?:es)?|rx|prescription|refraction|mrx|correction|specs)|habitual|(?:her|his|their) (?:glasses|spectacles?|eyeglass(?:es)?|specs|correction)|specs|lmy|"
              r"arx|ret(?=:? (?:od|os|ou|right|left)\b)|ctls?\b|cls?(?=:? ?(?:od|os|ou|right|left|[+-]))"
              r"|last (?:refraction|mrx|rx|prescription)|w\.?rx|ar\b(?=:? (?:od|os|ou|right|left)\b)|spherical equivalents?|seq?\b(?=:? ?(?:od|os|ou|right|left|[+-]))|cl ?rx|(?:soft|trial|scleral) lens(?:es)?|acuvue|oasys|biofinity|dailies|air ?optix|precision ?1"
              r"|contact lens(?:es)?|contacts?\b(?! (?:the|us|her|him|me)\b)|scl\b|rgp\b|over ?-?refraction|readers|cheaters|(?:in|with) (?:her|his|their|the|new|old) (?:new |old )?(?:glasses|spectacles|progressives|bifocals)"),
    ("implant", r"iols?\b|intraocular lens(?:es)?|implants?|toric|target\w*|aim(?:ing|ed)?|biometry|iol ?master|lenstar|keratometry|k'?s\b|k readings?|topograph\w*|pentacam|monovision|(?:pc|ac)[ -]?iol|(?:sn6|sa6|ma6|mx6|za9|ar4|zxr|zfr|zct|zcu|zcb|dcb|dib|diu|cna|cnw|ccw|cc6|sy6|sv2|tfnt|dfr)\w*\d\w*|panoptix|vivity|symfony|synergy|clareon|acrysof|tecnis|envista|eyhance"),
    ("head", r"(?:today'?s |(?:the )?(?:final|manifest|subjective|cycloplegic|dry|wet|distance|new|updated) )*(?:refraction|mrx|mr\b(?=:? ?(?:[+-]|plano\b|(?:od|os|ou|right|left|both)\b))|crx|manifest|subjective)(?: today)?|refract(?:s|ed|ing) (?:to|at)"
             r"|(?:the )?(?:new|final|updated|today'?s) (?:glasses|spectacles?|eyeglass(?:es)?)(?: (?:prescription|rx))?|(?:the )?(?:new|final|updated|today'?s) (?:prescription|rx)|(?:glasses|spectacles?|eyeglass(?:es)?) (?:prescription|rx)"),
    ("va", VA),
    ("near", r"j ?\d{1,2}\+?(?!\w)"),
    ("prism", rf"(?:prism(?: of)? )?(?:\d{{1,2}}(?:\.\d{{1,2}})?) ?(?:(?:prism )?diopters? (?:of )?|prism |pd )?{_BASE}|(?:prism(?: of)? )(?:\d{{1,2}}(?:\.\d{{1,2}})?) {_BASE}"),
    ("add", r"(?:(?<=\d )|(?<=fifty )|(?<=five )|(?<=quarter )|(?<=half ))add\b(?=\W*(?:[.,;\n]|(?:(?:for |in )?(?:both|each|right|left)|o[dsu])\b(?!\W*(?:[+]|plus|\d))))|"                     # "+2.50 add. Cornea clear."
            r"(?:with )?(?:an? |the )?(?:near |reading |bifocal )?add(?:s|ition)?(?: power)?(?: of)?(?=\W+(?:(?:is|was|(?:should|to|will) be|(?:for |in )?(?:both|each|right|left|o[dsu])|eyes?)\W+)*"
            rf"(?:(?:\+|plus\b) ?(?:\d|\.|{_NW}\b)(?!\d* ?(?:\+|drops?|psc|ns\b|cell|flare))|\d?\.\d|\d (?:1/[24]|3/4)|[1-4] ?(?:point )?(?:00|25|50|75)\b|[1-4](?=\W*(?:$|[.;\n]|and (?:a|one|three)\b|(?:both|ou|od|os|right|left|each)\b))"
            rf"|{_NW} (?:point|and|twenty|fifty|seventy)\b|(?:one|two|three|four)(?=\W*(?:$|[.;\n]|(?:both|ou|od|os|right|left|each)\b)))|\W*$)"),
    ("balance", r"balance(?:d)?(?: lens)?\b"),
    ("num", rf"(?:(?P<sign>(?:(?<![\d.])|(?<=\.\d\d))[+-]|\b(?:minus|plus|negative|positive)\b) ?)?(?:(?P<digits>(?<![\d/]){DIGITS}(?!\d|/ ?\d|-\d(?!\.)| ?[¼½¾]))|(?P<spoken>\b(?:{WORDS_NUM})\b))"),
    ("plano", r"plano\b|pl\b"),
    ("sph", r"(?:diopters? )?(?:spheres?|spherical|sph\b)|ds\b|diopters?|d\b(?!\.)"),
    ("cyl", r"(?:diopters? (?:of )?)?(?:cylinder|cyl\b)"),
    ("axis", r"(?:(?<!visual )axis|axes|access|ax\b)(?: (?:of|at))?|x(?= ?\d)|×|@|at(?= ?(?:axis )?(?:\d|(?:" + _NW + r")\b))|times(?= \d)|by(?= ?\d)"),
    ("eye", r"(?:(?:in |for |of |on )?(?:the |her |his )?)(?:(?:right|left)(?: eye| lens(?=:? (?:is |was )?(?:minus|plus|[+-]) ?\d*\.\d\d))?|o\.d\b\.?|o\.s\b\.?|o\.u\b\.?|o[dsu]\b|both(?: eyes)?|each eye|bilateral(?:ly)?)(?!\w)|[rl]e?\b(?=:? ?(?:[+-] ?[\d.]|plano\b))"),
    ("vision", r"(?:best[ -]corrected |corrected |distance |visual )?(?:visions?|acuity|va\b)|bcva\b"),
    ("fill", r"(?:is|are|was|and|with|gives|gave|giving|shows|showed|to|the|in|of|on|for|a|an|today|corrects|correcting|corrected|correctable|yields|yielding|degrees|eyes?|power|performed|done|her|his)\b|°|=|->"),
    ("stop", r"[.;?!](?=\s|$)|\n+"),
    ("comma", r"[,:()/]| -+ (?!\.?\d)"),
]
TOKEN = re.compile("|".join(f"(?P<{k}>{('' if k in ('num', 'stop', 'comma', 'axis', 'fill') else chr(92) + 'b')}{rx})" for k, rx in KINDS) + r"|(?P<word>[^\s]+?(?=[\s.,;:!?]|$))", I)
_DASH = {0x2212: "-", 0x2013: "-", 0x2014: "-", 0x2019: "'", 0x00a0: " "}
# What stands around it is only shown beside the numbers: it never decides anything.
AGAINST = re.compile(sr.CORRECTION.pattern + r"|\b(?:old|older|previous\w*|prior|last|past|earlier|before|years?|months?|ago|yesterday|records?|outside|optometr\w*|optician|brought|copied|from|per|states?|says?|said|reports?|claims?|mother|father|mom|dad|parents?|husband|wife"
                     r"|spouse|sons?|daughters?|brothers?|sisters?|sibling|friend|twin|wearing|wears|wore|contacts?|auto\w*|not|never|no longer|instead|wrong|mistake\w*|incorrect|swap\w*|switch\w*|revers\w*|flip\w*|other|opposite|vice versa|should|oops|oh|pardon|my bad"
                     r"|repeat\w*|redo\w*|unreliable|inaccurate|unable|could not|couldn'?t|if|ignore|disregard|delete|undo|these|those|this|that|that'?s|same|chang\w*|transpos\w*|dr|doctor|hypothetical\w*|example|scratch|make|guess\w*|no (?:good|use)|tolerat\w*|through|numbers?|above|powers?|cross\w*|patient|half|quarter)\b", I)
TOPIC = re.compile(r"\b(?:iop|pressures?|tension|visions?|acuity|pupils?|r?apd|perrla?|motility|eomi?|eoms|fields?|cvf|confrontation|slit lamp|sle|dfe|external|dilated|exam|cataracts?|dry eyes?|glaucoma|myopia|hyperopia|astigmatism|presbyopia|refractive error|drops?|lids?|lash\w*|margins?"
                   r"|assessment|impression|diagnosis|plan|return|recheck|follow[- ]?up|start|continue|refer|oct|photos?|ta|t-?max|tonopen|applanation|gonio\w*|cct|pachymetry|tropicamide|phenylephrine|proparacaine|normal|unremarkable)\b", I)
_SUBJECT = re.compile(TOPIC.pattern + "|" + said_findings.STRUCTURE.pattern, I)
ABOUT = re.compile(r"\b(?:refraction|refracted|refracts|mrx|crx|manifest|axis|axes|sphere|cylinder|cyl|glasses|eyeglass\w*|spectacles?|prism|diopters?|bifocals?|progressives?|rx|the (?:numbers?|prescription|lens(?:es)?))\b|\badd\W+(?:\+|plus\b|\d?\.\d)", I)
SIGNED = re.compile(r"\b(?:plus|minus)\b|(?<![\w-])[+-] ?\.?\d", I)
EYE = re.compile(r"\b(?:right|left|both|o[dsu]|each eye)\b", I)
VALUE = re.compile(rf"\d|\b{_NW}\b", I)
FIXES = re.compile(sr.CORRECTION.pattern + r"|\b(?:mixed|other way|opposite|vice versa|wrong|mistake\w*|delete|undo|oops|pardon|transpos\w*|I meant|scratch|my bad|should (?:be|have|read)(?=\W+(?:\d|plus|minus|axis|one|two|three)))\b", I)
THESE = re.compile(r"\W*(?:and |but |so |oh |no |also )*(?:that|this|these|those|it|(?:make|change) (?:it|that|this))\b(?! (?:eye|patient|visit)\b)", I)
NUMBERS = re.compile(r"\b(?:these|those|the|that|this) (?:\w+ )?(?:numbers?|powers?|values?)\b|\b(?:unreliable|inaccurate|not reliable|to trust|with (?:that|this|these|those))\b", I)
SLASHED = re.compile(r"\b(?:refraction|mrx|rx|glasses)\b\W+(?:is |was )?\d{1,2}\.\d\d ?/ ?\d{1,2}\.\d\d", I)
POWER_LIKE = re.compile(r"(?<![\d./])\d{1,2}\.(?:00|25|50|75)\b(?! ?(?:%|percent|mg|mm|ml|mcg|cc|/))", I)
AT_ONCE = re.compile(FIXES.pattern + r"|\bno\b(?=\W*[,.;]|\W+(?:wait|sorry|it|that|the (?:axis|add|cyl|other)|axis|\d|minus|plus|make))|\bshould (?:be|have|read)\b|\binstead\b", I)      # right behind the numbers, or among them
_THEM = r"(?=\W*(?:$|[.,;]|(?:those|them|these|around|up|eyes|sides|numbers|that|it|(?:the )?(?:two|both|eyes|sides|numbers|lines|values))\b))"      # not "swap timolol for brimonidine"
SWAP = re.compile(rf"\b(?:(?:swap|switch|revers|flip|transpos|exchang)\w*{_THEM}|crossed|backwards?|other way|wrong way|mixed up|confus\w+ the (?:eyes|sides|numbers)|trade\w* places|(?:left|right)(?: eye)? is (?:actually |really )?(?:the )?(?:left|right)\b)", I)
CHANGE = re.compile(r"\b(?:chang\w*|increas\w*|decreas\w*|shift\w*|progress\w*|differ\w*|additional|another|extra|more|less|stronger|weaker)\b[^.;\n\d]{0,30}$", I)      # "a change of minus 0.50" is no power
LEFT = re.compile(r"\W*(?:\w+\W+){0,3}?(?<!no )(?<!without )(?<!any )(?:cyl\w*|axis|prism|astigmatism)\b", I)      # "minus 2.50 with the same cylinder at 85"
EYE_LAST = re.compile(r"\b(?:right|left|both|o[dsu]|each)(?: eyes?)?\W*$", I)
NO_GLASSES = re.compile(r"\b(?:right|left|o[ds])\b(?: eye)?\W*(?:is |has |a |was )*(?:prosthe\w*|enucleat\w*|eviscerat\w*|phthis\w*|nlp|lp|hm|cf|blind|no (?:improvement|light perception)|counting fingers|hand motions?)\b", I)      # an eye nobody makes a lens for
AN_ADD = re.compile(rf"\badd(?:ition)?\b(?=(?:\W+(?:power|of|is|was|should|be|now|to|both|each|eyes?|for|the|right|left|plus|o[dsu]))*\W*(?:\d|(?:one|two|three)\b)(?!\w*\W*(?:%|percent|drops?|mg|gtts?|times|hours?|tabs?|weeks?|days?)))", I)
SAME_THERE = re.compile(r"\b(?:other|fellow|contralateral) eye\W*(?:is |has |the |was )*(?:same|identical)\b|\b(?:right|left|o[ds])\b(?: eye)?\W*(?:is |has |the |was )*(?:same |identical )?(?:refraction|mrx|glasses)\b(?=\W*(?:is |was )?(?:$|[.\n]|the same|\d|[+-]|plus|minus))", I)
NOW_EYE = re.compile(r"\b(right|left|o[ds])\b(?: eye| lens)?\W*(?:is |was |the |has )*(?:same\b|plano\b|balance|(?:[+-]|minus |plus )\d*\.\d\d)", I)
IN_GLASSES = re.compile(r"(?i)(?=.*\bprisms?\b)(?=.*\b(?:glasses|fresnel|spectacles?|ground[ -]in)\b)(?=.*\d)(?!.*\b(?:diopters?|pd|\w*tropia|\w*phoria|[ex]t|deviation|cover)\b)")      # "10 prism diopters of esotropia with glasses" is a squint
MOTILITY = re.compile(r"\b(?:motility|ductions?|versions?|\w*duct(?:ion|s)|(?:under|over)action|gaze|muscles?|oblique|rectus)\b", I)
LONG = 300                        # letters of a sentence that are looked at and quoted
UNITS = re.compile(r"(?:hours?|minutes?|days?|weeks?|months?|drops?|mg|ml|tabs?|tablets?|cells?|flare|ns|psc|db|decibels?|inject\w*|mm|(?:ab|ad)duct\w*|(?:under|over)action|elevation|depression|limitation|restriction|gaze)\b", I)
NO_LENS = re.compile(r"\b(?:md|mean (?:deviation|defect)|psd|cells?|flare|chamber|score|pressure change)\W*$", I)      # "HVF OD MD -4.50"
SURGERY = re.compile(r"\b(?:cataract (?:surgery|extraction)|phaco\w*|implant\w*|intraocular|iols?|lens (?:power|calculation|exchange))\b", I)
OTHERS = re.compile(r"(?:iop|pressures?|tensions?|tonopen|applanation|cups?|cupping|c/?d|discs?|cct|pachy\w*|k'?s|keratometry|fields?|hvf|md|psd|oct|thickness|pupils?|axial|al)\b", I)
BEHIND = re.compile(r"(?:pd|new|given|gives|released|dispensed|printed|final|stable|unchanged|same|no|not|full|best|sees|seeing|reads?|reading|she|he|patient|pt|we|which|then|but|by|without|distance|near|for|od|os|ou|vs|versus|balanced|trial|tolerated|accepted|accepts|prefers|preferred"
                    r"|improve[sd]?|today|again|good|happy|comfortable|only|also|ph|pinhole|sc|cc|iop|return|rtc|plan|assessment)\b", I)
CLOSE_BY = 6                      # so many unknown words may stand between "refraction" and its numbers


@dataclass
class Region:
    start: int
    end: int
    kind: str                     # head = today's own by name, "" = not said, other = old glasses, a machine, contact lenses
    lenses: dict                  # eye -> Lens; empty when the numbers could not be read
    why: str | None = None        # the impossible number, or what was left out, in words
    words: str = ""               # the sentence it stands in
    clash: bool = False           # the same eye was read out twice, or a correction follows: `lenses` are then not offered
    adds: bool = False            # it is or holds an add
    lone: bool = False            # one power and nothing else: "myopia progressed by minus 0.50"
    values: frozenset = frozenset()       # the powers in it
    blank: tuple = ()             # the places of its numbers
    missing: frozenset = frozenset()      # an eye or an add that was named and has no line
    also: list = field(default_factory=list)      # other sentences that may speak of these numbers, shown beside them


def _tokens(text: str) -> list:
    flat = text.translate(_DASH)
    return [(m.lastgroup if m.lastgroup not in ("sign", "digits", "spoken") else "num", m) for m in TOKEN.finditer(flat)]


def _eyes(t: str) -> frozenset:
    if m := re.fullmatch(r"\s*([rl])e?", t, I):
        return frozenset({"OD" if m[1].lower() == "r" else "OS"})
    s = sr.sides(re.sub(r"\b(o)\.([dsu])\b\.?", r"\1\2", t, flags=I)) or ({"OD", "OS"} if re.search(r"\b(?:both|each|bilateral\w*)\b", t, I) else set())
    return frozenset(s)


_eye = lru_cache(256)(_eyes)            # for the eye words themselves ("right eye"), the same few in every dictation; never whole sentences


class _Bad(Exception):
    pass


def _va(t: str) -> str:
    m = re.match(r"20 ?/ ?(\d+)\s*(?:([+-]|minus|plus)? ?([1-5]))?$", t.strip(), I)
    if not m:                                                              # "20/20-", some letters missed
        return re.sub(r"\s", "", t)
    return f"20/{m[1]}" + (f" {'+' if (m[2] or '-').lower() in ('+', 'plus') else '-'}{m[3]}" if m[3] else "")


def _prism(t: str) -> tuple:
    b = re.search(r"base[ -](in|out|up|down)|(?<![a-z])b([ioud])\b", t, I)
    return float(re.search(r"\d+(?:\.\d+)?", t)[0]), "B" + (b[1] or b[2])[0].upper()


def _read(toks: list, open_end: bool = False) -> tuple[dict, str | None, list]:
    """The two eyes of one run of tokens: (eye -> Lens, what was left out and why, its places). _Bad when a number has no sure place.
    open_end: an eye stands right behind it, before words that are no part of it."""
    worded_at = set()                      # the places of "vision 20/20"; "OD -2.25 OS -1.75, vision 20/40" may be the eye chart
    for n, (k, m) in enumerate(toks):
        if k == "vision":
            worded_at |= {y.start() for x, y in toks[n + 1:n + 4] if x == "va"}
    toks = [(k, m) for k, m in toks if k not in ("fill", "head", "other", "implant", "vision")]
    toks = [(k, m) for n, (k, m) in enumerate(toks) if not (k == "sph" and toks[n - 1][0] in ("add", "num") and n > 1 and toks[n - 2][0] == "add")]      # "add plus 2.50 sphere"
    items, k, notes = [], 0, []             # ("E", eyes, span) ("L", Lens, span) ("A", add, span, apart) ("V", va, span) ("N", ...) ("P", ...)

    def at(j):
        return toks[j][0] if j < len(toks) else None

    def skip(j):                            # over a comma
        return j + 1 if at(j) == "comma" else j

    def power(j):
        m = toks[j][1]
        v = _number(m["digits"] or m["spoken"])[0]
        if v is None:
            raise _Bad(f'"{m[0].strip()}" is no lens power')
        return -v if (m["sign"] or "+").lower() in ("-", "minus", "negative") else v

    while k < len(toks):
        kind, m = toks[k]
        if kind in ("comma", "stop"):
            k += 1
        elif kind == "eye":
            items.append(("E", _eye(m[0]), m.span())); k += 1
        elif kind in ("va", "near", "prism"):
            items.append(({"va": "V", "near": "N", "prism": "P"}[kind], _va(m[0]) if kind == "va" else m[0].upper().replace(" ", "") if kind == "near" else _prism(m[0]), m.span())); k += 1
        elif kind == "sph" and at(k + 1) in ("num", "plano") and at(k - 1) in (None, "eye", "comma"):      # "sphere minus 2.25, cylinder minus 0.50"
            k += 1
        elif kind == "balance":
            items.append(("L", Lens(0.0, balance=True), m.span())); k += 1
        elif kind == "add":
            j = skip(k + 1)
            if at(j) != "num" or (toks[j][1]["sign"] or "+") not in ("+", "plus", "Plus"):
                raise _Bad("the add has no number")
            items.append(("A", power(j), (m.start(), toks[j][1].end()), k == 0 or toks[k - 1][0] in ("comma", "stop", "va", "near"))); k = j + 1
        elif kind == "plano" or kind == "num" and (m["sign"] or m["digits"] == "0.00"):
            v = 0.0 if kind == "plano" else power(k)
            j = k + 1
            if at(j) == "add" and at(skip(j + 1)) != "num":          # "+2.50 add"; "+1.00 add +2.50" is a sphere and its add
                if v <= 0:
                    raise _Bad("an add is a plus power")
                items.append(("A", v, (m.start(), toks[j][1].end()), k == 0 or toks[k - 1][0] in ("comma", "stop", "va", "near"))); k = j + 1
                continue
            end = m.end()
            if at(j) == "sph":
                end, j = toks[j][1].end(), j + 1
            c, n = skip(j), 0.0
            c = c + 1 if at(c) == "cyl" else c
            axis = None
            if at(c) == "num" and toks[c][1]["sign"] and at(c + 1) != "add":
                n = power(c)
                a = c + 1
                a = a + 1 if at(a) in ("cyl", "sph") else a
                a = skip(a)
                if at(a) == "axis":
                    a += 1
                    if at(a) != "num" or toks[a][1]["sign"]:
                        raise _Bad("the axis has no number")
                    axis = _number(toks[a][1]["digits"] or toks[a][1]["spoken"])[1]
                    if axis is None:
                        raise _Bad(f'"{toks[a][1][0].strip()}" is no axis')
                    a += 1
                else:
                    raise _Bad("a cylinder needs its axis (1 to 180)")
                end, j = toks[a - 1][1].end(), a
            items.append(("L", Lens(v, n, axis), (m.start(), end))); k = j
        else:
            raise _Bad("not every number has a place")
    # whose vision is it? Every eye has its own in the same place, or nobody's is taken: "OD -2.25 OS -1.75 20/40" may be the eye chart
    seq = [n for n, x in enumerate(items) if x[0] in "LV" or x[0] == "E" and not (n and items[n - 1][0] == "A" and items[n + 1:n + 2] and items[n + 1][0] != "L" or n and items[n - 1][0] == "A" and n + 1 == len(items) or items[n + 1:n + 2] and items[n + 1][0] == "A" and "".join(y[0] for y in items[max(0, n - 3):n + 1]) != "VEVE")]
    shape = "".join(items[n][0] for n in seq)
    powers, worded = shape.count("L"), sum(x[0] == "V" and x[2][0] in worded_at for x in items)
    dropped, everybody = [], None
    if "V" in shape and "L" in shape:
        both = any(x[0] == "E" and len(x[1]) == 2 for n, x in enumerate(items) if n in seq)
        clear = re.fullmatch(r"(?:ELV?)*ELV|(?:ELV?)*ELVEL|(?:ELV?)+|(?:LV?E)+|(?:LEV)+", shape) and not (powers > 1 and re.fullmatch(r"(?:EL)+V|(?:LE)+V", shape))
        if not clear or worded not in (0, powers) or both or open_end and items[-1][0] == "V":
            if not re.fullmatch(r"(?:(?:EL)+|(?:LE)+)(?:E?V)+E?", shape):
                raise _Bad("whose vision is whose is not clear")
            tail = {n for n in seq[re.match(r"(?:EL)+(?!L)|(?:LE)+(?=V|EV)", shape).end():]}
            said = [items[n] for n in sorted(tail)]
            if sorted(x[0] for x in said) == ["E", "V"] and len(next(x for x in said if x[0] == "E")[1]) == 2:      # "20/20 both eyes"
                everybody = next(x[1] for x in said if x[0] == "V")
            else:
                dropped = [x[2] for x in said if x[0] == "V"]
                notes.append("whose vision it is was not clear")
            items = [x for n, x in enumerate(items) if n not in tail]
    if open_end and items and items[-1][0] in "ANP":
        raise _Bad("whose add it is was not clear" if items[-1][0] != "P" else "whose prism it is was not clear")
    # who is whose: the eye before its numbers all through, or behind them all through
    kinds = "".join(x[0] for x in items)
    if re.search(r"AE?NE$", kinds) and len(items[-1][1]) == 2:             # "add +2.00 J1 OU": the near vision goes with the add anyway
        items, kinds = items[:-1], kinds[:-1]
    order = re.sub("[^EL]", "", kinds)
    got: dict[str, Lens] = {}
    place: dict[str, int] = {}
    behind = order.startswith("L")
    cur, adds, just, nears = None, [], None, []
    if "L" not in order:
        raise _Bad("no power")

    def put(eyes, lens, span):
        for e in eyes:
            if e in got:
                raise _Bad("one eye has two powers")
            got[e] = lens
            place[e] = span[0]

    def give(eyes, name, v):
        if not eyes or not eyes <= set(got):
            raise _Bad("a number has no eye")
        for e in eyes:
            if name != "prism" and getattr(got[e], name) not in (None, v):
                raise _Bad("one eye has two values")
            got[e] = replace(got[e], **{name: (*got[e].prism, v) if name == "prism" else v})

    names = {"V": "va", "N": "near", "P": "prism"}
    if behind:                                                        # "-2.25 -0.50 x 090 OD, -1.75 sphere OS"
        if not re.fullmatch(r"(?:L[VNP]*E[VNP]*)+(?:AE?N?|VE)?", kinds):
            raise _Bad("which eye is which is not clear")
        hold = None
        for n, x in enumerate(items):
            if x[0] == "L":
                hold = [x, []]
            elif x[0] == "E" and not hold:                             # "corrects to 20/20 both eyes"
                if items[n - 1][0] == "V":
                    give(x[1], "va", items[n - 1][1])
            elif x[0] == "V" and not hold and n + 2 == len(items) and items[n + 1][0] == "E":
                continue
            elif x[0] == "E":
                put(x[1], hold[0][1], (hold[0][2][0], x[2][1]))
                cur = x[1]
                for y in hold[1]:
                    give(cur, names[y[0]], y[1])
                hold = None
            elif x[0] in names:
                nears.append((len(adds), x[1])) if x[0] == "N" and adds else hold[1].append(x) if hold else give(cur, names[x[0]], x[1])
            elif x[0] == "A":
                adds.append((items[n + 1][1] if n + 1 < len(items) and items[n + 1][0] == "E" else None, x[1], x[3], x[2]))
                hold = None
    else:
        n = 0
        while n < len(items):
            x, nxt = items[n], items[n + 1][0] if n + 1 < len(items) else ""
            after = kinds[n + 2:n + 3]
            if x[0] == "E":
                just = x
                if nxt == "L":
                    cur = None
                elif nxt == "A":
                    adds.append((x[1], items[n + 1][1], True, items[n + 1][2])); n += 1
                elif nxt in ("V", "N", "P") and nxt and x[1] <= set(got):
                    cur = x[1]
                elif nxt != "":
                    raise _Bad("which eye is which is not clear")
                else:
                    raise _Bad("an eye without numbers")
            elif x[0] == "L":
                if cur is not None or just is None:
                    raise _Bad("which eye is which is not clear")
                cur = just[1]
                put(cur, x[1], (just[2][0], x[2][1]))
            elif x[0] == "A":
                own = nxt == "E" and after != "L"                      # "add 2.50 both eyes"
                adds.append((items[n + 1][1] if own else None, x[1], x[3], x[2]))
                adds[-1] = (*adds[-1], cur)
                n += own
            elif x[0] == "N" and nxt == "A":                            # "J1 add +2.00"
                nears.append((len(adds) + 1, x[1]))
            elif x[0] == "N" and adds and items[n - 1][0] in "AE":
                nears.append((len(adds), x[1]))
            else:
                if nxt == "E" and after != "L" and len(items[n + 1][1]) == 2 and set(items[n + 1][1]) <= set(got):      # "20/20 both eyes": each, or together?
                    give(items[n + 1][1], names[x[0]], x[1]); n += 1
                elif nxt == "E" and after != "L":
                    raise _Bad("which eye is which is not clear")
                else:
                    give(cur, names[x[0]], x[1])
            n += 1
    last = max(got, key=place.get) if got else None
    for n, a in enumerate(adds, 1):
        eyes, v = a[:2]
        if eyes is None:                                                  # said once, behind both: it is for both
            mine = a[4] if len(a) > 4 else cur
            eyes = frozenset(got) if len(adds) == 1 and len(got) == 2 and (mine is None or last in mine or behind) else mine
        give(eyes, "add", v)
        for at_add, near in nears:
            if at_add == n:
                give(eyes, "near", near)
    if len({got[e].cyl > 0 for e in got if got[e].cyl}) == 2 or len(got) == 2 and min(x.sphere for x in got.values()) < 0 < max(x.sphere for x in got.values()):
        notes.append("plus in one eye, minus in the other")
    if len(got) == 2 and [bool(x.prism) for x in got.values()] == [False, True]:      # "... OS -1.75 prism 2 BO": of the left eye, or of the pair?
        notes.append("the prism is written to one eye only")
    for e in got:
        if why := fault(got[e]):
            raise _Bad(why)
        got[e] = replace(got[e], va=got[e].va or everybody)
    return got, "; ".join(notes) or None, dropped


def _value(m) -> float | None:
    return _number(m["digits"] or m["spoken"])[0]


def _power(m) -> bool:
    """Does this number look like the power of a lens by itself (2.25, 225, two twenty five)?"""
    v, d = _value(m), m["digits"]
    if v is None:
        return False
    if d:
        return bool(re.search(r"\.(?:00|25|50?|75)$|/|half|quarter", d)) or bool(re.fullmatch(r"\d{3,}", d)) and v % .25 == 0
    return v % 1 != 0 and v % .25 == 0


class _Run:
    """Neighbouring tokens that may belong to one refraction."""
    def __init__(self):
        self.toks, self.broke, self.odd, self.numbers, self.named, self.implant, self.head_at, self.first, self.closed, self.unread = [], None, 0, False, False, False, None, True, False, False


def _lensy(run: _Run) -> bool:
    """Do these tokens hold powers of a lens? With a name for it any signed number will do (and one without a sign is asked about), without one it must look like nothing else."""
    t, named = run.toks, run.named
    signed = eyes = minus = 0
    if run.unread:
        return True
    if run.broke and UNITS.match(run.broke[0]) and not named and not any(k in ("axis", "sph", "cyl") for k, _ in t):      # "add 1.5 hours", "OD +0.5 cell"
        return False
    eye = stop = False
    if named and sum(k == "va" for k, _ in t) >= 2 or not named and _bare(t):        # "MRx OD 20/20 OS 20/25": the powers were not heard
        return True
    for n, (k, m) in enumerate(t):
        nxt = next((x for x in t[n + 1:n + 3] if x[0] != "comma"), (None, None))[0]
        alone = n + 1 < len(t) or run.broke is None                       # no unknown word right behind it: "lens plus 2 NS"
        if k == "plano" and (named or m[0].lower() == "plano") or k == "add" and nxt == "num" or k == "axis" and (nxt == "num" and (named or m[0][:2].lower() == "ax") or named and nxt == "eye" and m[0][:2].lower() == "ax"):
            return True
        eye, stop = eye or k == "eye", stop or k == "stop"
        eyes += k == "eye"
        if k != "num":
            continue
        if m["sign"]:
            two = m["sign"] in "+-" and bool(m["digits"]) and re.fullmatch(r"\d\d", m["digits"])              # "IOP OD-25"
            if named and (not run.odd or alone) and not (two and not nxt == "axis" and not t[0][0] in ("head", "other")) or nxt in ("sph", "cyl", "axis") or _power(m) or nxt == "add" and _value(m):
                return True
            fits = _value(m) is not None and _value(m) <= 20 and not two and m["digits"] != "0"
            signed, minus = signed + fits, minus + (fits and m["sign"].lower() == "minus")
        elif named and run.head_at is not None and n > run.head_at and (_power(m) and (eye or nxt in ("sph", "cyl", "axis", "eye")) or not stop and alone and (eye or nxt == "eye") and nxt in ("eye", "sph", "cyl", "axis", "stop", None) and _value(m) is not None):
            return True
    return eyes and minus and not run.implant or eyes >= 2 and (minus >= 2 or signed >= 2 and run.first and run.broke is None)        # "Right eye minus 2, left eye minus 3."


def _bare(t: list) -> bool:
    """"2.25 0.50 090": sphere, cylinder and axis said without their signs (the powers of the cornea are 30 and more)."""
    nums = [(m, _value(m)) if k == "num" else None for k, m in t if k not in ("comma", "axis", "fill", "sph", "cyl")]
    return any(x and y and z and _power(x[0]) and _power(y[0]) and "." in x[0][0] and "." in y[0][0] and x[1] < 30 and y[1] <= 10 and re.fullmatch(r"\d{2,3}", (z[0]["digits"] or "").strip()) for x, y, z in zip(nums, nums[1:], nums[2:]))


def _runs(toks: list) -> list[_Run]:
    """Cut where an unknown word stands (a few may stand between the name and its numbers), where a new one is named, and at "vision" unless it goes on with this eye's own."""
    out, cur = [], _Run()

    def cut(broke=None):
        nonlocal cur
        cur.broke = broke
        if cur.toks:
            out.append(cur)
        cur = _Run()

    fresh = True                                                         # no word yet in this sentence
    for n, (k, m) in enumerate(toks):
        if k == "num" and not m["sign"] and cur.head_at is not None and not cur.numbers and toks[n + 1:n + 2] and toks[n + 1][0] == "word":      # "after two sets of drops"
            cur.odd += 1
            fresh = False
            continue
        if k == "word":
            if OTHERS.match(m[0]) and not cur.numbers:                       # "MRx deferred, IOP 25 OD": those are not its numbers
                cut(m)
                fresh = False
                continue
            cur.unread = cur.unread or cur.head_at is not None and bool(SIGN.search(m[0]) or re.match(r"\d{1,2}\.\d\d(?!\d)", m[0]))
            if cur.head_at is not None and not cur.numbers and cur.odd < CLOSE_BY and not re.search(r"\d", m[0]):
                cur.odd += 1
            else:
                cut(m)
            fresh = False
            continue
        if k in ("head", "other", "implant"):
            if cur.numbers or cur.implant or cur.odd:
                cut()
            cur.named, cur.implant = cur.named or k != "implant", cur.implant or k == "implant"
            if k != "implant" and cur.head_at is None:
                cur.head_at = len(cur.toks)
        elif k == "vision" and cur.numbers:
            ahead = next((x for x, _ in toks[n + 1:n + 4] if x != "fill"), None)
            if ahead != "va" or cur.closed:
                cut()
        elif k == "stop" and cur.odd and not cur.numbers:
            cut()
        if not cur.toks and k == "stop":
            fresh = True
            continue
        if not cur.toks:
            cur.first = fresh
        cur.toks.append((k, m))
        if k == "stop":
            fresh, cur.closed = True, cur.numbers
        elif k in ("num", "plano", "eye"):
            cur.closed = False
        cur.numbers = cur.numbers or k in ("num", "plano")
    cut()
    return out


def _region(text: str, run: _Run) -> Region | None:
    t = run.toks
    if not _lensy(run) or run.implant and not run.named:
        return None
    here = text[max(0, t[0][1].start() - 80):t[-1][1].end() + 40]
    if not run.named and not any(k in ("axis", "add") for k, _ in t) and SURGERY.search(here):      # "with a plus 21.5 lens": the implant
        return None
    if not run.named and not any(k in ("axis", "add", "sph", "cyl") for k, _ in t) and (NO_LENS.search(text[max(0, t[0][1].start() - 40):t[0][1].start()]) or MOTILITY.search(here)):
        return None
    if not run.named and not any(k in ("sph", "cyl", "add") or k == "num" and m["sign"] for k, m in t) and re.search(r"\d ?mm\b", here):      # "Pterygium 2 mm at axis 180."
        return None
    # from its name, else from the eye before its first power; to the last number (and the eye behind it, when nothing else follows)
    named = run.head_at
    first = next((n for n, (k, m) in enumerate(t) if k in ("plano", "add", "balance") or k == "num" and (m["sign"] or named is not None and n > named)), None)
    if first is None:
        first = next((n for n, (k, _) in enumerate(t) if k in ("num", "axis")), named or 0)
    a = first
    while a > 0 and t[a - 1][0] in ("eye", "fill", "comma", "vision") and not (t[a - 1][0] == "eye" and t[a][0] == "eye"):
        a -= 1
        if t[a][0] == "eye":
            break
    before = next((n for n in range(first, -1, -1) if t[n][0] in ("head", "other")), None)
    a = before if before is not None else a
    z = max((n for n, (k, _) in enumerate(t) if k in ("num", "plano", "va", "near", "prism", "sph", "cyl", "add", "balance", "axis")), default=len(t) - 1)
    z = max(z, first)                                                       # its name behind the vision: "20/20 both eyes refraction"
    z = max(z, first)                                                       # a name behind the vision ("20/20 both eyes refraction")
    eye = next((n for n in range(z + 1, len(t)) if t[n][0] == "eye"), None)
    open_end = False
    if eye is not None and not any(k in ("stop", "comma") for k, _ in t[z + 1:eye]):
        if eye + 1 == len(t) and run.broke is not None and not t[eye][1][0].endswith(".") and run.broke[0].lower() != "only":
            open_end = True
        elif eye + 1 == len(t) or t[eye + 1][0] in ("stop", "comma", "fill"):
            z = eye
    core = t[a:z + 1]
    while core and core[0][0] in ("fill", "comma", "stop", "vision"):
        core.pop(0)
    kinds = {k for k, _ in core}
    kind = "other" if "other" in kinds else "head" if "head" in kinds else ""
    r = Region(core[0][1].start(), core[-1][1].end(), kind, {}, why=None)
    left_out = []
    if kind != "other" and not run.implant:
        try:
            r.lenses, r.why, left_out = _read(core, open_end)
        except _Bad as bad:
            r.why = str(bad) if str(bad) != "no power" or "add" not in kinds else None
            left_out = [m.span() for k, m in core if k == "va"]
    r.adds = "add" in kinds and kind != "other"
    r.values = frozenset(abs(v) for k, m in core if k == "num" and (v := _value(m)))
    r.lone = sum(k == "num" for k, _ in core) == 1 and not kinds & {"eye", "axis", "cyl", "sph", "add", "head"} and not re.match(r"\W*(?:for )?(?:driving|distance|reading|readers?|computer|glasses)\b", text[core[-1][1].end():], I)
    odd = run.broke[0] if run.broke else ""
    tail = text[core[-1][1].end():run.broke.start()] if run.broke else ""
    if run.unread or SIGN.match(odd):                                        # a sign whose number could not be read
        r.lenses = {}
    elif r.lenses and odd and re.fullmatch(r"[ /-]*(?:and )?", tail) and (re.match(r"\d|o\b|oh\b|dot\b|point\b", odd, I) or "and" not in tail and not BEHIND.match(odd) and not TOPIC.match(odd) and not said_findings.STRUCTURE.match(odd)):
        r.lenses, r.why = {}, f'"{odd}" behind the numbers was not understood'      # "axis one o five", "1 and 3/4", "9O"
    elif r.lenses and kind != "head" and (w := re.search(r"([A-Za-z][\w'-]*)[ :]*$", text[max(0, r.start - 40):r.start])) and w[1].lower() not in ("is", "are", "to", "with", "and", "the", "in", "her", "his", "glasses", "rx", "prescription", "needs", "give", "try", "a", "for", "prescribe", "prescribed", "dispense", "wrote"):
        r.lenses, r.why = {}, f'"{w[1]}" in front of the numbers was not understood'      # "Total30 OD -3.00": contact lenses
    behind = text[core[-1][1].end():core[-1][1].end() + 60]
    if r.lenses and (m := LEFT.match(re.split(r"[.;\n]", behind)[0])):
        r.lenses, r.why = {}, f'"{m[0].strip(" ,")}" behind the numbers was not understood'
    num = next((m for k, m in core if k == "num"), None)
    if num and r.lenses and all(not x.cyl and abs(x.sphere) <= 2 for x in r.lenses.values()) and CHANGE.search(text[max(0, num.start() - 60):num.start()]):
        r.lenses, r.why = {}, "a change, not the power itself"
    r.blank = tuple(m.span() for k, m in core if k in ("num", "va", "near", "prism") and m.span() not in left_out)
    return r


# "Elevation limited minus 2 right eye": how far an eye can turn, no lens. Only whole numbers up to 5 right behind the name of the movement.
MOVES = re.compile(r"(\b(?:elevation|depression|(?:ab|ad|supra|infra)duction|(?:under|over)-?action|ductions?|versions?|motility)\b(?:(?!\b(?:refraction|manifest|mrx|wearing|wears|cycloplegic|glasses|spec\w*|contacts?|rx|sph\w*|current|new|lens\w*|retinoscopy|vision)\b)[^.;\n\d]){0,40}?)((?:\bminus |-)(?:[1-5]|one|two|three|four|five)\b)"
                   r"(?! ?(?:[.:/]\d|point\b|and an? (?:half|quarter)|sph\w*|cyl\w*|axis|x\b|at\b|add\b|plus\b|minus\b|[+-]|\d))", I)
SIGN = re.compile(r"^[+-]|^(?:minus|plus)$|[¼½¾]", I)


def _said(text: str, a: int, b: int) -> str:
    return " ".join(text[a:b].split())


@lru_cache(1)                    # one review reads the same dictation three times; nobody changes what comes back
def regions(text: str) -> list[Region]:
    """Every place where powers of a lens are said."""
    if not re.search(r"\d|plano|\b(?:minus|plus|refract\w*|mrx|add|prisms?)\b", text, I):
        return []
    turned = text
    for _ in range(4):                                                    # "right eye minus 2, left eye minus 3"; the places of all other words stay the same
        turned = MOVES.sub(lambda m: m[1] + " " * len(m[2]), turned)
    out = []
    for run in _runs(_tokens(turned)):
        try:
            r = _region(text, run)
        except Exception as exc:                                         # never a lost dictation over a reading fault: the words are asked about
            log.warning("refraction could not be read: %s", logsafe.error(exc))
            r = Region(run.toks[0][1].start(), run.toks[-1][1].end(), "head", {}, why="the numbers could not be read")
        if r:
            out.append(r)
    if not any(r.kind == "head" for r in out):
        lone = [r for r in out if r.lone]                                  # "With minus 2.25 the right eye sees 20/20, with minus 1.75 the left ...": two of them are no change
        two = {id(r) for a, b in zip(lone, lone[1:]) if b.start - a.end < 100 and EYE.search(text[a.start:b.end + 40]) for r in (a, b)}
        out = [r for r in out if not r.lone or id(r) in two]
    cuts = [(a + m.start(), a + m.end()) for a, b in sr.sentences(text) for m in re.finditer(r"[^\n]+", text[a:b]) if m[0].strip()]      # a typed note has lines, not full stops
    starts = [a for a, _ in cuts]
    for a, b in cuts if "prism" in text.lower() else ():
        if IN_GLASSES.match(text[a:b][:LONG]) and not any(r.start < b and r.end > a for r in out):
            out.append(Region(a, b, "head", {}, why="the prism was not understood"))
    out += [Region(m.start(), m.end(), "head", {}, why="plus or minus was not said") for m in SLASHED.finditer(text) if not any(r.start < m.end() and r.end > m.start() for r in out)]
    out.sort(key=lambda r: r.start)
    if not out:
        return []
    own: set[int] = set()
    for r in out:
        n0, n1 = max(0, bisect_right(starts, r.start) - 1), max(0, bisect_left(starts, r.end) - 1)
        own |= set(range(n0, n1 + 1))
        r.words = _said(text, max(cuts[n0][0], r.start - LONG // 2), min(max(cuts[n1][1], r.end), r.end + LONG // 2))
        prev = _said(text, *cuts[n0 - 1]) if n0 else ""
        if prev and not _subject(prev):                                   # "Costco numbers.": shown beside the numbers
            r.words = f"{prev[-LONG // 2:]} {r.words}"
        r.clash = any(SWAP.search(w) or FIXES.search(w) and not TOPIC.search(w) for w in (_said(text, *c) for c in cuts[n1 + 1:n1 + 3]))
        end = max(cuts[n1][1], r.end)
        after = text[r.end:min(end, r.end + LONG)]
        if m := _SUBJECT.search(after):                                   # what is said about the cornea corrects no glasses, and "OS cornea clear" names no eye of theirs
            after = EYE_LAST.sub("", after[:m.start()])
        r.clash = r.clash or any(x.search(text[r.start:r.end] + after[:80]) for x in (AT_ONCE, SWAP))
        if r.kind != "other":
            r.missing = _missing(text[r.start:r.end] + after, text[max(cuts[n0][0], r.start - LONG):min(end, r.end + LONG)], _said(text, *cuts[n1 + 1]) if n1 + 1 < len(cuts) else "", text if r is out[0] else "")
    # two readings of one eye are nobody's to choose here
    today = [r for r in out if r.kind != "other"]
    seen: dict[str, Lens] = {}
    differ = any(not same(seen.setdefault(eye, x), x) for r in today for eye, x in r.lenses.items())
    lenses = [x for r in today for x in r.lenses.values()]
    adds = {x.add for x in lenses if x.add}
    two_adds = any(r.adds and not r.lenses and adds and r.values and not adds <= r.values for r in today)
    back = any(r.clash for r in today)
    clash = differ or two_adds or back or bool(seen) and any(not r.lenses and not (r.adds and not r.why) for r in today)
    has_add = bool(adds) or any(r.adds for r in today)
    for r in today:
        r.missing = frozenset(x for x in r.missing if (not has_add if x == "add" else x not in seen)) if r.lenses else frozenset()
        if r.missing and not clash:
            r.why = "; ".join([*([r.why] if r.why else []), "no line for " + " and ".join("the add" if x == "add" else x for x in sorted(r.missing))])
    shown = " ".join(r.words for r in out)
    begins = [r.start for r in out]
    ends = list(accumulate((r.end for r in out), max))
    behind = {bisect_right(starts, r.end - 1) for r in out if r.kind != "other"}      # the sentence right behind them: "Lenscrafters.", "Sign error."
    said = []                                                             # (how much it matters, where, the words)
    for n, (a, b) in enumerate(cuts):
        if n not in own:
            if (_may_speak(w := _said(text, a, min(b, a + LONG))) or n in behind and not _subject(w)) and w not in shown:
                said.append((not (FIXES.search(w) or SWAP.search(w) or ABOUT.search(w) or THESE.match(w)), a, w[:LONG // 2]))
            continue
        for m in [*FIXES.finditer(text, a, b), *SWAP.finditer(text, a, b), *(m for m in ABOUT.finditer(text, a, b) if AGAINST.search(text[max(a, m.start() - 40):m.end() + 40]))]:      # speech without full stops
            k = bisect_right(begins, m.start() + LONG // 2)                # the regions whose quoted words reach this far
            if (not k or m.start() > ends[k - 1] + LONG // 2 - 20) and not any(abs(m.start() - x) < 60 for _, x, _ in said[-12:]):
                said.append((False, m.start(), _said(text, max(a, m.start() - 40), min(b, m.end() + 60))))
    def far(x):                                                           # the ones that matter most and stand nearest
        k = bisect_right(begins, x[1])
        return x[0], min(abs(x[1] - y) for y in [*begins[k:k + 1], *ends[max(0, k - 1):k]])
    also = [w for _, _, w in sorted(sorted(said, key=far)[:6], key=lambda x: x[1])]
    for r in today:
        r.clash, r.also = clash or r.clash, also
        r.why = r.why or (None if not r.lenses else "two different numbers were said for one eye" if differ else "two different adds were said" if two_adds else "something was taken back or corrected beside them" if back else None)
    return out


def _missing(own: str, sentence: str, following: str, whole: str) -> frozenset:
    """The eyes (and the add) that these words name beside the numbers: "left eye the same" must not get lost behind the line for the right eye."""
    eyes = set()
    own, following = NO_GLASSES.sub(" ", own), NO_GLASSES.sub(" ", following)
    for m in EYE.finditer(own):
        eyes |= _eye(m[0])
    for m in NOW_EYE.finditer(sentence):
        eyes |= _eye(m[1])
    for m in SAME_THERE.finditer(whole):                                  # "The other eye is the same.", "Left eye the same refraction."
        eyes |= _eyes(m[0]) or {"OD", "OS"}
    if following and re.match(r"\W*(?:and |the )*same (?:on|in|for|with) (?:the )?(?:left|right|o[ds]|other|fellow)\b", following, I):
        eyes |= _eyes(following) or {"OD", "OS"}
    if following and not _subject(following) and re.match(r"\W*(?:and |the |in the |on the )*(?:right|left|o[ds])\b", following, I):
        eyes |= _eyes(EYE.search(following)[0])
    return frozenset(eyes) | ({"add"} if AN_ADD.search(sentence) else set())


def _subject(words: str) -> bool:
    """Is this about something else by name (vision, pressure, a structure of the eye)?"""
    return bool(TOPIC.search(words) or said_findings.STRUCTURE.search(words))


def _may_speak(words: str) -> bool:
    """May this sentence change the numbers, or whose they are ("Left eye minus 2.", "The axis should be 80.", "These are from 3 years ago.")? It is only shown, so in doubt it is."""
    if SWAP.search(words) or THESE.match(words) or POWER_LIKE.search(words) or NUMBERS.search(words):
        return True
    words = re.sub(r"(?i)\bshould (?:be seen|return|come|follow|continue|start|see)\b", " ", words)
    if re.search(r"(?i)\b(?:outside|optometr\w*|optician|last|previous|old)\b", words):
        words = re.sub(r"(?i)\bexam\b", " ", words)
    words = re.sub(rf"(?i)\b(?:in|for|every|within) (?:about )?(?:\d+|a|{_NW})(?: ?(?:-|to|or) ?\d+)? (?:day|week|month|year)s?\b(?! old)", " ", words)      # "seen in 1 year"
    against = AGAINST.search(words) or ABOUT.search(words) and re.search(r"(?i)\bno\b", words)
    words = re.sub(rf"(?i)\b(?:\d+|a|{_NW})[ -](?:day|week|month|year|yr)s?\b", " ", words)
    if ABOUT.search(words) or AN_ADD.search(words):
        return bool(VALUE.search(words) or SIGNED.search(words) or FIXES.search(words) or against) and not re.fullmatch(r"\W*pd\W.*", words, I)
    return not _subject(words) and bool(EYE.search(words) and (VALUE.search(words) or SIGNED.search(words)) or SIGNED.search(words) or FIXES.search(words) or against)


def same(a: Lens, b: Lens) -> bool:
    """The same pair of glasses? A cylinder may be written either way round, and what only one of the two names is no contradiction."""
    def way(x):
        return (x.sphere + x.cyl, -x.cyl, (x.axis + 89) % 180 + 1) if x.cyl > 0 and x.axis else (x.sphere, x.cyl, x.axis)
    return a.balance == b.balance and way(a) == way(b) and all(x == y or x is None or y is None for x, y in ((a.add, b.add), (a.va, b.va), (a.near, b.near))) and (a.prism == b.prism or not a.prism or not b.prism)


def parse(typed: str) -> Lens:
    """What somebody typed for one eye. ValueError says what is wrong with it."""
    t = " ".join(typed.translate(_DASH).split()).rstrip(" .,;")
    poor = re.search(r"(?i) (cf|hm|lp|nlp|ni)$", t)                                   # no letters read, or no improvement
    t = t[:poor.start()] if poor else t
    t = re.sub(r"(?<=\d)(?=[+-]\d)", " ", re.sub(r"(?i)(?<=\d)(?=x)", " ", t))        # -2.25-0.50x90
    t = re.sub(r"(?i)^((?:[+-]? ?[\d.]+|plano|pl))[ ,/]*([+-] ?[\d.]+)[ ,/]+(\d{1,3})(?= |$|,)(?! ?/)", r"\1 \2 x \3", t)      # the x left out
    toks = _tokens("OD " + t)
    if any(k in ("word", "eye", "head", "other", "implant", "stop", "vision") for k, _ in toks[1:]):
        raise ValueError(HOW)
    if len(toks) > 1 and toks[1][0] == "num" and not toks[1][1]["sign"]:
        if _number(toks[1][1]["digits"] or toks[1][1]["spoken"])[0] == 0:
            toks = _tokens("OD plano" + t[toks[1][1].end() - 3:])
        else:
            raise ValueError("say plus or minus before the power, like " + ("+" + t if t[0].isdigit() else "-2.25"))
    try:
        got, note, _ = _read(toks)
    except _Bad as bad:
        says = str(bad)
        raise ValueError(says if re.search(r"axis|cylinder|steps|possible|add|prism|power$", says) and says != "no power" else HOW) from None
    if note or poor and got["OD"].va or len(got["OD"].prism) > 2 or re.match(r"20/0", got["OD"].va or ""):
        raise ValueError(HOW)
    if got["OD"].balance and (got["OD"].add or got["OD"].prism or got["OD"].cyl or got["OD"].sphere):
        raise ValueError("a balance lens has no power of its own (the optician matches the other eye): write balance alone")
    if abs(got["OD"].sphere) >= 15 and "." not in t.split()[0] + t[:4]:
        raise ValueError(f"write a power this strong with its decimals, like {t[0]}{abs(got['OD'].sphere):.2f}")
    return replace(got["OD"], va=poor[1].upper()) if poor else got["OD"]


def tidy(typed: str) -> str:
    return str(parse(typed))


def problems(findings) -> dict[str, str]:
    """field -> why it cannot be signed: numbers nobody could make glasses from."""
    out = {}
    for eye, f in FIELDS.items():
        v = (getattr(findings, f) or "").strip()
        if v:
            try:
                parse(v)
            except ValueError as exc:
                out[f] = f"Glasses {eye} \"{v}\": {exc}"
    return out


def as_written(typed: str | None) -> str | None:
    """In the one written form; as typed where it cannot be read (a draft may hold half a line, signing refuses it)."""
    try:
        return tidy(typed) if (typed or "").strip() else None
    except ValueError:
        return typed


def last(conn, visit) -> dict | None:
    """The newest signed glasses measurements before this visit: {"encounter_id", "on", "od", "os", "amended"}."""
    row = conn.execute(
        "SELECT e.encounter_id, e.patient_id, e.date_of_service, f.refraction_od, f.refraction_os, EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND NOT n.content ? 'glasses') AS amended "
        "FROM encounters e JOIN clinical_findings f USING (encounter_id) WHERE e.patient_id = %(p)s AND e.encounter_id <> %(e)s AND e.status IN ('signed', 'billed') "
        "AND (f.refraction_od IS NOT NULL OR f.refraction_os IS NOT NULL) AND (e.date_of_service < %(day)s OR (e.date_of_service = %(day)s AND e.signed_at < coalesce(%(at)s, now()))) "
        "ORDER BY e.date_of_service DESC, e.signed_at DESC NULLS LAST LIMIT 1", {"p": visit["patient_id"], "e": visit["encounter_id"], "day": visit["date_of_service"], "at": visit["signed_at"]}).fetchone()
    if not row:
        return None
    audit.read(conn, "encounters", [row], "encounter_id")
    return {"encounter_id": row["encounter_id"], "on": row["date_of_service"], "od": row["refraction_od"], "os": row["refraction_os"], "amended": row["amended"]}


# ---------------------------------------------------------------- the draft and the question

def clear(result) -> None:
    """Takes out what a model put into the two fields: these numbers come from the technician or the physician's own press."""
    result.findings.refraction_od = result.findings.refraction_os = None
    result.evidence = [e for e in result.evidence if e.field not in FIELDS.values()]


def _held(findings, chart: dict | None) -> dict[str, tuple[Lens | None, bool]]:
    """What the note holds for each eye, or the technician wrote down: (the numbers, None where they cannot be read; is it the physician's entry?)."""
    out = {}
    for eye, f in FIELDS.items():
        mine, theirs = ((x or "").strip() for x in (getattr(findings, f), (chart or {}).get(f)))
        if v := mine or theirs:
            try:
                out[eye] = parse(v), bool(mine) and mine != theirs
            except ValueError:
                out[eye] = None, bool(mine) and mine != theirs
    return out


def _covers(note: Lens, words: Lens) -> bool:
    """Does the note's line say all of the other, in either way of writing a cylinder? It may say more (the vision)."""
    return same(note, words) and all(getattr(note, k) for k in ("add", "prism", "va", "near") if getattr(words, k))


def lost(text: str, findings, chart: dict | None = None) -> list[tuple[Region, dict[str, Lens]]]:
    """What was dictated and the note does not hold, or holds otherwise: (where, eye -> what the note says instead)."""
    rs, held, out = regions(text), _held(findings, chart), []
    texts = [" ".join(sr.words(getattr(findings, k) or "")) for k in ("assessment_text", "plan_text")] if rs else []
    final = {eye: x for r in rs if r.kind != "other" for eye, x in r.lenses.items()}                 # said last
    pressed = any(by for _, by in held.values())                          # the physician put numbers in, with these words on the screen
    for r in rs:
        if any(" ".join(sr.words(text[r.start:r.end])) in t for t in texts):
            continue
        if r.adds and not r.lenses:                                       # "... Cornea clear. Add plus 2.50."
            adds = {x.add for x, _ in held.values() if x and x.add}
            if not adds or r.values and not adds <= r.values:
                out.append((r, {}))
        elif not r.lenses:                                                # nothing could be read: the technician's numbers do not answer that
            if not pressed:
                out.append((r, {}))
        else:
            other = {e: x for e, (x, by) in held.items() if e in r.lenses and x and not (same(x, final[e]) if by else _covers(x, final[e]))}
            mine = {e for e, (_, by) in held.items() if by}
            left = {x for x in r.missing if (not any(y and y.add for y, _ in held.values()) if x == "add" else x not in mine)}
            if other or any(e not in held for e in r.lenses) or left or (r.why or r.clash) and not set(r.lenses) <= mine:
                out.append((r, other))
    return out


def questions(transcript: str, findings, chart: dict | None = None) -> list[tuple[str, str, str]]:
    rs = lost(coverage.physician_words(transcript), findings, chart)
    if not rs:
        return []
    def quoted(ws):
        return " and ".join(f'"{w}"' for w in list(dict.fromkeys(w.replace('"', "'") for w in ws))[:6])
    other = {e: x for _, o in rs for e, x in o.items()}
    why = "; ".join([*dict.fromkeys(r.why for r, _ in rs if r.why), *(["also said: " + quoted(w for r, _ in rs for w in r.also)] if any(r.also for r, _ in rs) else [])])
    return [("uncertain", FIELD, f"Glasses numbers: dictated ({quoted(r.words for r, _ in rs)}) but " + (f"the note says {' and '.join(f'{e} {x}' for e, x in sorted(other.items()))}" if other else "not in the note") + (f" ({why})" if why else ""))]


def lines(transcript: str, findings, chart: dict | None = None) -> tuple[list[dict], list[str]]:
    """(what one press files, word for word, in the place of what stands there; the words no line stands for)."""
    out, rest, held = [], [], _held(findings, chart)
    def there(eye, lens):                                                 # what stands in that eye's place, unless it says all of it already
        now = held[eye][0] if eye in held else None
        return now and _covers(now, lens)
    for r, _ in lost(coverage.physician_words(transcript), findings, chart):
        new = [{"structure": FIELD, "eye": e, "words": str(x), "said": r.words, "instead": str(held[e][0]) if e in held and held[e][0] else None} for e, x in sorted(r.lenses.items()) if not there(e, x) and not r.clash]
        out += [x for x in new if x not in out]
        rest += [] if new else [r.words]
    return out, list(dict.fromkeys(rest))


def is_answered(field: str, note: str, chart: str, transcript: str) -> bool:
    """The note's line differs from the technician's: is that what was dictated (or the same glasses), with nothing of the technician's gone?"""
    try:
        a, b = parse(note), parse(chart)
    except ValueError:
        return False
    if _covers(a, b):
        return True
    said = {FIELDS[e]: x for r in regions(coverage.physician_words(transcript)) if r.kind != "other" and not r.clash for e, x in r.lenses.items()}
    return field in said and same(a, said[field]) and all(getattr(a, k) for k in ("add", "prism") if getattr(b, k))


def is_shown(words: str, findings, chart: dict | None = None) -> bool:
    """Are these words (added after the note was made) a refraction and nothing else, which the question about the glasses numbers shows, or which the note holds?"""
    rs = regions(words)
    return bool(rs) and not any(k == "word" for k, _ in _tokens(words)) and (all((r.lenses or r.adds) and not r.missing for r in rs) or bool(questions(words, findings, chart)))


def without(text: str) -> str:
    """The text with the numbers of every refraction blanked and a full stop on both sides of it ("pressures 25 and 26, MRx OD ..."), for the checks that compare
    vision and pressure with the technician's."""
    out = list(text)
    for r in regions(text):
        before = next((k for k in range(r.start - 1, max(-1, r.start - 4), -1) if not text[k].isspace()), None)
        for k in (before, r.end) if r.kind != "other" else ():
            if k is not None and k < len(text) and text[k] in ",;":
                out[k] = "."
        if r.kind == "head" and r.start and text[r.start - 1] == " ":        # "pressures 25 and 26 MRx OD ..."
            out[r.start - 1] = "."
        for a, b in r.blank if r.kind != "other" else ():
            for k in range(a, b):
                out[k] = " " if out[k].isdigit() or out[k] in "/+" else out[k]
    return "".join(out)
