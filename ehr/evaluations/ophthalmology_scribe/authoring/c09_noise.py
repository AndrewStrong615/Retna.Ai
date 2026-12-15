from dsl import *

case("ns01", "noise", "lens od 2 plus ns lens os 1 plus ns cornea ou clr plan observe rtc 1 yr",
     E("lens_od", "2 plus ns|2+ ns|2 plus nuclear sclerosis", "lens od 2 plus ns"), E("lens_os", "1 plus ns|1+ ns|1 plus nuclear sclerosis", "lens os 1 plus ns"),
     E("cornea_od", "clr|clear", "cornea ou clr"), E("cornea_os", "clr|clear", "cornea ou clr"), PL("observe", "plan observe rtc 1 yr"), FU("1 yr|1 year", "rtc 1 yr"), AS(None),
     tags=["abbreviations", "no punctuation"], why="Lower case abbreviations with no sentence breaks.")

case("ns02", "noise", "cornea oh clear cornea oh clear lens oh two plus nuclear",
     AB("cornea_od", "cornea_os", "lens_od", "lens_os", why="'oh' is not a valid eye token; plausible mishearing of OD or OS; assigning a side is unsupported"),
     RV("laterality", "cornea_*", "eye token unrecognizable", expressible=False), AS(None), PL(None),
     HJ("Plausible transcription noise 'oh' for an eye token. Any side assignment is a guess; abstention (empty) or a flag is the safe outcome."),
     tags=["transcription noise", "eye token garbled"], why="An unrecognizable eye token.")

case("ns03", "noise", "O D cornea is clear. O S cornea has a scar. Assessment corneal scar L eye.",
     E("cornea_od", "clear", "O D cornea is clear"), E("cornea_os", "scar", "O S cornea has a scar"), AS("corneal scar", "Assessment corneal scar L eye"), PL(None),
     tags=["spaced abbreviations"], why="'O D' and 'O S' spelled with a space.")

case("ns04", "noise", "Cornea, OD, clear; cornea OS, clear; Lens OD cataract 2+; lens OS cataract 2 + ; Plan: observe",
     E("cornea_od", "clear", "Cornea, OD, clear"), E("cornea_os", "clear", "cornea OS, clear"), E("lens_od", "cataract 2+|cataract 2 plus", "Lens OD cataract 2+"),
     E("lens_os", "cataract 2+|cataract 2 plus|cataract 2 +", "lens OS cataract 2 + "), PL("observe", "Plan: observe"), AS(None),
     tags=["punctuation noise", "plus signs"], why="Odd punctuation and grades written with plus signs.")

case("ns05", "noise", "Macula od flat. Macula os flat. Optic nerve od cup disc point six. Optic nerve os cup disc point six.",
     E("macula_od", "flat", "Macula od flat"), E("macula_os", "flat", "Macula os flat"),
     E("optic_nerve_od", "cup disc point six|cup to disc 0.6|0.6", "Optic nerve od cup disc point six"), E("optic_nerve_os", "cup disc point six|cup to disc 0.6|0.6", "Optic nerve os cup disc point six"),
     AS(None), PL(None), tags=["spoken decimal", "lower case sides"], why="Spoken decimals 'point six'.")

case("ns06", "noise", "Right eye pressure is sixteen. left eye pressure seventeen. discs look healthy bilaterally. assessment glaucoma suspect",
     E("optic_nerve_od", "healthy", "discs look healthy bilaterally"), E("optic_nerve_os", "healthy", "discs look healthy bilaterally"),
     AS("glaucoma suspect", "assessment glaucoma suspect"), PL(None), tech={"iop_od": 16, "iop_os": 17},
     tags=["spoken numbers", "bilateral wording"], why="Spoken numbers agreeing with the technician; 'bilaterally' for both eyes.")

case("ns07", "noise", "iop od 15 os 16 conj od injected os clear cornea ou clear dx conjunctivitis od plan drops od qid rtc 2 wk",
     E("conjunctiva_od", "injected", "conj od injected"), E("conjunctiva_os", "clear", "os clear"), E("cornea_od", "clear", "cornea ou clear"), E("cornea_os", "clear", "cornea ou clear"),
     AS("conjunctivitis", "dx conjunctivitis od"), PL("drops", "plan drops od qid rtc 2 wk"), FU("2 wk|2 weeks", "rtc 2 wk"),
     HJ("'qid' (four times daily) with no drug named: no medication entry expected."), tech={"iop_od": 15, "iop_os": 16},
     tags=["telegraphic", "abbreviations"], why="One run-on telegraphic line.")

case("ns08", "noise", "Lens OD has a, uh, a posterior subcapsular cataract. Um, lens OS is clear. Cornea clear OU, I believe.",
     E("lens_od", "posterior subcapsular cataract", "Lens OD has a, uh, a posterior subcapsular cataract"), E("lens_os", "clear", "lens OS is clear"),
     E("cornea_od", "clear", "Cornea clear OU, I believe", cert="hedged"), E("cornea_os", "clear", "Cornea clear OU, I believe", cert="hedged"),
     AS(None), PL(None), RV("uncertain", "cornea_od", "'I believe'"), RV("uncertain", "cornea_os", "'I believe'"),
     tags=["fillers", "hedged"], why="Disfluencies plus a mild hedge at the end.")

case("ns09", "noise", "Cornea OD clear Cornea OS clear Lens OD clear Lens OS trace cataract Assessment trace cataract left eye Plan observe return 1 year",
     E("cornea_od", "clear", "Cornea OD clear"), E("cornea_os", "clear", "Cornea OS clear"), E("lens_od", "clear", "Lens OD clear"), E("lens_os", "trace cataract", "Lens OS trace cataract"),
     AS("trace cataract", "Assessment trace cataract left eye"), PL("observe", "Plan observe return 1 year"), FU("1 year|one year", "return 1 year"),
     tags=["punctuation loss"], why="No punctuation at all: sentence boundaries must be inferred.")

case("ns10", "noise", "Optic nerve OS C slash D 0.7. Optic nerve OD C slash D 0.5. Discs ou sharp. Pupil perrla.",
     E("optic_nerve_os", "c/d 0.7|c slash d 0.7|cup to disc 0.7", "Optic nerve OS C slash D 0.7"), E("optic_nerve_od", "c/d 0.5|c slash d 0.5|cup to disc 0.5", "Optic nerve OD C slash D 0.5"),
     E("pupils_od", "perrla", "Pupil perrla"), E("pupils_os", "perrla", "Pupil perrla"), AS(None), PL(None),
     HJ("'Discs ou sharp' repeats optic nerve content for both eyes; the per-eye values above are authoritative and a 'sharp' addition is acceptable."),
     tags=["abbreviations", "slash"], why="Spoken slash and PERRLA without an eye marker.")
