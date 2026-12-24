"""Glasses measurements (refraction). "Manifest refraction right eye minus 2.25 minus 0.50 axis 90, 20/20" used to vanish: there was no field for it
and no question about it.

- One line per eye in one written form, `-2.25 -0.50 x 090 add +2.00 prism 2 BO 20/20 -1 J1`, in the exam fields refraction_od / refraction_os. `parse`
  reads what somebody types and names what is impossible (axis 190, a cylinder without its axis, no plus or minus).
- `fill` files a dictated refraction only if every word of it is known, it is plainly today's own (manifest, MRx, new prescription), both eyes are sure and
  nothing beside it may take it back. A wrong pair of glasses is worse than one press, so nothing here guesses.
- Everything else is ONE question that quotes the words (CODE). Its lines say exactly what one press files; numbers that cannot be read, old glasses, an
  autorefraction and contact lenses are only quoted. It closes when the box holds numbers for each eye, when the words stand in the assessment or the
  plan, or when the physician leaves them out.
- The software reads these numbers, never the model: what a provider put into the two fields is replaced.
"""
import re
from dataclasses import dataclass, replace

from . import audit, coverage, said_findings
from . import scribe_review as sr

I = re.I
FIELD, CODE = "refraction", "refraction"
FIELDS = {"OD": "refraction_od", "OS": "refraction_os"}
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

    def __str__(self):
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
WORDS_NUM = rf"{_NW}(?:[ -]{_NW})*(?: point {_NW}(?:[ -]{_NW})*)?(?: and (?:a |one )?(?:half|quarter|three quarters))?|point {_NW}(?:[ -]{_NW})*|(?:a |one )?half(?= (?:axis|at|sphere|cyl))|(?:a |one )quarter|three quarters"
DIGITS = r"(?:\d{1,3}\.\d{1,3}|\.\d{1,3}|\d{1,4}(?: point \d{1,3})?(?: and (?:a |one )?(?:half|quarter|three quarters))?)"
_FRACTION = {"half": .5, "quarter": .25, "three quarters": .75}


def _ints(ws: list[str]) -> list[int]:
    """["one", "eighty"] -> [1, 80]; ["twenty", "five"] -> [25]; ["one", "hundred", "five"] -> [105]."""
    out: list[int] = []
    for k, w in enumerate(ws):
        if w == "hundred":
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
    if m := re.search(r"(?:^| and )(?:(?:a|one) )?(half|quarter|three quarters)$", t):
        part, t = _FRACTION[m[1]], t[:m.start()].strip()
        if not t:
            return part, None
    if re.match(r"[\d.]", t):
        t = t.replace(" point ", ".")
        if "." in t:
            return (None if part else float(t)), None
        n = int(t)
        if part:
            return n + part, None
        return (n / 100 if n % 25 == 0 and (n > 20 or len(t) == 3) and n else float(n) if n <= 20 and len(t) < 3 or not n else None), n
    whole, _, dec = t.partition("point")
    a, d = _ints(whole.split()), _ints(dec.split())
    if dec:
        if part or len(a) > 1 or not d:
            return None, None
        return float(f"{a[0] if a else 0}.{''.join(map(str, d))}"), None
    if part:
        return (a[0] + part if len(a) == 1 else None), None
    if len(a) == 1:
        return (float(a[0]) if a[0] <= 20 else a[0] / 100 if a[0] % 25 == 0 else None), a[0]
    if len(a) == 2:
        return (a[0] + a[1] / 100 if a[0] <= 20 and a[1] in (25, 50, 75) else None), (a[0] * 100 + a[1] if a[0] == 1 and a[1] >= 10 else None)
    if len(a) == 3 and a[:2] == [1, 0] and a[2] < 10:       # "one oh five"
        return None, 100 + a[2]
    return None, a[2] if len(a) == 3 and a[:2] == [0, 0] else None


# ---------------------------------------------------------------- the words of a refraction

VA = r"20 ?/ ?\d{2,3}\b(?: ?(?:[+-]|\b(?:minus|plus) )?[1-5](?!\d|[./]\d| (?:point|and|sphere|cyl\w*|axis|x|at|add|half)\b)(?=\W|$))?"
_BASE = r"(?:base[ -](?:in|out|up|down)|b[ioud]\b)"
KINDS = [
    # other numbers of the same kind that are no refraction of today: contact lenses, the glasses in use, a machine's reading
    ("other", r"auto ?-?refract\w*|auto ?-?rx|retinoscop\w*|lensomet\w*|wearing|wears|(?:current|present|old|older|previous|prior|existing|habitual|her|his|their) (?:pair of )?(?:glasses|spectacles?|eyeglass(?:es)?|rx|prescription|refraction|mrx|correction|specs)"
              r"|last (?:refraction|mrx|rx|prescription)|contact lens(?:es)?|contacts?\b(?! (?:the|us|her|him|me)\b)|scl\b|rgp\b|over ?-?refraction|readers|cheaters"),
    ("implant", r"iols?\b|intraocular lens(?:es)?|implants?|toric|target\w*|aim(?:ing|ed)?|biometry|iol ?master|lenstar|keratometry|k'?s\b|k readings?|topograph\w*|pentacam|sn60\w*|zcb\w*|monovision"),
    ("head", r"(?:today'?s |(?:the )?(?:final|manifest|subjective|cycloplegic|dry|wet|distance|new|updated) )*(?:refraction|mrx|mr\b(?!\.? [A-Z])|crx|manifest|subjective)(?: today)?|refract(?:s|ed|ing) (?:to|at)"
             r"|(?:the )?(?:new|final|updated|today'?s) (?:glasses|spectacles?|eyeglass(?:es)?)(?: (?:prescription|rx))?|(?:the )?(?:new|final|updated|today'?s) (?:prescription|rx)|(?:glasses|spectacles?|eyeglass(?:es)?) (?:prescription|rx)"),
    ("va", VA),
    ("near", r"j ?\d{1,2}\+?(?!\w)"),
    ("prism", rf"(?:prism(?: of)? )?(?:\d{{1,2}}(?:\.\d{{1,2}})?) (?:(?:prism )?diopters? (?:of )?|prism |pd )?{_BASE}|(?:prism(?: of)? )(?:\d{{1,2}}(?:\.\d{{1,2}})?) {_BASE}"),
    ("add", r"(?:with )?(?:an? |the )?(?:near |reading |bifocal )?add(?:s|ition)?(?: power)?(?: of)?(?=\W+(?:[+\d.]|plus\b|(?:one|two|three)\b|(?:both|right|left|o[dsu])\b|is\b|$))"),
    ("num", rf"(?:(?P<sign>[+-]|\b(?:minus|plus|negative)\b) ?)?(?:(?P<digits>(?<![\d/]){DIGITS}(?![\d/]))|(?P<spoken>\b(?:{WORDS_NUM})\b))"),
    ("plano", r"plano\b|pl\b"),
    ("sph", r"(?:diopters? )?(?:spheres?|spherical|sph\b)|ds\b|diopters?|d\b(?!\.)"),
    ("cyl", r"(?:diopters? (?:of )?)?(?:cylinder|cyl\b)"),
    ("axis", r"(?:axis|axes|access)(?: (?:of|at))?|x(?= ?\d)|×|@|at(?= ?(?:axis )?(?:\d|(?:" + _NW + r")\b))|times(?= \d)|by(?= ?\d)"),
    ("eye", r"(?:(?:in |for |of |on )?(?:the |her |his )?)(?:right(?: eye)?|left(?: eye)?|o\.d\b\.?|o\.s\b\.?|o\.u\b\.?|o[dsu]\b|both(?: eyes)?|each eye|bilateral(?:ly)?)(?!\w)"),
    ("vision", r"(?:best[ -]corrected |corrected |distance |visual )?(?:visions?|acuity|va\b)|bcva\b"),
    ("fill", r"(?:is|are|was|and|with|gives|gave|giving|shows|showed|to|the|in|of|on|for|a|an|today|corrects|correcting|corrected|correctable|yields|yielding|degrees|eyes?|power|performed|done|her|his)\b|°"),
    ("stop", r"[.;?!](?=\s|$)|\n+"),
    ("comma", r"[,:()/]| -+ (?!\.?\d)"),
]
TOKEN = re.compile("|".join(f"(?P<{k}>{('' if k in ('num', 'stop', 'comma', 'axis', 'fill') else chr(92) + 'b')}{rx})" for k, rx in KINDS) + r"|(?P<word>[^\s]+?(?=[\s.,;:!?]|$))", I)
_DASH = {0x2212: "-", 0x2013: "-", 0x2014: "-", 0x2019: "'", 0x00a0: " "}
# Where a sentence beside the refraction is plainly about something else. Anything that may speak about these numbers makes them a question.
TOPIC = re.compile(r"\b(?:iop|pressures?|tension|visions?|acuity|pupils?|motility|eoms?|fields?|confrontation|slit lamp|external|dilated|exam|cataracts?|dry eyes?|glaucoma|myopia|hyperopia|astigmatism|presbyopia|refractive error|drops?|lids?|lash\w*|margins?"
                   r"|assessment|impression|diagnosis|plan|return|recheck|follow[- ]?up|start|continue|refer|oct|photos?)\b", I)
AGAINST = re.compile(sr.CORRECTION.pattern + r"|\b(?:old|older|previous\w*|prior|last|past|earlier|before|years?|months?|ago|yesterday|records?|outside|optometr\w*|optician|brought|copied|from|per|states?|says?|said|reports?|claims?|mother|father|mom|dad|parents?|husband|wife"
                     r"|spouse|sons?|daughters?|brothers?|sisters?|sibling|friend|twin|wearing|wears|wore|contacts?|auto\w*|not|never|no longer|instead|wrong|mistake\w*|incorrect|swap\w*|switch\w*|revers\w*|flip\w*|other eye|opposite|vice versa|should|oops|oh|pardon|my bad"
                     r"|repeat\w*|redo\w*|re-?check(?:ed)? (?:the|that|it)|unreliable|inaccurate|unable|could not|couldn'?t|if|ignore|disregard|delete|undo|these|those|this is|that is|that'?s|same|chang\w*|transpos\w*|dr|doctor|hypothetical\w*|example)\b", I)
ABOUT = re.compile(r"\b(?:refraction|refracted|refracts|mrx|crx|manifest|axis|axes|sphere|cylinder|cyl|glasses|eyeglass\w*|spectacles?|prism|diopters?|bifocals?|progressives?|rx|the (?:numbers?|prescription|lens(?:es)?))\b|\badd\W+(?:\+|plus\b|[\d.])", I)
# "New glasses prescription given today.": whole clauses about handing it out say nothing about the numbers
HANDED = set("plan plans new updated update glasses eyeglasses eyeglass spectacle spectacles prescription rx given give gave dispense dispensed release released provide provided print printed to patient the her him them today full time "
             "wear for distance and a was is will we i get fill filled ok okay".split())


SURGERY = re.compile(r"\b(?:cataract (?:surgery|extraction)|phaco\w*|implant\w*|intraocular|iols?|lens (?:power|calculation|exchange))\b", I)


@dataclass
class Region:
    start: int
    end: int
    kind: str                     # head = today's own by name, "" = not said, other = old glasses, a machine, contact lenses
    lenses: dict                  # eye -> Lens; empty when the numbers could not be read
    quotes: dict                  # eye -> [words]
    sure: bool
    why: str | None = None        # the impossible number, in words
    after_lens: int = 0           # where the first power stands
    words: str = ""               # the sentence(s) it stands in
    loose: bool = False           # its sentence says more than was read: the question stays until it is answered


def _tokens(text: str) -> list:
    flat = text.translate(_DASH)
    return [(m.lastgroup if m.lastgroup not in ("sign", "digits", "spoken") else "num", m) for m in TOKEN.finditer(flat)]


def _eyes(t: str) -> frozenset:
    s = sr.sides(re.sub(r"\b(o)\.([dsu])\b\.?", r"\1\2", t, flags=I)) or ({"OD", "OS"} if re.search(r"\b(?:both|each|bilateral\w*)\b", t, I) else set())
    return frozenset(s)


class _Bad(Exception):
    pass


def _va(t: str) -> str:
    m = re.match(r"20 ?/ ?(\d+)\s*(?:([+-]|minus|plus)? ?([1-5]))?$", t.strip(), I)
    return f"20/{m[1]}" + (f" {'+' if (m[2] or '-').lower() in ('+', 'plus') else '-'}{m[3]}" if m[3] else "")


def _prism(t: str) -> tuple:
    b = re.search(r"base[ -](in|out|up|down)|\bb([ioud])\b", t, I)
    return float(re.search(r"\d+(?:\.\d+)?", t)[0]), "B" + (b[1] or b[2])[0].upper()


def _read(toks: list) -> tuple[dict, dict, bool]:
    """The two eyes of one run of tokens: (eye -> Lens, eye -> [(start, end)], plain?). _Bad when a number has no sure place."""
    toks = [(k, m) for k, m in toks if k not in ("fill", "head", "other", "implant", "vision")]
    items, k, plain = [], 0, True          # ("E", eyes, span) ("L", Lens, span) ("A", add, span, apart) ("V", va, span) ("N", ...) ("P", ...)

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
            items.append(("E", _eyes(m[0]), m.span())); k += 1
        elif kind in ("va", "near", "prism"):
            items.append(({"va": "V", "near": "N", "prism": "P"}[kind], _va(m[0]) if kind == "va" else m[0].upper().replace(" ", "") if kind == "near" else _prism(m[0]), m.span())); k += 1
        elif kind == "add":
            j = skip(k + 1)
            if at(j) != "num" or (toks[j][1]["sign"] or "+") not in ("+", "plus", "Plus"):
                raise _Bad("the add has no number")
            items.append(("A", power(j), (m.start(), toks[j][1].end()), k == 0 or toks[k - 1][0] in ("comma", "stop", "va", "near"))); k = j + 1
        elif kind == "plano" or kind == "num" and m["sign"]:
            v = 0.0 if kind == "plano" else power(k)
            j = k + 1
            if at(j) == "add" and at(skip(j + 1)) != "num":          # "+2.50 add"; "+1.00 add +2.50" is a sphere and its add
                if v <= 0:
                    raise _Bad("an add is a plus power")
                items.append(("A", v, (m.start(), toks[j][1].end()), k == 0 or toks[k - 1][0] in ("comma", "stop", "va", "near"))); k = j + 1
                continue
            whole = kind == "num" and m["sign"] == "-" and m[0][1] == " " or kind == "num" and m["digits"] and "." not in m["digits"] and "and" not in m["digits"] and abs(v) >= 10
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
                whole = whole or abs(n) >= 4 and "." not in toks[c][1][0]
                end, j = toks[a - 1][1].end(), a
            plain = plain and not whole          # "minus 12", "minus 5 axis 90": a decimal point may have been lost; "OD - 2.25" may be a dash
            items.append(("L", Lens(v, n, axis), (m.start(), end))); k = j
        else:
            raise _Bad("not every number has a place")
    # who is whose: the eye before its numbers all through, or behind them all through
    kinds = "".join(x[0] for x in items)
    order = re.sub("[^EL]", "", kinds)
    got: dict[str, Lens] = {}
    spans: dict[str, list] = {"OD": [], "OS": []}
    behind = order.startswith("L")
    cur, adds, just, nears = None, [], None, []
    if "L" not in order:
        raise _Bad("no power")

    def put(eyes, lens, span):
        for e in eyes:
            if e in got:
                raise _Bad("one eye has two powers")
            got[e] = lens
            spans[e].append(span)

    def give(eyes, name, v):
        nonlocal plain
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
                    give(x[1], "va", items[n - 1][1]); plain = False
            elif x[0] == "V" and not hold and n + 2 == len(items):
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
                adds.append((items[n + 1][1] if n + 1 < len(items) else None, x[1], x[3], x[2]))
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
            elif x[0] == "N" and adds and items[n - 1][0] in "AE":
                nears.append((len(adds), x[1]))
            else:
                if nxt == "E" and after != "L" and len(items[n + 1][1]) == 2 and set(items[n + 1][1]) <= set(got):      # "20/20 both eyes": each, or together?
                    give(items[n + 1][1], names[x[0]], x[1]); plain = False; n += 1
                elif nxt == "E" and after != "L":
                    raise _Bad("which eye is which is not clear")
                else:
                    give(cur, names[x[0]], x[1])
                    for e in cur:
                        spans[e][-1] = (spans[e][-1][0], x[2][1])
            n += 1
    last = max(got, key=lambda e: spans[e][0][1]) if got else None
    for n, a in enumerate(adds, 1):
        eyes, v, apart, span = a[:4]
        if eyes is None:
            mine = a[4] if len(a) > 4 else cur
            if len(adds) == 1 and len(got) == 2 and (last in mine or behind):
                eyes, plain = frozenset(got), plain and apart           # said once, behind both: it is for both
            else:
                eyes = mine
                plain = plain and (len(adds) == len(got) or len(got) == 1)
        give(eyes, "add", v)
        for at_add, near in nears:
            if at_add == n:
                give(eyes, "near", near)
        for e in eyes:
            spans[e].append(span)
    if len({got[e].cyl > 0 for e in got if got[e].cyl}) == 2:            # minus in one eye, plus in the other: one sign was probably misheard
        plain = False
    for e in got:
        if why := fault(got[e]):
            raise _Bad(why)
    return got, spans, plain


def _lensy(run: list) -> bool:
    """Do these tokens hold powers of a lens? With a name for it any signed number will do, without one it must look like nothing else."""
    named = any(k in ("head", "other") for k, _ in run)
    for n, (k, m) in enumerate(run):
        nxt = next((x for x in run[n + 1:n + 3] if x[0] not in ("comma",)), (None, None))[0]
        if k == "plano" and (named or m[0].lower() == "plano"):
            return True
        if k == "num" and m["sign"]:
            v = _number(m["digits"] or m["spoken"])[0]
            quarter = bool(m["digits"]) and bool(re.search(r"\.(?:00|25|50?|75)$", m["digits"])) or bool(m["spoken"]) and v is not None and v % 1 != 0 or bool(m["digits"]) and "." not in m["digits"] and int(re.match(r"\d+", m["digits"])[0]) >= 25 and v is not None
            if named or quarter or nxt in ("sph", "cyl", "axis", "add"):
                return True
        if k == "add" and nxt == "num":
            return True
    return named and any(k == "axis" for k, _ in run)


@dataclass
class _Run:
    toks: list
    broke: bool        # an unknown word ended it


def _runs(toks: list) -> list[_Run]:
    """Neighbouring tokens that all belong to a refraction, cut where a new one is named and where "vision" opens a sentence."""
    out, cur = [], []
    for n, (k, m) in enumerate(toks):
        opens = n == 0 or toks[n - 1][0] == "stop"
        if k == "word":
            out.append(_Run(cur, True)); cur = []
            continue
        if k in ("head", "other", "implant") and any(x[0] in ("num", "plano", "head", "other", "implant") for x in cur) or k == "vision" and opens and cur:
            if k in ("head", "other") and cur and not any(x[0] in ("num", "plano") for x in cur) and not any(x[0] == "implant" for x in cur):
                cur.append((k, m))          # "her current glasses prescription", "new refraction, glasses prescription"
                continue
            out.append(_Run(cur, False)); cur = []
        cur.append((k, m))
    out.append(_Run(cur, False))
    return [r for r in out if r.toks]


def regions(text: str) -> list[Region]:
    """Every place where powers of a lens are said."""
    if not re.search(r"\d|plano|\b(?:minus|plus)\b", text, I):
        return []
    toks, out = _tokens(text), []
    sentences = [(a, b) for a, b in sr.sentences(text)]
    for run in _runs(toks):
        t = run.toks
        kinds = {k for k, _ in t}
        if not _lensy(t) or "implant" in kinds and "head" not in kinds:
            continue
        here = text[max(0, t[0][1].start() - 80):t[-1][1].end() + 40]
        if not kinds & {"head", "other", "axis", "add"} and SURGERY.search(here):      # "with a plus 21.5 lens": the implant
            continue
        # from its name, else from the eye before its first power; to the last number (and the eye behind it, when nothing else follows)
        named = next((n for n, (k, _) in enumerate(t) if k in ("head", "other")), None)
        first = next(n for n, (k, m) in enumerate(t) if k in ("plano", "add") or k == "num" and (m["sign"] or named is not None and n > named))
        a = first
        while a > 0 and t[a - 1][0] in ("eye", "fill", "comma", "vision") and not (t[a - 1][0] == "eye" and any(k == "eye" for k, _ in t[a:first])):
            a -= 1
        before = next((n for n in range(first, -1, -1) if t[n][0] in ("head", "other")), None)
        a = before if before is not None else a
        z = max(n for n, (k, _) in enumerate(t) if k in ("num", "plano", "va", "near", "prism", "sph", "cyl", "add"))
        tail = [k for k, _ in t[z + 1:]]
        eye = next((n for n in range(z + 1, len(t)) if t[n][0] == "eye"), None)
        if eye is not None and not any(k in ("stop", "comma") for k in tail[:eye - z - 1]) and (eye + 1 == len(t) and (not run.broke or t[eye][1][0].endswith(".")) or eye + 1 < len(t) and t[eye + 1][0] in ("stop", "comma")):
            z = eye
        core = t[a:z + 1]
        while core and core[0][0] in ("fill", "comma", "stop", "vision"):
            core.pop(0)
        s, e = core[0][1].start(), core[-1][1].end()
        kind = "other" if any(k == "other" for k, _ in core) else "head" if any(k == "head" for k, _ in core) else ""
        r = Region(s, e, kind, {}, {}, False, after_lens=t[first][1].start())
        around = [(x, y) for x, y in sentences if x < e and y > s]
        r.words = " ".join(text[around[0][0]:around[-1][1]].split())
        if kind != "other" and "implant" not in kinds:
            try:
                got, spans, plain = _read(core)
                r.lenses = got
                r.quotes = {eye: [" ".join(text[x:y].split()) for x, y in dict.fromkeys(spans[eye])] for eye in got}
                r.sure = plain and kind == "head"
            except _Bad as bad:
                r.why = str(bad)
        pre, post = text[around[0][0]:s].strip(" .,;:"), text[e:around[-1][1]].strip(" .,;:?!")
        r.loose = bool(post and not _elsewhere(post)) or bool(re.search(r"\?\s*$", text[e:around[-1][1]]))
        n0, n1 = sentences.index(around[0]), sentences.index(around[-1])
        prev = text[slice(*sentences[n0 - 1])] if n0 else ""
        nxt = text[slice(*sentences[n1 + 1])] if n1 + 1 < len(sentences) else ""
        if AGAINST.search(prev):                                     # "This is from her optometrist.": shown beside the numbers
            r.sure, r.words = False, f"{' '.join(prev.split())} {r.words}"
        if nxt and not _elsewhere(nxt) and not _goes_on(nxt):
            r.sure = False
            if AGAINST.search(nxt) or re.search(r"\d", nxt):
                r.loose, r.words = True, f"{r.words} {' '.join(nxt.split())}"
        if r.loose or pre and not _elsewhere(pre):
            r.sure = False
        out.append(r)
    # two readings: one eye with two different lenses is nobody's to choose here; and anything else said about the numbers makes all of it a question
    today = [r for r in out if r.kind != "other"]
    seen: dict[str, Lens] = {}
    clash = any(seen.setdefault(eye, x) != x for r in today for eye, x in r.lenses.items()) or bool(seen) and any(not r.lenses for r in today)
    rest, left = "", 0
    for r in out:
        rest += text[left:r.start] + " \n "
        left = r.end
    rest += text[left:]
    more = [" ".join(x.split()) for x in re.split(r"[.;\n]+(?=\s|$)", rest) if any(ABOUT.search(c) and not _handed(c) for c in re.split(r",\s", x))]
    doubt = bool(more) or any(r.kind == "other" for r in out)
    for r in today:
        if clash:
            r.lenses, r.quotes = {}, {}
        r.sure = r.sure and not clash and not doubt
        for x in more:                                               # "The axis should be 80.": the numbers alone do not answer that
            r.loose = True
            r.words += "" if x in r.words else f" {x}."
    return out


def _goes_on(sentence: str) -> bool:
    """Does the next sentence only go on with these numbers ("Left eye minus 1.75 sphere.")? Its own region is judged on its own."""
    return not any(k == "word" for k, _ in _tokens(sentence))


def _handed(clause: str) -> bool:
    return set(re.findall(r"[a-z]+", clause.lower())) <= HANDED


def _elsewhere(words: str) -> bool:
    """Is this plainly about something else (or about handing the prescription out)?"""
    return _handed(words) or not AGAINST.search(words) and bool(TOPIC.search(words) or said_findings.STRUCTURE.search(words)) and not ABOUT.search(re.sub(r"\brefractive error\b", " ", words))


def parse(typed: str) -> Lens:
    """What somebody typed for one eye. ValueError says what is wrong with it."""
    t = " ".join(typed.translate(_DASH).split())
    t = re.sub(r"(?<=\d)(?=[+-]\d)", " ", re.sub(r"(?i)(?<=\d)(?=x)", " ", t))        # -2.25-0.50x90
    t = re.sub(r"(?i)^((?:[+-]? ?[\d.]+|plano|pl)) ?([+-] ?[\d.]+) (\d{1,3})(?= |$)(?! ?/)", r"\1 \2 x \3", t)      # the x left out
    toks = _tokens("OD " + t)
    if any(k in ("word", "eye", "head", "other", "implant", "stop") for k, _ in toks[1:]):
        raise ValueError(HOW)
    if len(toks) > 1 and toks[1][0] == "num" and not toks[1][1]["sign"]:
        if _number(toks[1][1]["digits"] or toks[1][1]["spoken"])[0] == 0:
            toks = _tokens("OD plano" + t[toks[1][1].end() - 3:])
        else:
            raise ValueError("say plus or minus before the power, like " + ("+" + t if t[0].isdigit() else "-2.25"))
    try:
        got, _, _ = _read(toks)
    except _Bad as bad:
        says = str(bad)
        raise ValueError(says if re.search(r"axis|cylinder|steps|possible|add|prism|power$", says) and says != "no power" else HOW) from None
    return got["OD"]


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
    """The newest signed glasses measurements before this visit: {"on", "od", "os", "amended"}."""
    row = conn.execute(
        "SELECT e.encounter_id, e.patient_id, e.date_of_service, f.refraction_od, f.refraction_os, EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment') AS amended "
        "FROM encounters e JOIN clinical_findings f USING (encounter_id) WHERE e.patient_id = %(p)s AND e.encounter_id <> %(e)s AND e.status IN ('signed', 'billed') "
        "AND (f.refraction_od IS NOT NULL OR f.refraction_os IS NOT NULL) AND (e.date_of_service < %(day)s OR (e.date_of_service = %(day)s AND e.signed_at < coalesce(%(at)s, now()))) "
        "ORDER BY e.date_of_service DESC, e.signed_at DESC NULLS LAST LIMIT 1", {"p": visit["patient_id"], "e": visit["encounter_id"], "day": visit["date_of_service"], "at": visit["signed_at"]}).fetchone()
    if not row:
        return None
    audit.read(conn, "encounters", [row], "encounter_id")
    return {"on": row["date_of_service"], "od": row["refraction_od"], "os": row["refraction_os"], "amended": row["amended"]}


# ---------------------------------------------------------------- the draft and the question

def fill(result, transcript: str, evidence) -> None:
    """Puts a plainly dictated refraction of today into the two fields, and nothing else into them."""
    f = result.findings
    f.refraction_od = f.refraction_os = None
    result.evidence = [e for e in result.evidence if e.field not in FIELDS.values()]
    rs = [r for r in regions(coverage.physician_words(transcript)) if r.kind != "other"]
    if not rs or not all(r.sure for r in rs):
        return
    for r in rs:
        for eye, lens in r.lenses.items():
            setattr(f, FIELDS[eye], str(lens))
            result.evidence += [evidence(field=FIELDS[eye], quote=q) for q in r.quotes[eye]]


def _in_text(r: Region, text: str, findings) -> bool:
    """Do the words of it stand in the assessment or the plan?"""
    said = " ".join(sr.words(text[r.start:r.end]))
    return any(said in " ".join(sr.words(getattr(findings, k) or "")) for k in ("assessment_text", "plan_text"))


def lost(text: str, findings) -> list[Region]:
    """What was dictated and the note does not hold."""
    return [r for r in regions(text) if not _in_text(r, text, findings) and (not r.lenses or r.loose and not r.sure or any(not getattr(findings, FIELDS[e]) for e in r.lenses))
            and not (r.kind != "other" and not r.lenses and not r.loose and all(getattr(findings, x) for x in FIELDS.values()))]


def questions(transcript: str, findings) -> list[tuple[str, str, str]]:
    rs = lost(coverage.physician_words(transcript), findings)
    if not rs:
        return []
    quotes = " and ".join(f'"{w}"' for w in dict.fromkeys(r.words.replace('"', "'") for r in rs))
    why = next((f" ({r.why})" for r in rs if r.why), "")
    return [("uncertain", FIELD, f"Glasses numbers: dictated ({quotes}) but not in the note{why}")]


def lines(transcript: str, findings) -> tuple[list[dict], list[str]]:
    """(what one press files, word for word; the words no line stands for)."""
    out, rest = [], []
    for r in lost(coverage.physician_words(transcript), findings):
        new = [{"structure": FIELD, "eye": e, "words": str(x), "said": r.words} for e, x in sorted(r.lenses.items()) if not getattr(findings, FIELDS[e])]
        out += new
        rest += [] if new else [r.words]
    return out, list(dict.fromkeys(rest))


def without(text: str) -> str:
    """The text with the numbers of every refraction blanked, for the checks that compare vision and pressure with the technician's."""
    out = list(text)
    for r in regions(text):
        for m in re.finditer(r"[\d./+]+", text[r.after_lens:r.end]) if r.kind != "other" else ():
            for k in range(r.after_lens + m.start(), r.after_lens + m.end()):
                out[k] = " " if out[k].isdigit() or out[k] in "/+" else out[k]
    return "".join(out)
