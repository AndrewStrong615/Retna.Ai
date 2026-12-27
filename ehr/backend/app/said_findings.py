"""Exam findings that were dictated and are missing in the draft: "Cornea clear both eyes. Lens 3+ nuclear sclerosis right eye."

Why: when a provider dropped one, nobody was asked. Of 60 abnormal findings taken out of correct notes 49 went unnoticed, a horseshoe tear among
them, and the offline note maker leaves whole exams empty.

fill()  after any provider: a plain "structure, eye, finding" goes into its own EMPTY exam field, in the dictated words.
lost()  every other finding of today's exam that the note does not hold; coverage.py makes ONE question of all of them.

Rules:
- Pure and deterministic. A field that holds something is never touched, and a finding filed under another structure of that eye is not lost.
- Filed by itself only when nothing is open: one structure, one eye, EVERY word known, said now and not taken back, and nothing else said about
  that field. To allow a wording add words to KNOWN, never relax this. Everything else is only asked about.
- What is no finding itself can still make "flat" wrong: "the left one looks thick", "could not see the left", "last visit:". Those become
  Findings with an `aside`, or take the certainty from the findings around them, and fill() then writes nothing.
- An eye between two structures ("cornea ulcer OS chamber deep OU") belongs to one of them by the way the whole sentence is said (_style). Never guess.
- "Exam normal except ..." is normal_exam.py's. The assessment and the plan are not the exam. Tests (OCT, photos) are not the exam either.
"""
import re
import textwrap
from dataclasses import dataclass, replace
from difflib import get_close_matches
from functools import lru_cache

from . import agreement, coverage as cov, exam_details as ed, normal_exam as ne, scribe_review as sr

I = re.I
FIELD = "findings[exam]"
LONG = 600
# What the technician measures is only asked about, and only when it is abnormal
MEASURED = {"pupils": re.compile(r"\b(?:pupils?|anisocoria|r?apd|afferent (?:pupillary )?defect)\b", I), "visual_fields": re.compile(r"\b(?:(?:visual|confrontation) )?(?<!per )(?<!power )fields?\b|\b[ch]?vf\b", I),
            "eom": re.compile(r"\b(?:motility|eoms?|extraocular (?:movements?|muscles)|ductions|versions|(?:ab|ad)duct\w*|(?:third|fourth|sixth|(?:cn )?(?:3rd|4th|6th|[346])) (?:cranial )?(?:nerve )?palsy|internuclear ophthalmoplegia|ino|(?:not|cannot|can'?t) (?:elevate|depress)|(?:up|down)gaze|(?:eso|exo|hyper)(?:tropia|phoria)|nystagmus)\b", I)}
NAMES = {**ne.NAMES, "lens": re.compile(rf"{ne.NAMES['lens'].pattern}|\b(?:lens )?implants?\b|\b(?:the|posterior) capsule\b", I),
         "cornea": re.compile(rf"{ne.NAMES['cornea'].pattern}|\bthe (?:endo|epi)thelium\b|^\W*(?:endo|epi)thelium\b", I), "lids": re.compile(rf"{ne.NAMES['lids'].pattern}|\beyelids?\b", I), "periphery": re.compile(rf"{ne.NAMES['periphery'].pattern}|\bperipheries\b", I),
         "macula": re.compile(rf"{ne.NAMES['macula'].pattern}|\bfoveal? reflex\b", I), **MEASURED}
EYE_WORD = r"(?:right|left|od|os|ou|both)"
CUT = re.compile(r"[,;]|\.(?=\s|$)|\s[-–—]+\s|\b(?:but|while|whereas|however|except(?: for)?|aside from|other than)\b|\band\b(?=[^,;.]{0,120}\b(?:od|os|right|left)\b)", I)
EYE_ONLY = re.compile(rf"^\W*(?:(?:in|on|of|for|the|his|her|and|{EYE_WORD}|eyes?|sides?|each|bilateral(?:ly)?|is|are)\b\W*)+$", I)
LEAD = re.compile(rf"(?:\b(?:in|on|the|her|his|and|{EYE_WORD}|eyes?|upper|lower|optic|anterior)\s+)*$", I)      # what belongs to the structure that follows
TOWARDS = re.compile(r"\b(?:in|of|on|to|at|from|near|around|behind|over|involving)\W*(?:the\W*)?(?:(?:right|left)\W*)?$", I)      # "drusen near the disc": still the same finding
ARTICLE = re.compile(r"\b(?P<a>(?:and|with|but)\s+an?\s+)(?:[\w.+/-]+\s+){0,4}$", I)
AN_EYE_ENDS = re.compile(rf"\b{EYE_WORD}(?: (?:eyes?|sides?))?\W*$", I)
AFTER_IT = re.compile(rf"\W*(?:of\b|(?:and|with) an?\b|(?:(?:in|on|of|the|{EYE_WORD}|eyes?)\W*)*$)", I)
IN_FRONT = re.compile(r"\b(?:trace|mild|moderate|severe|dense|few|temporal|nasal|inferior|superior|central|peripheral|diffuse|focal|(?:and|with) [\d.+]+)\s*$", I)      # may be said of the structure behind it: "chamber deep with trace vitreous cell"
ADJECTIVE = re.compile(r"\w\W+(?!and |centered|attached|implanted)(?:pale|swollen|shallow|narrow|white|red|hazy|cloudy|dull|\w+(?:ed|ous|ic))\s*$", I)      # "macula drusen pale disc 0.4": whose is it?
AGAIN = re.compile(r"\b(?:same|similar(?:ly)?|likewise|ditto|identical(?:ly)?)\b(?=\W*(?:$|(?:on|in|for|od|os|right|left|findings?|thing|picture|appearance|as|but|except|with|too|here)\b)|,)|\b(?:one|eye|od|os|right|left),? (?:too|as well)\W*$", I)
OTHER_EYE = re.compile(r"\b(?:other|fellow|contralateral|opposite|second|(?:un)?operated|surgical|(?:un)?treated|(?:un)?affected|good|bad|better|worse) (?:eye|side|one)\b|\bcontralateral\b", I)
EYE_MISHEARD = re.compile(r"\b(?:lefty|righty|oh? [sd]|the (?:left|right) (?:one|side))\b", I)
MID_EYE = re.compile(r",\W*(?:(?:in|on|the) )*(?:right|left|od|os)\b(?: (?:eye|side))?(?=\W*\w)", I)
HEAD = re.compile(r"^\W*(?:in |on )?(?:the )?(?:(?P<r>right eye|od)|(?P<l>left eye|os))\b\s*(?P<colon>[:,.]|$)?", I)
INTRO = re.compile(r"^\W*(?:(?:ok|okay|back|now|and|so|then|next|let'?s|let us|look\w*|examin\w+|mov\w+|turning|starting|start|on|to|over|in|at|for|with|the)\W+)+(?:(?P<r>right)|(?P<l>left))(?: (?:eye|side))?(?: (?:now|first|next))?\W*$", I)
PART = (r"(?:(?:eye)?lids?(?: and lashes)?|lashes|conjunctivas?|conjunctivae|conj|sclera|corneas?|anterior chambers?|chambers?|a/?c|iris(?:es)?|irides|lens(?:es)?|vitreous|"
        r"maculas?|maculae|(?:optic )?(?:nerves?|dis[ck]s?)(?: heads?)?|(?:retinal )?vessels|periphery|peripheries|pupils?|(?:(?:visual|confrontation) )?fields?|motility|eoms?|extraocular movements?)\b(?!\W*(?:diameter|area)s?\b)")
LABEL = re.compile(rf"^\W*(?:(?:on|in|the|her|his|there (?:is|are)|and|both|all)\s+)*{PART}(?:\W*(?:\band\s+)?(?:the\s+)?{PART})*(?:(?!\.\d)\W)*", I)
STRUCTURE = re.compile(rf"\b(?:{PART}|c/d|c to d|cups?|pc ?iol|iol|implant|angles?|the capsule|posterior capsule|endothelium|epithelium|foveal? reflex)\b", I)      # the part of the eye by its own name; "cataract" and "macular edema" may be the reason for the visit
OPENING = re.compile(r"^\W*(?:today'?s(?= visual field)|today|(?:and )?also(?: note)?|please add|on (?:the )?(?:exam\w*|dilation|dilated exam|slit lamp(?: exam)?)|(?:dilated|fundus|slit lamp)(?=:)|(?:(?:the|dilated|fundus|slit lamp) )*exam(?: today)?(?: (?:shows|reveals|is notable for)|(?=:)))\b\W*", I)
VERB = re.compile(r"^(?:(?:(?:now|of|is|are|has|have|shows?|reveals?|looks?|appears?|with|there (?:is|are)|a|an|the|again|all|both)\s+)+|(?:(?!\.\d)\W)+)", I)
# Words that say something by themselves, beside the findings of normal_exam.py and the normal words of agreement.py
SIGN = set("""guttata guttae steepening steep wrinkling sealed intact attached dry fluid firm nontender tender pearly hypopyon cell cells flare synechia synechiae collarettes telangiectasia telangiectasias attenuated attenuation cupping sloping pale pallor
    lattice drusen edema mottling holes hole tears tear breaks scar scars opacity haze leaking brunescent white symmetric symmetrical equal pigment cystic open rebound""".split())
# ... and words that may stand beside them
KNOWN = SIGN | set("""clearing improved regressing elongated wound capsule capsular posterior chamber iol implant sheathed rims rim cuff metallic pigmented ciliary flush limbal limbus center involving foveal parafoveal macular retinopathy scleral depression weiss ring faint fine keratic opening
    angle angles both all with without no any or nor and lower upper lid lids stromal edge edges margin border borders superotemporal superonasal degrees 360 quadrants quadrant four three two one vertical horizontal round oval
    disc cornea lens iris vitreous vessel vessels arteriolar venous pigmentary epithelial defect subepithelial nummular ground glass excellent reflex mature minimal much overlying underlying surrounding apd rapd round reactive light confrontation side sides position""".split())
FINE = re.compile(r"\b(?:no|without|clear|quiet|deep|flat|dry|attached|(?:still |is )on|healthy|pink|sharp|normal|white|clean|intact|full|open|round|reactive|good|great|fine|unremarkable|perfused|centered|position|stable)\b", I)      # in other words normal: a note that says "normal" holds it
MAYBE = re.compile(rf"\b(?:look|check|watch|positive|negative)\w* for\b|{sr.HEDGE.pattern}|{sr.HIST.pattern}|{sr.PLANNED.pattern}|{cov.CONDITION.pattern}|\b(?:was|were|been|uh|um|er|hmm|versus|than|compared|one (?=has|is|in|on|of|at)|old|previous\w*|my|your|he|she|they|you|except|instead|same|other|fellow)\b", I)
NOT_NOW = re.compile(rf"{cov.CONDITION.pattern}|{cov.PAST.pattern}|{sr.HIST.pattern}|{sr.PLANNED.pattern}", I)
INJECTED = re.compile(r"(?:\d\+?|trace|mild(?:ly)?|moderate(?:ly)?|severe(?:ly)?|sectoral|diffuse(?:ly)?|limbal|nasal|temporal|is|are|looks|quite|very|right|left|od|os|eye) inject(?:ion|ed)\b(?! (?:with|of|given|today))|\binject(?:ed|ion) (?:superior|inferior|nasal|temporal|limbal|sectoral|diffuse)\w*|\binjection,? \d\+|\b(?:(?:\d ?\+?|plus|trace|mild|moderate|severe|diffuse|sectoral|limbal|perilimbal|conjunctival)|^\W*(?:a|is|has)|(?:conj|conjunctiva)(?: (?:right|left|both|eyes?|od|os|ou|is|has|a|with|diffuse|mild)){0,4}) flush\b(?! (?:with|until|out|the|it|and|for|to|once|twice|two|three|four|five|repeated\w*|times|daily|again|\d+)\b|,? (?:and )?(?:irrigat|rins|wash))", I)      # redness, not a needle
# talk about the eye that is no finding of today's exam
NOW = re.compile(rf"{INJECTED.pattern}|\blimited\b(?= (?:\w*gaze|\w*duction|motility|elevation))|(?<=gaze )limited|(?<=gaze is )limited|(?<=elevation )limited|(?<=duction is )limited|\bI (?:can |do |just |also )*see\b|\bblurr\w*(?= (?:dis[ck] )?margins?)|(?<=margin )blurr\w*|(?<=margins )blurr\w*|(?<=margins are )blurr\w*|" + "|".join(rf"(?<=vitreous {w})floaters?\b" for w in ("", "right eye ", "left eye ", "both eyes ", "right ", "left ", "od ", "os ", "ou ", "shows ", "has ", "with ")), I)      # words of ELSE that here belong to the finding
ELSE = re.compile(r"\b(?:surgery|surgeon|specialist|clinic|doctor|contacts?|glasses|drops?|ointment|removed|removal|injected|laser(?:ed)?|performed|completed|told|denies|complain\w*|reports?|noticed|feels?|risks?|benefits?|discuss\w*|precautions?|"
                  r"warnings?|symptoms?|signs|floaters?|flashes|pain\w*|itch\w*|burning|vision|blurr?\w*|since|for (?:the (?:past|last) )?\w+ (?:days?|weeks?|months?|years?)|instilled|optometrist|saw|talked|allerg\w+|started|showed|explain\w*|pathology|anesthetized|excised|incised|drained|epilated|watching|causes?|rarely|refer\w*|inject|limited|tolerated|done|went|dilated (?:with|at)|tropicamide|proparacaine|here for|here with|follow[- ]?up|came|see|smaller on|better on)\b", I)
BESIDE = re.compile(r"\b(?:vision|surgery|symptoms?|complain\w*|laser\w*|since|denies|flashes|floaters?|pain|explains|limited)\b", I)      # may stand beside a finding: "3+ nuclear sclerosis, she complains of glare"
# told to the patient or about a complaint, and no eye with it: "The lens is clear. Follow the light, please."
SPOKEN = re.compile(r"^\W*(?:the|this|that|there|it|your|her|his|she|he|they|you|i)\b.*\b(?:is|are|has|have|had|looks?|came|see)\b|\b(?:watch|look out|call|come back|return) (?:\w+ ){0,2}(?:for|if|with)\b", I | re.S)
# Said anywhere, they put the exam before or after them in doubt: it may be another day's, another patient's, the other eye's, or could not be seen
SOURCE = re.compile(r"\b(?:(?<!work )(?<!school )(?<!also )notes?|charts?|records?|letter from|copied|elsewhere|baseline|documented|wrote|(?:her|his|their|an?|last|first|previous) (?:exam|visit)\w* (?:from|in|on|elsewhere)|per dr|according to)\b", I)
# ... or a heading or a short sentence that says whose or which day's exam comes next: "Last visit. Macula hole right eye."
_WHO = r"(?:(?:her|his|the|an?) )?(?:mother|father|brother|sister|son|daughter|parent|donor|resident|optometrist|referring \w+|outside \w+|dr\.? \w+|colleague|partner)"
HEADING = re.compile(rf"^\W*(?:(?:at|on|from|in|the|her|his|this is|here is) )*(?:(?:last|prior|previous|preop\w*|pre-op|postop\w*|outside|old|operative|er|initial|first) (?:visits?|time|week|month|year|exam\w*|findings?|report|day \w+)(?: (?:findings?|exam\w*|report))?|\w+ (?:days?|weeks?|months?|years?) ago|yesterday\b.{{0,20}}|exam\w* (?:on|in|from) [\w/]+|"
                     rf"{_WHO}'?s? (?:exam\w*|findings?)|exam\w* (?:of|by|from) {_WHO}|(?!today)\w+'s (?:exam\w*|findings?|eyes)|(?:referral|referring)(?: \w+)?|letter|goals?|targets?|problem list|warning signs|risks?|(?:past |ocular )*history|when I (?:last )?saw (?:her|him|them)(?: last)?|(?:what )?(?:we|I) want(?: to see)?)(?:\W*$|:)|"
                     rf"\b(?:seen|examined|evaluated) (?:in|at|by)\b|\babout (?:her|his) (?:mother|father|brother|sister|son|daughter)\b|\bhad (?:a|an) (?:normal )?exam\b", I)
# a short sentence of only these words after a finding casts no doubt on it
SMALL_TALK = set("stable doing well good great thanks fine happy compliant tolerating comfortable cooperative alert oriented complaints complaint changes change questions concerns new visual issues problems dilated dilation today".split())
TODAY = re.compile(r"\b(?:today|now|exam(?:ination)?|slit lamp|dilated)\b", I)
MIXED_UP = re.compile(r"\btake (?:that|it) back\b|\btemplate\b|\bbest guess\b|\blook again\b|\bexcept (?:for )?the (?:right|left)\b|\bmixed (?:them |it |the eyes )?up\b|\bother way (?:a)?round\b|\bbackwards\b|\b(?:last|previous|other|wrong|next|different) patient\b|\bwrong eye\b|\bI (?:said|told you|called)\b|\beverything I\b|\b(?:looking at|this is|that is|that's) the (?:right|left|other)\b|\bswapp?ed\b", I)
UNSEEN = re.compile(rf"{ne.NO_VIEW.pattern}|\bno (?:fundus|retinal|macular) (?:details?|view)\b|\bonly (?:see|examine|check|get) the\b|\bhard to examine\b|\bundilated\b|\bblock\w* (?:my|the) view\b|\b(?:did(?: not|n'?t)|not|refused|declined|defer\w*|without|no) (?:to )?(?:be )?dilat\w+|\bdilation (?:refused|declined|deferred)|\b(?:cannot|can'?t|could(?: not|n'?t)|unable to|not) (?:\w+ )?(?:assess|see|view|examine|visuali[sz]e|visible)\w*|\bprosthe\w+|\b(?:poor|limited|no) view\b|\bview (?:is |was )?(?:poor|limited)\b", I)
NO_EYE = re.compile(r"\b(?:prosthe\w+|enucleat\w+|eviscerat\w+|anophthalm\w+|phthis\w+|(?:glass|artificial) eye|scleral shell|uncooperative|examine the)\b", I)
VISION = re.compile(r"\b(?:(?<!tunnel )vision|acuity|va|pressures?|iop|tension|20/\d+|refraction|follow[- ]?up|return|come back|plan|assessment|drops?|surgery)\b", I)      # sentences of the visit that say nothing about the exam before them
REMARK = re.compile(r"^\W*(?:(?:well|oh|hmm+|hold on|wait|actually|but|and|or|no(?=\W*[,.])|not|it|that|this|he|she|they|the (?:right|left|other)|(?:right|left) (?:one|side)|on the (?:right|left))\b\W*)+", I)
DATE = re.compile(r"\b\d{1,2}/\d{1,2}\b|\b(?:19|20)\d\d\b")
DONE_BEFORE = re.compile(r"\b(?:repair\w*|treated|resolved|gone|healed|closed|laser\w*|barricad\w*|status post|s/p|history|removed|operated|surger\w+)\b", I)      # "macular hole right eye, repaired in 2019": that tail is about the finding
TREATS = re.compile(r"\b(?:compress\w*|tears|injections?|glasses|counsel\w*|protection|laser|surgery|ointment|retinopexy)\b[^.;,]{0,30}\b(?:for|around) (?:the |her |his )?$", I)      # "warm compresses for the chalazion"
IN_GENERAL = re.compile(r"^\W*(?:an? |most |many |some )?\w+ (?:people|are (?:little|small|just|common|caused|very common)|can (?:turn|cause|grow|come|get)|is just|closes? in)\b", I)      # "drusen are little deposits"
ONE_NAME = re.compile(r"(?:keratitis|keratopathy|defects?|dystrophy|lesions?|h[ae]*morrhages?)$", I)      # the second word of a name: "punctate keratitis"
# How a note may hold a finding, beside the wordings of exam_details.py; and findings its table has no row for
HELD = {"redness": r"inject\w+|hypera?em\w+|inj", "thickening": r"cme|dme|csme|o?edema", "swelling": r"cme|dme|csme|papill?o?edema", "edema": r"cme|dme|csme|swollen|swelling|thick\w*", "hole": r"fthm|ftmh|lmh|mh", "punctate staining": r"spk|pee|kerat\w+|erosions?",
        "pigment change": r"rpe", "iridotomy": r"p\.?i\.?|lpi", "abrasion": r"scratch|defects?|ed", "keratitis": r"dendrit\w+|ulcer\w*|infiltrat\w*|defects?", "conjunctivitis": r"follic\w+|papill\w+|discharge|inject\w*|inj", "microhyphema": r"hyphema", "transillumination defects": r"tids?", "shallow": r"vh|van herick\w*", "narrow chamber": r"narrow|vh|shallow", "dystrophy": r"abmd|ebmd|mdf\w*|guttat\w+|fecd", "angle closure": r"narrow\w*|closed", "syneresis": r"syneretic", "narrowing": r"narrow|thin", "defect": r"ed|abrasion|scratch", "cell": r"\d\+? c",
        "hemorrhage": r"hyphema|srh|prh", "lesion": r"nev(?:us|i)|papule|bump", "misalignment": r"[lrb]?[exh]t"}
HELD = {n: re.compile(rf"\b(?:{p})\b", I) for n, p in HELD.items()}
ABBREVIATED = [("edema", "cme|csme|dme", r"cme|dme|csme|o?edema\w*|thick\w*|cyst\w*|irf|fluid", ("macula",)), ("vitreous hemorrhage", r"vh(?! (?:grade )?[34]\b)", r"vh|h[ae]*m\w*|heme|blood", ("vitreous",)),
               ("detachment", "rd|rrd|trd", r"r?rd|trd|detach\w*|off", ("periphery", "macula")), ("tear", "hst", r"hst|tears?|breaks?", ("periphery",)), ("hole", "ft?mh|mh|lmh", r"ftmh|fthm|lmh|mh|holes?", ("macula",)),
               ("subretinal hemorrhage", "srh", r"srh|h[ae]*m\w*|heme|blood", ("macula",)), ("subretinal fluid", "csc?r?|srf", r"csc?r?|srf|fluid|serous|detach\w*", ("macula",)), ("vitreoretinopathy", "pvr", r"pvr|vitreoretinopathy", ("periphery",)),
               ("subconjunctival hemorrhage", "sch", r"sch|h[ae]*m\w*|heme|blood", ("conjunctiva",)), ("neovascularization", "knv", r"knv|neovasc\w*|vessels?", ("cornea",))]
FIELD_LOSS = re.compile(r"\b(?:arcuate(?! (?:incision|keratotom|stain|scar)\w*)(?: (?:defects?|loss|scotomas?))?|altitudinal(?: (?:defects?|loss))?|nasal steps?|(?:superior|inferior|nasal) (?:nasal )?steps?|(?:central|temporal) island|(?:enlarged|large) blind spots?|(?:para|ceco)?central scotomas?|paracentral (?:defects?|loss)|tunnel vision|generali[sz]ed (?:depression|constriction)|mean deviation|(?-i:MD)(?= [-−]?\d))\b", I)
MORE = [*((n, re.compile(rf"\b(?:{said})\b", I), re.compile(rf"\b(?:{held})\b", I), f) for n, said, held, f in ABBREVIATED),
        ("glaucomatous", re.compile(r"\bglaucomatous\b", I), re.compile(r"\b(?:glauc\w+|cup\w*|notch\w*|thin\w*|0?\.[5-9]\d?)", I), ("optic_nerve",)),
        ("injected eye", INJECTED, re.compile(r"\b(?:inject\w+|inj|hypera?em\w+|red\w*|flush)\b", I), ("conjunctiva",)),
        ("proptosis", re.compile(r"\b(?:propto\w+|exophthalmos)\b", I), re.compile(r"\b(?:propto\w+|exophthalmos|hertel)\b", I), ("lids",)),
        ("lagophthalmos", re.compile(r"\blagophthalmos\b", I), re.compile(r"\b(?:lagophthalmos|incomplete closure)\b", I), ("lids",)),
        ("retina off", re.compile(r"\bretina is off\b", I), re.compile(r"\b(?:rd|rrd|detach\w*|off)\b", I), ("periphery", "macula")),
        ("dialysis", re.compile(r"\bretinal dialysis\b", I), re.compile(r"\bdialysis\b", I), ("periphery",)),
        ("hemianopia", re.compile(r"\b\w*(?:hemi|quadrant)an\w*op\w+", I), re.compile(r"\b\w*(?:hemi|quadrant)an\w*op\w+|\bhh\b", I), ("visual_fields",)),
        ("field loss", FIELD_LOSS, re.compile(rf"{FIELD_LOSS.pattern}|\b(?:defects?|loss|scotomas?|steps?|constrict\w+|depress\w+|arcuate)\b", I), ("visual_fields",)),
        ("angle", re.compile(r"\b(?:angle recession|peripheral anterior synechiae|pas(?= (?:\d|od|os|ou|from|in|inferior\w*|superior\w*)))\b", I), re.compile(r"\b(?:recession|synechiae?|pas)\b", I), ("anterior_chamber", "iris")),
        ("palsy", re.compile(r"\bpalsy\b(?<!facial palsy)(?<!bell's palsy)|\b(?:internuclear ophthalmoplegia|ino)\b", I), re.compile(r"\b(?:pals\w+|pares\w+|ino|deficits?|limit\w*|(?:ab|ad)duct\w*|internuclear)\b|-\s?\d", I), ("eom",)),
        ("papilledema", re.compile(r"\bpapill?o?edema\b", I), re.compile(r"\b(?:papill?o?edema|swollen|swelling|o?edema\w*|elevated|blurr\w+)\b", I), ("optic_nerve",)),
        ("cotton wool spots", re.compile(r"\bcws\b", I), re.compile(r"\b(?:cws|cotton\W?wool\w*)\b", I), ("vessels",)),
        ("hemorrhage", re.compile(r"\b(?:dbh|dot[- ]blot)\b", I), re.compile(r"\b(?:dbh|h[ae]*m\w*|heme|blot)\b", I), ("macula", "vessels", "periphery")),
        ("hemorrhage", re.compile(r"\bbleed\b", I), re.compile(r"\b(?:bleed\w*|blood|h[ae]*m\w*|heme|hyphema|srh)\b", I), ("macula", "vessels", "periphery", "vitreous", "conjunctiva")),
        ("neovascular membrane", re.compile(r"\b(?:cnv\w?|mnv)\b", I), re.compile(r"\b(?:cnv\w?|mnv|neovasc\w+)\b", I), ("macula",)),
        ("atrophy", re.compile(r"\bga\b", I), re.compile(r"\b(?:ga|atroph\w+)\b", I), ("macula",)),
        ("deficit", re.compile(r"\b(?:not|cannot|can'?t|doesn'?t) (?:\w+ )?(?:(?:ab|ad)duct|elevate|depress)\w*|\blimited (?:\w+ )?(?:(?:ab|ad)duction|\w*gaze|elevation|depression)|\b(?:ab|ad)duction (?:is |was )?(?:limited|reduced|absent)", I), re.compile(r"\b(?:ab|ad)duct\w*|deficits?|limit\w*|restrict\w+|pals\w+|pares\w+|-\s?\d", I), ("eom",)),
        ("not reactive", re.compile(r"\b(?:not|never|doesn'?t|don'?t) react\w*", I), re.compile(r"\b(?:non-?react\w+|unreact\w+|(?:not|no) react\w*|fixed|nr)\b", I), ("pupils",)),
        ("misalignment", re.compile(r"\b(?:eso|exo|hyper)(?:tropia|phoria)\b", I), re.compile(r"\b\w*(?:tropia|phoria)|\b(?:et|xt|ht)\b", I), ("eom",))]
NOT_ON_SCANS = {"lattice", "tear", "nevus", "microaneurysms", "cotton wool spots", "cobblestone", "tortuosity", "nicking", "hemorrhage"}      # named after "OCT done today." they are the exam's again
DISEASE = re.compile(r"\bmacular degeneration\b|\bdisease\b|\bsyndrome\b", I)
NOT = re.compile(r"\b(?:not|never|declined|deferred|didn'?t)\b", I)
PLURAL = re.compile(r"\b(?:corneas|chambers|irides|irises|maculas|maculae|nerves|dis[ck]s|peripheries|conjunctivae)\b", I)      # of both eyes, when no eye is named. Not "lids": one eye has two
# a test; what follows it without naming a part of the eye is still its result ("OCT macula OD dry. OS trace fluid."): scan_reads.py's
TEST = re.compile(r"\b(?:oct|hvf|vf|humphrey|24-2|30-2|10-2 field|visual fields?|(?<!per )fields? (?:today|od|os|ou)|optos|rnfl|gcc|cst|(?:central|macular|foveal|retinal|corneal) (?:\w+ )?thickness|topograph\w*|pachymetry|photos?|scans?|images|autofluorescence|angiogra\w+|b[- ]?scan|imaging|cirrus|spectralis|heidelberg|pentacam|ultrasound|ubm|fa|icg|ct|mri|cell count|(?:operative|pathology|radiology) report)\b", I)
TEST_DONE = re.compile(rf"{TEST.pattern} (?:was |were )?(?:done|taken|obtained|reviewed|performed|today|ordered)\b", I)      # "CME OS, OCT done"
FRONT_TEST = re.compile(r"^\W*(?:(?:the|her|his|an?|today'?s?|today) )*(?:ubm|b[- ]?scan|ultrasound|pentacam|topograph\w*|(?:operative|pathology|radiology) report)(?: (?:today|done|od|os|ou))*\W*$", I)      # a heading: the front of the eye that follows is its result too
SCANNED = {*ne._RET, "optic_nerve", "visual_fields"}
EXAM = re.compile(r"\b(?:exam\w*|slit lamp|dilated|confrontation)\b", I)
CUP = re.compile(r"(?<![\d.])0?\.\d+")
CONJ_INJECTED = re.compile(r"\b(conj\w*(?: \w+){0,2}) injected\b", I)      # "injected" of a conjunctiva is a finding, of a drug it is not
# "assessment" spoken inside a sentence. Not "her last assessment", "no plan for surgery"
SPOKEN_HEAD = re.compile(r"(?:(?<=[,;] )|(?<!\bmy )(?<!\bour )(?<!\bthe )(?<!\ban )(?<!\bthis )(?<!\bthat )(?<!\bher )(?<!\bhis )(?<!\blast )(?<!\bprevious )(?<!\bprior )(?<!\bfurther )(?<!\bnew )(?<!\bsame )(?<!\btreatment )(?<!\bbackup )(?<!\bin )(?<!'s )(?<!\bfirst )(?<!\boriginal )(?<!\brisk )(?<!\bvisual )(?<!\bretinal )(?<!\bclinical )(?<!\bfor )(?<!\bof )(?<!\bno )(?<!\bafter )(?<!\bsince )(?<!\bon )(?<= ))(?:assessment(?: and plan)?|impression|plan)(?= ?[,:])|(?<=[,;] )(?:assessment|impression)\b(?! (?:of|was|today|by)\b)", I)
SEGMENT = re.compile(r"^\W*(?:\w+ ){0,2}(?:segment|lamp|fundus|dilated|eye|exam|lids?|retina)\W*$", I)      # "Slit lamp assessment, cornea scarred": the exam
# Words that make it another day's: "On Monday", "as a child", "before surgery"
NOT_TODAY = re.compile(rf"(?!20/[1-9]\d){DATE.pattern}|{NOT_NOW.pattern}|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day|\b(?:january|february|april|june|july|august|september|october|november|december)\b|\b(?:child\w*|pre-?op\w*|before|history|hx|yesterday)\b|"
                       r"\bthen\b(?= (?:it|he|she|they)\b)", I)
# For lines() alone: short sentences that are no remark about a finding. "Horifery attached.", "Corniclear." (misheard, and fine), "No hemorrhages, both eyes.", "Shield at night."
# A correction said later, even after the assessment: "Macular edema right eye. Assessment, DME. Sorry, I meant the left eye.", "No, 2 plus."
SAID_WRONG = re.compile(r"\b(?:should (?:be|have been|say|have said)|change to (?:\d|trace\b|one\b|two\b|three\b|four\b)(?! drops?\b)|(?:I )?mean(?:t|ing)?|corrections?|sorry|oops|actually|(?:change|make|fix|switch|call) (?:that|it)|(?:change|switch) (?:the )?(?:right|left) (?:to|and)|more like|(?:is|was) really|let'?s call|or rather|excuse me|wrong (?:eye|side|one)|not (?:the )?(?:right|left|od|os)\b|it(?:'?s| is) the (?:right|left)|my mistake|I should say|(?:that|this)(?:'s| is| was) (?:the |in the |on the )?(?:right|left))\b|^\W*(?:no|wait)\s*[,.]", I)
WHICH = re.compile(rf"\b(?:{EYE_WORD}|\d[\d.]*|trace|one|two|three|four)\b", I)
REVERSED = re.compile(r"^\W*(?:oh|oops)\W+(?:it|that)'?s\b|\b(?:disregard|(?:delete|strike|erase|ignore|cancel) (?:that|this|the|it))\b|\b(?:eyes|sides|it|them|that) (?:\w+ )?(?:reversed|backwards?|flipped|switched)\b|\breversed the (?:eyes|sides)\b", I)
GOING_ON = re.compile(r"^\W*(?:it|there|this|that|the \w+)\b.*\b(?:(?:has|have) been|is|are)\b.*\b(?:days?|weeks?|months?|years?)\b", I | re.S)      # "The swelling has been there for three weeks."
# At the beginning of a sentence it holds for all of it: "Last month iritis left eye, synechiae left eye", "Goal, cornea clear, macula dry", "Risks of ..."
NOT_THIS_DAY = re.compile(r"^\W*(?:(?:his|her|their|the) )?(?:wife|husband|partner|family|runs in the family)\W*,|\b(?:risks?|precautions|warned|concern\w*|hop(?:e|ing) (?:for|to)|we want|goals?|next (?:time|visit|step)|ago|last (?:week|month|year|time|visit)|initially|originally|baseline|differential|problem list|emergency room|urgent care|first seen|in (?:march|may)|reported|sent (?:him|her|them|the patient) (?:for|with)|at age \w+|as an? (?:\w+ )?(?:child|kid|boy|girl|adult|teenager)|in the past|last (?:summer|winter|spring|fall|autumn)|unlikely|doubtful|consent|side effects?|"
                         r"rule out|possible|suspect\w*|question of|negative for|(?:look|watch|call|screen)\w* for|wants? to know|asks? about|in the hospital|(?:at|on|from) (?:the|her|his|their) (?:\w+ )?visit)\b", I)
THIS_DAY = re.compile(r"\b(?:today|now|currently|this week|I see|at present)\b", I)
# "No cell, flare, or KP right eye": the "no" is for the whole list
NONE_OF = re.compile(r"\b(?:no|without|neither|negative for|free of|absent|not seeing|(?:do not|don'?t) see|never had|den(?:y|ies))\b", I)
STATED = re.compile(r"\b(?:but|there|has|have|shows?|is|are|with|plus|an?|the|one|two|three|some|just|only|still|now|trace|tiny|small|large|faint|mild|moderate|severe|marked|dense|early|old|new|few|rare|scattered|occasional|present|positive|resolving|improved|worse|stable|post(?=-op)|status)\b|\d", I)
ANGLE = re.compile(r"\b(?:angles?|trabecular)\b", I)
# ... or that it is over: "Chamber 2 plus cell right eye. Now quiet." And where it was seen: "Seen on OCT."
OVER = re.compile(r"^\W*(?:(?:it'?s?|is|are|now|today|all|only|just|looks?|but|completely|much)\W+)*(?:none|clear|quiet|flat|dry|trace|healed|resolved|gone|better|normal|closed|attached)\b(?:\W+(?:now|today|anymore|again))*\W*$", I)
SEEN_IN = re.compile(r"^\W*(?:(?:this|that|it|as|which) )?(?:(?:is|was) )?(?:seen |noted |shown |found )?(?:on|in|per|by|according to|from) (?:the |her |his |an? |today'?s )?(?:\w+ )?(?:oct|scans?|photos?|imaging|images|referral|letter|report|notes?|records?|chart)\b(?:\W+\w+){0,2}\W*$|\b(?:they|he|she|the \w+) told (?:her|him|them|me)\b", I)
HARMLESS = re.compile(r"^\W*(?!un|ab|non|in)\w+(?:clear|quiet|flat|normal)\W*$|^\W*(?:(?!(?:barely|hardly|less|not|never|almost|partly|was|were|except|only|maybe)\b)\w+ (?:is |are )?(?:(?:clear|quiet|deep|flat|dry|attached|healthy|pink|sharp|normal|white|clean|intact|full|open|round|reactive)\b(?:,| and)?\W*)+)?$", I)
CARE = re.compile(r"\b(?:shield|see (?:me|him|her|you|them)|follow|return|come back|call|night|tonight|tomorrow|sle(?:ep|pt)|wear|doing)\b|^\W*(?:(?:in|back in|after) )?(?:\w+ ){0,2}(?:days?|weeks?|months?)\W*$|^\W*(?:corneal )?(?:cultures?|scrapings?|smears?|gram stain)(?: (?:and|cultures?|scrapings?|smears?|gram stain|was|were|taken|sent|done|obtained|to|the|lab|today))*\W*$", I)
GRADE_LAST = re.compile(r", (?:\d ?(?:\+|plus)|trace|mild|moderate|dense)$", I)      # "cornea clear, 2 plus, lens yellow": whose?
SO_THEN = re.compile(r"^\W*(?:(?:and|so|then|now|also|okay|ok|well)\b[ ,]*)+(?:(?:an?|the)\b *)?", I)
# "left" = still there, "right" = exactly or yes: no eye. "Trace cell left in the chamber", "a tear right at 12", "all right, cornea clear"
NO_SIDE = re.compile(r"(?<!the )(?<!his )(?<!her )(?<!on )\b(?:left|right)(?= (?:in|on|at|over|under|behind|along|around|next|beside|near|above|below|through)\b)|"
                     r"(?<=\ball )right\b|^\W*right(?=,)|(?<=[.;] )right(?=,)|(?:^|(?<=[.;?!] ))\W*right(?= (?:so|okay|ok|there|we|well|now|then|alright|and then|let'?s|I|you|it|this|that)\b)|\b(?:no|not any|any|few|little|trace|some|only|bit of) (?:[\w+-]+ ){1,3}(?P<rest>left)(?=\W*(?:[.,;]|$))|"
                     r"\b(?:left|right)(?=(?:[ -](?!eye\b)\w+){0,2}[ -](?:homonymous|hemi\w*an\w*op\w+|quadrant\w*op\w+))|\b(?:left|right)(?= homonymous)", I)      # "right homonymous hemianopia": the side of the field, in both eyes
# A sentence about an eye that names no structure ("The left one is cloudy, vision 20/50") puts what was called normal in doubt. Judged part by part: the
# rest of the sentence may be about vision, drops or a plan
PARTS = re.compile(r"[,;]|\b(?:so|and|but|with|since|because|from|we will)\b", I)
EYE_IS = re.compile(r"^\W*(?:(?:on|in|the|her|his)\s+)*(?:left|right|od|os)(?: (?:eye|one|side))?\W+(?:\w+ly )?(?:is|has|looks?|seems?|still|again|shows?|appears?|something)\b", I)
CORRECTED_TO = re.compile(rf"(?:{sr.CORRECTION.pattern}|\boops\b)([^.;]{{0,30}})", I)
SINCE_SURGERY = re.compile(r"\b(?:after|following|since|status post|s/p) (?:the |her |his |recent )?(?:cataract |glaucoma |retinal? |refractive |corneal )?(?:surgery|prk|lasik|vitrectomy|phaco\w*)\b", I)      # "corneal edema after cataract surgery" is today's, and no cataract
COMPARED = re.compile(r"\b(?:than|compared (?:to|with)|from|since|like|as) (?:an? |the |her |his )?(?:last|previous|prior|old) (?:\w+ )?(?:visit|time|exam|week|month|year|surgery|closure|trauma|injury|disease|infection|inflammation|ulcer)\b", I)      # "more fluid than last visit" is today's
KIN = re.compile(rf"\b{ne._KIN}\b", I)
LIKE_BEFORE = re.compile(r"(?:on\b|unchanged|the same|same|no (?:significant |interval |other )?changes?)\b", I)


@dataclass(frozen=True)
class Finding:
    families: tuple                  # the structure; several: "cornea and lens clear"; () = not known
    eyes: frozenset                  # empty: none was named
    quote: str                       # its own words
    value: str = ""
    sure: bool = False
    rows: tuple = ()                 # (name, how a note may hold it) of each abnormality
    headed: bool = False             # its eye comes from a "Left eye:" further up
    line: str = ""                   # may it be offered as one line to press? "sure", "ask" (which eye, or are all the words its own?) or "" (only quoted)
    unheard: bool = False            # nobody understood these words: _not_heard()
    aside: str = ""                  # no finding itself, but fill() must respect it: "abnormal" (something else said about the structure) or "all" (exam in doubt)


@lru_cache(4096)
def _names(text: str) -> tuple:
    return tuple(f for f, rx in NAMES.items() if rx.search(text))


def _style(words: str) -> str:
    """Does this dictation name the eye before what is said of it, or behind? "" = both or neither: open."""
    first, last = _starts_with_eye(OPENING.sub("", words)), bool(re.search(rf"\b{EYE_WORD}(?: (?:eyes?|sides?))?\W*$", words, I))
    return "" if first == last else "before" if first else "behind"


def _content(words: str) -> set:
    return set(ne._plain(sr.SIDE.sub(" ", words)).split()) - ne.FILLER


def _run_on(text: str, a: int, b: int, sentence: str) -> list[tuple[int, int, bool]]:
    """"Cornea clear chamber deep lens two plus NS": cut before the next structure once the one before has said something. An eye between two
    structures goes to one of them by the way the rest is said ("cornea ulcer OS chamber deep OU"); (start, end, False) when that is open."""
    named = sorted(((m, f) for f, rx in NAMES.items() for m in rx.finditer(text, a, b)), key=lambda x: x[0].start())
    ahead = False
    if len({f for _, f in named}) > 1 or len(named) > 1 and len(sr.SIDE.findall(text[a:b])) > 1:
        # "a cup of 0.5 | and a swollen macula": an article says what the words belong to
        for m, fam in named[1:]:
            if fam != named[0][1] and (art := ARTICLE.search(text, max(a, m.start() - 60), m.start())) and art.start() >= named[0][0].end() and AFTER_IT.match(text[m.end():b]) and (
                    _content(text[named[0][0].end():art.start()]) or _content(OPENING.sub("", text[a:named[0][0].start()]))):      # not "macula with a hole vitreous hazy": that hole is the macula's
                return [*_run_on(text, a, art.start(), sentence), *_run_on(text, art.end("a"), b, sentence)]
        # "quiet conjunctiva clear cornea deep chamber": the words stand in front of the structure, and a cut before each structure would file every one of them one too early
        first, last = _content(OPENING.sub("", text[a:named[0][0].start()])), _content(text[named[-1][0].end():b])
        if first and not last:
            ends = [m.end() for (m, f), (_, g) in zip(named, named[1:]) if f != g]
            return [(x, y, False) for x, y in zip([a, *ends], [*ends, b])]
        # "disc pink swollen macula vessels normal": the macula has no words behind it, so those in front may be its own. Nothing is cut, all is asked
        spoke = bool(first)
        for (m, f), (n, g) in zip(named, named[1:]):
            has = bool(_content(text[m.end():n.start()])) if n.start() > m.end() else f == g
            if spoke and not has and f != g:
                return [(a, b, False)]
            spoke = spoke or has
        if not last:
            return [(a, b, False)]                                # "cornea clear with deep and quiet chamber"
        ahead = bool(first)
    out, at, seen, said, end, sure = [], a, None, False, a, not ahead
    for m, fam in named:
        gap = text[end:m.start()] if m.start() > end else ""
        said = said or bool(set(ne._plain(sr.SIDE.sub(" ", gap)).split()) - ne.FILLER)
        eyes, lead = list(sr.SIDE.finditer(gap)), LEAD.search(gap).start()
        anew = fam != seen or sr.sides(gap[lead:]) and "both" not in gap[lead:].lower() and set(ne._plain(sr.SIDE.sub(" ", gap[:lead])).split()) - ne.FILLER      # "macula flat left eye macula hole", not "Lens OD posterior chamber IOL"
        if seen and said and anew and not TOWARDS.search(gap) and IN_FRONT.search(gap[:lead]):
            sure = False
        elif seen and said and anew and not TOWARDS.search(gap):
            start, open_ = end + lead, ahead or bool(ADJECTIVE.search(gap[:lead]) and not re.search(r"\b(?:and|with)\s+[\w-]+\s*$", gap[:lead], I))
            if eyes:
                style = _style(text[a:b]) or sentence
                open_ = not style
                if style == "behind":
                    tail = end + eyes[-1].end()
                    start = tail + len(re.match(r"\W*(?:eyes?|sides?)?\W*", text[tail:m.start()], I)[0])
            out.append((at, start, sure and not open_))
            at, seen, said, sure = start, None, False, not open_
        seen, end = seen or fam, max(end, m.end())
    return [*out, (at, b, sure)]


@lru_cache(4096)
def _hits(words: str) -> list[tuple]:
    """The abnormal findings in these words, those of the pupils, movements and fields only when they are named."""
    if len(words) > LONG:                    # far longer than any finding: in parts, or the time grows with its square
        return [h for p in textwrap.wrap(words, LONG) for h in _hits(p)]
    more = [(n, said, held, (f,)) for f, rx in MEASURED.items() if rx.search(words) for n, said, held in ed.FINDINGS[f]] + MORE
    hits = ne._hits(words) + [(m.start(), m.end(), n, held, fs) for n, said, held, fs in more for m in ed._said(said, words, False)]
    return [h for h in hits if not (h[2] == "defect" and re.search(rf"\b(?:r?apd|afferent)\b|{FIELD_LOSS.pattern}", words, I))]


def _rows(hits: list[tuple], words: str) -> tuple:
    """(name, how a note may hold it) of each. Two readings of the same words, or a name of two words ("punctate keratitis"), are one finding, held by either."""
    out: list[tuple] = []
    for a, b, name, held, _ in sorted(hits, key=lambda h: h[:2]):
        if out and (a < out[-1][0] or not words[out[-1][0]:a].strip() and ONE_NAME.match(words[a:b])):
            out[-1] = (max(b, out[-1][0]), out[-1][1], (*out[-1][2], (name, held)))
        else:
            out.append((b, name, ((name, held),)))
    return tuple(dict.fromkeys((name, ways) for _, name, ways in out))


def _known(words: str, fam: str) -> bool:
    if len(words) > LONG:
        return False
    left = agreement.ABSENT.sub(" ", ne.NO_DISEASE.sub(" ", OPENING.sub("", words)))
    if NOT.search(left) or ne.STILL_THERE.search(words):
        return False
    left = MEASURED[fam].sub(" ", left) if fam in MEASURED else left
    return ne._unknown(left) <= KNOWN | agreement.NORMAL | agreement.COLOUR.get(fam, set())


def _value(words: str) -> str:
    v = re.sub(rf"\b(?:on|in) (?:the|his|her) (?:right|left)\b(?! (?:eye|side|upper|lower|{PART}))", " ", OPENING.sub("", words), flags=I)
    v = OPENING.sub("", re.sub(r"\s+:", ":", " ".join(ne.EYE_PHRASE.sub(" ", v).split())))      # "Fundus exam right eye: macula hole"
    v = re.sub(rf"\b{EYE_WORD}\b(?! (?:right|left))", " ", v, flags=I)
    v = re.sub(r"(?:,? (?:on|in|of|at) (?:the|his|her)| and)$", "", " ".join(v.split()), flags=I)
    v = " ".join(v.split())
    v = ne.LAST_WORD.sub(r"\1", v if (bare := LABEL.sub("", v)) and len(_hits(bare)) < len(_hits(v)) else bare).rstrip(" .,;:")
    while (w := VERB.sub("", v)) != v:
        v = w
    return re.sub(r"^(?:[ ,;:-]|\.(?!\d))+", "", re.sub(r"\s+([,;.](?!\d))|,(?=\s*,)", r"\1", " ".join(v.split())).rstrip(" .,;:-"))      # ".7" stays ".7"


def _pieces(text: str, clean: str, s: int, e: int) -> list[tuple[int, int, bool]]:
    cuts, at, style = [], s, _style(clean[s:e])
    for m in [*CUT.finditer(clean, s, e), None]:
        end = m.start() if m else e
        if m and m[0].lower() == "and":                           # "flat OD, tear and detachment OS": both are the left eye's; "2+ cell and flare ... left eye": both the right one's
            one, two = clean[at:end], clean[m.end():e]
            parted = sr.sides(one) and not EYE_ONLY.match(one) and (AN_EYE_ENDS.search(one) or re.match(r"\W*(?:(?:in|on|the)\s+)*(?:right|left|od|os)\b(?=\W*\w)|\W*an? (?:[\w+.-]+ ){1,4}(?:right|left|od|os)\b", two, I))
            if not parted and not re.match(r"\W*(?:(?:in|on|the)\s+)*(?:right|left) (?:eye|side)\b(?=\W*\w)", two, I):
                continue
        if clean[at:end].strip():
            if cuts and re.fullmatch(r"\s*and\s*", clean[cuts[-1][1]:at], I) and EYE_ONLY.match(clean[at:end]):      # "in the right and left eye"
                cuts[-1] = (cuts[-1][0], end, cuts[-1][2])
            else:
                cuts += _run_on(clean, at, end, style)
        at = m.end() if m else e
    return [c for c in cuts if clean[c[0]:c[1]].strip()]


def _remark(sent: str) -> bool:
    if re.search(r"\b(?:performed|completed|injected|given|tolerated)\b", sent, I) and not EYE_IS.match(sent):
        return False
    for i, part in enumerate(PARTS.split(re.sub(r"\bagain\b", " ", sent, flags=I))):      # "leaking again" is no plan
        new = {w for w in _content(part) - KNOWN - agreement.NORMAL - SMALL_TALK if not re.search(r"\d", w)}
        if (new or _hits(part)) and not NOT_NOW.search(part) and not KIN.search(part) and not TEST.search(part) and not ne.ANY_MED.search(part) and (not (VISION.search(part) or ELSE.search(part)) or not i and EYE_IS.match(part) and new - {"vision", "pressure", "iop"}):
            return True
    return bool(re.search(r"\bexplains?\b", sent, I))


def _starts_with_eye(words: str) -> bool:
    return bool(re.match(rf"\W*(?:(?:and|in|on|the|his|her)\s+)*{EYE_WORD}\b", words, I))


GRADED = re.compile(rf"^\W*{PART}\W+(?:(?:trace|mild|moderate|severe|dense|[\d.+]+(?: plus)?)\W*)+$", I)      # "lens trace": of what comes next
THERE_IS = re.compile(r"^\W*there(?:'s| is| are)\b", I)
# after a finding, in a piece without one of its own: it was not seen, it is over, or somebody else said so
AGAINST = re.compile(r"\b(?:I|we)(?:'m| am| are)? (?:\w+ ){0,2}(?:(?:\w+n't|(?:do|does|did|is|was|ca|could)nt)|not|none|nothing|no|never)\b|\bnot (?:that|any|there|seen|today|now|present|really|sure|convinced)\b|\b(?:none|nothing|resolved|cleared|gone|closed|unlikely|doubtful)\b|"
                     r"\b(?:oct|scan|angiogram|fa)\b.*\b(?:no|not|dry|flat|clear|negative)\b|\b(?:says?|said|thinks?|told|by report|reported\w*|according|status post|s/p|per (?:the|dr|her|his)|years? ago|months? ago|last (?:year|visit|time))\b", I)
# not words of an exam: "Send to neuro for disc edema", "It is [the left eye] that has the ulcer"
NO_VALUE = re.compile(r"^\W*(?:vitrectomy|surgery|send|start|stop|continue|culture|reason for|to prevent|cryo\w*|laser|inject|tap|refer|order|schedule|treat|it(?:'s| is))\b|\b(?:LPI|iridotomy)\b.*\btoday\b|\bflush (?:with|until|out|the|it|and|for|to|once|twice|two|three|four|five|repeated\w*|times|daily|again)\b|"
                      r"\bno,? (?:\d|trace|one|two|three|four)\b|\b(?:as|so|while|whereas|but|then|and|or|not|spares?|sparing|except|excluding|never)$", I)      # "2+, no 3+"; "lattice as [for the OS]"; "edema, not [the left eye]"
DENIES = re.compile(r"\b(?:I|we|am|are|is|was|it|its|that|this|there|one|a|an|any|the|to|on|in|of|at|and|but|or|so|see|seen|saw|find|found|shows?|showed|looks?|now|today|here|really|actually|all|has|have|had|did|do|does|can|could|be|been|sure|convinced|present|anything|"
                    r"oct|scan|b|angiogram|fa|exam|dry|flat|clear|clean|negative|sorry|wait|anymore|longer|sign|evidence|says?|said|thinks?|told|by|report|reported\w*|according|per|her|his|years?|months?|ago|last|visit|time|ct|dr|optometrist|fine|normal|right|left|both|eyes?|"
                    r"no|not|none|nothing|never|(?:\w+n't|(?:do|does|did|is|was|ca|could)nt)|[smt]|resolved|cleared|gone|closed|unlikely|doubtful)\b", I)
TBUT = re.compile(r"tears?\W+break\W?up\b", I)      # a number at the lamp, no tear of the retina


TAKEN_OUT = re.compile(r"\b(?:foreign body|rust ring|sutures?)\b", I)
REMOVED_NOW = re.compile(
    r"(?<=[,;.]) *(?:and )?(?:(?:the |metallic |metal )?(?:foreign body|rust ring|it|suture)(?: and (?:the )?rust ring)? )?(?:was |were )?removed (?:(?:today|at|the|slit|lamp|with|using|a|an|and|needle|burr|forceps|cotton|tip|swab|under|topical|anesthesia"
    r"|completely|in|full|toto|without|difficulty|complication|complications|foreign|body|rust|ring)\b ?)+(?=[,;.]|$)(?![,;.]? *(?:now|today)\b)", I)      # it was there until the physician took it out


def _taken_back(rows: tuple, eyes: frozenset, after: str) -> bool:
    """"Retinal tear left eye. No tear today." "Macular edema left eye. OCT shows none." Does the next sentence deny the finding?"""
    if (there := sr.sides(after)) and eyes and not eyes & there:
        return False
    if ne.SECTION.match(after):
        return False
    for part in re.split(r"[,;]|\b(?:but|with)\b", after):
        if any(ed._said(rx, part[m.end():] if (m := NONE_OF.search(part)) else part if AGAINST.search(part) else "", False) for _, ways in rows for _, rx in ways):
            return True
    if _names(after) or _hits(after):
        return False
    if re.match(r"\W*no\b,? (?:that|it|this|wait|sorry)\b", after, I):
        return True
    other = {w.lower() for w in re.findall(r"[a-z]+", DENIES.sub(" ", after), I)} - {w for name, _ in rows for w in name.split()}
    return not other and bool(AGAINST.search(after))              # "B scan shows no detachment", "The pain resolved": of something else


def _another(words: str) -> bool:
    """"Horifery flat", "nurse healthy", said after a finding that has its eye: the name of a structure that was heard wrong, and what is normal about it."""
    w = ne.EYE_PHRASE.sub(" ", words).split()
    return len(w) > 1 and bool(ne._unknown(w[0]) - KNOWN - agreement.NORMAL) and not re.fullmatch(r"(?:un|non|ab)\w+|\w+ly|half|part\w*", w[0], I) and bool(re.fullmatch(FINE.pattern + r"\W*(?:(?:and )?" + FINE.pattern + r"\W*)?", " ".join(w[1:]), I))


def _grouped(text: str, clean: str, s: int, e: int, before, apart: bool = False) -> tuple[list[list], bool, dict]:
    """The pieces of one sentence, those about the same finding put together: [start, end, structures, eyes, is the structure and the eye sure]; one
    without structures that is only an eye leads those after it. And: was every word of the sentence about something known?
    The last two of a piece are for lines() alone: is the structure sure, is the eye?
    before: (structures, eyes) of the sentence before. apart: what cannot belong to the finding before it stands alone, without a structure.
    And: start of a piece -> where the words end that speak against its finding."""
    pieces = _pieces(text, clean, s, e)
    parts: list[list] = []
    opening, whole = HEAD.match(text[s:e]), True
    leading = bool(opening) or bool(pieces) and bool(EYE_ONLY.match(clean[slice(*pieces[0][:2])]))           # "Right eye, macula flat, left eye, macula hole"
    end = clean[slice(*pieces[-1][:2])] if pieces else ""
    trailing = bool(sr.sides(end)) and (bool(EYE_ONLY.match(end)) or not _starts_with_eye(end))          # "cornea clear, both eyes, lens clear, both eyes"
    other, spoiled, whose = None, {}, set()
    one = len({frozenset(sr.sides(m[0])) for m in sr.SIDE.finditer(text[s:e])}) == 1 and not (OTHER_EYE.search(text[s:e]) or EYE_MISHEARD.search(text[s:e]))      # no two eyes compete
    mixed = leading and bool(EYE_ONLY.match(end)) and len({frozenset(sr.sides(m[0])) for m in sr.SIDE.finditer(text[s:e])}) > 1      # "Right eye corneal edema, macular hole, left eye": before the words, or after them?
    loose = False                                                 # did the last part take in a piece without an eye after its own eye?
    for n, (a, b, cut) in enumerate(pieces):
        words, eyes, last = clean[a:b], frozenset(sr.sides(text[a:b])), parts[-1] if parts else None
        fams, rows = _names(words), _hits(words)
        own = tuple(dict.fromkeys(f for *_, fs in rows for f in fs))
        if loose and eyes and last[3] != eyes and not STRUCTURE.search(words) and not _starts_with_eye(words):      # "flat OD, a tear at 2, detachment OS": whose tear?
            last[4] = last[5] = False
        if len(parts) > 1 and not eyes and not any(p[2] or not EYE_ONLY.match(text[p[0]:p[1]]) for p in parts[-2:]) and parts[-2][3] != last[3]:
            whose.add(a)                                          # "Right eye, left eye, macular edema"
        if eyes and last and not last[2] and last[3] and eyes != last[3] and not EYE_ONLY.match(words) and EYE_ONLY.match(text[last[0]:last[1]]) or n and re.match(r"\W*(?:(?:in|on|of) )?(?:the )?(?:right|left) eye and (?:the )?(?:right|left)\b", words, I):
            whose.add(a)                                          # "Right eye and left eye corneal edema", "corneal scar, right eye and left macular hole"
        if fams and last and fams == last[2] and fams[0] in MEASURED and not eyes:          # "pupils round and reactive, no APD"
            last[1] = b
            continue
        if apart and last and (not fams and not rows and not (eyes and last[3] and eyes.isdisjoint(last[3])) and (AGAINST.search(against := COMPARED.sub(" ", re.sub(r"\bthan\b.*", " ", words))) or eyes and re.search(r"\b(?:healed|repaired|lasered|regressed)\b", against)) or re.match(r"\W*(?:status post|s/p)\b", words, I)) and _hits(clean[last[0]:last[1]]):
            last[5], spoiled[last[0]] = False, b                  # quoted together, and no line
            continue
        if apart and not fams and not rows and last and not last[3] and eyes and _starts_with_eye(words) and re.fullmatch(rf"(?:is )?{FINE.pattern}", ne.EYE_PHRASE.sub(" ", words).strip(" .,;"), I) and _hits(clean[last[0]:last[1]]):
            parts.append([a, b, (), eyes, False, True, True])     # "corneal edema, left eye fine": not "corneal edema, fine"
            continue
        if apart and not fams and not rows and last and last[2]:         # no words of the finding before it
            test, tears = TEST.match(words.lstrip(" ,")), TBUT.match(text[last[1]:b].lstrip(" ,"))
            if test or last[3] and (tears or (eyes or AN_EYE_ENDS.search(clean[last[0]:last[1]])) and _another(words)):
                parts.append(other := [last[1] if tears else a, b, (), eyes or (frozenset() if test else last[3]), False, True, True])
                continue
        elif last and last is other and not fams and not rows and not _starts_with_eye(words):      # "nurse healthy, 0.3 both eyes"
            last[1], last[3] = b, eyes or last[3]
            continue
        if last and last[2] and not fams and not rows and not eyes and (ELSE.search(words) or NOT_NOW.search(COMPARED.sub(" ", words)) or KIN.search(words)) and not DONE_BEFORE.search(words):
            last[4] = False                                       # "macula drusen OD, discussed AREDS": another matter, the finding stands
            continue
        if apart and last and fams == last[2] and rows and not last[3] and GRADED.match(clean[last[0]:last[1]]):      # "lids mild, meibomian gland dysfunction both eyes"
            last[1], last[3] = b, eyes
            continue
        if fams:
            parts.append([a, b, fams, eyes, cut and bool(STRUCTURE.search(words)), cut, True])
        elif EYE_ONLY.match(words):
            if leading:
                parts.append([a, b, (), eyes, True, True, True])
            elif last and not last[3]:
                follows = n + 1 < len(pieces) and sr.sides(text[slice(*pieces[n + 1][:2])])      # "cornea clear, both eyes, lens 2+ NS OD": what follows has an eye of its own
                last[1], last[3], last[4], last[6] = b, eyes, last[4] and trailing, last[6] and bool(trailing or follows or one and (len(eyes) == 2 or not (before and before[1] and before[1] != eyes)))
            elif last and eyes != last[3]:
                last[4] = last[6] = False                                   # "cornea clear right eye, left eye": of what?
        elif last and last[2] and (not own or set(own) & set(last[2])) and not (apart and rows and last[2] != ("periphery",) and re.search(r"\bperipheral\b", words, I)):
            if eyes and last[3] and eyes != last[3]:
                parts.append([a, b, last[2], eyes, *(k and bool(own or last[2] == ("optic_nerve",) and CUP.search(words) or all(agreement.is_normal(_value(words), f) for f in last[2])) for k in last[4:6]), True])
                last[6] = last[6] and parts[-1][5]                 # "microaneurysms in the right eye and then in the left"
            else:                                                 # "nerves pink, the left one pale": one eye named late may not be for all of it
                loose = bool(last[3]) and not eyes
                two = apart and not last[3] and eyes and rows and not NONE_OF.search(words) and _hits(clean[last[0]:last[1]]) and not NONE_OF.search(clean[last[0]:last[1]])      # "retinal tear, lattice both eyes": the tear too?
                named_only = _starts_with_eye(words) and re.fullmatch(rf"\W*(?:(?:the|and|on|exam)\W+)*{PART}\W*", clean[last[0]:last[1]], I)      # "conjunctiva, OS 2 plus flush": the pause is only the speaker's
                last[6] = last[6] and not two and (bool(last[3] or named_only) or len(eyes) != 1) and not ne._unknown(agreement.ABSENT.sub(" ", COMPARED.sub(" ", words))) - KNOWN - agreement.NORMAL
                last[1], last[3], last[4] = b, last[3] or eyes, last[4] and (bool(last[3]) or len(eyes) != 1)
                continue
        elif rows:
            parts.append([a, b, own if len(own) == 1 else (), eyes, False, True, True])
        elif not last and before and opening and eyes and eyes != before[1] and before[0]:                # "Optic nerve 0.5 right eye. Left eye 0.7."
            told = _value(words)                                 # "Left eye quiet." may be the whole eye's
            if CUP.search(words) and before[0] == ("optic_nerve",) or told and not (re.fullmatch("quiet|white", told, I) and set(before[0]) - {"anterior_chamber", "conjunctiva"}) and all(agreement.is_normal(told, f) for f in before[0]):
                parts.append([a, b, before[0], eyes, bool(CUP.search(words)), True, True])
            else:
                whole = False
        elif eyes or len(words) > LONG or DATE.search(words) or ne._unknown(OPENING.sub("", words)) - KNOWN - agreement.NORMAL:                              # "Goal, macula dry OS"
            whole = False
        loose = False
    if leading and parts and not parts[-1][2] and EYE_ONLY.match(clean[parts[-1][0]:parts[-1][1]]):        # an eye with nothing after it
        whole = False
    for p in parts:
        if p[0] in whose or mixed and not p[3]:
            p[3], p[4], p[6] = frozenset() if p[0] in whose else p[3], False, False
    return parts, whole, spoiled


def _one_eye(words: str) -> bool:
    """False for "0.7 right 0.8 left": two eyes with a value each."""
    return len(sr.SIDE.findall(words)) < 2 or len(sr.SIDE.findall(words)) == 2 and bool(re.search(r"\b(?:right|left) (?:eye )?and (?:the )?(?:right|left)\b", words, I))


def _joined(words: str, fam: str) -> bool:
    """"a scar and an implant", "nerve 0.4 and drusen": what is joined by "and" may sit somewhere else than the structure that is named."""
    name, hits = NAMES[fam].search(words), _hits(words)
    if fam not in ne._RET and re.search(r"\bretina", words, I) or name and re.search(r"\w.*\b(?:and|with) an?\b", words[:name.start()], I):      # "vessels normal detached retina", "an open angle and a flat iris"
        return True
    if not name or not hits:
        return False
    if any(h[1] <= name.start() for h in hits) and _content(words[name.end():]) and not re.match(r"\W*(?:of|in|at|on|with|and|near|from)\b", words[name.end():], I):      # "a scar lens clear"
        return True
    if any(h[1] <= m.start() < name.start() for h in hits for m in re.finditer(r"\b(?:and|with)\b", words, I)):
        return True
    a, _, _, _, fams = min(hits, key=lambda h: h[0] < name.end())      # the first one behind the name
    between = words[name.end():a]
    return a >= name.end() and fams[0] != fam and bool(re.search(r"\w.*\band\b", between, I) or "with" not in between and agreement.NORMAL & _content(between))      # "macula flat inferior retinal detachment"


def _clear_words(value: str, words: str, fams: tuple, rows: tuple) -> bool:
    """Are these words a whole finding of these structures, every one of them known and nothing left open in them?"""
    if not value or len(words) > LONG or DATE.search(value) or len(CUP.findall(value)) > 1 or LIKE_BEFORE.match(value) or re.fullmatch(PART, value, I) or ne.DANGLING.search(value) or re.match("and ", value, I) or sr.sides(value) or not all(_known(words, f) for f in fams):
        return False
    normal = all(agreement.is_normal(value, f) for f in fams) or not rows and set(fams) <= set(MEASURED)
    if len(fams) != 1 and not normal:                             # "cornea and lens clear" is one finding for two; an abnormality belongs to one
        return False
    says = rows and not set(fams) <= set(MEASURED) or fams == ("optic_nerve",) and CUP.search(value) or SIGN & set(ne._plain(value).split()) or re.match(r"(?:no|without) ", value, I)
    if _joined(words, fams[0]):
        return False
    where: dict[str, set] = {}                                    # abnormality -> where it can be. At the back of the eye it may be anywhere
    for *_, n, _, fs in _hits(words):
        where.setdefault(n, set(fams) if n in ne.LOOSE | {"fluid"} else set()).update((*fs, *ne._RET) if set(fs) & set(ne._RET) else fs)
    return bool(normal or says) and all(set(fams) & places for places in where.values())


def _tangled(sent: str, parts: list[str], eyes: list) -> bool:
    """Two eyes in one sentence, and which finding is whose is open: "right eye, cornea clear, macula edema, now left eye, cornea scar", "right eye, lens
    2 plus, macula edema left eye, lens 1 plus", "OD macula flat, OS the same but with drusen", "chamber deep, right eye chamber shallow, left eye"."""
    ones = {frozenset(x) for m in sr.SIDE.finditer(sent) if len(x := sr.sides(m[0])) == 1}
    other = bool(OTHER_EYE.search(sent) or EYE_MISHEARD.search(sent))
    if len(ones) + other < 2:
        return False
    if _starts_with_eye(OPENING.sub("", sent)):                   # each eye holds until the next one, so the next one has to stand at a beginning
        at_start = sum(bool(EYE_ONLY.match(w) or _starts_with_eye(w)) for w in parts)
        return any(e is not None and not e for e in eyes) and (other or bool(AGAIN.search(sent)) or sum(len(sr.sides(m[0])) == 1 for m in sr.SIDE.finditer(sent)) > at_start)
    if any(e and (m := MID_EYE.search(w)) and _content(LABEL.sub("", w[:m.start()])) for w, e in zip(parts, eyes)):      # "chamber deep, right eye trace flare, left eye"
        return True
    return any(e and len(e) == 1 and _starts_with_eye(w) and eyes[i] is not None and not eyes[i] for i, (w, e) in enumerate(zip(parts[1:], eyes[1:])))


def _headings(text: str, spans: list) -> tuple[list[tuple[int, int]], set[int]]:
    """Speech without full stops: "macula flat both eyes, assessment, dry eye": the rest of that sentence is no exam finding. The sentences cut
    there, and where those begin that are not the exam. Only that sentence: "OD edema, plan, Eylea. OS drusen."."""
    out, heads = [], set()
    for s, e in spans:
        for m in SPOKEN_HEAD.finditer(text, s, e):
            if text[s:m.start()].strip(" ,") and not SEGMENT.match(text[s:m.start()]):
                out.append((s, m.start()))
                s = m.start()
                heads.add(s)
        out.append((s, e))
    return out, heads


# The history told in one breath with the exam: "painful right eye since yesterday, conjunctiva OD 3 plus injection, ...". For lines() alone.
# Every word of the history has to be one of these. A word that brings in somebody else or another exam (seen, told, visit, treated, cornea) never belongs here
TOLD = set("""she he they patient is was has had have been with without a an the her his their of on to at and or but it its that this in both eye eyes right left od os ou one no not new any some very more much less little bit also only up just when while from by into
    year years old man woman male female who here for because presents presenting comes came complaining complains complaint complaints denies reports noticed notices says feels feel feeling here's he's she's again well doing happy
    pain painful painless sore soreness ache aching achy throbbing stabbing dull deep sharp hurts red pink redness light sensitive sensitivity photophobia photophobic blurry blurred blurring blurriness blur vision loss slightly irritated irritation itch itchy itching burning burns gritty scratchy tearing watery watering
    discharge mucus mucous yellow green thick crusty crusting sticky stuck shut foreign body sensation something sand flashes flash flashing lights floaters floater curtain shadow wavy lines distortion glare halos headache headaches nausea swelling swollen puffy bump dry dryness double discomfort trouble
    worse worsening better getting same similar mild moderate severe sudden suddenly gradual gradually constant fine unchanged stable cold
    contact soft monthly wearer wears wearing contacts slept sleeping sleeps swam swimming showers showered overnight daily night morning evening waking reading driving opening closing blinking computer
    since yesterday today monday tuesday wednesday thursday friday saturday sunday weekend last past week weeks month months day days hour hours minutes ago started starting began woke onset about around almost over couple few several half ongoing every
    two three four five six seven eight nine ten eleven twelve once twice first second third episode episodes attack attacks bout bouts surgery laser lasik prk injection injections cataract
    hit struck poked scratched scratch splashed splash rubbed rubbing fingernail finger branch tree stick ball tennis elbow metal steel dog cat baby toddler flew grinding hammering welding drilling paint chemical bleach dust injury trauma fell getting after work working yard garden gardening rinsed
    va acuity pressure pressures iop history fever sores uncorrected corrected correction pinhole plus minus mmhg using uses drops artificial tears nothing helps help""".split())
LIVING = set("having tolerating them well takes taking wears using works about aspirin unchanged".split())      # beside them, in what a patient tells of a day like any other
# ... and beside the name of a drug: "the brimonidine made her eyes red so she stopped it last month, she has asthma, so no timolol", "last Eylea six weeks ago"
ON_DRUGS = set("made makes making so stopped because of ran out switched changed off missed missing doses dose refill tolerated tolerates tolerate asthma copd injected drop allergic".split())
# ... and the disease somebody comes for: "Branch vein occlusion left eye"
ILLNESS = set("retinopathy occlusion degeneration amd glaucoma brvo crvo suspect".split())
ILLNESS_OF = set("here for follow up check visit with known a the her his he she is and in of right left both eye eyes od os ou wet dry exudative neovascular macular age related proliferative nonproliferative non diabetic branch central retinal vein artery primary open angle mild moderate severe early advanced stable".split())
_NUMBER = r"(?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|couple|few|several|half|of)"
_WEEKDAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
LASTING = re.compile(rf"\bfor (?:(?:the|past|last|about|around|over|almost) )*(?:{_NUMBER} )+(?:hours?|days?|weeks?|months?|years?)\b|\b{_NUMBER}[- ](?:hour|day|week|month|year)s? history of\b", I)
LONG_AGO = re.compile(r"\bago\b|(?<!the )\blast (?:week|month|year)\b|\bin the past\b|\bonce\b", I)
SINCE = re.compile(r"\bsince\b|\b(?:started|starting|began|onset|woke)\b(?!.*\b(?:months?|years?)\b)", I)      # what "started two years ago" may be long over
EPISODE = re.compile(r"\b(?:episodes?|attacks?|bouts?)\b", I)
PROCEDURE = re.compile(r"\b(?:surgery|laser|lasik|prk|injections?)\b", I)
HURT = re.compile(r"\b(?:hit|struck|poked|scratch(?:ed)?|splash(?:ed)?|metal|steel|flew|injury|trauma|fell|bleach|chemical|paint|welding|grinding|hammering|elbow|foreign body)\b", I)
JUST_NOW = re.compile(rf"\b(?:yesterday|last night|hours? ago|(?:one|two|three|four|[1-4]) days ago|{_WEEKDAY})\b", I)
COMPLAINS = re.compile(r"\b(?:pain\w*|sore\w*|ach\w+|hurts|red\w*|pink|light sensitiv\w+|photophobi\w+|blur\w*|vision|irritat\w+|itch\w*|burn\w*|gritty|scratchy|tearing|water\w+|discharge|foreign body|flash\w*|floaters?|curtain|shadow|distortion|glare|halos|headaches?|swelling|swollen|bump|dry\w*|double|discomfort|stuck|better|worse)\b", I)
# "Two weeks ago, ..." and "On Monday ..." bring in what follows; "pain since Monday" does not
DAY_FIRST = re.compile(rf"^\W*(?:(?:and|but|then|on|in|at|about|around|almost|over|just|the|past|a|this|only) )*(?:yesterday|last (?:night|weekend|week|month|year|{_WEEKDAY})|{_WEEKDAY}|weekend|(?:{_NUMBER} )+(?:hours?|days?|weeks?|months?|years?) ago)\b", I)
ANY_DAY = re.compile(rf"\b(?:yesterday|last|ago|{_WEEKDAY}|weekend)\b|{LASTING.pattern}", I)
SOMEBODY = re.compile(r"\b(?:her|his|their) (?:old )?(?:man|woman)\b", I)
MEASURES = re.compile(r"^\W*(?:\d|vision|va|acuity|pressures?|iop)", I)
IN_CONTACTS = re.compile(r"\b(?:contact|soft|daily|monthly|(?:in|wears|wearing)(?: (?:her|his|the))?) lens(?:es)?\b", I)
GLUED = re.compile(r"(?:lids|conjunctiva|cornea|chamber|ac|iris|lens|vitreous|macula|nerve|disc|periphery)o[dsu]", I)      # heard as one word: "lidsod mild swelling", "maculaouflath"
EXAM_NAMED = re.compile(r"\W*(?:(?:on|the|today'?s?|dilated) )*(?:exam|slit lamp(?: exam)?|sle)\b(?: (?:today|shows|showed|reveals|with))*\W*", I)
EXAM_BEGINS = re.compile(rf"^\W*(?:(?:(?:on )?(?:the )?(?:exam|slit lamp(?: exam)?|sle|dilated exam)(?: (?:shows|reveals|with))?|today|there (?:is|are)|the|his|her|both|{EYE_WORD}|eyes?|upper|lower)\W+)*(?:{PART}|{GLUED.pattern}\b)", I)
EXAM_ANEW = re.compile(r"^\W*(?:(?:on|in|at|the|my|her|his|today'?s?|now|repeat|follow[- ]?up) )*(?:exam\w*|slit lamp|today|now)\b", I)
OUTSIDE = re.compile(rf"{SOURCE.pattern}|{ne.ELSEWHERE.pattern}|{cov.NOT_MINE.pattern}|\b(?:urgent care|emergency|hospital|referr\w+|optometr\w+|er|ed|(?:that|this) (?:was|is) (?:what|on|at|from|the)|those (?:are|were)|they (?:saw|said|found)|initial|(?:first|morning|earlier|previous) exam|by (?:the )?(?:nurse|phone)|on (?:the )?phone|feared|monitor)\b", I)
ANOTHER_TIME = re.compile(r"\b(?:(?:last|prior|previous|first|earlier) (?:\w+ )?(?:visit|exam\w*|time|appointment|gonioscopy|oct|fields?)|in (?:march|may|\d{4})|prior|previous(?:ly)?|earlier|old|outside|another (?:clinic|doctor|office|hospital)|other (?:clinic|doctor|office|hospital)|clinic|hospital|optometr\w+|dr|doctor|physician)\b", I)
BACK_THEN = re.compile(r"\b(?:(?:at|by|since) (?:that|the) time|that (?:time|day|visit|week)|back then|since then|then|treated|resolved|healed|cleared|recovered|went away|improved|gone|today|now|currently|at present|at first|at (?:the )?onset|initially|this (?:time|week|visit|month))\b", I)
# A later sentence that names no structure and still tells that the exam before it was an earlier one: "Today the eye is white and quiet.", "It went away."
LATER = re.compile(r"\b(?:exam|recheck today|(?:here|back|in) (?:today )?for|(?:is|are|looks?|now) (?:\w+ )?(?:white|quiet|better|fine|normal)|eyes? (?:white|quiet|fine|better)|much better|better|day (?:one|two|three|four|five|six|seven|\d+)|after (?:\w+ ){1,3}(?:hours?|days?|weeks?)|remains?|remained|went away|healed|finished|completed|was (?:given|started|put|treated)|we used|used|got|partner|saw|seen|took|later|back to normal|only an? (?:faint|small|tiny))\b", I)
GONE = re.compile(r"\b(?:gone|cleared|resolved|dissolved|shrunk|shrank|smaller|down to|is out|are out)\b|^\W*(?:only|quiet|white and quiet|all quiet|\w+ (?:day|week|month)s? check|follow[- ]?up(?=\s*,))\b", I)
STARTS_TODAY = re.compile(r"\b(?:start|begin|give|send|refer|culture\w*|inject|prescri\w+)\b", I)
DONE_TODAY = re.compile(r"\b(?:performed|removed|given|injected|lasered|completed|done|taken)\b.*\b(?:today|at the slit lamp)\b", I)      # "SLT performed left eye today": no second exam
SAID_BESIDE = set("vision acuity pressure pressures iop seidel fluorescein uptake stain".split())


def _strange(words: str) -> bool:
    """Does it hold a word that is none of an exam? One the speech engine got almost right ("quiped") does not count."""
    odd = {w for w in ne._unknown(agreement.ABSENT.sub(" ", COMPARED.sub(" ", words))) - KNOWN - agreement.NORMAL - SAID_BESIDE if not re.search(r"\d", w) and not GLUED.match(w)}
    return len(odd) > 1 or any(not _names(words) or not get_close_matches(w, agreement.NORMAL | KNOWN, 1, 0.7) for w in odd)


CORNEA = r"\b(?:corneas?|corneal|cornea's|conjunctiva\w*|limb\w+|k)\b"
EDGE = re.compile(r"\b(?:in|at|near|along|toward) (?:the |its |her |his )?(?:\w+ ){0,3}periphery\b", I)
RETINAL = re.compile(r"\b(?:retina\w*|tears?|holes?|breaks?|lattice|detach\w*|laser\w*|drusen|cobblestone|schisis|vitre\w+|h[ae]+morrhages?|dilated|fundus|chorio\w*|white|pressure|atroph\w*|pigment\w*|dot|blot|cotton|exudates?|tufts?|nevus)\b", I)


NEXT_EYE = re.compile(rf"[,;]\s*(?:(?:and|the|in|on|his|her) )*{EYE_WORD}(?: eye| side)?\s*[,;:]\s*", I)
OTHER_IS = re.compile(r"(?:is |are |all |the same|completely |entirely |otherwise |looks? )*(?:quiet|normal|clear|white|fine|unremarkable|attached|flat|dry|healthy|same|unaffected|uninvolved|okay|ok|good|scar)\b", I)


def _on_treatment(seg: str) -> bool:
    """A part about a drug, an injection or the disease that is treated, in the past or as ever, and about nothing else."""
    words = set(re.findall(r"[a-z']+", ne.ANY_MED.sub(" injection ", seg).lower()))
    if "asthma" in words or "injection" in words and (ne.ANY_MED.search(seg) or LONG_AGO.search(seg)):
        return words <= TOLD | LIVING | ON_DRUGS
    return bool(words & ILLNESS) and words <= ILLNESS | ILLNESS_OF


def _history(text: str, s: int, e: int) -> int:
    """Where the exam begins in a sentence that starts with the history, or s. "Painful right eye since yesterday, conjunctiva OD 3 plus injection":
    the pain is from yesterday, the exam is not. It has to be plain that the day belongs to the complaint alone and that one exam follows, today's;
    then the sentence is read as if there were a full stop between the two. An old exam told in the same breath gives itself away by a word that is
    none of an exam, by another place or day, or by naming the same structure again."""
    at, day, needs, had, tail, cataract, treated = s, False, 1, None, None, None, False
    for m in re.finditer(r"[^,;]+(?:[,;]|$)", text[s:e]):
        seg = text[s + m.start():s + m.end()]
        if not seg.strip(" ,;"):
            at, tail = s + m.end(), None                          # blanked out: "last A1c 7.1"
            continue
        if _on_treatment(seg):
            at, tail, treated = s + m.end(), None, treated or bool(ANY_DAY.search(seg))
            day = day or treated
            continue
        if not set(re.findall(r"[a-z']+", IN_CONTACTS.sub(" ", seg).lower())) <= TOLD or not re.search(r"\w", seg) or SOMEBODY.search(seg):
            break
        going = SINCE.search(seg) or LASTING.search(seg) and not LONG_AGO.search(seg)      # "for a week last year" is over
        if ANY_DAY.search(seg):
            hurt = HURT.search(seg)
            just_now = JUST_NOW.search(seg) and not re.search(r"\b(?:weeks?|months?|years?)\b", seg, I)
            long_ago = EPISODE.search(seg) or hurt and not just_now
            if DAY_FIRST.match(seg) or not (going and (day or COMPLAINS.search(text[s:s + m.end()]) or hurt or long_ago) or hurt or long_ago or PROCEDURE.search(seg)):
                return s
            if not going and (long_ago or not hurt):
                needs = max(needs, 3 if long_ago else 2)
                had = had or (set() if long_ago else None)
            day = True
            cataract = cataract or re.search(r"\bcataract surgery\b", seg, I) and (sr.sides(seg),)
        if had is not None and not going and not MEASURES.match(seg):
            had = (had or set()) | sr.sides(seg)                  # "two attacks last year in the right eye, one in the left eye"
        if tail is not None and EYE_ONLY.match(seg):
            return s                                              # "right eye, left eye, conjunctiva injected"
        at, tail = s + m.end(), s + m.start() if EYE_ONLY.match(seg) else None
    at = at if tail is None else tail                             # "..., left eye, conjunctiva injected": the eye belongs to the exam
    if not day or at >= e or not EXAM_BEGINS.match(text[at:e]):
        return s
    if m := EXAM_NAMED.match(text, at, e):
        at = m.end()                                              # "slit lamp shows cornea OS ulcer": no words of the finding
    exam = [x for x in re.split(r"[,;]", re.sub(rf"\b({PART}\s*),(?=\s*{EYE_WORD}\b)", r"\1 ", text[at:e], flags=I)) if x.strip()]      # "cornea, OS clear" is one
    later = [text[a:b] for a, b in sr.sentences(text) if a >= e][:40]
    tested = False                                                # "OCT done, thickness down to 310 left"
    named, last, first = {}, None, set()                          # (structure, eye) -> was it named?
    for i, x in enumerate(exam + later):
        if ne.SECTION.match(x) or SPOKEN_HEAD.search(x) or re.fullmatch(r"\W*(?:assessment|impression|plan)\W*", x, I):
            break
        here, fams, eyes = i < len(exam), _names(x) if STRUCTURE.search(x) else (), sr.sides(x)
        tested = here and bool(TEST.search(x) or tested and not fams and not _hits(x))
        if tested and not NOT_TODAY.search(TODAY.sub(" ", x)) or TEST.search(x) and not NOT_TODAY.search(TODAY.sub(" ", x)) or DONE_TODAY.search(x) and not OUTSIDE.search(x):
            continue
        if OUTSIDE.search(x) or here and (_strange(x) or NOT_TODAY.search(COMPARED.sub(" ", x)) or re.search(r"\bdr\W*$", x, I)) or not here and fams and EXAM_ANEW.match(x):
            return s
        if not here and not fams and not MEASURES.match(x) and (LATER.search(x) or TODAY.search(x) and not STARTS_TODAY.search(x)):
            return s
        if not here and (GONE.search(x) and not MEASURES.match(x) or (m := re.match(r"\W*no (?:more )?(\w{4,})", x, I)) and (m[1].lower().startswith("stain") or re.search(rf"\b{m[1].rstrip('s')}", text[at:e], I))):
            return s                                              # "cornea OS 4 mm defect. No staining.": found at another visit
        y = COMPARED.sub(" ", x)
        if (here or fams or _hits(x)) and BACK_THEN.search(re.sub(r"\bimproved\b", " ", y) if treated else y) and not re.search(r"\bnow,? (?:the |on the )?(?:right|left)\b", x, I):
            return s
        if cataract and "lens" in fams and re.search(r"\b(?:nuclear|cortical|cataracts?|brunescent|ns|psc|subcapsular)\b", x, I) and (not cataract[0] or cataract[0] & (eyes or cataract[0])):
            return s                                              # the lens that was taken out
        for f in fams:
            for eye in eyes or (("OD", "OS") if f != last else ()):      # "lens OD PCIOL, capsule clear" goes on with the same
                if named.get((f, eye)):
                    return s
                named[f, eye] = True
        last, first = fams[-1] if fams else last, first or eyes
    # An old episode may have been told with its own exam: what follows must be broad and begin with an eye that did not have it
    broad = len({f for x in exam if STRUCTURE.search(x) and sr.sides(x) for f in _names(x)}) >= needs if needs > 1 else sr.sides(text[at:e])
    return at if broad and (had is None or had and first - had) else s


# Parts between commas that say nothing about the exam and hold a word that speaks against everything behind them ("last A1c 7.1": a test. "Diabetic for
# ten years"). Whole parts of these words only: the first set makes it one, the second may stand beside it
_COUNTED = "one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty point percent".split()
NO_EXAM = (({"hba", "sugar", "sugars", "glucose"}, {*_COUNTED, *"her his the their a an and but with last latest recent most morning fasting blood hemoglobin glycated control controlled is was were are has have had been at of in around about running under over from to up down between okay ok good fine great high low higher lower poor poorly well better worse better today yesterday month months week weeks year years ago keep keeping get getting please we want".split()}),
           ({"diabetic", "diabetes", "hypertension", "hypertensive"}, {*_COUNTED, *"type he she they patient is s has had with a an and the her his for about over almost more than past last years year long standing longstanding on insulin metformin annual yearly routine check exam eye here since mellitus".split()}),
           ({"pressure", "pressures", "iop", "iops", "vision", "acuity", "va"}, set("the and with by at to in on of is are was s up down from around about today now improved better dropped same good fine high low visual best corrected uncorrected correction without pinhole plus minus over mmhg applanation tonopen icare right left od os ou both each eye eyes side sc cc ph one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty".split())),
           ({"doing"}, {*_COUNTED, *"she he they patient is s are great well good fine okay ok better very really overall today on day week month post op".split()}))
# ... and a test with an ordinary result, between the findings of an exam told eye by eye: "right eye, OCT normal, cornea clear, ..., left eye, ..."
A_RESULT = re.compile(rf"\W*(?:(?:the|and|her|his|today'?s?|{EYE_WORD}|eyes?|side) )*(?:gonio(?:scopy)?|pachy(?:metry)?|(?:corneal )?topography|oct(?: (?:macula|nerve|rnfl))?)\W+(?:(?:is|was|are|the|to|of|at|in|and|on|all|{EYE_WORD}|eyes?|side|today|normal|open|regular|stable|unchanged|dry|full|360|scleral spur|ciliary body|grade|microns?|both|\d+)\b\W*)+", I)
A_FIELD = re.compile(r"\b(?:(?:humphrey|goldmann|octopus|automated|visual|confrontation) )*(?:fields?|h?vf|(?:humphrey )?(?:24-2|30-2|10-2)(?: fields?)?)(?: (?:tests?|testing|exam|24-2|30-2|10-2))*\b|\bhumphrey\b", I)      # the one test the exam has a box for
SMALLER = re.compile(r"\b(?:constrict(?:ed|ion)|restricted|depressed)\b", I)      # said of a visual field
FIELD_SHOWS = re.compile(rf"^\W*(?:(?:the|her|his|today'?s?) )*(?:{A_FIELD.pattern}\W*)?(?:(?:done|performed|testing|today|now|shows?|showed|with|is|are|has|have|an?)\b\W*)*", I)
NO_NEW_VESSELS = re.compile(r"\bno new vessels\b", I)
MORE_NUMBERS = re.compile(rf"(?=.*\d)(?!.*(?<!\d)0?\.\d)\W*(?:(?:and|on|in|the|is|{EYE_WORD}|eyes?|side|\d+(?:[/.]\d+)?)\b\W*)+", I)      # "pressure 24 on the right, 16 on the left"; ".8 left eye" is a cup
FULL_FIELDS = re.compile(r"(?:^|(?<=[,;]))\W*(?:(?:the|and|her|his|their) )*(?:(?:visual|confrontation) )?fields?(?=[^,;]*\b(?:full|intact|normal)\b)(?: (?:are|is|were|was|full|intact|normal|to|by|on|with|confrontation|finger|counting|in|of|the|both|each|right|left|eyes?|od|os|ou))+\W*(?=[,;]|$)", I)      # at the slit lamp, not a machine's "visual field today full"


def _no_exam(text: str) -> str:
    """The text with those parts blanked out. Parts that name ONE eye stay where the exam behind them may lean on it: "left eye vision 20/80, cornea scar"."""
    for s, e in sr.sentences(text):
        first = HEAD.match(text[s:e])
        s += first.end() if first and first["colon"] else 0       # "Right eye: IOP 14, cornea clear": the eye holds for the cornea
        if not STRUCTURE.search(text[s:e]):                       # "Vision is down on the left, the center looks gray."
            continue
        by_eye = any(EYE_ONLY.match(x) and len(sr.sides(x)) == 1 for x in re.split("[,;]", text[s:e]))
        runs, measured, last = [], False, False                   # neighbours: "pressure 14 right, 16 left" names both eyes
        for m in re.finditer(r"[^,;]+", text[s:e]):
            words = set(re.findall(r"[a-z]+", re.sub(r"\ba ?1 ?c(?![a-z])", " hba ", m[0].lower()).replace("'", " ")))
            of = next((n for n, (names, rest) in enumerate(NO_EXAM) if words & names and words <= names | rest), None)
            if gone := of is not None or measured and bool(MORE_NUMBERS.fullmatch(m[0])) or by_eye and bool(A_RESULT.fullmatch(m[0])):
                runs[-1:] = [*runs[-1:], [m.span()]] if not last else [runs[-1] + [m.span()]]
            measured, last = gone and of in (2, None), gone
        leans = any(STRUCTURE.search(x) and not sr.sides(x) for x in re.split("[,;]", text[s:e]))
        for run in runs:
            if not (leans and len({side for a, b in run for side in sr.sides(text[s + a:s + b])}) == 1):
                for a, b in run:
                    text = text[:s + a] + " " * (b - a) + text[s + b:]
    return text


# What other tests can say something about. Photos and reports: anything
FRONT_TESTS = ((re.compile(r"\b(?:ultrasound|photos?|images|report)\b", I), {*ne.WHOLE, *MEASURED}), (re.compile(r"\b(?:ubm|anterior segment)\b", I), {"cornea", "anterior_chamber", "iris", "lens"}),
               (re.compile(r"\b(?:pentacam|topograph\w*|pachymetry|cell count)\b", I), {"cornea"}))


def _results(words: str) -> set:
    """What the test named here can say something about: a structure outside of that is the exam's again."""
    if of := next((of for rx, of in FRONT_TESTS if rx.search(words)), None):
        return of
    if TEST.search(others := A_FIELD.sub(" ", words)):
        return SCANNED
    return {"visual_fields"} if A_FIELD.search(words) else {"anterior_chamber"} if ne._a_test(others) else set()      # gonioscopy: the angle


def _after_test(text: str, s: int, e: int) -> int:
    """Where the exam goes on behind a test in the same breath, or e: "gonioscopy open both eyes, cornea clear, ...", "OCT macula dry, lens clear, ...".
    At the first part that begins with a structure this test says nothing about, as if there were a full stop before it."""
    results, eye = None, None
    for m in re.finditer(r"[^,;]+", text[s:e]):
        part = FULL_FIELDS.sub(" ", m[0])
        if EYE_ONLY.match(part) and len(sr.sides(part)) == 1:
            if results is None:                                   # "right eye, OCT edema, cornea clear, left eye, ...": the eye would be cut off
                return e
            eye = eye or m.start()                                # "OCT done, right eye, cornea clear, ..., left eye, ..."
            continue
        if TEST.search(part) or ne._a_test(part):
            results = _results(part)
        elif results and (fams := set(_names(part))) and not fams & (results | {"visual_fields"}) and STRUCTURE.match(re.sub(rf"^\W*(?:(?:the|his|her|there (?:is|are)|both|{EYE_WORD}|eyes?)\W+)*", "", part, flags=I)):
            return s + (eye or m.start())
        elif eye:                                                 # "OCT macula, right eye, drusen, left eye, normal"
            return e
    return e


def _elsewhere(words: str) -> bool:
    """Is what a sentence begins with told of another day, place or person? "Last visit gonioscopy was closed, ...", "Her brother's OCT ..." """
    words = re.sub(rf"(?:^|(?<=[,;]))\W*(?:(?:his|her|their|the) )?{KIN.pattern} (?:has|had|with) \w+(?: \w+)?(?=[,;])|\bglaucoma suspect\b", " ", words, flags=I)      # "mother has glaucoma, gonioscopy open"
    return bool(NOT_TODAY.search(words) or NOT_THIS_DAY.search(words) or OUTSIDE.search(words) or KIN.search(words) or LONG_AGO.search(words) or ANOTHER_TIME.search(words))


PLACES = set("superior inferior posterior interior exterior ulterior myopic atrophic ectopic toxic cystic aphakic topic".split())      # real words that sound like "anterior" or "optic"


def _heard(words: str) -> str:
    """The form speech gives to plain words: "left-eye-conjunctiva is white", "anterior chamber's quiet", "Antireure chamber deep and quiet"."""
    w = re.sub(r"-(?=(?:right|left|both|eyes?)\b)|(?<=\beye)-|(?<=\beyes)-", " ", words, flags=I)
    w = re.sub(rf"\b({PART})'s\b", r"\1", re.sub(rf"\bmacular (?={EYE_WORD}\b)", "macula ", w, flags=I), flags=I)
    w = re.sub(rf"^\W*\w+: *(?={PART})", "", SO_THEN.sub("", w), flags=I)      # "SLE: cornea clear"
    m = re.match(r"\W*(\w+) (?=chambers?\b|nerves?\b|dis[ck]s?\b)", w, I)      # only what sounds like the name's own first word: a "cloudy" cornea is no slip
    return w[m.end():] if m and m[1].lower() not in PLACES and get_close_matches(m[1].lower(), ("anterior", "optic"), 1, 0.55) else w


ORDERING = re.compile(r"^\W*(?:(?:and|then|will|we|we'll|i|i'll|please) )*(?:start|begin|shield|patch|continue|stop|return|rtc|see|recheck|follow|back|come|refer|(?:corneal )?(?:cultures?|scrapings?|smears?|gram))\b", I)
# every other word of an order said at the end of an exam; no month, place, result or "add ...": those tell of an earlier visit or go on with the exam
ORDERS = set("""start begin continue stop return rtc see recheck follow up back come refer and then will we we'll i i'll please to the a an her him them patient of on for in at with again same
    culture cultures scraping scrapings smear smears gram stain corneal was were taken sent done obtained lab today
    hourly every each hour hours once twice one two three four five six seven eight nine ten twelve times time daily day days night nightly bedtime qid bid tid qhs drop drops ointment gel fortified antibiotic antibiotics steroid steroids preservative free artificial tears lubricant lubricants warm compresses
    tomorrow next week weeks month months year or sooner if worse needed as left right both eye eyes shield patch acetate phosphate sodium laser observation specialist retina uveitis service clinic me""".split())


def _treatment(text: str, s: int, e: int) -> int:
    """Where the treatment begins that ends an exam without a full stop, or e. "..., chamber OD trace cell, culture sent, moxifloxacin hourly":
    everything from there on has to be plain orders for the time after this visit, and nothing but orders or the next heading may follow."""
    def order(x: str) -> bool:
        rest = re.sub(ne.ANY_MED.pattern, " ", x, flags=I)
        words = re.findall(r"[a-z']+|\d+", rest.lower())
        return bool(words) and (ORDERING.match(x) or rest != x and len(words) > 0) and all(w in ORDERS or w.isdecimal() and len(w) < 3 for w in words) and not re.search(r"\bback (?:in )?(?!(?:in )?(?:\d|a\b|one|two|three|four|six|tomorrow))", x, I)

    at = e
    for m in reversed(list(re.finditer(r"[^,;]+(?:[,;]|$)", text[s:e]))):
        if not order(text[s + m.start():s + m.end()]):
            break
        at = s + m.start()
    if at == e or at == s or not STRUCTURE.search(text[s:at]):
        return e
    after = next((x for x in re.split(r"[.!?\n]+(?:\s|$)", text[e:e + 400].lstrip(" .!?\n")) if x.strip() and not all(order(y) for y in re.split(r"[,;]", x) if y.strip())), "")
    return at if not after or ne.SECTION.match(after) or SPOKEN_HEAD.search(after) or re.match(r"\W*(?:assessment|impression|plan|diagnosis)\b", after, I) else e


def _line(value: str, words: str, lead_in: str, fams: tuple, rows: tuple, eyes: frozenset, eye_sure: bool) -> str:
    """May these words be offered as one line of the exam ("sure"), only with the question which eye ("ask"), or not at all ("")? lead_in: what
    was said just before them in the sentence. "Want dry macula right eye": a strange word before the structure is no plain finding."""
    seats: dict[str, set] = {}                                    # where each abnormality may sit
    for *_, n, _, fs in _hits(words):
        seats.setdefault(n, set()).update(fs, ne._RET if set(fs) & set(ne._RET) else ())
    first, _, near = lead_in.rstrip(" ,;:").rpartition(",")      # "In January, macula flat"
    lived = set(re.findall(r"[a-z']+", (since := COMPARED.sub(" ", near)).lower()))
    if lived <= TOLD | LIVING and (COMPLAINS.search(near) or lived & LIVING) and not ANY_DAY.search(since):
        near = ""                                                 # "she feels her vision is stable, cornea clear"
    odd = lambda w: ne._unknown(agreement.ABSENT.sub(" ", w)) - KNOWN - agreement.NORMAL      # noqa: E731
    if (not fams or not value or len(value) > 200 or re.fullmatch(PART, value, I) or ne.DANGLING.search(value) or GRADE_LAST.search(value) or _joined(words, fams[0]) or any(not set(fams) & at for n, at in seats.items() if n not in ne.LOOSE | {"fluid", "cystic change"})
            or NOT_TODAY.search(near + " " + COMPARED.sub(" ", words)) or MAYBE.search(near) or MAYBE.search(COMPARED.sub(" ", words)) or AGAIN.search(words) or len(CUP.findall(value)) > 1):
        return ""
    if re.search(r", (?:and |\w+ )?(?!360)\d{2,3}(?:/\d+)?\b(?! ?(?:percent|%|degrees?|microns?|mm|millimet))", value):      # "disc .4, 25 left": a pressure
        return ""
    field = fams == ("visual_fields",)
    if field and re.match(r"\W*\d", value):                       # "disc 0.8 with superior arcuate, left eye 0.4 with full field"
        return ""
    if not field and not STRUCTURE.search(words) and not re.search(r"\b(?:macular|corneal|(?:sub)?conjunctival|peripheral)\b", words, I) and seats and (set(seats) <= ne.LOOSE | {"fluid", "defect"} or odd(words)):      # "a lesion", "sutural opacities": of what?
        return ""
    if NO_VALUE.search(value) or rows and not _one_eye(words) and len({frozenset(sr.sides(m[0])) for m in sr.SIDE.finditer(words)}) > 1:      # "edema two plus right eye one plus left eye"
        return ""
    says = rows or all(agreement.is_normal(value, f) for f in fams) or fams == ("optic_nerve",) and CUP.search(value) or SIGN & set(ne._plain(value).split()) or re.match(r"(?:no|without) ", value, I) or not odd(value) and FINE.search(value) and not NOT.search(value) or field and SMALLER.search(value) and not NOT.search(value)
    if not says or len(fams) > 1 and rows:
        return ""
    heard, named = THERE_IS.sub("", _heard(words)), {frozenset(sr.sides(m[0])) for m in sr.SIDE.finditer(words)}
    strange = not (field and (rows or A_FIELD.match(heard.strip()))) and odd(heard[:m.start()] if (m := STRUCTURE.search(heard)) else heard)
    opener = not first and named != {frozenset(("OD", "OS"))} and odd(near) - SMALL_TALK and len(_heard(f"{near.strip()} {words.strip()}")) > len(words.strip())      # "Antirior, chamber quiet": the name's own first word
    clear = eyes and eye_sure and (_one_eye(words) and len(ne.EYE_PHRASE.findall(words)) < 2 or len(named) == 1 and not odd(value)) and not sr.sides(value) and not strange and not opener
    return "sure" if clear else "ask"


@lru_cache(64)
def read(text: str, loose: bool = False) -> tuple[Finding, ...]:
    """The findings of today's exam. text: the physician's words. loose: for what is only asked about or offered. It also reads sentences
    that speech ran together; fill() never does."""
    raw = text                                                    # what is quoted; `told_as` and `text` have the same length
    if loose and "," in text:                                     # "meibomian, gland dysfunction": speech put a comma into the name
        at = [i for i, c in enumerate(text) if c != ","]
        for a, b, *_ in _hits("".join(text[i] for i in at)):
            a, b = at[a], at[b - 1] + 1
            if "," in text[a:b]:
                text = text[:a] + text[a:b].replace(",", "").ljust(b - a) + text[b:]
    text = _no_exam(text) if loose and "," in text else text
    told_as = text
    text = NO_SIDE.sub(lambda m: m[0][:-4] + "    " if m["rest"] else " " * len(m[0]), text)
    blank = lambda m: " " * len(m[0])      # noqa: E731
    known_as = NO_NEW_VESSELS.sub("no neovascular", text) if loose else text      # of the same length, and no word of the retinal vessels
    clean = ne._blank_relatives(SINCE_SURGERY.sub(blank, ne.SOUNDS_LIKE.sub(blank, known_as)))
    (spans, off), told_of = _headings(text, sr.sentences(text)) if loose else (sr.sentences(text), ()), set()
    if loose:
        ends = {s: _treatment(text, s, e) if s not in off else e for s, e in spans}
        spans = [(s, ends[s]) for s, e in spans]      # orders hold no finding
        begins = {s: _history(text, s, e) for s, e in spans if s not in off}
        spans = [x for s, e in spans for x in ([(s, begins[s]), (begins[s], e)] if begins.get(s, s) > s else [(s, e)])]
        cuts = {s: sorted({s, e, *(k for m in REMOVED_NOW.finditer(text, s, e) if TAKEN_OUT.search(text, s, m.end()) for k in m.span())}) for s, e in spans if s not in off}
        spans = [x for s, e in spans for x in (zip(cuts[s], cuts[s][1:]) if s in cuts else [(s, e)])]
        ends = {s: _after_test(text, s, e) if s not in off else e for s, e in spans}
        told_of = {ends[s] for s, e in spans if ends[s] < e and _elsewhere(text[max(0, s - 5):ends[s]])}      # what follows a test of another day may be that day's too: only quoted
        spans = [x for s, e in spans for x in ([(s, ends[s]), (ends[s], e)] if ends[s] < e else [(s, e)])]
    swept = [st.sentence for st in ne.read(text)]
    heads = {k for s, e in spans if (m := INTRO.match(text[s:e]) or HEAD.match(text[s:e])) and (m.re is INTRO or m["colon"]) for k in ("r", "l") if m[k]}
    out: list[Finding] = []
    judged, before, head, testing, fronted, elsewhere, latest, concluding, results = False, None, frozenset(), False, False, False, 0, False, SCANNED
    if MIXED_UP.search(text):
        out.append(Finding((), frozenset(), "", aside="all"))
    wrong = [s for s, e in spans if REVERSED.search(text[s:e]) or SAID_WRONG.search(text[s:e]) and WHICH.search(text[s:e]) and not (VISION.search(text[s:e]) and not CUP.search(text[s:e]))]
    taken = max((m.start() for m in sr.TAKEN_BACK.finditer(text)), default=-1)      # the last "scratch that": looked for once, not behind every sentence
    for i, (s, e) in enumerate(spans):
        sent, after = text[s:e], text[slice(*spans[i + 1])] if i + 1 < len(spans) else ""
        flat = " ".join(raw[s:e].split())
        concluding = concluding and not _names(sent) and not _hits(sent)      # "Assessment, cataract. Right eye more than left. She wants surgery."
        if s in off:
            before, concluding = None, True
            continue
        judged = bool(ne.SECTION.match(sent) or judged and not re.match(r"\W*(?:(?:slit lamp|dilated|fundus|eye) )?exam(?:ination)?\b", sent, I))
        opening = HEAD.match(sent)
        eye = frozenset({"OD"} if opening["r"] else {"OS"}) if opening else frozenset()
        if opening and opening["colon"]:                          # "Right eye: ..." holds for what follows, where the other eye has its own
            head = eye if heads == {"r", "l"} else frozenset()
        looked = FULL_FIELDS.sub(blank, sent) if loose else sent
        test = (ne._a_test(looked) or bool(TEST.search(looked))) and "confrontation" not in looked.lower()
        carried = testing and not EXAM.search(sent) and (fronted or not set(_names(sent)) - results)
        testing, fronted = test or testing and not EXAM.search(sent) and (fronted or not set(_names(sent)) - results), bool(FRONT_TEST.match(sent)) or fronted and testing
        results = (_results(looked) if loose else SCANNED) if test else results      # "gonioscopy open, macula flat": the macula is the exam's
        any_eye = bool(sr.sides(sent))
        if intro := INTRO.match(sent):                            # "Now the right eye. The cornea is clear."
            head = frozenset({"OD"} if intro["r"] else {"OS"})
            before = None
            continue
        if any_eye and not (opening and opening["colon"]) and frozenset(sr.sides(sent)) != head:
            head = frozenset()                                    # "Back to the right." ends "Left eye:"
        elsewhere = bool(SOURCE.search(sent) or HEADING.search(sent) or elsewhere and not TODAY.search(sent))
        if not judged and UNSEEN.search(sent):
            out.append(Finding(() if NO_EYE.search(sent) else ne.BACK, frozenset() if re.search(r"\bonly\b", sent, I) else frozenset(sr.sides(sent)), "", aside="all"))
        if judged or cov.QUESTION.search(sent) or any(flat in q for q in swept):
            before = None
            continue
        again = bool(AGAIN.search(sent) and (any_eye or OTHER_EYE.search(sent) or head)) and not NOT_NOW.search(sent)
        heading = head and i + 2 < len(spans) and heads == {"r", "l"} and (h := HEAD.match(after)) and h["colon"]      # "Right eye. Macula hole. Left eye. Macula flat."
        an_eye = ne._only_an_eye(after) and not INTRO.match(after) and not AGAIN.search(after) and not heading      # "left eye. Oops, right eye."
        # Of the whole sentence, looked at once: a dictation without full stops is one sentence of thousands of pieces
        corrected, taken_back = bool(sr.CORRECTION.search(sent)), bool(cov.TAKEN_BACK.search(sent + " " + after)) and not sr.sides(after[:40])      # "Scratch that, right eye." only moves it
        spoken = bool(SPOKEN.search(sent)) and not (loose and any_eye and STRUCTURE.search(sent) and _hits(sent))      # "The right macula is flat, there is a tear in the periphery." is an exam
        theirs = hearsay(sent, text[max(0, s - 60):s], False)      # all of it, the second eye too: "Dr. Kim noted macula OD membrane, OS edema"
        doubtful = bool(hearsay(COMPARED.sub(" ", sent), text[max(0, s - 60):s]) or corrected or MAYBE.search(sent) or sr.CORRECTION.search(after[:40]) or ne.TAKEN_BACK.search(sent + " " + after) or e <= taken
                        or ne.THAT_WAS.match(after) or an_eye or ne.ELSEWHERE.search(sent) or cov.NOT_MINE.search(sent) or ne.NO_VIEW.search(sent) or bool(wrong) and s < wrong[-1])
        unsaid = bool(s in told_of or wrong and s < wrong[-1] or sr.CORRECTION.search(after[:40]) or ne.TAKEN_BACK.search(sent + " " + after) or e <= taken or ne.THAT_WAS.match(after) or ne.ELSEWHERE.search(COMPARED.sub(" ", sent)) or cov.NOT_MINE.search(sent)
                      or KIN.search(sent) or OVER.match(after) or SEEN_IN.search(after))
        if again:                                                 # "Lens 2+ NS OD. Same OS.", "Left eye: same." = everything of the right eye
            first = out if opening and opening["colon"] or head or re.search(r"\b(?:all|both|everything)\b", sent, I) else out[latest:]
            there = frozenset(sr.sides(sent)) or frozenset(head) or frozenset(("OD", "OS")) - (first[-1].eyes if first else set())
            out += [replace(x, eyes=there - x.eyes, sure=False, headed=False, line="", quote=f"{x.quote}. {flat.rstrip('.;')}") for x in first[-40:] if x.quote and there - x.eyes and not AGAIN.search(x.quote)]      # no copies of copies
            if not _names(sent) and not _hits(sent):
                continue
        parts, whole, spoiled = _grouped(text, clean, s, e, before, loose)
        tangled = _tangled((raw if re.match(r"\W*right,", raw[s:e], I) else clean)[s:e], [clean[p[0]:p[1]] for p in parts], [p[3] if p[2] else None for p in parts])
        doubtful = doubtful or unsaid or elsewhere or not whole or tangled
        front = PARTS.split(sent)[0]
        nameless = not any(p[2] for p in parts) and not _names(sent) and {h[2] for h in _hits(sent)} <= ne.DIAGNOSES and not (test and "positive" not in sent)
        talk = VISION.search(sent) or ELSE.search(sent) or test or not _content(sent) - SMALL_TALK or ne.ANY_MED.search(sent)
        if (nameless or any_eye and talk and not _names(front) and not STRUCTURE.search(front) and not TEST.search(front)) and not INTRO.match(sent):
            strange = len(sent) < 160 and not re.match(r"\W*(?:no|without)\b", sent, I) and ne._unknown(sent) - KNOWN - agreement.NORMAL - SMALL_TALK
            title = heads == {"r", "l"} and opening and opening["colon"] and not sent[opening.end():].strip(" .")      # "Right eye."
            # "Macula flat both eyes. Hmm, the right one is a little thick.", "Break at 10 o'clock.": of which structure? What was called normal is only asked about
            if any_eye and not title and (nameless and not talk or _remark(sent)) or not any_eye and not talk and (REMARK.match(sent) or strange):
                graded = any_eye and re.search(r"\d\+", sent)      # "The left is more like 3+."
                harmless = concluding or EYE_ONLY.match(sent) or HARMLESS.match(agreement.ABSENT.sub(" ", ne.EYE_PHRASE.sub(" ", sent))) or not any_eye and CARE.search(sent)
                out = [replace(x, sure=False, line=x.line if harmless else "") if not x.rows or graded or k >= latest else x for k, x in enumerate(out)]
                if any_eye and re.search(r"\blooks?\b", sent, I):     # said before the structure as well: "The left looks gray in the center. Macula flat both eyes."
                    out.append(Finding(tuple(ne.WHOLE), frozenset(sr.sides(sent)), "", "", aside="abnormal"))
        if not _names(sent) and not any_eye and GOING_ON.search(sent) and (_hits(sent) or ne._unknown(sent) - KNOWN - agreement.NORMAL - SMALL_TALK):
            out = [x if x.rows else replace(x, sure=False, line="") for x in out]
        latest, left, tested = len(out), loose and len(_names(sent)) == 1 and several(sent), bool(TEST_DONE.search(sent))
        named = [p for p in parts if p[2] and p[3]]
        led = any(not p[2] and EYE_ONLY.match(clean[p[0]:p[1]]) for p in parts)
        lead = eye if opening and not led and len(named) == 1 and len(named[0][3]) == 1 else frozenset()      # "Right eye: cornea clear, lens clear"
        # "Right eye cornea scar lens clear left eye cornea clear lens clear": each eye holds until the next one
        leading = bool(opening) and _style(clean[s:e]) == "before" and all(HEAD.match(clean[p[0]:p[1]]) for p in named)
        both = len(named) == 1 and named[0] is parts[-1] and len(named[0][3]) == 2
        at_test = (m := TEST.search(looked)) and s + max(sent.rfind(c, 0, m.start()) for c in ",;") if loose else None      # "macula OD edema, OCT macula today": the edema was seen before the test is named
        upto, otherwise, turned, none, listing, nay = s, False, False, False, s, None
        # "2+ NS, lens right eye, 1+ NS, lens left eye": the finding stands in front of its structure
        # or "OD: K clear, lens 2+ NS OS: K clear": where does the first eye end?
        ahead = loose and bool(HEAD.match(sent) and HEAD.match(sent)["colon"] and re.search(rf"\w\W+{EYE_WORD}(?: eye)?\s*:", sent[HEAD.match(sent).end():], I)) or loose and not STRUCTURE.search(clean[slice(*parts[0][:2])] if parts else "") and any(STRUCTURE.search(clean[a:b]) and sr.sides(clean[a:b]) and not _value(clean[a:b]) for a, b, _ in _pieces(text, clean, s, e)[1:])
        for a, b, fams, eyes, placed, home_sure, eye_sure in parts:
            said_to, upto = upto, b
            piece = clean[said_to:b]
            when = re.sub(r"\b(?:annual|yearly|last (?:\w+ ){1,5}?(?:was|were) [\w ]+ ago)\b", " ", COMPARED.sub(" ", piece), flags=I) if said_to == s else ""         # "Annual exam, lids normal", "Last Eylea was six weeks ago, macula dry"
            otherwise, turned = otherwise and not turned, False
            today = THIS_DAY.search(piece)
            if today and "," in clean[a:said_to + today.start()].lstrip(" ,"):      # "iris synechiae, today quiet": those synechiae were not today's, what comes next is
                today, turned = None, True
            otherwise = not today and (otherwise or bool(NOT_THIS_DAY.search(when) or NOT_TODAY.search(when) or sr.HIST.search(when)))
            fresh = [m for m in NONE_OF.finditer(piece)]
            no_at = said_to + fresh[-1].end() if fresh else a
            still_no = bool(fresh) and not STATED.search(clean[no_at:a]) and not ne.EYE_PHRASE.search(clean[no_at:a])
            # one of a list whose "no" was said before it; "macula left eye fluid" begins something new
            at_start = STRUCTURE.match(clean[a:b].lstrip(" ,;"))
            own = _starts_with_eye(clean[a:b]) or bool(at_start and ne.EYE_PHRASE.match(clean[a:b].lstrip(" ,;")[at_start.end():].lstrip()))
            listed = (none and not fresh or still_no and said_to + fresh[-1].start() < a) and not NONE_OF.search(clean[a:b]) and not STATED.search(clean[a:b]) and not own and bool(_hits(clean[a:b]))
            listing = said_to + fresh[-1].start() if fresh else listing
            none = (still_no and not STATED.search(clean[max(a, no_at):b]) or listed) and not ne.EYE_PHRASE.search(clean[max(a, no_at):b])
            if parts[0][0] == a and eyes and NONE_OF.match(clean[a:b].lstrip(" ,;")) and _hits(clean[a:b]):
                nay = (fams, eyes)                                # "No corneal edema right eye, macular edema right eye": does the "no" go on? Not in "no macular edema right eye, macular edema left eye"
            elif nay and (NONE_OF.search(clean[a:b]) or STATED.search(clean[a:b])):
                nay = None
            goes_on = bool(nay) and parts[0][0] != a and not (fams == nay[0] and eyes and not eyes & nay[1])
            if fams == ("vitreous",) and ANGLE.search(clean[a:b]):
                fams = ("anterior_chamber",)                      # "angle open, four plus pigment"
            before_it = bool(at_test) and at_test >= s and b <= at_test and not carried
            own_words, words = told_as[a:b], clean[a:b]
            if not fams and EYE_ONLY.match(words):
                lead = eyes
                continue
            if leading and eyes and fams:
                lead = eyes
            quote = flat.rstrip(".;") if corrected else " ".join(raw[a:max(b, spoiled.get(a, b))].split()).lstrip(" ,;").rstrip(" ,;.")          # a correction is shown whole
            quote = " ".join(raw[listing:b].split()).rstrip(" ,;.") if listed and not corrected else quote
            quote = " ".join(raw[s:b].split()).rstrip(" ,;.") if loose and otherwise and said_to == s and a - s < 40 and not corrected else quote      # "In the past, corneal ulcer left eye"
            quote = quote.replace('"', "'")                       # the question quotes it and is read back by its quotes
            quote = quote[:LONG] + " ..." if len(quote) > LONG else quote
            hits = [h for h in _hits(words) if not TREATS.search(words[:h[0]])]
            rows, kinds = _rows(hits, words), {h[2] for h in hits}
            fam = fams[0] if len(fams) == 1 else ""
            value = _value(" ".join((_heard(own_words) if loose else own_words).replace('"', " ").split()))
            measured, structure, cup = bool(fams) and set(fams) <= set(MEASURED), bool(STRUCTURE.search(words)), len(words) < LONG and fam == "optic_nerve" and bool(CUP.search(words))
            normal = bool(value) and all(agreement.is_normal(value, f) for f in fams) or measured and not rows and _known(words, fam)
            at, headed = eyes, False
            if not eyes and (lead or head):
                at, headed = lead or head, not lead and not (opening and opening["colon"])
            elif not eyes and both and normal:                    # "Cornea clear, chamber deep and quiet, lens clear both eyes"
                at = named[0][3]
            elif not eyes and not any_eye and (PLURAL.search(words) and (normal or rows) or normal and measured and not re.search(r"\b(?:pupil|field)\b(?!'s)", words, I)) or loose and not eyes and FULL_FIELDS.fullmatch(words) and not re.search(r"\bfield\b(?!'s)", words, I):      # "Visual field normal.": of which eye?
                at = frozenset(("OD", "OS"))
            if tangled and not (eyes and _starts_with_eye(words) and _starts_with_eye(OPENING.sub("", clean[s:e]))):
                at = frozenset()
            # "chamber cell, right eye, all quiet": the cell is not the right eye's
            handed = loose and eyes and (m := NEXT_EYE.search(words)) and _hits(words[:m.start()]) and (_hits(words[m.end():]) or agreement.is_normal(words[m.end():], fam) or OTHER_IS.match(words[m.end():]))
            at = frozenset() if handed else at
            before = (fams, at) if fams else None

            # Not a finding of today's exam. fill() still must not write "flat" where one of these was said
            bare = ne.EYE_PHRASE.sub(" ", words)
            seen_first = rows and eyes and tested and not TEST.search(sent[:b - s]) and TEST_DONE.search(sent[b - s:])      # "CME OS, OCT done"
            scan = testing and not before_it and not seen_first and (not rows or any(n not in NOT_ON_SCANS and (n in ("defect", "leak") or set(fs) & SCANNED) for *_, n, _, fs in hits))
            told = bool(ELSE.search(CONJ_INJECTED.sub(r"\1", NOW.sub(" ", COMPARED.sub(" ", words)))))
            past = bool(NOT_NOW.search(sr.NOW.sub(" ", COMPARED.sub(" ", words))))
            labelled = rows and not kinds <= {"injection", "injected eye"} and (LABEL.match(bare) or re.search(r"\d\+|\btrace\b", words))
            talk = not at and (spoken and not labelled or IN_GENERAL.match(words) or kinds == {"misalignment"})
            by_the_way = rows and eyes and not kinds <= ne.COMPLAINT | ne.DIAGNOSES | {"cataract"} and not ELSE.search(BESIDE.sub(" ", NOW.sub(" ", COMPARED.sub(" ", words))))
            disease = (rows or DISEASE.search(words)) and kinds <= ne.DIAGNOSES
            needle = rows and not structure and not placed and ("injection" in kinds and "injected eye" not in kinds or ne.ANY_MED.search(words))      # "Eylea injection OS"
            of_fields = loose and fams == ("visual_fields",) and (rows or normal or SMALLER.search(words)) and not ed.EARLIER.search(COMPARED.sub(" ", words)) and not (TEST.search(others := A_FIELD.sub(" ", words)) or ne._a_test(others))      # "visual field today superior arcuate defect OD, full OS"
            scan = scan and not of_fields
            if of_fields and (shown := FIELD_SHOWS.sub("", value).strip()) and (normal or not rows or len(shown.split()) > 1):      # not "loss" for "field loss"
                value = shown
            value = re.sub(r"(?<=\w) (?:with )?(?:an? )?(?:pressures?|iop)(?: of| is)? \d{1,2}\W*$", "", value, flags=I) if loose else value      # "disc 0.7 pressure 24"
            value = re.sub(r",\s*(?:two|three|four|five|six)$", "", value) if loose and rows else value      # "cataract left eye, three, dry eye": the number of the next item
            # The keyword parser leaves this sentence to fill() (several()), so what nobody understands in it is at least quoted: "Lens NS2 C1 P0 OD, NS3 C1 P1 OS."
            strange = loose and value and eyes and fams and (not normal or measured and re.search(r"\d", value)) and left and not (told or NOT_NOW.search(re.sub(r"\bafter\b", " ", COMPARED.sub(" ", words))) or unsaid or elsewhere or otherwise and not re.search(r"\bafter\b", words, I))
            if test and not before_it and not seen_first and not of_fields or taken_back or talk or past or needle or scan and not structure or told and not by_the_way or disease and not LABEL.match(bare):      # "glaucoma check": a disease, not what was seen
                places = {f for *_, n, _, fs in hits if n not in ne.DIAGNOSES | {"injection"} for f in (structure and set(fs) & set(fams) or ((*fs, *ne._RET) if set(fs) & set(ne._RET) else fs))}
                places = places or eyes and disease and any(set(y.families) & set(fams) for y in out) and fams      # "Macula flat both eyes. The left one has wet macular degeneration."
                if structure and (not test or before_it) and not normal:         # "The posterior capsule is hazy.": the lens, wherever else haze may be
                    places = {*(places or ()), *fams}
                if strange and past and not (test or taken_back or talk or needle or scan or disease):      # "macula OD after adenyl membrane": misheard, not past
                    out.append(Finding(fams, at, quote, value))
                elif places:
                    out.append(Finding(tuple(places), at, "", aside="abnormal"))
                continue
            named_first = len(words) < LONG and fams and value and (eyes or sr.sides(words) or LABEL.match(OPENING.sub("", bare)) or len(words.split()) < 4)
            if not (rows or normal or cup or named_first and len(ne._unknown(words) - KNOWN - agreement.NORMAL) < 3):
                if strange:
                    out.append(Finding(fams, at, quote, value))
                elif any(set(y.families) & set(fams) for y in out):  # "Macula flat both eyes. Crystals around the fovea."
                    out.append(Finding(fams, at, "", aside="abnormal"))
                continue
            denied = bool(rows) and _taken_back(rows, at, REMOVED_NOW.sub(" ", after) if loose and TAKEN_OUT.search(words) else after)
            sure = bool(at and fams and placed and not denied and not scan and not doubtful and not told and words == own_words and (fam != "eom" or len(at) == 2) and _one_eye(own_words)
                        and len(ne.EYE_PHRASE.findall(own_words)) < 2 and _clear_words(value, words, fams, rows))
            sure = sure and not otherwise and not listed and not (fams == ("visual_fields",) and re.match(r"\W*\d", value))
            # "Macula flat, no edema. Both eyes.": the pause is only the speaker's
            late = loose and an_eye and not any_eye and not at and b == parts[-1][1] and re.fullmatch(r"\W*(?:(?:in|on|of) )?both eyes\W*", after, I)
            at = frozenset(("OD", "OS")) if late else at
            value = SO_THEN.sub("", value) if loose else value
            edge = fams == ("periphery",) and rows and EDGE.search(words) and not RETINAL.search(words) and re.search(rf"{CORNEA}(?:(?!{PART}).)*$", clean[max(0, a - 200):a], I | re.S)      # "Cornea clear centrally, infiltrate in the periphery.": the cornea's
            line = _line(value, words, clean[said_to:a], fams, rows, at, eye_sure) if loose and not edge and not handed and not denied and home_sure and not ahead and not otherwise and not listed and not goes_on and words == (NO_NEW_VESSELS.sub("no neovascular", own_words) if loose else own_words) and not (scan or told or corrected or elsewhere or theirs or an_eye and not late or unsaid) else ""
            if not line and not rows and not sure and (normal or not value) and (measured or not all(_known(words, f) for f in fams)):
                out.append(Finding(fams, at, quote, value) if strange else Finding(fams, at, "", aside="abnormal"))
                continue                                          # nothing abnormal, and not understood: not worth a question
            if corrected or sr.CORRECTION.search(after[:40]) or an_eye:          # "left eye. Oops, right eye.": the eye named last
                moved = CORRECTED_TO.search(own_words + text[b:e] + " " + after)
                if not corrected:
                    quote += ". " + " ".join(after.split()).rstrip(".;")
                at = frozenset(sr.sides(moved[2])) if moved and not _names(moved[0]) and not _hits(moved[0]) else frozenset() if corrected else at
            out.append(Finding(fams, at, quote, value, sure, rows, headed, line))
            home = set(fams if structure or placed else ())
            home |= set(ne._RET) if home & set(ne._RET) else set()
            known_here = {n for *_, n, _, fs in hits if set(fs) & home}
            if beyond := {f for *_, n, _, fs in hits if n not in ne.LOOSE | known_here for f in ((*fs, *ne._RET) if set(fs) & set(ne._RET) else fs)} - set(fams):
                out.append(Finding(tuple(beyond), at, "", aside="abnormal"))      # "rubeosis at the pupil margin": nothing normal is filed for the iris
        if loose and any_eye and not (elsewhere or s in told_of) and (several(sent) or test and "," in sent.strip(" ,")) and not only_a_scan(sent, after):      # what the keyword parser left to fill() and nobody took up here
            out += _not_heard(raw[s:e], [x.quote for x in out[latest:]])
    # "Right eye: 20/20. Left eye: 20/40. Cornea clear.": the cornea is the left eye's only where the right eye has one of its own
    if loose:                                                     # "Lens PCIOL ... Lens PCIOL": the same said twice without an eye is said of two eyes
        twice = {x for x in out if x.quote and not x.eyes and out.count(x) > 1} if len(out) < 200 else ()
        out = [replace(x, eyes=frozenset(("OD", "OS"))) if x in twice else x for x in out]
    out = list(dict.fromkeys(out))
    return tuple(replace(x, sure=False, line=x.line and "ask") if x.headed and not any(y.quote and y.eyes and y.eyes.isdisjoint(x.eyes) and set(x.families) <= set(y.families) for y in out) else x for x in out)


def _says(ways: tuple, v: str) -> bool:
    return any(ed._said(rx, v, False) or n in HELD and ed._said(HELD[n], v, False) for n, rx in ways)


def _gone(x: Finding, note: dict, found: tuple) -> bool:
    """Does the exam (not the assessment) lack this finding for an eye it names? A word that belongs to another finding is not this one's: the
    "hemorrhage" of the vitreous does not stand for the one in the macula."""
    if x.aside:
        return False
    if x.unheard:                                                 # nobody understood it, so any entry of that structure and eye will do, only not "normal" for something abnormal
        there = [v for f in x.families for e in x.eyes if (v := note.get("eom" if f == "eom" else f"{f}_{e.lower()}")) and not (_hits(x.quote) and agreement.is_normal(str(v), f))]
        return not there
    others = {(y.families, y.quote) for y in found if y.rows and y.families and not set(y.families) & set(x.families) and (not y.eyes or not x.eyes or y.eyes & x.eyes)} if x.rows else ()
    taken = {f for families, quote in others if any(_says(ways, quote) for _, ways in x.rows) for f in families}
    near = next((half for half in (ne.FRONT, ne.BACK) if x.families and set(x.families) <= set(half)), None)      # "scar" of the periphery is not the cornea's
    named = {f for y in found for f in y.families} if not x.families and not x.rows else ()
    cups = {float(c) for c in CUP.findall(x.quote)} if x.families == ("optic_nerve",) and not x.rows else ()

    def held(eye: str) -> bool:
        there = {re.sub("_o[ds]$", "", k): ed._plain(str(v)) for k, v in note.items() if sr.eye_of(k) in (eye, None)}
        if x.rows:
            free = [v for k, v in there.items() if k not in taken and (not near or k in near or k in x.families)]
            return all(any(_says(ways, v) for v in free) for _, ways in x.rows)
        if not x.families:                                       # a structure nobody understood: held by a field nothing understood was said of, or word for word
            return any(k not in named or set(ne._plain(x.value).split()) <= set(v.split()) for k, v in there.items())
        own = [there.get(f) for f in x.families]
        if cups and own[0]:
            return bool({float(c) for c in CUP.findall(own[0])} & cups)
        if set(x.families) <= set(MEASURED) or all(agreement.is_normal(x.value, f) for f in x.families) or FINE.search(x.value):
            return all(own) and not (NOT.search(x.quote) and all(agreement.is_normal(v, f) for v, f in zip(own, x.families)))
        others = [ed._plain(y.value) for y in found if y.value and y is not x and y.value != x.value]      # what was said of something else does not hold it
        return any(v and not agreement.is_normal(v, f) and not all(p.strip() in others for p in v.split(";")) for v, f in zip(own, x.families))      # "cornea cloudy" is not held by "clear"

    return not (all(held(e) for e in x.eyes) if x.eyes else held("OD") or held("OS"))


def fill(result, transcript: str, evidence) -> None:
    """Puts the plainly dictated findings the provider left out into their empty fields. evidence: the class of its evidence items."""
    from . import test_results      # it imports this module
    found, f = read(test_results.without(cov.physician_words(transcript))), result.findings
    note = {k: v for k, v in f.model_dump().items() if v and k not in ("assessment_text", "plan_text")}
    by: dict[str, list[Finding]] = {}
    for x in found:
        for fam in x.families or (*ne.WHOLE, *MEASURED):
            for e in x.eyes or ("OD", "OS"):
                by.setdefault("eom" if fam == "eom" else f"{fam}_{e.lower()}", []).append(x)
    for x in found:
        if not x.sure:
            continue
        for k in dict.fromkeys("eom" if fam == "eom" else f"{fam}_{e.lower()}" for fam in x.families for e in sorted(x.eyes)):
            if not note.get(k) and all(y.value == x.value and y.sure or y.aside == "abnormal" and x.rows for y in by[k]) and _gone(replace(x, eyes=x.eyes if k == "eom" else frozenset({k[-2:].upper()})), note, found):
                setattr(f, k, x.value)
                result.evidence.append(evidence(field=k, quote=x.quote))


def lost(text: str, findings) -> list[str]:
    """The words of every finding of today's exam that the note does not hold (the result of a test is not one: test_results.py)."""
    from . import test_results      # it imports this module
    note, found = {k: v for k, v in findings.model_dump().items() if v and k not in ("assessment_text", "plan_text", "test_results")}, read(test_results.without(text), True)
    return [q for q in dict.fromkeys(x.quote for x in found if _gone(x, note, found)) if not test_results.covers(text, findings, q)]


def _fine(x: Finding) -> bool:
    """Is it a normal finding?"""
    return bool(x.value) and not x.rows and (all(agreement.is_normal(x.value, f) for f in x.families) or bool(FINE.search(x.value)) and not NOT.search(x.value))


def lines(text: str, findings, words: list[str]) -> tuple[list[dict], list[str]]:
    """What one press may file of the findings a question quotes (words), each into its own EMPTY field, exactly as shown:
    {structure, eye: "OD" | "OS" | "OU", words}; eye None = the physician picks one of `eyes`. And the quotes no line stands for."""
    from . import test_results      # it imports this module
    note, found = {k: v for k, v in findings.model_dump().items() if v and k not in ("assessment_text", "plan_text", "test_results")}, read(test_results.without(text), True)
    cells: dict[tuple, list] = {}      # (structure, eye) -> the findings said of it
    asks, rest, mixed = [], [], MIXED_UP.search(text)

    def against(x: Finding) -> str:
        """What else was said that speaks against a "normal" of x: "all" (the exam is in doubt), "here" (something abnormal, or not understood, that may sit there)."""
        for y in found:
            if y is x or y.eyes and x.eyes and not y.eyes & x.eyes or y.aside == "abnormal" and x.rows:
                continue
            places = {*y.families, *(f for *_, fs in _hits(y.quote) for f in ((*fs, *ne._RET) if set(fs) & set(ne._RET) else fs) if not (y.families and STRUCTURE.search(y.quote)))}
            if y.aside == "all" and (not places or places & set(x.families)):
                return "all"
            if _fine(x) and not _fine(y) and (y.aside != "all") and (places & set(x.families) or not places and not y.aside):
                return "here"
        return ""

    for x in found:
        if x.quote not in words or not _gone(x, note, found):
            continue
        other = against(x)
        if x.rows and x.line and any(_fine(y) and THIS_DAY.search(y.quote) and set(x.families) & set(y.families) and (not y.eyes or not x.eyes or y.eyes & x.eyes) for y in found[found.index(x) + 1:]):
            other = "here"                                        # "Corneal ulcer left eye. Today the left cornea is clear."
        sure = x.line == "sure" and other != "all"
        put = [(f, e) for f in x.families for e in (sorted(x.eyes) if sure else ("OD", "OS"))]
        free = [c for c in put if not note.get("eom" if c[0] == "eom" else f"{c[0]}_{c[1].lower()}")]
        if not x.line or mixed or other == "here" or not free or "eom" in x.families and not (sure and len(x.eyes) == 2):
            rest.append(x.quote)
        elif sure:
            for c in free:
                cells.setdefault(c, []).append(x)
            if len(free) < len(put) and any(_gone(replace(x, eyes=frozenset({e})), note, found) for f, e in put if (f, e) not in free):
                rest.append(x.quote)
        else:
            asks.append((x, free))
    out: list[dict] = []
    for (fam, eye), xs in cells.items():
        said = "; ".join(v for v in dict.fromkeys(x.value for x in xs) if not any(v != x.value and v in x.value for x in xs))
        if twin := next((o for o in out if (o["structure"], o["words"]) == (fam, said)), None):
            twin["eye"] = "OU"
        else:
            out.append({"structure": fam, "eye": eye, "words": said})
    for x, free in asks:
        for fam in x.families:
            eyes = [e for f, e in free if f == fam and (f, e) not in cells]
            if len(eyes) == 2 or eyes and len(x.eyes) == 2:       # with one eye taken the other would be the only one offered, and it is rarely the one that was meant
                out.append({"structure": fam, "eye": None, "eyes": eyes, "words": x.value, **({"said": x.quote} if sr.sides(x.quote) else {})})
            else:
                rest.append(x.quote)
    return out, list(dict.fromkeys(rest))


LOOSE = ((re.compile(r"\bretina\b", I), ne._RET), (re.compile(r"\bfovea\b", I), ("macula",)), (re.compile(r"\bK(?:'s)?\b(?! ?(?:readings?|values?|\d\d))", I), ("cornea",)), (re.compile(r"\bgonio\w*\b|\bangles?\b", I), ("anterior_chamber",)),
         (re.compile(r"^0?\.\d"), ("optic_nerve",)))      # other names of a structure, for _not_heard() alone


_DONE = re.compile(r"\b(?:fields?(?: test(?:ing)?)?|hvf|vf|exam|testing|24-2|30-2|10-2) (?:was |were )?done\b", I)      # "visual field done today right eye superior arcuate"


A_SCAN = re.compile(r"^\W*(?:(?:on|the|today'?s?|her|his|repeat|macular?|mac|nerve) )*oct\b(?:(?: of)?(?: the)? (?:macula|mac|(?:optic )?nerves?|rnfl)\b(?: and (?:macula|(?:optic )?nerves?|rnfl)\b)?)?", I)


# what an OCT can show, with the small words around it. "Lattice", "pale", "cell" or a cup of 0.8 is seen at the eye itself: never add such a word here
SCAN_WORDS = frozenset(f"""{EYE_WORD[3:-1].replace("|", " ")} eye eyes the a an of in on at to is are was and with or but both also shows show showing there has it today now still remains looks appears
    no not without any trace small tiny large mild moderate severe minimal slight slightly few some more less much very only mostly new residual persistent central centrally foveal subfoveal parafoveal superior
    inferior nasal temporal superiorly inferiorly nasally temporally superotemporal inferotemporal shallow borderline normal unremarkable wnl abnormal stable unchanged same change better worse worsened improved
    improving increased decreased reduced resolved progressed progression dry wet flat full intact fluid subretinal intraretinal srf irf edema cystoid cyst cysts drusen epiretinal membrane erm traction
    vitreomacular vmt vma adhesion ped geographic atrophy thick thicker thickened thickening thin thinner thinned thinning thickness contour signal loss microns cst ellipsoid zone layer
    layers nerve fiber rnfl gcc since from than as compared last previous prior visit time month months week weeks year ago injection mac macular lamellar recurrent early none either negative for evidence
    preserved center involving dme cme exudation up down - +""".split())


def only_a_scan(sentence: str, after: str = "") -> bool:
    """Does it only read an OCT ("OCT macula OD dry, OS trace fluid")? Those words stand beside that scan, where one press saves them, and the exam has
    no box for them. Only when a scan can show every single word of it: "OCT macula OD no fluid, OS lattice" tells an exam too. after: the text
    behind it. A comma at the end: _after_test() cut the exam off here, unless a spoken heading follows."""
    if not (m := A_SCAN.match(sentence)) or sentence.rstrip().endswith((",", ";")) and not re.match(r"\W*(?:assessment|impression|plan)\b", after, I):
        return False
    return all(w in SCAN_WORDS or re.fullmatch(r"\d{2,4}", w) for w in re.findall(r"[^\s,;:]+", sentence[m.end():].lower().rstrip(". ")))


def _not_heard(sentence: str, heard: list[str]) -> list[Finding]:
    """The parts of a sentence that say something of a structure of one eye and are in no quote: "cornea OS dendrite resolved, faint haze"."""
    plain = lambda w: " ".join(re.findall(r"[\w.+/]+", w.lower()))      # noqa: E731
    heard, out, home, taking, eye = " | ".join(map(plain, heard)), [], (), False, ""
    for m in re.finditer(r"[^,;]+", sentence):
        part = m[0].strip().rstrip(".")
        hits = _hits(part)
        own = _names(part) or next((fams for rx, fams in LOOSE if rx.search(part)), ()) or not home and not hearsay(part) and not NOT_EXAM.search(part) and tuple(dict.fromkeys(f for *_, fs in hits for f in fs)) or ()
        if ne.SECTION.match(part) or SPOKEN_HEAD.search(sentence[max(0, m.start() - 2):m.end() + 1]):
            break
        if not part:
            continue
        if EYE_ONLY.match(part) and sr.sides(part):                # "right eye, OCT edema, cornea clear, macula drusen, left eye, ...": it goes for all that follows
            home, taking, eye = (), False, part
            continue
        if eye and own and not sr.sides(part) and plain(part) not in heard and not NOT_EXAM.search(_DONE.sub(" ", part)) and _value(part):
            home, taking = own, False
            out.append(Finding(home, frozenset(sr.sides(eye)), f"{eye}, {part}", unheard=True))
            continue
        if taking and not own and not sr.sides(part):              # "..., faint haze" goes with what is quoted
            out[-1] = replace(out[-1], quote=f"{out[-1].quote}, {part}")
            continue
        home, taking = own or home, False
        if home and sr.sides(part) and (own or hits or CUP.search(part) or _starts_with_eye(part)) and re.sub("(?i)^macular$", "", _value(part)) and not NOT_EXAM.search(_DONE.sub(" ", part)) and plain(part) not in heard:
            taking = True
            out.append(Finding(home, frozenset(sr.sides(part)), part, unheard=True))
    return out


NOT_EXAM = re.compile(rf"\b(?:order\w*|done|consult|specialist|repair|inject(?:ed|ions?)|surgery|(?<!tunnel )vision|pressures?|iop|20/\d+)\b|{KIN.pattern}|{cov.QUESTION.pattern}", I)


HEARSAY = re.compile(rf"{KIN.pattern}|\b(?:was|were|been) told\b|\b(?:who|he|she|they|doctor|optometrist|care|er|ed|clinic|hospital) (?:had )?(?:said|noted|saw|found|reported|diagnosed)\b|\b(?:at|on|since) that (?:visit|time)\b|\b(?:last|previous|prior) (?:gonioscopy|exam|visit|oct|(?:visual )?fields?)\b(?=.*,)|\bin (?:january|february|march|april|may|june|july|august|september|october|november|december)\b|\blast (?:visit|time|week|month|year)\b(?=.*,)", I)


# whose exam the whole sentence tells: "Dr. Patel's exam noted disc 0.7 right eye, left eye 0.4", "outside field ...", "visual field from last year ..."
_MONTH = "january|february|march|april|may|june|july|august|september|october|november|december"
_TITLE = r"(?:dr|doctor)\W+[a-z]\w+"
ANOTHERS = re.compile(rf"{_TITLE}'s\b|{_TITLE} (?:had |has |also )?(?:noted|notes|saw|sees|found|finds|thinks|thought|says|said|felt|feels|measured|reports?|reported|documented|describes?|described|did|got|recorded)\b|\bper (?:the |her |his )?(?:dr|doctor|outside|optometr\w+|referring|resident|er|ed)\b"
                      rf"|^\W*(?:(?:the|her|his|an?|per|from|by)\W+)*(?:outside\b|old (?:visual )?(?:fields?|hvf|vf|exam\w*|octs?|records?|notes?|motility)\b|(?:optometr\w+|physician|doctor|ophthalmologist)'s\b|neuro\w* did\b)"
                      rf"|\b(?:fields?|hvf|vf|exam|motility|octs?|gonioscopy) (?:\w+ )?from (?:{_TITLE}|last|{_MONTH}|\d{{4}}|the|her|his|an?|outside)\b|\b{PART} (?:from {_TITLE}|in the (?:er|ed)\b)|\b(?:husband|wife|partner)'s (?:visual|fields?|exam|oct|eyes?|cornea|macula|disc|nerves?|lens)\b", I)


def hearsay(sentence: str, before: str = "", told: bool = True) -> bool:
    """Does it tell what somebody else saw, or an exam of another day? told: also what only a part of it may tell. before: the text in front of it, which ends with "Dr." when that full stop cut a name off."""
    title = m[0] if (m := re.search(r"(?:\b\w+ ){0,3}\bdr\.\s*$", before, I)) else ""
    return bool(told and HEARSAY.search(sentence) or ANOTHERS.search(title + sentence))


def others(sentence: str) -> bool:
    """Does it name more than one structure, or tell what somebody else saw or said?"""
    return len({*_names(sentence), *(fams for rx, fams in LOOSE if rx.search(sentence) and not set(fams) & set(_names(sentence)))}) > 1 or bool(hearsay(sentence) or OTHER_EYE.search(sentence))


def of_movements(sentence: str) -> str:
    """Its parts about the eye movements: "motility, minus 3 abduction right eye" from "Pupils equal, motility, minus 3 abduction right eye, cornea clear".
    Told eye by eye ("right eye, ..., motility limited abduction, left eye, ..., motility full") each keeps its eye: "right eye: motility limited abduction, left eye: motility full"."""
    out, going, eye, given = [], False, "", ""
    for part in map(str.strip, re.split("[,;]", sentence)):
        names, places = set(_names(part)), {f for *_, fs in _hits(part) for f in fs}
        if ne.SECTION.match(part) or re.match(r"\W*(?:assessment|impression|plan)\b", part, I):
            break
        if EYE_ONLY.match(part) and sr.sides(part) and (eye or not out):
            eye = part
            continue
        going = "eom" in names and (len(names) == 1 or len(part.split()) < 6) or going and not names and not places - {"eom"} and not (NOT_EXAM.search(part) or ne._a_test(part) or TEST.search(part) or NOT_MOVED.search(part))
        if going:
            out.append(f"{eye}: {part}" if eye != given and not sr.sides(part) else part)
            given = eye
    return ", ".join(out)


NOT_MOVED = re.compile(r"^\W*[\d./ ]+\W*$|\b\d{3}\b|\b(?:schirmer\w*|colou?r|plates|ishihara|stereo\w*|worth|tear breakup|tbut)\b", I)


def several(sentence: str) -> bool:
    """Does it name more than one structure, or one eye and then the other, or does it begin with something that is no finding ("Diabetic for 10
    years, macula OD ..."), or tell what somebody else saw or said? The keyword parser would file all of it under the first structure and eye, so it
    leaves it to fill()."""
    lead, comma, _ = sentence.partition(",")
    return others(sentence) or len({frozenset(sr.sides(m[0])) for m in sr.SIDE.finditer(sentence)}) > 1 or bool(comma) and not (sr.CORRECTION.fullmatch(lead.strip()) or _names(lead) or _hits(lead) or sr.sides(lead) and not VISION.search(lead))


def of_other_eye(field: str, value: str, quotes: list[str]) -> list[str]:
    """What this field says in the words its own quotes say of the OTHER eye: "3 plus nuclear sclerosis, lens clear" for the right lens, from
    "Lens OD 3 plus nuclear sclerosis, lens OS clear." """
    fam, eye = sr.family(field), sr.eye_of(field)
    if not eye:
        return []
    mine, theirs = [], []
    for q in quotes:
        for x in read(q[:LONG], True) if len(sr.sides(q)) == 2 else ():
            if x.value and x.eyes and fam in x.families:
                (mine if eye in x.eyes else theirs).append(ed._plain(x.value).lower())
    rest = ed._plain(value[:LONG]).lower()
    for v in sorted(mine, key=len, reverse=True):
        rest = rest.replace(v, " | ")
    within = lambda v, t: re.search(rf"(?<![\w.+]){re.escape(v)}(?![\w+])", t)      # noqa: E731  ("clear" is not in "nuclear")
    return [v for v in dict.fromkeys(theirs) if not any(within(v, m) for m in mine) and within(v, rest)] if mine else []


def exam_words(quote: str) -> bool:
    """Is it plainly of the exam? "OS 2+ nuclear sclerosis" is, whatever else the same sentence is quoted for; "right eye, second injection" is not."""
    quote = re.sub(r"\biol (?:master|calc\w*|powers?|measurements?)\b", " ", quote, flags=I)
    return bool(STRUCTURE.search(quote) or CUP.search(quote) or re.search(r"\b(?:macular|corneal|retina)", quote, I)) or any(n not in ne.DIAGNOSES | {"injection"} for _, _, n, *_ in _hits(quote))


def ask(words: list[str]) -> sr.Item:
    return ("uncertain", FIELD, f"Exam: a finding was dictated ({' and '.join(f'"{w}"' for w in words)}) but is not in the draft")


def quoted(message: str) -> list[str]:
    return re.findall(r'"([^"]*)"', message)


def answered(message: str, text: str, findings) -> bool:
    """Does the note now hold every finding that question quotes?"""
    return not set(quoted(message)) & set(lost(text, findings))


def unasked(text: str, draft, final, messages: list[str]) -> list[str]:
    """What the draft had lost, the submitted note still lacks and none of these questions quotes."""
    before = set(lost(text, draft))
    return [q for q in lost(text, final) if q in before and not any(q in m for m in messages)]
