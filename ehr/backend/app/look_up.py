"""The visit assistant, "ask in your own words": a question about this patient, answered with the entries of their own record. POST /encounters/{id}/look-up.

"Why did she stop timolol?" -> the line of the medication list with its day and its reason, and every signed note that names it. No AI: the words of the question are looked for in
everything signed or listed on this chart, together with what else they are called (Cosopt holds timolol; IOP is the pressure; SLT is a laser). The rules:
- It shows what is WRITTEN, with its day and its place, and concludes nothing: never yes or no, never a reason of its own, never "she never had it". Nothing found = "no entry holds these words".
- A box of a note is shown whole, never the one sentence that matched: a part of a plan loses its eye, its exception or its correction. A corrected note shows its corrections beside it.
- What it made of the question is said: a word read as another one, a word that no entry holds.
- It reads only. The question is neither stored nor logged. What was taken off the chart as a mistake is not searched.
"""
import datetime as dt
import difflib
import logging
import re
from dataclasses import dataclass, field
from itertools import permutations
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, cds, db, diagnoses, letters, logsafe, own_words, redness, test_results, told_meds
from . import main
from .look_up_names import SAME, THEMSELVES
from .told import MOST as MOST_TOLD, Sentence
from .main import _own_open_encounter, app, conn_for

log = logging.getLogger(__name__)
I = re.I
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
KINDS = {"fundus_photo": "Fundus photo", "oct_macula": "OCT of the macula", "oct_nerve": "OCT of the optic nerve", "visual_field": "Visual field test", "outside_report": "Outside report"}
PAIRS = [("va_sc", "Vision without correction"), ("va_cc", "Vision with correction"), ("iop", "Eye pressure"), ("refraction", "Glasses measurement"), *letters.EXAM]
WHOLE = [("eom", "Eye movements"), ("test_results", "Tests"), ("assessment_text", "Assessment"), ("plan_text", "Plan")]
MOST = {"chart": 12, "visits": 8}          # shown at once; how many more there are is said


# ---------- what a question looks for ----------

# a whole family of drugs asked for by its name -> cds.DRUGS' family, or names of our own
FAMILIES = [(re.compile(rf"\b(?:{a})\b", I), f) for a, f in (
    (r"(?:cortico)?steroids?(?: drops?)?|cortisone", ("corticosteroid",)), (r"beta[- ]?blockers?", ("beta blocker",)), (r"nsaids?|anti-?\s?inflammator(?:y|ies)", ("nsaid",)), (r"sulfa(?: drugs?)?", ("sulfa",)),
    (r"antibiotics?", ("aminoglycoside", "cephalosporin", "fluoroquinolone", "macrolide", "penicillin", "sulfa", "tetracycline")), (r"anti-?\s?virals?", ("acyclovir", "ganciclovir", "penciclovir")), (r"prostaglandins?(?: analogs?)?", ("latanoprost",)), (r"penicillins?|pcn", ("penicillin",)))]
FAMILY_WORDS = {"corticosteroid": r"(?:cortico)?steroids?", "beta blocker": r"beta[- ]?blockers?", "nsaid": r"nsaids?", "latanoprost": r"prostaglandins?|bimatoprost|lumigan|travoprost|travatan|tafluprost|zioptan|vyzulta",
                "fluoroquinolone": r"antibiotics?", "sulfa": r"sulfa", "acyclovir": r"anti-?virals?"}
# "right pressure", "left cataract": an eye, too. Taking one for an eye that is none does no harm: nothing is left out for its eye, the other one only stands below and says so
_EYE = [("OU", re.compile(r"\b(?:both eyes?|each eye|either eye|o\.?u\.?)(?!\w)", I)), ("OD", re.compile(r"\b(?:(?:(?:in|on|of|for) )?(?:the |her |his )?right(?: eye| side)?(?!\s+(?:now|away|after|before|when|at the time))|o\.?d\.?)(?!\w)", I)),
        ("OS", re.compile(r"\b(?:(?:(?:in|on|of|for) )?(?:the |her |his )?left(?: eye| side)?(?!\s+(?:without|before|the|after))|o\.?s\.?)(?!\w)", I))]
# words that ask and look for nothing by themselves
SMALL = set("""far apart a an the and or of in on at to for from with by about into over than as is are was were be been being am do does did done has have had having can could would should will shall may might must
    i me my we us our you your she he they her him them his hers their it its this that these those there here who whom whose what what's whats which when when's where why how hows if so then not no any some all every each ever never
    chart please tell show find look looking looked search give get got see saw seen know knew check open pull bring read list say says said ask asked asking talk talked mention mentioned mentions discuss discussed discussion write wrote written note notes noted record records recorded history hx file
    patient patients patient's pt eye eyes visit visits time times day days ago long many much often last latest previous prior recent recently most past earlier before after since until during first now current currently still yet again already
    use used using uses take takes taking took taken put try tried start started starting starts begin began begun stop stopped stopping stops quit discontinue discontinued off up out going go goes went gone come came happen happened happens change changed changes switch switched
    reason because due result results drug drugs drop drops medicine medicines medication medications med meds anything something nothing everything thing things else other another one ones problem problems issue issues treat treated treatment treatments therapy
    test tests testing exam exams scan scans finding findings doctor dr hey ok okay uh um er also just really actually ever been hello thanks thank make made kind sort like same new old think back doing done getting having gotten highest lowest regular regularly hi oh eg ie mr mrs mis vs per re go tx rx yr yrs mo mos wk wks st nd th added adding newest mg ml anyone anybody somebody someone next upcoming coming two three four five six seven eight nine ten average trend compared compare than latest exactly date dates together both happen situation year years month months week weeks once twice number total count counted""".split())
SOFT = [(re.compile(rf"\b(?:{a})\b", I), re.compile(rf"\b(?:{b})", I)) for a, b in (
    (r"stop\w*|quit|discontinu\w*|off|why", r"stop|discontinu|d/?c\b|held|off\b|instead"), (r"start\w*|beg[aiu]n\w*", r"start|began|begin|on the list since"), (r"chang\w*|switch\w*", r"chang|switch|instead|replac"),
    (r"next|coming back|come back|due", r"booked|return visit"))]
# asked for by no thing at all, only by its list: "what drops is she taking", "what did we do last time". Looked for in the names of the entries alone
LISTS = [(re.compile(rf"\b(?:{a})\b", I), re.compile(b)) for a, b in (
    (r"drops?|medic(?:ines?|ations?)|med(?:s| list)?|drugs?|prescriptions?|(?:what|which|anything)\b.*\b(?:is|are|was) (?:she|he|they|(?:the )?patient) (?:on|taking|using)|(?:does|did|do) (?:she|he|they|(?:the )?patient) (?:take|use)", r"^Medication list"),
    (r"problems?|diagnos(?:is|es)|conditions?|diseases?", r"^(?:Problem list|Assessment)"), (r"treat(?:ed|ments?)|therapy", r"^Treatment"),
    (r"tests?|testing|scans?|results?|imaging|pictures?|photos?", r"^(?:OCT|Fundus photo|Visual field test|Outside report|Tests)"),
    (r"last (?:time|visit|note|exam)|previous (?:visit|note|exam)|(?:visit|exam|eye|medical|ocular) (?:history|notes?)|history", r"^(?:Assessment|Plan)$"))]
MONTHS = {m: i % 12 + 1 for i, m in enumerate("january february march april may june july august september october november december jan feb mar apr may jun jul aug sep oct nov dec".split())} | {"sept": 9}
_M, _Y = r"(?:january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?", r"(?:19|20)\d\d"
_POINT = re.compile(rf"\b(?:{_M} \d{{1,2}}(?:st|nd|rd|th)?(?:,? {_Y})?|{_M}(?: of)?,? {_Y}|\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {_M}(?:,? {_Y})?|\d{{1,2}}/\d{{1,2}}/(?:19|20)?\d\d|\d{{1,2}}/{_Y}|{_Y}|(?:last|this) (?:year|month|week)|today|yesterday|{_M})(?![\w/])", I)
# "since", "up to", "prior to the end of": which side of the day is meant, and the words between that change nothing (or "end of", which does)
_BEFORE_IT = re.compile(r"(?:(?:\b(since|after|later than|before|prior to|earlier than|until|till|up to|up until|through|by|as of|starting(?: in)?|in|during|from|of|on|between|this|next|for)|([-–]))\s*)?((?:\b(?:the|last|about|around|approximately|early|mid|late|sometime|some time|in|summer of|spring of|fall of|winter of|(?:beginning|start|middle|end) of)\s+)*)$", I)
_ONWARDS = re.compile(r"\s*(?:onwards?|and (?:later|after|on|onwards?)|or (?:later|after))\b", I)
_AND = re.compile(r"\s*(?:and|to|through|until|till|[-–])\s*(?:the\s+)?(?:(?:early|mid|late|end of)\s+)?", I)
_COUNT = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {"a": 1, "couple of": 2, "few": 3}
_N = r"(?P<n>\d{1,2}|" + "|".join(sorted(_COUNT, key=len, reverse=True)) + ")"
_UNIT = {"day": 1, "week": 7, "month": 30.44, "year": 365.25}
_LAST_N = re.compile(rf"\b(?:(?:in|over|during|within|for|since) )?(?:the )?(?:last|past) (?:{_N} )?(?P<u>day|week|month|year)s?\b", I)
_YEAR_LONG = re.compile(r"\b(?:(?:in|over|during|within|for|throughout)\s+(?:the\s+)?last|the\s+(?:whole\s+)?last|(?:the\s+)?past)\s+year\b", I)      # twelve months back from today; "last year" alone is the one on the calendar
_AGO = re.compile(rf"\b(?:about |around |(?P<since>since (?:about |around )?|(?:less|fewer|not more|no more) than |within |under )|(?P<until>(?:more|longer) than |over |at least |before ))?(?:a )?{_N} (?P<u>day|week|month|year)s? ago\b", I)
_AHEAD = re.compile(r"\b(?:next|upcoming|coming (?:up|back|in)|come back|due|booked|scheduled|appointments?|will)\b", I)
_PAST = re.compile(r"\b(?:miss\w*|no[- ]?shows?|did|was|were|had|last|previous|cancel\w*)\b", I)
_HOW_MANY_BACK = re.compile(r"\b(last|past|previous|prior|latest|most recent|first|next)\s+(?:\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|few|couple(?: of)?|several)\s+(?=[a-z])", I)      # "last 3 visits": the newest stand first anyway, and a 3 is not looked for
_COMPARED = re.compile(r"\b(?:above|over|under|below|(?:more|less|higher|lower|greater|better|worse) than|at least|at most)\s+\d+(?:[./]\d+)?", I)


_VISIT = r"(?:last|previous|most recent) (?:visit|exam|time|appointment)"
_LAST_VISIT = re.compile(rf"\b(since|after|before) (?:(?:the|her|his|their) )?{_VISIT}\b|\b(?:(?:at|on|during|from|in) )?(?:(?:the|her|his|their) )?{_VISIT}(?=\s*(?:$|[?.,!]|(?:in|on|for|of) (?:the |her |his )?(?:right|left|both)|(?:right|left|both|o\.?[dsu])\b))", I)
_WORST = re.compile(r"\b(?:highest|lowest|ever|worst|best|maximum|peak|max|min|above|over|below|under|(?:higher|lower|more|less|better|worse) than|first|all|every)\b", I)


@dataclass
class Group:
    said: str
    rx: re.Pattern
    drugs: frozenset = frozenset()          # the ingredients a combined drop must hold, all of them
    title: bool = False                     # a whole list, by the name of its entries
    drug: bool = False                      # a drug or a family of drugs
    wide: re.Pattern | None = None          # the name of a family it belongs to: an allergy to sulfa is one to Bactrim, too


@dataclass
class Question:
    text: str
    groups: list = field(default_factory=list)
    read_as: list = field(default_factory=list)
    eye: str | None = None
    since: dt.date | None = None
    until: dt.date | None = None
    soft: list = field(default_factory=list)
    many: bool = False
    first: bool = False
    ahead: bool = False                     # about what is still to come
    takes: bool = False                     # "what is she taking for ...": the list of medicines belongs to the answer
    dropped: list = field(default_factory=list)      # "above 40": nothing here can apply it, and the page says so
    event: bool = False                     # "before the surgery": a stretch of time nobody here can measure


_NAME = {n: re.compile(rf"\b{re.escape(n)}\b".replace(r"\ ", r"\W+"), I) for n in cds.NAMES if len(n) > 3}


PARTS = {w for n in cds.NAMES for w in n.split() if len(n.split()) > 1}      # "carbonic" of "carbonic anhydrase inhibitor"


def _drug_rx(ingredients: frozenset, wide: bool = False) -> re.Pattern | None:
    """Every name under which these stand: generic and brand names, and the combined drops that hold them. `wide`: the names of whole families ("anti-VEGF" is no Avastin, but an allergy to sulfa counts)."""
    names = sorted((n for n, holds in cds.NAMES.items() if ingredients <= holds and len(n) > 3 and (len(holds) <= max(3, len(ingredients))) != wide), key=len, reverse=True)
    if wide:
        return re.compile(r"\b(?:" + "|".join(r"\W+".join(map(re.escape, n.split())) for n in names) + r")\b", I) if names else None
    both = [r"\W+(?:and )?".join(p) for p in permutations(map(re.escape, sorted(ingredients)))] if len(ingredients) == 2 else []      # "brimonidine-timolol"
    return re.compile(r"\b(?:" + "|".join([*both, *(r"\W+".join(map(re.escape, n.split())) for n in names)]) + r")\b", I)


def _any_name(ingredients: frozenset) -> re.Pattern:
    """Every name under which any of these drugs may stand."""
    names = sorted((n for n, holds in cds.NAMES.items() if ingredients & holds and len(n) > 3), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(r"\W+".join(map(re.escape, n.split())) for n in names) + r")\b", I)


def _family_rx(families: tuple) -> re.Pattern:
    names = sorted((n for n, holds in cds.NAMES.items() if len(n) > 3 and any(cds.DRUGS[i].families & set(families) for i in holds if i in cds.DRUGS)), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join([*(FAMILY_WORDS[f] for f in families if f in FAMILY_WORDS), *(r"\W+".join(map(re.escape, n.split())) for n in names)]) + r")\b", I)


def _stem(word: str) -> str:
    w = re.sub(r"(?:'s|s')$", "", word)
    for end in ("iness", "ingly", "ation", "ing", "ies", "ied", "ed", "es", "ly", "s", "e", "y"):
        if w.endswith(end) and len(w) - len(end) >= 4:
            return w[:-len(end)]
    return w


def _point(words: str, today: dt.date, how: str, ahead: bool, year: int | None = None) -> tuple[dt.date, dt.date] | None:
    """A day, a month or a year as (its first day, its last day). `year`: of the other end of "from March to June 2024"."""
    w = words.lower().replace(".", "")
    if w in ("today", "yesterday"):
        return (today - dt.timedelta(days=w == "yesterday"),) * 2
    if m := re.fullmatch(r"(last|this) (year|month|week)", w):
        last = m[1] == "last"
        if m[2] == "year":
            return dt.date(today.year - last, 1, 1), dt.date(today.year - last, 12, 31)
        if m[2] == "month":      # "last month" may be the one before this one, or the last thirty days: both are in it
            a = today.replace(day=1)
            return (a - dt.timedelta(days=1)).replace(day=1) if last else a, today
        return today - dt.timedelta(days=14 if last else today.weekday()), today
    num = [int(x) for x in re.findall(r"\d+", w)]
    name = next((MONTHS[x] for x in re.findall(r"[a-z]+", w) if x in MONTHS), None)
    said = next((n for n in num if n > 1900), None)
    rest = [n for n in num if n != said]
    year = said or year
    if "/" in w:
        if said is None:
            rest, year = rest[:2], 2000 + rest[2] if rest[2] <= (today.year % 100) + 2 else 1900 + rest[2]
        mon, day = rest[0], rest[1] if len(rest) > 1 else None
    else:
        mon, day = name, rest[0] if rest else None
    if mon is not None and year is None:
        this = (mon, day or 1) <= (today.month, today.day) if day else mon <= today.month
        year = today.year + (mon < today.month) if ahead else today.year - (not this or how == "last" and mon == today.month)      # "in March" is the last one there was, unless an appointment is asked for
    try:
        if day:
            return (dt.date(year, mon, day),) * 2
        a = dt.date(year, mon or 1, 1)
        return a, (dt.date(year + (mon == 12), mon % 12 + 1, 1) if mon else dt.date(year + 1, 1, 1)) - dt.timedelta(days=1)
    except (ValueError, TypeError):
        return None                                              # "20/2020" is a vision


def _period(q: Question, today: dt.date) -> str:
    """The days, months and years of the question, taken out of it."""
    t = q.text
    ahead = bool(_AHEAD.search(t)) and not _PAST.search(t)
    if m := _YEAR_LONG.search(t):
        q.since, q.until = today - dt.timedelta(days=365), today
        return t[:m.start()] + " " + t[m.end():]
    found = list(_POINT.finditer(t))
    for k, m in enumerate(found):
        b4 = _BEFORE_IT.search(t[:m.start()])
        how, between = (b4[1] or b4[2] or "").lower(), b4[3].lower()
        then = found[k + 1] if k + 1 < len(found) and _AND.fullmatch(t[m.end():found[k + 1].start()]) else None      # the other end of a stretch
        bare = re.fullmatch(_M, m[0], I)
        if re.fullmatch(r"oct \d{1,2}", m[0], I) or bare and not (how not in ("", "of", "on") or between or then) or m[0].lower() == "oct" and not (then or re.search(r"\d", t[m.end():m.end() + 5])) and (how not in ("since", "in", "before", "after") or re.search(r"\b(?:last|the)\b", between)):
            continue                                             # "may" and "march" are words as well, and "last OCT" is a scan
        year = next((int(y) for y in re.findall(_Y, then[0])), None) if then and not re.search(_Y, m[0]) else None
        p = _point(m[0], today, "last" if "last" in between else how, ahead, year)
        if not p:
            continue
        a, b = p
        start, end = b4.start(), m.end()
        if "end of" in between:
            a = b
        if "start of" in between or "beginning of" in between:
            b = a
        if then and how not in ("before", "prior to") and (r := _point(then[0], today, "", ahead, int(re.search(_Y, m[0])[0]) if re.search(_Y, m[0]) and not re.search(_Y, then[0]) else None)):
            q.since, q.until, end = min(a, r[0]), max(b, r[1]), then.end()
        elif w := _ONWARDS.match(t, end):
            q.since, end = a, w.end()
        elif how in ("since", "from", "as of", "starting", "starting in"):
            q.since = a
        elif how in ("after", "later than"):
            q.since = b + dt.timedelta(days=1)
        elif how in ("before", "prior to", "earlier than"):
            q.until = a - dt.timedelta(days=1)
        elif how in ("until", "till", "up to", "up until", "through", "by"):
            q.until = b
        else:
            q.since, q.until = None if re.search(r"\bbefore\b", t[:start], I) else p[0], None if re.search(r"\b(?:since|after)\b", t[:start], I) else p[1]      # "since her surgery in 2020"; "at the end of 2024": the page says from when to when, and nothing near it is lost
        return t[:start] + " " + t[end:]
    if m := _LAST_N.search(t):
        n = int(m["n"]) if (m["n"] or "").isdigit() else _COUNT.get((m["n"] or "").lower(), 0)
        u = m["u"].lower()
        q.since = today - dt.timedelta(days=round(n * _UNIT[u])) if n else (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1) if u == "month" else today - dt.timedelta(days={"day": 1, "week": 14, "year": 365}[u])
        q.until = today
    elif m := _AGO.search(t):                                     # nobody means the day: half as long to half as long again, and the page says from when to when
        n = (int(m["n"]) if m["n"].isdigit() else _COUNT[m["n"].lower()]) * _UNIT[m["u"].lower()]
        if m["until"]:
            q.until = today - dt.timedelta(days=round(n))
        else:
            q.since, q.until = today - dt.timedelta(days=round(n if m["since"] else n * 1.5)), None if m["since"] else today - dt.timedelta(days=round(n / 2))
    return t[:m.start()] + " " + t[m.end():] if m else t


def _medical(w: str) -> bool:
    return any(rx.fullmatch(w) for rx, _ in SAME) or any(rx.fullmatch(w) for _, rx, _ in diagnoses.CONCEPTS) or any(rx.fullmatch(w) for rx in test_results.RX.values()) or any(rx.fullmatch(w) for rx, _ in FAMILIES)


def _slip(a: str, b: str) -> bool:
    """At most two letters wrong, missing, too many or exchanged."""
    row, last = list(range(len(b) + 1)), None
    for i, x in enumerate(a, 1):
        before, last, row = last, row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(last[j] + 1, row[-1] + 1, last[j - 1] + (x != y)))
            if before and i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                row[j] = min(row[j], before[j - 2] + 1)
    return row[-1] <= (1 if len(a) < 7 else 2)


def _spelled(t: str, words: set[str], q: Question) -> str:
    """A misheard or mistyped word is read as the nearest word of this record, a drug or a word of eye care, and the page says so. An ordinary word means itself: "layer" is no laser."""
    known = own_words._ordinary() | PARTS

    def read(m):
        w = m[0].lower()
        if w in words or w in SMALL or w in known or w in THEMSELVES or cds.NAMES.get(w) or own_words._is_word(w, own_words._common()) or own_words._is_word(w, known) or _medical(w) or any(x.startswith(_stem(w)) for x in words):
            return m[0]
        for among in (words, cds.NAMES, known):
            for x in difflib.get_close_matches(w, [x for x in among if x[0] == w[0] and len(x) > 4], 3, 0.78):
                # never an ordinary word for one we do not know ("latex" is not "later"), unless its letters only changed places ("feild")
                if _slip(w, x) and (_medical(x) or among is cds.NAMES or sorted(x) == sorted(w) or not own_words._is_word(x, own_words._common())):
                    q.read_as.append({"said": m[0], "as": x})
                    return x
        return m[0]
    return re.sub(r"[A-Za-z]{5,}", read, t)


def understand(text: str, today: dt.date, words: set[str], last: dt.date | None = None) -> Question:
    """What to look for. `words`: all words of this record, so that a misheard or mistyped one is read as the word that stands there. `last`: the day of the last signed visit."""
    text = re.sub(r"[’‘]", "'", " ".join(text.split()))
    text = re.sub(r"\b(?:[A-Za-z] ){2,}[A-Za-z]\b", lambda m: m[0].replace(" ", ""), text)                    # "O C T"
    text = re.sub(r"\b((?!AT)[A-Z]{2,5}|oct|slt|hvf|iop|pvd|cai|yag|lpi|mri)s\b", r"\1", re.sub(r"\b(we|i|they|he|she|you) add\b", r"\1", text, flags=I))       # "OCTs"; an "add" alone is the one of the glasses
    q = Question(text)
    q.many, q.first = bool(re.search(r"\bhow (?:many|often)\b|\bnumber of\b", text, I)), bool(re.search(r"\b(?:first|begin\w*|began|originally|when\b.* start(?:ed)?)\b", text, I)) and not re.search(r"\b(?:last|latest|newest|recent)\b", text, I)
    q.ahead = bool(_AHEAD.search(text)) and not _PAST.search(text)
    q.takes = bool(re.search(r"\b(?:what|which)\b.*\b(?:taking|using|takes?|uses?|on|drops?|med(?:icine|ication)?s?)\b.*\bfor\b", text, I))
    q.soft = [b for a, b in SOFT if a.search(text)]
    t, visit = _period(q, today), None
    if last and q.since is None and q.until is None and (visit := _LAST_VISIT.search(t)):
        t = t[:visit.start()] + " " + t[visit.end():]
    t = _HOW_MANY_BACK.sub(r"\1 ", _spelled(t, words, q))
    q.dropped = [m[0] for m in _COMPARED.finditer(t)]
    t = _COMPARED.sub(" ", t)
    q.event = bool(re.search(r"\b(?:before|after|since|until|between)\b", t, I))
    for eye, rx in _EYE:
        if rx.search(re.sub(r",\s*right\s*\?", "?", t, flags=I)):
            q.eye = eye if q.eye is None else "OU"
            t = rx.sub(" ", t)
    taken: list[tuple[int, int, str, list, frozenset, bool]] = []

    def claim(a: int, b: int, rx, drugs=frozenset(), drug=False):
        """One stretch of words is one thing; two readings of the same words count as either. Whole words: "keratocon" is no word."""
        a, b = a - len(re.search(r"[A-Za-z]*$", t[:a])[0]), b + len(re.match(r"[A-Za-z]*", t[b:])[0])
        over = [x for x in taken if a < x[1] and x[0] < b]
        if same := next((x for x in over if x[:2] == (a, b)), None):
            same[3].append(rx)
        elif all(a <= x[0] and x[1] <= b for x in over):
            taken[:] = [*(x for x in taken if x not in over), (a, b, t[a:b], [rx], drugs, bool(drugs) or drug)]

    for rx, families in FAMILIES:
        if m := rx.search(t):
            claim(*m.span(), _family_rx(families), drug=True)
    for n in sorted(_NAME, key=len, reverse=True):
        for m in _NAME[n].finditer(t):
            claim(*m.span(), _drug_rx(cds.NAMES[n]), cds.NAMES[n])
    for name, rx in test_results.RX.items():
        for m in rx.finditer(t):
            if m.end() > m.start() and m[0].lower().strip() not in SMALL:
                claim(*m.span(), rx)
    for ask, find in SAME:
        for m in ask.finditer(t):
            if m[0].lower() not in SMALL:
                claim(*m.span(), find)
    for by_name, spoken, _ in diagnoses.CONCEPTS:      # last, and only for words nothing above knows: these lists put whole groups of diseases together
        for m in spoken.finditer(t):
            if (len(m[0]) > 2 or m[0].isupper()) and not re.search(r" me$", m[0], I) and not any(a < m.end() and m.start() < b for a, b, *_ in taken):
                claim(*m.span(), re.compile(f"(?:{spoken.pattern})|(?:{by_name.pattern})", I))
    for m in re.finditer(r"[A-Za-z][A-Za-z'/-]*[A-Za-z]|\d+(?:[./]\d+)*%?", t):
        if any(a < m.end() and m.start() < b for a, b, *_ in taken):
            continue
        w = m[0].lower()
        if w in SMALL or w.replace("'", "") in SMALL or len(w) < 2 or re.fullmatch(r"\w+n't|\w+'(?:ll|ve|re|d)", w):
            continue
        stem = _stem(w)
        # a short word is the whole word: "HIV" is not in "hives", an "ear" not in "early"
        claim(*m.span(), re.compile(rf"(?<![\w.]){re.escape(w)}(?![\w.]*\d)" if w[0].isdigit() else rf"\b{re.escape(w)}(?:'?s|es|ed|ing)?\b" if len(w) < 5 else rf"\b{re.escape(stem)}\w*", I))
    known = {}                                 # the same word twice is looked for once
    for _, _, said, rx, drugs, drug in sorted(taken, key=lambda x: x[0]):
        known.setdefault(said.strip().lower(), Group(said.strip(), rx[0] if len(rx) == 1 else re.compile("|".join(f"(?:{r.pattern})" for r in dict.fromkeys(rx)), I), drugs, drug=drug, wide=_drug_rx(drugs, True) if drugs else None))
    q.groups = list(known.values())
    if visit and (q.groups or visit[1]):      # "since the last visit": what was done there belongs to it, too
        how = (visit[1] or "").lower()
        q.since, q.until = (None, last - dt.timedelta(days=1)) if how == "before" else (last, None if how in ("since", "after") else last)
    if not q.groups and not (visit and visit[1]):
        for ask, title in LISTS:
            if m := ask.search(text):
                q.groups = [Group(m[0] if len(m[0]) < 20 else "medicines", title, title=True)]
                break
    return q


# ---------- what there is to look in ----------

@dataclass
class Entry:
    title: str
    text: str
    on: dt.date | None = None               # the day it is about
    until: dt.date | None = None            # a medicine: to the day it was stopped; None beside `lasts`: still
    eye: str | None = None
    lasts: bool = False                     # it goes on from `on`
    side: str | None = None                 # the eye that only its words name
    visit: UUID | None = None
    marks: list = field(default_factory=list)


def _on(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _day(x) -> dt.date | None:
    return x.date() if isinstance(x, dt.datetime) else x      # the database answers in the clinic's time zone


def _of_visit(v: dict, notes: list[dict], chart: dict) -> tuple[list[Entry], list[dict]]:
    """The boxes of one signed visit, each whole, and its corrections."""
    on, vid = v["date_of_service"], v["encounter_id"]
    one = lambda title, text, eye=None: Entry(title, " ".join(str(text).split()), on, eye=eye, visit=vid)      # noqa: E731
    out = [one("Reason for the visit", v["chief_complaint"])] if v["chief_complaint"] else []
    signed = [n for n in notes if n["kind"] == "signed"]
    c = signed[-1]["content"] if signed else {}
    f, kept = c.get("findings") or {}, c.get("unchanged") or {}
    said = lambda k: f"{f[k]} (unchanged since {_on(dt.date.fromisoformat(kept[k]))})" if kept.get(k) else f[k]      # noqa: E731
    for k, label in PAIRS:
        out += [one(label, said(f"{k}_{side}"), eye) for side, eye in (("od", "OD"), ("os", "OS")) if f.get(f"{k}_{side}") not in (None, "")]
    out += [one(label, said(k)) for k, label in WHOLE if f.get(k)]
    bill = c.get("billing") or {}
    out += [one("Diagnosis", f"{d.get('description') or 'Diagnosis'} ({d.get('code')})", d.get("eye")) for d in bill.get("icd10_codes") or []]
    out += [one("Code of the visit", f"{p.get('description') or ''} ({p.get('code')})".strip()) for p in (bill.get("procedures") or []) + (bill.get("diagnostics") or [])]
    out += [one("Refill ordered" if m.get("refill") else "Prescribed", ", ".join(x for x in (m.get("name"), m.get("sig")) if x), m.get("eye")) for m in c.get("medications") or []]
    out += [one("Ordered", o["title"], o.get("eye")) for o in c.get("orders") or [] if o.get("title")]
    out += [one("Next visit", c["follow_up"])] if c.get("follow_up") else []
    fixes = [{"on": _day(n["created_at"]), "text": str(n["content"].get("text") or "")} for n in sorted(notes, key=lambda n: n["version"]) if n["kind"] == "amendment" and n["content"].get("text")]
    fixes += [{"on": _day(n["created_at"]), "text": f"The codes of the bill were changed later to {', '.join(map(str, n['content']['billing_codes']))}"} for n in notes if n["kind"] == "amendment" and n["content"].get("billing_codes")]
    # the note stays as it was signed when an entry of it is taken off the chart as a mistake; so that has to stand beside it
    mine = lambda rows, wrong: [x for x in rows if x.get("encounter_id") == vid and wrong(x)]      # noqa: E731
    for name, rows, at in (("problem list", mine(chart["problems"], lambda p: p["status"] == "mistake"), "ended_at"), ("list of treatments", mine(chart["treatments"], lambda t: t.get("removed_at")), "removed_at"),
                           ("medication list", mine(chart["medications"], lambda m: m.get("mistake")), "stopped_at")):
        fixes += [{"on": _day(x.get(at)) or on, "text": f"Taken off the {name} as a mistake: {x.get('description') or x['name']}{', ' + EYES[x['eye']] if EYES.get(x.get('eye'), '') not in str(x.get('description')) else ''}"} for x in rows]
    return out, sorted(fixes, key=lambda f: (str(f["on"]), f["text"]))


def ended(r: dict) -> str:
    """Behind a glasses prescription that must not be used any more: why."""
    state = (r.get("standing") or {}).get("state")
    return "" if state is None else f". Not to be used any more: {dict(newer='a newer one was written', held='the note was corrected later', expired='expired', again='the eyes were measured again later').get(state, state)}"


def _of_chart(chart: dict, today: dt.date) -> list[Entry]:
    """The lists of the chart: medicines, problems, allergies, treatments, scans, calls, orders, bookings."""
    out, visits = [], {v["encounter_id"]: v["date_of_service"] for v in chart["encounters"]}
    of = lambda x, key="encounter_id": visits.get(x.get(key))      # noqa: E731
    changed = {str(m["med_id"]): m["name"] for m in chart["medications"]}
    for m in chart["medications"]:
        if m.get("mistake"):
            continue
        since, off = of(m) or _day(m["recorded_at"]), None
        text = f"{m['name']}{', ' + m['sig'] if m['sig'] else ''}. On the list since {_on(since)}"
        if m["status"] != "active":
            off = of(m, "stopped_encounter") or _day(m["stopped_at"])
            text += f". {'Changed' if m.get('replaced_by') else 'Stopped'}{f' on {_on(off)}' if off else ''}"
            text += f" to {changed[str(m['replaced_by'])]}" if str(m.get("replaced_by")) in changed else ""
            text += f": {m['stopped_reason']}" if m.get("stopped_reason") else ""
        elif said := told_meds.used(m):
            text += f". {said}"
        out.append(Entry("Medication list" if m["status"] == "active" else "Medication list, not taken any more", text, since, off, m["eye"], lasts=True))
    for p in chart["problems"]:
        if p["status"] == "mistake":
            continue
        since, off = of(p) or _day(p["recorded_at"]), None if p["status"] == "active" else _day(p.get("ended_at"))
        out.append(Entry("Problem list" if p["status"] == "active" else "Problem list, over", f"{p['description']}{' (' + p['code'] + ')' if p['code'] else ''}. On the list since {_on(since)}"
                         + (f". Ended{f' on {_on(off)}' if off else ''}{': ' + p['ended_reason'] if p.get('ended_reason') else ''}" if p["status"] != "active" else ""), since, off, p["eye"], lasts=True))
    for a in chart["allergies"]:
        more = ", ".join(x for x in (a["reaction"], a["severity"]) if x)
        out.append(Entry("Allergy", f"{a['substance']}{': ' + more if more else ''}. On the list since {_on(_day(a['recorded_at']))}", _day(a["recorded_at"]), lasts=True))
    for t in chart["treatments"]:
        if not t.get("removed_at"):
            out.append(Entry("Treatment", ". ".join(x for x in (f"{t['name']}{': ' + t['drug'] if t['drug'] else ''}", t["note"]) if x), t["done_on"], eye=t["eye"]))
    for s in chart["imaging"]:
        if s.get("no_images_left"):          # all taken off: whose they were, and what the words were about, nobody can see any more
            continue
        on = _day(s.get("study_local") or s.get("study_at")) or of(s) or _day(s["created_at"])
        read = s.get("interpretation")
        words = "No picture stored" if not read and s.get("has_images") is False else "Not read yet" if not read else f"Read before its pictures changed: {read}" if s.get("read_outdated_at") else f"Read: {read}"
        out.append(Entry(KINDS.get(s["kind"], s["kind"].replace("_", " ")), ". ".join(x for x in (s.get("description"), words) if x), on, eye=s.get("eye")))
    for c in chart["calls"]:
        said = [a["words"] for a in c["answers"] if a["words"]]
        if not any(a["answer"] == "mistake" for a in c["answers"]):
            out.append(Entry("Reason of a booking" if c.get("appointment_id") else "Phone call", f"{c['said']}{'. Answered: ' + '; '.join(said) if said else ''}", _day(c["taken_at"])))
    out += [Entry("Said at a visit, the medication list is not checked yet", words, day) for day, words in told_meds.unchecked(chart["tasks"])]
    for t in chart["tasks"]:      # what became of an order often stands here only
        if t["kind"] in ("order", "referral") and t["status"] != "open" and t.get("resolution") and not t["resolution"].startswith("out of date: "):
            out.append(Entry("Order" if t["kind"] == "order" else "Referral", f"{t['title']}: {'done' if t['status'] == 'done' else 'not done'}, {t['resolution']}", _day(t["done_at"]), eye=t.get("eye")))
    for a in chart["appointments"]:
        day, why = _day(a["starts_at"]), f": {a['reason']}" if a["reason"] else ""
        if a["status"] == "scheduled" and day >= today:
            out.append(Entry("Booked visit", f"{_on(day)}{why}", day))
        elif a["status"] == "cancelled":
            out.append(Entry("Cancelled appointment", f"{_on(day)}{why}", day))
        elif a["status"] in ("no-show", "left"):
            out.append(Entry("Missed appointment (no-show)" if a["status"] == "no-show" else "Left without being seen", f"{_on(day)}{why}", day))
    newest = set()
    for t in chart.get("targets") or []:      # newest first
        out.append(Entry("Target pressure" if t["eye"] not in newest else "Target pressure, not any more", f"{t['mmhg']} mmHg" if t["mmhg"] else "none any more", _day(t["set_at"]), eye=t["eye"]))
        newest.add(t["eye"])
    for r in chart.get("prescriptions") or []:
        if r["standing"]["state"] != "unsigned" if r.get("standing") else True:
            numbers = "; ".join(f"{EYES[e]} {', '.join(f'{k} {x}' for k, x in (r[e.lower()] or {}).items())}" for e in ("OD", "OS"))
            out.append(Entry("Glasses prescription" if r["kind"] == "glasses" else "Contact lens prescription", numbers + ended(r), _day(r["created_at"])))
    for n in chart.get("next_time") or []:
        out.append(Entry("Note for the next visit" + (", done" if n["ended_on"] else ""), n["words"] + (f". Done on {_on(_day(n['ended_on']))}" if n["ended_on"] else ""), _day(n["said_on"])))
    for r in chart["recalls"]:
        if r["status"] == "due":
            out.append(Entry("Return visit, not booked", f"due {_on(r['due_on'])}{': ' + r['reason'] if r['reason'] else ''}", r["due_on"]))
    for e in out:      # bookings and calls name the eye in their words only
        if e.eye is None:
            sides = {k for k, rx in (("OD", r"\bright (?:eye|side)\b|\bO\.?D\b"), ("OS", r"\bleft (?:eye|side)\b|\bO\.?S\b"), ("OU", r"\bboth\b|\bOU\b")) if re.search(rx, e.text)}
            e.side = sides.pop() if len(sides) == 1 and e.title.startswith(("Booked", "Missed", "Cancelled", "Reason", "Phone", "Return", "Left")) else None
    return out


# ---------- the search ----------

def _hits(q: Question, e: Entry) -> set[int]:
    """Which of the things asked for stand in this entry. Marks the words in its text."""
    e.marks, found = [], set()
    dates = re.sub(r"\bOct(?= \d{1,2}\b)", "   ", e.text)      # "Oct 3" is no OCT
    text = dates if re.search(r"allerg|reaction", e.title, I) else redness.without(dates)
    title = "" if e.title.startswith("Missed") and not any("miss" in g.said.lower() or "show" in g.said.lower() for g in q.groups) else e.title      # "her next appointment" is none she missed
    for k, g in enumerate(q.groups):
        body = dates if re.match(r"red", g.said, I) else text
        spans = [] if g.title else [m.span() for rx in (g.rx, g.wide if e.title == "Allergy" else None) if rx for m in rx.finditer(body) if m.end() > m.start()]
        if spans or g.rx.search(title):
            found.add(k)
            e.marks += spans
    merged = []
    for a, b in sorted(e.marks):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    e.marks = merged
    return found


def _in_period(q: Question, e: Entry) -> bool:
    if q.since is None and q.until is None:
        return True
    if e.on is None:
        return False
    end = (e.until or dt.date.max) if e.lasts else e.on
    return (q.until is None or e.on <= q.until) and (q.since is None or end >= q.since)


def _began_or_ended(q: Question, e: Entry) -> bool:
    """"What happened in 2024?": what lasted all year through did not happen in it."""
    return any(d and (q.since is None or d >= q.since) and (q.until is None or d <= q.until) for d in (e.on, e.until))


def _other(q: Question, e: Entry) -> bool:
    return q.eye in ("OD", "OS") and (e.eye or e.side) in ("OD", "OS") and (e.eye or e.side) != q.eye


def _far(q: Question, e: Entry) -> int:
    """The eye that was asked for, then what names no eye, then the other one."""
    return 2 if _other(q, e) else int(q.eye in ("OD", "OS") and (e.eye or e.side) not in EYES)


def _out(q: Question, e: Entry) -> dict:
    return {"on": str(e.on) if e.on else None, "title": e.title + (f", {EYES[e.eye]}" if e.eye in EYES else ""), "text": e.text, "marks": e.marks, "other": _other(q, e)}


def search(question: str, chart: dict, today: dt.date) -> dict:
    """`chart`: the rows of main._chart, already read. Pure. `short`: the answer itself in one line or a few, when the rows surely hold it (short_answer.py)."""
    from . import short_answer
    question = short_answer.meant(question)
    out = _found(question, chart, today)
    try:
        short = short_answer.answer(question, chart, today, out)
    except Exception as exc:                 # a fault in the line on top must never cost the entries
        log.error("short answer: %s", logsafe.error(exc))
        short = None
    return out | {"short": short}


def _found(question: str, chart: dict, today: dt.date) -> dict:
    """`worked`: what could be worked out of this patient's measurements (worked_out.py), above the entries."""
    out = _entries(question, chart, today)
    from . import exam_beside, kinds, may_have, since, story, who, worked_out          # they read over_time, and that one reads this module
    alone = {"looked_for": [], "dropped": [], "missing": [], "period": None, "chart": [], "visits": [], "count": None, "apart": False, "partly": 0, "more": {"chart": 0, "visits": 0}}
    if one := {k: x for k, f in (("story", story), ("who", who)) if (x := f.answer(question, chart, today))}:      # a question of its own: no entry is looked for
        return out | alone | one | {"read_as": []}
    if n := _last_visits(question):
        return out | alone | {"read_as": []} | _newest(n, chart)
    if beside := exam_beside.answer(question, chart):      # what was described last, for the page to lay beside today's note
        return out | alone | {"read_as": [], "beside": beside}
    question = exam_beside.as_visit(question) or question
    if listed := kinds.answer(question, chart, today):      # every row of that kind; below it what the notes say in these words
        return out | {"kind": listed}
    text = question
    for r in out["read_as"]:
        text = re.sub(rf"\b{re.escape(r['said'])}\b", r["as"], text)
    q = Question(re.sub(r"\s+", " ", re.sub(r"[’‘]", "'", text)).strip())
    whole, text, eyes = q.text, _period(q, today), set()
    named = {k for k, rx in _EYE if rx.search(whole)}
    if one := since.answer(whole, text, q.since, q.until, named, chart, today):
        period = one.pop("period")
        asked = {"beside": exam_beside.then(chart, None, set() if "OU" in named else named, asked[0] == "mine")} if (asked := since.understand(whole)) in (("last", None), ("mine", None)) else {}
        return out | (alone | {"period": period} if one["last"] or not period else {}) | {"since": one} | asked      # below a stretch of time: the notes of its visits, in their own words
    if q.since is None and q.until is None and (may := may_have.answer(text, chart, today)):      # "could she have Eylea in 2019?" is another question
        # below it every entry that names the drug or its kind; several rows have a button each
        group = may.pop("group")
        entries = _entries("", chart, today, group) if group else out | {"looked_for": [], "chart": [], "visits": [], "count": None, "apart": False, "partly": 0, "more": {"chart": 0, "visits": 0}}
        entries.pop("all", None)
        return entries | {"may": may, "read_as": out["read_as"], "dropped": [], "missing": [], "period": None}
    for eye, rx in _EYE:
        if rx.search(text):
            q.eye, text = eye if q.eye is None else "OU", rx.sub(" ", text)
            eyes.add(eye)
    asked = worked_out.understand(text)
    if len(eyes) > 1 and asked and asked.form == "around":
        return out                            # the pressure of one eye after a laser in the other: only the entries
    if worked := worked_out.work_out(text, q.eye, q.since, q.until, chart, today):
        out |= {"worked": worked, "dropped": [], "missing": []}      # every word was understood
    elif q.since is None and q.until is None and not out["chart"] and not out["visits"] and not out["count"]:
        out |= {"at_hand": kinds.at_hand(chart)}      # these words stand nowhere: the lists as they are, instead of nothing
    return out


_VISITS = re.compile(r"(?:(?:(?:an? |the |quick |short |brief )*(?:summary|overview|recap) of|summari[sz]e|recap|sum up|go over|go through|walk me through|review|show(?: me)?|open|pull up|read(?: me)?|what happened (?:at|in|during)) )?(?:the |her |his |their )*(?:last|past|previous|most recent) "
                     r"(?:(?P<n>\d{1,2}|two|three|four|five|six|seven|eight) )?(?:signed )?(?P<v>visits?|notes?|visit notes?|exams?)", I)


def _last_visits(question: str) -> int | None:
    """How many of the newest visits are asked for as they are ("summarize the last three visits"), or None."""
    m = _VISITS.fullmatch(re.sub(r"^(?:(?:please|can you|could you|just|give me|let me see)\b[ ,]*)+|[ ,]*\bplease$", "", re.sub(r"[?.!\s]+$", "", " ".join(question.split())), flags=I).strip())
    if not m:
        return None
    return (int(m["n"]) if m["n"].isdigit() else _COUNT[m["n"].lower()]) if m["n"] else 3 if m["v"].lower().endswith("s") else 1


def _newest(n: int, chart: dict) -> dict:
    """The newest signed visits, each with its reason, its numbers, its tests, its whole assessment and plan and what was corrected later. The exam boxes are left out, and the page says so."""
    signed = sorted((v for v in chart["encounters"] if v["status"] in ("signed", "billed")), key=lambda v: v["date_of_service"], reverse=True)
    q, out, left = Question(""), [], {label for _k, label in letters.EXAM} | {"Eye movements"}
    given = lambda v: sorted((t for t in chart["treatments"] if not t.get("removed_at") and t["done_on"] == v["date_of_service"] and t.get("encounter_id") in (None, v["encounter_id"])), key=lambda t: (t["name"], str(t["drug"]), str(t["eye"]), str(t["note"])))      # noqa: E731  # its drug stands nowhere else
    told: set = set()                       # one typed in by hand belongs to no visit: with two on that day it stands once
    for v in signed[:max(1, min(n, MOST["visits"]))]:
        mine = [t for t in given(v) if id(t) not in told]
        told |= {id(t) for t in mine}
        lines, fixes = _of_visit(v, [x for x in chart["notes"] if x["encounter_id"] == v["encounter_id"]], chart)
        out.append({"on": str(v["date_of_service"]), "encounter_id": str(v["encounter_id"]), "lines": [_out(q, e) for e in [x for x in lines if x.title not in left] + [Entry("Treatment", ". ".join(x for x in (f"{t['name']}{': ' + t['drug'] if t['drug'] else ''}", t["note"]) if x), t["done_on"], eye=t["eye"]) for t in mine]], "corrections": [{"on": str(f["on"]), "text": " ".join(f["text"].split()), "marks": []} for f in fixes]})
    return {"visits": out, "last": {"asked": n, "of": len(signed)}}


def _entries(question: str, chart: dict, today: dt.date, group: Group | None = None) -> dict:
    """group: look for this and for nothing else (may_have.py)."""
    seen = {v["encounter_id"]: v for v in chart["encounters"]}
    by: dict = {}
    for n in chart["notes"]:
        by.setdefault(n["encounter_id"], []).append(n)
    signed = sorted((v for v in seen.values() if v["status"] in ("signed", "billed")), key=lambda v: v["date_of_service"], reverse=True)
    visits = [(v, *_of_visit(v, by.get(v["encounter_id"], []), chart)) for v in signed]
    lists = _of_chart(chart, today)
    everything = [*lists, *(e for _, es, _ in visits for e in es)]
    vocabulary = {w for e in everything for w in re.findall(r"[a-z]{4,}", f"{e.title} {e.text}".lower())} | {w for _, _, fixes in visits for x in fixes for w in re.findall(r"[a-z]{4,}", x["text"].lower())}
    q = Question(question, [group]) if group else understand(question, today, vocabulary, signed[0]["date_of_service"] if signed else None)
    dated = q.since is not None or q.until is not None
    out = {"read_as": q.read_as, "looked_for": [g.said for g in q.groups], "period": [str(q.since) if q.since else None, str(q.until) if q.until else None] if dated else None, "missing": [], "chart": [], "visits": [], "more": {"chart": 0, "visits": 0}, "partly": 0, "dropped": q.dropped,
           "count": None, "worked": None, "searched": {"visits": len(signed), "since": str(signed[-1]["date_of_service"]) if signed else None, "unsigned": sorted(str(v["date_of_service"]) for v in seen.values() if v["status"] in ("queued", "in-progress") and v["date_of_service"] < today)}}
    if group:
        out["all"] = []
    if q.many and re.search(r"\bvisits?\b|\btimes\b.*\b(?:seen|see|here|come|came|been)\b", question, I) and not any(not g.title for g in q.groups):
        n = [v["date_of_service"] for v in signed if (q.since is None or v["date_of_service"] >= q.since) and (q.until is None or v["date_of_service"] <= q.until)]
        out["count"] = f"{len(n)} signed visit{'' if len(n) == 1 else 's'}{f': the first on {_on(min(n))}, the last on {_on(max(n))}' if len(n) > 1 else f', on {_on(n[0])}' if n else ''}."
    if not q.groups and not dated:
        return out
    if not group and not re.search(r"cancel", question, I):
        lists = [e for e in lists if not e.title.startswith("Cancelled")]
    listed = [(e, _hits(q, e)) for e in lists if _in_period(q, e) and (q.groups or _began_or_ended(q, e))]
    noted = []
    for v, es, fixes in visits:
        es = [e for e in es if _in_period(q, e)]
        if es:
            fixed = [Entry("Correction", " ".join(x["text"].split()), x["on"], visit=v["encounter_id"]) for x in fixes]
            noted.append((v, [(e, _hits(q, e)) for e in es], [(e, _hits(q, e)) for e in fixed]))
    # everything in one entry, else in one visit, else as much of it as any entry holds; what no entry holds is named
    want = set(range(len(q.groups)))
    exists = set().union(*(h for _, h in listed), *(h for _, es, fx in noted for _, h in (*es, *fx))) if listed or noted else set()
    out["missing"] = [q.groups[k].said for k in sorted(want - exists)]
    goal = want & exists
    if q.groups and not goal:
        return out
    # a drug that is named: its lines of the lists always, also when a visit alone holds all of the words. Without them a stopped one looked as if it went on
    drugs = {k for k in goal if q.groups[k].drug}
    whole = [(e, h) for e, h in listed if goal <= h or h & drugs and e.title.startswith(("Medication list", "Allergy")) or q.takes and e.title == "Medication list"]
    pages = []
    for v, es, fx in noted:
        rows = [(e, h) for e, h in es if goal <= h] if q.groups else [(e, h) for e, h in es if e.title in ("Reason for the visit", "Assessment", "Plan")]
        mine = [e for e, h in fx if goal <= h] if q.groups else []
        if not rows and not mine and len(goal) > 1 and goal <= set().union(*(h for _, h in (*es, *fx))):
            rows = [(e, h) for e, h in es if h & goal]
        if rows or mine:
            pages.append((v, [e for e, _ in rows], [e for e, _ in fx]))
    if not pages and not any(goal <= h for _, h in whole) and len(goal) > 1:      # never together: each by itself
        out["apart"] = True
        whole = [(e, h) for e, h in listed if h or q.takes and e.title == "Medication list"]
        pages = [(v, [e for e, h in es if h], [e for e, _ in fx]) for v, es, fx in noted if any(h for _, h in (*es, *fx))]
    soft = lambda e: any(b.search(f"{e.title} {e.text}") for b in q.soft)      # noqa: E731
    # what is still to come: the nearest day first when it is asked for, else below everything that has been
    order = lambda d: ((0, d.toordinal()) if d and d >= today else (1, -(d or dt.date.min).toordinal())) if q.ahead else (1 if d and d > today else 0, (d or dt.date.min).toordinal() * (1 if q.first else -1))      # noqa: E731
    rows = sorted((e for e, _ in whole), key=lambda e: (bool(group) and e.title == "Treatment", _far(q, e), q.groups[0].title and e.until is not None if q.groups else False, not soft(e), order(e.until or e.on), e.title, e.text, e.eye or ""))
    pages = [(v, sorted(es, key=lambda e: _far(q, e)), fx) for v, es, fx in pages]
    pages.sort(key=lambda p: (all(_other(q, e) for e in p[1]) if p[1] else False, order(p[0]["date_of_service"])))
    if q.many and q.groups and not q.dropped and not out["count"] and not out["missing"] and not out.get("apart") and not q.event:
        holds = {id(e) for e, h in whole if goal <= h}
        given = [e for e in rows if e.title == "Treatment" and id(e) in holds]
        if given:
            n = {eye: sum(e.eye == eye for e in given) for eye in ("OD", "OS")}
            rest = len(given) - n["OD"] - n["OS"]
            out["count"] = f"{len(given)} on the list of treatments: right eye {n['OD']}, left eye {n['OS']}{f', no eye recorded {rest}' if rest else ''}. The first on {_on(min(e.on for e in given))}, the last on {_on(max(e.on for e in given))}."
    most = 60 if _WORST.search(question) else MOST["visits"]      # "was it ever above 40": the one that counts may be the oldest
    out["chart"] = [_out(q, e) for e in rows[:MOST["chart"]]]
    if group:
        out["all"] = [e.title for e in rows]      # for may_have._named: the page shows the first of them, and 30 injections must not hide a call
    out["visits"] = [{"on": str(v["date_of_service"]), "encounter_id": str(v["encounter_id"]), "lines": [_out(q, e) for e in es], "corrections": [{"on": str(e.on), "text": e.text, "marks": e.marks} for e in fx]} for v, es, fx in pages[:most]]
    shown = {id(e) for e, _ in whole} | {id(v) for v, _, _ in pages}
    out["partly"] = 0 if len(goal) < 2 else sum(1 for e, h in listed if h and id(e) not in shown) + sum(1 for v, es, _ in noted if any(h for _, h in es) and id(v) not in shown)
    out["more"] = {"chart": max(0, len(rows) - MOST["chart"]), "visits": max(0, len(pages) - most)}
    return out


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=300)


class AskHere(Ask):
    """Asked in a visit: with what was said there so far. An allergy or a disease told a minute ago counts before a prescription (may_have.py)."""
    transcript: str = Field("", max_length=100_000)
    told: list[Sentence] = Field([], max_length=MOST_TOLD)


SECTIONS = ("encounters", "asked", "notes", "medications", "problems", "allergies", "treatments", "imaging", "calls", "tasks", "appointments", "recalls", "prescriptions", "next_time")


@app.post("/encounters/{encounter_id}/look-up")
def look_up(encounter_id: UUID, body: AskHere, user=Depends(auth.require_role("provider")), conn=conn_for):
    """Reads only. A person asks, so every record that was looked through is in the access log each time."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    return of_patient(conn, e["patient_id"], e["dob"], user, body, main.said_today(conn, e, body.transcript, body.told))


def of_patient(conn, pid, dob, user, body: Ask, said: str = "") -> dict:
    """The same answer in a visit and beside it (ask_chart.py): it comes from the patient's record, never from the visit that is open. Only the check of a drug also reads what was `said` there today."""
    sections = main._chart(conn, pid)
    targets = audit.read(conn, "iop_targets", conn.execute("SELECT * FROM iop_targets WHERE patient_id = %s ORDER BY set_at DESC, eye", (pid,)).fetchall(), "target_id")
    more = {}
    from . import who
    if who.understand(body.question):      # these are read, and logged, only when somebody asks for them
        p = conn.execute("SELECT * FROM patients WHERE patient_id = %s", (pid,)).fetchone()
        audit.read(conn, "patients", [p], "patient_id")
        came = conn.execute("SELECT min(b.brought_at)::date AS on FROM bring_overs b JOIN brought_rows r USING (bring_id) WHERE r.chart = %s AND r.tab = 'patients' AND r.made", (pid,)).fetchone()
        more = {"brought": came["on"], "patient": {k: p[k] for k in who.PATIENT}, "eligibility": sections["eligibility"](),
                "doctors": {str(u["user_id"]): u["full_name"] for u in conn.execute("SELECT user_id, full_name FROM users WHERE user_id IN (SELECT provider_id FROM encounters WHERE patient_id = %s)", (pid,))}}
    off = audit.read(conn, "allergies", conn.execute("SELECT * FROM allergies WHERE patient_id = %s AND removed_at IS NOT NULL ORDER BY removed_at DESC, substance", (pid,)).fetchall(), "allergy_id")
    return search(body.question, {**more, **{k: sections[k]() for k in SECTIONS}, "allergies_off": off, "me": user["sub"], "targets": targets, "born": dob, "said": said}, db.today(conn))
