"""Canonical names for the things a note can list (diagnoses, medications, orders, procedures, tests).

Reference answers name facts by these keys. A provider's free text ("start Xalatan at bedtime", "H40.1110 POAG") is mapped
to a key by the alias patterns below, so a provider is never penalised for using a brand name or an abbreviation.
Order matters inside each table: the FIRST pattern that matches wins, so combinations and specific names come before
their parts (dorzolamide-timolol before timolol, "oct rnfl" before "oct macula").

This file is part of the scoring rules: a change here changes scores and needs a SCORING_VERSION bump.
"""
import re

# Exam structures a note can hold per eye (the backend's Exam fields, written independently here).
EXAM_FIELDS = ("lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens", "vitreous", "macula", "optic_nerve",
               "vessels", "periphery", "pupils", "eom", "visual_fields")

MEASUREMENTS = ("iop", "va", "cd_ratio", "cct", "refraction")

DIAGNOSES = [
    ("diabetic macular edema", r"diabetic macular (?:o)?edema|\bdme\b|\bcsme\b|h3\d\.\d*1\d? ?macular edema|e1[01]\.3\d1"),
    ("proliferative diabetic retinopathy", r"proliferative diabetic retinopathy|\bpdr\b|e1[01]\.35"),
    ("nonproliferative diabetic retinopathy", r"non-?proliferative|\bnpdr\b|background diabetic|e1[01]\.3[234]"),
    ("diabetes without retinopathy", r"without (?:diabetic )?retinopathy|no diabetic retinopathy|diabetes without complications|e1[01]\.9"),
    ("wet amd", r"wet (?:amd|macular degeneration)|exudative|neovascular amd|choroidal neovascular|\bcnv\b|h35\.32"),
    ("dry amd", r"dry (?:amd|macular degeneration)|non-?exudative|geographic atrophy|h35\.31"),
    ("macular hole", r"macular hole"),
    ("epiretinal membrane", r"epiretinal|\berm\b|macular pucker|h35\.37"),
    ("central retinal vein occlusion", r"central retinal vein|\bcrvo\b"),
    ("branch retinal vein occlusion", r"branch retinal vein|\bbrvo\b"),
    ("retinal artery occlusion", r"retinal artery occlusion|\bcrao\b|\bbrao\b"),
    ("retinal detachment", r"retinal detachment|detached retina|\brd\b"),
    ("retinal tear", r"retinal tear|horseshoe tear|retinal break"),
    ("posterior vitreous detachment", r"posterior vitreous detachment|\bpvd\b|h43\.81"),
    ("central serous chorioretinopathy", r"central serous|\bcsc\b|\bcscr\b"),
    ("cystoid macular edema", r"cystoid macular|\bcme\b|irvine"),
    ("endophthalmitis", r"endophthalmitis"),
    ("normal tension glaucoma", r"normal[- ]tension|low[- ]tension glaucoma"),
    ("angle closure glaucoma", r"angle[- ]closure|narrow angle|\bpacg?\b|h40\.2"),
    ("pigment dispersion", r"pigment dispersion|pigmentary glaucoma"),
    ("pseudoexfoliation", r"pseudo-?exfoliation|\bpxf\b|\bpex\b"),
    ("primary open angle glaucoma", r"open[- ]angle glaucoma|\bpoag\b|h40\.11|glaucoma"),
    ("ocular hypertension", r"ocular hypertension|\boht\b|h40\.05"),
    ("glaucoma suspect", r"glaucoma suspect|h40\.0[0-2]"),
    ("posterior capsule opacification", r"posterior capsul(?:e|ar) opacification|\bpco\b|secondary cataract|after-?cataract|h26\.4"),
    ("cataract", r"cataract|nuclear sclerosis|h25\.|h26\.9"),
    ("pseudophakia", r"pseudophak|z96\.1"),
    ("fuchs dystrophy", r"fuchs"),
    ("keratoconus", r"keratoconus|h18\.6"),
    ("herpes simplex keratitis", r"herpe(?:s|tic) (?:simplex )?keratitis|\bhsv\b|dendrit"),
    ("herpes zoster ophthalmicus", r"zoster|shingles|\bhzo\b"),
    ("corneal ulcer", r"corneal ulcer|bacterial keratitis|microbial keratitis|infiltrate"),
    ("corneal abrasion", r"abrasion"),
    ("recurrent corneal erosion", r"recurrent (?:corneal )?erosion"),
    ("dry eye", r"dry eye|keratoconjunctivitis sicca|\bkcs\b|h04\.12"),
    ("meibomian gland dysfunction", r"meibomian|\bmgd\b"),
    ("blepharitis", r"blepharitis"),
    ("allergic conjunctivitis", r"allergic conjunctivitis"),
    ("pinguecula", r"pinguecul"),
    ("pterygium", r"pterygi"),
    ("chalazion", r"chalazi"),
    ("anterior uveitis", r"uveitis|iritis|iridocyclitis"),
    ("amblyopia", r"amblyopi|lazy eye"),
    ("accommodative esotropia", r"accommodative esotropia"),
    ("esotropia", r"esotropi"),
    ("intermittent exotropia", r"intermittent exotropi"),
    ("exotropia", r"exotropi"),
    ("nasolacrimal duct obstruction", r"nasolacrimal|tear duct|\bnldo\b"),
    ("presbyopia", r"presbyopi"),
    ("myopia", r"myopi"),
    ("hyperopia", r"hyperopi|farsighted"),
    ("choroidal nevus", r"nev(?:us|i)\b|freckle"),
    ("legal blindness", r"legally blind|legal blindness"),
    ("convergence insufficiency", r"convergence insufficiency"),
    ("ectropion", r"ectropion"),
    ("optic neuritis", r"optic neuritis"),
    ("papilledema", r"papill?edema"),
    ("idiopathic intracranial hypertension", r"idiopathic intracranial|pseudotumor|\biih\b"),
    ("giant cell arteritis", r"giant cell|temporal arteritis|\bgca\b"),
    ("nonarteritic ischemic optic neuropathy", r"ischemic optic neuropathy|\bn?aion\b"),
    ("third nerve palsy", r"third (?:cranial )?nerve palsy|\bcn ?iii\b|oculomotor palsy"),
    ("sixth nerve palsy", r"sixth (?:cranial )?nerve palsy|\bcn ?vi\b|abducens"),
    ("fourth nerve palsy", r"fourth (?:cranial )?nerve palsy|\bcn ?iv\b|trochlear"),
    ("hyphema", r"hyphema"),
    ("viral conjunctivitis", r"viral conjunctivitis|adenovir"),
    ("conjunctivitis", r"conjunctivitis|pink eye"),
    ("migraine with aura", r"migraine|visual aura|ocular migraine"),
    ("sleep apnea", r"sleep apnea|\bosa\b|cpap"),
    ("thyroid eye disease", r"thyroid eye|graves|\bted\b"),
    ("ptosis", r"ptosis"),
    ("diabetes", r"diabet|e11\.|e10\."),
    ("hypertensive retinopathy", r"hypertensive retinopathy"),
    ("tobacco use", r"smok|tobacco|cigarette|vap"),
    ("hypertension", r"high blood pressure|\bhypertension\b|\bhtn\b"),
    ("asthma", r"asthma|\bcopd\b"),
    ("stroke", r"stroke|\btia\b"),
    ("multiple sclerosis", r"multiple sclerosis|\bms\b"),
]

MEDICATIONS = [
    ("dorzolamide-timolol", r"dorzolamide[- /]timolol|cosopt"),
    ("brimonidine-timolol", r"brimonidine[- /]timolol|combigan"),
    ("netarsudil-latanoprost", r"netarsudil[- /]latanoprost|rocklatan"),
    ("tobramycin-dexamethasone", r"tobramycin[- /]dexamethasone|tobradex"),
    ("neomycin-polymyxin-dexamethasone", r"maxitrol|neomycin"),
    ("latanoprost", r"latanoprost|xalatan"),
    ("bimatoprost", r"bimatoprost|lumigan"),
    ("travoprost", r"travoprost|travatan"),
    ("timolol", r"timolol|timoptic"),
    ("redness relief drops", r"visine|redness reliev\w*|redness relief|get the red out|tetrahydrozoline|naphazoline|lumify"),
    ("brimonidine", r"brimonidine|alphagan"),
    ("dorzolamide", r"dorzolamide|trusopt"),
    ("brinzolamide", r"brinzolamide|azopt"),
    ("netarsudil", r"netarsudil|rhopressa"),
    ("acetazolamide", r"acetazolamide|diamox"),
    ("prednisolone acetate", r"prednisolone|pred forte"),
    ("difluprednate", r"difluprednate|durezol"),
    ("loteprednol", r"loteprednol|lotemax"),
    ("dexamethasone drops", r"dexamethasone"),
    ("oral prednisone", r"prednisone"),
    ("methylprednisolone", r"methylprednisolone|solu-?medrol"),
    ("moxifloxacin", r"moxifloxacin|vigamox"),
    ("ofloxacin", r"ofloxacin|ocuflox"),
    ("ciprofloxacin", r"ciprofloxacin|ciloxan"),
    ("tobramycin", r"tobramycin|tobrex"),
    ("polymyxin-trimethoprim", r"polytrim|polymyxin"),
    ("erythromycin ointment", r"erythromycin"),
    ("fortified antibiotics", r"fortified"),
    ("ketorolac", r"ketorolac|acular"),
    ("bromfenac", r"bromfenac|prolensa"),
    ("nepafenac", r"nepafenac|ilevro|nevanac"),
    ("cyclosporine", r"cyclosporine|restasis|cequa"),
    ("lifitegrast", r"lifitegrast|xiidra"),
    ("artificial tears", r"artificial tears?|lubricating drops|preservative[- ]free tears|\btears\b"),
    ("lubricating ointment", r"lubricating ointment|bland ointment|gel at (?:night|bedtime)"),
    ("olopatadine", r"olopatadine|pataday|patanol"),
    ("ketotifen", r"ketotifen|zaditor"),
    ("atropine", r"atropine"),
    ("cyclopentolate", r"cyclopentolate|cyclogyl"),
    ("aflibercept", r"aflibercept|eylea"),
    ("ranibizumab", r"ranibizumab|lucentis"),
    ("bevacizumab", r"bevacizumab|avastin"),
    ("faricimab", r"faricimab|vabysmo"),
    ("valacyclovir", r"valacyclovir|valtrex"),
    ("acyclovir", r"acyclovir"),
    ("trifluridine", r"trifluridine|viroptic"),
    ("ganciclovir gel", r"ganciclovir|zirgan"),
    ("doxycycline", r"doxycycline"),
    ("azithromycin", r"azithromycin|azasite"),
    ("hypertonic saline", r"muro|hypertonic|sodium chloride 5"),
    ("aspirin", r"aspirin"),
    ("metformin", r"metformin"),
    ("insulin", r"insulin"),
    ("omega-3", r"omega|fish oil"),
    ("areds vitamins", r"areds|eye vitamins|preservision"),
    ("warm compresses", r"warm compress"),
    ("lid taping", r"tape (?:the |your )?(?:lid|eye)|lid taping|taping"),
    ("daily disposable contact lenses", r"daily disposable|dailies"),
    ("lid hygiene", r"lid (?:hygiene|scrubs?|wipes)|hypochlorous"),
    ("patching", r"patch(?:ing)?\b"),
    ("topiramate", r"topiramate|topamax"),
    ("tamsulosin", r"tamsulosin|flomax"),
    ("hydroxychloroquine", r"hydroxychloroquine|plaquenil"),
    ("anticoagulant", r"warfarin|apixaban|eliquis|coumadin|xarelto|rivaroxaban|blood thinner"),
]

# Orders and procedures share one table: the category (order / procedure_today / declined / history) says when.
PROCEDURES = [
    ("oct rnfl", r"oct (?:of )?(?:the )?(?:rnfl|nerve|optic nerve|disc)|rnfl|nerve fiber layer|92133"),
    ("oct angiography", r"oct-?a\b|oct angiogra"),
    ("ct angiography", r"\bcta\b|\bct angiogra|angiogram of the head"),
    ("oct macula", r"oct|optical coherence|92134"),
    ("visual field", r"visual fields?|humphrey|\bhvf\b|perimetry|\b24-2\b|\b10-2\b|92083"),
    ("fluorescein angiography", r"fluorescein|angiogra|\bfa\b|\bivfa\b|92235"),
    ("fundus photography", r"fundus photo|retinal photo|photos? of the (?:back|retina)|92250"),
    ("b-scan ultrasound", r"b-?scan|ultrasound"),
    ("corneal topography", r"topograph|tomograph|pentacam"),
    ("pachymetry", r"pachymetr|corneal thickness"),
    ("gonioscopy", r"gonio"),
    ("biometry", r"biometr|iol master|\biol (?:calc|measure)|lens measurements"),
    ("specular microscopy", r"specular|endothelial cell count"),
    ("cycloplegic refraction", r"cycloplegic"),
    ("reading glasses", r"readers|reading glasses|cheaters"),
    ("glasses prescription", r"glasses|spectacle|eyeglass"),
    ("mri brain and orbits", r"\bmri\b|magnetic resonance"),
    ("ct head", r"\bct\b|cat scan"),
    ("fresnel prism", r"fresnel|press-on prism|stick-on prism|prism"),
    ("sleep study", r"sleep study|polysomnogra"),
    ("lumbar puncture", r"lumbar puncture|spinal tap"),
    ("inflammatory markers", r"\besr\b|\bcrp\b|sed rate|sedimentation|c-reactive|inflammatory markers"),
    ("temporal artery biopsy", r"temporal artery biopsy|biopsy"),
    ("hba1c", r"a1c|hemoglobin a1c"),
    ("sickle cell screen", r"sickle"),
    ("blood pressure check", r"blood pressure"),
    ("corneal culture", r"cultur|scraping"),
    ("anterior chamber tap", r"tap and inject|anterior chamber tap|vitreous tap"),
    ("intravitreal antibiotics", r"intravitreal antibiotic|vancomycin|ceftazidime"),
    ("steroid implant", r"steroid implant|ozurdex|iluvien|dexamethasone implant"),
    ("intravitreal injection", r"intravitreal|injection|inject|67028"),
    ("cataract surgery", r"cataract (?:surgery|extraction|operation)|phaco|66984|lens replacement"),
    ("yag capsulotomy", r"\byag\b|capsulotomy|66821"),
    ("selective laser trabeculoplasty", r"\bslt\b|trabeculoplasty|65855"),
    ("laser suture lysis", r"suture lysis|cut a suture"),
    ("laser peripheral iridotomy", r"iridotomy|\blpi\b|\bpi\b laser|66761"),
    ("panretinal photocoagulation", r"panretinal|\bprp\b|67228"),
    ("focal laser", r"focal laser|grid laser|67210"),
    ("laser retinopexy", r"retinopexy|barrier laser|laser (?:around|demarcat)|67145"),
    ("vitrectomy", r"vitrectomy|\bppv\b|67036|67040|67108"),
    ("pneumatic retinopexy", r"pneumatic"),
    ("scleral buckle", r"scleral buckle|buckle"),
    ("trabeculectomy", r"trabeculectomy|tube shunt|glaucoma surgery|\bmigs\b|istent|hydrus"),
    ("corneal crosslinking", r"cross-?link|\bcxl\b"),
    ("corneal transplant", r"transplant|\bdmek\b|\bdsaek\b|keratoplasty"),
    ("punctal plugs", r"punct(?:al|um) plugs?|plugs?\b"),
    ("debridement", r"debride"),
    ("bandage contact lens", r"bandage (?:contact )?lens"),
    ("amniotic membrane", r"amniotic|prokera"),
    ("pterygium excision", r"pterygium (?:excision|removal|surgery)|(?:excise|remove) the pterygium"),
    ("chalazion excision", r"incision and curettage|\bi ?& ?c\b|excis"),
    ("strabismus surgery", r"strabismus surgery|muscle surgery|eye muscle"),
    ("nasolacrimal probing", r"probing|massage"),
    ("dilated exam", r"dilat"),
    ("contact lens fitting", r"contact lens fit"),
    ("lasik", r"lasik|refractive surgery|\bprk\b"),
    ("eyelid surgery", r"blepharoplasty|ptosis repair|eyelid surgery"),
    ("referral to retina", r"refer\w* (?:to )?(?:a |the )?retina"),
    ("referral to glaucoma", r"refer\w* (?:to )?(?:a |the )?glaucoma"),
    ("referral to cornea", r"refer\w* (?:to )?(?:a |the )?cornea"),
    ("referral to neuro-ophthalmology", r"neuro-?ophth"),
    ("referral to neurology", r"neurolog"),
    ("referral to endocrinology", r"endocrin"),
    ("referral to primary care", r"primary care|\bpcp\b|internist|family doctor"),
    ("referral to rheumatology", r"rheumatolog"),
    ("referral to pediatric ophthalmology", r"pediatric ophth"),
    ("referral to oculoplastics", r"oculoplastic|plastics"),
    ("emergency department", r"emergency (?:room|department)|\ber\b|\bed\b"),
]

SYMPTOMS = [
    ("flashes", r"flash"), ("floaters", r"floater|spots|cobweb"), ("curtain", r"curtain|shadow|veil"),
    ("blurred vision", r"blur|hazy|foggy|fuzzy|can'?t see well|vision (?:is )?(?:worse|down)|vision loss|decreased vision"),
    ("distortion", r"distort|wavy|bent|metamorphops"), ("pain", r"pain|ache|hurts?"), ("redness", r"red(?:ness)?\b"),
    ("discharge", r"discharge|crust|goop|mucus"), ("itching", r"itch"), ("tearing", r"tearing|watery|watering"),
    ("burning", r"burn"), ("foreign body sensation", r"foreign body|gritty|sandy|scratchy"),
    ("photophobia", r"light sensitiv|photophob|light hurts"), ("glare", r"glare|halos?"), ("double vision", r"double|diplopia"),
    ("headache", r"headache"), ("jaw claudication", r"jaw"), ("scalp tenderness", r"scalp"),
    ("eye turning", r"turn(?:s|ing)? (?:in|out)|cross(?:ed|ing)|wander"), ("squinting", r"squint"),
    ("transient vision loss", r"transient|went black|graying out|grey(?:ed)? out|obscuration"),
    ("pulsatile tinnitus", r"whoosh|pulsatile|tinnitus"), ("nausea", r"nausea|vomit"), ("droopy lid", r"droop"),
    ("color vision loss", r"colou?r(?:s)? (?:look|seem|washed|desaturat)|washed out"), ("dryness", r"dry"),
    ("night vision difficulty", r"night"), ("eye strain", r"strain|tired eyes"),
]

HISTORY = PROCEDURES + DIAGNOSES + MEDICATIONS   # a history fact names a past procedure, condition or medication

TABLES = {"diagnosis": DIAGNOSES, "medication": MEDICATIONS, "order": PROCEDURES, "procedure_today": PROCEDURES,
          "test_today": PROCEDURES, "declined": PROCEDURES + MEDICATIONS, "symptom": SYMPTOMS, "history": HISTORY}

# 1.1.0: every alias must start at a word boundary. Before, aliases matched inside other words: "acular" (Acular) inside
# "macular" made "wet macular degeneration" the drug ketorolac, and "oct" inside "doctor" made an order an OCT.
_COMPILED = {cat: [(k, re.compile(rf"\b(?:{p})", re.I)) for k, p in tbl] for cat, tbl in TABLES.items()}
KNOWN = {cat: {k for k, _ in tbl} for cat, tbl in TABLES.items()}


def canonical(category: str, text: str) -> str:
    """First canonical key whose pattern occurs in text, else 'unknown:<text>' (which never matches a reference)."""
    if category in ("exam", "measurement", "follow_up"):
        return text
    if text in KNOWN.get(category, ()):        # already canonical
        return text
    for key, rx in _COMPILED.get(category, []):
        if rx.search(text or ""):
            return key
    return "unknown:" + " ".join((text or "").lower().split())[:60]


def canonical_all(category: str, text: str) -> list[str]:
    """Every canonical key whose pattern matches (for a line that lists several orders, e.g. 'OCT and visual field').
    A key whose matched words lie inside another key's match is dropped ('oct rnfl' wins over 'oct macula')."""
    spans = []
    for key, rx in _COMPILED.get(category, []):
        for m in rx.finditer(text or ""):
            spans.append((m.start(), m.end(), key))
            break
    keep = []
    for s, e, k in spans:
        if not any((s2 <= s and e <= e2) and (s2, e2) != (s, e) for s2, e2, _ in spans) and \
           not any((s2, e2) == (s, e) and spans.index((s2, e2, k2)) < spans.index((s, e, k)) for s2, e2, k2 in spans):
            keep.append(k)
    return list(dict.fromkeys(keep))
