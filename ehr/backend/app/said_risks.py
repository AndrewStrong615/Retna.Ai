"""Allergies and diseases said at the visit that the chart does not hold.

The drug checks (cds.py) read the chart. "Allergic to sulfa, she had hives. Start acetazolamide." raised nothing when nobody had recorded the
allergy yet. What was said today, by anyone in the room, is added here for the checks of this visit only: the chart itself is not changed;
signing makes a task to confirm it with the patient and record it.

Only the substances below count, so "allergic to cats" does not. The words are read one after the other (no nested patterns), so the time
grows with the length of the dictation, whatever is in it."""
from __future__ import annotations

import re

from . import cds
from . import scribe_review as sr

I = re.I
SAME = {"pcn": "penicillin", "sulpha": "sulfa", "sulfas": "sulfa", "sulfonamide": "sulfa", "sulfonamides": "sulfa", "penicillins": "penicillin", "nsaids": "nsaid",
        "quinolone": "fluoroquinolone", "quinolones": "fluoroquinolone", "fluoroquinolones": "fluoroquinolone", "cephalosporins": "cephalosporin", "blockers": "blocker",
        "macrolides": "macrolide", "aminoglycosides": "aminoglycoside", "tetracyclines": "tetracycline"}
_DRUGS = {*cds.NAMES, *cds.BRANDS} - {"clear eyes"}                      # "clear eyes" is also what an exam finds
FAMILIES = {"sulfa", "penicillin", "cephalosporin", "fluoroquinolone", "macrolide", "aminoglycoside", "tetracycline", "nsaid", "beta blocker"}
KNOWN = {*_DRUGS, *FAMILIES, *(
    "iodine betadine povidone fluorescein latex aspirin codeine morphine neomycin neosporin tetracycline doxycycline minocycline erythromycin azithromycin zithromax "
    "clindamycin vancomycin bacitracin tobramycin gentamicin prednisone prednisolone atropine cyclopentolate tropicamide phenylephrine lidocaine proparacaine "
    "tetracaine benzalkonium preservative preservatives olopatadine pataday ketotifen pilocarpine tylenol acetaminophen thimerosal adhesive gabapentin lisinopril").split()}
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
LUNGS = re.compile(r"\b(?:asthma|asthmatic|copd|emphysema|chronic obstructive)\b", I)
# who or what it is about starts anew here: "do not use timolol as he has asthma", "no surgery, allergic to sulfa"
ANEW = re.compile(rf"\b(?:but|except|because|since|however|though|given (?:his|her|the|their))\b|(?<!if )(?<!when )(?<!unless )\b{PERSON}(?:'s|'m)? (?:also )?(?:has|is|had|have|am|are|gets?|uses|does have)\b(?! not?\b)|\b{PERSON}(?:'s|'m) "
                  r"|\b(?:daughter|son|wife|husband|mother|mom|father|dad|sister|brother) (?:\w+ )?(?:says?|said|reports?|reported|told|thinks|states|mentions)\b", I)
NOT = re.compile(r"\b(?:no|not(?! only)|never|den(?:y|ies|ied)|without|isn'?t|aren'?t|doesn'?t|don'?t|hasn'?t|haven'?t|outgrew|ruled? out|negative for|free of|if|risks?|watch for|in case|"
                 r"contraindicated|avoid\w*|might|could|may|can(?!['\u2019])|causes?|side effects?|dangerous|worsen\w*|screen\w*|ask\w*|evaluate\w*|test\w* for)\b", I)
KIN = re.compile(r"\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|aunt|uncle|grand\w+|cousin|friend|family|parents?|siblings?|child(?:ren)?|anyone)\b", I)
NONE_AFTER = re.compile(r"^(?: (?:and|or) \w+)?[\s:-]*(?:no\b|ruled out|none|denie[sd]|negative|not |nkda|(?:are|is|was|were) (?:none|negative|not|denied|ruled))", I)
KIN_AFTER = re.compile(r"^[^,.;]*\b(?:in|for|with) (?:(?:the|her|his|my|your) )?(?:mother|mom|father|dad|sister|brother|son|daughter|family|aunt|uncle|grand\w+)\b", I)
SPEAKER = re.compile(r"^\s*(?:doctor|dr|physician|patient|technician|tech|nurse|family|interpreter|other|unknown|speaker \d+)\s*:\s*", I)
TREATED = re.compile(r"\b(?:take|taking|use|using|used|better|worse|flare\w*|spring|season\w*|help\w*)\b", I)      # "Do you use anything for the allergies?" "Pataday."
ANSWER_YES = re.compile(r"^\W*(?:um|uh|oh|well)?\W*(?:yes|yeah|yep|yup|yah|correct|right|that'?s (?:right|correct)|mm-?hmm|uh-?huh|i am|i do|she (?:is|does)|he (?:is|does)|definitely)\b", I)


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
    spans = [SPEAKER.sub("", text[s:e]).strip() for s, e in sr.sentences(text)]
    for i, sent in enumerate(spans):
        if not sent.endswith("?"):
            yield sent, spans[i - 1] if i and spans[i - 1].endswith("?") else spans[i - 2] if i > 1 and spans[i - 2].endswith("?") and ANSWER_YES.match(spans[i - 1]) and len(spans[i - 1]) < 25 else ""
        elif i + 1 < len(spans) and ANSWER_YES.match(spans[i + 1]) and not NOT.search(sent) and not KIN.search(sent):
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
# pregnancy (on a problem list it would warn long after the birth) nor for the eye itself (the visit's own diagnosis does that).
SPOKEN = {
    "lung": ("asthma or COPD", "it matters for beta blocker drops"),
    "heart": ("slow heartbeat, heart block or heart failure", "it matters for beta blocker drops"),
    "kidney": ("severe kidney disease", "it matters for acetazolamide and methazolamide"),
    "liver": ("severe liver disease", "it matters for acetazolamide and methazolamide"),
    "myasthenia": ("myasthenia gravis", "it matters for beta blocker drops"),
    "pregnancy": ("pregnancy", ""), "infected cornea": ("herpes, fungal or similar infection of the cornea", ""), "narrow angle": ("narrow angle", ""),
}
TALK = re.compile(r"\b(?:get|gets|getting|become|becomes|becoming|been|were) pregnan|pregnancy\b", I)      # "do not get pregnant on this"
RIGHT, LEFT = re.compile(r"\b(?:right|od|both|ou|bilateral)\b", I), re.compile(r"\b(?:left|os|both|ou|bilateral)\b", I)


def lungs(text: str) -> str:
    """The words that say the patient has asthma or COPD, or ""."""
    return diseases(text).get("lung", ("", None))[0]


def diseases(text: str) -> dict[str, tuple[str, str | None]]:
    """{group: (the words, the one eye they name or None)}: diseases of cds.DISEASES the patient is said to have."""
    out: dict[str, tuple[str, str | None]] = {}
    for sent, _ in _statements(text):
        for group, a, b in cds.said_in(sent):
            if group not in SPOKEN or group in out or group == "lung" and not LUNGS.match(sent, a) or group == "pregnancy" and TALK.search(sent[max(0, a - 25):b]):
                continue
            if _denied(sent[max(0, a - 400):a], sent[b:b + 200]):
                continue
            eye = None
            if cds.DISEASES[group][2] and bool(RIGHT.search(sent)) != bool(LEFT.search(sent)):
                eye = "OD" if RIGHT.search(sent) else "OS"
            out[group] = (_quote(sent[max(0, a - 60):]), eye)
    return out


def _covered(said: str, chart: list[dict]) -> bool:
    """Does the chart already warn about every drug that this allergy would? Tobramycin on the chart does not cover "allergic to Tobradex"."""
    hits = {*([] if said in FAMILIES else [said]), *(d for d in _DRUGS if cds._matches_allergy(d, said))}
    return all(any(cds._matches_allergy(d, a["substance"]) for a in chart) for d in hits)


def not_on_chart(lists: dict, text: str) -> tuple[list[dict], list[dict]]:
    """(allergies, problems) said today and not covered by the chart, shaped like its records for cds.alerts."""
    new = [{"allergy_id": "said" + a["substance"].replace(" ", ""), "reaction": None, "severity": None, "said": a["quote"], "substance": a["substance"]}
           for a in allergies(text) if not _covered(a["substance"], lists["allergies"])]
    ill = []
    for group, (words, eye) in diseases(text).items():
        if not any(cds.has(p, group) for p in lists["problems"]):
            name, why = SPOKEN[group]
            ill.append({"problem_id": "saidlungs" if group == "lung" else "said" + group.replace(" ", ""), "code": None, "group": group, "description": name, "eye": eye,
                        "status": "active", "said": words, "why": why})
    return new, ill


ALLERGY_TASK, DISEASE_TASK = "Allergy mentioned, not on the chart: ", "Mentioned, not on the problem list: "


def reminders(new_allergies: list[dict], new_problems: list[dict]) -> list[tuple[str, str, str]]:
    """[(title, the words, what the technician should do)] for what not_on_chart found."""
    return [*((ALLERGY_TASK + a["substance"], a["said"], "record it on the chart (with the reaction)") for a in new_allergies),
            *((DISEASE_TASK + p["description"], p["said"], f"add it to the problem list ({p['why']})") for p in new_problems if p["why"])]


def recorded(title: str, lists: dict) -> bool:
    """Is what this reminder asks for on the chart now?"""
    if title.startswith(ALLERGY_TASK):
        return _covered(title.removeprefix(ALLERGY_TASK), lists["allergies"])
    return any(title == DISEASE_TASK + name and any(cds.has(p, group) for p in lists["problems"]) for group, (name, _) in SPOKEN.items())


def alerts(lists: dict, text: str, meds: list[dict]) -> list[dict]:
    """cds.alerts for the chart and for what was said today."""
    al, pr = not_on_chart(lists, text)
    return cds.alerts(lists["allergies"] + al, lists["problems"] + pr, meds)
