"""Dictated into the wrong chart (migration 063): the words speak plainly of somebody else than the patient whose chart is open.

  POST /encounters/{id}/whose        what in these words speaks against this chart (mostly nothing). Text rules only: no AI, nothing is stored
  POST /encounters/{id}/move-words   {"text"}: the physician's own open visits these words could belong to, and what they entered on this chart today
  POST /encounters/{id}/move         the words go to one of them, whole or from a sentence on, and are gone here; a note already made of them is not shown here again

A wrong alarm is worse than a missed one. So only whole known wordings count, and only three things about a person: a name behind "this is", "next patient", "Mrs. X is
here for"; an age behind "she is a", "this ... year old man"; a birthday. He or she alone is never a reason. Doctors, relatives, former names and names that merely
sound like the patient's are nobody else. To notice more add a whole form, never relax one.
Nothing is moved, and nobody is said to be wrong, without the physician's press. "Yes, this is Otto" is remembered for that visit, for exactly what was said.
"""
import datetime as dt
import difflib
import functools
import hashlib
import re
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, own_words, patients, physician_drafts as pd, spoken_words
from .main import _own_open_encounter, app, chart_lists, conn_for

I = re.I
DAYS_OFF = 5                     # years between the age said and the chart's: less may be a slip, or last year's age read out

_TITLE = r"(?:mr|mrs|ms|miss|mister|missus)"
_DOT = re.compile(r"\b(mrs?|ms|dr|jr|sr|st|prof|[A-Z]|d\.?o\.?b|yr|y\.?o)\.(?=\s)", I)       # "Mrs. Garcia" is one sentence
_FILL = r"(?i:(?:ok|okay|all right|alright|right|so|now|and|then|well|hello|hi|good (?:morning|afternoon)|um|uh|sorry|today)\b[\s,.!:–-]*)*"
_PARTICLE = r"(?:de|del|de la|de los|la|le|van|van der|van den|von|der|bin|al|el|dos|da|di|du|st|mc|mac|o)"
_NAME = r"[A-ZÀ-ÖØ-Þ][\w'’-]*"
_FULL = rf"{_NAME}(?:\s+(?:{_PARTICLE}\s+)?{_NAME}){{0,3}}"

# ---- who may be spoken of besides the patient ----
_KIN = (r"\b(?:wife|husband|spouse|partner|fianc[eé]e?|boyfriend|girlfriend|son|daughter|child(?:ren)?|kids?|grand\w+|mom|mum|mommy|dad|mother|father|parents?|brothers?|sisters?|siblings?|twins?|aunt|uncle|niece|nephew|cousin|"
        r"step\w+|in-law|friend|neighbou?r|caregiver|carer|caretaker|guardian|nurse|aide|driver|roommate|co-?worker|boss|interpreter|translator|technician|tech|scribe|resident|student|fellow|assistant|receptionist|"
        r"doctor|dr|physician|surgeon|optometrist|ophthalmologist|provider|pharmacist|specialist|donor|baby|family|relatives?|representative|rep|namesake|donated)\b")
_BESIDE = re.compile(_KIN + r"|\b(?:calling|calls|called|speaking|dictating|dictated|on the (?:phone|line)|accompanied|brought (?:in )?by|lives with|married|named after|referred|recommended|instead of|mixed up|not to be confused|same name|"
                     r"looks like|like (?:mr|mrs|ms|miss)|chart of|case of|operated|with him|for him|with them|for them)\b|\bwith her(?=\W*(?:$|[.,;]|and\b|today|in\b|to\b|here|because|but|as\b))", I)
_PERSON = r"(?:man|woman|male|female|gentleman|lady|boy|girl|guy|patient|child|kid|teenager|teen|infant|toddler|baby|newborn|pt|fellow|person|m|f)"
_GROWN = re.compile(r"\b(?:man|woman|gentleman|lady|guy)\b", I)
_LOOKS = (r"(?:(?:very|otherwise|generally|previously|right|left|hand(?:ed)?|well|new|established|returning|"
          r"white|black|hispanic|latin[oa]|asian|indian|chinese|caucasian|african|american|native|middle|eastern|european|filipin[oa]|"
          r"healthy|pleasant|nice|lovely|delightful|elderly|retired|diabetic|hypertensive|myopic|hyperopic|pseudophakic|phakic|aphakic|monocular|obese|pregnant|male|female|functionally|one-eyed|type|1|2|one|two)[\s,-]+){0,5}")

_ONES = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_N = (r"(?:\d{1,3}|(?:" + "|".join(_TENS) + r")(?:[ -](?:" + "|".join(list(_ONES)[1:10]) + r"))?|" + "|".join(sorted(list(_ONES)[1:], key=len, reverse=True)) + r")")
_AGE = rf"(?P<n>(?<![\d.,/-]){_N})(?:[\s-]*(?:(?P<year>years?|yrs?)(?P<old>[\s-]*(?:of age|old|o\b))?|(?P<yo>y\s?/?\s?o\b)|(?P<month>months?|mos?)[\s-]*(?:of age|old|o\b)|(?P<week>weeks?)[\s-]*(?:of age|old)|(?P<day>days?)[\s-]*old))"
_IS = r"(?:\s+is|'s|’s)"
_SUBJECT = rf"(?:(?:this|he|she|the patient|this patient|patient|pt){_IS}(?:\s+(?:now|currently))?\s+)"
_HERE = (rf"(?:(?:is|'s|’s|was|has been|who is|who's)\s+(?:(?:also|now|just)\s+)?(?:(?:here|back|in|coming in|seen|being seen|presenting|returning|following up|scheduled|the next patient|my next patient|our next patient|(?:a |an )?new patient|(?:a |an )?{_N}[\s-]*(?:y|month))\b)"
         rf"|(?:comes|came|walked|coming) (?:in|back)\b|presents?\b|presented\b|returns?\b|returned\b|here (?:for|today|with|to|because)\b|(?:follow[- ]?up|post[- ]?op) (?:for|visit|after)\b)")

# ---- the wordings ----
_LEAD = (r"(?P<lead>this is|here is|here's|here comes|here we have|we have(?: here)?|i have(?: here)?|i(?:'m| am) (?:now )?(?:seeing|with)|now seeing|seeing|(?:my |our |the )?next (?:patient|up|one)(?: today)?(?: is(?: going to be)?)?|"
         r"next is|up next(?: is)?|new patient|moving on to|on to|(?:the )?patient(?:'s|’s)? name(?: is)?|(?:the )?patient is|patient)")
_NAMED = re.compile(rf"^{_FILL}(?:(?i:{_LEAD})\s*[,:–-]?\s+)(?P<title>(?i:{_TITLE})\s+)?(?P<name>{_FULL}|(?<=\s)[a-z][\w'’-]+)(?P<rest>.*)$", re.S)
_COMES = re.compile(rf"^{_FILL}(?P<title>(?i:{_TITLE})\s+)?(?P<name>{_FULL}|(?<=\s)[a-z][\w'’-]+)(?P<rest>\s*,?\s*(?i:{_HERE}).*)$", re.S)
_OLD = re.compile(rf"^{_FILL}(?:(?i:{_LEAD})\s*[,:–-]?\s+|{_SUBJECT})?(?P<this>this\s+)?(?:(?:a|an|our|the)\s+)?{_LOOKS}{_AGE}(?P<rest>.*)$", I | re.S)
_SHORT = re.compile(rf"^{_FILL}(?P<n>\d{{1,2}})\s?(?P<sex>[MF])\b(?=\s*(?:,|here|with|w/|who|presents|presenting|c/o|s/p|for\b|h/o|hx))(?P<rest>.*)$", re.S)
_BORN = re.compile(r"\b(?:date of birth|d\s?\.?\s?o\s?\.?\s?b\b|birth\s?date|birthday|born)\W*(?:(?:is|was|on|in)\b\W*){0,2}(?P<rest>.*)$", I | re.S)
_OF_HER = re.compile(rf"^{_FILL}(?:(?:his|her|the|patient(?:'s|’s)?|the patient(?:'s|’s)?|pt)\s+)*(?:date of birth|d\s?\.?\s?o\s?\.?\s?b\b|birth\s?date|birthday)|^{_FILL}(?:he|she|the patient|patient|pt)\s+was\s+born\b", I)
_IN = re.compile(r"^(?:in\s+)?((?:19|20)\d\d)\b(?!\s*[-/])")

_WRONG = r"(?:the )?wrong (?:chart|patient|visit|record|person|file|note|encounter|one)"
_THIS = r"(?:this|that|it|all (?:of )?this|all (?:of )?that|everything|these words|this note|the note|this dictation|the dictation|my dictation|that note|that dictation)"
_ELSE = r"(?:another|a different|the other|the next|the previous|someone else's|somebody else's)(?: (?:patient|person|chart|visit))?(?:'s)?(?: (?:chart|visit))?"
_ASKED = re.compile(rf"^{_FILL}(?:oops|oh(?: no)?|wait|hold on|stop|no|my mistake|damn|actually|i think|i believe|it looks like|looks like|apparently)?[\s,.!]*(?:oops|oh|wait|no|sorry|i think)?[\s,.!]*(?:"
                    rf"{_WRONG}|(?:(?:this|that|it)(?:{_IS}| was)|i(?:'m| am| was) (?:in|on)|we(?:'re| are) in|i have|i(?:'ve| have) got|i(?:'ve| have)? opened|i(?:'ve| have)? picked) {_WRONG}|"
                    rf"i(?:'ve| have| was)? (?:just )?(?:dictated|dictating|said|recorded|wrote|put|entered|been dictating|talking)(?: {_THIS})? (?:in|into|on|for|to|about) (?:{_WRONG}|{_ELSE})|"
                    rf"{_THIS}(?:{_IS}| was| were| went| goes| is all| was all| got)?(?: (?:dictated|recorded|meant|written|put|entered|said))? (?:in|into|on|for|to|about) (?:{_WRONG}|{_ELSE})|"
                    rf"{_THIS} belongs (?:to|in|on) {_ELSE}|(?:this|that)(?: is|'s)(?: not|n't) (?:the )?(?:right|correct) (?:chart|patient|visit|record|person)|(?:this|that) isn't (?:the )?(?:right|correct) (?:chart|patient|visit|record|person)|not (?:the )?(?:right|correct) (?:chart|patient)"
                    rf")(?:[\s,]*(?:sorry|oops|again|i think|i guess|by mistake|by accident))*[\s.!]*$", I)
_MOVE = re.compile(rf"^{_FILL}(?i:(?:please |can you |could you )?(?:move|transfer|put|copy) (?:this|these|the|my|that) (?:note|words|dictation|visit note|text)(?: over)? (?:to|into|in|on|under)) (?P<title>(?i:{_TITLE})\s+)?(?P<name>{_FULL}|(?<=\s)[a-z][\w'’-]+)(?i:(?:'s|’s)? (?:chart|visit|record|note))?[\s.!?]*$")
_NOT_THEM = re.compile(rf"^{_FILL}(?:no[\s,]+|oops[\s,]+|wait[\s,]+)?(?:(?:this|that)(?: is|'s) not|(?:this|that) isn't)\s+(?P<title>{_TITLE}\s+)?(?P<name>[\w'’-]+(?:\s+[\w'’-]+){{0,3}}?)(?:(?:'s|’s)? (?:chart|visit|record|note))?[\s.!]*$", I)
_NEXT = re.compile(rf"^{_FILL}(?:(?:on to |and )?(?:the |my |our )?next patient(?:,? please)?|new patient)\W*$", I)
_BEHIND = 12                     # words dictated before a bare "Next patient." without which it only opens the visit
_TAKEN_BACK = re.compile(r"\b(?:sorry|correction|scratch that|strike that|i mean|i meant|no wait|actually|rather|oops|correct that|excuse me)\b", I)


def _number(t: str) -> int:
    t = t.lower().replace("-", " ").strip()
    return int(t) if t.isdecimal() else sum({**_ONES, **_TENS}[w] for w in t.split())


def _sentences(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in re.finditer(r"(?<=[.!?;])\s+|\n+", text):
        out.append((start, m.start()))
        start = m.end()
    return [(a, b) for a, b in [*out, (start, len(text))] if text[a:b].strip()]


@functools.lru_cache(1)
def _no_names() -> frozenset:
    """Words that are no name of a person in a dictation: ours, the diseases', the drugs', and names that stand for a sign or a disease."""
    return own_words._ordinary() | frozenset(
        """patient today right left both eye eyes i he she it they we you this that these those there here no not yes her his the a an and or of on in at to for with is was history chief complaint assessment plan exam
        impression follow visit vision pressure doctor nurse room exam monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december
        fuchs hutchinson marcus gunn horner horners graves sjogren sjogrens stevens johnson bell bells terson roth kayser fleischer vogt haab krukenberg sampaolesi hollenhorst elschnig koeppe busacca dalen descemet bowman schirmer
        goldmann humphrey amsler ishihara snellen jaeger seidel shafer spaeth coats eales best stargardt leber behcet lyme marfan down turner usher bardet biedl wagner stickler terrien salzmann thygeson mooren
        mittendorf bergmeister weiss drance bjerrum watzke allen charles bonnet parinaud duane brown moebius adie argyll robertson ahmed baerveldt molteno xen ozurdex medicare medicaid blue cross""".split())


def _sounds(a: str, b: str) -> bool:
    """Two names a speech engine could have mixed up (Miller, Mueller, Millar), or one typed with a slip."""
    a, b = patients.plain(a).replace(" ", ""), patients.plain(b).replace(" ", "")
    if not a or not b:
        return False
    return a in b or b in a or difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= (0.5 if a[0] == b[0] else 0.6)


def _own(said: list[str], names: list[tuple[str, str]], title: bool) -> bool:
    """May this be the patient after all: any word of the name as it is, or was, on the chart, a short form of it, or one that sounds like it. A whole name with another surname is somebody else."""
    said = [w for w in said if len(w) > 1] or said
    for first, last in names:
        words = [w for w in re.findall(r"[\w'’-]+", f"{first} {last}") if len(w) > 1]
        firsts, lasts = [w for w in words if w in first.split()] or [first], [last, *last.split()]
        joined = "".join(said)
        if _sounds(joined, last) or _sounds(joined, first + last) or any(_sounds(s, x) for s in (said if title or len(said) == 1 else said[1:]) for x in lasts):
            return True
        if (title or len(said) == 1) and any(_sounds(s, f) or patients._name(s, f) for s in said for f in firsts):      # "Mr. Otto"
            return True
    return False


def _age(m) -> float | None:
    n = _number(m["n"])
    g = m.groupdict()
    if g.get("month"):
        return n / 12
    if g.get("week") or g.get("day"):
        return n / (52 if g.get("week") else 365)
    return float(n) if n <= 110 else None


def _age_fits(said: float, real: float) -> bool:
    if abs(said - real) < DAYS_OFF:
        return True
    a, b = sorted((round(said), int(real)))
    return 13 <= a <= 19 and b // 10 == a % 10 or b % 100 == 10 * (a % 10) and 13 <= a <= 19       # fifteen and fifty sound alike


def _birthday(rest: str, today: dt.date) -> tuple[list[dt.date], int | None, str] | None:
    """The days that can be meant, or only a year, and the words of it."""
    for rx, order in ((patients.ISO, (1, 2, 3)), (patients.US, (3, 1, 2)), (patients.MONTH_FIRST, (3, 1, 2)), (patients.DAY_FIRST, (3, 2, 1)), (_SPACED, (3, 1, 2))):
        m = rx.search(rest[:40])
        if m and not re.search(r"[A-Za-z]{3}", rest[:m.start()].replace("the", "")):
            y, a, b = (m[i] for i in order)
            days = patients._dates(y, a, b, today) + (patients._dates(y, b, a, today) if a.isdecimal() and int(b) <= 12 else [])
            return (days, None, rest[:m.end()]) if days else None
    if m := _IN.match(rest):
        return [], int(m[1]), rest[:m.end()]
    return None


_SPACED = re.compile(r"(?<!\w)(\d{1,2}) (\d{1,2}) (\d{4})(?!\w)")


def _other_day(days, year, dob) -> bool:
    if year:
        return abs(year - dob.year) >= DAYS_OFF
    return bool(days) and all(abs(d.year - dob.year) >= DAYS_OFF or (d.year != dob.year) + (d.month != dob.month) + (d.day != dob.day) >= 2 for d in days)


def _id(kind: str, value: str) -> str:
    return hashlib.sha256(f"wrong chart {kind} {value}".encode()).hexdigest()[:16]


def marks(text: str, names: list[tuple[str, str]], dob: dt.date, day: dt.date) -> list[dict]:
    """What speaks against this chart: [{"id", "kind": name | age | birthday | said, "quote", "at": where its sentence begins, "value"}]. names = (first, last) as they are and were."""
    flat = _DOT.sub(lambda m: m[1].replace(".", " ") + " ", text.replace("’", "'"))       # the same length: `at` is a place in the text itself
    spans, out = _sentences(flat), []
    real = (day - dob).days / 365.25
    known = 0 <= real <= 115
    for i, (a, b) in enumerate(spans):
        s, after = flat[a:b], flat[slice(*spans[i + 1])] if i + 1 < len(spans) else ""
        before = flat[slice(*spans[i - 1])] if i else ""
        found = []

        def add(kind, value, start=0, end=len(s), a=a, name=None):          # places inside this sentence; the quote is the text's own
            found.append({"name": name, "id": _id(kind, value), "kind": kind, "value": value, "quote": " ".join(text[a + start:a + end].split()).strip(" ,;:-–"), "at": a})
        if (m := _MOVE.match(s)) and (m["title"] or m["name"][0].isupper() and not any(w.lower() in _no_names() for w in m["name"].split())) and not _BESIDE.search(s):
            add("said", patients.plain(s), name=m["name"])
        elif _ASKED.match(s) or (m := _NOT_THEM.match(s)) and _names_own(m["name"], names) and not _BESIDE.search(s):
            add("said", patients.plain(s))
        elif _NEXT.match(s) and len(flat[:a].split()) >= _BEHIND and after:
            add("said", "next patient")
        else:
            if (m := _NAMED.match(s) or _COMES.match(s)) and (who := _person(m, after)):
                if not _own(who, names, bool(m["title"])) and not _BESIDE.search(s) and not _kin_of(after) and not (_TAKEN_BACK.search(s + " " + after) and _names_own(m["rest"] + " " + after, names)):
                    add("name", " ".join(map(patients.plain, who)), m.start("title") if m["title"] else m.start("name"), m.end("name"))
            else:
                m = None
            if known:
                _look_age(s, m.start("rest") if m else None, before, after, real, add)
        if known and (m := _BORN.search(s)) and _OF_HER.match(s) and not _BESIDE.search(s) and (said := _birthday(m["rest"], day)) and _other_day(said[0], said[1], dob):
            again = _BORN.search(after) or _TAKEN_BACK.search(after)
            if not (again and (more := _birthday(after[again.end():].strip(" ,.:"), day)) and not _other_day(more[0], more[1], dob)):
                add("birthday", str(said[1] or said[0][0]), m.start(), m.start("rest") + len(said[2]))
        out += found
    return out


def _person(m, after: str) -> list[str] | None:
    """The words of the name that was said, if they surely are one."""
    words, title, rest = m["name"].split(), bool(m["title"]), m["rest"]
    if re.match(r"['’]s?\b(?!\s+(?:here|back|in|a|an|\d))", rest) or re.search(r"['’]s?$", m["name"]):      # Mr. Miller's daughter
        return None
    if title:
        return None if words[0].lower() in _no_names() and not words[0][0].isupper() or words[0].lower() in ("patient", "right", "left") else words
    if len(words) < 2 or own_words._drugs(m["name"]) or any(w.lower() in _no_names() for w in words) or any(w.isupper() and len(w) > 1 for w in words):
        return None
    lead = m.groupdict().get("lead")
    sure = lead and re.search(r"name", lead, I) or re.match(rf"\s*,?\s*(?:{_HERE}|(?:a |an |who is |she is |he is )?{_LOOKS}{_AGE}|(?:for|with) (?:her|his|a|an|the)\b|\d{{1,2}}\b)", rest, I) \
        or lead and re.match(r"\W*$", rest) and (re.search(r"next|new|up|on to", lead, I) or re.match(rf"{_FILL}(?:(?:he|she|the patient) {_IS}\s+)(?:a |an )?{_LOOKS}{_AGE}", after, I)
                                                    or re.match(rf"{_FILL}(?:he|she|the patient) is \d{{1,2}}\W*$", after, I))
    return words if sure else None


def _kin_of(after: str) -> bool:
    """"This is Mrs. Garcia. She is his daughter." """
    return bool(re.match(rf"{_FILL}(?:he|she|they)(?:\s+is|'s|\s+are)\s+(?:(?:his|her|the|a|an|their|our|my|patient's|the patient's)\s+)+(?:\w+\s+)?{_KIN}|{_FILL}(?:his|her|the patient's) {_KIN}", after, I))


def _names_own(text: str, names) -> bool:
    return any(len(w) > 1 and re.search(rf"\b{re.escape(w)}\b", text, I) for pair in names for n in pair for w in n.split())


def _look_age(s: str, behind: int | None, before: str, after: str, real: float, add) -> None:
    behind_name, shift = (s[behind:], behind) if behind is not None else (None, 0)
    if behind_name is not None:
        m = re.match(rf"^\s*,?\s*(?:(?:is|'s|’s|who is|who's|she is|he is)\s+)?(?:(?:a|an|our)\s+)?{_LOOKS}{_AGE}(?P<rest>.*)$", behind_name, I | re.S) or re.match(r"^\s*,\s*(?P<n>\d{1,2})(?=\s*(?:,|\.|$))(?P<rest>.*)$", behind_name, re.S)
        plain = True
    else:
        m = _OLD.match(s) or _SHORT.match(s)
        plain = bool(m) and (bool(m.groupdict().get("sex")) or bool(re.match(rf"{_FILL}{_SUBJECT}", s, I)) and bool(re.match(rf"\s*(?:$|[.,;]|and\b|with\b|who\b|here\b|today\b|now\b|{_LOOKS}{_PERSON}\b)", m["rest"], I))
                             or bool(re.match(rf"\s*,?\s*{_LOOKS}{_PERSON}\b(?!['’]s)", m["rest"], I)))
    if not m or not plain or m.groupdict().get("year") and not m["old"]:       # "She is 6 years out from surgery"
        return
    if re.match(r"\s*(?:when|at the time|in (?:19|20)\d\d)\b", m["rest"], I) or _BESIDE.search(s if behind_name is None else behind_name.split(",")[0]) and not re.search(rf"^\s*,?\s*{_LOOKS}{_PERSON}\b[^.]*$", m["rest"], I):
        return
    if behind_name is None and (re.search(_KIN, s[:m.start("n")], I) or re.search(_KIN, before, I)):      # "Her son came along. He is 45 years old."
        return
    said = _age(m) if m.groupdict().get("month") is not None or m.groupdict().get("week") is not None or m.groupdict().get("day") is not None else float(_number(m["n"]))
    if said is None or said > 110 or _age_fits(said, real) or said < 14 and _GROWN.match(re.sub(rf"^\s*,?\s*{_LOOKS}", "", m["rest"], flags=I)):       # "70, 5 year old man"
        return
    if _TAKEN_BACK.search(m["rest"] + " " + after) and any(_age_fits(float(_number(x[0])), real) for x in re.finditer(rf"\b{_N}\b", m["rest"] + " " + after, I)):
        return
    end = re.match(rf"\s*,?\s*{_LOOKS}{_PERSON}\b", m["rest"], I)
    add("age", f"{said:g}", shift + m.start("n"), shift + m.start("rest") + (end.end() if end else 0))


# ---------- the routes ----------

class Said(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=100000)         # the dictation box as it stands


class Where(Said):
    named: str = Field("", max_length=100)       # the name in "move this note to Maria Garcia", told to the assistant: it stands in no dictation


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=100000)
    start: int = Field(0, ge=0)                  # what goes: from here to the end. 0 = all of it
    to: UUID
    expected_revision: int = Field(0, ge=0)      # of the words kept for this visit, as in spoken_words.py


def _names(e) -> list[tuple[str, str]]:
    """The names of this chart, now and before (deid.NAMES: one per line)."""
    return [(f, n) for f in e["first_name"].split("\n") for n in e["last_name"].split("\n")]


def _against(conn, e, user, text: str) -> list[dict]:
    """The marks nobody has answered yet. The physician's own name is never another patient's."""
    me = (conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone() or {}).get("full_name") or ""
    me = [w for w in me.split() if patients.plain(w).strip(".") not in patients.TITLES | {"dr", "md", "do", "od"}]
    names = _names(e) + ([(" ".join(me[:-1]), me[-1])] if len(me) > 1 else [])
    found = marks(text, names, e["dob"], e["date_of_service"])
    seen = {r["item"] for r in conn.execute("SELECT item FROM assistant_kept WHERE encounter_id = %s AND kind = 'seen' AND item = ANY(%s)", (e["encounter_id"], [m["id"] for m in found])).fetchall()} if found else set()
    return [m for m in found if m["id"] not in seen]


def before_a_note(conn, e, user, text: str, asked: list[str] | None) -> None:
    """No note is made, and nothing leaves the clinic, while the words speak of somebody else and the physician has not said that the chart is right.
    asked = the marks they answered with "Yes". None: a screen that cannot ask (the old visit screen) goes on as before."""
    if asked is not None and (left := [m for m in _against(conn, e, user, text) if m["id"] not in asked]):
        raise pd._err(409, "wrong_chart", "Is this the right chart? No note was made: the dictation speaks of somebody else.", marks=[_out(m) for m in left])


def _out(m: dict) -> dict:
    return {k: m[k] for k in ("id", "kind", "quote", "at")}


def years(dob: dt.date, day: dt.date) -> int:
    return day.year - dob.year - ((day.month, day.day) < (dob.month, dob.day))


@app.post("/encounters/{encounter_id}/whose")
def whose(encounter_id: UUID, body: Said, user=Depends(auth.require_role("provider")), conn=conn_for):
    """What in these words speaks against this chart, unless the physician has already said that it is the right one. Stores nothing."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    with audit.again(conn):
        audit.read(conn, "patients", [e], "patient_id")
    return {"marks": [_out(m) for m in _against(conn, e, user, body.text)]}


def _fits(v: dict, found: list[dict]) -> bool:
    """Is this visit's patient the one who was named, or whose birthday was said?"""
    return any(m["kind"] == "name" and _is(m["value"].split(), v) or m["kind"] == "birthday" and m["value"] in (v["dob"].isoformat(), str(v["dob"].year)) or m["kind"] == "said" and m.get("name") and _is(m["name"].split(), v) for m in found)


def _is(said: list[str], v: dict) -> bool:
    last = patients.plain(v["last_name"])
    return bool(said) and (_sounds(" ".join(said), last) or _sounds(said[-1], last)) and (len(said) == 1 or patients._name(said[0], v["first_name"]) > 0)


@app.post("/encounters/{encounter_id}/move-words")
def where_to(encounter_id: UUID, body: Where, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The physician's own visits of this day that the words can go to; the patient who was named stands first, and nobody is chosen. A signed one is only named when it is
    the patient who was meant: it is corrected, not added to. `entered`: what this physician put on THIS chart since the visit was opened, for them to look at."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    rows = conn.execute(
        "SELECT e.encounter_id, e.patient_id, e.status, e.chief_complaint, e.created_at, p.first_name, p.last_name, p.dob, "
        "EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind <> 'moved') AS note_started, "
        "EXISTS (SELECT 1 FROM ambient_sessions s WHERE s.encounter_id = e.encounter_id) AS recorded "
        "FROM encounters e JOIN patients p USING (patient_id, clinic_id) WHERE e.provider_id = %s AND e.encounter_id <> %s AND e.patient_id <> %s AND e.status <> 'cancelled' "
        "AND e.date_of_service IN (current_date, %s) ORDER BY e.created_at", (user["sub"], encounter_id, e["patient_id"], e["date_of_service"])).fetchall()
    names = _names(e)
    found = marks(body.text, names, e["dob"], e["date_of_service"])
    asked = " ".join(w for w in body.named.replace(".", " ").split() if patients.plain(w) not in patients.TITLES)
    meant = ([{"kind": "said", "name": asked}] if asked else []) + found
    out = [{**{k: r[k] for k in ("encounter_id", "patient_id", "first_name", "last_name", "dob", "chief_complaint", "note_started", "recorded")}, "age": years(r["dob"], e["date_of_service"]),
            "signed": r["status"] not in ("queued", "in-progress"), "named": _fits(r, meant)} for r in rows]
    out = sorted((v for v in out if v["named"] or not v["signed"]), key=lambda v: not v["named"])
    audit.read(conn, "patients", out, "patient_id")
    audit.read(conn, "encounters", out, "encounter_id")
    recorded = conn.execute("SELECT 1 FROM ambient_sessions WHERE encounter_id = %s", (encounter_id,)).fetchone()
    who = body.named.strip() if asked else next((m["quote"] if m["kind"] == "name" else m["name"] for m in found if m["kind"] == "name" or m["name"]), None)
    return {"visits": out, "missing": None if any(v["named"] for v in out) else who, "marks": [_out(m) for m in found], "note": bool(pd._latest_ai(conn, encounter_id)), "recorded": bool(recorded), "entered": _entered(conn, e, user)}


def _entered(conn, e, user) -> list[dict]:
    """Rows of this chart that this physician made since the visit was opened and that still count: {"kind", "id", "text"}."""
    mine = {(r["table_name"], r["record_id"]) for r in conn.execute(
        "SELECT table_name, record_id FROM audit_logs WHERE user_id = %s AND action = 'CREATE' AND \"timestamp\" >= %s AND table_name IN ('allergies', 'problems', 'medications')",
        (user["sub"], e["created_at"])).fetchall()}
    lists, pid, out = chart_lists(conn, e["patient_id"], active_only=True), e["patient_id"], []
    for table, key, name in (("allergies", "allergy_id", "substance"), ("problems", "problem_id", "description"), ("medications", "med_id", "name")):
        out += [{"kind": table, "id": r[key], "text": r[name]} for r in lists[table] if (table, str(r[key])) in mine]
    since = {"p": pid, "u": user["sub"], "t": e["created_at"], "e": e["encounter_id"]}
    for kind, sql in (("next-time", "SELECT next_id AS id, words AS text FROM next_time_notes WHERE patient_id = %(p)s AND written_by = %(u)s AND encounter_id = %(e)s AND ended_at IS NULL ORDER BY written_at"),
                      ("treatments", "SELECT treatment_id AS id, concat_ws(' ', name, drug, eye) AS text FROM treatments WHERE patient_id = %(p)s AND recorded_by = %(u)s AND recorded_at >= %(t)s AND removed_at IS NULL ORDER BY recorded_at"),
                      ("target", "SELECT DISTINCT ON (eye) target_id AS id, 'target pressure ' || eye || ' ' || coalesce(mmhg::text, 'taken away') AS text FROM iop_targets WHERE patient_id = %(p)s AND set_by = %(u)s AND set_at >= %(t)s ORDER BY eye, set_at DESC")):
        rows = conn.execute(sql, since).fetchall()
        audit.read(conn, {"next-time": "next_time_notes", "treatments": "treatments", "target": "iop_targets"}[kind], rows, "id")
        out += [{"kind": kind, **r} for r in rows]
    return out


def _made_of(transcript: str, text: str, moved: str, rest: str) -> bool:
    """Was this draft made of words that go? One made of exactly what stays is still this patient's note."""
    if spoken_words._in(transcript, rest):
        return False
    if spoken_words._in(transcript, text):
        return True
    said = {patients.plain(moved[a:b]).strip(" .") for a, b in _sentences(moved)}      # the text was changed since: does most of it stand in what goes?
    parts = [patients.plain(transcript[a:b]).strip(" .") for a, b in _sentences(transcript)]
    return sum(p in said for p in parts) * 2 >= max(1, len(parts))


@app.post("/encounters/{encounter_id}/move")
def move(encounter_id: UUID, body: Move, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The words, whole and as they stand, go behind what is dictated for the other visit and are gone here, in one transaction: never in both, never in neither.
    A note already made of them is not shown here again (kind 'moved'); nothing that was entered on this chart is touched."""
    if body.to == encounter_id:
        raise pd._err(422, "same_visit", "That is the visit they are in already.")
    for i in sorted((encounter_id, body.to)):              # two moves the other way round never wait for each other
        conn.execute("SELECT 1 FROM encounters WHERE encounter_id = %s FOR UPDATE", (i,))
    e, to = _own_open_encounter(conn, encounter_id, user), _own_open_encounter(conn, body.to, user)
    if to["patient_id"] == e["patient_id"]:
        raise pd._err(422, "same_patient", "That is another visit of the same patient.")
    audit.read(conn, "patients", [e, to], "patient_id")
    if conn.execute("SELECT 1 FROM ambient_sessions WHERE encounter_id = ANY(%s) LIMIT 1", ([encounter_id, body.to],)).fetchone():
        raise pd._err(409, "from_recording", "A conversation was recorded at one of these visits: its words cannot be moved.")
    kept = spoken_words.stored(conn, encounter_id)
    if kept["revision"] != body.expected_revision and kept["words"] != body.text.strip():
        raise pd._err(409, "newer_words", "Other words were dictated for this visit in another window. Nothing was moved.", kept=kept)
    rest, gone = body.text[:body.start].strip(), body.text[body.start:].strip()
    if not gone:
        raise pd._err(422, "nothing_to_move", "There are no words to move.")
    there, note = spoken_words.stored(conn, body.to), pd._latest_ai(conn, body.to)
    before, version = (there["words"], there["draft_version"]) if there["words"] else (note["transcript"], note["version"]) if note else ("", 0)
    words = f"{before.rstrip()}\n{gone}" if before.strip() else gone
    if len(words) > 100000:
        raise pd._err(422, "too_long", "Too many words stand at that visit already. Nothing was moved.")
    drafts = conn.execute("SELECT version, transcript FROM notes WHERE encounter_id = %s AND kind = 'ai_draft' ORDER BY version", (encounter_id,)).fetchall()
    theirs = [d["version"] for d in drafts if _made_of(d["transcript"] or "", body.text, gone, rest)]
    left = max((d["version"] for d in drafts if d["version"] not in theirs), default=0)
    if theirs:
        conn.execute("SELECT draft_moved(%s, %s, %s)", (encounter_id, body.to, theirs))
    spoken_words.put(conn, body.to, words, version)
    held = left and any(d["version"] == left and spoken_words._flat(d["transcript"]) == spoken_words._flat(rest) for d in drafts)
    spoken_words.put(conn, encounter_id, "" if held else rest, left)
    # "Wrong chart." is over once the words are where they belong. A name or an age that does not fit there either is asked about there again
    for m in marks(gone, _names(to), to["dob"], to["date_of_service"]):
        if m["kind"] == "said":
            conn.execute("INSERT INTO assistant_kept (encounter_id, item, kind) VALUES (%s, %s, 'seen') ON CONFLICT DO NOTHING", (body.to, m["id"]))
    return {"to": body.to, "words": rest, "revision": spoken_words.stored(conn, encounter_id)["revision"], "note_gone": bool(theirs), "draft_version": left}
