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
_REFILL = re.compile(r"\b(?:re-?fill(?:s|ed|ing|able)?|renew(?:s|al|als|ed|ing)?|re-?new(?:s|al|als|ed|ing)?|re-?order(?:s|ed|ing)?|re-?up|re-?prescrib(?:e|es|ed|ing)|re-?issue|re-?suppl(?:y|ies)|top up|"
                     rf"(?:more|another|new|additional|extra|fresh) (?:bottles?|supply|suppl(?:y|ies)|prescriptions?|scripts?|rx)(?: (?:of|for) {_OF}{_DROPS})?|(?:90|ninety)[ -]day supply|"
                     rf"(?:send|sent|sending|call|phone|e-?prescribe|e-?scribe|prescribe|write)(?: (?:in|out|over|for|new|her|him|them))* {_OF}{_DROPS}\b(?!'))", I)
# "Send in latanoprost.", "call timolol in to the pharmacy": the drug itself is named
_SEND = re.compile(r"\b(?:send|sent|sending|call|phone)\b(?! (?:her|him|them|us|me|if|when|with)\b)", I)
# a word for "refill" beside these is another thing, and other checks ask about it (glasses.py, plan_lines.py)
_NOT_DROPS = re.compile(r"\b(?:glasses|spectacles?|contacts?|contact lens(?:es)?|lens(?:es)?|licen[cs]e|referral|authori[sz]ations?|insurance|subscription|passport|capillar\w*|gas|tamponade|bubble|oil|orders? (?:the )?(?:mri|ct|labs?|blood))\b", I)
_ALL = re.compile(rf"\b(?:(?:all|both|every|each|everything|them|these|those|rest|others?|same|her|his|their|the) {_OF}{_DROPS}|{_DROPS})\b", I)
_NONE_NEEDED = re.compile(r"\W*(?:(?:she|he|they|patient|pt|the patient|currently|today|there (?:are|is)|also|and|has|have|does|do)\W+)*(?:"
                          r"no (?:new |more |further |additional )?(?:refills?|renewals?|prescriptions?|scripts?|meds?|medications?)(?: (?:is|are|were|was))?(?: (?:needed|necessary|required|requested|wanted|due|today|at this time|at this visit|this visit|now))+"
                          r"|(?:not|n't) need (?:any |more )?(?:refills?|renewals?)|(?:refills?|renewals?) (?:is |are |was |were )?(?:not (?:needed|necessary|required|requested|wanted|due)|declined)|(?:declin(?:es|ed)|refus(?:es|ed)) (?:any )?(?:refills?|renewals?)"
                          r"|(?:has |have )?(?:plenty of|enough|sufficient|adequate) (?:refills?|drops|bottles|supply)(?: (?:left|remaining|on file|at (?:the pharmacy|home)))*)(?: (?:today|now|at this time|at this visit|this visit))*\W*", I)

_TEST = r"(?:tests?|testing|imaging|images?|scans?|scanning|studies|study|diagnostics?|photos?|photography|work-?ups?|measurements)"
_SAME_TESTS = re.compile(rf"\b(?:(?:the |all |all the |all of the )?same (?:\w+ ){{0,2}}?{_TEST}|(?:repeat|redo|reorder|re-order|order|get|obtain|do|schedule|again) (?:(?:all|of|the|her|his|same|usual|those|these|last|visit'?s|time'?s|previous|prior|today'?s|both|every|annual|yearly|routine|glaucoma|baseline)\s+)+{_TEST}"
                         rf"|repeat {_TEST}|{_TEST} (?:as (?:before|last (?:time|visit)|usual|previously)|the same|(?:is|are|stays?) the same)|(?:usual|regular|routine) {_TEST})\b", I)
_WAIT = r"(?:interval|intervals|follow[- ]?ups?|schedule|spacing|timing|time ?frame|frequency|recall|return(?: visit)?|appointment)"
_LIKE_BEFORE = r"(?:as (?:before|usual|previously|last (?:time|visit)|planned|scheduled|always|normal)|like (?:before|last time)|(?:at|in|on|with) (?:the |her |his |their )?(?:same|usual|regular|normal|routine|current|previous) (?:\w+ )?(?:interval|time ?frame|schedule|time|spacing|frequency)|same (?:time|as (?:before|last time|last visit)))"
_INTERVAL = re.compile(rf"\b(?:same (?:\w+ )?{_WAIT}|(?:keep|maintain|continue|stay (?:at|on|with)|hold|leave|no change (?:in|to)|unchanged|usual|regular|current|existing) {_OF}(?:\w+ )?(?:interval|spacing|follow[- ]?up (?:interval|schedule|visits?)|return (?:interval|visit|schedule))"
                       rf"|(?:interval|follow[- ]?up|return visit|recall) (?:is |stays? |remains? )?(?:the same|unchanged|as before|as usual|same)"
                       rf"|(?:return|follow[- ]?up|f/?u|rtc|re-?check|come back|back|see (?:me|us|her|him|them|you|the patient|patient|pt)(?: back| again)?) (?:(?:here|again|with me|with us|visit)\s+)*{_LIKE_BEFORE}"
                       r"|(?:treat|inject)[- ]?(?:and|&|n)[- ]?extend|t ?(?:&|and) ?e(?= (?:protocol|regimen|schedule|plan)\b)|tae(?= (?:protocol|regimen)\b))\b", I)
_USUAL = re.compile(rf"(?:usual|regular|routine|normal|same|standard) {_WAIT}", I)
# "extend" as an order about the next visit; "the tear extends to", "extended wear" and "extend the taper" are none
_EXTEND = re.compile(r"(?:^|\b(?:will|we'll|i'll|we|i|can|to|and|plan|try to|then|ok(?:ay)? to|may|should|let'?s|today)\b[:,]?)\W*(?P<it>(?:extend|lengthen|stretch|push out|space out|increase|widen|shorten|reduce|decrease)(?: (?:out|her|him|them|it|again|further|this|that|the|his|their|next|treatment|injection|injections|eylea|avastin|lucentis|vabysmo|visits?|follow[- ]?up|dosing))*"
                     r"(?: (?:interval|follow[- ]?up|spacing|time between \w+)|\b(?=\W*$)|\b(?= (?:by|to|for|as|if|from|another)\b)))", I)
_NOT_EXTENDED = re.compile(r"\b(?:taper\w*|steroids?|antibiotics?|course|shield|patch\w*|work|leave|authori[sz]ation|sutures?|incision|drops?|dose|dosage|pressure|iop|redness|swelling|inflammation|risk|exposure|screen|sugar|salt|contacts?|lens(?:es)?)\b", I)
_BY = re.compile(r"\b(?:extend|lengthen|stretch|push|space|increase|widen|shorten|reduce|decrease)\w*\b[^.;,]{0,40}?\b(?:by|another|an additional|an extra)\b", I)

_CARE = r"(?:plan|plans|management|treatment|treatments|therapy|regimen|care|course|approach|orders?|instructions|recommendations)"
_LAST = r"(?:last|the last|previous|the previous|prior|the prior|before|at last|her last|his last|their last) ?(?:time|visit|exam|appointment|note|plan|encounter|one)?"
_PLAN = re.compile(rf"\b(?:(?:the |all the )?same (?:\w+ )?(?:plan|plans|management|treatment|therapy|regimen|care|orders|instructions|recommendations|everything|thing)\b(?: (?:as|like|from) {_LAST})?"
                   rf"|no (?:new )?changes? (?:to|in|of|with|for) {_OF}(?:plan|management|treatment|therapy|regimen|care|anything)\b"
                   rf"|(?:continue|follow|repeat|keep|maintain|resume|stick)(?: (?:with|to|on))? {_OF}(?:\w+ )?(?:plan|orders)\b(?: (?:as|from|of) {_LAST})?"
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
_NOT_AN_ORDER = re.compile(r"\?\s*$|\b(?:last (?:time|visit|month|week|year) (?:we|i|she|he|they|had|was|were)|we (?:had|did)|used to|years? ago|months? ago|weeks? ago)\b", I)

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
    core = bare[_LEAD.match(bare).end():].strip(" .!")
    if (m := _REFILL.search(bare)) and not _NONE_NEEDED.fullmatch(bare) and not _NOT_DROPS.search(bare):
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
    if _SAME_TESTS.search(bare) and not any(rx.search(bare) for _, rx in cov.ORDER_RX):
        return "tests", ()
    if _INTERVAL.search(bare) or _USUAL.fullmatch(core):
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
    return tuple(p.strip(" ,;") for p in out if p.strip(" ,;."))


@lru_cache(256)
def claims(text: str) -> tuple[Claim, ...]:
    """Every order of today's words that points at the last visit or at the medication list. text: the physician's words (coverage.physician_words)."""
    out, planned = [], False
    for n, s in enumerate(_sents(text)):
        planned = planned or bool(_PLAN_AT.match(s))
        if cov.QUESTION.search(s) and s.endswith("?"):
            continue
        for p in _parts(s):
            planned = planned or bool(_PLAN_AT.match(p))
            if _NOT_AN_ORDER.search(p) and not re.search(r"\bsame\b", p, I):
                continue
            if c := _claim(p, planned):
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


def _booked(findings, follow_up) -> bool:
    return bool(returns.return_days(follow_up, findings.plan_text))


def _open(claim: Claim, findings, follow_up) -> bool:
    """Without the chart only this much can be known: a return visit that signing books answers "same interval"."""
    return claim.kind in ("refill", "tests", "plan") or claim.kind == "interval" and (not _booked(findings, follow_up) or bool(_BY.search(claim.quote)) and not returns.all_days(follow_up))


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
    """Refills that are ordered and not called in yet: {med_id: the day}."""
    return {str(t["refill_of"]): t["day"] for t in conn.execute("SELECT refill_of, to_char(created_at, 'FMMon FMDD') AS day FROM tasks WHERE patient_id = %s AND kind = 'rx' AND status = 'open' AND refill_of IS NOT NULL "
                                                              "AND refill_off IS NULL AND starts_with(title, 'Refill') ORDER BY created_at", (pid,)).fetchall()}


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
# Words that change nothing about the rows. A sentence made only of these (and the drugs' own names) is not repeated beside them.
_SAFE = frozenset("""a an the and or then also of in on at to for with by from is are was be been as it its this that her his their she he they patient pt we i we'll i'll will my our you your please
 plan assessment impression today now day days week weeks month months year years visit visits next return returns follow followup up back rtc see come check recheck appointment sooner if worse worsening worsens any new
 symptoms change changes vision pain flashes floaters curtain redness problems questions concerns call us me anytime right-away immediately needed prn dilated dilation dfe exam full complete annual yearly comprehensive pressure iop oct
 visual field fields hvf nerve macula macular disc optic fundus photo photos photography rnfl gcc pachymetry gonioscopy topography refraction eye eyes both ou stable controlled well doing good very mild moderate severe
 stage stages primary open angle glaucoma suspect ocular hypertension dry cataract cataracts nuclear sclerosis blepharitis macular degeneration nonexudative age-related diabetes diabetic retinopathy without type early late intermediate
 continue continues continuing current same drop drops eyedrop eyedrops medication medications meds use uses using take takes taking tolerating tolerates compliant adherent adherence compliance refill refills refilled renew all everything
 supply bottle bottles pharmacy usual one two three four five six seven eight nine ten eleven twelve once twice times time need needs needed cvs walgreens walmart clinic office here scan scans imaging studies clinic's daily bedtime night nightly morning evening every hours bid tid qid qhs qd q12h q8h q6h percent mg ml
 discussed explained counseled understands agrees happy thanks thank good great letter primary care doctor repeat test tests testing order interval target goal at-goal mmhg reviewed importance instructions given sent send""".split())
_CORRECTS = re.compile(r"\b(?:sorry|actually|scratch|never ?mind|correction|wait|instead|rather|except|besides|excluding|minus|apart|other than|but|not|don'?t|doesn'?t|isn'?t|won'?t|no|without|only|just|skip\w*|omit\w*|cancel\w*|hold\w*|stop\w*|discontinu\w*|d/?c'?d?|off|drop(?:ped|ping)|swap\w*|switch\w*|replac\w*|chang(?:e|ed|ing) (?:her|his|the|to|from)|declin\w*|refus\w*|allerg\w*|intoleran\w*|reaction|sting\w*|burn\w*|ran out|unless|until|wrong|mistake|forget|undo|disregard|ignore|strike)\b", I)
_DISEASE = re.compile(rf"\bglaucoma\b(?! {_DROPS}\b)", I)      # the disease in the assessment, not "the glaucoma drops"
# "No, just the latanoprost.", "I meant timolol": what is named stays, and the others go
_ONLY = re.compile(r"\b(?:just|only|sorry|actually|scratch|never ?mind|correction|wait|instead|rather|mean|meant|oops)\b|(?:^|[,;.]\s*)no\b(?!\s+(?:more|longer)\b)", I)
_GENERIC = re.compile(rf"\b(?:{_DROPS}|bottles?|allerg\w*|pharmac\w*|one|ones)\b|{med_list._CLASS.pattern}", I)
_COURSE = re.compile(r"\b(?:then|taper\w*|until|till|stop|(?:for|x) (?:\d+|an?|one|two|three|four|five|six|seven|eight|ten|fourteen) (?:more )?(?:days?|weeks?|months?))\b", I)


def _odd(words: str, names) -> bool:
    """Is there a word here that nobody has said is harmless? names: patterns of the drugs that may be named."""
    left = words
    for rx in names:
        left = rx.sub(" ", left)
    left = re.sub(r"\d+(?:\.\d+)?|\.\d+|[%/+]", " ", left)
    return bool(_CORRECTS.search(left)) or any(w not in _SAFE for w in re.findall(r"[a-z][a-z'-]*", left.lower()))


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
def _named_lines(claim: Claim, active: list[dict]) -> list[dict] | None:
    """"Refill latanoprost and timolol.": the lines meant, when every drug of these words is exactly one line of the list and every other word is known. Else None: the other questions ask."""
    words, rows = claim.quote, []
    head = _HEAD.match(words)
    words = words[head.end():] if head else words
    patterns = [(r, med_list._spoken(r["name"])[0]) for r in active]
    for a, b, n in _drugs(words):
        hits = [r for r, rx in patterns if rx.search(words[a:b]) or rx.search(n)]
        if len(hits) != 1:
            return None
        rows += [r for r in hits if r not in rows]
    if not rows:
        return None
    left = words
    for r, rx in patterns:
        if r in rows:
            left = rx.sub(" ", left)
            for x in (r["sig"] or "", r["name"]):       # its own directions and strength, repeated
                left = " ".join(w for w in left.split() if not (re.search(r"\d", w) and w.strip(".,%").lower() in {y.strip(".,%").lower() for y in x.split()}))
    if (eyes := sr.sides(left)) and any(r["eye"] not in ("NA",) and eyes != ({"OD", "OS"} if r["eye"] == "OU" else {r["eye"]}) for r in rows):
        return None                                      # another eye than the list says: which one is asked by the question about that drug
    quantity = r"\b(?:for|x|times|with|number|#|qty|quantity)?\s*(?:\d+|a|an|one|two|three|four|five|six|twelve|ninety|thirty|sixty)?[ -]?(?:refills?|bottles?|months?|years?|days?|week(?:s)?|supply)\b"
    known = r"\b(?:od|os|ou|right|left|both|eyes?|percent|please|re-?fill\w*|renew\w*|prescriptions?|scripts?|sent?d?|pharmacy|today|the|her|his|their|for|of|in|to|and|we|will|i|a|also|plan|drops?|ointment|gel|needs?|as is|same|dose|sig|directions|no changes?|generic|ophthalmic|solution|suspension|x ?\d+)\b"
    left = re.sub(quantity, " ", left, flags=I)
    sig = {t for r in rows for t in med_list._directions(r["sig"], r["eye"])}
    left_sig = [t for t in med_list._directions(re.sub(known, " ", left, flags=I)) if t not in sig and not re.fullmatch(r"\d+(?:drop)?|drop|times|daily|day|every|night|bedtime|at", t)]
    return None if [t for t in left_sig if re.search(r"\w", t)] else rows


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


def judge(text: str, findings, orders, medications, follow_up, active, file: dict | None) -> dict | None:
    """The question with what the chart knows: {"message", "rows", "out", "also", "plan", "doubt"}, or None when nothing is left to ask. text: the physician's words."""
    text = _text(text, findings)
    said = claims(text)
    if not said:
        return None
    file = file or {"mixed": False, "last": None, "ordered": {}}
    active, last, mixed = list(active), file["last"], file["mixed"]
    kinds = {c.kind for c in said}
    named = {c: rows for c in said if c.kind == "named" and not mixed and (rows := _named_lines(c, active))}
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
        body, day = r["eye"] == "NA", file["ordered"].get(k)
        off = (f"already ordered on {day}, not called in yet" if day else "not an eye drop" if body else "a course with an end" if _COURSE.search(r["sig"] or "") else "refilled last time" if not everything and r not in [x for c in named.values() for x in c] else None)
        rows.append({"kind": "refill", "label": f"Refill {label}", "on": off is None, "why": off, "med": {"name": r["name"], "eye": r["eye"], "sig": r["sig"] or "", "refill": True}, "_r": r})
    rows.sort(key=lambda x: bool(x["why"]))              # what the press files stands first
    if mixed and kinds & {"refill", "named", "tests", "interval", "plan"}:
        out.append({"label": "The rows of this chart", "why": "two people shared this chart and nobody has gone through it since"})

    # --- tests, and what no press repeats
    if last and kinds & {"tests", "plan"}:
        for o in tests_of(last, text):
            if o["kind"] not in ("imaging", "test"):
                if "plan" in kinds:
                    out.append({"label": o["title"] + ("" if o["eye"] == "NA" else f" {o['eye']}"), "why": "a referral of last time" if o["kind"] == "referral" else "a treatment is never repeated by a press"})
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
    if unbooked and not returns.named_visits(text) and kinds & {"interval", "plan", "soft"} and not all(_EXTEND.search(_HEAD.sub("", c.quote, count=1)) or re.search(r"extend", c.quote, I) for c in said if c.kind in ("interval", "plan", "soft")):
        if last and (r := _interval_row(last)):
            rows.append({"kind": "return", "label": r, "on": True, "why": None, "follow_up": r})

    # --- is anything left to ask?
    refills, tests = [x["_r"] for x in rows if x["kind"] == "refill"], [x for x in rows if x["kind"] == "test"]
    left_out = {o["label"] for o in out}

    def open_(c: Claim) -> bool:
        if c.kind in ("refill", "named"):
            mine = wanted if c.kind == "refill" else named.get(c, [])
            return any(r in refills or med_list.label(r) in left_out for r in mine) or c.kind == "refill" and (mixed or not wanted)
        if c.kind == "tests":
            return bool(tests) or not last or not (last["orders"] or last["tests"])
        if c.kind == "interval":
            return c in due
        return bool(mixed or rows or out) if last or mixed else c.kind == "plan" and "quiet" not in c.names

    if not any(open_(c) for c in said):
        return None
    # every such sentence, also one that is carried out by now: the question keeps its words while its rows are filed one after the other, and an answer keeps counting
    quotes = [c.quote for c in said if c.kind != "named" or c in named]
    also, doubt = _beside(text, said, rows, active)
    if last and last["amended"] or last and not last["own"]:
        for x in rows:
            if x["kind"] != "refill" and x["on"]:
                x["on"], x["why"] = False, x["why"] or ("that note was corrected later" if last["amended"] else f"ordered by {last['provider']}")
        doubt = True
    for x in rows:
        x.pop("_r", None)
    past = {"on": str(last["on"]), "provider": last["provider"], "plan": last["plan"], "follow_up": last["follow_up"], "amended": last["amended"]} if last and kinds - {"refill", "named"} else None
    return {"message": _ask(quotes)[2], "rows": rows, "out": out, "also": also, "last": past, "doubt": doubt or bool(out) and not rows, "none": _nothing(kinds, rows, out, last, mixed)}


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


def _beside(text: str, said: tuple, rows: list[dict], active: list[dict]) -> tuple[list[str], bool]:
    """(the sentences that may speak about the rows, is the choice in doubt?). A row that such a sentence names, or all of them after a correction, is not ticked."""
    spans = _sents(text)
    first, mine = min(c.at for c in said), {}
    for c in said:
        mine.setdefault(c.at, []).append(c.quote)
    drug = [(r, *med_list._spoken(r["name"])) for r in active]
    names = [rx for _, rx, _ in drug]
    also, later_odd = [], False
    for n, s in enumerate(spans):
        rest = s
        for q in mine.get(n, ()):
            m = _claim_words(q)
            rest = rest.replace(q, " " + m + " ")
        rest = _HEAD.sub(" ", rest, count=1) if _HEAD.match(rest) else rest
        about = any(rx.search(rest) or word.search(rest) for _, rx, word in drug) or bool(_GENERIC.search(_DISEASE.sub(" ", rest))) or bool(_tests_in(rest)) and n >= first
        if not (n >= first or about) or not _odd(rest, names):
            continue
        also.append(s[:300])
        # "Injection right eye today, same as last time.": it may be said of the injection alone
        # "Stop timolol." and "except timolol" speak of timolol alone; "not the others" and a drug that is not on the list, of everything
        alone = not _ONLY.search(rest) and any(rx.search(rest) or word.search(rest) for _, rx, word in drug) and not _GENERIC.search(rest) and all(any(rx.search(rest[a:b]) for _, rx, _ in drug) for a, b, _ in _drugs(rest))
        fixes = n >= first and bool(_CORRECTS.search(rest)) and not alone or any(c.at == n and "vague" in c.names for c in said)
        later_odd = later_odd or n >= first
        for x in rows:
            r = x.get("_r")
            hit = r is not None and any(rx.search(rest) or word.search(rest) for y, rx, word in drug if y is r) or x["kind"] == "test" and bool(_tests_in(rest) & _tests_in(x["order"]["title"])) and n >= first
            if x["on"] and (hit or fixes or n >= first and r is not None and (_GENERIC.search(rest) or sr.sides(rest) and len(sr.sides(rest)) == 1)):
                x["on"], x["why"] = False, x["why"] or "see what else was said"
    return also, bool(also)


def _claim_words(quote: str) -> str:
    """What is left of the quoted words once the order itself is taken out: "all drops except timolol" keeps its exception."""
    left = quote
    for rx in (_REFILL, _ALL, _SAME_TESTS, _INTERVAL, _PLAN, _SOFT):
        left = rx.sub(" ", left, count=2)
    left = re.sub(r"\b(?:treat|and|extend|protocol|same|before|last|time|previous|prior|plan|as)\b", " ", left, flags=I)
    core = left.strip(" .,;:")
    return "" if _VAGUE.fullmatch(core or "x") else left


def replaced(quote: str, text: str, findings, active, file) -> bool:
    """Is this question about a drug ("Refill latanoprost.": which eye?) answered by a row of the one here?"""
    if file and file["mixed"]:
        return False
    q = " ".join(_norm(quote).split()).strip(" .,;:")
    return any(c.kind == "named" and (c.quote in q) and _named_lines(c, list(active)) for c in claims(_text(text, findings)))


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
