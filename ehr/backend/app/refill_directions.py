"""A refill repeats a line of the medication list word for word. "Refill all drops. Timolol only once daily from now on.": the pharmacy would hear the old directions, and the new ones would stand nowhere.

`other()` reads what is said about each refilled line and compares how often, when, which eye and which strength with the line itself. It only ADDS a question, asked until the note says the new
directions or the physician says that the refill is right.
- What belongs to a drug is what stands behind its name, up to the next name: "latanoprost at bedtime and timolol twice a day". Names side by side share it: "latanoprost and timolol, both once a day".
- The same thing in other words is no change: "every 12 hours" = "twice a day", "once a day" = "at bedtime" = "at night".
- What was once ("until last year", "missed", "previously") is no direction: the directions of that part of the sentence are taken out, the rest is read ("The pressure was high, so timolol three times a day.")."""
import re

from . import cds, drug_labels, med_list, scribe_review as sr

I = re.IGNORECASE
_NUM = {**{w: float(n) for w, n in sr.WORDNUM.items() if n.isdigit()}, "a": 1.0, "an": 1.0, "another": 1.0, "twice": 2.0, "once": 1.0}
_W = rf"(?:\d+|{'|'.join(sorted((w for w in _NUM if len(w) > 2 and w not in ('twice', 'once', 'another')), key=len, reverse=True))})"
_AM_WORDS, _NOON_WORDS, _PM_WORDS = r"mornings?|breakfast|qam|q\.a\.m|(?<!\bi )(?:am\b|a\.m)", r"noon|afternoons?|midday|lunch(?:time)?|middle", r"evenings?|nights?|nightly|bedtime|dinner|supper|qhs|q\.h\.s|qpm|q\.p\.m|pm|p\.m"
_AM, _NOON, _PM = (re.compile(rf"\b(?:{x})\b", I) for x in (_AM_WORDS, _NOON_WORDS, _PM_WORDS))
_WHEN = rf"(?:{_AM_WORDS}|{_NOON_WORDS}|{_PM_WORDS})"
# how often, as doses a day
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)days?"
_OFTEN = [(re.compile(x, I), n) for x, n in (
    (r"\bevery (?:other|2nd|second) (?:day|night|evening|morning)\b|\balternate (?:days|nights)\b|\bqod\b", 0.5),
    (rf"\b(?:once|1 time|one time) (?:a |per |every )?week(?:ly)?\b|\bweekly\b|\b(?:on|every) {_WEEKDAY}", 1 / 7), (r"\b(?:twice|two times|2 times) (?:a |per )?week(?:ly)?\b", 2 / 7),
    (r"\bqid\b|\bq\.i\.d\b", 4), (r"\btid\b|\bt\.i\.d\b", 3), (r"\bbid\b|\bb\.i\.d\b|\btwice\b(?! (?:a |per )?(?:week|month|year))", 2), (r"\bhourly\b|\bevery hour\b", 24))]
_COUNTED = re.compile(rf"\b(?P<n>{_W}) ?(?:x|times)(?: a| per| each| every|/)? ?(?:day|daily)\b|\b(?P<x>\d) ?x\b|\bthree times\b(?! (?:a |per )?(?:week|month|year|last))", I)
_HOURS = re.compile(rf"\b(?:every|q) ?(?P<n>{_W}) ?(?:hours?|hrs?|h)\b", I)
_ONCE = re.compile(r"\bonce(?: a| per| each| every)? ?(?:day|daily)\b|\bdaily\b|\bqd\b|\bq\. ?d\b|\bevery ?day\b|\beach day\b|\bonce\b(?! (?:a |per |every )?(?:week|month|year|she|he|they|the|it|we|her|his|you|this)\b)", I)
_FROM = re.compile(rf"\bfrom (?:{_W} times|twice|once)(?: (?:a|per) day| daily)? to\b", I)
_PRN = re.compile(r"\bas needed\b|\bprn\b", I)
# a pause, an end, a dose less
_LEFT_OUT = re.compile(rf"\b(?:hold|holding|skip|(?<!\ba )(?<!\d )(?<!one )(?<!two )(?<!three )drop|omit|stop|no|no more|without|leave out|cut(?: out)?|eliminate|discontinue|lose) (?:the |her |his )*(?:{_WHEN}|second|2nd)(?: (?:dose|drop|one|timing))?\b", I)
_PAUSE = re.compile(r"(?<!not )(?<!n't )(?<!never )(?<!not to )\b(?:hold|pause|suspend|stay off|stop|take a break from|half|double)(?: (?:the|her|his|using|of|dose))*\s*$|\bat half strength\b", I)
_COURSE = re.compile(rf"\b(?:for|over|x) (?:the next |another |only )*(?:{_W}|a|an|another) (?:more )?(?:days?|weeks?|months?)\b|\bthen (?:stop|off|taper|down|once|twice|{_W})\b|\btaper\w*|\buntil\b(?! (?:the |her |his )?(?:next|return|follow))|\bvisit only\b", I)
_SUPPLY = re.compile(rf"\b(?:for |x )?(?:the next |another )*(?:(?:{_W}|an?|another) ?(?:more )?(?:months?|years?)|(?:30|60|90|180|thirty|sixty|ninety)[ -]days?)(?: supply)?\b", I)          # "Refill timolol for 3 months": how much, not how long
_DOSE = re.compile(rf"(?<!all )(?<!her )(?<!his )(?<!these )(?<!the )\b(?P<n>{_W}|a) drops?\b", I)
_PERCENT = re.compile(r"(?<![\d.])(\d*\.\d+|\d+(?=\s?(?:%|percent)))(?:\s?(?:%|percent))?(?!\s?(?:ml|cc|mm|mg)\b)", I)
_POINT = re.compile(r"\b(?:zero )?point((?: (?:zero|oh|one|two|three|four|five|six|seven|eight|nine))+)\b", I)
_BOTTLE = re.compile(r"\b\d+(?:\.\d+)?\s?(?:ml|cc|milliliters?)\b", I)
_RATIO = re.compile(r"\b(?:cups?|cupping|discs?|c/?d|ratio|nerves?)\b", I)
_OTHER_EYE = re.compile(r"\b(?:other|fellow|second|opposite) eye\b", I)
_READING = re.compile(r"\b(?:(?:right|left)(?: eye)?|o[ds]) (?:was |is |at |of )?\d{1,2}\b(?! (?:drops?|times|x))|\b\d{1,2} (?:in |on )?(?:the )?(?:right|left|o[ds])\b(?: eye)?", I)      # "timolol, left eye 15": a pressure
_ELSE = re.compile(r"\b(?:pressures?|iop|vision|surgery|cataract|injections?|laser|slt|oct|photos?|gonio\w*|fields?|cornea|lids?|lens|nerve|disc|wait|minutes?|apart|refills?|supply|bottles?|return\w*|see|dilate\w*|shield|compress\w*)\b", I)
# what was, and what may be some day
_WAS = re.compile(r"\b(?:was|were|used|had|took|tried|previous\w*|formerly|earlier|before (?:the|her|his|last|that|we|surgery)|last (?:year|time|visit|month|week|summer|winter|spring|fall|night)|until last|ago|miss\w*|forg[eo]t\w*|historically|initially|"
                  r"has been|have been|in the past)\b", I)
_MAYBE = re.compile(r"\b(?:could|might|consider)\b|^\W*(?:plan:? )?if\b", I)
_NOW = re.compile(r"\b(?:now|from (?:now|here) on|going forward|from today|starting|start|cut|reduc\w*|decreas\w*|increas\w*|chang\w*|switch\w*|lower\w*|go (?:up|down|to|from)|back to|only use|should|instead|move|hold|pause|stop|stay off|add|make|let's|take|use|bring)\b", I)
_TELLS = re.compile(r"\b(?:uses|using|taking|takes|is on|says|reports|states|admits|instills?)\b", I)
_AND = re.compile(r"[\s,&+/]*(?:(?:and|plus|as well as|both|the|her|his|also)\b[\s,&+/]*)*", I)
_CLAUSE = re.compile(r"([,;:]|\b(?:so|because|since|but)\b)", I)
# a sentence without a drug: which words may stand for the refilled drops, and what else may be said in it
_ALL = re.compile(r"\b(?:(?:eye ?)?drops?|gtts?|meds?|medications?|both(?! eyes?\b)|all(?! day)|everything|them|it)\b", I)
_USE = re.compile(r"\b(?:use|take|give|instill|put|cut|reduce|increase|change)\b.{0,15}\b(?:them|both(?! eyes?\b)|all|drops|meds|everything)\b", I)
_ONLY_THAT = frozenset("now only just but and from on use it them both all each every the a an in to at per day daily once twice times time once-daily please so then that make that's one two three four five six drop drops gtts eye eyes left right od os ou morning evening "
                       "night nightly bedtime noon qam qhs qpm bid tid qid qd instead going forward cut down back is are be should she he they her his too also as well everything meds medications medication beta alpha blocker blockers agonist agonists prostaglandin steroid correction sorry no wait actually patient pt "
                       "steroids refill refills renew rest others".split())


_KINDS = [(re.compile(rf"\b(?:{rx})\b", I), frozenset(x.strip() for k in ks for x in drug_labels.KINDS[k].split(","))) for rx, ks in (
    (r"beta[- ]?blockers?", ["beta blocker drop"]), (r"prostaglandins?|pgas?", ["prostaglandin drop"]), (r"alpha[- ]?(?:2[- ]?)?agonists?", ["brimonidine-type drop"]))]
_KINDS += [(re.compile(r"\b(?:cortico)?steroids?\b", I), frozenset(i for i, d in cds.DRUGS.items() if d.risks & {"steroid drops"})),
           (re.compile(r"\b(?:antibiotics?|antivirals?|allerg(?:y|ies)|tears|new drops?)\b", I), frozenset())]          # other drops: what is said of them is about no refilled line


def _n(w: str) -> float:
    return float(w) if w.isdigit() else _NUM.get(w.lower(), 1.0)


def _schedule(words: str) -> tuple[set, set]:
    """(every "how often" that is said, as doses a day; at which times of the day)"""
    times = {k for k, rx in (("am", _AM), ("noon", _NOON), ("pm", _PM)) if rx.search(words)}
    if len(times) > 1:                                                     # "once in the morning and once at night"
        words = re.sub(rf"\bonce (?:in the |at |with )?(?={_WHEN})", " ", words, flags=I)
    often = {n for rx, n in _OFTEN if rx.search(words)} | {round(24 / _n(m["n"]), 2) for m in _HOURS.finditer(words)}
    often |= {_n(m["n"] or m["x"] or "three") for m in _COUNTED.finditer(words)}
    if not often and (times or _ONCE.search(words)):
        often = {1.0 if _ONCE.search(words) or not times else float(len(times))}
    elif _ONCE.search(re.sub(r"\b(?:times|x|twice) ?(?:a |per |each |every )?(?:day|daily)\b|\bevery ?day\b|\bdaily\b", " ", words, flags=I)):         # "twice a day, sorry, once a day"
        often |= {1.0}
    return often, times


def _differs(words: str, line: dict, eyes_too: bool = True) -> bool:
    """Do these words, said of this line, say another schedule, eye or strength than the line itself?"""
    own = line["sig"] or ""
    (had, at) = _schedule(own)
    words = re.sub(rf"\bnot (?:in the |at )?({_WHEN})\b", lambda m: " " if not _schedule(m[1])[1] <= at else m[0], words, flags=I)      # "at bedtime, not in the morning"
    if re.search(r"\bhalf (?:the )?(?:strength|dose)\b|\bdouble (?:the )?(?:strength|dose)\b|\b(?:eye|od|os) stops?\b|\bstop (?:the |in the )?(?:left|right|od|os)\b", words, I):
        return True
    if _LEFT_OUT.search(words) or _FROM.search(words) or re.search(rf"\bnot (?:in the |at )?{_WHEN}\b", words, I):
        return True
    words = re.sub(r"\bboth\b(?! eyes?\b)", " ", _BOTTLE.sub(" ", _READING.sub(" ", words)), flags=I)       # "latanoprost and timolol, both only in the left eye"
    often, times = _schedule(words)
    if often - had or often == {1.0} and times and at and not times & at:
        return True
    if any(rx.search(words) and not rx.search(own) for rx in (_PRN, _COURSE)):
        return True
    if any(_n(m["n"]) != _n((_DOSE.search(own) or {"n": "a"})["n"]) for m in _DOSE.finditer(words)):
        return True
    if eyes_too:
        near = _ELSE.split(words)[0]                                       # "Timolol both eyes to get the pressure down"; but not "timolol, OCT right eye"
        eyes = sr.sides(_OTHER_EYE.sub(" ", near))
        if eyes and eyes != ({"OD", "OS"} if line["eye"] == "OU" else {line["eye"]}) or _OTHER_EYE.search(near) and line["eye"] in ("OD", "OS"):
            return True
    has = {float(x) for x in re.findall(r"\d*\.\d+|\d+(?=\s?%)", line["name"])}
    said = {float(m[1]) for m in _PERCENT.finditer(words)} | {n for w, n in (("quarter", 0.25), ("half", 0.5)) if re.search(rf"\b{w}(?: of a)? percent\b", words, I)}
    return bool(has and said - has)


def _groups(s: str, active) -> list[tuple[int, int, list[dict]]]:
    """(from, to, the lines of the list) of every drug that is named; names side by side are one group; a drug that is not on the list is a group without a line."""
    from . import own_words
    spots = {(m.start(), m.end()) for r in active for m in med_list._spoken(r["name"])[0].finditer(s)}
    spots |= {(a, b) for a, b, _ in own_words.drugs_said(s) if not any(a < y and x < b for x, y in spots)}
    kinds = {}                                                             # "the beta blocker", "steroid drops"
    for rx, members in _KINDS:
        for m in rx.finditer(s):
            kinds[m.span()] = [r for r in active if cds.read(r["name"]).ingredients & members]
    out = []
    for a, b in sorted(spots | set(kinds)):
        lines = kinds[a, b] if (a, b) in kinds else [r for r in active if med_list._spoken(r["name"])[0].search(s[a:b])]
        if out and a < out[-1][1]:
            continue
        if out and _AND.fullmatch(s[out[-1][1]:a]):
            out[-1] = (out[-1][0], b, out[-1][2] + [r for r in lines if r not in out[-1][2]])
        else:
            out.append((a, b, lines))
    return out


_DIRECTIONS = re.compile("|".join([*(rx.pattern for rx, _ in _OFTEN), re.sub(r"\?P<\w+>", "", _COUNTED.pattern), re.sub(r"\?P<\w+>", "", _HOURS.pattern), _ONCE.pattern, rf"\b(?:{_WHEN})\b", _PERCENT.pattern, sr.SIDE.pattern, r"\buntil\b"]), I)


def _today(s: str) -> str:
    """The sentence without the directions of its parts that only tell what was; numbers in words as digits."""
    s = _POINT.sub(lambda m: "0." + "".join(str(int(_NUM.get(w, 0))) for w in m[1].lower().split()), s)
    if _RATIO.search(s):
        s = _PERCENT.sub(" ", s)
    parts = _CLAUSE.split(s)
    told = [bool(_WAS.search(p)) and not _NOW.search(p) for p in parts]
    return "".join(_DIRECTIONS.sub(" ", p) if t else p for p, t in zip(parts, told))


_SCHED_BEFORE = re.compile(rf"(?:{'|'.join(rx.pattern for rx, _ in _OFTEN)}|{re.sub(r'[?]P<[a-z]+>', '', _COUNTED.pattern)}|{_ONCE.pattern})\s*(?:of |for |the )*$", I)


def other(sentences: list[str], first: int, refilled: list[dict], active: list[dict]) -> list[tuple[dict, str]]:
    """(the refilled line, the sentence that says something else about it). first: the sentence in which the refills are asked for."""
    out, ids = {}, {str(r["med_id"]) for r in refilled}

    def say(lines, words, s):
        for r in (r for r in lines if str(r["med_id"]) in ids):
            # two lines of one drug, one for each eye: what is said fits one of them, and the eye tells which
            twins = [x for x in lines if x is not r and set(med_list.drugs(x["name"])) == set(med_list.drugs(r["name"]))]
            if _differs(words, r) and not any(not _differs(words, x) for x in twins):
                out.setdefault(str(r["med_id"]), (r, s))

    near = []                                                              # the drugs of the sentence before
    for n, whole in enumerate(sentences):
        s, before_that = _today(whole), near
        if re.search(r"\b(?:refill|renew|reorder|send|supply)", s, I):
            s = _SUPPLY.sub(" ", s)
        groups = near = _groups(s, active)
        if _MAYBE.search(s) or n < first and _TELLS.search(s) and not _NOW.search(s):         # the history: only what is said to change now
            continue
        ahead = len(groups) > 1 and all(_SCHED_BEFORE.search(s[:a]) for a, *_ in groups)      # "Once a day timolol and twice a day brimonidine."
        for k, (a, b, lines) in enumerate(groups):
            before, after = s[groups[k - 1][1] if k else 0:a], s[b:groups[k + 1][0] if k + 1 < len(groups) else len(s)]
            if ahead:
                say(lines, before, whole)
                continue
            if k + 1 < len(groups):                                        # "... and cut the night dose of timolol", "... , hold timolol": those words are about the next one
                after = _PAUSE.sub(" ", re.sub(rf"(?:{_LEFT_OUT.pattern})(?: (?:of|the|her|his))*\s*$", " ", after, flags=I))
            words = after
            if m := re.search(rf"(?:{_LEFT_OUT.pattern})(?: (?:of|the|her|his))*\s*$", before, I) or _PAUSE.search(before):
                words = f"without the night dose {after}" if m.re is _PAUSE else f"{m[0]} {after}"
            elif not k and not _ELSE.search(tail := _CLAUSE.split(before)[-1]):       # "Once a day for the timolol now.", "Two drops of timolol"
                words = f"{tail} {after}"
            say(lines, words, whole)
        if groups:
            continue
        small = lambda p: all(w in _ONLY_THAT for w in re.findall(r"[a-z][a-z-]*", p.lower()))      # noqa: E731
        if before_that and small(s) and (n > first or _NOW.search(s)):    # "Refill timolol. Now once a day.", "... Left eye too."
            say(before_that[-1][2], s, whole)
        elif n >= first:                                                   # "Both drops only in the left eye now.", "Use them once a day because of her asthma."
            for p in re.split(r"[,;]\s|\band (?=use|take|give|only)", s):
                if _USE.search(p) or small(p) and (_ALL.search(p) or n == first):
                    say(active, p, whole)
    return list(out.values())
