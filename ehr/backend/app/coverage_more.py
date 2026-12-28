"""More wordings of the omission check (coverage.py): "refill latanoprost", "swap timolol for brimonidine", "visual field next visit",
"OCT of the nerve" under "Plan:", "YAG performed without complication".

These are weaker signs than coverage.py's, so they are kept apart: they can only ADD a question about something coverage.py did not ask
about, never answer, replace or take back one of its questions. Each rule is a whole wording that opens its clause, because the same words
in the middle of a sentence are usually talk ("she forgot to refill her latanoprost", "ask about replacing timolol")."""
from __future__ import annotations

import re
from functools import lru_cache

from . import coverage as cov
from . import redness
from . import scribe_review as sr
from .ambient import lexicon as L

I = re.I
# how an instruction may open: "Plan: we'll", "Let's", "She should", "Then please"
OPEN = (r"^\W*(?:(?:the plan is(?: to)?|plan|now|and|then|also|so|ok(?:ay)?|please|today|let'?s|let us|(?:we|i|you)(?:'ll| will| would like(?: you)?| want(?: you)?| should| can| need)(?: to)?|"
        r"i'?m|we'?re|i am|we are|going to|(?:she|he|they|(?:the )?patient)(?: should| needs? to| can|'ll| will))\W+)*")
INSTEAD = r"(?:instead of|in place of)"
VERB = (r"(?P<verb>rx|refill|try(?! to\b)|bump|go back on|come off|quit|d/c|swap|replac(?:e|ing)|switch(?:ing)?|chang(?:e|ing)|start(?:ing)?|begin|use|add|giv(?:e|ing) (?:you|her|him|them)|"
        r"put(?:ting)? (?:you|her|him|them) on|prescribe|prescribing|continue|resume|restart|stop|discontinue|hold)\b")
TOLD = re.compile(rf"{OPEN}(?:{INSTEAD} (?:[\w'-]+ ){{1,4}}?)?\W*{VERB}", I)
STOPS = re.compile(r"come off|quit|d/c|stop|discontinue|hold", I)
SWAP = re.compile(r"\b(?:(?:swap|replac(?:e|ing))\b|(?:switch|chang)(?:e|ing)?\b(?=.*\bfrom\b))", I)
OVER = re.compile(rf"\b(?:{INSTEAD}|rather than)\b", I)
STAYS = re.compile(r"^\W*(?:bottles?|brands?|with a mirror|dropper|tube|cap)\b|\bgeneric\b", I)          # "replace the latanoprost bottle every six weeks"
NO_MORE = re.compile(r"\b(?:without|with no|no) (?:any |a |an )?(?:refills?|taper(?:ing)?)\b", I)
WORKING = re.compile(r"\b(?:is|are|was|were|has|have|had|takes?|taking|uses|using|already|currently)\b", I)

HEADING = re.compile(r"^\s*(?:(?:current|home|ocular|eye|past|medical|family|social|slit lamp|fundus|dilated) )*(?:assessment|impression|exam(?:ination)?|hpi|history|"
                     r"chief complaint|medications?|meds|drops|allergies|subjective|objective|findings)\b\s*(?::|\.|$)", I)

MORE_TESTS = {"visual field": r"hvf\b|(?:24|30|10)-2\b", "topography": r"pentacam", "biometry": r"iol ?master|a-?\s?scan", "culture": r"cultures?\b"}
TESTS = [(n, re.compile(rf"\b(?:{'|'.join(filter(None, (old.get(n), MORE_TESTS.get(n))))})", I))
         for old in [dict(cov.ORDERS)] for n in {**old, **MORE_TESTS}]
# the official names of these codes say "computerized ophthalmic diagnostic imaging", not "OCT"
CODES = {"92132": "oct", "92133": "oct", "92134": "oct", "92081": "visual field", "92082": "visual field", "92083": "visual field", "92250": "fundus photo",
         "92235": "fluorescein angiogram", "92025": "topography", "76512": "b-scan", "76514": "pachymetry", "76519": "biometry", "92136": "biometry", "92020": "gonioscopy"}
_FILL = r"(?:(?:to|get|have|do|be|done|an?|the|another|repeat|new|dilated|hemoglobin|humphrey|macular?|baseline|updated|follow-?up|corneal|of|and|both|left|right|eyes?|for|her|his|your) ){0,4}"
WANTS = re.compile(rf"(?:{OPEN}(?:check|do|send|perform|have|get|want|need)|^\W*(?:plan\W+)?(?:(?:she|he|they|(?:the )?patient) )?needs?|^\W*i want)\W+{_FILL}$", I)
WITH = re.compile(r"\b(?:with|for|and|repeat|plus)\W+(?:[\w-]+ ){0,5}$", I)
AFTER_IT = re.compile(r"\b(?:after|following|once|before|until|showed|results?)\b", I)
# A line of a plan with no verb: "Visual field next visit.", "MRI of the orbits, urgent." Every word but the test is one of these.
BARE = set("""plan and also plus with then or of the a an at on in for both left right each eye eyes od os ou macula macular nerve nerves optic retina retinal cornea corneal
    disc brain orbit orbits next visit appointment time week weeks month months year years day days today tomorrow now urgent urgently stat asap soon repeat dilated exam
    one two three four five six eight nine ten twelve hemoglobin please post-op postop pre-op preop baseline follow-up followup""".split())
WHEN = re.compile(r"\b(?:next|please|today|tomorrow|urgent\w*|stat|asap|soon|post-?op|pre-?op|in (?:\d+|an?|one|two|three|four|five|six|eight|nine|ten|twelve) (?:day|week|month|year)s?)\b", I)
RESULT = re.compile(r"\d\.\d|\d(?! ?(?:day|week|month|year)s?\b)", I)
# a test somebody else arranges, one refused or not possible, or one only looked at
NOT_OURS = re.compile(r"\b(?:here (?:today )?(?:to|for)|came|unable|able to|difficult|could ?n[o']t|declin\w+|refus\w+|already|based on|given (?:the|her|his|their)|results?|supposed to|"
                      r"missed|arranged|scheduled|ordered by|elsewhere|yesterday|urgent care|emergency|insurance|pharmacy|(?:other|another|primary care|family|outside|her|his) (?:doctor|physician|provider|pcp)|pcp|"
                      r"asked|forgot|some (?:doctors|people)|avoid|never|no reason|usually|unless|remember|per (?:the|her|his|their)|report|in most|option|gets expensive)\b", I)

# done, but on another day
BEFORE = re.compile(r"\b(?:in|since|on|last|over|the|during)? ?(?:january|february|march|april|may|june|july|august|september|october|november|december|spring|summer|fall|autumn|winter|"
                    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:19|20)\d\d)\b|\b(?:have|has|had) been\b|\bat (?:work|home)\b|\bgets?\b", I)
REMOVED = re.compile(r"^\W*(?:the |a |corneal |metallic )*foreign body (?:was )?removed\b", I)

_SEE = rf"(?:an? |the |our )?{sr._SERVICE}"
SEND_TO = re.compile(rf"^\W*(?:[\w'-]+ ){{0,3}}(?:needs? to|should|must) (?:be seen by|see) {_SEE}(?=\W*$|\W+(?:this|next|today|tomorrow|for|about|within|asap|urgent\w*|soon|specialist|clinic|service)\b(?! \d+ degrees))"
                     rf"|{OPEN}send (?:\w+ )?to {_SEE}\b|^\W*(?:plan\W+)?{sr._SERVICE} (?:consult\w*|referral)\b(?=\W*$|\W+(?:this|next|today|tomorrow|asap|urgent\w*|in|for)\b)", I)


# What depends on the words alone is looked up once: the note is reviewed after every edit, the dictation stays the same.
@lru_cache(4096)
def _clauses(main: str) -> tuple[str, ...]:
    return tuple(c for c in cov.parts(main) if not cov.PAST.search(c))


@lru_cache(4096)
def _tests(clause: str) -> frozenset:
    return frozenset(n for n, rx in TESTS if rx.search(clause))


@lru_cache(4096)
def _drugs(clause: str) -> tuple:
    return tuple((n, rx) for n, rx in L.MED_RE if rx.search(clause)) if L.ANY_MED.search(clause) else ()


@lru_cache(4096)
def _bare(main: str) -> bool:
    rest = main
    for _, rx in TESTS:
        rest = rx.sub(" ", rest)
    return not RESULT.search(rest) and all(w in BARE or w.isdigit() for w in re.findall(r"[a-z0-9-]+", rest.lower()))


# "Moxifloxacin and ketorolac four times a day in the left eye.": drugs with their dosing and no verb. Up to the last dose every word is one of these.
DOSING = cov.RX_WORDS | {"and", "then", "plus", "also", "oral", "topical", "new", "a.m", "p.m", "am", "pm"}
STRENGTH = re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|mg\b|percent\b|milligrams?\b)", I)
# Asked only where something is being prescribed: after an assessment, right after another instruction about a drug, or with a course of its own.
JUDGEMENT = re.compile(r"\b(?:assessment|impression)\b", I)
COURSE = re.compile(r"\bfor (?:the next )?(?:an?|\d+|one|two|three|four|five|six|seven|eight|ten|fourteen)(?: (?:to|or) \w+)? (?:more )?(?:days?|weeks?|months?)\b|\bday course\b|\baround the clock\b|\bwhile awake\b|\bthen (?:stop|taper|once|twice|\w+ times|\d+ mg)\b", I)
TOOK = re.compile(r"\b(?:since|stopped|finished|completed|ran out|from|years?|quit|already|until (?:last|yesterday)|last (?:week|month|visit)|by (?:her|his|their|the|dr))\b", I)
UNCHANGED = re.compile(r"\b(?:stable|no change|unchanged|same|well controlled|controlled|at (?:goal|target)|current|complian\w*|side effects?|urgent care|emergency)\b", I)      # beside it: what the patient takes already
ABOUT_IT = re.compile(r"\W*(?:(?:in|the|both|left|right|eyes?|od|os|ou)\W+)*(?:is|are|was|were|has|have|had|seems?|works?|working|helps?|controls?|tolerat\w+)\b", I)      # "Latanoprost at bedtime is working well."
# these headings open no list of what the patient takes already ("Medications: latanoprost at bedtime. Timolol twice a day." does)
JUDGED = re.compile(r"^\W*(?:assessment|impression|exam|slit|fundus|dilated|findings|objective)", I)


@lru_cache(4096)
def _dosed(main: str) -> tuple[str, ...]:
    doses = [m.end() for m in sr.FREQ.finditer(main)]
    if not doses or not L.ANY_MED.search(main) or ABOUT_IT.match(main[doses[-1]:]) or TOOK.search(main[doses[-1]:]) or re.match(r"\W*(?:still |now |currently )?on\b", main, I):
        return ()
    head = main[:doses[-1]]
    rest = L.ANY_MED.sub(" ", sr.FREQ.sub(" ", STRENGTH.sub(" ", head)))
    return tuple(n for n, rx in L.MED_RE if rx.search(head)) if all(w in DOSING for w in re.findall(r"[a-z0-9'.]*[a-z0-9]", rest.lower())) else ()


def _role(lead: str) -> str:
    """Of the drug right after these words: "goes" (swap A for .., .. instead of A and B), "comes", or "" (not said: "instead of switching to A")."""
    if over := [m.end() for m in OVER.finditer(lead)]:
        gap = lead[over[-1]:]
        if not re.search(rf"\b{VERB}", gap, I):
            return "" if re.search(r"\w{3}ing\b", gap) else "goes"
        if re.match(r"\W*(?:switch|chang|start|us|add|giv|replac)ing\b", gap, I):
            return ""
    swap = SWAP.search(lead)
    return "goes" if swap and not re.search(r"\b(?:for|with|to)\b", lead[swap.end():], I) else "comes"


def _medications(main: str, in_plan: bool, filed):
    for clause in _clauses(main):
        plain = NO_MORE.sub(" ", clause)
        told = TOLD.search(plain)
        tail = re.sub(rf"\b(?:{INSTEAD}|rather than)\b", " ", plain, flags=I)
        if cov.REFUSED.search(tail) or not (drugs := _drugs(plain)):
            continue
        for n, rx in drugs:
            m = rx.search(plain)
            if STAYS.search(plain[m.end():]) or re.search(r"\b(?:cap|box|bottle|dropper|tube) (?:on|of) (?:the |her |his |your )?$", plain[:m.start()], I):
                continue
            role = _role(plain[:m.start()])
            if told and role == "goes" and not STOPS.match(told["verb"]):          # not in "stop timolol instead of latanoprost"
                what = "a medication to be replaced"
            elif told and role == "comes" and m.start() >= told.end("verb"):
                what = "a stopped medication" if STOPS.match(told["verb"]) else "a medication"
            elif in_plan and sr.FREQ.search(plain) and not WORKING.search(plain) and re.fullmatch(r"\W*(?:plan\W+)?(?:(?:oral|topical|the)\W+)*", plain[:m.start()], I):
                what = "a medication"                                     # "Plan: ... Moxifloxacin every hour left eye."
            else:
                continue
            where = filed["meds"] + (" ; " + filed["plan"] if what != "a medication" else "")
            if not rx.search(where) and n not in where.lower():
                yield f"medications[{n}]", what


def _orders(main: str, in_plan: bool, filed, billed):
    clauses = _clauses(main)
    bare = _bare(main) and (in_plan or bool(WHEN.search(main)))
    back = cov._later(main) and any(cov.RETURN.search(c) for c in clauses)
    named = {n for c in clauses for n in _tests(c)}
    for n, rx in TESTS:
        if n not in named:
            continue
        for c in clauses:
            m = rx.search(c)
            if not m or cov.REFUSED.search(c) or cov.reported(c, m):
                continue
            lead = c[:m.start()]
            if bare or WANTS.search(lead) or back and (WITH.search(lead) or not lead.strip()) and not AFTER_IT.search(main):
                later = cov._later(main)
                if not rx.search(filed["next"] if later else filed["orders"]) and (later or n not in billed):
                    yield f"orders[{n}]", "an order"
                break


# --- "Injection": a red eye, or a treatment? ------------------------------------------------------------------------
RED = re.compile(r"\binj|\bred(?:ness|dened)?\b|hyperemi|\bflush|erythem|scleritis", I)
_GRADED = r"(?!\d|one\b|two\b|three\b|four\b|trace\b|mild|moderate|severe|diffuse|some\b)"
NO_RED = re.compile(rf"\(-\)\s*inj|\b(?:no|not|without|denies|negative for)\b(?:\W+{_GRADED}\w+){{0,3}}?\W+(?:inj|red\b|redness|hyperemi|flush)|\b(?:inject\w*|redness)(?:\W+\w+){{0,2}}\W+(?:is |has |have )?(?:now |completely |all )?(?:resolved|gone|cleared)\b", I)
GIVEN_DRUG = re.compile(rf"\b(?:{redness.EYE_DRUG}|intra-?\s?vitreal)\b(?=.*\b(?:given|administered|placed|injected|performed|done|tolerated|today|no reflux|gauge|\d+ ?g needle|0\.05|lot (?:number|#))\b)|\bput (?:\w+ )?(?:{redness.EYE_DRUG})|\b(?:{redness.EYE_DRUG}) (?:went in(?:to)?|in o[dsu])\b|\blot (?:number|#)[^.;]*\b(?:{redness.EYE_DRUG})|\bintra-?\s?vitreal (?:{redness.EYE_DRUG})|\b(?:put|received|got|gave|(?<!was )(?<!were )(?<!been )(?<!previously )treated with) (?:\w+ ){{0,3}}?(?:{redness.EYE_DRUG})|\b(?:received|got|gave|given)(?: \w+){{0,2}} shot\b(?! (?:record|history))", I)
DRUG, ON_DRUG = re.compile(rf"\b(?:{redness.EYE_DRUG})", I), re.compile(r"\b(?:on|continu\w*|respon\w*|plan|due|needs?|next)\b", I)
INJECTION = re.compile(r"\binj(?:ect(?:ions?|ed))?\b(?!\s+(?:sites?|visits?|intervals?|schedule|series|clinic|room|therapy|protocol|frequency|eyes?)\b)", I)
# "Tetanus shot given" after an injury: into the arm, never into the eye
VACCINE = re.compile(r"\b(?:tetanus|tdap|flu|influenza|covid|pneumonia|pneumococcal|shingles|rabies|hepatitis|b-?12|allergy)(?: (?:booster|vaccine|toxoid))?(?: (?:shots?|injections?|jab))\b", I)
# words that point at an injection without saying that one was given at this visit
SPOKEN_OF = re.compile(r"\b(?:(?:here|presents?|comes?|came|comes in|due|time) for|refer\w*|send|skip\w*|transfer\w*|consider\w*|hold|denied|scheduled?|candidate|consent\w* for|risks?|benefits?|discuss\w*|before|prior to|since|post|pre|until|between|after|insulin|b12|allergy|flu|tetanus|botox|"
                       r"last|previous|usual|trigger|recommend\w*|suggest\w*|offer\w*|would|could|wants?|refus\w*|stopp?\w*|possible|maybe|if|whether|husband|wife|mother|father|son|daughter|brother|sister)\b[^.;]{0,40}\binj|\binjections\b|\binj\w*[^.;]{0,25}\b(?:cancel\w*|absent|0|denied|deferred|on hold|outside|elsewhere|brow|trigger)\b|\binj\w*\W+(?:was|were) (?:on|in (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))", I)


# words that say all the same that it was given now: "here for injection OS, which was performed without complication", "her last one was 6 weeks ago eylea injected od today"
_SHOT = rf"(?:inj(?:ect(?:ion|ed))?|{redness.EYE_DRUG})"
_DONE = r"(?:performed|done|given|administered|injected|tolerated|completed|went (?:well|fine)|as planned|without (?:any )?complications?)"
NOW_GIVEN = re.compile(rf"\b{_SHOT}\b(?:\W+(?!not\b|no\b|if\b|or\b|could|would|refus|declin|cancel|defer|consider|last\b|ago\b|yesterday|later|before|auth|submit|week|month)\w+){{0,8}}?\W+today\b", I)
WENT_FINE = re.compile(rf"\bno (?:problems?|complications?|issues?|pain|trouble|difficult\w+) with (?:the |her |his |today['’]?s )?(?:injection|{redness.EYE_DRUG})", I)      # "no problems with the injection OS"
SHOT_WORD = re.compile(rf"\b{_SHOT}\b", I)
_NO_SHOT = re.compile(r"(?:\b(?:no|not|without|never|prior auth\w*|authorization)|n['’]?t)(?:\W+(?:the|an?|any|more|further|for|eylea|avastin|lucentis|vabysmo|need|inject|give|get|intravitreal)){0,3}\W*$", I)
_NOT_SO = re.compile(r"^\W+(?:\w+\W+){0,4}?(?:deferred|cancel\w*|not (?:needed|given|done|performed)|postponed|held|on hold|declined|refused|after (?:prior )?auth\w*)\b", I)
CAME_FOR = re.compile(rf"\b(?:here|presents?|comes?|came|comes in|due|time|scheduled?|consent\w*)\b[^.;]{{0,30}}\b{_SHOT}\b[^.;]{{0,60}}?\b{_DONE}\b|\binj\w*[^.;]{{0,25}}\bas planned\b", I)
NOT_GIVEN = re.compile(r"\b(?:refus\w*|declin\w*|cancel\w*|defer\w*|denied|never|not (?:done|given|performed|injected)|if|would|could|insulin|b12|allergy|flu|covid|botox|brow|trigger|cortisone|husband|wife|mother|father|son|daughter|brother|sister|consider\w*|recommend\w*|suggest\w*|offer\w*|wants?|hold|discuss\w*|may|might|will|going to|plan\w* to|consent\w* for)\b", I)


_EYES = r"(?:o\.?[dsu]\b\.?|right|left|both|eyes?|the|in|into|was|were|injections?|inj)"
JUST_GIVEN = re.compile(rf"\b(?:(?:{redness.EYE_DRUG})(?: {_EYES}){{0,5}} (?:injected|given|administered|performed)|injections?(?: {_EYES}){{0,5}} (?:given|performed|done|administered)|injected(?: {_EYES}){{0,4}} (?:with )?(?:{redness.EYE_DRUG}))\b", I)
_THEN = re.compile(rf"^(?:\W+(?:{_EYES[3:-1]}|on|at|by|to|her|his|a))*\W+(?:last|previous|yesterday|\w+ (?:days?|weeks?|months?|years?) ago|dr|doctor|elsewhere|another|other|before|outside|{'|'.join(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'])}|\d+/\d+|\w+day (?!today))", I)
_ONCE = re.compile(r"\b(?:last|previous|prior|after|since|before|when|where|until|post|history|had|if|or|not|no|never)\b[^.;,]*$", I)


def now_given(c: str, sent: str, after: str) -> bool:
    """Do these words say that an injection was given at this visit, whatever else they talk about?"""
    for at in SHOT_WORD.finditer(c):
        m = NOW_GIVEN.match(c, at.start())
        if m and re.search(rf"\b(?:{_DONE}|{redness.EYE_DRUG})\b", m[0], I) and not NOT_GIVEN.search(c[max(0, m.start() - 25):m.end()]) and not _NO_SHOT.search(c[:m.start()]) and not _NOT_SO.search(c[m.end():]):
            return True
    m = JUST_GIVEN.search(c)
    if m and not NOT_GIVEN.search(re.split(r"[,;]", c[max(0, m.start() - 40):m.start()])[-1] + m[0]) and not _ONCE.search(c[max(0, m.start() - 40):m.start()]) and not _THEN.search(c[m.end():]):
        return True
    if WENT_FINE.search(c):
        return True
    return not NOT_GIVEN.search(sent) and bool(CAME_FOR.search(sent) or re.search(r"\b(?:here|presents?|comes?|came|comes in|due|time) for\b", c, I) and redness.then_done(after))


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
# a treatment given, but not here and now: "Eylea was given in the right eye in October", "by Dr. Kim"
NOT_HERE = re.compile(rf"\b(?:gets?|receives?|getting|receiving) (?:\w+ )?(?:{redness.EYE_DRUG})|\b(?:inj\w*|given|gave|administered|placed)\b(?:(?!today|now)[^;]){{0,45}}?(?:\b(?:last (?:week|month|year|visit|time|summer|fall|winter|spring)|yesterday|\w+ ago|(?:by|from|with) (?:dr|doctor|her|his|another|the)\b|in {_MONTH}|{_MONTH} \d+(?:st|nd|rd|th)?|before the|planned|elsewhere)\b|\b\d{{1,2}}/\d{{1,2}}\b)"
                      r"|\bdr\.? \w+ (?:\w+ )?inj|\bs/p\b|\bstatus post\b|\blater today\b|\bprior auth\w* (?:for|was|is|submitted)|\bsubmitted\b", I)
SHOT = re.compile(rf"\binject|\bintra-?\s?vitreal|\b(?:{redness.EYE_DRUG})", I)
BACK = re.compile(r"\b(?:return|follow|back|rtc|recheck|see (?:her|him|them)|(?:days?|weeks?|months?) for)\b", I)


def injections(text: str, findings, filed, orders, asked: str, items) -> list[tuple[str, str, str]]:
    """Every "injection" of the dictation that the note holds neither as a red eye nor as a treatment and that no other question quotes. When the words
    are surely redness the question says so; when they could be either it asks which. Before, the first was taken for a treatment; now it must not vanish."""
    if not (SHOT.search(text) or INJECTION.search(text) or GIVEN_DRUG.search(text)):
        return []
    exam = {k: str(v) for k, v in findings.model_dump().items() if v and k not in ("assessment_text", "plan_text")}
    red, either, sure, done = [], [], False, " ; ".join(filed["orders"].split(" ; ")[len(orders):])

    told, fields = " ; ".join([asked, *(m for *_, m in items)]), {f for _, f, _ in items}
    told_red = " ; ".join([asked, *(m for _, _, m in items if re.match(r"(?:Exam|Normal exam|Redness|Conjunctiva)\b", m))])      # a question about a hemorrhage beside it is about something else
    of_treatment = " ; ".join([asked, *(m for _, f, m in items if not f.startswith("findings["))])      # "a finding was dictated" does not stand for a treatment

    def held(eyes):
        return any((k.startswith("conjunctiva") and RED.search(v) or re.search(r"\binj", v, I)) and not NO_RED.search(v) and (not eyes or sr.eye_of(k) in (None, *eyes)) for k, v in exam.items())

    def said(c, sent="", after=""):          # "Intravitreal Eylea right eye, 2 milligrams, tolerated well": the drug and the eye in one piece, that it was given in another
        return INJECTION.search(c) or GIVEN_DRUG.search(c) or DRUG.search(c) and not ON_DRUG.search(c) and (GIVEN_DRUG.search(sent) or bool(after) and redness.then_done(after))

    in_plan = False
    spans = [text[s:e] for s, e in sr.sentences(text)]
    for i, sent in enumerate(spans):
        in_plan = bool(cov.PLAN_HEAD.search(sent) or in_plan and not HEADING.search(sent))
        nothing = i + 1 < len(spans) and (cov._taken_back(sent, spans[i + 1]) or re.search(r"\b(?:declin|cancel)\w*", spans[i + 1], I) and said(spans[i + 1]) and not _GIVEN.search(sent))
        after = spans[i + 1] if i + 1 < len(spans) else ""
        if not said(sent, "", after) or cov.QUESTION.search(sent) or cov.LONG_AGO.search(sent) and not re.search(r"\bsince\b", sent, I) or cov.NOT_MINE.search(sent):
            continue
        cut, flat = cov.parts(sent), " ".join(sent.split())
        for c in cut if any(redness.within(c, sent) != c for c in cut) or redness.without(sent) == sent else [sent]:       # "injection and discharge OD" is only plain as a whole
            c = " ".join(c.split()).strip(" .;")
            eyes = sr.sides(c) or sr.sides(sent) or re.match(r"\W*procedures?\b", sent, I) and sr.sides(after)       # "Procedure: intravitreal injection. Eye: right."
            if not said(c, sent, after) or not eyes:
                continue
            rest = redness.within(c, flat)       # a visit spoken without a full stop can hold both, the red eye and the treatment
            if rest != c:
                sure = True
                if not (NO_RED.search(c) or cov.PAST.search(re.sub(r"\b(?:was|were) given\b.*|\bused yesterday\b", "", c, flags=re.I)) and not re.search(r"\b(?:than|since|as|much|now)\b", c, I) or cov.CONDITION.search(c) or c in told or held(eyes)):
                    red.append(c)
            if not in_plan and not nothing and now_given(rest, redness.without(sent), after) and not on_the_note(SHOT, rest, orders, done) and c not in of_treatment and "procedures[intravitreal injection]" not in fields:
                either.append(c)
                sure = True
            elif rest != c:
                continue
            elif not (in_plan or nothing or NOT_HERE.search(c) or on_the_note(SHOT, c, orders, done) or c in (of_treatment if redness.needle(c) or redness.counted(c) else told_red) or "procedures[intravitreal injection]" in fields or SPOKEN_OF.search(c) or cov.CONDITION.search(c) or NO_RED.search(c)
                      or cov.REFUSED.search(smooth(re.sub(r"\b(?:no|without) (?=reflux|issue|problem|complication|discomfort|pain|difficult)", "", c), sent)) or not redness.needle(c) and (cov.PAST.search(c) or sr.HIST.search(c))
                      or another(c) or BACK.search(sent[:sent.find(c[:12]) + 1] + c) and not (redness.needle(c) or sr.NOW.search(c))):
                either.append(c)
    out = []
    if red:
        out.append(("uncertain", "findings[redness]", f"Redness: a finding was dictated ({_quotes(red)}) but is not in the draft"))
    asks = [c for c in either if redness.needle(c) or redness.counted(c) or sure or not held(sr.sides(c))]       # with no plain red eye at this visit, a red conjunctiva in the note is this one
    if asks:
        what = "a procedure" if any(redness.needle(c) for c in asks) else "an injection (redness or a treatment)"
        out.append(("uncertain", "procedures[intravitreal injection]", f"Intravitreal injection: {what} was dictated ({_quotes(asks)}) but is not in the draft"))
    return out


def _quotes(words: list[str]) -> str:
    return " and ".join(f'"{w}"' for w in dict.fromkeys(words))


def _procedures(main: str, filed):
    for c in _clauses(main):
        plain = sr.WENT_WELL.sub(" ", c)
        if not sr.WAS_DONE.search(c) or sr.NOT_YET.search(c) or BEFORE.search(c):
            continue
        if REMOVED.search(c) and "foreign body" not in filed["orders"].lower() and not cov.REFUSED.search(plain):
            yield "procedures[foreign body removal]", "a procedure"
            continue
        if plain == c or cov.REFUSED.search(plain):
            continue
        plain = VACCINE.sub(" ", redness.without(plain)) if redness.within(c, main) == redness.without(c) else ""
        for n, rx in L.PROC_RE:
            if rx.search(plain) and not rx.search(filed["orders"]):
                yield f"procedures[{n}]", "a procedure"
                break


# --- A treatment given today, beside what is said about the next one -----------------------------------------------
_GIVEN = re.compile(sr.WAS_DONE.pattern + r"|\b(?:gave|did|went well|tolerated)\b", I)
_NEXT = re.compile(r"\b(?:another|next|repeat\w*|again|further|continu\w*|future)\b", I)
_ORDERS = re.compile(r"\b(?:schedule|order|book|get|obtain|arrange)\b", I)


@lru_cache(4096)
def smooth(clause: str, main: str) -> str:
    """The clause without its "without complication", when it says that something was done here and now: that "without" refuses nothing."""
    quiet = sr.NOT_YET.search(clause) or BEFORE.search(clause) or NOT_OURS.search(main) or cov.NOT_MINE.search(main)
    return clause if quiet or not sr.WAS_DONE.search(clause) else sr.WENT_WELL.sub(" ", clause)


def another(words: str) -> bool:
    """Is this about the next treatment, not today's?"""
    return bool(cov._later(words) or _NEXT.search(words)) and not sr.NOW.search(words)


@lru_cache(4096)
def past(clause: str) -> bool:
    """coverage.PAST, except that "the injection was given today" is today."""
    return bool(cov.PAST.search(re.sub(r"\bwas given\b", "given", clause, flags=I) if re.search(r"\b(?:today|now|just)\b", clause, I) else clause))


def takes_back(refusal: str, words: str, rx) -> bool:
    """Does this refusal undo what was said before? Not a treatment that was plainly given: "no injection in the other eye", "no more injections planned"."""
    done = given(words, rx) and any(_GIVEN.search(c) and rx.search(c) for c in cov.parts(words))
    return not (done and not re.search(r"\b(?:scratch|cancel\w*|actually|sorry|did(?:n'?t| not)|was(?:n'?t| not)|not (?:done|given)|instead|wrong|mistake|unable|could(?:n'?t| not))\b", refusal, I)
                or another(refusal) and given(words, rx))


def given(words: str, rx) -> bool:
    """Does a clause plainly say that this treatment (rx) was done today?"""
    return any(rx.search(redness.without(c)) and (_GIVEN.search(c) or sr.NOW.search(c)) and not (sr.NOT_YET.search(c) or past(c) or BEFORE.search(c) or another(c))
               and not cov.REFUSED.search(smooth(c, words)) for c in cov.parts(words))


def beside(old: str, new: str, rx) -> tuple[bool, bool]:
    """(does the earlier sentence stay in the question, does the later one join it?) for two sentences about the same treatment. What was given
    today is asked about by its own sentence: "back in eight weeks for another injection" must not take its place."""
    was, now = given(old, rx), given(new, rx)
    if was and not now:
        return True, bool(_ORDERS.search(new) or not another(new))
    if was and now and not sr.sides(new):          # "The injection was tolerated well.": the same one, unless it names another drug
        a, b = ({m.group(0).lower() for m in L.ANTI_VEGF.finditer(w)} for w in (old, new))
        return (True, False) if not (a and b - a) else (True, True)
    return bool(now and not was and another(old) and _ORDERS.search(old)), True


FOR_LATER = re.compile(r"^\W*(?:schedule|book|get|obtain|arrange|order|repeat|refer|plan)\b|\bprior auth", I)


def on_the_note(rx, sent: str, orders, done: str) -> bool:
    """Is a treatment that was given today filed? By a code or the physician's own words (done), or by an order that is not about the next one."""
    return bool(rx.search(done) or any(rx.search(o.title) and (given(o.title, rx) or not another(o.title) and not (given(sent, rx) and FOR_LATER.search(o.title))) for o in orders))


def unfiled(text: str, orders, filed: dict[str, str], asked: str, billing):
    """(field, what, the words) for each instruction in these weaker wordings that the note does not hold. `filed` and `asked` are coverage.py's."""
    billed = {CODES.get(c.code) for c in [*billing.procedures, *billing.diagnostics]}
    in_plan = listed = judged = told = False      # what follows "Plan:" is the plan too, until another heading; listed = what the patient takes already is being told
    spans, last = [text[s:e] for s, e in sr.sentences(text)], []
    for i, sent in enumerate(spans):
        in_plan = bool(cov.PLAN_HEAD.search(sent) or re.match(r"\W*plan\W*$", sent, I) or in_plan and not HEADING.search(sent))
        judged = judged or bool(JUDGEMENT.search(sent))
        told = bool(TOLD.search(sent) and L.ANY_MED.search(sent)) or told and not HEADING.search(sent)
        listed = not in_plan and not told and not JUDGED.search(sent) and not JUDGEMENT.search(sent) and bool(listed or HEADING.search(sent) or L.ANY_MED.search(sent) and WORKING.search(sent))
        cond = cov.CONDITION.search(sent)
        main = sent[:cond.start()] if cond else sent
        if cov.QUESTION.search(sent) or cov.LONG_AGO.search(main) or cov.NOT_MINE.search(main) or NOT_OURS.search(main) \
                or i + 1 < len(spans) and cov._taken_back(sent, spans[i + 1]):
            continue
        if in_plan or not listed and (judged or told or COURSE.search(main)) and not UNCHANGED.search(" ".join(spans[max(0, i - 1):i + 2])):
            last += [(f"medications[{n}]", "a medication", " ".join(sent.split())) for n in _dosed(main)
                     if n not in (filed["meds"] + asked).lower() and not dict(L.MED_RE)[n].search(filed["meds"])]
        found = [*_medications(main, in_plan, filed), *_orders(main, in_plan, filed, billed), *_procedures(main, filed)]
        if any(SEND_TO.search(c) and not cov.REFUSED.search(c) for c in _clauses(main)):
            to = cov._services(sent)
            if not (any(w in filed["orders"].lower() for w in to) if to else re.search(r"refer|consult|send", filed["orders"], I)):
                found.append(("orders[referral]", "a referral"))
        for field, what in found:
            if field[field.index("[") + 1:-1] not in asked.lower():
                yield field, what, " ".join(sent.split())
    yield from last      # behind the rest: one question per drug, and "Come off timolol" must not give way to "Timolol twice a day"
