"""About 3,100 sentences, visits and corrections three reviewers wrote to break app/listen.py, read against fifteen invented charts. The first version spoke up at 156 of the 768 sentences that say nothing new.
Before a rule there gets looser, these must still be left alone; new sentences go into listen_sentences.json. `still_said`: what the second reviewer wanted silent and a line comes all the same
(a drug of the family the patient is allergic to, a drug that was stopped for the other eye); `not_noticed`: real differences nobody is told about."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app import each_eye, listen, scribe, treatments
from app import scribe_review as sr

DAY = dt.date(2026, 12, 25)
SAID = json.loads((Path(__file__).parent / "listen_sentences.json").read_text())


def ago(days):
    return DAY - dt.timedelta(days=days)


def T(code, eye, days, drug=None, name=None):
    return {"code": code, "name": name or treatments.NAMES.get(code, code), "eye": eye, "on": ago(days), "drug": drug}


class P:
    """A patient. visits: (days ago, what was dictated then, pressure right, left, amendments ...)."""

    def __init__(self, visits=(), given=(), problems=(), allergies=(), meds=(), stopped=(), born=dt.date(1951, 6, 3)):
        past = []
        for days, text, od, os_, *amended in visits:
            r = scribe.offline(text)
            past.append(each_eye.visit(ago(days), {**r.findings.model_dump(), "iop_od": od, "iop_os": os_}, {"billing": r.billing.model_dump()}, [{"text": t} for t in amended]))
        self.past = each_eye.Past(DAY, past, list(given), [{"code": c, "description": t, "eye": e, "on": ago(d)} for c, t, e, d in problems])
        self.lists = {"allergies": [{"allergy_id": str(i), "substance": a, "reaction": r} for i, (a, r) in enumerate(allergies)],
                      "problems": [{"problem_id": str(i), "code": c, "description": t, "eye": e, "status": "active", "recorded_at": ago(d)} for i, (c, t, e, d) in enumerate(problems)],
                      "medications": [{"med_id": str(i), "name": n, "eye": e, "sig": g, "status": "active"} for i, (n, e, g) in enumerate(meds)]}
        self.chart = listen.Chart(DAY, self.lists["allergies"], listen.newest_pressures(self.past), list(given), [{"name": n, "eye": e, "stopped_reason": r, "on": ago(d)} for n, e, r, d in stopped])
        self.visit = {"dob": born, "date_of_service": DAY}

    def hears(self, text):
        return listen._facts(self.visit, NS(findings=None), text, self.lists, {}, self.chart, self.past)

    def as_it_grows(self, text, ends):
        return [(text[:b], x["about"], x["file"]) for b in ends for x in self.hears(text[:b])]


# A: wet AMD OD injected, NVAMD; dry OS; pseudophakic OS; NS OD; sulfa/penicillin; stopped brimonidine
A = P(visits=[(56, "Lens OD 2+ nuclear sclerosis. Lens OS PCIOL centered. Macula OD drusen, trace subretinal fluid. Macula OS drusen, RPE changes. Optic nerve OD 0.4. Optic nerve OS 0.5. Assessment: wet AMD OD. Dry AMD OS. Plan: injection today.", 24, 16)],
 given=[T("67028", "OD", 56, "faricimab (Vabysmo)"), T("67028", "OD", 98, "faricimab (Vabysmo)"), T("67028", "OD", 140, "aflibercept (Eylea)"), T("66984", "OS", 900), T("66821", "OS", 500)],
 problems=[("H35.3211", "Exudative age-related macular degeneration, right eye, with active choroidal neovascularization", "OD", 140), ("H35.3121", "Nonexudative AMD, left eye, early", "OS", 140), ("Z96.1", "Pseudophakia", "OS", 900)],
 allergies=[("Penicillin", "rash"), ("Sulfa", None)], stopped=[("Brimonidine 0.2%", "OU", "redness and itching", 300), ("Prednisolone acetate 1%", "OS", "course finished", 800)])
# B: POAG both, on drops, SLT OD, trab OS; cough/asthma
B = P(visits=[(120, "Cornea OU clear. Lens OU 1+ nuclear sclerosis. Optic nerve OD 0.7. Optic nerve OS 0.85 with inferior notch. Conjunctiva OS bleb superior. Assessment: primary open angle glaucoma OU. Plan: continue latanoprost.", 18, 11)],
 given=[T("65855", "OD", 300), T("66170", "OS", 700, name="Trabeculectomy")],
 problems=[("H40.1131", "Primary open-angle glaucoma, bilateral, mild stage", "OU", 700), ("J45.909", "Asthma", "NA", 700)],
 allergies=[("Codeine", "nausea")], meds=[("Latanoprost 0.005%", "OU", "at bedtime"), ("Dorzolamide 2%", "OU", "twice a day")],
 stopped=[("Timolol 0.5%", "OU", "short of breath", 600), ("Travoprost", "OU", "cost too much", 500), ("Netarsudil", "OU", "red eyes", 200)])
# C: diabetic, PDR, PRP OU, avastin both, PCIOL OU, latex allergy
C = P(visits=[(35, "Lens OU PCIOL centered. Vitreous OD clear. Vitreous OS mild vitreous hemorrhage. Macula OD edema. Macula OS flat. Periphery OU PRP scars. Assessment: proliferative diabetic retinopathy OU. Plan: Avastin OD today.", 15, 17)],
 given=[T("67028", "OD", 35, "bevacizumab (Avastin)"), T("67028", "OS", 70, "bevacizumab (Avastin)"), T("67228", "OD", 400), T("67228", "OS", 430), T("66984", "OD", 1200), T("66984", "OS", 1180)],
 problems=[("E11.3513", "Type 2 diabetes with proliferative retinopathy with macular edema, bilateral", "OU", 430)],
 allergies=[("Latex", "hives"), ("Iodine", None)], stopped=[("Prednisolone acetate 1%", "OD", "pressure spike", 1100)])
# D: post-op cataract OD 7 days
D = P(visits=[(7, "Lens OD PCIOL centered. Lens OS 3+ nuclear sclerosis. Cornea OD trace edema. Anterior chamber OD 2+ cell. Anterior chamber OS deep and quiet. Assessment: post op cataract surgery OD. Plan: prednisolone four times a day.", 28, 17), (60, "Lens OU 3+ nuclear sclerosis. Assessment: cataract OU.", 16, 17)],
 given=[T("66984", "OD", 7)], problems=[("Z96.1", "Pseudophakia", "OD", 7), ("H25.13", "Cataract, bilateral", "OU", 60)],
 allergies=[("Moxifloxacin", "swelling")], meds=[("Prednisolone acetate 1%", "OD", "four times a day"), ("Ketorolac", "OD", "four times a day")])
# E: corneal ulcer OS 3 days, no allergies
E = P(visits=[(3, "Cornea OS 2 mm infiltrate with epithelial defect. Cornea OD clear. Anterior chamber OS 1+ cell. Anterior chamber OD quiet. Assessment: corneal ulcer OS. Plan: moxifloxacin every hour left eye.", 14, None)],
 problems=[("H16.012", "Central corneal ulcer, left eye", "OS", 3)], meds=[("Moxifloxacin", "OS", "every hour")])
# F: iritis recurrent, LPI, steroid responder, keratoconus, prosthesis none; laser retinopexy OD
F = P(visits=[(200, "Cornea OD inferior steepening, faint scar. Cornea OS clear. Iris OD patent iridotomy. Periphery OD laser scars around old tear. Periphery OS lattice. Assessment: keratoconus OD.", 13, 14)],
 given=[T("67145", "OD", 800), T("66761", "OD", 600)], problems=[("H18.611", "Keratoconus, right eye", "OD", 800)], allergies=[("Shellfish", "hives"), ("Aspirin", "stomach upset")],
 stopped=[("Loteprednol 0.5%", "OU", "pressure went up", 250), ("Cyclosporine 0.05%", "OU", "burning", 150)])
# G to O: a second reviewer, who knew the rules and wrote 1,254 sentences around them (what the sentence beside a remark says about it)
# G: glaucoma, right worse, tube OD, cataract surgery OD; OS phakic; pressures 14/21; asthma, sulfa
G = P(visits=[(90, "Lens OD PCIOL centered. Lens OS 2+ nuclear sclerosis, 1+ cortical. Optic nerve OD 0.9 with thin inferior rim. Optic nerve OS 0.6. Anterior chamber OD tube superotemporal. Anterior chamber OS deep and quiet. Assessment: severe primary open angle glaucoma OD, mild primary open angle glaucoma OS. Plan: continue brimonidine.", 14, 21),
 (210, "Optic nerve OD 0.9. Optic nerve OS 0.6. Assessment: primary open angle glaucoma OU.", 26, 17)],
 given=[T("66180", "OD", 150, name="Glaucoma drainage tube shunt"), T("66984", "OD", 1500), T("65855", "OS", 800)],
 problems=[("H40.1133", "Primary open-angle glaucoma, severe, right", "OD", 900), ("H40.1121", "Primary open-angle glaucoma, mild, left", "OS", 900), ("J44.9", "COPD", "NA", 900), ("Z96.1", "Pseudophakia", "OD", 1500)],
 allergies=[("Sulfa", "hives")], meds=[("Brimonidine 0.2%", "OU", "twice a day"), ("Latanoprost 0.005%", "OS", "at bedtime")],
 stopped=[("Dorzolamide 2%", "OU", "stinging, could not tolerate", 400), ("Bimatoprost 0.01%", "OD", "dark lids", 700), ("Pilocarpine", "OU", "headaches", 600)])
# H: diabetic DME OS getting Eylea; phakic both; OD NPDR; PRP none
H = P(visits=[(42, "Lens OU 1+ nuclear sclerosis. Macula OD few microaneurysms. Macula OS cystoid edema, hard exudates. Optic nerve OU 0.3. Periphery OU attached. Assessment: moderate nonproliferative diabetic retinopathy with macular edema OS, moderate nonproliferative diabetic retinopathy without macular edema OD. Plan: Eylea OS today.", 17, 16)],
 given=[T("67028", "OS", 42, "aflibercept (Eylea)"), T("67028", "OS", 77, "aflibercept (Eylea)"), T("67028", "OS", 112, "bevacizumab (Avastin)")],
 problems=[("E11.3312", "Type 2 diabetes with moderate NPDR with macular edema, left eye", "OS", 300), ("E11.3391", "Type 2 diabetes with moderate NPDR without macular edema, right eye", "OD", 300), ("N18.6", "End stage renal disease", "NA", 300)],
 allergies=[("Penicillin", "anaphylaxis"), ("Lisinopril", "cough")],
 stopped=[("Ketorolac 0.5%", "OS", "burning", 60)])
# I: uveitis OS w steroid response, HSV keratitis OD past
I_ = P(visits=[(14, "Cornea OD old stromal scar. Cornea OS keratic precipitates. Anterior chamber OS 3+ cell. Anterior chamber OD deep and quiet. Lens OU clear. Iris OS posterior synechiae. Assessment: anterior uveitis OS. Plan: prednisolone every two hours left eye.", 12, 27)],
 given=[], problems=[("H20.012", "Primary iridocyclitis, left eye", "OS", 14), ("B00.52", "Herpes simplex keratitis", "OD", 900)],
 allergies=[("Ibuprofen", "swelling"), ("Peanuts", None)], meds=[("Prednisolone acetate 1%", "OS", "every 2 hours"), ("Cyclopentolate 1%", "OS", "twice a day")],
 stopped=[("Difluprednate 0.05%", "OS", "pressure spike to 38", 500), ("Atropine 1%", "OS", "confusion", 500)], born=dt.date(1988, 2, 2))
# J: child, amblyopia OD, esotropia, no allergies
J = P(visits=[(120, "Lens OU clear. Optic nerve OU 0.2. Macula OU normal. Assessment: amblyopia OD. Accommodative esotropia. Plan: patch left eye two hours a day.", None, None)],
 problems=[("H53.021", "Refractive amblyopia, right eye", "OD", 120)], allergies=[("Amoxicillin", "rash")], born=dt.date(2020, 3, 1))
# K: prosthesis OS, RD repair OD silicone oil, both history; NVG
K = P(visits=[(70, "Lens OD PCIOL centered. Vitreous OD silicone oil. Periphery OD attached 360 with laser scars. Lids OS prosthesis in place, good fit. Assessment: history of retinal detachment OD. Prosthetic eye OS.", 19, None)],
 given=[T("67108", "OD", 400, name="Retinal detachment repair with vitrectomy"), T("66984", "OD", 410), T("65105", "OS", 4000, name="Enucleation"), T("67028", "OD", 380, "triamcinolone")],
 problems=[("Z97.0", "Presence of artificial eye", "OS", 4000), ("Z90.01", "Acquired absence of eye", "OS", 4000)], allergies=[("Neomycin", "lid swelling"), ("Codeine", "vomiting")],
 stopped=[("Timolol 0.5%", "OD", "slow heart rate", 300)])
# L: plastics/cornea: Fuchs, DMEK OS, dry eye, ptosis OS, BCC OD; anticoag
L = P(visits=[(180, "Cornea OD 2+ guttata. Cornea OS DMEK graft clear and attached. Lens OU PCIOL centered. Lids OS ptosis. Lids OD pearly lesion lower lid. Macula OU flat. Optic nerve OD 0.3. Optic nerve OS 0.35. Assessment: Fuchs dystrophy OU. Ptosis OS.", 15, 18)],
 given=[T("65756", "OS", 400, name="Endothelial keratoplasty"), T("66984", "OD", 600), T("66984", "OS", 610), T("66821", "OS", 200)],
 problems=[("H18.513", "Fuchs dystrophy", "OU", 600), ("H02.402", "Ptosis, left", "OS", 180)], allergies=[("Tetracycline", "sun rash"), ("Adhesive tape", "rash"), ("Moxifloxacin", "itching")],
 meds=[("Prednisolone acetate 1%", "OS", "once a day")], stopped=[("Cyclosporine 0.05%", "OU", "stinging", 250), ("Lifitegrast 5%", "OU", "bad taste, cost", 200)])
# M: wet AMD OS on Vabysmo, geographic atrophy OD, phakic OU; N: BRVO OD, ERM + laser retinopexy OS, IOL OS; post-op OS cataract 10 d = O
M = P(visits=[(63, "Lens OU 2+ nuclear sclerosis. Macula OD geographic atrophy, drusen. Macula OS drusen, small subretinal fluid. Vitreous OD PVD. Vitreous OS clear. Optic nerve OU 0.4. Assessment: wet AMD OS. Dry AMD OD. Plan: Vabysmo OS today, return in nine weeks.", 13, 15)],
 given=[T("67028", "OS", d, "faricimab (Vabysmo)") for d in (63, 126)]+[T("67028", "OS", d, "bevacizumab (Avastin)") for d in (160, 190, 220)],
 problems=[("H35.3221", "Exudative AMD, left eye, active CNV", "OS", 220), ("H35.3113", "Nonexudative AMD, right eye, advanced atrophic", "OD", 220), ("I48.91", "Atrial fibrillation", "NA", 220)],
 allergies=[("Fluorescein", "nausea"), ("Shellfish", "hives")], stopped=[("Dorzolamide-timolol", "OS", "dizziness", 120)])
N = P(visits=[(100, "Lens OD 1+ nuclear sclerosis, 2+ cortical. Lens OS PCIOL centered, open capsule. Macula OD cystoid edema with hemorrhage. Macula OS epiretinal membrane. Periphery OS laser scars. Periphery OD attached. Optic nerve OD 0.5. Optic nerve OS 0.45. Assessment: branch retinal vein occlusion OD with macular edema. Epiretinal membrane OS. Plan: Eylea OD.", 16, 16, "Return visit is in eight weeks, not six."),
 (160, "Assessment: branch retinal vein occlusion OD with macular edema.", 22, 20)],
 given=[T("67028", "OD", 100, "aflibercept (Eylea)"), T("67028", "OD", 160, "aflibercept (Eylea)"), T("67145", "OS", 1300), T("66984", "OS", 700), T("66821", "OS", 420)],
 problems=[("H34.8310", "Branch retinal vein occlusion, right eye, with macular edema", "OD", 160), ("H35.372", "Epiretinal membrane, left eye", "OS", 700), ("I10", "Hypertension", "NA", 700)],
 allergies=[("Aspirin", "hives")], stopped=[("Brinzolamide 1%", "OD", "blurry, did not help", 90)])
O = P(visits=[(10, "Lens OS PCIOL centered. Lens OD 2+ nuclear sclerosis. Cornea OS trace edema. Anterior chamber OS 1+ cell. Anterior chamber OD deep and quiet. Assessment: one day after cataract surgery OS. Plan: prednisolone and ofloxacin four times a day.", 16, 29),
 (45, "Lens OU 2+ nuclear sclerosis. Assessment: cataract OU.", 15, 16)],
 given=[T("66984", "OS", 11)], problems=[("H25.13", "Age-related nuclear cataract, bilateral", "OU", 45)], allergies=[],
 meds=[("Prednisolone acetate 1%", "OS", "four times a day"), ("Ofloxacin", "OS", "four times a day")], stopped=[("Ketorolac 0.5%", "OS", "corneal burning", 5)])
PATIENTS = {"A": A, "B": B, "C": C, "D": D, "E": E, "F": F, "G": G, "H": H, "I": I_, "J": J, "K": K, "L": L, "M": M, "N": N, "O": O}
# only while nothing more has been said: the next words ("Except penicillin.") take the line away again, before the page has shown it (it waits until nobody speaks)
A_MOMENT = {"No known allergies. Except penicillin and sulfa.", "No known drug allergies. Penicillin and sulfa only.", "No drug allergies. Oh, she is allergic to penicillin.", "No medication allergies. Shellfish gives her hives."}


@pytest.mark.parametrize("who", SAID["silent"])
def test_what_fits_the_chart_raises_nothing_while_it_is_said(who):
    for said in SAID["silent"][who]:
        text = f"Here for a check. {said} Lids normal OU."
        ends = [b for _, b in sr.sentences(text)]
        assert PATIENTS[who].as_it_grows(text, ends[-1:] if said in A_MOMENT else ends) == [], said


def test_ordinary_visits_raise_nothing_at_any_word():
    for who, text in SAID["visits"]:
        assert PATIENTS[who].as_it_grows(text, [i for i, c in enumerate(text) if c == " "] + [len(text)]) == [], text


@pytest.mark.parametrize("who", SAID["heard"])
def test_what_does_not_fit_is_named(who):
    for said, what in SAID["heard"].get(who, []):
        found = PATIENTS[who].hears(f"Here for a check. {said} Return in 4 months.")
        assert any(what.lower() in (x["about"] + x["file"]).lower() for x in found), (said, what, found)


def test_a_correction_takes_the_line_away():
    for who, text in SAID["corrections"]:
        assert PATIENTS[who].hears(f"Here for a check. {text} Lids normal OU.") == [], text


@pytest.mark.parametrize("who", list(PATIENTS)[6:])
def test_the_sentence_beside_a_remark_belongs_to_it(who):
    """Read with the sentence behind them. "Last pressure was 26 right eye." stands for a moment before "Before the tube was placed." comes; the page has it for no longer than that."""
    p = PATIENTS[who]
    for said in SAID["silent_2"].get(who, []) + SAID["silent_2"]["ANY"]:
        assert p.hears(f"Follow-up visit. {said} Pupils round.") == [], said
    for k, said, what in SAID["heard_2"]:
        if k == who:
            found = p.hears(f"Follow-up visit. {said} Pupils round. Return in 4 months.")
            assert any(what.lower() in (x["about"] + x["said"] + x["file"]).lower() for x in found), (said, what, found)
    for k, text in SAID["corrections_2"]:
        assert k != who or p.hears(f"Follow-up visit. {text} Pupils round. Return in 4 months.") == [], text
    for k, text in SAID["visits_2"]:
        assert k != who or p.as_it_grows(text, [i for i, c in enumerate(text) if c == " "] + [len(text)]) == [], text


@pytest.mark.parametrize("who", PATIENTS)
def test_a_third_reviewers_sentences(who):
    p = PATIENTS[who]
    for said in SAID["silent_3"].get(who, []) + [text for k, text in SAID["corrections_3"] if k == who]:
        assert p.hears(f"Follow-up visit. {said} Pupils round and reactive.") == [], said
    if who == "C":                                             # 5 weeks ago the right eye, 10 weeks ago the left one
        assert p.hears("Left eye vision blurry. Last injection was 5 weeks ago. Pupils round.") == [] != p.hears("Last injection left eye was 5 weeks ago. Pupils round.")
    if who == "D":
        assert p.hears("NKDA. Pupils equal, round and reactive to light.")[0]["about"] == "Allergies"
    if who == "G":
        assert [x["about"] for x in p.hears("Lens right eye 2 plus nuclear sclerosis. It is stable. Pupils round.")] == ["Right eye, lens"]


def test_an_unsigned_visit_in_between_holds_the_last_pressure_and_injection():
    p = PATIENTS["H"]
    assert p.hears("Last injection 12 weeks ago left eye. Pupils round.")
    chart = listen.Chart(p.chart.day, p.chart.allergies, {}, p.chart.given, p.chart.stopped, True)
    assert listen.claims("Last injection 12 weeks ago left eye. Last pressure 30 left eye.", chart) == []


def test_other_charts():
    assert P(allergies=[("Latex", "hives"), ("Peanuts", None)]).hears("NKDA. No medication allergies.") == []                  # no drug among them
    assert P(allergies=[("Penicillin", None)]).hears("No food allergies.") == []
    again = P(meds=[("Brimonidine 0.2%", "OU", "twice a day")], stopped=[("Brimonidine 0.2%", "OU", "redness and itching", 300)])
    assert again.hears("Plan: continue brimonidine twice a day both eyes. Return in 4 months.") == []                            # the patient takes it again
    worked = P(stopped=[("Prednisolone acetate 1%", "OD", "redness gone, course finished", 200), ("Moxifloxacin", "OS", "infection cleared, no more pain", 200)])
    assert worked.hears("Plan: start prednisolone acetate four times a day right eye. Start moxifloxacin four times a day left eye.") == []
    eyes = "Lens OU clear. Assessment: dry eye OU."
    assert P(visits=[(30, eyes, None, 16), (400, eyes, 24, 22)]).hears("Last pressure was 30 right eye.") == []                  # the last visit has none for this eye: an older one is not "the last"
    assert P(visits=[(30, eyes, 18, 18, "Pressure right eye was 12."), (400, eyes, 30, 12)]).hears("Last pressure was 12 right eye.") == []
    fixed = P(visits=[(60, "Assessment: wet AMD OD.", 15, 15, "Correction: the wet AMD is in the left eye, not the right.")])
    assert fixed.hears("Assessment: wet AMD OS. Plan: observe.") == []


def test_a_put_away_drug_line_stays_away_while_its_name_grows():
    a = PATIENTS["B"].hears("Plan: start timolol twice a day right eye. ")
    b = PATIENTS["B"].hears("Plan: start timolol 0.5% twice a day right eye. ")
    assert a and [x["id"] for x in a] == [x["id"] for x in b]
