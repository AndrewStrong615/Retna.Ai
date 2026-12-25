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
import re
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, cds, db, diagnoses, letters, own_words, redness, test_results
from . import main
from .main import _own_open_encounter, app, conn_for

I = re.I
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
KINDS = {"fundus_photo": "Fundus photo", "oct_macula": "OCT of the macula", "oct_nerve": "OCT of the optic nerve", "visual_field": "Visual field test", "outside_report": "Outside report"}
PAIRS = [("va_sc", "Vision without correction"), ("va_cc", "Vision with correction"), ("iop", "Eye pressure"), ("refraction", "Glasses measurement"), *letters.EXAM]
WHOLE = [("eom", "Eye movements"), ("test_results", "Tests"), ("assessment_text", "Assessment"), ("plan_text", "Plan")]
MOST = {"chart": 12, "visits": 8}          # shown at once; how many more there are is said


# ---------- what a question looks for ----------

# one thing, by whatever name it stands in the record. The first pattern: how it is asked for; the second: how it may be written
SAME = [(re.compile(rf"\b(?:{a})\b", I), re.compile(rf"\b(?:{b or a})\b", I)) for a, b in (
    (r"(?:eye |intraocular )?pressures?|iops?|i\.?o\.?p\.?|tensions?", r"pressures?|iops?|tensions?"),
    (r"visual acuit(?:y|ies)|acuit(?:y|ies)|visions?|eye ?sight|bcva|va", r"visions?|(?:visual )?acuity|bcva|va"),
    (r"anti-?\s?vegfs?(?: injections?| shots?)?", r"anti-?\s?vegfs?|eylea|aflibercept|avastin|bevacizumab|vabysmo|faricimab|lucentis|ranibizumab|beovu|brolucizumab|susvimo|pavblu|byooviz|cimerli|mvasi"),
    (r"(?:intravitreal )?(?:injections?|injected|shots?)", r"injections?|injected|shots?|ivi|intravitreal|eylea|aflibercept|avastin|bevacizumab|vabysmo|faricimab|lucentis|ranibizumab|beovu|brolucizumab|ozurdex|iluvien|yutiq|triesence|syfovre|izervay"),
    (r"lasers?(?: (?:surgery|treatments?))?|lasered", r"lasers?|slt|alt|lpi|pi|iridotom\w+|yag|capsulotom\w+|prp|photocoagul\w+|barrier"),
    (r"(?:eye )?(?:surger(?:y|ies)|operations?|operated(?: on)?|procedures?)", r"surger(?:y|ies)|surgical|operat\w+|post-?\s?op\w*|procedures?|phaco\w*|ce/?iol|(?:cataract|lens) extraction|(?:artificial|intraocular) lens\w*|p[cs]?-?iol|iols?|pseudophak\w+|trabec\w*|tube shunt|"
     r"(?:ahmed|baerveldt)\w*|i-?stent|migs|vitrectom\w*|ppv|buckle|lasik|prk|dmek|dsaek|\w*keratoplast\w*|blepharoplast\w*|excision|implant\w*"),
    (r"allerg(?:y|ies|ic)(?: to)?|reactions?|reacted(?: to)?", r"allerg\w*|react(?:ion|ions|ed)|rash\w*|hives|anaphyla\w*|intoleran\w*"),
    (r"side effects?|tolerat\w+|bother(?:s|ed|ing)?", r"side effects?|burn\w*|sting\w*|stung|itch\w*|irritat\w*|redness|allerg\w*|react(?:ion|ions|ed)|rash\w*|(?:in)?toler\w*|fatigue|tired\w*|dizz\w*|short\w* of breath|darken\w*"),
    (r"blood thinners?|anti-?\s?coagula\w+", r"blood thinners?|anti-?\s?coagula\w+|warfarin|coumadin|eliquis|apixaban|xarelto|rivaroxaban|pradaxa|dabigatran|plavix|clopidogrel|brilinta|ticagrelor|aspirin|heparin|lovenox"),
    (r"glasses|spectacles?|refractions?|refracted", r"glasses|spectacles?|refract\w+|manifest"),
    (r"contacts|contact lens(?:es)?", r"contacts?(?: lens(?:es)?)?|scleral lens\w*|cl wear\w*"),
    (r"(?:retinal )?nerve fib(?:er|re) layer|rnfl|nfl", r"nerve fib(?:er|re) layer|rnfl|nfl|OCT of the optic nerve"), (r"(?:optic )?nerves?|cups?|cupping|c/?d(?: ratios?)?|discs?|disks?", r"(?:optic )?nerves?|cups?|cupping|c/?d|discs?|disks?|rims?|rnfl|notch\w*"),
    (r"flash(?:es|ing)?(?: (?:of )?lights?)?|photopsias?", r"flash\w*|photopsia\w*"), (r"floaters?", r"floaters?|floating spots?"),
    (r"pain(?:ful)?|hurts?|hurting|aches?|aching|sore", r"pain\w*|hurt\w*|ach(?:e|es|ing)|sore\w*|discomfort"), (r"red(?:ness)?(?: eyes?)?", r"red(?:ness)?|inject(?:ion|ed)|hyperemi\w*"),
    (r"refer(?:s|red|rals?|ring)?(?: (?:to|out))?|consults?|consultations?", r"refer\w*|consult\w*"), (r"(?:phone )?call(?:s|ed|ing)?|phoned", r"call(?:s|ed|ing)?|phon(?:e|ed)"),
    (r"miss(?:ed|es|ing)? (?:(?:an?|any|her|his|their|the) )?(?:visits?|appointments?)|no[- ]?shows?|(?:not|n't) (?:show up|come)", r"missed|no[- ]?show\w*"),
    (r"next (?:visit|appointment)|(?:coming|come|be|due) back|appointments?|booked|scheduled|return visit", r"booked|return visit|appointments?"),
    (r"targets?(?: pressures?)?|goal pressures?", r"targets?|goal"), (r"dilat(?:ed|ion|e)(?: exams?)?", r"dilat\w+|dfe"), (r"smok(?:e|es|er|ing)|tobacco", r"smok\w+|tobacco|vap(?:es?|ing)"),
    (r"(?:hydroxy)?chloroquine|plaquenil|hcq", None), (r"(?:sugars?|a1c|hba1c|glucose)", r"sugars?|a1c|hba1c|glucose|hemoglobin a1c"), (r"blood pressures?|hypertension|bp", r"blood pressure|(?<!ocular )hypertension|bp|htn"),
    (r"strokes?|tias?", r"strokes?|tias?|cva"), (r"family(?: history)?", r"family|famil\w+|mother|father|sister|brother|parents?|grand\w+|siblings?|aunt|uncle|fhx?"),
    (r"lids?|eyelids?", r"lids?|eyelids?|ptosis|blephar\w*"), (r"angles?|gonio(?:scopy)?", r"angles?|gonio\w*"), (r"thickness(?:es)?|pachymetry|pachy|cct", r"thickness\w*|pachy\w*|cct|microns?"))]
# a whole family of drugs asked for by its name -> cds.DRUGS' family, or names of our own
FAMILIES = [(re.compile(rf"\b(?:{a})\b", I), f) for a, f in (
    (r"(?:cortico)?steroids?(?: drops?)?|cortisone", ("corticosteroid",)), (r"beta[- ]?blockers?", ("beta blocker",)), (r"nsaids?|anti-?\s?inflammator(?:y|ies)", ("nsaid",)), (r"sulfa(?: drugs?)?", ("sulfa",)),
    (r"antibiotics?", ("aminoglycoside", "cephalosporin", "fluoroquinolone", "macrolide", "penicillin", "sulfa", "tetracycline")), (r"anti-?\s?virals?", ("acyclovir", "ganciclovir", "penciclovir")), (r"prostaglandins?(?: analogs?)?", ("latanoprost",)))]
FAMILY_WORDS = {"corticosteroid": r"(?:cortico)?steroids?", "beta blocker": r"beta[- ]?blockers?", "nsaid": r"nsaids?", "latanoprost": r"prostaglandins?|bimatoprost|lumigan|travoprost|travatan|tafluprost|zioptan|vyzulta",
                "fluoroquinolone": r"antibiotics?", "sulfa": r"sulfa", "acyclovir": r"anti-?virals?"}
_EYE = [("OU", re.compile(r"\b(?:both eyes?|each eye|either eye|o\.?u\.?)(?!\w)", I)), ("OD", re.compile(r"\b(?:(?:the )?right (?:eye|side)|(?:in|on) the right|o\.?d\.?)(?!\w)", I)), ("OS", re.compile(r"\b(?:(?:the )?left (?:eye|side)|(?:in|on) the left|o\.?s\.?)(?!\w)", I))]
# words that ask and look for nothing by themselves
SMALL = set("""a an the and or of in on at to for from with by about into over than as is are was were be been being am do does did done has have had having can could would should will shall may might must
    i me my we us our you your she he they her him them his hers their it its this that these those there here who whom whose what what's whats which when when's where why how hows if so then not no any some all every each ever never
    chart please tell show find look looking looked search give get got see saw seen know knew check open pull bring read list say says said ask asked asking talk talked mention mentioned mentions discuss discussed discussion write wrote written note notes noted record records recorded history hx file
    patient patients patient's pt eye eyes visit visits time times day days ago long many much often last latest previous prior recent recently most past earlier before after since until during first now today current currently still yet again already
    use used using uses take takes taking took taken put try tried start started starting starts begin began begun stop stopped stopping stops quit discontinue discontinued off up out going go goes went gone come came happen happened happens change changed changes switch switched
    reason because due result results drug drugs drop drops medicine medicines medication medications med meds anything something nothing everything thing things else other another one ones problem problems issue issues treat treated treatment treatments therapy
    test tests testing exam exams scan scans finding findings doctor dr hey ok okay uh um er also just really actually ever been hello thanks thank make made kind sort like same new old think back doing done getting having gotten highest lowest regular regularly happen situation year years month months week weeks once twice number total count counted""".split())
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
_MONTH = r"(?P<m>january|february|march|april|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct(?= \d)|nov|dec|may(?= \d{4}))\.?"
_COUNT = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {"a": 1, "couple of": 2, "few": 3}
_N = r"(?P<n>\d{1,2}|" + "|".join(sorted(_COUNT, key=len, reverse=True)) + ")"
_UNIT = {"day": 1, "week": 7, "month": 30.44, "year": 365.25}
_LAST_N = re.compile(rf"\b(?:(?:in|over|during|within|for|since) )?(?:the )?(?:last|past) (?:{_N} )?(?P<u>day|week|month|year)s?\b", I)
_AGO = re.compile(rf"\b(?:about |around |(?P<since>since ))?(?:a )?{_N} (?P<u>day|week|month|year)s? ago\b", I)
_BARE_MONTH = _MONTH.replace(r"oct(?= \d)|", "").replace(r"(?= \d{4})", "")        # "last OCT" is a scan
_THAT_MONTH = re.compile(rf"\b(?P<how>since|after|before|until|in|during|last)\s+{_BARE_MONTH}(?!\w)", I)
_WHEN = re.compile(rf"\b(?P<how>since|after|before|until|in|during|from|of)?\s*(?:{_MONTH}(?: of)?,?\s+)?(?P<y>(?:19|20)\d\d)\b", I)


@dataclass
class Group:
    said: str
    rx: re.Pattern
    drugs: frozenset = frozenset()          # the ingredients a combined drop must hold, all of them
    title: bool = False                     # a whole list, by the name of its entries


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


_NAME = {n: re.compile(rf"\b{re.escape(n)}\b".replace(r"\ ", r"\W+"), I) for n in cds.NAMES if len(n) > 3}


def _drug_rx(ingredients: frozenset) -> re.Pattern:
    """Every name under which these stand: generic and brand names, and the combined drops that hold them."""
    names = sorted((n for n, holds in cds.NAMES.items() if ingredients <= holds and len(n) > 3), key=len, reverse=True)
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


def _period(q: Question, today: dt.date) -> str:
    """The years of the question, taken out of it."""
    t = q.text
    m = _WHEN.search(t)
    if m or (m := _THAT_MONTH.search(t)):
        mon, how = MONTHS.get((m["m"] or "").lower()), (m["how"] or "").lower()
        y = int(m["y"]) if "y" in m.groupdict() else today.year - (mon > today.month)      # "in March" is the last one there was
        a = dt.date(y, mon or 1, 1)
        b = (dt.date(y + (mon == 12), mon % 12 + 1, 1) if mon else dt.date(y + 1, 1, 1)) - dt.timedelta(days=1)
        if how in ("since", "from"):
            q.since = a
        elif how == "after":
            q.since = b + dt.timedelta(days=1)
        elif how in ("before", "until"):
            q.until = a - dt.timedelta(days=1) if how == "before" else b
        else:
            q.since, q.until = a, b
    elif m := re.search(r"\b(?:last|this) year\b", t, I):
        y = today.year - ("last" in m[0].lower())
        q.since, q.until = dt.date(y, 1, 1), dt.date(y, 12, 31)
    elif m := _LAST_N.search(t):                                  # "last month" may be the one before this one, or the last thirty days: both are in it
        n = int(m["n"]) if (m["n"] or "").isdigit() else _COUNT.get((m["n"] or "").lower(), 0)
        q.since = today - dt.timedelta(days=round(n * _UNIT[m["u"].lower()])) if n else (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1) if m["u"].lower() == "month" else today - dt.timedelta(days={"day": 1, "week": 14, "year": 365}[m["u"].lower()])
        q.until = today
    elif m := _AGO.search(t):                                     # nobody means the day: half as long to half as long again, and the page says from when to when
        n = (int(m["n"]) if m["n"].isdigit() else _COUNT[m["n"].lower()]) * _UNIT[m["u"].lower()]
        q.since, q.until = today - dt.timedelta(days=round(n if m["since"] else n * 1.5)), None if m["since"] else today - dt.timedelta(days=round(n / 2))
    return t[:m.start()] + " " + t[m.end():] if m else t


def _spelled(t: str, words: set[str], q: Question) -> str:
    """A misheard or mistyped word is read as the nearest word of this record, a drug or a word of eye care, and the page says so. An ordinary word means itself: "layer" is no laser."""
    known = own_words._ordinary()

    def read(m):
        w = m[0].lower()
        if w in words or w in SMALL or w in known or cds.NAMES.get(w) or own_words._is_word(w, own_words._common()) or own_words._is_word(w, known) or any(x.startswith(_stem(w)) for x in words):
            return m[0]
        for among in (words, cds.NAMES, known):
            if near := difflib.get_close_matches(w, [x for x in among if x[0] == w[0] and len(x) > 4], 1, 0.78):
                q.read_as.append({"said": m[0], "as": near[0]})
                return near[0]
        return m[0]
    return re.sub(r"[A-Za-z]{5,}", read, t)


def understand(text: str, today: dt.date, words: set[str]) -> Question:
    """What to look for. `words`: all words of this record, so that a misheard or mistyped one is read as the word that stands there."""
    text = re.sub(r"[’‘]", "'", " ".join(text.split()))
    q = Question(text)
    q.many, q.first = bool(re.search(r"\bhow (?:many|often)\b|\bnumber of\b", text, I)), bool(re.search(r"\b(?:first|begin\w*|began|originally|start(?:ed)?)\b", text, I))
    q.soft = [b for a, b in SOFT if a.search(text)]
    t = _spelled(_period(q, today), words, q)
    for eye, rx in _EYE:
        if rx.search(t):
            q.eye = eye if q.eye is None else "OU"
            t = rx.sub(" ", t)
    taken: list[tuple[int, int, str, list, frozenset]] = []

    def claim(a: int, b: int, rx, drugs=frozenset()):
        """One stretch of words is one thing; two readings of the same words count as either. Whole words: "keratocon" is no word."""
        a, b = a - len(re.search(r"[A-Za-z]*$", t[:a])[0]), b + len(re.match(r"[A-Za-z]*", t[b:])[0])
        for k, (x, y, _, all_, _) in enumerate(taken):
            if a < y and x < b:
                if (x, y) == (a, b) or (x <= a and b <= y) and not drugs:
                    if (x, y) == (a, b):
                        all_.append(rx)
                    return
                if a <= x and y <= b:
                    taken[k] = (a, b, t[a:b], [rx], drugs)
                return
        taken.append((a, b, t[a:b], [rx], drugs))

    for rx, families in FAMILIES:
        if m := rx.search(t):
            claim(*m.span(), _family_rx(families))
    for n in sorted(_NAME, key=len, reverse=True):
        for m in _NAME[n].finditer(t):
            claim(*m.span(), _drug_rx(cds.NAMES[n]), cds.NAMES[n])
    for name, rx in test_results.RX.items():
        for m in rx.finditer(t):
            if m.end() > m.start() and m[0].lower().strip() not in SMALL:
                claim(*m.span(), rx)
    for by_name, spoken, _ in diagnoses.CONCEPTS:
        for m in spoken.finditer(t):
            if len(m[0]) > 2 or m[0].isupper():
                claim(*m.span(), re.compile(f"(?:{spoken.pattern})|(?:{by_name.pattern})", I))
    for ask, find in SAME:
        for m in ask.finditer(t):
            claim(*m.span(), find)
    for m in re.finditer(r"[A-Za-z][A-Za-z'/-]*[A-Za-z]|\d+(?:[./]\d+)*%?", t):
        if any(a < m.end() and m.start() < b for a, b, *_ in taken):
            continue
        w = m[0].lower()
        if w in SMALL or w.replace("'", "") in SMALL or (len(w) < 3 and not w[0].isdigit()) or re.fullmatch(r"\w+n't|\w+'(?:ll|ve|re|d)", w):
            continue
        stem = _stem(w)
        claim(*m.span(), re.compile(rf"(?<![\w.]){re.escape(w)}(?![\w.]*\d)" if w[0].isdigit() else rf"\b{re.escape(stem)}\w*", I))
    q.groups = [Group(s.strip(), rx[0] if len(rx) == 1 else re.compile("|".join(f"(?:{r.pattern})" for r in rx), I), drugs) for _, _, s, rx, drugs in sorted(taken, key=lambda x: x[0])]
    if not q.groups:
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
    visit: UUID | None = None
    marks: list = field(default_factory=list)


def _on(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _day(x) -> dt.date | None:
    return x.date() if isinstance(x, dt.datetime) else x      # the database answers in the clinic's time zone


def _of_visit(v: dict, notes: list[dict]) -> tuple[list[Entry], list[dict]]:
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
    out += [one("Prescribed", ", ".join(x for x in (m.get("name"), m.get("sig")) if x), m.get("eye")) for m in c.get("medications") or []]
    out += [one("Ordered", o["title"], o.get("eye")) for o in c.get("orders") or [] if o.get("title")]
    out += [one("Next visit", c["follow_up"])] if c.get("follow_up") else []
    fixes = [{"on": _day(n["created_at"]), "text": str(n["content"].get("text") or "")} for n in sorted(notes, key=lambda n: n["version"]) if n["kind"] == "amendment" and n["content"].get("text")]
    return out, fixes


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
        if s.get("no_images_left") and not s.get("interpretation"):
            continue
        on = _day(s.get("study_local") or s.get("study_at")) or of(s) or _day(s["created_at"])
        read = s.get("interpretation")
        words = "Not read yet" if not read else f"Read before its pictures changed: {read}" if s.get("read_outdated_at") else f"Read: {read}"
        out.append(Entry(KINDS.get(s["kind"], s["kind"].replace("_", " ")), ". ".join(x for x in (s.get("description"), words) if x), on, eye=s.get("eye")))
    for c in chart["calls"]:
        said = [a["words"] for a in c["answers"] if a["words"]]
        if not any(a["answer"] == "mistake" for a in c["answers"]):
            out.append(Entry("Reason of a booking" if c.get("appointment_id") else "Phone call", f"{c['said']}{'. Answered: ' + '; '.join(said) if said else ''}", _day(c["taken_at"])))
    for t in chart["tasks"]:      # what became of an order often stands here only
        if t["kind"] in ("order", "referral") and t["status"] != "open" and t.get("resolution") and not t["resolution"].startswith("out of date: "):
            out.append(Entry("Order" if t["kind"] == "order" else "Referral", f"{t['title']}: {'done' if t['status'] == 'done' else 'not done'}, {t['resolution']}", _day(t["done_at"]), eye=t.get("eye")))
    for a in chart["appointments"]:
        day, why = _day(a["starts_at"]), f": {a['reason']}" if a["reason"] else ""
        if a["status"] == "scheduled" and day >= today:
            out.append(Entry("Booked visit", f"{_on(day)}{why}", day))
        elif a["status"] in ("no-show", "left"):
            out.append(Entry("Missed appointment (no-show)" if a["status"] == "no-show" else "Left without being seen", f"{_on(day)}{why}", day))
    for r in chart["recalls"]:
        if r["status"] == "due":
            out.append(Entry("Return visit, not booked", f"due {_on(r['due_on'])}{': ' + r['reason'] if r['reason'] else ''}", r["due_on"]))
    return out


# ---------- the search ----------

def _hits(q: Question, e: Entry) -> set[int]:
    """Which of the things asked for stand in this entry. Marks the words in its text."""
    e.marks, found = [], set()
    text = e.text if re.search(r"allerg|reaction", e.title, I) else redness.without(e.text)
    title = "" if e.title.startswith("Missed") and not any("miss" in g.said.lower() or "show" in g.said.lower() for g in q.groups) else e.title
    for k, g in enumerate(q.groups):
        body = e.text if re.match(r"red", g.said, I) else text
        spans = [] if g.title else [m.span() for m in g.rx.finditer(body) if m.end() > m.start()]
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
    return q.eye in ("OD", "OS") and e.eye in ("OD", "OS") and e.eye != q.eye


def _far(q: Question, e: Entry) -> int:
    """The eye that was asked for, then what names no eye, then the other one."""
    return 2 if _other(q, e) else int(q.eye in ("OD", "OS") and e.eye not in EYES)


def _out(q: Question, e: Entry) -> dict:
    return {"on": str(e.on) if e.on else None, "title": e.title + (f", {EYES[e.eye]}" if e.eye in EYES else ""), "text": e.text, "marks": e.marks, "other": _other(q, e)}


def search(question: str, chart: dict, today: dt.date) -> dict:
    """`chart`: the rows of main._chart, already read. Pure."""
    seen = {v["encounter_id"]: v for v in chart["encounters"]}
    by: dict = {}
    for n in chart["notes"]:
        by.setdefault(n["encounter_id"], []).append(n)
    signed = sorted((v for v in seen.values() if v["status"] in ("signed", "billed")), key=lambda v: v["date_of_service"], reverse=True)
    visits = [(v, *_of_visit(v, by.get(v["encounter_id"], []))) for v in signed]
    lists = _of_chart(chart, today)
    everything = [*lists, *(e for _, es, _ in visits for e in es)]
    vocabulary = {w for e in everything for w in re.findall(r"[a-z]{4,}", f"{e.title} {e.text}".lower())} | {w for _, _, fixes in visits for x in fixes for w in re.findall(r"[a-z]{4,}", x["text"].lower())}
    q = understand(question, today, vocabulary)
    dated = q.since is not None or q.until is not None
    out = {"read_as": q.read_as, "looked_for": [g.said for g in q.groups], "period": [str(q.since) if q.since else None, str(q.until) if q.until else None] if dated else None, "missing": [], "chart": [], "visits": [], "more": {"chart": 0, "visits": 0},
           "count": None, "searched": {"visits": len(signed), "since": str(signed[-1]["date_of_service"]) if signed else None, "unsigned": sorted(str(v["date_of_service"]) for v in seen.values() if v["status"] in ("queued", "in-progress") and v["date_of_service"] < today)}}
    if not q.groups and not dated:
        return out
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
    whole = [(e, h) for e, h in listed if goal <= h]
    pages = []
    for v, es, fx in noted:
        rows = [(e, h) for e, h in es if goal <= h] if q.groups else [(e, h) for e, h in es if e.title in ("Reason for the visit", "Assessment", "Plan")]
        mine = [e for e, h in fx if goal <= h] if q.groups else []
        if not rows and not mine and len(goal) > 1 and goal <= set().union(*(h for _, h in (*es, *fx))):
            rows = [(e, h) for e, h in es if h & goal]
        if rows or mine:
            pages.append((v, [e for e, _ in rows], [e for e, _ in fx]))
    if not whole and not pages:      # never together: each by itself
        out["apart"] = True
        whole = [(e, h) for e, h in listed if h]
        pages = [(v, [e for e, h in es if h], [e for e, _ in fx]) for v, es, fx in noted if any(h for _, h in (*es, *fx))]
    soft = lambda e: any(b.search(f"{e.title} {e.text}") for b in q.soft)      # noqa: E731
    ahead = any("booked" in b.pattern for b in q.soft)      # "when is the next visit": what is still to come, the nearest day first
    order = lambda d: (d.toordinal() - 10 ** 7 if d and d >= today else 0) if ahead else (d or dt.date.min).toordinal() * (1 if q.first else -1)      # noqa: E731
    rows = sorted((e for e, _ in whole), key=lambda e: (_far(q, e), q.groups[0].title and e.until is not None if q.groups else False, not soft(e), order(e.until or e.on), e.title, e.text, e.eye or ""))
    pages = [(v, sorted(es, key=lambda e: _far(q, e)), fx) for v, es, fx in pages]
    pages.sort(key=lambda p: (all(_other(q, e) for e in p[1]) if p[1] else False, order(p[0]["date_of_service"])))
    if q.many:
        given = [e for e in rows if e.title == "Treatment"]
        if given:
            n = {eye: sum(e.eye == eye for e in given) for eye in ("OD", "OS")}
            rest = len(given) - n["OD"] - n["OS"]
            out["count"] = f"{len(given)} on the list of treatments: right eye {n['OD']}, left eye {n['OS']}{f', no eye recorded {rest}' if rest else ''}. The first on {_on(min(e.on for e in given))}, the last on {_on(max(e.on for e in given))}."
    out["chart"] = [_out(q, e) for e in rows[:MOST["chart"]]]
    out["visits"] = [{"on": str(v["date_of_service"]), "encounter_id": str(v["encounter_id"]), "lines": [_out(q, e) for e in es], "corrections": [{"on": str(e.on), "text": e.text, "marks": e.marks} for e in fx]} for v, es, fx in pages[:MOST["visits"]]]
    out["more"] = {"chart": max(0, len(rows) - MOST["chart"]), "visits": max(0, len(pages) - MOST["visits"])}
    return out


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=300)


SECTIONS = ("encounters", "notes", "medications", "problems", "allergies", "treatments", "imaging", "calls", "tasks", "appointments", "recalls")


@app.post("/encounters/{encounter_id}/look-up")
def look_up(encounter_id: UUID, body: Ask, user=Depends(auth.require_role("provider")), conn=conn_for):
    """Reads only. Every record that was looked through is in the access log, once per half hour like a page that refreshes."""
    e = _own_open_encounter(conn, encounter_id, user, lock=False)
    with audit.again(conn):
        sections = main._chart(conn, e["patient_id"])
        return search(body.question, {k: sections[k]() for k in SECTIONS}, db.today(conn))
