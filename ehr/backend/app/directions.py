"""What was dictated about a medication and is missing from its line in the list.

scribe_review.medication_issues() asks when the list says something nobody dictated. It never asked about the other direction:
"prednisolone four times a day for one week, then twice a day for one week, then stop" filed as "four times a day" was silent, and the
patient would have gone on with the steroid. lost() names, for each drug, the dictated schedule, length, strength, taper or
"as needed" that its lines do not hold. It only adds questions. A line may use any usual shorthand ("BID x 1 wk").
"""
import logging
import re
from bisect import bisect_left

from . import logsafe
from . import scribe_review as sr

I = re.IGNORECASE
log = logging.getLogger("aetheris.directions")

# ---------- numbers: every spoken number becomes digits first, so the patterns below know digits only ----------
_ONES = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
                                    "eighteen nineteen".split())}
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_W1, _W10 = "|".join(sorted(_ONES, key=len, reverse=True)), "|".join(_TENS)
_SMALL = rf"(?:(?:{_W10})(?:[ -](?:{_W1}))?|(?:{_W1}))"
_AFTER_POINT = rf"(?:{_SMALL}|oh)(?: (?:{_SMALL}|oh)\b){{0,3}}"                  # "point zero one", "point oh five", "point one two five"
_SPOKEN = re.compile(rf"\b(?:zero )?point (?P<q>{_AFTER_POINT})\b|\b(?:(?P<h>(?:{_W1})|an?) hundred(?:(?: and)? (?P<r>{_SMALL}))?|(?P<w>{_SMALL}))\b(?: point (?P<p>{_AFTER_POINT})\b)?", I)


def _small(w: str) -> int:
    return sum(_TENS.get(x, _ONES.get(x, 0)) for x in re.split(r"[ -]", w.lower()))


def _decimals(w: str) -> str:
    return "".join("0" if x.lower() == "oh" else str(_small(x)) for x in re.findall(rf"{_SMALL}|oh", w, I))


def _digit(m) -> str:
    if m["q"]:
        return f"0.{_decimals(m['q'])}"
    n = (_ONES.get(m["h"].lower(), 1) * 100 + (_small(m["r"]) if m["r"] else 0)) if m["h"] else _small(m["w"])
    return f"{n}.{_decimals(m['p'])}" if m["p"] else str(n)


def _plain(text: str) -> str:
    t = re.sub(r"[  ]", " ", text)
    t = re.sub(r"\b(\w+) \((\w+)\)", lambda m: m[1] if m[1].isdecimal() != m[2].isdecimal() and _SPOKEN.sub(_digit, m[1]) == _SPOKEN.sub(_digit, m[2]) else m[0], t)
    t = _SPOKEN.sub(_digit, t)
    t = re.sub(r"\b(?:a )?half(?: a| of (?:a|one))? (?=percent|%|gram)", "0.5 ", t, flags=I)
    t = re.sub(r"\bx ?(\d+)/(7|52|12)\b", lambda m: f"x {m[1]} {dict([('7', 'days'), ('52', 'weeks'), ('12', 'months')])[m[2]]}", t, flags=I)       # "x 14/7"
    t = re.sub(r"\ba couple(?: of)?\b", "2", t, flags=I)
    return re.sub(r"\ban? (?=(?:day|week|month|year|gram)s?\b)", "1 ", t, flags=I)


# ---------- the words of a schedule ----------
_N = r"\d+(?:\.\d+)?"
_RANGE = rf"(?P<{{0}}>{_N})(?: ?(?:to|or|-|–) ?(?P<{{0}}2>{_N}))?"
_UNIT = r"(?:days?|d|nights?|weeks?|wks?|wk|w|months?|mos?|years?|yrs?)\b"
_DAY = r"(?:[ -]*(?:(?:1|per|each|every|/|in) ?day|/ ?d(?:ay)?|daily)\b)"
TOKEN = re.compile(
    r"(?P<morn_night>\b(?:(?:in the|every|each|q) ?)?(?:mornings?|a\.?m\b\.?|qa\.?m\b\.?)(?:,? and |/|, ?)(?:at |(?:every|each|in the|q) ?)?(?:nights?|evenings?|bedtime|p\.?m\b\.?))|"
    r"(?P<x4321>\b4[ -]*3[ -]*2[ -]*1\b)|"
    r"(?P<week>\b(?:once|1 time|1 ?x) ?(?:1|per|each|every|/) ?week\b|\bweekly\b(?! taper)|\bq ?w(?:ee)?k\b|(?<!drop )(?<!drops )(?<!gtt )\b(?:every|each) week\b)|"
    r"(?P<week2>\bevery other week\b|\b(?:every|q) ?2 ?w(?:ee)?ks?\b)|(?P<qod>\bevery other day\b|\bqod\b)|"
    rf"(?P<times>\b{_RANGE.format('t')} ?(?:times|x|×)(?:{_DAY}| (?:1|per|each|every) ?day\b| ?/ ?d(?:ay)?\b)|\b(?P<t_>\d+) ?/ ?day\b|\b(?P<t__>[2-8]) times\b(?! (?:1|per|each|every) (?:week|month|year)))|"
    r"(?P<qid>\bq\.? ?i\.? ?d\b\.?)|(?P<tid>\bthrice\b|\bt\.? ?i\.? ?d\b\.?)|(?P<bid>\bb\.? ?i\.? ?d\b\.?|\btwice\b(?! (?:1|per|each|every) (?:week|month|year))" + _DAY + r"?)|"
    rf"(?P<hours>\b(?:every|q\.?) ?{_RANGE.format('h')} ?(?:hours?|hrs?|h)\b|\b(?P<hour1>hourly|every hour|qh)\b|\b(?P<hour2>every other hour)\b)|"
    rf"(?P<mins>\b(?:every|q) ?(?P<mi>{_N}) ?min(?:ute)?s?\b)|"
    r"(?P<hs>\b(?:at|before) (?:bedtime|bed|night)\b|\bq?\.?h\.?s\b\.?|\bnightly\b|\b(?:every|each|q) ?(?:night|evening|pm\b|p\.m\b)|\bin the evening\b|\bevenings\b|\bq\.? ?p\.?m\b\.?|\bin pm\b)|"
    r"(?P<prn>\b(?:as|if|when) needed\b|\bp\.?r\.?n\b\.?)|"
    r"(?P<once>\bonce(?! (?:the|you|it|she|he|they|we|your|that|this|(?:1|per|each|every) (?:week|month|year))\b)" + _DAY + r"?|\bdaily\b|\bq\.? ?d\b\.?|\bq ?day\b|\b(?:every|each) (?:day|morning|am\b|a\.m\b)|\bmornings\b|"
    r"\bin the morning\b|\bq\.? ?a\.?m\b\.?|\bin am\b)|"
    rf"(?P<len>(?:\bfor (?:at least |about |up to |the (?:next|first) |another )?|\bover (?:the next )?|\bx ?|× ?|\btimes (?=\d+ [dnwmy])){_RANGE.format('n')}(?: more)?[ -]*(?P<u>{_UNIT}))|"
    rf"(?P<of>\b(?P<n_>{_N})[ -]?(?P<u_>{_UNIT})[ -]?(?:course|of)\b)|(?P<next>\bfor the next (?P<u__>week|month)\b)|"
    rf"(?P<str>(?<![\w.])(?P<s>{_N}|\.\d+)[ -]*(?P<su>percent|%|mg ?/ ?ml|milligrams?|mg|micrograms?|mcg|grams?|gm?\b|units?))", I)
BARE_LEN = re.compile(rf"\b{_RANGE.format('n')}[ -]*(?P<u>(?:days?|nights?|weeks?|wks?|wk|months?|mos?|years?|yrs?)\b)|\bx ?(?P<x>\d+)\b(?! ?(?:/|x|times|daily|{_UNIT}))", I)      # filed only: "QID, 1 week", "x7"
TAPER = re.compile(r"(?<!\bno )(?<!without )(?<!not )\btaper(?:ing|s)?\b(?! (?:is |was |has been )?(?:complete|completed|finished|done|over|yet))|"
                   r"\b(?:decreas\w*|reduc\w*|(?:go(?:ing)?|cut\w*) down)(?: by)? (?:one|1|a) (?:drop|gtt)\b|\bwean\w*", I)
_PER = {"d": 1, "n": 1, "w": 7, "m": 30, "y": 365}

# Said just before a schedule: it is not the one wanted now, unless a word of change follows ("from twice a day TO every two hours").
_NOT_NOW = re.compile(r"\b(?:from|instead of|rather than|not|was|were|been|had|has|used to|using|uses|taking|takes|currently|previously|already|on it|last|past|missed|misses|forget|"
                      r"ago|since|did|don't|never|sample|or|stable)\b[^,;.]{0,40}$", I)
_NOW_AGAIN = re.compile(r"\b(?:to|start|begin|prescribe|continue|increase|decrease|reduce|cut|go|change|switch|use|take|make|then)\b(?! \d+ ?(?:x|times)\b)", I)
_FIXED = re.compile(sr.CORRECTION.pattern + r"|\b(?:second thought|change that|make it)\b", I)
_INSTRUCTS = re.compile(r"\b(?:start|begin|prescri\w*|continue|resume|restart|increase|decrease|reduce|taper|change|switch|cut|add|use|take|put|give|refill|keep|send|rx|go|stay|finish)\b", I)
_NOT_INSTRUCTED = re.compile(r"\b(?:was|were|had|has been|have been|used to|did|she is|he is|patient is|she's|he's|reports?|states?|says?|told|consider|might|may|could|would|"
                             r"stop(?:ped)?|discontinue\w*|hold|declin\w*|refus\w*|allerg\w*|avoid|don't|do not|never)\b", I)
_CONDITION = re.compile(r"\b(?:if|unless|in case)\b(?! needed)", I)
# From here on the sentence is about something else ("... and use cold compresses twice a day", "... and check pressure every day")
_ELSE = re.compile(r"\b(?:compress\w*|scrubs?|shields?|wear|re-?check\w*|check\w*|return|follow[- ]?up|see (?:me|you|us)|repeat|massage|hygiene|glasses|refills?|call|amsler)\b", I)
_THEN = re.compile(r"\b(?:then|after that|next|follow(?:ed)? by|afterwards?)\b", I)
# A sentence without a drug that only goes on with the schedule: every word before its first schedule word is one of these.
_ON = set("""and then after that sorry actually correction no wait make it use them this take that's so please drop drops of the a she he you they will you'll she'll he'll
    should followed by next week weeks month day decrease increase reduce cut down back go going to instill put in left right both each eye eyes on second thought do okay
    ok mean this is way start starting with at first begin let's change i we want i'd her him his first once twice again also keep taper it's for od os ou""".split())


def _days(n: str, unit: str) -> float:
    return float(n) * _PER[unit[0].lower()]


def _options(cls: str, a, b, of=lambda x: x) -> tuple:
    return cls, frozenset(of(x) for x in (a, b) if x is not None)


def _per_day(n: str) -> str:
    return f"{float(n):g}"


def _hours(n: str) -> str:
    return {24.0: "1", 12.0: "2", 8.0: "3", 6.0: "4"}.get(float(n), f"{float(n):g}h")


def _strength(n: str, u: str) -> str:
    v, u = float(n), u.lower().replace(" ", "")
    v, u = (v, "%") if u in ("percent", "%") else (v, "mg/ml") if "/" in u else (v * 1000, "mg") if u.startswith("g") else \
        (v / 1000, "mg") if u.startswith(("mc", "micro")) else (v, "mg") if u.startswith("m") else (v, "units")
    return f"{v:g} {u}"


def _token(m) -> list[tuple]:
    """[(class, accepted values)] of one match, the same for every way to write it: "BID" = "twice a day" = "every 12 hours"."""
    g = m.groupdict()
    if g["x4321"]:
        return [("freq", frozenset([n])) for n in "4321"]
    if g["times"]:
        return [_options("freq", g["t"] or g["t_"] or g["t__"], g["t2"], _per_day)]
    if g["hours"]:
        return [("freq", frozenset(["1h" if g["hour1"] else "2h"]))] if g["hour1"] or g["hour2"] else [_options("freq", g["h"], g["h2"], _hours)]
    if g["mins"]:
        return [("freq", frozenset([f"{float(g['mi']):g}m"]))]
    if g["len"]:
        return [_options("len", g["n"], g["n2"], lambda n: _days(n, g["u"]))]
    if g["of"] or g["next"]:
        return [("len", frozenset([_days(g["n_"] or "1", g["u_"] or g["u__"])]))]
    if g["str"]:
        return [("str", frozenset([_strength(g["s"], g["su"])]))]
    if g["prn"]:
        return [("prn", frozenset(["prn"]))]
    for k, v in (("morn_night", "2"), ("week", "1w"), ("week2", "2w"), ("qod", "qod"), ("qid", "4"), ("tid", "3"), ("bid", "2"), ("hs", "hs"), ("once", "1")):
        if g[k]:
            return [("freq", frozenset([v]))]
    return []


# "four times daily, seven days", "QID one week": a length right behind the schedule needs no "for" ("3 month follow up" is a visit)
_THEN_LEN = re.compile(rf"[\s,.]*(?:(?:in|to|the|right|left|both|each|eyes?|o[dsu])\b[\s,.]*)*(?P<n>{_N})(?: ?(?:to|-) ?(?P<n2>{_N}))?[ -]*(?P<u>{_UNIT})"
                       r"(?![ -]*(?:supply|ago|refills?|follow|later|from|check|visit|before|after|return|recall|post|old|course|of|with \d+ refill))", I)
# "timolol twice a day, change to once a day", "QID, decrease to BID": the first is what was used until now, unless a length or "then" says it is a step
_NOW_TO = re.compile(r"\b(?:decreas|reduc|cut|chang|increas|switch|bring|bump|go|drop)\w*(?: (?:it|this|that|them))?(?: (?:down|up|back))? to\b", I)
_LATER = re.compile(r"[^.;]{0,25}\b(?:after that|after|afterwards|(?:in|next) (?:\d+ )?weeks?)\b", I)


def _said(text: str) -> list[tuple]:
    """What the physician wants, in order: without what was before, is refused, was corrected or only says the last thing again."""
    out: list[tuple] = []
    prev, last = None, None
    for m in TOKEN.finditer(text):
        before = text[max(0, m.start() - 60):m.start()]
        gap = text[prev:m.start()] if prev is not None else ""
        old = None if _FIXED.search(gap) else _NOT_NOW.search(before)          # "three times a day, or rather twice a day"
        if old and not _NOW_AGAIN.search(before[old.start():]) or re.match(r"\s*(?:ago|before (?:surgery|the)|last)\b", text[m.end():m.end() + 20], I):
            continue
        for tok in _token(m):
            if tok[0] == "freq" and last == "freq" and _NOW_TO.search(gap) and not _THEN.search(gap) and not _LATER.match(text[m.end():m.end() + 40]):
                k = next((i for i in range(len(out) - 1, -1, -1) if out[i][0] == "freq"), None)
                if k is not None:
                    del out[k]
            elif gap and _FIXED.search(gap):                                     # "twice a day, sorry, once a day"
                k = next((i for i in range(len(out) - 1, -1, -1) if out[i][0] == tok[0]), None)
                if k is not None:
                    del out[k]
            elif tok[0] == "freq" and last == "freq" and not _THEN.search(gap) and (
                    tok[1] == {"1"} or tok[1] == {"hs"} and "once" in before[-12:].lower()):
                continue                                                       # "twice a day every day", "twice a day, once in the morning and once at night"
            out.append(tok)
            last = tok[0]
        prev = m.end()
        if last == "freq" and (x := _THEN_LEN.match(text, m.end())):
            out.append(_options("len", x["n"], x["n2"], lambda n, u=x["u"]: _days(n, u)))
            last = "len"
    return out


def _filed(text: str) -> list[tuple]:
    toks = [(m.start(), t) for m in TOKEN.finditer(text) for t in _token(m)]
    taken = [m.span() for m in TOKEN.finditer(text)]
    for m in BARE_LEN.finditer(text):
        if not any(a < m.end() and m.start() < b for a, b in taken):
            toks.append((m.start(), ("len", frozenset([float(m["x"])])) if m["x"] else _options("len", m["n"], m["n2"], lambda n, u=m["u"]: _days(n, u))))
    return [t for _, t in sorted(toks, key=lambda x: x[0])]


def _holds(said: tuple, filed: tuple) -> bool:
    if said[0] != filed[0]:
        return False
    if said[0] == "len":                                                       # 4 weeks is a month, 12 weeks are 3 months
        return any(abs(a - b) <= 0.08 * max(a, b) for a in said[1] for b in filed[1])
    return bool(said[1] & filed[1]) or said == ("freq", frozenset(["1"])) and "hs" in filed[1]      # "once a day at bedtime" is "at bedtime"


# ---------- which words are about which drug ----------
_NO_NAME = set("drop drops ointment tablet tablets capsule capsules acetate sodium percent gram grams milligram milligrams units right left both eyes gel suspension solution with fortified generic ophthalmic topical oral lubricating lubricant preservative free hydrochloride maleate tartrate sulfate steroid antibiotic otc rx at eye".split())


def _drug(name: str):
    from .ambient.lexicon import MED_RE           # here, not at the top: lexicon imports scribe_review
    known = [rx for _, rx in MED_RE if rx.search(name)]
    w = [x for x in sr.words(name) if len(x) > 3 and x not in _NO_NAME and not x[0].isdigit()] or [x for x in sr.words(name)[:1] if len(x) > 2 and x not in _NO_NAME]
    return re.compile("|".join([rf"\b{re.escape(x)}\w*" for x in w] + [rx.pattern for rx in known]), I) if w or known else None


def same_drug(a: str, b: str) -> bool:
    """One drug under two names ("Xalatan", "latanoprost 0.005%"). A combination is another drug than its parts."""
    from .ambient.lexicon import MED_RE
    known = [{n for n, rx in MED_RE if rx.search(x)} for x in (a, b)]
    if all(known):
        return known[0] == known[1]
    x, y = _drug(a), _drug(b)
    return a == b or bool(x and x.search(b) or y and y.search(a))


def _said_about(rx, others: list, text: str, spans: list) -> tuple[str, bool]:
    """(the physician's words about this drug, are they shared with a second drug). From its name to the next drug, to another subject or
    to the end of the sentence, with the sentences that only go on with the schedule ("Four times a day for a week. Then twice a day.").
    A later instruction replaces an earlier one, unless it says "then". Empty if nothing was instructed."""
    best, best_shared = "", False
    starts = [a for a, _ in others]
    for k, (s, e) in enumerate(spans):
        if "?" in text[s:e]:
            continue
        for m in rx.finditer(text, s, e):
            i = bisect_left(starts, m.end())
            prior = others[i - 1][1] if i and others[i - 1][1] > s else s
            lead = text[max(prior, m.start() - 300):m.start()]
            lead = re.split(r"[,.;:]\s*(?:the )?(?:plan|assessment|impression)\s*[,:]", lead, flags=I)[-1]      # speech without full stops: the history before it is not about the drug
            if other := next(reversed(list(_ELSE.finditer(lead))), None):      # "lid scrubs twice daily, erythromycin at bedtime": the scrubs' own schedule
                cut = re.search(r"[,;]|\band\b", lead[other.end():], I)
                lead = lead[other.end() + cut.end():] if cut else ""
            if _CONDITION.search(lead) or re.search(r"\b(?:stop|hold|discontinue|avoid)\b[^,;]*$", lead, I) or _NOT_INSTRUCTED.search(lead) and not _INSTRUCTS.search(lead):
                continue
            end, at, shared = min(e, m.end() + 700), m.end(), False
            while i < len(others) and others[i][0] < end:
                if not re.fullmatch(r"[^a-z]*(?:and|plus|&) (?:the |fortified )?", text[at:others[i][0]], I):       # "ofloxacin and prednisolone four times a day"
                    end = others[i][0]
                    break
                at, shared, i = others[i][1], True, i + 1
            for stop, till in ((_ELSE.search(text, at, end), "end"), (_CONDITION.search(text, at, end), "start")):      # the word itself stays: "3 month follow up"
                end = min(end, getattr(stop, till)()) if stop else end
            alone = end > at and prior == s and not (i < len(others) and others[i][0] < e)
            seg = text[m.start():end]
            plain = _plain(lead)
            if prior == s and (TOKEN.search(plain) or TAPER.search(plain)):     # "one week of Polytrim", "taper prednisolone by a drop a week"
                seg = lead + seg if alone or not TOKEN.search(_plain(seg)) else seg
            elif near := re.search(r"\S+ ?(?:%|percent|mg|milligrams?|grams?|units?)(?: of)?\s*$", lead, I):
                seg = near[0] + seg
            for s2, e2 in spans[k + 1:] if alone else []:
                nxt = text[s2:e2]
                p = _plain(nxt[:300])
                t = min((x.start() for x in (TOKEN.search(p), TAPER.search(p)) if x), default=None)
                j = bisect_left(starts, s2)
                if t is None or "?" in nxt or re.search(r"\b(?:he|she|they) (?:is|are)\b", p[:t], I) or not all(w in _ON or w.isdigit() for w in re.findall(r"[a-z0-9']+", p[:t].lower())) \
                        or j < len(others) and others[j][0] < e2 or rx.search(nxt):
                    break
                stop = _ELSE.search(nxt)
                seg += " " + nxt[:stop.end() if stop else 700]
            new = _said(_plain(seg))
            if not new and not TAPER.search(seg):
                continue
            old = _said(_plain(best)) if best else []
            if best and all(any(_holds(t, o) for o in old) for t in new) and not TAPER.search(seg):
                continue                                                       # said again, with less
            if best and (_THEN.search(lead) or not any(t[0] == "freq" for t in new)):
                best = f"{best} {'then ' if _THEN.search(lead) else ''}{seg}"
            else:
                best = seg
            best_shared = shared
    return best, best_shared


def _missing(said: list[tuple], filed_text: str, seg: str, shared: bool, lines: int) -> list[str]:
    have = _filed(filed_text)
    of = {c: [t for t in have if t[0] == c] for c in ("freq", "len", "str", "prn")}
    want = {c: [t for t in said if t[0] == c] for c in ("freq", "len", "str", "prn")}
    what = []
    if any(not any(_holds(t, h) for h in of["freq"]) for t in want["freq"]):
        what.append("how often")
    if want["prn"] and not of["prn"]:
        what.append("\"as needed\"")
    left, each = list(of["len"]), lines > 1 or re.search(r"\beach\b|\bweekly\b", filed_text, I)
    for t in want["len"]:
        hit = next((h for h in left if _holds(t, h)), None)
        if hit is None and not ("weekly" in filed_text.lower() and 7.0 in t[1]):
            what.append("for how long")
            break
        if hit is not None and not each:                                       # one week twice over needs two weeks on the line
            left.remove(hit)
    steps = [t for t in of["freq"]]
    if t := TAPER.search(seg):                    # "taper to twice a day" says it all; "daily for five days, then taper" does not
        if not TAPER.search(filed_text) and len(steps) < 2 and not any(x[0] == "freq" for x in _said(_plain(seg[t.start():]))):
            what.append("the taper")
    if not what and lines == 1 and _THEN.search(seg):
        a = [next(i for i, h in enumerate(steps) if _holds(t, h)) for t in want["freq"]]
        if a != sorted(a):
            what.append("the order of the steps")
    pieces = re.search(r"\b(?:tab(?:let)?s?|caps?(?:ules?)?|pills?)\b", f"{seg} {filed_text}", I)      # "1 gram" may be "two 500 mg tablets"
    if want["str"] and not shared and (not of["str"] or not pieces and lines == 1 and any(not any(_holds(t, h) for h in of["str"]) for t in want["str"])):
        what.append("the strength")
    return what


def _lost(meds, transcript: str) -> list[dict]:
    if not meds:
        return []
    from . import coverage                        # here, not at the top: coverage imports scribe_review, which calls this
    from .ambient.lexicon import MED_RE
    from .own_words import MAYBE, MORE_RE
    text = coverage.physician_words(transcript)
    low = text.lower()
    spans, drugs = sr.sentences(text), [_drug(m.name) for m in meds]
    named = [(rx, [m.span() for m in rx.finditer(text)]) for rx in {rx.pattern: rx for rx in [rx for _, rx in [*MED_RE, *MORE_RE]] + [d for d in drugs if d]}.values()
             if rx.pattern not in MAYBE or MAYBE[rx.pattern].search(low)]
    out, done = [], set()
    for i, m in enumerate(meds):
        rx = drugs[i]
        if rx is None or i in done:
            continue
        group = [j for j, x in enumerate(meds) if j not in done and (j == i or same_drug(m.name, x.name))]
        done |= set(group)
        lines = [meds[j] for j in group if not re.search(r"\b(?:stop|discontinue|hold)\b", meds[j].sig[:14], I)]
        if not lines:
            continue
        mine = {sp for r, sps in named if any(r.search(x.name) for x in lines) for sp in sps}
        others = sorted({sp for r, sps in named for sp in sps} - mine)
        seg, shared = _said_about(rx, others, text, spans)
        if not seg:
            continue
        what = _missing(_said(_plain(seg)), _plain(" ; ".join(f"{x.name} {x.sig}" for x in lines)), seg, shared, len(lines))
        if what:
            quote = " ".join(seg.split())
            out.append({"at": group[0], "quote": quote, "lines": [[x.name, x.eye, x.sig] for x in lines],
                        "message": f"the list does not say {' or '.join(what)} as dictated: \"{quote}\""})
    return out


def only_other_words(filed: str, said: str) -> bool:
    """Is everything this line says about schedule and strength in the dictation, only written another way ("BID" for "every twelve hours",
    "1000 mg" for "one gram")? False when the line holds nothing that can be compared."""
    have, spoken = _filed(_plain(filed)), _plain(said)
    raw = [t for m in TOKEN.finditer(spoken) for t in _token(m)] + [t for t in _said(spoken) if t[0] == "len"]
    return bool(have) and all(any(_holds(h, t) if h[0] == "len" else h[0] == t[0] and h[1] <= t[1] for t in raw) for h in have)


def lost(meds, transcript: str) -> dict[int, dict]:
    """{position in the list: {message, quote, lines}}. All lines of one drug are read together ("right eye four times a day" and "left
    eye twice a day" are two lines of one instruction); the question stands at the first. A fault in here must not stop a visit from
    being signed, and must not pass for "nothing lost" either: it becomes a question."""
    try:
        return {x["at"]: x for x in _lost(meds, transcript)}
    except Exception as exc:
        log.error("comparing directions failed: %s", logsafe.error(exc))
        return {0: {"message": "the directions of the medications could not be compared with the dictation; please read them once more",
                    "quote": "", "lines": [[m.name, m.eye, m.sig] for m in meds]}} if meds else {}
