"""What an order or a billed code LOST or SWAPPED against the dictation.

Why: scribe_review.order_issues asks when an order is about nothing dictated or is for the other eye. It did not ask when the
order kept one word and exchanged the rest: "OCT macula" filed as "OCT optic nerve", "refer to retina" as "refer to cornea",
aflibercept as bevacizumab, "in six months" as "in three months", or "urgently" gone from both the order and the plan (the
task then waits among the ordinary ones). The same for codes: an injection billed as 67210 (retinal laser).

Orders are judged on the note as submitted, every time: scribe.review for the draft, scribe_final.review_lists for the final
lists, so correcting the order or the plan answers the question. Codes are judged with procedure_issues, which calls code_issues.

Rules:
- Pure and deterministic.
- An order is compared only inside GROUPS (things that exclude each other), and only in the groups its title belongs to: "refer
  to oculoplastics for ptosis repair" does not order a ptosis repair. A detail the draft added where the physician named none
  ("repeat OCT" filed as "OCT macula") is not asked about, except a drug.
- Only the clauses that ask for something count: no history, result or refusal. A time that cannot be read is not compared.
- Something missing from the title but present in the plan, the follow-up or another order is filed.
Not seen: a reason, a surgeon's name or "with contrast" that changed; an equal time in the plan that belongs to something else.
"""
import datetime as dt
import re

from . import redness, scribe_review as sr

I = re.I
CODE = "order_detail"
_NOW = re.compile(r"(?<!not )(?<!not an )(?<!non[- ])\b(?:urgent(?:ly)?|emergen(?:t|tly|cy(?! contact))|stat|asap|as soon as possible|immediate(?:ly)?|(?:right )?now(?! that\b)|right away|"
                  r"at once|promptly|without delay|straight away|as soon as you can|same[- ]day|today|tonight|this (?:morning|afternoon|evening)|end of (?:the )?day|first thing|(?:next|first|soonest) available|within the hour|(?:sen[dt]|go) to (?:the )?(?:ed|er)|(?:cannot|can't|do not|don't) wait)\b", re.IGNORECASE)
_ALONE = r"(?:urgent(?:ly)?|stat|asap|as soon as possible|same[- ]day|today|immediately|emergency)"
_SOON = re.compile(r"\b(?:((?:a )?(?:couple(?: of)?|few))|(\w{1,9}?)(?: ?(?:-|–|to|or) ?\w{1,9}?)?)[ -]?(?:business )?(h|hrs?|hours?|days?)\b", re.IGNORECASE)
_LATER = re.compile(r"^(?!.*\b(?:return|follow|back|see me|rtc|recheck)\b).*(?:\b(?:in|within|next)\b.*\b(?:week|month|year)s?|\bnext visit)\b", re.IGNORECASE)
_GENERIC = re.compile(r"refer\w*|order\w*|repeat|schedule|obtain|please|evaluat\w*|the|and|for|with|her|him|both|left|right|eyes?|exam|visit|test|specialist|surgeon|consult\w*|"
                      r"od|os|ou|to|in|of|at|by|on|or|an|dr")


RESULT = sr.SPECIMEN_RESULT
_EMERGENCY = r"(?:the )?(?:nearest |local |closest )?(?:e\.?r\.?|e\.?d\.?|emergency(?: (?:room|department|dept|ward|service))?|(?:trauma|stroke) cent(?:er|re))"
_PLACE = rf"(?:{_EMERGENCY}|(?:the )?(?:nearest |local )?(?:hospital|operating room|o\.?r\.?(?= (?:now|today|tonight|tomorrow|for|this|next|on|in the morning)|\W*$)|theat(?:er|re)|inpatient|ward))\b"
_GO = r"(?:send|sent|sending|transfer\w*|direct|go|going|goes|went|take|taken|bring|walk|get|way|off|proceed\w*|present|report|head|straight|directly|immediately|over)"
_WHOM = r"(?: (?:her|him|them|the patient|patient|pt|directly|straight|over|back|right|now|today|tonight|immediately|urgently|emergently|by \w+))*"
# somebody has to bring the patient to a hospital (plan_lines.py)
HOSPITAL = re.compile(rf"\b{_GO}\b{_WHOM} (?:to|over to) (?:(?!the\b|her\b|his\b)\w+ ){{0,2}}?{_PLACE}|\btransfer\w* to\b|\b(?:admit(?!s)|admission (?:to|for)|hospitali[sz]e|ambulance|911|ems|stroke (?:team|alert|code)|code stroke)\b|\b(?:needs?|requires?|will|must|should|to|gets?) (?:be |get )?(?:\w+ )?(?:admitted|admission)\b|\b(?:be|seen|needs?|wants?) (?:seen |evaluated )?(?:in |at |to )?{_EMERGENCY}|\bbe (?:at|in) (?:the )?hospital\b|\b(?:off|over|transfer|sen[dt]|send her|send him) to (?:the )?(?:county|university|children\W?s|memorial)\b|\bin the (?:o\.?r\.?|operating room) (?:now|today|tonight|tomorrow|this|next|on)\b|^\W*(?:to )?{_PLACE}|\bcall ahead\b|\b{_EMERGENCY}\b(?= (?:now|today|tonight|immediately|at once|right away)\b)|\b(?:in|at) {_EMERGENCY}(?=\W*$)", re.IGNORECASE)
# ... and it is an emergency also without the word "now". A hospital's eye clinic, its records and a planned operation are none.
SENDS = re.compile(rf"\b{_GO}\b{_WHOM} (?:to|over to) (?:(?!the\b|her\b|his\b)\w+ ){{0,2}}?{_EMERGENCY}\b(?! (?:records?|notes?|doctor|physician))|\b(?:send|sending|transfer|go|going|take|bring|straight|directly){_WHOM} to (?:(?:the|a|an) )?(?:(?!eye\b)\w+ )?hospital\b(?! (?:\w+ )?(?:clinic|lab|dentist|records?))"
                   rf"|\b(?:admit(?!s)|hospitali[sz]e|ambulance|911|ems|stroke (?:team|alert|code)|code stroke)\b|\b(?:needs?|requires?|will|must|should) (?:be |to be )?(?:hospital |direct )?(?:admitted|admission)\b|\bdirect admission\b|\b(?:be seen in|needs) {_EMERGENCY}\b|\bbe at the hospital\b|^\W*(?:to )?{_EMERGENCY}(?=\W*$| (?:now|today|tonight|tomorrow|immediately|at once|asap|for|transfer|evaluation)\b)", re.IGNORECASE)
# "Corneal scraping and culture taken today": that day says when it was taken, not when somebody has to call with its result. Only when nothing else is said
_SAMPLE = re.compile(r"(?=.*\b(?:cultures?|scrapings?|biops(?:y|ies)|swabs?|specimens?|smears?)\b)(?:\W*\b(?:plan|corneal|conjunctival|lid|eyelid|lash|scrapings?|cultures?|biops(?:y|ies)|swabs?|specimens?|smears?|gram|stain|"
                     r"and|the|a|of|from|for|to|in|was|were|taken|done|sent|obtained|collected|performed|plated|submitted|today|this morning|right|left|both|eyes?|upper|lower|lesion|ulcer|lab|office|here)\b)+\W*", re.IGNORECASE)
_NO_HURRY = re.compile(r"\b(?:if|unless|when|sent|went|goes|last|yesterday|ago|january|february|march|april|june|july|august|september|october|november|december|(?:for|with) (?:(?:any|sudden|new|severe) )?(?:trouble|difficulty|loss|vision loss|weakness|signs|symptoms|worse\w*|chest pain|severe pain))\b", re.IGNORECASE)


def order_due(title: str, plan: str | None, today: dt.date) -> dt.date | None:
    """The day an order is wanted, if the physician's own words want it within 3 days ('today', 'urgent', 'within 48 hours'); such a
    task is urgent. None = no hurry was said. Read from the title and the plan's sentences about the same thing (a title can lose
    the 'today'), unless the title names a later time itself. Only ever brings a task forward: a longer interval is often the
    clinic's own return visit, and as a due date it would hide the task. A wrong 'urgent' costs a look; a missed one, the patient."""
    if RESULT.match(title):                          # "Biopsy done today": today is the day it was taken, not the day of its result
        return None
    text = re.sub(r"\bDr\.", "Dr", "\n".join(" ".join(x.split()) for x in (plan or "").splitlines() if x.strip()), flags=re.IGNORECASE)
    # "Refer to retina. This is urgent" / "... Needs to be seen today" / "Urgent. Refer to retina": one instruction, two sentences
    # A lone "Urgent." can belong to the sentence before or after it: both. "Return immediately for flashes" is advice, not an order.
    text = re.sub(r"\breturn (?:immediately|right away|at once|asap|now)\b|\b(?:immediately|right away) (?:if|for)\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(^|[.;\n])\s*(" + _ALONE + r")\s*(?:[.;:\n]\s*|$)", r", \2. \2 ", text, flags=re.IGNORECASE)
    text = re.sub(r"[.;\n]\s*(?=(?:this|it|that)(?: is|'s)\b|(?:(?:she|he|they|(?:the )?patient|pt) )?(?:needs?|must|should|has) (?:to )?be\b|to be seen\b)", ", ",
                  text, flags=re.IGNORECASE)
    words = [w for w in re.findall(r"[a-z]{2,}", title.lower()) if not _GENERIC.fullmatch(w)] or (["refer"] if "refer" in title.lower() else [])
    said = [title] + ([] if _LATER.search(title) else
                      [s for s in re.split(r"[.;\n]", text) if any(re.search(rf"\b{w[:5]}", s, re.IGNORECASE) for w in words)
                       and not (re.search(r"\bresults?\b", title, re.IGNORECASE) and _SAMPLE.fullmatch(s))])
    days = [0] if SENDS.search(title) and not _LATER.search(title) and not _NO_HURRY.search(title) else []      # "Send to the emergency room" needs no "now"
    for s in said:
        days += [0] if _NOW.search(s) else [1] if re.search(r"\btomorrow\b", s, re.IGNORECASE) else []
        for m in _SOON.finditer(s):
            if re.search(r"\b(?:in|within|next|less than|under)\s*(?:the )?$", s[:m.start()], re.IGNORECASE):
                n = (m[1] and ("3" if "few" in m[1].lower() else "2")) or {"a": "1", "an": "1"}.get(m[2].lower()) or sr.WORDNUM.get(m[2].lower(), m[2])
                if n.isdecimal():
                    days.append((int(n) - 1) // 24 if m[3].lower().startswith("h") else int(n))
    return today + dt.timedelta(days=min(days)) if days and min(days) <= 3 else None


# (what the group is, words around it that show the group is meant (None = anywhere), {name: how it is said}, is an addition asked about?)
GROUPS = (
    ("test", r"\boct\b|tomograph\w*", {
        "optic nerve": r"optic (?:nerve|disc)|nerve|rnfl|disc", "ganglion cells": r"gcc|gcl|ganglion( cells?)?", "macula": r"macular?|retinal?", "angiography": r"angiogra\w+|oct-?a"}, False),
    ("visual field", r"\bfields?\b|humphrey|\bhvf\b|perimetry", {n: rf"{n[:2]} ?[- /] ?{n[3]}(?!\d)" for n in ("24-2", "10-2", "30-2")}, False),
    ("specialist", r"\brefer\w*|\bconsult\w*|\bsend\b|\bsee\b", {
        "retina": r"(?:vitreo-?)?retinal?(?: (?:specialist|service|surgeon|clinic))?", "cornea": r"cornea(?: (?:specialist|service|surgeon|clinic))?|corneal (?:specialist|service|surgeon)", "glaucoma": r"glaucoma",
        "oculoplastics": r"oculoplastics?|plastics?|oculofacial", "uveitis": r"uveitis", "neuro-ophthalmology": r"neuro-?\s?ophth\w*", "neurology": r"neurolog\w+", "neurosurgery": r"neuro-?\s?surg\w*",
        "pediatric ophthalmology": r"pa?ediatric\w*|strabismus", "rheumatology": r"rheum\w*", "endocrinology": r"endocrin\w*", "dermatology": r"dermatolog\w+",
        "oncology": r"oncolog\w+", "ENT": r"ent|otolaryngolog\w+", "low vision": r"low[- ]vision", "cardiology": r"cardiolog\w+",
        "primary care": r"primary care(?: (?:doctor|physician|provider))?|pcp|family doctor|internist", "the emergency department": r"emergency (?:department|room)|ed|er"}, False),
    ("drug", None, {
        "aflibercept": r"aflibercept|eylea", "bevacizumab": r"bevacizumab|avastin", "ranibizumab": r"ranibizumab|lucentis|byooviz|cimerli|susvimo", "faricimab": r"faricimab|vabysmo",
        "brolucizumab": r"brolucizumab|beovu", "pegcetacoplan": r"pegcetacoplan|syfovre", "avacincaptad": r"avacincaptad\w*|izervay",
        "triamcinolone": r"triamcinolone|kenalog|triesence|triescence", "a dexamethasone implant": r"dexamethasone|ozurdex", "a fluocinolone implant": r"fluocinolone|iluvien|yutiq"}, True),
    ("lens", r"cataract|\blens\b|\biol\b|phaco\w*", {
        "toric": r"toric", "multifocal": r"multi-?focal|panoptix", "monofocal": r"mono-?focal|standard", "extended depth of focus": r"extended depth\w*|edof|vivity", "light adjustable": r"light[- ]adjustable|lal"}, False),
    ("laser or surgery", None, {
        "SLT": r"slt|(?:selective )?(?:laser )?trabeculoplasty|alt", "laser iridotomy": r"lpi|(?:laser )?(?:peripheral )?iridotom\w+", "panretinal laser": r"prp|pan-?\s?retinal\w*(?: (?:laser|photocoagulation))?|scatter",
        "focal laser": r"focal|grid", "YAG capsulotomy": r"yag cap\w*|(?:yag |laser )?(?:posterior )?capsulotom\w+|yag(?! (?:lpi|(?:laser )?(?:peripheral )?irid|pi))", "laser retinopexy": r"retinopexy|barrier laser|laser barrier",
        "vitrectomy": r"vitrectom\w+|ppv", "trabeculectomy": r"trabeculectom\w+|trab", "tube shunt": r"tube(?: shunt)?|ahmed|baerveldt", "cataract surgery": r"cataract|phaco\w*",
        "a corneal transplant": r"pkp?|dsaek|dmek|keratoplasty|corneal (?:transplant|graft)", "blepharoplasty": r"blepharoplast\w+", "ptosis repair": r"ptosis"}, False),
    ("test", None, {
        "fluorescein angiography": r"fluorescein angiogra\w*|fa|ivfa|(?<!ct )(?<!mr )(?<!icg )(?<!green )angiogra(?:m|phy)", "ICG angiography": r"icga?|indocyanine\w*", "fundus autofluorescence": r"auto-?\s?fluorescence|faf",
        "fundus photos": r"(?:fundus|disc|optic nerve|retinal|color|colour) (?:photo\w*|pictures?)|photos?", "OCT": r"octa?|(?:optical )?coherence tomography", "B-scan ultrasound": r"b-?\s?scan|(?<!carotid )(?<!artery )ultraso(?:und|nogra\w+)",
        "a visual field": r"(?<!full[- ])(?:visual )?fields?|hvf|perimetry|humphrey", "corneal topography": r"topograph\w+|pentacam|tomography", "pachymetry": r"pachymetr\w+|(?:central )?corneal thickness|cct",
        "specular microscopy": r"specular\w*|endothelial cell count", "gonioscopy": r"gonio\w*", "biometry": r"biometr\w*|iol ?master|lenstar|a-?\s?scan", "ERG": r"erg|electroretinogra\w+"}, False),
    ("blood test or scan", None, {
        "CBC": r"cbc|complete blood count|blood count|platelets?", "ESR": r"esr|sed(?:imentation)? rate|inflammatory markers?", "CRP": r"crp|c-?\s?reactive(?: protein)?|inflammatory markers?", "HLA-B27": r"hla\W?\s?b\W?\s?(?:27|twenty[- ]seven)?",
        "ACE": r"ace|angiotensin\w*", "lysozyme": r"lysozyme", "syphilis serology": r"syphilis|rpr|fta\w*|vdrl|trep\w*", "tuberculosis test": r"quanti\w*|tb|tubercul\w*|ppd|t-?spot", "ANA": r"ana|antinuclear\w*",
        "rheumatoid factor": r"rheumatoid factor|rf", "A1c": r"(?:hemoglobin )?(?:hb)?a1c|a one c", "Lyme serology": r"lyme", "toxoplasma serology": r"toxo\w*",
        "MRI": r"mri|magnetic\w*|mra", "CT": r"cta?(?: scan)?|cat scan", "X-ray": r"chest (?:x-?\s?ray|film)|cxr|x-?\s?ray", "carotid ultrasound": r"carotids?(?: \w+)?|doppler"}, False),
)
GROUPS = tuple((what, re.compile(ctx, I) if ctx else None, {n: re.compile(rf"(?<!\w)(?:{rx})(?!\w)", I) for n, rx in words.items()}, added)
               for what, ctx, words, added in GROUPS)
ASKS = re.compile(r"\b(?:stat|urgent(?:ly)?|asap|order|schedule|repeat|get|obtain|request|book|arrange|refer\w*|send|consult\w*|see|needs?|plan|will|recommend\w*|set up|next visit|continue|start|check|perform|again|for|within|in (?:\w+ )(?:days?|weeks?|months?|years?))\b", I)


def _names(words: dict, text: str) -> set[str]:
    return {n for n, rx in words.items() if rx.search(text)}


NOT_WAITING = re.compile(r"\bwithout (?:any delay|delay|fail)\b|\bno (?:delay|later than)\b|\b(?:do not|don't|cannot|can't) wait\b", I)
ASIDE = re.compile(r"\W*(?:the|she|he|her|his|they|it|this|that|these|those)\b(?! (?:week|month|year|morning|afternoon|evening|needs?|should|must|has to|patient (?:needs?|should|must)))", I)
REASON = re.compile(r"\b(?:before|after|because|since|if|when|to (?:rule|evaluate|assess|exclude))\b.*", I | re.S)


# "Refer to retina today because she already lost the other eye": the reason is history, the request is not
HEAD = re.compile(r"\W*(?:(?:please|plan|then|also|and|we(?:'ll| will)|i(?:'ll| will))\W+)*(?:refer|send|schedule|order|repeat|book|obtain|get)\b.*?(?=\b(?:for|because|since|given|with|as (?:she|he|the))\b)", I | re.S)


def _asks(sentence: str) -> str:
    """The clauses of a sentence that ask for something still to come; "" if none does."""
    keep = []
    for n, (a, b) in enumerate(sr.clauses(sentence)):
        c = sentence[a:b]
        rest = NOT_WAITING.sub(" ", c)
        if m := HEAD.match(c):
            rest = NOT_WAITING.sub(" ", m[0])
        if not (sr.HIST.search(rest) or sr.NEGATED.search(rest) or sr.RESULT.search(rest) or sr.DONE.search(rest) or n and (ASIDE.match(c) or re.search(r"\bif\b", c, I))):
            keep.append(re.sub(r"\bif\b.*", "", c, flags=I | re.S))
    text = " , ".join(keep)
    return text if ASKS.search(text) else ""


# ---------- times ----------
_TENS = re.compile(r"\b(twenty|thirty|forty)[- ](one|two|three|four|five|six|seven|eight|nine)\b", I)
_NUM = r"\d+(?:\.\d+)?|an?|" + "|".join(w for w in sr.WORDNUM if w not in ("zero", "twice", "once", "half"))
_UNIT = r"(days?|weeks?|wks?|months?|mos?|years?|yrs?)"
_DURATION = re.compile(rf"\b(?:for|been|past|last|over|x)\s+(?:about |the last |the past |almost |over )?(?:{_NUM}|(?:a )?(?:few|couple(?: of)?))[- ]{_UNIT}\b|\b(?:{_NUM})[- ]{_UNIT}[- ](?:ago|old|after|before|post\w*|history|supply)\b", I)
FOR_THEN = re.compile(r"\b(?:schedule|book|set (?:\w+ )?up|plan(?: is)?)\b[^,;.]*$", I)      # "book the field for three months": a date, not a duration
_TIMES = (
    (re.compile(r"\bfortnight\b", I), lambda m: {14}),
    (re.compile(rf"\bevery other {_UNIT}\b", I), lambda m: {2 * _unit(m[1])}),
    (re.compile(rf"\b(?:a|one) {_UNIT} or two\b", I), lambda m: {_unit(m[1]), 2 * _unit(m[1])}),
    (re.compile(rf"\b(?:a )?couple(?: of)? {_UNIT}\b", I), lambda m: {2 * _unit(m[1])}),
    (re.compile(rf"\b({_NUM})[ -]?(?:-|–|to|or)[ -]?({_NUM})[ -]{_UNIT}\b", I), lambda m: {_number(m[1]) * _unit(m[3]), _number(m[2]) * _unit(m[3])}),
    (re.compile(rf"\b({_NUM})[ -]{_UNIT}\b", I), lambda m: {_number(m[1]) * _unit(m[2])}),
    (re.compile(r"(?<![\d.])q? ?(\d+(?:\.\d+)?) ?(d|w|wks?|m|mos?|y|yrs?|days?|weeks?|months?|years?)\b", I), lambda m: {_number(m[1]) * _unit(m[2])}),
    (re.compile(r"\b(?:next|this) (week|month|year)\b", I), lambda m: {_unit(m[1])}),
    (re.compile(r"\b(?:annual(?:ly)?|yearly)\b", I), lambda m: {365}),
)


def _unit(u: str) -> float:
    return {"d": 1, "w": 7, "m": 30.4, "y": 365}[u[0].lower()]


def _number(w: str) -> float:
    w = w.lower()
    return 1 if w in ("a", "an") else float(sr.WORDNUM.get(w, w))


def _digits(text: str) -> str:
    text = re.sub(r"\bhalf a year\b", "6 months", re.sub(r"\b(?:a|one) year and a half\b", "18 months", text, flags=I), flags=I)
    return _TENS.sub(lambda m: str(int(_number(m[1]) + _number(m[2]))), text)


def _days(text: str) -> set[float] | None:
    """Every time named, in days; both ends of a range. None = a time is named that this cannot read ("in a few weeks")."""
    text, out = _digits(text), set()
    text = _DURATION.sub(lambda m: m[0] if m[0].lower().startswith("for") and (FOR_THEN.search(text[:m.start()]) or re.match(r" from now\b", text[m.end():], I)) else " ", text)
    for rx, days in _TIMES:
        for m in rx.finditer(text):
            out |= days(m)
        text = rx.sub(" ", text)
    return None if re.search(r"\b(?:days?|weeks?|months?|years?|by (?:mon|tues|wednes|thurs|fri|satur|sun)day)\b", text, I) else out


def _near(d: float, among: set[float]) -> bool:
    return any(abs(d - x) <= 0.1 * max(d, x) for x in among)


def _own_times(want: set, asked: list[str]) -> set[float] | None:
    """The times said for this order: "OCT macula in 4 months and a field in 8 months" has one for each."""
    want = {w for w in want if not w[0].isdigit() and not re.fullmatch(_UNIT, w, I)}
    for text in map(_digits, asked):
        parts = [p for p in re.split(r"[,;]|\band\b|\bthen\b", text, flags=I) if want & set(sr.content(p))]
        if len(parts) == 1 and _days(parts[0]):
            return _days(parts[0])
    return _days(" . ".join(asked))


# ---------- urgency ----------
JUST_TODAY = re.compile(r"\b(?:today|now|this (?:morning|afternoon|evening))\b", I)      # "OCT today" is part of the visit; "refer her today" is not
GOES_ON = re.compile(rf"\W*(?:{_ALONE}\W*$|(?:this|it|that)(?: is|'s)\b|(?:(?:she|he|they|it|this|(?:the )?patient) )?(?:(?:needs?|must|should|has) (?:to )?be|cannot wait|can't wait)\b|to be seen\b|(?:do|get) (?:it|this|her|him|them)\b)", I)


# "Refer to cornea and start the drops today": today belongs to the drops
OTHER_ACT = re.compile(r"(?:,|\band\b)\W*(?:(?:and|we|she|he|they|i|you|can|will|'ll|then|also)\W+)*(?:start|stop|continue|begin|resume|hold|take|use|give|instill|dilate|patch|check|spoke|sending|go back)\b[^,]*", I)


def _in_office(title: str) -> bool:
    return not sr.NO_EYE.search(title) and not any(what == "blood test or scan" and _names(words, title) for what, _, words, _ in GROUPS)


def _wanted_soon(o, sentences: list[str]) -> str | None:
    """The sentence that wants this order within 3 days, by the same rule that marks the staff's task as urgent."""
    day = dt.date(2026, 1, 1)
    for n, s in enumerate(sentences):
        ask = _asks(s) or (s if set(sr.content(s)) <= sr._wanted(o) | sr.PLAIN and not sr.NEGATED.search(s) else "")      # "Retina today."
        if not ask:
            continue
        more = _digits(sentences[n + 1]) if n + 1 < len(sentences) and GOES_ON.match(sentences[n + 1]) and not sr.NEGATED.search(NOT_WAITING.sub(" ", sentences[n + 1])) else ""
        text = OTHER_ACT.sub(" ", _digits(ask)).rstrip(" .") + (" , " + re.sub(r"\b(?:if|for)\b.*", "", more, flags=I | re.S) if more else "")
        text = text.replace(".", " ")
        if order_due(o.title, JUST_TODAY.sub(" ", text) if o.kind != "referral" and _in_office(o.title) else text, day):
            return " ".join(f"{s} {more}".split())
    return None


def _hush(text: str) -> str:
    """"She cannot wait" is no correction ("wait, the left eye")."""
    return NOT_WAITING.sub(lambda m: " " * len(m[0]), text)


def issues(orders, transcript: str, plan: str) -> list[dict]:
    """plan: the note's plan and follow-up."""
    if not orders:
        return []
    out, taken = [], {}
    whole = transcript
    for a, b, _ in sr.superseded_regions(_hush(transcript)):      # "Refer to cornea. Sorry, I meant retina.": what was taken back was not asked for
        transcript = transcript[:a] + " " * (b - a) + transcript[b:]
    spans = sr.sentences(transcript)
    sentences = [transcript[s:e] for s, e in spans]
    asks = {t: _asks(t) or (t if sr.CORRECTION.search(_hush(t)) else "") or (_asks("plan " + t) if sr.in_plan(transcript, e) else "") for t, (s, e) in zip(sentences, spans)}
    titles = [o.title for o in orders]
    filed = " , ".join([*titles, plan])
    day = dt.date(2026, 1, 1)
    for i, o in enumerate(orders):
        field = f"orders[{sr.item_key(o.title, taken)}]"

        def add(code, msg, dictated="", **more):
            dictated = " ".join(dictated.split())
            out.append({"kind": "contradiction", "field": field, "code": code, "message": f"order \"{o.title}\": {msg}" + (f" (\"{dictated}\")" if dictated else ""),
                        "bound": {"order": o.title, "eye": o.eye, "kind": o.kind, "dictated": dictated, **more}})
        want = sr._wanted(o)
        named = {w for w in want if not w[0].isdigit() and not re.fullmatch(_UNIT, w, I)}
        mine = [s for s in dict.fromkeys(sr._same_words(spans, transcript, want)) if asks[s]]
        own = [s for s in dict.fromkeys(sr._same_words(spans, transcript, named)) if asks[s]]
        timed = own if own and _days(" . ".join(asks[s] for s in own)) else mine
        others = " , ".join(titles[:i] + titles[i + 1:])
        for what, ctx, words, added in GROUPS:
            here = _names(words, o.title) if not ctx or ctx.search(o.title) else set()
            about = [s for s in sentences if (what != "specialist" or asks[s]) and (not ctx or ctx.search(s))] if here else []
            said = set().union(*(_names(words, asks[s] or s) for s in about))
            wrong, held = sorted(here - said), here | (_names(words, others) if here else set())
            if wrong:
                instead = next((s for s in about if asks[s] and _names(words, asks[s]) - held), None) or ctx and what != "specialist" and next((s for s in about if _names(words, s) - held), None)
                if instead or added and set(wrong) - _names(words, whole):
                    add("detail_swapped", f"{', '.join(wrong)} was not dictated" + (", but this was" if instead else ""), instead or "", names=wrong)
                    continue
            if here or ctx and ctx.search(o.title) and what != "specialist" or what == "drug" and re.search(r"\binject|intravitreal", o.title, I):
                have = _names(words, filed)
                for s in mine:
                    gone = sorted(_names(words, REASON.sub("", asks[s])) - have) if not ctx or ctx.search(s) else []
                    if gone:
                        add("detail_lost", f"the dictation also says {', '.join(gone)}; neither the orders nor the plan do", s, names=gone)
                        break
        said, here = _own_times(want, [asks[s] for s in timed]) if timed else set(), _days(o.title)
        if said is not None and here is not None and timed:
            anywhere = _days(" . ".join(a for a in asks.values() if a)) if not said else said
            if not anywhere and sr.CORRECTION.search(_hush(whole)):      # "in four weeks. Actually make it five": not readable
                anywhere = None
            if here and anywhere is not None and not all(_near(d, anywhere) for d in here):
                add("interval", "another time was dictated" if anywhere else "no such time was dictated", timed[0])
            elif said and not here and _NOW.search(o.title) and min(said) > 3 and not any(_NOW.search(s) for s in timed):
                add("interval", "it was dictated for later", timed[0])
            elif said and not here and not re.search(r"\bnext\b", o.title, I) and (there := _days(filed)) is not None and not any(_near(d, there) for d in said):
                add("interval", "the time it was dictated for is in neither the orders nor the plan", timed[0])
        if not order_due(o.title, plan, day) and (soon := _wanted_soon(o, sentences)):
            add("urgency_lost", "it was dictated as urgent or for the next days, and neither the order nor the plan says so", soon)
    return out


def differences(result, transcript: str) -> list[sr.Item]:
    """The same for a draft (a scribe.ScribeResult)."""
    return [(i["kind"], i["field"], i["message"]) for i in issues(result.orders, transcript, plan_of(result.findings.plan_text, result.follow_up))]


def plan_of(plan: str | None, follow_up: str | None) -> str:
    return f"{plan or ''} . {follow_up or ''}"


# Billing codes whose own words leave no doubt: what the code is | how a physician says that it was done
CODES = {
    "67028": ("an injection into the eye", r"inject\w*|intravitreal|avastin|eylea|lucentis|vabysmo|beovu|syfovre|izervay|ozurdex|iluvien|bevacizumab|aflibercept|ranibizumab|faricimab|implant"),
    "67210": ("focal or grid laser of the retina", r"focal|grid|(?:macular|retinal|argon) laser|(?<!panretinal )photocoagulation|micropulse|(?:macula|retina) (?:\w+ ){0,3}laser\w*|laser\w* (?:\w+ ){0,3}(?:macula|retina)"),
    "67228": ("panretinal laser", r"prp|pan-?\s?retinal\w*|scatter|photocoagulation"),
    "67145": ("laser around a retinal tear", r"retinopexy|barrier|demarcat\w+|(?:laser\w*|photocoagulation)\b.*\b(?:tear|hole|break|lattice)|(?:tear|hole|break|lattice)\b.*\blaser\w*"),
    "66821": ("a YAG capsulotomy", r"capsulotom\w+|yag"),
    "66761": ("a laser iridotomy", r"iridotom\w+|lpi|pi"),
    "65855": ("a laser trabeculoplasty", r"trabeculoplast\w+|slt|alt|mlt|selective laser"),
    "66984": ("cataract surgery", r"cataract|phaco\w*|lens (?:extraction|implant\w*)|iol"),
    "65222": ("removing a foreign body from the cornea", r"foreign bod(?:y|ies)|fb|rust|metal\w*|steel|splinter"),
    "65220": ("removing a foreign body from the cornea", r"foreign bod(?:y|ies)|fb|rust|metal\w*|steel|splinter"),
    "65205": ("removing a foreign body from the conjunctiva", r"foreign bod(?:y|ies)|fb|metal\w*|splinter"),
    "68761": ("a punctal plug", r"plugs?|plugged"),
    "67820": ("removing eyelashes", r"epilat\w+|(?:eye)?lash(?:es)?"),
    "67800": ("removing a chalazion", r"chalazi\w+"),
    "92133": ("OCT of the optic nerve", None), "92134": ("OCT of the retina", None),
    "92235": ("a fluorescein angiogram", r"fluorescein angio\w*|fa|ivfa|(?<!icg )(?<!green )angiogra\w+"),
    "92250": ("fundus photos", r"photos?|photograph\w*|optos|fundus imag\w+"),
    "92083": ("a visual field", r"fields?|hvf|humphrey|perimetry|24 ?[- ] ?2|10 ?[- ] ?2|30 ?[- ] ?2"),
    "92082": ("a visual field", r"fields?|hvf|humphrey|perimetry"), "92081": ("a visual field", r"fields?|hvf|humphrey|perimetry|tangent"),
    "92020": ("gonioscopy", r"gonio\w*"), "76514": ("pachymetry", r"pachym\w+|corneal thickness|cct"),
    "92025": ("corneal topography", r"topograph\w+|pentacam|tomography"), "76512": ("a B-scan ultrasound", r"b-?\s?scan|ultraso\w+"),
}
OCT = re.compile(r"\boct\b|coherence tomography", I)
PART = {"92133": re.compile(r"\b(?:optic nerves?|optic disc|nerves?|rnfl|disc|gcc|gcl|ganglion|nfl)\b", I), "92134": re.compile(r"\b(?:macula\w*|retina\w*|fovea\w*|(?:sub|intra)retinal|srf|irf|cme|dme|drusen|epiretinal|erm|ped|central (?:subfield|thickness)|gcc|gcl|ganglion)\b", I)}
OTHER_PART = {"92133": "92134", "92134": "92133"}
SIDES = {"RT": "OD", "LT": "OS", "50": "OU", "E1": "OS", "E2": "OS", "E3": "OD", "E4": "OD"}
CONJ, CORNEA = re.compile(r"\b(?:conjunctiv\w*|palpebral|tarsal|fornix|lid|everted)\b", I), re.compile(r"\b(?:cornea\w*|rust)\b", I)


def code_issues(billing, transcript: str, found: list[dict]) -> list[dict]:
    """found: what procedure_issues already asks. The same thing is not asked twice, but a code whose official words were not said
    ("SLT" for "trabeculoplasty by laser surgery") still has its side compared: that question must not cover a wrong eye."""
    out, asked = [], {(i["field"], i["code"]) for i in found}
    text = [transcript[s:e][a:b] for s, e in sr.sentences(transcript) for a, b in sr.clauses(transcript[s:e])]
    for lines, name in ((billing.procedures, "procedures"), (billing.diagnostics, "diagnostics")):
        taken: dict = {}
        for c in lines:
            field = f"{name}[{sr.item_key(c.code + ' ' + '-'.join(c.modifiers), taken)}]"
            if c.code not in CODES:
                continue
            what, rx = CODES[c.code]

            def add(kind, code, msg, dictated=""):
                out.append({"kind": kind, "field": field, "code": code, "message": msg, "bound": {"code": c.code, "description": c.description, "modifiers": list(c.modifiers), "dictated": dictated}})
            if c.code in PART:
                if (field, "not_in_dictation") in asked:
                    continue
                scans = [t for t in text if OCT.search(t)]
                other = next((t for t in scans if PART[OTHER_PART[c.code]].search(t)), None)
                if other and not any(PART[c.code].search(t) for t in scans):
                    add("contradiction", "code_mismatch", f"{c.code} is {what}; dictated: \"{other.strip()}\"", other.strip())
                elif not scans and not any(PART["92133"].search(t) and re.search(r"\brnfl\b", t, I) for t in text):
                    add("unsupported", "code_mismatch", f"{c.code} is {what}; no OCT was dictated")
                continue
            mine = [t for t in text if re.search(rf"(?<!\w)(?:{rx})(?!\w)", redness.without(t), I)]
            if not mine:
                if (field, "not_in_dictation") in asked:
                    continue
                add("unsupported", "code_mismatch", f"{c.code} is {what}; nothing like it was dictated")
                continue
            done = [t for t in mine if (sr.DONE.search(t) or re.search(r"\b(?:removed|placed|inserted|drained|excised|today)\b", t, I))
                    and not (sr.HIST.search(t) or sr.PLANNED.search(t) or sr.NEGATED.search(sr.went_well(t)))]
            said = set().union(*(sr.sides(t) for t in done)) if done else set()
            eye = next((e for m, e in SIDES.items() if m in c.modifiers), None)
            foreign = " ".join(done) if c.code in ("65205", "65220", "65222") else ""
            if (CORNEA if c.code == "65205" else CONJ).search(foreign) and not (CONJ if c.code == "65205" else CORNEA).search(foreign):
                add("contradiction", "code_mismatch", f"{c.code} is {what}; dictated: \"{done[0].strip()}\"", done[0].strip())
            if name == "procedures" and said and (field, "eye_mismatch") not in asked:
                want = {"OD", "OS"} if eye == "OU" else {eye}
                billed = want.union(*({"OD", "OS"} if e == "OU" else {e} for x in lines if x.code == c.code for m, e in SIDES.items() if m in x.modifiers))      # one line per eye or lid
                if eye and (want - set().union(*map(sr.sides, mine)) or not want & said or said - billed):
                    add("laterality", "eye_mismatch", f"{c.code}-{'/'.join(c.modifiers)}: dictated for {'/'.join(sorted(said))}", done[0].strip())
                elif not eye:
                    add("laterality", "side_missing", f"{c.code} ({what}) has no side; dictated for {'/'.join(sorted(said))}", done[0].strip())
    return out
