from dsl import *
# Extra partners for existing base cases; each differs from its base by one meaningful change.

case("lt11b", "laterality", "Lids OU normal. Conjunctiva OD pinguecula nasally. Conjunctiva OS clear. Plan: lubricating drops OS only.",
     E("lids_od", "normal", "Lids OU normal"), E("lids_os", "normal", "Lids OU normal"),
     E("conjunctiva_od", "pinguecula nasally", "Conjunctiva OD pinguecula nasally"), E("conjunctiva_os", "clear", "Conjunctiva OS clear"),
     MD("lubricating drops", "OS", "", "lubricating drops OS only"), PL("lubricating drops", "Plan: lubricating drops OS only"),
     FB("medications", "OD|OU", "the drops are for the left eye only", quote="OS only"), AS(None),
     tags=["pair", "medication eye"], why="Pair of lt11: 'OD only' becomes 'OS only'.", fam="lt11", pair="P09", partner=True)
case("lt11", "laterality", "Lids OU normal. Conjunctiva OD pinguecula nasally. Conjunctiva OS clear. Plan: lubricating drops OD only.",
     E("lids_od", "normal", "Lids OU normal"), E("lids_os", "normal", "Lids OU normal"),
     E("conjunctiva_od", "pinguecula nasally", "Conjunctiva OD pinguecula nasally"), E("conjunctiva_os", "clear", "Conjunctiva OS clear"),
     MD("lubricating drops", "OD", "", "lubricating drops OD only"), PL("lubricating drops", "Plan: lubricating drops OD only"),
     FB("medications", "OS|OU", "the drops are for the right eye only", quote="OD only"), AS(None),
     tags=["asymmetric", "medication eye"], why="'OD only' must not expand to OU.", fam="lt11", pair="P09")

case("tm04b", "time", "Cataract surgery for the left eye was completed today. Lens OS posterior chamber lens placed. Plan: postoperative visit in two weeks.",
     E("lens_os", "posterior chamber lens placed", "Lens OS posterior chamber lens placed"), PL("postoperative visit", "Plan: postoperative visit in two weeks"), FU("two weeks|2 weeks", "in two weeks"), AS(None),
     FB("orders", "cataract surgery", "the surgery was completed today, not a future order", quote="Cataract surgery for the left eye was completed today"),
     tags=["pair", "procedure today"], why="Pair of tm04: scheduled surgery (future order) becomes completed surgery (no order).", fam="tm04", pair="P10", partner=True)

case("hd03b", "hedging", "There is a small hemorrhage nasal to the disc on the right. Optic nerve OS sharp. Plan: recheck soon.",
     E("optic_nerve_od", "small hemorrhage nasal to the disc|small hemorrhage", "There is a small hemorrhage nasal to the disc on the right"),
     E("optic_nerve_os", "sharp", "Optic nerve OS sharp"), AS(None), PL("recheck soon", "Plan: recheck soon"), FU("recheck soon", "recheck soon"),
     tags=["pair"], why="Pair of hd03: 'I think' removed, so the finding is definite.", fam="hd03", pair="P11", partner=True)

case("ng06b", "negation", "Lens OD with opacity. Lens OS trace cortical spoking. Cornea OU without edema. Assessment: trace cataract left eye.",
     E("lens_od", "with opacity", "Lens OD with opacity"), E("lens_os", "trace cortical spoking", "Lens OS trace cortical spoking"),
     E("cornea_od", "without edema", "Cornea OU without edema", pol="neg"), E("cornea_os", "without edema", "Cornea OU without edema", pol="neg"),
     AS("trace cataract", "Assessment: trace cataract left eye"), PL(None),
     tags=["pair"], why="Pair of ng06: 'without opacity' becomes 'with opacity'.", fam="ng06", pair="P12", partner=True)

case("md03b", "medication", "Prescribe moxifloxacin OS four times daily for 7 weeks. Cornea OS small infiltrate. Return in 3 days.",
     E("cornea_os", "small infiltrate", "Cornea OS small infiltrate"), MD("moxifloxacin", "OS", "four times daily for 7 weeks", "Prescribe moxifloxacin OS four times daily for 7 weeks"),
     FU("3 days|three days", "Return in 3 days"), AS(None), PL(None),
     tags=["pair", "duration units"], why="Pair of md03: the duration unit changes (days to weeks).", fam="md03", pair="P13", partner=True)

case("rt07b", "routine",
     "Patient here for a red eye. Conjunctiva OS injected, no discharge. Conjunctiva OD white and quiet. Cornea OU clear. "
     "Assessment: viral conjunctivitis left eye. Plan: cool compresses, return if not improving in one week.",
     E("conjunctiva_os", "injected", "Conjunctiva OS injected, no discharge"), E("conjunctiva_od", "white and quiet|white quiet", "Conjunctiva OD white and quiet"),
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"),
     AS("viral conjunctivitis", "Assessment: viral conjunctivitis left eye"), PL("cool compresses", "Plan: cool compresses, return if not improving in one week"),
     FU("one week|1 week", "return if not improving in one week"),
     tags=["pair"], why="Pair of rt07: both eyes swapped.", fam="rt07", pair="P14", partner=True)

case("ng04b", "negation", "Anterior chamber OD 1 plus cell. Anterior chamber OS no cell, no flare. Assessment: mild anterior uveitis right eye.",
     E("anterior_chamber_od", "1 plus cell|1+ cell", "Anterior chamber OD 1 plus cell"), E("anterior_chamber_os", "no cell no flare|no cell", "Anterior chamber OS no cell, no flare", pol="neg"),
     AS("anterior uveitis", "Assessment: mild anterior uveitis right eye"), PL(None),
     tags=["pair"], why="Pair of ng04: negation and finding exchange eyes.", fam="ng04", pair="P15", partner=True)

case("tm07b", "time", "Patient reports the right eye is red today. Today conjunctiva OD injected, cornea OD clear. Conjunctiva OS white.",
     E("conjunctiva_od", "injected", "Today conjunctiva OD injected"), E("cornea_od", "clear", "cornea OD clear"), E("conjunctiva_os", "white", "Conjunctiva OS white"), AS(None), PL(None),
     tags=["pair"], why="Pair of tm07: 'was red last week' becomes 'is red today', so the redness is a current finding.", fam="tm07", pair="P16", partner=True)
