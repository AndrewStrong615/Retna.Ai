"""Is "injection" a red eye or a needle? "Conjunctiva OD 3 plus injection" is redness, a finding of the exam; "Avastin injection OD" is a treatment
that is billed. The first was once filed and signed as an intravitreal injection.

Two questions are asked here, and they must not be mixed up, because each has a different safe side:
- without(text): the text with every wording that is SURELY redness blanked out (same length, so places in it stay valid). Whoever drops a question
  because "that was only redness" uses this one: a wording that could be a needle stays, and is asked about.
- needle(text): do the words PLAINLY speak of a treatment with a needle? Whoever files or bills an injection uses this one: a bare "Injection OD."
  is neither, so it bills nothing by itself."""
from __future__ import annotations

import re
from functools import lru_cache

I = re.I
_NOT_THE_WORD = r"(?!\s+(?:sites?|marks?|intervals?|visits?|schedule|series|frequency|room|clinic|appointments?|number|therapy|treatments?|protocol)\b)"
_INJ = rf"inj(?:ect(?:ions?|ed)?)?\b\.?{_NOT_THE_WORD}"          # also "2+ inj OS"
_N = r"(?:[0-4]|one|two|three|four)"
_PLUS = rf"(?:\+ ?[1-4]|[1-4] ?(?:/|out of|over) ?4\b|(?:grade )?{_N}(?: ?(?:\+|plus\b))?(?: ?(?:-|/|to|or) ?){_N} ?(?:\+|plus\b)|{_N} ?(?:\+|plus\b)|grade {_N}\b)"      # 3+, 3 plus, one to two plus, +2, grade 3
_MUCH = (r"(?:mild|moderate|severe|slight|minimal|marked|diffuse|intense|significant|sectoral|sector|trace|tr|faint|subtle|heavy|prominent|considerable|deep|superficial|violaceous|dusky)(?:ly)?\b")
_PART = r"(?:conj\w*(?:['’]s)?|bulbar|tarsal|palpebral|forniceal|(?:peri-?)?limbal|ciliary|circum-?corneal|scleral?|episcleral?|vascular)\b"
_SOME = r"(?:a lot of|lots of|much|non-?\s?specific|a little|a bit|a touch|somewhat|really|pretty|rather|fairly|slightly|some|very|quite|so|also|less|more|new|chronic|mostly|only|just)\b"
_SPOT = r"(?:(?:super|infer)o-?(?:nasal|temporal)(?:ly)?|(?:nasal|temporal|superior|inferior)(?:ly)?|upper|lower|quadrants?)\b"
_EYE = r"(?:o\.?[dsu]\b\.?|right|left|both|bilateral(?:ly)?|each|eyes?|the|his|her)\b"
_GAP = r"[\s,:()/-]+"

# --- a needle. The drugs that are injected, the ways in, and what is done with a needle
EYE_DRUG = (r"eylea|aflibercept|avastin|bevacizumab|lucentis|ranibizumab|vabysmo|faricimab|beovu|brolucizumab|syfovre|pegcetacoplan|izervay|avacincaptad|pavblu|ozurdex|iluvien|yutiq|triesence|xipere|anti-?\s?vegf")
OTHER = (r"triamcinolone|kenalog|dexamethasone|decadron|botox|botulinum|lidocaine|xylocaine|marcaine|bupivacaine|5-?\s?fu\b|fluorouracil|mitomycin|ganciclovir|foscarnet|vancomycin|ceftazidime|methotrexate|"
         r"tpa\b|steroids?(?! (?:response|taper|drops|use|since))|gas\b(?! permeable)|sf6|c3f8|antibiotics?(?! (?:drops?|ointment|eye|gtts?))")
_NO_NEEDLE = r"(?!\W+(?:h[ae]*m|bleed|bled|blood|scar|cyst|fibros|fat\b|nodul|lesion|mass|edema|space))"
_WAY = (rf"intra-?\s?vitreal\w*|into the vitreous|intra-?\s?cameral\w*|intra-?\s?lesional|sub-?\s?conj\w*\b{_NO_NEEDLE}|sub-?\s?tenon\S*|retro-?\s?bulbar|peri-?\s?bulbar|supra-?\s?choroidal|"
        r"(?:intra|sub)-?\s?(?:dermal|cutaneous|muscular)")
_GIVEN = r"given\b(?=\s*(?:$|[.,;:)]|(?:in|into|to|today|now|without|with|by|at|under|over|and|via|through|for|as|after|before|then|this|od|os|ou|right|left|both|bilaterally|inf\w+|sup\w+|intra\w*|the (?:right|left))\b))"      # not "given the exposure"
_ACT = (rf"performed|{_GIVEN}|gave|administered|tolerated|done|delivered|complications?|carried out|proceed(?:ed)? with|underwent|went (?:well|fine|smoothly)|uneventful\w*|"
        r"reflux|per protocol|(?:mm|millimet\w+) (?:from|posterior|behind)|\d ?(?:mg|milligrams?|cc|ml|milliliters?|units?)\b|p\.?\s?r\.?\s?n\b|as needed")
_OF = rf"(?:{EYE_DRUG}|{OTHER}|{_WAY})"
_RIGHT_AFTER = rf"(?:{_ACT}|completed|placed|received)"
WAY, ACT = re.compile(rf"\b(?:{EYE_DRUG}|{_WAY})", I), re.compile(rf"(?<!\w)(?:{_ACT})", I)
_BY = re.compile(rf"^(?:\s+{_EYE})*\s+(?:with|of|using|under|by|into)\s+(?:(?:the|a|an|some|her|his|\d[\d.]*|mg|cc|ml|of|{_WAY})\s+)*(?:{EYE_DRUG}|{OTHER}|{_WAY}|(?:topical |local )?ana?esthe\w*)|^(?:\s+{_EYE})*\s+(?:of|into)\s+(?:(?:the|a|an|her|his)\s+)?(?:{_EYE}\s+)?(?:stye|chalazi\w*)|^\s+into\s+(?:the |a )?(?:bleb|lesion)|^(?:\s+{_EYE})*\s+under (?:topical|local)", I)      # "injected with Eylea", not "injected with pannus"
_OF_DRUG = re.compile(rf"^(?:\s+{_EYE})*\s+(?:of|with)\s+(?:\d[\d.]*\s+|mg\s+|cc\s+|of\s+)*(?:intra-?\s?vitreal\s+)?(?:{EYE_DRUG})", I)
_NAMED = re.compile(rf"\b(?:{EYE_DRUG}|{OTHER}|{_WAY}|number|no\.|dose|#|last|previous|prior|next|another|repeat|first|second|third|fourth|fifth|sixth|\d(?:st|nd|rd|th)|monthly|series|(?:months?|weeks?|days?|visits?|rounds?|shots?|cycles?|years?))[\s#]*(?:{_N}\s+)?$", I)      # right before the word
_THEN_DONE = re.compile(r"^[^,.;]*,\s*(?:it )?(?:was )?(?:performed|done|given|administered|tolerated|completed|without (?:any )?complication|no complication)", I)

# --- redness. The strong wordings hold wherever they stand; the weak ones only in a piece of speech that names no needle
STRONG = [rf"(?<![\w.#/])(?:{_PLUS})(?:{_GAP}(?:{_MUCH}|{_SOME}|{_PART}|{_SPOT}|{_EYE}|of)){{0,9}}\s*{_INJ}s?",                                                       # 3 plus (conjunctival) injection
          rf"(?<!sub)(?<!sub-)(?<!sub )\b(?:{_PART}|vessels?\b|pterygi\w*|pinguecul\w*|caruncle)(?:{_GAP}(?:{_PLUS}|{_MUCH}|{_PART}|{_SPOT}|{_EYE}|is|are|was|were|has|have|shows?|with|looks?|appears?|remains?|"
          rf"seems?|looking|to be|still|now|today|an?|{_SOME}|and|red|inflamed|chemotic|of|in)){{0,14}}{_GAP}{_INJ}",                                        # conjunctiva OD (is) injected
          rf"\b{_INJ}(?:{_GAP}(?:{_EYE}|{_SPOT}|{_PART}|is|are|was|of|in|at|about|only|now|today|still)){{0,9}}{_GAP}(?:{_PLUS}|{_MUCH})(?=\s*(?:$|[.,;:)]|(?:{_EYE}|{_SPOT}|{_PART}|and|with|but|cornea\w*|lids?|lens|ac|a/c|anterior|iris|vitreous|chambers?|since|no|without|for|than|as|compared|today|on|at|in|noted|which|worse|better|improved|assessment|plan)\b))",      # injection OD 3 plus
          rf"\b{_INJ}\s+(?:(?:of|in|over) (?:the )?(?:(?:right|left|{_MUCH}|{_SPOT}|{_PART})\s+)*)?(?:{_PART}|sclera|episclera|limbus|(?:conj\w* |scleral |episcleral )?vessels?\b)"]    # injected conjunctiva, injection of the sclera
_SEEN = (r"chemosis|chemotic|discharge|follic\w*|papill(?:ae|ary)\w*|redness|red|hyperemi[ac]|o?edema|tearing|watery|teary|mucus|swelling|swollen|inflamed|inflammation|photophobi[ac]|irritated|irritation|crusting")
WEAK = [rf"\b(?:same|similar|unchanged|stable)\s+{_INJ}(?:\s+{_EYE})*\s+as\b", rf"\b{_INJ}(?:\s+{_EYE})*\s+and\s+(?:pain|painful|sore\w*|burning|itch\w*|irritat\w+|light sensitiv\w+)\b", rf"\b{_INJ}(?:\s+{_EYE})*\s+(?:has )?cleared\b",
        rf"(?<![\w.#/])(?:[0-4]|{_MUCH})(?:{_GAP}(?:{_MUCH}|{_SPOT}|{_EYE})){{0,9}}\s+{_INJ}",                                                              # mild injection
        rf"\b(?:is|are|looks?|appears?|seems?|remains?|becomes?|became|still|{_SOME})\s+(?:(?:{_SOME}|{_MUCH})\s+){{0,5}}injected\b",
        rf"\b(?:{_SOME}|residual|recurrent|persistent|worsening|decreas(?:ed|ing)|improv(?:ed|ing)|resolv(?:ed|ing))\s+{_INJ}(?=.{0,80}\b(?:since|likely|viral|bacterial|allergic|on exam|conjunctivitis)\b)",
        rf"\b(?:a lot of|lots of|much|some|non-?\s?specific|chronic|violaceous)\s+{_INJ}",
        rf"\b{_INJ}\s+over the (?:lateral|medial) rect",
        rf"\binjected (?:and |or |, )?(?:light sensitive|on (?:slit lamp|exam\w*|the slit)|since)\b",
        rf"\b{_INJ}(?:\s+{_EYE})*\s+(?:has gone |went |improved |down )?from {_PLUS} to {_PLUS}",
        rf"\b{_INJ}(?:\s+{_EYE})*\s+(?:(?:does|did) not |doesn'?t )?(?:blanch\w*|much better|better than|(?:for|x|times) (?:\w+ )?(?:{_N}|\d+|five|six|seven|ten|a few|several|a|the past \w+) (?:days?|weeks?|months?)|since)\b",
        rf"\b(?:red|pink) eyes?\b[^.;]{0,60}\bwith {_INJ}",
        rf"\b{_INJ}\s+(?:around|near|adjacent to|surrounding) (?:the |a )?(?:bleb|pterygi\w*|pinguecul\w*|limbus|lesion|suture|ulcer|nodule)",                                              # the eye is injected
        rf"\b(?:{_SEEN})\s*(?:/|\band\b|\bor\b|\bwith\b)\s*(?:{_MUCH} |{_PLUS} )*{_INJ}",                                                              # red and injected
        rf"\b{_INJ}(?:\s+(?:{_EYE}|today|now|in))*\s*(?:/|,|\band\b|\bor\b|\bwith(?:out)?\b)\s*(?:{_MUCH} |{_PLUS} |some |a |no |any |watery |purulent |mucoid |mucopurulent |stringy )*(?:{_SEEN})\b",                               # injection and discharge
        rf"\b(?:less|decreas(?:ed|ing)|improv(?:ed|ing)|resolv(?:ed|ing)|residual|persistent|worsening) {_INJ}",
        rf"\b{_INJ}(?:\s+{_EYE})*(?:\s+(?:is|has|are|now|much|mostly|nearly|almost|slightly|completely|still))*\s+(?:improv(?:ed|ing)|resolv\w+|wors(?:e|ened|ening)|decreas\w+|persists?|gone|clearing|unchanged|less|noted|seen|present|likely)\b(?!\s+(?:the|her|his|vision|\w+ly)\b)"]
STRONG, WEAK = [re.compile(p, I) for p in STRONG], [re.compile(p, I) for p in WEAK]
_WORD = re.compile(r"\binj(?:ect\w*)?\b", I)


# "conjunctiva: OD clear, OS injected", "conjunctiva pink and injected": whatever stands between, unless it speaks of a needle or of getting ready for one
_CONJ = re.compile(r"\b(?:conj\w*|scler\w*)\b(?P<mid>[^.;\n]{0,45}?)\binjected\b", I)
_READY = re.compile(rf"\b(?:{EYE_DRUG}|{OTHER}|{_WAY}|(?:an|a)?esth\w*|numb\w*|displac\w*|mark\w*|prep\w*|betadine|povidone|speculum|needle|through|then|and we|we|i|was given|performed|before|after|inject\w*)\b", I)


def _conj(text: str):
    for m in _CONJ.finditer(text):
        after = text[m.end():m.end() + 200]
        if not (_READY.search(m["mid"]) or _BY.search(after) or ACT.search(re.split(r"[.;\n]", after)[0]) or re.match(rf"(?:\s+{_EYE})*\s+(?:{EYE_DRUG}|{OTHER}|\.?\d|today)", after, I)):
            yield m.end() - len("injected"), m.end()


@lru_cache(4096)
def without(text: str) -> str:
    """The text with the words blanked that surely mean redness of the eye. Same length."""
    if not _WORD.search(text):
        return text
    spans = list(_conj(text))
    for strong, rules in ((True, STRONG), (False, WEAK)):
        for rx in rules:
            for m in rx.finditer(text):
                at = next(w for w in _WORD.finditer(text, m.start(), m.end()))
                before, after, lead = text[max(0, at.start() - 200):at.start()], text[at.end():at.end() + 200], text[max(0, m.start() - 40):m.start()]
                if re.match(rf"{_N}\s+inj\w+s\b", m[0], I):
                    continue                      # "flat after 4 injections"
                piece = re.split(r"[,.;]\s", before)[-1] + " " + re.split(r"[,.;](?=\s|$)", after)[0]
                if re.search(_PLUS, m[0], I) and strong and not _OF_DRUG.search(after) and not _NAMED.search(before):
                    spans.append((m.start() if not re.match(r"\W*\binj", m[0], I) else at.start(), m.end()))      # a grade: "2 plus injection with topical brimonidine" is still redness
                    continue
                if _BY.search(after) or _NAMED.search(before) or re.match(rf"{_N}\s+inj", m[0], I) and _NAMED.search(lead) or _THEN_DONE.search(after) or re.match(rf"(?:\s+{_EYE})*\s+(?:was |were )?{_RIGHT_AFTER}", after, I):
                    continue                      # "3 conjunctival ..." or not: these are the words of a treatment
                if not strong and (WAY.search(piece) or ACT.search(piece)):
                    continue
                spans.append((m.start() if not re.match(r"\W*\binj", m[0], I) else at.start(), m.end()))
    out = list(text)
    for a, b in spans:
        for k in range(a, b):
            if out[k] not in ",.;\n":
                out[k] = " "
    return "".join(out)


@lru_cache(4096)
def within(clause: str, sent: str) -> str:
    """without() for one clause of a sentence: "OS injected" is redness when the sentence is "Conjunctiva: OD clear, OS injected"."""
    at, whole = sent.find(clause), list(sent)
    if at < 0:
        return without(clause)
    for a, b in _conj(sent):
        whole[a:b] = " " * (b - a)
    return without("".join(whole)[at:at + len(clause)])


_GRADED = re.compile(rf"(?<![\w.#/])(?:{_PLUS}|{_MUCH})(?:{_GAP}(?:{_MUCH}|{_SPOT}|{_EYE}|{_PART})){{0,5}}\s*{_INJ}", I)


def beside(text: str) -> bool:
    """Is a red eye spoken of here at all, also right beside a treatment ("sectoral injection, Eylea OD given")? Then the eyes named may belong to either."""
    return without(text) != text or bool(_GRADED.search(text))


_PLAIN = re.compile(rf"\b(?:{EYE_DRUG}|intra-?\s?vitreal)|\binject\b|\binjecting\b|\binjections\b|\b(?:i|we|just|then) injected\b|\b(?:received|completed) (?:\w+ ){{0,3}}injection\b|\binjection (?:{_EYE} )*(?:was )?(?:completed|placed|received)\b|"
                    rf"\b(?:first|second|third|\d(?:st|nd|rd|th)|repeat) injection\b[^,.;]*\btoday\b|\binjection (?:number|no\.|#)|\b(?:gave|got|give|received|did) (?:\w+ ){{0,3}}(?:shot|injection)\b", I)
_AFTER = re.compile(rf"^[\s,.;]*(?:it )?(?:was )?(?:performed|done|{_GIVEN}|administered|tolerated(?! (?:the )?(?:exam|drops|dilation|gonio\w*))|completed|no reflux|without (?:any )?complications?|no complications?(?! (?:from|of|with))|no problems?)\b", I)


def then_done(after: str) -> bool:
    """Do the words right behind a bare "injection OD" say that it was given? "Injection OD, tolerated well." """
    return bool(_AFTER.search(after))


_RED_VISIT = re.compile(rf"\b(?:{_SEEN.replace('o?edema|', '').replace('swelling|swollen|', '')}|conjunctivitis|pink eye|scleritis|episcleritis|uveitis|iritis|keratitis|blepharitis|allerg\w*|itch\w*)\b", I)


def said_today(clause: str, visit: str) -> bool:
    """"Injection OD today": enough not to question an injection that is already billed, unless something at this visit speaks of a red eye."""
    return bool(re.search(r"\binject(?:ion|ed)\b.*\b(?:today|now)\b|\b(?:today|now)\b.*\binject(?:ion|ed)\b", clause, I | re.S)) and not _RED_VISIT.search(visit)


def first(clauses) -> str | None:
    """The first of these clauses that speaks of redness."""
    return next((" ".join(c.split()) for c in clauses if without(c) != c), None)


_NO = re.compile(r"\b(?:no|without|denies|denied|negative for|free of|absent)\s+(?:\w+\s+){0,2}inject(?:ion|ed)\b", I)


def needle(text: str) -> bool:
    """Do these words plainly speak of a treatment with a needle (whenever it is, was or will be)?"""
    left = _NO.sub(" ", without(text))
    here = [m for m in re.finditer(rf"\binj(?:ect(?:ion|ed))?\b(?! sites?\b)", left, I)]
    return bool(_PLAIN.search(left) or here and (ACT.search(left) or WAY.search(left)) or any(_BY.search(left[m.end():m.end() + 200]) or re.search(rf"\b{_OF}\s*$", left[max(0, m.start() - 60):m.start()], I) for m in here))


_RIGHT_THERE = re.compile(rf"^(?:[\s,]+(?:{_EYE}|today|now|was|were|in|then|it))*[\s,.;]+(?:and )?(?:(?:the )?patient |she |he )?(?:performed|carried out|per protocol|{_GIVEN}|administered|done|completed|delivered|as planned|uneventful\w*|no reflux|without (?:any )?complications?|no complications?(?! (?:from|of|with))|"
                          r"no problems|went (?:well|fine|smoothly)|tolerated (?:well|it|without|the (?:procedure|injection)|the procedure))\b", I)


def plain(text: str) -> bool:
    """needle(), said so plainly that a bill may rest on it: a drug, the vitreous, "we injected", or a bare "injection OD" with "performed" or
    "tolerated well" right behind it. "Injection OD, dilation done" and "injection OD, abrasion 3 mm from the limbus" say no such thing."""
    if not needle(text):
        return False
    left = _NO.sub(" ", without(text))
    return bool(_PLAIN.search(left) or WAY.search(left) or any(_RIGHT_THERE.search(left[m.end():]) or _BY.search(left[m.end():m.end() + 200]) or re.search(rf"\b{_OF}\s*$", left[max(0, m.start() - 60):m.start()], I) or
                                                             re.search(r"\b(?:underwent|proceed(?:ed)? with|performed|gave|administered|did)\W+(?:the |an? |his |her )?$", left[max(0, m.start() - 40):m.start()], I) for m in _WORD.finditer(left)))


_PREPARED = re.compile(r"\b(?:betadine|povidone|speculum|consent\w*|syringe|needle|reflux|paracentesis|time ?out|sterile|prep(?:ped)?|perfused|at the (?:injection )?site|(?:post|after)(?: the)?[ -]injection|(?:iop|pressure|vision|fingers|motion)[^.;]{0,25}\bafter|did (?:great|fine|well)|"
                       r"routine injection|(?:mm|millimet\w+) from|(?:first|second|third|fourth|fifth|sixth|seventh|eighth|\d+(?:st|nd|rd|th)|(?:month|week|number) \w+) injection|pressure checked|\d\d ?(?:-| )?(?:g|gauge))\b", I)


def counted(text: str) -> bool:
    """"Month 3 injection OD", "her fourth injection": treatments are counted, redness is not."""
    return bool(re.search(r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|\d+(?:st|nd|rd|th)|(?:month|week|number) \w+) inj(?:ection)?\b", without(text), I))


_OTHER_WORK = re.compile(r"\b(?:foreign body|sutures?|photos?|photograph\w*|chemical|toxicity|epilat\w*|abscess|lacerat\w*)\b", I)      # a needle or betadine that belongs to something else


def prepared(visit: str) -> bool:
    """Is anything said at this visit that belongs to a treatment with a needle and to nothing else?"""
    return bool(_PREPARED.search(visit) and not _RED_VISIT.search(visit) and not _OTHER_WORK.search(visit))


_ELSEWHERE = re.compile(rf"\b(?:chalazi\w*|stye|botox|botulinum|retro-?\s?bulbar|peri-?\s?bulbar|sub-?\s?tenon\S*|intra-?\s?cameral\w*|intra-?\s?lesional|sub-?\s?conj\w*\b{_NO_NEEDLE}|5-?\s?fu|(?:upper|lower) lids?|eyelids?|insulin)\b", I)


# "intravitreal" alone is not enough: "intravitreal gas bubble 30 percent", "transfer for intravitreal antibiotics", "Ozurdex implant in good position"
_SHOT = re.compile(rf"\binj|\b(?:avastin|eylea|lucentis|vabysmo)|\b(?:{EYE_DRUG}|intra-?\s?vitreal)\b.*\b(?:given|administered|placed|performed|tolerated)\b", I | re.S)


def into_the_eye(text: str) -> bool:
    """needle(), and into the vitreous: not a chalazion, a lid, a block or Botox, which have codes of their own."""
    return plain(text) and bool(_SHOT.search(text)) and not (_ELSEWHERE.search(text) and not re.search(rf"\b(?:{EYE_DRUG}|intra-?\s?vitreal)", text, I))
