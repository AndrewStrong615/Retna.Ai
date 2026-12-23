"""More wordings of the omission check (coverage.py): "refill latanoprost", "swap timolol for brimonidine", "visual field next visit",
"OCT of the nerve" under "Plan:", "YAG performed without complication".

These are weaker signs than coverage.py's, so they are kept apart: they can only ADD a question about something coverage.py did not ask
about, never answer, replace or take back one of its questions. Each rule is a whole wording that opens its clause, because the same words
in the middle of a sentence are usually talk ("she forgot to refill her latanoprost", "ask about replacing timolol")."""
from __future__ import annotations

import re

from . import coverage as cov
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


def _clauses(main: str) -> list[str]:
    return [c for c in cov.parts(main) if not cov.PAST.search(c)]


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


def _dosed(main: str) -> list[str]:
    doses = [m.end() for m in sr.FREQ.finditer(main)]
    if not doses or not L.ANY_MED.search(main) or ABOUT_IT.match(main[doses[-1]:]) or TOOK.search(main[doses[-1]:]) or re.match(r"\W*(?:still |now |currently )?on\b", main, I):
        return []
    head = main[:doses[-1]]
    rest = L.ANY_MED.sub(" ", sr.FREQ.sub(" ", STRENGTH.sub(" ", head)))
    return [n for n, rx in L.MED_RE if rx.search(head)] if all(w in DOSING for w in re.findall(r"[a-z0-9'.]*[a-z0-9]", rest.lower())) else []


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
        if cov.REFUSED.search(tail) or not L.ANY_MED.search(plain):
            continue
        for n, rx in L.MED_RE:
            m = rx.search(plain)
            if not m or STAYS.search(plain[m.end():]) or re.search(r"\b(?:cap|box|bottle|dropper|tube) (?:on|of) (?:the |her |his |your )?$", plain[:m.start()], I):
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
    for n, rx in TESTS:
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


def _procedures(main: str, filed):
    for c in _clauses(main):
        plain = sr.WENT_WELL.sub(" ", c)
        if not sr.WAS_DONE.search(c) or sr.NOT_YET.search(c) or BEFORE.search(c):
            continue
        if REMOVED.search(c) and "foreign body" not in filed["orders"].lower() and not cov.REFUSED.search(plain):
            yield "procedures[foreign body removal]", "a procedure"
            continue
        if plain == c or cov.REFUSED.search(plain) or L.RED_EYE.search(c):
            continue
        for n, rx in L.PROC_RE:
            if rx.search(plain) and not rx.search(filed["orders"]):
                yield f"procedures[{n}]", "a procedure"
                break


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
