"""What a test measured or showed: "Pachymetry 510 right, 515 left.", "Gonioscopy open to scleral spur both eyes." The exam has a place for what the
physician sees; a test result had none, and 19 of 35 dictated ones were neither in the note nor in a question.

- One text, `test_results`, holds the physician's own words with the eye they named. Nothing is sorted into eyes or reworded, so nothing can be sorted wrongly.
- fill() writes a result down by itself only when every word of it is known (KNOWN), its eye is named (or the test or the result needs none), and every other sentence
  of the visit is understood (_beside: _quiet for history and exam, _settled for assessment and plan). The first version looked for corrections, other days and other clinics instead: a reviewer got about 200 of 375 results of
  somebody else, or taken back in the next breath, past it, and the second one could be undone by a sentence further on. To allow a wording add a WORD, never relax the rule. What speaks against a result is shown with the question.
- Everything else is ONE question that quotes the words; one press puts exactly those words into the note. OCT and photos of today that are not certain are not
  asked about here: their words stand beside the scan (scan_reads.py). Visual fields have boxes of their own (said_findings.py).
- offers(): a test plainly said to be done today that is not on the claim. not_ours(): somebody else's test, which is never put on our claim by the software.
- The software reads these words, never the model: what a provider puts into the field is taken out.
"""
import logging
import re
from dataclasses import dataclass
from functools import lru_cache

from . import agreement, coverage, logsafe, redness, refraction, said_findings
from . import normal_exam as ne
from . import scribe_review as sr

I = re.I
NOTE, FIELD, CODE, OFFER = "test_results", "findings[tests]", "test_results", "test_done"
MOST = 4000                       # letters of the field
LONG = 600                        # letters of a sentence that are looked at
log = logging.getLogger("aetheris.test_results")

# test: its names | ("eye": the eye must be named, "": it may be left out) | the billing code that is certain when it was done here today, what the code is called
TESTS = {
    "gonioscopy": (r"gonio(?!tom|photo)\w*|(?<!canthal )angles?(?! (?:closure|kappa|suspects?|glaucoma|of\b|recession glaucoma|blockers?))|nva|neovasculari[sz]ation of the angle", "eye", "92020", "Gonioscopy"),
    "pachymetry": (r"pachy\w*|(?:central )?corneal thickness|cct", "eye", "76514", "Pachymetry (corneal thickness)"),
    "topography": (r"(?:corneal )?topograph\w*|pentacam|(?:corneal )?tomography|keratometry|k readings?", "eye", "92025", "Corneal topography"),
    "ultrasound": (r"(?:b|a)[- ]?scans?(?: ultrasound)?|" + "".join(f"(?<!{w} )" for w in ("carotid", "thyroid", "renal", "kidney", "abdominal", "pelvic", "breast", "liver", "cardiac", "leg", "neck")) + r"(?:ocular )?ultraso(?:und|nography)(?: biomicroscopy)?|ubm", "eye", "76512", "B-scan ultrasound"),
    "angiography": (r"(?:fluorescein |fundus |icg |indocyanine green ){1,4}angio\w*|(?<!ct )(?<!mr )angiogra(?:m|phy)|iv?fa|fa|icga?", "eye", "92235", "Fluorescein angiography"),
    "schirmer": (r"schirmer'?s?(?: test(?:ing)?)?", "eye", "", ""),
    "tear film": (r"tbut|tear (?:film )?break\W?up(?: time)?", "", "", ""),
    "osmolarity": (r"(?:tear )?osmolarity", "", "", ""),
    "tear tests": (r"phenol red|inflammadry|mmp\W?9", "", "", ""),
    "corneal cells": (r"endothelial (?:cell )?(?:counts?|density)|cell counts?|specular(?: microscopy)?|confocal(?: microscopy)?", "eye", "92286", "Specular microscopy"),
    "hertel": (r"hertel\w*|exophthalmometr?y?\w*", "eye", "", ""),
    "amsler": (r"amsler(?: grid)?", "eye", "", ""),
    "color vision": (r"colou?r (?:vision|plates?|test\w*)|ishihara(?: plates?)?|hrr|farnsworth\w*|d\W?15", "", "", ""),
    "seidel": (r"seidel(?:'s)?(?: test)?", "eye", "", ""),
    "eye length": (r"axial lengths?|(?:optical )?biometry|iol ?master|lenstar", "eye", "92136", "Biometry"),
    "lid measurements": (r"mrd\W?[12]?(?!\d)|margin(?:al)?(?: to)? reflex distance|levator (?:function|excursion)|palpebral fissures?", "eye", "", ""),
    "stereo": (r"stereo(?:psis|acuity)?(?: test\w*)?(?! photo)|titmus|randot|worth (?:4|four)\W?dots?", "", "", ""),
    "contrast and glare": (r"contrast sensitivity|glare test\w*|brightness acuity(?: test\w*)?", "eye", "", ""),
    "electrophysiology": (r"electroretinogra\w+|(?:mf|pattern |full field )?erg|p?vep|visual(?:ly)? evoked \w+|eog", "eye", "", ""),
    "OCT": (r"oct(?:\W?a)?(?: scan)?|optical coherence \w+", "eye", "", ""),
    "photos": (r"(?:fundus |retinal |optos |color |widefield ){1,4}(?:photos?|photograph\w*|imag(?:es?|ing))|optos|(?:fundus )?autofluorescence|faf", "eye", "92250", "Fundus photography"),
    "visual field": (r"(?<!confrontation )(?:humphrey |automated |threshold |static ){0,4}visual fields?(?! (?:to|by|on|with) (?:confrontation|finger|counting))|humphreys?|hvf|perimetry", "eye", "92083", "Visual field, extended"),
}
OURS = {"OCT", "photos"}          # today's own are read beside the scan
RX = {k: re.compile(rf"\b(?:{v[0]})(?![\w])", I) for k, v in TESTS.items()}
ANY = re.compile("|".join(rf"\b(?:{v[0]})(?![\w])" for v in TESTS.values()), I)
SAME_BILL = {"92083": {"92081", "92082"}, "92250": {"92228", "92229"}, "92235": {"92242", "92240"}, "76512": {"76510", "76511", "76513"}, "92136": {"76519", "76516"}}
OCT_CODES = {"92132", "92133", "92134", "92137"}
NERVE, RETINA = re.compile(r"\b(?:nerves?|rnfl|nfl|gcc|disc)\b", I), re.compile(r"\b(?:macular?|mac|retinal?)\b", I)

EYES = set("right left both eye eyes od os ou each bilateral bilaterally".split())
NUMBER = re.compile(rf"\d+(?:\.\d+)?|{refraction._NW}|point", I)
GLUE = set("the a an is are was were of in on at to with and for by per it's shows show showed reveals reveal revealed demonstrates reads read measured measures measure measurement measurements reading readings result results "
           "test testing also only still".split())
DONE_WORDS = set("today today's done performed obtained taken completed captured reviewed visit i did".split())
RESULTS = set("""microns micron um mm millimeter millimeters seconds second sec minutes minute degrees degree clock o'clock hour hours cells cell square grade graded grades shaffer spaeth out plates plate correct diopters diopter average mean score percent
    open closed narrow occludable nonoccludable wide deep shallow all quadrants quadrant around ciliary body scleral spur trabecular meshwork schwalbe's line visible superiorly inferiorly nasally temporally superior inferior nasal temporal central peripheral
    paracentral pigment pigmented pigmentation heavily lightly moderately mild moderate severe slight slightly neovascularization nva synechiae peripheral pas recession band iris thin thinner thick thicker thinning thickness steep steepening steepened flat flattening
    plus quite arc cbb ss tm ptm regular irregular astigmatism keratoconus ectasia bowtie asymmetric symmetric detachment detached attached retina retinal mass lesion vitreous hemorrhage opacities leakage leaking leaks leak staining window pooling defect defects distortion distorted metamorphopsia
    scotoma normal abnormal full stable unchanged improved worse worsened better reduced low high elevated positive negative no none without any very dry fluid subretinal intraretinal macular macula edema drusen hole nerve optic nfl rnfl fiber layer borderline
    since compared fovea foveal parafoveal temporal delayed extinguished constricted base now sampaolesi suppression absent enlarged blind spot anterior dot line last year month week months weeks years ago previous prior intact within limits anesthesia arcuate step sided reliable corneal cornea oriented ultrasound outside referring doctor clinic patient her brought""".split())
KNOWN = EYES | GLUE | DONE_WORDS | RESULTS
# These say something without an eye: "Angles open.", "Topography today is unchanged from last year."
NEEDS_NO_EYE = GLUE | DONE_WORDS | set("open normal stable unchanged regular full negative no change since compared last year month previous prior from within limits".split())
SHOWS = re.compile(r"\b(?:shows?|showed|reveal(?:s|ed)|demonstrate[sd]|measure[sd]|reads?|confirms?|confirmed|found|detect\w*|suggest\w*|consistent)\b", I)
# More words that make it a result; they are not among the known ones, so such a sentence is asked about
MORE = re.compile(r"\b(?:possible|possibly|probabl[ey]|suspicious|questionable|cannot|unable|difficult|poor|limited|unreliable|thicken\w*|progress\w*|chang\w*|bleb\w*|tumou?r|cysts?|ischemi\w*|capillary|dropout|nonperfus\w*|perfus\w*|microaneurysms?|plaque|early|late|blocked|"
                  r"warp\w*|spots?|missing|wavy|fail\w*|pass\w*|errors?|missed|fus(?:es|ed|ion)|suppress\w*|diplopia|arc|delay\w*|flat\w*|extinguish\w*|guttata|guttae|polymegath\w*|nevus|choroidal|elevat\w*|decreas\w*|increas\w*|sluggish|brisk|fair|good|excellent|bad|"
                  r"plateau|adhesions?|adherent|crowd\w*|slit|closure|clos\w*|blood|cells|tears?|traction|membrane|foreign|scar\w*|ptosis|proptosis|slow|fast|unremarkable|clean|clear|cupp\w*|glaucomatous|loss|notch\w*)\b", I)
# A plan, an instruction or talk: no result unless it says what was shown
TALK = re.compile(r"\b(?:return|back|come|follow|see (?:you|me|her|him|them|us)|next|orders?|ordered|schedul\w*|repeat|recheck|get|needs?|will|plan(?:ned)?|consider|recommend\w*|discuss\w*|explain\w*|daily|home|weekly|every|due|when|would|should|may|might|could|refer|"
                  r"ask|continue|bring|request\w*|pending|await\w*|want\w*|let'?s|insurance|cost|consent\w*|before|tomorrow|deferred|declin\w*|refus\w*|not done|here for|instruct\w*|monitor\w*|use|check(?:s|ing)?|if|unless)\b", I)
IF = re.compile(r"\bif\b|\bunless\b|\?|\bcall (?:me|us)\b", I)
TIMES = re.compile(rf"{sr.INTERVAL.pattern}|\b(?:24|30|10|60)\W?(?:2|4)\b|\b\d{{1,2}}/\d{{1,2}}/\d{{2,4}}\b", I)
_WHO = r"(?:doctors?|dr|physicians?|providers?|optometrists?|specialists?|clinics?|hospitals?|offices?|practices?|ophthalmologists?|er|emergency (?:room|department))\b"
OUTSIDE = re.compile(rf"\boutside\b(?! (?:normal|the (?:fovea|macula|arcades?)|of (?:the )?(?:normal|fovea|macula)))|\bosh\b|\belsewhere\b|\bbrought (?:by|in|with|an?|her|his|the|their)\b|\b(?:from|by|at|per) (?:(?!today)\w+'?s? ){{0,3}}?{_WHO}"
                     rf"|\breferring {_WHO}|\b(?:other|another|previous|prior|her|his|retina|old) {_WHO}(?='s\b|’s\b)|\breferral (?:records?|notes?)\b|\boutside records?\b", I)
COMPARED = re.compile(r"\b(?:compared (?:to|with)|unchanged (?:from|since|compared)|stable (?:from|since|compared)|same as|(?:better|worse|thinner|thicker) than|versus|vs\.?|since)\b[^,;]*", I)
OTHER_DAY = re.compile(r"\b(?:last|previous|prior|yesterday|ago|earlier|old|past)\b|\bin (?:19|20)\d\d\b|\[date\]|\b(?:in |on |from |of )(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\b", I)
CANCELLED = re.compile(r"\b(?:cancel\w*|unable|could(?: not|n'?t)|can(?:not|'?t)|did(?: not|n'?t)|not (?:done|performed|obtained|able|possible)|wasn'?t|reschedul\w*|declin\w*|refus\w*|defer\w*|tomorrow|aborted|broken|down|never|crash\w*|lost|no charge|(?:not|never|don'?t) (?:to be )?bill\w*|(?:non|not)\W?billable|courtesy|free of charge|mother|father|sister|brother|husband|wife|son|daughter|wrong|incorrect)\b", I)
RESULTS_OF = re.compile(r"\b(?:those|these|that|the|this) (?:\w+ )?(?:numbers?|readings?|measurements?|results?|tests?|scans?|angles?|values?|counts?)\b", I)
HEADING = re.compile(r"^\W*(?:assessment(?: and plan)?|impression|diagnos[ei]s|a/p|plan|exam(?:ination)?|testing|tests?(?: results?| today)?|imaging|diagnostics|results?|findings|slit lamp|physician)\s*:\s*", I)
SENTENCES = re.compile(r"(?<=[.!?])(?<!\bdr\.)(?<!\bmr\.)(?<!\bms\.)(?<!\bmrs\.)(?<!\bvs\.)\s+|\n+", I)
# ---- what the sentences beside a result may be
VALUES = re.compile(r"\b(?:iop|pressures?|tensions?|vision|visual acuity|acuity|va|bcva|20/\d+|tonometry|applanation|tono\w*|mm\s?hg|pupils?|apd|rapd|motility|versions|eoms?|cup\w*|c/d|refraction|glasses|contact lens\w*)\b", I)
SECTION = re.compile(r"(?:^|[,;]\s*)\W*(?:my |the )?(?:assessment|impression|diagnos[ei]s|a/p|plan)\b(?=\s*[:,;.]|\s+(?:is|and plan)\b|\s*$)|^\W*(?:assessment|impression|plan)\b|^\W*(?:a|p|imp|a&p)\s*:", I)
EXAM_AGAIN = re.compile(r"^\W*(?:on )?(?:exam(?:ination)?|testing|slit lamp|imaging|fundus|findings)\b\s*[:,]", I)
STARTS = re.compile(r"^\W*(?:start|continue|stop|return|follow[- ]?up|refer|order|recommend|schedule|discussed|prescribe|begin|increase|decrease|rtc|f/u|warm compresses|artificial tears|dilated|undilated|instilled|patient (?:is|has|was)|\d+ year|here|follow)\b", I)
DISEASE = re.compile(r"\b(?:glaucoma|cataracts?|dry eyes?|diabet\w+|retinopathy|degeneration|amd|conjunctivitis|blepharitis|uveitis|iritis|keratitis|keratoconus|hypertensi\w+|pseudophak\w*|myopi\w*|suspects?|dystrophy|edema|"
                     r"ptosis|chalazi\w+|pterygi\w+|strabismus|amblyopi\w+|occlusion|detachment|neuropathy|neuritis|papilledema|syndrome|disease|stenosis|atrophy|holes?|macular|retinal|corneal|abrasion|pseudoexfoliat\w+|pigmentosa|nevus|myasthenia|\w*tropia|bleb|plaquenil|poag|glc|des|kcn|ted|nvg|vh|n?pdr|[bc]?rvo)\b", I)
TREATED = re.compile(rf"(?:{redness.EYE_DRUG}).*\b(?:injected|injection|given|today)\b|\b(?:injected|injection)\b.*(?:{redness.EYE_DRUG})", I)
TAKEN_BACK = re.compile(rf"{refraction.FIXES.pattern}|{refraction.SWAP.pattern}|\b(?:actually|sorry|wait|ignore|disregard|never mind|strike|omit|start over|redo|cancel that|mis(?:read|spoke|heard|labell?ed|taken?)|in error|error|forget|not mine|belongs?|invalid|unreliable|hold on|calibrat\w*|everything (?:above|before|so far|up to|until|I)|the above|all of (?:that|this|these|those)|machine|equipment|artifacts?|"
                        r"(?:make|change|changed) (?:that|it|this|the)|take (?:that|it|those|this|them|out|back)|(?:does|do)(?: not|n'?t) count|(?:read|wrote|got|copied|said) (?:it|that|those|them|the \w+)? ?(?:from the )?wrong)\b", I)
# Said of tests as a whole: whose they are, or from when
SOURCE = re.compile(r"\b(?:records?|results?|testing|tested|tests?|measurements?|measured|readings?|numbers?|values?|imaging|studies|charts?|notes?|thickness|letter|referral|report|photos?|scans?|workup|work-up|preop\w*|pre-op\w*)\b", I)
EYE_HEAD = re.compile(r"(?:^|[.!?\n;,])\s*(?:(?:in|for|on) )?(?:the )?(?:right|left|od|os)(?: eye| side)?\s*(?=[:.,]|\n|$)|\b(?:right|left) eye only\b|\bonly (?:the )?(?:right|left)\b|(?:^|[.!?\n;])\s*(?:in|for|on) (?:the |her |his )?(?:right|left)(?: eye)?\b", I)
ELSEWHERE_IN_EYE = re.compile(r"\b(?:drusen|cataracts?|sclerosis|hemorrhages?|edema|detach\w*|tears?|holes?|ptosis|staining|haze|hazy|macul\w*|retina\w*|nerves?|vitreous|vitritis|exudates?|chalazi\w*|ulcers?|infiltrates?|injection|cells?|flare)\b", I)
DAY_WORDS = re.compile(rf"{OTHER_DAY.pattern}|\b(?:january|february|march|april|june|july|august|september|october|november|december)\b|\b(?:19|20)\d\d\b|\b(?:seen|tested|testing|examined|evaluated) (?:in|at) (?!our\b|this\b|the (?:clinic|office|slit)|clinic|today|both|each|right|left|all\b|my\b|\d)\w+|\bpre\W?op\w* (?:measure\w*|readings?|test\w*|numbers?|values?|results?|exam\w*)|\bbefore (?:the |her |his )?\w*(?:surgery|lasik|visit|procedure|operation)\b", I)
RELATIVE = re.compile(r"\b(?:husband|wife|son|daughter|partner|friend|twin|roommate|patient)(?:'s|’s)|\bfor (?:her|his|the) (?:husband|wife|son|daughter|partner|friend|twin)\b", I)
TEACHES = re.compile(r"^\W*(?:a |an |the )?(?:normal|average|typical|usual)\b.*\bis\b", I)
NOBODY = re.compile(r"\b(?:history of|referred for|sent for|came for|known)\b", I)
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)?", I)
# What the patient has, feels, takes and does. A sentence of the visit that holds any other word may be about whose test it was, from when, or whether it can be trusted: then every result is asked about.
COMPLAINT = re.compile(r"\b(?:pain\w*|itch\w*|burn\w*|gritty|dry\w*|tear(?:y|ing)|water\w*|red(?:ness)?|discharge|crust\w*|sore|ache\w*|headaches?|glare|halos?|blurr\w*|floaters?|flash(?:es|ing)?|curtain|loss|lost|trouble|difficulty|double|swell\w*|swollen|puffy|irritat\w*|light sensitiv\w*|photophobia|distort\w*|wavy|"
                       r"complaints?|symptoms?|surgery|surgeries|trauma|injury|drops?|medications?|glasses|contacts?|contact lens\w*|lenses|allerg\w*|asthma|sugars?|a1c|diabet\w*|hypertension|glaucoma|cataracts?|routine|annual|comfortable|happy|well|great|better|worse|stable|slept|woke|poked|scratched|hit|lasik|prk|laser|slt|lpi|iridotomy|status post|post\W?op\w*)\b", I)
QUIET = set("""a an the and or of in on at to with without for from by is are was were has have had no any both she he her his she's he's hers patient lady man woman gentleman female male boy girl child year years old month months week weeks day days hour hours yr yrs mo wk pt since
    today now new here up follow followup f u check checkup exam visit annual yearly routine evaluation eval complaints complaint complains complaining reports reported denies feels feeling feel having has doing well good great fine better worse improving improved improves same stable comfortable happy about
    glaucoma suspect diabetic diabetes diabetes type sugar sugars blood pressure a1c hemoglobin controlled hypertension asthma copd smoker thyroid eye disease lupus arthritis plaquenil sulfa allergic allergy allergies nkda family history mother father sister brother parents dad mom aunt uncle grandmother grandfather
    pain painful painless red redness itchy itching burning gritty sandy dry dryness watery watering tearing tears discharge crusty crusting sore ache aching headache headaches glare halos halo haloes blurry blurred blur vision sight loss lost trouble difficulty driving reading night day evening morning evenings mornings
    light lights sensitivity sensitive double diplopia floater floaters flash flashes flashing spots spot curtain shadow swelling swollen puffy irritated irritation foreign body sensation started starting began woke sudden gradual slowly suddenly getting mild moderate severe constant intermittent sharp dull while when? working computer screen
    surgery cataract cataracts lasik prk laser slt lpi iridotomy trabeculectomy tube shunt implant postop postoperative post operative op status s p week one two three four five six seven eight nine ten twenty thirty wearing wears wearer wear contact contacts lens lenses glasses scleral soft rigid hours steroid steroids
    drop drops missed missing misses using uses takes taking take compliant compliance tolerating tolerates tolerated medication medications medicines aspirin metformin twice once times daily bedtime every because large cups cup due spring winter season seasonal wind outside? trauma injury fall poked scratched hit metal grinding branch twig fingernail
    dilated pupils extraocular movements motility versions full ortho iop va cc sc ph pinhole external adnexa slit lamp anterior segment posterior dilated? dfe sle od os ou right left eye eyes each quiet injection count hand motion fingers light perception near distance color high after symptoms neovascularization rubeosis meibomian gland dysfunction patent pink other pressures over poag oag dm htn
    glc f/u des kcn ted nvg vh cont gtts rtc k pee ats prp cxl imp gs eom eoms kp erosions fleischer thin contacts retracted orbits ct ordered candidate good
    amd wet macular degeneration retinopathy proliferative nonproliferative occlusion vein artery keratoconus myopia myopic hyperopia astigmatism amblyopia strabismus esotropia exotropia uveitis iritis keratitis conjunctivitis blepharitis stye chalazion ptosis pterygium dystrophy fuchs myasthenia optic neuritis nerve""".replace("when?", "").replace("outside?", "").replace("dilated?", "").split())
MEASURED_SO = re.compile(r"\b(?:microns?|um|closed|narrow|occludable)\b|(?<![\d./])[1-9]\d\d(?![\d/])(?!\s*(?:clock|degrees))", I)
DRUGS = re.compile(rf"\b(?:{redness.EYE_DRUG})\b|{ne.ANY_MED.pattern}", I)
AGO = re.compile(r"\b(?:last|yesterday|ago|earlier|past)\b|\[date\]", I)
# In the assessment and the plan: words that take back, words that may ("Refractive error.", "Hold on surgery."), and words that can only mean what was said before
STRONG = re.compile(r"\b(?:ignore|disregard|never mind|strike|start over|redo|cancel that|mis(?:read|spoke|heard|labell?ed|taken?)|in error|not mine|belongs?|invalid|unreliable|calibrat\w*|the above|so far|(?:does|do)(?: not|n'?t) count|wrong (?:chart|patient|person|eye|side|numbers?|name|visit|note)|copied|carried forward|scratch that)\b", I)
TALKED = re.compile(r"\b(?:discuss\w*|explain\w*|understands?|agrees? (?:with|to)|aware of|because of|after|in) (?:all )?(?:of )?(?:this|that|these|those)\b(?! \w*(?:tests?|numbers?|readings?|results?|scans?|measure\w*))|\bthat (?:she|he|they|the patient|there|her|his)\b", I)
THIS = re.compile(r"\b(?:this|that|these|those|everything|none|nothing|(?:it|they|all) (?:was|were|came|is not|are not|done|had|has)|(?:order|get|do|repeat|measure|try|take|check) (?:it|them|one) again|better (?:one|reading|picture|test|look)|repeating|the (?:left|right)(?: one)? (?:looks?|looked|did|was|is|reads?|came))\b", I)
DID = re.compile(rf"\b(?:dr\.? ?\w*|{_WHO})(?: \w+)?(?: \w+)? (?:did|does|took|got|get|gets|measured|had|has|performed|made|sent|gave|checked|obtained|found|noted)\b", I)
# Why she is here, and when she was here last: no test is meant
CAME_FOR = re.compile(rf"\b(?:referred|sent)(?: here| in)?(?: by (?:(?:her|his|the|an?) )?(?:dr\.? \w+|{_WHO}))?(?: for)?\b|\b(?:here|referred|sent|follow[- ]?up|f/u|evaluation|eval) (?:for|of) (?:\w+ )?(?:(?:narrow|closed) )?angles?\b|^\W*narrow angles? (?:evaluation|eval|follow[- ]?up|f/u|check)\b", I)
# Small words that no list of findings counts, and that may speak of the test: "Not done today.", "It is thinner now.", "From the VA.", "With the contact lens in."
NEVER = re.compile(r"\b(?:before|prior|pre|not|never|none|nothing|everything|this|that|these|those|it|its|done|performed|taken|approximately|about|there|age|as an? (?:child|baby|boy|girl)|(?:the|at|from) va|(?:contacts?|lens(?:es)?) (?:in|on|out)|was wearing|from (?:her|his|an?|the) (?:\w+ ){0,2}(?:surgery|visit|chart|exam|records?|procedure)|limits (?:the|my|our)|limiting)\b|^\W*va\W*$", I)
RESTARTS = re.compile(r"^\W*(?:now|today|on (?:my |our )?exam(?:ination)?(?: today)?)\b", I)      # said behind a result: then that may have been of another day
HARMLESS = re.compile(r"\W*(?:(?:new|established|returning) patient|(?:here for (?:an? |her |his )?)?(?:routine |annual |yearly |regular )?(?:follow[- ]?up|(?:eye )?exam|check(?:up)?)|(?:photos|pictures) (?:were )?taken(?: today)?|(?:all )?medications (?:were )?reviewed|(?:dilated )?(?:fundus )?exam follows|good view(?: of the \w+)?|(?:I )?(?:discussed|reviewed|explained) (?:the |all )?(?:test )?results (?:with|to) (?:her|him|the patient|the family)|(?:the )?(?:test )?results were (?:explained|discussed)(?: (?:to|with) (?:her|him|the patient))?|"
                      r"(?:a )?copy of the results (?:was )?given to (?:her|him|the patient)|(?:plaquenil|hydroxychloroquine|ethambutol|diabetic|glaucoma) (?:screening|eye exam)|actually,? (?:she|he) is doing (?:great|well|fine|better)|(?:slit lamp|fundus|dilated|external)?(?: exam)? (?:is |was )?(?:normal|unremarkable)(?: (?:both eyes|ou|right eye|left eye|od|os))?|sorry to (?:see|hear) (?:her|him|you) in pain|(?:her|his) eyes water a lot|contact lens fitting)\W*$", I)
LAST_SEEN = re.compile(r"^\W*(?:(?:she|he) was )?last (?:visit|exam|seen)(?: here)?(?: was)?(?: about)? \w+ (?:day|week|month|year)s? ago\W*$|\bsince (?:her|his|the) last (?:visit|exam)\b", I)
STAGES = set("anatomical anatomically primary secondary chronic acute suspect suspects bilateral mild moderate severe early advanced stable status post s p".split())
INSTRUCTS = re.compile(r"\W*(?:treated today with|start|begin|continue|stop|increase|decrease|resume|prescribe|return|follow[- ]?up in|refer|order|recommend|schedule|rtc)\b", I)      # a plan without its heading
AHEAD = re.compile(r"\b(?:return|rtc|next|repeat|orders?|schedule|in (?:\d+|an?|one|two|three|four|five|six|eight|nine|ten|twelve)|follow|recheck|yearly|annual\w*|every)\b", I)
PLANS = GLUE - {"from", "by", "was", "were", "showed", "measured", "read", "still"} | EYES | set("return rtc follow up f u next visit visits repeat order orders schedule get obtain do we will i would like you me see her him back again check recheck exam dilated or then every each year years month months week weeks day days time annual annually yearly a an one two three four five six eight nine ten twelve and before after surgery consider sooner if worse needed today pressure iop vision clinic drops continue start laser peripheral iridotomy retina glaucoma cornea".split())
PER_EYE = {"pachymetry": (350, 750), "corneal cells": (300, 5000), "eye length": (18, 38), "schirmer": (0, 40), "hertel": (8, 40)}


@dataclass(frozen=True)
class Piece:
    words: str                    # as dictated
    tests: tuple
    eyes: frozenset
    sure: bool
    pick: bool                    # an eye is needed and none was said
    ours: bool                    # an OCT or photo that may be today's own
    at: int                       # which sentence
    also: tuple = ()              # other sentences that may speak about it
    plain: bool = False           # nothing in doubt but the eye or the number
    mixed: bool = False           # holds words that belong to the exam ("pachymetry 510 right 515 left retina detached left eye"): no line, and the exam keeps its question


def _words(t: str) -> list[str]:
    return [w.lower() for w in WORD.findall(t.replace("’", "'"))]


def _tests(t: str) -> list[str]:
    return [k for k, rx in RX.items() if rx.search(t)]


STARTS_WITH = re.compile(rf"\W*(?:(?:the|her|his|on|right|left|both|eyes?|od|os|ou)\W+)*(?:{ANY.pattern})", I)


def _which(test: str, t: str) -> tuple:
    """The test, and which of its measurements where it has several ("MRD1 1 right. Levator function 12 right.")."""
    return (test, RX[test].search(t)[0].lower() if test in ("lid measurements", "topography", "tear tests", "ultrasound", "eye length", "corneal cells") else "")


def _rest(t: str) -> list[str]:
    """What is said beside the name of the test and the times."""
    return _words(ANY.sub(" ", TIMES.sub(" ", t)))


def _is_result(t: str) -> bool:
    rest = [w for w in _rest(t) if w not in EYES | GLUE | DONE_WORDS]
    return any(NUMBER.fullmatch(w) or w in RESULTS - {"since", "compared", "last", "year", "month", "previous", "prior", "outside", "referring", "doctor", "clinic", "patient", "her", "brought", "ultrasound", "week", "weeks", "months", "years", "ago", "optic", "nerve",
                                                      "macula", "macular", "retina", "retinal", "corneal", "cornea", "central", "peripheral", "no", "any", "without", "very", "plus", "quite", "all", "within"} for w in rest) or bool(MORE.search(t))


def _known(t: str) -> bool:
    return all(w in KNOWN or NUMBER.fullmatch(w) or w == "from" for w in _rest(t))


INSIDE = {"OCT", "photos", "angiography", "ultrasound", "electrophysiology", "visual field"}      # these speak of what the exam looks at too
PLACE = re.compile(r"\b(?:retinal?|macular?|(?:optic )?nerves?|rnfl|discs?)\b", I)


CORNEAL = re.compile(r"\b(?:iris|corneal?|scleral spur|endothelial|macul\w* (?:thresholds?|sparing)|(?:iris|pas) (?:synechiae|adhesions?)|cells?)\b", I)      # words that the angle, the thickness and the topography may use themselves
CELL = re.compile(r"\bcells?\b|\bflare\b", I)


def _continues(t: str, of: str) -> bool:
    """ "515 left", "open left eye", "very thin", said behind a test: says nothing but a result. A place named first ("OCT today, macula flat") belongs to it only when the test is a picture of the
    back of the eye and has said neither a place nor a result yet."""
    at = PLACE.search(t)
    if at and (PLACE.search(of) or _is_result(of) or not {"OCT", "photos", "angiography", "ultrasound"} & set(_tests(of)) or set(_words(t[:at.start()])) - EYES - GLUE):
        return False
    if CELL.search(t) and "corneal cells" not in _tests(of) or VALUES.search(t) or not INSIDE & set(_tests(of)) and ELSEWHERE_IN_EYE.search(t):      # "3 plus cell" is the exam of the chamber
        return False
    ws = _words(t)
    return bool(ws) and not ANY.search(t) and not EYES >= set(ws) and not said_findings.STRUCTURE.search(PLACE.sub(" ", t)) and (_known(t) or _is_result(t) and not TALK.search(t))


# A doctor or a clinic that did not make the test: "copy to the referring doctor", "requested by Dr. Lee", "done here at the clinic", "brought in by her daughter"
BENIGN = re.compile(rf"\b(?:copy|copies|send|sending|sent|fax\w*|forward\w*|letter|report|results?|share\w*) (?:\w+ ){{0,3}}?(?:to|for)\b[^,;.]*|\bfor (?:the |her |his )?(?:referring )?{_WHO}|\b(?:referred|requested|ordered|asked for|recommended|accompanied) (?:in |here )?by\b [^,;.]*(?:dr\. ?\w+)?"
                    rf"|\b(?:here )?(?:at|in) (?:the|our|this) (?:clinic|office|practice)\b|\bbrought (?:in )?by (?:her|his|the|a) (?:daughter|son|mother|father|wife|husband|parents?|sister|brother|friend|family|caregiver)\b|\bbrought (?:her|his|the|in|an?) (?:\w+ )?(?:glasses|medications?|drops|list)\b"
                    rf"|\b(?:unlike|not like|different from) (?:the |her |his )?(?:outside|old|previous|prior|last) \w+|\b(?:at|per|on) (?:the |her |his )?(?:dr\.? \w+?|{_WHO})(?:'s|’s)? (?:request|recommendation|advice|orders?)\b|\b(?:sent in|here|came(?: in)?) (?:by|from) (?:the |her |his )?(?:dr\.? \w+|(?:\w+ )?{_WHO})"
                    rf"|\b(?:seen|told|advised|examined) (?:last \w+ |yesterday |recently )?(?:by|at) (?:an?other |the |her |his |an? )?(?:\w+ )?(?:dr\.? \w+|{_WHO})(?: last \w+| yesterday| recently)?(?: who \w+ \w+)?|\boutside (?:of )?the (?:center|cent(?:er|re|ral)\b[^,;.]*)", I)


def not_ours(sentence: str) -> bool:
    """Was this test made by somebody else?"""
    return bool(OUTSIDE.search(COMPARED.sub(" ", BENIGN.sub(" ", sentence))))


def _parts(sentence: str) -> list[str]:
    return [p for p in re.split(r"(?<=[,;])\s+", sentence) if p.strip()]


THEN = re.compile(r"\b(?:last (?:visit|exam|seen)|seen) (?:was )?(?:about )?\w+ (?:day|week|month|year)s? ago\b", I)


def _elsewhen(t: str) -> bool:
    """Does it name another day, place or person? "Last visit four months ago" only says when she was here."""
    return bool(OUTSIDE.search(t) or DAY_WORDS.search((lambda s: s if SOURCE.search(s) else THEN.sub(" ", s))(COMPARED.sub(" ", t))) or said_findings.KIN.search(t) or RELATIVE.search(t))


def _subject(t: str) -> bool:
    return bool(said_findings.STRUCTURE.search(t) or VALUES.search(t) or ANY.search(t) or DISEASE.search(t) or COMPLAINT.search(t) or DRUGS.search(t) or not sr.sides(t) and re.search(rf"\bno (?:\w+ )?(?:neovasculari[sz]ation|{ELSEWHERE_IN_EYE.pattern})", t, I))


def _loud(t: str) -> bool:
    """Does it take something back, or name another day, place or person?"""
    return bool(TAKEN_BACK.search(t) or _elsewhen(t) or DID.search(t) or said_findings.hearsay(t, told=False))


@lru_cache(512)
def _quiet(t: str) -> bool:
    """A sentence of the visit in front of the assessment: is it surely about something else than the tests, today, by us? Every word has to be known, and every value needs its subject:
    "Left eye closed.", "515 left eye." go on with a test."""
    t = HEADING.sub("", t)
    if HARMLESS.match(t):
        return True
    t = CAME_FOR.sub(" ", LAST_SEEN.sub(" ", t))
    if TAKEN_BACK.search(t) or sr.HEDGE.search(re.sub(r"\bsuspects?\b", " ", t)) or OUTSIDE.search(t) or RELATIVE.search(t) or DID.search(t) or NEVER.search(PERFORMED.sub(" ", t) if ANY.search(t) else t) or _words(t) and not _subject(t) and set(_words(t)) - EYES - GLUE:
        return False
    if ANY.search(t):
        return not _elsewhen(t) and not {w for w in _rest(DRUGS.sub(" ", t)) if not NUMBER.fullmatch(w)} - KNOWN - said_findings.KNOWN - agreement.NORMAL - QUIET
    if {w for w in ne._unknown(DRUGS.sub(" ", t)) if not re.search(r"\d", w)} - said_findings.KNOWN - agreement.NORMAL - QUIET:
        return False
    if (AGO.search(t) or said_findings.KIN.search(t)) and (VALUES.search(t) or ANY.search(t) or not (COMPLAINT.search(t) or DISEASE.search(t))):
        return False
    eyes = None      # of the subject the parts belong to
    for part in _parts(t):
        here = frozenset(sr.sides(part))
        if _subject(part):
            eyes = here
            if not ANY.search(part) and not VALUES.search(part) and MEASURED_SO.search(re.sub(r"\b(?:narrow|closed) (?:angles?|fissures?|chamber)\b", " ", part)) and not re.search(r"\b(?:sugars?|glucose|pupils?|lids?|puncta)\b", part, I):
                return False
        elif here and _words(part) and not set(_words(part)) <= EYES | GLUE and (eyes is None or here & eyes) or MEASURED_SO.search(part):
            return False
        else:
            eyes = (eyes or frozenset()) | here
    return True


@lru_cache(512)
def _settled(t: str) -> bool:
    """The same for the assessment and the plan, which hold any word: nothing in it may take something back or speak of what was measured, by its name or as "that"."""
    t = TALKED.sub(" ", t)
    named = bool(ANY.search(t) or SOURCE.search(t))
    if STRONG.search(t) or THIS.search(t) or OUTSIDE.search(REFERS.sub(" ", t)) or DID.search(t) or named and (_loud(t) or sr.HEDGE.search(t)) or TAKEN_BACK.search(t) and (sr.sides(t) or re.search(r"\d", t)) or re.search(r"(?<![\d./])[1-9]\d\d(?![\d/])", t) and not _subject(DISEASE.sub(" ", t)):
        return False
    if not named:
        return True
    words = {w for w in _rest(DRUGS.sub(" ", SECTION.sub(" ", t))) if not NUMBER.fullmatch(w)}
    return bool(AHEAD.search(t)) and words <= PLANS or not SOURCE.search(ANY.sub(" ", t)) and words <= KNOWN | said_findings.KNOWN | agreement.NORMAL | STAGES | set(_words(" ".join(DISEASE.findall(t)))) and not re.search(r"\b(?:reading|measure\w*|test\w*|not|low|no)\b", ANY.sub(" ", t), I)


REFERS = re.compile(rf"\b(?:refer\w*|letter|sen[dt]|copy|copies|return\w*|back|follow\w*(?:[- ]up)?|see|seen|continue|appointment|surgery|with|to|for) (?:\w+ ){{0,3}}?(?:an? |the |her |his )?(?:outside |other |referring )?{_WHO}(?:\.? \w+)?", I)


def _beside(sentence: str, words: str) -> bool:
    """Is everything else in the sentence of a result surely about something else?"""
    if words not in sentence:
        return False
    at = sentence.find(words)
    after, end = sentence[at + len(words):], ""
    if m := SECTION.search(after):      # "gonioscopy open both eyes, assessment, glaucoma both eyes, plan, ..."
        after, end = after[:m.start()], after[m.start():]
    parts = [p for p in _parts(sentence[:at] + " , " + after) if _words(p)]
    return _settled(end) and (not parts or _quiet(", ".join(p.strip(" ,;.") for p in parts)))


def _opens(spoken) -> dict[int, int]:
    """For each sentence the one in front of it that opens results of another day or place ("Records from Dr. Smith.")."""
    opened, open_ = {}, None
    for j, s in enumerate(x[:LONG] for x in spoken):
        if open_ is not None:
            opened[j] = open_
        other = _elsewhen(s)
        if other and (SOURCE.search(s) or ":" in s or re.search(r"\b(?:exam|review\w*|seen|visit)\b", s, I)):
            open_ = j
        elif not other and re.search(r"\btoday'?s?\b", s, I):
            open_ = None
    return opened


CHAMBER = re.compile(r"\b(?:chambers?|a/?c)\b", I)


def _cut(sentence: str) -> list[tuple[str, bool]]:
    """(the words about a test in this sentence, is it certain which eye they belong to)."""
    parts, out, k = _parts(sentence), [], 0
    only_eye = [bool(said_findings.EYE_ONLY.match(p)) and bool(sr.sides(p)) for p in parts]
    while k < len(parts):
        names = _tests(parts[k])
        if not names or names == ["gonioscopy"] and not RX["gonioscopy"].search(re.sub(r"\bangles?\b", " ", parts[k])) and said_findings.STRUCTURE.search(re.sub(r"\bangles?\b", " ", parts[k])):
            k += 1                # "anterior chamber deep with open angles" is the exam of the chamber
            continue
        if names == ["gonioscopy"] and k and CHAMBER.search(parts[k - 1]) and not re.search(r"\bgonio|\bon (?:the )?(?:lens|gonio)", sentence, I) and not _tests(parts[k - 1]):
            k += 1                # and so is "anterior chamber deep, angles open both eyes"
            continue
        a, b, clear = k, k + 1, True
        while b < len(parts) and (only_eye[b] and (b + 1 == len(parts) and re.search(r"\d\W*$", parts[b - 1]) or b + 1 < len(parts) and _continues(parts[b + 1], parts[k])) and _is_result(" ".join(parts[k:b + 2])) or _tests(parts[b]) == names and not sr.sides(parts[b]) and re.match(r"\W*(?:no|without|with)\b", parts[b], I) or _continues(parts[b], parts[k]) or b == k + 1 and not _is_result(parts[k]) and _known(parts[b]) and not _tests(parts[b])):
            b += 1
        said = sr.sides(" ".join(parts[a:b]))
        if not said and any(only_eye):      # "right eye, ..., angle open, left eye, ...": only an eye that opens the sentence is surely its own
            if only_eye[0] and a == 1 and not any(only_eye[1:]):
                a = 0
            elif only_eye[-1] and b == len(parts) - 1 and not any(only_eye[:-1]):
                b += 1
            else:
                clear = False
        out.append((" ".join(parts[a:b]).strip(" ,;"), clear))
        k = b
    return out


@lru_cache(8)
def _spoken(text: str) -> tuple[str, ...]:
    return tuple(s.strip() for s in SENTENCES.split(coverage.physician_words(text)) if s.strip())


def _goes_on(n: str, words: str, tests) -> bool:
    """Does the next sentence go on with the result: the other eye ("Gonioscopy right eye open. Left eye closed."), or what was found ("Gonioscopy performed. Open both eyes.")?"""
    n, other = n[:LONG], ANY.search(n) or VALUES.search(n) or TALK.search(n) or TAKEN_BACK.search(n)
    if other or not _is_result(n) and not DISEASE.search(n) or said_findings.STRUCTURE.search((PLACE if INSIDE & set(tests) else CORNEAL).sub(" ", n)):
        return False
    here, before = sr.sides(n), sr.sides(words)
    return bool(EYE_FIRST.match(n) and here and before and not here & before) or not _is_result(words) and not SHOWS.search(words) and not INSIDE & set(tests) and not before


EYE_FIRST = re.compile(r"\W*(?:and |the |in |on |her |his )*(?:right|left|od|os)\b", I)
BACK = re.compile(r"\b(?:nerves?|disc|horseshoe|chamber|cornea|lens|lids?)\b|\b[01]?\.\d+\b", I)


def _mixed(words: str, tests) -> bool:
    """Does it hold words that belong to the exam? Then there is no line to press."""
    left = ANY.sub(" ", words)
    if VALUES.search(left):
        return True
    if not INSIDE & set(tests):
        left = CORNEAL.sub(" ", left)
        return bool(ELSEWHERE_IN_EYE.search(left) or said_findings.STRUCTURE.search(left)) or "color vision" in tests and bool(re.search(r"\b0?\.\d", left))
    return bool({"ultrasound", "electrophysiology"} & set(tests)) and any(BACK.search(p) and sr.sides(p) for p in _parts(left)[1:])      # "B scan right eye normal, left eye horseshoe tear"


AGAINST = {      # what a test did not show | the diagnosis that needs it
    "topography": (r"\b(?:regular|normal)\b", r"\b(?:keratoconus|ectasia)\b"),
    "ultrasound": (r"\b(?:attached|flat|no (?:\w+ )?detachment)\b", r"\bretinal? (?:is )?detach\w*"),
    "angiography": (r"\b(?:no leak\w*|normal)\b", r"\bleak\w*"),
    "seidel": (r"\bnegative\b", r"\bleak\w*"),
    "color vision": (r"\b(?:full|normal)\b", r"\b(?:dyschromatopsia|colou?r (?:defect|loss|blind\w*))\b"),
}


def _speaks_against(tests, words: str, under) -> list[str]:
    """The assessment that the result just dictated cannot have: open angles, and a narrow angle of the same eye in the assessment."""
    def hits(rx: str, t: str) -> set:
        return {e for p in _parts(t) if re.search(rx, p, I) and not re.search(r"\bno(?:t)? (?:evidence of |signs? of )?(?:retinal |wound )?(?:detach|leak|kerato)", p, I) for e in sr.sides(p) or sr.sides(t) or {"OD", "OS"}}
    pairs = [AGAINST[t] for t in tests if t in AGAINST]
    if "gonioscopy" in tests:
        shut, wide = r"\b(?:narrow|closed|occludable)\b", r"\bopen\b"
        pairs += [(wide, r"\bnarrow\W+angles?\b|\bangles?\W+closure\b|\bangles? (?:are |is )?(?:narrow|closed)\b"), (shut, r"\bopen\W+angles?\b")]
    out = []
    for shown, needs in pairs:
        both = hits(shown, words)
        out += [s for s in under if both and (against := hits(needs, s)) and (against <= both if not sr.sides(s) else against & both)]
    return out[:1]


def _numbers_fit(words: str, tests) -> bool:
    """Does each number have its eye, and is it a possible one? "Schirmer 4 right, 6", "Pachymetry 18 right" have to be asked about."""
    eyes = re.findall(r"\b(right|left|both|od|os|ou)\b", words, I)
    named = [frozenset(sr.sides(e) or {"OD", "OS"}) for e in eyes]
    if any(named.count(e) > 1 for e in named) or len(named) > 1 and frozenset({"OD", "OS"}) in named:
        return False
    if re.search(r"\bno\W+(?:\d|right|left)", words, I) or re.search(r"\d\W+(?:or|to)\W+\d", words):
        return False
    parts = _parts(words)
    if any(re.match(r"\W*\d", p) and not sr.sides(p) for p in parts[1:]) and named:
        return False
    for t in tests:
        if t in PER_EYE:
            low, high = PER_EYE[t]
            values = [float(x) for x in re.findall(r"(?<![\d.])\d+(?:\.\d+)?", TIMES.sub(" ", words))]
            if any(not low <= v <= high for v in values) or len(values) > 2 or len(values) > max(len(named), 1):
                return False
    return True


@lru_cache(8)
def pieces(text: str) -> tuple[Piece, ...]:
    """Every result of a test in the physician's words."""
    spoken, found = _spoken(text), []
    sections, begun, now = [], [], False      # is this sentence (or the end of it) under "Assessment" or "Plan"; was it so before the sentence began
    for s in spoken:
        now = now and not EXAM_AGAIN.search(s)
        begun.append(now)
        now = now or bool(SECTION.search(s)) and not EXAM_AGAIN.search(s)
        sections.append(now)
    by_eye = bool(EYE_HEAD.search(coverage.physician_words(text)))      # "Right eye. Gonioscopy open. ... Left eye.": the eye was said as a heading, so it must not be missing
    eyes_in, fixed = {}, {}
    named: dict[tuple, list[int]] = {}      # test -> the sentences that say something about it
    for k, s in enumerate(spoken):
        for t in _tests(s[:LONG]):
            if not CAME_FOR.search(s) and not (TALK.search(s) and not SHOWS.search(s)) and any(w not in EYES | GLUE | DONE_WORDS for w in _rest(s)) and (not sections[k] or re.search(r"\d", s)):
                named.setdefault(_which(t, s), []).append(k)
                eyes_in[k], fixed[k] = frozenset(sr.sides(s)), bool(TAKEN_BACK.search(s))
    opened = _opens(spoken)
    # the sentences that may be about the results: with one of them in the visit no result is written down by itself
    odd = [j for j, x in enumerate(spoken) if not (_settled(x[:LONG]) if sections[j] and begun[j] or INSTRUCTS.match(x) else _beside(x, "") if SECTION.search(x) else _quiet(x[:LONG]))]
    restarts = [j for j, x in enumerate(spoken) if RESTARTS.search(x)]
    loud = [j for j in odd if _loud(spoken[j][:LONG]) or sections[j]]
    for k, whole in enumerate(spoken):
        s = HEADING.sub("", whole)
        if not ANY.search(s[:LONG]) or TEACHES.search(s):
            continue
        after = spoken[k + 1:k + 2]
        for words, clear in ((s, False),) if len(s) > LONG else _cut(s):
            tests, own = tuple(_tests(words)), words
            if tests == ("visual field",) or not tests:
                continue
            joined_on = False
            if after and (n := after[0]):      # "Pachymetry 510 right eye. 515 left eye.", "Pachymetry five hundred ten right. Five fifteen left."
                if NUMBER.search(n) and re.search(r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|hundred)\b", n, I) and all(w in EYES | GLUE | {"and"} or NUMBER.fullmatch(w) for w in _words(n)) \
                        and (not sr.sides(words) & sr.sides(n) or not _is_result(words)) and s.endswith(words[-12:].strip()):
                    words, joined_on = f"{words.rstrip('.')}, {n}" if words.endswith(".") and not n[0].isupper() else f"{words.rstrip('.')}. {n}", True
                elif s.rstrip(".").endswith(words.rstrip(".")) and not sections[k + 1] and _goes_on(n, words, tests):      # one press files both
                    words, joined_on, clear = f"{words.rstrip('.')}. {n}", True, False
            if not _is_result(words) and not SHOWS.search(words) and not (sr.sides(words) and STARTS_WITH.match(words) and not begun[k] and not re.search(r"\b(?:inject\w*|given|done|performed|today)\b", s, I) and not CANCELLED.search(s) and set(_rest(words)) - KNOWN - PLANS - QUIET):      # "Gonioscopy right eye looks odd" is one too
                continue
            left = TIMES.sub(" ", ANY.sub(" ", words))
            if (m := CAME_FOR.search(words)) and not re.search(r"\d", words) and not _is_result(words[m.end():]):      # "Narrow angle evaluation."
                continue
            talk = min((m.start() for rx in (TALK, IF, NOBODY) if (m := rx.search(words))), default=None)
            if talk is not None and not (SHOWS.search(words) or re.search(r"\d", left) or _is_result(words[:talk]) and ANY.search(words[:talk])) or (m := IF.search(s)) and m.start() < s.find(own[:40]) or NOBODY.search(words):
                continue
            also = [] if _beside(s, own) else [whole]
            if also and _elsewhen(s.replace(own, " ", 1)) and len(s) < 300:      # the day or the place stays with the numbers: "On [DATE], gonioscopy was performed, open both eyes."
                words, tests, clear = s, tuple(_tests(s)), False
            eyes, next_ = frozenset(sr.sides(words)), k + 1 + joined_on
            also += [spoken[j] for j in loud if j != k and not (joined_on and j == k + 1) and (j > k or sections[j])][:2]
            also += [spoken[opened[k]]] if k in opened else []
            also += [spoken[j] for t in tests for j in named.get(_which(t, words), ()) if j != k and not (joined_on and j == k + 1) and (fixed[j] or not (eyes_in[j] and eyes and not eyes_in[j] & eyes))][:1]
            also += [spoken[j] for j in (k - 1, next_) if j in odd]
            if next_ < len(spoken) and EYE_FIRST.match(n := spoken[next_]) and INSIDE & set(tests) and eyes and not eyes & sr.sides(n):      # "B scan right eye retina attached. Left eye vitreous hemorrhage."
                also.append(n)
            rest = _parts(s[s.find(own) + len(own):].lstrip(" ,;")) if own in s else []
            if own in s and any(RX[t].search(x) and (not sr.sides(x) or sr.sides(x) & eyes) for t in tests for x in _parts(s.replace(own, " , ", 1))):      # said of the same test in another part
                also.append(whole)
            if INSIDE & set(tests) and rest and eyes and (e := sr.sides(rest[0])) and not e <= eyes:      # "B scan right eye retina attached, macular hole left eye"
                also.append(whole)
            if not re.search(r"\btoday", words, I):
                also += [spoken[j] for j in restarts if j > k][:1]
            also += _speaks_against(tests, words, [x for x, under in zip(spoken, sections) if under])
            no_eye = not by_eye and (all(TESTS[t][1] == "" for t in tests) or set(_rest(words)) <= NEEDS_NO_EYE)
            mixed = _mixed(words, tests)
            plain = clear and _beside(s, own) and not any(_loud(x) for x in also) and not mixed and not begun[k] and not SECTION.search(whole[:max(whole.find(own), 0)]) and not _elsewhen(words) and _known(words) and not TAKEN_BACK.search(s) and talk is None
            sure = plain and not also and bool(eyes or no_eye) and _numbers_fit(words, tests) and set(odd) <= {k, k + joined_on}
            few = len(re.findall(r"\d+(?:\.\d+)?", left)) < 2
            foreign = not_ours(whole) or bool(OTHER_DAY.search(COMPARED.sub(" ", words)) and "today" not in _words(words))
            found.append(Piece(words, tests, eyes, bool(sure), not eyes and not no_eye and few, set(tests) <= OURS and not foreign, k, tuple(x[:LONG] for x in dict.fromkeys(also))[:4], bool(plain), mixed))
    return tuple(found)


def _flat(t: str) -> str:
    return " ".join(_words(t or ""))


def _within(a: str, b: str) -> bool:
    return f" {a} " in f" {b} "


def _typed(findings: dict, dictated: set[str]) -> str:
    """What the physician typed into the box: what is left of it without the dictated pieces."""
    typed = str(findings.get(NOTE) or "")
    here = _flat(typed)
    for words in dictated if here else ():
        if _within(_flat(words), here):
            typed = re.sub(r"\W+".join(map(re.escape, WORD.findall(words))), " ", typed, flags=I)
    return typed


def _held(p: Piece, findings: dict, typed: str) -> bool:
    """Do these words stand in the note: as they were said, inside another box, or as the physician typed them?"""
    if _within(_flat(p.words), _flat(findings.get(NOTE))):
        return True
    says = [w for w in _rest(p.words) if w not in EYES | GLUE | DONE_WORDS]
    if any(_within(_flat(p.words), _flat(str(v))) or f.endswith(("_od", "_os")) and any(RX[t].search(str(v)) for t in p.tests) and says and set(says) <= set(_words(str(v))) for f, v in findings.items() if v and f != NOTE):
        return True
    if (said := _pairs(p.words)) and not p.pick and not p.mixed and len(re.findall(r"\d+(?:\.\d+)?", ANY.sub(" ", p.words))) <= len(said) and said <= {x for s in SENTENCES.split(str(findings.get(NOTE) or "")) for w, _ in _cut(s) for x in _pairs(w)}:
        return True               # "Pachymetry 515 left." again, and "Pachymetry 510 right, 515 left." stands there
    # typed by the physician: it names this test and its eyes
    return any(RX[t].search(typed) for t in p.tests) and p.eyes <= (sr.sides(typed) or set()) and bool(re.search(r"\w{2}", ANY.sub(" ", typed)))


def _dump(findings) -> dict:
    return findings if isinstance(findings, dict) else findings.model_dump()


def _open(text: str, findings) -> list[Piece]:
    f, by = _dump(findings), {}
    for p in pieces(text):
        by.setdefault((p.words, p.ours), []).append(p)      # the same words said twice are answered once
    typed = _typed(f, {words for words, _ in by})
    stands = [p for p in pieces(text) if _within(_flat(p.words), _flat(f.get(NOTE)))]      # a later value of the same test and eye that stands in the note answers the earlier one
    return [p for (_, ours), same in by.items() if not ours and not _held(same[0], f, typed) for p in same if not any(q.at > p.at and q.tests == p.tests and q.eyes >= p.eyes and p.eyes for q in stands)]


def covers(text: str, findings, quote: str) -> bool:
    """Are these words the result of a test that stands under the test results or is asked about here? Then nobody else asks about them."""
    mine, f = _flat(quote), _dump(findings)
    if not mine:
        return False
    if not ANY.search(quote) and said_findings.STRUCTURE.search(quote):
        return False
    try:
        return any(not p.mixed and _within(mine, _flat(p.words)) and (not p.ours or _within(_flat(p.words), _flat(f.get(NOTE)))) for p in pieces(text))
    except Exception as exc:
        log.error("test results were not compared: %s", logsafe.error(exc))
        return False


def added(earlier: str, more: str, old: str | None) -> str | None:
    """What more dictated words bring, to stand behind what is in the box. None: nothing sure is new (the rest is asked about)."""
    alone = {_flat(p.words) for p in pieces(more) if p.sure}      # they often come behind the plan, which ends the exam
    new = [p.words for p in pieces(earlier.rstrip() + "\n" + more) if _flat(p.words) in alone and not p.also and not _within(_flat(p.words), _flat(old))]
    return joined(new) if new and len(joined(new)) + len(old or "") + 2 <= MOST else None


def without(text: str) -> str:
    """The words without the sentences that are nothing but the plain result of a test of its own: "Cornea clear both eyes. Gonioscopy open both eyes." left the cornea
    empty, because the angle might have been said of anything."""
    try:
        whole = {p.words for p in pieces(text) if p.plain and not INSIDE & set(p.tests)}
        return " ".join(s for s in SENTENCES.split(text) if s.strip(" .") + "." not in {w.strip(" .") + "." for w in whole}) if whole else text
    except Exception as exc:
        log.error("test results were not set apart: %s", logsafe.error(exc))
        return text


def is_shown(sentence: str, text: str, findings) -> bool:
    """Is this whole sentence the result of a test that stands in the note or in the question?"""
    s, f = _flat(HEADING.sub("", sentence)), _dump(findings)
    return bool(s) and any(_within(s, _flat(p.words)) and (not p.ours or _within(_flat(p.words), _flat(f.get(NOTE)))) for p in pieces(text))


def clear(result) -> None:
    """The model never writes this field."""
    result.findings.test_results = None
    result.evidence[:] = [e for e in result.evidence if e.field != NOTE]      # the words are their own source


def fill(result, transcript: str) -> None:
    clear(result)
    try:
        f, out = result.findings, []
        for p in pieces(transcript):
            if p.sure and p.words not in out and not any(_within(_flat(p.words), _flat(t)) for t in (f.assessment_text, f.plan_text)) and len(" ".join(out)) + len(p.words) < MOST - 10:
                out.append(p.words)
        if out:
            f.test_results = joined(out)
    except Exception as exc:      # the question asks about every result then
        log.error("test results were not filled in: %s", logsafe.error(exc))
        clear(result)


def joined(lines: list[str]) -> str:
    return " ".join((x[0].upper() + x[1:]).rstrip(" .,;") + "." for x in lines)


def questions(text: str, findings) -> list[sr.Item]:
    try:
        left, odd = _open(text, findings), _odd(str(_dump(findings).get(NOTE) or ""))
        if odd:
            return [("contradiction", FIELD, f"Tests: {odd}")] + ([] if not left else [_asked(left)])
        return [_asked(left)] if left else []
    except Exception as exc:
        log.error("test results were not checked: %s", logsafe.error(exc))
        return [("uncertain", FIELD, "Tests: the dictated test results could not be checked. Please compare the note with your words")]


TWO_WAYS = re.compile(r"\b(?:an[ae]sthe\w*|anesth\w*|without|with|central|peripheral|before|after|first|second|repeat\w*|again|average|mean|i{1,2}|dilated|undilated|superior\w*|inferior\w*|nasal\w*|temporal\w*)\b", I)      # one eye may have two values then


def _odd(box: str) -> str:
    """What cannot be right in the box: two values of one test for one eye ("Pachymetry 510 right. Pachymetry 540 right.", "Gonioscopy narrow both eyes. Gonioscopy open right eye."), or one that no eye has
    ("5400"). All of it, so that an answer never covers a fault that comes later."""
    seen: dict[tuple, str] = {}
    out = []
    for s in SENTENCES.split(_plain_numbers(box)):
        if COMPARED.search(s) or DAY_WORDS.search(s) or TWO_WAYS.search(s):
            continue
        for words, _ in _cut(s):
            for t, e, v in sorted(_pairs(words)):
                if t in PER_EYE and not PER_EYE[t][0] <= float(v) <= PER_EYE[t][1]:
                    out.append(f'"{s.strip()[:LONG]}" cannot be right ({v})')
                elif seen.setdefault((_which(t, words), e), v) != v:
                    out.append(f"two values for the same eye ({'right' if e == 'OD' else 'left'} eye: {seen[_which(t, words), e]} and {v}). Please check which one is right")
    return "; ".join(dict.fromkeys(out))


def _plain_numbers(t: str) -> str:
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)


def _pairs(words: str) -> set[tuple[str, str, str]]:
    """(test, eye, value) for every value whose eye is plain."""
    tests, eyes = _tests(words), sr.sides(words)
    if len(tests) != 1 or VALUES.search(ANY.sub(" ", words)):
        return set()
    t = tests[0]
    if t == "gonioscopy":
        found = {(e, v) for p in _parts(words) for v, rx in (("open", r"\b(?:wide )?open\b"), ("narrow or closed", r"\b(?:narrow|closed)\b")) if re.search(rx, p, I) for e in sr.sides(p) or eyes}
        return {(t, e, v) for e, v in found if len({w for f, w in found if f == e}) == 1}
    if t not in PER_EYE:
        return set()
    bare = TIMES.sub(" ", ANY.sub(" ", _plain_numbers(words)))
    numbers, first = re.findall(r"(?<![\d.])\d*\.?\d+", bare), re.search(r"\d|\b(?:right|left|od|os)\b", bare, I)
    if len(numbers) == 1 and eyes:
        found = {(e, numbers[0]) for e in eyes}
    else:      # "right 510, left 515" or "510 right, 515 left"
        rx = r"\b(?P<e>right|left|od|os)\b(?: eye)?\W{0,3}(?:is |was |at )?(?P<v>\d*\.?\d+)" if first and not first[0].isdigit() else r"(?P<v>\d*\.?\d+)(?: (?:microns?|um|mm|in|on|the|of|for|cells?))* (?P<e>right|left|od|os)\b"
        found = {(next(iter(sr.sides(m["e"]))), m["v"]) for m in re.finditer(rx, bare, I)}
    return {(t, e, f"{float(v) * (1000 if t == 'pachymetry' and float(v) < 1 else 1):.10g}") for e, v in found}


def _asked(left) -> tuple:
    return ("uncertain", FIELD, "Tests: a result was dictated (" + " and ".join(f'"{w}"' for w in dict.fromkeys(p.words for p in left)) + ") but is not in the note")


def lines(text: str, findings) -> tuple[list[dict], list[str]]:
    """What one press puts into the note, word for word (an eye is chosen first where none was said), and what else was said about it."""
    try:
        left = _open(text, findings)
    except Exception as exc:
        log.error("test results were not read: %s", logsafe.error(exc))
        return [], []
    left, mixed = [p for p in left if not p.mixed], [p.words for p in left if p.mixed]
    out = [dict(structure=NOTE, eye=None if p.pick else next(iter(p.eyes)) if len(p.eyes) == 1 else "OU", **({"eyes": ["OD", "OS"]} if p.pick else {}), words=p.words) for p in {p.words: p for p in left}.values()]
    shown = " | ".join(_flat(x["words"]) for x in out)
    return out, [a for a in dict.fromkeys([*mixed, *(a for p in left for a in p.also)]) if not _within(_flat(a), shown)]


# ---------------------------------------------------------------- the claim

NONE = re.compile(r"\b(?:no|without|not|never|none|neither|nor)\b", I)
PERFORMED = re.compile(r"\b(?:done|performed|obtained|taken|completed|captured)\b", I)


def done_today(text: str) -> list[tuple[str, str, str]]:
    """(code, what it is, the words) of every test plainly said to be done here today."""
    spoken, out, open_ = _spoken(text), {}, False
    for k, whole in enumerate(spoken):
        s, before = HEADING.sub("", whole)[:LONG], open_
        open_ = _elsewhen(whole[:LONG])      # "Seen in March. Visual field done.": then this one is not surely of today
        if not ANY.search(s) or IF.search(s) or not_ours(whole) or CANCELLED.search(s) or before and not re.search(r"\btoday\b", s, I):
            continue
        near = " ".join([*spoken[k + 1:k + 2]])
        if CANCELLED.search(near) or refraction.THESE.match(near) and re.search(r"\b(?:was|were|not|outside)\b", near, I) or _elsewhen(near) and not _quiet(near):
            continue
        for part in _parts(s):
            tests = _tests(part)
            here = re.sub(r"\bangles?\b", " ", part, flags=I) if tests == ["gonioscopy"] else part      # an angle may be seen at the slit lamp
            if len(tests) != 1 or not RX[tests[0]].search(here) or DAY_WORDS.search(COMPARED.sub(" ", s)) or said_findings.KIN.search(s):
                continue
            named = RX[tests[0]].search(here)
            if tests == ["topography"] and re.match(r"k", named[0], I):      # keratometry has no code of its own
                continue
            if NONE.search(here[:named.start()]) or re.search(r"\b(?:not|never)\b", here, I) or not PERFORMED.search(part) and (not re.search(r"\btoday'?s?\b", part, I) or re.search(r"\breview\w*", s, I)):
                continue
            if any(w not in KNOWN | {"nerve", "fundus"} and not NUMBER.fullmatch(w) for w in _rest(part)) or TALK.search(part):
                continue
            if sr.in_plan(text, max(text.find(whole), 0) + len(whole)) and not sr.DONE.search(part):
                continue
            if any(CANCELLED.search(x) and RX[tests[0]].search(x) for x in spoken):
                continue
            code, name = TESTS[tests[0]][2:]
            if tests[0] == "OCT":
                n, r = NERVE.search(s), RETINA.search(s)
                if bool(n) == bool(r):
                    continue      # which OCT it was is not said
                code, name = ("92133", "OCT of the optic nerve") if n else ("92134", "OCT of the retina")
            if tests[0] == "ultrasound" and not re.search(r"\bb\W?scan\b", part, I) or tests[0] == "angiography" and re.search(r"\bicga?\b|indocyanine", part, I) or tests[0] == "photos" and not re.search(r"\bphoto", part, I) \
                    or tests[0] == "corneal cells" and re.search(r"confocal", part, I):
                continue
            if code:
                out.setdefault(code, (code, name, part.strip(" ,;.")))
    return list(out.values())


def offers(text: str, *billings) -> list[sr.Item]:
    """A test done today that is not on the claim. The draft's claim counts too: a line the physician has taken off it is not offered again."""
    have = {c.code for b in billings for c in [*b.diagnostics, *b.procedures]}
    return [("uncertain", f"tests[{code}]", f'{name} ({code}): the dictation says it was done today ("{words}"), but it is not on the claim')
            for code, name, words in done_today(text) if not have & (OCT_CODES if code in OCT_CODES else {code} | SAME_BILL.get(code, set()))]


def offered(field: str, message: str) -> dict:
    """The claim line one press adds."""
    return dict(code=field[6:-1], description=message.split(" (")[0] if not message.startswith("Pachymetry") else "Pachymetry")


# ---------------------------------------------------------------- the next visits

KEPT = {"gonioscopy": re.compile(r"\b(?:open|narrow\w*|closed|occludable|grades? (?:\d|zero|one|two|three|four)|shaffer|spaeth|synechiae|pas|recession|cbb|ciliary body|scleral spur|(?:trabecular )?meshwork|slit)\b", I),
        "pachymetry": re.compile(r"(?<![\d./])[3-7]\d\d(?![\d/])|\b0?\.[3-7]\d*\b|\bhundred\b|\b(?:four|five|six) (?:\w+teen|ten|eleven|twelve|(?:twen|thir|for|fif|six|seven|eigh|nine)ty)\b|\b(?:thin|thick|average)\b", I)}
ABOUT_RESULTS = re.compile(r"\b(?:results?|microns?|thickness|angles?|thinner|thicker|wrong (?:chart|patient|person)|other patient|another patient)\b", I)


def _values(sentence: str, going_on=()) -> dict[str, set]:
    """Which of the kept tests has a value in this sentence, and for which eyes. "Gonioscopy unchanged.", "No NVA.", "Steep axis angle 90." have none, so they hide no older one."""
    out: dict[str, set] = {}
    for words in [w for w, _ in _cut(sentence)] or [sentence]:
        for t in KEPT.keys() & set(_tests(words)) or going_on:
            if KEPT[t].search(ANY.sub(" ", words)):
                out.setdefault(t, set()).update(sr.sides(words) or ({"OD", "OS"} if t == "gonioscopy" else set()))
    return out


def of_the_eye(visits) -> list[dict]:
    """The newest signed words about the corneal thickness and the angle of each eye, which hold for the next visits too. visits: newest first, (the test results of the visit, row, the corrections
    of its note, which are (words, row) too). Only words with a value stand in the place of older ones. A correction stands beside the words it speaks about and hides nothing:
    "Yes, gonioscopy was performed." hid a narrow angle."""
    out, known = [], set()
    for words, row, corrections in visits:
        new, blocks = set(), []      # one block: the sentence that names the test and those that go on with it ("Pachymetry right eye 510. Left eye 515.")
        for s in (x.strip() for x in SENTENCES.split(words or "") if x.strip()):
            if tests := KEPT.keys() & set(_tests(s)):
                blocks.append([set(tests), s, _values(s)])
            elif _tests(s):
                blocks.append([set(), s, {}])
            elif blocks:
                more = _values(s, blocks[-1][0])
                blocks[-1][1] += " " + s
                for t, eyes in more.items():
                    blocks[-1][2].setdefault(t, set()).update(eyes)
        shown = []
        for tests, said, values in blocks:
            about = {(t, e) for t, eyes in values.items() for e in eyes}
            if values and (about - known or not about):
                shown.append({**row, "said": said[:LONG]})
                new |= about
        late = [(c.strip(), r) for c, r in corrections if c and ({(t, e) for t, eyes in _values(c).items() for e in eyes} - known or shown and (_values(c) or TAKEN_BACK.search(c) and KEPT.keys() & set(_tests(c)) or not _tests(c) and (ABOUT_RESULTS.search(c) or any(rx.search(c) for rx in KEPT.values())))
                                                                or shown and KEPT.keys() & set(_tests(c)) and not AHEAD.search(c))]
        out += shown + [{**r, "said": c[:LONG]} for c, r in late[-4:]]      # the newest corrections
        known |= new
    return out[:12]
