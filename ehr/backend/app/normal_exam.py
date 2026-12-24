"""One spoken sentence for a normal exam: "Slit lamp exam normal both eyes except 2+ nuclear sclerosis right eye."

Why: the exam came back empty (a structure nobody named is not filled in, and must not be), and what followed "except" was lost
without a question. Doctors say this sentence many times a day.

fill()       after any provider: the structures the sentence covers get the plain word "normal", with that sentence as their source; an
             exception goes to its own structure and eye in its own words.
questions()  what the note still lacks: a lost exception, a sentence that was not clear enough to fill anything from, a structure left
             empty because the dictation also says something else about it, and "exam unchanged" (never copied from an old note).

Rules:
- Pure and deterministic. A field that holds something is never overwritten.
- A sentence fills something only when EVERY word of it is known: a part of the exam, a word for normal, the eye, small words (FILLER). One
  unknown word ("fairly normal", "normal per the ER") and it only raises a question. To allow a wording add WORDS, never relax this rule.
- "Slit lamp" and "anterior" cover the front of the eye only, "dilated" and "fundus" the back only. Pupils, movements and fields are
  measured by the technician and never covered.
- Whatever else the dictation says about a structure, anywhere ("cataract left eye" in the assessment), keeps that structure of that eye empty.
- An exception whose structure or eye is not certain is not filed, and what it may be about is not called normal.
"""
import re
from dataclasses import dataclass, field
from functools import lru_cache

from . import agreement, coverage as cov, exam_details as ed, redness, scribe_review as sr
from .ambient.lexicon import ANY_MED, SYMPTOM_RE

I = re.I
FRONT = ("lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens")
BACK = ("vitreous", "macula", "optic_nerve", "vessels", "periphery")
WHOLE = FRONT + BACK
_EXAM = r"(?: (?:exam(?:ination)?s?|biomicroscopy|findings))*"
# Parts of the exam, longest wording first. The lids are not in the anterior segment, the vitreous is not in the fundus: not claimed.
SCOPES = [(re.compile(rf"\b(?:{p})\b"), f) for p, f in (
    (r"front and (?:the )?back(?: of (?:the |both |your |her |his )?eyes?)?", WHOLE),
    (rf"ant(?:erior)? and post(?:erior)? seg(?:ment)?s?{_EXAM}", WHOLE[1:]),
    (rf"dilated(?: (?:fundus|funduscopic|fundoscopic|retinal|eye|posterior segment))* (?:exam(?:ination)?s?|findings)|on dilation|dilated fundus|dfe|post(?:erior)? seg(?:ment)?s?{_EXAM}|p/s|posterior exam(?:ination)?", BACK),
    (r"posterior poles?", ("macula", "optic_nerve", "vessels")),
    (rf"(?:fundus|fundi|funduscopic|fundoscopic|funduscopy|fundoscopy|ophthalmoscopy){_EXAM}", BACK[1:]),
    (r"back of (?:(?:the|both|your|her|his|right|left|each) )*eyes?", BACK[1:]), (r"front of (?:(?:the|both|your|her|his|right|left|each) )*eyes?", FRONT[1:]),
    (r"retinal? exam(?:ination)?s?|(?<!the other )retinas?(?= (?:(?:looks?|is|are|appears?|both eyes|ou|right eye|left eye|od|os) )*(?:normal|wnl|within|unremarkable))|(?<=normal )retinas?", ("macula", "vessels", "periphery")),
    (rf"ant(?:erior)? seg(?:ment)?s?{_EXAM}|a/s|anterior exam(?:ination)?", FRONT[1:]),
    (rf"slit lamps?(?:'s)?{_EXAM}|sle|biomicroscopy", FRONT),
    (rf"external{_EXAM}", ("lids",)),
)]
EXAM = re.compile(r"\bwith scleral depress(?:ion|ed)\b|\b(?:(?:complete|comprehensive|entire|whole|full|eye|ocular|ophthalmic) )*exam(?:ination)?s?\b")
ELSE = re.compile(r"\b(?:everything else|all else|all other (?:findings|structures)|otherwise|the rest|rest|remainder)\b")
NORMAL = re.compile(r"\b(?:nothing abnormal|within normal limits|wnl|nl|normal|unremarkable|(?:no|without)(?: any)?(?: other)? (?:abnormalit(?:y|ies)|abnormal findings?|pathology))\b")
FILLER = set("""the a an her his their my of in on for at and both eye eyes right left od os ou each bilaterally bilateral is are was were looks look shows show reveals has have with
    she he patient today today's also all completely entirely totally perfectly otherwise else everything rest remainder now physical findings performed done completed again either 360 degrees your so uh um okay well first too notable remarkable positive demonstrates pertinent significant reveals for age""".split())
REMARK = set("which that is are was it this stable unchanged same as before not visually significant asymptomatic noted seen old chronic longstanding only mild today and but more worse greater less than slightly larger denser".split())      # said about the exception just named
# "Slit lamp quiet", "exam negative": not the plain word, so nothing is filled in, but the sentence is not lost either
VAGUE = re.compile(r"\b(?:clear|quiet|clean|healthy|negative|benign|good|fine|okay|ok)\b")
VAGUE_WHOLE = re.compile(r"\b(?:healthy|negative|benign)\b")
# "but" and "with" open an exception too: "slit lamp normal, but mild staining right cornea"
EXCEPT = (r"with the exceptions? of|except(?:ing)?(?: for| that)?|apart from|aside from|other than|save for|outside of|besides|excluding|but for|but with|but|however|though|although|with(?! (?:scleral depress\w+|normal|no|unremarkable|an?y?|the (?:slit|dilat\w+)|tropicamide|her|his|glasses|correction)\b)|with(?= an? (?!normal))|only|just|"
          r"there (?:is|are)")
_NONE = r"(?! (?:any )?(?:other )?(?:abnormal|patholog))"
SPLIT = re.compile(rf"[,;]|\swith(?= no\b{_NONE})|\s(?=without\b{_NONE})|\s[-–—]+\s|\.(?=\s|$)|(?P<but>\b(?:{EXCEPT})\b)", I)
OPENS = re.compile(r"^\W*(?:(?:with the )?except\w*|apart from|aside from|other than|save for|only)\b", I)      # "... both eyes. Except 2+ NS right eye."
MANY = 10
POINTER = re.compile(r"^\W*(?:for )?(?:as |the |what (?:i|was|is|has been) |what )?(?:already |just |otherwise )?(?:follows|following|noted|mentioned|described|stated|said|dictated|above|below)(?: (?:above|below|earlier|already|here|so far))?\W*$", I)      # "except as noted"
# "but she still has floaters", "except she needs new glasses": not an exam finding. Whole pieces of known words only.
NOTICED = set("""she he they the a an some few patient patients still has have had reports complains notes sees of with is are was feels occasional mild intermittent floater floaters flash flashes blurry blurred blur
    vision itch itching itchy burning pain headache headaches glare anxious nervous worried right left eye eyes both her his their in and""".split())
GLASSES = set("""she he the a an for her his needs need new updated glasses refractive error presbyopia presbyopic myopia hyperopia astigmatism mild moderate high low both eyes and vision is reduced pressure pressures iop high higher
    elevated up borderline at of on right left eye od os ou""".split())
SAME = re.compile(r"\b(?:unchanged|no (?:significant |interval |other )?changes?|(?:the )?same|stable|similar)\b")
SURE_SAME = re.compile(r"\b(?:unchanged|no \w* ?changes?|same)\b", I)

# ---------- what makes a whole sentence uncertain ----------
SECTION = re.compile(r"^\W*(?:physician:\s*)?(?:the )?(?:assessment|impression|plan|a/p|diagnos[ie]s)\b", I)
SPOKEN_SECTION = re.compile(r"[,;] (?:assessment|impression)\b(?! (?:of|was|today|by)\b)", I)      # "periphery flat both eyes, assessment, healthy eye exam": what follows is no exam
ELSEWHERE = re.compile(r"\b(?:seen|examined|evaluated|went|visited|checked|looked at)\b.*\b(?:er|emergency|urgent care|outside|elsewhere|optometr\w+|dr|doctor|hospital|walk-in|school|work)\b|"
                       r"\b(?:outside|previous|prior|last|old|her last|his last) (?:records?|exam\w*|notes?|visit|report)\b|\b(?:records?|report|notes?|letter) (?:from|shows?|says?|states?)\b|"
                       r"\bper (?:dr|the|her|his|their|patient|outside|report|er|optometr\w+)\b", I)
LIKEWISE = re.compile(r"^\W*(?:the |and |his |her )*(?:(?:right|left|other|fellow|second) eyes?|od|os)\b\W*(?:is |was |looks? |are )?(?:the |much the |about the )?(?:same|ditto|identical|likewise|similar|as well|too)\b", I)      # "Left eye same except pterygium"
THAT_WAS = re.compile(r"^\W*(?:(?:that|this|it)(?:'s| was| is from)|(?:that|those|these)(?:'s| is| are| were) (?:from|the findings|her|his|an old|old))\b", I)
TAKEN_BACK = re.compile(r"\bscratch (?:that|this|the last|it)\b|\b(?:ignore|delete|disregard|erase|remove|undo|change|redo|correct) (?:that|this|the last|it)\b|\b(?:switch|swap) (?:that|those|them|the eyes)\b|\bmisspoke\b|\bstart (?:over|again)\b|\bnot (?:really|quite|exactly|entirely|completely)\W*$|\bmy mistake\b|\bexcuse me\b|\bapolog\w+|\boops\b|\bchange (?:left|right) to\b|\bwrong (?:patient|chart|eye)\b|\bold note\b|\bcopied\b|\b(?:technician|tech|resident|scribe|student|dr|doctor) \w* ?(?:wrote|found|noted|documented|said|exam\w*)\b", I)
NO_VIEW = re.compile(r"\b(?:(?:unable to|could ?n[o']t|cannot|can't|did ?n[o']t|difficult to|hard to|impossible to) (?:\w+ )?(?:see|look|check|get)\b|obscur\w+|as far as i (?:can|could)|(?:not|poorly|barely) (?:well )?(?:seen|visible|examined|checked)|(?:is|was|stays|under a?) ?patch(?:ed)?|prosthe\w+|enucleat\w+|eviscerat\w+|phthis\w+|anophthalm\w+|(?:artificial|glass|blind) eye|eye (?:is|was) (?:removed|blind|lost)|"
                     r"blind (?:in )?(?:the |his |her )?(?:right|left)|blind (?:right|left)|(?:lost|losing|missing) (?:the |his |her |their )?(?:right|left) eye|shell in|scleral shell|monocular|has (?:only )?one (?:good )?eye|one eye only|one[- ]eyed|(?:no|poor|limited|hazy|partial|incomplete) (?:\w+ )?(?:view|exam\w*|cooperation)|uncooperative|(?:would|will|did)(?: not|n[o']t) let|only (?:the )?posterior pole|"
                     r"(?:unable to|could ?n[o']t|cannot|can't|not) (?:be )?(?:examin\w+|assess\w*|visuali[sz]\w+|view\w*)|(?:could ?n[o']t|cannot|can't) be seen|(?:exam|view|fundus|slit lamp|segment) (?:was |is )?(?:limited|difficult|deferred|incomplete)|telehealth|video visit)\b", I)
ONE_EYE = re.compile(r"\bonly (?:\w+ )?(?:examined|looked at|checked|saw|did) (?:the )?(?P<a>right|left)\b|\b(?:examined|looked at|checked|here for|seen for) (?:\w+ )?(?P<b>right|left) (?:eye )?only\b|"
                     r"\bonly (?:the )?(?P<c>right|left)\b[^.;]*\bdilat\w+|\bdilated? (?:only |just )?(?:the )?(?P<d>right|left)\b(?! (?:fundus|exam|eye (?:exam|fundus)))|\b(?P<e>right|left) eye (?:is |was )?(?:only )?dilated\b(?! (?:exam|fundus|eye|retinal))", I)
UNDILATED = re.compile(r"\b(?:un|non-?)dilated\b|\b(?:not|no|without|declin\w+|defer\w*|refus\w+) (?:\w+ )?dilat\w+|\b(?:dilat\w+|fundus|posterior segment|dfe) (?:\w+ ){0,2}(?:not done|held|skipped|declin\w+|defer\w*|refus\w+|next)", I)
RETINA = re.compile(r"\b(?:(?:sub|intra|pre|chorio)?retin\w+|choroid\w*|fundus)\b", I)      # somewhere at the back, no structure named
NOT_NORMAL = re.compile(r"\b(?:not|n't|isn't|aren't|never|hardly|far from) (?:\w+ )?(?:normal|good|clear|healthy|unremarkable|quiet|fine)\b", I)
STILL_THERE = re.compile(r"\b(?:not|n't|never|nearly|almost|partly|mostly|incompletely) (?:yet |completely |fully |quite |entirely )*(?:healed|gone|resolved|cleared|closed)\b|\bno (?:\w+ ){0,2}(?:change|improvement|progression|growth|increase|decrease|worsening|enlargement|extension|spread|bleeding|leakage) (?:in|of|from|to)\b|\bmost of the\b|\bno infection of\b|\bno doubt\b|\bnot (?:much|many)\b|\bno new\b(?=.*\b(?:old|persist\w*|remain\w*)\b)|\bno (?:natural |crystalline )?(?=(?:lens|iris|cornea|eye|macula|foveal reflex|light reflex|red reflex|lashes|eyelashes)\b\W*(?:$|(?:in|on|of|at|right|left|od|os|both|seen|visible|present|centrally|nasally|temporally)\b))", I)
EYE_HEAD = re.compile(r"^\W*(?:the )?(?:right eye|left eye|od|os)\W*(?:[:,.]|$)", I)
MEASURED = re.compile(r"\b(?:pressures?|iop|visions?|acuity|va|pupils?|motility|eoms?|(?:visual )?fields?)\b", I)
_KIN = r"(?:mother|father|mom|dad|parents?|brothers?|sisters?|siblings?|aunts?|uncles?|grand\w+|son|daughter|cousins?)"
# somebody else's eyes, up to where the sentence comes back to the patient: "mother had glaucoma and he has lattice"
_SICK = r"(?:glaucoma|(?:age-related )?macular degeneration|amd|cataracts?|diabetes|hypertension|retinal detachments?|keratoconus|retinitis pigmentosa|blindness|strabismus|a lazy eye|lazy eye)"
# it ends where anything may be the patient's again: an eye, a grade, a number, she, the exam, another finding after a comma
_ON = (rf"(?!\.(?:\s|$)|;|,(?! (?:and |or )?{_SICK}\b(?![^.,;]*\b(?:eyes?|maculas?|od|os|ou|right|left)\b))|\d|\b(?:slit lamp|sle|dfe|dilated|fundus|anterior segment|assessment|impression|plan|he|she|they|the patient|patient|today|now|i|we|"
       r"(?:but|and) (?:her|his|the|an?|has|had|is|exam)|her (?:left|right|own|exam|eyes?)|his (?:left|right|own|exam|eyes?)|right|left|both|od|os|ou|few|some|small|tiny|large|trace|mild|moderate|severe|dense|early|one|two|three|four|there (?:is|are)|cups?|c/d)\b)")
RELATIVE = re.compile(rf"\bfamily (?:ocular |eye )?history\b(?:(?!\bexam){_ON}.)*|\b{_KIN}(?:'s\b| (?:and {_KIN} )?(?:had|has|have|with|went|is blind|lost|was|were)\b)(?:{_ON}.)*|\b(?:in|of) (?:her|his|the|their) {_KIN}\b", I)
SAME_AS = re.compile(r"\b(?:and|as) (?:so )?(?:does|has|is|do|have) (?:she|he|the patient|patient)\b", I)
RUNS_ON = re.compile(rf"{_SICK}(?= (?!(?:and|or|in|on|at|with|from|as|too|also|since|for|who|which|when|if|before|after|disease|surgery|suspect|treated|only|maternal\w*|paternal\w*|years?|age|{_KIN})\b)\w)", I)


def _blank_relatives(text: str) -> str:
    """The text without what belongs to a relative, every other character in its place."""
    def cut(m: re.Match) -> str:
        if SAME_AS.search(text[m.end() - 20 if m.end() - m.start() > 20 else m.start():].split(".")[0]):      # "Mom has cataracts and so does she"
            return m[0]
        end = n.end() if (n := RUNS_ON.search(m[0])) else len(m[0])                             # "mom has glaucoma nerves are cupped"
        return " " * end + m[0][end:]
    return RELATIVE.sub(cut, text)


NO_DISEASE = re.compile(r"\bno (?:evidence of |signs? of |any )?(?:diabetic |hypertensive )?(?:retinopathy|maculopathy|macular edema|changes|toxicity)(?:,? (?:or|and) (?:diabetic |hypertensive )?(?:retinopathy|maculopathy|macular edema|changes|toxicity))?\b", I)
GAUGE = re.compile(r"\b(?:mrd\W?[12]?|margin reflex distance|levator function|corneal thickness|cct|pachymetry|tbut|tear break\W?up|schirmer\w*|axial lengths?|keratometry|refraction|confrontation)\b", I)      # a number at the lamp, no finding
TALK = re.compile(rf"{cov.REFERRAL.pattern}|{cov.MED_CUE.pattern}|{cov.RETURN.pattern}|\b(?:order|schedule|repeat|plan|discuss\w*|surgery|evaluat\w+|here for|drops?|specialist|clinic|service|yearly|annual|monthly|routine)\b", I)

# ---------- which structure words are about ----------
NAMES = {k: re.compile(rf"\b(?:{p})\b", I) for k, p in {
    "lids": r"meibomian glands?|(?:eye)?lids?|(?:eye)?lash(?:es)?", "conjunctiva": r"(?:sub)?conj\w*|sclera\b|scleral(?! (?:lens|depress|spur|show))", "cornea": r"corneas?|corneal", "anterior_chamber": r"(?:anterior |(?<!posterior ))chambers?|a/?c",
    "iris": r"iris(?:es)?|irides", "lens": r"(?<!contact )(?<!scleral )(?<!spectacle )(?<!progressive )lens(?:es)?|cataracts?|pc ?iol|iol|pseudophak\w+|aphak\w+",
    "vitreous": r"vitre\w+", "macula": r"macul\w+|(?:sub|para|peri)?fove\w+", "optic_nerve": r"(?<!sixth )(?<!third )(?<!fourth )(?<!facial )(?<!cranial )(?:optic )?nerves?(?! pals)|(?:optic )?dis[ck]s?|cups?|cupping|cup to disc|c/d|c to d|venous pulsations?|svps?",
    "vessels": r"(?<!new )(?<!blood )vessels?|arcades?|arteriol\w+|venules?|vasculature", "periphery": r"periphery|peripheral (?=retina|laser|drusen|lattice|ha?emorrh|holes?|tears?|scars?|pigment|detach|degener|nevus)"}.items()}
NAMES_ANY = re.compile("|".join(rx.pattern for rx in NAMES.values()), I)
_RET = ("macula", "vessels", "periphery")
MORE = [(n, re.compile(rf"\b(?:{p})\b", I), f) for n, p, f in (      # findings exam_details.py has no row for, and what a disease is a disease of
    ("arcus", r"arcus", ("cornea",)), ("map dot dystrophy", r"map[- ]dot\w*(?:[- ]fingerprint)?|abmd|ebmd", ("cornea",)), ("dermatochalasis", r"dermatochalasis", ("lids",)), ("telangiectasia", r"telangiectasi\w+", ("lids", "macula")),
    ("bleb", r"blebs?", ("conjunctiva",)), ("iridotomy", r"(?:patent )?(?:iridotomy|lpi)", ("iris",)), ("asteroid hyalosis", r"asteroid\w*(?: hyalosis)?", ("vitreous",)), ("peripapillary atrophy", r"peripapillary atrophy|ppa", ("optic_nerve",)),
    ("cobblestone", r"cobblestone\w*|paving ?stone\w*", ("periphery",)), ("laser scars", r"laser (?:scars?|marks?|spots?)|prp", ("periphery", "macula")), ("lens implant", r"pc ?iols?|iols?|pseudophak\w+|(?:intraocular )?lens implants?", ("lens",)), ("dry eye", r"dry eyes?|tear film (?:is |was |looks? )?(?:a (?:little|bit) )?(?:poor|thin|low|reduced|unstable)|poor tear film|tear lake (?:is )?low", ("lids", "conjunctiva", "cornea")),
    ("retinal hemorrhage", r"(?:(?:intra|pre|sub)?retinal|macular|dot|blot|flame)(?:[- ](?:dot|blot|flame|shaped|and|retinal))* ha?emorrhages?", _RET), ("hemorrhage", r"ha?emorrhages?|heme|(?<!or )(?<!and )blood(?! (?:tests?|work|draw|sugar|pressure|thinners?|glucose|vessels?|count))", ("vitreous", "optic_nerve", *_RET, "conjunctiva")),
    ("edema", r"o?edema\w*", ("lids", "cornea", "macula", "optic_nerve")), ("fluid", r"(?:(?:sub|intra)retinal )?fluid|[si]rf", ("macula",)), ("retinal tear", r"(?:retinal|flap|horseshoe) tears?", ("periphery",)),
    ("retinal detachment", r"(?:(?:tractional|rhegmatogenous) )?retinal detachments?|trd", ("periphery",)), ("detachment", r"(?<!vitreous )(?<!epithelial )detachments?|detached", ("periphery", "macula")), ("hypopyon", r"hypopyon", ("anterior_chamber",)), ("hyphema", r"(?:micro-?)?hyphema", ("anterior_chamber",)),
    ("subconjunctival hemorrhage", r"subconj\w* (?:ha?em\w*|bleed\w*)", ("conjunctiva",)), ("vitreous hemorrhage", r"vitreous ha?em\w*", ("vitreous",)), ("disc hemorrhage", r"dis[ck] ha?em\w*", ("optic_nerve",)),
    ("pseudoexfoliation", r"pseudo-?exfoliat\w+|pxf|pxe|pex", ("lens", "iris")), ("pigment dispersion", r"pigment(?:ary)? dispersion", ("cornea", "iris", "anterior_chamber")), ("dystrophy", r"fuchs\w*|dystroph\w+|salzmann\w*|recurrent erosions?|(?:epithelial )?basement membrane", ("cornea",)),
    ("zoster or herpes", r"zoster|shingles|hsv|vzv|herpe\w+", ("lids", "conjunctiva", "cornea")), ("exposure", r"exposure kerat\w+|kerat(?:itis|opathy)", ("cornea",)), ("corneal graft", r"grafts?|transplants?|pkp?|dsa?ek|dmek|dalk|kpro", ("cornea",)),
    ("open globe", r"open globe|ruptured globe|perforat\w+|lacerat\w+", FRONT), ("cellulitis", r"cellulitis", ("lids",)), ("red eye", r"(?:pink|red) eyes?|conjunctivitis|scleritis|episcleritis|ciliary flush", ("conjunctiva",)),
    ("retinal sign", r"roth spots?|cherry[- ]red(?: spots?)?|bone spicul\w+|angioid streaks?|snow ?(?:bank\w*|balls?)|choroidals|choroidal (?:effusions?|detachments?|folds?|rupture)|retinal (?:folds?|whitening)|(?:sub|pre)retinal blood|commotio(?: retin\w+)?|macula[- ]off|star folds?", _RET),
    ("corneal sign", r"krukenberg\w*(?: spindles?)?|kayser\W?fleischer(?: rings?)?|pannus|ectasia|(?:loose |broken )?(?:suture|stitch)(?:es|s)?(?: (?:loose|broken|exposed))|loose (?:suture|stitch)(?:es|s)?", ("cornea",)), ("lens sign", r"zonul\w+(?: \w+)?|vacuoles?|water clefts?", ("lens",)), ("iris sign", r"iridodialysis|iridodonesis|sphincter tears?", ("iris",)),
    ("flat chamber", r"(?:chamber|a/?c) (?:is |was )?flat|flat (?:anterior )?chambers?", ("anterior_chamber",)), ("deep cup", r"(?:cup|dis[ck]|nerve)s? (?:is |are |looks? )?(?:deep|full)|(?:deep|full) (?:cup|dis[ck])s?", ("optic_nerve",)),
    ("defect", r"(?<!pupillary )(?<!field )(?<!layer )(?:epi(?:thelial)? )?defects?|verticillata|whorls?|filaments?|gap(?:ed|ing)|dellen?|ingrowth|scratch(?:es)?", ("cornea",)), ("phlyctenule", r"phlycten\w+", ("conjunctiva", "cornea")), ("narrow chamber", r"angles? (?:\w+ ){0,4}(?:tight|closed|occludable|crowded)|closed angles?|van herick(?: (?:grade )?(?:one|two|[12]))?", ("anterior_chamber",)),
    ("odd pupil", r"pupils? (?:\w+ ){0,3}(?:bound|irregular|peaked|distorted|oval|stuck)\w*|(?:irregular|peaked|distorted|oval) pupils?|synechia\w*", ("iris",)), ("capsule", r"(?:posterior )?capsular changes", ("lens",)), ("hyaloid", r"persistent (?:fetal |hyaloid)\w*", ("vitreous", "lens")), ("conjunctival spot", r"concretions?|melanosis", ("conjunctiva",)),
    ("retinal change", r"reticular degeneration|demarcation lines?|salt and pepper(?: changes)?|elschnig spots?|wrinkling|box ?car\w*", _RET), ("deposit", r"deposits?|bumps?", FRONT), ("leukocoria", r"leukocoria|white pupils?|pupils? (?:is |looks? )?white", ("lens", "vitreous", "macula", "periphery")), ("optic pit", r"optic (?:nerve )?pits?|dis[ck] pits?", ("optic_nerve",)),
    ("coloboma", r"coloboma\w*", ("iris", "optic_nerve", *_RET)), ("bull's eye", r"bull'?s?[- ]eye\w*|disciform", ("macula",)), ("spots", r"(?:(?:yellow|yellowish|white|whitish|dark|pigmented|red|brown) )+(?:spots?|dots?|flecks?|patch(?:es)?)|whitening|tufts?", _RET),
    ("lid sign", r"stys?|demodex|xanthelasma\w*|(?:plugged|capped|inspissated) (?:meibomian )?glands?", ("lids",)), ("vessel sign", r"copper wiring|silver wiring|sea fans?|hypertensive changes|fibrosis|fibrovascular\w*", _RET), ("pseudopapilledema", r"pseudopapill\w+", ("optic_nerve",)), ("heterochromia", r"heterochrom\w+", ("iris",)),
    ("endophthalmitis", r"(?:end|pan)ophthalmitis", ("anterior_chamber", "vitreous")), ("tumor", r"melanomas?|tumou?rs?|metasta\w+|hemangioma|osteoma", ("macula", "periphery", "iris", "conjunctiva")), ("chorioretinal disease", r"histo(?:plasmosis)?|poh?s|toxoplasm\w+|choroiditis|chorioretinitis|choriocapillaritis|retinitis|vasculitis|stargardt\w*|coats|best(?:'s)? disease|lacquer cracks?|birdshot", _RET),
    ("myopic or tessellated fundus", r"myopic degeneration|tessellat\w+|blonde fundus|staphyloma", ("macula", "periphery", "optic_nerve")), ("vitreomacular adhesion", r"vitreomacular\w*(?: \w+)?|vma", ("macula", "vitreous")), ("retinopexy", r"retinopexy|cryo\w*|buckle", ("periphery",)),
    ("peripheral change", r"chrpe|snail track\w*|white without pressure|wwop|pavingstone", ("periphery",)), ("disc asymmetry", r"(?:nerve|disc|cup\w*) asymmetry|tilted|drance", ("optic_nerve",)), ("corectopia", r"corectopia|peaked|irregular pupil\w*", ("iris",)),
    ("angle closure", r"narrow angles?|angle[- ]closure|occludable", ("anterior_chamber",)), ("infiltrate", r"infiltrates?", ("cornea",)), ("dendrite", r"dendrit\w+", ("cornea",)), ("ulcer", r"ulcers?", ("cornea",)), ("epithelial defect", r"epithelial defects?", ("cornea",)), ("staining", r"stain(?:s|ing|ed)?|uptake", ("cornea", "conjunctiva")),
    ("neovascularization", r"neovascular\w*|new vessels|nv[dei]", ("iris", "optic_nerve", *_RET)), ("retinopathy", r"retinopathy|n?pdr|non-?proliferative", _RET), ("macular degeneration", r"a?r?md", ("macula",)),
    ("glaucoma", r"glaucoma\w*|poag", ("optic_nerve",)), ("vein or artery occlusion", r"[bch]r[va]o", _RET), ("blepharitis", r"blepharitis", ("lids",)), ("uveitis", r"uveitis|iritis", ("anterior_chamber",)))]
# how the exam may hold them under the structure itself: "vitreous: dense hemorrhage"
HELD = {n: re.compile(rf"\b(?:{p})\b", I) for names, p in (("retinal hemorrhage|subconjunctival hemorrhage|vitreous hemorrhage|disc hemorrhage|hemorrhage", r"ha?em\w*|bleed\w*|blood|dbh|sch|vh"), ("retinal tear", r"tears?|breaks?|hst"),
        ("retinal detachment|detachment", r"\w*detach\w*|rd|trd|rrd"), ("lens implant", r"\w*iols?|\w*phak\w+|implants?"), ("corneal graft", r"grafts?|transplants?|\w*kp|ds\w*ek|dmek"), ("staining", r"\w*stain\w*|spk|pek|uptake|epithelial defect|abrasion|ulcer"),
        ("neovascularization", r"\w*neovasc\w*|nv\w*|new vessels|rubeosis|cnv\w*"), ("laser scars", r"laser\w*|prp|scars?")) for n in names.split("|")}
ROWS = [(n, said, held, (fam,)) for fam in WHOLE for n, said, held in ed.FINDINGS[fam]] + [(n, rx, HELD.get(n, rx), f) for n, rx, f in MORE]
DISEASES = [(rx, fam) for fam, rx, *_ in agreement.PAIRS]
DIAGNOSES = {"retinopathy", "macular degeneration", "glaucoma", "blepharitis", "uveitis", "dry eye", "zoster or herpes", "chorioretinal disease"}      # the exam shows them by other words
# words that sound like a structure or a finding and are none: contact lenses, tears one cries
SOUNDS_LIKE = re.compile(r"\b(?:contact|scleral|bandage|soft|rigid|daily|monthly|weekly|disposable|toric|new|his|her|their|my|in|with|wears?|wearing|overnight) lens(?:es)?\b(?! (?:has|have|shows?|is|are|\d|with|exam))|\blens(?:es)? (?:centers?|moves?|wear\w*|hygiene|case|solution|overnight|fits?|fitting)\b|"
                         r"\b(?:artificial|basal|reflex|free|use|using|uses) tears?\b|\btears?\W+(?:break|menisc|production|duct|osmol|(?:film|lake)(?! (?:is |was |looks? )?(?:a (?:little|bit) )?(?:poor|thin|low|reduced|unstable)))\w*|\btearing\b|(?<=plan: )tears\b|\band tears\b(?! or)|\bdis[ck] (?:diameters?|areas?)\b|\bno (?:light|new) \w+\b|"
                         r"\b(?:retinal? (?:detachment|tear)|rd|rt|detachment)(?:(?:/| and | or )(?:rd|rt|(?:retinal )?(?:tear|detachment)))? (?:precautions?|warnings?|warning signs|symptoms|signs)\b", I)
PLANS = re.compile(r"\b(?:will|plan\w*|schedul\w*|order\w*|repeat|next|recheck|needs?|should|due|overdue|if|when|until|unless)\b", I)
ANOTHER = re.compile(r"\b(?:neuro\w*|physical|cardiac|abdominal|chest|skin|cranial|oct|mri|ct|labs?|pregnan\w+|scan|field|photos?|blood (?:tests?|work|draw|sugar|pressure)|orthoptic|motility|pupil\w*)\b", I)      # another kind of exam
MEDICINE = re.compile(r"\b(?:drops?|meds|medications?|plan|treatment|regimen)\b", I)
_PLACE = r"(?:corneas?|lens|maculas?|iris|retina|conjunctiva|(?:optic )?(?:nerve|dis[ck])|periphery|vitreous)$"
LAST_WORD = re.compile(rf"( (?:in|of|on)(?: the)? (?!the\b|optic\b)[\w-]+ {_PLACE}| (?:to|from|near|around|above|below|beside|over|through|at|behind|under|(?:in|at|along|on)(?: the)? [\w-]+ of)(?: the)? {_PLACE})|(?: (?:in|of|on))?(?: the)? {_PLACE}", I)      # replaced by \1: "tear in the superotemporal periphery" stays whole
# Findings that sit in more than one structure: filed by themselves only when the structure is named
LOOSE = {"lesion", "pigment", "cystic change", "swelling", "thinning", "scar", "hole", "opacity", "haze", "redness", "discharge", "folds", "atrophy", "thickening", "raised or orange lesion", "neovascularization", "hemorrhage", "ulceration", "irregular", "infiltrate", "nevus", "leak"}
COMPLAINT = {"redness", "discharge", "injection", "swelling", "lesion", "red eye"}      # what a patient has or a needle does, when no structure is named


# Words that may stand beside a finding in an exception that is filed by itself. One word more, and it is asked about.
QUALIFIER = set("""tiny small little mild mildly moderate severe trace early dense large few scattered single several isolated diffuse focal patchy rare old new fresh stable chronic longstanding visually significant insignificant possible possibly
    central centrally paracentral peripheral inferior inferiorly superior superiorly nasal nasally temporal temporally inferotemporal inferotemporally superotemporal superotemporally inferonasal inferonasally superonasal superonasally upper lower
    plus one two three four five six seven eight nine ten eleven twelve half point mm millimeter millimeters o'clock oclock clock grade spot spots change changes degeneration sclerosis cataract cataracts soft hard intermediate flat choroidal retinal corneal macular
    cup cups to disc ratio c/d nerve optic size sized about around approximately well healed centered good position stromal epithelial inferonasally ring s which it's some patch area areas location""".split())
# Diagnosis codes: the part of the eye they speak of. The draft's codes know diseases no word list here has.
CODED = [(re.compile(c), f) for c, f in ((r"H0[0-5]|L03\.213|C44\.1|D23\.1", ("lids",)), (r"H1[01]", ("conjunctiva",)), (r"H15", ("conjunctiva",)), (r"H1[678]|T86\.84|Z94\.7", ("cornea",)), (r"T15", ("cornea", "conjunctiva")), (r"H20", ("anterior_chamber",)),
         (r"H2[12]", ("iris", "anterior_chamber")), (r"H2[5-8]|Z96\.1|E(?:08|09|10|11|13)\.36", ("lens",)), (r"H40\.(?!0[3-6])|H42", ("optic_nerve",)), (r"H4[67]\.[0-3]", ("optic_nerve",)), (r"H43", ("vitreous",)), (r"H44", ("anterior_chamber", "vitreous")), (r"H33", ("periphery", "macula")),
         (r"H35\.3", ("macula",)), (r"H3[0-6]|E(?:08|09|10|11|13)\.3[1-5]", _RET), (r"C69\.[34]|D31\.[23]", _RET), (r"S05|B00\.5|B02\.3", FRONT))]


def _plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9'/+.%]+", text.lower().replace("-", " "))).rstrip(".")


@dataclass
class Piece:
    start: int
    end: int
    text: str
    but: str                                             # the "except", "but" ... it follows, or ""
    scope: tuple = ()                                    # parts of the exam it names
    normal: bool = False
    rest: bool = False                                   # "everything else", "otherwise"
    left: frozenset = frozenset()                        # its words that are not known
    quote: str = ""                                      # the words as dictated, when text is only a part of them


@dataclass
class Exception_:
    text: str
    eyes: set
    rows: list                                           # [(name, how a note may hold it)]
    families: tuple                                      # what it may be about; () = anything
    more: frozenset = frozenset()                        # its words nobody here knows
    sure: bool = False                                   # one structure, one eye, every word known: may be filed
    value: str = ""
    quote: str = ""                                      # as dictated
    also: tuple = ()                                     # where else one of two findings may be: left empty


@dataclass
class Statement:
    quote: str
    sentence: str
    families: tuple
    eyes: set
    exceptions: list = field(default_factory=list)
    clear: bool = True
    same: bool = False                                   # "unchanged"
    mute: bool = False                                   # an assessment, another day, another test: only its exceptions are asked about
    bare: bool = False                                   # "Left eye normal": asked about only when the exam holds nothing of that eye
    skip: set = field(default_factory=set)               # (family, eye) not called normal, whatever the note holds
    said: list = field(default_factory=list)             # [Said]: what the dictation says about a structure somewhere else
    other: list = field(default_factory=list)            # [Said]: "right eye normal, left eye 2+ cell": the signs of the other eye


@dataclass
class Said:
    """"A few drusen": of the macula, the nerve or the periphery. Once the exam holds it in one of them, the others are free."""
    families: tuple
    eyes: set
    words: str = ""
    held: re.Pattern | None = None                       # how the exam may hold it; None: anything but a normal word
    more: frozenset = frozenset()                        # words nobody here knows: free once the exam holds them
    guess: bool = False                                  # no eye was named: once one eye holds it, the other is free

    def open(self, st: Statement, note: dict) -> set:
        if self.guess and any(self.filed(note, e) for e in self.eyes):
            return set()
        return {(f, e) for e in self.eyes & st.eyes if not self.filed(note, e) for f in self.families if f in st.families}

    def filed(self, note: dict, e: str) -> bool:
        if self.more:
            return _holds(self.more, _values(note, e))
        vals = [(f, str(note.get(f"{f}_{e.lower()}") or "")) for f in self.families]
        return any(v and (ed._said(self.held, ed._plain(v), False) if self.held else not agreement.is_normal(v, f)) for f, v in vals)


def _values(note: dict, eye: str | None) -> list[str]:
    """What the exam says of this eye, in plain words, pupils, movements and fields included."""
    return [ed._plain(str(v)) for k, v in note.items() if v and not k.endswith("_text") and (sr.eye_of(k) in (eye, None) or eye is None)]


def _holds(want, vals: list[str]) -> bool:
    """At least half of these words, by their first letters ("esotropia" filed as "esotropic")."""
    have = {w[:6] for v in vals for w in sr.words(v)}
    return 2 * sum(w[:6] in have for w in want) >= len(want)


def _piece(text: str, a: int, b: int, but: str) -> Piece:
    p = Piece(a, b, text[a:b], but)
    left = _plain(agreement.ABSENT.sub(" ", NORMAL.sub(" normal ", re.sub(r"'s\b|\bincluding (?:the )?red reflex(?:es)?\b", "", _plain(p.text)))))      # "normal without holes or tears"
    if "normal" in left.split():
        left = re.sub(r"\b(?:quiet|clear|healthy)(?: and)?\b", " ", left)                 # "quiet and normal"
    scope: list = []
    for rx, fams in SCOPES:
        left, n = rx.subn(" ", left)
        scope += [f for f in fams if n and f not in scope]
    p.rest = bool(ELSE.search(left)) or left.startswith("everything")
    left, others = re.subn(r"\ball other (?:findings|structures)\b", " ", left)
    left, whole = EXAM.subn(" ", left)
    if not scope and (whole or others or re.search(r"\beverything\b", left)):
        scope = list(WHOLE)
    left, n = NORMAL.subn(" ", left)
    if scope and len(scope) < len(WHOLE):
        left = re.sub(r"\b(?:pupils?|motility|eoms?|extraocular movements?|confrontation fields?|externals?)\b", " ", left)      # "pupils, motility and slit lamp exam normal"
    p.scope, p.normal, p.left = tuple(f for f in WHOLE if f in scope), bool(n), frozenset(left.split()) - FILLER
    return p


EYE_ALONE = re.compile(r"^\W*(?:the )?(?:right|left) eye(?: is| looks?)?\W*$", I)
FIRST = re.compile(r"(.+?) (?:the |his |her )?(?:(?:rest|remainder|slit lamp|sle|dfe|dilated|fundus|anterior|posterior|exam\w*|eye exam)\b.*\b(?:normal|unremarkable|wnl)|everything (?:else )?(?:is |looks? )?(?:normal|unremarkable))", I | re.S)
NEXT_PART = re.compile(r"\b(?:assessment|impression|plan)\b(?! (?:of|for|to|on|is)\b)|\breturn (?:in|to clinic)\b|\bfollow up in\b|(?<=\bboth eyes )(?=(?:slit lamp|dilated|fundus|anterior segment|posterior segment)\b)", I)      # dictated without a pause
RUN_ON = re.compile(rf"{NORMAL.pattern}(?: (?:in |of )?(?:the )?(?:(?:both|right|left) (?:eyes?|sides?)|od|os|ou|bilaterally)\b(?: and\b)?| (?:on the )?(?:right|left) and\b| and\b)(?= ?\S)", I)


def _pieces(text: str, a: int, b: int) -> list[Piece]:
    out, at, but = [], a, ""
    cuts = [(m.start(), m.end(), (m["but"] or "").lower()) for m in SPLIT.finditer(text, a, b)]
    for i, (s, e) in enumerate(zip([a, *(c[1] for c in cuts)], [*(c[0] for c in cuts), b])):
        at_ = s
        while m := RUN_ON.search(text, at_, e):
            said = text[at_:m.start()]
            if len(sr.sides(said)) == 1 and (n := NORMAL.search(text, m.start(), e)):         # "right eye normal left eye trace flare"
                m = n
            rest = text[m.end():e]
            if any(rx.search(_plain(said)) for rx in (EXAM, ELSE, EYE_ALONE, *(x for x, _ in SCOPES))) and (
                    NAMES_ANY.search(rest) or _hits(rest) or _fine(rest) or sr.sides(said) and sr.sides(rest) or any(rx.match(re.sub(r"^(?:and|the|then) ", "", _plain(rest))) for rx, _ in SCOPES)):
                cuts.append((m.end(), m.end(), ""))
            at_ = m.end()
        m = re.search(r"(?<=\S)\s(?=(?:and |but |the )*(?:(?:rest|remainder)|otherwise)\b)", text[s:e], I)
        if m and (_hits(text[s:s + m.start()]) or NAMES_ANY.search(text, s, s + m.start())) and not any(rx.search(_plain(text[s:s + m.start()])) for rx in (EXAM, *(x for x, _ in SCOPES))):
            cuts.append((s + m.start(), s + m.end(), ""))                                     # "drusen left macula rest of the exam normal"
        if i and (m := FIRST.match(text[s:e])) and i == 1 and not text[a:cuts[0][0]].strip():      # "Other than drusen in the left macula the dilated exam is normal"
            cuts.append((s + m.end(1), s + m.end(1), ""))
        cuts += [(m.start(), m.start(), "") for m in NEXT_PART.finditer(text, s, e) if text[s:m.start()].strip()]
    for start, stop, word in [*sorted(cuts), (b, b, "")]:
        end = start
        if text[at:end].strip(" :"):
            s = at + len(text[at:end]) - len(text[at:end].lstrip(" :"))
            out.append(_piece(text, s, s + len(text[s:end].rstrip()), but))
            but = ""
        at, but = stop, but or word
    return out


@lru_cache(4096)
def _hits(text: str) -> list[tuple]:
    """The findings these words name, as (start, end, name, held, families); the longest wording wins: "capsule haze" is not the haze of the cornea."""
    hits = [(m.start(), m.end(), n, held, fams) for n, said, held, fams in ROWS for m in ed._said(said, text, False)]
    return [h for h in hits if not any(o[0] <= h[0] and h[1] <= o[1] and o[1] - o[0] > h[1] - h[0] for o in hits)]


def _rows(text: str, named: set, scope: tuple) -> list[tuple]:
    """One row per finding, as (name, held, families): those of the structure that is named, else of the part of the exam, else all."""
    by: dict[str, tuple] = {}
    for _, _, n, held, fams in _hits(text):
        by[n] = (n, held, tuple(dict.fromkeys([*(by[n][2] if n in by else ()), *fams])))      # "drusen": of the macula, the nerve or the periphery
    return [(n, held, tuple(f for f in fams if f in named) or tuple(f for f in fams if f in scope) or fams) for n, held, fams in by.values()]


@lru_cache(4096)
def _named(text: str) -> frozenset:
    return frozenset(f for f, rx in NAMES.items() if rx.search(text))


@lru_cache(4096)
def _unknown(text: str) -> frozenset:
    """Its words that are no finding, no structure, no eye, no grade and no small word."""
    for a, b, *_ in _hits(text):
        text = text[:a] + " " * (b - a) + text[b:]
    for rx in (*NAMES.values(), sr.SIDE):
        text = rx.sub(lambda m: " " * len(m[0]), text)
    text = _plain(text)
    for rx, _ in SCOPES:
        text = rx.sub(" ", text)
    return frozenset(w for w in EXAM.sub(" ", text).split() if w not in FILLER and w not in REMARK and w not in QUALIFIER and w not in sr.STOP and not re.fullmatch(r"[\d.+/%-]+", w))


EYE_PHRASE = re.compile(r"(?:,? ?\b(?:in|of|on|for|to))?(?: ?\b(?:the|her|his))? ?\b(?:(?:right (?:eye )?and (?:the )?left|left (?:eye )?and (?:the )?right|right|left|both|each) (?:eyes?|sides?)|od|os|ou|bilateral(?:ly)?)\b", I)


DANGLING = re.compile(r"\b(?:in|on|of|at|the|an?|is|are|has|have|shows?|with|which|that|only)$|\b(?:the|an?|in|on|at) (?:has|have|is|are|an?|the|on|in|at)\b(?<!in the)(?<!on the)(?<!at the)|\bis only\b", I)


def _exception(p: Piece, scope: tuple, eyes: set, before: Exception_ | None) -> Exception_:
    text = SOUNDS_LIKE.sub(" ", p.text)
    named = _named(text)
    if before and before.rows and not named and not _hits(text) and not _unknown(text) and ed.GRADE.search(ed._plain(text)):      # "... right eye, 1+ on the left"
        before.sure = before.sure and before.eyes.isdisjoint(sr.sides(text))              # "nuclear sclerosis both eyes, 2+ right and 3+ left"
        return Exception_(p.text, sr.sides(text), before.rows, before.families, before.more)
    rows = _rows(text, named, p.scope if p.scope and p.scope != WHOLE else scope)
    own = {"OD", "OS"} if re.search(r"\bbilateral|\bright (?:eye )?and (?:the )?left\b|\bleft (?:eye )?and (?:the )?right\b", text, I) else sr.sides(text)
    fams = tuple(f for f in WHOLE if f in named or any(f in fs for *_, fs in rows))
    more = _unknown(text) | ({"lens"} if any("lens" in m[0].lower() for m in SOUNDS_LIKE.finditer(p.text)) else set())
    loose = not named and any(n in LOOSE for n, *_ in rows)
    if not named and RETINA.search(text):                 # "choroidal lesion", "retinal infiltrates": at the back, wherever else such a thing may be
        loose = loose or not set(fams) & set(_RET)
        fams = tuple(f for f in fams if f in _RET and not loose) or _RET
    elif loose:
        fams = ()
    x = Exception_(p.text, own or (eyes if len(eyes) == 1 else set()), [(n, held) for n, held, _ in rows], () if more else fams, more)
    phrases = [m[0] for m in EYE_PHRASE.finditer(p.text)]
    value = re.sub(r"\b(?:right|left|both) (?=\w)", "", " ".join(EYE_PHRASE.sub(" ", p.text).split()), flags=I)
    value = re.sub(r"^\W*(?:the )?(?:corneas?|lens|maculas?|iris|conjunctiva|(?:optic )?(?:nerve|dis[ck])|periphery|vitreous|lids?) (?:has|have|shows?|with) (?:an? )?", "", LAST_WORD.sub(r"\1", value), flags=I)
    x.value = re.sub(r"^(?:one (?=has|is|shows?|with)|(?:she|he|the patient|patient) (?=is|has)|for |and |that |there (?:is|are) |some |an? |the |which has |has |have |is |are |shows? )+", "", value.strip(" .:"), flags=I)
    if len(rows) > 1 and re.search(r"\band\b", p.text, I):      # "macular edema and neovascularization": the second may be anywhere it can be
        x.also = tuple(f for f in scope if f not in fams and any(f in fs for part in re.split(r"\band\b", text, flags=I) if not _named(part) for *_, fs in _hits(part)))
    x.sure = (len(fams) == 1 and not loose and not DANGLING.search(x.value) and not re.search(r"\bthan\b", x.value) and not STILL_THERE.search(p.text) and not more and bool(rows or re.search(r"\d", x.value)) and bool(x.eyes) and bool(x.value) and not sr.sides(x.value) and not p.scope
              and (len(own) < 2 or len(phrases) <= 1) and not sr.HIST.search(p.text) and not sr.PLANNED.search(p.text) and not sr.NEGATED.search(p.text) and not cov.CONDITION.search(p.text)
              and not NORMAL.search(_plain(p.text)) and not re.search(r"\b(?:uh|um|er|hmm)\b", p.text, I) and len(ed.GRADE.findall(p.text)) <= max(1, len(rows)))
    return x


HEALTHY = set("""healthy good clear quiet full normal white flat sharp pink open deep intact attached excellent round reactive brisk healed flap flaps graft spontaneous venous pulsations present film tear rim rims motility pupil pupils pressure pressures chamber chambers media reflex reflexes including
    margins color foveal light movements look looks looking appear appears nice nicely equal well""".split())


# healthy of one structure only: a deep chamber is, a deep cup is not
WELL_ONLY = {"white": re.compile(r"^(?!.*\b(?:lens|cornea|reflex|pupil|dis[ck]|nerve)).*\bquiet\b", I | re.S), "pink": re.compile(r"\b(?:dis[ck]|nerve|rim)s?\b", I), "deep": re.compile(r"\b(?:chambers?|a/?c)\b", I),
             "full": re.compile(r"\b(?:motility|movements|pressures?)\b", I)}


@lru_cache(4096)
def _fine(text: str) -> bool:
    """"With healthy rims", "nerves look healthy", "white and quiet": every word names a structure or says that it is well."""
    whole = text
    for rx in (*NAMES.values(), sr.SIDE):
        text = rx.sub(" ", text)
    ws = set(_plain(text).split())
    if any(w in ws and not rx.search(whole) for w, rx in WELL_ONLY.items()) or "flat" in ws and re.search(r"chamber|\ba/?c\b", whole, I):
        return False
    return bool(ws & HEALTHY) and ws <= HEALTHY | {"and", "the", "with", "in", "of", "both", "eyes", "eye", "is", "are", "very", "all", "a", "are", "but", "her", "his", "still", "remain", "remains"}


def _said_nothing(p: Piece) -> bool:
    """A piece after "but" that is no exception to the exam: "she still has floaters", "the pressure is high", "as noted", "without holes"."""
    ws = set(_plain(p.text).split())
    if _fine(p.text) or POINTER.match(p.text) or ws <= GLASSES | {str(n) for n in range(80)} and not ws <= FILLER:
        return True
    if ws <= NOTICED and not ws <= FILLER and (p.but in ("but", "however", "though", "although") or ws & {"she", "he", "they", "patient", "patients"}):
        return True
    return re.match(r"(?:no|without)\b", p.text, I) is not None and not STILL_THERE.search(p.text) and not _hits(p.text) and not _unknown(agreement.ABSENT.sub(" ", p.text))


def _known_talk(p: Piece) -> bool:
    if p.left <= {"unchanged", "stable", "same", "before", "as"}:                            # "normal, unchanged": it was seen, and it is normal
        return True
    """A piece beside the statement that does not change what it says: a finding, a structure, a measurement, only small words."""
    rest = agreement.ABSENT.sub(" ", NO_DISEASE.sub(" ", p.text))
    return bool(_named(p.text) or any(rx.search(p.text) for _, rx, *_ in ROWS) or _fine(p.text) or SECTION.match(p.text) or p.scope and rest != p.text and not _unknown(rest) or re.match(r"(?:no|without|denies)\b(?! longer)", p.text, I) or UNDILATED.search(p.text) or MEASURED.search(p.text) or not p.left or agreement.is_normal(p.text)
                or cov.RETURN.search(p.text) or re.match(r"(?:new )?(?:glasses|refraction|dilated with|doing well|healthy)\b", p.text, I))


def _joined(p: Piece) -> list[Piece]:
    """"Corneal ulcer and hypopyon right eye": two structures, one eye at the end. Two exceptions, each with that eye."""
    m = next((m for m in re.finditer(r"\s+and\s+", p.text, I)), None)
    eye = [e[0] for e in EYE_PHRASE.finditer(p.text)]
    if not m or len(eye) != 1 or sr.sides(p.text[:m.start()]):
        return [p]
    a, b = p.text[:m.start()], p.text[m.end():]
    fams = [_named(t) or frozenset(f for *_, fs in _hits(t) for f in fs) for t in (a, EYE_PHRASE.sub(" ", b))]
    if not all(fams) or fams[0] & fams[1] or not all(_hits(t) for t in (a, b)):
        return [p]
    return [Piece(p.start, p.end, a + eye[0], p.but, p.scope, quote=a), *_joined(Piece(p.start, p.end, b, p.but, p.scope))]


def _parts(p: Piece) -> list[Piece]:
    """"2+ NS right eye and 1+ NS left eye" is two exceptions; "in the right and left eye" is one."""
    cut = [m for m in re.finditer(r"\s+and\s+", p.text, I) if sr.sides(p.text[:m.start()]) and sr.sides(p.text[m.end():])][:MANY]
    if sr.sides(p.text) != {"OD", "OS"} or not cut:
        return [p]
    out, at = [], 0
    for m in [*cut, None]:
        part = p.text[at:m.start() if m else len(p.text)]
        if not set(_plain(part).split()) - FILLER:
            return [p]
        out.append(Piece(p.start, p.end, part, p.but, p.scope))
        at = m.end() if m else at
    return out


def _head_eye(sent: str) -> set:
    """The eye the whole sentence is about: "Right eye: slit lamp normal, dilated exam normal", "Dilated exam of the left eye shows a PVD, the rest is normal"."""
    m = HEAD_EYE.match(sent) or SCOPE_EYE.search(sent)
    eyes = sr.sides(m[0]) if m else set()
    return eyes if len(eyes) == 1 else set()


HEAD_EYE = re.compile(r"^\W*(?:in |on |for )?(?:the |his |her )?(?:(?:right|left) (?:eye|fundus|slit lamp|anterior segment|posterior segment|dilated|side)|od|os)\b", I)
SCOPE_EYE = re.compile(r"^\W*(?:the )?(?:slit lamp|sle|dfe|dilated|fundus|anterior segment|posterior segment|exam\w*)(?: (?:fundus|retinal|eye|exam\w*|findings))*(?: (?:of|in|on|for))?(?: (?:the|his|her))? (?:(?:right|left) eye|od|os)\b", I)
EYE_TALK = FILLER | REMARK | set("also too same not no oops um i i'm im sorry excuse me that that's should be been meant mean said wrong other change switch make it's its them those wait actually correction there were these here".split())


def _only_an_eye(after: str) -> bool:
    """"... right eye. Oops, left.", "Also the right.", "No. Left eye.": which eye was meant is open."""
    ws = set(_plain(after).split())
    return bool(ws) and ws <= EYE_TALK and (len(sr.sides(after)) > 0 or not ws <= FILLER | REMARK) and not re.search(r"[:,]\s*$", after)


@lru_cache(256)
def read(text: str) -> list[Statement]:
    """Every sentence that speaks of the exam, or a part of it, as normal or unchanged. text: the physician's words."""
    if not re.search(r"normal|\bnl\b|unremarkable|wnl|abnormal|patholog|unchanged|change|same|stable|similar|quiet|clean|clear|healthy|negative|benign|good|fine|ok", text, I):
        return []
    spans: list[tuple[int, int]] = []
    for s, e in sr.sentences(text):
        if spans and OPENS.match(text[s:e]) and not UNDILATED.search(text[s:e]):
            spans[-1] = (spans[-1][0], e)
        else:
            spans.append((s, e))
    pieces = [_pieces(text, s, e) for s, e in spans]
    out: list[Statement] = []
    for i, (s, e) in enumerate(spans):
        sent, ps = text[s:e], pieces[i]
        if cov.QUESTION.search(sent):
            continue
        before, after = text[slice(*spans[i - 1])] if i else "", text[slice(*spans[i + 1])] if i + 1 < len(spans) else ""
        found: list[tuple[int, Statement]] = []
        ends = s + m.start() if (m := SPOKEN_SECTION.search(sent)) else e
        for k, p in enumerate(ps):
            if len(found) > MANY or p.start >= ends:
                break
            if k == 0 and out and not p.scope and (like := LIKEWISE.match(p.text)):              # "Left eye same except pterygium": the other eye's words, never copied
                found.append((k, Statement(" ".join(p.text.split()), " ".join(sent.split()), out[-1].families, sr.sides(like[0]) or {"OD", "OS"} - out[-1].eyes or {"OD", "OS"}, clear=False)))
                continue
            if p.but and not p.scope and not (p.rest and p.normal and p.but in ("but", "and", "however")):
                continue
            word = _plain(p.text)
            exam = bool(EXAM.search(word)) or p.scope and p.scope != WHOLE
            same = bool(exam and not p.normal and SAME.search(word))
            run_on = bool(exam and p.normal and (m := NORMAL.search(p.text.lower())) and _hits(p.text[m.end():]))      # "slit lamp normal lens 3 plus NS both eyes"
            loose = run_on or bool(exam and not p.normal and not same and (VAGUE_WHOLE if p.scope == WHOLE else VAGUE).search(word))
            if not (p.normal or same or loose) or NAMES_ANY.search(p.text) and not run_on or NOT_NORMAL.search(p.text) and out:
                continue
            scope, start = p.scope, p.start
            lead = next((q for q in reversed(ps[:k]) if q.scope and not q.but), None)
            between = ps[ps.index(lead) + 1:k] if lead else []
            vague = loose
            if lead and not p.normal:
                pass
            elif lead and lead.normal and not exam and not p.left and sr.sides(p.text) and sr.sides(p.text) != sr.sides(lead.text):      # "Slit lamp: OD normal, OS normal"
                scope = lead.scope
            elif lead and not exam and (p.rest or not scope and all(q.but or any(o.but for o in between) for q in between) and not lead.left and not lead.normal):
                scope, start = lead.scope, p.start if p.rest or between else lead.start          # "Slit lamp: 2+ NS right eye, otherwise normal"
            elif p.rest and not exam:                                                             # "Everything else normal": of what?
                earlier = [q for qs in pieces[:i] for q in qs if q.scope and q.scope != WHOLE]
                near = sent + " . " + before
                vague = not scope or bool(earlier) or bool(MEASURED.search(before) or _a_test(before))
                if not scope and not (_named(near) or _hits(near)) or p.left:
                    continue
                scope = WHOLE
            bare = not scope and k == 0 and not p.left and not p.rest and bool(sr.sides(p.text)) and not _named(p.text)      # "Left eye normal."
            if not scope and not bare:
                continue
            eyes = sr.sides(p.text) or _head_eye(sent) or (sr.sides(lead.text) if lead and not p.scope and not p.rest else set())
            beside = ps[k + 1] if k + 1 < len(ps) else None
            if not eyes and beside and not beside.but and not beside.scope and not beside.normal and not beside.left - REMARK:
                eyes = sr.sides(beside.text)                                                      # "Exam normal, right eye only"
            st = Statement(" ".join(text[start:p.end].split()), " ".join(sent.split()), scope or WHOLE, eyes or {"OD", "OS"}, same=same, bare=bare)
            heads = any(EYE_HEAD.match(text[a:b]) for a, b in spans[:i][-1:] + spans[i + 1:])
            st.clear = not (same or vague or bare or p.left or not eyes and heads or cov.CONDITION.search(sent) or sr.CORRECTION.search(sent) or sr.CORRECTION.match(after.lstrip(" ,"))
                            or sr.TAKEN_BACK.search(text[e:]) or TAKEN_BACK.search(sent + after) or THAT_WAS.match(after) or ELSEWHERE.search(before) or re.search(r"\b(?:was|were)\b", p.text, I) and sr.HIST.search(before)
                            or _only_an_eye(after) or any(re.search(r"\bonly\b", q.text, I) and _named(q.text) and not _hits(q.text) for q in ps[k + 1:]) or re.search(r"\bonly\b", p.text, I) and len(eyes) != 1)
            found.append((k, st))
        for k, st in list(found):
            free = [(j, p) for j, p in enumerate(ps) if j not in {n for n, _ in found} and not (p.but or any(q.but for q in ps[:j]))]
            strange, own = [(j, p) for j, p in free if not _known_talk(p) and not POINTER.match(p.text)], ps[k].text
            past = ed.EARLIER.search(own) or sr.HIST.search(own) or cov.NOT_MINE.search(own) or ELSEWHERE.search(own) or \
                re.search(r"\b(?:was|were|had)\b", own, I) and any(j < k and (ed.EARLIER.search(p.text) or sr.HIST.search(p.text) or ELSEWHERE.search(p.text)) for j, p in strange)
            if PLANS.search(own) or cov.RETURN.search(own) and not st.same or not NORMAL.search(_blank_relatives(own).lower()) and RELATIVE.search(sent) or st.same and MEDICINE.search(own) or ANOTHER.search(own) and ps[k].scope == WHOLE:
                found.remove((k, st))      # not a statement about this exam
                continue
            # an assessment, another day, another test in one breath: nothing is filled in, and only an exception that got lost is asked about
            st.mute = bool(SECTION.match(sent) or past and not st.same and not sr.NOW.search(sent) or ANOTHER.search(own) and ps[k].left)
            st.clear = st.clear and not strange and not st.mute and not (past and not st.same)
        if len(found) > MANY:      # no person says this ten times in one sentence: ask, do not work it out
            found[0][1].clear = False
            out.append(found[0][1])
            continue
        if not found:
            continue
        last, scope = None, tuple(f for f in WHOLE if any(f in st.families for _, st in found))
        opened, taken = False, None
        for j, p in enumerate(ps):
            here = next((st for k, st in found if k == j), None)
            if here:
                last, opened, taken = here, False, None
                continue
            opened = (p.but != "" or opened and not p.scope) and not NEXT_PART.match(p.text)
            if opened and taken and not p.but and not p.left - REMARK and (ed.GRADE.search(ed._plain(p.text)) or re.search(r"significant|\bonly\b|worse|greater|more|less|denser|larger", p.text, I)):
                taken.sure = False                                            # "nuclear sclerosis both eyes, 2+ right and 3+ left"
            if opened and taken and taken.eyes and not p.but and not p.left - REMARK and sr.sides(p.text) - taken.eyes:      # "trace flare left eye, right eye as well"
                host_ = last or found[0][1]
                host_.exceptions.append(Exception_(p.text, sr.sides(p.text), taken.rows, taken.families, taken.more, quote=p.text))
                continue
            if not opened or _said_nothing(p) or not p.but and taken and not p.left - REMARK:
                continue
            host = last or found[0][1]
            for part in (y for x in _parts(p) for y in _joined(x)):
                taken = _exception(part, host.families if last else scope, host.eyes, taken)
                taken.quote = part.quote or part.text
                host.exceptions.append(taken)
        out += [st for _, st in found]
        if len(out) > 3 * MANY:
            break
    if len(out) > 3 * MANY:
        for st in out:
            st.clear = False
        return out[:MANY]
    for st in out:
        if not st.mute:
            _elsewhere(st, out, text, spans, pieces)
    return out


def _elsewhere(st: Statement, all_: list[Statement], text: str, spans, pieces) -> None:
    """What may not be called normal because of what the dictation says about a structure somewhere else."""
    quotes, own = {o.quote for o in all_}, {x.text for o in all_ for x in o.exceptions if o.sentence == st.sentence}
    for (s, e), ps in zip(spans, pieces):
        _not_seen(st, text[s:e], [p for p in ps])
    if {(f, x) for f in st.families for x in st.eyes} <= st.skip:
        st.clear = False
    blank = lambda m: " " * len(m[0])  # noqa: E731
    clean = STILL_THERE.sub(blank, NO_DISEASE.sub(blank, SOUNDS_LIKE.sub(blank, _blank_relatives(text))))
    clean = agreement.ABSENT.sub(blank, clean)
    covered_ = {f for o in all_ for f in o.families}
    one_eyed = any(len(sr.sides(q.text)) == 1 for ps in pieces for q in ps)      # an eye is named somewhere: a finding without one may be of that eye
    begun = judged = False                                # in the exam part of the dictation: after the first structure, before the assessment
    before = next((i - 1 for i, (s, e) in enumerate(spans) if " ".join(text[s:e].split()) == st.sentence), -1) if ELSE.search(st.quote.lower()) else -1
    prior: Said | None = None                             # what the piece before was about: "C/D 0.3 right eye, 0.9 left eye", "No drusen on the right. A few on the left."
    for i, ((s, e), ps) in enumerate(zip(spans, pieces)):
        sent = text[s:e]
        begun = begun or i == before                      # "Raised mass left eye. Rest of the exam normal."
        mine = " ".join(sent.split()) == st.sentence
        judged = judged or bool(SECTION.match(sent))
        for n, p in enumerate(ps):
            judged = judged or bool(SECTION.match(p.text))
            if mine and (any(o in p.text for o in own) or " ".join(p.text.split()) in st.quote) or " ".join(p.text.split()) in quotes:
                begun, prior = True, None
                continue
            words = clean[p.start:p.end]
            named = place = _named(words)
            if _a_test(words) or TALK.search(words) or SECTION.match(p.text):
                named = {f for f in named if f == "lens" and re.search(r"cataract|iol|phak", words, I)}
            kept = STILL_THERE.search(text[p.start:p.end])                                       # "no lens in the right eye", "the ulcer has not healed"
            quote, own_eyes = " ".join(p.text.split()), _eyes_of(ps, n)
            if len(own_eyes) == 1 and not sr.sides(p.text) and n + 1 < len(ps) and re.match(r"\W*(?:slightly |a (?:bit|little) |much )?(?:more|worse|greater|denser|larger|bigger)\b", ps[n + 1].text, I):
                own_eyes = {"OD", "OS"}                                                             # "Guttata, worse on the left"
            eyes, guess = own_eyes or {"OD", "OS"}, not own_eyes and one_eyed
            if GAUGE.search(words):
                continue
            hits = [((f,), None) for f in WHOLE if f in named and not _fine(re.sub(r"^[^:]*:", " ", words)) and not agreement.is_normal(words, f) and not _denied(words, NAMES[f])]
            hits += [(("optic_nerve",), None)] if NAMES["optic_nerve"].search(words) and re.search(r"\d", words) and not hits else []      # "C/D 0.3" is not "normal"
            for name, held, fams in _rows(words, place, p.scope or WHOLE):
                if not place and name in LOOSE and name not in COMPLAINT | {"hemorrhage", "neovascularization", "hole"} and begun:
                    hits.append((_RET if RETINA.search(words) else p.scope or WHOLE, held))
                elif name not in COMPLAINT or place or name in ("injection", "red eye") and redness.without(words) != words or begun and not judged and name in ("lesion", "swelling") and not SYMPTOM.search(words) and not re.search(r"\b(?:the|this|that|it)\W+(?:lesion|swelling|mass|nodule)", words, I):
                    hits.append((tuple(f for f in fams if f in place) or ((*fams, *place) if name not in LOOSE else p.scope or WHOLE), None if name in DIAGNOSES or judged else held))
            about = tuple(dict.fromkeys(f for fams, _ in hits for f in fams)) or tuple(place) or tuple(dict.fromkeys(f for _, rx, _, fs in ROWS if rx.search(p.text) for f in fs)) or (_RET if NO_DISEASE.search(p.text) else ())
            if prior and not judged and not hits and set(about) <= set(prior.families) and not p.scope and _value(p, prior.eyes):
                eyes, guess = sr.sides(p.text) or prior.eyes, not sr.sides(p.text)
                hits.append((prior.families, None))
            elif about:
                prior = Said(about, eyes)
            elif n == len(ps) - 1:
                prior = None
            if kept and not any(set(fams) & (place or set(WHOLE)) for fams, _ in hits):
                hits.append((tuple(place) or p.scope or st.families, None))
            if begun and not judged and re.search(r"\bred\b|\bdischarge\b|\bmucus\b", words, I) and not sr.HIST.search(words):
                hits.append((("conjunctiva",), None))
            hits += [((f,), None) for f in WHOLE if f in _diseased(words) and not any(f in fams for fams, _ in hits)]
            more = frozenset() if _fine(words) else _unknown(SYMPTOM.sub(" ", sr.FREQ.sub(" ", words))) - OUTSIDE
            if NOT_NORMAL.search(words) and not mine:
                hits, more = [], frozenset({"normal", *re.findall(r"[a-z]+", _plain(words))}) - FILLER
                st.said.append(Said(p.scope or WHOLE, eyes, quote, more=more))
                continue
            now = not judged and not (sr.HIST.search(words) or sr.PLANNED.search(words) or cov.CONDITION.search(words) or TALK.search(words) or _a_test(words))
            begun = begun or bool(place or p.scope and p.scope != WHOLE)
            if now and (begun or mine):                                                           # said of the other eye, or of a part no sentence called normal
                st.other += [Said(fams, eyes, quote, held, guess=guess) for fams, held in hits if eyes.isdisjoint(st.eyes)] or [
                    Said(fams, eyes, quote, guess=guess) for fams, held in hits if (held or _hits(words)) and not set(fams) & covered_]
            st.said += [Said(fams, eyes, quote, held, guess=guess) for fams, held in hits if set(fams) & set(st.families)]
            # words nobody here knows: they may be about anything there. Free once the exam holds them
            if kept or not more or re.match(r"\W*(?:no|denies|without|negative)\b", words, I) or p.normal or agreement.is_normal(words) or UNDILATED.search(words) or not now and not (judged and place):
                continue
            if p.scope and p.scope != WHOLE:
                fams = p.scope if not AT_THE_LAMP.search(words) else ()
            elif place:
                fams = tuple(place) if not hits else ()
            elif RETINA.search(words):
                fams = _RET if not hits else ()
            elif begun and not hits and not MEASURED.search(words) and not PROCEDURE.search(words) and not ANY_MED.search(words):
                fams = WHOLE if sr.sides(words) else ()
            else:
                fams = ()
            if fams and now and (eyes.isdisjoint(st.eyes) or p.scope and not set(fams) & covered_):
                st.other.append(Said(fams, eyes, quote, more=more, guess=guess))
            elif set(fams) & set(st.families):
                st.said.append(Said(fams, eyes, quote, more=more, guess=guess))


def _not_seen(st: Statement, sent: str, ps: list[Piece]) -> None:
    """"No view of the left retina", "patient declined dilation", "only the right eye was dilated": what nobody saw is not normal."""
    if _a_test(sent) and not re.search(r"\bdilat|\bview\b", sent, I):
        return
    for n, p in enumerate(ps):
        m = NO_VIEW.search(p.text)
        if not (m or UNDILATED.search(p.text) or ONE_EYE.search(p.text)):
            continue
        eyes = sr.sides(p.text) or _head_eye(sent) or next((e for q in reversed(ps[:n]) if (e := sr.sides(q.text))), None) or {"OD", "OS"}
        if m and re.match(r"monoc|has|one", m[0], I) and not sr.sides(p.text):
            told = any(q is not p and sr.sides(q.text) and NO_VIEW.search(q.text) for q in ps)      # "monocular, lost the left eye": the other piece says which
            st.clear = st.clear and (told or len(st.eyes) == 1)
            continue
        if m and not (MEASURED.search(p.text) or re.search(r"\bas a child\b", p.text, I) and "patch" in m[0].lower()):
            fams = p.scope if p.scope and p.scope != WHOLE else tuple(f for f in WHOLE if f in _named(p.text)) or (BACK if RETINA.search(p.text) else WHOLE)
        elif m := UNDILATED.search(p.text):
            fams = BACK
        elif m := ONE_EYE.search(p.text):
            eyes = {"OS" if next(g for g in m.groups() if g).lower() == "right" else "OD"}
            fams = BACK if "dilat" in m[0].lower() else WHOLE
        else:
            continue
        if set(fams) & set(st.families) and eyes & st.eyes:
            st.skip |= {(f, e) for f in fams for e in eyes}
            if not any(x.text in p.text for x in st.exceptions):
                st.said.append(Said(fams, eyes, " ".join(p.text.split())))


SYMPTOM = re.compile("|".join(rx.pattern for _, rx in SYMPTOM_RE) + r"|\b(?:since \w+|for (?:the (?:past|last) )?\w+ (?:days?|weeks?|months?|years?)|here|noticed|comes? in|worse|better|sees?|seeing)\b", I)
AT_THE_LAMP = re.compile(r"\b(?:removed|needle|spud|burr|forceps|jeweler\w*|epilat\w+|debrided)\b.*\bat the slit lamp\W*$", I | re.S)      # where it was done, not what was seen
PROCEDURE = re.compile(r"\b(?:patching|patch the|patch (?:right|left)|inject\w+|laser|slt|yag|prp|lpi|surgery|performed|completed|removed|irrigat\w+|refract\w+|thickness|microns|central subfield|dilated with|tropicamide|phenylephrine|post-?op\w*|sent|referred)\b", I)
OUTSIDE = set("myopia hyperopia hyperopic astigmatism presbyopia amblyopia amblyopic esotropia exotropia strabismus accommodative anisometropia refractive error known retina retinas flat attached doing well great fine good bad comfortable happy dominant nondominant first second follow up following only same as slept shield patch glasses wears injected treated tolerated injection laser surgery operated depression scleral depressed".split())


def _eyes_of(ps: list[Piece], n: int) -> set:
    """The eye of one piece of a sentence: its own, the one that follows by itself ("PVD, both eyes"), the last one named, any."""
    if n + 1 < len(ps) and not ps[n + 1].left and not ps[n + 1].scope and not sr.sides(ps[n].text) and sr.sides(ps[n + 1].text):
        return sr.sides(ps[n + 1].text)
    return next((e for p in reversed(ps[:n + 1]) if (e := sr.sides(p.text))), set()) or set().union(*(sr.sides(p.text) for p in ps[n:]))


@lru_cache(4096)
def _diseased(text: str) -> frozenset:
    return frozenset(f for rx, f in DISEASES for m in rx.finditer(text) if not ed._denied(text, m.start(), m.end()))


def _value(p: Piece, eyes: set) -> bool:
    """A piece that says only how much, or which eye, of what the piece before named: "0.9 left eye", "except one on the left", "the old one is fading"."""
    text = p.text
    if _fine(text) or p.normal or POINTER.match(text) or MEASURED.search(text) or GAUGE.search(text) or TALK.search(text) or _a_test(text) or SECTION.match(text) or SYMPTOM.search(re.sub(r"\bblurr(?:ed|y)\b", "", text) if sr.sides(text) else text) or sr.HIST.search(text) or PROCEDURE.search(text) or ANY_MED.search(text) or re.match(r"\W*(?:no|none|without|denies)\b", text, I):
        return False
    words = p.left - OUTSIDE
    if sr.sides(text) and (sr.sides(text) != eyes or p.but):
        return bool(words or ed.GRADE.search(ed._plain(text)) or re.search(r"\b(?:more|worse|greater|denser|larger|slightly|mild|not)\b", text, I))
    return bool(p.but and words or re.search(r"(?<!\d)0?\.[4-9]", text) or re.search(r"\b(?:old|other|small|large) ones?\b", text, I))


def _a_test(text: str) -> bool:
    return any(rx.search(text) for _, rx in cov.ORDER_RX) or bool(re.search(r"\bphotos?\b", text, I))


def _denied(text: str, rx: re.Pattern) -> bool:
    """"No cataract", "no macular edema": the structure is named only to say that nothing is wrong with it."""
    return all(ed._denied(text, m.start(), m.end()) for m in rx.finditer(text))


def _coded(codes) -> list[Said]:
    """The draft's own diagnoses: a code for Stargardt disease keeps the macula from being called normal."""
    out = []
    for c in codes or ():
        fams = next((f for rx, f in CODED if rx.match(c.code)), None)
        if fams:
            out.append(Said(fams, {c.eye} if c.eye in ("OD", "OS") else {"OD", "OS"}, c.description or c.code))
    return out


def _fields(st: Statement, note: dict, codes=()) -> list[str]:
    """The fields the sentence calls normal, given what the exam and the diagnoses hold already."""
    skip = st.skip.union(*(x.open(st, note) for x in (*st.said, *_coded(codes))))
    for x in st.exceptions:
        skip |= {(f, e) for f in x.also for e in x.eyes or st.eyes if (f, e) not in {(sr.family(k), sr.eye_of(k)) for k, v in note.items() if v and agreement.is_normal(str(v), sr.family(k)) is False}}
        if _lost(x, note):
            skip |= {(f, e) for f in x.families or st.families for e in x.eyes or st.eyes}
    return [f"{f}_{e.lower()}" for f in st.families for e in ("OD", "OS") if e in st.eyes and (f, e) not in skip]


def _lost(x: Exception_, note: dict) -> list[str]:
    """What of this exception the exam does not hold, for an eye it names."""
    out: list[str] = []
    cups = [c.lstrip("0") for c in re.findall(r"(?<!\d)0?\.\d+", x.text)] if NAMES["optic_nerve"].search(x.text) else []
    for eye in sorted(x.eyes) or [None]:
        vals = _values(note, eye)
        if cups and not x.more and any(all(c in v for c in cups) for v in vals):
            continue                                                                             # "cup to disc 0.5", filed as "C/D 0.5"
        gone = [n for n, held in x.rows if not any(ed._said(held, v, False) for v in vals)]
        want = x.more or (() if x.rows else set(sr.content(x.value) or sr.content(x.text)))
        if not gone and (want and not _holds(want, vals) or not want and not x.rows and not any(
                v and not agreement.is_normal(str(v), sr.family(k)) for k, v in note.items() if sr.eye_of(k) == eye)):
            gone = ["exception"]
        out += gone
    return list(dict.fromkeys(out))


def says_so(sentence: str) -> bool:
    """Is this sentence about the exam as a whole? The keyword parser leaves it to fill()."""
    return bool(read(sentence))


def covers(text: str, name: str) -> bool:
    """Did some sentence of the dictation call this field's part of the exam normal? Then "normal" typed there has its words."""
    return any(sr.family(name) in st.families and sr.eye_of(name) in st.eyes and not st.same for st in read(cov.physician_words(text)))


def fill(result, transcript: str, evidence) -> None:
    """Adds to the draft what one sentence said about many structures. evidence: the class of its evidence items."""
    f = result.findings
    for st in read(cov.physician_words(transcript)):
        if not st.clear:
            continue
        for x in st.exceptions:
            if x.sure and _lost(x, f.model_dump()):
                for e in sorted(x.eyes):
                    k = f"{x.families[0]}_{e.lower()}"
                    if not getattr(f, k):
                        setattr(f, k, x.value)
                        result.evidence.append(evidence(field=k, quote=x.quote))
        for k in _fields(st, f.model_dump(), result.billing.icd10_codes):
            now = getattr(f, k)
            if not now:
                setattr(f, k, "normal")
                result.evidence.append(evidence(field=k, quote=st.quote))
            elif agreement.is_normal(now, sr.family(k)):      # the provider wrote it itself, quoting the exception as well
                for e in result.evidence:
                    if e.field == k and st.quote in " ".join(e.quote.split()):
                        e.quote = st.quote


def covered(result) -> set[str]:
    """Fields that hold "normal" from such a sentence: a doubt in its exception ("except a possible cataract") is not a doubt about them."""
    by: dict[str, list[str]] = {}
    for e in result.evidence:
        by.setdefault(e.field, []).append(e.quote)
    return {k for k, qs in by.items() if getattr(result.findings, k, None) == "normal" and all((r := read(q)) and r[0].quote == " ".join(q.split()) and r[0].clear for q in qs)}


WORDS = {"anterior_chamber": "anterior chamber", "optic_nerve": "optic nerve"}


def _where(fields: list) -> str:
    eyes = {f: {e for g, e in fields if g == f} for f, _ in fields}
    for name, part in (("the whole exam", WHOLE), ("front of the eye", FRONT), ("back of the eye", BACK)):
        if set(part) <= set(eyes) and len({frozenset(eyes[f]) for f in part}) == 1:
            eyes = {name: eyes[part[0]], **{f: e for f, e in eyes.items() if f not in part}}
    return ", ".join(f"{WORDS.get(f, f)} {'both eyes' if len(e) == 2 else 'right eye' if 'OD' in e else 'left eye'}" for f, e in eyes.items())


def questions(text: str, findings, asked=(), codes=()) -> list[sr.Item]:
    """What was said this way and the exam does not hold. asked: fields the omission check asks about already."""
    from . import unchanged                                       # here, not at the top: it reads this module's words
    note = findings.model_dump()
    out, general, seen, beside = [], [], set(), {}
    for st in read(text):
        lost = [(n, x) for x in st.exceptions for n in _lost(x, note)]
        if st.same and any(c.quote in st.sentence for c in unchanged.claims(text)):      # asked about there, with the last exam's findings as lines
            continue
        if st.same:
            half = all(2 * sum(bool(note.get(f"{f}_{e.lower()}")) for f in st.families) >= len(st.families) for e in st.eyes)
            written = half or any(v and SURE_SAME.search(str(v)) and (sr.family(k) in WHOLE or re.search(r"\bexam", str(v), I)) for k, v in note.items())
            if lost or not written:
                general.append(f"\"{st.sentence}\" was dictated. Nothing is copied from the last visit: write what you saw today")
            continue
        fills = {(sr.family(k), sr.eye_of(k)) for k in _fields(st, note, codes)}
        mine = {e: [f"{f}_{e.lower()}" for f in st.families if not st.clear or (f, e) in fills] for e in st.eyes}
        nothing = any(ks and not any(note.get(k) for k in ks) for ks in mine.values())
        if st.bare:
            nothing = any(not any(v for k, v in note.items() if sr.eye_of(k) == e) for e in st.eyes)
        if not st.mute and (nothing or not st.clear and not st.bare and any(not note.get(k) for ks in mine.values() for k in ks)):
            general.append(f"\"{st.sentence}\" was dictated, but " + ("the exam does not show it" if st.clear else "other words leave open what it covers, so nothing was filled in from it"))
            continue
        told = [*asked, *(f for _, f, _ in out)]
        for name, x in lost:
            if not any(name in f or f[9:-1] and f[9:-1] in name for f in told if f.startswith("findings[")):
                told.append(f"findings[{name}]")
                blank = "" if x.families else f". Nothing else was called normal{' for that eye' if x.eyes else ''}" if st.clear else ""
                out.append(("uncertain", f"findings[{name}]", f"Not in the exam: \"{' '.join(x.text.split())}\", an exception in \"{st.sentence}\"{blank}"))
        if st.mute or not st.clear:
            continue
        for x in st.other:
            if not (any if x.guess else all)(x.filed(note, e) for e in x.eyes) and x.words not in seen:
                seen.add(x.words)
                beside.setdefault(st.sentence, []).append(x.words)
        gone: dict[str, set] = {}
        for x in (*st.said, *_coded(codes)):
            free = {(f, e) for f, e in x.open(st, note) if not note.get(f"{f}_{e.lower()}")} - set().union(*gone.values())
            if free:
                gone[x.words] = gone.get(x.words, set()) | free
        if gone:
            general.append(f"\"{st.quote}\" was dictated, and also " + ", ".join(f"\"{w}\"" for w in gone) + f". Left empty: {_where(sorted(set().union(*gone.values()), key=lambda x: (WHOLE.index(x[0]), x[1])))}")
    if beside:                                                    # one question for all of them: a second one with the same field is dropped by scribe.review
        out.append(("uncertain", "findings[other eye]", "Not in the exam: " + "; ".join(", ".join(f"\"{w}\"" for w in words) + f", dictated beside \"{sentence}\"" for sentence, words in beside.items())))
    if general:
        out.append(("uncertain", "findings[normal exam]", "Normal exam: " + ". ".join(dict.fromkeys(general))))
    return out
