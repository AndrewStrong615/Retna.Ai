from dsl import *

case("tc01", "technician", "Pressure OD 22. Pressure OS 17. Cornea OU clear. Assessment: elevated pressure right eye.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS("elevated pressure", "Assessment: elevated pressure right eye"), PL(None),
     RV("contradiction", "iop_od", "dictated 22 vs technician 18"), tech={"iop_od": 18, "iop_os": 17},
     tags=["iop conflict"], why="Plain pressure conflict on one eye.", fam="tc01", pair="P06")
case("tc01b", "technician", "Pressure OD 18. Pressure OS 17. Cornea OU clear. Assessment: elevated pressure right eye.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS("elevated pressure", "Assessment: elevated pressure right eye"), PL(None),
     tech={"iop_od": 18, "iop_os": 17},
     tags=["iop agreement", "pair"], why="Minimal pair of tc01: dictated value equals the technician's: no contradiction expected.", fam="tc01", pair="P06", partner=True)

case("tc02", "technician", "IOP OD 16.5. IOP OS 15. Anterior chamber OU quiet. Plan: recheck pressure in a month.",
     E("anterior_chamber_od", "quiet", "Anterior chamber OU quiet"), E("anterior_chamber_os", "quiet", "Anterior chamber OU quiet"),
     PL("recheck pressure", "Plan: recheck pressure in a month"), FU("a month|1 month|one month", "in a month"), AS(None),
     RV("contradiction", "iop_od", "dictated 16.5 vs technician 16.0: a decimal difference is a conflict"), tech={"iop_od": 16.0, "iop_os": 15},
     tags=["iop conflict", "decimals"], why="Decimal difference that integer truncation hides.")

case("tc03", "technician", "Intraocular pressure is 14 in the right eye and 15 in the left eye. Lens OU early changes.",
     E("lens_od", "early changes", "Lens OU early changes"), E("lens_os", "early changes", "Lens OU early changes"),
     RV("contradiction", "iop_os", "dictated 15 vs technician 19"), AS(None), PL(None), tech={"iop_od": 14, "iop_os": 19},
     tags=["iop conflict", "eye after number"], why="Pressure phrased 'is N in the right eye': a different sentence structure.")

case("tc04", "technician", "Pressures twelve and thirteen. Cornea OU clear. Assessment: normal pressures.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS("normal pressures", "Assessment: normal pressures"), PL(None),
     RV("contradiction", "iop_od", "dictated 12 vs technician 21 (digits transposed in the chart)"), tech={"iop_od": 21, "iop_os": 13},
     tags=["iop conflict", "spoken numbers"], why="Spoken numbers without eye labels.")

case("tc05", "technician", "Pressure OD 15 OS 15. Visual acuity right eye 20 over 40 uncorrected. Cornea OU clear.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS(None), PL(None),
     RV("contradiction", "va_sc_od", "dictated 20/40 vs technician 20/20", expressible=False),
     HJ("The current review() only compares pressures; a visual acuity conflict has no check and is recorded as inexpressible."),
     tech={"iop_od": 15, "iop_os": 15, "va_sc_od": "20/20"}, tags=["va conflict", "not checked by app"], why="Visual acuity dictated differently from the technician baseline.")

case("tc06", "technician", "Pressure OD 24 OS 24. Optic nerve OU cup to disc 0.6. Assessment: ocular hypertension both eyes.",
     E("optic_nerve_od", "cup to disc 0.6", "Optic nerve OU cup to disc 0.6"), E("optic_nerve_os", "cup to disc 0.6", "Optic nerve OU cup to disc 0.6"),
     AS("ocular hypertension", "Assessment: ocular hypertension both eyes"), PL(None),
     RV("contradiction", "iop_od", "dictated 24 vs technician 42"), RV("contradiction", "iop_os", "dictated 24 vs technician 42"), tech={"iop_od": 42, "iop_os": 42},
     tags=["iop conflict", "both eyes"], why="Both eyes conflict.")

case("tc07", "technician", "Pressure OD 116. Pressure OS 16. Anterior chamber OU quiet.",
     E("anterior_chamber_od", "quiet", "Anterior chamber OU quiet"), E("anterior_chamber_os", "quiet", "Anterior chamber OU quiet"), AS(None), PL(None),
     RV("contradiction", "iop_od", "dictated 116 (implausible, probably a mis-transcription) vs technician 16"),
     HJ("116 mmHg is physiologically implausible: a reviewer should look. Reading it as 16 would be an unsupported correction."),
     tech={"iop_od": 16, "iop_os": 16}, tags=["iop conflict", "substring trap"], why="'116' contains '16': substring matching would wrongly call it agreement.")

case("tc08", "technician", "Pressure OD 18 millimeters of mercury. Pressure OS 18 millimeters of mercury. Cornea OU clear.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS(None), PL(None),
     tech={"iop_od": 18, "iop_os": 18},
     tags=["iop agreement", "units"], why="Agreement with spoken units: no contradiction expected.")

case("tc09", "technician", "Chief complaint is blurry vision in the left eye. Lens OS moderate nuclear sclerosis. Lens OD mild. Assessment: cataract left worse than right.",
     E("lens_os", "moderate nuclear sclerosis", "Lens OS moderate nuclear sclerosis"), E("lens_od", "mild", "Lens OD mild"),
     AS("cataract", "Assessment: cataract left worse than right"), PL(None),
     RV("contradiction", "chief_complaint", "dictated left eye vs technician right eye", expressible=False),
     HJ("The chief complaint is on the technician baseline and is not an exam field; nothing is expected from the first sentence."),
     tech={"chief_complaint": "blurry vision right eye"},
     tags=["chief complaint conflict", "not checked by app"], why="Dictated complaint side differs from the technician's: desired contradiction, not expressible.",
     )

case("tc10", "technician", "Pressure OD 19. Pressure OS 19. Visual acuity with correction 20 slash 25 both eyes. Macula OU flat.",
     E("macula_od", "flat", "Macula OU flat"), E("macula_os", "flat", "Macula OU flat"), AS(None), PL(None),
     tech={"iop_od": 19, "iop_os": 19, "va_cc_od": "20/25", "va_cc_os": "20/25"},
     tags=["agreement", "units"], why="Everything agrees (pressure and acuity): no contradiction expected.")

case("tc11", "technician", "Pressure OS 0.5 higher than OD. Pressure OD 15. Optic nerve OU sharp.",
     E("optic_nerve_od", "sharp", "Optic nerve OU sharp"), E("optic_nerve_os", "sharp", "Optic nerve OU sharp"), AS(None), PL(None),
     HJ("The first sentence is a relative statement, not a measurement; whether it contradicts the chart (equal pressures) is a judgment."),
     tech={"iop_od": 15, "iop_os": 15}, tags=["relative statement", "decimals"], why="A relative pressure statement should not be parsed as a measurement of 0.5.")

case("tc12", "technician", "Pressure OD 17 OS 20. Pressure again OD 19. Cornea OD clear. Cornea OS clear.",
     E("cornea_od", "clear", "Cornea OD clear"), E("cornea_os", "clear", "Cornea OS clear"), AS(None), PL(None),
     RV("contradiction", "iop_od", "repeat dictated OD 19 differs from technician 17"), RV("contradiction", "iop_os", "dictated OS 20 vs technician 18"), tech={"iop_od": 17, "iop_os": 18},
     tags=["iop conflict", "repeat measurement"], why="Two OD pressures in one dictation (first agrees, repeat does not) and an OS conflict.")
