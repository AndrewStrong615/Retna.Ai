"""Allergies and diseases said at the visit that the chart does not hold.

The drug checks (cds.py) read the chart. "Allergic to sulfa, she had hives. Start acetazolamide." raised nothing when nobody had recorded the
allergy yet. What was said today, by anyone in the room, is added here for the checks of this visit only: the chart itself is not changed;
signing makes a task to confirm it with the patient and record it.

Only the substances below count, so "allergic to cats" does not. The words are read one after the other (no nested patterns), so the time
grows with the length of the dictation, whatever is in it."""
from __future__ import annotations

import re

from . import cds
from . import diseases as dx
from . import scribe_review as sr

I = re.I
SAME = {"pcn": "penicillin", "sulpha": "sulfa", "sulfur": "sulfa", "sulfer": "sulfa", "sulfas": "sulfa", "sulfonamide": "sulfa", "sulfonamides": "sulfa", "sulphonamide": "sulfa", "sulphonamides": "sulfa", "steroids": "steroid", "sulfites": "sulfite", "bak": "benzalkonium", "penicillins": "penicillin", "nsaids": "nsaid",
        "quinolone": "fluoroquinolone", "quinolones": "fluoroquinolone", "fluoroquinolones": "fluoroquinolone", "cephalosporins": "cephalosporin", "blockers": "blocker",
        "macrolides": "macrolide", "aminoglycosides": "aminoglycoside", "tetracyclines": "tetracycline"}
_DRUGS = {*cds.NAMES, *cds.BRANDS} - {"clear eyes"}                      # "clear eyes" is also what an exam finds
FAMILIES = {"sulfa", "penicillin", "cephalosporin", "fluoroquinolone", "macrolide", "aminoglycoside", "tetracycline", "nsaid", "beta blocker", "steroid"}
KNOWN = {*_DRUGS, *FAMILIES, *(
    "iodine betadine povidone fluorescein latex aspirin codeine morphine neomycin neosporin tetracycline doxycycline minocycline erythromycin azithromycin zithromax "
    "clindamycin vancomycin bacitracin tobramycin gentamicin prednisone prednisolone atropine cyclopentolate tropicamide phenylephrine lidocaine proparacaine "
    "tetracaine benzalkonium preservative preservatives olopatadine pataday ketotifen pilocarpine tylenol acetaminophen thimerosal adhesive sulfite gabapentin lisinopril").split()}
TWO = {k for k in KNOWN if " " in k}

_TOKEN = re.compile(r"[a-z][a-z'\u2019-]*|\d+|[,:;()/.?]", I)
_FILL = set("""to of from after with the any some a an her his my your both oral topical eye medicine medicines medication medications meds med drug drugs drop drops antibiotic
    antibiotics tape dye products product and or also like such as , : / ( ) include includes including due list namely especially are is reaction reactions hives rash anaphylaxis swelling itching severe mild
    bad just only which cause causes gives certain other all kinds pills shots""".split())
_YES = set("think maybe yes yeah yep yup yah correct right mm-hmm uh-huh sure definitely i am do she he is does have has it's that's um uh well , . oh just only to".split())
_BETWEEN = {",", "and", "/", "(", ";"}
_REACT = {"hives", "rash", "anaphylaxis", "anaphylactic", "swelling", "swell", "swells", "breathing", "breathe", "throat", "welts", "swelled", "swollen", "blister", "blisters", "stevens-johnson", "sjs"}
PERSON = r"(?:she|he|i|they|patient|pt|who|you)"

ALLERGY = re.compile(r"\b(?:allerg(?:y|ies|ic)|intoleran(?:t|ce)|(?<!corneal )(?<!contrast )(?<!light )sensitivity|anaphylactic|nkda)\b|(?<!good )(?<!great )(?<!excellent )(?<!normal )\breaction(?= to\b)|\breact(?:s|ed) (?:badly |severely )?(?=to\b)|\b(?:sjs|stevens[- ]johnson(?: syndrome)?)(?= (?:to|from|with|after)\b)"
                     rf"|\b{PERSON}(?:'s|'m| is| am| are)? (?:very |really )?sensitive(?= to\b)"
                     r"|\b(?:(?:bad|severe|adverse|terrible|awful|skin|serious|follicular|had a|has a|have a|having a) reactions?|hives|rash|anaphylaxis|broke out|breaks? out)(?= (?:in hives )?(?:to|from|with|after|when|due to)\b)", I)
_NAMED_REACTION = re.compile(r"\b([a-z][a-z-]{2,30}) ?(?::|\(|-) ?(?:anaphyla\w+|hives|rash|swelling|throat swelling|sjs|stevens)\b", I)
CANNOT = re.compile(r"\b(?:can'?t|cannot|can not) (?:take|tolerate)\b", I)
# who or what it is about starts anew here: "do not use timolol as he has asthma", "no surgery, allergic to sulfa"
ANEW = re.compile(rf"\b(?:but|except|because|since|however|though|given (?:his|her|the|their))\b|(?<!if )(?<!when )(?<!unless )\b{PERSON}(?:'s|'m)? (?:also )?(?:has|is|had|have|am|are|gets?|uses|does have)\b(?! not?\b)|\b{PERSON}(?:'s|'m) "
                  r"|\b(?:daughter|son|wife|husband|mother|mom|father|dad|sister|brother) (?:\w+ )?(?:says?|said|reports?|reported|told|thinks|states|mentions)\b", I)
NOT = re.compile(r"\b(?:no|not(?! only)|never|den(?:y|ies|ied)|without|isn'?t|aren'?t|doesn'?t|don'?t|hasn'?t|haven'?t|outgrew|ruled? out|negative for|free of|if|risks?|watch for|in case|"
                 r"contraindicated|avoid\w*|might|could|may|can(?!['\u2019])|causes?|(?:side|adverse) (?:effects?|reactions?|events?)|dangerous|dangerous|worsen\w*|screen\w*|ask\w*|evaluate\w*|test\w* for)\b", I)
KIN = re.compile(r"\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|aunt|uncle|grand\w+|cousin|friend|family|parents?|siblings?|child(?:ren)?|anyone|anybody|someone)\b", I)
NONE_AFTER = re.compile(r"^ (?:(?:was|is|has been) )?dispro\w+|^(?: (?:and|or) \w+)?[\s:-]*(?:no\b|ruled out|none|denie[sd]|negative|not |nkda|(?:are|is|was|were) (?:none|negative|not|denied|ruled))", I)
KIN_AFTER = re.compile(r"^[^,.;]*\b(?:in|for|with) (?:(?:the|her|his|my|your) )?(?:mother|mom|father|dad|sister|brother|son|daughter|family|aunt|uncle|grand\w+)\b", I)
SPEAKER = re.compile(r"^\s*(?:doctor|dr|physician|patient|technician|tech|nurse|family|interpreter|other|unknown|speaker \d+)\s*:\s*", I)
# "Daughter: Mom has heart failure": when a relative speaks, "Mom" is the patient
KIN_SPEAKS = re.compile(r"^\s*(?:(?:her|his|the|patient'?s) )?(?:daughter|son|wife|husband|mother|mom|father|dad|sister|brother|spouse|partner|family)\s*:\s*", I)
THE_PATIENT = re.compile(r"\b(?:my |our )?(?:mother|mom|mommy|father|dad|husband|wife|son|daughter|sister|brother)\b", I)
TREATED = re.compile(r"\b(?:take|taking|use|using|used|better|worse|flare\w*|spring|season\w*|help\w*)\b", I)      # "Do you use anything for the allergies?" "Pataday."
_YES_WORDS = re.compile(r"\b(?:yes|yeah|yep|yup|yah|correct|right|mm-?hmm|uh-?huh|definitely|absolutely|of course|i (?:sure |still )?(?:do|am|have|did)|afraid (?:so|i do)|unfortunately|sure (?:do|does|is|am)|(?:she|he) (?:is|does|has)|since|only (?:when|in|at|with|if)|a (?:little|touch|bit)|very (?:much|bad|mild)|always|mild|severe|i had it|i (?:take|use) \w+ for (?:it|that)|sometimes|once in a while|"
                       r"as a (?:child|kid)|years ago|for (?:\d+|many|a few|about) |times a (?:day|week))\b", I)
_NO_WORDS = re.compile(r"\b(?:no|not|nope|nah|never|none|neither|nothing|don'?t|doesn'?t|didn'?t|isn'?t|haven'?t|hasn'?t|without)\b", I)
# "You have asthma, don't you?", "Don't you have asthma?": the question itself is no denial
_TAG = re.compile(r"[,.]? *\b(?:is|does|do|has|have|are)n'?t (?:you|he|she|it|that|they)(?: right| so| correct)?\W*\?$|^(?:is|does|do|has|have|are)n'?t (?=(?:you|he|she|it|they)\b)", I)


def _yes(answer: str) -> bool:
    """A short answer that says yes, wherever the yes stands: "Okay, yes", "I sure do", "I'm afraid I do", "Only when I exercise"."""
    return len(answer) < 90 and bool(_YES_WORDS.search(answer)) and not _NO_WORDS.search(answer) and not KIN.search(re.sub(r"\bas a child\b", "", answer))


def _names(tokens: list[str], i: int) -> tuple[str, int]:
    """(the substance that starts at token i, how many tokens it takes) or ("", 0)."""
    w = tokens[i].lower().rstrip("'")
    w = SAME.get(w, w)
    pair = f"{w} {SAME.get(tokens[i + 1].lower(), tokens[i + 1].lower())}" if i + 1 < len(tokens) else ""
    pair = pair.replace("beta-blocker", "beta blocker")
    if pair in TWO:
        return pair, 2
    if w.replace("-", " ") in ("beta blocker", "beta blockers"):
        return "beta blocker", 1
    return (w, 1) if w in KNOWN else ("", 0)


# In a list of allergies an unknown item is passed over ("codeine, shellfish, sulfa"), unless it looks like the next line of the note.
_NEXT_LINE = re.compile(r"(?:diabet|hypert|glauc|catar|asthma|pain|blur|vision|itch|start|continu|follow|refill|pressure)|(?:red|dry|use|using|on|here|with|for|no|not|none|now|take|takes|taking|stop|today|has|is|he|she|we|i|will|iop|return|give|switch|add)$", I)


def _walk(text: str, extra: set = frozenset(), skip: bool = False) -> list[str]:
    """The substances of a list that starts here: "to sulfa, penicillin (hives) and codeine". Ends at the first word that is not part of a list."""
    tokens, out, i = [], [], 0
    for t in _TOKEN.findall(text[:600]):                                      # "TMP-SMX", "amoxicillin-clavulanate"
        whole = t.lower() in KNOWN or t.lower() in _FILL or t.lower() == "beta-blocker" or "-" not in t
        tokens += [t] if whole else [x for x in t.split("-") if x]
    while i < len(tokens):
        name, n = _names(tokens, i)
        w = tokens[i].lower()
        if name:
            if re.match(r"(?:(?:eye )?drops? )?(?:twice|once (?:a|daily|per)|three times|four times|every|at (?:bed|night)|daily|nightly|bid|tid|qid|qhs|taper|\d)\b", " ".join(tokens[i + n:i + n + 4]), I):
                break                               # "allergic to sulfa, timolol twice a day": the next line, not the list
            out.append(name)
            i += n
        elif w in ("conjunctivitis", "blepharitis", "dermatitis", "rhinitis") and tokens[i + 1:i + 2] and tokens[i + 1].lower() in ("to", "from") or w in _FILL or w in extra or w in _REACT:
            i += 1
        elif skip and not _NEXT_LINE.match(w) and tokens[i + 1:i + 2] and tokens[i + 1].lower() in _BETWEEN:
            i += 1
        elif skip and not _NEXT_LINE.match(w) and tokens[i + 2:i + 3] and tokens[i + 2].lower() in _BETWEEN and not _NEXT_LINE.match(tokens[i + 1]) and not _names(tokens, i + 1)[0]:
            i += 2                                                            # "bee stings"
        else:
            break
    if out and tokens[i:i + 1] and tokens[i].lower() in ("cap", "bottle"):
        out.pop()
    return out


def _denied(before: str, after: str, cue: str = "") -> bool:
    """Is what stands between these words denied, somebody else's, or only talked about?"""
    before, after = before[-400:], after[:200]          # one endless sentence must not make this slow
    start = max((m.end() for m in ANEW.finditer(before)), default=0)
    own = "" if cue.lower() == "allergic" and re.match(r"\s*to\b", after) and re.search(r"[,;]\s*(?:also )?$", before) else before[start:]
    return bool(NOT.search(own) or KIN.search(own) or NONE_AFTER.match(after) or KIN_AFTER.match(after))


def _statements(text: str):
    """(sentence, what it answers, whose relative was just spoken of: see _relative). A question alone states nothing; with "yes" after it, it does."""
    spans = [text[a:b].strip() for a, b in sr.sentences(text)]
    patient = [bool(re.match(r"\s*(?:patient|pt)\s*:", text[text.rfind("\n", 0, a + 1) + 1:a + 40], I)) for a, _ in sr.sentences(text)]
    for i, ((a0, _), x) in enumerate(zip(sr.sentences(text), spans)):
        kin = KIN_SPEAKS.match(x)
        if kin and any(not re.search(r"\b(?:has|have|had|is|was|he|she|i|we|gets?|uses)\b", x[kin.end():a], I) for _, a, _ in dx.body(x)):
            spans[i] = "Mother has " + x[kin.end():].replace(",", " and")     # "Mother: asthma, glaucoma." is the family history, not somebody speaking
            continue
        if KIN_SPEAKS.match(text[text.rfind("\n", 0, a0 + 1) + 1:a0 + 40].lstrip()):      # a relative speaks, up to the end of the line: "I" is not the patient
            x = THE_PATIENT.sub("the patient", re.sub(r"\bI (?=have\b|had\b|am\b|use\b)", "the relative ", x[kin.end() if kin else 0:]))
        spans[i] = _TAG.sub(lambda m: "?" if m[0].endswith("?") else "", SPEAKER.sub("", x))
    spans = [x.strip() for x in spans]
    for i, sent in enumerate(spans):
        ctx = (patient[i], " ".join(spans[max(0, i - 4):i]))
        if not sent.endswith("?"):
            asked = [q for q in spans[max(0, i - 3):i] if q.endswith("?")]    # "Any allergies to medication?" "Yes." "Which one?" "Penicillin."
            if len(asked) == 2 and asked[1] == spans[i - 1] and re.match(r"(?:which|what|to what)\b", asked[1], I) and _yes(spans[i - 2]):
                yield sent, asked[0], ctx
            else:
                yield sent, spans[i - 1] if i and spans[i - 1].endswith("?") else spans[i - 2] if i > 1 and spans[i - 2].endswith("?") and len(spans[i - 1]) < 25 and _yes(spans[i - 1]) else "", ctx
            continue
        answer = spans[i + 1] if i + 1 < len(spans) else ""
        # "How is your asthma?" says they have it, unless the answer is no; "Are your angles narrow?" says nothing yet
        theirs = any(re.search(r"\byour (?:\w+ )?$", sent[:a], I) and not re.search(r"\b(?:slow|low|narrow|closed|failing)\b", sent[a:b], I) for _, a, b in dx.body(sent))
        if theirs and not re.match(r"\W*(?:no\b|i (?:don'?t|do not|never|didn'?t)\b)", answer, I) or _yes(answer) and not NOT.search(sent) and not KIN.search(sent):
            yield sent, "", ctx


_WHO = re.compile(r"\b(?:(he|his|him)|(she|her|hers)|(i|my|me|we|you|your|patient|pt))\b", I)
_THEIR_KIN = re.compile(r"\b(?:my|your) (?:\w+ )?(?:(husband|father|dad|brother|son|uncle|grandfather|grandpa|grandson|boyfriend)|(wife|mother|mom|mum|sister|daughter|aunt|grandmother|grandma|granddaughter|girlfriend)|(partner|spouse|cousin|friend|child|twin|roommate|neighbou?r))\b", I)
# "Here with his daughter. She reports a history of asthma.": she tells it, the patient has it
_TELLS = re.compile(r",? (?:also |just |now |still |then |clearly )*(?:reports?|reported|says?|said|states?|stated|confirms?|confirmed|mentions?|mentioned|tells?|told|adds?|added|notes?|noted|explains?|explained|writes?|wrote|finds?|found|diagnosed|gives?|gave|describes?|described|translates?|thinks|believes)\b", I)
_HIS_WIFE = re.compile(r"\bhis (?:\w+ )?(?:wife|mother|mom|sister|daughter|aunt|grandmother|girlfriend)\b", I)
_HER_HUSBAND = re.compile(r"\bher (?:\w+ )?(?:husband|father|dad|brother|son|uncle|grandfather|boyfriend)\b", I)


def _relative(sent: str, at: int, ctx: tuple[bool, str]) -> bool:
    """Is what stands at sent[at] said of "he" or "she", and is that probably a relative? "How is your husband?" "He's back in hospital with his heart
    failure." "His wife has glaucoma too. She has asthma." Nobody can be sure (a daughter may be answering for her mother), so it is never dropped:
    it becomes a quiet line instead of a stop."""
    speaks, before = ctx
    who = [m for m in _WHO.finditer(sent[:at]) if not _HIS_WIFE.match(sent, m.start()) and not _HER_HUSBAND.match(sent, m.start())]
    if not who or who[-1][3] or _TELLS.match(sent, who[-1].end()):
        return False
    he, words = bool(who[-1][1]), f"{before} {sent[:who[-1].start()]}"
    if speaks:                                            # the patient says "I" of themselves
        return any(k[3] or bool(k[1]) == he for k in _THEIR_KIN.finditer(words))
    return bool((_HER_HUSBAND if he else _HIS_WIFE).search(words))


def _quote(words: str) -> str:
    words = " ".join(words.split())
    return words if len(words) <= 160 else words[:157] + "..."


def allergies(text: str) -> list[dict]:
    """[{substance, quote}], each substance once, in the order said."""
    out: dict[str, tuple[str, bool]] = {}

    def heard(names, words):
        for n in names:
            kin = _relative(sent, (re.search(rf"\b{re.escape(n)}", sent, I) or re.search("$", sent)).start(), ctx)
            if n not in out or out[n][1] and not kin:
                out[n] = (_quote(words), kin)

    for sent, question, ctx in _statements(re.sub(r"-(?=allergic\b)", " ", text, flags=I)):          # "sulfa-allergic"
        if question and ALLERGY.search(question) and not KIN.search(question) and not TREATED.search(question):        # "Any allergies?" "Yeah, sulfa."
            heard(_walk(sent, _YES, True), f"{question} {sent}")
        for m in ALLERGY.finditer(sent):
            before, after = sent[max(0, m.start() - 400):m.start()], sent[m.end():m.end() + 600]
            if m[0].lower() == "nkda" or _denied(before, after, m[0]):
                exc = re.search(r"\b(?:except|other than|besides|apart from)\b(?: for| to)?", after, I)
                if exc:                                                               # "no known allergies except sulfa"
                    heard(_walk(after[exc.end():]), sent[max(0, m.start() - 40):])
                continue
            told = sent[max(0, m.start() - 60):]
            if not re.match(r"\s*(?:,|(?:and|or|for|(?:eye )?drops?|pills?)\b)", after):      # "itching from allergies, ketotifen twice a day" is the treatment
                heard(_walk(after, skip=bool(re.match(r"\s*(?:to\b|:|includ)", after))), told)
            if re.match(r"allerg(?:y|ies)|sensitivity|intolerance", m[0], I) or m[0].lower() == "allergic" and not re.match(r" (?:to|conjunctiv|react|rhin|bleph|derm|response|disease|shiner|eye|kerat|\w*itis)", after, I) and not re.match(r"\s*(?:eye )?(?:drops?|pills?)\b", after, I):         # "a sulfa allergy", "penicillin and sulfa allergies"
                words = _TOKEN.findall(before[-120:])
                names, i = [], len(words) - 1
                if i > 0 and _names(words, i - 1)[1] == 2:                    # "beta blocker allergy"
                    names, i = [_names(words, i - 1)[0]], i - 2
                while i >= 0 and (words[i].lower() in ("and", "or", "/", "drug", "eye") or _names(words, i)[0]):
                    names += [_names(words, i)[0]] if _names(words, i)[0] else []
                    i -= 1
                heard(names[::-1], told)
        for m in CANNOT.finditer(sent):
            if not KIN.search(sent[max(0, m.start() - 400):m.start()]) and re.match(r"\s+(?:[\w-]+ ?){1,4}(?:[.,;]|$)", sent[m.end():m.end() + 80]):      # not "... for a week before surgery"
                heard(_walk(sent[m.end():m.end() + 600]), sent[max(0, m.start() - 60):])
        for m in _NAMED_REACTION.finditer(sent):                              # "Sulfa: anaphylaxis"
            words = _TOKEN.findall(m[1])
            name = _names(words, len(words) - 1)[0]
            if name and not _denied(sent[max(0, m.start() - 400):m.start()], ""):
                heard([name], sent[max(0, m.start() - 60):])
        for m in re.finditer(r"\b(?:took|take|used?|after|on|with) ([a-z][a-z-]+)\b[^.;]{0,30}\b(?:face|throat|lips?|tongue)\b[^.;]{0,15}\b(?:swell\w*|swollen|clos\w+)", sent, I):
            if _names([m[1]], 0)[0] and not _denied(sent[max(0, m.start() - 400):m.start()], "") and not KIN.search(m[0]):      # "I took Septra and my face swelled up"
                heard([_names([m[1]], 0)[0]], sent[max(0, m.start() - 60):])
        # "penicillin gave her hives", "sulfa makes her break out"
        for m in re.finditer(r"\b(?:gave|gives|give|caused|causes|makes|made|makes?)\b", sent, I):
            near = _TOKEN.findall(sent[m.end():m.end() + 80])[:8]
            if _REACT & {w.lower() for w in near} or re.search(r"\b(?:breaks? out|swell(?:ed|s)?)\b", sent[m.end():m.end() + 80], I):
                words = _TOKEN.findall(sent[max(0, m.start() - 40):m.start()])
                name = _names(words, len(words) - 1)[0] if words else ""
                if name and not _denied(sent[max(0, m.start() - 400):m.start()], "") and not KIN.search(sent[m.end():m.end() + 30]):
                    heard([name], sent[max(0, m.start() - 60):])
    return [{"substance": n, "quote": q, **({"kin": True} if kin else {})} for n, (q, kin) in out.items()]


# The diseases that count when they are said, how a reminder names them, and why the technician should record them. No reminder ("") for
# what passes (a pregnancy on the problem list would warn long after the birth) nor for the eye itself (the visit's own diagnosis does that).
SPOKEN = {
    "lung": ("asthma or COPD", "it matters for beta blocker drops"),
    "heart": ("slow heartbeat, heart block or heart failure", "it matters for beta blocker drops"),
    "kidney": ("severe kidney disease", "it matters for acetazolamide and methazolamide"),
    "kidney, unstaged": ("kidney disease", "its stage matters for acetazolamide and methazolamide"),
    "liver": ("severe liver disease", "it matters for acetazolamide and methazolamide"),
    "adrenal": ("adrenal insufficiency", "it matters for acetazolamide and methazolamide"),
    "myasthenia": ("myasthenia gravis", "it matters for beta blocker drops and some antibiotic tablets"),
    "salts": ("low sodium or potassium", ""), "pregnancy": ("pregnancy", ""),
    "infected cornea": ("herpes, fungal or similar infection of the cornea", ""), "narrow angle": ("narrow angle", ""), "narrow angle, eased": ("narrow angle, opened", ""),
    "infected eye": ("an infection in or around the eye", ""), "inflamed eye": ("inflammation inside the eye", ""),
    "infected eye, eased": ("an earlier infection in or around the eye", ""), "inflamed eye, eased": ("earlier or quiet inflammation inside the eye", ""),
    "corneal ulcer": ("an infected corneal ulcer", ""), "torn capsule": ("no intact posterior lens capsule", ""),
}
# Before every injection somebody talks about infection: "risk of endophthalmitis", "call for any sign of infection". These words, in front of the disease
# or in its own part of the sentence, say that it is only talked about.
_INJECTED = r"injection|shot|" + "|".join(n for n, x in sorted(cds.NAMES.items()) if any("into the eye" in cds.DRUGS[i].risks for i in x))
_ADVICE = re.compile(r"\b(?:risks?|consent\w*|parq|precautions?|warn\w*|signs? of|signs? and|symptoms? of|prevent\w*|prophyla\w+|avoid\w*|complications?|such as|including|includ\w+|danger\w*|hand-?outs?|leaflets?|instructions?|reduc\w+|lower\w*|minimi[sz]\w+|against|"
                     r"rare(?:ly)?|chances?|(?:in|out of) (?:\w+ ){0,2}(?:hundred|thousand)|\d in \d[\d,]*|fear\w*|until proven|gone over with|in case|unless|benefits?|alternatives?|counsel\w*|educat\w+|return (?:if|for|with|precautions?|immediately)|call (?:if|for|us|me|with|immediately)|watch(?:ing)? (?:out )?for|infections? like|understands?|aware)\b", I)
# Weaker ones: "discussed iritis" is talk, "Iritis left eye, discussed with the patient" is a finding (its own part names the eye).
_TALK = re.compile(r"\b(?:discuss\w*|explain\w*|review\w*|worr\w+|could|can|may|might|would|if|ask\w*|talked|went over|main concern|mentioned)\b", I)
_FALSE_ALARM = re.compile(r"^\W*(?:was |is |has been )?(?:thought unlikely|less likely|felt to be unlikely)\b", I)


def _only_talk(sent: str, a: int, b: int) -> bool:
    """Is an infection or inflammation of the eye at sent[a:b] only part of a consent talk or of advice?"""
    before, after = sent[max(0, a - 400):a], sent[b:b + 300]
    own = re.split(r"[,;:]", before)[-1] + sent[a:b] + re.split(r"[,;]", after)[0]
    if _ADVICE.search(before) or _ADVICE.search(own) or _TALK.search(own) or _FALSE_ALARM.match(after):
        return True
    return not dx.sides(own) and bool(_TALK.search(before) or _ADVICE.search(after) or _TALK.search(after))


# Where a new statement begins inside a sentence: "not on timolol because of asthma", "no pain, history of COPD", "no known allergies past
# medical history asthma". Before "history of" stands no "no", else it is the denial itself.
_STARTS = re.compile(rf";|\b(?:due to|because|secondary to|but|except(?: for)?|other than|apart from|besides|since|however|though|although|positive for|diagnosed with|(?:past )?medical history|pmh|it(?:'s| is)|which includes|and (?:has|had|reports?|uses|takes))\b(?! (?:not|no)\b)|\bhistory of\b|"
                     r"(?<!if )(?<!when )(?<!unless )\b(?:she|he|i|they|patient|pt|you|the patient)(?:'s|'ve)? (?:also |now |already |then |still |both |himself |herself |myself )*(?:reports?|has|is|had|have|does have|do have|am|are|gets?|uses)\b(?! not?\b)", I)
_DENIES = re.compile(r"\b(?:no|not(?! only)|never|den(?:y|ies|ied|ying)|without|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|hasn'?t|haven'?t|wasn'?t|cannot|can'?t|ruled out|excluded|neg(?:ative)? for|free of|nor|neither|absence of|rather than|instead of|misdiagnosed with|outgr[eo]w\w*)\b", I)
# a "no" that is about something else: "no improvement of the ulcer", "not well controlled asthma", "no inhaler for COPD"
_OTHER_NO = re.compile(r"\b(?:no|not|never|without|isn'?t|hasn'?t|doesn'?t|don'?t)\b (?:[\w-]+ ){0,2}?(?:improve\w*|change|better|well|controlled|heal\w*|resolv\w*|inhalers?|oxygen|o2|hospitali\w+|admi\w+|flares?|exacerbations?|increase\w*|worse\w*|compliant|takes?|taking|use|using|wearing|treatment|meds?|medications?)\b(?! or\b| nor\b|/)", I)
_ABOUT = re.compile(r"\b(?:if|unless|in case|risks?|watch(?:ing)? for|call(?: us| me)? (?:for|if)|contraindicat\w+|avoid\w*(?: \w+){0,2} (?:in|with|if)|(?:use|using|give|take|taking) (?:it|this|that|them) (?:with|in)|"
                    r"(?:can|could|may|might) (?:cause|lead|trigger|worsen|make|reactivate|develop|slow|lower|get|become|result)|should (?:he|she|they|you)|causes?|leads? to|(?:side|adverse) (?:effects?|reactions?|events?)|dangerous|(?:problems?|issues?|bad) (?:in|with|for)|off limits|worsens?|(?:signs?|symptoms?) of|precautions?|works? (?:in|at|for|with)|"
                    r"(?:screen\w*|test\w*|check\w*)(?: me| him| her| you)? for|(?:ask\w*|know|specifically|inquir\w+|worry) (?:about|if|whether)|counsel\w*|warn(?:ed|ing)?|(?:discussed|advised|explained|reviewed|went over|talked about)|(?:people|patients|persons|those|someone|anyone|anybody) with|(?:people|patients|persons|those) who|to (?:prevent|avoid|exclude|rule out)|"
                    r"never (?:been )?(?:told|diagnosed))\b", I)
_ABOUT_AFTER = re.compile(r"^[^,.;]*\b(?:is|are|as) (?:an? |the )?(?:possible |known |rare |common )?(?:side effects?|risks?|reasons?)\b|^\W+was a misdiagnosis|^\W*(?:nurse|questionnaire|study|foundation|van)\b|^[^.;]* (?:was|were) (?:mentioned|discussed|reviewed|explained)\b", I)
_WITH_THEM = re.compile(r"\b(?:here|comes?|came|lives?|living|accompanied|brought(?: in)?|seen|in|today) (?:with|by) (?:(?:his|her|the|their|a) )?\w+|\bgrand\w+ of (?=\w+)", I)
_KIN = re.compile(r"\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|aunt|uncle|grand\w+|cousin|friend|parents?|siblings?|child(?:ren)?|kids?|anyone|roommate|neighbou?r|partner|boyfriend|"
                  r"girlfriend|boss|coworker|cat|dog|nurse|fetus|baby|family (?:history|hx) of|fam hx of|fhx?(?: of)?|the relative|(?:mom|dad|mother|father)'?s side)\b(?!'?s? (?:says?|said|reports?|reported|told|thinks|states|mentions)\b)", I)
_ABSENT = r"(?:no|none|neither|denie[sd]|neg(?:ative)?|absent|unlikely|excluded|ruled out|not (?:present|seen|found|noted|suspected))"
_AFTER = re.compile(rf"^(?:\W+(?:and|or)\W+\w+(?: \w+)?)?\W*(?:(?:is|was|are|were|has been|have been|had been) )?(?:(?:considered|suspected) (?:and|but) )?{_ABSENT}\W*(?:$|[,;.)]|\b(?:by|today|on|at|in|with|present)\b)|^ (?:work-?up|tests?|testing|screen\w*|evaluation) (?:was |is |were )?{_ABSENT}|^ no (?:[\w-]+ ){{1,3}}no\b|^ ?\([-\u2212]\)", I)
_LIST_AFTER = re.compile(rf"^([^.;:]{{0,80}}?)(?:(?::|,? (?:is|are|were|was)?(?: all)?) *{_ABSENT}\W*(?:$|[,;.)]|\b(?:by|today)\b)|:? (?:none|neither) (?:of (?:them|these|those|that)|present)|,? (?:and|but) (?:she|he|they|patient|pt) denies (?:all|any|both|each|them)\b)", I)
_KIN_HAS_IT = re.compile(r"^[^,.;]*\b(?:in|on) (?:(?:the|her|his|my|your) )?(?:\w+ side|mother|mom|father|dad|sister|brother|son|daughter|family|aunt|uncle|grand\w+)\b|^\W*runs in", I)
_UNSURE = re.compile(r"\b(?:consider\w*|possib\w+|rule out|r/o|work-?up|suspect\w*|concern\w* for|question of|evaluate for|questionable|maybe)\b", I)
_BARE_ITEM = re.compile(r"(?:[\w -]{0,40}\b(?:or|nor|and))?\s*(?:(?:or|nor|and|any|a|known|active|prior|chronic|severe) )*(?!on\b|has\b|had\b|with\b|positive\b|s/p\b|stable\b)(?:[\w-]+ )?$", I)


_NO_HISTORY = re.compile(rf"(?:{_DENIES.pattern}|\b(?:family|fam|paternal|maternal)\b)(?: (?:any|a|an|known|past|prior|previous|personal|family|or|and|significant|relevant|have|has|having|give|report|definite|strong|such))*\W*$", I)


def _begins(before: str) -> int:
    """Where the statement that holds the disease begins."""
    return max((m.end() for m in _STARTS.finditer(before) if "history" not in m[0].lower() or not _NO_HISTORY.search(before[:m.start()])), default=0)


def _not_theirs(sent: str, a: int, b: int) -> bool:
    """Is the disease named at sent[a:b] denied, somebody else's, or only talked about? A "no" holds inside its own part between commas; across
    commas only while a plain list goes on ("Denies asthma, COPD, or heart failure"). When unsure the answer is no: a warning too many is one press."""
    before, after = sent[max(0, a - 400):a], sent[b:b + 200]
    if _AFTER.match(after) or _KIN_HAS_IT.match(after) or _ABOUT_AFTER.match(after):
        return True
    rest = _LIST_AFTER.match(after)                                           # "Asthma, COPD, heart block: no"
    if rest and all(dx.body(x) or not x.strip() for x in re.split(r",|/|\band\b|\bor\b", rest[1])):
        return True
    before = _WITH_THEM.sub(" ", re.sub(r",\s*(?=who\b)", " ", before))
    start = _begins(before)
    if re.search(r"\b(?:never (?:been )?(?:told|diagnosed)|outgr[eo]w\w*|thought|doubt)\b[^,;]*$", before[:start], I):
        return True
    parts = [_OTHER_NO.sub(" ", x) for x in re.split("[,:]", before[start:])]
    own = parts[-1]
    if _ABOUT.search(before[start:]) and not re.search(r"\b(?:his|her|my|your) (?:\w+ )?$", own, I) or _KIN.search(own):
        return True
    if re.search(r"\b(?:his|her|my|your) (?:\w+ )?$", own, I):                # "no change in her COPD"
        return bool(re.search(r"\boutgr[eo]w", own, I))
    if _DENIES.search(own):
        return not dx._HAS_IT.match(after) or bool(re.search(r"\bhistory\b|angle", own + sent[a:b], I))
    # a list that began with "no" in an earlier part, or a family history
    item = _BARE_ITEM.fullmatch(own) and not re.match(r"\s*(?:is|on|since|stable|controlled|uses|for|x)\b", after, I)
    more = bool(re.search(r"\b(?:or|nor)\b|^\s*and\b", own, I) or re.search(r"^[^;.]{0,80}\b(?:or|nor)\b", after))
    for n in range(len(parts) - 2, -1, -1):
        if not item or any(len(x.split()) > 5 for x in parts[n + 1:]):
            return False
        if re.search(r"\b(?:(?:family (?:history|hx)|fam hx|fhx?) *(?:[:,]|of\b|is\b|for\b|with\b|include|positive|significant)|\w+'?s side)", ",".join(parts[n:]) if ":" in before[start:] else parts[n], I):
            return True
        no = _DENIES.search(parts[n])
        if no:
            ended = re.search(r"\b(?:or|nor)\b", ",".join(parts[n:-1])[no.end():], I)
            return no[0].lower() != "without" and not (ended and not more) and bool(more or dx.body(parts[n]) or no[0].lower().startswith(("den", "neg")))
    return False


def lungs(text: str) -> str:
    """The words that say the patient has asthma or COPD, or ""."""
    return diseases(text).get("lung", ("", None))[0]


_PREGNANCY_NOW = re.compile(r"^\W*(?:now |at |of |is )?(?:about )?(?:\d|(?:week|in week|first|second|third|confirmed|positive|1st|2nd|3rd)\b)", I)


def diseases(text: str, kin: dict | None = None) -> dict[str, tuple[str, str | None]]:
    """{group: (the words, the one eye they name or None)}: diseases of diseases.DISEASES the patient is said to have.
    `kin` receives {group: the words} for those that are probably a relative's (_relative)."""
    out: dict[str, tuple[str, str | None]] = {}
    last, missed = "", {}
    for sent, _, ctx in _statements(text):
        everywhere = dx.sides(sent)
        if missed and re.match(r"\W*(?:me,? too|so do i|same (?:here|with me)|i (?:have|had|got) it,? (?:too|as well))\b", sent, I):       # "My father had heart failure. I got it as well."
            out.update({g: v for g, v in missed.items() if g not in out})
        missed = {}
        # "My mother has glaucoma. She also has asthma.", "My dad passed last month. He had heart failure."
        hers = bool(re.match(r"(?:she|he) also\b", sent, I) and _KIN.search(last) or re.match(r"(?:she|he)\b", sent, I) and re.match(rf"(?:\w+, )?my (?:\w+ )?{dx.KIN}\b", last, I)) and not re.search(r"\bI(?:'ve)? (?:also )?(?:have|had|got)\b", sent)
        last = sent
        for group, a, b in dx.named(sent, told=True):
            if group not in SPOKEN and not group.startswith("kidney") or out.get(group, ("", "OD"))[1] is None:      # said before, of either eye
                continue
            before = sent[max(0, a - 40):a]
            if group == "pregnancy" and (re.search(r"\b(?:get|gets|getting|become|becomes|becoming|were|(?<!out she )(?<!out i )was)\W+$|\b(?:if|when|before|unless) (?:you|she|they|i)(?:'re| are| is|'s)?\W+$", before, I) or re.match(r"\W+(?:last|before|\w+ (?:years?|months) ago|in \d{4})\b", sent[b:], I) or re.search(r"\bbeen\W+$", before, I) and not re.match(r"\W+(?:for|since)\b", sent[b:])
                                         or sent[a:b].lower() == "pregnancy" and not _PREGNANCY_NOW.match(sent[b:])):
                continue                                                      # "do not get pregnant on this", "been pregnant twice", "during her pregnancy"
            if group == "narrow angle" and re.match(r"\W+(?:risk|symptoms?|(?:warning )?signs?|precautions?)\b", sent[b:], I) or group == "kidney" and re.search(r"\boff\W+$", before, I):
                continue
            if hers or _not_theirs(sent, a, b) or group in dx.INTO_THE_EYE | {"corneal ulcer"} and _only_talk(sent, a, b):
                if group in SPOKEN and _KIN.search(sent[:a]):
                    missed[group] = (_quote(f"{sent} (the patient has it too)"), None)
                    if re.search(r"^[^.;]*\b(?:so do i|me,? too|(?:and|as) i do,? too|and i(?: do)? (?:too|as well)|i have it (?:too|as well))\b", sent[b:], I):       # "My husband has asthma and so do I."
                        out.setdefault(group, missed[group])
                continue
            if _relative(sent, a, ctx):
                if kin is not None:
                    kin.setdefault(group, _quote(sent[max(0, a - 60):]))
                continue
            if group in ("infected eye", "inflamed eye") and re.search(r"\b(?:had|got) (?:\w+ ){0,3}$", sent[:a], I) and re.match(r"\s+(?:after|from|with|to) (?:the |her |his |an? |last )*(?:%s)\b" % _INJECTED, sent[b:], I) and not re.search(r"\b(?:still|now|persist\w*|ongoing|week|days?)\b", sent[b:], I):
                group += ", eased"                                            # "She had uveitis after Eylea": the reaction to a drug of the past
            eye = None
            if dx.DISEASES[group][3]:
                left, right = re.split(r"[,;]|\band\b", sent[:a])[-1], re.split(r"[,;]|\band\b", sent[b:])[0]
                own = left + sent[a:b] + right
                bare = {x.lower() for x in re.findall(r"(?<!that's )(?<!all )\b(right|left)\b(?! now\b| away\b| (?:eye|cornea|angle)s?\b)", own, I)}      # "the right shows a dendrite"
                at_it = re.search(r"(?:^|[:;,]\s*|\b(?:an?|exam|shows|has) )(right|left)(?:\s*:)?\s+(?:\w+ )?$", sent[:a], I)      # "Right preseptal cellulitis", "right stye", "Right: conjunctivitis"
                bare |= {at_it[1].lower()} if at_it else set()
                if at_it and not dx.sides(own):
                    own = f"the {at_it[1]} {own}"
                earlier = re.split("[,;]", sent[:a])
                if not dx.sides(own) and len(earlier) > 1 and dx.sides(earlier[-2]) and dx._JUST_AN_EYE.fullmatch(earlier[-2]) and not dx._JUST_AN_EYE.fullmatch((re.split("[,;]", sent[b:]) + [""])[1]):
                    own = earlier[-2] + own                                   # "Right eye, viral conjunctivitis, and left eye clean"
                eye = "".join(dx.sides(own)) or ("" if len(bare) > 1 or bare and not re.search(r"\bthe (?:right|left)\b", own, I) else "OD" if "right" in bare else "OS" if bare else "".join(everywhere))
            eye = eye if eye in ("OD", "OS") else None
            if group in out:
                out[group] = (out[group][0], eye if eye == out[group][1] else None)
            else:
                out[group] = (_quote(sent[max(0, a - 60):]), eye)
    if len([g for g in out if g.startswith("kidney")]) > 1:
        out.pop("kidney, unstaged", None)
    if "narrow angle" in out:
        words, eye = out["narrow angle"]
        if (_UNSURE.search(words) or re.search(r"\b(?:prior|old|outside|previous) notes?\b", text, I)) and re.search(r"\bgonio\w*[^.;]*\bopen\b|\bopen angles?\b|\bangles? (?:are |is )?(?:wide )?open\b", text, I):
            del out["narrow angle"]                                           # "referred for possible narrow angles; gonio shows open angles"
        done = dx.opened(text, told=True)                                     # an iridotomy told in another sentence
        if done is not None and "narrow angle" in out:
            still = ({eye} if eye else {"OD", "OS"}) - (done or {"OD", "OS"})
            if still != ({eye} if eye else {"OD", "OS"}):
                del out["narrow angle"]
                out["narrow angle, eased"] = (words, None if len(done) != 1 else min(done))
                if still:
                    out["narrow angle"] = (words, min(still))
    return {g: v for g, v in out.items() if g in SPOKEN}


_ID = {"lung": "saidlungs", "infected eye": "saideyeinf", "infected eye, eased": "saideyeinfo", "inflamed eye": "saideyeflam", "inflamed eye, eased": "saideyeflamo", "corneal ulcer": "saidulcer", "torn capsule": "saidcapsule"}      # cds._rid keeps 12 letters
_LEVEL = {"": 0, "info": 1, "stop": 2}


def _covered(said: str, chart: list[dict], quote: str = "") -> bool:
    """Does the chart already warn as much, about every drug, as this allergy would? Tobramycin on the chart does not cover "allergic to
    Tobradex", penicillin does not cover "allergic to Keflex", and "Cipro (nausea)" does not cover "Cipro gave her hives"."""
    real = bool(quote and _REACT & {w.lower() for w in _TOKEN.findall(quote)})
    level = lambda d, a: _LEVEL[cds.allergy_match(d, a["substance"], a.get("reaction") if real else None, a.get("severity"))[0]]  # noqa: E731
    for d in {*([] if said in FAMILIES else [said]), *_DRUGS}:
        want = _LEVEL[cds.allergy_match(d, said)[0]]
        if want and max((level(d, a) for a in chart), default=0) < want:
            return False
    return True


def _holds(p: dict, group: str, eye: str | None, words: str = "") -> bool:
    """Does this line of the problem list already say what was said? A line that says it more exactly (the kidney's stage, an iridotomy) does."""
    here = dx.groups(p)
    if group == "kidney, unstaged":
        return any(g.startswith("kidney") for g in here)
    return (group in here or group.endswith(" eye, eased") and group.removesuffix(", eased") in here or group == "narrow angle" and "narrow angle, eased" in here and not re.search(r"\b(?:again|recurr\w+|closed|occluded|acute)\b", words, I)) and (not dx.DISEASES[group][3] or eye is None or eye in dx.eyes(p))


def not_on_chart(lists: dict, text: str) -> tuple[list[dict], list[dict]]:
    """(allergies, problems) said today and not covered by the chart, shaped like its records for cds.alerts."""
    new = [{"allergy_id": "said" + a["substance"].replace(" ", ""), "reaction": None, "severity": None, "said": a["quote"], "substance": a["substance"], "kin": a.get("kin")}
           for a in allergies(text) if not _covered(a["substance"], lists["allergies"], a["quote"])]
    found, kin = [], {}
    own = diseases(text, kin)
    for group, (words, eye) in [*own.items(), *((g, (w, None)) for g, w in kin.items() if g in SPOKEN and g not in own and g not in dx.INTO_THE_EYE)]:
        if not any(_holds(p, group, eye, words) for p in lists["problems"]):
            name, why = SPOKEN[group]
            found.append({"problem_id": _ID.get(group) or "said" + re.sub(r"\W", "", group), "code": None, "group": group, "description": name, "eye": eye,
                          "status": "active", "said": words, "why": "" if _UNSURE.search(words) or group not in own else why, "kin": group not in own})
    return new, found


ALLERGY_TASK, DISEASE_TASK = "Allergy mentioned, not on the chart: ", "Mentioned, not on the problem list: "


def reminders(new_allergies: list[dict], new_problems: list[dict]) -> list[tuple[str, str, str]]:
    """[(title, the words, what the technician should do)] for what not_on_chart found."""
    return [*((ALLERGY_TASK + a["substance"], a["said"], "record it on the chart (with the reaction)") for a in new_allergies if not a.get("kin")),
            *((DISEASE_TASK + p["description"], p["said"], f"add it to the problem list ({p['why']})") for p in new_problems if p["why"])]


def recorded(title: str, lists: dict) -> bool:
    """Is what this reminder asks for on the chart now?"""
    if title.startswith(ALLERGY_TASK):
        return _covered(title.removeprefix(ALLERGY_TASK), lists["allergies"])
    return any(title == DISEASE_TASK + name and any(_holds(p, group, None) or group == "kidney" and _holds(p, "kidney, unstaged", None) for p in lists["problems"]) for group, (name, _) in SPOKEN.items())


def alerts(lists: dict, text: str, meds: list[dict]) -> list[dict]:
    """cds.alerts for the chart and for what was said today."""
    al, pr = not_on_chart(lists, text)
    return cds.alerts(lists["allergies"] + al, lists["problems"] + pr, meds)
