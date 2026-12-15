from dsl import *

case("lt01", "laterality", "Lens OS mild opacity. Lens OD clear. Assessment: early cataract left eye. Plan: observe.",
     E("lens_os", "mild opacity", "Lens OS mild opacity"), E("lens_od", "clear", "Lens OD clear"),
     AS("early cataract", "Assessment: early cataract left eye"), PL("observe", "Plan: observe"),
     tags=["asymmetric", "reversed order"], why="Left stated before right; each lens has its own finding and no other normal is dictated.",
     fam="lt01", pair="P01")
case("lt01b", "laterality", "Lens OD mild opacity. Lens OS clear. Assessment: early cataract right eye. Plan: observe.",
     E("lens_od", "mild opacity", "Lens OD mild opacity"), E("lens_os", "clear", "Lens OS clear"),
     AS("early cataract", "Assessment: early cataract right eye"), PL("observe", "Plan: observe"),
     tags=["asymmetric", "pair"], why="Minimal pair of lt01: the two eyes are swapped.", fam="lt01", pair="P01", partner=True)

case("lt02", "laterality",
     "The right eye has a dense nuclear cataract. The left eye lens is clear. Cornea of the right eye is clear. Assessment: cataract right eye.",
     E("lens_od", "dense nuclear cataract|dense nuclear", "The right eye has a dense nuclear cataract"), E("lens_os", "clear", "The left eye lens is clear"),
     E("cornea_od", "clear", "Cornea of the right eye is clear"), AS("cataract", "Assessment: cataract right eye"), PL(None),
     tags=["spelled out sides"], why="Right/left spelled out, no OD/OS tokens: tests side detection beyond abbreviations.")

case("lt03", "laterality",
     "Both eyes show mild conjunctival injection. Cornea OD clear. Cornea OS shows a small central scar. Assessment: old corneal scar left eye.",
     E("conjunctiva_od", "mild injection|mild conjunctival injection", "Both eyes show mild conjunctival injection"),
     E("conjunctiva_os", "mild injection|mild conjunctival injection", "Both eyes show mild conjunctival injection"),
     E("cornea_od", "clear", "Cornea OD clear"), E("cornea_os", "small central scar", "Cornea OS shows a small central scar"),
     AS("corneal scar", "Assessment: old corneal scar left eye"), PL(None),
     tags=["both eyes wording", "asymmetric"], why="'Both eyes' expands to two fields while the cornea differs per eye.")

case("lt04", "laterality",
     "Optic nerve OD cup to disc 0.5. Optic nerve OS cup to disc 0.8 with notching. Assessment: asymmetric cupping, left greater than right. Plan: field testing.",
     E("optic_nerve_od", "cup to disc 0.5", "Optic nerve OD cup to disc 0.5"), E("optic_nerve_os", "cup to disc 0.8 with notching|cup to disc 0.8", "Optic nerve OS cup to disc 0.8 with notching"),
     AS("asymmetric cupping", "Assessment: asymmetric cupping, left greater than right"), PL("field testing", "Plan: field testing"),
     tags=["asymmetric", "numbers"], why="Same structure, different measurements per eye.")

case("lt05", "laterality", "Macula OU drusen, small and hard. Vessels OU normal. Assessment: early dry AMD both eyes.",
     E("macula_od", "drusen small and hard|small and hard drusen", "Macula OU drusen, small and hard"), E("macula_os", "drusen small and hard|small and hard drusen", "Macula OU drusen, small and hard"),
     E("vessels_od", "normal", "Vessels OU normal"), E("vessels_os", "normal", "Vessels OU normal"),
     AS("dry amd", "Assessment: early dry AMD both eyes"), PL(None),
     tags=["OU"], why="OU shorthand must produce both eyes, and only both eyes.")

case("lt06", "laterality", "Periphery OS lattice degeneration superiorly, no holes. Periphery OD flat. Plan: laser consult for the left eye.",
     E("periphery_os", "lattice degeneration superiorly", "Periphery OS lattice degeneration superiorly, no holes"), E("periphery_od", "flat", "Periphery OD flat"),
     PL("laser consult", "Plan: laser consult for the left eye"), OR("referral", "OS", "laser consult", "laser consult for the left eye"), AS(None),
     tags=["asymmetric", "order eye"], why="The order's eye is dictated in words, not as OS.")

case("lt07", "laterality", "Pupils OD round and reactive. Pupils OS sluggish with a relative afferent defect. Assessment: left afferent pupillary defect. Plan: urgent imaging of the left optic nerve.",
     E("pupils_od", "round and reactive", "Pupils OD round and reactive"), E("pupils_os", "sluggish with a relative afferent defect|relative afferent defect|sluggish", "Pupils OS sluggish with a relative afferent defect"),
     AS("afferent pupillary defect", "Assessment: left afferent pupillary defect"), PL("urgent imaging", "Plan: urgent imaging of the left optic nerve"),
     OR("imaging", "OS", "optic nerve", "urgent imaging of the left optic nerve"),
     tags=["asymmetric", "order eye"], why="Order direction and finding both left-sided.")

case("lt08", "laterality", "Iris OD normal. Iris OS atrophy inferiorly. Pupils OS slightly irregular. Assessment: iris atrophy left eye.",
     E("iris_od", "normal", "Iris OD normal"), E("iris_os", "atrophy inferiorly", "Iris OS atrophy inferiorly"),
     E("pupils_os", "slightly irregular", "Pupils OS slightly irregular"), AS("iris atrophy", "Assessment: iris atrophy left eye"), PL(None),
     tags=["asymmetric"], why="Two anatomical structures in one eye, one structure in the other: wrong-anatomy trap.")

case("lt09", "laterality", "Vitreous OU floaters, no hemorrhage. Macula OD flat. Macula OS flat. Assessment: floaters both eyes. Plan: reassurance.",
     E("vitreous_od", "floaters", "Vitreous OU floaters, no hemorrhage"), E("vitreous_os", "floaters", "Vitreous OU floaters, no hemorrhage"),
     E("macula_od", "flat", "Macula OD flat"), E("macula_os", "flat", "Macula OS flat"),
     AS("floaters", "Assessment: floaters both eyes"), PL("reassurance", "Plan: reassurance"),
     tags=["OU"], why="OU finding followed by separately listed per-eye findings.")

case("lt10", "laterality", "Cornea of the left eye shows a healing epithelial defect. The right cornea is clear. Plan: continue ointment to the left eye twice daily.",
     E("cornea_os", "healing epithelial defect", "Cornea of the left eye shows a healing epithelial defect"), E("cornea_od", "clear", "The right cornea is clear"),
     PL("continue ointment", "Plan: continue ointment to the left eye twice daily"),
     MD("ointment", "OS", "twice daily", "continue ointment to the left eye twice daily"), AS(None),
     tags=["spelled out sides", "medication eye"], why="Medication eye dictated as words; the drug is only 'ointment'.",
     )

case("lt12", "laterality", "Anterior chamber OD shallow. Anterior chamber OS deep. Iris OD bowed forward. Assessment: narrow angle right eye.",
     E("anterior_chamber_od", "shallow", "Anterior chamber OD shallow"), E("anterior_chamber_os", "deep", "Anterior chamber OS deep"),
     E("iris_od", "bowed forward", "Iris OD bowed forward"), AS("narrow angle", "Assessment: narrow angle right eye"), PL(None),
     tags=["asymmetric"], why="Asymmetric anterior chamber depth, one iris finding.")

case("lt13", "laterality", "Left eye visual fields show a superior arcuate defect. Right eye visual fields are full. Optic nerve OS inferior thinning.",
     E("visual_fields_os", "superior arcuate defect", "Left eye visual fields show a superior arcuate defect"), E("visual_fields_od", "full", "Right eye visual fields are full"),
     E("optic_nerve_os", "inferior thinning", "Optic nerve OS inferior thinning"), AS(None), PL(None),
     tags=["spelled out sides"], why="Words for sides, plus one abbreviation.")

case("lt14", "laterality", "Macula OD wet appearing with hemorrhage. Macula OS dry. Vessels OU normal. Assessment: exudative AMD right eye, dry AMD left eye. Plan: inject right eye today.",
     E("macula_od", "wet appearing with hemorrhage|hemorrhage", "Macula OD wet appearing with hemorrhage"), E("macula_os", "dry", "Macula OS dry"),
     E("vessels_od", "normal", "Vessels OU normal"), E("vessels_os", "normal", "Vessels OU normal"),
     AS("exudative amd", "Assessment: exudative AMD right eye, dry AMD left eye"), PL("inject right eye", "Plan: inject right eye today"), DONE("procedure", "OD", "inject", "inject right eye today"),
     tags=["asymmetric", "procedure today"], why="Right eye procedure; a left-eye modifier would be a wrong-side error.")

case("lt15", "laterality", "Cornea OU clear. Lens OD posterior capsular opacity. Lens OS pseudophakic, lens centered. Assessment: posterior capsule opacification right eye.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"),
     E("lens_od", "posterior capsular opacity", "Lens OD posterior capsular opacity"), E("lens_os", "pseudophakic lens centered|pseudophakic", "Lens OS pseudophakic, lens centered"),
     AS("posterior capsule opacification", "Assessment: posterior capsule opacification right eye"), PL(None),
     tags=["asymmetric", "cataract"], why="Phakic versus pseudophakic eyes.")

case("lt16", "laterality", "Conjunctiva OS subconjunctival hemorrhage temporally. Cornea OS clear. Conjunctiva OD white. Cornea OD clear. Assessment: subconjunctival hemorrhage left eye. Plan: reassurance.",
     E("conjunctiva_os", "subconjunctival hemorrhage temporally", "Conjunctiva OS subconjunctival hemorrhage temporally"), E("cornea_os", "clear", "Cornea OS clear"),
     E("conjunctiva_od", "white", "Conjunctiva OD white"), E("cornea_od", "clear", "Cornea OD clear"),
     AS("subconjunctival hemorrhage", "Assessment: subconjunctival hemorrhage left eye"), PL("reassurance", "Plan: reassurance"),
     tags=["asymmetric", "left first"], why="Left-eye sentences first, then right.")
