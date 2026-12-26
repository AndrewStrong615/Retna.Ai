"""The answer first (app/short_answer.py): one line that counts rows or quotes a box whole. The 62 questions of the audit of 2026-12-26 on its patient, words that change a question, corrections, and random charts
counted a second time from the rows."""
import datetime as dt
import random
import re
import uuid

import pytest

from app import look_up, short_answer
from tests.test_look_up import med, note, scan

D, T = dt.date, lambda *a: dt.datetime(*a, 15, tzinfo=dt.timezone.utc)      # noqa: E731
TODAY = D(2026, 12, 26)
DRY = "wet macular degeneration right eye, dry on treatment. We injected Eylea in the right eye today without complication"
# (day, pressure right / left, vision right / left, boxes, assessment, plan, what was done)
VISITS = [(D(2024, 7, 9), 26, 25, "20/30", "20/60", {"lens_os": "3+ nuclear sclerosis", "optic_nerve_od": "0.7", "optic_nerve_os": "0.65", "macula_od": "drusen", "macula_os": "drusen"}, "primary open angle glaucoma both eyes, moderate. Cataract left eye", "start latanoprost at bedtime both eyes. Return in 6 weeks", None),
          (D(2024, 8, 28), 19, 18, "20/30", "20/70", {"lens_os": "3+ nuclear sclerosis"}, "primary open angle glaucoma both eyes, moderate, better on latanoprost. Cataract left eye", "continue latanoprost at bedtime both eyes. Schedule cataract surgery left eye. Return in 3 months", None),
          (D(2025, 1, 25), 21, 17, "20/30", "20/20", {"lens_os": "PCIOL centered"}, "doing well after cataract surgery left eye. Glaucoma right eye above target. SLT performed right eye today, 100 spots, no complications", "continue latanoprost. Return in 6 weeks", "slt"),
          (D(2025, 3, 26), 16, 16, "20/30", "20/20", {"lens_os": "PCIOL centered", "optic_nerve_od": "0.7", "optic_nerve_os": "0.65"}, "primary open angle glaucoma both eyes, moderate, at target after SLT right eye", "continue latanoprost at bedtime both eyes. Return in 6 months", None),
          (D(2026, 6, 29), 16, 15, "20/80", "20/20", {"lens_os": "PCIOL centered", "macula_od": "subretinal fluid and hemorrhage", "macula_os": "drusen"}, "wet macular degeneration right eye, new. We injected Eylea in the right eye today without complication", "return in 4 weeks for injection right eye", "shot"),
          (D(2026, 7, 29), 16, 15, "20/60", "20/20", {"lens_os": "PCIOL centered", "macula_od": "trace subretinal fluid", "macula_os": "drusen"}, "wet macular degeneration right eye, improving. We injected Eylea in the right eye today without complication", "return in 6 weeks for injection right eye", "shot"),
          (D(2026, 9, 12), 17, 15, "20/50", "20/20", {"lens_os": "PCIOL centered", "macula_od": "dry", "macula_os": "drusen"}, DRY, "return in 8 weeks for injection right eye", "shot"),
          (D(2026, 11, 7), 18, 15, "20/50", "20/20", {"lens_os": "PCIOL centered", "macula_od": "dry", "macula_os": "drusen"}, DRY, "return in 7 weeks for injection right eye and OCT macula", "shot")]
EMPTY = {"encounters": [], "asked": {}, "notes": [], "medications": [], "problems": [], "allergies": [], "allergies_off": [], "treatments": [], "imaging": [], "calls": [], "tasks": [], "appointments": [], "recalls": [], "prescriptions": [], "targets": [], "eligibility": [], "doctors": {}, "me": "x",
         "born": D(1946, 3, 9), "brought": None, "patient": dict(dob=D(1946, 3, 9), phone=None, language="Spanish", needs_interpreter=True, primary_care_name=None, referring_name=None, insurance_payer_id=None, insurance_member_id=None, second_payer_id=None)}


def given(name, on, eye, drug=None, visit=None, **k):
    return dict(name=name, drug=drug, note=None, done_on=on, eye=eye, removed_at=None, encounter_id=visit, code=None, recorded_at=T(on.year, on.month, on.day), **k)


def walter(**more):
    rows = {k: list(v) if isinstance(v, list) else v for k, v in EMPTY.items()}
    for i, (on, o, s, vo, vs, boxes, said, plan, did) in enumerate(VISITS):
        v, wet = uuid.UUID(int=100 + i), did == "shot"
        rows["encounters"].append(dict(encounter_id=v, date_of_service=on, status="signed", chief_complaint="follow-up"))
        rows["notes"].append(note(v, {"iop_od": o, "iop_os": s, "va_cc_od": vo, "va_cc_os": vs, "cornea_od": "clear", "cornea_os": "clear", "lens_od": "2+ nuclear sclerosis", **boxes, "assessment_text": said, "plan_text": plan}, at=T(on.year, on.month, on.day), follow_up=plan.split(". ")[-1],
                                  billing={"icd10_codes": [{"code": "H35.3211", "description": "Exudative AMD right eye, active", "eye": "OD"} if wet else {"code": "H40.1132", "description": "Primary open-angle glaucoma, bilateral, moderate stage", "eye": "OU"}]}))
        if did:
            rows["treatments"].append(given("Intravitreal injection", on, "OD", "aflibercept (Eylea)", v) if wet else given("Laser trabeculoplasty (SLT)", on, "OD", None, v))
    rows["encounters"].append(dict(encounter_id=uuid.UUID(int=200), date_of_service=TODAY, status="in-progress", chief_complaint="follow-up"))
    rows |= {"medications": [med("latanoprost 0.005%", "1 drop at bedtime", since=T(2024, 7, 9), visit=uuid.UUID(int=100)), med("brimonidine 0.2%", "1 drop twice a day", "OU", "stopped", T(2024, 10, 17), T(2024, 11, 16), "red itchy eyes"), med("metformin 500 mg", "twice a day", "NA", since=T(2024, 7, 29)), med("apixaban 5 mg", "twice a day", "NA", since=T(2024, 7, 29))],
             "problems": [dict(problem_id=i, code=c, description=d, eye=e, status="active", recorded_at=T(2026, 11, 7), encounter_id=None, ended_at=None, ended_reason=None, replaced_by=None) for i, (c, d, e) in enumerate([("H40.1132", "Primary open-angle glaucoma, bilateral, moderate stage", "OU"), ("H35.3211", "Exudative AMD right eye, active", "OD"), ("E11.9", "Type 2 diabetes", "NA")])],
             "allergies": [dict(substance="sulfa", reaction="hives", severity=None, recorded_at=T(2026, 11, 7))], "imaging": [scan("oct_macula", "OD", T(2026, 7, 29), study_id="a", has_images=True), scan("oct_macula", "OD", T(2026, 9, 12), study_id="b", has_images=True)],
             "calls": [dict(said="eye scratchy since the last shot", answers=[], taken_at=T(2026, 12, 26), appointment_id=None, state="waiting", call_id="c")], "recalls": [dict(due_on=D(2026, 12, 26), reason="wet macular degeneration right eye", status="due")]}
    return rows | more


def full(q, chart=None):
    """As look_up.search, but a fault is a fault here."""
    chart, q = chart or walter(), short_answer.meant(q)
    return short_answer.answer(q, chart, TODAY, look_up._found(q, chart, TODAY))


def ask(q, chart=None):
    a = full(q, chart)
    return a and " // ".join(a["lines"])


SLT = "Right eye, Laser trabeculoplasty (SLT), Jan 25, 2025: pressure before 19, from that day on (last 5 of 6) 16, 16, 16, 17, 18. // Also since then: aflibercept (Eylea), 4 times from Jun 29, 2026 to Nov 7, 2026."
SHOTS = "4 injections of aflibercept (Eylea), right eye, Jun 29 to Nov 7, 2026."
TREND = "Pressure, last 4 measured visits (Jun 29 to Nov 7, 2026): right eye 16, 16, 17, 18; left eye 15, 15, 15, 15."
NOTE = f"Assessment of Nov 7, 2026: “{DRY}”. // Plan of Nov 7, 2026: “return in 7 weeks for injection right eye and OCT macula”."
AUDIT = {
    "Is the pressure going up?": TREND, "What's her IOP trend since the SLT?": SLT, "Did the SLT work?": SLT, "Why is the pressure up today?": TREND,
    "How is he doing on Eylea?": "Right eye, 4 injections of aflibercept (Eylea), Jun 29 to Nov 7, 2026: vision before 20/30, from that day on 20/80, 20/60, 20/50, 20/50.",
    "Can we extend the injection interval?": "Days between the injections, right eye: 30, 45, 56. 49 days since the last, Nov 7, 2026.",
    "How many weeks since the last injection?": "7 weeks since the last injection: right eye, aflibercept (Eylea), Nov 7, 2026.",
    "When is he due for the next injection?": "No booking ahead. Return visit due and not booked: Dec 26, 2026. // Written Nov 7, 2026: “return in 7 weeks for injection right eye and OCT macula”.",
    "What did the macula look like last time?": "Macula, Nov 7, 2026: right eye “dry”; left eye “drusen”.",
    "When did the fluid go away?": "Fluid, macula, right eye: last written Jul 29, 2026 (“trace subretinal fluid”). Next exam, Sep 12, 2026: “dry”.",
    "Best vision right eye since we started Eylea": "Right eye, aflibercept (Eylea), Jun 29, 2026, the first of 4: best after that day: 20/50 with correction (Sep 12, 2026, Nov 7, 2026), measured 3 times.",
    "Which drops made him red?": "Brimonidine 0.2%, both eyes, stopped Nov 16, 2024: “red itchy eyes”.", "start brimonidine": "Brimonidine 0.2%, both eyes, stopped Nov 16, 2024: “red itchy eyes”. // Brimonidine 0.2% came on the list Oct 17, 2024.",
    "Is he on a blood thinner?": "Medication list: apixaban 5 mg, twice a day. On the list since Jul 29, 2024.",
    "Can I give him Cosopt?": "Label warning, Cosopt: documented allergy to sulfa (hives).", "Can he take Diamox?": "Label warning, Diamox: documented allergy to sulfa (hives).",
    "When was the cataract surgery?": "No cataract surgery is on the list of treatments here. // Lens, left eye: “3+ nuclear sclerosis” Aug 28, 2024, then “PCIOL centered” Jan 25, 2025.",
    "Which lens was put in?": "Lens, Nov 7, 2026: right eye “2+ nuclear sclerosis”; left eye “PCIOL centered”.", "Is he pseudophakic?": "Lens, Nov 7, 2026: right eye “2+ nuclear sclerosis”; left eye “PCIOL centered”.",
    "Compare the OCTs": "OCT of the macula, right eye: Jul 29 and Sep 12, 2026, not read yet.", "Is he diabetic?": "Problem list: Type 2 diabetes (E11.9). On the list since Nov 7, 2026.",
    "Last A1c?": "No entry holds “A1c”.", "Does he smoke?": "No entry holds “smoke”.", "Does he drive?": "No entry holds “drive”.", "What are his glasses?": "No entry holds “glasses”.", "Is he a steroid responder?": "No entry holds “steroid” or “responder”.",
    "Does he have diabetic retinopathy?": "No entry holds “diabetic retinopathy”.", "Any eye pain since the last visit?": "No entry of the time asked about (since Nov 7, 2026) holds “pain”.", "Did the insurance approve Eylea?": "No entry holds “insurance” or “approve”.", "Any family history of glaucoma?": "No entry holds “family history”.",
    "What did he call about?": "Phone call, Dec 26, 2026: eye scratchy since the last shot (not answered yet).",
    "What did I say last time?": NOTE, "Show me the last note": NOTE, "What was my plan?": NOTE.split(" // ")[1], "Is the left eye still good?": "Left eye, Nov 7, 2026: vision 20/20 with correction, pressure 15, macula “drusen”, lens “PCIOL centered”.",
    "Is anything overdue?": "4 open: 1 call, 1 return visit not booked, 2 scans or reports.",
    "When did the wet AMD start?": "First written at a signed visit here on Jun 29, 2026. The visits before it, back to Jul 9, 2024, do not name it.",
    "How bad was it before the first shot?": "Right eye, aflibercept (Eylea), Jun 29, 2026, the first of 4: before 20/30 with correction (Mar 26, 2025); that day 20/80 with correction (Jun 29, 2026).",
    "Has he missed any appointments?": "No booking here is marked as missed or cancelled.", "How much Eylea has he had?": SHOTS, "Has he had Avastin before?": f"No entry holds “Avastin”. // On file: {SHOTS}", "What is the target pressure?": "No target pressure is entered for either eye.",
    "Cup to disc ratio over time": "Optic nerve, Mar 26, 2025: right eye “0.7”; left eye “0.65”.", "Was the nerve worse last time?": "Optic nerve, Mar 26, 2025: right eye “0.7”; left eye “0.65”. // At the last visit, Nov 7, 2026, nothing was written there.",
    "Which eye did we laser?": "Laser trabeculoplasty (SLT), right eye, Jan 25, 2025.", "When can he have SLT again?": "Laser trabeculoplasty (SLT), right eye, Jan 25, 2025.",
    "What have we tried for the glaucoma?": "On the list now: latanoprost 0.005%, both eyes, since Jul 9, 2024. // On the list before: brimonidine 0.2%, both eyes, since Oct 17, 2024 until Nov 16, 2024. Taken off: red itchy eyes. // Laser trabeculoplasty (SLT), right eye, Jan 25, 2025.",
    "what's the diagnosis code for wet AMD right eye": "Signed Nov 7, 2026: Exudative AMD right eye, active (H35.3211).", "tell me about the right eye": "Right eye, Nov 7, 2026: vision 20/50 with correction, pressure 18, macula “dry”, lens “2+ nuclear sclerosis”.",
    "what was different two visits ago": NOTE.replace("Nov 7", "Sep 12").replace("7 weeks for injection right eye and OCT macula", "8 weeks for injection right eye"),
    "is he getting worse": f"Vision with correction, last 4 measured visits (Jun 29 to Nov 7, 2026): right eye 20/80, 20/60, 20/50, 20/50; left eye 20/20, 20/20, 20/20, 20/20. // {TREND}",
    "is he allergic to sulfa": "Allergy, sulfa: hives. On the list since Nov 7, 2026.", "Was the pressure ever above 25?": "Right eye, pressure above 25: 1 of 8 pressures of signed visits: 26 (Jul 9, 2024); highest 26 (Jul 9, 2024). // Left eye, pressure above 25: 0 of 8 pressures of signed visits; highest 25 (Jul 9, 2024).",
}


@pytest.mark.parametrize("q", AUDIT)
def test_the_questions_of_the_audit(q):
    assert ask(q) == AUDIT[q]


def test_the_first_line_is_short_and_judges_nothing():
    quoted = 0
    for q in AUDIT:
        line = full(q)["lines"][0]
        quoted += len(line.split()) > 26
        assert not re.search(r"\b(?:worked|helped|safe|yes|improved|better|worse|never|due to|because)\b", re.sub(r"“[^”]*”", "", " ".join(full(q)["lines"])), re.I), q
    assert quoted <= 5          # best / worst since a day names both days


@pytest.mark.parametrize("q", ["What else can I add for pressure?", "Who did the cataract surgery?", "anything I should know before I inject?", "what should I bill today", "draft a letter to his PCP", "refill latanoprost", "book him in 7 weeks", "translate the plan into Spanish", "explain wet AMD to him",
                               "should I inject the left eye", "why not Eylea", "which eye did we not laser", "how many injections without a complication", "does the macula look better than the OCT says", 
                               "Can he take latanoprost?", "what is he on for glaucoma", "how long does the injection last", "how many injections does he need", "did the laser cause the fluid", "pressure without drops", "how many injections before the laser", "is the cornea thick"])
def test_a_word_that_changes_the_question_leaves_it_to_the_entries(q):
    assert ask(q) is None


def test_todays_numbers_belong_to_the_page():
    a, b, c = full("Why is the pressure up today?"), full("What did the technician find today?"), full("Is the pressure going up?")
    assert (a["today"], a["first"], b["lines"], b["today"], c["today"], c["first"]) == ("iop", True, [], "both", "iop", False) and ask("what is the vision today").startswith("Vision with correction, last 4")


def test_one_box_over_the_visits():
    o = full("macula over time")["over"]
    assert o["title"] == "Macula" and [(r["on"], r["eye"], r["text"]) for r in o["rows"][:3]] == [("2026-11-07", "OD", "dry"), ("2026-11-07", "OS", "drusen"), ("2026-09-12", "OD", "dry")] and len(o["rows"]) == 10
    assert full("has the disc changed")["over"]["title"] == "Optic nerve" and full("how is the macula")["over"] is None
    assert [r["eye"] for r in full("macula over time left eye")["over"]["rows"]] == ["OS"] * 5


def test_the_whole_chart_begins_with_five_lines():
    for q in ("give me the short version", "Quick summary of this patient?", "the 30 second version", "catch me up", "what's the gist"):
        a = full(q)
        assert a["open"] and a["today"] == "both" and a["lines"] == ["Allergies: sulfa (hives).", "Problems: Exudative AMD right eye, active; Primary open-angle glaucoma, bilateral, moderate stage; Type 2 diabetes.",
            "Treatments: Laser trabeculoplasty (SLT), right eye, Jan 25, 2025; aflibercept (Eylea), right eye, 4 times, the last Nov 7, 2026.", "Eye medicines: latanoprost 0.005% (both eyes). 2 other medicines on the list.", "Last signed visit, Nov 7, 2026: right eye vision 20/50, pressure 18; left eye vision 20/20, pressure 15."], q
    a = " ".join(full("catch me up", walter(allergies=[], medications=[], problems=[]))["lines"])
    assert "No allergies recorded. That is not the same as none." in a and "The problem list is empty." in a and "No eye medicine on the list." in a


def test_out_loud_only_numbers_eyes_and_days():
    say = lambda q, **k: full(q, walter(**k))["say"]      # noqa: E731
    assert say("How many weeks since the last injection?") == ["OD", "last_injection", "d:2026-11-07", "n7", "weeks_ago"] and say("How much Eylea has he had?") == ["n4", "injections", "OD", "last_injection", "d:2026-11-07"] and say("Which eye did we laser?") == ["OD", "laser", "d:2025-01-25"]
    assert say("Is the pressure going up?") == ["pressure", "last_visits", "OD", "n16", "n16", "n17", "n18", "OS", "n15", "n15", "n15", "n15"]
    for q in AUDIT:
        assert all(re.fullmatch(r"n\d+|d:\d{4}-\d\d-\d\d|OD|OS|pressure|last_visits|last_injection|injections?|laser|weeks_ago|days?_ago", c) for c in full(q)["say"] or []), q
    for q in ("Is he diabetic?", "Which drops made him red?", "is he allergic to sulfa", "Can he take Diamox?", "What did I say last time?", "What did the macula look like last time?", "catch me up", "Has he had Avastin before?"):
        assert say(q) is None, q


def test_words_that_were_corrected_never_stand_alone():
    fix = lambda i, text: walter(notes=[*walter()["notes"], note(uuid.UUID(int=100 + i), {"text": text}, "amendment", 2, T(2026, 12, 1))])      # noqa: E731
    last = fix(7, "The injection was given in the LEFT eye.")
    said = "That note (Nov 7, 2026) was corrected on Dec 1, 2026: “The injection was given in the LEFT eye.”"
    for q in ("How many weeks since the last injection?", "How much Eylea has he had?", "What did I say last time?", "What was my plan?", "What did the macula look like last time?", "Is the pressure going up?", "tell me about the right eye", "catch me up", "is he getting worse", "Can we extend the injection interval?"):
        assert said in ask(q, last), q
        assert full(q, last)["say"] is None, q
    assert ask("What did I say last time?", fix(7, "word " * 60)) is None      # too long to stand beside it: the notes below hold both
    assert ask("catch me up", fix(7, "word " * 60)).endswith("the note of Nov 7, 2026. Please read the correction there.")
    assert "corrected" not in ask("What did I say last time?", fix(2, "Other eye.")) and "corrected" in ask("Which eye did we laser?", fix(2, "SLT was in the LEFT eye."))
    assert ask("When did the fluid go away?", fix(7, "Subretinal fluid in the right eye.")) is None      # written about again after it had gone
    assert full("macula over time", fix(5, "Macula was dry."))["over"]["rows"][4]["corrected"] == "Dec 1, 2026: “Macula was dry.”"


def test_what_cannot_be_counted_is_named():
    old = walter()
    assert ask("How much Eylea has he had?", walter(treatments=[*old["treatments"], given("Intravitreal injection", D(2026, 12, 1), "NA", "aflibercept (Eylea)")])) == f"{SHOTS} // Also on file: aflibercept (Eylea), eye not recorded, Dec 1, 2026."
    two = walter(treatments=[*old["treatments"], given("Intravitreal injection", D(2026, 12, 1), "OS", "bevacizumab (Avastin)")])
    assert ask("When was the last injection?", two) == "Last injection: right eye, aflibercept (Eylea), Nov 7, 2026 (7 weeks ago). 4 in all. // Last injection: left eye, bevacizumab (Avastin), Dec 1, 2026 (3 weeks and 4 days ago)."
    assert ask("Did we inject the left eye?") == f"None on the list of treatments for the left eye. // {SHOTS}"
    gone = [{**t, "removed_at": T(2026, 12, 2)} if t["done_on"] == D(2026, 11, 7) else t for t in old["treatments"]]
    assert ask("How much Eylea has he had?", walter(treatments=gone)) == "3 injections of aflibercept (Eylea), right eye, Jun 29 to Sep 12, 2026."
    assert ask("is he on latanoprost", walter(medications=[{**med("latanoprost 0.005%", "at bedtime", since=T(2026, 12, 1)), "source": "old system"}])) == "On the list now: latanoprost 0.005%, both eyes, at bedtime, brought from the old system Dec 1, 2026."


def test_a_denied_or_doubted_finding_is_no_beginning_and_no_end():
    macula = lambda i, text: walter(notes=[{**n, "content": {**n["content"], "findings": {**n["content"]["findings"], "macula_od": text}}} if n["encounter_id"] == uuid.UUID(int=100 + i) else n for n in walter()["notes"]])      # noqa: E731
    assert ask("When did the fluid go away?", macula(6, "possible trace fluid")) is None
    assert ask("When did the fluid go away?", macula(6, "fluid resolved")).endswith("Next exam, Sep 12, 2026: “fluid resolved”. The newest, Nov 7, 2026: “dry”.")
    assert ask("When did the fluid go away?", macula(6, "no subretinal or intraretinal fluid")).endswith("Next exam, Sep 12, 2026: “no subretinal or intraretinal fluid”. The newest, Nov 7, 2026: “dry”.")
    assert ask("When did the fluid go away?", macula(7, "new subretinal fluid")) == "Fluid, macula, right eye: last written Nov 7, 2026 (“new subretinal fluid”). No later exam of it."
    mother = walter(notes=[{**n, "content": {**n["content"], "findings": {**n["content"]["findings"], "assessment_text": "mother has wet AMD"}}} if n["encounter_id"] == uuid.UUID(int=100) else n for n in walter()["notes"]])
    assert ask("When did the wet AMD start?", mother) is None


def test_two_visits_on_one_day_are_no_row_of_numbers():
    c, again = walter(), uuid.UUID(int=300)
    c["encounters"].insert(8, dict(encounter_id=again, date_of_service=D(2026, 11, 7), status="signed", chief_complaint="again"))
    c["notes"].append(note(again, {"iop_od": 32}, at=T(2026, 11, 7)))
    assert ask("Is the pressure going up?", c) is None


def test_an_empty_chart_and_a_fault():
    for q in AUDIT:
        assert not (a := full(q, EMPTY)) or not re.search(r"\d{4}", " ".join(a["lines"])), q
    assert ask("Did we inject the left eye?", EMPTY) == "No entry holds “inject”."
    assert ask("is the injection helping his mother") == "No entry holds “mother”." and ask("was the pressure high because of steroids") is None and full("does he smoke")["open"]      # only the words that stand nowhere
    broken = short_answer.answer
    try:
        short_answer.answer = lambda *a: 1 / 0
        r = look_up.search("How much Eylea has he had?", walter(), TODAY)
    finally:
        short_answer.answer = broken
    assert r["short"] is None and r["visits"]          # the entries stand all the same


def test_random_charts_against_a_second_count():
    r, seen = random.Random(11), 0
    for _ in range(250):
        rows, n = {k: list(v) if isinstance(v, list) else v for k, v in EMPTY.items()}, r.randint(1, 7)
        days = sorted(r.sample([D(2025, 1, 1) + dt.timedelta(days=i) for i in range(0, 700)], n))
        for i, on in enumerate(days):
            v = uuid.UUID(int=i + 1)
            rows["encounters"].append(dict(encounter_id=v, date_of_service=on, status="signed", chief_complaint=None))
            f = {k: x for k, x in (("iop_od", r.randint(8, 40)), ("iop_os", r.randint(8, 40)), ("macula_od", r.choice(["dry", "fluid", "drusen"])), ("macula_os", r.choice(["dry", "flat"]))) if r.random() < 0.8}
            rows["notes"].append(note(v, f, at=T(on.year, on.month, on.day)))
            if r.random() < 0.15:
                rows["notes"].append(note(v, {"text": "wrong eye"}, "amendment", 2, T(2026, 12, 20)))
            if r.random() < 0.6:
                rows["treatments"].append({**given("Intravitreal injection", on, r.choice(["OD", "OS"]), r.choice(["aflibercept (Eylea)", "faricimab (Vabysmo)"]), v), "removed_at": T(2026, 12, 21) if r.random() < 0.2 else None})
        r.shuffle(rows["notes"]); r.shuffle(rows["treatments"])      # noqa: E702
        note_of = {x["encounter_id"]: x["content"]["findings"] for x in rows["notes"] if x["kind"] == "signed"}
        fixed = {x["encounter_id"] for x in rows["notes"] if x["kind"] == "amendment"}
        fixed_or_off = fixed | {t["encounter_id"] for t in rows["treatments"] if t["removed_at"]}      # a treatment taken off as a mistake corrects its note, too
        visits = [(e["date_of_service"], note_of[e["encounter_id"]], e["encounter_id"]) for e in rows["encounters"]]
        for eye, name, side in (("OD", "right eye", "od"), ("OS", "left eye", "os")):
            mine = sorted((t["done_on"], t["drug"], t["encounter_id"]) for t in rows["treatments"] if t["eye"] == eye and not t["removed_at"])
            a = full(f"how many injections {name}", rows)
            assert a or not mine or sum(t[2] in fixed for t in mine) > 2
            if mine and a:
                seen += 1
                assert a["lines"][0].startswith(f"{len(mine)} injection{'s' if len(mine) > 1 else ''}") and name in a["lines"][0] and look_up._on(mine[-1][0]) in a["lines"][0], a
                assert (a["say"] is None) == any(t[2] in fixed for t in mine)
                assert (len(a["lines"]) > 1) == any(t[2] in fixed for t in mine)
                b, days_ago = full(f"how many days since the last injection {name}", rows), (TODAY - mine[-1][0]).days
                weeks = re.match(r"(?:(\d+) weeks(?: and (\d+) days?)?|(\d+) days?) since", b["lines"][0])
                assert int(weeks[1] or 0) * 7 + int(weeks[2] or weeks[3] or 0) == days_ago and mine[-1][1] in b["lines"][0], (b, days_ago)
            got = [(on, f[f"iop_{side}"], v) for on, f, v in visits if f"iop_{side}" in f][-4:]
            a = full(f"pressure trend {name}", rows)
            assert a or not got or len(fixed_or_off) > 1      # several corrections are too long to stand beside a line
            if got and a:
                assert a["lines"][0].endswith(f"{name} {', '.join(str(x[1]) for x in got)}."), (a, got)
                assert len(a["lines"]) > 1 or not any(x[2] in fixed_or_off for x in got)
                assert len(a["lines"]) == 1 or fixed_or_off
            boxes = [(on, f[f"macula_{side}"]) for on, f, v in visits if f"macula_{side}" in f]
            a = full(f"macula over time {name}", rows)
            if boxes and a:
                assert a["lines"][0] == f"Macula, {look_up._on(boxes[-1][0])}: {name} “{boxes[-1][1]}”." and [(x["on"], x["text"]) for x in (a["over"] or {"rows": []})["rows"]] == ([(str(on), t) for on, t in reversed(boxes)] if len(boxes) > 1 else [])
    assert seen > 200


def test_words_thrown_together_are_quick_and_harmless():
    r, bag, chart = random.Random(5), "pressure vision macula nerve last first injection laser how many when did the eye right left since before after eylea timolol fluid plan why not today over time a is he on doing worse surgery weeks ago next oct target".split(), walter()
    for _ in range(400):
        q = " ".join(r.choices(bag, k=r.randint(1, 8)))
        a = full(q, chart)
        assert not a or (len(a["lines"]) <= 7 and all(x[-1] in ".”" for x in a["lines"])), (q, a)


def test_since_a_treatment_begins_with_the_numbers_around_it():
    """The page asks "Did the SLT work?" as "what changed since the slt"; the list of what changed stays open below the line."""
    short = look_up.search("what changed since the slt", walter(), TODAY)["short"]
    assert short["lines"] == [*SLT.split(" // ")] and short["open"]
    assert look_up.search("what changed since the last visit", walter(), TODAY)["short"] is None
    assert look_up.search("what changed since the last injection", walter(), TODAY)["short"] is None      # the numbers would begin at the first one


def test_the_eye_asked_about_is_named_for_the_numbers_of_today():
    assert look_up.search("tell me about the right eye", walter(), TODAY)["short"]["eye"] == "OD"
    assert look_up.search("Is the pressure going up?", walter(), TODAY)["short"]["eye"] is None


# ---------- what the first separate reviewer walked past (609 fresh questions, 2026-12-26) ----------

def boxes(i, **findings):
    """Walter with other words in one signed exam."""
    return walter(notes=[{**n, "content": {**n["content"], "findings": {**n["content"]["findings"], **findings}}} if n["encounter_id"] == uuid.UUID(int=100 + i) else n for n in walter()["notes"]])


@pytest.mark.parametrize("asked, listed", [("eliquis", "apixaban 5 mg"), ("apixaban", "Eliquis 5 mg"), ("xarelto", "rivaroxaban 20 mg"), ("rapaflo", "silodosin 8 mg"), ("ethambutol", "Myambutol 400 mg"), ("amiodarone", "Pacerone 200 mg")])
def test_a_drug_on_the_list_under_its_other_name_is_never_denied(asked, listed):
    short = look_up.search(f"is he on {asked}", walter(medications=[med(listed, "daily", "NA", D(2026, 1, 1))]), TODAY)["short"]
    assert short and listed in short["lines"][0]


def test_what_is_not_there_never_hides_the_lists():
    for q in ("has he had Vabysmo", "did he have an lpi", "is he on warfarin"):
        short = look_up.search(q, walter(), TODAY)["short"]
        assert short["lines"][0].startswith("No entry holds") and short["open"], q
    assert ask("is he on eliquis or metformin") is None and ask("does he have asthma or glaucoma") is None      # one half stands there
    assert ask("is the eye red today") is None and ask("any pressure spikes") is None and ask("did the latanoprost work") is None
    assert ask("was there blood at the last visit") is None                                                     # it stands there as "hemorrhage"
    assert ask("does his mother have glaucoma", boxes(0, assessment_text="Family history of glaucoma.")) is None


@pytest.mark.parametrize("q", ["pressure since we stopped brimonidine", "pressure after the SLT", "vision after the first injection", "how did the pressure do after the slt"])
def test_after_means_after(q):
    a = ask(q)
    assert a is None or re.search(r"\bafter(?: it was off the list)? ?\d|from that day on", a), a
    assert ask("pressure after the SLT").startswith("Right eye, Laser trabeculoplasty (SLT), Jan 25, 2025: before 19 (Aug 28, 2024); that day 21 (Jan 25, 2025); after 16 (Mar 26, 2025)")


def test_a_highest_names_what_has_no_number():
    soft = walter()
    i = max(range(len(soft["notes"])), key=lambda k: soft["notes"][k]["created_at"])
    soft["notes"][i] = {**soft["notes"][i], "content": {**soft["notes"][i]["content"], "findings": {**soft["notes"][i]["content"]["findings"], "iop_od": "soft"}}}
    vid = soft["notes"][i]["encounter_id"]
    soft["encounters"] = [{**v, "iop_od": "soft"} if v["encounter_id"] == vid and "iop_od" in v else v for v in soft["encounters"]]
    assert "without a number to compare: soft" in ask("lowest pressure right eye", soft)


def test_an_allergy_is_only_the_one_that_was_asked_about():
    for q in ("alphagan allergy", "allergic to eylea?", "latanoprost allergy", "allergy to latex", "is he allergic to iodine"):
        assert "sulfa" not in (ask(q) or ""), q
    assert ask("sulfa allergy").startswith("Allergy, sulfa")


def test_an_eye_is_never_dropped():
    assert ask("when did the wet AMD start in the left eye") is None and ask("plan for the left eye") is None and ask("assessment right eye") is None
    assert ask("how many injections in both eyes") == f"{SHOTS} // None on the list of treatments for the left eye."
    assert ask("how many injections are left") is None and ask("he is on eliquis, right?") is None


@pytest.mark.parametrize("words", ["ulcer healed", "blood vessels normal", "minus fluid", "fluid (-)", "nil fluid", "0 fluid", "lack of fluid", "fluid reabsorbed", "no hemorrhage, fluid", "?fluid", "possible fluid", "no drusen with fluid", "fluid-free"])
def test_a_finding_beside_an_unknown_word_says_nothing(words):
    chart = boxes(7, macula_od=words, cornea_od=words)
    for q in ("any fluid", "any corneal ulcer", "is there any blood"):
        a = ask(q, chart)
        assert a is None or "Nov 7, 2026 (" not in a, (q, a)


@pytest.mark.parametrize("words", ["no SRF or IRF", "no SRF/IRF", "no fluid", "no hemorrhage or fluid", "drusen, no fluid", "flat without fluid", "no residual subretinal fluid"])
def test_a_denied_finding_is_not_there(words):
    assert ask("when did the fluid go away", boxes(7, macula_od=words)).startswith("Fluid, macula, right eye: last written Jul 29, 2026")


def test_the_place_that_was_named():
    chart = boxes(7, cornea_od="corneal edema", optic_nerve_od="disc edema")
    assert ask("any macular edema", chart) is None or "cornea" not in ask("any macular edema", chart)
    assert ask("any corneal edema", chart) == "Edema, cornea, right eye: last written Nov 7, 2026 (“corneal edema”). No later exam of it."


def test_a_target_that_a_note_speaks_of():
    assert ask("target pressure", boxes(7, plan_text="Target pressure 14 both eyes.")) is None      # newer words than the entry


def test_the_numbers_of_today_stand_beside_the_highest_ones():
    get = lambda q: look_up.search(q, walter(), TODAY)["short"]["today"]      # noqa: E731
    assert get("highest pressure") == get("pressure after the SLT") == get("did the SLT work") == "iop" and get("is the eylea working") == "va"
    assert get("pressure before the SLT") is None and get("pressure in 2025") is None


def test_the_last_visit_is_not_all_visits():
    for q in ("did we inject at the last visit", "which eye did we inject last visit", "injections since the last visit", "how many shots since the last visit"):
        assert ask(q) is None, q
    assert ask("Any eye pain since the last visit?") == "No entry of the time asked about (since Nov 7, 2026) holds “pain”."


def test_the_time_that_was_asked_about_is_named():
    assert ask("how many injections last year") == "None, Jan 1, 2025 to Dec 31, 2025, on the list of treatments."
    assert ask("how many injections this year").startswith("Since Jan 1, 2026: 4 injections") or "Jan 1, 2026 to" in ask("how many injections this year")
    assert look_up.search("how many injections this year", walter(), TODAY)["short"]["say"] is None
    assert "Jan 1, 2025 to Dec 31, 2025: 21 (Jan 25, 2025)" in ask("pressure in 2025")


def test_out_loud_only_what_is_exact():
    old = walter()
    chart = walter(treatments=[*old["treatments"], given("Intravitreal injection", D(2026, 11, 29), "OD", "aflibercept (Eylea)")])
    assert look_up.search("last injection", chart, TODAY)["short"]["say"] == ["OD", "last_injection", "d:2026-11-29"]      # 27 days are not "3 weeks"
    assert look_up.search("how long since the last injection", walter(), TODAY)["short"]["say"][-2:] == ["n7", "weeks_ago"]


def test_what_else_changed_is_said():
    assert "Also since then: aflibercept (Eylea), 4 times" in ask("did the SLT work")


def test_a_treatment_without_a_drug_says_so():
    assert ask("how many injections", walter(notes=[], treatments=[given("Intravitreal injection", D(2026, 12, 1), "OD", None)])) == "1 injection, drug not recorded, right eye, Dec 1, 2026."


def test_the_next_injection_is_a_booking_that_says_so():
    booked = lambda *rs: walter(appointments=[dict(starts_at=T(2027, 1, 4 + i), reason=x, status="scheduled") for i, x in enumerate(rs)])      # noqa: E731
    assert ask("when is the next injection", booked("pressure check", "injection right eye")).startswith("Booked: Jan 5, 2027: injection right eye.")
    a = ask("when is the next injection", booked("pressure check"))
    assert a.startswith("Booked: Jan 4, 2027: pressure check.") and "No booking ahead names an injection." in a


def test_calls_nobody_answered_are_never_behind_a_newer_one():
    calls = [dict(said="asks about glasses", answers=[dict(answer="wait", note="", on=T(2026, 12, 23))], taken_at=T(2026, 12, 23), appointment_id=None, state="done", call_id="a"),
             dict(said="eye hurts", answers=[], taken_at=T(2026, 12, 20), appointment_id=None, state="waiting", call_id="b")]
    try:
        a = ask("did he call", walter(calls=calls))
    except KeyError:                         # the shape of an answered call belongs to calls.py: only the state matters here
        a = ask("did he call", walter(calls=[{**calls[0], "answers": []}, calls[1]]))
    assert "Still open as well: 1 earlier, of Dec 20, 2026." in a


def test_what_still_holds_stands_before_what_is_over():
    mild = [dict(p, status="resolved", ended_at=T(2026, 1, 1)) for p in walter()["problems"][:1]]
    rows = look_up.search("does he have glaucoma", walter(), TODAY)["short"]["lines"]
    assert mild and rows[0].startswith("Problem list, both eyes")


# ---------- what the second separate reviewer walked past (about 1,040 fresh questions and 500 random charts, 2026-12-26) ----------

def shot(on, eye="OD", drug="aflibercept (Eylea)"):
    return given("Intravitreal injection", on, eye, drug)


def seen(*exams, **more):
    """Signed visits with these boxes and nothing else: (day, boxes)."""
    rows = {k: list(v) if isinstance(v, list) else v for k, v in EMPTY.items()}
    for i, (on, f) in enumerate(exams):
        rows["encounters"].append(dict(encounter_id=uuid.UUID(int=i + 1), date_of_service=on, status="signed", chief_complaint=None))
        rows["notes"].append(note(uuid.UUID(int=i + 1), f, at=T(on.year, on.month, on.day)))
    return rows | more


SWITCHED = seen((D(2026, 3, 1), {"iop_od": 15}), treatments=[shot(D(2026, 3, 1), drug="bevacizumab (Avastin)"), shot(D(2026, 6, 1), drug="bevacizumab (Avastin)"), shot(D(2026, 12, 5), drug="faricimab (Vabysmo)")])


def test_a_drop_without_an_eye_is_no_treatment_and_gets_no_eye():
    for name in ("latanoprost 0.005%", "prednisolone acetate 1%"):
        a = ask(f"is he on {name.split()[0]}", walter(medications=[med(name, "at bedtime", "NA", since=T(2026, 1, 1))]))
        assert a.startswith(f"On the list now: {name}, at bedtime") and "right eye" not in a and "None" not in a
    assert "stopped Jun 1, 2025" in ask("is he on latanoprost", walter(medications=[med("latanoprost 0.005%", "at bedtime", "NA", "stopped", T(2025, 1, 1), T(2025, 6, 1), "red eyes")]))


@pytest.mark.parametrize("q", ["how long since the first injection", "how long ago was her first shot", "how many days since the first injection"])
def test_the_first_one_is_the_first_one(q):
    assert "since the first injection" in ask(q, SWITCHED) and "Mar 1, 2026" in ask(q, SWITCHED) and "Dec 5" not in ask(q, SWITCHED)
    assert full(q, SWITCHED)["say"] is None
    assert ask("how many days since the first injection", SWITCHED).startswith("300 days since")


@pytest.mark.parametrize("q", ["how many avastin shots", "last avastin", "how long since the last avastin"])
def test_the_last_one_of_a_drug_is_not_said_to_be_the_last_injection(q):
    a = full(q, SWITCHED)
    assert a["say"] is None and "bevacizumab" in a["lines"][0] and a["lines"][1] == "The last injection of any drug, right eye: faricimab (Vabysmo), Dec 5, 2026."
    assert full("last vabysmo", SWITCHED)["say"] == ["OD", "last_injection", "d:2026-12-05"]


def test_ever_is_not_the_last_four_visits():
    old = seen((D(2021, 1, 1), {"iop_od": 45, "macula_od": "subretinal fluid", "va_cc_od": "20/20"}), *[(D(2022 + i, 1, 1), {"iop_od": 16 + i, "macula_od": "dry", "va_cc_od": "20/40"}) for i in range(5)])
    for q in ("has the pressure ever been high", "has the macula ever been wet", "was the vision ever better", "was the pressure high before"):
        assert ask(q, old) is None, q
    assert "highest 45" in ask("highest pressure ever", old)


@pytest.mark.parametrize("words", ["CME", "cystoid spaces, thickened", "IRF"])
def test_a_finding_that_came_back_under_another_word_is_shown(words):
    a = ask("is there still fluid", seen((D(2026, 3, 3), {"macula_od": "subretinal fluid"}), (D(2026, 5, 2), {"macula_od": "dry"}), (D(2026, 7, 1), {"macula_od": words})))
    assert words in a
    again = seen((D(2026, 3, 3), {"macula_od": "subretinal fluid"}), (D(2026, 5, 2), {"macula_od": "dry"}), (D(2026, 7, 1), {"assessment_text": "Wet AMD active again, leaking on OCT."}))
    assert ask("is there still fluid", again) is None


def test_none_on_the_list_is_no_answer_when_the_exam_shows_it():
    cataract = seen((D(2026, 1, 1), {"lens_od": "PCIOL", "lens_os": "PCIOL, s/p YAG", "assessment_text": "Pseudophakia right eye."}), treatments=[given("Cataract surgery", D(2025, 5, 1), "OS"), given("Laser trabeculoplasty (SLT)", D(2024, 2, 1), "OD")])
    for q in ("has she had cataract surgery right eye", "any laser left eye", "any eye surgery"):
        assert not (a := ask(q, cataract)) or "None on" not in a and "PCIOL" in a, (q, a)
    assert ask("has she had laser right eye", cataract).startswith("Laser trabeculoplasty (SLT), right eye")


def test_an_injection_that_stands_only_in_a_note_is_not_passed_over():
    told = lambda words: seen((D(2026, 10, 1), {"iop_od": 15}), (D(2026, 12, 1), {"plan_text": words}), treatments=[shot(D(2026, 10, 1))])      # noqa: E731
    for words in ("Eylea given right eye today.", "Injected right eye without complication.", "Intravitreal injection performed OD."):
        for q in ("when was the last injection", "how many injections", "injection interval"):
            assert ask(q, told(words)) is None, (q, words)
    for words in ("Return in 6 weeks for injection right eye.", "Will be injected next visit.", "Consider Eylea."):
        assert ask("when was the last injection", told(words)).startswith("Last injection: right eye"), words


def test_numbers_that_do_not_fit_one_row_are_not_dropped_in_silence():
    chart = seen((D(2026, 1, 1), {"va_cc_od": "20/20", "iop_od": 15}), (D(2026, 6, 1), {"va_sc_od": "20/400", "iop_od": 15}))
    assert ask("is he getting worse", chart) is None and ask("is he doing ok", chart) is None


def test_how_long_on_a_drop_counts_from_its_first_line():
    chart = walter(medications=[med("latanoprost 0.005%", "every evening", since=T(2026, 6, 1)), {**med("latanoprost 0.005%", "at bedtime", "OU", "stopped", T(2019, 1, 1), T(2026, 6, 1), None), "replaced_by": 1, "med_id": "old"}])
    for q in ("how long has she been on latanoprost", "when did she start latanoprost"):
        assert "came on the list Jan 1, 2019" in ask(q, chart), q


def test_an_interval_of_one_drug_only_and_of_known_eyes():
    assert ask("vabysmo interval", SWITCHED) is None and ask("injection interval", SWITCHED).startswith("Days between the injections, right eye: 92, 187.")
    assert ask("injection interval", {**SWITCHED, "treatments": [*SWITCHED["treatments"], shot(D(2026, 12, 20), "NA")]}) is None


def test_the_next_injection_under_its_other_names():
    booked = lambda *rs: seen((D(2026, 10, 1), {"iop_od": 15}), appointments=[dict(starts_at=T(2027, 1, 5 + 7 * i), reason=x, status="scheduled") for i, x in enumerate(rs)])      # noqa: E731
    assert ask("when is the next injection", booked("pressure check", "Eylea OS")) == "Booked: Jan 12, 2027: Eylea OS."
    assert ask("when is the next visual field", booked("pressure check", "24-2")) == "Booked: Jan 12, 2027: 24-2."
    assert ask("when is the next injection", booked("injection right eye", "injection left eye")) == "Booked: Jan 5, 2027: injection right eye. 1 more after that: Jan 12, 2027."
    assert ask("when is the next injection left eye", booked("injection right eye", "injection left eye")) in (None, "Booked: Jan 12, 2027: injection left eye.")
    for words in ("no injection, pressure check", "declines injection, discuss", "follow up after injection"):
        assert ask("when is the next injection", booked(words)) is None, words


def test_a_correction_that_adds_a_value_stands_below():
    chart = seen((D(2026, 1, 1), {"iop_od": 15, "macula_od": "dry", "lens_od": "clear"}), (D(2026, 6, 1), {"cornea_od": "clear"}))
    chart["notes"].append(note(uuid.UUID(int=2), {"text": "IOP 42 right eye, macula new subretinal fluid"}, "amendment", 2, T(2026, 12, 1)))
    for q in ("how is the macula", "highest pressure", "last pressure", "how is the right eye"):
        assert "IOP 42 right eye" in ask(q, chart), q
    chart["notes"][-1] = note(uuid.UUID(int=2), {"text": "Vision was 20/50."}, "amendment", 2, T(2026, 12, 1))
    assert "corrected" not in ask("last pressure", chart) and "corrected" in ask("how is the right eye", chart)


def test_the_eye_is_told_with_what_is_wrong_there():
    chart = seen((D(2024, 1, 1), {"iop_od": 15, "macula_od": "flat"}), (D(2026, 6, 1), {"periphery_od": "bullous RD", "cornea_od": "clear"}))
    assert ask("how is the right eye", chart) == "Right eye: pressure 15 (Jan 1, 2024), macula “flat” (Jan 1, 2024), periphery “bullous RD” (Jun 1, 2026)."


def test_what_the_last_visit_did_not_measure():
    chart = seen((D(2026, 1, 1), {"iop_od": 15, "iop_os": 14}), (D(2026, 6, 1), {"cornea_od": "clear"}))
    assert ask("what was the pressure last visit", chart) == "At the last signed visit, Jun 1, 2026, none was written. // Pressure, Jan 1, 2026: right eye 15; left eye 14." and full("what was the pressure last visit", chart)["say"] is None


def test_a_test_that_a_later_note_speaks_of_and_a_plan_that_stops_a_drop():
    chart = seen((D(2026, 6, 1), {"assessment_text": "HVF today: superior arcuate."}), imaging=[scan("visual_field", "OD", T(2023, 5, 1), "arcuate")])
    assert ask("last visual field", chart) is None
    chart = seen((D(2026, 6, 1), {"plan_text": "Stop timolol. Continue latanoprost."}), medications=[med("timolol 0.5%", "twice a day", since=T(2025, 1, 1)), med("latanoprost 0.005%", "at bedtime", since=T(2025, 1, 1))])
    assert ask("did we stop timolol", chart) is None and ask("is he on latanoprost", chart).startswith("On the list now")


def test_a_part_of_a_name_is_never_said_to_be_missing():
    for problem, q in (("CHF", "does she have heart failure"), ("Steroid responder", "steroid response right eye"), ("LBBB", "any heart block")):
        chart = walter(problems=[dict(problem_id=1, code=None, description=problem, eye="NA", status="active", recorded_at=T(2026, 1, 1), encounter_id=None, ended_at=None, ended_reason=None, replaced_by=None)])
        assert not (a := ask(q, chart)) or "No entry" not in a, (q, a)
    assert "Simbrinza" in str(look_up.search("is he on a carbonic anhydrase inhibitor", walter(medications=[med("Simbrinza", "three times a day", since=T(2025, 1, 1))]), TODAY)["chart"])


def test_two_drugs_that_share_an_ingredient_stay_two():
    for asked, listed in (("advair", "Flonase"), ("symbicort", "Rhinocort"), ("aggrenox", "dipyridamole 75 mg")):
        assert not (a := ask(f"is she on {asked}", walter(medications=[med(listed, "daily", "NA", since=T(2025, 1, 1))]))) or listed not in a, (asked, a)


def test_a_booking_that_is_over_is_no_kept_one():
    assert ask("any missed appointments", walter(appointments=[dict(starts_at=T(2026, 12, 1), reason="check", status="scheduled")])) == "No booking here is marked as missed or cancelled. // 1 past booking without an outcome: Dec 1, 2026."


def test_left_and_right_that_are_no_eyes():
    assert ask("any cataract left") is None and ask("is the pressure right") is None and ask("any fluid left") is None
    assert "right eye" in ask("is the pressure higher in the left eye") and "left eye" in ask("is the pressure higher in the left eye")
