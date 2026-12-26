"""The eye of an order that names it in words: "Order an OCT of the nerve, both eyes."

An order for the wrong eye is worse than one more question, and four reviews walked past every looser rule ("Nope, left eye.", "He wants the left done first.", "I want the left lens done.", "Scrap that."). So the eye counts only when
- EVERY word of the request is known and it asks for one thing; an operation or a laser is never taken from words, it always asks;
- every sentence said behind it is one of a few known kinds that surely are not about it (a pressure, a plain exam finding, a drug, another whole request, a return visit, the assessment);
- every sentence in front of it that names one eye is such a kind too, or a complaint;
- and, for one eye, the other eye is named nowhere in the dictation except beside a measured number.
Anything else: no eye, and the review asks, as it always did. To ask less often add words, never relax these."""
import re

from . import said_findings as sf
from .diagnoses import CONCEPTS

I = re.IGNORECASE
_JOIN = frozenset("please also we will an a the another new of on and her him them patient to test tests testing scan scans cell cells analysis color colour".split())
_KINDS = {k: frozenset(v.split()) for k, v in {      # one word of two kinds = two things: "refer to retina with OCT"
    "refer": "retina cornea glaucoma oculoplastics specialist", "oct": "oct octa octs", "field": "visual field fields vf hvf humphrey goldmann 24-2 10-2 30-2", "photo": "fundus photo photos photograph photographs autofluorescence faf",
    "dye": "fluorescein angiogram angiography icg indocyanine green", "sound": "b-scan a-scan ultrasound ubm", "map": "topography tomography pentacam", "thick": "pachymetry", "angle": "gonioscopy", "size": "biometry iol master iolmaster",
    "cells": "specular microscopy endothelial count"}.items()}
_PARTS = frozenset("macula macular nerve nerves optic disc rnfl gcl ganglion anterior segment external corneal retinal retina".split())      # "OCT of the macula and nerve, right eye" is one scan
_REFER = re.compile(r"\brefer", I)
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
_FOUND = frozenset("trace mild moderate severe plus ns nuclear sclerosis cortical cataract cataracts has shows is are".split())
_FELT = frozenset("""pain painful blurry blurred blur vision decreased reduced worse redness red floater floaters flashes flash itching itchy tearing irritation irritated burning discharge swelling swollen
    foreign body sensation new sudden gradual loss of curtain distortion distorted wavy with and for since about x a an few last the her his patient here complains complaining reports reporting has have having is
    one two three four five six day days week weeks month months yesterday today morning night ago started follow up follow-up visit central""".split())
_OTHER = re.compile(r"\b(?:other|opposite|fellow|wrong|second|first) (?:eye|side|one)\b", I)
_ABOUT_IT = re.compile(r"\b(?:only|just|start|switch|prefers?|go|oops|mistake|change|before|let|it|that|this|those|these|one|ones|same|other|opposite|fellow|wrong|mixed|swap\w*|first|instead|rather|actually|sorry|correction|mean|meant|no|not|never|cancel\w*|forget|skip|drop|undo|scratch|scrap|hold|wait|do|done|want\w*|need\w*|order\w*|oct|scans?|fields?|photos?|surger\w+|laser|"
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
    if not _WHEN.fullmatch(sent[m.end():] if m else sent[o.end() + len(what):]):
        return None
    what = re.sub(r"[,\s]*(?:(?:of|in|on|for)(?: the)?|the)?\s*$", "", what)
    words = _words(what)
    if re.search(r"[,;:]", what) or not all(w in _JOIN or w in _PARTS or any(w in k for k in _KINDS.values()) for w in words):
        return None
    refers = bool(_REFER.search(o[0]))
    kinds = frozenset(n for n, k in _KINDS.items() if any(w in k and not (w == "retina" and not refers) for w in words))
    if not kinds or refers != ("refer" in kinds) or (len(kinds) > 1 and (refers or "and" not in words or (m and m[1]))):
        return None      # "a visual field and photos of the right eye", "refer to retina with OCT"
    return kinds, ("" if not m else "OU" if not m[1] else "OD" if m[1].lower() == "right" else "OS")


def _drug(sent: str) -> bool:
    from . import own_words      # it reads scribe_review, which scribe reads
    m = _DRUG.match(sent)
    if not m:
        return False
    known = own_words._drugs(sent)
    return bool(known) and known[0][0] <= m.end() + 4 and all(w in _DOSES or w.replace(".", "").replace("/", "").isdigit() for w in _words(re.sub(r"\s+", " ", "".join(c if not any(a <= i < b for a, b, _ in known) else " " for i, c in enumerate(sent)))[len(m[0]):]))


def _measured(words: list[str]) -> bool:
    return bool(words) and words[0] in {"pressure", "pressures", "iop", "vision", "va", "visual", "acuity"} and any(w[0].isdigit() for w in words) and all(w[0].isdigit() or w in _MEASURED for w in words)


def _harmless(sent: str, things: frozenset, eye: str) -> bool:
    words = _words(sent)
    if not words or _measured(words) or _drug(sent):
        return True
    if _BACK.match(sent) and not _SIDE.search(sent) and all(w[0].isdigit() or w in _VISIT for w in words) and re.search(r"\d|week|month|year|day", sent, I):
        return True
    if r := _request(sent):      # another whole request. The same test for another eye may be a correction
        return not (r[0] & things and r[1] != eye)
    if sf.STRUCTURE.search(sent) and not re.search(r"\bones?\b(?! plus)", sent, I) and (sf.FINE.search(re.sub(r"\b(?:no|without)\b", " ", sent, flags=I)) or set(words) & sf.SIGN or re.search(r"\d ?(?:\+|plus)|\btrace\b|\bcataract|sclerosis\b", sent, I)):
        rest = sf.STRUCTURE.sub(" ", sf.FINE.sub(" ", sent))
        return all(w[0].isdigit() or w in sf.KNOWN or w in _SIDES or w in _FOUND for w in _words(rest))
    return False


def named(sent: str, behind: list[str], before: list[str] = ()) -> str:
    """OD | OS | OU, or "NA" = not sure. behind, before: all sentences said after and in front of it."""
    r = _request(sent)
    if not r or not r[1]:
        return "NA"
    things, eye = r
    other = {"OD": {"OS"}, "OS": {"OD"}}.get(eye)
    if other and any(_OTHER.search(b) or any(_sides(x[0]) == other for x in _SIDE.finditer(b)) for b in (*before, *behind) if not _measured(_words(b))):
        return "NA"
    assessing = planning = False
    for n, b in enumerate((*before, *behind)):
        front = n < len(before)
        if _ASSESSED.match(b):
            assessing, planning, b = True, False, _ASSESSED.sub("", b, count=1)
        elif _PLANNED.match(b):
            assessing, planning, b = False, True, _PLANNED.sub("", b, count=1)
        words, single = _words(b), any(len(_sides(x[0])) == 1 for x in _SIDE.finditer(b))
        if front and not single:
            continue
        ill = assessing and not _ABOUT_IT.search(b) and (not single or any(c[1].search(b) for c in CONCEPTS))
        if not (ill or (planning and all(w in _WAIT for w in words)) or (front and all(w[0].isdigit() or w in _FELT or w in _SIDES for w in words)) or _harmless(b, things, eye)):
            return "NA"
    return eye
