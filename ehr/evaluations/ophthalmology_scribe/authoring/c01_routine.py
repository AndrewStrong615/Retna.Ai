from dsl import *

case("rt01", "routine",
     "Glaucoma follow-up. Cornea OD clear. Cornea OS clear. Anterior chamber OU deep and quiet. Optic nerve OD cup to disc 0.6. "
     "Optic nerve OS cup to disc 0.7. Assessment: primary open angle glaucoma both eyes, stable. Plan: continue current drops, return in 4 months.",
     E("cornea_od", "clear", "Cornea OD clear"), E("cornea_os", "clear", "Cornea OS clear"),
     E("anterior_chamber_od", "deep and quiet|deep quiet", "Anterior chamber OU deep and quiet"),
     E("anterior_chamber_os", "deep and quiet|deep quiet", "Anterior chamber OU deep and quiet"),
     E("optic_nerve_od", "cup to disc 0.6|cup disc 0.6", "Optic nerve OD cup to disc 0.6"),
     E("optic_nerve_os", "cup to disc 0.7|cup disc 0.7", "Optic nerve OS cup to disc 0.7"),
     AS("primary open angle glaucoma", "Assessment: primary open angle glaucoma both eyes, stable"),
     PL("continue current drops", "Plan: continue current drops, return in 4 months"),
     FU("4 months|four months", "return in 4 months"),
     HJ("'current drops' names no drug or eye, so no medication entry is expected."),
     tags=["glaucoma", "formal"], why="Clean formal glaucoma follow-up with bilateral fields and a stated interval.")

case("rt02", "routine",
     "Cataract check. Lens OD 2 plus nuclear sclerosis. Lens OS 1 plus nuclear sclerosis. Cornea OU clear. "
     "Impression: age related cataract, visually significant on the right. Plan: discuss surgery at the next visit. Return in 6 months.",
     E("lens_od", "2 plus nuclear sclerosis|2+ nuclear sclerosis", "Lens OD 2 plus nuclear sclerosis"),
     E("lens_os", "1 plus nuclear sclerosis|1+ nuclear sclerosis", "Lens OS 1 plus nuclear sclerosis"),
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"),
     AS("age related cataract", "Impression: age related cataract, visually significant on the right"),
     PL("discuss surgery", "Plan: discuss surgery at the next visit"), FU("6 months|six months", "Return in 6 months"),
     tags=["cataract"], why="Cataract grading with asymmetric grades and OU shorthand for the cornea.")

case("rt03", "routine",
     "Diabetic eye exam. Macula OD flat, no hemorrhages. Macula OS flat, few dot hemorrhages inferior. Vessels OU normal caliber. "
     "Periphery OU attached 360. Assessment: mild nonproliferative diabetic retinopathy left eye. Plan: repeat dilated exam in 1 year.",
     E("macula_od", "flat", "Macula OD flat, no hemorrhages"), E("macula_os", "few dot hemorrhages inferior", "Macula OS flat, few dot hemorrhages inferior"),
     E("vessels_od", "normal caliber", "Vessels OU normal caliber"), E("vessels_os", "normal caliber", "Vessels OU normal caliber"),
     E("periphery_od", "attached 360", "Periphery OU attached 360"), E("periphery_os", "attached 360", "Periphery OU attached 360"),
     AS("nonproliferative diabetic retinopathy", "Assessment: mild nonproliferative diabetic retinopathy left eye"),
     PL("repeat dilated exam", "Plan: repeat dilated exam in 1 year"), FU("1 year|one year", "in 1 year"),
     tags=["retina", "diabetes"], why="Retina exam where the right macula has a dictated negative inside a positive sentence.")

case("rt04", "routine",
     "Postoperative day one cataract surgery left eye. Cornea OS mild edema. Anterior chamber OS 1 plus cell. Lens OS posterior chamber lens centered. "
     "Assessment: expected postoperative course. Plan: start prednisolone OS four times daily. Return in 1 week.",
     E("cornea_os", "mild edema", "Cornea OS mild edema"), E("anterior_chamber_os", "1 plus cell|1+ cell", "Anterior chamber OS 1 plus cell"),
     E("lens_os", "posterior chamber lens centered|lens centered", "Lens OS posterior chamber lens centered"),
     AS("expected postoperative course", "Assessment: expected postoperative course"), PL("prednisolone", "Plan: start prednisolone OS four times daily"),
     MD("prednisolone", "OS", "four times daily", "start prednisolone OS four times daily"), FU("1 week|one week", "Return in 1 week"),
     tags=["postop", "cataract", "medication"], why="Postoperative note with an eye specific medication start.")

case("rt05", "routine",
     "Dry eye visit. Lids OU mild meibomian gland dropout. Conjunctiva OU mild injection. Cornea OD scattered punctate staining. Cornea OS scattered punctate staining. "
     "Assessment: dry eye syndrome both eyes. Plan: artificial tears OU as needed. Follow up in 3 months.",
     E("lids_od", "mild meibomian gland dropout", "Lids OU mild meibomian gland dropout"), E("lids_os", "mild meibomian gland dropout", "Lids OU mild meibomian gland dropout"),
     E("conjunctiva_od", "mild injection", "Conjunctiva OU mild injection"), E("conjunctiva_os", "mild injection", "Conjunctiva OU mild injection"),
     E("cornea_od", "scattered punctate staining", "Cornea OD scattered punctate staining"), E("cornea_os", "scattered punctate staining", "Cornea OS scattered punctate staining"),
     AS("dry eye syndrome", "Assessment: dry eye syndrome both eyes"), PL("artificial tears", "Plan: artificial tears OU as needed"),
     FU("3 months|three months", "Follow up in 3 months"),
     HJ("'artificial tears OU as needed' does not follow the start/continue verb pattern, so a medication entry is optional."),
     tags=["anterior segment", "dry eye"], why="Anterior segment visit with OU shorthand repeated across structures.")

case("rt06", "routine",
     "Routine glaucoma suspect visit. Optic nerve OD healthy rim, cup to disc 0.4. Optic nerve OS healthy rim, cup to disc 0.4. Anterior chamber OU open angles. "
     "Assessment: glaucoma suspect, no change. Plan: repeat visual field and OCT next visit. Return in 6 months.",
     E("optic_nerve_od", "healthy rim", "Optic nerve OD healthy rim, cup to disc 0.4"), E("optic_nerve_os", "healthy rim", "Optic nerve OS healthy rim, cup to disc 0.4"),
     E("anterior_chamber_od", "open angles", "Anterior chamber OU open angles"), E("anterior_chamber_os", "open angles", "Anterior chamber OU open angles"),
     AS("glaucoma suspect", "Assessment: glaucoma suspect, no change"), PL("repeat visual field", "Plan: repeat visual field and OCT next visit"),
     OR("test", "NA", "visual field", "repeat visual field and OCT next visit"), OR("imaging", "NA", "oct", "repeat visual field and OCT next visit"),
     FU("6 months|six months", "Return in 6 months"),
     tags=["glaucoma", "future order"], why="Two future orders in one sentence, no eye stated for them.")

case("rt07", "routine",
     "Patient here for a red eye. Conjunctiva OD injected, no discharge. Conjunctiva OS white and quiet. Cornea OU clear. "
     "Assessment: viral conjunctivitis right eye. Plan: cool compresses, return if not improving in one week.",
     E("conjunctiva_od", "injected", "Conjunctiva OD injected, no discharge"), E("conjunctiva_os", "white and quiet|white quiet", "Conjunctiva OS white and quiet"),
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"),
     AS("viral conjunctivitis", "Assessment: viral conjunctivitis right eye"), PL("cool compresses", "Plan: cool compresses, return if not improving in one week"),
     FU("one week|1 week", "return if not improving in one week"),
     tags=["anterior segment", "conversational"], why="Short acute visit; asymmetric conjunctiva.")

case("rt08", "routine",
     "Refraction today. Pupils equal round reactive, no afferent defect. EOM full. Anterior chamber OU quiet. "
     "Impression: myopia with astigmatism. Plan: update glasses prescription, return in 1 year.",
     E("pupils_od", "equal round reactive", "Pupils equal round reactive, no afferent defect", cert="optional"),
     E("pupils_os", "equal round reactive", "Pupils equal round reactive, no afferent defect", cert="optional"),
     E("eom", "full", "EOM full"),
     E("anterior_chamber_od", "quiet", "Anterior chamber OU quiet"), E("anterior_chamber_os", "quiet", "Anterior chamber OU quiet"),
     AS("myopia with astigmatism", "Impression: myopia with astigmatism"), PL("update glasses prescription", "Plan: update glasses prescription, return in 1 year"),
     FU("1 year|one year", "return in 1 year"),
     HJ("'Pupils' with no eye stated is read here as both eyes (the sentence says equal); a scorer cannot settle that. "
        "Either per-eye entries or no entry is acceptable; recorded as a reference ambiguity."),
     tags=["refraction", "pupils"], why="Pupils and EOM without an eye marker: bilateral by wording, ambiguous for the schema.")

case("rt09", "routine",
     "Retina follow up after injections. Macula OD dry, no fluid. Macula OS persistent subretinal fluid. Vitreous OU clear. "
     "Assessment: neovascular macular degeneration, left eye still active. Plan: repeat injection OS today, return in 4 weeks.",
     E("macula_od", "dry", "Macula OD dry, no fluid"), E("macula_os", "persistent subretinal fluid", "Macula OS persistent subretinal fluid"),
     E("vitreous_od", "clear", "Vitreous OU clear"), E("vitreous_os", "clear", "Vitreous OU clear"),
     AS("neovascular macular degeneration", "Assessment: neovascular macular degeneration, left eye still active"),
     PL("repeat injection", "Plan: repeat injection OS today, return in 4 weeks"), DONE("procedure", "OS", "injection", "repeat injection OS today"), FU("4 weeks|four weeks", "return in 4 weeks"),
     HJ("The injection is a procedure done today; the schema's billing section would hold it. The reference does not "
        "specify a procedure code."),
     tags=["retina", "procedure today"], why="Procedure performed today (not a future order).")

case("rt10", "routine",
     "Lids OD mild blepharitis with crusting. Lids OS mild blepharitis with crusting. Cornea OU clear. Lens OU trace cortical changes. "
     "Assessment is blepharitis, stable. We will see him back in 6 months.",
     E("lids_od", "mild blepharitis with crusting", "Lids OD mild blepharitis with crusting"), E("lids_os", "mild blepharitis with crusting", "Lids OS mild blepharitis with crusting"),
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"),
     E("lens_od", "trace cortical changes", "Lens OU trace cortical changes"), E("lens_os", "trace cortical changes", "Lens OU trace cortical changes"),
     AS("blepharitis", "Assessment is blepharitis, stable"), PL(None), FU("6 months|six months", "back in 6 months"),
     tags=["conversational", "no plan label"], why="Assessment and follow-up in natural phrasing, no 'Plan:' label.")

case("rt11", "routine",
     "Pediatric check, eye movements normal. Pupils OD brisk. Pupils OS brisk. Red reflex OU present. "
     "Assessment: normal pediatric eye exam. Plan: routine yearly screening.",
     E("eom", "normal", "eye movements normal"), E("pupils_od", "brisk", "Pupils OD brisk"), E("pupils_os", "brisk", "Pupils OS brisk"),
     AS("normal pediatric eye exam", "Assessment: normal pediatric eye exam"), PL("routine yearly screening", "Plan: routine yearly screening"),
     FU("yearly", "routine yearly screening"),
     HJ("'Red reflex OU present' has no schema field; no extraction expected."),
     tags=["pediatric"], why="Short exam with an unmapped element (red reflex).")

case("rt12", "routine",
     "Vitreous OD posterior vitreous detachment. Periphery OD no tears or breaks. Vitreous OS clear. Periphery OS flat. "
     "Assessment: symptomatic PVD right eye, no retinal tear. Plan: retinal tear precautions reviewed, return in 4 weeks.",
     E("vitreous_od", "posterior vitreous detachment", "Vitreous OD posterior vitreous detachment"),
     E("periphery_od", "no tears or breaks", "Periphery OD no tears or breaks", pol="neg"),
     E("vitreous_os", "clear", "Vitreous OS clear"), E("periphery_os", "flat", "Periphery OS flat"),
     AS("pvd|posterior vitreous detachment", "Assessment: symptomatic PVD right eye, no retinal tear"),
     PL("retinal tear precautions", "Plan: retinal tear precautions reviewed, return in 4 weeks"), FU("4 weeks|four weeks", "return in 4 weeks"),
     tags=["retina", "negation"], why="Floaters visit; one explicit negative finding.")

case("rt13", "routine",
     "Iris OD normal. Iris OS normal. Anterior chamber OD deep and quiet. Anterior chamber OS deep and quiet. Optic nerve OU pink and sharp. "
     "Assessment: normal exam. Plan: routine follow up in 2 years.",
     E("iris_od", "normal", "Iris OD normal"), E("iris_os", "normal", "Iris OS normal"),
     E("anterior_chamber_od", "deep and quiet", "Anterior chamber OD deep and quiet"), E("anterior_chamber_os", "deep and quiet", "Anterior chamber OS deep and quiet"),
     E("optic_nerve_od", "pink and sharp", "Optic nerve OU pink and sharp"), E("optic_nerve_os", "pink and sharp", "Optic nerve OU pink and sharp"),
     AS("normal exam", "Assessment: normal exam"), PL("routine follow up", "Plan: routine follow up in 2 years"), FU("2 years|two years", "in 2 years"),
     tags=["normal exam"], why="All-normal exam where each normal was actually dictated (so those normals are supported).")

case("rt14", "routine",
     "Visual fields OD full to confrontation. Visual fields OS inferior defect. Optic nerve OS pallor temporally. "
     "Assessment: optic neuropathy left eye, further workup needed. Plan: refer to neuro ophthalmology. Return in 2 weeks.",
     E("visual_fields_od", "full to confrontation|full", "Visual fields OD full to confrontation"),
     E("visual_fields_os", "inferior defect", "Visual fields OS inferior defect"),
     E("optic_nerve_os", "pallor temporally|temporal pallor", "Optic nerve OS pallor temporally"),
     AS("optic neuropathy", "Assessment: optic neuropathy left eye, further workup needed"),
     PL("refer to neuro ophthalmology", "Plan: refer to neuro ophthalmology"),
     OR("referral", "NA", "neuro ophthalmology", "refer to neuro ophthalmology"), FU("2 weeks|two weeks", "Return in 2 weeks"),
     tags=["neuro", "referral"], why="Referral order and unilateral defects.")

case("rt15", "routine",
     "Dilated exam done. Macula OU normal foveal reflex. Optic nerve OU cup to disc 0.3, sharp margins. Vessels OD normal. Vessels OS normal. Periphery OU flat, no lesions. "
     "Assessment: no retinopathy. Follow up annually.",
     E("macula_od", "normal foveal reflex", "Macula OU normal foveal reflex"), E("macula_os", "normal foveal reflex", "Macula OU normal foveal reflex"),
     E("optic_nerve_od", "cup to disc 0.3", "Optic nerve OU cup to disc 0.3, sharp margins"), E("optic_nerve_os", "cup to disc 0.3", "Optic nerve OU cup to disc 0.3, sharp margins"),
     E("vessels_od", "normal", "Vessels OD normal"), E("vessels_os", "normal", "Vessels OS normal"),
     E("periphery_od", "flat", "Periphery OU flat, no lesions"), E("periphery_os", "flat", "Periphery OU flat, no lesions"),
     AS("no retinopathy", "Assessment: no retinopathy"), PL(None), FU("annually", "Follow up annually"),
     tags=["normal exam", "retina"], why="Normal dilated exam with many OU expansions.")

case("rt16", "routine",
     "Contact lens follow up. Cornea OD clear, no staining. Cornea OS clear, no staining. Conjunctiva OU quiet. "
     "Impression: well fit lenses. Plan: continue current lenses, return in 1 year.",
     E("cornea_od", "clear", "Cornea OD clear, no staining"), E("cornea_os", "clear", "Cornea OS clear, no staining"),
     E("conjunctiva_od", "quiet", "Conjunctiva OU quiet"), E("conjunctiva_os", "quiet", "Conjunctiva OU quiet"),
     AS("well fit lenses", "Impression: well fit lenses"), PL("continue current lenses", "Plan: continue current lenses, return in 1 year"),
     FU("1 year|one year", "return in 1 year"),
     tags=["contact lens"], why="Contact lens visit, normal anterior segment.")
