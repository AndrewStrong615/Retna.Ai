"""A dictated drug whose name is on no list (a new brand, a misheard name, no name at all): it is asked about, with the form to write the prescription, and never filed or offered as a line one press files."""
import time

import pytest

from app import cds, own_words, review_protocol, scribe

NAMES = ["Flubbox", "Zerbitra", "Similasan", "Polly sporin", "Latin operas", "Earthermice", "Bausch Soothing"]
WAYS = ["Start {} twice a day right eye", "{} twice a day right eye", "Switch to {} twice a day right eye", "Trial of {} twice a day right eye", "We will put her on {} twice a day right eye",
        "I would like him to take {} in the right eye twice daily", "{} right eye BID for two weeks", "Change timolol to {} twice a day right eye", "{} samples given, one drop twice a day right eye",
        "Warm compresses, {} twice a day right eye", "{} ointment at bedtime left eye", "Moxifloxacin every hour right eye, {} at bedtime right eye", "{} 0.5% q12h OD", "Continue {} once a day both eyes", "{} drops both eyes"]


def judged(plan, before="Assessment: dry eye both eyes.", every=False):
    text = f"{before} Plan: {plan}. Return in 6 weeks."
    d = scribe.structure(text, {})
    rv = review_protocol.evaluate(encounter_id="e", source_version=1, working_revision=None, ai=d, masked=text, on_file={}, findings=d.findings, billing=d.billing, orders=d.orders,
                                  medications=d.medications, follow_up=d.follow_up, stops=[], acks=[])
    return d, [i for i in rv["open"] if every or (i["field"] or "").startswith("medications")], own_words.not_prescribed(d.findings.plan_text or text, d.medications, [])


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("name", NAMES)
def test_a_name_on_no_list_is_asked_about_with_a_form(name, way):
    plan = way.format(name)
    d, asked, _ = judged(plan[0].upper() + plan[1:])
    mine = [i for i in asked if any(name.lower() in x["name"].lower() for x in i.get("write") or [])]
    assert not any(name.lower() in m.name.lower() for m in d.medications)
    assert len(mine) == 1 and not any(name.split()[-1].lower() in str(i.get("rx")).lower() for i in asked), asked


@pytest.mark.parametrize("plan", ["Try Flubbox right eye", "Restart Flubbox in the right eye", "Prescribed Flubbox for the right eye", "Get Flubbox over the counter, one drop daily right eye", "Flubbox one tablet by mouth daily",
                                  "Flubbox and Zorbix four times a day both eyes", "Cycle penalty twice a day left eye", "Restart Alrex in the right eye", "Sample of Rocklatan at bedtime both eyes", "Lastacaft daily both eyes",
                                  "Pred Mild four times a day right eye", "Ibuprofen 600 mg three times a day", "Omeprazole 20 mg daily"])
def test_other_ways_to_say_it(plan):
    assert judged(plan)[1], plan


@pytest.mark.parametrize("plan, name, eye, sig", [
    ("Antibiotic drops four times a day right eye", "antibiotic drops", "OD", "four times a day"), ("Drops twice a day right eye", "drops", "OD", "twice a day"),
    ("Put her on a steroid ointment at bedtime left eye", "steroid ointment", "OS", "at bedtime")])
def test_a_drug_nobody_named(plan, name, eye, sig):
    [item] = judged(plan)[1]
    [form] = item["write"]
    assert (form["name"], form["eye"], form["sig"]) == (name, eye, sig) and not item.get("rx")


@pytest.mark.parametrize("plan", ["Continue her drops twice a day", "Same drops twice a day", "Drops as before, twice a day", "Moxifloxacin every hour right eye. Use the drops every hour", "Wait five minutes between drops"])
def test_drops_that_are_known_are_not_asked_about_again(plan):
    assert not [i for i in judged(plan)[1] if "drops" in i["field"]]


@pytest.mark.parametrize("other", ["Polysporin", "Flubbox"])
def test_the_drug_beside_it_keeps_its_directions(other):
    _, asked, lines = judged(f"Moxifloxacin every hour right eye. {other} ointment at bedtime right eye")
    assert len(asked) == 2 and [(x["name"].lower(), x["eye"], x["sig"]) for x in lines] == [("moxifloxacin", "OD", "every hour"), (f"{other.lower()} ointment", "OD", "at bedtime")]


@pytest.mark.parametrize("plan", [
    "Warm compresses twice a day, lid scrubs at bedtime, shield at night right eye", "Lidscrubs twice daily", "Eyelid hygiene twice a day. Humidifier at night. Fish twice a week", "Amsler grid weekly each eye. Sunglasses outside every day",
    "Eye patch two hours a day right eye", "Clean lids with baby shampoo twice a day both eyes", "Check blood sugar every morning. Blood pressure daily", "CPAP every night. Elevate head of bed at night", "Drink water. Blink more",
    "Cold compress four times a day right eye. Ice pack every hour today", "Tea tree wipes at bedtime both eyes", "Moisture goggles at night both eyes", "Digital massage of the bleb twice a day left eye", "Face down positioning 50 minutes every hour",
    "OcuSoft wipes twice a day both eyes. Bruder mask at bedtime both eyes", "Tape right eyelid shut at bedtime", "Home tonometry four times a day both eyes", "Neti pot daily. Walk every day", "Tylenol as needed for pain. Ibuprofen as needed",
    "Hair dryer in the morning", "Use a pill box and phone reminders for the drops", "Trouble at night both eyes, early cataract"])
def test_advice_and_talk_stay_silent(plan):
    _, asked, lines = judged(plan)
    assert not asked and not lines


@pytest.mark.parametrize("before", ["Posterior capsule opacification right eye.", "Cornea OS infiltrate.", "Lids crusted shut in the morning both eyes.", "Haloes at night both eyes.", "Gas bubble 30 percent right eye.", "Drops hurt."])
def test_findings_are_no_drugs(before):
    assert own_words.drugs_said(before) == ()


def test_it_is_one_line_in_the_signing_window_and_says_it_was_not_checked():
    _, _, [line] = judged("Start Flubbox twice a day right eye")
    assert (line["name"], line["eye"], line["sig"]) == ("flubbox", "OD", "twice a day")
    assert any("Not checked" in a["message"] for a in cds.alerts([], [], [{"name": "flubbox", "eye": "OD", "sig": "twice a day"}]))


def test_every_name_of_the_drug_check_is_known_when_it_is_dictated():
    from app import drug_labels
    rows = [[x.strip() for x in ",".join(row.split("|")[:2]).split(",")] for row in drug_labels.DRUGS.strip().splitlines()]
    unknown = [x for names in rows if "implant" not in names[0] and not own_words._HERE & set(names[0].split()) for x in names if not own_words._drugs(x) and len(x) > 3 and not own_words._HERE & set(x.split())]
    assert set(unknown) <= {"clear eyes", "gent", "mino", "bleph"}, unknown      # ordinary words, and a sound that is too short


def test_the_list_of_ordinary_words_holds_no_drug():
    assert not [w for w in own_words._common() if own_words._drugs(w)]


def test_iv_treatment_is_a_task_and_no_prescription():
    assert not judged("IV methylprednisolone 1 gram daily for three days")[1]


# What the first reviewer found, 2026-12-24.
def test_the_strength_of_the_next_drug_is_not_this_ones_directions():
    lines = {x["name"].lower(): x["sig"] for i in judged("Moxifloxacin and Tavnelo 1% twice a day left eye")[1] for x in i.get("write") or []}
    assert lines == {"moxifloxacin": "", "tavnelo 1%": "twice a day"}
    lines = {x["name"].lower(): x["sig"] for i in judged("Moxifloxacin left eye, Tavnelo both eyes twice a day")[1] for x in i.get("write") or []}
    assert lines["moxifloxacin"] == "left eye"


@pytest.mark.parametrize("said, fields", [
    ("Acetazolamide 250 mg and Tavnelo 40 mg daily.", {"acetazolamide", "tavnelo"}),
    ("Acetazolamide with ibuprofen 400 mg twice a day.", {"acetazolamide", "ibuprofen"}),
    ("Loteprednol and tobramycin four times a day right eye.", {"loteprednol", "tobramycin"}),       # two bottles, or one that holds both: both are asked about
    ("Refresh four times a day and Lacri-Lube at bedtime both eyes.", {"artificial tears", "lubricating ointment"}),
    ("Lumify once a day both eyes. Brimonidine twice a day both eyes.", {"lumify", "brimonidine"}),
    ("Systane Ultra four times a day both eyes.", {"artificial tears"}),
    ("Naphcon-A twice a day both eyes.", {"naphazoline"}),
    ("Treat with Flubbox right eye.", {"flubbox"}),
    ("Stop Zorbix, start Tavnelo twice a day right eye.", {"tavnelo"}),
    ("She is allergic to codeine and aspirin, use Tylenol 500 mg twice a day.", {"tylenol"}),
])
def test_every_drug_has_its_own_question(said, fields):
    assert {i["field"][12:-1] for i in judged(said.rstrip("."))[1]} == fields


@pytest.mark.parametrize("said", ["Discontinue Tavnelo twice a day right eye.", "Bleph both eyes.", "Cold compresses to soothe the eyes twice a day.", "Yoga twice a week.", "Green tea every morning.",
                                  "Dermatology manages her Soolantra every night."])
def test_no_drug_to_prescribe(said):
    assert not judged(said.rstrip("."))[1]


def test_a_long_dictation_of_unknown_names_stays_quick():
    said = ". ".join(f"Start zorb{a}{b}ix twice a day right eye" for a in "aeiou" for b in "bdgklmnprt")
    begun = time.perf_counter()
    judged(said)
    assert time.perf_counter() - begun < 3


# What the second reviewer found, 2026-12-24.
@pytest.mark.parametrize("plan", ["Transfer to Johns Hopkins in the morning", "Send to Cincinnati Eye in the morning", "Admit to Rasheed in the morning", "Call Labcorp in the morning"])
def test_a_place_is_no_drug_and_the_task_is_still_asked_about(plan):
    fields = [i["field"] for i in judged(plan, before="Assessment: retinal detachment.", every=True)[1]]
    assert "plan[tasks]" in fields and not any(str(f).startswith("medications") for f in fields)


def test_a_name_taken_for_a_drug_does_not_answer_for_a_referral():
    from app import plan_lines
    text = "Assessment: ulcer. Plan: Send to Zorbix tonight."
    d = scribe.structure(text, {})
    asked = [("uncertain", "medications[zorbix]", 'Zorbix: a medication was dictated ("Send to Zorbix tonight.") but is not in the draft')]
    assert plan_lines.lines(text, d.findings.plan_text, d.findings.plan_text, [], d.billing, asked) == ["Send to Zorbix tonight"]


@pytest.mark.parametrize("plan, names", [
    ("Dorzolamide hydrochloride twice a day both eyes", ["dorzolamide"]), ("Timolol gel-forming solution every morning both eyes", ["timolol"]), ("Refresh Optive four times a day both eyes", ["artificial tears"]),
    ("Zelotan 4x daily OD", ["zelotan"]), ("Zelotan Q12H OU", ["zelotan"]), ("Zelotan 1gtt OU BID", ["zelotan"]), ("Zelotan 1 drop OU qam", ["zelotan"]), ("Zelotan ung OS qhs", ["zelotan"]),
    ("Zelotan both eyes every other day", ["zelotan"]), ("Zelotan QOD OU", ["zelotan"]), ("Tears QID OU", ["tears"]), ("PF tears QID OU", ["artificial tears"]), ("PF QID OD", ["pf"]),
    ("Prolensa qd OD, PF QID OD", ["bromfenac", "pf"]), ("Zelotan/Kormadex BID OU", ["zelotan", "kormadex"]), ("Zelotan + Kormadex BID OU", ["zelotan", "kormadex"]),
    ("Suspend Zelotan twice a day both eyes", []), ("Consider Zelotan twice a day both eyes", []), ("She no longer uses Zelotan twice a day", [])])
def test_shorthand_salts_and_what_is_not_to_be_used(plan, names):
    _, asked, listed = judged(plan)
    assert sorted(i["field"][12:-1] for i in asked) == sorted(names)
    assert names or not listed


def test_no_eye_for_a_tablet_beside_a_drop():
    _, asked, listed = judged("Valacyclovir and Zylet three times a day left eye")
    [tablet] = [i for i in asked if i["field"] == "medications[valacyclovir]"]
    assert not tablet.get("rx") and tablet["write"][0]["eye"] == "NA"
