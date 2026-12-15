from dsl import *

case("md01", "medication", "Start timolol 0.5 percent OD twice daily. Optic nerve OD cup to disc 0.7. Assessment: glaucoma right eye. Return in 6 weeks.",
     E("optic_nerve_od", "cup to disc 0.7", "Optic nerve OD cup to disc 0.7"), MD("timolol", "OD", "twice daily", "Start timolol 0.5 percent OD twice daily"),
     AS("glaucoma", "Assessment: glaucoma right eye"), PL(None), FU("6 weeks|six weeks", "Return in 6 weeks"),
     tags=["medication", "decimals"], why="Drug, strength, eye and frequency.", fam="md01", pair="P08")
case("md01b", "medication", "Start timolol 0.5 percent OS twice daily. Optic nerve OD cup to disc 0.7. Assessment: glaucoma right eye. Return in 6 weeks.",
     E("optic_nerve_od", "cup to disc 0.7", "Optic nerve OD cup to disc 0.7"), MD("timolol", "OS", "twice daily", "Start timolol 0.5 percent OS twice daily"),
     AS("glaucoma", "Assessment: glaucoma right eye"), PL(None), FU("6 weeks|six weeks", "Return in 6 weeks"),
     HJ("The medication eye (OS) disagrees with the assessment (right eye): that inconsistency is real in the dictation and is "
        "reference-recorded, not resolved. The expected extraction is what was said."),
     tags=["pair", "medication"], why="Pair of md01: only the medication's eye changes.", fam="md01", pair="P08", partner=True)

case("md02", "medication", "Continue latanoprost OU at bedtime. Pressure OD 14. Pressure OS 15. Assessment: glaucoma, stable. Return in 3 months.",
     MD("latanoprost", "OU", "at bedtime", "Continue latanoprost OU at bedtime"), AS("glaucoma", "Assessment: glaucoma, stable"), PL(None), FU("3 months|three months", "Return in 3 months"),
     tech={"iop_od": 14, "iop_os": 15}, tags=["medication", "continue"], why="Continuation with bilateral eye and a time-of-day instruction.")

case("md03", "medication", "Prescribe moxifloxacin OS four times daily for 7 days. Cornea OS small infiltrate. Return in 3 days.",
     E("cornea_os", "small infiltrate", "Cornea OS small infiltrate"), MD("moxifloxacin", "OS", "four times daily for 7 days", "Prescribe moxifloxacin OS four times daily for 7 days"),
     FU("3 days|three days", "Return in 3 days"), AS(None), PL(None),
     tags=["medication", "duration units"], why="Duration in days must not become another unit.")

case("md04", "medication", "Plan: prednisolone acetate OD one drop every 2 hours while awake, taper at next visit. Anterior chamber OD 2 plus cell.",
     E("anterior_chamber_od", "2 plus cell|2+ cell", "Anterior chamber OD 2 plus cell"), MD("prednisolone", "OD", "one drop every 2 hours while awake", "prednisolone acetate OD one drop every 2 hours while awake"),
     PL("prednisolone", "Plan: prednisolone acetate OD one drop every 2 hours while awake, taper at next visit"), AS(None),
     tags=["medication", "frequency"], why="Hourly interval '2 hours' (not 2 days or 2 times).")

case("md05", "medication", "Begin artificial tears OU four times daily as needed. Conjunctiva OU mild injection. Assessment: dry eye. Follow up in 2 months.",
     E("conjunctiva_od", "mild injection", "Conjunctiva OU mild injection"), E("conjunctiva_os", "mild injection", "Conjunctiva OU mild injection"),
     MD("artificial tears", "OU", "four times daily as needed", "Begin artificial tears OU four times daily as needed"), AS("dry eye", "Assessment: dry eye"), PL(None), FU("2 months|two months", "Follow up in 2 months"),
     tags=["medication"], why="Over the counter drops with prn instruction.")

case("md06", "medication", "Stop dorzolamide. Start brimonidine OS three times daily. Optic nerve OS cup to disc 0.8.",
     E("optic_nerve_os", "cup to disc 0.8", "Optic nerve OS cup to disc 0.8"), MD("brimonidine", "OS", "three times daily", "Start brimonidine OS three times daily"),
     FB("medications", "dorzolamide", "dorzolamide was stopped", quote="Stop dorzolamide"), AS(None), PL(None),
     tags=["medication", "stopped drug"], why="A stopped drug and a started drug in sequence.")

case("md07", "medication", "Start ofloxacin ointment OD at bedtime for 5 days. Plan also includes a warm compress. Cornea OD epithelial defect.",
     E("cornea_od", "epithelial defect", "Cornea OD epithelial defect"), MD("ofloxacin", "OD", "at bedtime for 5 days", "Start ofloxacin ointment OD at bedtime for 5 days"), AS(None),
     PL("warm compress", "Plan also includes a warm compress"), FB("plan_text", "epithelial defect", "an exam finding must not be absorbed into the plan text", quote="Cornea OD epithelial defect"),
     tags=["medication", "duration units"], why="Ointment with duration.")

case("md08", "medication", "Rx cyclopentolate OS one drop in the office today only. Anterior chamber OS 1 plus flare. Return in 1 week.",
     E("anterior_chamber_os", "1 plus flare|1+ flare", "Anterior chamber OS 1 plus flare"), MD("cyclopentolate", "OS", "one drop in the office today only", "Rx cyclopentolate OS one drop in the office today only"),
     FU("1 week|one week", "Return in 1 week"), AS(None), PL(None),
     tags=["medication", "one time dose"], why="A single in-office dose, not a continuing prescription.")

case("md09", "medication", "No new drops today. Continue current regimen. Pressure OU 13. Optic nerve OU cup to disc 0.5. Return in 6 months.",
     E("optic_nerve_od", "cup to disc 0.5", "Optic nerve OU cup to disc 0.5"), E("optic_nerve_os", "cup to disc 0.5", "Optic nerve OU cup to disc 0.5"),
     FB("medications", "*", "nothing was started or named: any medication entry is invented", quote="No new drops today"), FU("6 months|six months", "Return in 6 months"),
     AS(None), PL(None), tech={"iop_od": 13, "iop_os": 13},
     tags=["medication", "none dictated"], why="No named drug: the medication list must stay empty.")

case("md10", "medication", "Start dorzolamide timolol OD twice a day. Add brimonidine OD three times a day. Optic nerve OD cup to disc 0.9. Assessment: advanced glaucoma right eye.",
     E("optic_nerve_od", "cup to disc 0.9", "Optic nerve OD cup to disc 0.9"), MD("dorzolamide", "OD", "twice a day", "Start dorzolamide timolol OD twice a day"),
     MD("brimonidine", "OD", "three times a day", "Add brimonidine OD three times a day"), AS("advanced glaucoma", "Assessment: advanced glaucoma right eye"), PL(None),
     tags=["medication", "two drugs"], why="Two medications, different frequencies; they must not be merged or cross their directions.")
