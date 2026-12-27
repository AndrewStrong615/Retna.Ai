"""The visit assistant works an answer out of this patient's own measurements: "What was the pressure before the laser?", "vision since the first injection", "was the pressure
ever above 30?", "how far apart were the injections?". Part of the look-up (look_up.search), which shows the entries themselves below it.

- It counts and concludes nothing: the numbers of the signed visits, each with its day, before and after something that stands on this chart with a day. Never that a laser "worked".
- A wording is known whole or not at all: one word that is none of ours, and nothing is worked out (the entries are shown as ever).
- Which event was meant is always named with its day, and how many of its kind there are. What else happened on the list of medicines or treatments since then stands there, too.
- A number measured on the day itself is "that day": nobody recorded whether it was before or after.
Pure: the rows are those of over_time.build, so the public demo runs this same code.
"""
import datetime as dt
import math
import re
from dataclasses import dataclass

from . import cds, over_time

EYES = {"OD": "Right eye", "OS": "Left eye"}
MOST = 6                                   # a longer row is told by its first, lowest, highest and last

_FILL = re.compile(r"^(?:(?:hey |ok |okay |and |so |please |can you |could you |tell me |show me |show |give me |do you know |do we know |i want to know |let me know |look up |find |just )+)", re.I)
_SMALL = re.compile(r"\b(?:the|a|an|her|his|their|she|he|they|patients?|patient s|was|were|is|are|did|do|does|has|have|had|been|being|what|what s|whats|which|how|we|you|i|please|eye|eyes|like|look|looking|there|that|this|of|in|for|it|ever|then|about|any|much|and what)\b", re.I)
_M = r"(?P<m>(?:intraocular )?(?:pressures?|iops?|i o p|tensions?)|visions?|(?:best corrected )?visual acuit(?:y|ies)|bcva|best corrected vision|acuit(?:y|ies)|v ?a|sight)(?: readings?| numbers?| values?| measurements?)?"
_A = r"(?P<a>highest|lowest|best|worst|maximum|minimum|max|min|peak)"
_NTH = r"(?:(?P<nth>first|last|latest|most recent|newest|previous) )?"
_KIND = r"(?P<shot>(?:intravitreal )?(?:injections?|shots?)(?: treatments?)?)|(?P<slt>slt|selective laser(?: trabeculoplasty)?)|(?P<ltp>laser trabeculoplasty|trabeculoplasty)|(?P<lpi>lpi|(?:laser )?(?:peripheral )?iridotomy)|(?P<yag>yag(?: laser)?(?: cap(?:sulotomy)?)?|capsulotomy)|(?P<prp>prp|panretinal(?: laser)?(?: photocoagulation)?)|(?P<laser>lasers?(?: treatments?)?)|(?P<cataract>(?:cataract|phaco)(?: surgery| surgeries| operation| extraction)?)|(?P<vit>(?:pars plana )?vitrectomy|ppv)|(?P<trab>trabeculectomy|trab)|(?P<operation>surgery|surgeries|operations?)"
_DRUG = r"(?P<drug>[a-z][a-z0-9 ]{2,38}?)"
_BEGAN, _ENDED = r"(?:start(?:ed|ing)?|switch(?:ed|ing) to|chang(?:ed|ing) to|beg[iau]n(?:ning)?|added|adding)", r"(?:stop(?:ped|ping)?|quit(?:ting)?|discontinu(?:ed|ing)|came off|coming off|off)"
_EVENT = rf"{_NTH}(?:(?:{_BEGAN} (?:on )?)?(?:{_KIND})(?: {_BEGAN})?|{_ENDED} (?P<d1>[a-z][a-z0-9 ]{{2,38}}?)|(?P<d2>[a-z][a-z0-9 ]{{2,38}}?) {_ENDED}|(?:{_BEGAN} (?:on )?)?{_DRUG}(?: {_BEGAN})?)"
_REL = r"(?P<r>before and after|pre|post|right before|just before|shortly before|before|prior to|right after|just after|shortly after|(?:day|week|month) after|after|following|since|from|around|at time|at|on day|day|when on|when taking|when using|when|with|without|while on|while taking|while using|during|on|taking|using)"
_CHANGE = r"(?:(?: ?\b(?:go|goes|going|gone|went|come|came|get|got|gotten|drop|dropped|rise|risen|rose|fall|fallen|fell|change|changed|improve|improved|respond|responded|do|doing|done|better|worse|up|down|higher|lower|develop|developed|behave|behaved|happened|to)\b)*)"
_N = r"(?P<n>\d{1,2})"
FORMS = [("around", re.compile(p, re.I)) for p in (
    rf"(?:(?:{_A}|first|last|latest|next) )?{_M}{_CHANGE} {_REL} {_EVENT}", rf"{_CHANGE} ?{_M}{_CHANGE} {_REL} {_EVENT}", rf"{_REL} {_EVENT} {_CHANGE} ?{_M}{_CHANGE}",
    rf"{_EVENT} (?:lower|lowered|raise|raised|help|helped|change|changed|affect|affected|improve|improved|bring down|brought down|reduce|reduced) {_M}(?: down| up)?", rf"{_M}{_CHANGE} respond(?:ed)? to {_EVENT}")]
FORMS += [("beyond", re.compile(p, re.I)) for p in (
    rf"(?:when |first time |last time |first |last |many times |often |times |days )*(?:{_CHANGE} ?){_M}{_CHANGE}(?: last| first)? (?P<side>above|over|higher than|greater than|more than|at least|below|under|less than|lower than|at most) {_N}(?: mm ?hg)?",
    rf"(?:when |first time |last time |many times |often |times )*(?P<side>above|over|below|under) {_N}(?: mm ?hg)? {_M}")]
FORMS += [("apart", re.compile(p, re.I)) for p in (
    rf"(?:(?:far|many days|many weeks|many months) apart|(?:many )?(?:time|days|weeks|months|long) between|intervals? between|gaps? between|spacing between|spacing|often get|often getting|often got|often gets) (?:last two |last few |last |all |two )?(?:{_DRUG} )?(?P<shot>(?:intravitreal )?(?:injections?|shots?))",
    rf"often (?:get|getting|got|gets|given) {_DRUG}",
    r"(?P<shot>(?:injection|shot|treatment) (?:intervals?|spacing|dates)|(?:injections?|shots?) (?:apart|intervals?|spaced))")]
FORMS += [("stretch", re.compile(rf"{_A} {_M}{_CHANGE}", re.I)), ("stretch", re.compile(rf"(?:when )?{_M}{_CHANGE} {_A}", re.I)), ("stretch", re.compile(rf"{_M}{_CHANGE}", re.I))]
_NAMES = {"slt": r"^(?!.*(?:argon|\balt\b)).*(?:trabeculoplasty|\bslt\b)", "ltp": r"trabeculoplasty|\b(?:slt|alt)\b", "lpi": r"iridotomy|\blpi\b", "yag": r"^(?!.*iridotomy).*(?:capsulotomy|\byag\b)", "prp": r"panretinal|\bprp\b", "laser": r"laser|trabeculoplasty|iridotomy|capsulotomy|photocoagulation|\b(?:slt|lpi|yag|prp)\b",
          "cataract": r"cataract|phaco", "vit": r"vitrectomy|\bppv\b", "trab": r"trabeculectomy|\btrab\b", "operation": r"surgery|operation|cataract|phaco|vitrectomy|trabeculectomy|trabeculotomy|goniotomy|canaloplasty|\bvalve\b|ahmed|baerveldt|detachment repair|retinopexy|\b(?:dmek|dsaek|dsek|dalk|pkp)\b|hydrus|\bxen\b|blepharoplasty|ptosis repair|\btube\b|shunt|stent|graft|buckle|extraction|keratoplasty|excision", "shot": r"intravitreal"}
_WORD = {"ltp": "laser trabeculoplasty", "shot": "injection into the eye", "slt": "SLT", "lpi": "laser iridotomy", "yag": "YAG capsulotomy", "prp": "panretinal laser", "laser": "laser", "cataract": "cataract surgery", "operation": "operation", "vit": "vitrectomy", "trab": "trabeculectomy"}
_LOW = {"CF": 1.9, "HM": 2.3, "LP": 2.7, "NLP": 3.0}      # web/lib/encounter/trend.ts has the same order


_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
_ONES = {w: i + 1 for i, w in enumerate("one two three four five six seven eight nine".split())}
_NUMBER = re.compile(rf"\b({'|'.join(_TENS)})(?: ({'|'.join(_ONES)}))?\b")
_DURING = ("on", "while on", "when on", "taking", "using", "while taking", "while using", "when taking", "when using", "with", "during")
_EARLY = ("before", "pre", "prior to", "right before", "just before", "shortly before")
_FORM = {"drop", "drops", "injection", "injections", "shot", "shots", "intravitreal", "acetate", "maleate", "tartrate", "sodium", "hydrochloride"}
_WORDS = {"high": "Highest", "low": "Lowest", "best": "Best", "worst": "Worst"}


@dataclass
class Asked:
    form: str
    m: str | None = None                   # iop | va
    best: str | None = None                # high | low | best | worst
    rel: str | None = None
    kind: str | None = None                # a key of _NAMES, or "drug"
    drug: str | None = None
    ended: bool = False
    nth: str | None = None                 # first | last
    many: bool = False
    began: bool = False
    side: str | None = None                # above | below
    n: int | None = None


def _uncounted(maybe: list[dict]) -> str:
    return "Not counted: " + ", ".join(f"{x['name']} {_on(x['on'])}" for x in maybe[:4]) + (f" and {len(maybe) - 4} more" if len(maybe) > 4 else "")


def _on(d) -> str:
    d = dt.date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d:%b} {d.day}, {d.year}"


def _a_drug(words: str) -> bool:
    """Nothing but names of drugs we know, and "drops" or "injection" behind them. "no timolol" is none."""
    w, i, found = re.sub(r"\b(?:eye |intravitreal )?(?:drops?|injections?|shots?)$", "", words.strip()).split(), 0, False
    while i < len(w):
        n = next((n for n in range(min(5, len(w) - i), 0, -1) if cds.NAMES.get(" ".join(w[i:i + n]))), 0)
        if not n:
            return False
        i, found = i + n, True
    return found


def understand(text: str) -> Asked | None:
    """`text`: the question without its eye and its period. Every word of it is in a form, or it is none."""
    for sign, word in ((">=|≥", " at least "), ("<=|≤", " at most "), (">", " above "), ("<", " below ")):
        text = re.sub(sign, word, text)
    t = re.sub(r"[^a-z0-9.%/ ]+", " ", text.lower().replace("'", " ").replace("’", " ")).replace(".", " ")
    if re.match(r"(?:how (?:high|low|good|bad) )?(?:is|are)\b", " ".join(t.split())) and " ever " not in t:
        return None                         # "is the pressure above 20?" asks about today
    t = re.sub(r"\bs\b", " ", _NUMBER.sub(lambda x: str(_TENS[x[1]] + (_ONES[x[2]] if x[2] else 0)), t))
    t = re.sub(r"\b(?:right|just) (when|at)\b", r"\1", t)
    t = re.sub(r"\b(\d{1,2}) (?:or|and) (higher|more|above|greater|up|lower|less|below|under)\b", lambda x: f"at {'least' if x[2] in ('higher', 'more', 'above', 'greater', 'up') else 'most'} {x[1]}", t)
    t = re.sub(r"\bt ?max\b", "highest pressure", re.sub(r"\bhow (high|low)\b", r"\1est", " ".join(t.split())))
    t = _FILL.sub("", t + " ")
    t = re.sub(r" (?:on record|on file|recorded|measured)$", "", " ".join(_SMALL.sub(" ", t).split()))
    if not t or len(t) > 140:
        return None
    for form, rx in FORMS:
        if not (x := rx.fullmatch(t)):
            continue
        g = {k: v for k, v in x.groupdict().items() if v}
        a = Asked(form, m=None if form == "apart" else "iop" if re.search(r"press|iop|i o p|tension", g["m"]) else "va", rel=g.get("r"))
        a.best = {"highest": "high", "maximum": "high", "max": "high", "peak": "high", "lowest": "low", "minimum": "low", "min": "low"}.get(g.get("a"), g.get("a"))
        if a.best and (a.m == "iop") == (a.best in ("best", "worst")):      # "highest vision", "best pressure": nobody can tell what is meant
            return None
        a.kind = next((k for k in _NAMES if k in g), None)
        if drug := g.get("d1") or g.get("d2") or g.get("drug"):
            if not _a_drug(drug) or a.kind and form != "apart":
                continue
            a.kind, a.drug, a.ended = "drug" if form != "apart" else a.kind, drug, "drug" not in g
        if form == "around" and not a.kind:
            continue
        a.nth = {"first": "first", None: None}.get(g.get("nth"), "last")
        a.began = form == "around" and (bool(re.search(rf"\b{_BEGAN}\b", t)) or a.rel in _DURING)      # "when we started Eylea": the first one
        a.many = bool(a.kind and a.kind in g and re.search(r"(?:injections|shots|lasers|surgeries|operations|treatments)\b", g[a.kind]))
        if a.best and a.rel in ("around", "at time", "on day", "day", "when"):
            return None                     # the highest of one day?
        if form == "around" and a.rel in (*_DURING, "without") and (a.kind != "drug" or a.ended or a.rel == "without"):
            return None                     # "vision with injections", "pressure without timolol": which days are meant?
        if form == "beyond":
            if a.m != "iop":
                return None
            a.side, a.n = "above" if re.match(r"above|over|higher|greater|more|at least", g["side"]) else "below", int(g["n"])
            a.side = {"at least": "from", "at most": "to"}.get(g["side"], a.side)
        return a
    return None


def _height(v) -> float | None:
    """Higher = sees better; None = has no place in an order."""
    s = str(v or "").strip()
    if m := re.fullmatch(r"20/([1-9]\d{1,3})(?: ([+-]\d))?", s):
        return -(math.log10(int(m[1]) / 20) - 0.02 * int(m[2] or 0))
    return -_LOW[s.split(" ")[0]] if s and s.split(" ")[0] in _LOW else None


def _values(visits: list[dict], m: str) -> list[dict]:
    """[{on, v}] of the visits that measured it, oldest first; both kinds of vision, each by its name."""
    out = []
    for v in visits:
        star = "*" if v["corrected"] else ""
        said = [v["iop"] + star] if m == "iop" and v["iop"] else [f"{v[k]}{star} {n}" for k, n in (("va_cc", "with correction"), ("va_sc", "without correction")) if m == "va" and v[k]]
        if said:
            out.append({"on": v["on"], "v": ", ".join(said), "raw": v})
    return out


def _days(on: list) -> str:
    return ", ".join(map(_on, on[:3])) + (f" and {len(on) - 3} more day{'s' if len(on) > 4 else ''}" if len(on) > 3 else "")


def _peak(rows: list[dict], m: str, best: str) -> list[dict]:
    """The highest / lowest, on every day it was measured (the kinds of vision apart)."""
    out = []
    for k, name in ((("iop", ""),) if m == "iop" else (("va_cc", " with correction"), ("va_sc", " without correction"))):
        number = (lambda r: float(r["raw"]["iop"]) if over_time._number(r["raw"]["iop"]) else None) if m == "iop" else (lambda r: _height(r["raw"][k]))      # noqa: B023
        seen = [(number(r), r) for r in rows if number(r) is not None]
        if seen:
            top = (max if best in ("high", "best") else min)(h for h, _ in seen)
            told = {}                       # "CF 1 FT" and "CF 5 FT" share one height: each keeps its own words and days
            for h, r in seen:
                if h == top:
                    told.setdefault(r["raw"][k] + ("*" if r["raw"]["corrected"] else "") + name, []).append(r["on"])
            out.append({"v": ", ".join(f"{v} ({_days(on)})" for v, on in told.items()), "of": len(seen)})
    return out


def _row(rows: list[dict]) -> str:
    return ", ".join(f"{r['v']} ({_on(r['on'])})" for r in rows)


def _told(rows: list[dict], m: str) -> list[str]:
    """All of them with their days; a long row by its first, its extremes and its last."""
    if len(rows) <= MOST:
        return [_row(rows)]
    ends = [f"{word}: {p['v']}" for best, word in ((("low", "lowest"), ("high", "highest")) if m == "iop" else (("worst", "worst"), ("best", "best"))) for p in _peak(rows, m, best)]
    odd = _odd(rows, m)
    return [f"{len(rows)} times, the first {_row(rows[:1])}, the last {_row(rows[-1:])}", *ends, *([_no_number(odd)] if odd else [])]


def _odd(rows: list[dict], m: str) -> list[dict]:
    """Those that have no place in an order ("soft"): never left out in silence beside a highest or a worst."""
    return [r for r in rows if not (over_time._number(r["raw"]["iop"]) if m == "iop" else all(_height(r["raw"][k]) is not None for k in ("va_cc", "va_sc") if r["raw"][k]))]


def _no_number(rows: list[dict]) -> str:
    return f"Without a number to compare: {_row(rows[-4:])}" + (f" and {len(rows) - 4} more" if len(rows) > 4 else "")


def _name(t: dict) -> str:
    return t["name"] + (f": {t['drug']}" if t["drug"] else "")


def _events(a: Asked, data: dict) -> list[tuple[list[dict], list[dict]]]:
    """What was meant, oldest first: [{on, until, name, known, lasts}], and what may have been one as well and is not counted. Two of them for a drug that was injected AND listed."""
    if a.kind != "drug":
        out, maybe, rx = [], [], re.compile(_NAMES[a.kind], re.I)
        for t in data["given"]:
            one = {"on": t["on"], "until": None, "name": _name(t), "known": True, "lasts": False}
            if rx.search(t["name"]) and not t["no_eye"]:
                out.append(one)
            elif rx.search(t["name"]) or a.kind in ("operation", "laser") and not t["drug"] and not re.search(_NAMES["operation" if a.kind == "laser" else "laser"] + r"|intravitreal|injection|\bshot\b", t["name"], re.I) or a.kind == "shot" and not over_time._NO_DRUG_IN.search(t["name"]) and (t["drug"] or not re.search(_NAMES["operation"], t["name"], re.I)):
                maybe.append({**one, "name": one["name"] + (", eye not recorded" if t["no_eye"] else "")})
        return [(out, maybe)]
    want = cds.read(a.drug).ingredients
    holds = lambda name: want <= cds.read(name or "").ingredients      # noqa: E731
    given, listed = [t for t in data["given"] if holds(t["drug"]) or holds(t["name"])], [d for d in data["drops"] if holds(d["name"])]
    # a brand that is on file means that one alone: Susvimo is no Lucentis, though both hold ranibizumab
    brand = {w for w in re.findall(r"[a-z]{4,}", a.drug.lower()) if w not in " ".join(want).lower() and w not in _FORM}
    own = lambda name: brand & set(re.findall(r"[a-z]{4,}", name.lower()))      # noqa: E731
    if brand and any(own(_name(t)) for t in given) + any(own(d["name"]) for d in listed):
        given, listed = [t for t in given if own(_name(t))], [d for d in listed if own(d["name"])]
        brand = set()
    note = f"{a.drug.title()} itself is not on file here; this holds the same drug" if brand else None
    if a.ended or re.search(r"\bdrops?\b", a.drug) or listed and a.rel in _DURING:
        given = []
    elif re.search(r"\b(?:injections?|shots?)\b", a.drug):
        listed = []
    groups = []
    if given:
        out, maybe = [], []
        for t in given:
            one = {"on": t["on"], "until": None, "name": _name(t), "known": True, "lasts": False, "note": note}
            (maybe if t["no_eye"] else out).append({**one, "name": one["name"] + (", eye not recorded" if t["no_eye"] else "")})
        maybe += [{"on": t["on"], "name": t["name"] + ", drug not recorded" + (", eye not recorded" if t["no_eye"] else "")} for t in data["given"] if not t["drug"] and re.search(r"intravitreal|injection|\bshot\b", t["name"], re.I) and t not in given and not cds.read(t["name"]).ingredients]
        groups.append((out, sorted(maybe, key=lambda x: x["on"])))
    out, maybe = [], []
    for d in listed:
        if a.ended and not d["until"]:
            continue
        one = {"on": d["until"] if a.ended else d["since"], "until": d["until"], "since": d["since"], "name": d["name"], "known": d["known"] or a.ended, "lasts": True, "note": note}
        on = next((x for x in listed if a.ended and x is not d and x["since"] <= d["until"] and (x["until"] is None or x["until"] > d["until"])), None)
        if on:                                  # another strength or name of it stood on the list from that day on: she never stopped
            maybe.append({**one, "name": f"{d['name']} (it went on as {on['name']}), off the list"})
        else:
            (maybe if d["no_eye"] else out).append({**one, "name": one["name"] + (", no eye named" if d["no_eye"] else "")})
    if out or maybe:
        groups.append((sorted(out, key=lambda e: e["on"]), maybe))
    return groups


def _else(data: dict, event: dict, until: str | None) -> list[str]:
    """What else changed since then (or while it was listed), on that day too: nobody can tell from a number what moved it."""
    out, given = [], {}
    for d in data["drops"]:
        name = d["name"] + (" (steroid)" if d["kind"] == "steroid" else "") + (", no eye named" if d["no_eye"] else "")
        for what, day in (("on the list", d["since"]), ("off the list", d["until"])):
            itself = event["lasts"] and d["name"] == event["name"] and day in (event["on"], event["until"])
            if day and event["on"] <= day <= (until or day) and not itself and (d["known"] or what == "off the list"):
                out.append((day, f"{name} {what} {_on(day)}"))
    for t in data["given"]:
        if event["on"] <= t["on"] <= (until or t["on"]) and not (t["on"] == event["on"] and _name(t) == event["name"]):
            given.setdefault(_name(t) + (", eye not recorded" if t["no_eye"] else ""), []).append(t["on"])
    out += [(on[0], f"{name} {_on(on[0])}" if len(on) == 1 else f"{name}, {len(on)} times from {_on(on[0])} to {_on(on[-1])}") for name, on in given.items()]
    said = [x for _, x in sorted(out)]
    return said if len(said) <= 8 else [*said[:7], f"and {len(said) - 7} more"]


def _best(a: Asked, pool: list[dict], side: str) -> list[str]:
    odd = _odd(pool, a.m)
    return ([f"{_WORDS[a.best]} {side}: {p['v']}, measured {p['of']} time{'' if p['of'] == 1 else 's'}" for p in _peak(pool, a.m, a.best)]
            or ([] if odd else [f"{_WORDS[a.best]} {side}: not measured at a signed visit"])) + ([_no_number(odd)] if odd else [])


def _around(a: Asked, data: dict) -> list[dict]:
    """One block per event that was meant: usually one, for a drug every stretch it stood on the list."""
    return [b for events, maybe in _events(a, data) for b in _blocks(a, data, events, maybe)]


def _blocks(a: Asked, data: dict, events: list[dict], maybe: list[dict]) -> list[dict]:
    rows, blocks = _values(data["visits"], a.m), []
    if not events:
        return [{"title": f"No day on which {a.drug} came off the list for this eye" if a.ended else f"No {_WORD.get(a.kind, a.drug)} with this eye and a day on file", "lines": [_uncounted(maybe)]}] if maybe else []
    if events[0]["lasts"] and a.nth is None:
        chosen = events if len(events) <= 4 else [events[0], *events[-3:]]
        if a.best and a.rel in _DURING and len(events) > 1:
            pool = [r for r in rows if any(e["on"] < r["on"] <= (e["until"] or r["on"]) for e in events)]
            blocks.append({"title": f"{a.drug}: {len(events)} times on the list", "lines": _best(a, pool, "while it was listed, after each first day")})
    elif a.nth or a.many or a.began:
        chosen = [events[-1] if a.nth == "last" else events[0]]
    else:                                   # "before the laser", and there were two: nobody can tell which one is meant
        chosen = events[::-1] if len(events) <= 3 else [events[-1], events[0]]
    for e in chosen:
        k, day = events.index(e), dt.date.fromisoformat(e["on"])
        lines, where = [e["note"]] if e.get("note") else [], "" if len(events) == 1 else f", {'the first' if k == 0 else 'the last' if k == len(events) - 1 else f'number {k + 1}'} of {len(events)}"
        during = a.rel in _DURING and e["lasts"]
        until = e["until"] if during and not a.ended else None
        before, same = [r for r in rows if r["on"] < e["on"]], [r for r in rows if r["on"] == e["on"]]
        after = [r for r in rows if r["on"] > e["on"] and (until is None or r["on"] <= until)]
        if e["lasts"]:
            stood = "off the list " + _on(e["on"]) if a.ended else ("on the list since " if e["known"] else "brought from the old system ") + _on(e["on"]) + (", until " + _on(e["until"]) if e["until"] else "")
            title = f"{e['name']}: {stood}{where}"
        else:
            title = f"{e['name']}, {_on(day)}{where}"
        if a.best:                          # the day itself is neither: its number stands in a line of its own
            for early in (True, False) if a.rel == "before and after" else (a.rel in _EARLY,):
                side = "before that day" if early else "while it was listed, after the first day" if during else "after that day"
                lines += _best(a, before if early else after, side)
        if not e["known"]:
            lines.append("When it was begun is not known")
        elif not during or before:
            lines.append(f"Before: {_row(before[-1:]) if before else 'not measured at a signed visit'}")
        if same:
            lines.append(f"That day: {_row(same)}")
        elif a.rel in ("on day", "day", "at time", "at", "when"):
            lines.append("That day: not measured at a signed visit")
        stood = [r for r in after if not e["until"] or r["on"] <= e["until"]] if e["lasts"] and not a.ended else []
        for label, part in (("While it was listed", stood), ("After it was off the list", after[len(stood):] if e["until"] and not during else None)) if e["lasts"] and not a.ended else (("After", after),):
            if part is not None:
                told = _told(part, a.m) if part else ["not measured at a signed visit"]
                lines += [f"{label}: {told[0]}", *(x[0].upper() + x[1:] for x in told[1:])]
        if other := _else(data, e, until):
            lines.append(("Also in that time: " if until else "Also since then: ") + "; ".join(other))
        if maybe:
            lines.append(_uncounted(maybe))
        blocks.append({"title": title, "lines": lines})
    return blocks


def _beyond(a: Asked, rows: list[dict], part: bool) -> dict:
    counted = [r for r in rows if over_time._number(r["raw"]["iop"])]
    test = {"above": lambda x: x > a.n, "below": lambda x: x < a.n, "from": lambda x: x >= a.n, "to": lambda x: x <= a.n}[a.side]
    hits, word = [r for r in counted if test(float(r["raw"]["iop"]))], {"from": f"{a.n} or more", "to": f"{a.n} or less"}.get(a.side, f"{a.side} {a.n}")
    many, odd = f"{len(counted)} pressure{'' if len(counted) == 1 else 's'} of signed visits" + (" of that time" if part else ""), [r for r in rows if r not in counted]
    odd = [_no_number(odd)] if odd else []
    if not counted:
        return {"title": f"Pressure {word}", "lines": odd or ["Not measured at a signed visit" + (" of that time" if part else "")]}
    lines = [f"{len(hits)} of {many}" + ("" if not hits else f": {_row(hits)}" if len(hits) <= 12 else f". The first {_row(hits[:1])}, the last {_row(hits[-1:])}")]
    if peak := _peak(counted, "iop", "high" if a.side in ("above", "from") else "low"):
        lines.append(f"{'Highest' if a.side in ('above', 'from') else 'Lowest'}: {peak[0]['v']}")
    return {"title": f"Pressure {word}", "lines": [*lines, *odd]}


def _apart(a: Asked, data: dict) -> dict | None:
    shots, maybe = _events(Asked("apart", kind="shot"), data)[0]
    if a.drug:                              # another drug in between is said, never counted over; a depot beside the eye counts for its own drug
        found = [g for g in _events(Asked("apart", kind="drug", drug=a.drug + " injections"), data) if not any(e["lasts"] for e in g[0])]
        if not found:
            return None
        mine, own = found[0]
        others = [x for x in [*maybe, *shots, *own] if not any(x["on"] == m["on"] and x["name"] == m["name"] for m in mine)]
        others = [x for x in others if not any(y is not x and y["on"] == x["on"] and y["name"].startswith(x["name"] + ", drug") for y in others)]
        shots, maybe = mine, sorted({(x["on"], x["name"]): x for x in others}.values(), key=lambda x: x["on"])
    if not shots:
        return {"title": f"No injection{' of ' + a.drug if a.drug else ''} into this eye with a day on file", "lines": [_uncounted(maybe)]} if maybe else None
    lines, shown = [], shots[-9:]
    for i, s in enumerate(shown):
        k = len(shots) - len(shown) + i
        days = (dt.date.fromisoformat(s["on"]) - dt.date.fromisoformat(shots[k - 1]["on"])).days if k else None
        between = [x for x in maybe if k and shots[k - 1]["on"] <= x["on"] <= s["on"]]
        gap = "" if days is None else f", {days} days after the one before" + (f" ({days // 7} weeks)" if days and days % 7 == 0 else "")
        gap += "; in between " + ", ".join(f"{x['name']} {_on(x['on'])}" for x in between) if between else ""
        lines.append(f"{_on(s['on'])}: {s['name']}{gap}")
    lines.reverse()
    if len(shots) > len(shown):
        lines.append(f"and {len(shots) - len(shown)} earlier, the first {_on(shots[0]['on'])}")
    if early := [x for x in maybe if x["on"] < shots[0]["on"]]:
        lines.append(_uncounted(early))
    late = [x for x in maybe if x["on"] > shots[-1]["on"]]
    if late:
        lines.insert(0, _uncounted(late))
    return {"title": f"{len(shots)} injection{'' if len(shots) == 1 else 's'}{f' of {a.drug}, this eye' if a.drug else ' into this eye'}", "lines": lines}


def work_out(text: str, eye: str | None, since: dt.date | None, until: dt.date | None, chart: dict, today: dt.date) -> dict | None:
    """{"eyes": [{"eye", "blocks": [{"title", "lines"}]}], "star": a number of a corrected note is among them}, or None: then only the entries are shown."""
    a = understand(text)
    if not a or a.form == "stretch" and not a.best and since is None and until is None or a.form in ("around", "apart") and (since or until):
        return None
    data, out = over_time.build(chart, today), []
    for side in ("OD", "OS"):
        if eye in ("OD", "OS") and eye != side:
            continue
        d = data[side]
        inside = [v for v in d["visits"] if (since is None or v["on"] >= str(since)) and (until is None or v["on"] <= str(until))]
        if a.form == "around":
            blocks = _around(a, d)
        elif a.form == "apart":
            blocks = [b] if (b := _apart(a, d)) else []
        elif a.form == "beyond":
            blocks = [_beyond(a, _values(inside, "iop"), bool(since or until))]
        else:
            rows, name = _values(inside, a.m), "Pressure" if a.m == "iop" else "Vision"
            of = "of that time" if since or until else "of the signed visits"
            lines = [f"{_WORDS[a.best]}: {p['v']}" for p in _peak(rows, a.m, a.best)] if a.best else []
            told = _told(rows, a.m) if rows else ["Not measured at a signed visit" + (" of that time" if since or until else "")]
            blocks = [{"title": f"{name} {of}", "lines": [*lines, *(x[0].upper() + x[1:] for x in told)]}]
        if blocks:
            out.append({"eye": side, "blocks": blocks})
    if not out:
        return None
    return {"eyes": out, "of": a.m, "star": any("*" in x for e in out for b in e["blocks"] for x in b["lines"])}
