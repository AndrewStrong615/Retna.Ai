"""The diseases that make an eye clinic's drug dangerous (drug_labels.RISKS), as a problem list or a dictation names them.

`named(words)` finds them in any text, denied or not; `groups(problem)` reads one line of the problem list (code and words); said_risks.py
reads the dictation with it. A problem list line warns unless it plainly is not the patient's: a missed heart block is worse than one press."""
import datetime as dt
import re
from contextvars import ContextVar
from functools import lru_cache

from . import spelling

_KIDNEY = (r"ckd(?:[1-5][ab]?)?|crf|esrd|esrf|eskd|aki|on hd|hd (?:mwf|tts)|(?<!retinal )dialysis|kidneys? (?:are |is )?failing|ha?emodialysis|"
           r"(?:chronic |acute |end[- ]stage |diabetic )?(?<!polycystic )(?:kidney|renal) (?:disease|failure|insufficiency|impairment|dysfunction|injury)")
_CORNEA = r"(?:kerat(?!itis sicca|oconjunctivitis sicca|osis|ometry|oconus)\w+|cornea\w*|conjunctivitis|blepharoconjunctivitis|epithelial|epitheliitis|dendrit\w+|geographic ulcer|ulcer\w*)"
_HERPES = r"(?:(?<!genital )(?<!oral )(?:herpi?e(?:s|tic|sviral)|hsv))"
_GAP = r"(?:(?!labial|genital|zoster|iritis|uveitis|rather|instead|negative|no |not (?!heal|improv|better|respond)|never |without |denies |doubt)[^.;\n]){0,40}?"
_GERM = r"(?:fung(?:al|us)|mycotic|fusarium|aspergillus|candida\w*|mycobacteri\w+|acanthamoeba\w*)"
_BLOCK = r"(?:heart|av|a-v|a\.v\.|atrio-?ventricular|sa|s-a|sino-?atrial) ?-?block|avb"
# group -> (ICD-10 prefixes, words, words that count only as capitals, does it concern one eye only)
DISEASES = {
    "lung": (("J45", "J44", "J43", "J98.01"), r"ast?h?a?ma\w*|copd|emphysema|chronic (?:obstructive|bronchitis)|obstructive (?:lung|airways?) disease|bronchospasm|reactive airways?(?: disease)?", "RAD", False),
    "heart": (("R00.1", "I49.5", "I44.1", "I44.2", "I44.30", "I45.5", "I50", "I09.81", "I11.0", "I13.0", "I13.2", "R57.0"),
              rf"{_BLOCK}|mobitz|wenckebach|bradycardi\w+|slow (?:heart ?beat|heart ?rate|heart|pulse)|heart (?:is|was) (?:too |very )?slow|(?:heart ?beat|heart ?rate|pulse) (?:is |was )?(?:very |too |quite )?(?:slow|low)|(?:second|third|2nd|3rd)[- ]degree (?:\w+ )?block|sinus brady|brady to|sick sinus|tachy-?brady\w*|low heart ?rate|sinus node dysfunction|"
              r"(?:heart|cardiac|ventricular)(?: disease)? fail(?:ure|iure|ing)|chf|hf[pr]ef|hfmref|cardiogenic shock", "HF|CHB|SSS", False),
    "kidney": (("N18.4", "N18.5", "N18.6", "N17", "N19", "Z99.2", "I12.0", "I13.11", "I13.2"), _KIDNEY, "", False),
    "kidney, unstaged": (("N18.9",), "", "", False),
    "kidney, moderate": (("N18.3",), "", "", False),
    "kidney, mild": (("N18.1", "N18.2"), "", "", False),
    "liver": (("K74.3", "K74.4", "K74.5", "K74.6", "K70.3", "K70.4", "K71.7", "K72", "K76.7", "K76.82"),
              r"cirrho\w+|alcoholic (?:liver|hepatitis)\b|(?:liver|hepatic) (?:failure|encephalopathy)|(?:severe|marked|advanced|end[- ]stage|decompensated) (?:liver|hepatic) \w+", "ESLD", False),
    "adrenal": (("E27.1", "E27.2", "E27.3", "E27.4", "E89.6"), r"addison'?s|addisonian|adrenal (?:gland )?(?:insuffici?ency|failure|crisis)|adrenocortical insufficiency|hypoadrenalism", "", False),
    "salts": (("E87.1", "E87.6", "E87.2"), r"hyponatr\w+|hypokal\w+|low (?:sodium|potassium)(?! diet)|hyperchlor\w+|metabolic acidosis|renal tubular acidosis|low k\+", "", False),
    "myasthenia": (("G70.0",), r"myasthen\w+|ocular mg", "", False),
    "brain pressure": (("G93.2",), r"pseudotumor(?: cerebri)?|(?:idiopathic |benign )?intracranial hypertension", "IIH", False),
    "pregnancy": (("O09", "O1", "O2", "O3", "O4", "O98", "O99", "O9A", "Z32.01", "Z33.1", "Z34", "Z3A"),
                  r"(?<!unwanted )pregn[ae]nt(?! women| people| patients)|pregnancy(?!\W(?:test|risk|prevention|induced))|pregnancy test\W+(?:is |was |came back |result )*positive|positive pregnancy test|gravid|expecting (?:a baby|in (?:january|february|march|april|may|june|july|august|september|october|november|december)|twins)|having a baby|currently expecting|prenatal care|currently \d+ ?w(?:ee)?ks?|\d+ ?w(?:ee)?ks? (?:along|pregnant)|g\d ?p\d at \d+ w(?:ee)?ks?|"
                  r"\d+ ?w(?:ee)?ks?(?: of)? gestation\w*|(?:first|second|third|1st|2nd|3rd) trimester", "IUP", False),
    "infected cornea": (("B00.52", "B00.53", "H16.06", "B60.13", "A18.52"),
                        rf"(?<!pseudo)(?<!pseudo-)dendrit(?:es?|ic (?:kerat\w+|ulcer\w*|lesions?|epithel\w+|staining|figure|pattern))|{_HERPES}{_GAP}{_CORNEA}|{_CORNEA}{_GAP}{_HERPES}|(?:ocular|eye|cornea\w*) {_HERPES}|"
                        rf"{_HERPES} (?:\w+ )?(?:eye|ocular|od|os|ou)(?! (?:iritis|uveitis))|keratomycosis|hsk|hsv k|{_HERPES} (?:simplex )?(?:infection )?(?:of|in) the (?:eye|cornea)|kerat\w+,? dendritic|{_GERM} (?:kerat\w+|(?:corneal )?ulcer\w*|corneal \w+|(?:infection )?(?:of|in) the cornea)|(?:cultures?|scrapings?) (?:(?!negative|no|not)\w+ ){{0,3}}{_GERM}", "", True),
    "infected cornea, eased": (("B00.50", "B00.51", "B00.59"), rf"{_HERPES} (?:\w+ ){{0,2}}(?:iritis|uveitis|iridocyclitis)", "", True),
    "corneal ulcer": (("H16.00", "H16.01", "H16.02", "H16.03", "H16.07"), r"pseudomonas (?:corneal )?ulcer|\bk[- ]ulcer|(?<!marginal )(?<!sterile )(?<!catarrhal )(?<!fungal )(?<!mycotic )corneal ulcer\w*|(?:bacterial|infectious|microbial|pseudomonas) keratitis|infected (?:(?:left|right) )?cornea|corneal infection", "", True),
    "corneal ulcer, eased": ((), "", "", True),
    "narrow angle": (("H40.03", "H40.06", "H40.2"), r"narrow[- ]angles?|narrow (?:\w+ )?angles?|angles?,? (?:(?!not|open|no|never)\w+ ){0,3}(?:narrow|closed|occludable)|gonio\w*\W+(?:\w+ )?narrow|angle[- ]closure|closed[- ]angle|"
                     r"(?<!non)(?<!non )(?<!non-)(?<!not )occludable", "NAG|ACG|AACG|CACG|PACG|PACS", True),
    "narrow angle, eased": ((), "", "", True),
    # in or around the eye, inside or out; lid margin disease (blepharitis), a chalazion and allergy are none
    "infected eye": (("H44.00", "H44.01", "H44.02", "H44.12", "H05.01", "L03.213", "H00.0", "H04.32", "H10.01", "H10.02", "H10.22", "H10.3", "B30", "A54.3", "A74.0", "H59.4"),
                     rf"(?<!sterile )(?:pan|end)op?h?thalmitis|(?<!sterile )endoph|(?:pre-?septal|orbital|peri-?orbital|(?:eye)?lid) cellulitis|hordeol\w+|st(?:y|ye|yes|ies)|infected chalazi\w+|(?:lid|eyelid|lacrimal|corneal|orbital) abscess|(?<!chronic )dacryocystitis|canaliculitis|blebitis|infected bleb|bleb infection|"
                     rf"(?:bacterial|viral|adenovir\w+|infectious|purulent|mucopurulent|gonococcal|chlamydial|herpetic|epidemic|acute|active) (?:kerato-?)?conju(?:nctiv|ctiv|ntiv)itis|conju(?:nctiv|ctiv|ntiv)itis,? (?:acute )?(?:bacterial|viral|infectious)|conju(?:nctiv|ctiv|ntiv)itis (?:\w+ ){{0,3}}with (?:muco)?purulent|infected (?:\w+ ){{0,3}}(?:eye(?:lid)?|lid)s?\b|(?:eye(?:lid)?|lid)s? (?:(?:is|are|was|looks?|still) (?:\w+ ){{0,2}})?infected|(?:eye(?:lid)?|lid)s? (?:has|had|with|shows) (?:an? )?(?:\w+ )?infection|"
                     rf"(?:cellulitis|infection) (?:(?:of|in|on|around|to) )?(?:(?:the|her|his|my|your|their) )?(?:(?:left|right|upper|lower|both) ){{0,2}}(?:eye(?:lid)?|lid|cornea|orbit)s?|(?:cellulitis|infection) (?:od|os|ou)|pus (?:\w+ ){{0,2}}(?:from|on|in) (?:(?:the|her|his) )?(?:left |right |both )?(?:eye(?:lid)?|lid)s?|ekc|pink[- ]?eye|(?:eye|ocular|intra-?ocular|eyelid|periocular) infection|"
                     rf"acute retinal necrosis|(?:cmv|cytomegalovir(?:us|al)|viral|hzv|vzv|hsv|toxo\w*) (?:chorio)?(?:retino)?(?:retinitis|choroiditis)|active (?:ocular )?toxo\w*|(?:ocular )?toxoplasmosis\W+(?:(?:od|os|ou|left eye|right eye)\W+)?active|(?:ocular|eye) syphilis|(?:infectious )scleritis|scleritis,? infectious", "ARN", True),
    # plain "conjunctivitis" or "corneal infiltrate" does not say whether it is an infection: a quiet line
    "infected eye, eased": (("H10.9", "B02.3"), r"zoster ophthalmicus|hzo|zoster (?:kerat\w+|conju(?:nctiv|ctiv|ntiv)itis|iritis|uveitis)|(?<!allergic )(?<!vernal )(?<!atopic )(?<!papillary )(?<!seasonal )(?<!chronic )(?<!toxic )(?<!sicca )(?<!limbic )(?<!medicamentosa )conju(?:nctiv|ctiv|ntiv)itis(?! sicca| medicamentosa|,? (?:allergic|vernal|atopic|seasonal|chronic|toxic))|corneal infiltrates?", "", True),
    "inflamed eye": (("H20.0", "H20.1", "H20.2", "H20.81", "H20.9", "H30", "H44.11", "H44.13"),
                     r"(?:pan|kerato-?)?uveitis|uvietis|uveitus|iritis|(?:[1-4] ?\+|\b(?:[1-4]|one|two|three|four) plus) (?:ac |anterior chamber )?(?:white )?cells?\b|inflammation (?:inside|within) (?:(?:the|her|his) )?(?:left |right )?eye|iridocyclitis|vitritis|pars planitis|sterile endophthalmitis|(?:multifocal )?choroiditis|chorioretinitis|retinal vasculitis|(?:intra-?ocular|anterior chamber) inflammation|sympathetic ophthalmia|hypopyon|pus in the (?:anterior chamber|eye)", "IOI", True),
    "inflamed eye, eased": ((), r"vogt\W+koyanagi\W+harada", "VKH", True),
    "glaucoma": (("H40.1", "H40.2", "H40.3", "H40.4", "H40.5", "H40.6", "H40.8", "H40.9", "H42", "Q15.0"), r"(?<!pre)(?<!pre-)(?<!suspected )(?<!suspect for )(?<!possible )(?<!probable )glaucoma(?! suspect)", "POAG|LTG|PACG|NTG|NVG|PXG|PDG|COAG", True),
    "torn capsule": (("H27.0",), r"(?:torn|ruptured|broken|absent) posterior (?:lens )?capsule|(?:torn|ruptured|broken) pc\b|\bpc (?:rupture|tear)\b|(?:lens )?capsule (?:rupture\w*|tore|absent)|(?:posterior )?capsul\w+ rupture|aciol\W+(?:\w+\W+){0,2}no capsule|posterior (?:lens )?capsul(?:e|ar) (?:is |was )?(?:torn|ruptur\w+|tear|broken|absent)|(?<!pseudo)(?<!pseudo-)aphak\w+", "", True),
    "torn capsule, eased": ((), r"scleral[- ](?:fixated|sutured) (?:iol|lens)|(?:anterior chamber|ac) (?:iol|intra-?ocular lens|lens(?! opac))", "ACIOL|AC IOL|PCR", True),
    "iritis": (("H20.0", "H20.1", "H20.2", "H20.81", "H20.9", "H30.2", "H44.11"), r"iritis|uveitis|iridocyclitis", "", True),
}
LUNG = "lung"
INTO_THE_EYE = frozenset({"infected eye", "infected eye, eased", "inflamed eye", "inflamed eye, eased", "corneal ulcer, eased", "glaucoma", "torn capsule", "torn capsule, eased"})      # these matter only for a drug put into the eye
_FIND = {g: [re.compile(rf"(?<!\w)(?:{w})(?!\w)", flag) for w, flag in ((words, re.I), (short, 0)) if w] for g, (_, words, short, _) in DISEASES.items()}

_FIRST_BEFORE = re.compile(r"(?:first|1st|1)[- ](?:degree|deg)\W+(?:\w+\W+)?$", re.I)
_FIRST_AFTER = re.compile(r"[^.;]{1,25}(?:first|1st)[- ](?:degree|deg)\b|,? 1\b(?!\d)", re.I)
_STAGES = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_N = r"([1-5]|iv|v|i{1,3}|one|two|three|four|five)[ab]?\b"
_STAGE_AFTER = re.compile(rf"\W{{0,3}}(?:with )?(?:stage|grade|g)?\W{{0,2}}{_N}", re.I)
_STAGE_LATER = re.compile(rf"\bstage {_N}", re.I)
_STAGE_BEFORE = re.compile(rf"(?:stage|grade)\W{{0,2}}{_N} (?:of )?(?:chronic )?$", re.I)
_OLD = re.compile(r"(?<!not )(?<!never )\b(?:history|hx|h/o|s/p|status post|remote|(?<!year )(?<!year-)(?<!years )(?<!yr )(?<!y/)old|prior|previous|past|resolved|healed|inactive|quiescent|scar\w*|stromal|disciform|interstitial|endothel\w+|immune)\b(?!\W+(?:\w+\W+)?(?:zoster|shingles|trauma))", re.I)
# Is an infection or inflammation of the eye over? Only where the words stand right at the disease ("resolved iritis", "Uveitis OS, quiescent"), and never beside a word of _NOW:
# "Uveitis OS, history of sarcoidosis", "Iritis OS unchanged from prior visit" and "not fully resolved" are not over.
_EYE_WORDS = r"(?:(?:the|in|on|of|both|right|left|upper|lower|eyes?|lids?|eyelids?|od|os|ou|rul|rll|lul|lll|bilateral|r|l)\b\W*)"
_OVER = r"(?:resolved|healed|inactive|quiet|quiescent|gone|cleared(?: up)?|settled|subsided|(?:well[- ])?controlled|under (?:good )?control|in remission|burn(?:ed|t)[- ]out|no longer (?:there|active|present)|better now|got better|went away|all better|silent|remote|old scar\w*|scar\w*)"
_OVER_BEFORE = re.compile(rf"(?:\b(?:(?:past |remote |prior |known )?(?:medical |ocular )?(?:history of|hx(?: of)?)|h/o|remote|(?<!week )(?<!weeks )(?<!wk )(?<!wks )(?<!mo )(?<!day )(?<!days )(?<!month )(?<!year )(?<!years )(?<!y/)(?<!yr )(?<!-)old|prior|previous|previously (?:had|treated for)|past|childhood|resolved|healed|inactive|quiet|quiescent|burn(?:ed|t)[- ]out|well[- ]controlled|(?<!who )gave (?:her|him|me|them))\s+(?!with\b)(?:[\w-]+\s+)?|\b(?:s/p|status post)\s+(?:(?:bacterial|viral|an?|acute|post-?op\w*)\s+)?)$", re.I)
_OVER_AFTER = re.compile(rf"\W*{_EYE_WORDS}*(?:(?:now|is|are|was|has|have|been|all|it|long|since|completely|fully|currently|well)\s+)*(?:{_OVER}\b|(?:history of|by history|hx|h/o|old|past|childhood)\W*(?:$|[.;,)]))|[^.;]{{0,60}}?,\s*(?:(?:it|now|all|long|since|has|have|is|fully|completely)\s+)*(?:gone|resolved|healed|silent|quiet)(?: now| well| with (?:an? )?(?:small )?scar\w*)?\W*$", re.I)
# "last flare 2015", "none since", "no recurrence", "no active inflammation": these words say that it is over, though they hold a word of _NOW
_LAST_TIME = re.compile(r"\blast (?:flares?|episodes?|attacks?|bout)(?: (?:was|in|of))*\b(?=\W*(?:(?:19|20)\d\d|\d+ |\w+ (?:months?|years?|yrs?) ago))|\b(?:none|no (?:recurrences?|flares|episodes)) (?=since|x\b|for|in)|\b(?:no|without) (?:recurrences?|(?:signs? of )?active (?:inflammation|infection|disease))(?: today)?\b|\bno longer active\b|\bnot (?:active|flaring)\b|\b(?:has|have) not (?:recurred|come back)\b", re.I)
_CLEARED_FOR = re.compile(r"\bcleared for (?:\w+ )?(?:injection|surgery)\b|(?<=quiet) today\b", re.I)
_QUIET_CHAMBER = re.compile(r"\b(?:no|without) (?:cells?|flare)(?:(?:,? or|,? and|,|/) ?(?:no )?(?:cells?|flare|kp))*(?: today)?\b|\b(?:ac|a/c|anterior chamber) (?:is )?(?:deep and )?(?:quiet|clear)(?: today)?\b", re.I)
_LIST_OF_OLD = re.compile(r"\b(?:(?:past )?(?:ocular|medical|eye) (?:history|hx)|p[om]hx?)\W*$", re.I)
_LONG_AGO = re.compile(r"(?<!since )(?<!since last )(?<!started )(?<!from )\b(?:(?:19|20)\d\d|(?:(?:\d+|a few|many|several|some|two|three|four|five|six|ten|a) )?(?:months?|years?|yrs?) ago|last (?:month|year|spring|summer|fall|autumn|winter)|in (?:her |his |the )?(?:childhood|past)|as a (?:child|kid))\b|(?<!\w)[\u2019'](?:[01]\d|2[0-6])\b", re.I)
_NOW = re.compile(r"\b(?:active|recurr\w+|acute|new|still|flar\w+|worse\w*|persist\w*|ongoing|again|back|today|painful|onset|started|open|yet|partial\w*|partly|not|never quiet|\w+n't|unhealed|weeping|purulent|dx|diagnosed|surgery|phaco|ce/iol|injection|shot|trace cells?|hypopyon|unchanged|\d plus)\b|\b\d(?:\.\d)? ?\+", re.I)
JUST_AN_EYE = re.compile(rf"\W*{_EYE_WORDS}+", re.I)
_ELSEWHERE_EYE = re.compile(r"\b(?:fellow|other|opposite|contralateral) eye\b", re.I)


# The clinic's day, set by drug_check (a route's db.today): "Iritis OS 2026" is of this year or of an earlier one
DAY: ContextVar[dt.date | None] = ContextVar("DAY", default=None)


def _year() -> int:
    today = DAY.get()
    return (today or dt.date.today()).year


@lru_cache(maxsize=4096)
def _eased(before: str, disease: str, after: str, year: int) -> bool:
    """Is this infection or inflammation surely over (or in "the other eye", which cannot be told here)? Then it is a quiet line, no stop."""
    listed = _LIST_OF_OLD.search(before)
    before, mine = re.split(r"[,;:.]", before)[-1], re.split(r"[;.]", after)[0]
    if re.search("purulent", disease, re.I):
        return False
    own = before + disease + re.split(r"[,(]", mine)[0]
    if _ELSEWHERE_EYE.search(own):
        return True
    over = _LAST_TIME.search(mine) or re.search(r"uveitis|iritis|cyclitis|vitritis|planitis", disease, re.I) and _QUIET_CHAMBER.search(mine)
    now = re.sub(r"\b(hx|history)( of)? acute\b", r"\1", _CLEARED_FOR.sub(" ", _QUIET_CHAMBER.sub(" ", _LAST_TIME.sub(" ", f"{before} | {mine}"))), flags=re.I)
    if over or re.search(r"\bas a (?:child|kid)\b", mine, re.I):
        now = re.sub(r"\b(?:recurrent|surgery|phaco|not|never|injection|shot)\b", " ", now, flags=re.I)      # "Hx of recurrent iritis OS, none since 2015"
    if _NOW.search(now):
        return False
    m = _OVER_AFTER.match(mine)
    there = sides(m[0]) if m else frozenset()
    if m and (there and sides(own) and not there & sides(own) or sides(mine[m.end():m.end() + 15]) - (there or sides(own) or {"OD", "OS"})):
        m = None                                                              # "Iritis OS, right eye quiet", "Bacterial conjunctivitis OS, resolved OD"
    if m or over or listed or _OVER_BEFORE.search(before) and not _KIN.search(before):
        return True
    first = re.match(rf"\W*{_EYE_WORDS}*", mine, re.I).end()                       # the date must stand at the disease: "Blebitis left eye, trabeculectomy years ago" is of today
    ago = _LONG_AGO.search(before + " " + re.split(r"[,(]", mine)[0]) or _LONG_AGO.match(re.sub(r"^\W*(?:(?:s/p|status post|after|ppv|vitrectomy|tap|treated|treatment|drained|admitted|in)\b\W*)+", "", mine[first:], flags=re.I))
    return bool(ago and (not re.fullmatch(r"20\d\d", ago[0]) or int(ago[0]) < year))


_LIVE = re.compile(r"(?<!no )(?<!in)\b(?:active|recurr\w+|acute|epithelial|new)\b(?! (?:years|months))", re.I)
_SHINGLES = re.compile(r"\b(?:zoster|vzv|hzo|shingles)\b", re.I)
_OPENED = re.compile(r"\b(?:iridotom\w+|iridectom\w+|lpis?|pi|pseudophak\w+|aphak\w+|[ap]?ciol|ceiol|ce/ ?(?:pc)?iol|lensectom\w+|phaco\w*|cataract (?:surgery|extraction))\b", re.I)
_PLANNED = re.compile(r"\b(?:need\w*|schedul\w+|declin\w+|plan\w*|refus\w+|recommend\w*|pending|await\w+|consider\w*|discuss\w*|explain\w*|offer\w*|advis\w+|talk\w*|option|would like|wants?|will|to be|without|no|not|never|before|closed|tomorrow|next|soon|today for|here for|in for|if|would|could|should|best|occluded)\b", re.I)
_DONE = re.compile(r"\b(?:s/p|status post|done|patent|open|post|had|has had|underwent|after|following|performed|working|functional|previous|prior|old|with|in place|treated|since|ago|last (?:week|month|year)|(?:19|20)\d\d|pseudophak\w+|aphak\w+|[ap]?ciol|ceiol)\b", re.I)
KIN = r"(?:grand)?(?:mother|father|mom|mum|dad|ma|pa|sister|brother|son|daughter|aunt|uncle|cousin|wife|husband|spouse|parents?|siblings?|twin|child(?:ren)?|kids?)(?:'s)?"
_KIN = re.compile(rf"\b{KIN}\b", re.I)
_RIGHT, _LEFT = re.compile(r"\b(?:od|(?-i:RE|R eye)|ou|rul|rll|bilateral|both (?:eyes|angles|corneas|lids|eyelids)|right (?:(?:upper |lower )?(?:eye)?lids?|eyes?|cornea|angle|and left))\b", re.I), re.compile(r"\b(?:os|(?-i:L eye)|ou|lul|lll|bilateral|both (?:eyes|angles|corneas|lids|eyelids)|left (?:(?:upper |lower )?(?:eye)?lids?|eyes?|cornea|angle|and right)|right and left)\b", re.I)


def sides(text: str) -> frozenset:
    """The eyes a text names. "That's right" and "she left" name none."""
    return frozenset(e for e, r in (("OD", _RIGHT), ("OS", _LEFT)) if r.search(text))


def opened(words: str, told: bool = False) -> frozenset | None:
    """The eyes whose narrow angle was opened (iridotomy, or the lens is out): a set, empty = no eye was named; None = nothing was done yet.
    On a problem list "narrow angles, LPI" says enough; in a dictation (`told`) it could be the plan, so there it must be said to be done."""
    done = None
    for line in re.split(r"[.;\n]", words):
        parts = re.split(r",|\bbut\b|\band (?=(?:the )?(?:left|right|lpi)\b)", line)
        for part in parts:
            m = _OPENED.search(part)
            if m and not _PLANNED.search(part) and not _KIN.search(part) and (_DONE.search(part) or not told or re.search(r"\bin the past\b", line, re.I)):
                bare = frozenset({"right": "OD", "left": "OS"}[x.lower()] for x in re.findall(r"\b(right|left)\b", part, re.I))
                done = (done or frozenset()) | (sides(part) or bare or sides(line))
    return done


def body(words: str) -> list[tuple[str, int, int]]:
    """named(), without what only matters for a drug put into the eye."""
    return [x for x in named(words) if x[0] not in INTO_THE_EYE]


def named(words: str, told: bool = False) -> list[tuple[str, int, int]]:
    """[(group, start, end)] for every disease these words name, denied or not."""
    year, out, old = _year(), [], bool(_OLD.search(words)) and not _LIVE.search(words)
    shingles, lpi, eyes_named = not re.search(r"simplex|hsv|hsk", words, re.I) and bool(_SHINGLES.search(words)), opened(words, told), sides(words)
    for g, finders in _FIND.items():
        for m in (m for r in finders for m in r.finditer(words)):
            here, a, b = g, m.start(), m.end()
            near, after = words[max(0, a - 30):a], words[b:b + 40]
            if g == "heart" and re.search("block|avb", m[0], re.I) and (_FIRST_BEFORE.search(near) or _FIRST_AFTER.match(after)):
                continue                                                      # the labels start at the second degree
            if g == "kidney":
                d = re.search(r"\d", m[0])
                n = "" if re.search(r"dialysis|esrd|esrf|eskd|aki|crf|hd", m[0], re.I) else d and d[0] or (_STAGE_BEFORE.search(near) or _STAGE_AFTER.match(after) or _STAGE_LATER.search(after) or [0, ""])[1].lower()
                n = _STAGES.get(n) or int(n or 0)
                n = 3 if n and "through" in near else n
                if n:
                    here = "kidney" if n > 3 else "kidney, moderate" if n == 3 or "through" in after else "kidney, mild"
                elif not re.search(r"failure|end.stage|injury|dialysis|esrd|eskd|aki|crf|hd", m[0], re.I) and not re.search(r"\b(?:severe|advanced|marked)\W+$", near, re.I):
                    here = "kidney, mild" if re.search(r"\bmild\W+$", near, re.I) else "kidney, moderate" if re.search(r"\bmoderate\W+$", near, re.I) else "kidney, unstaged"
            if g == "infected cornea" and shingles and re.search("herpe|dendr", m[0], re.I):
                continue                                                      # shingles of the eye is treated with steroid drops
            if g == "infected cornea" and old and re.search(r"herpe|hsv|hsk|dendr", m[0], re.I):
                here = "infected cornea, eased"
            if g in ("infected eye", "inflamed eye", "corneal ulcer"):                         # its own part of the sentence: "right eye quiet, left eye endophthalmitis"
                if _eased(words[max(0, a - 160):a], m[0], words[b:b + 160], year):
                    here = g + ", eased"
            if g == "narrow angle" and lpi is not None and (not lpi or eyes_named <= lpi):
                here = "narrow angle, eased"
            out.append((here, a, b))
    return [x for x in out if not (x[0].endswith(", eased") and any(y[0] == x[0].removesuffix(", eased") and y[1] < x[2] and x[1] < y[2] for y in out))]      # "viral conjunctivitis" is no plain "conjunctivitis"


# Only a denial, or a relative, right in front of the disease (or a relative right behind it) says it is not the patient's; every other wording
# warns ("Never smoker, asthma", "not well controlled asthma", "Mother reports asthma").
_NO = r"(?:(?:pt|patient|she|he) )?(?:no|not|not (?:yet )?on|denies|negative for|neg for|no known|no evidence of|(?:no |denies |no known )(?:(?:past|personal|prior|family or personal) )?(?:history|h/o|hx)(?: of)?|(?:no )?(?:family|fam) (?:history|h/o|hx)(?: of)?|fhx?(?: of)?|no longer(?: has| have)?)"
_NOT_THEIRS = re.compile(rf"(?:^|[,;.:(\n])\s*(?:{_NO}|(?:(?:his|her|maternal|paternal) )?{KIN}(?: has| had| with| on)?)\s*[:-]?\s+(?:any |active |known )?(?:\w+(?: \w+)? (?:or|nor) |\w+ ?/ ?)?$|\b(?:without|not|non)[ -]+$", re.I)
_THEIRS_NOT = re.compile(rf"\W{{1,3}}(?:(?:in|on) )?(?:(?:his|her|the|maternal|paternal) )?(?:family(?: history| hx)?|fhx?|{KIN})\W*(?:$|[,;.])", re.I)
_HAS_IT = re.compile(r"\W+(?:\w+\W+)?(?:attack|flare|exacerbation|symptom|med|inhaler|treatment|episode)", re.I)   # "no asthma attacks lately": the asthma is theirs
_RULED_OUT = re.compile(r"\W{0,3}(?:was |were |is |has been |have been )?(?:ruled out|excluded(?! from))\b|, (?:work-?up|testing) (?:was )?negative\b", re.I)


@lru_cache(maxsize=4096)
def _groups(code: str, words: str, year: int) -> frozenset:
    found = {g for g, (prefixes, *_) in DISEASES.items() if prefixes and code.startswith(prefixes)}
    exact = set()
    if not code.startswith(("Z80", "Z81", "Z82", "Z83", "Z84")):              # a code for the family's diseases
        for g, a, b in named(words):
            before = words[max(0, a - 80):a]
            if _RULED_OUT.match(words, b) or _THEIRS_NOT.match(words, b) or _NOT_THEIRS.search(before) and not _HAS_IT.match(words, b) or g == "pregnancy" and re.search(r"\b(?:history|hx|h/o|prior|previous|past|ectopic|complications?)\b", before, re.I):
                continue
            exact.add(g)
    # the words may say it more exactly than the code: "Anatomical narrow angle, LPI done", "History of herpes keratitis"
    for g in ("infected cornea", "narrow angle", "infected eye", "inflamed eye", "corneal ulcer"):
        if g in found and g + ", eased" in exact and g not in exact:
            found.discard(g)
    for g in ("infected eye", "inflamed eye", "corneal ulcer", "torn capsule"):
        if g in found | exact:
            found.discard(g + ", eased")
            exact.discard(g + ", eased")
    if len(found | exact) > 1:
        kidney = {g for g in found | exact if g.startswith("kidney")}
        if len(kidney) > 1:
            return frozenset((found | exact) - {"kidney, unstaged"})
    return frozenset(found | exact)


def groups(p: dict) -> frozenset:
    """The groups of one active line of the problem list, by its code and by its words: staff may type a problem without a code."""
    if p.get("status", "active") != "active":
        return frozenset()
    if p.get("group"):
        return frozenset([p["group"]])
    code = str(p.get("code") or "").strip().upper()
    return _groups(code if "." in code or len(code) < 4 else f"{code[:3]}.{code[3:]}", spelling.illness(p.get("description") or ""), _year())


def _code_eye(code: str) -> frozenset:
    """The eye that a code of the eye chapter names: H20.012 = left, H00.011 = right upper lid, H40.31X0 = right."""
    c = code.replace(".", "").upper()
    if c.startswith("H00") and c[5:6].isdigit():
        return frozenset(["OD"] if c[5] in "123" else ["OS"] if c[5] in "456" else [])
    at = c[4:5] if c.startswith(("H103", "H201", "H202", "H270", "H309", "H403", "H404", "H405", "H406")) else c[5:6]
    return {"1": frozenset(["OD"]), "2": frozenset(["OS"]), "3": frozenset(["OD", "OS"])}.get(at, frozenset()) if c.startswith("H") else frozenset()


WELL = re.compile(r"\b(?:clear|normal|quiet|healthy|unaffected|fine|ok|okay|without|no|never)\b", re.I)
# "Stye, right", "Conjunctivitis L", "right: conjunctivitis"; not "right shoulder pain", "Dr. R Smith", "right hand dominant"
_BARE = {e: re.compile(rf"(?<!hand )(?<!arm )(?<!leg )\b(?:{w})\b(?=\s*(?:$|[)\]:;,.<>]|and\b|worse\b|more\b|side\b))", re.I) for e, w in (("OD", "right|r"), ("OS", "left|l"))}


def eyes(p: dict) -> frozenset:
    """The eyes a problem is about: its own field, else its words, else its code; nothing said = it may be either."""
    if p.get("eye") in ("OD", "OS"):
        return frozenset([p["eye"]])
    both = frozenset(["OD", "OS"])
    if p.get("eye") == "OU":
        return both
    words = p.get("description") or ""
    parts = " , ".join(x for x in re.split(r"[.;,(]", words) if not WELL.search(x))        # "Iritis OD, OS clear"
    named_ = sides(parts) or sides(words)
    if len(named_) != 1:
        bare = frozenset(e for e, r in _BARE.items() if r.search(parts))
        first = re.match(r"\W*(right|left|[RL])\b(?!-| (?:hand|arm|leg|shoulder|hip|knee|side of|foot|breast|kidney))", words, re.I if not re.match(r"\W*[rl]\b", words) else 0)
        if not bare and first and not re.search("[<>]", words) and any(first.end() <= a < first.end() + 20 and g in INTO_THE_EYE | {"infected cornea", "corneal ulcer"} for g, a, _ in named(words)):
            bare = frozenset(["OD" if first[1][0] in "rR" else "OS"])         # "Right iritis", "R corneal ulcer"
        bare = both if re.search(r"\b(?:R ?[<>]=? ?L|L ?[<>]=? ?R)\b", words) else bare
        named_ = bare if len(bare) == 1 and (not named_ or ":" in words) else named_ or bare
    return named_ or _code_eye(str(p.get("code") or "")) or both


def has(p: dict, group: str) -> bool:
    return group in groups(p)
