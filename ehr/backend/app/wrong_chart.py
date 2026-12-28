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
import itertools
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import assistant_kept, audit, auth, own_words, patients, physician_drafts as pd, spoken_words, told as told_mod
from .main import _own_open_encounter, app, chart_lists, conn_for

I = re.I
DAYS_OFF = 5                     # years between the age said and the chart's: less may be a slip, or last year's age read out
LONG = 400                       # letters of one sentence that are looked at: whoever is spoken of is named at its beginning (and speech without any full stop stays quick)

_TITLE = r"(?:mr|mrs|ms|miss|mister|missus)"
_DOT = re.compile(r"\b(mrs?|ms|dr|jr|sr|st|prof|[A-Z]|d\.?o\.?b|yr|y\.?o)\.(?=\s)", I)       # "Mrs. Garcia" is one sentence
_RUN = re.compile(r"(?<=[\s.,!:–-]{3})[^\S\n]+|(?<=[\s.,!:–-]{3})[.,!:–-]+")                     # rows of blanks and dots say nothing, and make the wordings below slow
_FILL = r"(?i:(?:ok|okay|all right|alright|right|so|now|and|then|well|hello|hi|good (?:morning|afternoon)|um|uh|sorry|today|hpi|history of present illness|seen today is|(?:chief )?complaint)\b[\s,.!:–-]{0,6})*"
_PARTICLE = r"(?:de|del|de la|de los|la|le|van|van der|van den|van de|von|der|bin|al|el|dos|da|di|du|st|mc|mac|o)"
_NAME = r"[A-ZÀ-ÖØ-Þ][\w'’-]*"
_FULL = rf"(?:{_PARTICLE}\s+)?{_NAME}(?:\s+(?:{_PARTICLE}\s+)?{_NAME}){{0,3}}"

# ---- who may be spoken of besides the patient ----
_KIN = (r"\b(?:wife|husband|spouse|partner|fianc[eé]e?|boyfriend|girlfriend|son|daughter|child(?:ren)?|kids?|grand\w+|mom|mum|mommy|dad|mother|father|parents?|brothers?|sisters?|siblings?|twins?|aunt|uncle|niece|nephew|cousin|"
        r"step\w+|in-law|friend|neighbou?r|caregiver|carer|caretaker|guardian|nurse|aide|driver|roommate|co-?worker|boss|interpreter|translator|technician|tech|scribe|resident|student|fellow|assistant|receptionist|"
        r"doctor|dr|physician|surgeon|optometrist|ophthalmologist|provider|pharmacist|specialist|donor|baby|family|relatives?|representative|rep|namesake|donated)\b")
_BESIDE = re.compile(_KIN + r"|\b(?:calling|calls|called|speaking|dictating|dictated|on the (?:phone|line)|accompanied|brought (?:in )?by|lives with|married|named after|referred|recommended|instead of|mixed up|not to be confused|same name|"
                     r"looks like|like (?:mr|mrs|ms|miss)|chart of|case of|operated|with him|for him|with them|for them)\b|\bwith her(?=\W*(?:$|[.,;]|and\b|today|in\b|to\b|here|because|but|as\b))", I)
_PERSON = r"(?:man|woman|male|female|gentleman|lady|boy|girl|guy|patient|child|kid|teenager|teen|infant|toddler|baby|newborn|pt|fellow|person|m|f|(?:(?:college|high school|nursing|medical|graduate|grade school|school|retired|office|construction|factory|farm|(?:soft |hard |rgp )?contact lens)\s+){0,2}(?:teacher|nurse|student|driver|welder|farmer|mechanic|carpenter|electrician|plumber|cook|chef|engineer|programmer|secretary|cashier|veteran|soldier|athlete|wearer|worker|technician|lawyer|accountant|homemaker|retiree|firefighter|police officer|pilot|artist|musician|gardener|landscaper|painter|roofer))"
_GROWN = re.compile(r"\b(?:man|woman|gentleman|lady|guy)\b", I)
_LOOKS = (r"(?:(?:very|otherwise|generally|previously|right|left|hand(?:ed)?|well|new|established|returning|"
          r"white|black|hispanic|latin[oa]|asian|indian|chinese|caucasian|african|american|native|middle|eastern|european|filipin[oa]|vietnamese|korean|japanese|mexican|pakistani|nigerian|ethiopian|somali|russian|(?:right|left)[ -]eyed|"
          r"healthy|pleasant|nice|lovely|delightful|elderly|retired|diabetic|hypertensive|myopic|hyperopic|pseudophakic|phakic|aphakic|monocular|obese|pregnant|male|female|functionally|one-eyed|type|1|2|one|two)[\s,-]{1,3}){0,5}")

_ONES = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_N = (r"(?:\d{1,3}|(?:" + "|".join(_TENS) + r")(?:[ -](?:" + "|".join(list(_ONES)[1:10]) + r"))?|" + "|".join(sorted(list(_ONES)[1:], key=len, reverse=True)) + r")")
_AGE = rf"(?P<n>(?<![\d.,/-]){_N})(?:[\s-]{{0,3}}(?:(?P<year>years?|yrs?)(?P<old>[\s-]{{0,3}}(?:of age|old|o\b))?|(?P<yo>y\s?/?\s?o\b)|(?P<month>months?|mos?)[\s-]{{0,3}}(?:of age|old|o\b)|(?P<week>weeks?)[\s-]{{0,3}}(?:of age|old)|(?P<day>days?)[\s-]{{0,3}}old))"
_IS = r"(?:\s+is|'s|’s)"
_SUBJECT = rf"(?:(?:this|he|she|the patient|this patient|patient|pt){_IS}(?:\s+(?:now|currently))?\s+)"
_AGE_BEHIND = rf"\s*,?\s*(?:(?:is|'s|’s|who is|who's|she is|he is)\s+)?(?:(?:a|an|our)\s+)?{_LOOKS}{_AGE}"

# ---- the words that make somebody who is named a patient of today: they come FOR something of the eyes. "Is here", "is back", "is in" alone say nothing: so is the wife, and so is the implant ----
_AT_VISIT = r"^\s*,\s*(?!(?:who|whose|the|his|her|a|an|and|or|not|from|at|as|please)\b)(?:[\w/'-]+\W{1,3}){0,3}?"
_VISIT = (r"\b(?:eyes?|vision|visual|sight|blur\w*|follow[- ]?ups?|check[- ]?ups?|check|recheck|exam\w*|visit|post[- ]?op\w*|pre[- ]?op\w*|injections?|shots?|pressures?|iop|contacts?|lens(?:es)?|cataracts?|glaucoma\w*|macula\w*|retin\w*|"
          r"glasses|refraction|laser|yag|slt|prk|lasik|surgery|dilat\w*|dry|red|redness|pain\w*|floaters?|flash\w*|curtain|diabet\w*|annual|yearly|consult\w*|second opinion|evaluation|screening|kerat\w*|cornea\w*|uveitis|iritis|conjunctiv\w*|"
          r"chalazi\w*|stye|bleph\w*|lids?|ptosis|double|diplopia|amblyopia|strabismus|esotropia|exotropia|patching|tearing|itch\w*|foreign body|abrasion|ulcer|trauma|headaches?|loss|amd|dme|drusen|epiretinal|hole|detachment|avastin|eylea|"
          r"lucentis|vabysmo|treatment|suture\w*|stitch\w*|oct|visual fields?|scar\w*|graft|transplant)\b")
_COME = r"(?:here|in|back|seen|being seen|coming in|presenting|returning|following up)"
_FOR = (rf"\s*,?\s*(?:(?:(?:who\s+)?(?:is|was)|'s|’s|who's|she is|he is)\s+)?(?:(?:also|now|just|again)\s+)?(?:{_COME}\s+)?(?:(?:here|today|again|now|in clinic|this (?:morning|afternoon))\b[\s,]{{0,3}}){{0,3}}"
        rf"(?:(?:comes?|came|walked|coming) (?:in|back)\s+|(?:presents?|presented|returns?|returned)\s+)?(?:(?:today|again)\s+)?(?:with (?:his|her) \w+(?: \w+)?\s*,?\s*)?")
_COMES_FOR = re.compile(rf"^(?:{_FOR}(?:for|with|after|complaining of|because of|to have|to check|to follow up)\b(?=(?:\W{{1,3}}[\w/'’-]+){{0,7}}?\W{{0,3}}{_VISIT})|\s*,?\s*referred (?:by|from)\b.{{1,40}}?\bfor\b(?=.{{0,40}}?{_VISIT}))", I | re.S)
_WHO = re.compile(rf"^(?:{_AGE_BEHIND}|\s*(?:,\s*(?:{_SUBJECT})?|{_IS}\s+)(?:{_N})\s*(?:,|\.|$)|\s*,?\s*(?:date of birth|dob|d\.?o\.?b|born)\b)", I)
_THEN = re.compile(rf"^{_FILL}(?:(?:he|she|the patient)(?:\s+is|'s|’s)\s+(?:(?:a|an)\s+)?{_LOOKS}(?:{_AGE}|{_N}\s*(?:$|[.,]))|(?:(?:he|she|the patient)\s+)?(?:(?:is|'s|’s)\s+)?(?:here|(?:presents|comes in|came in|returns|complain\w*|reports|has|had))\b(?:\s+today)?(?:\s+(?:for|with|of))?(?=(?:\W{{1,3}}[\w/'’-]+){{0,7}}?\W{{0,3}}{_VISIT})|"
                   r"(?:chief complaint|history of present|hpi|vision|visual acuity|va|pressures?|iop|lens|cornea|conjunctiva|macula|lids|slit lamp|dilated|pupils|exam|assessment|anterior|follow[- ]?up)\b)", I)
_NOT_THIS = re.compile(r"\b(?:your|yours|you|tomorrow|(?:next|last|this coming) (?:week|month|time)|(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|prior auth\w*|paperwork|forms?|meeting|questions?|training|teaching|therapy|on behalf|instead|cannot|can't|because (?:he|she)|"
                       r"to (?:do|give|help|drive|take|pick|interpret|translate|read|sign|get)|translat\w*|interpret\w*|scheduler|coordinator|manager|worker|attorney|lawyer|volunteer|intern|photographer|optician|fitter|orthoptist|sitter|significant|"
                       r"him|them|formerly|maiden|n[eé]e|used to be|same name|on the (?:phone|line)|calling|calls|called|dictating|speaking)\b", I)
_WITH_KIN = re.compile(rf"\bwith (?:his|her|the) (?:\w+ )?{_KIN[2:]}|\b(?:his|her) (?:\w+ )?{_KIN[2:]} (?:has|had|have)\b|\b(?:referred|sent) (?:by|from)\b.*?(?=\bfor\b|[.,]|$)", I)     # those may come along: "here with her daughter for cataract"

# ---- the wordings ----
_SURE = r"(?:my |our |the )?next (?:patient|up|one)(?: today)?(?: is(?: going to be)?)?|next is|up next(?: is)?|new patient(?: is)?|moving on to|on to|(?:the )?patient(?:'s|’s)? name(?: is)?|(?:the )?patient is|patient(?=\s*:)"
_LEAD = rf"(?:(?P<sure>{_SURE})|(?P<lead>this is|here is|here's|here comes|here we have|we have(?: here)?|i have(?: here)?|i(?:'m| am) (?:now )?(?:seeing|with)|now seeing|seeing|patient))"
_NAMED = re.compile(rf"^{_FILL}(?:(?i:{_LEAD})\s*[,:–-]?\s+)(?P<title>(?!MR|MS|MISS)(?i:{_TITLE})\s+)?(?P<name>{_FULL}|(?<=\s)[a-z][\w'’-]+)(?P<rest>.*)$", re.S)
_COMES = re.compile(rf"^{_FILL}(?P<title>(?!MR|MS|MISS)(?i:{_TITLE})\s+)?(?P<name>{_FULL}|(?<=\s)[a-z][\w'’-]+)(?P<rest>\s*,?\s*(?:is|'s|’s|was|who|here|comes?|came|walked|presents?|presented|returns?|returned|follow|a|an|DOB|dob|d\W?o\W?b|date of birth|born|\d{{1,3}})\b.*)$", re.S)
_OLD = re.compile(rf"^{_FILL}(?:(?i:(?:{_SURE}|this is|here is|here's|here comes|here we have|we have(?: here)?|i have(?: here)?|i(?:'m| am) (?:now )?(?:seeing|with)|now seeing|seeing|patient))\s*[,:–-]?\s+|{_SUBJECT})?(?P<this>this\s+)?(?:(?:a|an|our|the)\s+)?{_LOOKS}{_AGE}(?P<rest>.*)$", I | re.S)
_SHORT = re.compile(rf"^{_FILL}(?P<n>\d{{1,2}})\s?(?P<sex>[MF])\b(?=\s*(?:,|here|with|w/|who|presents|presenting|c/o|s/p|for\b|h/o|hx))(?P<rest>.*)$", re.S)
_JUST = re.compile(rf"^{_FILL}(?:{_SUBJECT}|(?:(?:patient|patient's|her|his|the)\s+)?age(?: is)?\s*[:,]?\s*)(?P<n>{_N})(?P<rest>[\s.]*)$", I)
# what may stand behind "45 year old woman": what she has or comes for. "... boy hit her with a ball" is somebody else
_GOES_ON = re.compile(r"^\s*(?:$|[.,;:]|(?:with|w/|for|and|from|here|presenting|presents|presented|comes|came|coming|complain\w*|c/o|s/p|h/o|status post|referred|seen|being seen|follow\w*|returns|returning|reports|wearing|has|had|in (?:for|today|with)|today|back|"
                      r"who(?: is|'s| has| had| was| wears| presents| comes| came| reports| returns| noticed| complains)|was (?:hit|struck|referred|seen|sent)|contact|first|new)\b)", I)
_NOT_NOW = re.compile(r"\b(?:when|at the time|at diagnosis|at onset|diagnosed at|(?:19|20)\d\d|graft\w*|tissue|donor|cadaver\w*|eye bank|cell count|records?|has it|same (?:thing|problem|age)|similar\w*|did (?:very )?well|last (?:week|month|year)|years ago|of mine|case|study|"
                      r"hit (?:him|her)|punched|poked|kicked|threw|struck (?:him|her)|bumped into|attacked|assaulted)\b", I)
_BORN = re.compile(r"\b(?:date of birth|d\s?\.?\s?o\s?\.?\s?b\b|birth\s?date|birthday|born)\W{0,4}(?:(?:is|was|on|in|the)\b\W{0,3}){0,2}(?P<rest>.*)$", I | re.S)
_OF_HER = re.compile(rf"^{_FILL}(?:(?:his|her|the|patient(?:'s|’s)?|the patient(?:'s|’s)?|pt)\s+)*(?:date of birth|d\s?\.?\s?o\s?\.?\s?b\b|birth\s?date|birthday|born\b)|^{_FILL}(?:he|she|the patient|patient|pt)\s+was\s+born\b", I)
_IN = re.compile(r"^(?:in\s+)?((?:19|20)\d\d)\b(?!\s*[-/])")

_WRONG = r"(?:the )?wrong (?:chart|patient|patient'?s'? chart|record)"
_THIS = r"(?:this|that|it|all (?:of )?this|all (?:of )?that|everything|these words|this note|the note|this dictation|the dictation|my dictation|that note|that dictation)"
_ELSE = r"(?:(?:another|a different|the other|the next|the previous) (?:patient|person)(?:'s)?(?: (?:chart|visit))?|(?:someone|somebody) else(?:'s)?(?: (?:chart|visit))?|(?:another|a different) chart)"
_ASKED = re.compile(rf"^{_FILL}(?:oops|oh(?: no)?|ah|wait|hold on|hang on|stop|no|my mistake|damn|darn|shoot|(?:scratch|ignore|delete|forget) (?:that|this|it|all that|everything)|actually|i think|i believe|it looks like|looks like|apparently)?[\s,.!]{{0,4}}(?:oops|oh|wait|no|sorry|i think)?[\s,.!]{{0,4}}(?:"
                    rf"{_WRONG}|(?:(?:this|that|it)(?:{_IS}| was)|i(?:'m| am| was) (?:in|on)|we(?:'re| are) in|i have|i(?:'ve| have) got|i(?:'ve| have)? opened|i(?:'ve| have)? (?:picked|clicked|clicked on|selected)) {_WRONG}|this(?: is|'s) (?:someone|somebody) else's chart|"
                    rf"i(?:'ve| have| was|'m| am)? (?:just )?(?:dictated|dictating|said|recorded|wrote|put|entered|been dictating|talking)(?: {_THIS})? (?:in|into|on|for|to|about) (?:{_WRONG}|{_ELSE})|"
                    rf"{_THIS}(?:{_IS}| was| were| went| goes| is all| was all| got)?(?: (?:dictated|recorded|meant|written|put|entered|said))? (?:in|into|on|for|to|about) (?:{_WRONG}|{_ELSE})|"
                    rf"{_THIS} belongs (?:to|in|on) {_ELSE}|(?:this|that)(?: is|'s)(?: not|n't) (?:the )?(?:right|correct) (?:chart|patient|record)|(?:this|that|it) isn't (?:the )?(?:right|correct) (?:chart|patient|record)|it's not the (?:right|correct) (?:chart|patient|record)|not (?:the )?(?:right|correct) (?:chart|patient)"
                    rf")(?:[\s,]{{0,3}}(?:sorry|oops|again|i think|i guess|by mistake|by accident))*[\s.!]*$", I)
_MOVE = re.compile(rf"^{_FILL}(?:(?i:(?:please |can you |could you )?(?:move|transfer) (?:this|these|the|my|that) (?:note|words|dictation|visit note|text)(?: over)? (?:to|into|in|on|under)|(?:this|that|this note|this dictation) belongs (?:to|in|on)|(?:this|that|it|this note) was (?:all )?(?:meant )?for(?= (?:mr|mrs|ms|miss)\b)) |(?i:(?:please |can you |could you )?(?:move|transfer) (?:this|that|it)(?: over)? (?:to|into)) (?=[^.]{{1,50}}['’]s (?i:chart|visit)))"
                   rf"(?P<title>(?i:{_TITLE})\s+)?(?P<name>{_FULL}?|(?<=\s)[a-z][\w'’-]+?)(?i:(?:'s|’s)? (?:chart|visit|record|note))?[\s.!?]*$")
_NOT_THEM = re.compile(rf"^{_FILL}(?i:no[\s,]{{1,3}}|oops[\s,]{{1,3}}|wait[\s,]{{1,3}})?(?i:(?:this|that)(?: is|'s) not|(?:this|that) isn't)\s+(?P<title>(?i:{_TITLE})\s+)?(?P<name>{_FULL}?)(?i:(?:'s|’s)? (?:chart|visit|record|note))?[\s.!]*$")
_NEXT = re.compile(rf"^{_FILL}(?:(?:on to |and )?(?:the |my |our )?next patient(?:,? please)?)\W*$", I)
_BEHIND = 12                     # words dictated before a bare "Next patient." without which it only opens the visit
_TAKEN_BACK = re.compile(r"\b(?:sorry|correction|scratch that|strike that|i mean|i meant|no wait|actually|rather|oops|correct that|excuse me)\b|\bno,? (?=\d)", I)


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
        posner schlossman tolosa hunt sturge weber hippel lindau irvine gass harada koyanagi ehlers danlos sanfilippo kearns sayre wyburn mason axenfeld rieger peters cogan chandler holmes crouzon apert goldenhar treacher collins refsum sorsby
        doyne bietti favre valsalva purtscher eisenmenger takayasu churg strauss wegener reiter whipple crohn crohns kawasaki lambert eaton guillain barre arnold chiari dandy walker fisher bascom palmer hopkins mayo wills moorfields kaiser permanente
        herick ramsay johns jehovah jehovahs imaging native american walgreens costco cvs walmart epic pharmacy optical clinic hospital center institute tecnis acrysof clareon toric symfony vivity panoptix hydrus istent express tube shunt stent implant lens
        mittendorf bergmeister weiss drance bjerrum watzke allen charles bonnet parinaud duane brown moebius adie argyll robertson ahmed baerveldt molteno xen ozurdex medicare medicaid blue cross""".split())


# Family names that are ordinary words as well: behind a first name, or behind Mr. or Mrs., they are a name
_SURNAMES = frozenset("""johnson brown white young allen turner long foster bell stevens kennedy burns wagner black robertson stone rice ray king green hill wood woods cook baker carter price field fields day may charles cooper ward gray grey hall lane fox
    reed west banks park parks hunt cross wells little best sharp small short early page marsh bishop knight pope rose lake ford bush moon frost snow winter waters rivers poole mason walker fisher palmer hopkins weber peters collins chandler holmes
    eaton arnold barre strauss strong power powers mann love street bond case chase coats downs graves horner fuchs weiss leber barnes flowers gold silver""".split())
_KEYS = str.maketrans("bpfvckgjqxszdtlmnr", "bbvvccccccssddlmnr", "aeiouyhw")


def _key(n: str) -> str:
    """How a name sounds, roughly: its consonants, b like p, c like k and g (Patel, Battle; Cruz, Krus)."""
    return re.sub(r"(.)\1+", r"\1", n.replace("cr", "kr").replace("ck", "k").replace("ph", "f").replace("ew", "u").translate(_KEYS))


_ALIKE = [frozenset(x.split()) for x in ("nguyen huynh win wynn winn wen nwin newin nuyen when gwen", "li lee lea leigh le lie ly", "white whyte wight", "cruz crews cruise krus", "le lay lee ley", "ngo no know go", "xu shoe sue su", "zhao jow chow", "wu woo", "hsu shoe su sue")]


def _sounds(a: str, b: str) -> bool:
    """Two names a speech engine could have mixed up (Miller, Mueller, Millar), or one typed with a slip."""
    a, b = patients.plain(a).replace(" ", ""), patients.plain(b).replace(" ", "")
    if not a or not b:
        return False
    if a == b or any({a, b} <= g for g in _ALIKE) or len(k := _key(a)) > 1 and k == _key(b):
        return True
    if min(len(a), len(b)) < 3:
        return False
    return min(len(a), len(b)) > 3 and (a in b or b in a) or difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= (0.5 if a[0] == b[0] else 0.6)


def _own(said: list[str], names: list[tuple[str, str]], title: bool, others: tuple = ()) -> bool:
    """May this be the patient after all: any word of the name as it is, or was, on the chart, a short form of it, or one that sounds like it. A whole name with another surname is somebody else."""
    said = [w for w in said if len(w) > 1] or said
    if any(patients._slip(patients.plain(said[-1]), patients.plain(last)) or patients.plain(said[-1]) == patients.plain(last) for _, last in others):
        return True
    for first, last in names:
        words = [w for w in re.findall(r"[\w'’-]+", f"{first} {last}") if len(w) > 1]
        firsts, lasts = [w for w in words if w in first.split()] or [first], [last, *re.split(r"[\s-]+", last)]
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
    whole, rest = rest, re.sub(r"(?<=\d)(st|nd|rd|th) of(?= [A-Z])", r"\1", rest[:60])       # "5th of May 1981"
    cut = len(whole[:60]) - len(rest)
    for rx, order in ((patients.ISO, (1, 2, 3)), (patients.US, (3, 1, 2)), (patients.MONTH_FIRST, (3, 1, 2)), (patients.DAY_FIRST, (3, 2, 1)), (_SPACED, (3, 1, 2))):
        m = rx.search(rest[:40])
        if m and not re.search(r"[A-Za-z]{3}", rest[:m.start()].replace("the", "")):
            y, a, b = (m[i] for i in order)
            days = patients._dates(y, a, b, today) + (patients._dates(y, b, a, today) if a.isdecimal() and int(b) <= 12 else [])
            return (days, None, whole[:m.end() + cut]) if days else None
    if m := _IN.match(rest):
        return [], int(m[1]), whole[:m.end()]
    return None


_SPACED = re.compile(r"(?<!\w)(\d{1,2}) (\d{1,2}) (\d{4})(?!\w)")


def _other_day(days, year, dob) -> bool:
    if year:
        return abs(year - dob.year) >= DAYS_OFF
    return bool(days) and all(abs(d.year - dob.year) >= DAYS_OFF or (d.year != dob.year) + (d.month != dob.month) + (d.day != dob.day) >= 2 for d in days)


def _id(kind: str, value: str) -> str:
    return hashlib.sha256(f"wrong chart {kind} {value}".encode()).hexdigest()[:16]


def _short(text: str) -> tuple[str, list[int]]:
    """The text without its long rows of blanks and dots, and where each of its letters stands in the text itself."""
    out, at, last = [], [], 0
    for m in _RUN.finditer(text):
        out.append(text[last:m.start()])
        at += range(last, m.start())
        last = m.end()
    out.append(text[last:])
    return "".join(out), [*at, *range(last, len(text) + 1)]


def marks(text: str, names: list[tuple[str, str]], dob: dt.date, day: dt.date, others: tuple = ()) -> list[dict]:
    """What speaks against this chart: [{"id", "kind": name | age | birthday | said, "quote", "at": where its sentence begins, "value"}]. names = (first, last) as they are and were; others = people
    who are nobody else either (the physician)."""
    flat, place = _short(text)
    flat = _DOT.sub(lambda m: m[1].replace(".", " ") + " ", flat.replace("’", "'"))       # the same length
    spans, out, words = _sentences(flat), {}, 0
    real = (day - dob).days / 365.25
    known, times = 0 <= real <= 115, {}
    for i, (a, b) in enumerate(spans):
        s, after = flat[a:min(b, a + LONG)], flat[spans[i + 1][0]:min(spans[i + 1][1], spans[i + 1][0] + LONG)] if i + 1 < len(spans) else ""
        before = " ".join(flat[max(x, y - LONG):y] for x, y in spans[max(0, i - 2):i])

        def add(kind, value, start=0, end=len(s), a=a, name=None):          # places inside this sentence; the quote is the text's own
            if kind == "said":        # a second "Next patient." is another one: a Yes to the first says nothing about it
                times[value] = n = times.get(value, 0) + 1
                value += f" {n}" if n > 1 else ""
            out.setdefault(_id(kind, value), {"name": name, "id": _id(kind, value), "kind": kind, "value": value, "quote": " ".join(text[place[a + start]:place[a + end]].split()).strip(" ,;:-–"), "at": place[a]})
        if (m := _MOVE.match(s)) and (m["title"] or m["name"][0].isupper() and not any(w.lower() in _no_names() - _SURNAMES for w in m["name"].split())) and not _BESIDE.search(s):
            add("said", patients.plain(s), name=m["name"])
        elif _ASKED.match(s) or (m := _NOT_THEM.match(s)) and _is_own(m["name"], names):
            add("said", patients.plain(s))
        elif _NEXT.match(s) and words >= _BEHIND and after:
            add("said", "next patient")
        else:
            m, who = _somebody(s, after, names)
            if who and _own(who, names, bool(m["title"]), others):
                who = None
            if who:
                end = m.end("name") - (len(m["name"]) - len(" ".join(who)) if m["name"].startswith(" ".join(who)) else 0)
                add("name", " ".join(map(patients.plain, who)), m.start("title") if m["title"] else m.start("name"), end)
            if known:
                _look_age(s, m.start("rest") if who else None, before, after, real, add)
        if known and (m := _BORN.search(s)) and (_OF_HER.match(s) or _named_before(s[:m.start()])) and not _BESIDE.search(s) and (said := _birthday(m["rest"], day)) and _other_day(said[0], said[1], dob):
            again = _BORN.search(after) or _TAKEN_BACK.search(after) or _TAKEN_BACK.search(m["rest"][len(said[2]):])
            more = _birthday(((after if again.string is after else again.string)[again.end():]).strip(" ,.:"), day) if again else None
            if not (more and not _other_day(more[0], more[1], dob)) and not (said[0] and all((day - d).days < 366 for d in said[0]) and real > 2 and re.search(r"birthday", s, I)):
                add("birthday", str(said[1] or said[0][0]), m.start(), m.start("rest") + len(said[2]))
        words += len(flat[a:b].split())
    return list(out.values())[:20]       # more than anybody reads: once these are answered, the next ones come


def _named_before(lead: str) -> bool:
    """"Patient Maria Garcia, DOB 5/5/1981": the birthday of the one who is named, the patient or not."""
    m = re.match(rf"^{_FILL}(?i:(?:this is|patient(?: is|'s name is|:)?|(?:the |my |our )?next patient(?: is)?)[\s,:]+)?(?i:{_TITLE}\s+)?(?P<name>{_FULL})\s*[,.:;-]?\s*$", lead)
    return bool(m) and not any(w.lower() in _no_names() - _SURNAMES for w in m["name"].split())


def _somebody(s: str, after: str, names) -> tuple:
    """(match, the words of the name) of a person this sentence surely presents as a patient of today, else (None, None)."""
    for rx in (_NAMED, _COMES):
        if not (m := rx.match(s)):
            continue
        who = _person(m)
        if not who:
            continue
        g, rest, title = m.groupdict(), m["rest"], (m["title"] or "").strip().lower()
        about = _WITH_KIN.sub(" ", rest)
        other = r"\b(?:his|him|he)\b" if title in ("mrs", "ms", "miss", "missus") else r"\b(?:her|hers|she)\b" if title in ("mr", "mister") else r"(?!)"
        if _KIN_RX.search(about) or _NOT_THIS.search(about) or re.search(other, rest, I) or _names_own(rest + " " + after, names) or _kin_of(after):
            return None, None
        bare = re.match(r"\W*$", rest)
        if g.get("sure") and (title and who[0][0].isupper() or len(who) > 1 and re.search(r"next (?:patient|one)|new patient|name|patient$", g["sure"], I)) or _WHO.match(rest) or _COMES_FOR.match(rest) or (title or len(who) > 1) and re.match(_AT_VISIT + _VISIT, rest, I):
            return m, who
        if bare and (title or len(who) > 1) and _THEN.match(after) and not _KIN_RX.search(_WITH_KIN.sub(" ", after)) and not _NOT_THIS.search(after) and not re.search(other, after, I):
            return m, who
    return None, None


_KIN_RX = re.compile(_KIN, I)


def _person(m) -> list[str] | None:
    """The words of the name that was said, if they surely are one. A word behind it that is none ("Mrs. Garcia Vision 20/40") is not part of it."""
    words, title, rest = m["name"].split(), bool(m["title"]), m["rest"]
    if re.match(r"['’]s?\b(?!\s+(?:here|back|in|a|an|\d))", rest) or re.search(r"['’]s?$", m["name"]):      # Mr. Miller's daughter
        return None
    is_word = lambda w: w.lower() in _no_names() and w.lower() not in _SURNAMES      # noqa: E731
    while len(words) > 1 and is_word(words[-1]):
        words.pop()
    if title:
        w = words[0].lower()
        return None if len(w) < 2 or is_word(w) and not words[0][0].isupper() or w in ("patient", "right", "left") else words
    if len(words) < 2 or own_words._drugs(" ".join(words)) or words[0].lower() in _no_names() or any(map(is_word, words)) or any(w.isupper() and len(w) > 1 for w in words):
        return None
    return words


def _kin_of(after: str) -> bool:
    """"This is Mrs. Garcia. She is his daughter." """
    return bool(re.match(rf"{_FILL}(?:he|she|they|this)(?:\s+is|'s|\s+are)\s+(?:(?:his|her|the|a|an|their|our|my|patient's|the patient's|[A-Z]\w+'s)\s+)+(?:\w+\s+)?{_KIN}|{_FILL}(?:his|her|the patient's) {_KIN}", after, I))


def _names_own(text: str, names) -> bool:
    """A word of the patient's name, written as a name."""
    return any(len(w) > 1 and re.search(rf"\b{re.escape(w)}\b", text) for pair in names for n in pair for w in n.split() if w[:1].isupper())


def _is_own(name: str, names) -> bool:
    """Exactly this patient's name: "This is not Otto.", and not "This is not Miller Fisher syndrome"."""
    said = patients.plain(name)
    return any(said in (patients.plain(first), patients.plain(last), patients.plain(f"{first} {last}")) for first, last in names)


def _look_age(s: str, behind: int | None, before: str, after: str, real: float, add) -> None:
    behind_name, shift = (s[behind:], behind) if behind is not None else (None, 0)
    if behind_name is not None:
        m = re.match(rf"^{_AGE_BEHIND}(?P<rest>.*)$", behind_name, I | re.S) or re.match(r"^\s*,\s*(?P<n>\d{1,2})(?=\s*(?:,|\.|$))(?P<rest>.*)$", behind_name, re.S)
        plain = True
    else:
        m = _OLD.match(s) or _SHORT.match(s) or _JUST.match(s)
        person = re.match(rf"\s*,?\s*{_LOOKS}{_PERSON}\b(?!['’]s)", m["rest"], I) if m else None
        plain = bool(m) and (m.re is not _OLD or not person and bool(re.match(r"\s*(?:,\s*)?(?:with|here|presents|presenting|complaining|who (?:has|is here|presents)|has)\b", m["rest"], I)) or bool(person and _GOES_ON.match(m["rest"][person.end():]))
                             or not person and bool(re.match(rf"{_FILL}{_SUBJECT}", s, I)) and bool(re.match(r"\s*(?:$|[.,;]|and\b|with\b|who\b|here\b|today\b|now\b)", m["rest"], I)))
    if not m or not plain or m.groupdict().get("year") and not m["old"]:       # "She is 6 years out from surgery"
        return
    if _NOT_NOW.search(m["rest"]) or re.search(r"\b(?:graft\w*|tissue|donor|cadaver\w*|eye bank|cell count|records?|outside note|note reads|exposure|report(?:s|ed)?|read)\b", before + " " + s[:m.start("n")] if behind_name is None else before, I):
        return
    if behind_name is None and re.match(rf"{_FILL}(?:he|she)\b", s, I) and _NOT_THIS.search(before):      # "Ana Ruiz is here interpreting. She is 30 years old."
        return
    if re.search(r"(?:\d|\b(?:" + "|".join(_TENS) + r"))[.,]?$", before.strip(), I):      # "He is a 70. 5 year old male": the engine cut the number
        return
    if behind_name is None and (_KIN_RX.search(s[:m.start("n")]) or _KIN_RX.search(before)):      # "Her son came along. He is 45 years old."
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
    known: int | None = Field(None, ge=0)         # spoken_words.Words.known: how old the text on that screen is


class Where(Said):
    named: str = Field("", max_length=100)       # the name in "move this note to Maria Garcia", told to the assistant: it stands in no dictation


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=100000)
    start: int = Field(0, ge=0)                  # what goes: from here to the end. 0 = all of it
    to: UUID
    expected_revision: int = Field(0, ge=0)      # of the words kept for this visit, as in spoken_words.py
    draft_version: int | None = Field(None, ge=0)      # the note that stood on that screen, 0 = none: one that was made in another window since is not moved unseen
    known: int | None = Field(None, ge=0)         # spoken_words.Words.known: how old the text on that screen is
    note: Literal["stays", "goes"] | None = None      # whose the note here is, when that cannot be known (`whose_note` of the list says "ask")
    leave_out: bool = False                      # what only the note holds does not stay here as words: the physician saw it, and it is the other patient's, too


def _names(e) -> list[tuple[str, str]]:
    """The names of this chart, now and before (deid.NAMES: one per line)."""
    return [(f, n) for f in e["first_name"].split("\n") for n in e["last_name"].split("\n")]


def _against(conn, e, user, text: str, since: int | None) -> list[dict]:
    """The marks nobody has answered yet. The physician's own name is never another patient's."""
    me = (conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone() or {}).get("full_name") or ""
    me = [w for w in me.split() if patients.plain(w).strip(".") not in patients.TITLES | {"dr", "md", "do", "od"}]
    found = marks(text, _names(e), e["dob"], e["date_of_service"], ((" ".join(me[:-1]), me[-1]),) if len(me) > 1 else ())
    found = moved_away(conn, e["encounter_id"], text, since) + found
    seen = {r["item"] for r in conn.execute("SELECT item FROM assistant_kept WHERE encounter_id = %s AND kind = 'seen' AND item = ANY(%s)", (e["encounter_id"], [m["id"] for m in found])).fetchall()} if found else set()
    return [m for m in found if m["id"] not in seen]


def _tokens(text: str) -> list[str]:
    return [w for w in (patients.plain(x) for x in text.split()) if w]


def _spans(text: str) -> list[tuple[int, int]]:
    """Where each of the _tokens stands."""
    return [m.span() for m in re.finditer(r"\S+", text) if patients.plain(m[0])]


def _covered(a: list[str], b: list[str], least: int = 4) -> list[bool]:
    """Which words of a stand in a row of at least `least` words that b holds, too. (Not difflib: a text of one word said a thousand times took it many seconds.)"""
    rows, out = {tuple(b[i:i + least]) for i in range(len(b) - least + 1)}, [False] * len(a)
    for i in range(len(a) - least + 1):
        if tuple(a[i:i + least]) in rows:
            out[i:i + least] = [True] * least
    return out


def _plain_sentences(text: str) -> list[str]:
    """Its sentences without capitals, spaces and stops; signs and points inside stay ("-2.00")."""
    return [" ".join(w.strip(".,;:!?") for w in text[a:b].casefold().split()) for a, b in _sentences(text)]


def _stands(words: str, there: str) -> tuple[int, int] | None:
    """Where these words stand there as whole sentences, all of them in a row: (from, to) counted in sentences. "Macular edema right eye." does not stand in "No macular edema right eye."."""
    a, b = _plain_sentences(words), _plain_sentences(there)
    return next(((i, i + len(a)) for i in range(len(b) - len(a) + 1) if b[i] == a[0] and b[i:i + len(a)] == a), None) if a else None


def brought_back(conn, encounter_id, text: str, since: int | None) -> list[tuple[dict, int, int]]:
    """What was moved from here to another patient's visit and stands in this text again, whole or a part of it: [(entry, from, to)], the first place.
    Only a text that is OLDER than the move is looked at: that of a second window, or of a note that was being made meanwhile. since = the revision of the kept words which that text
    is known to hold (the window says it, None = it does not know). What is dictated after the move is new, however much two patients' normal exams sound alike, and is never asked about."""
    old = [w for w in spoken_words.away(conn, encounter_id) if w["n"] > (since or 0)]
    if not old or not (here := _tokens(text)):
        return []
    seen = {r["item"] for r in conn.execute("SELECT item FROM assistant_kept WHERE encounter_id = %s AND kind = 'seen' AND item = ANY(%s)", (encounter_id, [_moved_id(w) for w in old])).fetchall()}
    out, spans = [], _spans(text)
    for w in old:
        went = _tokens(w["words"])
        if _moved_id(w) in seen or not went:
            continue
        row = _covered(here, went, min(4, len(went)))
        at = [(spans[i][0], spans[(row.index(False, i) if False in row[i:] else len(row)) - 1][1])] if (i := row.index(True) if True in row else -1) >= 0 else []
        theirs = {" ".join(t) for a, b in _sentences(w["words"]) if not set(t := _tokens(w["words"][a:b])) <= _NORMAL}
        at += [(a, b) for a, b in _sentences(text) if " ".join(_tokens(text[a:b])) in theirs]          # "Assessment: glaucoma OU."
        if at:
            out.append((w, *min(at)))
    return out


def _moved_id(w: dict) -> str:
    return _id("moved", f"{w['n']} {' '.join(_tokens(w['words']))}")      # moved once more = asked about once more


def moved_away(conn, encounter_id, text: str, since: int | None) -> list[dict]:
    """The marks for them. "Yes, they belong here" is remembered, for exactly that move."""
    return [{"id": _moved_id(w), "kind": "moved", "quote": " ".join(text[a:b].split()[:8]), "at": a, "value": w["to"], "name": None} for w, a, b in brought_back(conn, encounter_id, text, since)]


def before_a_note(conn, e, user, text: str, asked: list[str] | None, since: int | None, again: bool = False) -> None:
    """No note is made, and nothing leaves the clinic, while the words speak of somebody else and the physician has not said that the chart is right.
    asked = the marks they answered with "Yes". None: a screen that cannot ask (the old visit screen) goes on as before, except with words that were moved away. since: as in brought_back.
    again: the visit is locked now and the note is made; were its words moved to another visit while it was being made?"""
    marks_ = moved_away(conn, e["encounter_id"], text, since) if again or asked is None else _against(conn, e, user, text, since)
    if left := [m for m in marks_ if m["id"] not in (asked or ())]:
        why = "these words were moved to another patient's visit" if all(m["kind"] == "moved" for m in left) else "the dictation speaks of somebody else"
        why += ". Take them out of the text, or open the visit again to see what stands here now" if asked is None else ""
        raise pd._err(409, "wrong_chart", f"Is this the right chart? No note was made: {why}.", marks=[_out(m) for m in left])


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
    return {"marks": [_out(m) for m in _against(conn, e, user, body.text, body.known)]}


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
    found = moved_away(conn, encounter_id, body.text, body.known) + marks(body.text, names, e["dob"], e["date_of_service"])
    asked = " ".join(w for w in body.named.replace(".", " ").split() if patients.plain(w) not in patients.TITLES)
    meant = ([{"kind": "said", "name": asked}] if asked else []) + found
    out = [{**{k: r[k] for k in ("encounter_id", "patient_id", "first_name", "last_name", "dob", "chief_complaint", "note_started", "recorded")}, "age": years(r["dob"], e["date_of_service"]),
            "signed": r["status"] not in ("queued", "in-progress"), "named": _fits(r, meant)} for r in rows]
    out = sorted((v for v in out if v["named"] or not v["signed"]), key=lambda v: not v["named"])
    audit.read(conn, "patients", out, "patient_id")
    audit.read(conn, "encounters", out, "encounter_id")
    recorded, note = conn.execute("SELECT 1 FROM ambient_sessions WHERE encounter_id = %s", (encounter_id,)).fetchone(), pd._latest_ai(conn, encounter_id)
    who = body.named.strip() if asked else next((m["quote"] if m["kind"] == "name" else m["name"] for m in found if m["kind"] == "name" or m["name"]), None)
    return {"visits": out, "missing": None if any(v["named"] for v in out) else who, "marks": [_out(m) for m in found], "note": bool(note), "recorded": bool(recorded), "entered": _entered(conn, e, user),
            "pressed": _pressed(conn, encounter_id, body.text),
            "whose_note": [_whose_note(note["transcript"] or "", body.text, at) for at in sorted({0, *(m["at"] for m in found)})] if note else []}      # for all of the words, and from each mark on


def _entered(conn, e, user) -> list[dict]:
    """What this physician did on this chart since the visit was opened and still counts: {"kind", "id", "text"}. The kinds "read", "asked", "off", "target", "lenses" have no button here: they are undone where they were done."""
    mine = {(r["table_name"], r["record_id"]) for r in conn.execute(
        "SELECT table_name, record_id FROM audit_logs WHERE user_id = %s AND action = 'CREATE' AND \"timestamp\" >= %s AND table_name IN ('allergies', 'problems', 'medications')",
        (user["sub"], e["created_at"])).fetchall()}
    lists, pid, out = chart_lists(conn, e["patient_id"], active_only=True), e["patient_id"], []
    for table, key, name in (("allergies", "allergy_id", "substance"), ("problems", "problem_id", "description"), ("medications", "med_id", "name")):
        out += [{"kind": table, "id": r[key], "text": r[name]} for r in lists[table] if (table, str(r[key])) in mine]
    since = {"p": pid, "u": user["sub"], "t": e["created_at"], "e": e["encounter_id"]}
    for kind, table, sql in (("next-time", "next_time_notes", "SELECT next_id AS id, words AS text FROM next_time_notes WHERE patient_id = %(p)s AND written_by = %(u)s AND encounter_id = %(e)s AND ended_at IS NULL ORDER BY written_at"),
                             ("treatments", "treatments", "SELECT treatment_id AS id, concat_ws(' ', name, drug, eye) AS text FROM treatments WHERE patient_id = %(p)s AND recorded_by = %(u)s AND recorded_at >= %(t)s AND removed_at IS NULL ORDER BY recorded_at"),
                             ("target", "iop_targets", "SELECT DISTINCT ON (eye) target_id AS id, 'target pressure ' || eye || ' ' || coalesce(mmhg::text, 'taken away') AS text FROM iop_targets WHERE patient_id = %(p)s AND set_by = %(u)s AND set_at >= %(t)s ORDER BY eye, set_at DESC"),
                             ("read", "imaging_reads", "SELECT r.read_id AS id, 'what you read on a scan: ' || left(coalesce(r.interpretation, r.reason), 80) AS text FROM imaging_reads r JOIN imaging_studies s USING (study_id, clinic_id) WHERE s.patient_id = %(p)s AND r.reviewed_by = %(u)s AND r.recorded_at >= %(t)s ORDER BY r.recorded_at"),
                             ("asked", "chart_reviews", "SELECT DISTINCT ON (list) review_id AS id, list || ' gone through with the patient' AS text FROM chart_reviews WHERE patient_id = %(p)s AND reviewed_by = %(u)s AND reviewed_at >= %(t)s ORDER BY list, reviewed_at DESC"),
                             ("lenses", "prescriptions", "SELECT rx_id AS id, 'a contact lens prescription' AS text FROM prescriptions WHERE encounter_id = %(e)s AND kind = 'contacts' ORDER BY created_at"),
                             ("use", "medications", "SELECT med_id AS id, name || ': \u201c' || use_words || '\u201d' AS text, use_words AS words FROM medications WHERE patient_id = %(p)s AND use_by = %(u)s AND use_encounter = %(e)s AND status = 'active' ORDER BY name"),      # what the patient really takes (told_meds_routes.py)
                             ("off", "medications", "SELECT med_id AS id, name || ' stopped' AS text FROM medications WHERE patient_id = %(p)s AND stopped_by = %(u)s AND stopped_at >= %(t)s ORDER BY stopped_at"),
                             ("off", "allergies", "SELECT allergy_id AS id, 'allergy to ' || substance || ' taken off' AS text FROM allergies WHERE patient_id = %(p)s AND removed_by = %(u)s AND removed_at >= %(t)s ORDER BY removed_at"),
                             ("off", "problems", "SELECT problem_id AS id, description || ' ended' AS text FROM problems WHERE patient_id = %(p)s AND ended_by = %(u)s AND ended_at >= %(t)s ORDER BY ended_at")):
        rows = conn.execute(sql, since).fetchall()
        audit.read(conn, table, rows, "id")
        out += [{"kind": kind, **r} for r in rows]
    return out + [{"kind": "reminder", "id": r["item"], "text": r["text"]} for r in assistant_kept.reminders(conn, e["encounter_id"])]


_NORMAL = frozenset(("lids lid lashes conjunctiva conjunctivae cornea corneas anterior chamber chambers ac iris irides lens lenses vitreous disc discs disk disks nerve nerves optic macula maculas vessels periphery retina retinas fundus "
                     "pupils pupil motility fields slit lamp exam dilated the and with is are both eyes eye ou od os right left all in normal clear quiet deep flat attached round reactive healthy pink sharp full white clean unremarkable good within limits").split())


def _own_words(text: str) -> list[str]:
    """The _tokens of the sentences that are more than "Cornea clear both eyes.": the normal exams of two patients sound the same and say nothing about whose they are."""
    said = [t for a, b in _sentences(text) if (t := _tokens(text[a:b])) and not set(t) <= _NORMAL]
    return [w for t in said for w in t] or _tokens(text)


def _made_of(transcript: str, moved: str, rest: str) -> bool:
    """Was this draft made of words that go? One made of what stays is still this patient's note, also when a word of it was corrected since."""
    if spoken_words._in(transcript, rest):
        return False
    said, stays, goes = _tokens(transcript), _tokens(rest), _tokens(moved)
    for n in range(min(len(said), len(goes)), 0, -1):              # it reaches into what goes: "... return in 1 year. Next patient. This is"
        if said[-n:] == goes[:n] and (n > 3 or said[:-n] == stays):
            return True
    said, goes = _own_words(transcript), _own_words(moved)
    if set(said) <= _NORMAL:                               # a note of a normal exam alone
        goes = _tokens(moved)
    left = [not x for x in _covered(said, stays, 3)]
    if not any(left):
        return False
    alone = [w if k else f"\0{i}" for i, (w, k) in enumerate(zip(said, left, strict=True))]      # the words of it that stay are no evidence, however alike two eyes' exams sound
    in_moved = _covered(alone, goes, min(4, sum(left)))
    longest = max(len(list(g)) if k else 0 for k, g in itertools.groupby(in_moved))
    return sum(in_moved) > 0 and (longest >= 12 or sum(in_moved) * 2 >= sum(left))


def _whose_note(transcript: str, text: str, start: int) -> dict:
    """What becomes of the note when text[start:] is moved. "goes": the box still begins with its words, and some of them are moved. "stays": all its words stay, or it has nothing in common with
    what goes. Everything else is asked ("ask"): after the box was emptied or changed, nothing in the words tells a note of the other patient from that of one with the same disease. Three
    reviewers each broke the rule that guessed it. only = its sentences that stand in the box no more: they would be gone with it; both = its findings that are moved as well."""
    said, box, rest, gone = _written(transcript), _written(text), text[:start], text[start:]
    stays = {"at": start, "note": "stays", "only": "", "both": ""}
    if not said or not gone.strip() or _stands(transcript, rest):
        return stays
    normal = set(_tokens(transcript)) <= _NORMAL           # everybody's normal exam: nothing in it says whose it is
    if box[:len(said)] == said and (len(said) == len(box) or not normal):
        return {**stays, "note": "goes" if len(said) > len(_written(rest)) else "stays"}
    lines = [transcript[a:b].strip() for a, b in _sentences(transcript)]
    here, there = set(_plain_sentences(rest)), set(_plain_sentences(gone))
    both = [x for x in lines if _flat(x) in there and _flat(x) not in here]
    more = [x for x in both if not set(_tokens(x)) <= _NORMAL]
    only, order = " ".join(x for x in lines if _flat(x) not in here | there), iter(_plain_sentences(text))
    if more and not only and all(any(y == _flat(x) for y in order) for x in lines):      # something was only put in front of its words, or between them
        return {**stays, "note": "goes"}
    if not (both or _findings(transcript) & _findings(gone) - _findings(rest)):
        return stays
    return {**stays, "note": "ask", "only": only, "both": " ".join(more or both)}


_SMALL = frozenset("""a an about after again all also am and any are as at be been before but by come day days did do does every few follow followup for from had has have he her here him his i if in is it its last later mild month
    months more much my new next night no not now of old on one or other our out over patient per plan assessment impression pm return returns same see seen severe she since so some still that the their them then there these they this those three
    time times to today tomorrow twice two up us use using vision acuity pressure pressures iop va was we week weeks well were when which will with wrong chart year years yes you your eye eyes once daily start continue stop""".split())


def _findings(text: str) -> set[str]:
    """What may tell whose words these are: every word that is no small one, no number and no part of a normal exam, by its beginning ("tears", "tear")."""
    return {w[:5] if len(w) > 5 else w.rstrip("s") for w in _tokens(text) if len(w) > 2 and w.isalpha() and w not in _SMALL and w not in _NORMAL}


def _written(text: str) -> list[str]:
    """Its words as they are written, without capitals and the signs around them ("-2.00" is not "+2.00")."""
    return [w for x in text.casefold().split() if (w := x.strip(".,;:!?"))]


def _flat(sentence: str) -> str:
    return " ".join(_plain_sentences(sentence))


def _pressed(conn, encounter_id, text: str, versions: list[int] | None = None) -> list[str]:
    """Sentences told to the assistant for the note here ("He is allergic to sulfa.", "Order an OCT both eyes."): they stand in no dictation, so they would be lost with the note. versions: of these drafts only."""
    ai, row = pd._latest_ai(conn, encounter_id), pd._latest_rev(conn, encounter_id)
    if not ai or versions is not None and ai["version"] not in versions:
        return []
    told = told_mod.of(ai["content"].get("told"), pd.DraftContent(**row["content"]) if row and row["source_draft_version"] == ai["version"] else None)
    return [t for t in told if not told_mod.own_row(t) and not t.startswith("{") and spoken_words._flat(t) not in spoken_words._flat(text)]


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
    rest, gone = body.text[:body.start].strip(), body.text[body.start:].strip()
    there, note = spoken_words.stored(conn, body.to), pd._latest_ai(conn, body.to)
    before, version = (there["words"], there["draft_version"]) if there["words"] else (note["transcript"], note["version"]) if note else ("", 0)
    earlier = [w for w, *_ in brought_back(conn, encounter_id, gone, body.known)]
    if lost := [w for w in earlier if w["to"] != str(body.to) or not _stands(w["words"], before)] + [w for w, *_ in brought_back(conn, encounter_id, rest, body.known)]:
        whom = conn.execute("SELECT p.patient_id, p.first_name, p.last_name FROM encounters e JOIN patients p USING (patient_id, clinic_id) WHERE e.encounter_id = %s", (lost[0]["to"],)).fetchall()
        audit.read(conn, "patients", whom, "patient_id")
        raise pd._err(409, "already_moved", "Nothing was moved: words that stand here were moved to " + (f"{whom[0]['first_name']} {whom[0]['last_name']}’s visit" if whom else "another patient’s visit")
                      + " before, from another window. Take those words out of the text here first; what else stands here stays.")
    if kept["revision"] != body.expected_revision and kept["words"] and spoken_words._flat(kept["words"]) not in spoken_words._flat(body.text):
        raise pd._err(409, "newer_words", "Other words were dictated for this visit in another window. Nothing was moved.", kept=kept)
    if not gone:
        raise pd._err(422, "nothing_to_move", "There are no words to move.")
    if body.draft_version is not None and body.draft_version != ((pd._latest_ai(conn, encounter_id) or {}).get("version") or 0):
        raise pd._err(409, "newer_note", "Another note was made for this visit in another window. Nothing was moved: open the visit again and look at it first.")
    drafts = conn.execute("SELECT version, transcript FROM notes WHERE encounter_id = %s AND kind = 'ai_draft' ORDER BY version", (encounter_id,)).fetchall()
    last, back = drafts[-1] if drafts else None, []
    whose_ = _whose_note(last["transcript"] or "", body.text, body.start) if last else None
    if whose_ and whose_["note"] == "ask" and body.note is None:
        raise pd._err(409, "whose_note", "Nothing was moved: it is not clear whose the note here is.", whose_note=whose_)
    goes = bool(whose_) and (body.note or "goes" if whose_["note"] == "ask" else whose_["note"]) == "goes"
    theirs = [d["version"] for d in drafts[:-1] if _made_of(d["transcript"] or "", gone, rest)] + ([last["version"]] if goes else [])
    if goes:                                               # the note on the screen goes
        back = [] if body.leave_out else [whose_["only"]]
        own = next((d for d in reversed(drafts) if d["version"] not in theirs), None)
        if own and not spoken_words._in(own["transcript"], rest):
            # An older note never comes back as the note: it had been replaced. Were its words not corrected into the later one but simply gone from the box, they stand in the box again: nobody but the physician knows whose they are.
            was, by = _own_words(own["transcript"]), _own_words(last["transcript"] or "")
            back = [own["transcript"], *back] if sum(_covered(was, by, 1)) * 2 < len(was) else back
            theirs = [d["version"] for d in drafts]
    left = max((d["version"] for d in drafts if d["version"] not in theirs), default=0)
    pressed = _pressed(conn, encounter_id, body.text, theirs)
    rest = "\n".join(x for x in (*back, rest) if x)
    if not rest:
        gone = "\n".join([gone, *pressed])
    elif pressed:                                          # whose they were nobody knows: they stay where they were told, and stand in the box
        rest = "\n".join([rest, *pressed])
    new = _not_there(gone, before, [w["words"] for w in earlier])
    words = "\n".join(x for x in (before.rstrip(), new) if x)
    if len(words) > 100000:
        raise pd._err(422, "too_long", "Too many words stand at that visit already. Nothing was moved.")
    if theirs:
        conn.execute("SELECT draft_moved(%s, %s, %s)", (encounter_id, body.to, theirs))
    if new or there["words"]:
        spoken_words.put(conn, body.to, words, version)
    held = left and any(d["version"] == left and spoken_words._flat(d["transcript"]) == spoken_words._flat(rest) for d in drafts)
    spoken_words.put(conn, encounter_id, "" if held else rest, left)
    revision = spoken_words.stored(conn, encounter_id)["revision"]
    spoken_words.put_away(conn, encounter_id, [*spoken_words.away(conn, encounter_id), {"words": gone, "to": str(body.to), "n": revision}][-20:])
    if was := spoken_words.away(conn, body.to):            # moved back to where they came from: they belong here after all, and only they
        spoken_words.put_away(conn, body.to, [{**w, "words": x} for w in was if _tokens(x := _without(w["words"], gone))])
    # "Wrong chart." is over once the words are where they belong. A name or an age that does not fit there either is asked about there again
    for m in marks(words, _names(to), to["dob"], to["date_of_service"]):
        if m["kind"] == "said" and m["at"] >= len(words) - len(new):
            conn.execute("INSERT INTO assistant_kept (encounter_id, item, kind) VALUES (%s, %s, 'seen') ON CONFLICT DO NOTHING", (body.to, m["id"]))
    return {"to": body.to, "words": rest, "revision": revision, "note_gone": goes, "draft_version": left}


def _without(words: str, gone: str) -> str:
    """These words without the rows of them that stand in `gone`."""
    a, g, spans = _tokens(words), _tokens(gone), _spans(words)
    out, at = [], 0
    for (i, j), there in zip(spans, _covered(a, g, max(1, min(4, len(a), len(g)))), strict=True):
        if there:
            out.append(words[at:i])
            at = j
    return " ".join(x.strip() for x in (*out, words[at:]) if x.strip())


def _not_there(gone: str, before: str, earlier: list[str]) -> str:
    """What of these words does not stand at that visit yet: a second window that still showed them moves nothing twice. When unsure they are said twice, never lost."""
    if _stands(gone, before):
        return ""
    for w in sorted(earlier, key=len, reverse=True):
        if (at := _stands(w, gone)) and _stands(w, before):
            all_ = _sentences(gone)
            gone = "\n".join(x for x in (gone[:all_[at[0]][0]].strip(), gone[all_[at[1] - 1][1]:].strip()) if x)
    return gone
