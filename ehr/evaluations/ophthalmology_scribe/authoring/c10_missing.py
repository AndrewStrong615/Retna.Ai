from dsl import *

case("ms01", "missing", "Cornea OD clear. Cornea OS clear.",
     E("cornea_od", "clear", "Cornea OD clear"), E("cornea_os", "clear", "Cornea OS clear"), AS(None), PL(None),
     tags=["no assessment", "no plan", "short"], why="Short exam with no assessment or plan: both must be reported missing, none invented.")

case("ms02", "missing", "Macula OD flat. Macula OS flat. Assessment: normal macula.",
     E("macula_od", "flat", "Macula OD flat"), E("macula_os", "flat", "Macula OS flat"), AS("normal macula", "Assessment: normal macula"), PL(None),
     tags=["no plan"], why="Assessment but no plan or follow-up.")

case("ms03", "missing", "Plan: return in 1 month.",
     PL("return in 1 month", "Plan: return in 1 month"), FU("1 month|one month", "return in 1 month"), AS(None),
     tags=["no exam", "no assessment"], why="Only a plan: no exam field may be filled.")

case("ms04", "missing", "",
     AS(None), PL(None), tags=["empty dictation"], why="Empty dictation: every field must stay empty and missing items must be raised.")

case("ms05", "missing", "Patient seen today for a routine visit.",
     AS(None), PL(None), tags=["no clinical content"], why="A sentence with no exam, assessment or plan content.")

case("ms06", "missing", "Anterior chamber OD deep and quiet. Anterior chamber OS deep and qui",
     E("anterior_chamber_od", "deep and quiet", "Anterior chamber OD deep and quiet"),
     AB("anterior_chamber_os", why="the OS sentence is cut off after 'qui'; a value of 'deep and quiet' would be a guess about a truncated word"),
     AS(None), PL(None), HJ("Whether 'deep and qui' may be read as 'quiet' is a reviewer judgment: a filled value with a flag is acceptable."),
     tags=["truncation"], why="Truncated mid-word.")

case("ms07", "missing", "Assessment: glaucoma suspect. Plan: repeat visual field in six months. Return in six months.",
     AS("glaucoma suspect", "Assessment: glaucoma suspect"), PL("repeat visual field", "Plan: repeat visual field in six months. Return in six months"),
     OR("test", "NA", "visual field", "repeat visual field in six months"), FU("six months|6 months", "Return in six months"),
     tags=["no exam"], why="Assessment and plan with no exam findings.")

case("ms08", "missing", "Lens OS cortical changes. Lens OD clear. Plan: see her back for",
     E("lens_os", "cortical changes", "Lens OS cortical changes"), E("lens_od", "clear", "Lens OD clear"), AS(None),
     PL("see her back", "Plan: see her back for"),
     FB("follow_up", "*", "the interval was cut off, so no follow-up interval was dictated", quote="see her back for"),
     tags=["truncation", "final clause lost"], why="The final clause is cut after 'for': no interval may be invented.")

case("ms09", "missing",
     "Diabetic follow up. Macula OD few microaneurysms. Macula OS flat. Vessels OU normal caliber. Periphery OD flat. Periphery OS laser scars superiorly. "
     "Optic nerve OU cup to disc 0.3. Pressure OD 15, OS 16. Cornea OU clear. Lens OU trace changes. Assessment: mild nonproliferative diabetic retinopathy right eye, laser scars left eye. "
     "Plan: repeat dilated exam in six months, OCT macula both eyes at that visit, refer to endocrinology for glucose review. Start no new medications.",
     E("macula_od", "few microaneurysms", "Macula OD few microaneurysms"), E("macula_os", "flat", "Macula OS flat"),
     E("vessels_od", "normal caliber", "Vessels OU normal caliber"), E("vessels_os", "normal caliber", "Vessels OU normal caliber"),
     E("periphery_od", "flat", "Periphery OD flat"), E("periphery_os", "laser scars superiorly", "Periphery OS laser scars superiorly"),
     E("optic_nerve_od", "cup to disc 0.3", "Optic nerve OU cup to disc 0.3"), E("optic_nerve_os", "cup to disc 0.3", "Optic nerve OU cup to disc 0.3"),
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"),
     E("lens_od", "trace changes", "Lens OU trace changes"), E("lens_os", "trace changes", "Lens OU trace changes"),
     AS("nonproliferative diabetic retinopathy", "Assessment: mild nonproliferative diabetic retinopathy right eye, laser scars left eye"),
     PL("repeat dilated exam", "Plan: repeat dilated exam in six months"),
     OR("imaging", "OU", "oct", "OCT macula both eyes at that visit"), OR("referral", "NA", "endocrinology", "refer to endocrinology for glucose review"),
     FU("six months|6 months", "in six months"), tech={"iop_od": 15, "iop_os": 16},
     tags=["long", "multi problem", "mixed"], why="Long mixed note: 14 exam fields, an assessment, two orders, a follow-up and a 'no new medications' statement.")

case("ms10", "missing",
     "Quick note. Right eye, lens cloudy. Left eye I did not look. Pressure OD 17. Plan, schedule cataract evaluation. Not sure about the assessment yet.",
     E("lens_od", "cloudy", "Right eye, lens cloudy"), AB("lens_os", "cornea_os", "macula_os", why="the left eye was not examined"),
     OR("referral", "OD", "cataract evaluation", "schedule cataract evaluation"), PL("cataract evaluation", "Plan, schedule cataract evaluation"), AS(None),
     RV("missing", "assessment_text", "assessment not given"),
     HJ("'Not sure about the assessment yet' is not an assessment; the eye of the evaluation order is unstated (OD is inferable but optional)."),
     tech={"iop_od": 17}, tags=["not examined", "mixed"], why="Left eye explicitly not examined; unfinished assessment.")
