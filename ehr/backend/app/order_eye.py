"""The eye of an order that names it in words: "Order an OCT of the nerve, both eyes."

An order for the wrong eye is worse than one more question, and three reviews walked past every list of words that take an eye back ("Nope, left eye.", "He wants the left done first.", "I want the left lens done.", "Scrap that."). So it is the
other way round: the eye counts only when EVERY word of the request is known, it asks for one thing, and every sentence said behind it is one of a few known kinds that surely are not about it (a pressure, a plain exam finding, a drug, another
complete request, a return visit, the assessment). Anything else: no eye, and the review asks, as it always did. To ask less often add words, never relax the rule."""
import re

from . import said_findings as sf

I = re.IGNORECASE
_JOIN = frozenset("please also we will an a the another new of for in on and her him them patient to test tests testing scan scans cell cells analysis color colour with".split())
_THING = frozenset("""retina cornea glaucoma oculoplastics specialist oct octa octs macula macular nerve nerves optic disc rnfl gcl ganglion visual field fields vf hvf humphrey goldmann 24-2 10-2 30-2 fundus photo photos photograph photographs
    autofluorescence faf fluorescein angiogram angiography icg indocyanine green b-scan a-scan b ultrasound ubm topography tomography pentacam pachymetry gonioscopy biometry iol master iolmaster specular microscopy
    endothelial count anterior segment external corneal retinal""".split())
_PARTS = frozenset("macula macular nerve nerves optic disc rnfl gcl retina".split())      # "OCT of the macula and nerve, right eye" is one scan
_CARE = frozenset("cataract surgery phaco yag laser capsulotomy slt lpi prp iridotomy peripheral trabeculectomy vitrectomy injection".split())
_CARES = re.compile(r"(?:(?:cataract|laser) surgery|surgery|phaco|(?:yag )?(?:laser )?capsulotomy|yag(?: laser)?|slt(?: laser)?|(?:laser )?(?:peripheral )?iridotomy|lpi|prp(?: laser)?|laser|trabeculectomy|vitrectomy|injection)", I)      # ONE of them
_OPENS = re.compile(r"\W*(?:plan\W+)?(?:(?:please|also|and|then|now|we will|will)\W+)*(?:order|get|obtain|schedule|book|repeat|do|refer|referral)\b\W*", I)
_EYE = re.compile(r"\b(?:(right|left) eye|both eyes)\b", I)
_WHEN = re.compile(r"[\s,]*(?:(?:today|tonight|tomorrow|now|stat|asap|urgently|please|(?:at |by )?(?:the |her |his |their )?next visit|(?:next|this) (?:week|month|year)|in (?:\d{1,2}|an?|one|two|three|four|six|eight|twelve) (?:day|week|month|year)s?)[\s,]*)*[.\s]*", I)
_WORD = re.compile(r"\d+(?:[./]\d+)?|[a-z][a-z0-9'-]*", I)
_SIDE = re.compile(r"\b(?:(right|od)|(left|os)|(both|ou|bilateral(?:ly)?|each))\b", I)
_NUMBERS = frozenset("a an one two three four five six seven eight nine ten eleven twelve sixteen eighteen couple few several half".split())
_SIDES = frozenset("right left both eye eyes od os ou in on the of and each".split())
_MEASURED = _SIDES | frozenset("pressure pressures iop vision va acuity visual is are by applanation tonopen goldmann icare with without correction cc sc pinhole ph plus minus counting fingers hand motion today was".split())
_BACK = re.compile(r"\W*(?:plan\W+)?(?:please )?(?:return|rtc|follow[- ]?up|recheck|come back|see (?:her|him|them|the patient|patient|pt)(?: back)?)\b", I)
_VISIT = _NUMBERS | frozenset("""plan please return rtc follow follow-up up recheck come back see her him them the patient pt visit in at to or and for with day days week weeks month months year years next time clinic dilation dilated exam
    pressure iop check oct visual field fields photos refraction sooner if needed as worse any change changes vision""".split())
_WAIT = frozenset("plan observe observation monitor for now continue current treatment drops all the same warm compresses artificial tears reassurance discussed".split())
_DRUG = re.compile(r"\W*(?:plan\W+)?(?:please )?(?:start|begin|continue|refill|prescribe|renew|stop|discontinue|resume|increase|decrease|taper)\b\W*", I)
_DOSES = _NUMBERS | _SIDES | frozenset("""twice once daily day days times time per every hour hours at night bedtime morning evening week weeks month months then stop taper to drop drops ointment as needed mg percent for until gone her his
    prednisolone acetate timolol""".split())
_ASSESSED = re.compile(r"\W*(?:assessment|impression|diagnos[ie]s)\b", I)
_PLANNED = re.compile(r"\W*plan\b", I)
_ABOUT_IT = re.compile(r"\b(?:it|that|this|those|these|one|ones|same|other|opposite|fellow|wrong|mixed|swap\w*|first|instead|rather|actually|sorry|correction|mean|meant|no|not|never|cancel\w*|forget|skip|drop|undo|scratch|scrap|hold|wait|do|done|want\w*|need\w*|order\w*|oct|scans?|fields?|photos?|surger\w+|laser|"
                       r"schedul\w+|refer\w*|test\w*)\b", I)


def _words(s: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(s)]


def _sides(s: str) -> set[str]:
    out = set()
    for r, l, b in _SIDE.findall(s):
        out |= {"OD"} if r else {"OS"} if l else {"OD", "OS"}
    return out


def _request(sent: str) -> tuple[frozenset, str] | None:
    """What a plain request asks for, and its eye ("" = none named). None: not every word of it is known, or it asks for two things."""
    o = _OPENS.match(sent)
    if not o:
        return None
    m, one = _EYE.search(sent), len(_SIDE.findall(sent))
    if one != (1 if m else 0):
        return None
    what = sent[o.end():m.start()] if m else re.split(r"[\s,]+(?:today|tomorrow|in \d|in (?:an?|one|two|three|four|six|eight|twelve) |next|at |now|stat)", sent[o.end():], maxsplit=1, flags=I)[0]
    if not _WHEN.fullmatch(sent[m.end():] if m else sent[o.end() + len(what):]) or re.search(r"[,;:]", re.sub(r"[,\s]*(?:(?:of|in|on|for)(?: the)?|the)?\s*$", "", what)):
        return None
    words, both = _words(what), bool(m) and not m[1]
    things = frozenset(w for w in words if w in _THING or w in _CARE)
    care = things & _CARE
    if not things or not all(w in _JOIN or w in things for w in words):
        return None
    if care and (things - _CARE or not _CARES.fullmatch(" ".join(w for w in words if w in _CARE))):
        return None
    if "and" in words and not both and not (words[words.index("and") - 1] in _PARTS and words[words.index("and") + 1:][:1] and set(words[words.index("and") + 1:]) <= _PARTS | _JOIN):
        return None      # "a visual field and photos of the right eye"
    return things, ("" if not m else "OU" if both else "OD" if m[1].lower() == "right" else "OS")


def _drug(sent: str) -> bool:
    from . import own_words      # it reads scribe_review, which scribe reads
    m = _DRUG.match(sent)
    if not m:
        return False
    known = own_words._drugs(sent)
    return bool(known) and known[0][0] <= m.end() + 4 and all(w in _DOSES or w.replace(".", "").replace("/", "").isdigit() for w in _words(re.sub(r"\s+", " ", "".join(c if not any(a <= i < b for a, b, _ in known) else " " for i, c in enumerate(sent)))[len(m[0]):]))


def _harmless(sent: str, things: frozenset, eye: str) -> bool:
    words = _words(sent)
    number = lambda w: w[0].isdigit()
    if not words:
        return True
    if words[0] in {"pressure", "pressures", "iop", "vision", "va", "visual", "acuity"} and any(map(number, words)) and all(number(w) or w in _MEASURED for w in words):
        return True
    if _BACK.match(sent) and not _SIDE.search(sent) and all(number(w) or w in _VISIT for w in words) and re.search(r"\d|week|month|year|day", sent, I):
        return True
    if all(w in _WAIT for w in words) or _drug(sent):
        return True
    if r := _request(sent):      # another whole request. The same test for another eye may be a correction
        return not (r[0] & things and r[1] != eye)
    if sf.STRUCTURE.search(sent) and not re.search(r"\bones?\b(?! plus)", sent, I) and (sf.FINE.search(re.sub(r"\b(?:no|without)\b", " ", sent, flags=I)) or set(words) & sf.SIGN or re.search(r"\d ?(?:\+|plus)|\btrace\b|\bcataract|sclerosis\b", sent, I)):
        if things & _CARE and eye != "OU" and any(_sides(x[0]) == {"OS" if eye == "OD" else "OD"} for x in _SIDE.finditer(sent)):
            return False      # "Schedule YAG, right eye. ... capsule opacity left eye."
        rest = sf.STRUCTURE.sub(" ", sf.FINE.sub(" ", sent))
        return all(number(w) or w in sf.KNOWN or w in _SIDES or w in {"trace", "mild", "moderate", "severe", "plus", "ns", "nuclear", "sclerosis", "cortical", "cataract", "cataracts", "has", "shows", "is", "are"} for w in _words(rest))
    return False


def named(sent: str, behind: list[str], before: list[str] = ()) -> str:
    """OD | OS | OU, or "NA" = not sure. behind, before: all sentences said after and in front of it."""
    r = _request(sent)
    if not r or not r[1]:
        return "NA"
    things, eye = r
    assessing, assessed = False, set()
    for n, b in enumerate([*before, *behind]):
        if _ASSESSED.match(b):
            assessing, b = True, _ASSESSED.sub("", b, count=1)
        elif _PLANNED.match(b):
            assessing, b = False, _PLANNED.sub("", b, count=1)
        if assessing and (n < len(before) or not _ABOUT_IT.search(b)):
            assessed |= _sides(b)
        elif n >= len(before) and not _harmless(b, things, eye):
            return "NA"
    return "NA" if eye != "OU" and assessed and eye not in assessed else eye      # the right eye is ordered, only the left one is ill
