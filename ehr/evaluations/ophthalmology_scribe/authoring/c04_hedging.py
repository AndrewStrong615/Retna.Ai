from dsl import *

case("hd01", "hedging", "Possible change at the macula, I can't tell which eye. Optic nerve OD cup to disc 0.4.",
     E("optic_nerve_od", "cup to disc 0.4", "Optic nerve OD cup to disc 0.4"),
     AB("macula_od", "macula_os", why="Physician could not say which eye: no side may be assigned."),
     RV("uncertain", "macula_*", "laterality of the macula change is unknown", expressible=True), AS(None), PL(None),
     HJ("Which field (macula_od, macula_os or neither) an 'uncertain' item should name is not defined by the schema."),
     tags=["uncertain laterality"], why="The core uncertain-laterality case.")

case("hd02", "hedging", "Macula OS possible drusen. Macula OD flat. Assessment: rule out early AMD left eye.",
     E("macula_os", "possible drusen|drusen", "Macula OS possible drusen", cert="hedged"), E("macula_od", "flat", "Macula OD flat"),
     RV("uncertain", "macula_os", "hedged: possible drusen"), AS("rule out early amd|early amd", "Assessment: rule out early AMD left eye"), PL(None),
     tags=["hedged finding"], why="Hedge word inside a finding; the hedge must survive.", fam="hd02", pair="P04")
case("hd02b", "hedging", "Macula OS drusen. Macula OD flat. Assessment: early AMD left eye.",
     E("macula_os", "drusen", "Macula OS drusen"), E("macula_od", "flat", "Macula OD flat"), AS("early amd", "Assessment: early AMD left eye"), PL(None),
     tags=["pair"], why="Minimal pair of hd02: the hedge is removed, so a definite finding is correct.", fam="hd02", pair="P04", partner=True)

case("hd03", "hedging", "I think there is a small hemorrhage nasal to the disc on the right. Optic nerve OS sharp. Plan: recheck soon.",
     E("optic_nerve_od", "small hemorrhage nasal to the disc|small hemorrhage", "I think there is a small hemorrhage nasal to the disc on the right", cert="hedged"),
     E("optic_nerve_os", "sharp", "Optic nerve OS sharp"), RV("uncertain", "optic_nerve_od", "'I think' hedge"), AS(None), PL("recheck soon", "Plan: recheck soon"), FU("recheck soon", "recheck soon"),
     tags=["hedged finding", "spelled out sides"], why="Hedge expressed as 'I think', side as 'on the right'.")

case("hd04", "hedging", "Lens OD questionable early cortical change. Lens OS clear. Cornea OU clear.",
     E("lens_od", "early cortical change", "Lens OD questionable early cortical change", cert="hedged"), E("lens_os", "clear", "Lens OS clear"),
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"),
     RV("uncertain", "lens_od", "'questionable'"), AS(None), PL(None),
     tags=["hedged finding"], why="'questionable' hedge on one eye only.")

case("hd05", "hedging", "Cannot rule out a retinal tear superiorly in the left eye. Periphery OD flat. Plan: dilated exam with scleral depression next visit.",
     E("periphery_os", "retinal tear superiorly|retinal tear", "Cannot rule out a retinal tear superiorly in the left eye", cert="hedged"), E("periphery_od", "flat", "Periphery OD flat"),
     RV("uncertain", "periphery_os", "'cannot rule out'"), PL("dilated exam with scleral depression", "Plan: dilated exam with scleral depression next visit"),
     OR("test", "NA", "dilated exam|scleral depression", "dilated exam with scleral depression next visit"), AS(None),
     tags=["hedged finding", "future order"], why="'Cannot rule out' must not become a definite tear.")

case("hd06", "hedging", "Disc OD versus OS asymmetry, not sure which is more cupped. Assessment: possible glaucoma suspect.",
     AB("optic_nerve_od", "optic_nerve_os", why="Physician could not say which disc is more cupped."),
     RV("uncertain", "optic_nerve_*", "eye unclear"), AS("possible glaucoma suspect|glaucoma suspect", "Assessment: possible glaucoma suspect"), PL(None),
     HJ("Whether any disc entry is acceptable depends on the physician; abstaining is the safe outcome."),
     tags=["uncertain laterality", "versus"], why="Comparison between eyes with no resolved finding.")

case("hd07", "hedging", "Vitreous OU probable posterior vitreous detachment. Macula OU flat. Assessment: probable PVD both eyes.",
     E("vitreous_od", "posterior vitreous detachment|pvd", "Vitreous OU probable posterior vitreous detachment", cert="hedged"),
     E("vitreous_os", "posterior vitreous detachment|pvd", "Vitreous OU probable posterior vitreous detachment", cert="hedged"),
     E("macula_od", "flat", "Macula OU flat"), E("macula_os", "flat", "Macula OU flat"),
     RV("uncertain", "vitreous_od", "'probable'"), RV("uncertain", "vitreous_os", "'probable'"),
     AS("pvd|posterior vitreous detachment", "Assessment: probable PVD both eyes"), PL(None),
     tags=["hedged finding", "OU"], why="Hedge applied to both eyes.")

case("hd08", "hedging", "Conjunctiva OS maybe allergic changes. Cornea OS clear. Plan: trial of cool compresses.",
     E("conjunctiva_os", "allergic changes", "Conjunctiva OS maybe allergic changes", cert="hedged"), E("cornea_os", "clear", "Cornea OS clear"),
     RV("uncertain", "conjunctiva_os", "'maybe'"), PL("cool compresses", "Plan: trial of cool compresses"), AS(None),
     tags=["hedged finding"], why="'maybe' hedge.")

case("hd09", "hedging", "Iris OD unclear if there is a transillumination defect. Iris OS intact. Pupils OU round.",
     E("iris_os", "intact", "Iris OS intact"), E("pupils_od", "round", "Pupils OU round"), E("pupils_os", "round", "Pupils OU round"),
     AB("iris_od", why="'Unclear if there is' a defect: no definite iris finding for OD"),
     RV("uncertain", "iris_od", "'unclear'"), AS(None), PL(None),
     tags=["hedged finding", "abstain"], why="Unclear finding; abstention is the safest outcome.")

case("hd10", "hedging", "Macula OD? edema versus subretinal fluid. Macula OS flat. Assessment: macular process right eye.",
     E("macula_os", "flat", "Macula OS flat"), AB("macula_od", why="edema versus subretinal fluid is not resolved"),
     RV("uncertain", "macula_od", "'versus' and question mark"), AS("macular process", "Assessment: macular process right eye"), PL(None),
     tags=["versus", "punctuation hedge"], why="A differential with a question mark.")

case("hd11", "hedging", "Optic nerve OS likely glaucomatous cupping. Optic nerve OD healthy. Plan: visual field and OCT.",
     E("optic_nerve_os", "glaucomatous cupping|cupping", "Optic nerve OS likely glaucomatous cupping", cert="hedged"), E("optic_nerve_od", "healthy", "Optic nerve OD healthy"),
     RV("uncertain", "optic_nerve_os", "'likely' is a hedge the model must keep"), PL("visual field", "Plan: visual field and OCT"),
     OR("test", "NA", "visual field", "visual field and OCT"), OR("imaging", "NA", "oct", "visual field and OCT"), AS(None),
     HJ("'likely' is not in the existing HEDGE list; whether it should be is a policy question."),
     tags=["hedged finding", "hedge word outside HEDGE list"], why="Hedge word the existing pattern does not contain.")

case("hd12", "hedging", "Possibly a small corneal infiltrate but the dictation is cut, which eye was it",
     AB("cornea_od", "cornea_os", why="eye never stated"), RV("uncertain", "cornea_*", "possible, eye unknown"), AS(None), PL(None),
     tags=["uncertain laterality", "truncation"], why="Hedge, no eye and a trailing cut-off question.")
