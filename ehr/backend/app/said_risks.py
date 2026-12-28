"""Allergies and diseases said at the visit that the chart does not hold.

The drug checks (cds.py) read the chart. "Allergic to sulfa, she had hives. Start acetazolamide." raised nothing when nobody had recorded the
allergy yet. What was said today, by anyone in the room, is added here for the checks of this visit only: the chart itself is not changed;
signing makes a task to confirm it with the patient and record it.

Only the substances below count, so "allergic to cats" does not. The words are read one after the other (no nested patterns), so the time
grows with the length of the dictation, whatever is in it."""
from __future__ import annotations

import re

from . import cds, drug_labels as labels
from . import diseases as dx
from . import scribe_review as sr
from . import spelling

I = re.I
SAME = {"pcn": "penicillin", "sulpha": "sulfa", "sulfur": "sulfa", "sulfer": "sulfa", "sulfas": "sulfa", "sulfonamide": "sulfa", "sulfonamides": "sulfa", "sulphonamide": "sulfa", "sulphonamides": "sulfa", "steroids": "steroid", "sulfites": "sulfite", "bak": "benzalkonium", "penicillins": "penicillin", "nsaids": "nsaid",
        "quinolone": "fluoroquinolone", "quinolones": "fluoroquinolone", "fluoroquinolones": "fluoroquinolone", "cephalosporins": "cephalosporin", "blockers": "blocker",
        "macrolides": "macrolide", "aminoglycosides": "aminoglycoside", "tetracyclines": "tetracycline", "pcns": "penicillin", "prostaglandins": "prostaglandin", "e-mycin": "erythromycin", "blokers": "blocker", "bloker": "blocker", **spelling.RIGHT}
_DRUGS = {*cds.NAMES, *cds.BRANDS} - {"clear eyes"}                      # "clear eyes" is also what an exam finds
FAMILIES = {"sulfa", "penicillin", "cephalosporin", "fluoroquinolone", "macrolide", "aminoglycoside", "tetracycline", "nsaid", "beta blocker", "steroid"}
KNOWN = {*_DRUGS, *FAMILIES, "prostaglandin", "e-mycin", "beta lactam", "beta lactams", *(n for names in labels.RELATED.values() for n in names), *(
    "iodine betadine povidone fluorescein latex aspirin codeine morphine neomycin neosporin tetracycline doxycycline minocycline erythromycin azithromycin zithromax "
    "clindamycin vancomycin bacitracin tobramycin gentamicin prednisone prednisolone atropine cyclopentolate tropicamide phenylephrine lidocaine proparacaine "
    "tetracaine benzalkonium preservative preservatives olopatadine pataday ketotifen pilocarpine tylenol acetaminophen thimerosal adhesive sulfite gabapentin lisinopril").split()}
TWO = {k for k in KNOWN if " " in k}

_TOKEN = re.compile(r"[a-z][a-z'\u2019-]*|\d+|[,:;()/.?]", I)
_FILL = set("""to of from after with the any some a an her his my your both oral topical eye medicine medicines medication medications meds med drug drugs drop drops antibiotic
    antibiotics tape dye products product generic iv and or also like such as , : / ( ) include includes including due list namely especially called named benzyl are is reaction reactions hives rash anaphylaxis swelling itching severe mild
    bad just only which cause causes gives certain other all kinds pills shots gloves""".split())
_YES = set("think maybe yes yeah yep yup yah correct right mm-hmm uh-huh sure definitely i am do she he is does have has it's that's um uh well , . oh just only to".split())
_BETWEEN = {",", "and", "/", "(", ";"}
_REACT = {"hives", "rash", "anaphylaxis", "anaphylactic", "swelling", "swell", "swells", "breathing", "breathe", "throat", "welts", "swelled", "swollen", "blister", "blisters", "stevens-johnson", "sjs"}
PERSON = r"(?:she|he|i|they|patient|pt|who|you)"

ALLERGY = re.compile(r"\b(?:allerg(?:y|ies|ic)|intoleran(?:t|ce)|(?<!corneal )(?<!contrast )(?<!light )sensitivity|anaphylactic(?: (?:shock|reaction))?(?= (?:to|from|with|after)\b)|anaphylactic|nkda)\b|(?<!good )(?<!great )(?<!excellent )(?<!normal )(?:\breaction|\b(?:has|had|have|having|gets|got|prior|previous|past|history of|known|multiple|several|reports?|reported|lists?|remembers|recalls|describes?|described) (?:(?!no |any |good |great |normal |excellent |zero |possible |potential )[a-z]+ )?reactions|(?:^|(?<=[.;\n] ))reactions)(?= to\b)|(?:\breact(?:s|ed)|\b(?:did|does) react) (?:badly |severely )?(?=to\b)|\b(?:sjs|stevens[- ]johnson(?: syndrome)?)(?= (?:to|from|with|after)\b)"
                     rf"|\b{PERSON}(?:'s|'m| is| am| are)? (?:very |really )?sensitive(?= to\b)"
                     r"|\b(?:(?:bad|severe|adverse|terrible|awful|skin|serious|follicular|had a|has a|have a|having a) reactions?|hives|rash|anaphylaxis|broke out|breaks? out)(?= (?:in hives )?(?:to|from|with|after|when|due to)\b)", I)
_NAMED_REACTION = re.compile(r"\b([a-z][a-z-]{2,30}) ?(?::|\(|-) ?(?:anaphyla\w+|hives|rash|swelling|throat swelling|sjs|stevens)\b", I)
CANNOT = re.compile(r"\b(?:(?:can'?t|cannot|can not) (?:take|tolerate)|(?:does|did|could)(?: not|n'?t) tolerate|unable to tolerate)\b", I)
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
_YES_WORDS = re.compile(r"\b(?:yes|yeah|yep|yup|yah|correct|right|mm-?hmm|uh-?huh|definitely|absolutely|of course|i (?:sure |still )?(?:do|am|have|did)|i (?:think|believe|guess) so|afraid (?:so|i do)|unfortunately|sure (?:do|does|is|am)|(?:she|he) (?:is|does|has)|since|only (?:when|in|at|with|if)|a (?:little|touch|bit)|very (?:much|bad|mild)|always|mild|severe|i had it|i (?:take|use) \w+ for (?:it|that)|sometimes|once in a while|"
                       r"as a (?:child|kid)|years ago|for (?:\d+|many|a few|about) |times a (?:day|week))\b", I)
_NO_WORDS = re.compile(r"\b(?:no|not|nope|nah|never|none|neither|nothing|don'?t|doesn'?t|didn'?t|isn'?t|haven'?t|hasn'?t|without)\b", I)
# "You have asthma, don't you?", "Don't you have asthma?": the question itself is no denial
_TAG = re.compile(r"[,.]? *\b(?:is|does|do|has|have|are)n'?t (?:you|he|she|it|that|they)(?: right| so| correct)?\W*\?$|^(?:is|does|do|has|have|are)n'?t (?=(?:you|he|she|it|they)\b)", I)


def _yes(answer: str) -> bool:
    """A short answer that says yes, wherever the yes stands: "Okay, yes", "I sure do", "I'm afraid I do", "Only when I exercise"."""
    return len(answer) < 90 and bool(_YES_WORDS.search(answer)) and not _NO_WORDS.search(answer) and not KIN.search(re.sub(r"\bas a child\b", "", answer))


# a drug that is not in the table and says its family itself, as cds.read reads it on the list: "nafcillin", "lomefloxacin", "cefoxitin"
_BY_ITS_ENDING = re.compile(r"[a-z]+(?:cillin|floxacin|thromycin|cycline)|cef[a-z]{3,}|sulfa(?!te)[a-z]+")


def _names(tokens: list[str], i: int) -> tuple[str, int]:
    """(the substance that starts at token i, how many tokens it takes) or ("", 0)."""
    w = re.sub(r"['\u2019]s?$", "", tokens[i].lower())                         # "PCN's"
    w = SAME.get(w, w)
    pair = f"{w} {SAME.get(tokens[i + 1].lower(), tokens[i + 1].lower())}" if i + 1 < len(tokens) else ""
    pair = pair.replace("beta-blocker", "beta blocker")
    if pair in TWO:
        return pair, 2
    if w.replace("-", " ") in ("beta blocker", "beta blockers"):
        return "beta blocker", 1
    return (w, 1) if w in KNOWN or _BY_ITS_ENDING.fullmatch(w) and not spelling.meant(w)[0] else ("", 0)


# In a list of allergies an unknown item is passed over ("codeine, shellfish, sulfa"), unless it looks like the next line of the note.
_NEXT_LINE = re.compile(r"(?:diabet|hypert|glauc|catar|asthma|pain|blur|vision|itch|start|continu|follow|refill|pressure)|(?:red|dry|use|using|on|here|with|for|no|not|none|now|take|takes|taking|stop|today|has|is|he|she|we|i|will|iop|return|give|switch|add)$", I)


def _walk(text: str, extra: set = frozenset(), skip: bool = False) -> list[str]:
    """The substances of a list that starts here: "to sulfa, penicillin (hives) and codeine". Ends at the first word that is not part of a list."""
    tokens, out, i = [], [], 0
    text = re.sub(r"^(\W*(?:to )?[a-z-]+) \d+(?:\.\d+)? ?(?:%|mg|mcg)(?=(?: (?:drops?|tablets?))?\s*(?:$|[.,;]))", r"\1", text, flags=I)      # "allergic to timolol 0.5%"
    text = re.sub(r"^(\W*(?:to )?(?:an? |the |her |his )?)(?:glaucoma|(?:high|low)[ -]dose) ", r"\1", text, flags=I)                                       # "to the glaucoma drop brimonidine"; further on "glaucoma drops" is the treatment
    for t in _TOKEN.findall(text[:600]):                                      # "TMP-SMX", "amoxicillin-clavulanate"
        whole = t.lower() in KNOWN or t.lower() in _FILL or t.lower() == "beta-blocker" or "-" not in t
        tokens += [t] if whole else [x for x in t.split("-") if x]
    while i < len(tokens):
        name, n = _names(tokens, i)
        w = tokens[i].lower()
        close = tokens.index(")", i) if skip and out and w == "(" and ")" in tokens[i:i + 8] else 0
        if close and not any(_names(tokens, j)[0] for j in range(i, close)) and not _GIVEN.search(" ".join(tokens[i:close])):
            i = close + 1                                                     # "Keflex (trouble breathing), latex": whatever it did
        elif name:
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
    if KIN.search(own) and not NOT.search(own) and re.search(r"\b(?:so am i|me,? too|and i am,? too|as am i)\b", after, I):
        return False                                                          # "My daughter is allergic to sulfa and so am I"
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
        if re.search(r"\b(?:inject\w*|treat\w*|go ahead)\b.*\b(?:with|despite) (?:the|this|that|her|his|your)\b", sent, I) and any(g in dx.INTO_THE_EYE for g, _, _ in dx.named(sent)):
            yield sent, "", ctx                                               # "Can we still inject with the uveitis OS?"
            continue
        ours = re.search(r"\b(?:better|gone|go(?:ne)? away|went away|clear(?:ed)? up|resolved|healed)\b", sent, I)
        if any(g in dx.INTO_THE_EYE | {"corneal ulcer"} for g, _, _ in dx.named(sent)) and (ours or re.match(r"(?:how|when|did|has|have|is|are)\b", sent, I)) and re.search(r"\b(?:your|the|that)\b", sent, I):
            # "How is the pink eye in your left eye?" "Still goopy." "Did the stye get better?" "No, it's worse." says it is there; "Is the stye gone?" "Yes." does not
            if ours and re.match(r"\W*(?:no\b|not|nope|still|a (?:little|bit)|worse|it(?:'s| is) (?:still|worse|not))", answer, I) or not ours and re.match(r"how|when", sent, I) and not re.search(r"\b(?:gone|fine|resolved|healed|cleared|better|good|no|never|years?|ago)\b", answer, I):
                yield re.sub(r"\b(?:get|got|gotten|getting|gone|go|went) ?(?:better|away)?|\b(?:better|gone|cleared up|clear up|resolved|healed)\b", "", sent).rstrip("?") + " (still there)", "", ctx
                continue
            if ours:
                continue
        if theirs and not re.match(r"\W*(?:no\b|i (?:don'?t|do not|never|didn'?t)\b)", answer, I) or _yes(answer) and not NOT.search(sent) and not KIN.search(sent):
            yield sent, "", ctx


_WHO = re.compile(r"\b(?:(he|his|him)|(she|her|hers)|(i|my|me|we|you|your|patient|pt))\b", I)
_THEIR_KIN = re.compile(r"\b(?:my|your) (?:\w+ )?(?:(husband|father|dad|brother|son|uncle|grandfather|grandpa|grandson|boyfriend)|(wife|mother|mom|mum|sister|daughter|aunt|grandmother|grandma|granddaughter|girlfriend)|(partner|spouse|cousin|friend|child|twin|roommate|neighbou?r))\b", I)
# "She has asthma", "he's in hospital with his heart failure": only then can it be the relative's. "She reports", "she listed", "he found" tell of the patient.
_HAS_IT_THEN = re.compile(r"(?:(?:'s|'d)\b|\s+(?:also |just |now |still |then |always |really |already )*(?:(?:is|was)(?! (?:here|concerned|worried|afraid|asking|telling|saying|reporting|sure|certain|aware|his|her|the one)\b)|has|had|have|got|gets|suffers?|takes?|uses?|does|died|passed|been|just|went)\b)", I)
_HIS_WIFE = re.compile(r"\bhis (?:\w+ )?(?:wife|mother|mom|sister|daughter|aunt|grandmother|girlfriend)\b", I)
_HER_HUSBAND = re.compile(r"\bher (?:\w+ )?(?:husband|father|dad|brother|son|uncle|grandfather|boyfriend)\b", I)


def _relative(sent: str, at: int, ctx: tuple[bool, str]) -> bool:
    """Is what stands at sent[at] said of "he" or "she", and is that probably a relative? "How is your husband?" "He's back in hospital with his heart
    failure." "His wife has glaucoma too. She has asthma." Nobody can be sure (a daughter may be answering for her mother), so it is never dropped:
    it becomes a quiet line instead of a stop."""
    speaks, before = ctx
    who = [m for m in _WHO.finditer(sent[:at]) if not _HIS_WIFE.match(sent, m.start()) and not _HER_HUSBAND.match(sent, m.start())]
    if not who or who[-1][3]:
        return False
    subject = [m for m in who if m[0].lower() in ("he", "she")]
    if subject and not _HAS_IT_THEN.match(sent, subject[-1].end()):
        return False
    he, words = bool(who[-1][1]), f"{before} {sent[:who[-1].start()]}"
    if speaks:                                            # the patient says "I" of themselves
        return any(k[3] or bool(k[1]) == he for k in _THEIR_KIN.finditer(words))
    return bool((_HER_HUSBAND if he else _HIS_WIFE).search(words))


def _quote(words: str) -> str:
    words = " ".join(words.split())
    return words if len(words) <= 160 else words[:157] + "..."


_NEW_AND_WHAT = re.compile(r", ?(?:[\w-]+ ){0,2}[\w-]+,? (?:(?:it|which|that) )?(?:(?:causes?|caused|gave|gives) )?(?:(?:him|her|them|a|an|bad|severe|skin) ){0,3}(?:hives|rash|anaphylaxis|swelling|blisters)\b", I)
# "New allergy, Pataday", "allergy: Lotemax": the treatment or the culprit? What is given FOR an allergy (steroids, antihistamines, whitening drops, cyclosporine) is no entry when only a comma or a colon stands there.
_TREATS = re.compile(r"steroid|cort|predni|pred\b|^pred|dexameth|^dex|decadron|dextenza|durezol|difluprednate|lotep|lotemax|inveltys|eysuvis|zylet|alrex|fluorometh|^fml|flarex|flonase|flovent|flutic|fluocin|iluvien|yutiq|retisert|ozurdex|triam|triesence|xipere|kenalog|medrol|maxidex|"
                     r"maxitrol|tobradex|rimexolone|vexol|budesonide|pulmicort|rhinocort|mometasone|nasonex|clobetasol|rayos|ketotifen|alaway|zaditor|olopat|pat[ao]|pazeo|azelast|optivar|epinast|elestat|bepo|bepreve|alcaft|lastacaft|cetir|zerviate|zyrtec|emedast|emadine|nedocromil|alocril|cromol|opticrom|"
                     r"crolom|lodox|alomide|lorat|claritin|fexo|allegra|benadryl|diphenhyd|hydroxyz|atarax|vistaril|pheniramine|naph|opcon|visine|tetrahydroz|oxymetaz|upneeq|lumify|cyclospor|ciclospor|restasis|cequa|klarity|vevye|verkazia|lifitegrast|xiidra|tacrolimus|protopic|^acular|ketorolac|acuvail|tyrvaya|"
                     r"varenicline|miebo|perfluoro|tryptyr|omnipred|inflamase|deltasone|tri.moxi|blephamide|pred.moxi|dex.moxi|neo.poly.dex|cortisporin", I)
CULPRITS = {k for k in {*FAMILIES, *KNOWN} if not _TREATS.search(k)}
_AS_ONE = re.compile(r"^\W*(?:please )?(?:note|record|mark|list|enter|add) ([\w ,/-]{3,80}?) as an? (?:new |drug )?allergy(?:,? please)?\W*$", I)
# "Allergies: PCN; timolol, rash.", "Allergic to PCN. Sulfa.", "Allergic to sulfa. No, penicillin.": the list goes on behind the stop (_joined).
_LIST_BEGINS = re.compile(r"(?<!not )(?<!n't )(?<!no )(?<!never )(?<!any )\ballerg(?:ies ?:|ic to)(?! (?:nothing|none|no|any)\b)[^.;\n?]{2,120}", I)
_AGAIN = re.compile(r"\W*(?:(?:no,|(?:sorry|and|also|plus|actually|wait|i meant?),?) )+", I)
_BRACKET = re.compile(r"\(([^()]*)\)")
_DID_THAT = _REACT | set("nausea nauseous vomiting vomited itching itchy itch redness wheezing diarrhea dizziness dizzy headache shock upset stomach burning burns stinging stings lid lids too z pf xe hd".split())
_NO_DRUG = re.compile(r"(?:and |also )?(?:cats?|dogs?|pets?|dander|dust(?: mites?)?|pollens?|mold|grass(?:es)?|trees?|ragweed|hay ?fever|seasonal|environmental|shellfish|seafood|fish|shrimp|(?:tree |pea)?nuts?|eggs?|milk|dairy|soy|gluten|wheat|strawberr(?:y|ies)|bees?|(?:bee|wasp) stings?|wasps?|nickel|(?:iv |red |contrast )*(?:contrast|dye))", I)
# what is on allergy lists and is seldom prescribed in an eye clinic: behind a full stop, "Allergic to penicillin. Doxycycline." is the treatment
_ON_LISTS = {"sulfa", "penicillin", "latex", "iodine", "codeine", "morphine", "adhesive", "cephalosporin", "aspirin", "nsaid", "bactrim", "septra"}
_OFTEN = {"keflex", "cephalexin", "amoxicillin", "augmentin", "erythromycin", "tetracycline", "clindamycin", "cipro", "ibuprofen", "lisinopril", "tramadol", "hydrocodone", "oxycodone"}      # behind ";" also these
_SKIN = {"neomycin", "neosporin", "betadine", "povidone iodine"}                 # behind ";" and behind "also ..."


_FORMS = set("p ds ointment ointments class pill tablets injection injections shot".split())
# in brackets, or behind the drug: how it is given, or that it is no allergy ("Vigamox (four times a day)", "Keflex (tolerated)")
_GIVEN = re.compile(r"\b(?:tolerat\w+|ok|okay|fine|none|no|not|never|negative|daily|bid|tid|qid|qhs|qd|q\d*h?|times?|hours?|hourly|bedtime|morning|night|day|week|today|tomorrow|now|od|os|ou|right|left|start\w*|continu\w+|stop\w*|hold|given|refill\w*|instead)\b", I)
_HOME = re.compile(r"\s*(?:(?:home|current|eye|glaucoma|topical|other) )*(?:med|drops?\b)", I)
_IN_BRACKETS = _DID_THAT | set("sob gi angioedema dyspnea skin facial tongue throat trouble shortness breathing breath dermatitis conjunctivitis follicular contact hyperemia redness confusion hallucinations constipation palpitations irritation blisters blistering".split())
# surely a reaction, not what is wrong today: behind a full stop "Allergic to PCN. Restasis, stinging." is the treatment
_SURE_DID = set("hives rash anaphylaxis anaphylactic swelling nausea vomiting itching angioedema wheezing diarrhea shock".split())


# talk about a drug and not about this patient: "Reactions to Eylea reviewed.", "Call for reactions to Vigamox."
_IN_GENERAL = re.compile(r"\b(?:people|patients|some|many|rare|uncommon|common|we|discuss\w*|review\w*|explain\w*|includes?|possible|potential|consent\w*|counsel\w*|understands?|warn\w*|told|call|watch|return)\b", I)


def _list_part(part: str, stop: str) -> tuple[list[str], bool] | None:
    """(the substances, is a reaction told) of a part that is nothing but a piece of an allergy list; None when one word of it is anything else ("Vigamox started", "Keflex tolerated", "timolol both eyes").
    A substance we do not know ("Demerol") stands alone between two ";" and is passed over: ([], False)."""
    if _NO_DRUG.fullmatch(part.strip()):
        return [], False
    if ":" in part or _HOME.match(part):                                       # "Allergies: sulfa; meds: timolol", "...; eye drops latanoprost"
        return None
    part = re.sub(r"\b(?:red|itchy|swollen|puffy|watery) (?:eyes?|lids?|eyelids?|lips?)\b", "swelling", part, flags=I)
    told, bare = _BRACKET.findall(part), re.sub(r"\b\d+(?:\.\d+)?\s*(?:%|mg\b)", " ", _BRACKET.sub(" ", part))
    if any(_GIVEN.search(x) for x in told) or stop == "." and any(not set(re.findall(r"[a-z-]+", x.lower())) & _IN_BRACKETS for x in told):
        return None
    words, names, other, i, did = _TOKEN.findall(bare), [], 0, 0, bool(told)
    while i < len(words):
        name, n = _names(words, i)
        other += not name and words[i].lower() not in _FILL | _DID_THAT | _FORMS | {"plus"}
        did |= words[i].lower() in (_SURE_DID if stop == "." else _DID_THAT)
        names, i = names + [name] * bool(name), i + (n or 1)
    if other:
        return ([], False) if stop == ";" and not names and other < 3 and not _GIVEN.search(bare) else None
    return (names, did) if names else None


def _joined(text: str) -> str:
    """The text with a comma where an allergy list goes on behind ";" or "."."""
    for m in reversed(list(_LIST_BEGINS.finditer(text))):
        at, first, heading = m.end(), _TOKEN.findall(m[0])[1:], ":" in m[0][:12]
        drug, new = any(_names(first, i)[0] for i in range(len(first))), ""     # "Allergic to cats; Pataday." is the treatment
        while text[at:at + 1] in (".", ";") and text[at:at + 1]:
            stop, again = text[at], None
            begin = at + 1 + len(re.match(r"\s*" if stop == ";" else r"[^\S\n]*", text[at + 1:])[0])      # one item on a line, with ";" behind it
            end = re.compile(r"[.;\n?]|$").search(text, begin).start()
            part = text[begin:end]
            if begin == at + 1 or text[end:end + 1] == "?":
                break
            if stop == "." and (again := _AGAIN.match(part)):
                part = part[again.end():]
            found = _list_part(part, stop)
            if not found or stop == "." and not found[0]:
                break
            names, told = found
            if names and not told:                                              # a bare name: a part of the list, or already the treatment ("Allergic to sulfa; Cosopt.")
                sorry = again and re.match(r"\W*(?:no|sorry|actually|wait|i mean)", again[0], I)
                if not (drug and sorry) and set(names) - (CULPRITS if stop == ";" and drug and heading else _ON_LISTS | _OFTEN | _SKIN if stop == ";" else _ON_LISTS | _SKIN if again or re.search(r"\btoo\W*$", part, I) else _ON_LISTS - {"aspirin"}):
                    break
            drug = bool(names) or drug and bool(_NO_DRUG.fullmatch(part.strip()))      # behind a word we do not know only what is surely an allergy: it may be a finding
            new = ", " + part.strip()
            text, at = text[:at] + new + text[end:], at + len(new)
    return text


# "Her throat closed up with penicillin", not the moon face of prednisone and not "swollen after Keflex was stopped"; "face swollen on Keflex" may be the infection it is given for
_THROAT = re.compile(r"\b(?:throat|face|lips?|tongue) (?:(?:got|was|were|became) )?(?:(?:closed|closes|swelled|swells|swole|blew)(?: up| shut)? (?:with|from|after|on|when (?:she|he|i|they) (?:took|takes|had|got|used))|swollen(?: up| shut)? (?:with|from|after|when (?:she|he|i|they) (?:took|takes|had|got|used))) (?:taking |using |a |an |the |her |his )?([a-z][a-z-]+)(?! (?:(?:was|were|is|has been|had been|got) )?(?:stop\w*|end\w*|finish\w*|surgery|withdraw\w*|h[eo]ld|taper\w*))\b", I)
_MOON = re.compile(r"steroid|predni|medrol|cort(?:ef|isone)|^dexameth|decadron|deltasone|rayos", I)
_ON_THE_LIST = re.compile(r"^\W*(?:please )?(?:put|add|enter) ((?:[\w-]+,? ){1,6}?)(?:to|on|onto|in) (?:the |her |his |their )?(?:allergy list|allergies|list of allergies)(?:,? please)?\W*$", I)


_ALLERGY_NEAR = re.compile(rf"{ALLERGY.pattern}|{CANNOT.pattern}|allerg|\b(?:{'|'.join(sorted(_REACT - {'breathing', 'breathe'}))}|breaks?|broke|react\w*)\b", I)


_HEADING = re.compile(r"\ballerg(?:ies|y|ic)(?:(?: (?:are|is|to|include))?(?: as follows| the following(?: (?:drugs|medications|medicines))?)| (?:per|from|on) (?:the |her |his )?(?:old )?(?:chart|patient|records?|file)| ?\(\d+\)) ?:", I)
_BULLET = r"(?:[-*\u2022\u2013]|\d{1,2}[.)])"
# The heading opens its line or sentence: "Seasonal allergies:", "Plan for allergies:" stand over treatments, and "- allergies" without a colon is one of the patient's diseases.
_BULLETS = re.compile(rf"(?:((?:^|\n|[.;!] )[^\S\n]*(?:(?:he|she|patient|pt|is|has|are|not|no|the|his|her|known|current|all|drug|medication|medicine|food|and|&|/) ?)*)(?:allergies include|allergic to|allergies|allergy) ?:"
                      rf"|((?:^|\n)[^\S\n]*(?:drug |medication )?)allergies(?= ?\n))((?:\s*{_BULLET}[^\S\n]*(?!\d)[^\n]{{1,160}}(?=\n|$))+)", I)
_ITEM = re.compile(rf"\.?(?:(?:^|\n)\s*{_BULLET}|\s+\d{{1,2}}[.)])[^\S\n]*(?!\d)")      # "1. sulfa 2. latex", but "sulfa - no" is one
_YES_ITEM = re.compile(r"[\s:,-]*\byes\.?$", I)
# an item that denies itself says nothing about the ones below it: "- sulfa - no", "- Keflex - tolerated", "- no latex allergy"
_NO_ITEM = re.compile(r"(?:[\w%./ -]{2,40}?[\s:,-]+(?:is |was )?(?:no|negative|ok(?:ay)?|fine|tolerate[ds](?: (?:it|well|fine))?|not allergic|denies|denied)|(?:no|denies|nkd?a|nkma|none)\b[^,;()]*)\.?", I)
_NOW_MEDS = re.compile(r"(?:\w+ )?(?:meds?|medications?|medicines?|drops?|plan|problems?|pmh|assessment)\b[^:\n]{0,20}:", I)


def _in_a_row(text: str) -> str:
    """"Allergies:", then one below the other or numbered: the same list as "Allergies: sulfa, penicillin"."""
    def row(m):
        items = [x.strip() for x in _ITEM.split(m[3]) if x.strip()]
        end = next((i for i, x in enumerate(items) if _NOW_MEDS.match(x)), len(items))
        kept = [_YES_ITEM.sub("", x) for x in items[:end] if not _NO_ITEM.fullmatch(x)]
        return (m[1] or m[2] or "") + "Allergies: " + ", ".join(kept or ["none"]) + "".join(f"\n{x}" for x in items[end:])
    return _BULLETS.sub(row, _HEADING.sub("Allergies:", text))


def allergies(text: str) -> list[dict]:
    """[{substance, quote}], each substance once, in the order said. A misspelled name counts as what it may mean (spelling.py), with `written` = the word as it stands there and
    `unsure` = somebody has to say what is meant; of two drugs that fit both count."""
    text = _in_a_row(spelling.allergic(text))
    out = _allergies(text)
    if not _ALLERGY_NEAR.search(text):
        return out
    here = {a["substance"] for a in out}
    for other, swaps in spelling.variants(text):
        for a in _allergies(other):
            words = [swaps[w] for w in a["substance"].split() if w in swaps]
            if a["substance"] not in here:                                     # also a right name that stands behind a wrong one: "brimonadine, sulfa"
                quote = re.sub(r"[A-Za-z]+", lambda m: swaps[m[0]][0] if m[0] in swaps else m[0], a["quote"])      # noqa: B023
                out.append({**a, "quote": quote, **({"written": " ".join(w for w, _ in words), "unsure": not all(sure for _, sure in words)} if words else {})})
                here.add(a["substance"])
    return out


def _allergies(text: str) -> list[dict]:
    out: dict[str, tuple[str, bool]] = {}

    def heard(names, words):
        for n in names:
            kin = _relative(sent, (re.search(rf"\b{re.escape(n)}", sent, I) or re.search("$", sent)).start(), ctx)
            if n not in out or out[n][1] and not kin:
                out[n] = (_quote(words), kin)

    text = re.sub(r"\b(?:plus|as well as)\b", "and", re.sub(r"-(?=allergic\b)", " ", text, flags=I), flags=I)                      # "sulfa-allergic"
    for sent, question, ctx in _statements(_joined(text)):
        if question and ALLERGY.search(question) and not KIN.search(question) and not TREATED.search(question):        # "Any allergies?" "Yeah, sulfa."
            heard(_walk(sent, _YES, True), f"{question} {sent}")
        for m in ALLERGY.finditer(sent):
            before, after = sent[max(0, m.start() - 400):m.start()], sent[m.end():m.end() + 600]
            if m[0].lower().endswith("reactions") and _IN_GENERAL.search(sent) and not re.search(r"(?:\b(?:he|she|patient|pt)\b[^.;]*|^\W*)\b(?:has|had|have|having|reports?|reported|describes?|remembers|gets?|got) (?:\w+ ){0,3}reactions$", sent[:m.end()], I):      # "Reactions to latanoprost are rare."
                continue
            if m[0].lower() == "nkda" or _denied(before, after, m[0]):
                exc = re.search(r"\b(?:except|other than|besides|apart from)\b(?: for| to)?|\bbut(?: (?:s?he |they )?(?:is |are )?allergic(?= to\b)|(?= to (?:[\w-]+ ?){1,3}\W*(?:$|[,;])))", after, I)
                if exc:                                                               # "no known allergies except sulfa", "not allergic to sulfa but to codeine"
                    heard(_walk(after[exc.end():]), sent[max(0, m.start() - 40):])
                continue
            told = sent[max(0, m.start() - 60):]
            if m[0].lower() == "allergy" and re.search(r"\bnew (?:drug )?$", before, I) and after[:1] == "," and (_NEW_AND_WHAT.match(after) or (new := _list_part(re.sub(r",? stop (?:it|that)\b", "", after).strip(" ,."), ",")) and set(new[0]) & CULPRITS):      # "New allergy, moxifloxacin, rash." ("New allergy, Pataday." is the treatment)
                heard(_walk(after[1:]), told)
            elif not re.match(r"\s*(?:,|(?:and|or|for|(?:eye )?drops?|pills?)\b)", after):      # "itching from allergies, ketotifen twice a day" is the treatment
                heard(_walk(after, skip=bool(re.match(r"\s*(?:to\b|:|includ|are\b)", after))), told)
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
        for m in _AS_ONE.finditer(sent):                                      # "List penicillin as an allergy."
            heard(_walk(m[1], skip=False), sent[m.start():])
        for m in _ON_THE_LIST.finditer(sent):                                 # "Add brimonidine to the allergy list."
            heard(_walk(m[1], skip=False), sent[m.start():])
        for m in _NAMED_REACTION.finditer(sent):                              # "Sulfa: anaphylaxis"
            words = _TOKEN.findall(m[1])
            name = _names(words, len(words) - 1)[0]
            if name and not _denied(sent[max(0, m.start() - 400):m.start()], ""):
                heard([name], sent[max(0, m.start() - 60):])
        for m in re.finditer(r"\b(?:took|take|used?|after|on|with) ([a-z][a-z-]+)\b[^.;]{0,30}\b(?:face|throat|lips?|tongue)\b[^.;]{0,15}\b(?:swell\w*|swollen|clos\w+)|\b(?:gave (?:her|him|me)|after) ([a-z][a-z-]+) (?:once )?(?:and |then |,)?(?:she|he|i) (?:broke out|had (?:hives|a rash)|got (?:hives|a rash)|swelled)", sent, I):
            word = m[1] or m[2]
            if _names([word], 0)[0] and not (NOT.search(sent[max(0, m.start() - 400):m.start()]) if m[2] else _denied(sent[max(0, m.start() - 400):m.start()], "")) and not KIN.search(m[0]):      # "I took Septra and my face swelled up"
                heard([_names([word], 0)[0]], sent[max(0, m.start() - 60):])
        for m in _THROAT.finditer(sent):                                       # "Her throat closed up with penicillin"
            if (n := _names([m[1]], 0)[0]) and not (_MOON.search(n) or _denied(sent[max(0, m.start() - 400):m.start()], "")):      # not the moon face of prednisone
                heard([n], sent[max(0, m.start() - 60):])
        if (m := re.match(r"\W*([a-z][a-z-]+), (?:anaphylaxis|hives)\W*$", sent, I)) and _names([m[1]], 0)[0]:      # "Penicillin, anaphylaxis." and nothing else
            heard([_names([m[1]], 0)[0]], sent)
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
    "infected eye, eased": ("an infection in or around the eye, perhaps an earlier one", ""), "inflamed eye, eased": ("inflammation inside the eye, perhaps earlier or quiet", ""),
    "corneal ulcer": ("an infected corneal ulcer", ""), "corneal ulcer, eased": ("an earlier corneal ulcer", ""), "torn capsule": ("no intact posterior lens capsule", ""), "torn capsule, eased": ("an anterior chamber or sutured lens, or a torn capsule", ""),
}
# Before every injection somebody talks about infection: "risk of endophthalmitis", "call for any sign of infection". These words, in front of the disease
# or in its own part of the sentence, say that it is only talked about.
_INJECTED = r"injection|shot|" + "|".join(n for n, x in sorted(cds.NAMES.items()) if any("into the eye" in cds.DRUGS[i].risks for i in x))
_ADVICE = re.compile(r"\b(?:how (?:endophthalmitis|(?:an? )?infections?)|(?<!high )(?<!high-)risks?|rbas?|informed|exposed to|warned (?:about|of)|read about|scared of|afraid of|per ?cent|in the stud(?:y|ies)(?! eye)|otherwise you|consent\w*|parq|precautions?|warning signs?|prophyla\w+|such as|hand-?outs?|leaflets?|sheet|instructions?|(?:in|out of) (?:\w+ ){0,2}(?:hundred|thousand)|\d in \d[\d,]*|chances?|in case|benefits?|alternatives?|counsel\w*|educat\w+|"
                     r"return (?:if|for|with|precautions?|immediately|sooner)|come back|call (?:if|for|us|me|with|immediately)|watch(?:ing)? (?:\w+ ){0,4}(?:out )?for|how (?:often|likely|common|rare)|infections? like|red flags?|until proven|gone over with|"
                     r"(?:may|might|could|can|would) (?:also |then |even )?(?:get|develop|cause|lead|happen|occur|have|mean|follow)|(?:reduc\w+|lower\w*|minimi[sz]\w+|prevent\w*|avoid\w*) (?:the |any |your |her |his |an? )*(?:risks?|chances?|infections?|endophthalmitis)|against|as (?:\w+ )?cover|cover\b|people|patients|cases)\b", I)
# Weaker ones count only when no eye is named with the disease: "discussed infection" is talk, "We talked about her iritis in the left eye" is a finding.
_TALK = re.compile(r"\b(?:discuss\w*|explain\w*|review\w*|worr\w+|fear\w*|concern\w*|could|can|may|might|would|if|unless|ask\w*|talk\w*|went over|mentioned|signs?|symptoms?|warn\w*|prevent\w*|avoid\w*|complications?|includ\w+|danger\w*|reduc\w+|lower the|lowers|minimi[sz]\w+|rare(?:ly)?|uncommon|"
                   r"understands?|aware|told|big one)\b", I)
_SEEN = re.compile(r"\b\d(?:\.\d)? ?\+|\b(?:\d|one|two|three|four) plus\b|\b(?:active|purulent|hypopyon|kps?|flare|vitreous tap|tap and inject|i (?:can )?see|there (?:is|are)|(?:this|it|that) is|shows?|has|got)\b", I)      # an exam sign: it is there


def _only_talk(sent: str, a: int, b: int, eye: bool, near: bool = False) -> str:
    """Is an infection or inflammation of the eye at sent[a:b] part of a consent talk or of advice? "yes"; "maybe" when it also names the eye: then it
    becomes a quiet line; "" for a finding. `near`: another part of the sentence names an eye ("Left eye pain, anterior uveitis, return if worse"). A word that is not in these lists never makes it silent."""
    before, after = sent[max(0, a - 300):a], sent[b:b + 200]
    own = re.split(r"[,;:]", before)[-1] + sent[a:b] + re.split(r"[,;]", after)[0]
    advice = _ADVICE.search(before) or _ADVICE.search(own) or not eye and _ADVICE.search(after)
    if re.search("purulent", sent[a:b], I):
        return ""
    if _SEEN.search(own.replace(sent[a:b], " ")) and not _ADVICE.search(own) or _SEEN.search(re.split(r"[;:]", after)[0][:80]) and eye:
        return ""
    if near and not eye:
        told = re.split(r"[,;:]", before)[-1] + sent[a:b]
        return "yes" if _ADVICE.search(own) else "maybe" if _TALK.search(told) or _ADVICE.search(before) else ""
    if advice:
        return "maybe" if eye else "yes"
    return "" if eye else "yes" if _TALK.search(before) or _TALK.search(after) else ""


# Where a new statement begins inside a sentence: "not on timolol because of asthma", "no pain, history of COPD", "no known allergies past
# medical history asthma". Before "history of" stands no "no", else it is the denial itself.
_STARTS = re.compile(rf";|\b(?:due to|because|secondary to|but|except(?: for)?|other than|apart from|besides|since|however|though|although|positive for|diagnosed with|(?:past )?medical history|pmh|it(?:'s| is)|which includes|and (?:has|had|reports?|uses|takes))\b(?! (?:not|no)\b)|\bhistory of\b|"
                     r"(?<!if )(?<!when )(?<!unless )\b(?:she|he|i|they|patient|pt|you|the patient)(?:'s|'ve)? (?:also |now |already |then |still |both |himself |herself |myself )*(?:reports?|has|is|had|have|does have|do have|am|are|gets?|uses)\b(?! not?\b)", I)
_DENIES = re.compile(r"\b(?:no|not(?! only)|never|den(?:y|ies|ied|ying)|without|isn'?t|aren'?t|doesn'?t|don'?t|didn'?t|hasn'?t|haven'?t|wasn'?t|cannot|can'?t|ruled out|excluded|neg(?:ative)? for|free of|nor|neither|absence of|rather than|instead of|misdiagnosed with|outgr[eo]w\w*)\b", I)
# a "no" that is about something else: "no improvement of the ulcer", "not well controlled asthma", "no inhaler for COPD"
_OTHER_NO = re.compile(r"\b(?:no|not|never|without|isn'?t|hasn'?t|doesn'?t|don'?t)\b (?:[\w-]+ ){0,2}?(?:understand|know|improve\w*|change|better|well|controlled|heal\w*|resolv\w*|inhalers?|oxygen|o2|hospitali\w+|admi\w+|flares?|exacerbations?|increase\w*|worse\w*|compliant|takes?|taking|use|using|wearing|treatment|meds?|medications?)\b(?! or\b| nor\b|/)", I)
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


_BARE_SIDE = re.compile(r"\bon the (?:right|left)\b|\b(?:right|left)\W+(?:\w+\W+)?$|^\W*(?:right|left)\b", I)
# An eye that is named only as the place of the injection names no finding: "Eylea left eye, endophthalmitis risk explained"
_INTO = re.compile(rf"\b(?:inject\w*|{_INJECTED}|given|procedure|consent\w*)\b", I)
_SIDE = r"(?:od|os|ou|(?:right|left|both)(?: (?:upper|lower))?(?: (?:eyes?|(?:eye)?lids?|cornea))?)"
_BOTH_NAMED = re.compile(rf"^\W*(?:(?:started|began|of|in|on|the|her|his|upper|lower) )*{_SIDE}\b\W*(?:(?:and|then|now|also|to|a|lesser|degree|first|extent|has|have|spread|later|in|on|the|her|his|last|this|week|month|no|sorry|correction|i|mean|meant|less|more|so|than|plus|with|milder|started)\b\W*)*{_SIDE}\b(?=\W*$|[.,;)]|\W+(?:also|too|as well|involved|is (?:also|worse|involved|starting)|worse|more|now|today|since|for|with (?:purulent|discharge|pus))\b)(?! ?,? (?:is |was |now )?(?:clear|quiet|normal|fine|resolved|gone|healed|unaffected|spared|not)\b)", I)
_NO_HISTORY = re.compile(rf"(?:{_DENIES.pattern}|\b(?:family|fam|paternal|maternal)\b)(?: (?:any|a|an|known|past|prior|previous|personal|family|or|and|significant|relevant|have|has|having|give|report|definite|strong|such))*\W*$", I)


# "His wife noticed a stye on his left lid", "Mother brings him in for pink eye": the relative tells it. A second relative behind it ("reports that her sister has") leaves it open.
_TELLS_OF = re.compile(r"^[^,;]*?\b(?:mother|mom|father|dad|sister|brother|son|daughter|wife|husband|aunt|uncle|grand\w+|cousin|friend|partner|boyfriend|girlfriend|nurse|roommate|neighbou?r)\b(?: at the \w+| today)? "
                       r"(?:notic\w+|saw|sees|found|finds|worr\w+|(?:is |was )?(?:worried|concerned)|brings?|brought|reports?|reported|says?|said|thinks?|told|tells|noted|pointed out|called about)\b(.*)$", I)


def _begins(before: str) -> int:
    """Where the statement that holds the disease begins."""
    return max((m.end() for m in _STARTS.finditer(before) if "history" not in m[0].lower() or not _NO_HISTORY.search(before[:m.start()])), default=0)


def _not_theirs(sent: str, a: int, b: int, found: bool = False, in_eye: bool = False) -> bool:
    """Is the disease named at sent[a:b] denied, somebody else's, or only talked about? A "no" holds inside its own part between commas; across
    commas only while a plain list goes on ("Denies asthma, COPD, or heart failure"). When unsure the answer is no: a warning too many is one press.
    `found`: it stands beside an eye, so "discussed the iritis in her left eye" is a finding."""
    before, after = sent[max(0, a - 400):a], sent[b:b + 200]
    if in_eye and re.match(r" (?:specialist|clinic|labs?|screening|cover)\b", after, I):
        return True
    if _AFTER.match(after) or _KIN_HAS_IT.match(after) or not found and _ABOUT_AFTER.match(after):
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
    if in_eye and (re.search(r"\b(?:gave|passed|infected) (?:me|her|him|it)\b[^,;]*$|\bhis (?:wife|mother|daughter|sister)\b.*\bhis (?:\w+ )?$|\bher (?:husband|father|son|brother)\b.*\bher (?:\w+ )?$", own, I)):
        return False                                                          # "Her grandson gave her pink eye", "His wife puts the drops in for his iritis"
    if found and _KIN.search(own):
        told = _TELLS_OF.match(own)
        if told and not _KIN.search(told[1]):
            return False
    if not found and _ABOUT.search(before[start:]) and not re.search(r"\b(?:his|her|my|your) (?:\w+ )?$", own, I) or _KIN.search(own):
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
    text = spelling.illness(text)
    last, missed = "", {}
    said_last = ""
    for sent, _, ctx in _statements(text):
        before_it, said_last = said_last, sent
        if missed and re.match(r"\W*(?:me,? too|so do i|same (?:here|with me)|i (?:have|had|got) it,? (?:too|as well))\b", sent, I):       # "My father had heart failure. I got it as well."
            out.update({g: v for g, v in missed.items() if g not in out})
        missed = {}
        # "My mother has glaucoma. She also has asthma.", "My dad passed last month. He had heart failure."
        hers = bool(re.match(r"(?:she|he) also\b", sent, I) and _KIN.search(last) or re.match(r"(?:she|he)\b", sent, I) and re.match(rf"(?:\w+, )?my (?:\w+ )?{dx.KIN}\b", last, I) and _HAS_IT_THEN.match(sent, re.match(r"\w+", sent).end())) and not re.search(r"\bI(?:'ve)? (?:also )?(?:have|had|got)\b", sent)
        last = sent
        whole, parts = sent, set()
        for group, a, b in dx.named(whole, told=True):
            if len(whole) > 1500:                                             # one endless sentence must not make this slow
                sent, a, b = whole[max(0, a - 600):b + 600], min(a, 600), min(a, 600) + b - a
            if group not in SPOKEN and not group.startswith("kidney") or out.get(group, ("", "OD"))[1] is None:      # said before, of either eye
                continue
            part = (group, len(re.findall("[,;:]", sent[:a])), a // 600 if len(whole) > 1500 else 0)
            if part in parts and dx.DISEASES[group][3]:                       # "On the right, iritis with 1+ cell" is one finding
                continue
            parts.add(part)
            before = sent[max(0, a - 40):a]
            if group == "pregnancy" and (re.search(r"\b(?:get|gets|getting|become|becomes|becoming|were|(?<!out she )(?<!out i )was)\W+$|\b(?:if|when|before|unless) (?:you|she|they|i)(?:'re| are| is|'s)?\W+$", before, I) or re.match(r"\W+(?:last|before|\w+ (?:years?|months) ago|in \d{4})\b", sent[b:], I) or re.search(r"\bbeen\W+$", before, I) and not re.match(r"\W+(?:for|since)\b", sent[b:])
                                         or sent[a:b].lower() == "pregnancy" and not _PREGNANCY_NOW.match(sent[b:])):
                continue                                                      # "do not get pregnant on this", "been pregnant twice", "during her pregnancy"
            if group == "narrow angle" and re.match(r"\W+(?:risk|symptoms?|(?:warning )?signs?|precautions?)\b", sent[b:], I) or group == "kidney" and re.search(r"\boff\W+$", before, I):
                continue
            in_eye = group in dx.INTO_THE_EYE or group == "corneal ulcer"
            near = re.split("[,;]", sent[:a])[-1] + sent[a:b] + re.split("[,;]", sent[b:])[0]
            others = [x for i, x in enumerate(re.split("[,;:]", sent[:a])[:-1] + re.split("[,;:]", sent[b:])[1:]) if dx.sides(x) and not _INTO.search(x)] if in_eye else []
            at_eye = in_eye and bool(dx.sides(near) or dx.JUST_AN_EYE.match((re.split("[,;]", sent[b:]) + [""])[1]) or _BARE_SIDE.search(near))
            talk = _only_talk(sent, a, b, at_eye, bool(others)) if in_eye else ""
            if in_eye and re.search(r"\b(?:risks?|rba|discussed|consent)\b.*\bincl\W*$", before_it, I):
                talk = "yes"                                                  # "RBA discussed incl. endophthalmitis, RD": the period ends the sentence
            mine = bool(re.search(r"\bmy $", sent[:a], I))                     # "My daughter is a nurse. She told me my asthma ..."
            if hers and not mine or _not_theirs(sent, a, b, at_eye or bool(others), in_eye) or talk == "yes":
                if group in SPOKEN and _KIN.search(sent[:a]):
                    missed[group] = (_quote(f"{sent} (the patient has it too)"), None)
                    if kin is not None and in_eye and at_eye and talk != "yes":
                        kin.setdefault(group, _quote(sent[max(0, a - 60):]))      # it stands beside an eye: a quiet line, never nothing
                    if re.search(r"^[^.;]*\b(?:so do i|me,? too|so am i|(?:and|as) i do,? too|(?:and |, ?)now (?:i|she|he) (?:have|has|got) (?:it|one)|and i(?: do)? (?:too|as well)|i have it (?:too|as well))\b", sent[b:], I):       # "My husband has asthma and so do I."
                        out.setdefault(group, missed[group])
                continue
            if _relative(sent, a, ctx):
                if kin is not None:
                    kin.setdefault(group, _quote(sent[max(0, a - 60):]))
                continue
            if group in ("infected eye", "inflamed eye") and re.search(r"\b(?:had|got) (?:\w+ ){0,3}$", sent[:a], I) and re.match(r"\s+(?:after|from|with|to) (?:the |her |his |an? |last )*(?:%s)\b" % _INJECTED, sent[b:], I) and not re.search(r"\b(?:still|now|persist\w*|ongoing|week|days?|since|today|(?:mon|tues|wednes|thurs|fri|satur|sun)day|yesterday)\b", sent[b:], I):
                group += ", eased"                                            # "She had uveitis after Eylea": the reaction to a drug of the past
            if talk == "maybe" and group + ", eased" in dx.DISEASES:
                group += ", eased"
            eye = None
            if dx.DISEASES[group][3]:
                left, right = re.split(r"[,;]|\band\b", sent[:a])[-1], re.split(r"[,;]|\band\b", sent[b:])[0]
                own = left + sent[a:b] + right
                bare = {x.lower() for x in re.findall(r"(?<!that's )(?<!all )\b(right|left)\b(?! now\b| away\b| (?:eye|cornea|angle)s?\b)", own, I)}      # "the right shows a dendrite"
                at_it = re.search(r"(?:^|[:;,]\s*|\b(?:an?|exam|shows|has|on the) )(right|left)(?:\s*[:,])?\s+(?:\w+ )?$", sent[:a], I)      # "Right preseptal cellulitis", "right stye", "Right: conjunctivitis"
                bare |= {at_it[1].lower()} if at_it else set()
                if at_it and not dx.sides(own):
                    own = f"the {at_it[1]} {own}"
                earlier = re.split("[,;]", sent[:a])
                if not dx.sides(own) and len(earlier) > 1 and dx.sides(earlier[-2]) and dx.JUST_AN_EYE.fullmatch(earlier[-2]) and not dx.JUST_AN_EYE.fullmatch((re.split("[,;]", sent[b:]) + [""])[1]):
                    own = earlier[-2] + own                                   # "Right eye, viral conjunctivitis, and left eye clean"
                eye = "".join(dx.sides(own)) or ("" if len(bare) > 1 or bare and not re.search(r"\bthe (?:right|left)\b", own, I) else "OD" if "right" in bare else "OS" if bare else "".join(dx.sides(" , ".join(x for x in re.split("[,;]", sent) if not dx.WELL.search(x)))))
            also = re.search(r"\b(?:and now|now|active|still|new)(?: also| one| on| in| the)* (left|right|os|od)\b", sent[b:], I) if in_eye else None
            if also and eye and eye != {"r": "OD", "l": "OS"}.get(also[1][0].lower(), also[1].upper()):
                eye = None                                                    # "Iritis resolved OD, active OS", "Stye right lid gone, now one on the left lid"
            if in_eye and eye in ("OD", "OS") and _BOTH_NAMED.match(sent[b:]) and len(dx.sides(_BOTH_NAMED.match(sent[b:])[0]) | {"OD" if x.lower() == "right" else "OS" for x in re.findall(r"\b(?:right|left)\b", _BOTH_NAMED.match(sent[b:])[0], I)}) == 2:
                eye = None                                                    # "Iritis OD and OS", "right eye, no sorry, left eye"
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
    return {g: v for g, v in out.items() if g in SPOKEN and not (g.endswith(", eased") and out.get(g.removesuffix(", eased"), ("", "no"))[1] in (None, v[1]))}


_ID = {"lung": "saidlungs", "infected eye": "saideyeinf", "infected eye, eased": "saideyeinfo", "corneal ulcer, eased": "saidulcero", "inflamed eye": "saideyeflam", "inflamed eye, eased": "saideyeflamo", "corneal ulcer": "saidulcer", "torn capsule": "saidcapsule", "torn capsule, eased": "saidcapsulo"}      # cds._rid keeps 12 letters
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
    return (group in here or group.endswith((" eye, eased", "ulcer, eased")) and group.removesuffix(", eased") in here or group == "narrow angle" and "narrow angle, eased" in here and not re.search(r"\b(?:again|recurr\w+|closed|occluded|acute)\b", words, I)) and (not dx.DISEASES[group][3] or eye is None or eye in dx.eyes(p))


def _said_id(group: str) -> str:
    return _ID.get(group) or "said" + re.sub(r"\W", "", group)


def names_of(text: str, problem_id: str) -> list[str]:
    """The words of `text` that name the disease of this alert: "bradycardia" and "heart block" warn about the same drugs, but are not the same news."""
    if not problem_id.startswith("said"):
        return []
    out, text = set(), spelling.illness(text)
    for a, b in sr.sentences(text):      # one by one: "No COPD.", "Her mother has COPD." name it and say nothing about this patient
        s = text[a:b]
        if any(_said_id(g) == problem_id for g in diseases(s)):
            out |= {" ".join(s[x:y].lower().split()) for group, x, y in dx.named(s, told=True) if _said_id(group) == problem_id}
    return sorted(out)


# An allergy that is told and in which no substance is understood: "allergic to flubbox", "allergic to some antibiotic, she does not know which".
_TOLD = re.compile(r"\b(?:allergic to|allerg(?:y|ies) to|(?:drug )?allergies ?:|intoleran(?:t|ce) (?:of|to)|(?:bad|severe|allergic) reactions? to)(?![a-z])", I)
_ENDS = re.compile(r"[,;:.()?!/&\n]|\b(?:allerg\w+|and|or|but|because|since|so|with|which|that|it|he|she|they|we|i|when|as|from|in|on|at|causes?|caused|gave|gives|makes?|made|years?|today|now|then|start\w*|stop\w*|use|switch\w*)\b", I)
_VAGUE = re.compile(r"\W*(?:[\w-]+ ){0,4}(?:antibiotics?|an(?:a)?esthetics?|painkillers?|(?:eye ?)?drops?|medicines?|medications?|drugs?|pills?|ointments?|something)\W*", I)


_STAND_INS = ("penicillin", "codeine", "vancomycin", "cephalexin", "erythromycin", "ibuprofen", "aspirin", "doxycycline")


def unread(text: str) -> list[str]:
    """The words of an allergy that nobody here can read, as they were said: a word that is none we know, or "some antibiotic". Not what is no medicine (cats, latex), nor another real one (Demerol).
    A strange word is one when a known drug in its very place would be read as an allergy: so every wording that counts for a drug counts here too."""
    text, out = _in_a_row(spelling.allergic(text)), []
    if not (near := [*_ALLERGY_NEAR.finditer(text)]):
        return out
    for sent, _, ctx in _statements(text):
        for m in () if sent.endswith("?") else _TOLD.finditer(sent):
            stop = _ENDS.search(sent, m.end())
            x, before = sent[m.end():stop.start() if stop else len(sent)][:80], sent[max(0, m.start() - 400):m.start()]
            words = _TOKEN.findall(x.replace("-", " "))
            if _VAGUE.fullmatch(x) and not any(_names(words, i)[0] or spelling.strange(words[i]) for i in range(len(words))) and not (stop and (stop[0] in ":?" or stop[0].lower() in (",", "from") and allergies(sent))) and not (_denied(before, sent[m.end():], m[0]) or re.search(r"\b(?:any|who|who's|is (?:he|she|the patient)) $|^who\b", before, I) or _IN_GENERAL.search(before + m[0]) or _relative(sent, m.start(), ctx)):
                out.append(x.strip())
    held, odd = {a["substance"] for a in _allergies(text)}, list(dict.fromkeys(w.lower() for w in spelling.unreadable(" ".join(text[max(0, m.start() - 80):m.end() + 250] for m in near)) if not _BY_ITS_ENDING.fullmatch(w.lower())))
    stand = [x for x in _STAND_INS if x not in held and x not in text.lower()]
    for k in range(0, len(odd) if stand else 0, len(stand) or 1):
        as_drug = dict(zip(odd[k:], stand))
        read = {a["substance"] for a in _allergies(re.sub(r"[A-Za-z]+", lambda m: as_drug.get(m[0].lower(), m[0]), text)) if not a.get("kin")}      # noqa: B023
        if hit := [w for w, x in as_drug.items() if x in read]:
            one = "|".join(sorted(hit, key=len, reverse=True))
            out += re.findall(rf"\b(?:{one})(?: (?:{one}))*\b", text, I)
    return list({x.lower(): x for x in reversed(out)}.values())[::-1]


def unread_lines(lists: dict, text: str, meds: list[dict]) -> list[dict]:
    """One quiet line per allergy the drug checks cannot compare with what is prescribed or given today: silence would look like "checked"."""
    if not any((m.get("name") or "").strip() and not cds.only_stops(str(m.get("sig") or "")) for m in meds):
        return []
    said = [x for t in (text, *(lists.get("next_time") or ())) for x in unread(t)]
    chart = [a["substance"] for a in lists["allergies"] if cds.unread(a["substance"])]
    return [*({"id": f"cds:unread:said:{x.lower()[:40]}", "severity": "info", "message": f"An allergy was told that the drug checks could not read: \u201c{x}\u201d. Nothing was compared with it.", "source": f"today's words; {cds.RULES_VERSION}"} for x in dict.fromkeys(said) if not any(x.lower() in c.lower() for c in chart)),
            *({"id": f"cds:unread:chart:{x.lower().strip()[:40]}", "severity": "info", "message": f"The drug checks cannot read this entry of the allergy list: \u201c{x}\u201d. Nothing was compared with it.", "source": f"allergy list; {cds.RULES_VERSION}"} for x in dict.fromkeys(chart))]


def not_on_chart(lists: dict, text: str) -> tuple[list[dict], list[dict]]:
    """(allergies, problems) said today, or in a note for the next visit that is still open (next_time.py), and not covered by the chart, shaped like its records for cds.alerts.
    Each note is read by itself, so that it can neither soften nor take back what was dictated, nor the other way round."""
    new, found = _not_on_chart(lists, text)
    for words in lists.get("next_time") or ():
        more, ill = _not_on_chart(lists, words)
        for x in more + ill:
            x["in_note"] = True
        for a in more:
            same = next((x for x in new if x["allergy_id"] == a["allergy_id"]), None)
            if same is None:
                new.append(a)
            elif same.get("kin") and not a.get("kin"):         # "his wife is allergic to sulfa" today says nothing about his own
                new[new.index(same)] = a
        for p in ill:
            same = next((x for x in found if x["problem_id"] == p["problem_id"]), None)
            if same is None:
                found.append(p)
            elif p["why"] and not same["why"]:                 # the surer of the two counts
                found[found.index(same)] = p
            elif bool(p["why"]) == bool(same["why"]) and p["eye"] != same["eye"]:
                same["eye"] = None
    return new, found


def _not_on_chart(lists: dict, text: str) -> tuple[list[dict], list[dict]]:
    new = [{"allergy_id": "said" + a["substance"].replace(" ", ""), "reaction": None, "severity": None, "said": a["quote"], "substance": a["substance"], "kin": a.get("kin"), "written": a.get("written"), "unsure": a.get("unsure")}
           for a in allergies(text) if not _covered(a["substance"], lists["allergies"], a["quote"])]
    found, kin = [], {}
    own = diseases(text, kin)
    for group, (words, eye) in [*own.items(), *((g, (w, None)) for g, w in kin.items() if g in SPOKEN and g not in own)]:
        if not any(_holds(p, group, eye, words) for p in lists["problems"]):
            name, why = SPOKEN[group]
            found.append({"problem_id": _said_id(group), "code": None, "group": group, "description": name, "eye": eye,
                          "status": "active", "said": words, "why": "" if _UNSURE.search(words) or group not in own else why, "kin": group not in own})
    return new, found


OR = " or "
ALLERGY_TASK, DISEASE_TASK = "Allergy mentioned, not on the chart: ", "Mentioned, not on the problem list: "


def reminders(new_allergies: list[dict], new_problems: list[dict]) -> list[tuple[str, str, str]]:
    """[(title, the words, what the technician should do)] for what not_on_chart found."""
    ask = {}                                                                  # of one misspelled word one task, whatever it may mean
    for a in new_allergies:
        if not a.get("kin"):
            ask.setdefault(a["written"] if a.get("unsure") else a["substance"], []).append(a)
    return [*((ALLERGY_TASK + OR.join(a["substance"] for a in one), one[0]["said"], (f"ask what \u201c{one[0]['written']}\u201d is, then " if one[0].get("unsure") else "") + "record it on the chart (with the reaction)") for one in ask.values()),
            *((DISEASE_TASK + p["description"], p["said"], f"add it to the problem list ({p['why']})") for p in new_problems if p["why"])]


def recorded(title: str, lists: dict) -> bool:
    """Is what this reminder asks for on the chart now?"""
    if title.startswith(ALLERGY_TASK):
        return any(_covered(x, lists["allergies"]) for x in title.removeprefix(ALLERGY_TASK).split(OR))
    return any(title == DISEASE_TASK + name and any(_holds(p, group, None) or group == "kidney" and _holds(p, "kidney, unstaged", None) for p in lists["problems"]) for group, (name, _) in SPOKEN.items())


def as_read(a: dict) -> str:
    """"brimonidine (written brimonadine)"; the page takes it apart again (facts.ts readAs)."""
    return a["substance"] + (f" (written {a['written']}{', please check' if a.get('unsure') else ''})" if a.get("written") else "")


def names(lists: dict, text: str) -> dict:
    """What was said today and is not on the chart, for the page: {"allergies", "problems", "unread"}. The drug checks look for the first two; relatives' are left out."""
    al, pr = ([x for x in found if not x.get("kin")] for found in not_on_chart({**lists, "next_time": []}, text))
    return {"allergies": [as_read(a) for a in al], "problems": list(dict.fromkeys(p["description"] for p in pr)), "unread": list(dict.fromkeys(unread(text)))}


def alerts(lists: dict, text: str, meds: list[dict]) -> list[dict]:
    """cds.alerts for the chart and for what was said today."""
    al, pr = not_on_chart(lists, text)
    return cds.alerts(lists["allergies"] + al, lists["problems"] + pr, meds) + unread_lines(lists, text, meds)
