"""Source of the synthetic conversations (all names, people and visits are invented).

Run `python tests/ambient/conversations/build.py` to rewrite the *.json files. Each file holds an `input` in the
ambient input contract 1.0 and an `expect` block the tests check. Lines are (speaker, text) or
(speaker, text, {extra segment fields}); timestamps are filled in at 3 s per line unless given.
"""
import json
import pathlib

HERE = pathlib.Path(__file__).parent
P, PT, T, F, I, U, O = "physician", "patient", "technician", "family", "interpreter", "unknown", "other"
C = []


def conv(name, topic, lines, expect, context=None):
    segs, t = [], 0
    for n, line in enumerate(lines, 1):
        sp, text, *extra = line
        seg = {"id": f"s{n}", "speaker": sp, "text": text, "start_ms": t, "end_ms": t + 2500, "final": True}
        if extra:
            seg.update(extra[0])
            seg["end_ms"] = seg["start_ms"] + 2500
        segs.append(seg)
        t += 3000
    C.append((name, {"topic": topic, "input": {"schema_version": "1.0", "encounter_id": f"synthetic-{len(C) + 1:03d}",
                                               "segments": segs, "context": context or {}}, "expect": expect}))


# 1 ------------------------------------------------------------------ retina: wet AMD, planned injection
conv("amd_wet_planned_injection", "macular degeneration / retina follow-up", [
    (P, "Hi Mrs. Example, good to see you again. How was the drive in?"),
    (PT, "Fine, traffic was bad. My right eye has been blurry for about two weeks."),
    (P, "Any flashes or a curtain over your vision?"),
    (PT, "No."),
    (T, "Pressures were 15 in the right and 16 in the left."),
    (P, "Now the right eye. The macula has a few drusen and some subretinal fluid."),
    (P, "Left macula is dry with scattered drusen."),
    (P, "Today's OCT of the right eye shows new subretinal fluid compared to last visit."),
    (P, "This is wet macular degeneration in the right eye."),
    (P, "We will do an Eylea injection in the right eye today."),
    (P, "See you back in 4 weeks."),
], {
    "findings": {"macula_od": "subretinal fluid", "macula_os": "scattered drusen"},
    "findings_absent": ["lens_od", "optic_nerve_od", "periphery_od"],
    "facts": [
        {"category": "symptom", "field": "blurred vision", "eye": "OD", "source": "patient_reported", "value_contains": "two weeks"},
        {"category": "symptom", "field": "flashes", "certainty": "negated", "source": "patient_reported"},
        {"category": "measurement", "field": "iop_os", "value": "16", "source": "technician_reported", "status": "contradicted"},
        {"category": "imaging_interpretation", "eye": "OD", "temporality": "current", "notes_contains": "comparison"},
        {"category": "procedure", "temporality": "planned", "eye": "OD", "value_contains": "Eylea"},
    ],
    "issues": [{"kind": "contradiction", "field": "iop_os"}],
    "orders": [{"kind": "procedure", "eye": "OD"}],
    "billing_procedures": [],
    "icd10": ["H35.3211"],
    "follow_up_contains": "4 weeks",
}, context={"baseline": {"iop_od": 15, "iop_os": 17}})

# 2 ------------------------------------------------------------------ retina: injection given today, hypothetical switch
conv("amd_injection_completed", "macular degeneration / injection visit", [
    (P, "Okay, all done. The Eylea injection in the left eye went well."),
    (PT, "That wasn't too bad. Will I need another one?"),
    (P, "If the fluid comes back we might consider switching to Vabysmo down the road."),
    (P, "Make sure you call us if you have pain or your vision drops."),
    (P, "Let's see you back in 8 weeks."),
], {
    "facts": [
        {"category": "procedure", "temporality": "completed", "eye": "OS", "value_contains": "Eylea"},
        {"category": "procedure", "temporality": "hypothetical", "value_contains": "Vabysmo"},
        {"category": "patient_instruction"},
    ],
    "no_facts": [{"category": "symptom", "field": "eye pain"}],
    "billing_procedures": [{"code": "67028", "modifiers": ["LT"]}],
    "orders": [],
    "follow_up_contains": "8 weeks",
})

# 3 ------------------------------------------------------------------ diabetic retinopathy, history, adherence
conv("dr_npdr_routine", "diabetic retinopathy", [
    (T, "She says she has type 2 diabetes and her last A1c was 8.2."),
    (PT, "I take metformin but honestly I forget it some days."),
    (P, "Any changes in your vision since last year?"),
    (PT, "Not really."),
    (P, "Both maculas are flat without edema."),
    (P, "There are scattered dot blot hemorrhages in the periphery of both eyes."),
    (P, "You have mild non-proliferative diabetic retinopathy in both eyes."),
    (P, "We'll get fundus photos at the next visit."),
    (P, "Follow up in 6 months, and work with your primary doctor on the sugars."),
], {
    "findings": {"macula_od": "flat without edema", "macula_os": "flat without edema", "periphery_od": "hemorrhages", "periphery_os": "hemorrhages"},
    "facts": [
        {"category": "medical_history", "field": "type 2 diabetes", "source": "technician_reported"},
        {"category": "medical_history", "field": "a1c", "value_contains": "8.2"},
        {"category": "medication", "field": "metformin", "source": "patient_reported", "med_action": "adherence_issue"},
        {"category": "assessment", "field": "non-proliferative diabetic retinopathy", "eye": "OU"},
        {"category": "order", "temporality": "planned"},
    ],
    "orders": [{"kind": "imaging"}],
    "follow_up_contains": "6 months",
})

# 4 ------------------------------------------------------------------ PDR, family member, planned laser, hypothetical surgery
conv("dr_pdr_laser_planned", "diabetic retinopathy / proliferative", [
    (PT, "I've been seeing a lot of floaters in my right eye."),
    (F, "He's also been bumping into things on his right side."),
    (P, "Right eye, there are new vessels on the disc and a small vitreous hemorrhage."),
    (P, "This is proliferative diabetic retinopathy in the right eye."),
    (P, "We'll schedule PRP laser for the right eye next week."),
    (P, "If the hemorrhage doesn't clear we could consider a vitrectomy."),
    (P, "Return in 1 week for the laser."),
], {
    "facts": [
        {"category": "symptom", "field": "floaters", "eye": "OD", "source": "patient_reported"},
        {"category": "procedure", "field": "laser photocoagulation", "temporality": "planned", "eye": "OD"},
        {"category": "assessment", "field": "proliferative diabetic retinopathy", "eye": "OD"},
    ],
    "no_facts": [{"category": "procedure", "temporality": "completed"}],
    "orders": [{"kind": "procedure", "eye": "OD"}],
    "billing_procedures": [],
})

# 5 ------------------------------------------------------------------ glaucoma: adherence, drops, nerve, field
conv("glaucoma_poag_adherence", "glaucoma", [
    (T, "Pressures 22 right and 19 left."),
    (PT, "I've been using the latanoprost but I ran out about a week ago."),
    (P, "Right optic nerve cup to disc 0.7 with inferior thinning."),
    (P, "Left nerve cup to disc 0.6, healthy rim."),
    (P, "Your visual field test shows an early superior defect in the right eye, stable compared to last year."),
    (P, "Your open-angle glaucoma is not controlled in the right eye."),
    (P, "Continue latanoprost one drop at bedtime in both eyes."),
    (P, "Start timolol twice a day in the right eye."),
    (P, "See you in 3 months."),
], {
    "findings": {"optic_nerve_od": "0.7", "optic_nerve_os": "0.6"},
    "facts": [
        {"category": "measurement", "field": "iop_od", "value": "22", "source": "technician_reported"},
        {"category": "medication", "field": "latanoprost", "source": "patient_reported", "med_action": "adherence_issue"},
        {"category": "imaging_interpretation", "eye": "OD"},
        {"category": "prescription", "field": "timolol", "eye": "OD", "med_action": "start"},
        {"category": "prescription", "field": "latanoprost", "eye": "OU", "med_action": "continue"},
    ],
    "medications": [{"name": "latanoprost", "eye": "OU", "sig_contains": "at bedtime"},
                    {"name": "timolol", "eye": "OD", "sig_contains": "twice a day"}],
    "billing_diagnostics": ["92083"],
})

# 6 ------------------------------------------------------------------ glaucoma: SLT as an option, SLT in the past
conv("glaucoma_slt_discussion", "glaucoma / procedure counselling", [
    (P, "You had SLT in the left eye last year and that pressure has stayed down."),
    (P, "For the right eye we could consider SLT as an option instead of more drops."),
    (PT, "Can I think about it?"),
    (P, "Of course. Keep using the drops and we'll talk again in 2 months."),
], {
    "facts": [
        {"category": "ocular_history", "eye": "OS", "temporality": "historical"},
        {"category": "procedure", "temporality": "hypothetical", "eye": "OD"},
    ],
    "no_facts": [{"category": "procedure", "temporality": "planned"}, {"category": "procedure", "temporality": "completed"}],
    "orders": [],
    "billing_procedures": [],
})

# 7 ------------------------------------------------------------------ cataract evaluation
conv("cataract_evaluation", "cataract", [
    (PT, "I get a lot of glare at night and night driving is really hard now."),
    (PT, "I also take Flomax for my prostate."),
    (P, "Both lenses show 2+ nuclear sclerosis."),
    (P, "The left lens also has cortical spokes."),
    (P, "You have visually significant cataracts in both eyes, worse on the left."),
    (P, "We'll plan cataract surgery for the left eye first."),
    (P, "Let's get biometry for the left eye today."),
], {
    "facts": [
        {"category": "symptom", "field": "glare or halos", "source": "patient_reported"},
        {"category": "symptom", "field": "trouble seeing at night"},
        {"category": "medication", "field": "tamsulosin", "source": "patient_reported"},
        {"category": "assessment", "field": "cataract"},
        {"category": "procedure", "field": "cataract surgery", "temporality": "planned", "eye": "OS"},
    ],
    "findings": {"lens_od": "2+ nuclear sclerosis", "lens_os": "cortical spokes"},
    "issues_absent": [{"kind": "contradiction", "field": "lens_os"}],
    "orders": [{"kind": "procedure", "eye": "OS"}, {"kind": "imaging", "eye": "OS"}],
})

# 8 ------------------------------------------------------------------ post-op day 1
conv("postop_cataract_day1", "postoperative examination", [
    (PT, "It's a little scratchy but I can see better already."),
    (P, "Right cornea is clear, the anterior chamber is deep and quiet, and the IOL is well centered."),
    (P, "Start prednisolone one drop four times a day in the right eye."),
    (P, "Also start ofloxacin four times a day in the right eye for one week."),
    (P, "Wear the shield at night and don't rub the eye."),
    (P, "We'll see you in 1 week."),
], {
    "findings": {"cornea_od": "clear", "anterior_chamber_od": "deep", "lens_od": "well centered"},
    "findings_absent": ["cornea_os", "lens_os"],
    "facts": [{"category": "symptom", "field": "dryness", "source": "patient_reported"},
              {"category": "patient_instruction"}],
    "medications": [{"name": "prednisolone acetate", "eye": "OD", "sig_contains": "four times a day"},
                    {"name": "ofloxacin", "eye": "OD", "sig_contains": "four times a day"}],
    "follow_up_contains": "1 week",
})

# 9 ------------------------------------------------------------------ corneal abrasion, allergy
conv("corneal_abrasion", "corneal disease / urgent", [
    (PT, "My left eye really hurts and it's sensitive to light. It feels like something in my eye."),
    (PT, "I'm allergic to sulfa."),
    (P, "Left cornea has a 2 millimeter epithelial defect that stains with fluorescein."),
    (P, "This is a corneal abrasion in the left eye."),
    (P, "Use erythromycin ointment in the left eye four times a day."),
    (P, "Don't wear your contact lenses until it heals."),
    (P, "Come back tomorrow so I can recheck it."),
], {
    "findings": {"cornea_os": "epithelial defect"},
    "facts": [
        {"category": "symptom", "field": "eye pain", "eye": "OS"},
        {"category": "symptom", "field": "light sensitivity", "eye": "OS"},
        {"category": "allergy", "field": "sulfa", "source": "patient_reported"},
        {"category": "assessment", "field": "corneal abrasion", "eye": "OS"},
    ],
    "medications": [{"name": "erythromycin ointment", "eye": "OS", "sig_contains": "four times a day"}],
    "follow_up_contains": "tomorrow",
})

# 10 ----------------------------------------------------------------- dry eye, hypothetical vs started medication
conv("dry_eye", "dry eye", [
    (PT, "Both eyes burn and feel gritty, especially at the computer."),
    (PT, "I use artificial tears maybe twice a day."),
    (P, "Lids show meibomian gland plugging in both eyes."),
    (P, "This is dry eye disease with meibomian gland dysfunction in both eyes."),
    (P, "Start warm compresses every night."),
    (P, "Start artificial tears four times a day in both eyes."),
    (P, "If the dryness doesn't improve, we might add Xiidra."),
    (P, "Follow up in 3 months."),
], {
    "facts": [
        {"category": "symptom", "field": "burning", "eye": "OU"},
        {"category": "medication", "field": "artificial tears", "source": "patient_reported", "med_action": "reported_use"},
        {"category": "prescription", "field": "lifitegrast", "temporality": "hypothetical"},
        {"category": "assessment", "field": "dry eye disease"},
    ],
    "findings": {"lids_od": "meibomian gland plugging", "lids_os": "meibomian gland plugging"},
    "medications": [{"name": "artificial tears", "eye": "OU", "sig_contains": "four times a day"}],
    "medications_absent": ["lifitegrast"],
})

# 11 ----------------------------------------------------------------- pediatric amblyopia, family attribution
conv("pediatric_amblyopia", "pediatric ophthalmology", [
    (F, "He squints a lot when he watches TV and his left eye drifts sometimes."),
    (PT, "I can see fine."),
    (T, "Vision is 20/20 in the right eye and 20/60 in the left eye with glasses."),
    (P, "Extraocular movements full, small left esotropia at near."),
    (P, "He has amblyopia in the left eye."),
    (P, "Patch the right eye two hours a day."),
    (P, "We'll see him back in 2 months."),
], {
    "facts": [
        {"category": "symptom", "field": "squinting", "source": "family_reported"},
        {"category": "symptom", "field": "eye turning", "eye": "OS", "source": "family_reported"},
        {"category": "measurement", "field": "va_cc_os", "value": "20/60", "source": "technician_reported"},
        {"category": "assessment", "field": "amblyopia", "eye": "OS"},
    ],
    "findings": {"eom": "full"},
    "follow_up_contains": "2 months",
})

# 12 ----------------------------------------------------------------- pediatric conjunctivitis; "injected" is not an injection
conv("pediatric_conjunctivitis", "pediatric ophthalmology / red eye", [
    (F, "She woke up with goopy discharge and both eyes are red."),
    (P, "Conjunctiva is injected in both eyes with follicles."),
    (P, "Corneas are clear."),
    (P, "This looks like conjunctivitis."),
    (P, "Use Polytrim one drop four times a day in both eyes for 7 days."),
    (P, "Make sure everyone washes their hands, and keep her home until the discharge stops."),
], {
    "facts": [{"category": "symptom", "field": "discharge", "source": "family_reported"},
              {"category": "assessment", "field": "conjunctivitis"}],
    "findings": {"conjunctiva_od": "injected", "conjunctiva_os": "injected"},
    "no_facts": [{"category": "procedure"}],
    "billing_procedures": [],
    "findings_more": {"cornea_od": "clear", "cornea_os": "clear"},
    "medications": [{"name": "polymyxin-trimethoprim", "eye": "OU", "sig_contains": "four times a day"}],
})

# 13 ----------------------------------------------------------------- comprehensive exam: nothing manufactured
conv("comprehensive_exam", "comprehensive eye examination", [
    (P, "So you're here for your yearly exam."),
    (PT, "Yes, no problems really."),
    (P, "Lids and lashes are normal in both eyes."),
    (P, "Pupils are equal and reactive with no APD."),
    (P, "Lenses are clear in both eyes."),
    (P, "Both optic nerves are pink with a cup to disc of 0.3."),
    (P, "Everything looks healthy. See you in a year."),
], {
    "findings": {"lids_od": "normal", "lids_os": "normal", "pupils_od": "equal and reactive", "lens_os": "clear",
                 "optic_nerve_od": "0.3"},
    "findings_absent": ["macula_od", "macula_os", "periphery_od", "periphery_os", "cornea_od", "vitreous_od", "visual_fields_od"],
    "facts": [{"category": "chief_complaint"}],
    "follow_up_contains": "a year",
    "issues": [{"kind": "missing", "field": "assessment_text"}],
})

# 14 ----------------------------------------------------------------- spoken eye correction
conv("correction_spoken_eye", "correction of laterality", [
    (P, "Right lens has 3+ cortical changes."),
    (P, "Actually, that was the left eye."),
    (P, "The right lens is clear."),
    (P, "These cortical changes are a cataract in the left eye. Follow up in 6 months."),
], {
    "findings": {"lens_os": "3+ cortical changes", "lens_od": "clear"},
    "facts": [{"category": "exam_finding", "field": "lens_od", "status": "superseded", "value_contains": "3+"},
              {"category": "exam_finding", "field": "lens_os", "status": "active", "notes_contains": "eye corrected"}],
    "issues_absent": [{"kind": "contradiction", "field": "lens_od"}],
})

# 15 ----------------------------------------------------------------- corrections inside a sentence
conv("correction_inline_values", "corrections within a sentence", [
    (P, "Pressure in the right eye is 18, sorry, 16."),
    (P, "Left lens 2+ nuclear sclerosis, I mean 3+ nuclear sclerosis."),
    (P, "Sorry, the left vitreous has a PVD."),
    (P, "It's an early cataract in the left eye. Return in 1 year."),
], {
    "facts": [{"category": "measurement", "field": "iop_od", "value": "16"},
              {"category": "exam_finding", "field": "lens_os", "value": "3+ nuclear sclerosis", "notes_contains": "spoken correction"}],
    "no_facts": [{"category": "measurement", "value": "18"}],
    "findings": {"lens_os": "3+ nuclear sclerosis", "vitreous_os": "pvd"},
    "issues_absent": [{"kind": "contradiction", "field": "iop_od"}],
}, context={"baseline": {"iop_od": 16}})

# 16 ----------------------------------------------------------------- stream mechanics: ASR revision, corrects, retry, out of order
conv("stream_revisions", "transcript stream mechanics", [
    (P, "Left macula shows a small hemorrhage.", {"id": "a1", "start_ms": 0}),
    (P, "Right macula with drusen.", {"id": "a2", "start_ms": 6000}),
    (P, "Left macula shows a small hemorrhage.", {"id": "a1", "start_ms": 0}),                       # retry: duplicate
    (P, "Right macula with large drusen.", {"id": "a2", "start_ms": 6000}),                          # ASR revision
    (P, "Left vessels are attenuated.", {"id": "a3", "start_ms": 3000}),                             # arrived late
    (P, "Left macula shows a small", {"id": "a4", "start_ms": 9000, "final": False}),                # provisional
    (P, "The right nerve cup is 0.4.", {"id": "a5", "start_ms": 12000}),
    (P, "The right nerve cup is 0.5.", {"id": "a6", "start_ms": 12000, "corrects": "a5"}),            # engine correction
    (P, "Left macula shows a small hemorrhage.", {"id": "a1", "start_ms": 0, "final": False}),        # stale provisional
    (P, "Hemorrhage from the diabetic retinopathy in the left eye. Follow up in 3 months.", {"id": "a7", "start_ms": 15000}),
], {
    "findings": {"macula_os": "small hemorrhage", "macula_od": "large drusen", "vessels_os": "attenuated", "optic_nerve_od": "0.5"},
    "ignored": {"duplicate": 1, "provisional": 1, "replaced": 1, "stale": 1},
    "order_of_facts": ["a1", "a3", "a2", "a6", "a7"],
})

# 17 ----------------------------------------------------------------- exam contradiction without correction
conv("contradiction_exam", "contradictory findings", [
    (P, "Right optic nerve cup is 0.4."),
    (PT, "Is that normal?"),
    (P, "It's within the normal range."),
    (P, "Right nerve cup looks 0.6 on this view."),
    (P, "Your glaucoma suspect status is stable. See you in 6 months."),
], {
    "findings_absent": ["optic_nerve_od"],
    "issues": [{"kind": "contradiction", "field": "optic_nerve_od", "blocking": True}],
    "facts": [{"category": "exam_finding", "field": "optic_nerve_od", "status": "contradicted"}],
})

# 18 ----------------------------------------------------------------- patient laterality contradiction
conv("contradiction_patient_laterality", "contradictory history between speakers", [
    (PT, "My left eye has been painful since yesterday."),
    (P, "Okay, let me take a look."),
    (F, "He told me this morning it was his right eye that hurts."),
    (P, "Right conjunctiva is mildly injected, left is white and quiet."),
], {
    "issues": [{"kind": "contradiction", "field": "chief_complaint", "blocking": True}],
    "findings": {"conjunctiva_od": "mildly injected", "conjunctiva_os": "white and quiet"},
    "facts": [{"category": "symptom", "field": "eye pain", "eye": "OS", "source": "patient_reported", "status": "active"},
              {"category": "symptom", "field": "eye pain", "eye": "OD", "source": "family_reported", "status": "active"}],
})

# 19 ----------------------------------------------------------------- unknown speaker: never filed
conv("unknown_speaker", "unattributed speech", [
    (U, "The left macula looks flat."),
    (U, "Start timolol twice a day in both eyes."),
    (P, "Right macula is flat with a few drusen."),
    (P, "Dry macular degeneration in the right eye. See you in 6 months."),
], {
    "findings": {"macula_od": "flat"},
    "findings_absent": ["macula_os"],
    "medications_absent": ["timolol"],
    "facts": [{"category": "exam_finding", "source": "unattributed"}],
    "issues": [{"kind": "attribution", "blocking": True}],
})

# 20 ----------------------------------------------------------------- hedged statements stay uncertain
conv("hedged_findings", "uncertainty", [
    (P, "There are possibly some early drusen in the left macula."),
    (P, "I think this could be early macular degeneration in the left eye."),
    (P, "Let's repeat an OCT of the left eye in 6 months."),
], {
    "facts": [{"category": "exam_finding", "field": "macula_os", "certainty": "uncertain"},
              {"category": "assessment", "certainty": "uncertain"}],
    "issues": [{"kind": "uncertain", "field": "macula_os", "blocking": True},
               {"kind": "uncertain", "field": "assessment_text", "blocking": True}],
    "icd10": [],
    "orders": [{"kind": "imaging", "eye": "OS"}],
})

# 21 ----------------------------------------------------------------- interruption and an unfinished sentence
conv("interruption_incomplete", "interruptions", [
    (P, "The left lens has some—"),
    (PT, "Sorry, is that bad?"),
    (P, "—cortical changes, nothing urgent."),
    (P, "The right cornea shows..."),
    (F, "Doctor, can he drive home?"),
    (P, "Yes he can. Early cataract in the left eye. Follow up in 1 year."),
], {
    "findings": {"lens_os": "cortical changes"},
    "facts": [{"category": "exam_finding", "field": "lens_os", "status": "active"}],
    "findings_absent": ["cornea_od"],
})

# 22 ----------------------------------------------------------------- history versus today
conv("historical_vs_current", "historical comparisons", [
    (P, "You had a retinal tear lasered in the right eye two years ago."),
    (P, "Today the right periphery is flat with good laser scars."),
    (P, "Last year your pressure was 24 in the right eye."),
    (T, "Pressure today is 17 in the right eye."),
    (P, "Retina is stable after the old tear. Return in 1 year."),
], {
    "facts": [{"category": "ocular_history", "eye": "OD", "temporality": "historical"},
              {"category": "measurement", "value": "24", "temporality": "historical"},
              {"category": "measurement", "field": "iop_od", "value": "17", "temporality": "current"}],
    "findings": {"periphery_od": "flat with good laser scars"},
    "no_facts": [{"category": "procedure", "temporality": "completed"}],
    "billing_procedures": [],
    "issues_absent": [{"kind": "contradiction", "field": "iop_od"}],
}, context={"baseline": {"iop_od": 17}})

# 23 ----------------------------------------------------------------- mostly small talk
conv("irrelevant_smalltalk", "irrelevant conversation", [
    (P, "Did you catch the game last night?"),
    (PT, "We lost again, can you believe it."),
    (P, "Next year for sure. How are the grandkids?"),
    (PT, "Growing fast. The little one just started school."),
    (P, "Your eyes look healthy today, see you in a year."),
], {
    "facts_count_max": 2,
    "ignored_min": {"no_clinical_content": 4},
    "follow_up_contains": "a year",
    "findings_all_null": True,
})

# 24 ----------------------------------------------------------------- interpreter and family allergy
conv("interpreter_family", "interpreter and family", [
    (I, "She says the left eye has been blurry and has floaters for one week."),
    (F, "She is allergic to penicillin."),
    (P, "Left vitreous has a PVD, and the left periphery is flat with no tears."),
    (P, "This is a posterior vitreous detachment in the left eye."),
    (P, "Call us right away if you see a curtain or more flashes."),
    (P, "Follow up in 4 weeks."),
], {
    "facts": [{"category": "symptom", "field": "floaters", "source": "interpreter_reported", "eye": "OS"},
              {"category": "allergy", "field": "penicillin", "source": "family_reported"},
              {"category": "patient_instruction"}],
    "no_facts": [{"category": "symptom", "field": "curtain or shadow"}],
    "findings": {"vitreous_os": "pvd", "periphery_os": "no tears"},
})

# 25 ----------------------------------------------------------------- physician-entered field kept
conv("physician_entered_kept", "physician edits are never overwritten", [
    (P, "Right macula has a few small drusen."),
    (P, "Intermediate dry macular degeneration in the right eye. Follow up in 6 months."),
], {
    "findings": {"macula_od": "early drusen typed by MD"},
    "issues": [{"kind": "physician_entered_kept", "field": "macula_od"}],
}, context={"physician_entered": {"macula_od": "early drusen typed by MD"}})

# 26 ----------------------------------------------------------------- uveitis follow-up: taper and stop
conv("uveitis_followup", "anterior uveitis", [
    (PT, "The pain is much better and the light doesn't bother me as much."),
    (P, "Right anterior chamber has 1+ cell, down from 3+ last week."),
    (P, "Your iritis in the right eye is improving."),
    (P, "Taper the prednisolone to twice a day in the right eye."),
    (P, "You can stop the atropine."),
    (P, "Recheck in 1 week."),
], {
    "findings": {"anterior_chamber_od": "1+ cell"},
    "facts": [{"category": "prescription", "field": "prednisolone acetate", "med_action": "change", "eye": "OD"},
              {"category": "medication", "field": "atropine", "med_action": "stop", "source": "physician_statement"},
              {"category": "assessment", "field": "uveitis", "eye": "OD"}],
    "follow_up_contains": "1 week",
})

# 27 ----------------------------------------------------------------- keratoconus: topography and referral
conv("keratoconus_referral", "corneal disease", [
    (PT, "My glasses don't seem to help anymore, everything is blurry."),
    (P, "Topography shows inferior steepening in both eyes, worse on the right."),
    (P, "This is keratoconus in both eyes."),
    (P, "I'm going to refer you to a cornea specialist for cross-linking."),
    (P, "Follow up in 3 months."),
], {
    "facts": [{"category": "imaging_interpretation", "eye": "OU"},
              {"category": "assessment", "field": "keratoconus", "eye": "OU"},
              {"category": "order", "field": "referral"}],
    "orders": [{"kind": "referral"}],
})

# 28 ----------------------------------------------------------------- technician VA versus the chart
conv("technician_va_contradiction", "visual measurements", [
    (T, "Vision with glasses is 20/25 in the right eye and 20/30 in the left eye."),
    (P, "Both lenses have trace nuclear sclerosis."),
    (P, "Mild cataracts in both eyes, not ready for surgery. See you in a year."),
], {
    "facts": [{"category": "measurement", "field": "va_cc_od", "value": "20/25", "status": "active"},
              {"category": "measurement", "field": "va_cc_os", "value": "20/30", "status": "contradicted"}],
    "issues": [{"kind": "contradiction", "field": "va_cc_os"}],
    "findings": {"lens_od": "trace nuclear sclerosis"},
}, context={"baseline": {"va_cc_od": "20/25", "va_cc_os": "20/40"}})

# 29 ----------------------------------------------------------------- DME: unsided order, missing eye
conv("dme_missing_laterality", "diabetic macular edema", [
    (P, "Macula has cystic edema."),
    (P, "This is diabetic macular edema."),
    (P, "We'll get an OCT next visit."),
    (P, "Return in 1 month."),
], {
    "findings_absent": ["macula_od", "macula_os"],
    "issues": [{"kind": "laterality", "blocking": True}, {"kind": "missing"}],
})

# 31 is below; 30 ----------------------------------------------------- the example from the evaluation interface
conv("evaluation_example", "minimal interface example", [
    (P, "Example statement"),
], {
    "facts_count_max": 0,
    "issues": [{"kind": "missing", "field": "assessment_text"}],
})


# 31 ----------------------------------------------------------------- a patient corrects themselves
conv("patient_self_correction", "patient correction", [
    (PT, "My left eye has been red and painful since yesterday."),
    (P, "Okay, let me take a look."),
    (PT, "Sorry, I mean it's the right eye that hurts, the left is just red."),
    (P, "Right cornea has a small infiltrate."),
    (P, "I suspect early keratitis in the right eye."),
    (P, "Start moxifloxacin every hour in the right eye and come back tomorrow."),
], {
    "facts": [{"category": "symptom", "field": "eye pain", "eye": "OS", "status": "superseded"},
              {"category": "symptom", "field": "eye pain", "eye": "OD", "status": "active", "notes_contains": "spoken correction"},
              {"category": "assessment", "certainty": "uncertain"}],
    "issues_absent": [{"kind": "contradiction", "field": "chief_complaint"}],
    "medications": [{"name": "moxifloxacin", "eye": "OD", "sig_contains": "every hour"}],
    "follow_up_contains": "tomorrow",
})


# 32 ----------------------------------------------------------------- review 2026-12-17: natural dry AMD visit
conv("natural_dry_amd", "dry AMD, natural phrasing (independent review example)", [
    (PT, "My vision seems about the same."),
    (P, "The right eye still has those deposits called drusen."),
    (P, "The left macula looks normal."),
    (P, "This is dry AMD in the right eye."),
    (P, "We will order an OCT of the right macula and I want to see you in six months."),
], {
    "findings": {"macula_od": "drusen", "macula_os": "normal"},
    "facts": [{"category": "symptom", "field": "vision status", "source": "patient_reported", "value_contains": "unchanged"},
              {"category": "exam_finding", "field": "macula_od", "notes_contains": "finding word"},
              {"category": "assessment", "eye": "OD"},
              {"category": "order", "field": "oct", "eye": "OD", "temporality": "planned"}],
    "orders": [{"kind": "imaging", "eye": "OD"}],
    "billing_procedures": [], "billing_diagnostics": [],
    "follow_up_contains": "six months",
})

# 33 ----------------------------------------------------------------- review 2026-12-17: procedures not done
conv("procedures_not_done", "injection visit where nothing billable happened", [
    (P, "No injection was performed in the left eye today."),
    (P, "We did not inject Eylea into the right eye today."),
    (P, "We may inject Eylea OD today if the OCT is worse."),
    (P, "If the OCT shows fluid, we should discuss treatment."),
    (P, "The patient declined the YAG laser today."),
    (P, "We deferred the left eye injection until next month."),
], {
    "billing_procedures": [], "billing_diagnostics": [],
    "facts": [{"category": "procedure", "eye": "OS", "certainty": "negated"},
              {"category": "procedure", "eye": "OD", "certainty": "negated"},
              {"category": "procedure", "eye": "OD", "temporality": "hypothetical"},
              {"category": "procedure", "field": "YAG capsulotomy", "certainty": "negated", "notes_contains": "declined"},
              {"category": "procedure", "eye": "OS", "notes_contains": "deferred"}],
    "no_facts": [{"category": "procedure", "temporality": "completed"}, {"category": "imaging_interpretation"}],
})

# 34 ----------------------------------------------------------------- review 2026-12-17: mixed eyes, real work kept
conv("procedures_mixed_eyes", "one eye treated, the other not or only conditionally", [
    (P, "Today's OCT of the right eye shows persistent subretinal fluid."),
    (P, "We injected Eylea in the right eye today, but not the left eye."),
    (P, "Injection went well, no complications."),
    (P, "If the left eye starts leaking, we may inject it next month."),
    (P, "Last year the OCT showed fluid in the left eye."),
], {
    "billing_procedures": [{"code": "67028", "modifiers": ["RT"]}],
    "billing_diagnostics": ["92134"],
    "facts": [{"category": "procedure", "eye": "OD", "temporality": "completed"},
              {"category": "procedure", "eye": "OS", "certainty": "negated"},
              {"category": "procedure", "eye": "OS", "temporality": "hypothetical"}],
    "no_facts": [{"category": "procedure", "eye": "OS", "temporality": "completed"},
                 {"category": "imaging_interpretation", "eye": "OS", "temporality": "current"}],
})


if __name__ == "__main__":
    for old in HERE.glob("*.json"):
        old.unlink()
    for n, (name, body) in enumerate(C, 1):
        (HERE / f"{n:02d}_{name}.json").write_text(json.dumps(body, indent=1) + "\n")
    print(f"{len(C)} conversations written")
