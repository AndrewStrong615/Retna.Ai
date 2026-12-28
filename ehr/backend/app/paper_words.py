"""Which words ask for one of the two papers of papers.py: a note for work or school, or the sheet of facts for the insurer. Words only, no database.

A request is a clause that begins with one of the known wordings ("write a work note", "excuse him from gym", "do the prior auth for Eylea"). What is said behind it (days, limits,
drug, eye) counts only as a whole known wording; anything else leaves the days open, and then somebody asks: a length that nobody said is never guessed. Whatever is told of earlier,
refused, only perhaps, or for somebody else ("a work note for her husband") is no request here and goes the way it always went.

One sentence may ask for several papers. What a request does not understand of its sentence stays outside its `spans`, so that every other check still reads it: the return visit, the order, the drug behind the comma.
Whether something said afterwards may change a paper ("Sorry, three days.") is papers.py's to judge (`_changed`).

"She works at a school" asks for nothing. A letter to the DMV, a court or for a disability claim is none of these two papers.
"""
import datetime as dt
import re
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import cds

LAST = 100                                             # days after the visit: longer than that is a disability claim, not a note

_WHOM = [("work", r"work(?! ?up)|employers?|job|boss|office"), ("school", r"school|teachers?|principals?|professors?|class(?:es)?|college|university|day ?care|kindergarten|preschool"),
         ("gym class", r"gym(?: class)?|p\.?e\.?(?: class)?|phys(?:ical)? ed(?:ucation)?"), ("sports", r"sports?(?: practice)?|practice|coach|team|football|soccer|basketball|baseball|wrestling"), ("swimming", r"swim(?:ming)?(?: class| practice)?")]
_PLACE = "(?:" + "|".join(p for _, p in _WHOM) + ")"
_PLACES = rf"{_PLACE}(?!\w)(?:(?: and| or| ?/) ?(?:from |for )?{_PLACE}(?!\w))?"
_HER = r"(?:her|him|them|(?:the )?(?:patient|pt|child|boy|girl|kid|student))"
_SHE = r"(?:she|he|they|(?:the )?(?:patient|pt|child|kid))"
_START = r"(?:(?:please|also|and|then|ok|okay|so|today|plan|urgent(?:ly)?|stat|expedited|rush|asap|we(?:'ll| will| need to| should| can)?|i(?:'ll| will| need to)?|let'?s|can you|could you|will|need to)[,:]? )*"
_MAKE = rf"(?:(?:write|give|make|do|print|prepare|draft|provide|get|issue|type|create|generate)(?: up| out)?(?: {_HER})? )"
_NEEDS = rf"(?:{_SHE} (?:also |still )?(?:needs?|will need|requires?|is going to need)(?: to have)? |needs? |will need )"
_ASKS_FOR = rf"(?:(?:{_SHE}|(?:(?:her|his|their|the) )?(?:mom|mother|dad|father|parents?)) (?:also )?(?:wants?|requests?|is requesting|would like|asks for|asked for|is asking for) |(?:requests?|requesting|wants?) )"
_LEAD = rf"{_START}(?:{_MAKE}|{_NEEDS}|(?P<asks>{_ASKS_FOR}))?"
_ART = r"(?:(?:an?|the|her|his|their|another) )?"
_NOTE = r"(?:excuse|note|letter|slip)(?: (?:note|letter|slip))?"
_WORK = [re.compile(_LEAD + p + r"(?!\w)", re.I) for p in (
    rf"{_ART}(?P<back>return(?:ing)?|back|go(?:ing)? back) to (?P<w>{_PLACES}) (?:note|letter|slip)",
    rf"{_ART}(?:doctor'?s? )?(?:off )?(?P<w>{_PLACES}) (?:absence )?{_NOTE}",
    rf"{_ART}(?:doctor'?s? |absence |sick )?{_NOTE} (?:for|to) (?:the |her |his |their )?(?P<w>{_PLACES})")]
_WORK.append(re.compile(rf"{_START}(?P<verb>excuse) (?:{_HER}|(?:(?:mr|mrs|ms)\.? )?(?!(?:the|her|his|their)\b)[\w\[\]']+(?: [\w\[\]']+)?) (?:from|for) (?:the |her |his |their )?(?P<w>{_PLACES})(?!\w)", re.I))
_WORK.append(re.compile(rf"{_START}(?:the |her |his |their )?(?P<w>{_PLACES}) (?P<asks>wants?|needs?|requires?|requests?|requested|is asking for|is requesting) (?:an? )?(?:doctor'?s? )?{_NOTE}", re.I))      # "Employer wants a note."

_N = dict(zip("one two three four five six seven eight nine ten eleven twelve thirteen fourteen".split(), range(1, 15))) | {"a": 1, "an": 1}
_NUM = r"(?:\d{1,2}|" + "|".join(sorted(_N, key=len, reverse=True)) + ")"
_UNIT = r"(?P<unit>day|week|month)s?"
# "work note, 1 month": without "for" a length is the note's only if nothing is named behind it ("1 month return", "3 months OCT" are visits)
_ALONE_THEN = r"(?=\s*(?:$|[,.;!]|(?:off|and|then|starting|beginning|from|counting|with|without|no|avoid|light|limited|modified|desk|half|please|only|max|or|to)\b))"
_WEEK = "monday tuesday wednesday thursday friday saturday sunday".split()
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE = r"(?:" + "|".join(_WEEK) + r"|tomorrow|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.? \d{1,2}(?:st|nd|rd|th)?|\d{1,2}/\d{1,2}(?:/\d{2,4})?)"
_THRU = r"(?:through|thru|until the end of|through the end of|to the end of)"
_EDGE = r"(?![\w/])"
_WHEN = [(re.compile(p + _EDGE, re.I), how) for p, how in (
    (r"(?:(?:just|only) )?for (?:today'?s|her|his|their|the|this|today) (?:visit|appointment|appt|exam)(?: today)?(?: only)?", "visit"),
    (rf"(?:(?:for|from|on) )?(?P<a>{_DATE}) ?(?:thru|through|to|until the end of)? ?(?P<d>{_DATE})(?: inclusive)?", "range"),
    (rf"(?:(?:for|on|just|only) )*(?P<d>{_DATE}) only", "one"),
    (r"(?P<for>(?:just |only )*(?:for |from )?)today(?:,? and|,? through|,? thru| to) tomorrow(?: only)?", "two"),
    (rf"(?:(?:just|only|for|from) )*today,? {_THRU} (?P<d>{_DATE})(?: inclusive)?", "through"),
    (r"(?P<for>(?:just |only )*(?:for )?(?:just |only )?)today(?: only)?", "today"),
    (r"(?P<for>(?:just |only )*(?:for )?(?:just |only )?)tomorrow(?: only)?", "tomorrow"),
    (rf"(?:that|saying|stating|states|says|to say)(?: that)? {_SHE} (?:was|were|has been) (?:seen|here|examined)(?: (?:here|in (?:the|our) (?:office|clinic)|at (?:the|our) (?:office|clinic)))?(?: today)?(?: only)?", "visit"),
    (rf"(?:(?P<said>for |x ?|times )|(?=(?:the )?(?:next )?{_NUM} (?:day|week|month)s?\b{_ALONE_THEN}))(?:the )?(?:next )?(?P<n>{_NUM}) {_UNIT}(?! (?:(?:follow|f/?u\b|recheck|return visit|visit)(?!.{{0,40}}\b(?:in|next) \w)|post ?op(?:erative)?\b(?! (?:visit|check|exam|app))|check|app(?:oin)?t|ago|left|old|later|(?:a|per|each|every|out of) ))(?: off)?(?:,? (?:starting|beginning|from|counting from)(?: with)? (?P<from>today|tomorrow|now))?", "long"),
    (rf"(?:(?:off|out) )?{_THRU} (?P<d>{_DATE})(?: inclusive)?", "through"),
    (rf"(?:{_SHE} )?(?:(?:may|can|will|should|to|is|ok(?:ay)? to|able to|cleared to|go) )*(?:return(?:s|ing)?|(?:be |go(?:ing)? )?back) (?:to {_PLACE} )?(?P<to>)(?:on |starting )?(?P<d>{_DATE})", "back"))]
_BACK_ON = re.compile(rf"(?:for |on |starting |beginning |effective )?(?P<d>{_DATE}){_EDGE}", re.I)            # "return to work note for Monday"
_BACK_TODAY = re.compile(rf"(?:for |starting |effective |as of |beginning )(?:today|now){_EDGE}(?! (?:and|through|thru|to)\b)", re.I)
_BACK_IN = re.compile(rf"(?:in |after )(?P<n>{_NUM}) {_UNIT}{_EDGE}", re.I)

_DOING = (r"(?:(?:heavy|any|strenuous|overhead|contact|physical|computer|night|hard) )*(?:lifting|bending|straining|stooping|pushing|pulling|running|jumping|swimming|sports?|exercis(?:e|ing)|exertion|activit(?:y|ies)|gym(?: class)?|p\.?e\.?|driving(?: at night)?|contact(?! lens)(?= (?:for|or|until)\b|\W*$)|"
          r"climbing(?: ladders)?|ladders|work(?:ing)? at heights|(?:operating |heavy |operating heavy )?machinery|weights|labor|(?<=computer )work|(?:air )?travel|flying)(?: (?:over|more than|greater than|above|heavier than|anything over) (?:\d{1,3}|five|ten|fifteen|twenty|twenty[- ]five|thirty|forty|fifty) ?(?:pounds|lbs?|kg|kilos))?")
_DUTY = r"(?:(?:light|desk|limited|modified|sedentary) (?:duty|duties|work)|half days?|work(?:ing)? from home|remote work|home ?office)"      # the patient is at work with it: a length beside it says how long the duty lasts
_LIMIT = rf"(?:(?:no|avoid|without) {_DOING}\b(?:(?:,? (?:or|and)|,) (?:no )?{_DOING}\b)*|(?:no|without)(?: any)? (?:limits|limitations|restrictions)\b|full duty\b|{_DUTY}\b(?: only)?)(?: for (?:the )?(?:next )?{_NUM} (?:day|week|month)s?\b)?"
_LIMITS = re.compile(_LIMIT, re.I)
_AT_WORK = re.compile(rf"(?P<duty>{_DUTY})\b(?: only)?(?P<long> for .*)?", re.I)
_TO_LIMIT = re.compile(r"(?:for|to|on|with) (?=\w)", re.I)
_BETWEEN = re.compile(r"[\s,:]*(?:(?:and|with|but|also|plus|saying|stating|that (?:says|states)|to say|off|out|now(?=,| for\b))\b[ ,:]*)*", re.I)
_END = re.compile(r"[\s,.;!?]*(?:(?:please|too|as well|also|thanks|thank you|now|urgent(?:ly)?|asap|stat|today|right away|expedited|rush|monthly|only|before (?:the |her |his )?next (?:visit|injection|appointment)|every (?:\d{1,2}|four|six|eight|ten|twelve) weeks)\b[\s,.;!?]*)*$", re.I)

_PERSON = r"husband|wife|spouse|partner|mother|father|mom|dad|mum|parents?|son|daughter|sister|brother|sibling|friend|family|guardian|care ?givers?|driver|grand\w+|aunt|uncle|boyfriend|girlfriend|companion"
_AGAINST = re.compile(rf"\b(?:no|not|\w+n't|never|without|declin\w*|refus\w*|already|was|were|had|has|have|gave|given|provided|sent|signed|wrote|written|brought|received|got|last|previous(?:ly)?|prior(?! auth)|old|if|unless|whether|when|once|until she|instead|cancel\w*|void|perhaps|maybe|"
                      rf"might|consider\w*|discuss\w*|ask(?:s|ed|ing)? (?:about|if|whether)|question|dmv|disability|jury|court|pending|approv\w+|denied|denial|(?:came|went|gone) through|good (?:until|through|thru)|obtained|submitted|(?:every|each|per) year|yearly|annual(?:ly)?|valid|covers?|covered|not (?:medically )?(?:indicated|appropriate|necessary)|explained|expire[sd]?|granted|in place|on file|in process|{_PERSON})\b", re.I)
_NO = re.compile(rf"\b(?:no (?:need (?:for|of) )?(?:(?:more|new|other|further|additional) )?(?:an? |the )?|(?:not|\w+n't|without|declin\w*|refus\w*|cancel|skip|forget|hold(?: off)?)\b(?: \w+){{0,5}}? )(?P<w>{_PLACE})\b(?: absence)? (?:excuse|note|letter|slip)\b", re.I)
_TOPIC = re.compile(r"[\s]*(?:[,;]\s*(?:and |then |also )*|(?:and|then) )(?:(?:she|he|they|patient|pt|we) (?:will |should |can |may |to )?|please |will )?(?:return|rtc|follow|see|recheck|continue|start|stop|call|refer|refill|order|repeat|use|take|increase|decrease|taper|switch|schedule|check|"
                    r"dilate|review|discuss|warm|artificial|precautions|return precautions|oct|visual field|letter to (?:the )?(?:pcp|dr|primary|referring))\b", re.I)
# what became of a paper that was there before: "Work note printed.", "School note from her teacher", "Work note request reviewed"
_DID = re.compile(r"\b(?:printed|done|completed?|handed|faxed|mailed|e-?mailed|reviewed|scanned|filed|dated|says?|said|states|noted|request(?:ed)?|from (?:her|his|their|the|an?) (?!visit)|today was|is (?:in|at|ready)|ends?|ended|runs? out|from (?:urgent care|the (?:er|ed|hospital)|er|ed|outside)|squint\w*|fail\w*|screening|grades?|teacher (?:says|said|reports|thinks|noticed))\b", re.I)
_BECAUSE = re.compile(r"[\s,]*\b(?:because|since|as(?! needed)|due to|given(?= (?:her|his|the|that|failure|poor|persistent|recurrent)))\b[^,;]*", re.I)      # a reason may tell of earlier; it is never copied
_SETTLED = re.compile(r"\b(?:already|approved|granted|in place|on file|pending|has one|have one)\b", re.I)
_GONE = re.compile(rf"{_SETTLED.pattern}|\b(?:sent|printed|done|completed?|faxed|mailed|given|provided|received|if|unless|declin\w*|refus\w*|not needed|no longer|cancel\w*|not (?:medically )?(?:indicated|appropriate|necessary))\b", re.I)
_VISIT = r"(?:return(?!(?:ing)? to )|rtc|f/u|follow(?:ing)?[ -]?up|recheck|re-?check|see (?:her|him|them|back)|(?:bring|have|get|book|schedule) (?:her|him|them|back)|come back|back in|post ?op(?:erative)? (?:visit|check|exam|appointment|appt)|\d+[ -](?:day|week|month) (?:follow|return|recheck)|(?:with|and) (?:follow|return|recheck|oct\b))"
_SEP = re.compile(rf"\s*(?:[,;:]|\b(?:and|then|also|plus)\b|\b(?={_VISIT}\b))", re.I)
_DAYS = re.compile(rf"\b(?:days?|weeks?|months?|until|till?|through|thru|starting|beginning|today|tonight|tomorrow|yesterday|{'|'.join(_WEEK)}|weekend|hours?|\d{{1,2}}/\d{{1,2}}|(?:{'|'.join(_MONTHS)})[a-z]* \d)\b", re.I)
_OFTEN = re.compile(r"\b(?:daily|hourly|nightly|bid|tid|qid|qhs|(?:times?|once|twice) (?:a|per) day|at bedtime|every (?:\w+ )?(?:hours?|night|morning))\b", re.I)      # directions: the drug behind a comma is a prescription
_FIX_BEHIND = re.compile(r"[\s,;]*(?:oh|no|sorry|actually|wait|oops|correction|rather|i mean|i meant|make (?:it|that)|or)\b(?! (?:heavy|any|strenuous|lifting|bending|driving|swimming|sports?|gym|contact))", re.I)
_FIXES = r"(?:(?:oh|no|sorry|actually|wait|oops|correction|rather|i mean|i meant|make (?:it|that)|that is|or)\b[\s,.:]*)*"

# ---------- the insurer ----------
_INS = r"(?:insurance(?: company| carrier| plan)?|insurers?|payers?|payors?|health plan|aetna|cigna|humana|anthem|kaiser|tricare|molina|centene|bcbs|blue cross(?: blue shield)?|blue shield|united ?health(?:care)?|uhc|medicare|medicaid)"
_AUTH = r"(?:(?:prior|pre) ?auth(?:ori[sz]ation)?s?|preauth(?:ori[sz]ation)?s?|pre ?cert(?:ification)?s?|pa(?= for)|auth(?:ori[sz]ation)?(?= (?:for|of))|letters? of (?:medical )?necessity|lmn|appeal(?: letter)?(?: (?:the |this |her |his )?denial)?)"
_GET = r"(?:(?:do|start|submit|send|get|obtain|write|request|file|complete|fill out|initiate|prepare|renew|draft|make|need|needs|print)(?: up| out)? )"
_FACTS = r"(?:letter|note|facts?|sheet|fact sheet|facts sheet|sheet of facts|information|summary|justification|papers?|paperwork)"
_INSURER = [re.compile(_START + p + r" ", re.I) for p in (
    rf"(?:{_SHE} )?{_GET}?{_ART}{_AUTH}(?: (?:request|letter|paperwork|papers|form|forms|sheet|renewal|extension))?(?: (?:to|with) (?:the |her |his |their )?{_INS})?(?:[,:]| (?:for|of))?",
    rf"{_GET}?{_ART}{_FACTS} (?:to|for) (?:the |her |his |their )?{_INS},? (?:for|about|regarding|on|re|why {_SHE} needs?)",
    rf"(?:write|tell|show|explain)(?: to)? (?:the |her |his |their )?{_INS} why {_SHE} needs?")]
_NEEDS_AUTH = re.compile(rf" (?:will )?(?:needs?|requires?) {_ART}{_AUTH}", re.I)
_DOSE = re.compile(r"(?: (?:\d+(?:\.\d+)? ?(?:%|percent|mg|mcg|ml)(?:/\d+(?:\.\d+)? ?ml)?|injections?|shots?|drops?|eye drops?|implants?|tablets?|hd|refills?|treatments?|therapy))*", re.I)
_THING = [("SLT", r"slt|selective laser trabeculoplasty|laser trabeculoplasty", "pressure"), ("Cataract surgery", r"cataract (?:surgery|extraction)", None), ("Blepharoplasty", r"(?:(?:bilateral|upper|lower) )*(?:(?:lid|eyelid) )?(?:blepharoplasty|blephs?(?! ?10))", None),
          ("Ptosis repair", r"ptosis (?:repair|surgery)", None), ("Corneal cross-linking", r"(?:corneal )?cross ?linking", None), ("Punctal plugs", r"punctal plugs?", None), ("YAG capsulotomy", r"yag(?: laser)?(?: capsulotomy)?", None),
          ("Botox", r"botox", None), ("Trabeculectomy", r"trabeculectomy", "pressure"), ("Vitrectomy", r"vitrectomy|ppv", None)]
_ALONE = r"(?=\s*(?:[,.;]|$|and\b(?! (?:away|now|before|after))|please\b))"                      # "right away", "before she left" name no eye
_AN_EYE = (rf"(?:(?P<OU>(?:both|each) eyes?|both{_ALONE}|ou|o\.u\.|bilateral(?:ly)?)|(?P<OD>right eyes?|right{_ALONE}|od|o\.d\.)|(?P<OS>left eyes?|left{_ALONE}|os|o\.s\.))(?![\w'])")
_EYE_THERE = re.compile(rf"(?:[\s,]*(?:(?:for|in|of|to|and|&) )?(?:the |her |his )?{_AN_EYE})", re.I)
_BY_MOUTH = frozenset("adalimumab teprotumumab methotrexate mycophenolate infliximab tocilizumab azathioprine satralizumab acetazolamide methazolamide valacyclovir acyclovir doxycycline prednisone minocycline azithromycin".split())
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
    if how == "one":
        return "dates", d, d
    if how == "range":
        return ("dates", a, d) if (a := _date(m["a"], day)) and a <= d else None
    if how == "back":
        d -= one
    return ("dates", day, d) if d >= day else None


def _behind(text: str, at: int, day: dt.date, back: bool, verb: bool) -> dict:
    """What is said behind the request: {"days", "starts", "ends", "limits", "end", "rest"}; "days" None = nobody can say. "clash": two lengths."""
    got, limits, clash, strange, long, today = None, [], False, False, None, False
    end = at
    while True:
        i = _BETWEEN.match(text, end).end()
        if m := _LIMITS.match(text, i) or (x := _TO_LIMIT.match(text, i)) and _LIMITS.match(text, x.end()):
            limits.append(m.span())
            end = m.end()
            continue
        found = None
        if back and not got and (m := _BACK_TODAY.match(text, i)):
            today, end = True, m.end()
            continue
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
                    if back and how in ("long", "today", "two", "tomorrow", "through"):      # "return to work note for two days": away, or back for so long? With a duty it is the duty's
                        strange, found = True, found or ("dates", None, None)
                    long = (i, m.end()) if how in ("long", "through", "today", "two") else long
                    break
        if not found:
            break
        clash |= bool(got) and got != found
        got, end = got or found, m.end()
    return {"span": None if clash or strange else got, "clash": clash or strange, "limits": limits, "end": end, "rest": text[end:], "long": None if clash else long, "today": today}


def _sentences(text: str) -> list[tuple[int, int]]:
    """Where each sentence stands. "P.E." and "O.D." do not end one."""
    out, at = [], 0
    for m in re.finditer(r"(?<=[.;!?])(?<![ (]p\.e\.)(?<![ (]o\.[dsu]\.)(?<!\bmr\.)(?<!\bms\.)(?<!\bmrs\.)\s+|\n+|,?\s+but (?=(?:she|he|they|the patient|patient) (?:does |do )?(?:needs?|wants?|will need)\b)", text, re.I):
        out.append((at, m.start()))
        at = m.end()
    return [(a, b) for a, b in out + [(at, len(text))] if text[a:b].strip()]


def _clauses(s: str) -> list[int]:
    return [0] + [m.end() for m in re.finditer(rf"[,;:]\s+(?:(?:and|then|also) )*|\s(?:and|then|also|plus) (?=(?:please |also |an? |the |her |his )*(?:write|give|make|do|print|prepare|excuse|provide|get|submit|start|obtain|she needs|he needs|note |letter |doctor'?s? |return to |{_PLACE} |{_AUTH}))", s, re.I)]


_PERHAPS = re.compile(r"(?:^|[,;:.]\s*|\b(?:and|but|then) )(?:only )?(?:if|unless|when|once|until|after)\b(?! (?:a|per|daily)\b)|\b(?:whether|only if|perhaps|maybe|might|consider\w*|question|declin\w*|refus\w*|cancel\w*|instead|pending)\b", re.I)      # governs what stands behind the comma, too
_AFTER_WORDS = re.compile(rf"(?<=\w )(?=(?:please )?(?:(?:write|give|make|do|print|prepare|provide|get|submit|start|obtain) (?:{_HER} )?(?:an? |the |her |his )?(?:(?:doctor'?s? |off )?(?:{_PLACE}) |note |letter |{_AUTH})|excuse {_HER} from |{_SHE} needs? an? "
                          rf"|{_PLACE} (?:note|excuse) for |doctor'?s? note for |{_AUTH} for |letter to the {_INS}))", re.I)
_NOT_OURS = re.compile(r"\b(?:to|not|\w+n't|will|would|could|can|should|must|may|might|did|does|who|that|which|or|if|until|when|before|after|with|by|asked|told|said|from)\s+$", re.I)


def _run_on(s: str) -> list[int]:
    """Where a request begins in the middle of speech without any commas ("return tomorrow excuse him from gym for two weeks"). It is never sure: somebody is asked."""
    return [m.start() for m in _AFTER_WORDS.finditer(s) if not _NOT_OURS.search(near := s[max(0, m.start() - 60):m.start()]) and not _AGAINST.search(" ".join(near.split()[-3:]))]


def _whom(w: str) -> str:
    return " and ".join(dict.fromkeys(name for part in re.split(r"\s*(?:\band\b|\bor\b|/)\s*(?:from |for )?", w) if (name := next((n for n, p in _WHOM if re.fullmatch(p, part.strip(), re.I)), None))))


_DID_NOT_WORK = r"(?:(?:she |he )?(?:has |have )?(?:failed|tried)|(?:is |was |we are )?(?:switching|switched|changing|changed) (?:her |him )?from|(?:(?:poor|inadequate|incomplete|suboptimal|partial|no|minimal) response|not responding|refractory|resistant) to|(?:persistent|recurrent|residual|active|worse|worsening) [\w ]{2,25}? (?:on|despite)|despite)"
_ITS_REASON = re.compile(rf"[\s,]*(?:{_DID_NOT_WORK} (?P<what>[\w' ]+?)(?: x ?\d| times \w+| (?:once|twice))?|(?P<what2>[\w' ]+?) (?:has |have )?(?:failed|did not work|didn't work|stopped working)|for (?P<ill>[\w' ]+?)|continue (?P<other>[\w' ]+?) (?:in )?(?:the )?(?:{_AN_EYE}))[\s,.]*$", re.I)


def _own_reason(rest: str) -> bool:
    """", failed Avastin times three", "for DME", ", continue Avastin left eye" behind a drug and its eye: why it is needed, or another drug that goes on. It changes neither the drug nor the eye."""
    m = _ITS_REASON.match(rest)
    if not m:
        return False
    if m["ill"]:
        return m["ill"].lower() in _ILL
    return all(" ".join(x.split()) in cds.NAMES for x in re.split(r"\band\b", (m["what"] or m["what2"] or m["other"]).lower()))


_ILL = frozenset("dme|diabetic macular edema|wet amd|wet macular degeneration|neovascular amd|exudative amd|amd|macular edema|cme|crvo|brvo|rvo|vein occlusion|glaucoma|poag|ocular hypertension|dry eye|dry eyes|dry eye disease|uveitis|ga|geographic atrophy|thyroid eye disease|ted|pdr|npdr|"
                 "diabetic retinopathy|keratoconus|blepharospasm|cataract|cataracts".split("|"))


# how much and how often, behind the drug: "both eyes at bedtime", "50 mg bid"
_DIRECTIONS = re.compile(rf"(?:[\s,]*(?:(?:one|two|three|\d{{1,2}}) (?:drops?|tablets?|tabs?|pills?|capsules?)\b|\d{{1,4}}(?: ?mg)?\b|{_OFTEN.pattern}))+[\s,.;]*", re.I)


def _tail(tail: str, known: bool = False) -> tuple[str, int]:
    """What the words behind a request make of it, and how many of them belong to it. "clear": nothing, or something else begins behind a comma. "open": more is said about it that is not
    understood. "other": it is no request at all (already sent, only perhaps, told of earlier)."""
    used = 0
    if m := _BECAUSE.match(tail):
        if _SETTLED.search(m[0]):
            return "other", 0
        used = m.end()
    rest = tail[used:]
    if known and _own_reason(rest):
        return "clear", len(tail)
    if _END.fullmatch(rest):
        return "clear", len(tail)
    if re.fullmatch(r"[\s,.;:&]*(?:and|also|plus|then)?[\s,.;:&]*", rest, re.I):
        return "clear", used
    sep = _SEP.match(rest)
    if _TOPIC.match(rest if sep else ", " + rest.lstrip()) or re.match(rf"\W*(?:and |then )*{_VISIT}\b", rest, re.I) or known and _drug(rest, len(rest) - len(rest.lstrip(" ,;"))) and _OFTEN.search(rest[:90]):
        return "clear", used                                     # another order, a visit, a prescription
    first = re.split(r"[,;]|\b(?:and|then)\b", rest[sep.end():] if sep else rest)[0]
    if not sep:
        first = " ".join(first.split()[:5])                      # speech without any commas: what stands far behind is about something else
    if known and sep:                                            # "for two days, no contact lenses": papers.read judges whether it speaks of the paper
        return ("other" if _GONE.search(first) else "clear"), used
    if _AGAINST.search(first) or _DID.search(first):
        return "other", 0
    return ("clear" if sep else "open"), used


BACK_TODAY = "Can return today"                                  # papers.lines makes a sentence of it


def _one_work(raw: str, s: str, at: int, stop: int, day: dt.date) -> dict | None:
    for rx in _WORK:
        if not (m := rx.match(s, at)) or not (whom := _whom(m["w"])) or re.search(rf"\b(?:{_PERSON})\b", m[0].replace(m.groupdict().get("asks") or "\0", ""), re.I):
            continue
        b = _behind(s, m.end(), day, bool(m.groupdict().get("back")), "verb" in rx.groupindex)
        how, more = _tail(s[b["end"]:stop], bool(b["span"]))
        # the words of an open length ("for 2 to 3 days", "until Friday or Monday"), up to the next thing: "until Friday and suture removal in one week" is two things
        first = re.match(rf"[\s,;]*(?:(?!{_VISIT}\b)(?!\b(?:dilate|repeat|refer|start|stop|continue|order|call|schedule|see me|(?<!\bfor )(?<!\bto )(?<!\bor )(?<!\bnext ){_NUM} (?:day|week|month)s?\b(?!{_ALONE_THEN})|warm|artificial|next (?:injection|shot|laser|field|visit in)|oct|prp|visual fields?|laser|fundus)\b)(?!\b(?:and|then|also|plus)\b(?! (?:maybe |possibly |perhaps |the |not )*{_DAYS.pattern}))[^,;])*", s[b["end"]:stop], re.I)[0]
        if b["span"] and not re.match(r"[\s,;]*(?:or|to|maybe|possibly|perhaps|but|not|longer)\b", first, re.I):
            first = ""                                           # "for two days post op visit in one week": the length was said, the rest is something else
        letter = re.search(r"\bletter\b", m[0], re.I) and not re.search(r"\bexcuse\b", m[0], re.I)
        if how == "other" or how == "open" and (letter or not _DAYS.search(first)):
            return None                                          # "letter to the school about her drops", "school note for large print": something else has to be written
        if how == "clear" and b["span"] and _FIX_BEHIND.match(s, b["end"]):
            how, more = "open", 0                                # "for two days, actually three days"
        behind, more_limits = b["end"] + len(first), []
        while how == "open" and first and (i := _BETWEEN.match(s, behind).end()) > behind and (x := _LIMITS.match(s, i)) and re.match(r"\s*(?:$|[,;.]|and\b)", s[x.end():stop]):
            more_limits.append(x.span())                         # "until Friday, no lifting": the day is asked for, the limit was said
            behind = x.end()
        b["limits"] += more_limits
        days, starts, ends = b["span"] if how == "clear" and b["span"] else (None, None, None)
        limits, sure = [raw[x:y] for x, y in b["limits"]], how == "clear" and not b["clash"]
        duties = [x for x in limits if _AT_WORK.match(x)]
        if how == "clear" and duties and (b["long"] or any(_AT_WORK.match(x)["long"] for x in duties)) and not (b["span"] and any(_AT_WORK.match(x)["long"] for x in duties)):
            # "for one week, light duty": the patient works, with light duty for a week. It is no leave.
            if b["long"]:
                k = limits.index(duties[0])
                long = re.sub(r"^(?:for|x|times) ?", "", raw[b["long"][0]:b["long"][1]], flags=re.I)
                limits[k] = f"{limits[k]} {long if re.match(r'(?:through|thru|until|to|today|tomorrow)', long, re.I) else 'for ' + long}"
            days, starts, ends, sure = "visit only", None, None, True
            if re.search(r"\bexcuse\b", m[0], re.I) and b["long"]:
                days, sure, limits[k] = None, False, raw[slice(*b["limits"][k])]      # "excuse him for today, light duty": away, or at work with light duty?
        if b["today"] and how == "clear" and not b["span"] and not b["clash"]:
            limits, days, sure = [BACK_TODAY, *limits], "visit only", True
        return {"kind": "work", "whom": whom, "days": days, "starts": starts, "ends": ends, "limits": limits, "drug": None, "eye": None,
                "sure": sure and not m.groupdict().get("asks"), "at": (at, behind if how == "open" else b["end"] + more)}      # "for 2 to 3 days" belongs to it, whatever it means: it is no visit of ours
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


def _where(s: str, at: int, drug: frozenset) -> tuple[str | None, int]:
    """The eye that is named right there, and where it ends. "Right away" and "before she left" name none, and an eye further on is asked about."""
    eye = None
    while m := _EYE_THERE.match(s, at):
        side = next(k for k in ("OD", "OS", "OU") if m[k])
        if drug & _BY_MOUTH and m[side].lower() == "od":         # once a day
            break
        eye, at = side if eye in (None, side) else "OU", _DOSE.match(s, m.end()).end()
    return eye, at


_URGENT = re.compile(r"\b(?:urgent(?:ly)?|asap|stat|expedited|rush|right away|today)\b", re.I)


def _one_insurer(raw: str, s: str, at: int, stop: int) -> dict | None:
    for rx in [*_INSURER, None]:
        m = rx and rx.match(s, at)
        if rx and not m:
            continue
        start = m.end() if m else at + re.match(_START, s[at:], re.I).end()
        eye = None
        if m and (first := re.compile(rf"(?:the |her |his )?{_AN_EYE} ", re.I).match(s, start)):      # "for her right eye Eylea"
            eye, start = next(k for k in ("OD", "OS", "OU") if first[k]), first.end()
        if not (d := _drug(s, start)):
            continue
        made_of = cds.NAMES.get(d[0].lower(), frozenset())
        form = re.match(r" (?:hd|pf|xe)\b| 8 ?mg\b(?=.*)", s[d[2]:], re.I)      # another product than the one without these letters
        side, end = _where(s, _DOSE.match(s, d[2]).end(), made_of)
        if not m:                                                # "Eylea needs a prior auth"
            if not (n := _NEEDS_AUTH.match(s, end)):
                continue
            more, end = _where(s, n.end(), made_of)
            side = side if more in (None, side) else more if side is None else "OU"
        eye = side if eye is None else eye if side in (None, eye) else "OU"
        tail = s[end:stop]
        how, more = _tail(tail, bool(eye))
        if _DIRECTIONS.fullmatch(tail):
            how, more = "clear", len(tail)
        first = re.split(r"[,;]", re.sub(r"^\s*[,;]", "", tail))[0]
        other = cds.read(first).ingredients - made_of
        if how == "other" or other and not (eye and _own_reason(tail)) and not _TOPIC.match(tail) and not _BECAUSE.match(tail) and not (eye and _OFTEN.search(first)):
            if not eye or re.search(r"\b(?:or|instead)\b", tail, re.I) or not re.match(r"\s*(?:,|and\b)", tail, re.I) or how == "other" and not other:
                return None                                      # "for Eylea or Vabysmo"
            more = 0                                             # "right eye, Vabysmo left eye": what is said behind it leaves the eye open (papers.read)
        if eye is None and made_of & _BY_MOUTH and not _EYE_THERE.search(re.sub(r"\bod\b", "", first, flags=re.I)):
            eye = "NA"
        name = (raw[d[2] - len(d[0]):d[2]] if d[0].lower() in cds.NAMES else d[0]) + (raw[d[2]:d[2] + form.end()] if form else "")
        return {"kind": "insurer", "whom": None, "days": None, "starts": None, "ends": None, "limits": [], "drug": name[:1].upper() + name[1:], "eye": eye, "sure": True, "at": (at, end + more), "urgent": bool(_URGENT.search(s[at:end + more]) or _URGENT.search(s[end:stop]) and _END.fullmatch(s[end:stop]))}
    return None


def _requests(raw: str, s: str, day: dt.date) -> list[dict]:
    """The papers one sentence asks for, from left to right. The words in front of one belong to it only if nothing else was asked for in between."""
    if s.rstrip().endswith("?") and not re.match(r"\W*(?:can|could) you\b", s, re.I):
        return []
    clauses, loose = _clauses(s), _run_on(s)
    starts = [at for at in sorted({*clauses, *loose}) if any(rx.match(s, at) for rx in _WORK + _INSURER)] or [0]
    if starts != [0]:                                            # "Please do a prior auth for ..." is one beginning, not three
        ends = {x: max(m.end() for rx in _WORK + _INSURER if (m := rx.match(s, x))) for x in starts}
        starts = [x for x in starts if not any(y < x < ends[y] for y in starts)]
    out, done = [], 0
    for i, at in enumerate(starts if len(starts) > 1 or starts != [0] else clauses):
        stop = starts[i + 1] if starts != [0] and i + 1 < len(starts) else len(s)
        if at < done:
            continue
        since = max(done, at - 800)                               # nobody says "if" that far away; a very long text stays quick
        front, before = [], s[since:at]
        if re.fullmatch(rf"(?:{_LIMIT}[ ,;:]*(?:and )?)+", before, re.I):      # "No heavy lifting, note for work."
            front, before = [(since + x.start(), since + x.end()) for x in _LIMITS.finditer(before)], ""
        near = before[max([x for x in clauses if since <= x < at] or [since]) - since:]      # the clause right in front of it
        if _PERHAPS.search(before):
            continue
        if not (got := _one_work(raw, s, at, stop, day) or _one_insurer(raw, s, at, stop)) or _AGAINST.search(near) and not (got["days"] or got["eye"]):      # "no contact lenses, work note for two days"
            continue
        if at not in clauses:
            got |= {"sure": False} | ({"eye": None} if got["kind"] == "insurer" else {})
        if front and got["kind"] == "work":
            got["limits"], got["at"] = [raw[x:y] for x, y in front] + got["limits"], (front[0][0], got["at"][1])
        out.append(got)
        done = got["at"][1]
        if starts == [0]:
            break
    return out


def read(text: str | None, day: dt.date) -> list[dict]:
    """The papers these words ask for, one per place, or per drug and eye. `said` = the words that ask; `sure` False: they do, but the physician has to say it once more; `spans` = where they stand in the text."""
    text = text or ""
    if not re.search(rf"\b(?:{_AUTH}|excuse|note|letter|slip|{_INS})\b", _plain(text), re.I):
        return []
    out: list[dict] = []
    last = None                                                  # the request just said: the next sentence may hold its days or limits
    unsure = {"days": None, "starts": None, "ends": None, "sure": False}
    for a, b in _sentences(text):
        raw, s = text[a:b], _plain(text[a:b])
        if no := _NO.search(s):
            whom = _whom(no["w"])
            out = [p for p in out if p["whom"] != whom]
            last = None
            continue
        found = _requests(raw, s, day)
        for got in found:
            x, y = got.pop("at")
            got |= {"said": raw.strip(), "spans": [(a + x, a + y)]}
            old = next((p for p in out if same(p, got)), None)
            if old:
                if got["kind"] == "insurer":
                    got["eye"] = got["eye"] or old["eye"]
                    got["drug"] = max(old["drug"], got["drug"], key=len)      # "Eylea HD" and "Eylea": one request
                    got["urgent"] |= old["urgent"]
                elif old["days"] and got["days"] and any(old[k] != got[k] for k in ("days", "starts", "ends")):
                    got |= unsure                                # two different lengths: which one counts?
                elif old["days"] and not got["days"]:
                    got |= {k: old[k] for k in ("days", "starts", "ends")}
                got["limits"] = list(dict.fromkeys(old["limits"] + got["limits"]))
                got["spans"] = old["spans"] + got["spans"]
                got["said"] = old["said"] if old["said"] == got["said"] else f"{old['said']} {got['said']}"
                out.remove(old)
            out.append(got)
        if found:
            last = out[-1] if len(found) == 1 else None
            asked_in = (len(out[-1]["spans"]), raw)
            continue
        if last and last["kind"] == "work":
            at = re.match(rf"[\s,]*{_FIXES}", s, re.I).end()
            more = _behind(s, 0, day, False, True)               # "No heavy lifting." is a limit, no "no, ..."
            if more["limits"][:1] and more["end"]:
                at = 0
            else:
                more = _behind(s, at, day, False, True)
            if more["end"] > at and _END.fullmatch(more["rest"]):      # "No lifting for a week.", "Two days.", "Sorry, three days."
                last["limits"] += [x for u, v in more["limits"] if (x := raw[u:v]) not in last["limits"]]
                if more["span"]:
                    last |= unsure if last["days"] and more["span"] != (last["days"], last["starts"], last["ends"]) or re.search(r"\w", s[:at]) else dict(zip(("days", "starts", "ends"), more["span"]))
                if last["days"] == "dates" and (duty := [m for x in last["limits"] if (m := _AT_WORK.match(x))]):      # "for two weeks. Light duty.": at work, or away?
                    whole = asked_in[1].rstrip(" .;!") + ", " + raw.strip()
                    again = _requests(whole, _plain(whole), day) if asked_in[0] == len(last["spans"]) else []
                    if len(again) == 1 and again[0]["days"] and again[0]["whom"] == last["whom"]:
                        last |= {k: again[0][k] for k in ("days", "starts", "ends", "sure", "limits")}
                    else:
                        last |= unsure
                last["said"] += " " + raw.strip()
                last["spans"].append((a, b))
                continue
        last = None
    return [{**p, "limits": [x[:1].upper() + x[1:] for x in p["limits"]]} for p in out]


def same(p, q) -> bool:
    """One paper, perhaps with other days or before its eye was said?"""
    a, b = f"{(p['drug'] or '').lower()} ", f"{(q['drug'] or '').lower()} "
    return (p["kind"], p["whom"]) == (q["kind"], q["whom"]) and (a.startswith(b) or b.startswith(a)) and (p["kind"] == "work" or p["eye"] == q["eye"] or not p["eye"] or not q["eye"])


ANY_DAY = dt.date(2001, 1, 3)
_LOOSE = re.compile(r"\w{2}")                                   # "FA", "VF"


@lru_cache(4096)
def left(part: str, sentence: str) -> str:
    """This part of a sentence without the papers that the whole sentence asks for."""
    at = sentence.lower().find(part.lower())
    if at < 0:
        return part if not only_a_paper(part) else ""
    mine = [(x, y) for p in read(sentence, ANY_DAY) for x, y in p["spans"]]
    return "".join(" " if any(x <= at + i < y for x, y in mine) else c for i, c in enumerate(part))


def covers(part: str, sentence: str) -> bool:
    """Is this part of a plan's sentence one of the two papers? Then nobody has to be asked who does it: signing writes it. Read alone, "note for work" is one also out of "no note for work":
    the whole sentence must ask for it, there."""
    part = part.strip(" .,;")
    rest = left(part, sentence)
    return rest != part and not _LOOSE.search(re.sub(r"\b(?:and|also|then|please|too|for|the|of|to|an?|it|as well|now|urgent(?:ly)?|asap|stat|today|right away)\b", " ", rest, flags=re.I))


def without(text: str | None) -> str | None:
    """The text without these requests: "excuse him from gym for a week" is no return visit in a week."""
    if not text:
        return text
    spoken_of = re.search(rf"\b(?:excuse|note|letter|slip)\b", text, re.I)
    for a, b in sorted((x for p in read(text, ANY_DAY) for x in p["spans"]), reverse=True):
        text = text[:a] + " " + text[b:]
    return _NOTE_FOR.sub(lambda m: m[0][:m.start(m.lastgroup) - m.start()] + " ", text) if spoken_of else text


# The length right behind such a note is never a visit, whether the rest of the sentence was understood or not (speech without a stop: "excuse her from work for one week no contacts see me in 2 weeks").
_NOTE_FOR = re.compile(rf"\b(?:{_PLACE} (?:excuse|note)|(?:excuse|note)(?: {_HER})? (?:for|from|to) (?:the |her |his |their )?{_PLACE})\b(?P<long>,? (?:off |out )?(?:(?:for |x ?)(?:the )?(?:next )?{_NUM} (?:day|week|month)s?\b|(?:the )?(?:next )?{_NUM} (?:day|week|month)s?\b{_ALONE_THEN})(?: off)?|,? (?:off |out )?(?:for )?today and tomorrow\b)"
                       rf"|\b(?:and|or) (?:from )?{_PLACE}(?P<two> for {_NUM} (?:day|week|month)s?\b)|(?P<of>\b{_NUM} (?:day|week|month)s? of )(?={_DUTY})|\b(?:{_DUTY}(?: only)?|(?:no|cannot|can't|not|avoid) (?:drive|lift|bend|swim|work|{_DOING}))(?P<duty> for (?:the )?(?:next )?{_NUM} (?:day|week|month)s?\b)", re.I)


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
