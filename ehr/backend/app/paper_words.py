"""Which words ask for one of the two papers of papers.py: a note for work or school, or the sheet of facts for the insurer. Words only, no database.

A request is a clause that begins with one of the known wordings ("write a work note", "excuse him from gym", "do the prior auth for Eylea"). What is said behind it (days, limits,
drug, eye) counts only as a whole known wording; anything else leaves the days open, and then somebody asks: a length that nobody said is never guessed. Whatever is told of earlier,
refused, only perhaps, or for somebody else ("a work note for her husband") is no request here and goes the way it always went.

"She works at a school" asks for nothing. A letter to the DMV, a court or for a disability claim is none of these two papers.
"""
import datetime as dt
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import cds

LAST = 100                                             # days after the visit: longer than that is a disability claim, not a note

_WHOM = [("work", r"work(?! ?up)|employers?|job|boss|office"), ("school", r"school|teachers?|class(?:es)?|college|university|day ?care|kindergarten|preschool"),
         ("gym class", r"gym(?: class)?|p\.?e\.?(?: class)?|phys(?:ical)? ed(?:ucation)?"), ("sports", r"sports?(?: practice)?|practice|coach|team|football|soccer|basketball|baseball|wrestling"), ("swimming", r"swim(?:ming)?(?: class| practice)?")]
_PLACE = "(?:" + "|".join(p for _, p in _WHOM) + ")"
_PLACES = rf"{_PLACE}\b(?:(?: and| or| ?/) ?(?:from |for )?{_PLACE}\b)?"
_HER = r"(?:her|him|them|(?:the )?(?:patient|pt|child|boy|girl|kid|student))"
_SHE = r"(?:she|he|they|(?:the )?(?:patient|pt|child|kid))"
_START = r"(?:(?:please|also|and|then|ok|okay|so|today|plan|we(?:'ll| will| need to| should| can)?|i(?:'ll| will| need to)?|let'?s|can you|could you|will|need to)[,:]? )*"
_MAKE = rf"(?:(?:write|give|make|do|print|prepare|draft|provide|get|issue|type|create|generate)(?: up| out)?(?: {_HER})? )"
_NEEDS = rf"(?:{_SHE} (?:also |still )?(?:needs?|will need|requires?|is going to need)(?: to have)? |needs? |will need )"
_ASKS_FOR = rf"(?:{_SHE} (?:also )?(?:wants?|requests?|is requesting|would like|asks for|asked for|is asking for) |(?:requests?|requesting|wants?) )"
_LEAD = rf"{_START}(?:{_MAKE}|{_NEEDS}|(?P<asks>{_ASKS_FOR}))?"
_ART = r"(?:(?:an?|the|her|his|their|another) )?"
_NOTE = r"(?:excuse|note|letter|slip)(?: (?:note|letter|slip))?"
_WORK = [re.compile(_LEAD + p + r"\b", re.I) for p in (
    rf"{_ART}(?P<back>return(?:ing)?|back|go(?:ing)? back) to (?P<w>{_PLACES}) (?:note|letter|slip)",
    rf"{_ART}(?:doctor'?s? )?(?:off )?(?P<w>{_PLACES}) (?:absence )?{_NOTE}",
    rf"{_ART}(?:doctor'?s? |absence |sick )?{_NOTE} (?:for|to) (?:the |her |his |their )?(?P<w>{_PLACES})")]
_WORK.append(re.compile(rf"{_START}(?P<verb>excuse) {_HER} (?:from|for) (?:the |her |his |their )?(?P<w>{_PLACES})", re.I))

_N = dict(zip("one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split(), range(1, 15))) | {"a": 1, "an": 1}
_NUM = r"(?:\d{1,2}|" + "|".join(sorted(_N, key=len, reverse=True)) + ")"
_UNIT = r"(?P<unit>day|week|month)s?"
_WEEK = "monday tuesday wednesday thursday friday saturday sunday".split()
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE = r"(?:" + "|".join(_WEEK) + r"|tomorrow|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.? \d{1,2}(?:st|nd|rd|th)?|\d{1,2}/\d{1,2}(?:/\d{2,4})?)"
_THRU = r"(?:through|thru|until the end of|through the end of|to the end of)"
_EDGE = r"(?![\w/])"
_WHEN = [(re.compile(p + _EDGE, re.I), how) for p, how in (
    (r"(?:(?:just|only) )?for (?:today'?s|her|his|their|the|this|today) (?:visit|appointment|appt|exam)(?: today)?(?: only)?", "visit"),
    (r"(?P<for>(?:just |only )*(?:for |from )?)today(?:,? and|,? through|,? thru| to) tomorrow(?: only)?", "two"),
    (rf"(?:(?:just|only|for|from) )*today,? {_THRU} (?P<d>{_DATE})(?: inclusive)?", "through"),
    (r"(?P<for>(?:just |only )*(?:for )?(?:just |only )?)today(?: only)?", "today"),
    (r"(?P<for>(?:just |only )*(?:for )?(?:just |only )?)tomorrow(?: only)?", "tomorrow"),
    (rf"(?:for |x ?|times )?(?:the )?(?:next )?(?P<n>{_NUM}) {_UNIT}(?: off)?(?:,? (?:starting|beginning|from|counting from)(?: with)? (?P<from>today|tomorrow|now))?", "long"),
    (rf"(?:(?:off|out) )?{_THRU} (?P<d>{_DATE})(?: inclusive)?", "through"),
    (rf"(?:{_SHE} )?(?:(?:may|can|will|should|to|is|ok(?:ay)? to|able to|cleared to|go) )*(?:return(?:s|ing)?|(?:be |go(?:ing)? )?back) (?:to {_PLACE} )?(?P<to>)(?:on |starting )?(?P<d>{_DATE})", "back"))]
_BACK_ON = re.compile(rf"(?:for |on |starting |beginning |effective )?(?P<d>{_DATE}){_EDGE}", re.I)            # "return to work note for Monday"
_BACK_IN = re.compile(rf"(?:in |after )(?P<n>{_NUM}) {_UNIT}{_EDGE}", re.I)

_DOING = (r"(?:(?:heavy|any|strenuous|overhead|contact|physical|computer|night|hard) )*(?:lifting|bending|straining|stooping|pushing|pulling|running|jumping|swimming|sports?|exercis(?:e|ing)|exertion|activit(?:y|ies)|gym(?: class)?|p\.?e\.?|driving(?: at night)?|"
          r"climbing(?: ladders)?|ladders|work(?:ing)? at heights|(?:operating |heavy |operating heavy )?machinery|weights|labor|(?<=computer )work|(?:air )?travel|flying)(?: (?:over|more than|greater than|above|heavier than|anything over) \d{1,3} ?(?:pounds|lbs?|kg|kilos))?")
_LIMIT = rf"(?:no {_DOING}\b(?:(?:,? (?:or|and)|,) (?:no )?{_DOING}\b)*|(?:light|desk|limited|half) (?:duty|work|days?)\b(?: only)?)(?: for (?:the )?(?:next )?{_NUM} (?:day|week|month)s?\b)?"
_LIMITS = re.compile(_LIMIT, re.I)
_BETWEEN = re.compile(r"[\s,:]*(?:(?:and|with|but|also|plus|saying|stating|that says|off|out)\b[ ,:]*)*", re.I)
_END = re.compile(r"[\s,.;!]*(?:(?:please|too|as well|also|thanks|thank you|now)\b[\s,.;!]*)*$", re.I)

_PERSON = r"husband|wife|spouse|partner|mother|father|mom|dad|mum|parents?|son|daughter|sister|brother|sibling|friend|family|guardian|care ?givers?|driver|grand\w+|aunt|uncle|boyfriend|girlfriend|companion"
_AGAINST = re.compile(rf"\b(?:no|not|\w+n't|never|without|declin\w*|refus\w*|already|was|were|had|has|have|gave|given|provided|sent|signed|wrote|written|brought|received|got|last|previous(?:ly)?|prior(?! auth)|old|if|unless|whether|when|once|until she|instead|cancel\w*|void|perhaps|maybe|"
                      rf"might|consider\w*|discuss\w*|ask(?:s|ed|ing)? (?:about|if|whether)|question|dmv|disability|jury|court|pending|approv\w+|denied|denial|expire[sd]?|granted|in place|on file|in process|{_PERSON})\b", re.I)
_NO = re.compile(rf"\b(?:no|not|\w+n't|without|declin\w*|refus\w*|cancel|skip|forget|hold(?: off)?)\b[^,;]*?\b(?P<w>{_PLACE})\b(?: absence)? (?:excuse|note|letter|slip)\b", re.I)
_TOPIC = re.compile(r"[\s]*(?:[,;]\s*(?:and |then |also )*|(?:and|then) )(?:(?:she|he|they|patient|pt|we) (?:will |should |can |may |to )?|please |will )?(?:return|rtc|follow|see|recheck|continue|start|stop|call|refer|refill|order|repeat|use|take|increase|decrease|taper|switch|schedule|check|"
                    r"dilate|review|discuss|warm|artificial|precautions|return precautions|oct|visual field|letter to (?:the )?(?:pcp|dr|primary|referring))\b", re.I)
_TOUCHES = re.compile(rf"\b(?:work|school|class|gym|job|note|excuse|excused|slip|off|out|sorry|actually|rather|mean|meant|correction|wait|or|instead|but|limits?|restrict\w*|lift\w*|duty|make (?:it|that)|to {_PLACE})\b", re.I)
_ABOUT_IT = re.compile(rf"\b(?:make (?:it|that)|excused?|(?:off|out|back to|return(?:ing)? to|miss(?:ing)?|stay home from) (?:of |from )?(?:{_PLACE})\b|(?:{_PLACE}) (?:note|excuse|letter|slip)|the (?:note|excuse|letter) should|on the note)\b|\b(?:off|out) (?:until|till|through|for)\b", re.I)

# ---------- the insurer ----------
_INS = r"(?:insurance(?: company| carrier| plan)?|insurers?|payers?|payors?|health plan)"
_AUTH = r"(?:(?:prior|pre) ?auth(?:ori[sz]ation)?s?|preauth(?:ori[sz]ation)?s?|pre ?cert(?:ification)?s?|pa(?= for))"
_GET = r"(?:(?:do|start|submit|send|get|obtain|write|request|file|complete|fill out|initiate|prepare|renew|draft|make|need|needs|print)(?: up| out)? )"
_FACTS = r"(?:letter|note|facts?|sheet|fact sheet|facts sheet|sheet of facts|information|summary|justification|papers?|paperwork)"
_INSURER = [re.compile(_START + p + r" ", re.I) for p in (
    rf"(?:{_SHE} )?{_GET}?{_ART}{_AUTH}(?: (?:request|letter|paperwork|papers|form|forms|sheet))?(?: (?:to|with) (?:the |her |his |their )?{_INS})?(?: (?:for|of))?",
    rf"{_GET}?{_ART}{_FACTS} (?:to|for) (?:the |her |his |their )?{_INS},? (?:for|about|regarding|on|re|why {_SHE} needs?)",
    rf"(?:write|tell|show|explain)(?: to)? (?:the |her |his |their )?{_INS} why {_SHE} needs?")]
_NEEDS_AUTH = re.compile(rf"^ (?:will )?(?:needs?|requires?) {_ART}{_AUTH}", re.I)
_DOSE = re.compile(r"(?: (?:\d+(?:\.\d+)? ?(?:%|percent|mg|mcg|ml)(?:/\d+(?:\.\d+)? ?ml)?|injections?|shots?|drops?|eye drops?|implants?|tablets?|hd|refills?|treatments?|therapy))*", re.I)
_THING = [("SLT", r"slt|selective laser trabeculoplasty|laser trabeculoplasty", "pressure"), ("Cataract surgery", r"cataract (?:surgery|extraction)", None), ("Blepharoplasty", r"(?:upper (?:lid |eyelid )?)?blepharoplasty", None),
          ("Ptosis repair", r"ptosis (?:repair|surgery)", None), ("Corneal cross-linking", r"(?:corneal )?cross ?linking", None), ("Punctal plugs", r"punctal plugs?", None), ("YAG capsulotomy", r"yag(?: laser)?(?: capsulotomy)?", None),
          ("Botox", r"botox", None), ("Trabeculectomy", r"trabeculectomy", "pressure"), ("Vitrectomy", r"vitrectomy|ppv", None)]
_EYE = re.compile(r"\b(?:(?P<OU>both eyes|both|ou|bilateral(?:ly)?|each eye|o\.u\.)|(?P<OD>right(?: eye)?|od|o\.d\.|re)|(?P<OS>left(?: eye)?|os|o\.s\.|le))(?![\w'])", re.I)
_BY_MOUTH = frozenset("acetazolamide methazolamide valacyclovir acyclovir doxycycline prednisone minocycline azithromycin".split())
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


def _plain(s: str) -> str:
    """The same words, one character for one character: only so can "no lifting" be taken word for word out of the sentence."""
    t = s.replace("\u2019", "'").replace("-", " ")
    return t if len(t) == len(s) else s


def _date(d: str, day: dt.date) -> dt.date | None:
    d = d.lower().strip()
    if d == "tomorrow":
        return day + dt.timedelta(days=1)
    if d in _WEEK:
        n = (_WEEK.index(d) - day.weekday()) % 7
        return day + dt.timedelta(days=n) if n else None         # "through Monday", said on a Monday: today or in a week?
    if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", d):
        month, n, year = int(m[1]), int(m[2]), m[3] and int(m[3]) + (2000 if len(m[3]) == 2 else 0)
    else:
        m = re.match(r"([a-z]{3})[a-z]*\.? (\d{1,2})", d)
        month, n, year = _MONTHS.index(m[1]) + 1, int(m[2]), None
    for y in [year] if year else [day.year, day.year + 1]:
        try:
            if day <= (x := dt.date(y, month, n)) <= day + dt.timedelta(days=LAST):
                return x
        except ValueError:
            pass
    return None


def _add(day: dt.date, n: str, unit: str) -> dt.date:
    n = _N.get(n.lower()) or int(n)
    if unit.lower() != "month":
        return day + dt.timedelta(days=n * (7 if unit.lower() == "week" else 1))
    y, m = divmod(day.month - 1 + n, 12)
    last = (dt.date(day.year + y + (m == 11), (m + 1) % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(day.year + y, m + 1, min(day.day, last))


def _span(m, how: str, day: dt.date, verb: bool) -> tuple | None:
    """("visit only", None, None) or ("dates", first, last); None = these words do not say which days."""
    one = dt.timedelta(days=1)
    if how == "visit":
        return "visit only", None, None
    if how in ("today", "tomorrow"):
        if not (verb or "for" in m["for"].lower()):
            return None                                          # "write a work note today"
        d = day if how == "today" else day + one
        return "dates", d, d
    if how == "two":
        return "dates", day, day + one
    if how == "long":
        first = day + one if (m["from"] or "").lower() == "tomorrow" else day
        last = _add(first, m["n"], m["unit"]) - one
        return ("dates", first, last) if first <= last <= day + dt.timedelta(days=LAST) else None
    d = _date(m["d"], day)
    if not d:
        return None
    if how == "back":
        d -= one
    return ("dates", day, d) if d >= day else None


def _behind(text: str, at: int, day: dt.date, back: bool, verb: bool) -> dict:
    """What is said behind the request: {"days", "starts", "ends", "limits", "end", "rest"}; "days" None = nobody can say. "clash": two lengths."""
    got, limits, clash = None, [], False
    end = at
    while True:
        i = _BETWEEN.match(text, end).end()
        if m := _LIMITS.match(text, i):
            limits.append((i, m.end()))
            end = m.end()
            continue
        found = None
        if back and not got:
            if m := _BACK_ON.match(text, i):
                found = _span(m, "back", day, verb)
            elif m := _BACK_IN.match(text, i):
                last = _add(day, m["n"], m["unit"]) - dt.timedelta(days=1)
                found = ("dates", day, last) if day <= last <= day + dt.timedelta(days=LAST) else None
        if not found:
            for rx, how in _WHEN:
                if m := rx.match(text, i):
                    if how == "back" and not re.search(rf"\bto {_PLACE}", m[0], re.I) and not back:
                        m = None                                 # "return Monday" is our visit
                        continue
                    found = _span(m, how, day, verb)
                    break
        if not found:
            break
        clash |= bool(got) and got != found
        got, end = got or found, m.end()
    return {"span": None if clash else got, "clash": clash, "limits": limits, "end": end, "rest": text[end:]}


def _sentences(text: str) -> list[tuple[int, int]]:
    """Where each sentence stands. "P.E." and "O.D." do not end one."""
    out, at = [], 0
    for m in re.finditer(r"(?<=[.;!?])(?<![ (]p\.e\.)(?<![ (]o\.[dsu]\.)\s+|\n+", text, re.I):
        out.append((at, m.start()))
        at = m.end()
    return [(a, b) for a, b in out + [(at, len(text))] if text[a:b].strip()]


def _clauses(s: str) -> list[int]:
    return [0] + [m.end() for m in re.finditer(r"[,;:]\s+(?:(?:and|then|also) )*|\s(?:and|then) (?=(?:please |also )?(?:write|give|make|do|print|prepare|excuse|provide|get|submit|start|obtain|she needs|he needs))", s, re.I)]


def _whom(w: str) -> str:
    return " and ".join(dict.fromkeys(name for part in re.split(r"\s*(?:\band\b|\bor\b|/)\s*(?:from |for )?", w) if (name := next((n for n, p in _WHOM if re.fullmatch(p, part.strip(), re.I)), None))))


def _work(raw: str, s: str, day: dt.date) -> dict | None:
    for at in _clauses(s):
        for rx in _WORK:
            if not (m := rx.match(s, at)) or not (whom := _whom(m["w"])):
                continue
            verb = "verb" in rx.groupindex
            b = _behind(s, m.end(), day, bool(m.groupdict().get("back")), verb)
            front = [x.span() for x in _LIMITS.finditer(s[:at])] if re.fullmatch(rf"(?:{_LIMIT}[ ,;:]*(?:and )?)+", s[:at], re.I) else []      # "No heavy lifting, note for work."
            if not front and _AGAINST.search(s[:at]) or _AGAINST.search(b["rest"]) or s.rstrip().endswith("?") and not re.match(r"(?:can|could) you", s[at:], re.I):
                return None
            letter = re.search(r"\bletter\b", m[0], re.I) and not re.search(r"\bexcuse\b", m[0], re.I)
            clear = _END.fullmatch(b["rest"]) or _TOPIC.match(b["rest"]) and not _TOUCHES.search(b["rest"])
            if letter and not clear:
                return None                                      # "letter to the school about her drops": another letter
            sure = clear and not b["clash"] and not m.groupdict().get("asks")
            days, starts, ends = b["span"] if clear and b["span"] else (None, None, None)
            topic = _TOPIC.search(b["rest"])
            end = b["end"] if clear else b["end"] + topic.start() if topic else len(s)      # "for 2 to 3 days" belongs to it, whatever it means: it is no visit of ours
            return {"kind": "work", "whom": whom, "days": days, "starts": starts, "ends": ends, "limits": [raw[x:y] for x, y in front + b["limits"]] if clear else [], "drug": None, "eye": None,
                    "sure": bool(sure), "at": (at, end)}
    return None


def _drug(text: str, at: int) -> tuple[str, str | None, int] | None:
    """(its name as said, what it is for if it is no drug, where it ends)."""
    t = text[at:]
    for name, p, purpose in _THING:
        if m := re.match(rf"(?:{p})\b", t, re.I):
            return name, purpose, at + m.end()
    w = re.match(r"(?:the |her |his |more |another )?", t, re.I).end()
    words = list(re.finditer(r"[A-Za-z][\w']*", t[w:w + 90]))
    for n in range(min(4, len(words)), 0, -1):
        said = t[w + words[0].start():w + words[n - 1].end()]
        if words[0].start() == 0 and re.fullmatch(r"[\w' ]+", said) and " ".join(said.lower().split()) in cds.NAMES:
            return said, None, at + w + words[n - 1].end()
    return None


def _insurer(raw: str, s: str) -> dict | None:
    for at in _clauses(s):
        for rx in [*_INSURER, None]:
            m = rx and rx.match(s, at)
            if rx and not m:
                continue
            start = m.end() if m else at + re.match(_START, s[at:], re.I).end()
            if not (d := _drug(s, start)):
                continue
            end = _DOSE.match(s, d[2]).end()
            if not m:                                            # "Eylea needs a prior auth"
                eye = re.match(rf"(?:,? (?:in |for )?(?:the |her |his )?{_EYE.pattern})?", s[end:], re.I)
                if not (n := _NEEDS_AUTH.match(s[end + eye.end():])):
                    continue
                stop = end + eye.end() + n.end()
                rest, said_eye = s[stop:], eye[0] + s[stop:]
            else:
                rest, said_eye, stop = s[end:], s[end:], len(s.rstrip(" .;!?"))
            if _AGAINST.search(s[:at]) or _AGAINST.search(rest) or cds.read(rest).ingredients - cds.NAMES.get(d[0].lower(), frozenset()) or s.rstrip().endswith("?") and not re.match(r"(?:can|could) you", s[at:], re.I):
                return None
            sides = {x.lastgroup for x in _EYE.finditer(said_eye)}
            eye = next(iter(sides)) if len(sides) == 1 else "NA" if not sides and cds.NAMES.get(d[0].lower(), frozenset()) & _BY_MOUTH else None
            name = raw[d[2] - len(d[0]):d[2]] if d[0].lower() in cds.NAMES else d[0]
            return {"kind": "insurer", "whom": None, "days": None, "starts": None, "ends": None, "limits": [], "drug": name[:1].upper() + name[1:], "eye": eye, "sure": True, "at": (at, max(stop, end))}
    return None


def read(text: str | None, day: dt.date) -> list[dict]:
    """The papers these words ask for, one per place or drug and eye. `said` = the words that ask; `sure` False: they do, but the physician has to say it once more; `spans` = where they stand in the text."""
    text = text or ""
    if not re.search(rf"\b(?:{_AUTH}|excuse|note|letter|slip|{_INS})\b", _plain(text), re.I):
        return []
    out: dict = {}
    last = None                                                  # the request just said: the next sentence may hold its days or limits
    for a, b in _sentences(text):
        raw, s = text[a:b], _plain(text[a:b])
        if no := _NO.search(s):
            whom = _whom(no["w"])
            out = {k: v for k, v in out.items() if v["whom"] != whom}
            last = None
            continue
        got = _work(raw, s, day) or _insurer(raw, s)
        if got:
            x, y = got.pop("at")
            got |= {"said": raw.strip(), "spans": [(a + x, a + y)]}
            k = (got["kind"], got["whom"], (got["drug"] or "").lower())
            if (old := out.get(k)) and got["kind"] == "work" and (old["starts"], old["ends"], old["days"]) != (got["starts"], got["ends"], got["days"]):
                if old["days"] and got["days"]:                  # two different lengths: which one counts?
                    got |= {"days": None, "starts": None, "ends": None, "sure": False}
                elif old["days"]:
                    got |= {x: old[x] for x in ("days", "starts", "ends")}
            if old:
                got["limits"] = list(dict.fromkeys(old["limits"] + got["limits"]))
                got["spans"] = old["spans"] + got["spans"]
            out[k] = last = got
            continue
        if last and last["kind"] == "work":
            more = _behind(s, 0, day, False, True)
            if more["end"] and _END.fullmatch(more["rest"]) and (more["limits"] or more["span"] and not last["days"]):      # "No lifting for a week.", "Two days."
                last["limits"] += [x for u, v in more["limits"] if (x := raw[u:v]) not in last["limits"]]
                if more["span"]:
                    if last["days"] and more["span"] != (last["days"], last["starts"], last["ends"]):
                        last |= {"days": None, "starts": None, "ends": None, "sure": False}
                    else:
                        last |= dict(zip(("days", "starts", "ends"), more["span"]))
                last["said"] += " " + raw.strip()
                last["spans"].append((a, b))
                continue
        for p in out.values():                                   # "Make it three days.", "She is off work until Friday."
            if p["kind"] == "work" and _ABOUT_IT.search(s):
                p |= {"days": None, "starts": None, "ends": None, "sure": False, "said": f"{p['said']} {raw.strip()}"}
        last = None
    return [{**p, "limits": [x[:1].upper() + x[1:] for x in p["limits"]]} for p in out.values()]


ANY_DAY = dt.date(2001, 1, 3)
_LOOSE = re.compile(r"\w{3}")


def covers(part: str, sentence: str) -> bool:
    """Is this part of a plan's sentence one of the two papers? Then nobody has to be asked who does it: signing writes it. Read alone, "note for work" is one also out of "no note for work":
    the whole sentence must ask for it, there."""
    part, papers = part.strip(" .,;"), read(sentence, ANY_DAY)
    at = sentence.lower().find(part.lower())
    if not papers or not part:
        return False
    return any(x < at + len(part) and at < y for p in papers for x, y in p["spans"]) and not _LOOSE.search(without(part) or "") if at >= 0 else bool(read(part, ANY_DAY))


def without(text: str | None) -> str | None:
    """The text without these requests: "excuse him from gym for a week" is no return visit in a week."""
    if not text:
        return text
    for a, b in sorted((x for p in read(text, ANY_DAY) for x in p["spans"]), reverse=True):
        text = text[:a] + " " + text[b:]
    return text


def only_a_paper(title: str) -> bool:
    """An order or task that says nothing but such a request."""
    got = read(title, ANY_DAY)
    return bool(got) and not re.search(r"\w", without(title) or "")


# What the signing window sends back (here, because /sign is defined before papers.py is read)

class Chosen(BaseModel):
    """A paper the physician left on, and what they pressed for it if the note did not say."""
    model_config = ConfigDict(extra="forbid")
    key: str = Field(max_length=120)
    days: Literal["dates", "visit only"] | None = None
    starts: dt.date | None = None
    ends: dt.date | None = None
    eye: Literal["OD", "OS", "OU"] | None = None


class Seen(BaseModel):
    """The papers the signing window showed (their `key`), and those left on."""
    model_config = ConfigDict(extra="forbid")
    shown: set[str] = Field(max_length=20)
    on: list[Chosen] = Field(max_length=20)
