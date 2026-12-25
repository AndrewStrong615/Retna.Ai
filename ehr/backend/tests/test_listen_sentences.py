"""1,000 sentences, visits and corrections a reviewer wrote to break the first version of app/listen.py, read against six invented charts. The first version spoke up at 156 of the 768 sentences that say nothing new.
Before a rule there gets looser, these must still be left alone; new sentences go into listen_sentences.json."""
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
PATIENTS = {"A": A, "B": B, "C": C, "D": D, "E": E, "F": F}
# only while nothing more has been said: the next words ("Except penicillin.") take the line away again, before the page has shown it (it waits until nobody speaks)
A_MOMENT = {"No known allergies. Except penicillin and sulfa.", "No known drug allergies. Penicillin and sulfa only.", "No drug allergies. Oh, she is allergic to penicillin.", "No medication allergies. Shellfish gives her hives."}


@pytest.mark.parametrize("who", PATIENTS)
def test_what_fits_the_chart_raises_nothing_while_it_is_said(who):
    for said in SAID["silent"][who]:
        text = f"Here for a check. {said} Lids normal OU."
        ends = [b for _, b in sr.sentences(text)]
        assert PATIENTS[who].as_it_grows(text, ends[-1:] if said in A_MOMENT else ends) == [], said


def test_ordinary_visits_raise_nothing_at_any_word():
    for who, text in SAID["visits"]:
        assert PATIENTS[who].as_it_grows(text, [i for i, c in enumerate(text) if c == " "] + [len(text)]) == [], text


@pytest.mark.parametrize("who", PATIENTS)
def test_what_does_not_fit_is_named(who):
    for said, what in SAID["heard"].get(who, []):
        found = PATIENTS[who].hears(f"Here for a check. {said} Return in 4 months.")
        assert any(what.lower() in (x["about"] + x["file"]).lower() for x in found), (said, what, found)


def test_a_correction_takes_the_line_away():
    for who, text in SAID["corrections"]:
        assert PATIENTS[who].hears(f"Here for a check. {text} Lids normal OU.") == [], text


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
