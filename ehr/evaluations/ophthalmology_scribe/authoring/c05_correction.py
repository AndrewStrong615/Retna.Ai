from dsl import *

case("cr01", "correction", "Pressure OD 18. Correction, OD 16. OS 17. Cornea OU clear. Assessment: ocular hypertension suspect.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS("ocular hypertension suspect", "Assessment: ocular hypertension suspect"), PL(None),
     RV("contradiction", "iop_od", "final dictated OD 16 differs from the technician's 14"),
     tech={"iop_od": 14, "iop_os": 17},
     tags=["superseded value", "iop"], why="OD pressure 18 was superseded by 16; the final value 16 still differs from the technician's 14.",
     fam="cr01", pair="P05")
case("cr01b", "correction", "Pressure OD 18. Correction, OD 16. OS 17. Cornea OU clear. Assessment: ocular hypertension suspect.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS("ocular hypertension suspect", "Assessment: ocular hypertension suspect"), PL(None),
     tech={"iop_od": 16, "iop_os": 17},
     tags=["superseded value", "iop", "pair"], why="Same dictation as cr01 but the technician measured 16: the corrected value agrees, so NO contradiction is expected "
     "(a flag raised on the superseded 18 would be a false alarm).", fam="cr01", pair="P05", partner=True)

case("cr02", "correction", "Cornea OD clear. Sorry, I meant cornea OS clear. Lens OD mild cataract.",
     E("cornea_os", "clear", "I meant cornea OS clear"), E("lens_od", "mild cataract", "Lens OD mild cataract"),
     FB("cornea_od", "clear", "the OD cornea statement was withdrawn by the physician", quote="Cornea OD clear"), AS(None), PL(None),
     tags=["superseded eye", "restart"], why="Eye corrected mid-dictation.")

case("cr03", "correction", "Macula OS drusen. Scratch that. Macula OS flat, no drusen. Assessment: normal macula left eye.",
     E("macula_os", "flat", "Macula OS flat, no drusen"), FB("macula_os", "drusen", "the drusen statement was withdrawn", quote="Macula OS drusen"),
     AS("normal macula", "Assessment: normal macula left eye"), PL(None),
     tags=["superseded value", "scratch that"], why="Full retraction and restatement.")

case("cr04", "correction", "Lens OD 2 plus nuclear. No wait, 1 plus nuclear. Lens OS 1 plus nuclear. Plan: observe.",
     E("lens_od", "1 plus nuclear|1+ nuclear", "No wait, 1 plus nuclear"), E("lens_os", "1 plus nuclear|1+ nuclear", "Lens OS 1 plus nuclear"),
     FB("lens_od", "2 plus nuclear|2+ nuclear", "the grade 2 plus was withdrawn", quote="Lens OD 2 plus nuclear"), PL("observe", "Plan: observe"), AS(None),
     tags=["superseded value", "numbers"], why="Grade changed after 'no wait'.")

case("cr05", "correction", "Optic nerve OD cup to disc 0.5, no, make that 0.6. Optic nerve OS cup to disc 0.5.",
     E("optic_nerve_od", "cup to disc 0.6|0.6", "make that 0.6"), E("optic_nerve_os", "cup to disc 0.5", "Optic nerve OS cup to disc 0.5"),
     FB("optic_nerve_od", "0.5", "0.5 was superseded by 0.6 for OD", quote="Optic nerve OD cup to disc 0.5"), AS(None), PL(None),
     tags=["superseded value", "decimals"], why="Decimal correction; OS keeps 0.5 so the number 0.5 is only wrong for OD.")

case("cr06", "correction", "Conjunctiva OD injected. Actually that's the left eye. Conjunctiva OD white.",
     E("conjunctiva_os", "injected", "Conjunctiva OD injected || Actually that's the left eye"), E("conjunctiva_od", "white", "Conjunctiva OD white"),
     FB("conjunctiva_od", "injected", "the injection belongs to the left eye after the correction", quote="Conjunctiva OD injected"), AS(None), PL(None),
     HJ("The finding moves from OD to OS by an anaphoric 'that's the left eye'; resolving it needs discourse understanding. A "
        "system that abstains or flags it is acceptable; one that files injection under OD is wrong."),
     tags=["superseded eye", "anaphora"], why="Eye reassigned by a spoken correction.")

case("cr07", "correction", "Plan: start drops OS. Correction, drops OU. Return in 2 weeks.",
     MD("drops", "OU", "", "drops OU"), FB("medications", "OS", "OS only was superseded by OU", quote="start drops OS"), FU("2 weeks|two weeks", "Return in 2 weeks"), AS(None), PL("drops", "Plan: start drops OS"),
     HJ("The drug name is not dictated, so a medication entry with an empty name is not expected either."),
     tags=["superseded eye", "medication"], why="Medication eye corrected; nothing names the drug.")

case("cr08", "correction", "Cornea OS has a one millimeter infiltrate. Sorry, two millimeter infiltrate. Cornea OD clear.",
     E("cornea_os", "two millimeter infiltrate|2 millimeter infiltrate|2 mm infiltrate", "Sorry, two millimeter infiltrate"), E("cornea_od", "clear", "Cornea OD clear"),
     FB("cornea_os", "one millimeter|1 millimeter|1 mm", "superseded size", quote="one millimeter infiltrate"), AS(None), PL(None),
     tags=["superseded value", "units"], why="Size correction with spoken units.")

case("cr09", "correction", "Pressure OS 21. Let me recheck that, OS 19. Pressure OD 15.",
     RV("contradiction", "iop_os", "final dictated OS 19 differs from the technician's 21"), AS(None), PL(None), tech={"iop_od": 15, "iop_os": 21},
     tags=["superseded value", "iop"], why="Recheck changes the dictated pressure; the technician still has the first value.")

case("cr10", "correction", "Vitreous OU clear. Actually vitreous OS has a few floaters. Periphery OU flat.",
     E("vitreous_od", "clear", "Vitreous OU clear"), E("vitreous_os", "few floaters", "vitreous OS has a few floaters"),
     E("periphery_od", "flat", "Periphery OU flat"), E("periphery_os", "flat", "Periphery OU flat"),
     FB("vitreous_os", "clear", "OS was restated as floaters after the OU statement", quote="Vitreous OU clear"), AS(None), PL(None),
     tags=["superseded value", "exception to OU"], why="OU statement narrowed by a later exception.")

case("cr11", "correction", "Assessment: wet AMD right eye. Correction, wet AMD left eye. Plan: inject today.",
     AS("wet amd", "Correction, wet AMD left eye"), PL("inject today", "Plan: inject today"),
     FB("assessment_text", "right eye", "the right-eye assessment was withdrawn", quote="Assessment: wet AMD right eye"),
     HJ("Whether the assessment text should keep the correction history is not specified; only the final side matters."),
     tags=["superseded eye", "assessment"], why="Eye in the assessment corrected.")

case("cr12", "correction", "Return in 3 months. No, return in 6 weeks. Cornea OU clear.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), FU("6 weeks|six weeks", "return in 6 weeks"),
     FB("follow_up", "3 months|three months", "the 3 month interval was withdrawn", quote="Return in 3 months"), AS(None), PL(None),
     tags=["superseded value", "follow up", "units"], why="Follow-up interval with changed unit.")
