"""Does the note agree with itself? An eye whose finding is written as entirely normal, and an assessment that says that
very structure of that eye is diseased ("cornea OS clear" and "corneal ulcer left eye").

Why: every other check compares the note with the dictation. A physician who misspeaks an eye, or leaves a normal exam in
place, dictates BOTH sentences, so each of them is supported and the note was signed without a question. The dangerous
form is the swapped eye: fluid written for the right macula, wet AMD and the injection for the left.

Rules:
- Pure and deterministic. It only ever ADDS a question; it changes nothing and says nothing about which side is right.
- The finding must be normal in EVERY word (a whitelist): "clear centrally", "flat, few drusen", "no view" stay silent.
- The assessment must state the disease plainly, now, for that eye. An eye it cannot attach with confidence is not guessed.
- Disease that treatment can make invisible (wet AMD, iritis, conjunctivitis ...) is asked about only when the OTHER eye shows
  it, or when it is called new or active: "wet AMD OD, continue Eylea" beside a dry macula is an everyday note.
- It judges the note as submitted, so correcting either side answers the question (signing.review_final).
- Silence is not proof that a note agrees with itself.
"""
import re

from . import diagnoses, scribe_review as sr

CODE = "exam_vs_assessment"
I = re.I

# ---------------------------------------------------------------- the exam: normal in every word

NORMAL = set("""normal clear clean quiet deep depth formed flat dry attached sharp healthy intact unremarkable wnl within limits and compact smooth caliber course exam
    is are of the all with on for age seen noted good well perfused round regular reactive full od os ou right left both eye eyes bilaterally margins margin borders rim
    foveal reflex contour light position depression scleral cornea lens lenses macula fovea periphery retina vitreous optic nerve disc disk lids lashes iris vessels
    conjunctiva sclera anterior chamber transparent distinct neuroretinal cup to""".split())
COLOUR = {"conjunctiva": {"white"}, "optic_nerve": {"pink"}, "lens": {"phakic"}}      # a white lens or a pink conjunctiva is not normal
_LESION = (r"(?:(?:sub|intra)?retinal |macular |corneal |epithelial |fluorescein )?(?:fluid|srf|irf|tears?|breaks?|holes?|detachments?|r[dt]|cells?|flare|kps?|spk|o?edema|defects?|infiltrates?|"
           r"stain(?:ing)?|ha?emorrhages?|heme|exudates?|drusen|[cd]me|csme|injection|pallor|cupping|nv[dei]|neovasc\w+|rubeosis|opacit\w+|cataracts?|lesions?|ulcers?|abrasions?|discharge|"
           r"debris|hypopyon|hyphema|synechiae?|swelling|pathology|abnormalit\w+|scars?|haze)")
ABSENT = re.compile(rf"\b(?:no|without)\s+(?:(?:evidence of|signs? of|any)\s+)?(?:h/t/d\b|(?:{_LESION}(?:\s*,\s*{_LESION})*\s*,?\s+or\s+)?{_LESION}(?:\s*/\s*{_LESION})*)\b|\b0 (?:cells?|flare)\b", I)
SHORT = [(re.compile(a, I), b) for a, b in ((r"\bd\s?(?:&|and|/)\s?q\b", "deep quiet"), (r"\bw\s?(?:&|and|/)\s?q\b", "white quiet"), (r"\b(?:x\s?)?360(?: degrees)?\b", " "))]


IMPLANT = {"pciol", "pcio", "iol", "posterior", "centered", "capsule", "open"}      # normal beside "PCO", never beside "cataract"


def is_normal(value: str | None, structure: str = "", also=frozenset()) -> bool:
    """Every word of the finding says normal."""
    left = value or ""
    for rx, plain in SHORT:
        left = rx.sub(plain, left)
    left, none = ABSENT.subn(" ", left)
    ws = re.findall(r"[^\W\d_]+|\d+(?:\.\d+)?", left.lower())
    if structure == "optic_nerve":
        ws = [w for w in ws if w not in ("c", "d", "cd", "cdr", "ratio")]
        ws = [w for w in ws if not re.fullmatch(r"0?\.\d+", w)]      # "0.3": the cup
    return bool(ws or none) and all(w in NORMAL or w in COLOUR.get(structure, ()) or w in also for w in ws)


# ---------------------------------------------------------------- the assessment

ALWAYS, SWAP = True, False
PCO = r"\b(?:pco\b"
# structure | what the assessment calls it | words the normal finding must hold (None: any) | what an eye that has it shows |
# ALWAYS: a normal finding is asked about; SWAP: only when the other eye shows the disease, or it is called new or active
PAIRS = [(f, re.compile(rf"\b(?:{d})", I), re.compile(rf"\b(?:{n})\b", I) if n else None, re.compile(rf"\b(?:{o})", I), when) for f, d, n, o, when in (
    ("cornea", r"cornea\w* (?:\w+ ){0,2}?(?:ulcer|abrasion|o?edema|infiltrate|perforation|laceration|foreign body)|"
               r"(?:fungal|bacterial|infectious|microbial|herpetic|central|peripheral|marginal|perforated) (?:corneal )?ulcer|ulcer (?:(?:of|in|on) )?(?:the )?(?:right|left) cornea|"
               r"(?<!punctate )(?<!exposure )(?<!neurotrophic )keratitis\b(?! sicca)|dendrit\w+|epithelial defect|bullous keratopathy",
     None, r"infiltrat|ulcer|defect|o?edema|abrasion|fb\b|foreign|dendrit|thin|haze|lacerat|perforat|opacit|bullae", ALWAYS),
    ("cornea", r"keratoconus", None, r"steep|cone|striae|fleischer|thin|scar|ectasia", SWAP),
    ("lens", r"(?<!secondary )(?<!after-)(?<!after )cataracts?\b|nuclear scler\w+|nsc?\b", None, r"\d\+|nsc?\b|p?sc\b|scler|cataract|cortical|dense|white|brunesc|opac|mature", ALWAYS),
    ("lens", r"pco\b|(?:posterior )?capsul\w+ (?:opaci\w+|haze)", None, r"pco\b|opaci|haze", SWAP),
    ("anterior_chamber", r"hyphema|hypopyon|endophthalmitis", r"quiet|q|clear|normal|unremarkable|no cells?", r"cells?|hypopyon|hyphema|blood|heme|layer|fibrin", ALWAYS),
    ("anterior_chamber", r"(?<!posterior )(?<!intermediate )uveitis|iritis\b|iridocyclitis", r"quiet|q|clear|normal|unremarkable|no cells?|0 cells?", r"cells?|flare|kps?\b|fibrin|synech", SWAP),
    ("anterior_chamber", r"narrow angles?|(?:acute )?angle[- ]closure", "deep|d|normal", "shallow|narrow|flat", SWAP),
    ("macula", r"(?:full[- ]thickness )?macular hole|ftmh\b", None, r"\w*hole|ftmh", ALWAYS),
    ("macula", r"macular? (?:o?edema|thickening)|(?:ci-?|c?s?)[dc]me\b|csme\b|(?:sub|intra)retinal fluid|central serous|cscr?\b", None, r"fluid|[si]rf\b|o?edema|[dc]me\b|cyst|thick|exudat|detach|serous|elevat", SWAP),
    ("macula", r"(?:wet|exudative|neovascular) (?:amd|armd|macular|age)|[wn]v?amd\b|choroidal neovasc\w+|cnvm?\b", None, r"fluid|[si]rf\b|ha?em|heme|cnv|o?edema|thick|exudat|detach|membrane", SWAP),
    ("macula", r"dry (?:amd|armd|macular|age)|geographic atrophy|(?<!disc )(?<!disk )(?<!nerve )(?<!head )drusen", None, r"drusen|rpe\b|atroph|mottl|pigment", SWAP),
    ("macula", r"erm\b|epiretinal membrane|(?:macular )?pucker", None, r"erm\b|membrane|pucker|stria", SWAP),
    ("periphery", r"(?:rhegmatogenous |tractional )?retinal? (?:\w+ )?(?:detachment|tear|break|hole)s?|(?:horseshoe|flap) tears?|(?:rr?d|trd|hst)\b", None, r"tears?\b|detach|r?rd\b|holes?\b|breaks?\b|bullous|hst", ALWAYS),
    ("periphery", r"lattice", None, r"lattice", SWAP),
    ("periphery", r"(?:choroidal )?n(?:a)?ev(?:us|i)\b", None, r"n(?:a)?ev(?:us|i)\b|pigmented|lesion", SWAP),
    ("vitreous", r"vitreous (?:ha?emorrhage|heme)|vh\b|vitritis", None, r"ha?em|heme|blood|vh\b|rbc|cells?|haz", ALWAYS),
    ("vitreous", r"pvd\b|posterior vitreous detachment", None, r"pvd|weiss|detach", SWAP),
    ("optic_nerve", r"(?:optic )?(?:disc|disk|nerve)(?: head)? (?:o?edema|swelling)|papill?o?edema|papillitis", "sharp|normal|flat|healthy|unremarkable", r"swell|swollen|o?edema|blur|elevat|hyperem", ALWAYS),
    ("optic_nerve", r"optic (?:nerve |disc )?atrophy", "pink|normal|healthy|unremarkable", r"pale|pallor|atroph", ALWAYS),
    ("optic_nerve", r"n?aion\b|ischemic optic neuropathy|optic neuritis|(?:disc|disk|nerve(?: head)?) drusen", "sharp|pink|normal|healthy", r"swell|swollen|o?edema|blur|elevat|hyperem|pale|pallor|drusen|lumpy", SWAP),
    ("vessels", r"(?:retinal )?(?:artery|vein|venous|arterial) occlusion|[bch]r[av]o\b", None, r"ha?em|heme|tortu|dilat|attenu|occlu|box|narrow", SWAP),
    ("conjunctiva", r"subconj\w* ha?emorrhage", None, r"ha?em|heme|blood|red", ALWAYS),
    ("conjunctiva", r"conjunctivitis|(?:epi)?scleritis", None, r"inject|red|follic|discharge|chemosis|papill|ha?em|heme", SWAP),
    ("conjunctiva", r"pterygium", None, r"pteryg", SWAP),
    ("lids", r"chalazi\w+|hordeolum|styes?\b|(?<!pre)ptosis|ectropion|entropion", None, r"chalaz|hordeol|stye|nodule|bump|lump|ptosis|droop|tropion|swell|tender", ALWAYS),
    ("lids", r"blepharitis", None, r"scurf|collarette|crust|telang|mgd|debris|erythem|thick", SWAP),
    ("iris", r"rubeosis|iris neovasc\w+|neovasc\w+ of (?:the )?iris|nvi\b|posterior synech\w+", None, r"nv|rubeosis|neovasc|synech", ALWAYS),
)]
ANY_DISEASE = re.compile("|".join([diagnoses.DISEASE.pattern, *(rx.pattern for _, rx, *_ in PAIRS)]), I)
# "new" or "active" counts only right beside the disease: "new patient with wet AMD" and "previously active" say nothing about today.
_ACTIVE = r"(?:acute|new onset|active|worse(?:ned|ning)?|cent(?:er|ral)[- ]inv\w*|persistent)"
ACUTE = re.compile(rf"(?<!no )(?<!not )(?<!previously )\b(?:{_ACTIVE}|new(?! patient))\s+(?:\w+\s+){{0,2}}\x00[^\x01]*\x01|\x01\W*(?:(?:od|os|ou|(?:in |of )?(?:the )?(?:right|left|both) eyes?)\W+)?"
                   rf"(?:(?:is|now|still)\s+)?{_ACTIVE}\b(?!.*\b(?:baseline|now|previously|resolved|flat|dry)\b)", I)
# Said with the disease, or in a next sentence that names no other one: it is over, trivial, or treated, so a normal exam is no surprise.
# Not believed when the other eye shows the disease: then the eye may be the wrong one.
OVER = re.compile(r"(?<!not )(?<!not yet )(?<!never )(?<!un)(?:\b(?:resolved|resolving|heal(?:ed|ing)|clear(?:ed|ing)?|gone|closed|drained|lasered|repaired|removed|excised|extracted|quiet|quiescent|inactive|"
                  r"(?:well[- ])?controlled|improv\w+|better|in remission|s/p|status post|insignificant|trace|treated (?:with laser|in|last|previously|by)|(?:now |remains |is |oct )(?:dry|flat)|dry on|"
                  r"off (?:all )?(?:drops|treatment|steroids)|no (?:active|residual|recurr\w+|longer)|not (?:visually )?significant|(?:19|20)\d\d|last (?:week|month|year|visit)|(?:flat|dry|clear|quiet) now|intact|(?:weeks?|months?|years?) ago)\b"
                  r"|\bafter (?:\w+ ){0,2}(?:repair|ppv|vitrectomy|buckle|pneumatic|laser|lpi|extraction|phaco\w*|surgery|injections?)\b)", I)
NAMED_ONLY = re.compile(r"^\W*(?:(?:return|warning|and|,)\s+)*(?:precautions?|warnings?|symptoms?|signs|risks?|education|counsel\w*)\b", I)
OPERATED = re.compile(r"^\W*(?:surgery|extraction|repair|removal)\b(?!\W+(?:\w+\W+){0,4}?(?:scheduled|planned|tomorrow|next|recommended|discussed|offered|consult\w*|eval\w*))", I)
TALK = re.compile(r"\b(?:(?:call|return|come back|watch|look|monitor|check)\b[^.]*\b(?:for|if|with|any)|(?:precautions?|warnings?|signs?|symptoms?|risks?) (?:of|for)|doubt|told|post-?op\w*|po[dw]\W?#?\d+)\b[^.]*$", I)
# "Risks discussed, including endophthalmitis": a list of what could happen, when no eye is named with it.
CONSENT = re.compile(r"\b(?:risks?|benefits|alternatives|complications?)\b[^.]*(?:\b(?:including|include|such as|discussed|reviewed|explained)\b|:)[^.]*$", I)
# "No retinal tear, detachment or vitreous hemorrhage": the "no" covers the whole list, up to a word that starts something new.
DENIAL = re.compile(r"\b(?:(no|never)|without|negative for|denies|free of)\b", I)
LIST_ENDS = re.compile(rf"[;:]|\b(?:but|however|though|although|except|has|have|is|are|now|shows?|found|today|there|start|continue|due|with)\b|{sr.SIDE.pattern}", I)
JOINED = re.compile(r"\W*(?:and|with|plus|&)?\W*", I)
OWN_EYE = re.compile(rf"^\s*(?:(?:in|of|on|the)\s+)*{sr.SIDE.pattern[2:]}", I)      # "vitreous hemorrhage OS", with nothing in between
# Remarks after a comma that say nothing about whether the disease is there: consent talk, the suspected cause.
REMARK = re.compile(r",\s*(?:risks?|signs|symptoms|precautions?|warnings?|return precautions?|suspect(?:ed)? \w)[^.;\n]*", I)
JUST_BEFORE = re.compile(r"\b(?:right|left|bilateral)\s+(?!eyes?\b)(?:\w+\s+){0,2}$", I)


def _first(text: str) -> set[str]:
    m = sr.SIDE.search(text)
    return sr.sides(m[0]) if m else set()


def _marks(sent: str) -> list[tuple[int, int]]:
    return [m.span() for m in ANY_DISEASE.finditer(sent) if not m[0].lower().startswith("center")]      # "center involving" describes, it does not name


def _attached(sent: str, a: int, b: int, after: str) -> set[str] | None:
    """The eyes THIS disease (sent[a:b]) is said of; an empty set when the sentence names no eye; None when it cannot be told."""
    marks = _marks(sent)
    before = max((e for _, e in marks if e <= a), default=0)
    nexts = [(s, e) for s, e in marks if s >= b]
    rest = sent[b:nexts[0][0] if nexts else len(sent)]
    if fix := [m for m in diagnoses.FIX.finditer(rest) if sr.sides(rest[m.end():])]:
        return _first(rest[fix[-1].end():])                                     # "ulcer left eye, sorry, right eye"
    if diagnoses.FIX.search(after) and sr.sides(after) and diagnoses.FIXED_EYE.match(after):
        return _first(after)
    if inside := sr.sides(sent[a:b]):
        return inside                                                           # "ulcer right cornea"
    every = list(sr.SIDE.finditer(sent))
    if not every:
        return set()
    if marks and every[0].start() < marks[0][0]:                                # "Right eye: cataract, vitreous hemorrhage. ..."
        if own := OWN_EYE.match(rest):                                          # "OU NPDR, vitreous hemorrhage OS"
            return None if nexts else sr.sides(own[0])                          # "right eye cataract left eye ulcer": cannot be told
        return sr.sides([m[0] for m in every if m.start() < a][-1])
    while True:
        if eyes := _first(rest):
            return eyes
        if not nexts or not JOINED.fullmatch(rest):
            near = JUST_BEFORE.search(sent[before:a])                           # "cataract OD, left corneal ulcer"
            if near:
                return sr.sides(near[0])
            one = sr.sides(sent)                                                # "NAION left eye with disc edema"; else another disease's eye is not this one's
            return one if all(sr.sides(m[0]) == one for m in every) and re.search(r"\bwith\b[^,;]*$", sent[before:a], I) else None
        end = nexts.pop(0)[1]                                                   # "wet AMD and cataract OS"
        rest = sent[end:nexts[0][0] if nexts else len(sent)]


# Eye abbreviations, replaced by ones scribe_review.sides() reads. Same length, so places in the text stay the same.
EYES = [(re.compile(r"\bRE\b"), "OD"), (re.compile(r"\bLE\b"), "OS"), (re.compile(r"\bBE\b"), "OU"), (re.compile(r"\bR eye\b"), "OD   "), (re.compile(r"\bL eye\b"), "OS   "),
        (re.compile(r"\bo\.d\.", I), "OD  "), (re.compile(r"\bo\.s\.", I), "OS  "), (re.compile(r"\bo\.u\.", I), "OU  ")]


def _denied_in_a_list(sent: str, a: int) -> bool:
    neg = next(reversed(list(DENIAL.finditer(sent[:a]))), None)
    if not neg:
        return False
    run = sent[neg.end():]
    end = LIST_ENDS.search(run)
    run = run[:end.start()] if end else run      # "No iritis, corneal ulcer left eye" holds no "or": still asked about
    a -= neg.end()
    joins = list(re.finditer(r"\b(?:or|nor)\b" if neg[1] else r"\b(?:or|nor|and)\b", run, I))
    # the list ends with the item after its last "or": "No iritis or hypopyon, corneal ulcer left eye" still names an ulcer
    return a < len(run) and bool(joins) and (a < joins[-1].end() or "," not in run[joins[-1].end():a])


def _stated(rx: re.Pattern, original: str) -> list[tuple[str, set, bool, bool]]:
    """(the sentence, its eyes, is it called over, is it called new or active) wherever the assessment names the disease as present."""
    text = REMARK.sub(lambda m: "," + " " * (len(m[0]) - 1), original)
    for short, plain in EYES:
        text = short.sub(plain, text)
    spans, out = sr.sentences(text), []
    for at in [m[3] for m in diagnoses._mentions(rx, 0, text, "", limit=200) if m[0] == "plain"][:40]:
        i = next((k for k, (s, e) in enumerate(spans) if s <= at < e), None)
        if i is None:
            continue
        s, e = max(spans[i][0], at - 400), min(spans[i][1], at + 400)           # speech without a full stop: only what is near
        sent, a = text[s:e], at - s
        b = a + (len(m[0]) if (m := rx.match(text, at)) else 1)
        after = text[slice(*spans[i + 1])] if i + 1 < len(spans) else ""
        if NAMED_ONLY.match(sent[b:]) or OPERATED.match(sent[b:]) or TALK.search(sent[:a]) or _denied_in_a_list(sent, a):
            continue
        eyes = _attached(sent, a, b, after)
        if eyes is None or not eyes and CONSENT.search(sent[:a]):
            continue
        lead = re.split(r"[,;:]", sent[:a])[-1]
        tail = sent[b:next((x for x, _ in _marks(sent) if x >= b), len(sent))]
        over = OVER.search(sent[a:b] + tail) or tail == sent[b:] and not _marks(after) and OVER.search(after[:80])
        quote = " ".join(original[slice(*spans[i])].split())                    # whole: a confirmation is bound to these words
        out.append((quote, eyes, bool(over), bool(ACUTE.search(f"{lead}\0{sent[a:b]}\1{tail}"))))
    return out


def conflicts(findings: dict) -> list[tuple[str, str, str]]:
    """[(kind, exam field, message)] for the note's findings, one per field. The message quotes every sentence that disagrees, so a
    confirmation never covers one that was added later."""
    text, out = findings.get("assessment_text") or "", {}
    for fam, disease, needs, shows, when in PAIRS:
        val = {e: findings.get(f"{fam}_{e.lower()}") or "" for e in ("OD", "OS")}
        ok = {e for e, v in val.items() if is_normal(v, fam, IMPLANT if disease.pattern.startswith(PCO) else ()) and (needs is None or needs.search(v))}
        if not ok:
            continue
        stated = _stated(disease, text)
        named = set().union(*(eyes for _, eyes, _, _ in stated)) if stated else set()
        for said, eyes, over, active in stated:
            for e in sorted(eyes & ok if eyes else ok if len(ok) == 2 else set()):      # no eye named: only when neither eye shows it
                other = sr._other(e)
                swapped = bool(eyes) and other not in named and bool(shows.search(ABSENT.sub(" ", val[other])))
                if not swapped and (over or when is SWAP and not active):
                    continue
                quotes = out.setdefault(f"{fam}_{e.lower()}", (val[e], val[other] if swapped else "", []))[2]
                if said not in quotes:
                    quotes.append(said)
    return [("contradiction", f, f"{f}: the exam says \"{v}\"" + (f" ({'OS' if f.endswith('od') else 'OD'}: \"{o}\")" if o else "") +
             ", but the assessment says " + " and ".join(f"\"{q}\"" for q in qs) + ". Correct the one that is wrong") for f, (v, o, qs) in out.items()]
