"""The part of a dictated sentence that is about ONE thing, and what a press may file from it.

coverage.py finds what the note lost and quotes the whole sentence. Speech often has commas where a full stop belongs, so that sentence can
be the whole visit. parts() cuts out the item's own words (for the plan, an order's title, the follow-up) with the eye that stands in them.
prescriptions() reads a dictated drug as a line for the medication list: name, eye, directions.

Rules:
- Nothing here files anything. The screen offers the line on a button that shows it in full, beside "Plan text only", and neither is
  highlighted: text cannot prove that an instruction stood (four review rounds, see CLAUDE.md).
- A drug that is stopped, refused, conditional, reported, corrected or taken back is not offered. Unsure means no line, or a line without an eye.
- The words are the physician's own, one unbroken piece; only the eye is moved to its own field. Nothing is interpreted.
"""
from __future__ import annotations

import re
from functools import lru_cache
from types import SimpleNamespace

from . import scribe_review as sr
from .ambient import lexicon as L

I = re.I
# Drugs the ambient lexicon does not know, and combinations that are one drug (they come first: "dorzolamide timolol" is no timolol).
COMBINED = [("dorzolamide-timolol", r"dorzolamide(?: and |[-/ ]+)timolol"), ("brimonidine-timolol", r"brimonidine(?: and |[-/ ]+)timolol"),
            ("brinzolamide-brimonidine", r"brinzolamide(?: and |[-/ ]+)brimonidine|simbrinza"), ("netarsudil-latanoprost", r"netarsudil(?: and |[-/ ]+)latanoprost|rocklatan"),
            ("tobramycin-dexamethasone", r"tobramycin(?: and |[-/ ]+)dexamethasone"), ("polymyxin-trimethoprim", r"polymyxin(?: b)?(?: and |[-/ ]+)trimethoprim")]
MORE = [("cyclopentolate", r"cyclopentolate|cyclogyl"), ("homatropine", r"homatropine"), ("acetazolamide", r"acetazolamide|diamox"), ("methazolamide", r"methazolamide|neptazane"),
        ("brinzolamide", r"brinzolamide|azopt"), ("tafluprost", r"tafluprost|zioptan"), ("pilocarpine", r"pilocarpine|vuity"), ("gatifloxacin", r"gatifloxacin|zymaxid|zymar"),
        ("besifloxacin", r"besifloxacin|besivance"), ("ciprofloxacin", r"ciprofloxacin|ciloxan"), ("levofloxacin", r"levofloxacin"), ("tobramycin", r"tobramycin|tobrex"),
        ("vancomycin", r"vancomycin"), ("azithromycin", r"azithromycin|azasite"), ("natamycin", r"natamycin"), ("valacyclovir", r"valacyclovir|valtrex"),
        ("acyclovir", r"acyclovir"), ("ganciclovir", r"ganciclovir|zirgan"), ("trifluridine", r"trifluridine|viroptic"), ("dexamethasone", r"dexamethasone|maxidex"),
        ("fluorometholone", r"fluorometholone|flarex|fml"), ("bacitracin", r"bacitracin"), ("neomycin-polymyxin-dexamethasone", r"maxitrol"), ("diclofenac", r"diclofenac")]
MORE_RE = [(n, re.compile(rf"\b(?:{p})\b", I)) for n, p in MORE]
_ALL = [(n, re.compile(rf"\b(?:{p})\b", I)) for n, p in COMBINED] + list(L.MED_RE) + MORE_RE
_ORAL = re.compile(r"\b(?:mg|milligrams?|grams?|tablets?|capsules?|pills?|oral(?:ly)?|by mouth|po|vitamins?|areds|preservision|ocuvite|doxycycline|prednisone|metformin|insulin|tamsulosin|flomax|hydroxychloroquine|"
                   r"plaquenil|fish oil|omega[- ]?3|acetazolamide|diamox|methazolamide|neptazane|valacyclovir|valtrex|acyclovir)\b", I)

_STRENGTH = r"\d*\.?\d+\s?(?:%|percent\b|mg/ml\b|mg\b|milligrams?\b|mcg\b|grams?\b|units?\b)"
_HEAD = re.compile(rf"(?:(?:{_STRENGTH}(?: of)?|preservative[- ]free|fortified|topical|oral|generic)\s+)+$", I)
_FORM = re.compile(rf"(?:\s+(?:acetate|maleate|ophthalmic|ointment|gel|suspension|solution|tablets?|capsules?|vitamins?|preservative[- ]free|{_STRENGTH}))+", I)
_DROPS = re.compile(r"\s+(?:eye ?)?drops?\b", I)
_LINK = re.compile(r"\s*(?:,\s*(?:and|plus)|and|plus|&|,)\s*(?:(?:the|her|his|your|also|fortified|oral|topical)\s+)*", I)

# Every word directions are made of. The first word that is none of these ends them, or makes the reading unsure.
_DIR = set("""a an the one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty half once twice time times per each every other day days daily week weeks weekly month months
    hour hours hourly minute minutes night nights nightly morning mornings evening evenings noon bedtime bed breakfast dinner lunch meals food am pm a.m p.m bid tid qid qd qod qhs prn q hs gtt in into to at on for of
    around clock while awake then after that before until with by mouth orally od os ou right left both eye eyes eyelid eyelids lid lids lashes lash affected operated operative drop drops tablet tablets
    capsule capsules pill pills mg ml percent milligram milligrams gram as needed necessary total next first last starting today tonight tomorrow now and thin ribbon strip inch apart course long
    maintenance indefinitely straight thrice maximum up additional more another same""".split())
_STEP = {"taper", "decrease", "reduce", "increase", "cut", "go", "drop", "wean", "tapering", "off", "down"}
# From here on the sentence is about something else.
_NEW = re.compile(r"(?:assessment|impression|plan|return\w*|follow\w*|rtc|see (?:me|her|him|them|you|us|back)|come|back in|re-?check\w*|check\w*|repeat|refer\w*|send|order\w*|schedule\w*|obtain|get|call|labs?|blood|hla|"
                  r"a1c|mri|ct|oct|hvf|visual|fields?|fundus|photos?|angiogra\w*|cultures?|biometry|gonioscopy|topography|pachymetry|b-?scan|laser|slt|yag|prp|inject\w*|surgery|patient|pt|she|he|they|we|we'll|i|i'll|you|"
                  r"discuss\w*|counsel\w*|educat\w*|warm|cool|cold|lid (?:scrubs?|hygiene|massage)|scrubs?|compress\w*|amsler|shields?|glasses|sunglasses|contacts?|start\w*|begin|continue|resume|restart|add|stop|discontinue|"
                  r"hold|switch|change|use|take|keep|monitor|observe|avoid|letter|message|next (?:visit|appointment)|appointment|visit|pressure|iop|vision|va|exam|dilat\w*|punctal|plugs?|warning|precautions?|chest|x-?ray|"
                  r"cornea\w*|conj\w*|lens|macula\w*|retina\w*|disc|nerve|iris|vitreous|anterior|chamber|periphery|vessels?|pupils?)\b", I)
# beside a schedule these say that it is no instruction, that it depends on something, or that it was changed while speaking
_DOUBT = re.compile(r"\b(?:if|unless|but|not|no|never|only|except|instead|rather|or|\w+n'?t|cannot|when|whether|stop\w*|quit|hold|held|holding|off|is|are|was|were|has|have|had|does|did|been|works?|working|helps?|helped|help|caus\w+|"
                    r"burn\w*|sting\w*|dr|doctor|refus\w*|declin\w*|allerg\w*|sorry|actually|correction|wait|oops|scratch|mean|meant|versus|vs|could|would|might|may|consider|already|currently|still|"
                    r"forgets?|forgot|miss\w*|ran|tolerat\w*|compliant|adherent|said|says|told|wants?|asked|asks|previously|prior|since|ago|yesterday|until (?:last|yesterday)|last (?:week|month|year|visit))\b", I)
_BEFORE = re.compile(r"\b(?:if|unless|when|whether|not|no|never|\w+n'?t|cannot|would|could|might|may|consider\w*|refus\w*|declin\w*|avoid\w*|hold\w*|held|stop\w*|quit|instead|rather|was|were|had|been|used to|told|asked?|wants?|"
                     r"wanted|doctor|dr|pharmac\w+|discuss\w*|before|after|until|allerg\w*|forgets?|forgot|ago|previous\w*|prior|last|history|other|sister|brother|mother|father|husband|wife|friend|sorry|actually|"
                     r"option\w*|possib\w*|maybe|perhaps|already|currently|still|has|have)\b", I)
_VERB = re.compile(r"\b(?P<verb>start(?:ing)?|begin(?:ning)?|prescrib(?:e|ing)|continu(?:e|ing)|resum(?:e|ing)|restart(?:ing)?|add(?:ing)?|keep(?:ing)?(?: (?:on|up|using|taking))?|use|using|take|stay(?:ing)? on|refill|renew|"
                   r"(?:give|put) (?:her|him|them|you|the patient)(?: on)?|increase|decrease|reduce|cut(?: (?:down|back)(?: on)?)?|taper(?: down)?|switch(?:ing)?(?: (?:her|him|them|you|over|back))* to|chang(?:e|ing)(?: (?:her|him|them|you|over))* to|"
                   r"go (?:back )?(?:with|on|to)|try|rx)\W+(?:(?:the|a|an|some|her|his|their|your|on|with|using|taking|oral|topical|new|same|also)\W+)*$", I)
_CHANGES = re.compile(r"^(?:increase|decrease|reduce|cut|taper)", I)
_STAYS = re.compile(r"^(?:continu|keep|stay)", I)
_EYE = r"(?:o[dsu]|(?:the |her |his |your )?(?:right|left)(?: eye)?|(?:the )?both(?: eyes)?|each eye)"
_EYE_WORDS = re.compile(rf"\s*,?\s*\b(?:(?:in|into|to|for|on|of) )?{_EYE}\b(?! (?:and|then|or)\b)", I)
_LEAD_EYE = re.compile(rf"^\W*(?:(?:the )?plan\W+)?(?:(?:and|then|also)\W+)?(?:(?:in|for|to) )?(?P<eye>{_EYE})\W+(?=\w)", I)
_BARE = re.compile(r"^\W*(?:(?:(?:the )?plan|and|then|also|plus|with|treat(?:ment)?|new|today|now|rx|okay|ok|so)\W+)*$", I)
_BACK = re.compile(r"^\W*(?:(?:and|please)\W+)?(?:return|call|see me|come back|follow[- ]?up|back in|rtc)\b", I)
_IT = re.compile(r"\b(?:it|that|this|them|those)\b", I)


def physician(text: str) -> str:
    from . import coverage            # here, not at the top: coverage reads this module's drug list
    return coverage.physician_words(text)


@lru_cache(256)
def _drugs(sent: str) -> tuple[tuple[int, int, str], ...]:
    """Every drug named in these words, a combination as one, in order: (start, end, name)."""
    out: list = []
    for n, rx in _ALL:
        out += [(m.start(), m.end(), n) for m in rx.finditer(sent) if not any(a < m.end() and m.start() < b for a, b, _ in out)]
    return tuple(sorted(out))


def _clause_end(sent: str, at: int) -> int:
    m = re.compile(r"[,;]|[.!?](?=\s|$)").search(sent, at)
    return m.start() if m else len(sent)


def _run(sent: str, at: int, end: int, others: list) -> tuple[int, str]:
    """How far the directions reach inside one clause: (end of them, "end" | "new" | "unsure"), the last when a word may change their meaning."""
    stop, first = at, True
    for m in re.compile(r"[A-Za-z0-9.][\w.'%/-]*").finditer(sent, at, end):
        w, rest = m.group().lower().strip(".'"), sent[m.end():end]
        before = re.findall(r"[\w']+", sent[at:m.start()].lower())[-1:] or [""]
        if m.start() in others:
            return stop, "new"
        if w == "once" and not re.match(r"\W*(?:a|per|daily|weekly|each|every|at|in|nightly|then|for)\b|\W*$", rest, I):
            return stop, "unsure"
        if w == "until":                               # "every hour until the culture is back": the rest of the clause says until when
            tail = sent[m.end():end]
            return (end, "end") if 0 < len(tail.split()) <= 9 and not any(m.end() < a < end for a in others) and not re.search(r"\b(?:if|unless|but|or|not|last|yesterday|and|today)\b", tail, I) else (stop, "unsure")
        if w == "in" and re.match(r"\W*(?:about )?(?:\d+|an?|one|two|three|four|five|six|eight|ten|twelve|next) (?:days?|weeks?|months?)\b", rest, I):
            return stop, "unsure"                      # "start timolol in two months"
        if w == "or" and re.search(r"(?:\d|\b(?:one|two|three|four|five|six|seven|eight|ten)) or$", sent[at:m.end()], I) and re.match(r"\W*(?:\d|two|three|four|five|six|seven|eight|ten|twelve|fourteen)", rest, I):
            continue
        if w == "stop" and before[0] in ("then", "and") and re.match(r"\W*(?:it\W*)?$", rest, I) or w in _STEP and before[0] in ("then", "and", "") and not first and re.match(r"\W*(?:to|by|over|off|down|it|a|one|\d)\b|\W*$", rest, I):
            stop = m.end()
            continue
        if (w in _DIR or re.fullmatch(r"\d+(?:[.:/-]\d+)*%?", w) or w == "stop" and before[0] in ("then", "and") or sr.FREQ.fullmatch(w)) and not (w == "next" and _NEW.match(sent, m.start())):
            if w == "stop":
                return stop, "new"
            stop, first = m.end(), False
            continue
        if _NEW.match(sent, m.start()):
            return stop, "new"
        tail = sent[m.start():end]
        if _DOUBT.search(tail) or len(tail.split()) > 8 or any(m.start() < a < end for a in others) or any(_NEW.match(sent, x.start()) for x in re.compile(r"\b\w").finditer(sent, m.end(), end)):
            return stop, "unsure"
        return end, "end"                              # "every hour until the culture is back", "for the ulcer": kept as said
    return stop, "end"


def _directions(sent: str, at: int, drugs) -> tuple[int, bool]:
    """(where this drug's directions end, are they sure). Clauses behind the first belong to them only when nothing else is in them."""
    others = [a for a, *_ in drugs if a >= at]
    end = _clause_end(sent, at)
    stop, how = _run(sent, at, end, others)
    while how == "end" and end < len(sent) and sent[end] == ",":
        nxt = _clause_end(sent, end + 1)
        more, how2 = _run(sent, end + 1, nxt, others)
        clause = sent[end + 1:nxt]
        opens = (re.match(r"\W*([\w.]+)", clause) or [""] * 2)[1].lower().strip(".")
        if how2 == "end" and more > end + 1 and (sr.FREQ.search(clause) or sr.SIDE.search(clause) or re.search(r"\b(?:then|for|while|until|around|with|days?|weeks?|months?|each|every|daily|night|morning)\b", clause, I)) \
                and (opens in _DIR | _STEP | {"until"} or opens.isdigit()):
            stop, end = more, nxt
            continue
        if sr.FREQ.search(clause) and not (_SUBJECT.search(clause) or any(end < a < nxt for a in others)):
            return stop, False                   # more of the schedule, in words this does not know
        if re.match(r"\W*(?:if|unless|but|not|no|only|except|instead|rather|or|sorry|actually|wait|correction|oops|scratch|make that|i mean|once she|once he|when|is|was|which|although|though)\b", clause, I) and not re.match(r"\W*no (?:refills?|\w+ (?:today|found|seen))\b", clause, I):
            return stop, False
        break
    # "twice a day and" / "twice a day in the": a dangling connection belongs to what comes next
    while m := re.search(r"[\s,]+(?:and|then|in|to|for|the|on|at|of|a|with|into|by|after)$", sent[at:stop], I):
        stop = at + m.start()
    return stop, how != "unsure"


def _eye(own: str, lead: str) -> tuple[str, bool]:
    """(eye, may its words be taken out of the directions)."""
    names = [m.group(1).lower() for m in sr.SIDE.finditer(own)]
    eyes = sr.sides(own)
    if not names:
        m = _LEAD_EYE.search(lead + "x")
        eyes = sr.sides(m["eye"]) if m else set()
        return ("NA" if not eyes else "OU" if len(eyes) == 2 else eyes.pop()), True
    if len(eyes) == 1:                           # "left die" (a misheard "left eye"): the directions stay as they were heard
        return eyes.pop(), len(names) == 1 and not re.search(r"\b(?:left|right)\b(?!\W*$| eye\b|\W+(?:for|then|every|once|twice|\d|three|four|six|at|around|while|until|as|and|daily|q\w+|b\.?i\.?d|t\.?i\.?d|with|over|x)\b)", own, I)
    both = [n for n in names if re.match(r"ou|both|bilat|each", n)]
    if both and len(both) == len(names):
        return "OU", len(names) == 1
    apart = [p for p in re.split(r",|\band\b", own) if sr.sides(p)]
    if not both and len(names) == 2 and (re.search(r"\b(?:right|od)(?: eye)? and (?:the )?(?:left|os)\b|\b(?:left|os)(?: eye)? and (?:the )?(?:right|od)\b", own, I)
                                         or len(apart) == 2 and all(sr.FREQ.search(p) for p in apart)):
        return "OU", False                       # each eye with its own schedule: the directions keep both
    return "NA", False


_NOTHING = re.compile(r"\b(?:no|stop|stay out of|avoid|without) (?:(?:known|drug|more|all|wearing|the|any|history of|use of|current) )*(?:contacts?,?(?: lens(?:es)?)?(?: wear)?|lens(?:es)?(?: wear)?|asthma|copd|allerg(?:y|ies)|"
                      r"heart (?:block|disease)|smoking|make-?up|mascara|eye rubbing|rubbing|swimming|refills?|complications?|side effects?)\b", I)


def _still_stands(name_rx, sent: str, near: list[str], later: list[str]) -> bool:
    """Do the next two sentences leave the instruction alone, and does nothing later stop or refuse this drug?"""
    from . import coverage as cov
    for k, t in enumerate(near):
        t = _NOTHING.sub(" ", t)                 # "No contact lens wear.", "She has no asthma."
        named = _drugs(t)
        if sr.CORRECTION.search(t) or cov.TAKEN_BACK.search(t) or re.search(r"\b(?:hold off|oops|instead|second thought|wrong|misspoke|disagree)\b", t, I):
            return False
        if not k and (cov.ONLY_EYES.search(t) or re.match(r"\W*(?:no|not|but|only|unless|if|when|once)\b", t, I)):
            return False
        if cov.TAKES_BACK.search(t) and not _BACK.search(t) and (not named or _IT.search(t)):
            return False
    return not any(name_rx.search(t) and (cov.STOPS.search(t) or cov.REFUSED.search(t) or cov.TAKES_BACK.search(t) or cov.ALLERGIC_TO.search(t[:name_rx.search(t).start()])) for t in later)


def _line(n: str, rx, sent: str) -> dict | None:
    """The drug as this sentence prescribes it: {"name", "eye", "sig", "words", "keeps"}; None when it does not, or not surely."""
    drugs = _drugs(sent)
    mine = [k for k, (a, b, name) in enumerate(drugs) if name == n] or [k for k, (a, b, _) in enumerate(drugs) if rx.search(sent[a:b])]
    if len(mine) != 1 or "?" in sent:
        return None
    a, b, _ = drugs[mine[0]]
    b = a + len(sent[a:b].rstrip())
    head, form = _HEAD.search(sent[:a]), _FORM.match(sent, b)
    start, end = head.start() if head else a, form.end() if form else b
    name = " ".join(sent[start:end].split())
    if (w := name.split()[0].lower()) in re.findall(r"\w+", n.lower()):
        name = w + name[len(w):]                 # a brand keeps its capital
    if d := _DROPS.match(sent, end):
        end = d.end()
    # "prednisolone, moxifloxacin and ketorolac four times a day": the last one's directions are everybody's
    at, k = end, mine[0]
    chain = at
    while k + 1 < len(drugs) and (m := _LINK.match(sent, chain)) and (h := re.compile(rf"(?:{_STRENGTH}(?: of)?\s+)*").match(sent, m.end())) and h.end() == drugs[k + 1][0]:
        k += 1
        f = _FORM.match(sent, drugs[k][1])
        chain = f.end() if f else drugs[k][1]
        if d := _DROPS.match(sent, chain):
            chain = d.end()
        if re.search(r"and|plus|&", m.group(), I) and not re.match(r"\W*(?:and|plus|&)", sent[chain:], I):
            at = chain
    first = mine[0]
    while first and re.fullmatch(rf"{_LINK.pattern}(?:{_STRENGTH}(?: of)?\s+)*", sent[(f.end() if (f := _FORM.match(sent, drugs[first - 1][1])) else drugs[first - 1][1]):drugs[first][0]], I) and at >= drugs[first][1]:
        prev_end = f.end() if (f := _FORM.match(sent, drugs[first - 1][1])) else drugs[first - 1][1]
        if not re.search(r"and|plus|&", sent[prev_end:drugs[first][0]], I) and at == end and mine[0] == first:
            break                                # "latanoprost at bedtime, timolol twice a day": two instructions
        first -= 1
    h = _HEAD.search(sent[:drugs[first][0]])
    lead_end = h.start() if h else drugs[first][0]
    if first == mine[0]:
        lead_end = start
    cut = max(sent.rfind(c, 0, lead_end) for c in ",;") + 1
    if cut and re.fullmatch(rf"\W*(?:(?:the )?plan\W+)?(?:(?:in|for) )?{_EYE}\W*", sent[max(sent.rfind(c, 0, cut - 1) for c in ",;") + 1:cut], I):
        cut = max(sent.rfind(c, 0, cut - 1) for c in ",;") + 1          # "Right eye, moxifloxacin every hour"
    lead = sent[cut:lead_end]
    verb = _VERB.search(lead)
    if verb:
        if _BEFORE.search(lead[:verb.start()]):
            return None
    elif not _BARE.search(_LEAD_EYE.sub("", lead + "x", count=1).removesuffix("x")):
        return None
    from . import coverage as cov
    if cov.CONDITION.search(sent[:lead_end]) or cov.ALLERGIC_TO.search(sent[:a]):
        return None
    stop, sure = _directions(sent, at, drugs)
    if not sure:
        return None
    own = sent[at:stop].strip(" ,")
    if not verb and not sr.FREQ.search(own) and not _schedule(own) or _DOUBT.search(re.sub(r"\b(?:and |then )+stop\b|\btaper off\b|\b\w+ or (?=\w)", " ", own, flags=I)):
        return None
    eye, bare = _eye(own, lead)
    if verb and _CHANGES.match(verb["verb"]) and sr.SIDE.search(own):
        bare = False                             # "increase latanoprost to both eyes": the eyes are the change
    sig = own
    if bare and eye != "NA":
        sig = " ".join(_EYE_WORDS.sub(" ", own, count=1).split()).strip(" ,")
        sig = re.sub(r"\s+,", ",", sig)
    if re.fullmatch(r"\W*(?:(?:for|now|today|tonight|again|\d+)\W*)*", sig, I):
        sig = ""                                 # "for now" is no direction, and a bare number may belong to the next item of a list
    word = verb["verb"].split()[0] if verb else ""
    if sig and not (sr.FREQ.search(own) or _schedule(own) or _CHANGES.match(word)) or re.search(r"\bbefore\W*$", sig, I):
        return None                              # "keep prednisolone at home for flares"
    if verb and _CHANGES.match(word):
        sig = f"{word.lower()} {sig}".strip()
    if not sig:
        if not re.match(r"start|begin|continu|resum|restart|refill|renew|keep|stay", word, I):
            return None                          # "Switch to Xiidra.": no directions to show
        sig = word.lower()
    w0 = cut + verb.start("verb") if verb else (cut + (len(lead) - len(lead.lstrip(" ,"))) if _LEAD_EYE.search(lead + "x") else start)
    return {"name": re.sub(r"\s?percent\b", "%", name, flags=I), "eye": eye, "sig": sig, "oral": bool(_ORAL.search(f"{name} {own}")),
            "keeps": bool(_STAYS.match(word)), "words": " ".join(sent[w0:max(stop, end)].split()).strip(" ,")}


_HEADING = re.compile(r"\b(?:assessment|impression|diagnosis|plan)\b", I)


def _not_ours(before: str) -> bool:
    """Does a heading in these words belong to another doctor, another day or a relative ("The ER doctor wrote, impression, corneal ulcer, plan, ...")?"""
    from .spoken_headings import NOT_TODAY
    return any(NOT_TODAY.search(before[max(0, m.start() - 120):m.start()]) for m in _HEADING.finditer(before)) or bool(re.search(r"\b(?:last|previous|prior|\w+'s) plan\b", before, I))


def _schedule(text: str) -> bool:
    from .directions import TOKEN, _plain
    return bool(TOKEN.search(_plain(text)))


def _known(n: str):
    return next((rx for name, rx in _ALL if name == n), None)


def prescription(n: str, sent: str, text: str) -> dict | None:
    """The line one press may put on the medication list for this lost drug, or None. sent: a sentence of text (the physician's words)."""
    rx = _known(n)
    if not rx:
        return None
    spans = [" ".join(text[s:e].split()) for s, e in sr.sentences(text)]
    sent = " ".join(sent.split())
    if sent not in spans:
        return None
    k = len(spans) - 1 - spans[::-1].index(sent)
    line = _line(n, rx, sent)
    # "Prednisolone four times a day for a week. Then twice a day for a week.": the steps of a taper are one instruction
    if line and k + 1 < len(spans) and (m := re.match(r"\W*(?:and )?then stop\b(?: it)?(?=\W*$|,)", spans[k + 1], I)):
        line = {**line, "sig": f"{line['sig']}, then stop", "words": f"{line['words']}, then stop"}
        spans[k + 1] = spans[k + 1][m.end():]
    while line and k + 1 < len(spans) and re.match(r"\W*(?:and )?(?:then|after that)\b", spans[k + 1], I) and (_schedule(spans[k + 1]) or re.search(r"\bstop\W*$", spans[k + 1], I)) and not _drugs(spans[k + 1]):
        step = spans[k + 1].rstrip(" .;")
        stop, how = _run(step, 0, len(step), [])
        if how != "end" or "," in step or sr.SIDE.search(step):
            return None
        line = {**line, "sig": f"{line['sig']}, {step[0].lower()}{step[1:stop]}", "words": f"{line['words']}, {step[0].lower()}{step[1:stop]}"}
        k += 1
    start = [s for s, e in sr.sentences(text) if " ".join(text[s:e].split()) == sent][-1]
    if line and _not_ours(" ".join(text[max(0, start - 250):start].split()) + " " + sent[:sent.find(line["words"].split()[0])]):
        return None
    return line if line and _still_stands(rx, sent, spans[k + 1:k + 3], spans[k + 1:]) else None


# ---------------------------------------------------------------- the item's own part, for plan text, order titles, follow-up and treatments
# one test after another belongs to one order ("labs, HLA B27, RPR, chest x-ray")
_TESTS = re.compile(r"\W*(?:and )?(?:an? )?(?:hla\S*(?: b ?27)?|rpr|fta\S*(?: abs)?|ace(?: level)?|lysozyme|esr|sed rate|crp|c-?reactive protein|cbc|cmp|bmp|a1c|hemoglobin a1c|quantiferon(?: gold)?|ana|anca|lyme(?: titers?)?|syphilis|platelets?|"
                    r"chest x-?ray|urinalysis|creatinine|lipids?|tsh)\W*(?:and\W*(?:rpr|crp|esr|ace|cbc|ana|chest x-?ray)\W*)?", I)
_URGENT = re.compile(r"\b(?:urgent\w*|stat|asap|emergen\w*|immediately|right away|tonight)\b", I)
_HANGS = re.compile(r"\b(?:if|unless|when|once|until|before|after|only|not|don'?t|won'?t|instead|but|sorry|actually|correction|wait|rather|except|because|so|then|or)\b", I)
_SUBJECT = re.compile(rf"^\W*(?:(?:and|also|then|the|a|an|get|with|for|repeat|new|see|her|his|right|left|both|eyes?|o[dsu]|in|today|please|we'll|we|will|i)\W+)*(?:{_NEW.pattern}|{'|'.join(rf'(?:{p.pattern})' for _, p in L.PROC_RE)}|"
                      rf"{L.ANY_MED.pattern}|{'|'.join(rf'(?:{p.pattern})' for _, p in MORE_RE)}|\d+(?:\.\d+)? (?:right|left|od|os|ou|and|over)\b|20/)", I)
_EYE_ONLY = re.compile(rf"\W*(?:(?:and|also|then|in|for|on|today|now|the|at|next|time|again)\W+)*{_EYE}(?:\W+(?:today|now|too|as well|again|next \w+))*\W*", I)
LONG = 14          # words: a sentence up to here is filed as it was said
# Advice nobody asks about anywhere else: a cut must not lose it.
_CARE = re.compile(r"\b(?:compress\w*|scrubs?|massage|hygiene|humidifier|amsler|shield\w*|patch\w*|avoid|makeup|make-up|contacts?|(?:sun)?glasses|uv|wash\w*|omega|fish oil|vitamins?|rest|elevat\w*|sugar|smok\w*|precautions?|warn\w*|"
                   r"call\w*|sooner|worse|educat\w*|counsel\w*|explain\w*|discuss\w*|consent|driv\w*|rubbing|swim\w*|lift\w*|position\w*|face down|no (?:need|further|more|heavy|contact|eye))\b", I)


def _target(field: str):
    from . import coverage as cov
    kind, _, name = field.partition("[")
    name = name.rstrip("]")
    if kind == "follow_up":
        return cov.RETURN
    if name == "referral":
        return cov.REFERRAL
    return _known(name) if kind == "medications" else dict(cov.ORDER_RX).get(name) if kind == "orders" else dict(L.PROC_RE).get(name)


def own_part(field: str, sent: str) -> str:
    """The words of this sentence that are about the item; the whole sentence when it is short or cannot be cut without losing something."""
    from . import coverage as cov
    sent, rx = " ".join(sent.split()), _target(field)
    if not rx:
        return sent
    cuts = [0, *(m.end() for m in re.finditer(r"[,;]\s+", sent)), len(sent)]
    pieces = [sent[a:b] for a, b in zip(cuts, cuts[1:])]
    hit = [k for k, p in enumerate(pieces) if rx.search(p) and not cov.PAST.search(p) and not re.search(r"\bhere for\b", p, I)]
    if field.startswith("procedures"):           # "Here for laser, ..., SLT performed left eye today": the one that was done
        hit = [k for k in hit if sr.WAS_DONE.search(pieces[k])] or [k for k, p in enumerate(pieces) if sr.WAS_DONE.search(p) and any(x.search(p) for _, x in L.PROC_RE)] or hit
    if field == "follow_up":
        hit = [k for k in hit if sr.intervals(pieces[k]) or cov.SOON.search(pieces[k])] or hit
    if len(pieces) < 2 or not hit:
        return sent
    a, b = hit[0], hit[-1]
    if len(hit) > 1 and field != "follow_up" and b - a > 1:
        return sent
    while b + 1 < len(pieces) and (not _SUBJECT.search(pieces[b + 1]) or _EYE_ONLY.fullmatch(pieces[b + 1]) or field == "orders[blood tests]" and _TESTS.fullmatch(pieces[b + 1])):
        b += 1
    while a and not _SUBJECT.search(pieces[a]) and not re.match(r"\W*(?:the )?(?:plan|assessment)\b", pieces[a - 1], I):
        a -= 1
    dropped = [*pieces[:a], *pieces[b + 1:]]
    beside = [p for p in (pieces[a - 1:a] if a else []) + pieces[b + 1:b + 2]]
    if any(_URGENT.search(p) for p in dropped) or any(_HANGS.search(p) and not cov.RETURN.search(p) and not L.ANY_MED.search(p) and not re.search(r"\bno\b|clear|flat|quiet", p, I) for p in beside):
        return sent
    if a and cov.CONDITION.search(" ".join(pieces[:a])) and not re.search(r"\bplan\b", " ".join(pieces[:a]), I):
        return sent
    own = "".join(pieces[a:b + 1]).strip(" ,;")
    own = re.sub(r"^\W*(?:(?:the )?plan\s*[,:]?\s+)?(?:(?:and|then|also)\s+)?", "", own, flags=I)
    if sr.CORRECTION.search(own):
        return sent                              # "order an OCT of the right macula, sorry, the left macula"
    return own if field != "follow_up" or cov._visits(own) == cov._visits(sent) else sent


_EXAM = re.compile(r"\b(?:clear|flat|quiet|normal|deep|round|intact|pressure|vision|cornea\w*|conjunctiva\w*|lens|macula\w*|disc|nerve|iris|vitreous|chamber|periphery|vessels?|pupils?|lids?|20/\d+|cataracts?|assessment|spots|degrees|tolerated|complications?)\b", I)


def beside(field: str, sent: str, own: str) -> str:
    """What else this sentence holds that no other question brings up ("..., warm compresses twice a day"): it goes into the plan with the item, or a
    press on the item's own words would lose it. All of it behind the item or a spoken "plan"; in front of them only advice (the rest is history)."""
    from . import coverage as cov
    sent = " ".join(sent.split())
    at = sent.lower().find(own.lower().split(", ")[0])
    if at < 0 or own == sent:
        return ""
    asked = [cov.RETURN, cov.REFERRAL, cov.STOPS, *(x for _, x in cov.ORDER_RX), *(x for _, x in L.PROC_RE), *(x for _, x in _ALL)]
    out, flat = [], own.lower()
    head = re.search(r"\bplan\b\W", sent[:at], I)          # "worse in the evening, ..., plan, artificial tears": the history in front of the plan is no advice
    for m in re.compile(r"[^,;]+").finditer(sent, head.end() if head else 0):
        p = m.group().strip(" .")
        if not re.search(r"\w", p) or re.fullmatch(r"(?:(?:and|then|also|please|continue|start|today|now|okay|ok|so)\W*)+", p, I) or p.lower() in flat or any(w in p.lower() for w in (own.lower().split(", ")[0],)) or any(x.search(p) for x in asked):
            continue
        if (head or m.start() > at or _CARE.search(p)) and not (_EXAM.search(p) and not _CARE.search(p)) and not sr.CORRECTION.search(p):
            out.append(re.sub(r"^\W*(?:(?:the )?plan\s*[,:]?\s+)?(?:and\s+)?", "", p, flags=I))
    return ", ".join(out)


def _own_eye(field: str, own: str, sent: str) -> str:
    """The eye that stands in the item's own words when the sentence names more than one; "NA" when they are not enough."""
    rx = _target(field)
    cl = [own[a:b] for a, b in sr.clauses(own)]
    k = next((i for i, c in enumerate(cl) if rx and rx.search(c)), next((i for i, c in enumerate(cl) if field.startswith("procedures") and sr.WAS_DONE.search(c)), None))
    if k is None or sr.CORRECTION.search(sent):
        return "NA"
    eyes = sr.sides(cl[k])
    if len(sr.SIDE.findall(cl[k])) != 1:
        return "NA"
    rest = sent[sent.find(cl[k]) + len(cl[k]):]
    if _EYE_ONLY.match(rest) and not re.match(r"\W*both (?:were )?(?:tolerated|went)\b", rest, I) and not re.match(rf"\W*{_EYE}\W+(?:\w+\W+){{0,2}}(?:{_NEW.pattern})", rest, I):       # "Eylea right eye, left eye today"
        return "NA"
    return "OU" if len(eyes) == 2 else eyes.pop()


def parts(field: str, quotes: list[str]) -> list[dict]:
    """For each quoted sentence of an item: {"words": its own part, "eye": the eye in it}."""
    out = []
    for q in quotes:
        own = own_part(field, q)
        eye = _own_eye(field, own, q)
        own = " ".join(q.split()) if len(q.split()) <= LONG else own
        out.append({"words": own, "eye": eye, "also": beside(field, q, own)})
    return out


_PLAN = re.compile(r"(?:^|[,.;:]\s*)(?:the )?plan\s*[,:]|^\s*(?:the )?plan\b", I | re.M)


def names(n: str, where: str) -> bool:
    """Is this drug, or a combination that holds it, named in these words?"""
    return any(k == n or n in k.split("-") for *_, k in _drugs(where)) or n in where.lower()


def in_the_plan(text: str) -> list[tuple[str, str]]:
    """(field, sentence) for every drug behind a spoken "plan" or, when none was said, behind the assessment (also in the middle of a sentence: "both eyes, plan, artificial tears four times a
    day") that reads as a prescription with a schedule of its own."""
    m = _PLAN.search(text)
    more = None if m else {n for n, _ in [*COMBINED, *MORE]}       # without a "plan": what follows the assessment, for the drugs coverage.py does not know
    m = m or next(iter(re.finditer(r"(?:^|[,.;:\n]\s*)(?:the )?(?:assessment|impression|diagnosis)\b", text, I)), None)
    if not m or len(_PLAN.findall(text)) > 1 or re.search(r"\bdisagree\b", text, I):
        return []
    out = []
    for s, e in sr.sentences(text):
        sent = " ".join(text[s:e].split())
        if e <= m.end():
            continue
        at = _PLAN.search(sent).end() if s <= m.start() < e and _PLAN.search(sent) else 0
        for a, _, n in _drugs(sent):
            line = a >= at and (more is None or n in more and not re.search(r"\b(?:for years|stable|unchanged|no change|regimen|current(?:ly)?)\b", sent, I)) and prescription(n, sent, text)
            if line and _schedule(line["sig"]):
                out.append((f"medications[{n}]", sent))
    return out


def _quiet(lines: list[dict], text: str) -> bool:
    """The review of the filed line itself must have nothing to say against it: a press that only brings the next question helps nobody, and
    a schedule read short is found here. An eye that is still to be chosen is on the card."""
    meds = [SimpleNamespace(name=x["name"], eye=x["eye"], sig=x["sig"]) for x in lines]
    here = [sr.sides(" ".join(text[s:e].split())) for s, e in sr.sentences(text) if any(x["words"].split(",")[0] in " ".join(text[s:e].split()) for x in lines)]
    # that check reads the eyes of the whole sentence ("latanoprost OU, brimonidine OD"): it may ask once more, it does not say the eye is wrong
    named = all(any(({"OD", "OS"} if x["eye"] == "OU" else {x["eye"]}) <= h for h in here) for x in lines)
    return not any(i["code"] not in ("eye_missing", "reported_use") and not (i["code"] == "eye_mismatch" and named) for i in sr.medication_issues(meds, text))


_QUOTES = re.compile(r' was dictated \("(.*)"\) but is not in the draft', re.S)


def quoted(message: str) -> list[str]:
    m = _QUOTES.search(message)
    return m[1].split('" and "') if m else []


def extras(field: str | None, message: str, text: str) -> dict:
    """What the screen needs beside a "not in the draft" item: {"own": [...], "rx": [...]}. rx only when every quoted sentence is a sure line."""
    quotes = quoted(message)
    if not quotes or not re.match(r"follow_up|medications\[|orders\[|procedures\[", field or ""):
        return {}
    out: dict = {"own": parts(field, quotes)}
    if field.startswith("medications") and ": a stopped " not in message and "to be replaced was" not in message:
        lines = [prescription(field[field.index("[") + 1:-1], q, text) for q in quotes]
        if all(lines) and _quiet(lines, text):
            out["rx"] = lines
            for x, q in zip(lines, quotes):
                x["also"] = beside(field, q, x["words"])
    return out


def on_the_list(more: dict, active, plan: str | None) -> bool:
    """"Continue latanoprost at bedtime both eyes." when the patient's list says exactly that already and the plan holds the words: the note
    loses nothing without a new prescription. Which line says the same is med_list's to judge."""
    from . import med_list
    lines = more.get("rx") or []
    flat = lambda t: " ".join(re.findall(r"[a-z0-9.%]*[a-z0-9%]", (t or "").lower()))  # noqa: E731
    if not lines or not active or not all(x["keeps"] and f" {flat(x['words'])} " in f" {flat(plan)} " for x in lines):
        return False
    meds = [SimpleNamespace(name=x["name"], eye=x["eye"], sig="" if x["sig"] in ("continue", "keep", "stay") else x["sig"]) for x in lines]
    return len(med_list.continued(list(active), meds)) == len(meds)
