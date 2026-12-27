"""A refill repeats a line of the medication list word for word. "Refill all drops. Timolol only once daily from now on.": the pharmacy would hear the old directions, and the new ones would stand nowhere.

`other()` reads what is said about each refilled line and compares how often, when, which eye and which strength with the line itself. It only ADDS a question, asked until the note says the new
directions or the physician says that the refill is right.
- What belongs to a drug is what stands behind its name, up to the next name: "latanoprost at bedtime and timolol twice a day". Names side by side share it: "latanoprost and timolol, both once a day".
- The same thing in other words is no change: "every 12 hours" = "twice a day", "once a day" = "at bedtime" = "at night".
- What was once ("until last year", "missed", "previously") is no direction, unless the words also say that something changes now."""
import re

from . import med_list, scribe_review as sr

I = re.IGNORECASE
_NUM = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {"a": 1, "an": 1, "twice": 2, "once": 1}
_W = r"(?:\d+|one|two|three|four|five|six|seven|eight|twelve)"
_PART = r"(?:mornings?|evenings?|nights?|nightly|bedtime|noon|afternoons?)"
# how often, as doses a day, the first that fits
_OFTEN = [(re.compile(x, I), n) for x, n in (
    (r"\bevery (?:other|2nd|second) (?:day|night|evening|morning)\b|\balternate (?:days|nights)\b|\bqod\b", 0.5), (r"\b(?:once|1 time|one time) (?:a |per |every )?week(?:ly)?\b|\bweekly\b", 1 / 7), (r"\b(?:twice|two times|2 times) (?:a |per )?week(?:ly)?\b", 2 / 7),
    (r"\bqid\b|\bq\.i\.d\b", 4), (r"\btid\b|\bt\.i\.d\b", 3), (r"\bbid\b|\bb\.i\.d\b|\btwice\b(?! (?:a |per )?(?:week|month|year))", 2),
    (r"\bhourly\b|\bevery hour\b", 24))]
_TIMES = re.compile(rf"\b(?P<n>{_W}) ?(?:x|times)(?: a| per| each| every|/)? ?(?:day|daily)\b|\b(?P<x>\d) ?x\b", I)
_HOURS = re.compile(rf"\b(?:every|q) ?(?P<n>{_W}) ?(?:hours?|hrs?|h)\b", I)
_ONCE = re.compile(r"\bonce(?: a| per| each| every)? ?(?:day|daily)\b|\bdaily\b|\bqd\b|\bq\. ?d\b|\bevery ?day\b|\beach day\b|\bonce\b(?! (?:a |per |every )?(?:week|month|year|she|he|they|the|it|we|her|his|you|this)\b)", I)
_AM = re.compile(r"\b(?:mornings?|qam|q\.?a\.?m|a\.?m)\b", I)
_NOON = re.compile(r"\b(?:noon|afternoons?|midday)\b", I)
_PM = re.compile(r"\b(?:evenings?|nights?|nightly|bedtime|qhs|q\.?h\.?s|qpm|q\.?p\.?m|p\.?m)\b", I)
_COURSE = re.compile(rf"\b(?:for|over|x) (?:the next |another |only )*{_W} (?:more )?(?:days?|weeks?|months?)\b|\bthen (?:stop|off|taper|down|once|twice|{_W})\b|\btaper\w*|\buntil (?:gone|finished|the bottle|it runs out|surgery|she|he|they)\b", I)
_PRN = re.compile(r"\bas needed\b|\bprn\b", I)
_LEFT_OUT = re.compile(rf"\b(?:hold|holding|skip|drop|omit|stop|no|without|cut(?: out)?|eliminate|discontinue|lose|not) (?:the |her |his )*(?:{_PART}|am|pm|second|2nd)(?: (?:dose|drop|one|timing))?\b", I)
_DOSE = re.compile(rf"\b(?P<n>{_W}|a) drops?\b", I)
_PERCENT = re.compile(r"(?<![\d.])(\d*\.\d+|\d+(?=\s?(?:%|percent)))(?:\s?(?:%|percent))?(?!\s?(?:ml|cc|mm|mg)\b)", I)
_BOTTLE = re.compile(r"\b\d+(?:\.\d+)?\s?(?:ml|cc|milliliters?)\b", I)
_ELSE = re.compile(r"\b(?:pressures?|iop|vision|surgery|cataract|injections?|laser|slt|oct|fields?|cornea|lids?|lens|nerve|disc|wait|minutes?|apart|refills?|supply|bottles?)\b", I)
_WAS = re.compile(r"\b(?:was|were|used|had|previous\w*|formerly|earlier|before (?:the|her|his|last|that|we|surgery)|last (?:year|time|visit|month|week|summer|winter|spring|fall)|until (?:last|the|her|his)|ago|miss\w*|forg[eo]t\w*|historically|initially|has been|have been|in the past)\b", I)
_NOW = re.compile(r"\b(?:now|from (?:now|here) on|going forward|from today|starting|start|cut|reduc\w*|decreas\w*|increas\w*|chang\w*|switch\w*|lower\w*|go (?:up|down|to)|bring|back to|only use|should|instead|move)\b", I)
_TELLS = re.compile(r"\b(?:uses|using|taking|takes|is on|has been|says|reports|states|admits|instills?)\b", I)
_AND = re.compile(r"[\s,&+/]*(?:(?:and|plus|as well as|both|the|her|his|also)\b[\s,&+/]*)*", I)
_ABOUT = re.compile(rf"\b(?:(?:eye ?)?drops?|gtts?|meds?|medications?|refills?|{med_list._CLASS.pattern[4:-4]}|both|it|them)\b", I)
_ONLY_THAT = frozenset("now only just but and from on use it them both all each every the a an in to at per day daily once twice times time once-daily please so then that's one two three four drop drops eye eyes left right od os ou morning evening night nightly bedtime "
                       "noon qam qhs qpm bid tid qid qd make instead going forward cut down back is are be should she he they her his".split())


def _n(w: str) -> float:
    return float(w) if w.isdigit() else float(_NUM.get(w.lower(), 1))


def _schedule(words: str) -> tuple[float | None, set]:
    """(how often a day, or None when nothing is said; at which times of the day)"""
    times = {k for k, rx in (("am", _AM), ("noon", _NOON), ("pm", _PM)) if rx.search(words)}
    often = next((n for rx, n in _OFTEN if rx.search(words)), None)
    if often is None and (m := _HOURS.search(words)):
        often = round(24 / _n(m["n"]), 2)
    if often is None and (m := _TIMES.search(words)):
        often = _n(m["n"] or m["x"])
    if often is None and (_ONCE.search(words) or times):
        often = 1.0 if _ONCE.search(words) or not times else float(len(times))
    return often, times


def _differs(words: str, line: dict, eyes_too: bool = True) -> bool:
    """Do these words, said of this line, say another schedule, eye or strength than the line itself?"""
    if _LEFT_OUT.search(words):
        return True
    words, own = re.sub(r"\bboth\b(?! eyes?\b)", " ", _BOTTLE.sub(" ", words), flags=I), line["sig"] or ""       # "latanoprost and timolol, both only in the left eye"
    (often, times), (had, at) = _schedule(words), _schedule(own)
    if often is not None and often != had or often == 1 and times and at and not times & at:
        return True
    if any(rx.search(words) and not rx.search(own) for rx in (_PRN, _COURSE)):
        return True
    if any(_n(m["n"]) != _n((_DOSE.search(own) or {"n": "a"})["n"]) for m in _DOSE.finditer(words)):
        return True
    for part in re.split(r"[,;.](?=\s|$)|\bbut\b", words):
        if eyes_too and (eyes := sr.sides(part)) and not _ELSE.search(part) and eyes != ({"OD", "OS"} if line["eye"] == "OU" else {line["eye"]}):
            return True
    has = {float(x) for x in re.findall(r"\d*\.\d+|\d+(?=\s?%)", line["name"])}
    said = {float(m[1]) for m in _PERCENT.finditer(words)} | {n for w, n in (("quarter", 0.25), ("half", 0.5)) if re.search(rf"\b{w} percent\b", words, I)}
    return bool(has and said - has)


def _groups(s: str, active) -> list[tuple[int, int, list[dict]]]:
    """(from, to, the lines of the list) of every drug that is named; names side by side are one group; a drug that is not on the list is a group without a line."""
    from . import own_words
    spots = {(m.start(), m.end()) for r in active for m in med_list._spoken(r["name"])[0].finditer(s)}
    spots |= {(a, b) for a, b, _ in own_words.drugs_said(s) if not any(a < y and x < b for x, y in spots)}
    out = []
    for a, b in sorted(spots):
        lines = [r for r in active if med_list._spoken(r["name"])[0].search(s[a:b])]
        if out and a < out[-1][1]:
            continue
        if out and _AND.fullmatch(s[out[-1][1]:a]):
            out[-1] = (out[-1][0], b, out[-1][2] + [r for r in lines if r not in out[-1][2]])
        else:
            out.append((a, b, lines))
    return out


def other(sentences: list[str], first: int, refilled: list[dict], active: list[dict]) -> list[tuple[dict, str]]:
    """(the refilled line, the sentence that says something else about it). first: the sentence in which the refills are asked for."""
    out, ids = {}, {str(r["med_id"]) for r in refilled}

    def say(lines, words, s):
        mine = [r for r in lines if str(r["med_id"]) in ids]
        # two lines of one drug, one for each eye: what is said fits one of them, and the eye tells which
        for r in mine:
            twins = [x for x in lines if x is not r and set(med_list.drugs(x["name"])) == set(med_list.drugs(r["name"]))]
            eyes_too = not _ELSE.search(re.sub(r"\brefills?\b", " ", s, flags=I))      # "Pressure right eye 14 on timolol, left eye 15.": those eyes belong to the pressure
            if _differs(words, r, eyes_too) and not any(not _differs(words, x, eyes_too) for x in twins):
                out.setdefault(str(r["med_id"]), (r, s))

    for n, s in enumerate(sentences):
        if _WAS.search(s) and not _NOW.search(s):
            continue
        if n < first and (_TELLS.search(s) or not _NOW.search(s)):       # the history: only what is said to change now
            continue
        groups = _groups(s, active)
        for k, (a, b, lines) in enumerate(groups):
            before, after = s[groups[k - 1][1] if k else 0:a], s[b:groups[k + 1][0] if k + 1 < len(groups) else len(s)]
            if k + 1 < len(groups):                              # "... and cut the night dose of timolol": those words are about the next one
                after = _LEFT_OUT.sub(" ", after) if re.search(rf"{_LEFT_OUT.pattern}(?: of)?(?: the)?\s*$", after, I) else after
            words = after
            if m := re.search(rf"{_LEFT_OUT.pattern}(?: of)?(?: the| her| his)?\s*$", before, I):
                words = f"{m[0]} {after}"
            elif not k and not _schedule(after)[0] and not _ELSE.search(before):       # "Once a day for the timolol now."
                words = f"{before} {after}"
            say(lines, words, s)
        if groups or n < first:
            continue
        small = all(w in _ONLY_THAT for w in re.findall(r"[a-z][a-z-]*", s.lower()))
        if n and small and _schedule(s)[0] and (near := _groups(sentences[n - 1], active)):      # "Refill timolol. Now once a day."
            say(near[-1][2], s, s)
        elif _ABOUT.search(s) and not _ELSE.search(re.sub(r"\brefills?\b", " ", s, flags=I)):    # "Both drops only in the left eye now.", "The beta blocker once a day only."
            say(active, s, s)
    return list(out.values())
