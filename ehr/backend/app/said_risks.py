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
SAME = {"pcn": "penicillin", "sulpha": "sulfa", "sulfas": "sulfa", "sulfonamide": "sulfa", "sulfonamides": "sulfa", "sulphonamide": "sulfa", "sulphonamides": "sulfa", "steroids": "steroid", "sulfites": "sulfite", "bak": "benzalkonium", "penicillins": "penicillin", "nsaids": "nsaid",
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
    antibiotics tape dye products product and or also like such as , : / ( ) include includes including are is reaction reactions hives rash anaphylaxis swelling itching severe mild
    bad just only which cause causes gives certain other all kinds pills shots""".split())
_YES = set("yes yeah yep yup yah correct right mm-hmm uh-huh sure definitely i am do she he is does have has it's that's um uh well , . oh just only to".split())
_REACT = {"hives", "rash", "anaphylaxis", "anaphylactic", "swelling", "swell", "swells", "breathing", "breathe", "throat", "welts", "swelled", "swollen"}
PERSON = r"(?:she|he|i|they|patient|pt|who|you)"

ALLERGY = re.compile(r"\b(?:allerg(?:y|ies|ic)|intoleran(?:t|ce)|(?<!corneal )(?<!contrast )(?<!light )sensitivity|anaphylactic|nkda)\b"
                     rf"|\b{PERSON}(?:'s|'m| is| am| are)? (?:very |really )?sensitive(?= to\b)"
                     r"|\b(?:(?:bad|severe|adverse|terrible|awful|skin|serious|had a|has a|have a|having a) reactions?|hives|rash|anaphylaxis|broke out|breaks? out)(?= (?:in hives )?(?:to|from|with|after|when)\b)", I)
CANNOT = re.compile(r"\b(?:can'?t|cannot|can not) (?:take|tolerate)\b", I)
# who or what it is about starts anew here: "do not use timolol as he has asthma", "no surgery, allergic to sulfa"
ANEW = re.compile(rf"\b(?:but|except|because|since|however|though|given (?:his|her|the|their))\b|(?<!if )(?<!when )(?<!unless )\b{PERSON}(?:'s|'m)? (?:also )?(?:has|is|had|have|am|are|gets?|uses|does have)\b(?! not?\b)|\b{PERSON}(?:'s|'m) "
                  r"|\b(?:daughter|son|wife|husband|mother|mom|father|dad|sister|brother) (?:\w+ )?(?:says?|said|reports?|reported|told|thinks|states|mentions)\b", I)
NOT = re.compile(r"\b(?:no|not(?! only)|never|den(?:y|ies|ied)|without|isn'?t|aren'?t|doesn'?t|don'?t|hasn'?t|haven'?t|outgrew|ruled? out|negative for|free of|if|risks?|watch for|in case|"
                 r"contraindicated|avoid\w*|might|could|may|can(?!['\u2019])|causes?|side effects?|dangerous|worsen\w*|screen\w*|ask\w*|evaluate\w*|test\w* for)\b", I)
KIN = re.compile(r"\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|aunt|uncle|grand\w+|cousin|friend|family|parents?|siblings?|child(?:ren)?|anyone|anybody|someone)\b", I)
NONE_AFTER = re.compile(r"^(?: (?:and|or) \w+)?[\s:-]*(?:no\b|ruled out|none|denie[sd]|negative|not |nkda|(?:are|is|was|were) (?:none|negative|not|denied|ruled))", I)
KIN_AFTER = re.compile(r"^[^,.;]*\b(?:in|for|with) (?:(?:the|her|his|my|your) )?(?:mother|mom|father|dad|sister|brother|son|daughter|family|aunt|uncle|grand\w+)\b", I)
SPEAKER = re.compile(r"^\s*(?:doctor|dr|physician|patient|technician|tech|nurse|family|interpreter|other|unknown|speaker \d+)\s*:\s*", I)
# "Daughter: Mom has heart failure": when a relative speaks, "Mom" is the patient
KIN_SPEAKS = re.compile(r"^\s*(?:(?:her|his|the|patient'?s) )?(?:daughter|son|wife|husband|mother|mom|father|dad|sister|brother|spouse|partner|family)\s*:\s*", I)
THE_PATIENT = re.compile(r"\b(?:my |our )?(?:mother|mom|mommy|father|dad|husband|wife|son|daughter|sister|brother)\b", I)
TREATED = re.compile(r"\b(?:take|taking|use|using|used|better|worse|flare\w*|spring|season\w*|help\w*)\b", I)      # "Do you use anything for the allergies?" "Pataday."
ANSWER_YES = re.compile(r"^\W*(?:um|uh|oh|well)?\W*(?:yes|yeah|yep|yup|yah|correct|right|that'?s (?:right|correct)|mm-?hmm|uh-?huh|i am|i do|she (?:is|does)|he (?:is|does)|definitely|unfortunately|sure (?:do|does|is|am)|i'?m afraid so|absolutely|of course|(?:my|the) \w+ (?:said|says) (?:yes|so)|since|for (?:\d+|many|a few|about) |(?:\w+ )?times a (?:day|week))\b(?! not\b)", I)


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


def _walk(text: str, extra: set = frozenset()) -> list[str]:
    """The substances of a list that starts here: "to sulfa, penicillin (hives) and codeine". Ends at the first word that is not part of a list."""
    tokens, out, i = _TOKEN.findall(text[:600]), [], 0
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
    """(sentence, what it answers). A question alone states nothing; with "yes" after it, it does."""
    spans = [text[s:e] for s, e in sr.sentences(text)]
    spans = [(THE_PATIENT.sub("the patient", KIN_SPEAKS.sub("", x)) if KIN_SPEAKS.match(x) else SPEAKER.sub("", x)).strip() for x in spans]
    for i, sent in enumerate(spans):
        if not sent.endswith("?"):
            yield sent, spans[i - 1] if i and spans[i - 1].endswith("?") else spans[i - 2] if i > 1 and spans[i - 2].endswith("?") and ANSWER_YES.match(spans[i - 1]) and len(spans[i - 1]) < 25 else ""
        elif i + 1 < len(spans) and ANSWER_YES.match(spans[i + 1]) and not NOT.search(sent) and not KIN.search(sent) or any(re.search(r"\byour (?:\w+ )?$", sent[:a], I) for _, a, _ in dx.named(sent)):
            yield sent, ""


def _quote(words: str) -> str:
    words = " ".join(words.split())
    return words if len(words) <= 160 else words[:157] + "..."


def allergies(text: str) -> list[dict]:
    """[{substance, quote}], each substance once, in the order said."""
    out: dict[str, str] = {}

    def heard(names, words):
        for n in names:
            out.setdefault(n, _quote(words))

    for sent, question in _statements(text):
        if question and ALLERGY.search(question) and not KIN.search(question) and not TREATED.search(question):        # "Any allergies?" "Yeah, sulfa."
            heard(_walk(sent, _YES), f"{question} {sent}")
        for m in ALLERGY.finditer(sent):
            before, after = sent[max(0, m.start() - 400):m.start()], sent[m.end():m.end() + 600]
            if m[0].lower() == "nkda" or _denied(before, after, m[0]):
                exc = re.search(r"\b(?:except|other than|besides|apart from)\b(?: for| to)?", after, I)
                if exc:                                                               # "no known allergies except sulfa"
                    heard(_walk(after[exc.end():]), sent[max(0, m.start() - 40):])
                continue
            told = sent[max(0, m.start() - 60):]
            if not re.match(r"\s*(?:,|(?:and|or|for|(?:eye )?drops?|pills?)\b)", after):      # "itching from allergies, ketotifen twice a day" is the treatment
                heard(_walk(after), told)
            if re.match(r"allerg(?:y|ies)|sensitivity|intolerance", m[0], I) and not re.match(r"\s*(?:eye )?(?:drops?|pills?)\b", after, I):         # "a sulfa allergy", "penicillin and sulfa allergies"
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
        # "penicillin gave her hives", "sulfa makes her break out"
        for m in re.finditer(r"\b(?:gave|gives|give|caused|causes|makes|made|makes?)\b", sent, I):
            near = _TOKEN.findall(sent[m.end():m.end() + 80])[:8]
            if _REACT & {w.lower() for w in near} or re.search(r"\bbreaks? out\b", sent[m.end():m.end() + 80], I):
                words = _TOKEN.findall(sent[max(0, m.start() - 40):m.start()])
                name = _names(words, len(words) - 1)[0] if words else ""
                if name and not _denied(sent[max(0, m.start() - 400):m.start()], "") and not KIN.search(sent[m.end():m.end() + 30]):
                    heard([name], sent[max(0, m.start() - 60):])
    return [{"substance": n, "quote": q} for n, q in out.items()]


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
    "infected cornea": ("herpes, fungal or similar infection of the cornea", ""), "narrow angle": ("narrow angle", ""),
}
# From here on it is the patient's own again: "not on timolol because of asthma", "no change in her COPD"
_OWN_AGAIN = re.compile(rf"\b(?:due to|because|secondary to|personal history of|but|except(?: for)?|other than|apart from|besides|since|however|though|although|has a history of|it(?:'s| is))\b(?! not\b)|\b(?:his|her|my|your|patient's)(?: \w+)?\s+(?=\S*$)|"
                        r"(?<!if )(?<!when )(?<!unless )\b(?:she|he|i|they|patient|pt|you|the patient)(?:'s|'ve)? (?:also |now |already |then |still )*(?:has|is|had|have|does have|do have|am|are|gets?|uses)\b(?! not?\b)", I)
_DENIES = re.compile(r"\b(?:no|not(?! only)|never|den(?:y|ies|ied|ying)|without|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|hasn'?t|haven'?t|wasn'?t|cannot|can'?t|outgrew|ruled out|excluded|negative for|free of|nor|neither|absence of|rather than|instead of|misdiagnosed with)\b", I)
# a "no" that is about something else: "no improvement of the ulcer", "not well controlled asthma", "no inhaler for COPD"
_OTHER_NO = re.compile(r"\b(?:no|not|never|without|isn'?t|hasn'?t|doesn'?t|don'?t)\b (?:[\w-]+ ){0,2}?(?:improve\w*|change|better|well|controlled|heal\w*|resolv\w*|inhalers?|oxygen|o2|hospitali\w+|admi\w+|flares?|exacerbations?|increase\w*|worse\w*|compliant|takes?|taking|use|using|treatment|meds?|medications?)\b(?! or\b| nor\b|/)", I)
_ABOUT = re.compile(r"\b(?:if|unless|in case|risks?|watch(?:ing)? for|call(?: us| me)? (?:for|if)|contraindicat\w+|avoid\w*(?: \w+){0,2} (?:in|with|if)|(?:use|using|give|take|taking) (?:it|this|that|them) (?:with|in)|"
                    r"(?:can|could|may|might) (?:cause|lead|trigger|worsen|make|reactivate|develop|slow|lower|get|become|result)|should (?:he|she|they|you)|causes?|leads? to|side effects?|dangerous|worsens?|(?:signs?|symptoms?) of|precautions?|works? (?:in|at|for|with)|"
                    r"(?:screen\w*|test\w*|check\w*) for|ask\w* (?:about|if|whether)|counsel\w*|warn(?:ed|ing)?|(?:discussed|advised|explained|reviewed|went over|talked about)|(?:people|patients|persons|those|someone|anyone|anybody) with|to (?:prevent|exclude|rule out)|"
                    r"never (?:been )?(?:told|diagnosed))\b", I)
_ABOUT_AFTER = re.compile(r"^[^,.;]*\b(?:is|are|as) (?:an? |the )?(?:possible |known |rare |common )?(?:side effects?|risks?|reasons?)\b|^\W+was a misdiagnosis|^\W*(?:nurse|questionnaire)\b", I)
_WITH_THEM = re.compile(r"\b(?:here|comes?|came|lives?|living|accompanied|brought(?: in)?|seen|in|today) (?:with|by) (?:(?:his|her|the|their|a) )?\w+|\bgrand\w+ of (?=\w+)", I)
_KIN = re.compile(r"\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|aunt|uncle|grand\w+|cousin|friend|parents?|siblings?|child(?:ren)?|kids?|anyone|roommate|neighbou?r|partner|boyfriend|"
                  r"girlfriend|boss|coworker|cat|dog|nurse|fetus|baby)\b(?!'?s? (?:says?|said|reports?|reported|told|thinks|states|mentions)\b)", I)
_AFTER = re.compile(r"^(?:\W+(?:and|or)\W+\w+(?: \w+)?)?\W*(?:(?:is|was|are|were|has been|have been|had been) )?(?:(?:considered|suspected) (?:and|but) )?(?:no|none|neither|denie[sd]|negative|absent|unlikely|excluded|ruled out|not (?:present|seen|found|noted|suspected))"
                    r"\W*(?:$|[,;.)]|\b(?:by|today|on|at|in|with|present)\b)", I)
_KIN_HAS_IT = re.compile(r"^[^,.;]*\b(?:in|on) (?:(?:the|her|his|my|your) )?(?:\w+ side|mother|mom|father|dad|sister|brother|son|daughter|family|aunt|uncle|grand\w+)\b|^\W*runs in", I)
_UNSURE = re.compile(r"\b(?:consider\w*|possib\w+|rule out|r/o|work-?up|suspect\w*|concern\w* for|question of|evaluate for|questionable|maybe)\b", I)


def _not_theirs(sent: str, a: int, b: int) -> bool:
    """Is the disease named at sent[a:b] denied, somebody else's, or only talked about? A "no" holds inside its own part between commas, and
    across commas only in a list ("Denies asthma, COPD, or heart failure"). When unsure the answer is no: a warning too many is one press."""
    before, after = sent[max(0, a - 400):a], sent[b:b + 200]
    if _AFTER.match(after) or _KIN_HAS_IT.match(after) or _ABOUT_AFTER.match(after):
        return True
    before = _WITH_THEM.sub(" ", re.sub(r",\s*(?=who\b)", " ", before))
    cut = max([m.end() for m in _OWN_AGAIN.finditer(before)] + [m.end() for m in re.finditer(";", before)], default=0)
    head = before[:cut]
    if re.search(r"\b(?:never (?:been )?(?:told|diagnosed)|outgr[eo]w\w*)\b[^,;]*$", head, I):
        return True
    if re.search(rf"\b(?:his|her|my|your)(?: \w+)?\s+$", head, I) and _KIN.search(re.split(r"[,;]", head)[-1]):      # "her mother has asthma" is not caught by "her"
        return True
    before = before[cut:]
    if _ABOUT.search(before) or re.search(r"\b(?:family|fam)\.? (?:history|hx)(?: is| was)?(?: positive| significant| notable)? ?(?:of|for|with|includes|:)|\bfhx?\b", before + head[-30:], I):
        return True
    parts = [_OTHER_NO.sub(" ", x) for x in re.split("[,:]", before)]
    if _KIN.search(parts[-1]) or _DENIES.search(parts[-1]) and not (dx._HAS_IT.match(after) and not re.search(r"\bhistory\b|angle", parts[-1] + sent[a:b], I)):
        return True
    for n in range(len(parts) - 2, -1, -1):                                   # a list that began with "no": every item is short
        if any(len(x.split()) > 5 for x in parts[n + 1:]):
            return False
        no = _DENIES.search(parts[n])
        if no:
            rest = ",".join(parts[n + 1:]) + sent[a:b] + after
            return no[0].lower() != "without" and bool(re.search(r"^[^;.]*?\b(?:or|nor)\b", rest) or dx.named(parts[n]) or no[0].lower().startswith("den"))
    return False


def lungs(text: str) -> str:
    """The words that say the patient has asthma or COPD, or ""."""
    return diseases(text).get("lung", ("", None))[0]


_PREGNANCY_NOW = re.compile(r"^\W*(?:now |at |of |is )?(?:about )?(?:\d|(?:week|in week|first|second|third|confirmed|positive|1st|2nd|3rd)\b)", I)


def diseases(text: str) -> dict[str, tuple[str, str | None]]:
    """{group: (the words, the one eye they name or None)}: diseases of diseases.DISEASES the patient is said to have."""
    out: dict[str, tuple[str, str | None]] = {}
    for sent, _ in _statements(text):
        everywhere = dx.sides(sent)
        for group, a, b in dx.named(sent):
            if group not in SPOKEN and not group.startswith("kidney") or out.get(group, ("", "OD"))[1] is None:      # said before, of either eye
                continue
            before = sent[max(0, a - 40):a]
            if group == "pregnancy" and (re.search(r"\b(?:get|gets|getting|become|becomes|becoming|were|(?<!out she )(?<!out i )was)\W+$|\b(?:if|when|before|unless) (?:you|she|they|i)(?:'re| are| is|'s)?\W+$", before, I) or re.match(r"\W+(?:last|before|\w+ (?:years?|months) ago|in \d{4})\b", sent[b:], I) or re.search(r"\bbeen\W+$", before, I) and not re.match(r"\W+(?:for|since)\b", sent[b:])
                                         or sent[a:b].lower() == "pregnancy" and not _PREGNANCY_NOW.match(sent[b:])):
                continue                                                      # "do not get pregnant on this", "been pregnant twice", "during her pregnancy"
            if group == "narrow angle" and re.match(r"\W+(?:risk|symptoms?|(?:warning )?signs?|precautions?)\b", sent[b:], I) or group == "kidney" and re.search(r"\boff\W+$", before, I):
                continue
            if _not_theirs(sent, a, b):
                continue
            eye = None
            if dx.DISEASES[group][3]:
                left, right = re.split(r"[,;]", sent[:a])[-1], re.split(r"[,;]", sent[b:])[0]
                eye = "".join(dx.sides(left + sent[a:b] + right) or everywhere)
            eye = eye if eye in ("OD", "OS") else None
            if group in out:
                out[group] = (out[group][0], eye if eye == out[group][1] else None)
            else:
                out[group] = (_quote(sent[max(0, a - 60):]), eye)
    if len([g for g in out if g.startswith("kidney")]) > 1:
        out.pop("kidney, unstaged", None)
    done = dx.opened(text) if "narrow angle" in out else None                # an iridotomy told in another sentence
    if done is not None and (not done or ({out["narrow angle"][1]} if out["narrow angle"][1] else {"OD", "OS"}) <= done):
        del out["narrow angle"]
    return {g: v for g, v in out.items() if g in SPOKEN}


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
    return (group in here or group == "narrow angle" and "narrow angle, eased" in here and not re.search(r"\b(?:again|recurr\w+|closed|occluded|acute)\b", words, I)) and (not dx.DISEASES[group][3] or eye is None or eye in dx.eyes(p))


def not_on_chart(lists: dict, text: str) -> tuple[list[dict], list[dict]]:
    """(allergies, problems) said today and not covered by the chart, shaped like its records for cds.alerts."""
    new = [{"allergy_id": "said" + a["substance"].replace(" ", ""), "reaction": None, "severity": None, "said": a["quote"], "substance": a["substance"]}
           for a in allergies(text) if not _covered(a["substance"], lists["allergies"], a["quote"])]
    found = []
    for group, (words, eye) in diseases(text).items():
        if not any(_holds(p, group, eye, words) for p in lists["problems"]):
            name, why = SPOKEN[group]
            found.append({"problem_id": "saidlungs" if group == "lung" else "said" + re.sub(r"\W", "", group), "code": None, "group": group, "description": name, "eye": eye,
                          "status": "active", "said": words, "why": "" if _UNSURE.search(words) else why})
    return new, found


ALLERGY_TASK, DISEASE_TASK = "Allergy mentioned, not on the chart: ", "Mentioned, not on the problem list: "


def reminders(new_allergies: list[dict], new_problems: list[dict]) -> list[tuple[str, str, str]]:
    """[(title, the words, what the technician should do)] for what not_on_chart found."""
    return [*((ALLERGY_TASK + a["substance"], a["said"], "record it on the chart (with the reaction)") for a in new_allergies),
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
