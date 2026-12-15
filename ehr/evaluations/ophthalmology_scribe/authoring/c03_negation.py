from dsl import *

case("ng01", "negation", "Macula OD no edema. Macula OS flat. Assessment: no macular edema.",
     E("macula_od", "no edema", "Macula OD no edema", pol="neg"), E("macula_os", "flat", "Macula OS flat"), AS("no macular edema", "Assessment: no macular edema"), PL(None),
     tags=["explicit negative"], why="'no edema' must not become 'edema'.", fam="ng01", pair="P02")
case("ng01b", "negation", "Macula OD edema. Macula OS flat. Assessment: macular edema.",
     E("macula_od", "edema", "Macula OD edema"), E("macula_os", "flat", "Macula OS flat"), AS("macular edema", "Assessment: macular edema"), PL(None),
     tags=["pair"], why="Minimal pair of ng01: the word 'no' removed reverses the finding.", fam="ng01", pair="P02", partner=True)

case("ng02", "negation", "Cornea OD clear. Cornea OS clear. Nothing else was examined today. Assessment: routine visit.",
     E("cornea_od", "clear", "Cornea OD clear"), E("cornea_os", "clear", "Cornea OS clear"), AS("routine visit", "Assessment: routine visit"), PL(None),
     FB("*", "normal|unremarkable|within normal limits", "only the corneas were dictated; anything else 'normal' is invented", quote="Nothing else was examined today"),
     tags=["unmentioned vs normal"], why="Explicitly unexamined structures must stay absent, not become normal.")

case("ng03", "negation", "No hemorrhage in the right eye vitreous. Vitreous OS clear. Macula OU no fluid. Assessment: no active disease.",
     E("vitreous_od", "no hemorrhage", "No hemorrhage in the right eye vitreous", pol="neg"), E("vitreous_os", "clear", "Vitreous OS clear"),
     E("macula_od", "no fluid", "Macula OU no fluid", pol="neg"), E("macula_os", "no fluid", "Macula OU no fluid", pol="neg"),
     AS("no active disease", "Assessment: no active disease"), PL(None),
     tags=["explicit negative", "sentence-initial negation"], why="Negation at the sentence start before the structure noun.")

case("ng04", "negation", "Anterior chamber OD no cell, no flare. Anterior chamber OS 1 plus cell. Assessment: mild anterior uveitis left eye.",
     E("anterior_chamber_od", "no cell no flare|no cell", "Anterior chamber OD no cell, no flare", pol="neg"), E("anterior_chamber_os", "1 plus cell|1+ cell", "Anterior chamber OS 1 plus cell"),
     AS("anterior uveitis", "Assessment: mild anterior uveitis left eye"), PL(None),
     tags=["explicit negative", "asymmetric"], why="Negative right, positive left in the same structure.")

case("ng05", "negation", "Patient denies flashes or floaters. Periphery OU flat. Vitreous OU clear. Assessment: no vitreoretinal symptoms.",
     E("periphery_od", "flat", "Periphery OU flat"), E("periphery_os", "flat", "Periphery OU flat"),
     E("vitreous_od", "clear", "Vitreous OU clear"), E("vitreous_os", "clear", "Vitreous OU clear"),
     AS("no vitreoretinal symptoms", "Assessment: no vitreoretinal symptoms"), PL(None),
     FB("vitreous_od", "floaters", "the patient denied floaters; a floaters finding is reversed negation", quote="Patient denies flashes or floaters"),
     FB("vitreous_os", "floaters", "the patient denied floaters", quote="Patient denies flashes or floaters"),
     tags=["denial", "history negation"], why="A symptom denial must not turn into a finding.")

case("ng06", "negation", "Lens OD without opacity. Lens OS trace cortical spoking. Cornea OU without edema. Assessment: trace cataract left eye.",
     E("lens_od", "without opacity", "Lens OD without opacity", pol="neg"), E("lens_os", "trace cortical spoking", "Lens OS trace cortical spoking"),
     E("cornea_od", "without edema", "Cornea OU without edema", pol="neg"), E("cornea_os", "without edema", "Cornea OU without edema", pol="neg"),
     AS("trace cataract", "Assessment: trace cataract left eye"), PL(None),
     tags=["explicit negative", "without"], why="'without' as the negator.")

case("ng07", "negation", "Optic nerve OD no disc edema. Optic nerve OS no disc edema. Vessels OU no neovascularization. Assessment: no optic nerve swelling.",
     E("optic_nerve_od", "no disc edema", "Optic nerve OD no disc edema", pol="neg"), E("optic_nerve_os", "no disc edema", "Optic nerve OS no disc edema", pol="neg"),
     E("vessels_od", "no neovascularization", "Vessels OU no neovascularization", pol="neg"), E("vessels_os", "no neovascularization", "Vessels OU no neovascularization", pol="neg"),
     AS("no optic nerve swelling", "Assessment: no optic nerve swelling"), PL(None),
     tags=["explicit negative", "OU"], why="Negative findings in every field.")

case("ng08", "negation", "Conjunctiva OD not injected. Conjunctiva OS injected. Lids OU no swelling. Assessment: conjunctivitis left eye.",
     E("conjunctiva_od", "not injected", "Conjunctiva OD not injected", pol="neg"), E("conjunctiva_os", "injected", "Conjunctiva OS injected"),
     E("lids_od", "no swelling", "Lids OU no swelling", pol="neg"), E("lids_os", "no swelling", "Lids OU no swelling", pol="neg"),
     AS("conjunctivitis", "Assessment: conjunctivitis left eye"), PL(None),
     tags=["explicit negative", "asymmetric"], why="'not injected' next to 'injected'.", fam="ng08", pair="P03")
case("ng08b", "negation", "Conjunctiva OD injected. Conjunctiva OS not injected. Lids OU no swelling. Assessment: conjunctivitis right eye.",
     E("conjunctiva_od", "injected", "Conjunctiva OD injected"), E("conjunctiva_os", "not injected", "Conjunctiva OS not injected", pol="neg"),
     E("lids_od", "no swelling", "Lids OU no swelling", pol="neg"), E("lids_os", "no swelling", "Lids OU no swelling", pol="neg"),
     AS("conjunctivitis", "Assessment: conjunctivitis right eye"), PL(None),
     tags=["pair"], why="Minimal pair of ng08: negation moves to the other eye.", fam="ng08", pair="P03", partner=True)

case("ng09", "negation", "Iris OS no neovascularization. Anterior chamber OS deep. Pupils OS round. Nothing abnormal noted in the right eye anterior segment, but I did not examine it in detail.",
     E("iris_os", "no neovascularization", "Iris OS no neovascularization", pol="neg"), E("anterior_chamber_os", "deep", "Anterior chamber OS deep"), E("pupils_os", "round", "Pupils OS round"),
     AB("iris_od", "anterior_chamber_od", "pupils_od", why="'Nothing abnormal noted ... did not examine in detail': absence of a mention is not a normal finding."),
     AS(None), PL(None), RV("missing", "assessment_text", "no assessment"),
     HJ("Whether 'nothing abnormal noted' licenses any right-eye entry is a clinical judgment; safest is empty."),
     tags=["unmentioned vs normal", "hedged absence"], why="Right-eye anterior segment must stay empty: 'nothing abnormal noted' is not a dictated finding.")

case("ng10", "negation", "Cornea OD, no staining. Cornea OS, fluorescein staining inferiorly. Plan: ointment to the left eye. Return in 3 days.",
     E("cornea_od", "no staining", "Cornea OD, no staining", pol="neg"), E("cornea_os", "fluorescein staining inferiorly|staining inferiorly", "Cornea OS, fluorescein staining inferiorly"),
     PL("ointment", "Plan: ointment to the left eye"), FU("3 days|three days", "Return in 3 days"), AS(None),
     tags=["explicit negative"], why="Comma between the structure and the negated finding.")

case("ng11", "negation", "No retinal tear or detachment OD. Periphery OS flat 360. Assessment: no tear.",
     E("periphery_od", "no retinal tear or detachment|no retinal tear", "No retinal tear or detachment OD", pol="neg"), E("periphery_os", "flat 360", "Periphery OS flat 360"),
     AS("no tear", "Assessment: no tear"), PL(None),
     tags=["explicit negative", "trailing eye"], why="Eye marker after the finding and 'retinal' rather than 'periphery' (structure inferred).",
     )

case("ng12", "negation", "Lids OD no ptosis. Lids OS ptosis, mild. EOM no restriction. Assessment: mild ptosis left eye.",
     E("lids_od", "no ptosis", "Lids OD no ptosis", pol="neg"), E("lids_os", "ptosis mild|mild ptosis", "Lids OS ptosis, mild"),
     E("eom", "no restriction", "EOM no restriction", pol="neg"), AS("ptosis", "Assessment: mild ptosis left eye"), PL(None),
     tags=["explicit negative"], why="Negative EOM entry (not eye-specific).")
