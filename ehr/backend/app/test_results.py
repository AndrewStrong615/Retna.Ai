"""What a test measured or showed: "Pachymetry 510 right, 515 left.", "Gonioscopy open to scleral spur both eyes." The exam has a place for what the
physician sees; a test result had none, and 19 of 35 dictated ones were neither in the note nor in a question.

- One text, `test_results`, holds the physician's own words with the eye they named. Nothing is sorted into eyes or reworded, so nothing can be sorted wrongly.
- Nothing dictated is written down by itself. Everything said about a test is ONE question: the exact words, and what else was said that may speak about them (_may_speak: when
  in doubt it is shown). One press puts exactly those words into the note. Three versions filed "certain" results alone, the last one only when every sentence of the visit was
  understood. Each reviewer still walked past it with ordinary speech ("The technician mixed the eyes up." after the plan, "Last visit 4 months ago." before the result), and it asked
  at 62 of 70 ordinary visits anyway. Do not bring it back.
- OCT and photos of today that are not certain are not asked about here: their words stand beside the scan (scan_reads.py). Visual fields have boxes of their own (said_findings.py).
- offers(): a test plainly said to be done today that is not on the claim. not_ours(): somebody else's test, which is never put on our claim by the software.
- The software reads these words, never the model: what a provider puts into the field is taken out.
"""
import logging
import re
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache

from . import coverage, logsafe, redness, refraction, said_findings
from . import normal_exam as ne
from . import scribe_review as sr

I = re.I
NOTE, FIELD, CODE, OFFER = "test_results", "findings[tests]", "test_results", "test_done"
MOST = 4000                       # letters of the field
MOST_SHOWN = 8                    # other sentences shown beside the result
LONG = 600                        # letters of a sentence that are looked at
log = logging.getLogger("aetheris.test_results")

# test: its names | ("eye": the eye must be named, "": it may be left out) | the billing code that is certain when it was done here today, what the code is called
TESTS = {
    "gonioscopy": (r"gonio(?!tom|photo)\w*(?: (?:was |done |performed )*with (?:an? |the )?(?:[\w-]+ ){1,2}(?:lens|mirror))?|(?:trabecular meshwork|tm)(?= (?:is |was )?(?:visible|seen))|(?<!canthal )angles?(?! (?:closure|kappa|suspects?|glaucoma|of\b|recession glaucoma|blockers?))|nva|neovasculari[sz]ation of the angle", "eye", "92020", "Gonioscopy"),
    "pachymetry": (r"pachy(?!vessel|choroid)\w*|pachs?|(?:central )?corneal thickness|cent(?:er|ral) thickness|ccts?|c\.c\.t|corneas? (?:measures?|is|are)(?= [3-7]\d\d)", "eye", "76514", "Pachymetry (corneal thickness)"),
    "topography": (r"(?:corneal )?topograph\w*|pentacam|orbscan|galilei|(?:corneal )?(?:tomography|mapping)|(?:auto)?keratometry|k readings?|ks|k\W?max", "eye", "92025", "Corneal topography"),
    "ultrasound": (r"(?:b|a)[- ]?scans?(?: ultrasound)?|" + "".join(f"(?<!{w} )" for w in ("carotid", "thyroid", "renal", "kidney", "abdominal", "pelvic", "breast", "liver", "cardiac", "leg", "neck")) + r"(?:ocular )?(?:ultraso(?:und|nography)|sonogram|echography)(?: biomicroscopy)?|ubm", "eye", "76512", "B-scan ultrasound"),
    "angiography": (r"(?:fluorescein |fundus |icg |indocyanine green ){1,4}angio\w*|(?<!ct )(?<!mr )angiogra(?:m|phy)|iv?fa|fa|icga?", "eye", "92235", "Fluorescein angiography"),
    "schirmer": (r"tear test(?!s)|schirmer'?s?(?: test(?:ing)?)?", "eye", "", ""),
    "tear film": (r"tbut|tear (?:film )?break\W?up(?: time)?", "", "", ""),
    "osmolarity": (r"(?:tear )?osmolarity|tear ?lab", "", "", ""),
    "tear tests": (r"phenol red|inflammadry|mmp\W?9", "", "", ""),
    "corneal cells": (r"endothelial (?:cell )?(?:counts?|density)|cell (?:counts?|density)|specular(?: microscopy)?|confocal(?: microscopy)?", "eye", "92286", "Specular microscopy"),
    "hertel": (r"hertel\w*|exophthalmometr?y?\w*", "eye", "", ""),
    "amsler": (r"amsler(?: grid)?", "eye", "", ""),
    "color vision": (r"colou?r (?:vision|plates?|test\w*)|ishihara(?: plates?)?|hrr|farnsworth\w*|hue tests?|d\W?15", "", "", ""),
    "seidel": (r"seidel(?:'s)?(?: test)?", "eye", "", ""),
    "eye length": (r"axial lengths?|al(?= \d\d\W)|(?:optical )?biometry|iol ?master|lenstar", "eye", "92136", "Biometry"),
    "lid measurements": (r"mrd\W?[12]?(?!\d)|margin(?:al)?(?: to)? reflex distance|levator (?:function|excursion)|levator(?= \d)|palpebral fissures?", "eye", "", ""),
    "stereo": (r"stereo(?:psis|acuity)?(?: test\w*)?(?! photo)|titmus|randot|worth (?:4|four)\W?dots?", "", "", ""),
    "contrast and glare": (r"contrast sensitivity|glare test\w*|brightness acuity(?: test\w*)?|bat(?=,? (?:high|medium|low|20))|glare(?= (?:right |left |both eyes )?20/\d)|potential acuity(?: meter)?|pam(?= 20)", "eye", "", ""),
    "electrophysiology": (r"electroretinogra\w+|(?:mf|pattern |full field )?erg|p?vep|visual(?:ly)? evoked \w+|eog", "eye", "", ""),
    "other tests": (r"cover(?:\W?uncover)? tests?|near point of convergence|npc|cultures?|gram stain|ice (?:pack )?test|ice pack(?: test)?|forced ductions?|meibography|red desaturation|hrt|gdx|tensilon(?: test)?|dye disappearance(?: test)?|jones(?: \w+)? test|atlas maps?|echo(?= shows)|fluorescein (?:study|test)|irrigation of the \w+ (?:lacrimal|tear|punct)\w*(?: system)?|dark adaptation|microperimetry|van herick|corneal hysteresis|tear meniscus|lipi\W?view|cochet\W?bonnet|corneal sensation|naugle|iol (?:calculations?|powers?)|lens power|white to white|anterior chamber depth|(?:phenylephrine|apraclonidine|cocaine) test|diurnal curve|retinoscopy|rose bengal|lissamine(?: green)?|(?:double )?maddox rod|hess (?:chart|screen)|head tilt(?: test)?|snap\W?back test|(?:tear )?lactoferrin|pupillometry|aberrometry|wavefront|impression cytology|(?:corneal|temporal artery|conjunctival|lid) biopsy|(?:vitreous|ac|aqueous) tap|pcr|forced generation|fluorescein dye test", "", "", ""),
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
STATED = re.compile(r"\b(?:is|are|was|were|came back|performed|done)\b.*\b(?:open|narrow|closed|occludable|normal|abnormal|attached|detached|negative|positive|steep|regular|irregular)\b", I)
TALK = re.compile(r"\b(?:return|(?<!came )back|come|follow|see (?:you|me|her|him|them|us)|next|orders?|ordered|schedul\w*|repeat|recheck|get|needs?|will|plan(?:ned)?|consider|recommend\w*|discuss\w*|explain\w*|daily|home|weekly|every|due|when|would|should(?! be open)|may|might|could|refer|"
                  r"ask|continue|bring|request\w*|pending|await\w*|want\w*|let'?s|insurance|cost|consent\w*|before(?! (?:\w+ ){0,2}(?:surgery|laser|lasik)\b)|tomorrow|deferred|declin\w*|refus\w*|not done|here for|instruct\w*|monitor\w*|use|check(?:s|ing)?|if(?! (?:you|i) )|unless(?! s?he looks))\b", I)
IF = re.compile(r"\bif\b(?! (?:you|i) )|\bunless\b(?! s?he looks)|\?|\bcall (?:me|us)\b", I)
TIMES = re.compile(rf"{sr.INTERVAL.pattern}|\b(?:24|30|10|60)\W?(?:2|4)\b|\b\d{{1,2}}/\d{{1,2}}/\d{{2,4}}\b", I)
_WHO = r"(?:doctors?|dr|physicians?|providers?|optometrists?|specialists?|clinics?|hospitals?|offices?|practices?|ophthalmologists?|er|emergency (?:room|department))\b"
OUTSIDE = re.compile(rf"\boutside\b(?! (?:normal|the (?:fovea|macula|arcades?)|of (?:the )?(?:normal|fovea|macula)))|\bosh\b|\belsewhere\b|\bbrought (?:by|in|with|an?|her|his|the|their)\b|\b(?:from|by|at|per) (?:(?!today)\w+'?s? ){{0,3}}?{_WHO}"
                     rf"|\breferring {_WHO}|\b(?:other|another|previous|prior|her|his|retina|old) {_WHO}(?='s\b|’s\b)|\breferral (?:records?|notes?)\b|\boutside records?\b", I)
COMPARED = re.compile(r"\b(?:compared (?:to|with)|unchanged (?:from|since|compared)|stable (?:from|since|compared)|same as|(?:better|worse|less|more|fewer|(?:thinn|thick|small|larg|bigg|great|low|high|dri|wett|flatt|steep)er)\b(?: [a-z]+){0,3} than|(?:improved|decreased|increased|reduced|down|up|changed|progressed|better|worse) from (?=(?:the |her |his |a )?(?:last|prior|previous|baseline|\d))|versus|vs\.?|since)\b[^,;]*", I)
OTHER_DAY = re.compile(r"\b(?:last|previous|prior|yesterday|ago|earlier|old|past)\b|\bin (?:19|20)\d\d\b|\[date\]|\b(?:in |on |from |of )(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\b", I)
CANCELLED = re.compile(r"\b(?:cancel\w*|unable|could(?: not|n'?t)|can(?:not|'?t)|did(?: not|n'?t)|not (?:done|performed|obtained|able|possible)|wasn'?t|reschedul\w*|declin\w*|refus\w*|defer\w*|tomorrow|aborted|broken|down|never|crash\w*|lost|no charge|(?:not|never|don'?t) (?:to be )?bill\w*|(?:non|not)\W?billable|courtesy|free of charge|mother|father|sister|brother|husband|wife|son|daughter|wrong|incorrect)\b", I)
HEADING = re.compile(r"^\W*(?:assessment(?: and plan)?|impression|diagnos[ei]s|a/p|plan|exam(?:ination)?|testing|tests?(?: results?| today)?|imaging|diagnostics|results?|findings|slit lamp|physician)\s*:\s*", I)
SENTENCES = re.compile(r"(?<=[.!?])(?<!\bdr\.)(?<!\bmr\.)(?<!\bms\.)(?<!\bmrs\.)(?<!\bvs\.)\s+|\n+", I)
# ---- what the sentences beside a result may be
VALUES = re.compile(r"\b(?:iop|pressures?|tensions?|vision|visual acuity|acuity|va|bcva|20/\d+|tonometry|applanation|tono\w*|mm\s?hg|pupils?|apd|rapd|motility|versions|eoms?|cup\w*|c/d|refraction|glasses|contact lens\w*)\b", I)
SECTION = re.compile(r"(?:^|[,;]\s*)\W*(?:my |the )?(?:assessment|impression|diagnos[ei]s|a/p|plan)\b(?=\s*[:,;.]|\s+(?:is|and plan)\b|\s*$)|^\W*(?:assessment|impression|plan)\b|^\W*(?:a|p|imp|a&p)\s*:", I)
EXAM_AGAIN = re.compile(r"^\W*(?:on )?(?:exam(?:ination)?|testing|slit lamp|imaging|fundus|findings)\b\s*[:,]", I)
DISEASE = re.compile(r"\b(?:glaucoma|cataracts?|dry eyes?|diabet\w+|retinopathy|degeneration|amd|conjunctivitis|blepharitis|uveitis|iritis|keratitis|keratoconus|hypertensi\w+|pseudophak\w*|myopi\w*|suspects?|dystrophy|edema|"
                     r"ptosis|chalazi\w+|pterygi\w+|strabismus|amblyopi\w+|occlusion|detachment|neuropathy|neuritis|papilledema|syndrome|disease|stenosis|atrophy|holes?|macular|retinal|corneal|abrasion|pseudoexfoliat\w+|pigmentosa|nevus|myasthenia|\w*tropia|bleb|plaquenil|poag|glc|des|kcn|ted|nvg|vh|n?pdr|[bc]?rvo)\b", I)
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
# A sentence with one of these has a subject of its own
COMPLAINT = re.compile(r"\b(?:pain\w*|itch\w*|burn\w*|gritty|dry\w*|tear(?:y|ing)|water\w*|red(?:ness)?|discharge|crust\w*|sore|ache\w*|headaches?|glare|halos?|blurr\w*|floaters?|flash(?:es|ing)?|curtain|loss|lost|trouble|difficulty|double|swell\w*|swollen|puffy|irritat\w*|light sensitiv\w*|photophobia|distort\w*|wavy|"
                       r"complaints?|symptoms?|surgery|surgeries|trauma|injury|drops?|medications?|glasses|contacts?|contact lens\w*|lenses|allerg\w*|asthma|sugars?|a1c|diabet\w*|hypertension|glaucoma|cataracts?|routine|annual|comfortable|happy|well|great|better|worse|stable|slept|woke|poked|scratched|hit|lasik|prk|laser|slt|lpi|iridotomy|status post|post\W?op\w*)\b", I)
DRUGS = re.compile(rf"\b(?:{redness.EYE_DRUG})\b|{ne.ANY_MED.pattern}", I)
TALKED = re.compile(r"\b(?:discuss\w*|explain\w*|understands?|agrees? (?:with|to)|aware of|because of|after|in) (?:all )?(?:of )?(?:this|that|these|those)\b(?! \w*(?:tests?|numbers?|readings?|results?|scans?|measure\w*))|\bthat (?:she|he|they|the patient|there|her|his)\b", I)
THIS = re.compile(r"\b(?:this|that|these|those|everything|none|nothing|(?:it|they|all) (?:was|were|came|is not|are not|done|had|has)|(?:order|get|do|repeat|measure|try|take|check) (?:it|them|one) again|better (?:one|reading|picture|test|look)|repeating|the (?:left|right)(?: one)? (?:looks?|looked|did|was|is|reads?|came))\b", I)
DID = re.compile(rf"\b(?:dr\.? ?\w*|{_WHO})(?: \w+)?(?: \w+)? (?:did|does|took|got|get|gets|measured|had|has|performed|made|sent|gave|checked|obtained|found|noted)\b", I)
# Why she is here, and when she was here last: no test is meant
CAME_FOR = re.compile(rf"\b(?:referred|sent)(?: here| in)?(?: by (?:(?:her|his|the|an?) )?(?:dr\.? \w+|{_WHO}))?(?: for)?\b|\b(?:here|referred|sent|follow[- ]?up|f/u|evaluation|eval) (?:for|of) (?:\w+ )?(?:(?:narrow|closed) )?angles?\b|^\W*narrow angles? (?:evaluation|eval|follow[- ]?up|f/u|check)\b", I)
RESTARTS = re.compile(r"^\W*(?:now|today|on (?:my |our )?exam(?:ination)?(?: today)?)\b", I)      # said behind a result: then that may have been of another day
# What may speak about a result although it names no test: who did it, how it went, that the eyes or numbers were others
SPEAKS = re.compile(rf"{TAKEN_BACK.pattern}|\b(?:(?:do(?:es)? not|don'?t|doesn'?t) (?:mean|make sense|fit|match)|asymmetr\w*|portal|technicians?|techs?|students?|residents?|fellow|mix\w*|switch\w*|swap\w*|flip\w*|revers\w*|backwards|other way|sides|probe|strips?|trust\w*|confiden\w*|confus\w*|confirm\w*|maybe|perhaps|testing|tests|numbers?|measur\w*|readings?|values?|records?|ran out|optometrist(?:'s|’s)|signal|reliab\w*|guess\w*|squeez\w*|"
                    r"cooperat\w*|good (?:look|view|picture|image)|(?:no|poor|limited|partial|better|great) (?:look|view|picture|image)|refus\w*|could(?: not|n'?t)|would(?: not|n'?t)|unable|barely|glimpse|never got|patched|fell|meant|wrong|other (?:lady|man|patient|person|eye)|"
                    r"not (?:done|sure|mine|valid|performed)|don'?t count|copied|carried forward|contacts?|lens(?:es)? (?:in|on|out)|reflex|crying|dilated (?:already|at|when)|an[ae]sthesia|(?:done|taken|measured|came|come|from|were|was) (?:in|by|with|from|on|before|last|at) (?!both|each|the (?:right|left)|right|left))\b", I)
TOPIC = {      # the diagnoses and findings that a result of this test may contradict
    "gonioscopy": r"(?<!open )(?<!open-)angles?|narrow\w*|clos(?:ed|ure)|pac[gs]?|nvg|neovascul\w*|rubeosis|recession|synechi\w*|bombe|(?:shallow|flat) (?:anterior )?chamber|chambers? (?:\w+ )?(?:shallow|flat)|iridotom\w*|lpi|compress\w*|occludable",
    "pachymetry": r"[3-7]\d\d|corneas (?:need|have|are|were|to)|thin\w*|thick\w*|cornea\w* (?:edema|swell\w*)|ectasia|keratoconus|fuchs\w*",
    "topography": r"keratoconus|kcn|ectasia|steep\w*|irregular\w*|cross\W?link\w*|cxl",
    "ultrasound": r"detach\w*|rrd|trd|rd|tears?|vitreous hemorrhage|mass|melanoma|nevus",
    "angiography": r"leak\w*|neovascul\w*|cnv|wet|edema|occlusion|ischemi\w*",
    "seidel": r"leak\w*|perforat\w*", "hertel": r"propto\w*|exophthalm\w*|enophthalm\w*|thyroid|ted|orbit\w*", "lid measurements": r"ptosis|retraction",
    "color vision": r"dyschromatopsia|colou?r|optic neur\w*|pallor", "corneal cells": r"decompensat\w*|fuchs\w*|guttata|dsek|dmek|cell count",
    "amsler": r"wavy|distort\w*|metamorphopsia|grid|scotoma", "schirmer": r"tearing|water(?:y|ing)",
}
LOST_EYE = r"enucleat\w*|eviscerat\w*|prosthe\w*|phthis\w*|anophthalm\w*|blind"
AHEAD = re.compile(r"\b(?:return|rtc|next|repeat|orders?|schedule|in (?:\d+|an?|one|two|three|four|five|six|eight|nine|ten|twelve)|follow|recheck|yearly|annual\w*|every)\b", I)
PER_EYE = {"pachymetry": (350, 750), "corneal cells": (300, 5000), "eye length": (18, 38), "schirmer": (0, 40), "hertel": (8, 40)}


@dataclass(frozen=True)
class Piece:
    words: str                    # as dictated
    tests: tuple
    eyes: frozenset
    pick: bool                    # an eye is needed and none was said
    ours: bool                    # an OCT or photo that may be today's own
    at: int                       # which sentence
    also: tuple = ()              # other sentences that may speak about it
    plain: bool = False           # nothing in doubt but the eye or the number
    mixed: bool = False           # holds words that belong to the exam ("pachymetry 510 right 515 left retina detached left eye"): no line, and the exam keeps its question


def _words(t: str) -> list[str]:
    return [w.lower() for w in WORD.findall(t.replace("’", "'"))]


def _tests(t: str) -> list[str]:
    return list(_named_in(t))


@lru_cache(256)
def _named_in(t: str) -> tuple[str, ...]:
    found = [k for k, rx in RX.items() if rx.search(t)]
    if "OCT" in found and "pachymetry" in found and not re.search(r"\bpach|\bcorneal thick|\bccts?\b", t, I):      # "OCT macula shows central thickness 380"
        found.remove("pachymetry")
    return tuple(found)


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
    if at and "ultrasound" in _tests(of) and not sr.sides(t) and re.search(r"\b(?:attached|flat|detach\w*)\b", t, I):
        return True
    if "gonioscopy" in _tests(of) and re.fullmatch(r"\W*(?:a few|few|some|many|prominent|no) iris processes\W*", t, I):
        return True
    if at and (PLACE.search(of) or _is_result(of) or not {"OCT", "photos", "angiography", "ultrasound"} & set(_tests(of)) or set(_words(t[:at.start()])) - EYES - GLUE):
        return False
    if "contrast and glare" in _tests(of) and re.search(r"\b20/\d", t) and not re.search(r"vision|acuity|\bva\b", t, I):      # "glare testing 20/100 left, 20/30 right"
        return True
    if "other tests" in _tests(of) and re.search("meibography", of, I) and re.search(r"\blids?\b", t, I):
        return True
    if CELL.search(t) and "corneal cells" not in _tests(of) or VALUES.search(t) or not INSIDE & set(_tests(of)) and ELSEWHERE_IN_EYE.search(t):      # "3 plus cell" is the exam of the chamber
        return False
    if not (INSIDE | {"topography"}) & set(_tests(of)) and DISEASE.search(t) and not re.search(r"\d", t):      # "gonioscopy open 360, glaucoma worse right eye"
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


REFERS = re.compile(rf"\b(?:refer\w*|letter|sen[dt]|copy|copies|return\w*|back|follow\w*(?:[- ]up)?|see|seen|continue|appointment|surgery|with|to|for) (?:\w+ ){{0,3}}?(?:an? |the |her |his )?(?:outside |other |referring )?{_WHO}(?:\.? \w+)?", I)


DOUBTS = re.compile(r"\b(?:doubt\w*|meaningless|useless|worthless|should have (?:been|read|said)|not this one|disagree\w*|printout|different (?:name|patient|person)|only (?:the )?(?:right|left)|(?:right|left)(?: eye)? (?:is )?(?:pending|next time)|(?:this|that) was|that is what|questionable (?:quality|result|reading)|jumped around)\b", I)
AGAIN = re.compile(r"\b(?:repeat\w*|recheck\w*|redo\w*|redone|remeasur\w*)\b", I)
THOSE = re.compile(r"\b(?:these|those) (?:are|were|is|was)\b|\b(?:did|had|has|made|took|got|gave|doubt) (?:these|those)\b|\b(?:these|those)\W*$", I)


@lru_cache(4096)
def _may_speak(t: str, tests: tuple, narrow: bool) -> bool:
    """May this sentence of the visit speak about a result of these tests? When in doubt, yes: it is only shown beside it."""
    if SPEAKS.search(t) or DID.search(t) or OUTSIDE.search(REFERS.sub(" ", t)) or re.search(rf"\b(?:{LOST_EYE})\b", t, I) or any(re.search(rf"\b(?:{TOPIC[x]})\b", t, I) for x in tests if x in TOPIC) \
            or "gonioscopy" in tests and narrow and re.search(r"\bopen\W+angle|\bp?oag\b", t, I):
        return True
    if DOUBTS.search(t) or AGAIN.search(t) and sr.sides(t) and not (ANY.search(t) and not any(RX[x].search(t) for x in tests)) and not TIMES.search(t) or THOSE.search(t) and not (DRUGS.search(t) or re.search(r"\bdrops|medic", t, I)) and not TALKED.search(t):
        return True
    if _elsewhen(t) and (SOURCE.search(t) or VALUES.search(t) or not _subject(t)):
        return True
    spoken_number = re.search(r"\d|\b(?:two|three|four|five|six|seven|eight|nine|ten|\w+teen|(?:twen|thir|for|fif|six|seven|eigh|nine)ty|hundred)\b", t, I)
    return not (_subject(t) or TALK.search(t)) and bool(sr.sides(t) or THIS.search(TALKED.sub(" ", t)) or spoken_number and not re.search(r"\byears?\b", t, I))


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


NOT_DONE = re.compile(r"\bnot (?:repeated|done|performed|needed|obtained|taken|available|indicated)\b|\b(?:deferred|declined|refused|cancell?ed)\b", I)
SECTION_INSIDE = re.compile(r"\s+(?:assessment|impression|plan)\b.*", I | re.S)


def _alone(parts) -> int | None:
    """Where the other eye begins in "pachymetry 610, right eye 540": the value in front of it has no eye of its own, and it is surely not that one's."""
    i = next((i for i, p in enumerate(parts) if sr.sides(p)), 0)
    if not i or len(sr.sides(" ".join(parts))) != 1 or not EYE_FIRST.match(parts[i]) or not any(_is_result(p) for p in parts[:i]):
        return None
    return i if set(_words(" ".join(parts[i:]))) - EYES - GLUE else None


def _cut(sentence: str) -> list[tuple[str, bool]]:
    """(the words about a test in this sentence, is it certain which eye they belong to)."""
    parts, out, k = _parts(sentence[:LONG]), [], 0
    only_eye = [bool(said_findings.EYE_ONLY.match(p)) and bool(sr.sides(p)) for p in parts]
    more = lambda b: b < len(parts) and _continues(parts[b], parts[k])      # noqa: E731
    while k < len(parts):
        names = _tests(parts[k])
        if not names or names == ["gonioscopy"] and not RX["gonioscopy"].search(re.sub(r"\bangles?\b", " ", parts[k])) and said_findings.STRUCTURE.search(re.sub(r"\bangles?\b", " ", parts[k])):
            k += 1                # "anterior chamber deep with open angles" is the exam of the chamber
            continue
        if names == ["gonioscopy"] and k and CHAMBER.search(parts[k - 1]) and not re.search(r"\bgonio|\bon (?:the )?(?:lens|gonio)", sentence, I) and not _tests(parts[k - 1]):
            k += 1                # and so is "anterior chamber deep, angles open both eyes"
            continue
        a, b, clear, value_first = k, k + 1, True, None
        if b < len(parts) and not set(_rest(parts[k])) - EYES - GLUE and not only_eye[b] and not _tests(parts[b]) and not TALK.search(parts[b]) and ("seidel" in names or not VALUES.search(parts[b])) and ({"other tests", "seidel"} & set(names) or not _exam(parts[b], names)):
            b += 1                # "gonioscopy, stent well seated both eyes": the test alone, then what it showed, whatever that is
        while b < len(parts) and not (NOT_DONE.search(parts[k]) and PLACE.search(" ".join(parts[b:b + 2]))):      # "FA not repeated today, retina flat both eyes"
            here = " ".join(parts[a:b])
            if only_eye[b]:
                if value_first is None:
                    value_first = _is_result(here) and not sr.sides(here)
                if value_first:                                   # "schirmer, 4, right, 9, left, cornea clear": the eye belongs to the value in front of it
                    again = more(b + 1) and (b + 2 == len(parts) or only_eye[b + 2])
                    if sr.sides(here) or b + 1 == len(parts) or again:
                        b += 1
                        continue
                    clear = False                                 # "pachymetry 540, right eye, cornea clear": the eye of the value or of the cornea?
                    break
                if not more(b + 1) or not _is_result(" ".join(parts[k:b + 2])):
                    break
            elif not (_tests(parts[b]) == names and not sr.sides(parts[b]) and re.match(r"\W*(?:no|without|with)\b", parts[b], I) or more(b) or b == k + 1 and not _is_result(parts[k]) and _known(parts[b]) and not _tests(parts[b])):
                break
            b += 1
        said = sr.sides(" ".join(parts[a:b]))
        if not said and clear and any(only_eye):      # "right eye, ..., angle open, left eye, ...": only an eye that opens the sentence is surely its own
            if only_eye[0] and a == 1 and not any(only_eye[1:]):
                a = 0
            elif only_eye[-1] and b == len(parts) - 1 and not any(only_eye[:-1]):
                b += 1
            else:
                clear = False
        front = ""
        if other := _alone(parts[a:b]):
            named = [m for p in parts[:a] for m in re.finditer(r"\b(?:right|left|od|os)\b[^,;]*", p, I)]
            if b < len(parts) and set(_tests(parts[b])) & set(names):      # "pachymetry 530, left eye clear, pachymetry 520": those words belong to the next one
                b, clear = a + other, False
            elif named and not sr.sides(named[-1][0]) & sr.sides(" ".join(parts[a:b])):      # "Pain left eye, gonioscopy closed 360, right eye open 360": from the first eye on
                front = named[-1][0].strip(" ,;") + ", "
            else:
                clear = False
        out.append((front + SECTION_INSIDE.sub("", " ".join(parts[a:b])).strip(" ,;"), clear))      # "gonioscopy open both eyes plan return in a year"
        k = b
    return out


@lru_cache(8)
def _spoken(text: str) -> tuple[str, ...]:
    return tuple(s.strip() for s in SENTENCES.split(coverage.physician_words(text)) if s.strip())


OF_THE_EXAM = re.compile(r"\b(?:scars?|scarring|guttat\w*|abrasions?|nevus|bleb|erosions?|drusen|lattice|pannus|pterygi\w*)\b", I)


def _exam(n: str, tests) -> bool:
    """Does this name a place or a finding of the exam that the test does not speak of?"""
    left = (PLACE if INSIDE & set(tests) else CORNEAL).sub(" ", n)
    return bool(said_findings.STRUCTURE.search(left)) or not INSIDE & set(tests) and bool(ELSEWHERE_IN_EYE.search(left) or OF_THE_EXAM.search(left) and "corneal cells" not in tests)


def _goes_on(n: str, words: str, tests) -> bool:
    """Does the next sentence go on with the result: the other eye ("Gonioscopy right eye open. Left eye closed."), or what was found ("Gonioscopy performed. Open both eyes.")?"""
    n, other = n[:LONG], ANY.search(n) or VALUES.search(n) or TALK.search(n) or TAKEN_BACK.search(n)
    if other or re.search(r"\b(?:corneas?|iris)\b", n, I) and not re.search(r"\d", n) or not _is_result(n) and not DISEASE.search(n) or _exam(n, tests):
        return False
    here, before = sr.sides(n), sr.sides(words)
    if EYE_FIRST.match(n) and here and before and not here & before:      # another eye with a finding of the retina may be the exam: it is shown beside, and the exam asks about it
        return not (INSIDE & set(tests) and (PLACE.search(n) or ELSEWHERE_IN_EYE.search(n) or OF_THE_EXAM.search(n)))
    return not _is_result(words) and not SHOWS.search(words) and (not before or not here or here <= before)


def _short(n: str, tests) -> bool:
    """"Left closed.", "Left no leakage.", "Closed.": three words at most, a result, and no place of the exam."""
    return len(set(_words(n)) - EYES) <= 3 and _is_result(n) and not (ANY.search(n) or VALUES.search(n) or TALK.search(n) or TAKEN_BACK.search(n) or said_findings.STRUCTURE.search(n) or PLACE.search(n))


EYE_FIRST = re.compile(r"\W*(?:and |the |in |on |her |his )*(?:right|left|od|os)\b", I)
BACK = re.compile(r"\b(?:nerves?|disc|horseshoe|chamber|cornea|lens|lids?)\b|\b[01]?\.\d+\b", I)


def _mixed(words: str, tests) -> bool:
    """Does it hold words that belong to the exam? Then there is no line to press."""
    left = ANY.sub(" ", words)
    if VALUES.search(left):
        return True
    if not INSIDE & set(tests):
        left = CORNEAL.sub(" ", left)
        return bool(ELSEWHERE_IN_EYE.search(left) or said_findings.STRUCTURE.search(left) or OF_THE_EXAM.search(left) and "corneal cells" not in tests or re.search(r"\b(?:dendrite|hypopyon|epithelial defect|mass|abrasion)\b", left, I)) or "color vision" in tests and bool(re.search(r"\b0?\.\d", left))
    return bool({"ultrasound", "electrophysiology"} & set(tests)) and any(BACK.search(p) and sr.sides(p) for p in _parts(left)[1:])      # "B scan right eye normal, left eye horseshoe tear"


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
    opened, named = _opens(spoken), [{t for t in RX if RX[t].search(x)} for x in spoken]
    taken, side = [bool(TAKEN_BACK.search(x)) for x in spoken], [sr.sides(x) for x in spoken]
    bare_word = [bool(re.search(r"[a-z]", x, I)) and not (_subject(x[:LONG]) or TALK.search(x) or SECTION.search(x)) for x in spoken]      # "Different patient.", said later: of whom, or of what?
    restarts = [j for j, x in enumerate(spoken) if RESTARTS.search(x)]
    speaks, same_test = {}, {}      # which sentences of the visit may belong beside a result: worked out once per kind of result, or a long dictation takes seconds
    for k, whole in enumerate(spoken):
        s = HEADING.sub("", whole)
        if not ANY.search(s[:LONG]) or TEACHES.search(s) and not sr.sides(s):
            continue
        for words, clear in ((s, False),) if len(s) > LONG else _cut(s):
            tests, own = tuple(_tests(words)), words
            if tests == ("visual field",) or not tests:
                continue
            joined_on = 0                      # how many sentences behind this one belong to it
            follow, bare = spoken[k + 1:k + 6], not _is_result(words)
            for i, n in enumerate(follow):      # "Pachymetry 510 right eye. 515 left eye.", "Pachymetry five hundred ten right. Five fifteen left."
                if bare and _words(n) and set(_words(n)) <= EYES and i + 1 < len(follow) and re.fullmatch(r"\W*\d+(?:\.\d+)?\W*", follow[i + 1]):      # "Pachymetry. Right eye. 545. Left eye. 550."
                    words = f"{words.rstrip('.')}. {n}"
                elif bare and i and re.fullmatch(r"\W*\d+(?:\.\d+)?\W*", n) and sr.sides(follow[i - 1]):
                    words = f"{words.rstrip('.')} {n}"
                elif NUMBER.search(n) and re.search(r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|hundred)\b", n, I) and all(w in EYES | GLUE | {"and"} or NUMBER.fullmatch(w) for w in _words(n)) \
                        and (not sr.sides(words) & sr.sides(n) or not _is_result(words)) and (joined_on or s.endswith(words[-12:].strip())):
                    words = f"{words.rstrip('.:')}, {n}" if words.endswith((".", ":")) and not n[0].isupper() else f"{words.rstrip('.')}. {n}" if not words.endswith(":") else f"{words} {n}"
                elif i + 1 < len(follow) and _words(n) and set(_words(n)) <= EYES and _short(follow[i + 1], tests) and not sr.sides(follow[i + 1]) or i and set(_words(follow[i - 1])) <= EYES and _short(n, tests) and not sr.sides(n) \
                        or joined_on and EYE_FIRST.match(n) and _short(n, tests) and not sr.sides(n) & sr.sides(" ".join(follow[:i])) \
                        or not joined_on and not INSIDE & set(tests) and _is_result(words) and len(sr.sides(words)) == len(sr.sides(n)) == 1 and sr.sides(words) != sr.sides(n) and _short(n, tests):      # "Gonioscopy. Right open. Left closed.", "Gonioscopy right. Open. Left. Closed."
                    words = f"{words.rstrip('.')}. {n}"
                elif not joined_on and s.rstrip(".").endswith(words.rstrip(".")) and not sections[k + 1] and _goes_on(n, words, tests):      # one press files both
                    words, clear = f"{words.rstrip('.')}. {n}", False
                else:
                    break
                joined_on += 1
            if not _is_result(words) and not SHOWS.search(words) and not (STARTS_WITH.match(words) and not begun[k] and not re.search(r"\b(?:inject\w*|given|done|performed|today)\b", s, I) and not CANCELLED.search(s) and set(_rest(words)) - KNOWN):      # "Gonioscopy right eye looks odd" is one too
                continue
            left = TIMES.sub(" ", ANY.sub(" ", words))
            if (m := CAME_FOR.search(words)) and not re.search(r"\d", words) and not _is_result(words[m.end():]):      # "Narrow angle evaluation."
                continue
            talk = min((m.start() for rx in (TALK, IF, NOBODY) if (m := rx.search(words))), default=None)
            if talk is not None and sr.sides(words) and STATED.search(words) and not IF.search(words) and not NOBODY.search(words):      # "Follow up gonioscopy is open both eyes."
                talk = None
            if talk is not None and not (SHOWS.search(words) or re.search(r"\d", left) or _is_result(words[:talk]) and ANY.search(words[:talk])) or (m := IF.search(s)) and m.start() < s.find(own[:40]) or NOBODY.search(words) and not re.search(r"\d", left):
                continue
            other = s.replace(own, " ", 1)
            before = whole[:max(whole.find(own), 0)]
            narrow = bool(re.search(r"\b(?:narrow|closed)\b", words, I))
            loose = any(set(_rest(x)) - KNOWN and not _subject(x) for x in _parts(other[:LONG]))      # ", not certain", "Her chart says, ..."
            also = [whole] if loose or _may_speak(other, tests, narrow) or _elsewhen(other) or re.search(r":|\bsince\b|\bhistory\b|\bwith\b", before) and not HEADING.fullmatch(before) else []
            named_eye, alone = bool(sr.sides(words)), bool(_alone(_parts(words)))      # before the front of the sentence joins them: "LPI right eye last month, gonioscopy open." names no eye of the angle
            if also and _elsewhen(other) and len(s) < 300:      # the day or the place stays with the numbers: "On [DATE], gonioscopy was performed, open both eyes."
                words, tests, clear = s.rstrip(".") + (words[len(own.rstrip(".:")):] if joined_on else "."), tuple(_tests(s)), False
            eyes, next_ = frozenset(sr.sides(words) if named_eye else ()), k + 1 + joined_on
            if alone or TAKEN_BACK.search(s) and own != s:
                also += [whole, *([spoken[k - 1]] if k and alone and sr.sides(spoken[k - 1]) else [])]
            also += [whole] if not clear and own != s else []
            also += [spoken[opened[k]]] if k in opened else []
            if (tests, narrow) not in speaks:
                may = [_may_speak(x[:LONG], tests, narrow) for x in spoken]
                speaks[tests, narrow] = [j for j, x in enumerate(may) if x], [j for j, x in enumerate(may) if x or bare_word[j]]
            if (tests, eyes) not in same_test:
                same_test[tests, eyes] = [j for j in range(len(spoken)) if named[j] & set(tests) and (taken[j] or not (eyes and side[j] and not side[j] & eyes))]
            before_it, behind_it = speaks[tests, narrow]
            told, said = same_test[tests, eyes], behind_it[bisect_left(behind_it, next_):]
            also += [spoken[j] for j in (k - 1, next_) if 0 <= j < len(spoken) and (_elsewhen(spoken[j]) or not _subject(spoken[j]) and not (sections[j] and SECTION.search(spoken[j])) and not TALK.search(spoken[j]))]
            also += [spoken[j] for j in told[:bisect_left(told, k)] + told[bisect_left(told, next_):]]
            also += [spoken[j] for j in before_it[:bisect_left(before_it, k)] + said]
            if next_ < len(spoken) and EYE_FIRST.match(n := spoken[next_]) and INSIDE & set(tests) and eyes and not eyes & sr.sides(n):      # "B scan right eye retina attached. Left eye vitreous hemorrhage."
                also.append(n)
            rest = _parts(s[s.find(own) + len(own):].lstrip(" ,;")) if own in s else []
            if own in s and any(RX[t].search(x) and (not sr.sides(x) or sr.sides(x) & eyes) for t in tests for x in _parts(s.replace(own, " , ", 1))):      # said of the same test in another part
                also.append(whole)
            if INSIDE & set(tests) and rest and eyes and (e := sr.sides(rest[0])) and not e <= eyes:      # "B scan right eye retina attached, macular hole left eye"
                also.append(whole)
            if own in s and any((sr.sides(x) or NUMBER.search(x)) and not _subject(x) and _words(x) for x in _parts(s.replace(own, " ; ", 1))):
                also.append(whole)
            if not re.search(r"\btoday", words, I):
                also += [spoken[j] for j in restarts if j > k][:1]
            no_eye = clear and not by_eye and not re.search(r"\b(?:right|left|od|os)\b", s, I) and (all(TESTS[t][1] == "" for t in tests) or set(_rest(words)) <= NEEDS_NO_EYE)
            mixed = _mixed(words, tests)
            plain = clear and not mixed and not begun[k] and not SECTION.search(whole[:max(whole.find(own), 0)]) and not _elsewhen(words) and _known(words) and not TAKEN_BACK.search(s) and talk is None
            few = len(re.findall(r"\d+(?:\.\d+)?", left)) < 2
            foreign = not_ours(whole) or bool(OTHER_DAY.search(COMPARED.sub(" ", words)) and "today" not in _words(words))
            found.append(Piece(words, tests, eyes, alone or not eyes and not no_eye and few, set(tests) <= OURS and not foreign, k, tuple(x[:LONG] for x in dict.fromkeys(_first(also)))[:3 * MOST_SHOWN], bool(plain), mixed))
    return tuple(found)


def _first(also) -> list[str]:
    """What takes something back, or names a number or an eye, comes first: when there is too much to show, "She brought her old chart." is left out, not the correction."""
    return sorted(dict.fromkeys(also), key=lambda x: not (TAKEN_BACK.search(x) or re.search(r"\d", x) or sr.sides(x)))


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
    boxes = [(f[-2:].upper(), str(v)) for f, v in findings.items() if v and f != NOTE]
    if any(_within(_flat(p.words), _flat(v)) for _, v in boxes):
        return True
    there = {e for e, v in boxes if e in ("OD", "OS") and says and any(RX[t].search(v) for t in p.tests) and set(says) <= set(_words(v))}
    if there and p.eyes <= there:      # the box of THAT eye: "Chamber right eye shallow with narrow angle. Gonioscopy left eye narrow."
        return True
    if (said := _pairs(p.words)) and not p.pick and not p.mixed and len(re.findall(r"\d+(?:\.\d+)?", ANY.sub(" ", p.words))) <= len(said) and said <= {x for s in SENTENCES.split(str(findings.get(NOTE) or "")) for w, _ in _cut(s) for x in _pairs(w)}:
        return set(says) <= {*_words(str(findings.get(NOTE) or "")), *(w for w in says if NUMBER.fullmatch(w))}      # "Pachymetry 515 left." again, and "Pachymetry 510 right, 515 left." stands there
    # typed by the physician: it names this test and its eyes
    return any(RX[t].search(typed) for t in p.tests) and p.eyes <= (sr.sides(typed) or set()) and _is_result(typed)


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
    try:
        if not pieces(text):      # no test in the whole dictation: most visits, and this is asked for every clause of them
            return False
    except Exception:
        pass                      # reported below
    parts = [x for x in _parts(quote) if not (said_findings.EYE_ONLY.match(x) and sr.sides(x))]
    if len(parts) > 1 and ANY.search(quote):      # "gonio open OU, TBUT 5/6"
        return all(covers(text, findings, x) for x in parts)
    mine, f = _flat(" ".join(parts)), _dump(findings)
    if not mine:
        return False
    if not ANY.search(quote) and (said_findings.STRUCTURE.search(quote) or sr.sides(quote) and (ELSEWHERE_IN_EYE.search(quote) or OF_THE_EXAM.search(quote))):
        return False
    try:
        return any(not p.mixed and not NOT_DONE.search(p.words) and _within(mine, _flat(p.words)) and (not p.ours or _within(_flat(p.words), _flat(f.get(NOTE)))) for p in pieces(text))
    except Exception as exc:
        log.error("test results were not compared: %s", logsafe.error(exc))
        return False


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
    words = words[:LONG]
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
    numbers, first = re.findall(r"(?<![\d.])(?:\d{1,6}(?:\.\d{1,6})?|\.\d{1,6})(?!\d)", bare), re.search(r"\d|\b(?:right|left|od|os)\b", bare, I)
    if len(numbers) == 1 and eyes:
        found = {(e, numbers[0]) for e in eyes}
    else:      # "right 510, left 515" or "510 right, 515 left"
        rx = r"\b(?P<e>right|left|od|os)\b(?: eye)?\W{0,3}(?:is |was |at )?(?P<v>\d{1,6}(?:\.\d{1,6})?|\.\d{1,6})" if first and not first[0].isdigit() else r"(?P<v>\d{1,6}(?:\.\d{1,6})?|\.\d{1,6})(?: (?:microns?|um|mm|in|on|the|of|for|cells?))* (?P<e>right|left|od|os)\b"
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
    beside = [a for p in left for a in p.also]
    left, mixed = [p for p in left if not p.mixed], [p.words for p in left if p.mixed]
    out = [dict(structure=NOTE, eye=None if p.pick else next(iter(p.eyes)) if len(p.eyes) == 1 else "OU", **({"eyes": ["OD", "OS"]} if p.pick else {}), words=p.words) for p in {p.words: p for p in left}.values()]
    shown = " | ".join(_flat(x["words"]) for x in out)
    also = [a for a in dict.fromkeys([*mixed, *_first(beside)]) if not _within(_flat(a), shown)]
    strong = sum(bool(TAKEN_BACK.search(a) or re.search(r"\d", a) or sr.sides(a)) for a in also)
    return out, also[:max(MOST_SHOWN, min(strong, 3 * MOST_SHOWN))]


# ---------------------------------------------------------------- the claim

NONE = re.compile(r"\b(?:no|without|not|never|none|neither|nor)\b", I)
PERFORMED = re.compile(r"\b(?:done|performed|obtained|taken|completed|captured)\b", I)


UNDONE = re.compile(r"\b(?:results? (?:are |were |is )?from|skip\w*|scratch|oh wait|forgot\w*|only (?:did|have|had)|stopped|fell asleep|did not save|not save|estimates?|jammed|not completed|take\b.*\boff|not today|nothing (?:usable|readable)|no cost|freebie|own phone|would(?: not|n'?t)|neither|none of|only the|through|(?:center|hospital|clinic|office|lab|they) did|failed|fail)\b", I)
NO_BILL = re.compile(r"\boff the (?:claim|bill)\b|\bleave (?:that|it|this|those|them) off\b|\b(?:(?:do not|don'?t|not|no|never|without|already|off the) (?:be |to |a |the )?(?:charg\w*|bill\w*)|no second charge|global period|research study|study protocol|for teaching|wrong (?:name|patient|person)|other (?:patient|lady|man))\b", I)


def not_here(s: str) -> bool:
    """An OCT or photos that the offline note maker must not put on the claim: somebody else's, another day's, not done, or a question."""
    return bool(not_ours(s) or NO_BILL.search(s) or NOT_DONE.search(s) or UNDONE.search(s) or re.search(r"\?|\bwill not\b|\bscreening van\b|\bdownstairs\b|\b(?:weeks?|months?|days?|years?) (?:back|ago)\b|\byesterday\b|\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|\bby (?:primary care|the pcp|her pcp|his pcp)\b|\bat (?!our\b|this\b|today|the slit|both|each)[A-Z]\w+", s))


@lru_cache(8)
def done_today(text: str) -> list[tuple[str, str, str]]:
    """(code, what it is, the words) of every test plainly said to be done here today."""
    if not ANY.search(text):
        return []
    spoken, out, open_ = _spoken(text), {}, False
    if NO_BILL.search(text):
        return []
    for k, whole in enumerate(spoken):
        s, before = HEADING.sub("", whole)[:LONG], open_
        open_ = _elsewhen(whole[:LONG]) or bool(re.search(r"\b(?:records?|notes?|chart|report)\b.*\breview\w*|\breview\w*.*\b(?:records?|notes?|chart|report)\b|\brecords? (?:received|came|arrived|here)\b", whole, I)) or before and not re.search(r"\btoday|\bexam\b", whole, I)      # "Seen in March. Visual field done.": then this one is not surely of today
        if not ANY.search(s) or IF.search(s) or not_ours(whole) or TAKEN_BACK.search(s) or UNDONE.search(s) or CANCELLED.search(s) or before and not re.search(r"\btoday\b", s, I):
            continue
        near = " ".join([*spoken[k + 1:k + 2]])
        if TAKEN_BACK.search(near) or CANCELLED.search(near) or UNDONE.search(near) or refraction.THESE.match(near) and re.search(r"\b(?:was|were|not|outside)\b", near, I) or _elsewhen(near):
            continue
        named = {t for t in _tests(s) if (TESTS[t][2] or t == "OCT") and not (t == "gonioscopy" and not re.search(r"\bgonio", s, I))}
        if len(named) > 1 and re.search(r"\b(?:done|performed|completed|obtained) today\W*$", s, I) and set(_rest(s)) <= EYES | GLUE | DONE_WORDS | {"macula", "macular", "optic", "nerve", "nerves", "retina", "we"} and not DAY_WORDS.search(s) and not sr.in_plan(text, max(text.find(whole), 0)):
            asked = [(s, [t]) for t in RX if t in named]                    # "OCT macula, fundus photos and pachymetry done today."
        else:
            asked = [(x, _tests(x)) for x in _parts(s)]
        for part, tests in asked:
            here = re.sub(r"\bangles?\b", " ", part, flags=I) if tests == ["gonioscopy"] else part      # an angle may be seen at the slit lamp
            if len(tests) != 1 or not RX[tests[0]].search(here) or DAY_WORDS.search(COMPARED.sub(" ", s)) or said_findings.KIN.search(s):
                continue
            named = RX[tests[0]].search(here)
            if tests == ["topography"] and re.match(r"k", named[0], I):      # keratometry has no code of its own
                continue
            if NONE.search(here[:named.start()]) or re.search(r"\b(?:not|never)\b", here, I) or not PERFORMED.search(part) and (not re.search(r"\btoday'?s?\b", part, I) or re.search(r"\breview\w*", s, I)):
                continue
            if any(w not in KNOWN | {"nerve", "fundus", "we", "technician", "tech"} and not NUMBER.fullmatch(w) for w in _rest(part)) or TALK.search(part):
                continue
            if sr.in_plan(text, max(text.find(whole), 0) + len(whole)) and not sr.DONE.search(part):
                continue
            if any((CANCELLED.search(x) or UNDONE.search(x) or DAY_WORDS.search(COMPARED.sub(" ", x))) and RX[tests[0]].search(x) for x in spoken):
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

_DIGIT = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)"
_THICKNESS = rf"(?<![\d./])[3-9]\d\d(?![\d/])|(?<![\d./])[3-9]\d\d ?/ ?[3-9]\d\d\b|\b0?\.[3-7]\d*\b|\bhundred\b|\b(?:four|five|six) (?:\w+teen|ten|eleven|twelve|(?:twen|thir|for|fif|six|seven|eigh|nine)ty|{_DIGIT} {_DIGIT})\b"
KEPT = {"gonioscopy": re.compile(r"\b(?:open|narrow\w*|closed|occludable|grades? (?:\d|zero|one|two|three|four)|shaffer|spaeth|[a-e]\d0[rsqc]\w*|synechiae|pas|recession|closure|occluded|plateau|nva|nvi|neovascul\w*|blood|cbb|cb|ss|ciliary body|scleral spur|(?:trabecular )?meshwork|slit)\b", I),
        "pachymetry": re.compile(rf"{_THICKNESS}|\b(?:thin|thick|average)\b", I)}
HIDES = {"gonioscopy": re.compile(r"\b(?:(?<!not )(?<!no )open|(?:not|no longer) (?:narrow|closed|occludable)|narrow\w*|closed|occludable)\b", I), "pachymetry": re.compile(_THICKNESS, I)}      # an older value of the eye is out of date
ABOUT_RESULTS = re.compile(r"\b(?:results?|microns?|thickness|angles?|thinner|thicker|wrong (?:chart|patient|person)|other patient|another patient)\b", I)
SENT = re.compile(r"\b(?:sent|mailed|faxed|emailed|called|billing|billed|insurance|copy)\b", I)


OLD = re.compile(rf"{DAY_WORDS.pattern}|\b(?:history|previously|formerly|initial\w*|original\w*|baseline|once|hx|h/o|first (?:visit|exam|time)|at (?:the )?(?:diagnosis|presentation|referral)|on (?:file|record)|per (?:the )?patient|by (?:patient )?(?:report|penlight)|patient reports?|had been|used to|before|prior to|pre\W?(?:op|lasik|prk|laser|surg|treat|smile|cross)\w*)\b", I)
UNSURE = re.compile(rf"\b(?:edema\w*|swell\w*|swollen|scar\w*|unreliable|estimate\w*|probabl[ey]|possibl[ey]|likely|perhaps|maybe|doubt\w*|questionabl[ey]|uncertain|about|approximately|hard to|hold still|moved|patient'?s report|not (?:sure|certain)|suspect\w*|appears?|seems?|(?:poor|difficult|limited|partial|bad|hazy|brief) (?:view|quality|look|exam|cooperation|fixation)|slit lamp|van herick|attempted|(?:cannot|can not|can'?t|could not) (?:tell|see|say)|for the exam)\b|{NOT_DONE.pattern}", I)
SAYS_NOTHING = EYES | GLUE | DONE_WORDS | set("unchanged stable same as before since last year month visit no change".split())


NO_ANGLE = re.compile(r"\b(?:lpis?|pis?|iridotom\w+|blebs?|tubes?|shunts?|stents?|punct\w+|lids?|sclerostomy) (?:is |are |was |were |wide |widely )*(?:open|closed|patent)\b", I)      # "Gonioscopy narrow right eye, LPI open left eye."


def _values(sentence: str, going_on=()) -> tuple[set, dict[str, set]]:
    """(the kept tests that this sentence says something about, the eyes for which it gives a new value). "Gonioscopy unchanged." says nothing; "Gonioscopy both eyes attempted, open right eye.", "Angles open.",
    a value of another day ("Gonioscopy in 2015 was open both eyes.") and another clinic's or a scan's value leave an older one in place."""
    says, new = set(), {}
    bare = [re.sub(r"\bno (?!longer)[^,;.]*", " ", x, flags=I) for x in _parts(COMPARED.sub(" ", sentence[:LONG]))]
    other = not_ours(sentence) or bool(RX["OCT"].search(sentence)) or bool(UNSURE.search(sentence)) or any(OLD.search(x) and (n in (0, len(bare) - 1) or not any(h.search(x) for h in HIDES.values())) for n, x in enumerate(bare))
    for words in [w for w, _ in _cut(sentence)] or [sentence]:
        for t in KEPT.keys() & set(_tests(words)) or going_on:
            bare = re.sub(r"\bno (?!longer)[^,;.]*", " ", ANY.sub(" ", words), flags=I)
            if KEPT[t].search(ANY.sub(" ", words)) or KEPT[t].search(words) and re.search(r"\bnva\b|neovascul", words, I) or set(_rest(words)) - SAYS_NOTHING:
                says.add(t)
            parts = [NO_ANGLE.sub(" ", x) for x in _parts(bare)]
            for n, part in enumerate(parts) if not other else ():
                if HIDES[t].search(part) and not OLD.search(part) and not TALK.search(part):      # "545 right, 1 year ago 500 left"
                    named = any(sr.sides(x) for x in parts if HIDES[t].search(x))
                    eyes = sr.sides(part) or (set() if named or _alone(parts) else sr.sides(words))      # "530, left eye clear": whose thickness?
                    if not eyes and not named and n and sr.sides(parts[n - 1]) and not HIDES[t].search(parts[n - 1]):
                        eyes = sr.sides(parts[n - 1])
                    new.setdefault(t, set()).update({"OD", "OS"} if t == "pachymetry" and re.search(r"\d ?/ ?\d", part) else eyes)
    return says, new


WRONG = re.compile(rf"{TAKEN_BACK.pattern}|\b(?:wrong|incorrect|not)\b", I)


def _states(c: str) -> bool:
    """Does this sentence of a correction say something about the thickness or the angle, whatever it plans ("Schedule LPI left eye, angle is narrow there.")?"""
    bare = TIMES.sub(" ", c)
    return any(KEPT[t].search(ANY.sub(" ", bare)) or WRONG.search(bare) for t in KEPT if RX[t].search(bare)) and not IF.search(c)


def _corrects(c: str) -> bool:
    """May this sentence of a correction speak about the thickness or the angle of the note? Then it stands beside them."""
    if _states(c):
        return True
    if _values(c)[0] or KEPT.keys() & set(_tests(c)):
        return not AHEAD.search(c)
    return not SENT.search(c) and not _tests(c) and (not _subject(c) and not TALK.search(c) or bool(ABOUT_RESULTS.search(c)) or any(rx.search(c) for rx in KEPT.values()) or bool(SPEAKS.search(c)) and not VALUES.search(c))


def _news(c: str, known: set) -> bool:
    """A correction of a visit whose note holds no such result: worth showing when it gives a value nobody has given since, or takes one back."""
    if eyes := {(t, e) for t, on in _values(c)[1].items() for e in on}:
        return bool(eyes - known)
    return _states(c) and bool({(t, e) for t in KEPT.keys() & set(_tests(c)) for e in ("OD", "OS")} - known)


def of_the_eye(visits) -> list[dict]:
    """The newest signed words about the corneal thickness and the angle of each eye, which hold for the next visits too. visits: newest first, (the test results of the visit, row, the corrections
    of its note, which are (words, row) too). Only words with a value stand in the place of older ones. A correction stands beside the words it speaks about and hides nothing:
    "Yes, gonioscopy was performed." hid a narrow angle."""
    out, known = [], set()
    for words, row, corrections in visits:
        new, blocks = set(), []      # one block: the sentence that names the test and those that go on with it ("Pachymetry right eye 510. Left eye 515.")
        for s in (x.strip() for x in SENTENCES.split(words or "") if x.strip()):
            if tests := KEPT.keys() & set(_tests(s)):
                blocks.append([set(tests), s, *_values(s)])
            elif _tests(s):
                blocks.append([set(), s, set(), {}])
            elif blocks:
                says, more = _values(s, blocks[-1][0])
                blocks[-1][1] += " " + s
                blocks[-1][2] |= says
                for t, eyes in more.items():
                    blocks[-1][3].setdefault(t, set()).update(eyes)
        shown = []
        for _, said, says, values in blocks:
            about = {(t, e) for t, eyes in values.items() for e in eyes}
            eyes = {(t, e) for t in says for e in sr.sides(said) or {"OD", "OS"}} | about
            if says and eyes - known:
                shown.append({**row, "said": said[:LONG]})
                new |= about
        late = [(c.strip(), r) for c, r in corrections if c and shown and _corrects(c)]
        late += [(c.strip(), r) for c, r in corrections if c and not shown and _news(c, known)]
        out += shown + [{**r, "said": c[:LONG]} for c, r in late[-6:]]      # the newest corrections
        known |= new
    return out[:12]
