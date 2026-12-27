"""When the patient is wanted back: the return visits named in the physician's words, as days from the visit.

return_days(follow_up, plan) is what signing puts on the front desk's list, one recall per visit. Before 2026-12-22 only the
nearest or first one (plus "tomorrow") was booked: "Return in 1 week for a pressure check, then in 6 months" lost the 6 months.
coverage.py asks about a dictated return visit that this list would not hold.
"""
import datetime as dt
import re
from functools import lru_cache

from . import paper_words, scribe_review

# Words that make an interval a drug course or the past: only right before the number or right after the unit, never elsewhere in the
# sentence ("pressure check FOR the left eye in 1 week" is a visit).
_COURSE_BEFORE = re.compile(r"\b(?:(?:for|over)(?: the)?(?: next| last| past)?|drops?)\s*$", re.IGNORECASE)
_COURSE_AFTER = re.compile(r"\s*(?:ago\b|(?:of |on )?(?:\w+ )?(?:drops?|course)\b(?!\s+(?:check|visit|recheck)))", re.IGNORECASE)

_UNIT = re.compile(r"\d+\s*(?:day|week|wk|month|mo|year|yr)s?\b", re.IGNORECASE)
_RETURN = (r"\b(?:return(?:ing)?|come in|be seen|(?:check|repeat) (?:iop|pressure)|follow[- ]?up|f/?u|rtc|re-?check(?:ed)?|(?<!call )(?<!call us )(?<!call you )(?<!cut )back|"
           r"see (?:me|us|you|her|him|them|(?:the )?patient|pt))\b")


def _digits(text: str | None) -> str:
    """Spoken numbers before a unit as digits: 'twenty-one days' -> '21 days', 'in a month' -> 'in 1 month'."""
    t = re.sub(r"\b(twenty|thirty|forty|fifty)[ -](one|two|three|four|five|six|seven|eight|nine)\b",
               lambda m: str(int(scribe_review.WORDNUM[m[1].lower()]) + int(scribe_review.WORDNUM[m[2].lower()])), text or "", flags=re.IGNORECASE)
    t = re.sub(r"\bin an? (?=(?:week|month|year)\b)", "in 1 ", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?!half\b)([a-z]+)(?=[ -](?:day|week|month|year)s?\b)", lambda m: scribe_review.WORDNUM.get(m[1].lower(), m[1]), t, flags=re.IGNORECASE)
    t = re.sub(r"\ban? (?=(?:week|month|year) from (?:now|today)\b)", "1 ", t, flags=re.IGNORECASE)
    return re.sub(r"(\d)-(?=(?:day|week|month|year))", r"\1 ", t, flags=re.IGNORECASE)


def spoken_interval(follow_up: str | None) -> str:
    """The return-visit field from the first interval that is a visit, with spoken numbers as digits: 'Use the drops for two weeks and
    come back in three months' -> '3 months'. The nearest visit named first wins, as recall_due always did; an earlier interval is
    skipped only when its own words make it a drug course or the past. Only for that field: a plan's 'drops for two weeks' is no visit."""
    t = _digits(follow_up)
    for m in _UNIT.finditer(t):
        if not _COURSE_BEFORE.search(t[:m.start()]) and not _COURSE_AFTER.match(t[m.end():]):
            return t[m.start():]
    return t


def next_unit(text: str) -> str:
    """'See you next month' -> '1 month'. Only when the note names no number: 'Return in 6 months. Recheck refraction next year' is 6 months."""
    m = re.search(_RETURN + r"[^.;,\n\d]{0,40}?\bnext (week|month|year)\b", text, re.IGNORECASE)
    return f"1 {m[1]}" if m else ""


# the words between the return and "tomorrow" may not hold another interval or a condition: "return in 6 months, sooner if flashes last 24 hours"
_NEXT_DAY = re.compile(
    _RETURN + r"(?! to (?:work|school|driving|contacts?|glasses|regular|normal)\b)"
    r"(?:(?!\b(?:if|sooner|call|after|by|and|on|lasting|(?:\w+[ -]|\d+)(?:day|week|wk|month|mo|year|yr)s?)\b)[^.;,\n]){0,60}?"
    r"\b(tomorrow|next day|in the morning|(?:24|48|twenty[- ]four|forty[- ]eight)[- ]?(?:hours?|hrs?|h))\b"
    r"|\A(tomorrow|(?:24|48) ?(?:hours?|hrs?|h))\b"   # the follow-up field itself: "Tomorrow, then 4 weeks"
    r"|\b(?:pressure|iop|post-?op) (?:check|visit) (?:od |os |ou )?(tomorrow|the next day)\b", re.IGNORECASE)


def next_day_return(text: str, today: dt.date) -> dt.date | None:
    """'Come back tomorrow for a pressure check', 'RTC 24 hours' -> the next day (48 hours: two days). Such a return is easily said
    without a number of days, and it is the one that cannot wait for somebody to read the plan."""
    days = [2 if re.match("48|forty", m[1] or m[2] or "", re.IGNORECASE) else 1 for m in _NEXT_DAY.finditer(text)]
    return today + dt.timedelta(days=min(days)) if days else None


def recall_due(plan: str | None, today: dt.date | None = None) -> dt.date | None:
    """'return 4 weeks' / 'RTC 6 months' / 'follow up in 1 year' -> the due date; None if the plan names none."""
    m = re.search(r"(\d+)\s*(day|week|wk|month|mo|year|yr)s?\b", plan or "", re.IGNORECASE)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    days = n * {"day": 1, "week": 7, "wk": 7, "month": 30, "mo": 30, "year": 365, "yr": 365}[unit]
    if not 0 < days <= 3660:   # "return in 0 days" or "in 500 years" is not a recall: a person checks the plan
        return None
    return (today or dt.date.today()) + dt.timedelta(days=days)


# ---------- more than one return visit ----------
# "6 weeks, sorry, 8 weeks", "1 week for pressure, actually 2 weeks": only the last interval stands. A true correcting word must lie between the two, with
# nothing but filler around it, and the second must not go on to say something else ("sorry, 2 weeks off contacts"). When unsure both stay.
_N_UNIT = r"\d+\s*(?:day|week|wk|month|mo|year|yr)s?\b"
_FILLER = r"(?:(?:oh|uh|um|wait|make|it|that|let'?s|say|do|or|return|follow[- ]?up|come back|see (?:me|you|her|him|them)|back|in)\b[\s,.;:-]*)*"
_CORRECTED = re.compile(rf"(?:{_N_UNIT}|\b(?:tomorrow|next (?:week|month|year))\b)" + r"(?P<why>(?: for [^.;,\d]{1,60})?)[\s,.;:-]*" + _FILLER +
                        r"(?:(?:i'?m )?sorry|correction|actually|rather|i mean|i meant|make that|scratch that|on second thought|no,|no wait)[\s,.;:-]*" + _FILLER +
                        rf"(?={_N_UNIT}\s*(?:$|[.,;\n]|(?:for|with|and|then|instead|is|would|should|to)\b))", re.IGNORECASE)
_VISIT = re.compile(_RETURN + r"|\bsee(?:s me)? in\b|\b(?:visit|appointment|check again|(?:pressure|iop|post-?op) check|"
                    r"(?:annual|yearly|dilated|dilated fundus|full|complete|comprehensive|regular|routine|eye) (?:eye )?exam)\b", re.IGNORECASE)
_IN_FIELD = re.compile(r"\b(?:dfe|hvf|vf|oct|iop|pressure|exam|check|fields?|photos?)\b", re.IGNORECASE)      # in the follow-up field these are visits too
_THEN = re.compile(r"\s*(?:(?:and|then|again|also) )*(?:(?:at|in|every) )?\d", re.IGNORECASE)        # "..., then 3 months", "... and in 6 months"
# "next year" is loosely said of tests too: only next to plain words for coming back, or right after a visit ("and again next month")
_THEN_LATER = re.compile(rf"\s*{_N_UNIT} later\s*[.;]?\s*$", re.IGNORECASE)          # "Post op 1 week and then 1 month later."
_NEXT = re.compile(r"\b(?:return|come (?:in|back)|follow[- ]?up|see (?:me|you|her|him|them)|(?<!call you )(?<!call us )back)\b.*\bnext (week|month|year)\b", re.IGNORECASE)
_THEN_NEXT = re.compile(r"\s*(?:(?:and|then|again|also) )*next (week|month|year)\b", re.IGNORECASE)
_NOT_A_VISIT = re.compile(r"\b(?:last|previous(?:ly)?|history|was|were|had|came|missed|no|not|never|without|instead of|rather than|son|daughter|mother|father|brother|sister|"
                          r"husband|wife)\b|n't\b|\b(?:return|back)(?:ing)? to (?!(?:the |our )?(?:clinic|office|me|us|see)\b)", re.IGNORECASE)      # said before the interval
_ELSEWHERE = re.compile(r"\b(?:blood pressure|surgery appointment|(?:family|primary care) doctor)\b|\b(?:with|at) (?:(?:the|her|his|their|your|a) )?(?:retina|cornea|glaucoma specialist|specialist|surgeon|surgery center|pcp|primary|neuro\w*|"
                        r"optometr\w*|oculoplast\w*|endocrin\w*|cardio\w*|rheum\w*)", re.IGNORECASE)
_NOT_FROM_TODAY = re.compile(r"\s*(?:after|post(?!-?op)|before|prior|since|following|history|supply|old|of\b|or (?!so\b|sooner\b|earlier\b))", re.IGNORECASE)
_WANTED = re.compile(r"\b(?:in|at|within|schedule|book|arrange|needs?|wants?|every)(?: (?:a|an|her|his|the|you|for))*\s*$", re.IGNORECASE)
_IF = re.compile(r"\b(?:if|unless|sooner|in case|might|may|could)\b", re.IGNORECASE)
# "Return tomorrow. Refer to cornea if not better in two days.": exactly these two sentences, at the very end of the plan. Looser rules dropped real
# visits in three reviews in a row ("... in 4 weeks. Repeat OCT at that visit.", "refer to our clinic if ..."): do not widen it.
_THEN_REFER = re.compile(r"(?:\A|(?<=\. ))(?:return|come back|rtc|follow up) (tomorrow|in " + _N_UNIT + r")\. refer to (?:a |the )?(?:cornea|retina|glaucoma|neuro-?ophthalmology|oculoplastics|uveitis)(?: specialist)?"
                         r" if (?:it is |it's |still )?not (?:better|improv(?:ed|ing)|resolved|heal(?:ed|ing)) (?:in|within) (" + _N_UNIT + r")\s*\.?\s*\Z", re.IGNORECASE)
_PER = {"d": 1, "w": 7, "m": 30, "y": 365}


# "Cut the interval from 12 weeks to 8 weeks", "we went 8 weeks last time": the old interval is no visit
_WAS = re.compile(rf"\b((?:cut|shorten|reduce|decrease|tighten|extend|lengthen|increase|stretch|widen|push|move|change|go)\b[^.;,\n\d]{{0,40}}?)\bfrom (?:about |every )?{_N_UNIT}(?= (?:out |down |up )?to (?:about |every )?\d)"
                  rf"|\b(?:we|she|he|they) (?:went|waited|did|made it) (?:about )?{_N_UNIT}(?= (?:last (?:time|visit)|before)\b)", re.IGNORECASE)


def corrected(text: str | None) -> bool:
    """Does a spoken correction replace one interval by another here?"""
    return bool(_CORRECTED.search(_digits(text)))


def settled(text: str | None) -> str:
    """The words with spoken numbers as digits and without the intervals a correction replaced: '6 weeks, sorry, 8 weeks' -> '8 weeks'."""
    return _CORRECTED.sub(lambda m: m["why"] and m["why"].strip() + " " or "", _WAS.sub(lambda m: f"{m[1] or ''} ", _digits(text)))


def same_visit(a: int, b: int) -> bool:
    """4 weeks and 1 month, 12 months and 1 year: two ways to say one visit."""
    return abs(a - b) <= 0.08 * max(a, b)


def _days(unit: str) -> int:
    return int(re.match(r"\d+", unit)[0]) * _PER[re.search(r"[a-z]", unit, re.IGNORECASE)[0].lower()]


def all_days(text: str | None) -> list[int]:
    """Every interval in the words, visit or not, in days."""
    return [_days(m[0]) for m in _UNIT.finditer(_digits(text))]


def named_visits(text: str | None, field: bool = False) -> list[int]:
    """Every return visit the words name with an interval, in days, in the order said. An interval counts only next to words for a visit, or
    right after one that did ("in 1 week, then 3 months"). Drug courses, the past, refusals, conditions and visits elsewhere are left out.
    field: the words are the follow-up field itself, where "1 week; 6 months" needs no word for a visit."""
    return list(_named_visits(text, field))      # a copy: the kept list stays as it is


@lru_cache(1024)
def _named_visits(text: str | None, field: bool) -> list[int]:      # kept: a dictation is reviewed again after every change of its note
    out: list[int] = []
    t = re.sub(r"\b(Dr|Mr|Mrs|Ms)\.", r"\1", settled(paper_words.without(text)), flags=re.IGNORECASE)
    going, ended = 0, ""                                # the last return visit this sentence named, in days
    for sentence in re.split(r"(?<=[.;\n?])", t):
        if not re.match(r"\s*(?:and )?then\b", sentence, re.IGNORECASE):       # "Return in 1 week. Then again in 6 months."
            going = going if out and going and ended == ";" else 0
        ended, unsure, earlier = sentence[-1:], False, None
        for part in re.split(r",|\bthen\b|\b(?=and\b)|\bbut\b|(?<!or )\bso\b", sentence, flags=re.IGNORECASE):
            cond = _IF.search(part)
            before_if, part = unsure, part[:cond.start()] if cond else part
            unsure = unsure or bool(cond)
            m, visit = _UNIT.search(part), _VISIT.search(part) or field and _IN_FIELD.search(part) or earlier and _THEN_LATER.match(part)
            earlier = earlier or m and not cond and not _NO_INTERVAL.search(part)
            if _NOT_A_VISIT.search(part[:m.start()] if m else part) or _ELSEWHERE.search(part):
                continue
            if not m:
                soon = not before_if and (_NEXT.search(part) or going and _THEN_NEXT.match(part))
                out += [_PER[soon[1][0].lower()]] if soon else []
                going = _PER[soon[1][0].lower()] if soon else 1 if visit and re.search(r"\btomorrow\b", part, re.IGNORECASE) else going
                continue
            n, rest = _days(m[0]), part[m.end():]
            # "3 months and 2 weeks" is one interval; "1 week and 1 month", "6 months for the exam and 1 week for the pressure" are two visits
            bare = _THEN.match(part) and (n > going or not re.match(r"\s*and \d", part, re.IGNORECASE) or re.match(r"\s*(?:for|with)\b", rest, re.IGNORECASE))
            if not field and visit and visit.start() > m.start() and not _WANTED.search(part[:m.start()]):
                visit = None                            # "6 week follow up visit for iritis": today's visit
            if before_if:
                visit = None                            # "call if it hurts, we will see you in 1 day"; "sooner if it hurts, then in 6 months" still counts
            # the field itself may be just "1 week; 6 months for the field", but "2 weeks off contacts" is no visit
            alone = field and not going and _THEN.match(part) and re.match(r"\s*(?:$|[.;\n]|(?:for|with|and|or)\b)", rest, re.IGNORECASE)
            if not (visit or alone or going and bare) or _COURSE_BEFORE.search(part[:m.start()]) or _COURSE_AFTER.match(rest) or _NOT_FROM_TODAY.match(rest):
                continue
            going = n
            out += [n] if 0 < n <= 3660 else []
    return out


def return_days(follow_up: str | None, plan: str | None) -> list[int]:
    """The visits to put on the front desk's list, in days from the visit, nearest first. The follow-up field decides; the plan counts only
    when that field names no interval (the physician may have changed the field and left the plan's words). "Return tomorrow. Refer to cornea if not
    better in two days" is one visit: the days of that condition are left out when the return named right before it comes no later."""
    follow_up, plan = (settled(paper_words.without(x)) if x else x for x in (follow_up, plan))      # "work note for two days" is no visit in two days
    if (m := _THEN_REFER.search(plan or "")) and (1 if m[1].lower() == "tomorrow" else _days(m[1][3:])) <= _days(m[2]) <= 7:
        plan = plan[:m.end(1)]
    return _booked(follow_up, plan)


# "Call her with the pathology result in one week": a phone call, no visit; plan_lines.py asks who makes it. Only this whole wording: a visit that is lost is worse than one too many.
_NEWS = r"(?:with|about|regarding)(?: (?:the|her|his|their|all|final|and|of|on|results?|pathology|path|biopsy|cultures?|labs?|lab work|blood|tests?|mri|ct|scan|report|genetic))+"
_IN = r"(?:in|within) (?:about )?\w+(?: (?:to|or) \w+)?[ -](?:days?|weeks?|months?)\b"
_PHONE = re.compile(r"(?:^|(?<=[.;,\n:]))\s*(?:(?:plan|we|i|i'll|we'll|will|please|also|and|then|to|staff|office)\b\W*)*(?:call|phone|telephone|text|notify)(?: (?:back|her|him|them|the patient|patient|pt|mom|mother|dad|father|family))* "
                    rf"(?:{_NEWS} {_IN}|{_IN} {_NEWS})(?=\s*(?:[.;,\n]|$|and\b|then\b))", re.IGNORECASE)


# "Extend by two weeks", "a month longer", "same interval plus two weeks": more or less than last time, no visit in two weeks. Which one it is then is asked (same_again.py)
_MORE = r"(?:longer|more(?! or less)|further|sooner|earlier|shorter|less|later(?= than\b))"
_RELATIVE = re.compile(r"\b(?:extend|lengthen|stretch|increase|widen|shorten|reduce|decrease|push|cut|tighten|space|add|bump)\b(?: (?:out|up|her|him|them|it|the|his|their|next|return|treatment|injection|visits?|follow[- ]?up|interval|spacing|time|by|about|another|an additional|an extra))* "
                       + _N_UNIT + r"(?: (?:to|onto) (?:the |her |his )?(?:interval|follow[- ]?up|spacing))?|\b(?:interval|follow[- ]?up|same|usual|time)(?: \w+)? (?:plus|minus|and|or)? ?" + _N_UNIT + rf" {_MORE}\b|\b(?:interval|follow[- ]?up|same|usual) (?:plus|minus) " + _N_UNIT
                       + rf"|\b(?:go|out|see (?:her|him|them|you)|back|return|come back|plan|same|and|by|just|about)(?: (?:back|out|about))* " + _N_UNIT + rf" {_MORE}\b(?! (?:of|if|for|on|drops?))|\b(?:go|back|move) (?:up|out|down|back|off) by " + _N_UNIT + r"|\A\W*(?:about )?" + _N_UNIT + rf" {_MORE}\b(?: than (?:last time|before))?\W*\Z", re.IGNORECASE)
_NO_INTERVAL = re.compile(r"\b(?:taper\w*|steroids?|antibiotics?|course|shield|patch\w*|work|leave|sutures?|incision|drops?|ointment|dose|dosage|pressure|iop|exposure|screen|contacts?|lens(?:es)?|compress\w*)\b", re.IGNORECASE)


def _said_as_more(text: str) -> str:
    text = re.sub(r"\b(\d+|an?|one|two|three|four|five|six|eight|ten|twelve|few|couple of) (?:more|extra|additional) (?=(?:day|week|month|year))", r"\1 ", text.replace(", ", " "), flags=re.IGNORECASE)
    return _digits(re.sub(r"\b(?:an?|another) (?=(?:week|month|year)\b)", "1 ", text, flags=re.IGNORECASE))


_THAN = re.compile(_N_UNIT + r" (?:longer|sooner|earlier|shorter|later) than (?:last|before|usual|the last|normal|planned)\b", re.IGNORECASE)
_VERB = re.compile(r"(?:extend|lengthen|stretch|increase|widen|shorten|reduce|decrease|push|cut|tighten|space|add|bump)\b", re.IGNORECASE)
_AN_AMOUNT = re.compile(rf"\b(?:by|another|an additional|an extra)\b|{_MORE}\b|\b(?:to|onto) (?:the |her |his )?(?:interval|follow[- ]?up|spacing)\b", re.IGNORECASE)


def _amounts(part: str):
    """The places where a part of a sentence changes the interval of last time by an amount, in its own words (_said_as_more)."""
    if _NO_INTERVAL.search(part):
        return
    for m in [*_RELATIVE.finditer(part), *_THAN.finditer(part)]:
        if _VERB.match(m[0]) and not _AN_AMOUNT.search(m[0]):        # "Extend her 10 weeks", "push out 6 months", "add a 1 month follow-up" name the interval itself; "extend 2 weeks" does not
            n = _UNIT.search(m[0])
            if n and _days(n[0]) > (62 if "month" in n[0].lower() else 28) or re.match(r"add\b", m[0], re.IGNORECASE) and re.match(r"\s*(?:follow|f/?u|return|visit|recheck|appointment|check)", part[m.end():], re.IGNORECASE):
                continue
        yield m


def relative(part: str) -> bool:
    """Does this part of a sentence change the interval of last time by an amount, instead of naming one?"""
    return any(_amounts(_said_as_more(part)))


def _without_relative(text: str | None) -> str:
    out = []
    for x in re.split(r"([.;,\n]|\b(?:and|then)\b)", text or ""):
        said = _said_as_more(x)
        for m in sorted(_amounts(said), key=lambda m: -m.start()):       # "Extend by 2 weeks to 10 weeks": "Extend to 10 weeks"
            said, x = f"{said[:m.start()]} {(v := _VERB.match(m[0])) and v[0] or ''} {said[m.end():]}", ""
        out.append(x or said)
    return "".join(out)


def _booked(follow_up: str | None, plan: str | None) -> list[int]:
    day0 = dt.date(2000, 1, 1)
    follow_up, plan = (_without_relative(x) for x in (follow_up, plan))
    plan = _PHONE.sub(" ", plan)
    said = f"{follow_up or ''}\n{plan or ''}"
    mine = recall_due(spoken_interval(follow_up), day0)
    if scribe_review.AS_NEEDED.fullmatch(follow_up or "") and not scribe_review.names_a_visit(plan or ""):      # "only if it comes back": the plan's "should clear in 2 weeks" is no visit; any other interval may be
        plan = scribe_review.SHOULD_CLEAR.sub(" ", plan or "")
    first = mine or recall_due(plan, day0) or recall_due(next_unit(said), day0)
    days = {(d - day0).days for d in (first, next_day_return(said, day0)) if d}
    for n in named_visits(follow_up, field=True) if mine else named_visits(said):
        if not any(same_visit(n, d) for d in days):
            days.add(n)
    return sorted(days)
