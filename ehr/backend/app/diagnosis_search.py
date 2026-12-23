"""ICD-10 codes by words: the best matches for what was typed, or for today's assessment, eye and stage included. Only offers: a code reaches the note
when the physician presses it, and is theirs from then on.

The list is the CDC's official one (coding_data/build_icd10.py), cut down to what an eye clinic uses. Its names are compared with the words after
WORDINGS has turned the way physicians speak into the way the list speaks ("wet AMD" -> "exudative age-related macular degeneration").
What the assessment denies or only suspects is not offered ("no retinopathy", "rule out carcinoma"), an eye it does not name is not guessed at,
and "unspecified eye" is found only by its code.

GET /billing-codes: what else can be put on the note by hand: the visit codes, procedures and tests the coding rules know, in this app's own plain words
(never the AMA's descriptions: those need a licence).
"""
import functools
import math
import re

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import auth, coding, diagnoses, treatments
from . import scribe_review as sr
from .main import app
from .scribe import ICD, Diagnosis

I = re.I
# How physicians say it -> the words of the official list. The first line that fits a word takes it (_official): put the longer wording first.
WORDINGS = [(re.compile(rf"\b(?:{a})(?!\w)", I), b) for a, b in (
    # kept as one word each, because "with" and "without" decide the code
    (r"(?:with(?:out| no)|w/o|no|without any|negative for|absence of) (?:\w+ ){0,2}?(?:diabetic macular o?edema|macular o?edema|[dc]me|csme|csdme|me|o?edema|cystoid macular o?edema)", " nome "),
    (r"(?:cystoid )?(?:macular o?edema|cme) (?:after|following|post) (?:cataract (?:surgery|extraction)|phaco\w*)|irvine[- ]gass(?: syndrome)?", " cystoid macular edema following cataract surgery "),
    (r"cystoid macular o?edema|cme", " cystoid macular degeneration "),
    (r"center[- ]involv\w+", " "),
    (r"diabetic macular o?edema|dme", " type 2 diabetes unspecified diabetic retinopathy me "),
    (r"(?:clinically significant )?macular o?edema|csd?me|(?<=with )(?:me|o?edema)", " me "),
    # diabetes
    (r"n\.?p\.?d\.?r|background (?:diabetic )?retinopathy|bdr|non-?\s?proliferative (?:diabetic )?retinopathy|non-?\s?proliferative dr", " type 2 diabetes nonproliferative diabetic retinopathy "),
    (r"p\.?d\.?r|(?<!non)(?<!non-)(?<!non )proliferative (?:diabetic )?retinopathy", " type 2 diabetes proliferative diabetic retinopathy "),
    (r"non-?\s?proliferative", " nonproliferative "),
    (r"(?:type (?:1|one|i)|juvenile)(?: diabet\w+| dm)?|t1dm|dm1|iddm", " type 1 diabetes "),
    (r"(?:type (?:2|two|ii))(?: diabet\w+| dm)?|t2dm|dm ?2|niddm", " type 2 diabetes "),
    (r"(?<!type 1 )(?<!type 2 )(?:diabetes(?: mellitus)?|dm|diabetic)", " type 2 diabetes "),
    (r"a1c", " "),
    # macula
    (r"(?:wet|neovascular|exudative)[- ](?:type )?(?:amd|armd|age[- ]related macular degeneration|macular degeneration|macular)(?: degeneration)?|n[- ]?amd|wamd|(?:amd|armd|macular degeneration)[ ,]*(?:\(?wet\)?|with (?:active )?(?:cnvm?|choroidal neovascular\w+))|cnvm?", " exudative age-related macular degeneration "),
    (r"(?:dry|non-?\s?exudative|non-?neovascular|atrophic)[- ](?:type )?(?:amd|armd|age[- ]related macular degeneration|macular degeneration|macular)(?: degeneration)?|damd|(?:amd|armd|macular degeneration)[ ,]*\(?dry\)?", " nonexudative age-related macular degeneration "),
    (r"geographic atrophy|\bga\b", " nonexudative age-related macular degeneration advanced atrophic "),
    (r"(?<!related )(?<!cystoid )(?:amd|armd|macular degeneration)", " unspecified age-related macular degeneration "),
    (r"(?:macular )?drusen", " drusen degenerative macula "),
    (r"epiretinal (?:membrane|fibrosis)|erm|macular pucker|cellophane\w*|puckering", " puckering macula "),
    (r"(?:full[- ]thickness )?macular hole|ftmh|lamellar hole|pseudohole", " macular cyst hole pseudohole "),
    (r"csc?r|central serous\w*(?: chorio\w+| retino\w+)*", " central serous chorioretinopathy "),
    (r"vitreo-?macular (?:traction|adhesion)|vmt|vma", " vitreomacular adhesion "),
    (r"(?:hydroxychloroquine|plaquenil|hcq) (?:tox\w+|retinopathy|maculopathy)", " toxic maculopathy "),
    (r"(?:(?:on|taking|uses?|long[- ]term|high[- ]risk) )?(?:hydroxychloroquine|plaquenil|hcq|high[- ]risk med\w+)", " long term drug therapy "),
    # retina and vitreous
    (r"b\.?r\.?v\.?o|branch (?:retinal )?vein occlusion", " tributary branch retinal vein occlusion "),
    (r"c\.?r\.?v\.?o|central (?:retinal )?vein occlusion", " central retinal vein occlusion "),
    (r"b\.?r\.?a\.?o|branch (?:retinal )?artery occlusion", " retinal artery branch occlusion "),
    (r"c\.?r\.?a\.?o", " central retinal artery occlusion "),
    (r"p\.?v\.?d|posterior vitreous|(?:posterior )?vitreous (?:detach\w+|separation)|syneresis", " vitreous detachment "),
    (r"(?:vitreous )?floaters?", " vitreous floaters "),
    (r"vitreous (?:ha?em\w*|heme|bleed\w*)|vh", " vitreous hemorrhage "),
    (r"asteroid hyalosis", " crystalline deposits vitreous "),
    (r"horseshoe (?:retinal )?(?:tear|break)|hst|retinal tear|flap tear", " horseshoe tear retina "),
    (r"(?:atrophic|operculated|round) (?:retinal )?holes?|retinal holes?", " round hole retina "),
    (r"tractional (?:rd|retinal detachment)|trd", " traction detachment retina "),
    (r"rrd|(?:rhegmatogenous |mac(?:ula)?[- ](?:on|off) )?(?:rd|retinal detachment)", " retinal detachment break "),
    (r"lattice(?: degeneration)?", " lattice degeneration retina "),
    (r"retinitis pigmentosa|rp", " pigmentary retinal dystrophy retinitis pigmentosa "),
    (r"cotton wool spots?|retinal h[a]?emorrhages?", " retinal hemorrhage "),
    (r"choroidal n(?:e|ae)v(?:us|i)", " benign neoplasm choroid "),
    (r"hypertensive retinopathy", " hypertensive retinopathy "),
    # glaucoma
    (r"(?:possible|probable|suspected|questionable|rule out|r/o|likely) (?:[\w-]+ ){0,3}?glaucoma|glaucoma suspects?|suspects? for glaucoma|suspicious (?:optic )?(?:nerves?|discs?|cups?|cupping)|large (?:c/d|cups?|cup[- ]to[- ]disc)(?: ratio)?|(?:optic )?(?:disc|nerve) cupping|cupping", " glaucoma suspect "),
    (r"p\.?o\.?a\.?g|c\.?o\.?a\.?g|(?:primary |chronic )?open[- ]angle glaucoma", " primary open-angle glaucoma "),
    (r"ntg|ltg|(?:normal|low)[- ]tension glaucoma", " low-tension glaucoma "),
    (r"(?:pseudoexfoliati\w+|pxf|pxe?|exfoliati\w+)(?: syndrome)?(?= glaucoma)|pxfg|pxg|pxeg", " capsular glaucoma pseudoexfoliation lens "),
    (r"pseudoexfoliation(?: syndrome)?|pxf|pex", " pseudoexfoliation lens capsule "),
    (r"pigmentary glaucoma", " pigmentary glaucoma "), (r"pds|pigment(?:ary)? dispersion(?: syndrome)?", " degeneration iris pigmentary "),
    (r"nvg|neovascular glaucoma", " glaucoma secondary other eye disorders "),
    (r"acute (?:primary )?angle[- ]closure(?: glaucoma)?|aacg", " acute angle-closure glaucoma "),
    (r"(?:primary |chronic )?angle[- ]closure glaucoma|p?c?acg", " chronic angle-closure glaucoma "),
    (r"narrow angles?|angle[- ]closure suspect|pacs|occludable angles?", " anatomical narrow angle "),
    (r"oht|ocular hypertension|high (?:eye )?pressures?|elevated (?:iop|pressures?)", " ocular hypertension "),
    (r"(?:steroid|drug)[- ](?:induced|related) glaucoma", " glaucoma secondary drugs "),
    (r"steroid[- ](?:respon\w+|induced (?:high |elevated )?(?:pressure|iop|ocular hypertension))", " steroid responder "),
    # lens
    (r"(?:day|week|month|year)s?(?: \w+)? (?:after|out from|from|post|s/p|status post) (?:uncomplicated )?(?:cataract (?:surgery|extraction)|phaco\w*|ce/?iol)|(?:s/p|status post|after|following|post[- ]?op\w*|had|previous|prior)(?: \w+){0,5}? (?:cataract (?:surgery|extraction)|phaco\w*|ce/?iol)|pseudophak\w+|p?c?iol\b|intraocular lens(?: implant)?", " presence pseudophakia intraocular lens "),
    (r"after[- ]cataract|p\.?c\.?o|(?:posterior )?capsul\w+ (?:opaci\w+|haze|fibrosis)|secondary (?:membrane|cataract)", " other secondary cataract "),
    (r"psc(?: cataracts?)?|(?:posterior )?subcapsular cataracts?", " posterior subcapsular polar age-related cataract "),
    (r"cortical(?: \w+)?(?: cataracts?| spok\w+| changes)", " cortical age-related cataract "),
    (r"combined (?:forms? of )?(?:age[- ]related )?cataracts?|mixed cataracts?", " combined forms age-related cataract "),
    (r"(?:nuclear(?: scler\w+)?|nsc?|nuclear sclerotic)(?: (?:age[- ]related )?cataracts?)?", " age-related nuclear cataract "),
    (r"aphaki\w+", " aphakia "),
    (r"traumatic cataract", " unspecified traumatic cataract "),
    (r"(?:(?:senile|visually significant|significant|early|mild|immature|age[- ]related) )?cataracts?(?! surgery)", " age-related nuclear cataract "),
    # surface, lids, tear film
    (r"dry eyes?(?: (?:disease|syndrome))?|d\.?e\.?[ds]|kcs|keratoconjunctivitis sicca|aqueous deficien\w+|evaporative(?: dry eyes?)?|sicca", " dry eye syndrome "),
    (r"m\.?g\.?d|meibomian(?: gland)?(?: (?:dysfunction|disease))?|meibomitis", " meibomian gland dysfunction upper-and-lower "),
    (r"blepharitis", " blepharitis upper-and-lower "),
    (r"sty\b|stye", " hordeolum externum "), (r"chalazi\w+", " chalazion "),
    (r"(?:suspicious |\w+ )?(?:eye)?lid (?:lesion|mass|growth|tumou?r)|(?:lesion|mass|growth)(?: \w+){0,2} (?:eye)?lid", " neoplasm unspecified behavior bone soft tissue skin "),
    (r"lids?\b", " eyelid "),
    (r"(?:seasonal |perennial )?(?:allergic|atopic) conjunctivitis|(?:ocular|eye) allerg(?:y|ies)", " acute atopic conjunctivitis "),
    (r"(?:viral|adenoviral) conjunctivitis|ekc", " viral conjunctivitis "),
    (r"bacterial conjunctivitis|(?:muco)?purulent conjunctivitis", " other mucopurulent conjunctivitis "),
    (r"pink ?eye|conjunctivitis\b", " conjunctivitis "),
    (r"gpc|giant papillary conjunctivitis", " giant papillary conjunctivitis "),
    (r"sub-?\s?conj\w*\.? (?:ha?em\w*|heme|bleed\w*)|sch", " conjunctival hemorrhage "),
    (r"conjunctivochalasis", " conjunctivochalasis "), (r"pinguecula\w*", " pinguecula "), (r"pterygi\w+", " pterygium "),
    (r"droop\w* (?:upper )?(?:eye)?lids?|ptosis", " ptosis eyelid "),
    (r"dermatochalasis|(?:excess|redundant|baggy) (?:\w+ )?(?:skin|lids?|eyelids?)", " dermatochalasis eyelid "),
    (r"tearing|watery eyes?|epiphora", " epiphora "),
    (r"nldo|naso-?lacrimal (?:duct )?obstruction|(?:blocked|obstructed) tear ducts?", " stenosis insufficiency nasolacrimal duct acquired "),
    (r"trichiasis|ingrown lashes|misdirected lashes", " trichiasis eyelid "),
    # cornea
    (r"corneal? abrasions?|abrasion(?: of (?:the )?cornea)?", " injury conjunctiva corneal abrasion "),
    (r"(?:corneal? )?(?:foreign bod(?:y|ies)|fb)(?: (?:in|of|on) (?:the )?cornea)?", " foreign body cornea "),
    (r"(?:corneal?|bacterial|infectious|microbial) (?:ulcers?|keratitis)|ulcerative keratitis", " central corneal ulcer "),
    (r"rce|recurrent (?:corneal )?erosions?", " recurrent erosion cornea "),
    (r"spk|pek?|punctate (?:epithelial |corneal )?(?:keratitis|erosions?|staining)|superficial punctate \w+", " punctate keratitis "),
    (r"(?:hsv|herpes simplex|herpetic|dendritic) (?:epithelial )?(?:keratitis|ulcer|dendrite)", " herpesviral keratitis "),
    (r"hzo|herpes zoster ophthalmicus|(?:zoster|shingles)(?: \w+)*", " zoster ocular disease "),
    (r"fuchs'?\w*(?: (?:endothelial |corneal )?(?:corneal )?dystrophy)?|guttata\w*|endothelial dystrophy", " endothelial corneal dystrophy "),
    (r"ebmd|abmd|map[- ]dot\w*(?:[- ]fingerprint)?(?: dystrophy)?|(?:anterior|epithelial) basement membrane dystrophy", " epithelial juvenile corneal dystrophy "),
    (r"corneal scars?", " corneal scar opacity "), (r"corneal o?edema|bullous keratopathy", " corneal edema "),
    (r"corneal transplant|pkp?|dmek|dsaek", " corneal transplant status "),
    # inflammation
    (r"(?:acute )?recurrent (?:acute )?(?:anterior uveitis|iritis|iridocyclitis)|(?:acute )?(?:anterior uveitis|iritis|iridocyclitis)[^.;]*\brecurrent", " recurrent acute iridocyclitis "),
    (r"chronic (?:anterior uveitis|iritis|iridocyclitis|uveitis)", " chronic iridocyclitis "),
    (r"(?:acute )?(?:anterior uveitis|iritis|iridocyclitis)", " primary acute iridocyclitis "),
    (r"posterior uveitis|chorioretinitis", " chorioretinal inflammation "),
    (r"uveitis", " iridocyclitis unspecified acute "),
    (r"optic neuritis", " optic neuritis "), (r"n?a?-?a?ion\b|ischemic optic neuropathy", " ischemic optic neuropathy "),
    (r"(?:optic )?disc (?:o?edema|swelling)|papill?o?edema", " papilledema "),
    (r"iih|pseudotumou?r(?: cerebri)?|idiopathic intracranial hypertension", " benign intracranial hypertension "),
    (r"giant cell arteritis|temporal arteritis|gca", " giant cell arteritis "),
    # refraction, motility, symptoms
    (r"myopic degeneration|patholog\w+ myopia|degenerative myopia", " degenerative myopia "),
    (r"near-?\s?sighted\w*|myopi\w+|short-?\s?sighted\w*", " myopia "), (r"far-?\s?sighted\w*|hyperopi\w+|hypermetropi\w+", " hypermetropia "),
    (r"astigmati\w+", " regular astigmatism "), (r"presbyopi\w+", " presbyopia "),
    (r"lazy eye|amblyopi\w+", " amblyopia "), (r"(?:double vision|sees? double|diplopia)", " diplopia "),
    (r"ocular migraine|visual aura|visual migraine|(?:migraine|scintillating) (?:aura|scotoma)", " migraine aura "),
    (r"(?:sixth|6th|cn ?6|cn ?vi|abducens)(?: nerve)? palsy", " sixth abducent nerve palsy "), (r"(?:fourth|4th|cn ?4|cn ?iv|trochlear)(?: nerve)? palsy|superior oblique palsy", " fourth trochlear nerve palsy "),
    (r"(?:third|3rd|cn ?3|cn ?iii|oculomotor)(?: nerve)? palsy", " third oculomotor nerve palsy "), (r"bell'?s palsy", " bell palsy "),
    (r"(?:thyroid|graves'?)(?: (?:eye disease|orbitopathy|ophthalmopathy|disease))?|\bted\b", " thyrotoxicosis diffuse goiter "),
    (r"(?:poor|blurr(?:y|ed)|decreased) (?:vision|va)", " other visual disturbances blurred vision "), (r"flashes(?: of light)?|photopsias?", " other subjective visual disturbances "),
    (r"(?:normal|healthy|unremarkable|routine|comprehensive|annual) (?:\w+ )?(?:eye )?exam\w*", " encounter examination eyes vision "),
    (r"family history of glaucoma", " family history glaucoma "), (r"(?:high blood pressure|htn|systemic hypertension)", " essential primary hypertension "),
    (r"(?:ocular |acne )?rosacea", " other rosacea "),
    (r"keratoconus|kcn", " keratoconus "),
)]
FREE = set("""of with and other to for in the or due a on an as not s eye eyes unspecified specified type disease disorder disorders stage encounter initial mellitus without
    side category elsewhere classified following part parts body involving involvement procedure term current area periocular including its""".split())
# Says which of a family's codes it is, never which disease: alone these words find nothing.
KIND = {"mild": "stage", "moderate": "stage", "severe": "stage", "indeterminate": "stage", "early": "dry", "intermediate": "dry", "advanced": "dry", "active": "act", "inactive": "act",
        "me": "me", "nome": "me", "stable": "st", "unstable": "st", "acute": "ac", "chronic": "ac", "recurrent": "ac", "subacute": "ac", "upper": "lid", "lower": "lid", "upper-and-lower": "lid",
        "low": "risk", "high": "risk", "1": "n", "2": "n", "3": "n", "4": "n", "5": "n", "bilateral": "x", "primary": "p", "secondary": "p", "subsequent": "enc", "sequela": "enc", "central": "c",
        "peripheral": "c", "eyelid": "where", "total": "c", "partial": "c"}
SAME = {"retina": "retinal", "corneal": "cornea", "macular": "macula", "eyelids": "eyelid", "lid": "eyelid", "lids": "eyelid", "vitreal": "vitreous", "oedema": "edema", "sclerotic": "sclerosis",
        "diabetic": "diabetes", "quiet": "inactive", "regressed": "inactive", "involuted": "inactive", "end-stage": "severe", "glaucomatous": "glaucoma", "conjunctival": "conjunctiva",
        "vision": "visual", "opacities": "opacity", "haemorrhage": "hemorrhage", "bleeding": "hemorrhage", "atrophic": "atrophy", "ulcers": "ulcer", "cataracts": "cataract"}
# seen every day: the first of several equally good matches
COMMON = re.compile(r"H25\.1|H40\.(?:11|01)|H35\.3[1237]|H04\.12|H43\.81|H52\.[1-4]|H26\.49|Z96\.1|E11\.[39]|H01\.00|H02\.88|H10\.1|H16\.01|H20\.01|H02\.40|H34\.8|H33\.[03]1|H18\.6|H11\.15|H53\.8|Z01\.00")
SIDED = re.compile(r"[HCDSTQ]|Z9[0-9]")             # an eye can be noted beside these; never beside diabetes or a drug taken
UNSAID = re.compile(r"\bunspecified (?:eye|eyelid|lacrimal gland|orbit|side|choroid|cornea|nasolacrimal duct)\b", I)
_EYES = re.compile(r"\b(?:right|left|bilateral|both|od|os|ou)\b(?: eyes?\b)?|\b(?:each|unspecified) eye\b", I)
# What a name says that nobody dictates: it must not count against the code. "macular edema" with or without is kept as one word each (me, nome).
_UNSPOKEN = ((re.compile(r"\b(with|without) macular edema\b", I), lambda m: " me " if m[1].lower() == "with" else " nome "), (re.compile(r"\b(early|intermediate|advanced atrophic) dry stage\b", I), r"\1"),
             (re.compile(r"with active choroidal neovascularization", I), "active"), (re.compile(r"with inactive choroidal neovascularization.*", I), "inactive"),
             (re.compile(r"\b(?:without|not)(?: (?!right\b|left\b|bilateral\b|upper\b|lower\b)[^ ,]+)+", I), " "))
# another cause than the usual one: never before the usual one
RARE = re.compile(r"E(?:08|09|13)|H40\.[356]|H42|H54\.|H59|T85|T86|H36|H44\.2")
# Where, not what: "cornea clear" names no disease.
PLACES = frozenset("cornea retina retinal macula vitreous conjunctiva visual iris lens optic nerve orbit disc choroid pupil lacrimal gland tear".split())
_LIDS = re.compile(r"\bupper and lower eyelids?\b", I)


def _tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"upper-and-lower|[a-zà-ÿ]+|\d+", _LIDS.sub(" upper-and-lower eyelid ", text.lower())):
        out.append(SAME.get(w) or (w[:-1] if len(w) > 5 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w))
    return out


def _official(text: str) -> str:
    """The physician's wording in the words of the list. What one line replaced no other line touches."""
    text = re.sub("[\ue000-\uefff]", " ", text)
    for i, (rx, _) in enumerate(WORDINGS):
        text = rx.sub(f" {chr(0xE000 + i)} ", text)
    text = re.sub("[\ue000-\uefff]", lambda m: WORDINGS[ord(m[0]) - 0xE000][1], text)
    return text.replace("type 2 diabetes", "") if "type 1 diabetes" in text else text               # type 2 is what "diabetes" alone means


def _plain(name: str) -> list[str]:
    for rx, to in _UNSPOKEN:
        name = rx.sub(to, name)
    return _tokens(_EYES.sub(" ", name))


class Family:
    """The codes that differ only by the eye: {"OD": (code, name), ...}, with every way the list words them."""
    def __init__(self, words: list[str], also: list[str]):
        self.kinds = frozenset(w for w in words if w in KIND)
        self.phrases = [frozenset(w for w in p if w not in FREE and w not in KIND) for p in (words, *map(_plain, also))]
        self.phrases = [p for p in dict.fromkeys(self.phrases) if p]
        self.codes: dict[str, tuple[str, str]] = {}


@functools.cache
def _list() -> tuple[dict[str, str], list[Family], dict[str, list[Family]], dict[str, float]]:
    names, families = {}, {}
    for line in (coding.DIR / "icd10cm-2026-eye.tsv").read_text(encoding="utf-8").splitlines():
        code, name, also = line.split("\t")
        names[code] = name
        if UNSAID.search(name):
            continue
        words = _plain(name)
        key = (code[:3], *(w for w in _tokens(_EYES.sub(" ", name)) if w != "of"))
        if key not in families:
            families[key] = Family(words, also.split("|") if also else [])
        families[key].codes.setdefault(eye_of(name), (code, name))
    by, fams = {}, [f for f in families.values() if f.phrases]
    for f in fams:
        for w in frozenset().union(*f.phrases):
            by.setdefault(w, []).append(f)
    return names, fams, by, {w: math.log(1 + len(fams) / len(fs)) for w, fs in by.items()}


def eye_of(name: str) -> str:
    return coding.eye({"icd10": {"": name}}, {"code": ""})


def _best(words: list[str], n: int, half: str = "") -> list[tuple[float, Family, frozenset]]:
    """The families whose words these are, best first. half = a word still being typed, which may stand for any word it begins."""
    _, _, by, w = _list()
    said, kinds = {x for x in words if x in by}, {x for x in words if x in KIND}
    more = [x for x in by if half and x.startswith(half)] if len(half) > 1 else []
    groups = {KIND[k] for k in kinds}
    out = []
    for f in dict.fromkeys(f for x in [*said, *more] for f in by[x]):
        top = max(((sum(w[x] for x in hit) - 0.2 * (i > 0) - (0.2 if more else 0.45) * sum(w[x] for x in p - hit), hit) for i, p in enumerate(f.phrases) if (hit := frozenset(x for x in p if x in said or x in more))), key=lambda t: t[0], default=None)
        if not top or not more and sum(w[x] for x in top[1]) < 0.5 * min(sum(w[x] for x in p) for p in f.phrases if top[1] <= p):
            continue
        score = top[0] + 1.2 * len(f.kinds & kinds) - sum(1.5 if KIND[k] in groups else 0.5 for k in f.kinds - kinds if k != "nome" or "me" in kinds) - 0.4 * len(kinds - f.kinds)
        score -= 0.5 * ("me" in f.kinds and "me" not in groups)                                   # macular edema is said when it is there
        code, name = next(iter(f.codes.values()))
        score += 0.1 * ("nspecified" in name)
        out.append((score + ((1.5 if more else 0.45) if COMMON.match(code) else -2 if RARE.match(code) else 0), f, top[1]))
    out.sort(key=lambda t: (-t[0], min(t[1].codes.values())))
    return out[:n]


def _rows(f: Family, eyes: set[str], said: bool = True) -> list[Diagnosis]:
    """This disease for these eyes: one code for both when the list has one, else one for each."""
    def row(k, eye):
        code, name = f.codes[k]
        return Diagnosis(code=code, description=name, eye=k if k != "NA" else eye if SIDED.match(code) else "NA")
    both = "OU" if eyes == {"OD", "OS"} else next(iter(eyes), "NA")
    if both in f.codes:
        return [row(both, both)]
    if "NA" in f.codes:
        return [row("NA", both)]
    if eyes:
        return [row(e, e) for e in sorted(eyes) if e in f.codes]
    return [row(e, e) for e in ("OU", "OD", "OS") if e in f.codes]             # no eye was named: all of them, none is guessed


# ---- today's assessment ----
_OUT = re.compile(r"\b(?:no|none|without|not|den(?:y|ies|ied)|negative for|free of|rule[ds]? out|r/o|possibl[ey]|probabl[ey]|likely|suspected|questionabl[ey]|concern for|risk of|at risk for|(?<!family )history of|mother|father|brother|sister|parents?|aunt|uncle|grand\w+|son|daughter|family(?! history glaucoma)|"
                  r"h/o|versus|vs|instead of|allerg(?:y|ic) to|surgery for|refer\w*|return\w*|monitor for|watch for)\b.*", I)


def _names(words: list[str]) -> bool:
    """Is a disease named here?"""
    found = _best(words, 1)
    return bool(found and found[0][2] - PLACES)


def _parts(sentence: str) -> list[tuple[str, set[str]]]:
    """A sentence as (words, eyes) for each disease named in it: "moderate NPDR both eyes, with macular edema right eye" gives one text for each eye."""
    out: list[list[tuple[str, set[str]]]] = []
    spans = []
    for a, b in sr.clauses(sentence):
        cut = next((a + m.start() for m in re.finditer(r"\bwith\b", sentence[a:b], I) if (x := sr.sides(sentence[a:a + m.start()])) and (y := sr.sides(sentence[a + m.start():b])) and x != y), None)
        spans += [(a, cut), (cut, b)] if cut else [(a, b)]
    for a, b in spans:
        eyes, text = sr.sides(sentence[a:b]), _OUT.sub(" ", _official(sentence[a:b]))
        words = _tokens(_EYES.sub(" ", text))
        if not words and _OUT.search(sentence[a:b]):
            continue                                                     # "cataract left eye, not right"
        disease = _names(words)
        if out and (not disease or re.match(r"\W*(?:with|and with)\b", sentence[a:b], I)):
            out[-1].append((text, eyes))
        elif disease or words:
            out.append([(text, eyes)])
    parts = []
    for group in out:
        named = set().union(*(e for _, e in group))
        if named == {"OD", "OS"} and any(len(e) == 1 for _, e in group):
            per = {eye: " ".join(t for t, e in group if not e or eye in e) for eye in sorted(named)}
            for eye, t in per.items():
                if not _names(own := _tokens(t)):                         # "POAG right eye mild, left eye moderate": the disease was said once
                    has = {KIND[w] for w in own if w in KIND}
                    per[eye] = " ".join([w for w in _tokens(_EYES.sub(" ", group[0][0])) if KIND.get(w) not in has] + own)
            if set(_tokens(_EYES.sub(" ", per["OD"]))) != set(_tokens(_EYES.sub(" ", per["OS"]))):
                parts += [(t, {eye}) for eye, t in per.items()]
                continue
        parts.append((" ".join(t for t, _ in group), named))
    return parts


def for_assessment(text: str, n: int = 6) -> tuple[list[Diagnosis], int]:
    """The codes for what the assessment says, one for each thing it names, then the next best (another stage); and how many are of the first kind."""
    first, then, every, one = [], [], sr.sides(text), "type 1 diabetes" in _official(text)
    for a, b in sr.sentences(text[:3000]):
        for words, eyes in _parts(text[a:b]):
            order = left = _tokens(_EYES.sub(" ", words.replace("type 2", "type 1") if one else words))
            named = []
            for _ in range(4):
                found = _best(left, 4)
                if not found or not found[0][2] - PLACES:
                    break
                top, best, hit = found[0]
                named.append((min(map(order.index, hit)), _rows(best, eyes or every)))
                then += [r for score, f, _ in found[1:] if score > 0.55 * top for r in _rows(f, eyes or every)]
                gone = set().union(*(p for p in best.phrases if p & hit))
                left = [w for w in left if w not in gone]
            first += [r for _, rows in sorted(named, key=lambda x: x[0]) for r in rows]           # in the order they were said
    rows = list({r.code: r for r in [*first, *then]}.values())[:3 * n]
    if any(r.code[:4] in ("E10.", "E11.") and r.code[4] != "9" for r in first):
        rows = [r for r in rows if r.code not in ("E10.9", "E11.9")]                                # "without complications" beside an eye disease of diabetes
    no = {i["bound"]["code"] for i in diagnoses.issues(rows, text) if i["code"] in ("diagnosis_not_certain", "eye_mismatch")}
    rows = [r for r in rows if r.code not in no][:n]
    return rows, len({r.code for r in first} & {r.code for r in rows})


def for_words(q: str, assessment: str = "", n: int = 9) -> list[Diagnosis]:
    """What was typed: the beginning of a code, or words."""
    names = _list()[0]
    code = q.split(" ")[0] if (q := q.strip()) else ""                                             # "H25.11 cataract": the code decides
    if re.fullmatch(r"[A-Z]\d[0-9A-Z]?\.?[0-9A-Z]{0,4}", code, I):
        bare = code.upper().replace(".", "")
        return [Diagnosis(code=c, description=x, eye=eye_of(x)) for c, x in names.items() if c.replace(".", "").startswith(bare)][:n]
    text = _official(q)
    words = _tokens(_EYES.sub(" ", text))
    half = "" if text != q or not words else words[-1]
    eyes = sr.sides(q) or sr.sides(assessment)
    found = _best(words, n, half)
    rows = [r for score, f, _ in found if score > 0.4 * found[0][0] for r in _rows(f, eyes)]
    return list({r.code: r for r in rows}.values())[:n]


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field("", max_length=200)                       # what was typed; empty = the best matches for the assessment
    assessment: str = Field("", max_length=20000)


@app.post("/diagnosis-codes", dependencies=[Depends(auth.require_role("provider"))])
def diagnosis_codes(body: Ask) -> dict:
    """In the body, not in the address: an assessment must not stand in a server's log. Nothing is stored. named = how many of the first codes are
    what the assessment names; the rest are neighbours (another stage, another cause)."""
    if body.q.strip():
        codes = for_words(body.q, body.assessment)
        return {"codes": codes, "named": len(codes)}
    codes, named = for_assessment(body.assessment)
    return {"codes": codes, "named": named}


VISIT = {"92002": "Eye exam, new patient, focused", "92004": "Eye exam, new patient, full", "92012": "Eye exam, established patient, focused", "92014": "Eye exam, established patient, full",
         "99024": "Visit after surgery, no charge"} | {f"992{a}{k}": f"Office visit, {who} patient, level {k}" for a, who, ks in (("0", "new", "2345"), ("1", "established", "2345")) for k in ks}
TESTS = {"92134": "OCT retina", "92133": "OCT optic nerve", "92250": "Fundus photography"}


@app.get("/billing-codes", dependencies=[Depends(auth.require_role("provider"))])
def billing_codes() -> dict:
    r = coding.resource()
    row = lambda c, name: {"code": c, "description": name}                                         # noqa: E731
    return {"visit": [row(c, VISIT[c]) for c in r["visit_codes"] if c in VISIT], "procedures": [row(c, treatments.NAMES[c]) for c in r["lateral_procedures"] if c in treatments.NAMES],
            "tests": [row(c, n) for c, n in TESTS.items() if c in r["fees"]]}
