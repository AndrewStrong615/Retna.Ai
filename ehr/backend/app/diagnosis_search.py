"""ICD-10 codes by words: the best matches for what was typed, or for today's assessment, eye and stage included. Only offers: a code reaches the note
when the physician presses it, and is theirs from then on.

The list is the CDC's official one (coding_data/build_icd10.py), cut down to what an eye clinic uses. Its names are compared with the words after
WORDINGS has turned the way physicians speak into the way the list speaks ("wet AMD" -> "exudative age-related macular degeneration").
What the assessment denies or only suspects is not offered ("no retinopathy", "rule out carcinoma"), an eye it does not name is not guessed at,
and "unspecified eye" is found only by its code.

GET /billing-codes: what else can be put on the note by hand: the visit codes, procedures and tests the coding rules know, in this app's own plain words
(never the AMA's descriptions: those need a licence).
"""
import difflib
import functools
import math
import re

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import auth, coding, diagnoses, problem_list, treatments
from . import scribe_review as sr
from .main import app
from .scribe import ICD, Diagnosis

I = re.I
# How physicians say it -> the words of the official list. The first line that fits a word takes it (_official): put the longer wording first.
WORDINGS = [(re.compile(rf"\b(?:{a})(?!\w)", I), b) for a, b in (
    # kept as one word each, because "with" and "without" decide the code
    (r"(?:with(?:out| no)|w/o|no|without any|negative for|absence of) (?:\w+ ){0,2}?(?:diabetic macular o?edema|macular o?edema|[dc]me|csme|csdme|me|o?edema|cystoid macular o?edema)", " nome "),
    (r"irvine(?:[- ]?gass)?(?: syndrome)?|(?:cme|(?:cystoid )?macular o?edema)[^.;]{0,30}(?:after|following|post) (?:cataract|phaco)\w*(?: surgery| extraction)?|(?:after|following|post) (?:cataract (?:surgery|extraction)|phaco\w*)[^.;]{0,25}(?:cme|macular o?edema)", " cystoid macular edema following cataract surgery "),
    (r"cystoid macular o?edema|cme", " cystoid macular degeneration "),
    (r"center[- ]involv\w+", " "),
    (r"diabetic macular o?edema|dme", " type 2 diabetes unspecified diabetic retinopathy me "),
    (r"(?:clinically significant )?macular o?edema|csd?me|(?<=with )(?:me|o?edema)", " me "),
    # a disease that is only the name of a drop, a clinic or a visit
    (r"(?:glaucoma|dry eye|allergy|retina|cornea|uveitis) (?:drops?|med\w*|eval\w*|work-?up|specialist|clinic|service|screening|consult\w*)", " "),
    (r"end[- ]?stage", " severe "),
    # diabetes
    (r"diabetic cataracts?", " type 2 diabetes with diabetic cataract "),
    (r"proliferative dr(?=[ ,;]|$)", " type 2 diabetes proliferative diabetic retinopathy "),
    (r"(?:(?<=mild )|(?<=moderate )|(?<=severe ))(?:dr(?=[ ,;.]|$)|diabetic retinopathy)", " type 2 diabetes nonproliferative diabetic retinopathy "),
    (r"n\.?p\.?d\.?r|background (?:diabetic )?retinopathy|bdr|non-?\s?proliferative (?:diabetic )?retinopathy|non-?\s?proliferative dr", " type 2 diabetes nonproliferative diabetic retinopathy "),
    (r"(?:quiescent|regressed|inactive|stable|quiet) (?:p\.?d\.?r|proliferative (?:diabetic )?retinopathy)", " type 2 diabetes stable proliferative diabetic retinopathy "),
    (r"p\.?d\.?r|(?<!non)(?<!non-)(?<!non )proliferative (?:diabetic )?retinopathy", " type 2 diabetes proliferative diabetic retinopathy "),
    (r"non-?\s?proliferative", " nonproliferative "),
    (r"mac-?\s?tel\w*(?: type \d)?|(?:macular|retinal|juxtafoveal) telangiect\w+(?: type \d)?", " retinal telangiectasis "), (r"neurofibromatosis(?: type (?:1|one|i))?|nf1", " neurofibromatosis type 1 "),
    (r"(?:diabet\w+|dm)(?: mellitus)?,? type (?:1|one|i)|(?:type (?:1|one|i)|juvenile)(?:[- ]onset)?(?: diabet\w+| dm)|type (?:1|one|i)(?= (?:with )?(?:n?pdr|dme)\b)|t1dm|dm1|iddm", " type 1 diabetes "),
    (r"(?:diabet\w+|dm)(?: mellitus)?,? type (?:2|two|ii)|(?:type (?:2|two|ii))(?: diabet\w+| dm)|t2dm|dm ?2|niddm", " type 2 diabetes "),
    (r"(?<!type 1 )(?<!type 2 )(?:diabetes(?: mellitus)?|dm|diabetic)", " type 2 diabetes "),
    (r"a1c", " "),
    # macula
    (r"myopic cnvm?|cnvm?\b[^.;]{0,25}\b(?:myopic|degenerative|pathological) (?:degeneration|myopia)|(?:myopic degeneration|(?:patholog\w+|degenerative) myopia)[^.;]{0,25}\bcnvm?", " degenerative myopia with choroidal neovascularization "),
    (r"(?:optic )?(?:disc|nerve|nerve head) drusen|drusen of (?:the )?(?:optic )?(?:disc|nerve)", " drusen optic disc "),
    (r"(?:wet|neovascular|exudative)[- ](?:type )?(?:amd|armd|age[- ]related macular degeneration|macular degeneration|macular)(?: degeneration)?|n[- ]?amd|wamd|(?:amd|armd|macular degeneration)[ ,]*(?:\(?wet\)?|with (?:active )?(?:cnvm?|choroidal neovascular\w+))|cnvm?", " exudative age-related macular degeneration "),
    (r"advanced (?:dry|atrophic|non-?\s?exudative) (?:amd|armd|(?:age[- ]related )?macular degeneration)", " nonexudative age-related macular degeneration advanced atrophic "), (r"(?:sub)?foveal(?: involvement)?(?! spar)", " subfoveal involvement "),
    (r"(?:dry|non-?\s?exudative|non-?neovascular|atrophic)[- ](?:type )?(?:amd|armd|age[- ]related macular degeneration|macular degeneration|macular)(?: degeneration)?|damd|(?:amd|armd|macular degeneration)[ ,]*\(?dry\)?", " nonexudative age-related macular degeneration "),
    (r"(?:sub)?foveal (?:geographic atrophy|ga)|(?:geographic atrophy|ga)[\w ,]{0,22}?(?<!no )(?<!non)(?<!non )(?<!not )(?<!without )(?:\b(?:sub)?foveal(?! spar)|(?:through|involving) (?:the )?fovea|center[- ]involv\w+)", " nonexudative age-related macular degeneration advanced atrophic subfoveal involvement "),
    (r"geographic atrophy|\bga\b", " nonexudative age-related macular degeneration advanced atrophic "),
    (r"(?:(?<=early )|(?<=intermediate ))(?:amd|armd|(?:age[- ]related )?macular degeneration)", " nonexudative age-related macular degeneration "),
    (r"(?<!related )(?<!cystoid )(?:amd|armd|macular degeneration)", " unspecified age-related macular degeneration "),
    (r"(?:macular )?drusen", " drusen degenerative macula "),
    (r"epiretinal(?: (?:membrane|fibrosis))?|erm|macular pucker|cellophane\w*|puckering", " puckering macula "),
    (r"(?:full[- ]thickness )?macular hole|ftmh|lamellar hole|pseudohole", " macular cyst hole pseudohole "),
    (r"csc?r|central serous\w*(?: chorio\w+| retino\w+)*", " central serous chorioretinopathy "),
    (r"vitreo-?macular (?:traction|adhesion)|vmt|vma", " vitreomacular adhesion "),
    (r"(?:hydroxychloroquine|plaquenil|hcq) (?:tox\w+|retinopathy|maculopathy)", " toxic maculopathy "),
    (r"(?:(?:on|taking|uses?|long[- ]term|high[- ]risk) )?(?:hydroxychloroquine|plaquenil|hcq|high[- ]risk med\w*)", " long term drug therapy other "),
    (r"contusion of (?:the )?(?:globe|eyeball)|globe contusion", " contusion eyeball orbital tissues "), (r"(?:benign )?(?:essential )?blepharospasm", " blepharospasm "), (r"commotio(?: retinae)?|berlin'?s edema", " other injuries eye orbit "), (r"(?:ruptured|open) globe|globe rupture", " ocular laceration rupture prolapse loss intraocular tissue "),
    (r"(?:birdshot|serpiginous|multifocal|apmppe|acute retinal necrosis)(?: (?:chorio\w+|choroid\w+|retino\w+))?|arn", " other chorioretinal inflammation "), (r"leukocoria", " leucocoria "),
    (r"ped|(?:retinal )?pigment epitheli\w+ detachment", " serous detachment retinal pigment epithelium "), (r"best'?s?(?: vitelliform)? (?:disease|dystrophy)", " other dystrophies sensory retina "),
    # retina and vitreous
    (r"(?:retinal )?(?:arterial )?macroaneurysms?", " retinal micro-aneurysms "), (r"roth spots?|(?:valsalva|purtscher\w*|radiation) retinopathy", " retinal hemorrhage "),
    (r"chrpe|congenital hypertrophy of (?:the )?(?:rpe|retinal pigment epithelium)", " congenital malformation retina "), (r"(?:choroidal|uveal) melanoma", " malignant neoplasm choroid "), (r"(?:for |post |after |s/p )plaque|plaque (?:brachy\w+|radio\w+|therapy)|rust rings?", " "), (r"(?:iris|ciliary body) melanoma", " malignant neoplasm ciliary body "),
    (r"(?<!iris )(?<!conjunctival )(?<!lid )(?:choroidal )?n(?:e|ae)v(?:us|i)\b", " benign neoplasm choroid "), (r"iris n(?:e|ae)v(?:us|i)", " benign neoplasm ciliary body "), (r"retinoblastoma", " malignant neoplasm retina "), (r"choroidal h[a]?emangioma", " benign neoplasm choroid "),
    (r"ocular toxo\w*|toxo\w* (?:chorio)?retinitis(?: scar)?|toxo(?:plasmosis)?", " toxoplasma chorioretinitis "), (r"vkh|vogt[- ]koyanagi\S*(?: \w+)?", " vogt koyanagi syndrome "),
    (r"synchysis(?: scintillans)?", " crystalline deposits vitreous "), (r"intra-?\s?ocular foreign body|iofb", " penetrating wound foreign body eyeball "),
    (r"b\.?r\.?v\.?o|branch (?:retinal )?vein occlusion", " tributary branch retinal vein occlusion "),
    (r"c\.?r\.?v\.?o|central (?:retinal )?vein occlusion", " central retinal vein occlusion "),
    (r"b\.?r\.?a\.?o|branch (?:retinal )?artery occlusion", " retinal artery branch occlusion "),
    (r"c\.?r\.?a\.?o", " central retinal artery occlusion "),
    (r"p\.?v\.?d|posterior vitreous|(?:posterior )?vitreous (?:detach\w+|separation)|syneresis", " vitreous detachment "),
    (r"(?:vitreous )?floaters?", " vitreous floaters "),
    (r"vitreous (?:ha?em\w*|heme|bleed\w*)|vh", " vitreous hemorrhage "),
    (r"asteroid hyalosis", " crystalline deposits vitreous "),
    (r"horseshoe (?:retinal )?(?:tear|break)|hst|retinal tear|flap tear", " horseshoe tear retina "),
    (r"(?:(?:atrophic|operculated|round) )+(?:retinal )?holes?|retinal holes?", " round hole retina "),
    (r"traction(?:al)? (?:rd|(?:retinal )?detachment)|trd", " traction detachment retina "),
    (r"rrd|(?:rhegmatogenous |mac(?:ula)?[- ](?:on|off) )?(?:rd|retinal detachment)", " retinal detachment retinal break "),
    (r"lattice(?: degeneration)?", " lattice degeneration retina "),
    (r"retinitis pigmentosa|rp", " pigmentary retinal dystrophy retinitis pigmentosa "),
    (r"cotton wool spots?|(?:sub|pre|intra)-?retinal h[a]?em\w*|retinal h[a]?emorrhages?", " retinal hemorrhage "),
    (r"choroidal n(?:e|ae)v(?:us|i)", " benign neoplasm choroid "),
    (r"hypertensive retinopathy", " hypertensive retinopathy "),
    # an operation is no disease of its own
    (r"(?<!after )(?<!s/p )(?<!following )(?<!post )cataract (?:surgery|extraction|removal)(?=[^.;]*\b(?:next|soon|plan\w*|schedul\w*|ready|upcoming|tomorrow|discuss\w*|recommend\w*|when|interested|wishes|wants|elects|book\w*)\b)|(?:schedul\w*|ready|plan\w*|book\w*|proceed\w*|candidate) (?:for |with )?(?:the )?cataract (?:surgery|extraction|removal)", " age-related nuclear cataract "),
    (r"(?:scleral )?buckles?\b", " "), (r"glaucoma (?:drainage )?(?:device|implant|valve|tube)s?|tube shunts?", " "), (r"infected bleb|bleb infection|blebitis", " postprocedural blebitis "), (r"bleb leaks?|leaking bleb|leak(?:ing)? (?:from|at) (?:the )?bleb", " other postprocedural complications eye adnexa "), (r"\bblebs?\b", " "),
    # glaucoma
    (r"physiologic\w* cupping", " "),
    (r"(?:possible|probable|suspected|questionable|rule out|r/o|likely) (?:[\w-]+ ){0,3}?glaucoma|glaucoma suspects?|suspects? for glaucoma|suspicious (?:optic )?(?:nerves?|discs?|cups?|cupping)|large (?:c/d|cups?|cup[- ]to[- ]disc)(?: ratio)?|(?:optic )?(?:disc|nerve) cupping|cupping", " glaucoma suspect "),
    (r"p\.?o\.?a\.?g|c\.?o\.?a\.?g|(?:primary |chronic )?open[- ]angle glaucoma", " primary open-angle glaucoma "),
    (r"ntg|ltg|(?:normal|low)[- ]tension glaucoma", " low-tension glaucoma "),
    (r"(?:pseudoexfoliati\w+|pxf|pxe?|exfoliati\w+)(?: syndrome)?(?= glaucoma)|pxfg|pxg|pxeg", " capsular glaucoma pseudoexfoliation lens "),
    (r"pseudoexfoliation(?: syndrome)?|pxf|pex", " pseudoexfoliation lens capsule "),
    (r"pigmentary glaucoma", " pigmentary glaucoma "), (r"pds|pigment(?:ary)? dispersion(?: syndrome)?", " degeneration iris pigmentary "),
    (r"nvg|neovascular glaucoma", " neovascular secondary angle closure glaucoma "), (r"uveitic glaucoma|glaucoma (?:from|due to|secondary to) (?:uveitis|iritis)", " glaucoma secondary eye inflammation "),
    (r"(?:angle[- ]recession|traumatic) glaucoma", " glaucoma secondary eye trauma "), (r"(?:lens[- ]induced|phacolytic|phacomorphic|ghost cell) glaucoma", " glaucoma secondary other eye disorders "), (r"plateau iris(?: \w+)?", " plateau iris syndrome "),
    (r"acute (?:primary )?angle[- ]closure(?: glaucoma)?|aacg", " acute angle-closure glaucoma "),
    (r"(?:primary |chronic )?angle[- ]closure glaucoma|p?c?acg", " chronic angle-closure glaucoma "),
    (r"narrow angles?|angle[- ]closure suspect|pacs|occludable angles?", " anatomical narrow angle "),
    (r"oht|ocular hypertension|high (?:eye )?pressures?|elevated (?:iop|pressures?)", " ocular hypertension "),
    (r"(?:steroid|drug)[- ](?:induced|related) glaucoma", " glaucoma secondary drugs "),
    (r"steroid[- ](?:respon\w+|induced (?:high |elevated )?(?:pressure|iop|ocular hypertension))", " steroid responder "),
    # lens
    (r"(?:retained )?lens (?:fragments?|material)[^.;]*", " cataract lens fragments eye following cataract surgery "),
    (r"(?:dislocated|subluxed|displaced|malpositioned|decentered) (?:iol|intra-?ocular lens(?: implant)?)|iol (?:dislocat|sublux|displace|decent)\w+", " displacement intraocular lens "),
    (r"secondary (?:iol|intra-?ocular lens)(?: implant\w*)?", " "),
    (r"congenital cataracts?", " congenital cataract "), (r"(?:steroid|drug)[- ]induced (?:\w+ )?cataracts?", " drug-induced cataract "),
    (r"(?:day|week|month|year)s?(?: \w+)? (?:after|out from|from|post|s/p|status post) (?:uncomplicated )?(?:cataract (?:surgery|extraction)|phaco\w*|ce/?iol)|(?:s/p|status post|after|following|post[- ]?op\w*|previous|prior)(?: \w+){0,5}? (?:cataract (?:surgery|extraction)|phaco\w*|ce/?iol)|pseudophak\w+|p?c?iol\b|intraocular lens(?: implant)?", " presence pseudophakia intraocular lens "),
    (r"after[- ]cataract|p\.?c\.?o|(?:posterior )?capsul\w+ (?:opaci\w+|haze|fibrosis)|secondary (?:membrane|cataract)", " other secondary cataract "),
    (r"psc(?: cataracts?)?|(?:posterior )?subcapsular cataracts?", " posterior subcapsular polar age-related cataract "),
    (r"cortical(?: \w+)?(?: cataracts?| spok\w+| changes)", " cortical age-related cataract "),
    (r"combined (?:forms? of )?(?:age[- ]related )?cataracts?|mixed cataracts?", " combined forms age-related cataract "),
    (r"(?:nuclear(?: scler\w+)?|nsc?|nuclear sclerotic)(?: (?:age[- ]related )?cataracts?)?", " age-related nuclear cataract "),
    (r"aphaki\w+", " aphakia "),
    (r"traumatic cataract", " unspecified traumatic cataract "),
    (r"cataract (?:surgery|extraction|removal)", " "),
    (r"(?:hyper)?\bmature cataracts?|white cataracts?", " other age-related cataract "),
    (r"(?:(?:senile|visually significant|significant|early|mild|immature|age[- ]related) )?cataracts?(?! surgery)", " age-related nuclear cataract "),
    # surface, lids, tear film
    (r"dry eyes?(?: (?:disease|syndrome))?|d\.?e\.?[ds]|kcs|keratoconjunctivitis sicca|aqueous deficien\w+|evaporative(?: dry eyes?)?|sicca", " dry eye syndrome "),
    (r"m\.?g\.?d|meibomian(?: gland)?(?: (?:dysfunction|disease))?|meibomitis", " meibomian gland dysfunction upper-and-lower "),
    (r"(?:seborrh?eic|squamous|scurf) blepharitis", " squamous blepharitis upper-and-lower "), (r"bleph(?:aritis)?", " blepharitis upper-and-lower "),
    (r"external hordeolum", " hordeolum externum "), (r"internal hordeolum", " hordeolum internum "), (r"hordeol\w+(?! (?:internum|externum))", " hordeolum externum "),
    (r"(?:bcc|basal cell(?: carcinoma| ca)?)", " basal cell carcinoma skin eyelid "), (r"(?:squamous cell(?: carcinoma| ca)?)", " squamous cell carcinoma skin eyelid "), (r"sebaceous (?:cell |gland )?(?:carcinoma|ca)\b", " sebaceous cell carcinoma skin eyelid "),
    (r"floppy (?:eye)?lids?(?: syndrome)?", " "), (r"periorbital (?:h[a]?ematoma|contusion|ecchymosis|bruis\w+)|black eye|(?:eye)?lid (?:hematoma|contusion)", " contusion eyelid periocular area "),
    (r"pre-?septal cellulitis|periorbital cellulitis|(?:eye)?lid cellulitis", " periorbital cellulitis "), (r"(?:eye)?lid myokymia|(?:eye)?lid twitch\w*", " facial myokymia "), (r"hemi-?facial spasm", " clonic hemifacial spasm "),
    (r"punctal stenosis|stenotic puncta", " stenosis lacrimal punctum "), (r"chemosis", " conjunctival edema "), (r"proptosis|exophthalmos", " unspecified exophthalmos "),
    (r"conjunctival n(?:e|ae)v(?:us|i)|conjunctival papilloma", " benign neoplasm conjunctiva "), (r"(?:benign )?(?:eye)?lid (?:papilloma|hidradenoma)|(?:papilloma|hidradenoma) of (?:the )?(?:eye)?lid", " other benign neoplasm skin eyelid "), (r"(?:eye)?lid cysts?", " cysts eyelid "), (r"ossn|conjunctival (?:intraepithelial neoplasia|cin)", " carcinoma in situ eye "),
    (r"(?:orbital pseudotumou?r|idiopathic orbital inflammat\w+|iois)", " granuloma orbit "),
    (r"sty\b|stye", " hordeolum externum "), (r"chalazi\w+", " chalazion "),
    (r"(?:suspicious |\w+ )?(?:eye)?lid (?:lesion|mass|growth|tumou?r)|(?:lesion|mass|growth)(?: \w+){0,2} (?:eye)?lid", " neoplasm unspecified behavior bone soft tissue skin "),
    (r"lids?\b", " eyelid "),
    (r"(?:seasonal |perennial )?(?:allergic|atopic) conjunctivitis|(?:ocular|eye) allerg(?:y|ies)", " acute atopic conjunctivitis "),
    (r"(?:viral|adenoviral) conjunctivitis", " viral conjunctivitis "), (r"ekc|epidemic keratoconjunctivitis", " keratoconjunctivitis due adenovirus "),
    (r"bacterial conjunctivitis|(?:muco)?purulent conjunctivitis", " other mucopurulent conjunctivitis "),
    (r"pink ?eye|conjunctivitis\b", " conjunctivitis "), (r"red eyes?|(?:eye|ocular) redness|conjunctival (?:injection|hyperemia)", " conjunctival hyperemia "),
    (r"contact lens(?:es)? (?:fit\w*|exam\w*|check\w*|refill\w*|eval\w*)", " fitting adjustment spectacles contact lenses "),
    (r"gpc|giant papillary conjunctivitis", " giant papillary conjunctivitis "),
    (r"sub-?\s?conj\w*\.? (?:ha?em\w*|heme|bleed\w*)|sch", " conjunctival hemorrhage "),
    (r"conjunctivochalasis", " conjunctivochalasis "), (r"pinguecula\w*", " pinguecula "), (r"pterygi\w+", " pterygium "),
    (r"droop\w* (?:upper )?(?:eye)?lids?|ptosis", " ptosis eyelid "),
    (r"dermatochalasis|(?:excess|redundant|baggy) (?:\w+ )?(?:skin|lids?|eyelids?)", " dermatochalasis eyelid "),
    (r"tearing|watery eyes?|epiphora", " epiphora "),
    (r"(?:congenital|neonatal|infant\w*) (?:nldo|naso-?lacrimal (?:duct )?obstruction)", " neonatal obstruction nasolacrimal duct "), (r"nldo|naso-?lacrimal (?:duct )?obstruction|(?:blocked|obstructed) tear ducts?", " stenosis insufficiency nasolacrimal duct acquired "),
    (r"trichiasis|ingrown lashes|misdirected lashes", " trichiasis eyelid "),
    # cornea
    (r"(?:conjunctival) (?:foreign body|fb)", " foreign body conjunctival sac "), (r"corneal? lacerations?", " ocular laceration without prolapse "), (r"conjunctival lacerations?", " injury conjunctiva corneal abrasion "),
    (r"salzmann'?s?(?: nodul\w+)?(?: degeneration)?", " nodular corneal degeneration "), (r"reis[- ]?buckler\S*(?: \w+)?", " other hereditary corneal dystrophies "),
    (r"acanthamoeba keratitis", " keratoconjunctivitis due acanthamoeba "), (r"marginal (?:keratitis|ulcer|infiltrates?)|peripheral infiltrates?", " marginal corneal ulcer "), (r"fungal (?:keratitis|ulcer)|mycotic (?:keratitis|ulcer)", " mycotic corneal ulcer "),
    (r"central (?:corneal )?ulcer", " central corneal ulcer "), (r"(?:pellucid|terrien'?s?) marginal degeneration", " peripheral corneal degeneration "),
    (r"(?:corneal|chemical|alkali|acid)(?: eye)? burns?", " burn cornea conjunctival sac "), (r"(?:uv|ultraviolet|welder'?s) (?:keratitis|burn|flash)|photokeratitis", " photokeratitis "), (r"thygeson'?s?(?: \w+)? keratitis", " other superficial keratitis without conjunctivitis "),
    (r"corneal? abrasions?|abrasion(?: of (?:the )?cornea)?", " injury conjunctiva corneal abrasion "),
    (r"(?:superficial )?(?:corneal? )?(?:foreign bod(?:y|ies)|fb)(?: (?:in|of|on) (?:the )?cornea)?", " foreign body cornea "),
    (r"(?:corneal?|bacterial|infectious|microbial) (?:ulcers?|keratitis)|ulcerative keratitis", " corneal ulcer "),
    (r"rce|recurrent (?:corneal )?erosions?", " recurrent erosion cornea "),
    (r"spk|pek?|punctate (?:epithelial |corneal )?(?:keratitis|erosions?|staining)|superficial punctate \w+", " punctate keratitis "),
    (r"(?:hsv|herpes(?: simplex)?|herpetic|dendritic) (?:epithelial |stromal |disciform )?(?:keratitis|ulcer|dendrite)", " herpesviral keratitis "),
    (r"(?:hsv|herpes simplex|herpetic) (?:anterior )?(?:uveitis|iritis|iridocyclitis)", " herpesviral iridocyclitis "), (r"herpes simplex|hsv", " herpesviral ocular disease "),
    (r"(?:herpes )?(?:zoster|shingles) keratitis", " zoster keratitis "), (r"(?:herpes )?(?:zoster|shingles) (?:iritis|uveitis|iridocyclitis)", " zoster iridocyclitis "),
    (r"hzo|herpes zoster ophthalmicus|(?:zoster|shingles)(?: \w+)*", " zoster ocular disease "),
    (r"fuchs'? hetero\w+(?: \w+)?|fhi", " fuchs heterochromic cyclitis "),
    (r"fuchs'?\w*(?: (?:endothelial |corneal )?(?:corneal )?dystrophy)?|guttata\w*|endothelial dystrophy", " endothelial corneal dystrophy "),
    (r"ebmd|abmd|map[- ]dot\w*(?:[- ]fingerprint)?(?: dystrophy)?|(?:anterior|epithelial) basement membrane dystrophy", " epithelial juvenile corneal dystrophy "),
    (r"(?:atrophic )?macular scars?", " macula scars posterior pole "), (r"corneal scars?", " corneal scar opacity "), (r"(?:pseudophakic |aphakic )?bullous keratopathy", " bullous keratopathy "), (r"corneal o?edema", " corneal edema "),
    (r"(?:failed|failing|rejected) (?:pkp?|dmek|dsaek|corneal (?:transplant|graft))|(?:corneal )?graft failure", " corneal transplant failure "), (r"(?:corneal )?graft rejection", " corneal transplant rejection "), (r"corneal transplant|pkp?|dmek|dsaek", " corneal transplant status "),
    (r"stargardt\S*(?: \w+)?|macular dystrophy", " other dystrophies primarily involving sensory retina "),
    # inflammation
    (r"endophthalmitis", " unspecified purulent endophthalmitis "),
    (r"traumatic (?:iritis|uveitis|iridocyclitis)", " primary acute iridocyclitis "), (r"choroidal (?:effusion|detachment)s?", " unspecified choroidal detachment "), (r"pars planitis|intermediate uveitis", " posterior cyclitis "),
    (r"(?:acute )?recurrent (?:acute )?(?:anterior uveitis|iritis|iridocyclitis)|(?:acute )?(?:anterior uveitis|iritis|iridocyclitis)[^.;]*\brecurrent", " recurrent acute iridocyclitis "),
    (r"chronic (?:anterior uveitis|iritis|iridocyclitis|uveitis)", " chronic iridocyclitis "),
    (r"(?:acute )?(?:anterior uveitis|iritis|iridocyclitis)", " primary acute iridocyclitis "),
    (r"posterior uveitis|chorioretinitis", " chorioretinal inflammation "),
    (r"uveitis", " iridocyclitis unspecified acute "),
    (r"optic neuritis", " optic neuritis "), (r"adie'?s?(?: tonic)?(?: pupil| syndrome)?|tonic pupils?", " tonic pupil "), (r"sj(?:o|ö)gren'?s?(?: \w+)?", " sjögren syndrome keratoconjunctivitis "), (r"compressive optic neuropathy", " other disorders optic nerve "), (r"traumatic optic neuropathy", " injury optic nerve "), (r"pseudo-?papill?o?edema", " pseudopapilledema optic disc "), (r"(?:optic )?(?:disc|nerve) pit|morning glory(?: disc)?", " coloboma optic disc "),
    (r"homonymous (?:hemianop\w+|quadrant\w+)", " homonymous bilateral field defects "), (r"(?:bi-?temporal|heteronymous) hemianop\w+", " heteronymous bilateral field defects "), (r"\bino\b|internuclear ophthalmopleg\w+", " internuclear ophthalmoplegia "), (r"n?a?-?a?ion\b|ischemic optic neuropathy", " ischemic optic neuropathy "),
    (r"(?:optic )?disc (?:o?edema|swelling)|papill?o?edema", " papilledema "),
    (r"iih|pseudotumou?r(?: cerebri)?|idiopathic intracranial hypertension", " benign intracranial hypertension "),
    (r"giant cell arteritis|temporal arteritis|gca", " giant cell arteritis "),
    # refraction, motility, symptoms
    (r"myopic degeneration|patholog\w+ myopia|degenerative myopia", " degenerative myopia "),
    (r"near-?\s?sighted\w*|myopi\w+|short-?\s?sighted\w*", " myopia "), (r"far-?\s?sighted\w*|hyperopi\w+|hypermetropi\w+", " hypermetropia "),
    (r"computer (?:eye strain|vision syndrome)|eye ?strain|asthenopi\w+", " unspecified subjective visual disturbances "), (r"rop|retinopathy of prematurity", " retinopathy of prematurity "), 
    (r"congenital esotropia|infantile esotropia", " unspecified esotropia "), (r"congenital(?= (?:cn|cranial|third|fourth|sixth|3rd|4th|6th))", " "),
    (r"astigmati\w+", " regular astigmatism "), (r"presbyopi\w+", " presbyopia "),
    (r"lazy eye|amblyopi\w+", " amblyopia "), (r"(?:(?:binocular|monocular|vertical|horizontal|intermittent) ){0,2}(?:double vision|sees? double|diplopia)", " diplopia "),
    (r"ocular migraine|visual aura|visual migraine|(?:migraine|scintillating) (?:aura|scotoma)", " migraine aura "),
    (r"(?:sixth|6th|cn ?6|cn ?vi|cranial nerve (?:6|vi)|abducens)(?: nerve)? palsy", " sixth abducent nerve palsy "), (r"(?:fourth|4th|cn ?4|cn ?iv|cranial nerve (?:4|iv)|trochlear)(?: nerve)? palsy|superior oblique palsy", " fourth trochlear nerve palsy "),
    (r"(?:third|3rd|cn ?3|cn ?iii|cranial nerve (?:3|iii)|oculomotor)(?: nerve)? palsy", " third oculomotor nerve palsy "), (r"bell'?s palsy", " bell palsy "),
    (r"(?:thyroid|graves'?)(?: (?:eye disease|orbitopathy|ophthalmopathy|disease))?|\bted\b", " thyroid orbitopathy "),
    (r"(?:poor|decreased) (?:vision|va)|blurr(?:y|ed)(?: (?:vision|va))?", " other visual disturbances blurred vision "), (r"flashes(?: of light)?|photopsias?", " other subjective visual disturbances "),
    (r"(?:normal|healthy|unremarkable|routine|comprehensive|annual) (?:\w+ )?(?:eye )?exam\w*", " encounter examination eyes vision "),
    (r"(?:family history(?: of)?|fam(?:ily)? hx(?: of)?|fhx?(?: of)?) glaucoma", " family history glaucoma "), (r"(?:high blood pressure|htn|(?:systemic |essential |arterial )?hypertension)", " essential primary hypertension "),
    (r"(?:ocular |acne )?rosacea", " other rosacea "),
    (r"keratoconus|kcn", " keratoconus "),
)]
FREE = set("""of with and other to for in the or due a on an as not s eye eyes unspecified specified type disease disorder disorders stage encounter initial mellitus without
    side category elsewhere classified following part parts body involving involvement procedure term current area periocular including its passage passages closed""".split())
# Says which of a family's codes it is, never which disease: alone these words find nothing.
KIND = {"mild": "stage", "moderate": "stage", "severe": "stage", "indeterminate": "stage", "early": "dry", "intermediate": "dry", "advanced": "dry", "active": "act", "inactive": "act",
        "me": "me", "nome": "me", "stable": "st", "unstable": "st", "acute": "ac", "chronic": "ac", "recurrent": "ac", "subacute": "ac", "upper": "lid", "lower": "lid", "upper-and-lower": "lid",
        "low": "risk", "high": "risk", "1": "n", "2": "n", "3": "n", "4": "n", "5": "n", "bilateral": "x", "primary": "p", "secondary": "p", "subsequent": "enc", "sequela": "enc", "central": "c",
        "peripheral": "c", "eyelid": "where", "total": "c", "partial": "c"}
SAME = {"upperlower": "upper-and-lower", "retina": "retinal", "corneal": "cornea", "macular": "macula", "eyelids": "eyelid", "lid": "eyelid", "lids": "eyelid", "vitreal": "vitreous", "oedema": "edema", "sclerotic": "sclerosis",
        "diabetic": "diabetes", "quiet": "inactive", "regressed": "inactive", "involuted": "inactive", "glaucomatous": "glaucoma", "conjunctival": "conjunctiva",
        "vision": "visual", "opacities": "opacity", "haemorrhage": "hemorrhage", "bleeding": "hemorrhage", "atrophic": "atrophy", "accommodative": "accommodation", "ulcers": "ulcer", "cataracts": "cataract"}
# seen every day: the first of several equally good matches
COMMON = re.compile(r"H25\.1|H40\.(?:11|01)|H35\.3[1237]|H04\.12|H43\.81|H52\.[1-4]|H26\.49|Z96\.1|E11\.[39]|H01\.00|H02\.88|H10\.1|H16\.0[01]|H20\.01|H02\.40|H34\.8|H33\.(?:00|31)|H18\.6|H11\.15|H53\.8|Z01\.00")
SIDED = re.compile(r"[HCDSTQ]|Z9[0-9]")             # an eye can be noted beside these; never beside diabetes or a drug taken
UNSAID = re.compile(r"\bunspecified (?:eye|eyelid|lacrimal gland|orbit|side|choroid|cornea|nasolacrimal duct)\b", I)
_EYES = re.compile(r"\b(?:right|left|bilateral|both|od|os|ou)\b(?: eyes?\b)?|\b(?:each|unspecified) eye\b", I)
# What a name says that nobody dictates: it must not count against the code. "macular edema" with or without is kept as one word each (me, nome).
_UNSPOKEN = ((re.compile(r"\b(with|without) macular edema\b", I), lambda m: " me " if m[1].lower() == "with" else " nome "), (re.compile(r"\b(early|intermediate|advanced atrophic) dry stage\b", I), r"\1"),
             (re.compile(r"with active choroidal neovascularization", I), "active"), (re.compile(r"with inactive choroidal neovascularization.*", I), "inactive"),
             (re.compile(r"\b(?:without|not)(?: (?!right\b|left\b|bilateral\b|upper\b|lower\b)[^ ,]+)+", I), " "))
# another cause than the usual one: never before the usual one
RARE = re.compile(r"E(?:08|09|13)|H34\.82|H40\.[356]|H42|H54\.|H59|T85|T86|H36|H44\.2")
# Where or how, not what: "cornea clear", "pressure normal" name no disease.
PLACES = frozenset("cornea retina retinal macula vitreous conjunctiva visual iris lens optic nerve orbit disc choroid pupil lacrimal gland tear normal congenital diffuse artery vein pressure bone skin eyeball body level grade scar trauma traumatic acquired absence essential benign juvenile ring surgery".split())
_LIDS = re.compile(r"\bupper and lower\s+eyelids?\b", I)


def _tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"upper-and-lower|[a-zà-ÿ]+|\d+", _LIDS.sub(" upper-and-lower eyelid ", text.lower())):
        out.append(SAME.get(w) or (w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w))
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
        self.phrases = [frozenset(w for w in p if w not in FREE and w not in KIND) for p in (words, *also)]
        self.phrases = [p for p in dict.fromkeys(self.phrases) if p]
        self.codes: dict[str, tuple[str, str]] = {}

    @property
    def code(self) -> str:
        return next(iter(self.codes.values()))[0]


@functools.cache
def _list() -> tuple[dict[str, str], list[Family], dict[str, list[Family]], dict[str, float]]:
    names, families = {}, {}
    for line in (coding.DIR / "icd10cm-2026-eye.tsv").read_text(encoding="utf-8").splitlines():
        code, name, also = line.split("\t")
        names[code] = name
        if UNSAID.search(name):
            continue
        words = _plain(name)
        key = (code[:3], *(w for w in _tokens(_EYES.sub(" ", name)) if w not in ("of", "side")))
        if key not in families:
            families[key] = Family(words, [_plain(a) for a in (re.sub(r"\([^)]*\)", " ", name), *(also.split("|") if also else []))])
        families[key].codes.setdefault(eye_of(name), (code, name))
    sided = {k for k, f in families.items() if len(f.codes) > 1}
    for k in [k for k, f in families.items() if "unspecified" in k and [*f.codes] == ["NA"]]:
        if any(tuple(w for i, w in enumerate(k) if i != j) in sided for j, x in enumerate(k) if x == "unspecified"):
            del families[k]                                                    # "Brow ptosis, unspecified" beside right, left and bilateral
    by, fams = {}, [f for f in families.values() if f.phrases]
    for f in fams:
        for w in frozenset().union(*f.phrases):
            by.setdefault(w, []).append(f)
    return names, fams, by, {w: math.log(1 + len(fams) / len(fs)) for w, fs in by.items()}


def eye_of(name: str) -> str:
    return coding.eye({"icd10": {"": name}}, {"code": ""})


def _best(words: list[str], n: int, half: str = "") -> list[tuple[float, "Family", frozenset]]:
    return _ranked(tuple(words), half)[:n]


@functools.lru_cache(512)
def _ranked(words: tuple[str, ...], half: str) -> list[tuple[float, Family, frozenset]]:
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
        score = top[0] + 1.2 * len(f.kinds & kinds) - sum(2.5 if KIND[k] == "enc" else 1.5 if KIND[k] in groups else 0.5 for k in f.kinds - kinds if k != "nome" or "me" in kinds) - 0.4 * len(kinds - f.kinds)
        score -= 0.5 * ("me" in f.kinds and "me" not in groups)                                   # macular edema is said when it is there
        code, name = next(iter(f.codes.values()))
        score += 0.1 * ("nspecified" in name)
        out.append((score + ((1.5 if more else 0.45) if COMMON.match(code) else -2 if RARE.match(code) and "secondary" not in f.kinds & kinds else 0), f, top[1]))
    return sorted(out, key=lambda t: (-t[0], min(t[1].codes.values())))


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
_OUT = re.compile(r"\b(?:no|none|without|not|den(?:y|ies|ied)|negative for|free of|rule[ds]? out|r/o|possibl[ey]|probabl[ey]|likely|suspected|suspicion|doubt\w*|questionabl[ey]|concern(?:ed)? (?:for|about)|worried about|risk of|at risk for|(?<!family )history of|"
                  r"mother|father|mom|mum|dad|brother|sister|siblings?|parents?|aunt|uncle|cousin|wife|husband|grand\w+|son|daughter|family(?! history glaucoma)|(?:fellow|other) eye had|previous(?:ly)?|"
                  r"h/o|versus|vs|instead of|allerg(?:y|ic) to|(?:had|prior|s/p|status post)(?: \w+){0,2} surgery for|return|returning|wait(?:ing)? (?:on|for|in)|hold off|defer\w*|monitor for|watch for)\b(?:(?!\b(?:now|currently|today)\b).)*", I)
# ... and what takes back the words before it
_GONE = re.compile(r"\b(?:(?:was|were|been) considered|ruled out|excluded|unlikely|doubtful|versus|not (?:found|seen|present|suspected|likely)|(?:has |have |now |is |completely |fully )*(?<!not )(?<!yet )(?<!nearly )(?<!almost )(?<!mostly )(?<!partially )(?<!partly )(?<!% )(?:resolved|healed|gone|(?:excised|removed|treated) (?:last (?:year|month)|(?:\w+ )?(?:years?|months?) ago|in (?:19|20)\d\d))(?! OD| OS| (?:in |on )?(?:the )?(?:right|left)))\b", I)
_EYE = r"(?:(?:right|left)(?: (?:eye|(?:upper|lower)(?: (?:eye)?lid)?))?|OD|OS)\b"
_SORRY = r"[\s,.;:-]*\b(?:oh |no,? )?(?:sorry|oops|correction|scratch that|no,? wait|excuse me|i meant?|actually|make that|no(?=,))\b[\s,.:;-]*"
_OTHER = re.compile(r"\b(?:(?:in |on )?(?:the |his |her |their )?(?:fellow|other|contralateral|opposite) (?:eye|side)|contralateral)\b(?! had\b)", I)
_LEVEL = r"(?:mild|moderate|severe|early|intermediate|advanced)\b"
SPOKEN = [(re.compile(a, f), b) for a, b, f in (                                   # the same words, written out
    (r"\b[RL]\s?[<>]\s?[RL]\b", "both eyes", 0), (r"\bR(?= [a-z])(?! eye)", "right", 0), (r"\bL(?= [a-z])(?! eye)", "left", 0), (r"\b(?:upper (?:and|&) lower|all (?:four|4)) (?:eye)?lids?\b", "upperlower eyelids", I),
    (rf"\bpatch\w*(?: of)?(?: the)? {_EYE}", " ", I), (rf",?\s*(?:worse|more|greater)(?: (?:in|on))?(?: the)? {_EYE}(?=[^.;]*\b(?:both eyes|bilateral|OU)\b)", " ", I),      # the eye treated, the eye that is only worse
    (r"\b([RL])([UL])L\b", lambda m: f"{'right' if m[1] in 'Rr' else 'left'} {'upper' if m[2] in 'Uu' else 'lower'} eyelid", I),
    (r"\bo\.\s?([dsu])\b\.?", lambda m: "O" + m[1].upper(), I), (r"\b(?:RE|R\.? eye)\b(?!:)", "right eye", 0), (r"\b(?:LE|L\.? eye)\b", "left eye", 0), (r"\b([rl])t\.?(?= (?:eye|upper|lower|lid))", lambda m: "right" if m[1] in "Rr" else "left", I),
    (r"\bmod\b\.?", "moderate", I), (r"\bsev\b\.?", "severe", I), (r"\badv\b\.?", "advanced", I), (r"\bw/(?=\s?[a-z])(?!o\b)\s?|\bw (?=(?:c?s?dme|me|cme|edema|macular)\b)", "with ", I), (r"\bvs\.", "versus", I),
    (r"(?:^|(?<=[\s(]))\?\s?(?=[a-z])", "possible ", I), (r"\b(?:family hx|fam\.? hx|fhx?)\b(?: of)?", "family history of", I),
    (r"(?:^|(?<=\s))(?:#\d+[.):]?|\(\d+\)|\d+\))\s*|(?:^|(?<=[\n.;:]))\s*\d+\.\s", ". ", 0),                      # "1) ... 2) ..."
    (r"\brefer\w*\b(?: back)?(?: (?:by|to|from)(?: (?:the |an? |dr\.? )?\w+)?)?(?: for\b)?", " ", I),
    (r"(?:with |and |, )?(?:macular edema|c?s?dme|cme|edema)(?: (?!not\b|nearly\b|almost\b|partially\b|mostly\b)\w+){0,2} resolved(?: on \w+)?", " ", I),
    (rf"[,;]?\s*\(?\b(?:not|rather than|instead of) (?:in )?(?:the )?{_EYE}\)?", " ", I), (rf",?(?: and| but)? none (?:in |on )?(?:the )?{_EYE}", " ", I))]
_EYE_AGAIN = re.compile(rf"\b({_EYE})([^.;]{{0,40}}?){_SORRY}((?:[\w'-]+ ){{0,5}}?)({_EYE}|both eyes|OU\b)", I)
_LEVEL_AGAIN = re.compile(rf"\b({_LEVEL})([^.;]{{0,40}}?){_SORRY}({_LEVEL})", I)
_TAKEN_BACK = re.compile(r"\b(?:resolved (?:in |on )?(?:the )?(?:OD|OS|right|left)|sorry|oops|correction|scratch that|no,? wait|excuse me|i meant?|make that|actually)\b", I)


_SEES = re.compile(r"\b(?:vision|acuity|visual\w*|see(?:s|ing)?|sight|read(?:s|ing)?|driv\w+|dark\w*|glare|halos?|starburst\w*|blur\w*|blind\w*|nyctalop\w*|stumbl\w*|bump\w*|trouble|difficult\w*|problems?)\b", I)


def _times(text: str) -> re.Pattern:
    """The words that only name a time in this assessment: "twice a day", "post-op day 1", "one drop at night". Where it speaks of seeing, "night" may be night blindness."""
    words = [w for w, means in (("days?", r"\bblind"), ("nights?", _SEES.pattern)) if not re.search(means, text, I)]
    return re.compile(rf"\b(?:{'|'.join(words)})\b" if words else r"(?!)", I)


def _spoken(text: str) -> str:
    """Short forms written out, and what was corrected in the same breath corrected ("cataract right eye, sorry, left eye")."""
    for rx, to in SPOKEN:
        text = rx.sub(to, text)
    while m := _OTHER.search(text):                                          # "wet AMD right eye. Fellow eye dry AMD"
        one = lambda t: [min(e) for x in re.finditer(sr.SIDE.pattern, t, I) if len(e := sr.sides(x[0])) == 1]       # noqa: E731
        eye = [*one(text[m.end():])[:1], *one(text[:m.start()])][-1:]                                     # the one named last before it, else the first after it
        text = text[:m.start()] + ({"OD": "left eye", "OS": "right eye"}[eye[0]] if eye else " ") + text[m.end():]
    if re.search(r"\b(?:wet|exudative|neovascular) (?:amd|armd|age|macular)|\bn[- ]?amd\b", text, I):          # "wet AMD, inactive CNV": one disease
        text = re.sub(r"\b((?:in)?active) (?:cnvm?\b|choroidal neovascular\w+)", r"\1", text, flags=I)

    def again(m):
        before = set(re.findall(r"\w+", text[:m.end(2)].lower())) | set("that should be its it s is the in i meant mean make on".split())
        return m[4] + m[2] if set(re.findall(r"\w+", m[3].lower())) <= before else m[0]
    return _LEVEL_AGAIN.sub(lambda m: m[0] if sr.sides(m[2]) else m[3] + m[2], _EYE_AGAIN.sub(again, text))       # "mild OD, actually severe OS" corrects nothing


def _names(words: list[str]) -> bool:
    """Is a disease named here?"""
    found = _best(words, 1)
    return bool(found and found[0][2] - PLACES)


def _known(words) -> set[str]:
    return {w for w in words if w in _list()[2] or w in KIND}


def _bare(text: str) -> list[str]:
    return _tokens(_EYES.sub(" ", text))


def _cuts(s: str) -> list[str]:
    """One text for each eye that has words of its own: "severe OD mild OS", "OD cataract OS PVD", "PVD right eye lattice left eye"."""
    at = [(m.start(), m.end(), frozenset(sr.sides(m[0]))) for m in re.finditer(sr.SIDE.pattern + r"(?: eyes?\b)?(?: (?:upper|lower) (?:eye)?lids?\b)?", s, I) if m[1].lower() != "ocular"]
    if len({e for *_, e in at}) < 2:
        return [s]
    by = _list()[2]
    says = lambda t: [w for w in _bare(_official(t)) if w in by or w in KIND and KIND[w] != "n"]                # noqa: E731
    head, gaps, tail = says(s[:at[0][0]]), [says(s[a[1]:b[0]]) for a, b in zip(at, at[1:])], says(s[at[-1][1]:])
    if head and not (tail and all(gaps) and {KIND.get(w) for w in tail} & {KIND.get(w) for w in gaps[-1]} - {None} and not any(map(_names, gaps))):
        cut = [a[1] for a, g in zip(at, gaps) if g]                                                         # the eye stands behind its words
    else:
        cut = [b[0] for b, g in zip(at[1:], gaps) if g]                                                     # ... or before them
        if len(at) == 2 and not head and not tail and (m := re.search(r"\bwith\b", s[at[0][1]:at[1][0]], I)):
            cut = [at[0][1] + m.start()]                                                                    # "left ptosis with cataract right eye"
        cut = [at[0][0], *cut] if head and cut else cut
    return [s[a:b] for a, b in zip([0, *cut], [*cut, len(s)])]


_DME = " type 2 diabetes unspecified diabetic retinopathy me "
_FINE = re.compile(r"\b(?:clear|normal|fine|healthy|unremarkable|okay|ok|good|quiet|open|wnl|unaffected|uninvolved|not (?:affected|involved))\b", I)


def _parts(text: str) -> list[tuple[str, set[str]]]:
    """The assessment as (words, eyes) for each disease named: "moderate NPDR both eyes, with macular edema right eye" gives one text for each eye."""
    every: list[list[tuple[str, set[str]]]] = []
    for sa, sb in sr.sentences(text):
        out: list[list[tuple[str, set[str]]]] = []
        for ca, cb in sr.clauses(text[sa:sb]):
            if m := _GONE.search(clause := text[sa:sb][ca:cb]):
                if out and not _bare(clause[:m.start()]) and re.search("resolved|healed|gone|excised|removed|treated", m[0], I):
                    out.pop()                                                # "corneal abrasion, resolved"
                continue
            for piece in _cuts(clause):
                eyes, said = sr.sides(piece), _OUT.sub(" ", _official(piece))
                words = _bare(said)
                if not words and _OUT.search(piece):
                    continue                                                 # "cataract left eye, not right"
                if _DME in said and {"mild", "moderate", "severe"} & set(words):                             # "NPDR both eyes, moderate left eye with DME"
                    words = _bare(said := said.replace(_DME, " me "))
                disease = _names(words)
                if not disease and len(eyes) == 1 and _FINE.search(piece) and not (words and {KIND.get(w) for w in words} & {"stage", "dry"}) and not (out and "exudative" in out[-1][0][0]):
                    continue                                                 # "cataract OD, OS clear"
                if not out and every and not disease and len(eyes) == 1 and eyes.isdisjoint(set().union(*(e for _, e in every[-1]))) and {KIND.get(w) for w in words} & {"stage", "dry"} & {KIND.get(w) for t, _ in every[-1] for w in _bare(t)}:
                    every[-1].append((said, eyes))                           # "POAG moderate right eye. Mild in the left."
                    continue
                own = disease and out and eyes and eyes != set().union(*(e for _, e in out[-1])) and _best(words, 1)[0][1].code[:6] not in {f.code[:6] for t, _ in out[-1] for _, f, _ in _best(_bare(t), 1)}
                if out and not own and (not disease or re.match(r"\W*(?:with|and with)\b", piece, I) or not any(_names(_bare(t)) for t, _ in out[-1])):
                    if not disease and len(eyes) == 2 and len(set().union(*(e for _, e in out[-1]))) == 1:     # "PDR OD, severe NPDR OS, with macular edema in both eyes"
                        for eye in eyes:
                            next((g for g in reversed(out) if any(eye in e for _, e in g)), out[-1]).append((said, {eye}))
                    else:
                        out[-1].append((said, eyes))
                elif disease or words:
                    out.append([(said, eyes)])
        every += out
    # "DME right eye" beside "moderate NPDR both eyes" is part of that code, not a diagnosis of its own
    dme = {"me", "nome"} | set(_bare(_DME))
    hosts = [g for g in every if re.search(r"proliferative|vein occlusion", " ".join(t for t, _ in g))]
    for g in [g for g in every if g not in hosts]:
        words, eyes = _known(_bare(" ".join(t for t, _ in g))) - {"cystoid", "macula", "degeneration"}, set().union(*(e for _, e in g))
        if words & {"me", "nome"} and words <= dme:
            left = set(eyes)
            for h in hosts:
                theirs = set().union(*(e for _, e in h))
                if here := (eyes & theirs if eyes and theirs else {"?"}):
                    h.append((" nome " if "nome" in words else " me ", set() if here == {"?"} else here))
                    if not theirs:
                        h[0] = (h[0][0], eyes)
                    left -= theirs or eyes
                    if not left:
                        every.remove(g)
                        break
    parts = []
    for group in every:
        if group in hosts:                                                   # "BRVO with CME"
            group = [(t.replace(" cystoid macular degeneration ", " me "), e) for t, e in group]
        if any("glaucoma" in t for t, _ in group):                           # its stages are mild, moderate, severe
            group = [(re.sub(r"\bearly\b", "mild", re.sub(r"\badvanced\b", "severe", t, flags=I), flags=I), e) for t, e in group]
        elif any("macular degeneration" in t for t, _ in group):             # ... and these early, intermediate, advanced
            group = [(re.sub(r"\bmild\b", "early", re.sub(r"\bmoderate\b", "intermediate", t, flags=I), flags=I), e) for t, e in group]
        named = set().union(*(e for _, e in group))
        if named == {"OD", "OS"} and any(len(e) == 1 for _, e in group):
            base = next((t for t, _ in group if _names(_bare(t))), group[0][0])
            per = {}
            for eye in sorted(named):
                own = [w for t, e in group if len(e) == 1 and eye in e for w in _bare(t)]
                has = {KIND[w] for w in own if w in KIND}                    # what was said of this eye alone goes before what was said of both
                shared = [w for t, e in group if len(e) != 1 for w in _bare(t) if KIND.get(w) not in has]
                per[eye] = shared + own
                if not _names(per[eye]):                                     # "POAG right eye mild, left eye moderate": the disease was said once
                    per[eye] = [w for w in _bare(base) if KIND.get(w) not in has] + per[eye]
            if _known(per["OD"]) != _known(per["OS"]):
                parts += [(" ".join(per[eye]), {eye}) for eye in per]
                continue
        parts.append((" ".join(t for t, _ in group), named))
    return parts


def for_assessment(text: str, n: int = 6) -> tuple[list[Diagnosis], int]:
    """The codes for what the assessment says, one for each thing it names, then the next best (another stage); and how many are of the first kind."""
    text = _spoken(text[:3000])
    times = _times(text)
    claimed: dict[Family, set[str]] = {}
    opened, then, every, one = [], [], sr.sides(text), "type 1 diabetes" in _official(text)
    for words, eyes in _parts(text):
        words = times.sub(" ", words)
        order = left = _bare(words.replace("type 2", "type 1") if one else words)
        if "me" in order and "retinopathy" not in order and any(w.startswith("diabet") for w in order):   # "diabetes with macular edema"
            order = left = [*order, *_bare("unspecified diabetic retinopathy")]
        if _known(order) == {"me"}:                                          # macular edema and no cause of it
            opened += [r for t in ("retinal edema", "cystoid macular degeneration") for _, f, _ in _best(_bare(t), 1) for r in _rows(f, eyes or every)]
        named = []
        for _ in range(4):
            found = _best(left, 4)
            if not found or not found[0][2] - PLACES:
                break
            top, best, hit = found[0]
            # what a code says and nobody said (macular edema, which lid, glaucoma beside pseudoexfoliation) is offered, not claimed
            sure = not ((best.kinds & {"me", "upper", "lower"} | best.phrases[0] & {"glaucoma", "proliferative"}) - set(order))
            if sure:
                named.append((min(map(order.index, hit)), best))
            else:
                opened += _rows(best, eyes or every)
            then += [r for score, f, _ in found[1:] if score > 0.55 * top for r in _rows(f, eyes or every)]
            gone = set().union(*(p for p in best.phrases if p & hit))
            left = [w for w in left if w not in gone]
        if "glaucoma" in order and "stage" in {KIND.get(w) for w in order} and named and named[0][1].code == "H40.9":      # which glaucoma was not said
            opened += [r for _, f, _ in _best([*order, "primary", "open", "angle"], 1) for r in _rows(f, eyes or every)]
        for _, f in sorted(named, key=lambda x: x[0]):                                              # in the order they were said
            claimed.setdefault(f, set()).update(eyes or every)
    first = [r for f, eyes in claimed.items() for r in _rows(f, eyes)]
    rows: dict[str, Diagnosis] = {}
    for r in [*first, *opened, *then]:
        had = rows.setdefault(r.code, r)
        if {had.eye, r.eye} == {"OD", "OS"}:                                                       # a code without an eye, said of each
            rows[r.code] = had.model_copy(update={"eye": "OU"})
    if any(r.code[:4] in ("E10.", "E11.") and r.code[4] != "9" for r in first):
        rows = {c: r for c, r in rows.items() if c not in ("E10.9", "E11.9")}                       # "without complications" beside an eye disease of diabetes
    if one:
        rows = {c: r for c, r in rows.items() if not c.startswith("E11.")}
    heard = re.sub(r"family history of [\w ]+?(?=[,.;]|$)", " ", text, flags=I)
    doubt = {i["bound"]["code"]: i["code"] for i in diagnoses.issues([*rows.values()][:4 * n], heard)}
    for f in [f for f, eyes in claimed.items() if len(eyes) == 2 and any(doubt.get(r.code) == "eye_mismatch" for r in _rows(f, eyes))]:
        ones = [*_rows(f, {"OD"}), *_rows(f, {"OS"})]                                               # said of one eye, it seems
        ones = [r for r in ones if r.code not in {i["bound"]["code"] for i in diagnoses.issues(ones, heard)}]
        rows = {**{r.code: r for r in ones}, **rows}
        first += ones if len(ones) == 1 else []
    sure = {r.code for r in first if doubt.get(r.code) not in ("diagnosis_not_certain", "eye_mismatch")}
    keep = [r for c, r in rows.items() if doubt.get(c) not in ("diagnosis_not_certain", "eye_mismatch") or doubt[c] == "eye_mismatch" and r in first]
    out = sorted(keep, key=lambda r: r.code not in sure)[:min(10, max(n, len(sure)))]
    return out, 0 if _TAKEN_BACK.search(text) else len(sure & {r.code for r in out})


@functools.cache
def _spelling() -> list[str]:
    """Every word the search knows, longer than four letters."""
    return sorted({w for w in re.findall(r"[a-z]{5,}", " ".join([*_list()[0].values(), *(rx.pattern for rx, _ in WORDINGS)]).lower())})


def _spelled(q: str) -> str:
    """A word nobody knows is read as the known word one or two letters away: "catarct", "pterigium"."""
    known = _spelling()
    fix = lambda m: m[0] if any(k.startswith(m[0].lower()) for k in known) or _official(m[0]) != m[0] else (difflib.get_close_matches(m[0].lower(), known, 1, 0.82) or [m[0]])[0]     # noqa: E731
    return re.sub(r"[a-z]{5,}", fix, q, flags=I)


def for_words(q: str, assessment: str = "", n: int = 9) -> list[Diagnosis]:
    """What was typed: the beginning of a code, or words."""
    names = _list()[0]
    code = q.split(" ")[0] if (q := q.strip()) else ""                                             # "H25.11 cataract": the code decides
    if re.fullmatch(r"[A-Z]\d[0-9A-Z]?\.?[0-9A-Z]{0,4}", code, I):
        bare = code.upper().replace(".", "")
        if found := [Diagnosis(code=c, description=x, eye=eye_of(x)) for c, x in names.items() if c.replace(".", "").startswith(bare)][:n]:
            said = {d.code: d.eye for d in for_assessment(assessment)[0]}                           # "Z96.1" names no eye; the assessment may
            return [d.model_copy(update={"eye": said.get(d.code, "NA")}) if d.eye == "NA" else d for d in found]
    text = _official(q := _spelled(_spoken(q)))
    words = _bare(text)
    half = "" if text != q or not words else words[-1]
    eyes = sr.sides(q) or sr.sides(_spoken(assessment[:3000]))
    found = _best(words, n, half)
    if half and not found:                                                                          # "epiret" begins a word only WORDINGS knows
        found = _best(_bare(_official(" ".join([*q.split()[:-1], next((k for k in _spelling() if k.startswith(half)), half)]))), n)
    rows = [r for score, f, _ in found if score > 0.4 * found[0][0] for r in _rows(f, eyes)]
    return list({r.code: r for r in rows}.values())[:n]


# ---- the patient's problem list: the stage that is known already ----
# a code that says no stage (or not which kind), and the codes on the list that say the same with it
_KINDS_OF = {"H40.9": re.compile(r"H40[1-6]"), "H35.30": re.compile(r"H353[12]"), "E11.319": re.compile(r"E113[2-5]"), "E11.311": re.compile(r"E113[2-5]"), "E10.319": re.compile(r"E103[2-5]"), "E10.311": re.compile(r"E103[2-5]")}
# The words today's assessment may say of that disease and still mean the stage on the list. A list of words that speak against it was walked past ("wet, with
# subretinal fluid", "from uveitis", "neovascularization of the disc"): add words here, never relax the rule that every word is known.
_SAME_STAGE = {"H40": (re.compile(r"\b(?:glaucoma\w*|poag|coag|ntg|oag)\b", I), "primary open angle chronic normal low tension glaucoma poag coag ntg oag"), "H35": (re.compile(r"\b(?:macular degeneration|amd|armd)\b", I), "age related dry nonexudative non-exudative macular degeneration amd armd"),
               "E": (re.compile(r"\b(?:retinopathy|npdr|dr)\b", I), "type 1 2 one two diabetes diabetic mellitus dm with retinopathy dr edema macular no without")}
_STEADY = set("stable controlled well good at goal target pressure pressures iop doing no not progression progressing worse worsening change changes unchanged same as before last visit since the her his a an and is are in of on with drops drop therapy treatment current remains still continue continues left right both eye eyes od os ou bilateral "
              "assessment impression today on by".split())
_ANOTHER = re.compile(r"\b(?:cataracts?|dry eyes?|blepharitis|presbyopia|pseudophak\w*|refractive|myopia|hyperopia|astigmatism|pvd|floaters?|drusen of|nevus|pterygium|ocular hypertension|dermatochalasis|ptosis|allergic|mgd|meibomian)\b", I)


def _steady(code: str, said: str) -> bool:
    """Do today's words say this disease, and nothing about it that a stage could hang on?"""
    rx, own = _SAME_STAGE["E" if code[0] == "E" else code[:3]]
    parts = [p for p in re.split(r"[.;:\n]+|,", said) if p.strip()]
    mine = [n for n, p in enumerate(parts) if rx.search(p)]
    if not mine:
        return False
    for p in parts[mine[0]:]:
        if _ANOTHER.search(p) and not rx.search(p):
            break
        if set(re.findall(r"[a-z0-9'-]+", p.lower())) - _STEADY - set(own.split()):
            return False
    return not re.search(r"\b(?:not|no longer) (?:stable|controlled|well|at)\b|(?<!no )(?<!not )(?<!without )\b(?:progress\w+|worse\w*|changes?)\b", said, I)


def from_chart(found: list[Diagnosis], named: int, assessment: str, problems: list[Diagnosis]) -> tuple[list[Diagnosis], int, list[str]]:
    """(the codes, how many the assessment names, which of them stand on the problem list). "Open angle glaucoma, stable" is the stage that is on the
    list: that code is offered first, for the eyes named today. Not when today's words name a stage or a change; nothing is filed without a press."""
    names, first, known = _list()[0], [], []
    said = _spoken(assessment[:3000])
    for d in found[:named]:
        stage, kinds = problem_list._stage(d.code, d.eye), _KINDS_OF.get(d.code)
        if any(p.code == d.code and (p.eye == d.eye or d.eye == "NA") for p in problems):
            known.append(d.code)
        if not (kinds or stage and stage[2] == "0") or not _steady(d.code, assessment[:3000]):
            first.append(d)
            continue
        wanted, mine = {"OD", "OS"} & ({d.eye} if d.eye in ("OD", "OS") else {"OD", "OS"} if d.eye == "OU" else sr.sides(said) or {"OD", "OS"}), []
        for p in problems:
            was, at = problem_list._stage(p.code, p.eye), 6 if p.code.startswith("E") else 5
            if not was or was[2] in ("0", "4") or not (kinds.match(p.code.replace(".", "")) if kinds else was[0] == stage[0]) \
                    or p.code[0] == "E" and re.search(r"\bedema\b", said, I) and (p.code.replace(".", "")[5] == "1") == bool(re.search(r"\b(?:no|without) (?:\w+ )?(?:macular )?edema\b", said, I)) \
                    or p.code.startswith("H35.32"):              # with or without macular edema: as today's words say; a wet eye changes from month to month: never from the list
                continue
            both = wanted & ({"OD", "OS"} if was[1] == "OU" else {was[1]})
            if not both:
                continue
            code = p.code
            if was[1] == "OU" and len(both) == 1:                               # on the list for both eyes, today said of one: that eye's code
                bare = code.replace(".", "")
                code = f"{bare[:3]}.{bare[3:at]}{'12'[both == {'OS'}]}{bare[at + 1:]}"
            if code in names and code not in {x.code for x in mine}:
                mine.append(Diagnosis(code=code, description=names[code], eye=was[1] if len(both) == 2 or was[1] != "OU" else next(iter(both))))
        known += [x.code for x in mine]
        first += [*mine, d]
    rows = list({r.code: r for r in [*first, *found[named:]]}.values())
    top = sum(1 for r in rows if r.code in {x.code for x in first})
    return rows[:max(len(found), top)], top, [c for c in dict.fromkeys(known)]


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field("", max_length=200)                       # what was typed; empty = the best matches for the assessment
    assessment: str = Field("", max_length=20000)
    problems: list[Diagnosis] = Field([], max_length=100)    # the patient's active problem list, as the screen shows it


@app.post("/diagnosis-codes", dependencies=[Depends(auth.require_role("provider"))])
def diagnosis_codes(body: Ask) -> dict:
    """In the body, not in the address: an assessment must not stand in a server's log. Nothing is stored. named = how many of the first codes are
    what the assessment names; the rest are neighbours (another stage, another cause)."""
    if body.q.strip():
        codes = for_words(body.q, body.assessment)
        return {"codes": codes, "named": len(codes)}
    codes, named, known = from_chart(*for_assessment(body.assessment), body.assessment, body.problems)
    return {"codes": codes, "named": named, "on_list": known}


VISIT = {"92002": "Eye exam, new patient, focused", "92004": "Eye exam, new patient, full", "92012": "Eye exam, established patient, focused", "92014": "Eye exam, established patient, full",
         "99024": "Visit after surgery, no charge"} | {f"992{a}{k}": f"Office visit, {who} patient, level {k}" for a, who, ks in (("0", "new", "2345"), ("1", "established", "2345")) for k in ks}
TESTS = {"92134": "OCT retina", "92133": "OCT optic nerve", "92250": "Fundus photography"}


@app.get("/billing-codes", dependencies=[Depends(auth.require_role("provider"))])
def billing_codes() -> dict:
    r = coding.resource()
    row = lambda c, name: {"code": c, "description": name}                                         # noqa: E731
    return {"visit": [row(c, VISIT[c]) for c in r["visit_codes"] if c in VISIT], "procedures": [row(c, treatments.NAMES[c]) for c in r["lateral_procedures"] if c in treatments.NAMES],
            "tests": [row(c, n) for c, n in TESTS.items() if c in r["fees"]]}
