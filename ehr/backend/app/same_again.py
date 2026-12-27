""""Refill all drops.", "Same plan as last time.", "Same tests, same interval.": orders that point at something that is written down elsewhere.

Before 2026-12-27 such a sentence was signed with everything green, and nobody was told: no refill, no test, no return visit. Now it is ONE blocking question that
shows what the words stand for, as rows: the refills from the patient's ACTIVE medication list, the tests and the return visit from the last signed visit. One press
files exactly the rows that are ticked.

- NOTHING IS FILED BY ITSELF, and nobody guesses: "extend" is never turned into a number, a treatment is never repeated by a press, and a line that may be stopped, has no
  directions or belongs to a chart two people shared is not offered, but named with the reason.
- This module only ADDS a question. The one it takes the place of is "Refill latanoprost." -> "which eye?", when the list has exactly one line of that drug.
- What is harmless is a list of WORDS (`_SAFE`): every sentence with another word that may speak about the rows stands beside them, and then no button is highlighted. To allow
  a wording add its words, never relax the rule.
- A refill is a line of the medication list, word for word, with `refill` set (scribe.MedDraft). /sign makes it a technician's task like a refill ordered on the phone.
"""
import datetime as dt
import re
from dataclasses import dataclass
from functools import lru_cache

from . import coverage as cov
from . import med_list, returns
from . import scribe_review as sr

I = re.I
FIELD, CODE = "plan[same again]", "same_again"

_OF = r"(?:(?:of|the|her|his|their|your|our|my|this|that|these|those|patient'?s|current|usual|regular|existing|present|same|previous|prior|last|other|remaining|two|three|four|five|both|all|eye|ocular|ophthalmic|glaucoma|topical|chronic|daily|home|active|routine)\s+)*"
_DROPS = r"(?:(?:eye ?)?drops?|gtts?|meds?|medications?|medicines?|prescriptions?|scripts?|rx(?:'?s)?|bottles?|regimen|everything|(?:all|both|each) of (?:them|these|those|it)|them(?: all)?|these|those|it all|all|the (?:rest|others?|same))"
_REFILL = re.compile(r"\b(?:re[- ]?fill?(?:s|ed|ing|able)?|rfs?(?= (?:x|all|both|her|his|the|on|for|of|drops?|gtts?|meds?|everything|\d|[a-z]{6,}))|renew(?:s|al|als|ed|ing)?|re-?new(?:s|al|als|ed|ing)?|re-?order(?:s|ed|ing)?|re-?up|re-?prescrib(?:e|es|ed|ing)|re-?issue|re-?suppl(?:y|ies)|top up|"
                     rf"(?:more|another|new|additional|extra|fresh) (?:bottles?|supply|suppl(?:y|ies)|prescriptions?|scripts?|rx)(?: (?:of|for) {_OF}{_DROPS})?|(?:90|ninety)[ -]day supply|"
                     rf"(?:extend|another (?:year|\\d+ months?|six months|three months) (?:of|on|for)) {_OF}(?:drops?|gtts?|meds?|medications?|prescriptions?|scripts?|refills?)|"
                     rf"(?:send|sent|sending|call|phone|e-?prescribe|e-?scribe|prescribe|write)(?: (?:in|out|over|for|new|her|him|them))* {_OF}(?:(?:eye ?)?drops?|gtts?|meds?|medications?|medicines?|prescriptions?|scripts?|rx|bottles?)\b(?!'))", I)
# "Send in latanoprost.", "call timolol in to the pharmacy": the drug itself is named
_SEND = re.compile(r"\b(?:send|sent|sending|call|phone)\b(?! (?:her|him|them|us|me|if|when|with)\b)", I)
# a word for "refill" beside these is another thing, and other checks ask about it (glasses.py, plan_lines.py)
_NOT_DROPS = re.compile(r"\b(?:glasses|readers?|bifocals?|progressives?|sunglasses|polycarbonate|placard|records?|spectacles?|contacts?|contact lens(?:es)?|lens(?:es)?|licen[cs]e|referral|authori[sz]ations?|insurance|subscription|passport|capillar\w*|gas|tamponade|bubble|oil|orders? (?:the )?(?:mri|ct|labs?|blood))\b", I)
_EYE_DROPS = re.compile(r"\b(?:drops?|gtts?|meds?|medications?|medicines?)\b", I)
_ALL = re.compile(rf"\b(?:(?:all|both|every|each|everything|them|these|those|rest|others?|same|her|his|their|the) {_OF}{_DROPS}|{_DROPS})\b", I)
_NONE_NEEDED = re.compile(r"\W*(?:(?:she|he|they|patient|pt|the patient|currently|today|there (?:are|is)|also|and|has|have|does|do|did)\W+)*(?:"
                          r"no (?:new |more |further |additional )?(?:refills?|renewals?|prescriptions?|scripts?|meds?|medications?)(?: (?:is|are|were|was))?(?: (?:needed|necessary|required|requested|wanted|due|today|at this time|at this visit|this visit|now))+"
                          r"|no (?:new |more |further )?(?:refills?|prescriptions?|scripts?)|no need for (?:any |more |new )?(?:refills?|renewals?|prescriptions?)|den(?:ies|ied|y) (?:any )?needs? for (?:refills?|prescriptions?)"
                          r"|(?:not |n't )due for (?:any )?(?:refills?|renewals?)|(?:not|n't|doesn't|does not|don't|do not) need (?:any |more |new )*(?:refills?|renewals?|prescriptions?)"
                          r"|(?:not|didn't|doesn't) need (?:any |her |his |their |all )*(?:drops|meds|medications|prescriptions) refilled|(?:not|didn't) need (?:any )?refills|(?:refills?|prescriptions?) (?:left|remaining)(?: (?:on|for|at) [^.;,]{2,40})?|(?:has |have )?(?:enough|plenty of|sufficient) refills(?: (?:until|till|for|through) [^.;,]{2,40})?|(?:has |have |still has |still have )?(?:refills?|prescriptions?) (?:are |is )?(?:up to date|current|on file|at the pharmacy|left|remaining)|(?:has|have) (?:refills|refills left)|gets? (?:(?:her|his|their|all) )*(?:refills?|drops|meds|medications) (?:from|through|at) [^.;,]{2,40}|(?:refills?|renewals?) (?:is |are |was |were )?(?:not (?:needed|necessary|required|requested|wanted|due)|declined)|(?:declin(?:es|ed)|refus(?:es|ed)) (?:any )?(?:refills?|renewals?)"
                          r"|(?:has |have )?(?:plenty of|enough|sufficient|adequate) (?:refills?|drops|bottles|supply)(?: (?:left|remaining|on file|at (?:the pharmacy|home)))*)(?: (?:for|on|of) (?:(?!but|except|only|just|and|yes)[\w-]+ ?){1,3})?(?: (?:today|now|at this time|at this visit|this visit))*\W*", I)

_TEST = r"(?:tests?|testing|imaging|images?|scans?|scanning|studies|study|diagnostics?|photos?|photography|work-?ups?|measurements)"
_SAME_TESTS = re.compile(rf"\b(?:(?:the |all |all the )?same orders|(?:the |all |all the |all of the )?same (?:\w+ ){{0,2}}?{_TEST}|(?:repeat|redo|reorder|re-order|order|get|obtain|do|schedule|again) (?:(?:all|of|the|her|his|same|usual|those|these|last|visit'?s|time'?s|previous|prior|today'?s|both|every|annual|yearly|routine|glaucoma|baseline)\s+)+{_TEST}"
                         rf"|repeat {_TEST}|{_TEST} (?:as (?:before|last (?:time|visit)|usual|previously)|the same|(?:is|are|stays?) the same)|(?:usual|regular|routine|yearly|annual) (?:\w+ )?{_TEST}|both tests|{_TEST} to be repeated)\b", I)
_WAIT = r"(?:interval|intervals|follow[- ]?ups?|f/?u|schedule|spacing|timing|time ?frame|frequency|recall|return(?: visit)?|appointment)"
_LIKE_BEFORE = r"(?:as (?:before|usual|previously|last (?:time|visit)|planned|scheduled|always|normal)|like (?:before|last time)|(?:at|in|on|with) (?:the |her |his |their )?(?:same|usual|regular|normal|routine|current|previous) (?:\w+ )?(?:interval|time ?frame|schedule|time|spacing|frequency)|(?:in )?(?:the )?same (?:time|amount of time|as (?:before|last time|last visit)))"
_INTERVAL = re.compile(rf"\b(?:same (?:\w+ )?{_WAIT}|(?:keep|maintain|continue|stay (?:at|on|with)|hold|leave|no change (?:in|to)|unchanged|usual|regular|current|existing) {_OF}(?:\w+ )?(?:interval|spacing|follow[- ]?up (?:interval|schedule|visits?)|return (?:interval|visit|schedule))"
                       rf"|(?:interval|follow[- ]?up|f/?u|return visit|next (?:visit|appointment)|recall) (?:is |stays? |remains? )?(?:the same|unchanged|as before|as usual|same)"
                       rf"|(?:return|follow[- ]?up|f/?u|rtc|re-?check|come back|back|see (?:me|us|her|him|them|you|the patient|patient|pt)(?: back| again)?) (?:(?:here|again|with me|with us|visit)\s+)*{_LIKE_BEFORE}"
                       r"|(?:come|see (?:her|him|them)) back the same|continue (?:with |on )?(?:tae|t ?& ?e)|(?:treat|inject)[- ]?(?:and|&|n)[- ]?extend|t ?(?:&|and) ?e(?= (?:protocol|regimen|schedule|plan)\b)|tae(?= (?:protocol|regimen)\b))\b", I)
_USUAL = re.compile(rf"(?:usual|regular|routine|normal|same|standard) {_WAIT}", I)
# "extend" as an order about the next visit; "the tear extends to", "extended wear" and "extend the taper" are none
_EXTEND = re.compile(r"(?:^|\b(?:will|we'll|i'll|we|i|can|to|and|plan|try to|then|ok(?:ay)? to|may|should|let'?s|today)\b[:,]?)\W*(?P<it>(?:extend|lengthen|stretch|push out|space out|increase|widen|shorten|reduce|decrease)(?: (?:out|her|him|them|it|again|further|this|that|the|his|their|next|treatment|injection|injections|eylea|avastin|lucentis|vabysmo|visits?|follow[- ]?up|dosing))*"
                     r"(?: (?:interval|follow[- ]?up|spacing|time between \w+)|\b(?=\W*$)|\b(?= (?:by|to|for|as|if|from|another)\b)))", I)
_NOT_EXTENDED = re.compile(r"\b(?:taper\w*|steroids?|antibiotics?|course|shield|patch\w*|work|leave|authori[sz]ation|sutures?|incision|drops?|dose|dosage|pressure|iop|redness|swelling|inflammation|risk|exposure|screen|sugar|salt|contacts?|lens(?:es)?)\b", I)
_BY = re.compile(r"\b(?:extend|lengthen|stretch|push|space|increase|widen|shorten|reduce|decrease)\w*\b[^.;,]{0,40}?\b(?:by|another|an additional|an extra)\b", I)

_CARE = r"(?:plan|mgmt|poc|routine|plans|management|treatment|treatments|therapy|regimen|care|course|approach|orders?|instructions|recommendations)"
_LAST = r"(?:last|the last|previous|the previous|prior|the prior|before|at last|her last|his last|their last) ?(?:time|visit|exam|appointment|note|plan|encounter|one)?"
_PLAN = re.compile(rf"\b(?:(?:the |all the )?same (?:\w+ )?(?:plan|plans|poc|mgmt|routine|management|treatment|therapy|regimen|care|orders|instructions|recommendations|everything|thing)\b(?: (?:as|like|from) {_LAST})?"
                   rf"|no (?:new )?changes? (?:to|in|of|with|for) {_OF}(?:plan|management|treatment|therapy|regimen|care|anything)\b"
                   rf"|(?:do|doing) (?:what|as) we(?:'re| are)? (?:did|doing|have been doing)(?: {_LAST})?|copy (?:forward |over )?(?:the )?plan|(?:cont|continue|follow|repeat|keep|maintain|resume|stick)(?: (?:with|to|on))? {_OF}(?:\w+ )?(?:plan|orders|poc)\b(?: (?:as|from|of) {_LAST})?"
                   rf"|(?:repeat|copy|carry over|bring over|reuse) (?:the |all )?(?:last|previous|prior) (?:\w+ )?(?:plan|orders|visit|note)\b|(?:plan|orders|management|treatment|everything|care) (?:is |are |stays? |remains? |otherwise )*(?:the same|unchanged|as before|same|as is|as last (?:time|visit))\b"
                   rf"|(?:as )?per (?:the )?(?:last|previous|prior) (?:plan|visit|note)|keep everything (?:the same|as is|going)|stay the course|status quo|ditto)", I)
_SOFT = re.compile(rf"\b(?:continue|keep|maintain|stay on|stick with)(?: (?:with|on|up))? {_OF}(?:\w+ )?(?:management|treatments?|therapy|regimen|care|course)\b(?: as (?:is|before))?", I)
# "same as last time" says it only of the plan: elsewhere it is an exam, a vision or a complaint
_VAGUE = re.compile(rf"(?:do |just |all |everything |exactly )*(?:the )?(?:same (?:as|like) {_LAST}|(?:as|like) (?:before|last time|last visit)|(?:continue|carry on|keep going|proceed)(?: (?:with|everything))? ?(?:as (?:is|before|planned)|the same|same)|(?:all |just )?the same|same|no changes?|nothing changes|nothing new|same again|same story|same deal|unchanged)", I)
# "No changes.", "Plan is unchanged.": also said of a patient who is just looked at. Asked about only when the last visit is known to have ordered something (judge)
_QUIET = re.compile(r"\b(?:no (?:new )?changes?|unchanged|nothing (?:changes|new))\b", I)
_HEAD = re.compile(r"\W*(?:(?:and|so|my|the|our)\s+)*(?:(?:assessment (?:and|&) )?plan|a/?p|recommendations?|next steps?)\b\s*(?:is(?: to)?\b|[:,.])?\s*", I)
_LEAD = re.compile(r"\W*(?:(?:and|so|then|also|now|today|okay|ok|please|we|i|will|we'll|i'll|let'?s|would|like|to|just|can|you|go ahead and|the patient|patient|for her|for him|for them|stable|doing well|otherwise|again)\b\W*)*", I)
# what may be about to happen, or did not come from this physician today
_MEASURED = re.compile(r"\b(?:iop|pressures?|vision|acuity|oct|fields?|hvf|exam|photos?|refraction|cup|cdr?)\b", I)
_NOT_AN_ORDER = re.compile(r"\?\s*$|\b(?:last (?:time|visit|month|week|year) (?:we|i|she|he|they|had|was|were)|we (?:had|did)|used to|(?:at|during|on) (?:the |her |his )?(?:last|previous|prior) (?:visit|exam|appointment)\b[^.]*\b(?:was|were|had)|years? ago|months? ago|weeks? ago)\b", I)

# what the patient did or says, and what is over: no order of today. Whole openings only, for they drop a question
_TOLD = re.compile(r"\W*(?:(?:(?:her|his|their|the|an?|outside|other|another)\s+)*(?:pcp|cardiologist|internist|doctor|physician|optometrist|pharmacist|va|other doctor)\s+(?:has |already |just )*(?:refills|renews|handles|manages|refilled|renewed|told|advised|said|wants|recommended)\b"
                   r"|(?:she|he|they|patient|pt|the patient) (?:has |just |already |recently )*(?:got|received|gotten|ran out of refills)\b[^.]*\b(?:from|by|pcp)\b|(?!.*\bplease\b).*\b(?:her|his|their|the) (?:pcp|cardiologist|internist|va|other doctor) (?:has |already |just )*(?:refills|renews|refilled|renewed)\b|(?:she|he|they|patient|pt|the patient|(?:her|his|their|the|an?) (?:\w+ )?(?:cardiologist|pcp|internist|doctor|pharmacist|pharmacy|optometrist|daughter|son|wife|husband))\s+(?:has |have |had |already |just |recently )*"
                   r"(?:re-?filled|renewed|picked up)\b(?!.*\b(?:please|need\w*|want\w*|again|today)\b)|(?:she|he|they|patient|pt|the patient) (?:says?|states?|reports?|feels?|thinks?|notes?|complains?|denies)\b(?!.*\b(?:refill|renew|need|out of|run|ran)\w*)|(?:complains?|complaints?) of\b)", I)
_WERE_DONE = re.compile(r"\b(?:was|were|been) (?:done|performed|obtained|repeated|taken) (?:today|already|this visit)\b", I)
_OTHERS = re.compile(r"\b(?:with|by|for|at) (?!(?:me|us|my|our|here|this|a|an|the clinic|iop|pressure|dilat\w*|dfe|exam|oct|hvf|vf|visual|field\w*|test\w*|both|each|right|left|od|os|ou|now|her|his|the (?:right|left|next|same))\b)\w+|\b(?:clinic with|surgery|cardiolog\w*|oncolog\w*|retina (?:clinic|specialist|service)|specialist|primary care|pcp)\b", I)

_CUT = re.compile(r"[,;]\s*(?:and\s+|then\s+|but\s+|plus\s+)*|(?<!treat)(?<!inject)\s+(?:and|then|plus|&)\s+(?:then\s+|also\s+)?(?=(?:we|will|we'll|i|i'll|please|also|return\w*|see|follow|rtc|come|re-?check|repeat|same|order|get|schedule|start|stop|continue|refer|call|send|extend|check|add|no|have|keep|do|obtain|re-?fill|renew)\b)|\s+(?:-|--|–|—)\s+", I)


@dataclass(frozen=True)
class Claim:
    kind: str                        # refill | named | tests | interval | plan | soft
    quote: str
    at: int                          # the sentence it stands in
    names: tuple = ()                # named: the drugs; plan: "vague" when only "same as last time" was said, "quiet" for "no changes"


def _norm(text: str) -> str:
    return (text or "").replace("’", "'").replace("‘", "'")


def _sents(text: str) -> list[str]:
    text = re.sub(r"\b(Dr|Mr|Mrs|Ms)\.", r"\1", _norm(text))
    return [" ".join(text[a:b].split()) for a, b in sr.sentences(text)]


def _drugs(part: str) -> list[tuple[int, int, str]]:
    from . import own_words
    return list(own_words.drugs_said(part))


def _claim(part: str, planned: bool) -> tuple[str, tuple] | None:
    """What this part of a sentence orders again, if anything."""
    head = _HEAD.match(part)
    bare = part[head.end():] if head else part
    if _TOLD.match(bare) or _WERE_DONE.search(bare):
        return None
    again = re.search(r"\bre-?(?:new|order)\w*", bare, I)
    if again and not _EYE_DROPS.search(bare) and re.search(rf"\b(?:orders?|labs?|{_TEST})\b", bare, I) and not any(rx.search(bare) for _, rx in cov.ORDER_RX):
        return "tests", ()                       # "Reorder the same tests.": no refill
    if again and not _EYE_DROPS.search(bare) and any(rx.search(bare) for _, rx in cov.ORDER_RX):
        return None                              # "Reorder visual field.": an order like any other, asked about as one
    core = bare[_LEAD.match(bare).end():].strip(" .!")
    if (m := _REFILL.search(bare)) and not _NONE_NEEDED.fullmatch(bare) and (_EYE_DROPS.search(bare) or not _NOT_DROPS.search(bare)):
        named = tuple(n for *_, n in _drugs(bare))
        around = f"{bare[:m.start()]} {bare[m.end():]}" if not re.search(rf"{_DROPS}$", m[0], I) else bare
        everything = re.search(rf"\b(?:all|both|every|each|rest|others?|everything|them|these|those) {_OF}{_DROPS}|\b(?:everything|all|the rest|the others?|them all)\b(?! (?:eyes?|day))", around, I)
        if not named:
            return "refill", ()
        if everything and not re.search(r"\bboth eyes?\b", everything[0], I):
            return "refill", ()
        return "named", named
    if _SEND.search(bare) and not _NONE_NEEDED.fullmatch(bare) and not _NOT_DROPS.search(bare) and (named := tuple(n for *_, n in _drugs(bare))):
        return "named", named
    if _SAME_TESTS.search(bare) and (not any(rx.search(bare) for _, rx in cov.ORDER_RX) or re.search(r"\b(?:no|not|but|except|without|skip|minus)\b", bare, I)):
        return "tests", ()
    if (m := _INTERVAL.search(bare)) and not _OTHERS.search(bare[m.end():]) or _USUAL.fullmatch(core) or returns.relative(bare):
        return "interval", ()
    if (m := _EXTEND.search(bare)) and not _NOT_EXTENDED.search(bare) and (_BY.search(bare) or not re.match(r"incr|decr|red|short|wid", m["it"], I) or re.search(r"\binterval|follow[- ]?up|spacing", m["it"], I)):
        return "interval", ()
    if (m := _PLAN.search(bare)) and not re.search(r"\b(?:insurance|health|payment|meal|diet|surgical|care) plan", m[0], I):
        return "plan", ("quiet",) if _QUIET.search(m[0]) else ()
    if _SOFT.search(bare):
        return "soft", ()
    if (planned or head) and _VAGUE.fullmatch(core):
        return "plan", ("quiet" if _QUIET.search(core) else "vague",)
    return None


_PLAN_AT = re.compile(r"\W*(?:(?:and|so|my|the|our)\s+)*(?:(?:assessment (?:and|&) )?plan|a/?p|recommendations?|next steps?)\b\s*(?:is\b|[:,.])", I)
_SPOKEN_PLAN = re.compile(r"[,;.]\s+(?:the )?plan\b\s*(?:is\b|[:,.]|(?=same\b|no change|continue\b|re-?fill|repeat\b))", I)


@lru_cache(512)
def _parts(sentence: str) -> tuple[str, ...]:
    out, at = [], 0
    for m in _CUT.finditer(sentence):
        out.append(sentence[at:m.start()])
        at = m.end()
    out.append(sentence[at:])
    out, joined = [p.strip(" ,;") for p in out if p.strip(" ,;.")], []
    for p in out:                                # "Refill latanoprost, timolol, and brimonidine."
        if joined and (_REFILL.search(joined[-1]) or _SEND.search(joined[-1])) and (d := _drugs(joined[-1])) and _drugs(p) and not re.sub(r"\b(?:and|the|her|his)\b|[\W\d]", "", _without(p, _drugs(p)), flags=I):
            joined[-1] += ", " + p
        else:
            joined.append(p)
    return tuple(joined)


def _without(words: str, spans) -> str:
    for a, b, _ in sorted(spans, reverse=True):
        words = words[:a] + " " + words[b:]
    return words


@lru_cache(256)
def claims(text: str) -> tuple[Claim, ...]:
    """Every order of today's words that points at the last visit or at the medication list. text: the physician's words (coverage.physician_words)."""
    out, planned, assessed, spans = [], False, False, _sents(text)
    for n, s in enumerate(spans):
        planned = planned or bool(_PLAN_AT.match(s))
        assessed = assessed or bool(re.match(r"\W*(?:assessment|impression)\b", s, I))
        if cov.QUESTION.search(s) and s.endswith("?"):
            continue
        for p in _parts(s):
            planned = planned or bool(_PLAN_AT.match(p))
            if _NOT_AN_ORDER.search(p) and not re.search(r"\bsame\b", p, I) and not _PLAN.search(p):
                continue
            c = _claim(p, planned or assessed and bool(re.match(r"\W*(?:continue|carry on|keep going|proceed)\b", p, I)))
            if c and c[0] in ("plan", "soft") and not planned and any(_PLAN_AT.match(x) for x in spans[n + 1:]) and not re.search(rf"\b{_CARE}\b", p, I):
                continue                         # "Everything the same per patient. ... Plan: ...": the history
            if c and "quiet" in c[1] and _MEASURED.search(s):
                continue                         # "Pressure at goal, no change."
            if c and c[0] == "refill" and _NOT_DROPS.search(s) and re.search(r"\bnew (?:rx|prescriptions?|scripts?)\b", p, I) and not re.search(r"\b(?:refill|renew|drops?|meds?)", p, I):
                continue                         # "New Rx given, polycarbonate."
            if c:
                out.append(Claim(c[0], p.strip(" .,;:")[:300], n, c[1]))
    return tuple(out)


def _text(text: str, findings) -> str:
    """What is judged: the physician's words, and what stands in the plan that nobody dictated (typed by hand)."""
    said = _norm(text)
    flat = " ".join(said.split()).lower()
    typed = [s for s in _sents(findings.plan_text or "") if s.strip(" .").lower() not in flat]
    return said + ("\nPlan: " + " ".join(typed) if typed else "")


def _ask(quotes) -> sr.Item:
    return ("uncertain", FIELD, f'Same again: an instruction was dictated ("{'" and "'.join(dict.fromkeys(quotes))}") but is not in the draft')


# "Extend to 10 weeks.", "Same interval, 4 months.": the interval itself is named
_EVERY = re.compile(r"\b(?:extend|lengthen|stretch|shorten|push|space|increase|reduce|interval|schedule)\w*\b[^.;\d]{0,40}?(?:\b(?:to|every|at|of|is)|[,:]) (?:every |about )?" + r"(?:\d+|an?|one|two|three|four|five|six|eight|ten|twelve|sixteen)" + r"[ -]?(?:days?|weeks?|wks?|months?|mos?|years?)\b(?! (?:longer|more|sooner|earlier|less|shorter))", I)


def _booked(findings, follow_up) -> bool:
    """Does the note name a return VISIT? Not "refill for one year" or "shield for a week", which signing would take for one when it finds nothing better."""
    plan = findings.plan_text or ""
    return bool(returns.return_days(follow_up, plan)) and bool(returns.named_visits(follow_up, field=True) or returns.named_visits(plan) or returns.next_day_return(f"{follow_up or ''}\n{plan}", dt.date(2000, 1, 1)) or returns.next_unit(f"{follow_up or ''}\n{plan}")
                                                               or any(_EVERY.search(x or "") for x in (follow_up, plan)))


def _open(claim: Claim, findings, follow_up) -> bool:
    """Without the chart only this much can be known: a return visit that signing books answers "same interval"."""
    return claim.kind in ("refill", "tests", "plan") or claim.kind == "interval" and (not _booked(findings, follow_up) or bool(_BY.search(claim.quote) or returns.relative(claim.quote)) and not returns.named_visits(follow_up, field=True) or bool(sr.sides(claim.quote)) and len(sr.sides(claim.quote)) == 1)


def questions(text: str, findings, follow_up) -> list[sr.Item]:
    """The net: asked whenever the words were said and the note alone cannot show that they were carried out. judge() knows more."""
    found = [c.quote for c in claims(_text(text, findings)) if _open(c, findings, follow_up) and "quiet" not in c.names]
    return [_ask(found)] if found else []


# ---------- the last signed visit ----------
def on_file(conn, e, text: str, findings) -> dict | None:
    """What the words may stand for: {"last", "ordered", "mixed"}. Read only when they were said (every look at a chart is logged)."""
    from . import audit, join_charts
    said = {c.kind for c in claims(_text(cov.physician_words(text), findings))}
    if not e or not said:
        return None
    if join_charts.mixed_up(conn, e["patient_id"], "provider"):
        return {"mixed": True, "last": None, "ordered": {}}
    with audit.again(conn):                      # every save of the draft asks again
        return {"mixed": False, "last": last_visit(conn, e, audit) if said - {"refill", "named"} else None, "ordered": ordered(conn, e["patient_id"]) if said & {"refill", "named", "plan"} else {}}


def ordered(conn, pid) -> dict:
    """Refills that are ordered and not called in yet: {med_id, and the words of the line: the day}. Joined charts may list one line twice."""
    return by_line(conn.execute("SELECT refill_of, title, to_char(created_at, 'FMMon FMDD') AS day FROM tasks WHERE patient_id = %s AND kind = 'rx' AND status = 'open' AND refill_of IS NOT NULL "
                                                              "AND refill_off IS NULL AND starts_with(title, 'Refill') ORDER BY created_at", (pid,)).fetchall())


def by_line(tasks) -> dict:
    return {k: t["day"] for t in tasks for k in (str(t["refill_of"]), med_list.refilled(t).lower())}


def last_visit(conn, e, audit) -> dict | None:
    """The newest signed visit before this one: what its signed note ordered, and the corrections written since."""
    v = conn.execute("SELECT e.encounter_id, e.date_of_service, e.provider_id, u.full_name AS provider FROM encounters e JOIN users u ON u.user_id = e.provider_id WHERE e.patient_id = %s AND e.encounter_id <> %s AND e.status IN ('signed', 'billed') "
                     "AND (e.date_of_service < %s OR (e.date_of_service = %s AND e.signed_at < coalesce(%s, now()))) ORDER BY e.date_of_service DESC, e.signed_at DESC NULLS LAST LIMIT 1",
                     (e["patient_id"], e["encounter_id"], e["date_of_service"], e["date_of_service"], e["signed_at"])).fetchone()
    if not v:
        return None
    audit.read(conn, "encounters", [v], "encounter_id")
    notes = audit.read(conn, "notes", conn.execute("SELECT note_id, kind, content FROM notes WHERE encounter_id = %s AND kind IN ('signed', 'amendment') ORDER BY version", (v["encounter_id"],)).fetchall(), "note_id")
    signed = next((n["content"] for n in notes if n["kind"] == "signed"), None) or {}
    return visit(v["date_of_service"], v["provider"], v["provider_id"] == e["provider_id"], signed,
                 [n["content"].get("text") or "" for n in notes if n["kind"] == "amendment" and not {"glasses", "billing_codes"} & n["content"].keys()])


def visit(on, provider, own: bool, signed: dict, amended: list[str]) -> dict:
    bill = signed.get("billing") or {}
    return {"on": on, "provider": provider, "own": own, "plan": ((signed.get("findings") or {}).get("plan_text") or "").strip(), "follow_up": (signed.get("follow_up") or "").strip(), "orders": signed.get("orders") or [],
            "medications": signed.get("medications") or [], "procedures": bill.get("procedures") or [], "tests": bill.get("diagnostics") or [], "amended": amended}


# ---------- what stands beside the rows ----------
# A row is TICKED only when the words that ask for it are plain: every word of that part of the sentence is one of _SMALL, once the order itself and the whole phrases of _FREE are taken out.
# "Refill timolol, now once a day.", "Refill as needed.", "Refill the bedtime drop.": rows to choose from, none ticked. To allow a wording add a whole phrase, never a word that can change a refill
# (a number, an eye, a time, "if").
_SMALL = frozenset("""a an the and then also plus please kindly we we'll i i'll will to of for with on in at her his their our my patient pt she he they need needs needing needed-today want wants requests requesting requested today now is are be get gets give given go
 ahead okay ok thanks thank you send sent sending out over write written print prescribe e-prescribe continue cont keep same all prescription prescriptions script scripts rx refill refills just-in-case new it's that's everything's
 plan assessment impression stable poag primary open angle glaucoma moderate mild suspect authorize authorized authorizes him rpt dispense escribe e-scribe regimen above each of w do-today again too as-is right-away order orders repeat obtain schedule do""".split())
_N = r"(?:\d+(?: ?(?:-|to|or) ?\d+)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirty|sixty|ninety|a few|another|the next)"
_PLACE = r"(?:pharmacy|cvs|walgreens?|walmart|costco|kroger|rite ?aid|publix|target|heb|h-e-b|safeway|optum(?:rx)?|express scripts|caremark|sam'?s(?: club)?|mail order|va)"
_WORSE = (r"(?:(?:any|new|there|is|are|she|he|they|has|have|her|his|their|the|or|and|in|of|with|gets?|it|to|vision|visual|symptoms?|eye|eyes|light|sensitivity|decreased|increased|sudden|severe)[\s,]+)*"
          r"(?:needed|necessary|worse|worsens?|worsening|problems?|concerns?|questions?|changes?|symptoms?|pain|redness|flashes|floaters|curtain|loss|vision|sensitivity)")
_AMOUNT = re.compile(
    rf"(?<!\bin )\b(?:for |x ?|times |with |up to )?(?:the |an? )?{_N}[ -]?(?:more |additional )?(?:refills?|bottles?|months?|years?|day supply|days? supply|yrs?|mos?|weeks? supply|month supply|year supply)(?: (?:supply|worth|each))?\b(?! (?:from|later|ago))", I)      # how much of it: beside "same plan", "six months" is another time
_FREE = [re.compile(x, I) for x in (
    r"\b(?:call|called|phone|phoned)(?: (?:it|them|her|his|the|all|both|drops|meds|refills?|prescriptions?))* (?:in|out)\b", r"\bmake sure (?:that )?(?:she|he|they|the patient|patient) (?:has|have)\b", r"\b(?:let's|(?:i'm|we're|we are|i am) going to)\b", r"\bsame pharmacy\b", r"\bprn refills\b",
    rf"\b(?:to|at|with|through|via) (?:(?:the|her|his|their|new|local|usual|same|preferred|a|different|other|mail[- ]order)\s+)*{_PLACE}\b(?: (?:pharmacy|on \w+(?: (?:street|st|avenue|ave|road|rd))?))?",
    r"\b(?:as is|right away|at this time|at this visit|this visit|no changes?|(?:at |with )?(?:the |his |her )?same (?:dose|doses|dosage|sig|directions|frequency))\b",
    r"\b(?:continue|continues|continuing|cont)\.? (?:(?:on|with|using|taking|all|both|her|his|their|the|current|same|present|usual|eye|glaucoma|of|topical)\s+)*(?:drops|gtts|meds|medications|regimen)\b(?: as (?:is|directed|before|prescribed|usual))?",
    r"\b(?:she|he|they|patient|pt|the patient)(?:'s| is| are|'re)? (?:almost |nearly |running |about |completely |now )*(?:out of|low on|ran out of)\b", r"\bpressures?(?: (?:is|are|at|on|goal|target|good|stable|both|eyes|well|controlled))+\b", r"\bplan of care\b|\bcopy forward\b",
    # the next visit
    rf"\b(?:return|follow[- ]?up|f/?u|rtc|re-?check|come back|see (?:me|us|her|him|them|you|the patient|patient|pt)(?: back)?|see back|back|next (?:visit|appointment)|appointment)(?: (?:visit|here|again|back|with (?:me|us)|to (?:the )?(?:clinic|office)|to clinic|appointment|is|be|for))* ?:? ?(?:in |every |about |at |q ?)*{_N}[ -]?(?:days?|weeks?|wks?|months?|mos?|years?|yrs?)\b"
    r"(?: for (?:an? |the )?(?:\w+ )?(?:pressure|iop|dilated|dfe|exam|eye|visual|field|check|visit|oct|and| )+(?:check|exam|visit|test)?)?",
    rf"\b(?:or |and |to )*(?:call(?: us| the office| the clinic)?|return|come (?:back|in)|sooner|earlier|return sooner|call sooner)(?: (?:sooner|earlier|immediately|right away|asap|or return|or come in))*(?: (?:if|for|with) {_WORSE}(?:[\s,]+(?:or|and) {_WORSE})*)", r"\bor (?:sooner|earlier)(?: (?:as|if) needed)?\b",
)]
# the drops of one patient, without a word that chooses some of them
_SET = re.compile(rf"\b(?:(?:all|every|each|any|of|the|her|his|their|these|those|this|patient'?s|current|usual|regular|existing|present|same|active|home|topical|eye|ocular|ophthalmic|prescription)\s+)*(?:(?:eye ?)?drops?|gtts?|meds?|medications?|medicines?|prescriptions?|scripts?|rx(?:'?s)?|bottles?|everything|(?:all|each) of (?:them|these|those|it)|it all|all)\b", I)
_BOTH = re.compile(r"\bboth(?! eyes?\b)(?: (?:of )?(?:her |his |the |these |those |eye )*(?:drops?|gtts?|meds?|medications?|prescriptions?|scripts?|bottles?|them|these|those))?\b", I)
_THAT = re.compile(r"\b(?:it|them|that|this|these|those|one|ones|the (?:rest|others?|same))\b", I)
_LOWERS = re.compile(r"\b(?:glaucoma|(?:eye )?pressure|iop)(?:[- ]lowering)?(?= (?:eye ?)?(?:drops?|gtts?|meds?|medications?|medicines?)\b)", I)

# Words that change nothing about the rows when another sentence says them. A sentence made only of these (and the drugs' own names and directions) is not repeated beside them.
_SAFE = _SMALL | frozenset("""or this it its you your been as from by was were day days week weeks month months year years visit visits next return returns follow followup up back rtc see come check recheck appointment worse worsening worsens any
 symptoms vision pain flashes floaters curtain redness problems questions concerns us me anytime immediately dilated dilation dfe exam full complete annual yearly comprehensive pressure iop oct
 visual field fields hvf nerve macula macular disc optic fundus photo photos photography rnfl gcc pachymetry gonioscopy topography refraction eye eyes ou stable controlled well doing good very mild moderate severe
 stage stages primary open angle glaucoma suspect ocular hypertension dry cataract cataracts nuclear sclerosis blepharitis macular degeneration nonexudative age-related diabetes diabetic retinopathy without type early late intermediate
 current drop drops eyedrop eyedrops medication medications meds use uses using take takes taking tolerating tolerates compliant adherent adherence compliance refilled renew
 supply bottle bottles pharmacy usual one two three four five six seven eight nine ten eleven twelve cvs walgreens walmart clinic office here scan scans imaging studies clinic's mmhg target goal at-goal
 discussed explained counseled understands agrees happy great letter primary care doctor test tests testing interval reviewed importance instructions""".split())
_CORRECTS = re.compile(r"\b(?:sorry|actually|scratch|never ?mind|correction|wait|instead|rather|except|besides|excluding|minus|apart|other than|but|not|don'?t|doesn'?t|isn'?t|won'?t|no|without|only|just|skip\w*|omit\w*|cancel\w*|hold\w*|stop\w*|discontinu\w*|d/?c'?d?|off|drop(?:ped|ping)|swap\w*|switch\w*|replac\w*|chang(?:e|ed|ing) (?:her|his|the|to|from)|declin\w*|refus\w*|allerg\w*|intoleran\w*|reaction|sting\w*|burn\w*|ran out|unless|until|wrong|mistake|forget|undo|disregard|ignore|strike)\b", I)
# ... and what else can speak about a refill without naming a drug: "She has plenty.", "Her PCP takes care of that.", "Let's see how the pressure is first."
_SPEAKS = re.compile(r"\b(?:it|that|that's|them|those|these|one|ones|if|when|once|after|before|first|until|already|plenty|enough|left|low|done|finish\w*|complet\w*|taper\w*|online|make|mean|meant|say|let's|husband|wife|brother|sister|mother|father|son|daughter|mr|mrs|ms|half|double|sooner|later|holiday)\b|\d\s*%", I)
_WHEN = re.compile(rf"\b{_N}[ -]?(?:more )?(?:days?|weeks?|wks?|months?|mos?|years?|yrs?)\b|\b(?:prn|needed|discharge\w*|sooner|earlier|longer|shorter|later|extend\w*|stretch\w*|short\w*|length\w*|interval|return|visit|follow\w*|come|see|back|moving|transfer\w*|elsewhere|refer\w*|dr)\b", I)
_DISEASE = re.compile(rf"\bglaucoma\b(?! {_DROPS}\b)", I)      # the disease in the assessment, not "the glaucoma drops"
# "No, just the latanoprost.", "I meant timolol": what is named stays, and the others go
_ONLY = re.compile(r"\b(?:just(?! (?:refilled|renewed|got|filled|picked))|only|sorry|actually|scratch|never ?mind|correction|wait|instead|rather|mean|meant|oops)\b|(?:^|[,;.]\s*)no\b(?!\s+(?:more|longer)\b)", I)
_GENERIC = re.compile(rf"\b(?:{_DROPS}|bottles?|allerg\w*|pharmac\w*|one|ones|caps?|tops?)\b|{med_list._CLASS.pattern}", I)
_COURSE = re.compile(r"\b(?:then|taper\w*|until|till|stop|(?:for|x) (?:\d+|an?|one|two|three|four|five|six|seven|eight|ten|fourteen) (?:more )?(?:days?|weeks?|months?))\b", I)


_TIMES = re.compile(r"(?<!\w)(?:x ?\d+|#\d+|times \d+)\b", I)


def _hits(words: str, active) -> list[dict]:
    """The lines of the list that these words name."""
    return [r for r in active if med_list._spoken(r["name"])[0].search(words)]


def _without_own(part: str, active) -> tuple[str, bool]:
    """(the words without the listed drugs, their own eye, strength and directions; did they say another eye, strength or frequency than the list?)"""
    spots = sorted({(m.start(), m.end()) for r in active for m in med_list._spoken(r["name"])[0].finditer(part)})
    spots = [x for n, x in enumerate(spots) if not n or x[0] >= spots[n - 1][1]]
    if not spots:
        return part, False
    out, other = [], False
    for n, (a, b) in enumerate(spots):
        words = (part[:a] if not n else "") + " " + part[b:spots[n + 1][0] if n + 1 < len(spots) else len(part)]
        lines = _hits(part[a:b], active)
        eyes = sr.sides(words)
        if eyes:
            other = other or not any(eyes == ({"OD", "OS"} if r["eye"] == "OU" else {r["eye"]}) for r in lines)
            words = _EYEWORDS.sub(" ", words)
        own = {t for r in lines for t in med_list._directions(r["sig"], r["eye"])}
        for m in list(sr.FREQ.finditer(words))[::-1]:
            other = other or not set(sr.sig_tokens(m.group())) <= own
            words = words[:m.start()] + " " + words[m.end():]
        strengths = {x.strip("%") for r in lines for x in re.findall(r"\d*\.?\d+(?=\s?%)", r["name"])}
        for m in list(re.finditer(r"(\d*\.\d+|\d+(?=\s?(?:%|percent)))\s?(?:%|percent)?", words))[::-1]:
            other = other or float(m[1]) not in {float(x) for x in strengths}
            words = words[:m.start()] + " " + words[m.end():]
        out.append(re.sub(r"\b(?:(?:one|1) drops?|instill|ophthalmic|solution|suspension|generic|drops?|ointment|gel)\b", " ", words, flags=I))
    return " ".join(out), other


_EYEWORDS = re.compile(r"\b(?:(?:in|to|for) )?(?:the |her |his |each |both |right |left )+eyes?\b|\bo[dsu]\b|\bbilateral\w*\b", I)


def _odd(words: str, known=_SAFE, own: bool = False) -> bool:
    """Is there a word here that nobody has said is harmless?"""
    if not own:
        words = re.sub(r"\d+(?:\.\d+)?|\.\d+|[%/+]", " ", words)
    return bool(_CORRECTS.search(words)) or any(w not in known for w in re.findall(r"[a-z0-9.%][a-z0-9.%'-]*", words.lower().replace(". ", " ").strip(" .")) if w.strip(".-'"))


def _tests_in(words: str) -> set:
    return {n for n, rx in cov.ORDER_RX if rx.search(words)}


_TITLE = re.compile(r"\b(?:please|order|repeat|get|obtain|schedule|plan|at|the|next|visit|return|same|day|both|right|left|eyes?|o[dsu]|of|in|for)\b", I)


def _test_key(title: str):
    """Which test a title asks for: "OCT of the optic nerve at the next visit" and "OCT nerve" are one, "OCT macula" is another."""
    n = _tests_in(title)
    part = {w for w, rx in (("nerve", r"nerve|disc|rnfl"), ("macula", r"macula\w*|gcc"), ("anterior", r"anterior|cornea\w*|angle")) if re.search(rx, title, I)}
    return (frozenset(n), frozenset(part)) if n else (frozenset({" ".join(sr.words(_TITLE.sub(" ", title)))}), frozenset(part))


def _covers(o, row) -> bool:
    """Does an order of today's note ask for this row already?"""
    a, b = _test_key(o.title), _test_key(row["title"])
    return a[0] == b[0] and (a[1] == b[1] or not b[1]) and (o.eye == row["eye"] or o.eye == "OU" or row["eye"] == "NA")


def tests_of(last: dict, text: str) -> list[dict]:
    """What the last visit ordered; with "the same tests" also what was done there and is not among its orders."""
    found = [{"kind": o["kind"], "title": o["title"], "eye": o["eye"]} for o in last["orders"]]
    words = " ".join(c.quote for c in claims(text) if c.kind == "tests")
    for t in last["tests"] if words else []:
        eye = {"RT": "OD", "LT": "OS", "50": "OU"}.get(next((m for m in t.get("modifiers") or [] if m in ("RT", "LT", "50")), ""), "OU")
        title = (t.get("description") or t["code"]) + (" at the next visit" if re.search(r"\bnext (?:visit|time|appointment)|\bwhen (?:she|he|they) (?:returns?|comes? back)", words, I) else "")
        if not any(_test_key(o["title"])[0] == _test_key(title)[0] for o in found):
            found.append({"kind": "imaging", "title": title, "eye": eye})
    return found


# ---------- the rows ----------
def _named_lines(claim: Claim, active: list[dict]) -> tuple[list[dict], bool, list[str]]:
    """"Refill latanoprost and timolol.": (the lines of the list these words name, is every drug surely one line and nothing else said about it?, drugs that are not on the list)."""
    rows, sure, gone = [], True, []
    for a, b, n in _drugs(claim.quote):
        hits = _hits(claim.quote[a:b], active) or _hits(n, active)
        if not hits:
            gone.append(claim.quote[a:b].strip())
        sure = sure and len(hits) == 1
        rows += [r for r in hits if r not in rows]
    return rows, sure and bool(rows) and not _left(claim.quote, active, own=True)[1], gone


_BACK = frozenset("see come back return rtc recheck clinic visit follow up followup follow-up usual regular routine normal interval appointment as us me you".split())


def _left(part: str, active, own: bool) -> tuple[str, bool]:
    """(what is left of a part of a sentence once the order itself, the listed drugs with their own directions and the harmless phrases are taken out; may that change the rows?)
    own: the part that holds the order, where every word must be known to be harmless."""
    head = _HEAD.match(part)
    words = part[head.end():] if head else part
    tests = _tests_in(words) or _SAME_TESTS.search(words) or _INTERVAL.search(words) or _PLAN.search(words)
    for rx in (*_FREE, _AMOUNT, _TIMES) if _REFILL.search(words) or _SEND.search(words) else _FREE:
        words = rx.sub(" ", words)
    words, other = _without_own(words, active)
    for rx in (_SAME_TESTS, _INTERVAL, _PLAN, _SOFT):
        words = rx.sub(" ", words, count=2)
    if tests:
        for _, rx in cov.ORDER_RX:
            words = rx.sub(" ", words)
        words = re.sub(r"\b(?:at |on |for )?(?:the |her |his )?(?:next|return) (?:visit|time|appointment)\b|\b(?:optic nerve|nerve|macula|disc|both eyes|ou)\b", " ", words, flags=I)
        words = re.sub(rf"\b(?:when (?:she|he|they) (?:returns?|comes? back)|(?:at|from|on|for)? ?(?:the |her |his )?follow[- ]?up(?: visit)?|(?:as|from|like|to)? ?{_LAST})\b", " ", words, flags=I)
        words = re.sub(r"\bno changes?\b|\btime ?frame\b|\bwork-?up\b", " ", words, flags=I)
    if own:
        if re.search(r"\b(?:refill|renew|send)", part, I) and _drugs(part):
            words = re.sub(r"\b(?:just|only)\b", " ", words, flags=I)          # "Just refill latanoprost."
        words = _count(words, active)
        words = _LOWERS.sub(" ", words)
        words = _SET.sub(" ", _BOTH.sub(" ", words))
        words = re.sub(r"\b(?:re[- ]?fill?(?:s|ed|ing|able)?|rfs?|re-?new(?:s|al|als|ed|ing)?|re-?order(?:s|ed|ing)?|re-?up|re-?prescrib\w*|re-?issue|re-?suppl(?:y|ies)|top up|resend|extend|another|more|fresh|additional|it|them|these|those|that|this)\b", " ", words, flags=I)
        if (core := words.strip(" .,;:")) and _VAGUE.fullmatch(core):
            words = " "
        both = re.sub(r"\bboth eyes\b|\bou\b", " ", words, flags=I) if all(r["eye"] in ("OU", "NA") for r in active) else words
        return both, other or _odd(both, _SMALL | _BACK if _INTERVAL.search(part) or _USUAL.search(part) else _SMALL, own=True)
    return words, other or _odd(words)


def _count(words: str, active) -> str:
    """"all three drops", when there are three."""
    n = len({(r["name"].lower(), r["eye"], r["sig"]) for r in active})
    word = {2: "two", 3: "three", 4: "four", 5: "five"}.get(n, "x")
    return re.sub(rf"\b(all|her|his|the) (?:{n}|{word})\b", r"\1", words, flags=I)


def _target(claim: Claim, part_of: tuple[str, ...], before: str, active) -> set | None:
    """Which lines "refill ..." means: their ids, or None when only the physician can say."""
    q, ids = claim.quote, lambda rows: {str(r["med_id"]) for r in rows}
    if _LOWERS.search(q):
        from . import pressure_change
        return ids(r for r in active if pressure_change.lowers(r["name"])) or None
    drops = {(r["name"].lower(), r["eye"]) for r in active if med_list._kind(r) != "body"}
    around = " ".join(p for p in part_of if p.strip(" .,;:") != q)
    names = _hits(around, active) or not _drugs(around) and _hits(before, active)      # "She is out of timolol. Refill it."
    both = _BOTH.search(q) and not re.search(r"\bboth eyes?\b", q, I)
    whole = (m := _SET.search(_REFILL.sub(lambda x: re.sub(r"^\S+", " ", x[0]), q))) and re.search(r"\b(?:drops?|gtts?|meds?|medications?|medicines?|everything|all)\b", m[0], I)
    if whole and not both:
        return ids(active)
    if names or _drugs(around):
        beside = around if _hits(around, active) else before
        plain = names and not _left(beside, active, own=True)[1] and len(names) == len(_drugs(beside)) and not (both and len(names) != 2)
        return ids(names) if plain else None
    if both or _THAT.search(q):
        return ids(active) if len(drops) == 2 or not both and len(drops) == 1 else None
    return ids(active)


def _moved(words: str) -> bool:
    """"Extend", "treat and extend protocol": another interval than last time, whose number nobody said."""
    return bool(_EXTEND.search(_HEAD.sub("", words, count=1)) or re.search(r"\bextend|\btae\b|\bt ?(?:&|and) ?e\b", words, I))


def _interval_row(last: dict | None) -> str | None:
    """The return visit of the last visit, in words that book the same one."""
    if not last or not (days := returns.return_days(last["follow_up"], last["plan"])):
        return None
    if returns.return_days(last["follow_up"], None) == days:
        return last["follow_up"].rstrip(" .")[:1].upper() + last["follow_up"].rstrip(" .")[1:]
    n = days[0]
    if n % 365 == 0:
        words = f"{n // 365} year{'s' * (n > 365)}"
    elif n % 30 == 0:
        words = f"{n // 30} month{'s' * (n > 30)}"
    elif n % 7 == 0:
        words = f"{n // 7} week{'s' * (n > 7)}"
    else:
        words = f"{n} day{'s' * (n > 1)}"
    return f"Return in {words}" if len(days) == 1 else None


def judge(text: str, findings, orders, medications, follow_up, active, file: dict | None, asked=()) -> dict | None:
    """The question with what the chart knows: {"message", "rows", "out", "also", "plan", "doubt"}, or None when nothing is left to ask. text: the physician's words. asked: the sentences that a question about a drug quotes already."""
    text = _text(text, findings)
    said = claims(text)
    if not said:
        return None
    file = file or {"mixed": False, "last": None, "ordered": {}}
    active, last, mixed = list(active), file["last"], file["mixed"]
    kinds = {c.kind for c in said}
    heard = [" ".join(_norm(q).split()) for q in asked]
    named, sure, unknown = {}, set(), []                 # what was asked for by name; surely one line each; not on the list
    for c in said if not mixed else ():
        if c.kind == "named":
            lines, plain, gone = _named_lines(c, active)
            if not plain and any(c.quote in q for q in heard):
                continue                                 # "Refill timolol, now once a day.": the question about timolol has the form for it
            named[c], unknown = lines, unknown + gone
            sure |= {str(r["med_id"]) for r in lines} if plain else set()
    taken = {str(r["med_id"]) for m in medications for r in [line_of(m, active)] if r and m.refill}
    rows, out = [], []

    # --- refills
    wanted: list[dict] = []
    everything = "refill" in kinds
    again = [m for m in (last or {}).get("medications", []) if m.get("refill")] if "plan" in kinds else []
    if everything:
        wanted = active
    else:
        wanted = [r for c in named.values() for r in c]
        wanted += [r for m in again for r in active if r not in wanted and (r["name"], r["eye"], r["sig"]) == (m["name"], m["eye"], m["sig"])]
    wanted = list({str(r["med_id"]): r for r in wanted}.values())
    stopped = {str(q["row"]["med_id"]): q["quote"] for q in med_list.stops(active, " ".join(s for s in _sents(text)))} if wanted else {}
    changed = [c for c in med_list.changes(active, [m for m in medications if not m.refill]) if c["old"]] if wanted else []
    new = {str(c["old"]["med_id"]): c["line"] for c in changed}
    seen = []
    for r in wanted if not mixed else []:
        k, label = str(r["med_id"]), med_list.label(r)
        same = (r["name"].lower(), r["eye"], (r["sig"] or "").lower())
        if same in seen:                                # listed twice: one bottle
            continue
        seen.append(same)
        if k in taken:
            continue
        if k in new:                                    # a changed prescription goes to the pharmacy anyway
            continue
        why = (f"the plan may stop it: “{stopped[k]}”" if k in stopped else "no directions on file" if not [t for t in med_list._directions(r["sig"], r["eye"]) if re.search(r"\w", t)]
               else "no eye on file" if r["eye"] == "NA" and med_list._kind(r) == "eye" else None)
        if why:
            out.append({"label": label, "why": why})
            continue
        body, day = r["eye"] == "NA", file["ordered"].get(k) or file["ordered"].get(label.lower())
        off = (f"already ordered on {day}, not called in yet" if day else "not an eye drop" if body else "a course with an end" if _COURSE.search(r["sig"] or "") else "refilled last time" if not everything and r not in [x for c in named.values() for x in c] else None)
        rows.append({"kind": "refill", "label": f"Refill {label}", "on": off is None, "why": off, "med": {"name": r["name"], "eye": r["eye"], "sig": r["sig"] or "", "refill": True}, "_r": r})
    out += [{"label": x[:1].upper() + x[1:], "why": "not on the medication list"} for x in dict.fromkeys(unknown)]
    rows.sort(key=lambda x: bool(x["why"]))              # what the press files stands first
    if mixed and kinds & {"refill", "named", "tests", "interval", "plan"}:
        out.append({"label": "The rows of this chart", "why": "two people shared this chart and nobody has gone through it since"})

    # --- tests, and what no press repeats
    if last and kinds & {"tests", "plan"}:
        for o in tests_of(last, text):
            if o["kind"] not in ("imaging", "test"):
                if "plan" in kinds:
                    out.append({"label": o["title"] + ("" if o["eye"] == "NA" else f" {o['eye']}"), "why": "a referral of last time" if o["kind"] == "referral" else "not repeated by a press: order it if it is wanted again"})
                continue
            if any(_covers(x, o) for x in orders):
                continue
            urgent = re.search(r"\b(?:today|now|urgent\w*|stat|asap|tomorrow)\b", o["title"], I)
            rows.append({"kind": "test", "label": ("" if re.match(r"order\b", o["title"], I) else "Order ") + o["title"] + ("" if o["eye"] == "NA" or sr.sides(o["title"]) else f", {_EYE[o['eye']]}"), "on": not urgent, "why": f"last time it was for {urgent[0].lower()}" if urgent else None, "order": o})
    if last and kinds & {"plan", "soft"}:
        for p in last["procedures"]:
            out.append({"label": p.get("description") or p["code"], "why": "done at the last visit: a treatment is never repeated by a press"})

    # --- the return visit
    due = [c for c in said if c.kind == "interval" and _open(c, findings, follow_up)]
    unbooked = not _booked(findings, follow_up)
    if unbooked and not returns.named_visits(text) and kinds & {"interval", "plan", "soft"} and not any(_moved(c.quote) for c in said) and not any(returns.relative(p) or _EXTEND.search(p) and not _NOT_EXTENDED.search(p) for s in _sents(text)[min(c.at for c in said):] for p in _parts(s)):
        if last and (r := _interval_row(last)):
            days = returns.return_days(r, None)
            soon = bool(days) and days[0] < 7        # "Return tomorrow" belonged to that visit
            rows.append({"kind": "return", "label": r, "on": not soon, "why": "last time it was that soon" if soon else None, "follow_up": r})

    # --- is anything left to ask?
    refills, tests = [x["_r"] for x in rows if x["kind"] == "refill"], [x for x in rows if x["kind"] == "test"]
    left_out = {o["label"] for o in out}

    def open_(c: Claim) -> bool:
        if c.kind in ("refill", "named"):
            mine = wanted if c.kind == "refill" else named.get(c, [])
            return any(r in refills or med_list.label(r) in left_out for r in mine) or c.kind == "refill" and (mixed or not wanted) or c in named and bool(unknown)
        if c.kind == "tests":
            return bool(tests) or not last or not (last["orders"] or last["tests"])
        if c.kind == "interval":
            return c in due
        if mixed or rows or out:
            return True
        return c.kind == "plan" and "quiet" not in c.names and not (last and _idle(last, unbooked))      # "Same plan.", and last time it was "Observe. Return January 14.": no row, so the plan itself is shown

    if not any(open_(c) for c in said):
        return None
    # every such sentence, also one that is carried out by now: the question keeps its words while its rows are filed one after the other, and an answer keeps counting
    quotes = [c.quote for c in said if c.kind != "named" or c in named]
    also, doubt = _beside(text, said, rows, active, sure)
    if last and last["amended"] or last and not last["own"]:
        for x in rows:
            if x["kind"] != "refill" and x["on"]:
                x["on"], x["why"] = False, x["why"] or ("that note was corrected later" if last["amended"] else f"ordered by {last['provider']}")
        doubt = True
    for x in rows:
        x.pop("_r", None)
    past = {"on": str(last["on"]), "provider": last["provider"], "plan": last["plan"], "follow_up": last["follow_up"], "amended": last["amended"]} if last and kinds - {"refill", "named"} else None
    return {"message": _ask(quotes)[2], "rows": rows, "out": out, "also": also, "last": past, "doubt": doubt or bool(out) and not rows, "none": _nothing(kinds, rows, out, last, mixed)}


# A last plan that asked for nothing: every word of it is one of these, or it only goes on with something. Otherwise "same plan" is asked about, also when no row came of it.
_IDLE = frozenset("""plan assessment observe observation observing monitor monitoring watch follow followed no not none any new change changes treatment therapy intervention surgery indicated needed necessary required at this time today for now
 stable reassured reassurance patient the a an and or as in is with both eyes eye right left od os ou return prn if sooner follow-up routine careful clinically well doing continue same current drops""".split())
_GOES_ON = re.compile(r"\s*(?:plan:? )?(?:continue|continues|cont|stay on|keep on)\b(?! until)", I)


def _idle(last: dict, unbooked: bool) -> bool:
    """Asked only when no row is left, so every test of last time is ordered already."""
    if last["amended"]:
        return False
    for s in _sents(f"{last['plan']}\n{last['follow_up']}"):
        for p in _parts(s):
            if _GOES_ON.match(p) or _tests_in(p) or not unbooked and returns.return_days(p, None) or all(w in _IDLE for w in re.findall(r"[\w'-]+", p.lower())):
                continue
            return False
    return bool(last["plan"])


_EYE = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}


def _nothing(kinds, rows, out, last, mixed) -> str | None:
    """One line for a question without rows."""
    if rows or mixed:
        return None
    if kinds & {"tests", "interval", "plan", "soft"}:
        return "There is no earlier signed visit here to repeat." if not last else "Nothing here says a number or a test that one press could file."
    return None if out else "The medication list holds nothing that could be refilled."


def line_of(m, active) -> dict | None:
    """The line of the list that a refill of the note names: word for word, or none."""
    return next((r for r in active if (r["name"], r["eye"], r["sig"] or "") == (m.name, m.eye, m.sig)), None)


def _beside(text: str, said: tuple, rows: list[dict], active: list[dict], sure: set) -> tuple[list[str], bool]:
    """(the sentences that may speak about the rows, is the choice in doubt?). Unticks what the words do not plainly ask for."""
    spans, first = _sents(text), min(c.at for c in said)
    also, doubt = [], False

    def off(kinds, ids=None, why="see what else was said"):
        for x in rows:
            if x["on"] and x["kind"] in kinds and (ids is None or x["kind"] != "refill" or str(x["_r"]["med_id"]) in ids):
                x["on"], x["why"] = False, x["why"] or why

    drugs_in = lambda words: [str(r["med_id"]) for r in active if any(rx.search(words) for rx in med_list._spoken(r["name"]))]
    # --- which refills the orders mean
    meant = [c for c in said if c.kind == "refill"]
    if meant:
        want, clear = set(), True
        for c in meant:
            ids = _target(c, _parts(spans[c.at]), spans[c.at - 1] if c.at else "", active)
            clear, want = clear and ids is not None, want | (ids or set())
        for x in rows:
            if x["kind"] == "refill" and str(x["_r"]["med_id"]) not in (want | sure if clear else set()):
                off({"refill"}, {str(x["_r"]["med_id"])}, "not named" if clear else "which ones?")
        doubt = doubt or not clear
    elif any(c.kind == "named" for c in said):
        named = {i for c in said if c.kind == "named" for i in drugs_in(c.quote)}
        off({"refill"}, named - sure, "see what was said")

    # --- what else was said
    of = {"refill": {"refill"}, "named": {"refill"}, "tests": {"test"}, "interval": {"return"}, "plan": {"refill", "test", "return"}, "soft": {"test", "return"}}
    for n, s in enumerate(spans):
        mine = {c.quote: c for c in said if c.at == n}
        show = False
        for p in _parts(s):
            c = mine.get(p.strip(" .,;:")[:300])
            rest, odd = _left(p, active, own=bool(c))
            rest = re.sub(r"\bother than\b", "except", rest, flags=I)
            ids, tests = drugs_in(p), _tests_in(p)
            generic = bool(_GENERIC.search(_DISEASE.sub(" ", p)))
            # "Stop timolol." and "except timolol" speak of timolol alone; "not the others", "no, just timolol" and a drug that is not on the list beside it, of everything
            alone = bool(ids) and not _ONLY.search(rest) and not _GENERIC.search(_DISEASE.sub(" ", rest)) and all(_hits(p[a:b], active) for a, b, _ in _drugs(p))
            if c:
                if "vague" in c.names:                   # "Injection right eye today, same as last time.": it may be said of the injection alone
                    doubt = doubt or len(_parts(s)) > 1
                    if len(_parts(s)) > 1 or odd:
                        off({"refill", "test", "return"})
                        show = True
                if "quiet" in c.names and not re.search(rf"\b{_CARE}\b", p, I):                   # "No changes.": nobody asked for anything to be done again
                    off({"refill", "test", "return"} - {k for x in said if "quiet" not in x.names for k in of[x.kind]}, why="only “no change” was said")
                if odd:
                    show = True
                    off(of[c.kind] | ({"test"} if tests else set()), ids if alone and c.kind in ("refill", "named") else None)
                if len(sides := sr.sides(p)) == 1 and c.kind in ("refill", "tests", "plan", "interval", "soft"):
                    show = True
                    off({"test", "return"} & of[c.kind])
                    off({"refill"} & of[c.kind], {str(r["med_id"]) for r in active if {r["eye"]} != sides})
                continue
            ends = bool(re.search(r"\b(?:taper|finish)", p, I))
            about = bool(ids) or generic or ends or bool(tests) and n >= first
            if not (n >= first or about) or not odd:
                continue
            show = True
            speaks = bool(_CORRECTS.search(rest) or _SPEAKS.search(p)) or bool(sr.FREQ.search(p)) and not _drugs(p)
            off({"refill"}, set(ids))
            if not alone and (generic and (n >= first or not _drugs(p) or _CORRECTS.search(rest) or re.search(r"\ballerg", p, I)) or ends
                              or n >= first and (_CORRECTS.search(rest) or speaks and not (_drugs(p) and not ids) or len(sr.sides(rest)) == 1)):
                off({"refill"})
            if n >= first and speaks and not alone:
                off({"test", "return"})
            if n >= first and _WHEN.search(p):
                off({"return"})
            if n >= first and tests:
                for x in rows:
                    if x["on"] and x["kind"] == "test" and tests & _tests_in(x["order"]["title"]):
                        x["on"], x["why"] = False, "see what else was said"
        if show:
            also.append(s[:300])
    # a bare time beside "same plan": "Same plan. Three months."
    if any(_WHEN.search(p) and _UNITS.fullmatch(p.strip(" .")) for s in spans[first:] for p in _parts(s)):
        off({"return"}, why="another time was said")
    return also, doubt or bool(also)


_UNITS = re.compile(rf"(?:plan:? )?(?:in |about |every )*{_N}[ -]?(?:more )?(?:days?|weeks?|wks?|months?|mos?|years?|yrs?)(?: (?:this time|now))?", I)


def replaced(field: str, quote: str, text: str, findings, active, file) -> bool:
    """Is this question about a drug (medications[latanoprost]: "Refill latanoprost." which eye?) answered by a row of the one here? Only when every part of the sentence that names this drug asks for a plain refill of it."""
    if file and file["mixed"]:
        return False
    drug = re.sub(r"^\w+\[|\]$", "", field)
    q = " ".join(_norm(quote).split()).strip(" .,;:")
    plain = {c.quote: lines for c in claims(_text(text, findings)) if c.kind == "named" and c.quote in q for lines, sure, _ in [_named_lines(c, list(active))] if sure}
    lines = _hits(drug, list(active)) or [r for rows in plain.values() for r in rows if any(rx.search(drug) for rx in med_list._spoken(r["name"]))]
    if not plain or len(lines) != 1:
        return False
    parts = [p.strip(" .,;:") for s in _sents(quote) for p in _parts(s) if _hits(p, lines)]
    return bool(parts) and all(any(p == x or p in x for x in plain) for p in parts)


def words_for_refills(text: str, findings) -> list[str]:
    """The sentences that asked for refills, in full: "for a year", "90 day supply" and "to the new pharmacy" are said there. For the technician who calls them in."""
    whole = _text(cov.physician_words(text), findings)
    spans = _sents(whole)
    return list(dict.fromkeys(spans[c.at][:300] for c in claims(whole) if c.kind in ("refill", "named")))


def is_all(part: str) -> bool:
    """Is this part of the plan nothing but "refill all drops" or "same plan"? Then the question here speaks of it, and not the one about work that nobody is told of."""
    return any(c.kind in ("refill", "tests", "plan", "interval") and c.quote == part.strip(" .,;:") for c in claims(part))


def refills(message: str) -> bool:
    """Does this question quote words that ask for a refill? "Refill latanoprost at bedtime both eyes." is not done with a line that is on the list already."""
    from . import own_words
    return any(c.kind in ("refill", "named") for q in own_words.quoted(message) for c in claims(q))


def from_last(kind: str, content, text: str, findings, file) -> bool:
    """An order or a return visit that nobody dictated in these words today, but that stands so in the last plan, which today's words repeat. A contradiction with today's words stays."""
    last = (file or {}).get("last")
    if not last or not isinstance(content, dict) or kind == "contradiction":
        return False
    said = {c.kind for c in claims(_text(text, findings))}
    if "order" in content:
        return bool(said & {"tests", "plan"}) and any((o["title"], o["eye"]) == (content["order"], content.get("eye")) for o in tests_of(last, text))
    return "follow_up" in content and bool(said & {"interval", "plan", "soft"}) and not returns.named_visits(text) and content["follow_up"] in (_interval_row(last), last["follow_up"])
