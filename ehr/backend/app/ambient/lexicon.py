"""Ophthalmology vocabulary for the SIMULATED (rule-based) extractor.

This is pattern matching, not language understanding. It exists so the ambient pipeline (contracts, corrections,
attribution, laterality, incremental processing, safety checks) can run and be tested offline without any paid call.
Results produced with it are always labelled simulated. The real path is the provider extractor (claude.py).
"""
import re

from .. import scribe_review as sr

I = re.I


def rx(p: str) -> re.Pattern:
    return re.compile(p, I)


# --- eyes -------------------------------------------------------------------------------------------------------
_STRUCT_WORDS = (r"eye|side|macula|lens|cornea|conj\w*|lid|lids|nerve|optic|disc|vitreous|retina|periphery|pupil|"
                 r"iris|pressure|is|was|looks|has|shows|one|too|as well|also|eye's")
EYE_RE = rx(r"\b(od|os|ou)\b|\b(?:in|of|on|for)\s+(?:the|your|his|her)\s+(right|left)\b|\b(right|left)\s+(?=(?:" + _STRUCT_WORDS
            + r")\b)|\b(both eyes|each eye|bilateral(?:ly)?|both sides|both)\b|^\s*(right|left)\b|\bthe (right|left)\b")


def eye_of_match(m: re.Match) -> str:
    w = next(g for g in m.groups() if g).lower()
    if w in ("od", "right"):
        return "OD"
    if w in ("os", "left"):
        return "OS"
    return "OU"


def eyes_in(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), eye_of_match(m)) for m in EYE_RE.finditer(text)]


_NEG_EYE = re.compile(r"\b(?:not|no|never|isn'?t|wasn'?t|didn'?t|don'?t|wouldn'?t)\b(?:\s+\w+){0,2}\s*$", re.I)


def split_eyes(text: str) -> tuple[set[str], set[str]]:
    """(eyes named, eyes named only to say they are NOT meant): "not the left eye, the right eye" -> ({OD}, {OS}).
    A negated eye is never a target: it excludes an eye, it does not say which one was meant."""
    pos, neg = set(), set()
    for a, b, eye in eyes_in(text):
        (neg if _NEG_EYE.search(text[max(0, a - 30):a]) else pos).add(eye)
    return pos, neg


def one_eye(text: str) -> str | None:
    found = {e for *_, e in eyes_in(text)}
    if not found:
        return None
    if "OU" in found or {"OD", "OS"} <= found:
        return "OU"
    return found.pop()


# --- structures (shared with the existing reviewer, plus EOM) ---------------------------------------------------
STRUCT = dict(sr.STRICT)
STRUCT.update({"macula": r"maculae?|maculas|macular|fovea\w*", "lens": r"lens|lenses|iol|pseudophak\w*",
               "cornea": r"corneas?|corneal", "optic_nerve": r"optic|nerves?|discs?|disks?|c/d|cup",
               "conjunctiva": r"conj(?:unctivae?|unctivas)?|scleras?", "vessels": r"vessels?|arteriol\w*|venous",
               "lids": r"lids?|lashes|eyelids?"})
STRUCT["eom"] = r"eoms?|extraocular (?:movements?|motility)|motility"
STRUCT["anterior_chamber"] = r"anterior chambers?|a/c|\bac\b|chamber"
STRUCT_RE = {k: rx(rf"\b(?:{v})\b") for k, v in STRUCT.items()}

# Finding words that name their structure unmistakably. Used only when no structure word is said ("the right eye still
# has drusen"); the fact carries a note that the structure came from the finding word.
LESIONS = {
    "macula": r"drusen|geographic atrophy|subretinal fluid|intraretinal fluid|cystoid macular edema|\bcme\b|epiretinal membrane|"
              r"macular hole|macular pucker",
    "optic_nerve": r"disc pallor|optic (?:disc )?pallor|disc edema|disc hemorrhage|cupping",
    "lens": r"nuclear sclerosis|cortical spokes|posterior subcapsular",
    "vitreous": r"vitreous hemorrhage|vitreous syneresis",
    "anterior_chamber": r"hyphema|hypopyon|cell and flare",
    "conjunctiva": r"pterygium|pinguecula|subconjunctival hemorrhage",
    "cornea": r"epithelial defect|keratic precipitates|guttae|guttata",
}
LESION_RE = {k: rx(rf"\b(?:{v})\b") for k, v in LESIONS.items()}

# Patient's own words about how their vision is doing overall ("seems about the same", "a bit better").
VISION_STATUS = rx(r"\b(?:vision|sight|eyesight|seeing)\b[^.?!]{0,25}?\b(about the same|the same|unchanged|stable|no different|"
                   r"no change|not changed|hasn'?t changed|better|improv\w*|worse|getting worse)\b")

# --- language cues ----------------------------------------------------------------------------------------------
HEDGE = rx(sr.HEDGE.pattern.replace(r"|\?", ""))
HIST = rx(r"\b(history of|hx of|h/o|s/p|status post|previously|prior|last (?:visit|time|year|week|month)|"
          r"\w+ (?:days?|weeks?|months?|years?) ago|(?:days?|weeks?|months?|years?) ago|used to|when (?:i|he|she) was|"
          r"years back|back in (?:19|20)\d\d|had (?:a|an|my|his|her|the)?\s*\w*\s*(?:surgery|laser|injections?|repair|done)|i'?ve had|was diagnosed)\b")
NOW = sr.NOW
CORR = rx(r"\b(?:correction|scratch that|i meant|i mean|make that|no wait|let me correct that|on second look|"
          r"actually(?=[ ,])|sorry,? (?=\d|i mean|i meant|that'?s|that was|make|it'?s|the|left|right))")
QUESTION_START = rx(r"^\s*(?:and\s+|so\s+|okay,?\s+)?(any|do you|did you|have you|has (?:he|she|it)|are you|is there|is it|does (?:it|he|she)|"
                    r"how|what|when|which|where|can you|could you|would you|was it|were there)\b")
RELAY = rx(r"\b(you said|you mentioned|you told|reports?|reported|complains? of|complaining of|she says|he says|they say|"
           r"mom says|dad says|you'?ve been (?:having|noticing|seeing)|you'?re (?:having|noticing|seeing)|you noticed|per (?:the )?patient)\b")
INSTRUCT = rx(r"\b(make sure|don'?t|do not|avoid|try to|remember to|be sure|you (?:should|need to|will need to|'ll need to|can)|"
              r"keep (?:using|taking|the|your|wearing)|wear (?:the|your|a|sunglasses)|use (?:the|your|a|one)|put (?:the|one|a|in)|"
              r"call (?:us|the office|me|right away)|come (?:in|back) (?:right away|immediately|sooner)|go to the (?:er|emergency)|"
              r"no (?:swimming|rubbing|heavy lifting|eye makeup|bending)|warm compress\w*|lid scrubs?)\b")
ANSWER_NO = rx(r"^\s*(no|nope|nah|not really|none|never|no,? (?:not|none|nothing|i haven'?t|i don'?t))\b[\w\s,'.!]{0,30}$")
ANSWER_YES = rx(r"^\s*(yes|yeah|yep|yup|uh-huh|i do|i have|a little|sometimes|some)\b[\w\s,'.!]{0,30}$")
NEG_BEFORE = rx(r"\b(no|not|without|denies|deny|denied|never|none|negative for|free of|haven'?t|hasn'?t|don'?t|doesn'?t|isn'?t|aren'?t)\b")

COMPLETED = rx(r"\b(gave|given|did (?:the|it|an?)|done|performed|completed|went (?:well|fine|smoothly)|injected|i'?ve (?:injected|given|done|treated)|"
               r"we (?:just )?(?:did|gave|injected|treated|finished)|just finished|placed|removed|is in now)\b")
HYPOTHETICAL = rx(r"\b(if|might|may|could|consider|options?|possibly|down the road|eventually|at some point|would)\b")
PLANNED = rx(r"\b(will|going to|gonna|plan(?:ning)?|schedule|we(?:'| wi)ll|let'?s|next (?:time|visit|week)|today we|need(?:s)?|"
             r"recommend\w*|i'?d like|book)\b")

# --- symptoms ---------------------------------------------------------------------------------------------------
SYMPTOMS = [
    ("blurred vision", r"blurr?(?:y|ed|iness)|fuzzy|hazy|cloudy vision|can'?t see (?:well|clearly|as well)|trouble (?:reading|seeing)|vision (?:is|has been|got|getting|seems) (?:worse|bad|off)"),
    ("floaters", r"floaters?|spots? (?:floating|moving)|cobwebs?"),
    ("flashes", r"flash(?:es|ing)?|sparkl\w+|streaks of light"),
    ("curtain or shadow", r"curtain|shadow (?:over|across|in)|veil"),
    ("eye pain", r"\bpain(?:ful)?\b|\bhurts?\b|\bhurting\b|\baching\b|\bache\b|\bsore\b"),
    ("redness", r"\bred(?:ness)?\b|bloodshot"),
    ("itching", r"itch(?:y|ing|es)?"),
    ("burning", r"\bburn(?:ing|s)?\b|stinging|stings"),
    ("tearing", r"tear(?:ing|y)\b|watery|watering"),
    ("dryness", r"\bdry(?:ness)?\b|gritty|sandy|scratchy"),
    ("glare or halos", r"\bglare\b|halos?"),
    ("distortion", r"wavy|distort\w*|bent lines|crooked lines|lines look bent"),
    ("light sensitivity", r"light sensitiv\w*|sensitive to (?:the )?light|photophobia|light bothers"),
    ("double vision", r"double vision|seeing double|diplopia"),
    ("discharge", r"discharge|crust\w*|goopy|gunk|mucus"),
    ("headache", r"headaches?"),
    ("squinting", r"squint\w*"),
    ("eye turning", r"eye (?:turns?|turning|drifts?|drifting|wanders?|wandering)|crossed eyes?|cross(?:es|ing)? (?:his|her) eyes?"),
    ("trouble seeing at night", r"(?:trouble|hard|difficulty) (?:seeing |driving )?at night|night driving"),
    ("foreign body sensation", r"something in (?:my|the|his|her) eye|foreign body sensation"),
    ("vision loss", r"lost (?:my |the )?vision|can'?t see (?:anything|out of)|vision loss|went dark"),
]
SYMPTOM_RE = [(n, rx(rf"(?:{p})")) for n, p in SYMPTOMS]
DURATION = rx(r"\b(?:for (?:about |around |almost |nearly |over |like )?(?:the (?:past|last) )?(?:\d+|a|an|one|two|three|four|five|six|few|couple(?: of)?|several)\s+(?:days?|weeks?|months?|years?)|"
              r"since (?:yesterday|last \w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\w+ ago)|"
              r"(?:\d+|a|an|one|two|three|few|couple of) (?:days?|weeks?|months?) ago|this (?:morning|week)|yesterday)\b")

# --- conditions -------------------------------------------------------------------------------------------------
CONDITIONS = [
    ("wet age-related macular degeneration", r"wet (?:amd|macular degeneration)|exudative amd|neovascular amd|choroidal neovascular\w*|\bcnv\b"),
    ("dry age-related macular degeneration", r"dry (?:amd|macular degeneration)|geographic atrophy|intermediate amd"),
    ("age-related macular degeneration", r"\bamd\b|macular degeneration"),
    ("diabetic macular edema", r"diabetic macular edema|\bdme\b"),
    ("proliferative diabetic retinopathy", r"(?<!non-)(?<!non )proliferative diabetic retinopathy|\bpdr\b"),
    ("non-proliferative diabetic retinopathy", r"non-?proliferative(?: diabetic retinopathy)?|\bnpdr\b|background diabetic retinopathy"),
    ("diabetic retinopathy", r"diabetic retinopathy|diabetic eye disease"),
    ("cystoid macular edema", r"cystoid macular edema|\bcme\b"),
    ("macular edema", r"macular edema"),
    ("primary open-angle glaucoma", r"open[- ]angle glaucoma|\bpoag\b"),
    ("glaucoma suspect", r"glaucoma suspect"),
    ("angle-closure glaucoma", r"angle[- ]closure|narrow angles?"),
    ("glaucoma", r"glaucoma"),
    ("ocular hypertension", r"ocular hypertension"),
    ("posterior capsular opacification", r"posterior capsul\w* opacif\w*|\bpco\b"),
    ("cataract", r"cataracts?"),
    ("dry eye disease", r"dry eyes?(?: disease| syndrome)?"),
    ("meibomian gland dysfunction", r"meibomian gland dysfunction|\bmgd\b"),
    ("blepharitis", r"blepharitis"),
    ("corneal abrasion", r"corneal abrasion|scratch on (?:the|your|his|her) cornea"),
    ("corneal ulcer", r"corneal ulcer"),
    ("keratitis", r"keratitis"),
    ("keratoconus", r"keratoconus"),
    ("Fuchs dystrophy", r"fuchs"),
    ("conjunctivitis", r"conjunctivitis|pink eye"),
    ("uveitis", r"uveitis|iritis"),
    ("posterior vitreous detachment", r"posterior vitreous detachment|\bpvd\b"),
    ("retinal tear", r"retinal tear|tear in (?:the|your) retina"),
    ("retinal detachment", r"retinal detachment|detached retina"),
    ("retinal vein occlusion", r"vein occlusion|\b[bc]?rvo\b"),
    ("epiretinal membrane", r"epiretinal membrane|\berm\b"),
    ("macular hole", r"macular hole"),
    ("amblyopia", r"amblyopia|lazy eye"),
    ("strabismus", r"strabismus|esotropia|exotropia"),
    ("myopia", r"myopia|nearsighted"),
    ("hyperopia", r"hyperopia|farsighted"),
    ("astigmatism", r"astigmatism"),
    ("presbyopia", r"presbyopia"),
    ("pseudophakia", r"pseudophakia|pseudophakic"),
]
CONDITION_RE = [(n, rx(p)) for n, p in CONDITIONS]
STRONG_ASSESS = rx(r"\b(this is|that'?s an?|it'?s an?|are an?|is an?|you have|you'?ve got|he has|she has|consistent with|looks like|"
                   r"diagnos\w*|impression|assessment|i think|i suspect|suspicious for|dealing with)\b")
ASSESS = rx(r"\b(this is|that'?s|it'?s|you have|you'?ve got|he has|she has|has|consistent with|looks like|diagnos\w*|impression|"
            r"assessment|i think|i suspect|suspicious for|dealing with|your|stable|progress\w*|worse\w*|worsen\w*|improv\w*|"
            r"better|resolved|active|controlled|mild|moderate|severe|early|advanced|significant)\b")

MEDICAL = [
    ("type 2 diabetes", r"type (?:2|two) diabet\w*"), ("type 1 diabetes", r"type (?:1|one) diabet\w*"),
    ("diabetes", r"\bdiabetes\b|\bdiabetic\b(?! retinopathy| macular| eye)|blood sugars?|\bsugar\b"),
    ("hypertension", r"hypertension(?! ocular)|high blood pressure|blood pressure"),
    ("high cholesterol", r"high cholesterol|cholesterol"), ("heart disease", r"heart (?:attack|disease|failure)|\bafib\b"),
    ("stroke", r"\bstroke\b"), ("sleep apnea", r"sleep apnea"), ("rheumatoid arthritis", r"rheumatoid|\bra\b"),
    ("thyroid disease", r"thyroid|graves"), ("asthma", r"asthma"), ("kidney disease", r"kidney"),
    ("pregnancy", r"pregnan\w*"), ("migraine", r"migraines?"), ("lupus", r"lupus"),
]
MEDICAL_RE = [(n, rx(p)) for n, p in MEDICAL]
A1C = rx(r"\ba1c\b(?:\s+(?:is|was|of|came back|at))?\s*(\d{1,2}(?:\.\d)?)")
FAMILY = rx(r"\b(?:my|his|her|their) (mother|mom|father|dad|sister|brother|grand(?:mother|ma|father|pa)|aunt|uncle|parents?)\b|family history|runs in (?:the|our|my) family")
OCULAR_HX = rx(r"\b(cataract surgery|lens implant|lasik|\bprk\b|laser|slt|yag|prp|injections?|retinal detachment repair|vitrectomy|"
               r"glasses|contacts|contact lenses|patch(?:ing|es)?|eye surgery|trabeculectomy|punctal plugs|stitch(?:es)?|tube shunt)\b")

MEDS = [
    ("latanoprost", r"latanoprost|xalatan"), ("bimatoprost", r"bimatoprost|lumigan"), ("travoprost", r"travoprost|travatan"),
    ("timolol", r"timolol"), ("dorzolamide-timolol", r"cosopt"), ("dorzolamide", r"dorzolamide|trusopt"),
    ("brimonidine-timolol", r"combigan"), ("brimonidine", r"brimonidine|alphagan"), ("netarsudil", r"netarsudil|rhopressa"),
    ("prednisolone acetate", r"prednisolone|pred forte"), ("difluprednate", r"difluprednate|durezol"),
    ("loteprednol", r"loteprednol|lotemax"), ("ofloxacin", r"ofloxacin"), ("moxifloxacin", r"moxifloxacin|vigamox"),
    ("tobramycin-dexamethasone", r"tobradex"), ("polymyxin-trimethoprim", r"polytrim"), ("erythromycin ointment", r"erythromycin"),
    ("artificial tears", r"artificial tears|lubricating drops|refresh|systane|over-the-counter tears"),
    ("cyclosporine", r"cyclosporine|restasis|cequa"), ("lifitegrast", r"lifitegrast|xiidra"), ("atropine", r"atropine"),
    ("AREDS2 vitamins", r"preservision|ocuvite|areds\s?2?(?: vitamins)?"), ("ketorolac", r"ketorolac|acular"), ("bromfenac", r"bromfenac"), ("nepafenac", r"nepafenac|ilevro"),
    ("doxycycline", r"doxycycline"), ("olopatadine", r"olopatadine|pataday"), ("ketotifen", r"ketotifen|zaditor"),
    ("metformin", r"metformin"), ("insulin", r"insulin"), ("tamsulosin", r"tamsulosin|flomax"),
    ("hydroxychloroquine", r"hydroxychloroquine|plaquenil"), ("prednisone", r"prednisone"), ("fish oil", r"fish oil|omega[- ]?3"),
]
MED_RE = [(n, rx(rf"\b(?:{p})\b")) for n, p in MEDS]
ANY_MED = rx("|".join(r.pattern for _, r in MED_RE))      # finds something exactly when one of them does: one search instead of eighty
STOP_MED = rx(r"\b(stop(?:ped|ping)?|discontinue[d]?|d/c|hold (?:off|the)|no longer|quit|come off)\b")
CONTINUE_MED = rx(r"\b(continue|keep (?:using|taking|on)|stay on|still (?:use|using|take|taking))\b")
START_MED = rx(r"\b(start|begin|prescrib\w*|rx|add|try|use|put|i'?m (?:going to|gonna) (?:give|have)|we(?:'| wi)ll (?:start|try|put|use))\b")
CHANGE_MED = rx(r"\b(increase|decrease|taper|switch|change|instead of|bump)\b")
ADHERENCE = rx(r"\b(forget|forgot|forgetting|missed|miss(?:ing)?|ran out|run out|haven'?t been (?:using|taking)|not (?:using|taking)|"
               r"skip\w*|every (?:night|day|morning)|as prescribed|haven'?t missed|never miss|most days|stopped using|can'?t afford)\b")
REPORTED_USE = rx(r"\b(i(?:'m| am)? (?:use|using|take|taking|on)|i use|i take|been using|been taking|uses|takes|is on|using)\b")
ALLERGY = rx(r"\ballerg(?:ic|y|ies)\s+to\s+([a-z][a-z\- ]{1,40}?)(?=\s*(?:[,.;]|and\b|but\b|$))")
NO_ALLERGY = rx(r"\b(no known (?:drug )?allergies|nkda|no (?:drug )?allergies|not allergic to anything|no allergies)\b")

# --- imaging, orders, procedures, follow-up ---------------------------------------------------------------------
IMAGING = rx(r"\b(oct|optical coherence|scans?|photos?|photographs?|fundus photo\w*|angiograms?|fluorescein angiogra\w*|visual field(?: test)?s?|"
             r"field test|topograph\w*|b-?scan|rnfl|gonioscopy|pachymetry|biometry)\b")
INTERPRET = rx(r"\b(shows?|showed|showing|demonstrates?|reveals?|looks?|has|have|there'?s|there is|with|confirms?|is|are|stable|"
               r"improved|better|worse|thicker|thinner|dry|fluid|unchanged)\b")
COMPARE = rx(r"\b(compared (?:to|with)|than (?:last|before|the last)|since last|from last|unchanged|stable|improved|better|worse|"
             r"progress\w*|new)\b")
ORDER_CUE = rx(r"\b(get|order|schedule|repeat|obtain|set (?:you|her|him|them) up|we(?:'| wi)ll (?:need|do|check|get|repeat)|i'?d like|"
               r"let'?s (?:get|do|check|repeat)|we need|need (?:a|an|to get)|check (?:a|an|your)|book)\b")
ORDER_OBJ = rx(r"\b(oct|scans?|photos?|fundus photo\w*|angiograms?|fluorescein|visual fields?|field test|topograph\w*|b-?scan|"
               r"gonioscopy|pachymetry|biometry|a1c|blood work|labs?|mri|ct scan|carotid|dilated exam)\b")
PLAN_HEAD = rx(r"^\s*(?:the )?plan\b\s*(?:is|:|,|-)")       # a dictated heading: what follows is a decision, never an exam finding
REFERRAL = rx(r"\b(refer(?:ral|ring)?(?: you| her| him| them)? to|send (?:you|her|him|them) to|see (?:a|the) (?:retina|cornea|glaucoma|"
              r"pediatric|neuro|oculoplastic)\w*|referral)\b")
RED_EYE = rx(sr.RED_EYE.pattern + r"|\b(?:is|are|looks|mildly|diffusely|very|still|less|more)\s+injected\b|\b(?:conj\w*|scleras?)\b[^.]{0,30}\binjected\b")
PROCEDURES = [
    ("intravitreal injection", r"intravitreal|injections?|inject\w*|\bshot\b|eylea|aflibercept|avastin|bevacizumab|lucentis|ranibizumab|vabysmo|faricimab"),
    ("YAG capsulotomy", r"\byag\b|capsulotomy"),
    ("selective laser trabeculoplasty", r"\bslt\b|trabeculoplasty"),
    ("laser photocoagulation", r"\bprp\b|photocoagulation|laser"),
    ("laser iridotomy", r"iridotomy|\blpi\b"),
    ("cataract surgery", r"cataract surgery|cataract extraction|lens replacement|phaco\w*"),
    ("punctal plugs", r"punctal plugs?|plugs?"),
    ("foreign body removal", r"foreign body removal|removed (?:the|a) foreign body|took (?:the|it) out"),
]
PROC_RE = [(n, rx(p)) for n, p in PROCEDURES]
ANTI_VEGF = rx(r"eylea|aflibercept|avastin|bevacizumab|lucentis|ranibizumab|vabysmo|faricimab")
FOLLOW = rx(r"\b(follow[- ]?up|come back|see you(?: back)?|see (?:her|him|them) back|return|recheck|back in|next visit|rtc|"
            r"next appointment)\b")
WHEN = rx(r"\b(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:days?|weeks?|wks?|months?|mos?|years?)\b|"
          r"\b(?:tomorrow|next week|annual(?:ly)?|yearly|a year)\b")
HERE_FOR = rx(r"\b(?:here (?:today )?(?:for|because)|coming in (?:for|because)|came in (?:for|because)|reason for (?:the |your )?visit)\b")

# --- measurements -----------------------------------------------------------------------------------------------
IOP = rx(r"\b(iop|pressures?|intraocular|tension|tonometry|tonopen|tap)\b")
VA = rx(r"\b20\s*(?:/|over|slash)\s*(\d{2,3})\b")
VA_SPECIAL = rx(r"\b(count(?:ing)? fingers|hand motion|light perception|no light perception)\b")
VA_CTX = rx(r"\b(vision|acuity|reads?|reading|line|chart|sees|seeing|va)\b")
CC = rx(r"\b(with (?:glasses|correction|his glasses|her glasses|their glasses|contacts)|corrected|\bcc\b|best corrected)\b")
SC = rx(r"\b(without (?:glasses|correction)|uncorrected|unaided|\bsc\b|naked)\b")
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}
ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                                   "sixteen seventeen eighteen nineteen".split())}
UNIT_AFTER = sr.UNIT_AFTER


def spoken_numbers(text: str) -> str:
    """'twenty-one' -> '21', 'eighteen' -> '18'. Same length is not kept; used for values only, never for quotes."""
    def tens(m):
        return str(TENS[m.group(1).lower()] + ONES.get((m.group(2) or "zero").lower(), 0))
    t = re.sub(r"\b(twenty|thirty|forty|fifty|sixty)(?:[- ](one|two|three|four|five|six|seven|eight|nine))?\b", tens, text, flags=I)
    return re.sub(r"\b(" + "|".join(k for k in ONES if k not in ("zero", "one")) + r")\b", lambda m: str(ONES[m.group(1).lower()]), t, flags=I)
