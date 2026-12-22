"""Does the dictation really say this diagnosis? One look at every ICD-10 code of a draft, before it reaches the claim and
the patient's problem list, whatever produced the draft.

A code is asked about (never removed) when the physician's own words
- only name the disease as possible, suspected, to be ruled out, absent, a relative's, or over (removed, healed, repaired);
- deny it the last time they name it;
- never name it, or never name the kind the code stands for (wet AMD, proliferative, macular edema);
- name another eye.
Outpatient coding never reports an uncertain diagnosis (ICD-10-CM guidelines, section IV.H). Everything is judged for the
eye of the code and for each thing the code says ("proliferative", "macular edema") on its own. Pattern matching: silence
is not proof.
"""
import re

from . import coding, coverage
from . import scribe_review as sr

I = re.I
CHRONIC, STRICT = 1, 2      # CHRONIC: "history of" still means present. STRICT: the code stands for this very word, it must be heard.
CONCEPTS = [(re.compile(a, I), re.compile(rf"\b(?:{b})", I), flags) for a, b, flags in (
    # what the code's name says | how physicians say it
    (r"type 1 diabet", r"(?<!type 2 )(?<!type two )(?<!type ii )diabet\w*|dm1?\b|t1dm\b|iddm\b", CHRONIC),
    (r"type 2 diabet", r"(?<!type 1 )(?<!type one )(?<!type i )(?<!juvenile )diabet\w*|dm2?\b|t2dm\b|niddm\b", CHRONIC),
    (r"\bretinopathy", r"retinopathy|npdr\b|(?<!no )pdr\b|bdr\b|(?-i:DR\b(?!\.? [A-Z][a-z]))", CHRONIC | STRICT),
    (r"non-?proliferative", r"non-?\s?proliferative|npdr\b|background|bdr\b", CHRONIC | STRICT),
    (r"(?<!non)(?<!non-)\bproliferative", r"(?<!non-)(?<!non )proliferative|pdr\b|neovasculari[sz]ation|nv[de]\b", CHRONIC | STRICT),
    (r"(?:macular|cystoid) (?:o?edema|degeneration)(?= *(?:\(|$|,|;)|.*edema)(?<!related macular degeneration)",
     r"[dc]me\b|csm?d?me\b|irvine|cystoid|(?:w/|with|no|and) me\b|center[- ]involv\w*|(?:macul\w+|fove\w+|retinal) (?:\w+ ){0,2}?(?:o?edema|thickening|swelling)|"
     r"(?:o?edema|thickening|swelling) (?:\w+ ){0,5}?(?:macula|fovea)|"
     r"(?<=retinopathy with )o?edema", STRICT),
    (r"age-related macular|\bamd\b", r"(?:nv?|w|d)?ar?md\b|macular degeneration", CHRONIC),
    (r"(?<!non)(?<!non-)exudative|\bwet\b", r"wet\b|(?<!non-)(?<!non )exudative|neovascular (?:a|macul)|nvamd\b|wamd\b|cnvm?\b|choroidal neovasc", CHRONIC | STRICT),
    (r"non-?exudative|\bdry (?:amd|age|macular)", r"dry (?:amd|armd|age|macular deg|type|form|kind)|damd\b|(?:amd|degeneration)\W+(?:\w+ )?dry|non-?\s?exudative|drusen|geographic|atroph", CHRONIC | STRICT),
    (r"suspect|preglaucoma|borderline findings", r"suspects?\b|suspicio|pre-?\s?glaucoma|ocular hypertension|oht\b|borderline|narrow angles?|occludable|(?:possible|suspected|questionable) glaucoma|cupping|large cups?|c/d", STRICT),
    (r"steroid respon", r"steroid[- ]responders?\b", CHRONIC),
    # a growth nobody has named yet: only on the lids or the skin, a retinal or corneal lesion has other codes
    (r"neoplasm of unspecified behavior of bone, soft tissue", r"(?:suspicious |pearly )?(?:(?:lid|eyelid|brow|canthal|skin|cheek|facial) (?:lesion|growth|mass|tumou?r)s?\b|"
     r"(?:lesion|growth|mass|tumou?r)s? (?:is |are )?(?:on |of |in |at |along )?(?:the |her |his )?(?:right |left )?(?:upper |lower )?(?:eye)?(?:lids?|brow|canthus|cheek)\b)", 0),
    (r"ocular hypertension", r"ocular hypertension|oht\b", CHRONIC),
    (r"(?<!pre)glaucoma", r"(?:poag|ntg|nvg|pxg|pacg|cacg|aacg|coag|oag)\b|(?<!pre)(?<!pre-)glaucoma", CHRONIC),
    (r"after-cataract|other secondary cataract|capsul\w+ opaci", r"pco\b|capsul\w+|after-?cataract|secondary cataract", 0),
    (r"cataract", r"cataract|(?:ns|nsc|nso|psc|psco)\b|nuclear scler|cortical (?:change|opac|spok|catar)|(?:lens|lenticular) opacit|posterior subcapsular", 0),
    (r"dry eye|sicca", r"dry eyes?|dryness|eyes? (?:\w+ )?dry\b|sicca|(?:kcs|ded|des|mgd)\b|meibomian|evaporative", CHRONIC),
    (r"meibomian", r"mgd\b|meibomi", CHRONIC),
    (r"vitreous (?:degeneration|detachment|opacit)", r"pvd\b|vitreous (?:detach|degenerat|separat|syner|opaci|float)|syneresis|floaters?", 0),
    (r"retinal detachment", r"(?:rr|tr|e)?rd\b|retinal? (?:\w+ ){0,2}?detach|macula[- ]o(?:n|ff)\b", 0),
    (r"retinal (?:tear|break|hole)|(?:horseshoe|round) (?:tear|hole)", r"(?:retinal?|horseshoe|operculated|round|atrophic) (?:\w+ )?(?:tear|hole|break)|hst\b", 0),
    (r"angle[- ]closure", r"angle[- ]closure|[pca]?acg\b|narrow angle", CHRONIC),
    (r"crystalline deposits", r"asteroid", CHRONIC),
    (r"arter\w+ occlusion", r"[bch]?rao\b|arter\w+ (?:\w+ )?occlu", 0),
    (r"vein occlusion", r"[bch]?rvo\b|(?:vein|venous) (?:\w+ )?occlu", CHRONIC),
    (r"pucker|epiretinal", r"erm\b|pucker|epiretinal|membrane", 0),
    (r"central serous", r"cscr?\b|csr\b|central serous", 0),
    (r"macular (?:cyst|hole)", r"(?:lamellar |macular |ft?|pseudo)hole|ftmh\b|lmh\b|macular? \w* ?(?:hole|cyst)", 0),
    (r"ischemic optic", r"n?a?-?a?ion\b|ischemic optic", 0),
    (r"pigmentary retinal|retinitis pigmentosa", r"rp\b|retinitis pigmentosa", CHRONIC),
    (r"keratoconus", r"kcn?\b|keratocon|ectasia", CHRONIC),
    (r"iridocyclitis|uveitis", r"irid|iritis|uveitis", 0),
    (r"hordeolum|chalazion", r"hordeol|styes?\b|chalazi", 0),
    (r"diplopia", r"diplopia|double vision|sees? double|seeing double", 0),
    (r"vitreous hemorrhage", r"vh\b|(?:vitreous|vit) (?:ha?emorrhage|heme\b|bleed)", 0),
    (r"blepharitis", r"blephar|mgd\b|lid margins?|scurf|collarette|demodex", CHRONIC),
    (r"hypermetropia", r"hyper(?:metr)?opi|far-?\s?sighted", CHRONIC),
    (r"myopia", r"myop|near-?\s?sighted|short-?\s?sighted", CHRONIC),
    (r"presbyopia", r"presbyop|readers\b|reading glasses|bifocal|progressives", CHRONIC),
    (r"amblyopia", r"amblyop|lazy eye", CHRONIC),
    (r"ptosis", r"ptosis|ptotic|droop", 0),
    (r"epiphora|lacrimal duct", r"epiphora|tearing|watery|nasolacrimal|nldo\b", 0),
    (r"thyrotoxicosis|thyroid|graves", r"thyroid|graves|ted\b", CHRONIC),
    (r"hypertension", r"(?<!ocular )hypertension|htn\b|high blood pressure|hypertensive", CHRONIC),
    (r"pseudophak|intraocular lens", r"pseudophak|pc ?iol\b|iol (?:in|well|is|cent|clear|stable|ou\b|od\b|os\b|both)|(?:lens )?implants?\b", CHRONIC),
)]
ANATOMY = set("""right left bilateral both unspecified specified other others active inactive stage stages primary secondary acute chronic disease diseases
    disorder disorders syndrome related senile without complication complications initial encounter subsequent upper lower type central peripheral
    corneal cornea optic nerve choroid choroidal retina retinal macula macular eyelid eyelids eyeball ocular orbit conjunctival conjunctiva iris lens
    vitreous vision visual field posterior anterior chamber benign malignant neoplasm presence encounter examination eyes mild moderate severe""".split())
SKIP = re.compile(r"Z(?:0|1|79|8|9[0-57-9])")    # why the patient came, what they take, family or past history: not a disease said to be present
GLAUCOMA = re.compile(r"H40\.[1-9]|H42")

UNCOMPLICATED = re.compile(r"E(?:08|09|10|11|13)\.9")      # diabetes "without complications"
EYE_DIABETES = re.compile(r"\b(?:diabetic (?:\w+ )?(?:retinopathy|macul\w+)|(?:non-?\s?)?proliferative (?:diabetic )?retinopathy|n?pdr\b|bdr\b|dme\b|csdme\b)(?! (?:can|may|could|might|checks?|exams?|screenings?|visits?|evaluations?)\b)", I)
HEDGES = r"possibl[ey]|probabl[ey]|likely|questionabl[ey]|suspected|presum\w+|unlikely|doubtful|uncertain|unclear"
BEFORE = re.compile(
    rf"\b({HEDGES}|maybe|perhaps|may|might|could|i think|i believe|suspect\w*|suspicio\w+|concern\w*(?! (?:is|are) (?:the|her|his|their)\b)|presumptive|query|impending|pre-?$|"
    r"rul(?:e|ing) out|r/o|not sure|unsure|question of|appears? to|seems? to|suggest\w*|consistent with|compatible with|in keeping with|versus|vs|"
    r"working diagnosis|differential|borderline|(?:signs?|symptoms?|warnings?|precautions?)\b.*\b(?:of|for|about)|lead to|turn into|"
    r"(?:evaluat\w+|check\w*|screen\w*|look\w*|watch\w*|monitor\w*|work-?up|test\w*|worr\w+|refer\w*) (?:\w+ )?(?:for|about)|risks? (?:of|for)|"
    r"(?:at|high|low|increased) risk|prevent\w*|if|in case|whether|unless)(?:\b|$)", I)
NOT = r"(?:is|are|was|were|do|does|did|has|have|had|ca|could|would|should|wo)n'?t|cannot|can not"
ABSENT = re.compile(rf"\b(no|not|without|den(?:y|ies|ied)|never|negative for|ruled out|free of|absence of|nor|neither|none|{NOT})\b", I)
# Words that would read as doubt or denial of the disease but are about its course or its treatment
ASIDE = re.compile(r"\bno (?:\w+ ){0,3}?(?:change|progression|worsening|improvement)s? (?:\w+ ){0,2}?(?:in|of|from|to)\b|"
                   r"\b(?:monitor|watch|check|follow)\w* for (?:\w+ ){0,2}?(?:progression|worsening|changes?) (?:of|in)\b|"
                   r"\b(?:not|" + NOT + r") (?:\w+ ){0,3}?(?:drops?|medications?|meds|treatment) for\b|"
                   r"\bno (?:\w+ )?(?:indication|need|surgery|drops?|medications?) (?:\w+ )?for (?:the|her|his|their)\b|"
                   r"\bwithout (?:treatment|drops|injections?)\b", I)
RELATIVE = re.compile(r"\bfamily (?:\w+ )?history\b|\bfhx?\b|\b(?:mother|father|mom|dad|sister|brother|parents?|siblings?|aunt|uncle|cousin|grand\w+|son|daughter|wife|husband)"
                      r"(?:'s)?\s+(?:(?:also|both|who|all)\s+)?(?:has|had|have|with|is|was|went|got|:)\s", I)
KIN_AFTER = re.compile(r"^\W*(?:\w+\W+)?runs? in (?:the|her|his|their) family\b", I)
PATIENT = re.compile(r"\b(?:patient|pt|she|he|they|today|exam)\b", I)
_EYE = r"(?:(?:in |of |for )?(?:the |her |his |their )?(?:od|os|ou|right|left|both|either|bilaterally|bilateral)(?: eyes?)?\W+)?"
AFTER = re.compile(rf"^\w*\W*{_EYE}(?:(?:is|was|has been|are|were|seems?|looks?|appears?)\s+)?(?:now |still |less |very )?(?:"
                   rf"(?:{HEDGES})(?=\W*$|\W*[,;:]|\W+(?:left|right|od|os|ou|both|in|but|and|at)\b)|suspect\b|suspicion|"
                   r"none\b|denied|absent|negative|ruled out|excluded|"
                   r"not (?:present|seen|certain|confirmed|noted|found|identified|a )|(?:can'?t|cannot|can not) (?:yet )?be (?:\w+ )?(?:excluded|ruled|confirmed)|"
                   r"on the differential|versus\b|vs\b|evaluation|eval\b|work-?up|screening|consult|precautions?|warnings?|symptoms|risk)", I)
OVER = re.compile(rf"^\w*\W*{_EYE}(?:(?:is|was|has|have|had|been|are|were|now|all|completely|fully|since|surgery|repair|status post)\W+)*"
                  r"(?:resolved|healed|gone\b|repair(?:ed)?\b|removed|extracted|extraction|taken out|out\b|closed|cleared|treated in (?:19|20))", I)
HAD = re.compile(r"\b(?:history of|h/o|hx of|hx|(?:previous|prior)(?! (?:visit|exam|photo|oct|note|imaging|field))|s/p|status post|status-post|(?<!year )(?<!years )(?<!year-)(?<!yr )(?<!month )(?<!y/o )old|resolved|healed|repaired|had (?:his|her|their|a|an|the))\b", I)
OPERATED = re.compile(r"^\w*\W*(?:surger\w+|removal|sx|operation)\b", I)
BY_THEN = re.compile(r"\b(?:s/p|status post|history of|h/o|hx of|previous\w*|prior|had|has had|after|since|underwent|following|ago|last year|done|(?:19|20)\d\d)\b", I)
WORSE = r"(?:and|also|then|od|os|ou|right|left|both|eyes?|the|in|on|but|present|worse|greater|than|more|less|trace|mild|moderate|severe|advanced|early|dense|plus|\d+)"
EYES_ONLY = re.compile(rf"^\W*(?:{WORSE}\b\W*)+$", I)
FIX = re.compile(sr.CORRECTION.pattern + r"|\b(?:i misspoke|misspoke|oops|whoops|delete that|strike that)\b", I)
FIXED_EYE = re.compile(r"^\W*(?:(?:i|no|wait|sorry|actually|oops|whoops|misspoke|correction|meant|mean|make|scratch|rather|that|that's|the|it's|is|was|in|"
                       r"left|right|both|eyes?|od|os|ou)\b\W*)+$", I)


def name(d) -> str:
    """The code's official name when the loaded set knows it, else what the draft calls it."""
    try:
        return coding.resource()["icd10"].get(d.code) or d.description
    except LookupError:
        return d.description


def _words_for(d) -> list[tuple[re.Pattern, int, str]]:
    """The things this code says, each with the ways physicians say it."""
    if SKIP.match(d.code):
        return []
    said = re.sub(r"\bwithout [\w\s-]+|\bfollowing cataract surgery\b", " ", name(d))
    if d.code.startswith("H40.0") and not re.search(r"steroid respon|suspect|borderline|preglaucoma|hypertension", said, I):
        said = "glaucoma suspect"
    out = [(rx, flags, m.group(0)) for a, rx, flags in CONCEPTS if (m := a.search(said))]
    drop = [("suspect", "glaucoma"), ("preglaucoma", "glaucoma"), ("borderline", "glaucoma"), ("ocular hyp", "hypertension"), ("opaci", "cataract"),
            ("secondary cataract", "cataract"), ("after-cataract", "cataract")]      # the narrower reading stands alone
    names = [w.lower() for *_, w in out]
    out = [x for x in out if not any(x[2].lower() == b and any(a in n for n in names) for a, b in drop)]
    if out:
        return out
    own = [w for w in re.findall(r"[a-z]{5,}", said.lower()) if w not in ANATOMY]      # "conjunctivitis" must not be found in "conjunctiva"
    return [(re.compile(r"\b(?:" + "|".join(w[:-1] if len(w) > 6 else w for w in own) + ")", I), 0, own[0])] if own else []


def _sides(cl: list[str], k: int, sent: str, after: str) -> set[str]:
    """The eyes this mention is about: its clause, the bare eyes listed after it, or what a spoken correction left."""
    rest = " , ".join(cl[k:k + 8])
    fix = [m for m in FIX.finditer(rest) if sr.sides(rest[m.end():])]
    if fix and not DISEASE.search(rest[fix[-1].end():]):
        return sr.sides(rest[fix[-1].end():])                # "cataract right eye, sorry, left eye"
    if FIX.search(after) and sr.sides(after) and FIXED_EYE.match(after):
        return sr.sides(after)                               # "Cataract right eye. Sorry, left eye."
    out = sr.sides(cl[k])
    if not out:
        head = re.match(r"^\W*(od|os|ou|(?:right|left|both) eyes?)\s*[:,]", sent, I)
        near = next((sr.sides(c) for c in reversed(cl[max(0, k - 3):k]) if sr.sides(c)), set())
        at = next((j for j in range(k + 1, min(k + 4, len(cl))) if sr.sides(cl[j])), None)
        if near or at is None:
            return near or (sr.sides(head[1]) if head else set())
        out, k = sr.sides(cl[at]), at                        # "POAG, moderate right eye, severe left eye": and on to the next eye
    for c in cl[k + 1:k + 6]:
        if not EYES_ONLY.match(c):
            break
        out = out | sr.sides(c)                              # "Cataract OD 2+, OS 3+"
    return out


DISEASE = re.compile("|".join(rx.pattern for _, rx, _ in CONCEPTS), I)


def _mentions(rx: re.Pattern, flags: int, text: str, code: str, limit: int | None = None) -> list[tuple[str, str, set, int]]:
    """("plain" | "doubt" | "denied", its sentence, its eyes, where it starts) for every place that names the disease."""
    starts = sr.sentences(text)
    spans, out = [text[s:e] for s, e in starts], []
    suspect = code.startswith("H40.0") and not code.startswith("H40.04")      # "possible steroid responder" is a doubt
    head = set()
    for i, sent in enumerate(spans):
        after = spans[i + 1] if i + 1 < len(spans) else ""
        if not rx.search(sent):
            continue
        spot = sr.clauses(sent)
        cl = [sent[a:b] for a, b in spot]
        for k, c in enumerate(cl):
            for m in list(rx.finditer(c))[:5]:
                lead, tail = c[:m.start()], c[m.end():]
                rest = " , ".join([tail, *cl[k + 1:k + 4]])
                before = ("differential " if re.search(r"\bdifferential\b", sent[:spot[k][0]], I) else "") + ASIDE.sub(" ", lead)
                if len(before.split()) > 14:
                    before = " ".join(before.split()[-14:])          # unpunctuated speech: a word far back is about something else
                fix = FIX.search(rest)
                kin = [r.end() for r in RELATIVE.finditer(sent[:spot[k][0] + m.start()])]
                over = not flags & CHRONIC and (OVER.match(tail) or HAD.search(before) or OPERATED.match(tail) and BY_THEN.search(sent))
                no = ABSENT.search(before) or re.match(rf"^\w*\W*{_EYE}(?:none\b|denied|absent|negative|ruled out|excluded|not (?:present|seen|noted|found|identified))", tail, I) \
                    or re.match(r"^\w*\s*:\s*(?:none|no|negative|denied)\b", rest, I)
                if (no or over) and re.match(r"diabet", m[0], I) and re.match(r"\w*\s+(?:retinopathy|macul)", tail, I):
                    continue                                          # "type 2 diabetes, no diabetic retinopathy" does not deny the diabetes
                doubt = (KIN_AFTER.search(tail) or kin and not PATIENT.search(sent[kin[-1]:spot[k][0] + m.start()]) or over or re.search(r"\?\W*$", c)
                         or not suspect and (BEFORE.search(before) or AFTER.match(rest))
                         or fix and DISEASE.search(rest[fix.end():]) and not rx.search(rest[fix.end():])      # "wet AMD, correction, dry AMD"
                         or after and coverage._taken_back(sent, after))
                out.append(("denied" if no else "doubt" if doubt else "plain", " ".join(sent.split()), _sides(cl, k, sent, after),
                            starts[i][0] + spot[k][0] + m.start()))
            if limit and len(out) >= limit:
                return out
        if len(out) > 200:
            break
    return out


def issues(diagnoses, transcript: str) -> list[dict]:
    text, out, taken = coverage.physician_words(transcript), [], {}
    for d in diagnoses:
        field, need = f"diagnoses[{key(d, taken)}]", _words_for(d)
        eye = coding.eye({"icd10": {d.code: name(d)}}, {"code": d.code})
        eye = d.eye if eye == "NA" else eye
        want = {"OD", "OS"} if eye == "OU" else {eye} if eye != "NA" else set()
        doubtful, unheard, wrong, heard = None, None, None, False
        for rx, flags, what in need:
            ms = _mentions(rx, flags, text, d.code)
            mine = [m for m in ms if not m[2] or not want or m[2] & want]        # what is said of the other eye is not about this code
            plain = [m for m in ms if m[0] == "plain"]
            heard = heard or bool(ms)
            if not ms:
                unheard = unheard or (what if flags & STRICT else None)
            elif mine and (not any(m[0] == "plain" for m in mine) or mine[-1][0] == "denied"):
                doubtful = doubtful or mine[-1][1]
            else:
                said = set().union(*(m[2] for m in plain)) if plain else set().union(*(m[2] for m in ms))
                if want and said and not want <= said and not re.search("diabet", what, I):
                    wrong = wrong or said

        def add(kind, code, msg):
            out.append({"kind": kind, "field": field, "code": code, "message": f"{d.code}: \"{d.description}\" goes on the claim and the problem list, but {msg}",
                        "bound": {"code": d.code, "description": d.description, "eye": d.eye}})
        if doubtful:
            add("uncertain", "diagnosis_not_certain", f"the dictation does not state it plainly (\"{doubtful}\"). Keep it only if you are sure of it")
        elif need and not heard:
            add("unsupported", "not_in_dictation", "no words for it were recognised in the dictation")
        elif unheard:
            add("unsupported", "kind_not_dictated", f"the dictation does not seem to say \"{unheard.lower()}\"")
        named = UNCOMPLICATED.match(d.code) and [m for m in _mentions(EYE_DIABETES, CHRONIC, text, d.code) if m[0] != "doubt"]
        if named and named[-1][0] == "plain" and not doubtful:
            add("unsupported", "complication_dictated", f"it says \"without complications\" and the dictation names one (\"{named[-1][1]}\")")
        if wrong:
            add("laterality", "eye_mismatch", f"it is coded for {eye} and was dictated for {'/'.join(sorted(wrong))}")
    return out


def key(d, taken: dict) -> str:
    return sr.item_key(f"{d.code} {d.eye}", taken)
