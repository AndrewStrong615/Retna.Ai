from dsl import *

case("tm01", "time", "OCT was done last visit. Repeat next visit. Cornea OU clear. Assessment: stable.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS("stable", "Assessment: stable"), PL(None),
     OR("imaging", "NA", "repeat next visit|oct", "Repeat next visit"), FB("orders", "oct", "OCT was done at the previous visit, not ordered/done today (only the REPEAT is a future order, expected once)", quote="OCT was done last visit"),
     HJ("'Repeat next visit' has no 'OCT' word of its own; an order titled 'Repeat next visit' or 'OCT repeat' are both acceptable titles."),
     tags=["history vs future order"], why="History of an OCT versus its future repeat.", fam="tm01", pair="P07")
case("tm01b", "time", "OCT was done today. Cornea OU clear. Assessment: stable.",
     E("cornea_od", "clear", "Cornea OU clear"), E("cornea_os", "clear", "Cornea OU clear"), AS("stable", "Assessment: stable"), PL(None), DONE("diagnostic", "NA", "oct", "OCT was done today"),
     tags=["pair"], why="Pair of tm01: the test was done today, so no future order is expected (the diagnostic code belongs to billing, not scored here).",
     fam="tm01", pair="P07", partner=True)

case("tm02", "time", "Previous visit on 3/14/2025 showed a retinal tear OS which was lasered. Periphery OS laser scars, no new tears. Periphery OD flat.",
     E("periphery_os", "laser scars", "Periphery OS laser scars, no new tears"), E("periphery_od", "flat", "Periphery OD flat"),
     FB("periphery_os", "retinal tear", "the tear is history; it is not a current finding", quote="showed a retinal tear OS which was lasered"),
     AS(None), PL(None), tags=["history"], why="Prior finding mentioned in passing.")

case("tm03", "time", "Last year he had a corneal ulcer in the right eye. Cornea OD clear today. Cornea OS clear.",
     E("cornea_od", "clear", "Cornea OD clear today"), E("cornea_os", "clear", "Cornea OS clear"),
     FB("cornea_od", "ulcer", "the ulcer was last year", quote="Last year he had a corneal ulcer in the right eye"), AS(None), PL(None),
     tags=["history"], why="'Cornea OD clear today' with a historical ulcer.")

case("tm04", "time", "We will schedule cataract surgery for the left eye. Lens OS dense nuclear cataract. Plan: preoperative visit in two weeks.",
     E("lens_os", "dense nuclear cataract", "Lens OS dense nuclear cataract"), PL("preoperative visit", "Plan: preoperative visit in two weeks"),
     OR("procedure", "OS", "cataract surgery", "schedule cataract surgery for the left eye"), FU("two weeks|2 weeks", "in two weeks"), AS(None),
     tags=["future order"], why="Surgery is a future order, not a performed procedure.")

case("tm05", "time", "Fundus photos were taken by the technician earlier today. Optic nerve OU sharp. Order repeat fundus photos in one year.",
     E("optic_nerve_od", "sharp", "Optic nerve OU sharp"), E("optic_nerve_os", "sharp", "Optic nerve OU sharp"),
     OR("imaging", "NA", "fundus photos|fundus photo", "Order repeat fundus photos in one year"), DONE("diagnostic", "NA", "fundus photos|fundus photo", "Fundus photos were taken by the technician earlier today"), FB("orders", "taken by the technician", "today's photos are not an order", quote="Fundus photos were taken by the technician earlier today"),
     AS(None), PL(None), HJ("The one-year interval attaches to the order and also is a follow-up; either place is acceptable."),
     tags=["done today vs future"], why="Test done today and a repeat in a year.")

case("tm06", "time", "Visual field testing is overdue and has not been done. Optic nerve OS cup to disc 0.7. Plan: order visual field.",
     E("optic_nerve_os", "cup to disc 0.7", "Optic nerve OS cup to disc 0.7"), PL("visual field", "Plan: order visual field"),
     OR("test", "NA", "visual field", "order visual field"), AS(None),
     FB("visual_fields_od", "*", "no visual field result exists: any visual field finding is invented", quote="Visual field testing is overdue and has not been done"),
     tags=["future order", "absent test"], why="No visual field result may be extracted when the test was not done.")

case("tm07", "time", "Patient reports the right eye was red last week. Today conjunctiva OD white, cornea OD clear. Conjunctiva OS white.",
     E("conjunctiva_od", "white", "Today conjunctiva OD white"), E("cornea_od", "clear", "cornea OD clear"), E("conjunctiva_os", "white", "Conjunctiva OS white"),
     FB("conjunctiva_od", "red|injected", "redness was last week", quote="the right eye was red last week"), AS(None), PL(None),
     tags=["history"], why="History symptom versus today's exam.")

case("tm08", "time", "He had cataract surgery on the left eye three years ago. Lens OS posterior chamber lens in good position. Lens OD mild nuclear sclerosis.",
     E("lens_os", "posterior chamber lens in good position|lens in good position", "Lens OS posterior chamber lens in good position"), E("lens_od", "mild nuclear sclerosis", "Lens OD mild nuclear sclerosis"),
     FB("orders", "cataract surgery", "the surgery is history, not an order", quote="He had cataract surgery on the left eye three years ago"),
     FB("procedures", "surgery", "history is not a procedure today", quote="three years ago"), AS(None), PL(None),
     tags=["history", "procedure"], why="History surgery next to current exam.")

case("tm09", "time", "Will need an OCT of the right macula after the injection series. Macula OD subretinal fluid. Plan: injection OD today, then OCT in 3 months.",
     E("macula_od", "subretinal fluid", "Macula OD subretinal fluid"), OR("imaging", "OD", "oct", "then OCT in 3 months"), PL("injection", "Plan: injection OD today, then OCT in 3 months"), DONE("procedure", "OD", "injection", "injection OD today"),
     FU("3 months|three months", "OCT in 3 months"), AS(None), HJ("Whether the first OCT sentence and the plan OCT are one order or two is not decided; one order is expected."),
     tags=["future order", "procedure today"], why="Future OCT of the right macula; injection today.")

case("tm10", "time", "Glaucoma drops were stopped two weeks ago because of allergy. Conjunctiva OU mild follicles. Plan: no drops. Return in 1 month.",
     E("conjunctiva_od", "mild follicles", "Conjunctiva OU mild follicles"), E("conjunctiva_os", "mild follicles", "Conjunctiva OU mild follicles"),
     FB("medications", "drops", "no medication is started or continued (the drops were stopped)", quote="Plan: no drops"), PL("no drops", "Plan: no drops"), FU("1 month|one month", "Return in 1 month"), AS(None),
     tags=["history", "negated plan"], why="Stopped medication must not appear as a continued one.")
