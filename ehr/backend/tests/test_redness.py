"""Redness is not a needle: "conjunctiva OD 3 plus injection" is a red eye, "Avastin injection OD" a treatment that is billed (app/redness.py).
And a treatment given today is asked about by its own sentence, also when a later one speaks of the next. Every sentence is invented."""
import time

import pytest

from app import coverage, redness, scribe
from app.ambient import rules
from app.ambient.contracts import TranscriptInput
from app.ambient.session import process

RED = """Conjunctiva OD 3 plus injection
Conjunctiva OD three plus injection
OS injection 3 plus
3+ injection OD
Injection OD 4+
Injection in the right eye 2+
Conjunctiva OS injected
Conjunctiva OS is injected today
One to two plus injection OD
1-2+ injection OU
1+ to 2+ conjunctival injection OD
+2 injection OS
Grade 3 injection OS
Moderate bulbar conjunctival injection OD
Diffusely injected conjunctiva OD
OD is injected
OD red and injected
Injection and discharge OD
Injection OS today with purulent discharge
Trace injection OU
Mild injection nasally OS
Ciliary injection OS
Perilimbal injection OD
Conjunctiva and sclera OD: 3+ diffuse injection
Injection of the sclera OS
Conjunctiva OD injected with dilated vessels
Conjunctiva OU injected with superior corneal pannus
OD is injected with a mucopurulent film
Conjunctiva's injected OD
Injection OD improved
Conjunctiva OD severe injection""".split("\n")

NEEDLE = """Avastin injection OD
Eylea injected OD today
OD injected with Eylea
OD injected with 0.05 mL of aflibercept
Intravitreal injection given OD
Injection performed OD, mild discomfort
Eylea injection OD, 2+ nuclear sclerosis
Eylea injected OD, conjunctiva white
Third injection OD today
Injection OD, no reflux
Injection OD went well
Month 3 injection given OD today""".split("\n")


def procs(d):
    return [(c.code, *c.modifiers) for c in d.billing.procedures]


def blocking(d, text):
    d.review = []
    return [i for i in scribe.review(d, text, {}) if i.kind in scribe.BLOCKING]


def drafted(side="RT"):
    d = scribe._mock("")
    d.billing = d.billing.model_copy(update={"procedures": [scribe.Code(code="67028", description="Intravitreal injection", modifiers=[side])]})
    return d


@pytest.mark.parametrize("text", RED)
def test_a_red_eye_is_never_filed_as_an_injection_and_never_lost(text):
    d = scribe.structure(text + ".", {})
    assert procs(d) == []
    held = d.findings.conjunctiva_od or d.findings.conjunctiva_os
    assert held or [i for i in blocking(d, text + ".") if i.field.startswith("findings[")]


@pytest.mark.parametrize("text", RED)
def test_an_injection_drafted_from_a_red_eye_is_stopped(text):
    side = "LT" if " OS" in f" {text}" else "50" if "OU" in text else "RT"
    msgs = [i.message for i in blocking(drafted(side), f"{text}. Cornea clear OU. Assessment: conjunctivitis.") if (i.field or "").startswith("procedures[67028")]
    assert msgs and "redness of the eye" in msgs[0]


@pytest.mark.parametrize("text", NEEDLE)
def test_a_treatment_is_still_filed_and_not_questioned(text):
    d = scribe.structure(text + ".", {})
    assert procs(d) == [("67028", "RT")]
    assert not [i for i in blocking(d, text + ".") if (i.field or "").startswith("procedures")]


@pytest.mark.parametrize("text", ["Injection OD.", "Right eye injected today.", "Injected OS.", "Conjunctiva quiet right eye. Injection left eye."])
def test_when_it_could_be_either_nothing_is_billed_and_it_is_asked(text):
    d = scribe.structure(text, {})
    assert procs(d) == [] and [i for i in blocking(d, text) if (i.field or "").startswith(("procedures[", "findings["))]


def test_the_question_says_what_the_words_mean():
    m = [i.message for i in blocking(drafted(), "Conjunctiva OD 3 plus injection.") if i.field.startswith("procedures")]
    assert m == ['67028 Intravitreal injection: "Conjunctiva OD 3 plus injection" is redness of the eye; no treatment with a needle was dictated']
    m = [i.message for i in blocking(drafted(), "Red eye. Injection OD.") if i.field.startswith("procedures")]
    assert m == ['67028 Intravitreal injection: "Injection OD" may mean redness of the eye; no words say that a treatment was given']


@pytest.mark.parametrize("text", [
    "Conjunctiva OS 3 plus injection. Avastin given OD today.", "3 plus injection OS, Avastin given OD.", "Avastin given OD. Conjunctiva OS 2+ injection."])
def test_a_red_eye_beside_a_treatment_does_not_lend_it_its_eye(text):
    assert procs(scribe.structure(text, {})) == [("67028", "RT")]


def test_redness_of_the_other_eye_is_not_filed_in_the_first():
    f = scribe.structure("Conjunctiva quiet OD, 2+ injection OS.", {}).findings
    assert f.conjunctiva_od == "quiet" and "injection" in f.conjunctiva_os
    assert not scribe.structure("Lids clear, 4+ injection OD.", {}).findings.lids_od


@pytest.mark.parametrize("text, asks", [
    ("Trace injection both eyes.", True), ("Trace injection right eye. Trace injection right eye.", True),
    ("No injection both eyes.", False), ("She had conjunctival injection last week right eye.", False), ("Is there any conjunctival injection right eye?", False)])
def test_a_red_eye_nobody_filed_is_one_question(text, asks):
    got = [m for _, f, m in coverage.unfiled(scribe._mock(""), text) if "injection" in m]
    assert len(got) == asks


def test_the_question_about_a_red_eye_closes_when_the_note_holds_it():
    d = scribe._mock("")
    assert [f for _, f, _ in coverage.unfiled(d, "1 plus injection OS.")] == ["findings[redness]"]
    d.findings.conjunctiva_od = "1+ injection"
    assert coverage.unfiled(d, "1 plus injection OS.")                    # the other eye does not answer it
    d.findings.conjunctiva_os = "1+ injection"
    assert not coverage.unfiled(d, "1 plus injection OS.")


GIVEN = ["Intravitreal aflibercept injection performed right eye without complication.", "Eylea injected right eye today.", "We gave the Avastin injection in the left eye today.",
         "Avastin injection given OD, tolerated well."]
NEXT = ["See her back in eight weeks for another injection.", "Next injection in 8 weeks.", "Return in 6 weeks for OCT and injection.", "No injection next visit if dry.",
        "Schedule another injection in 6 weeks.", "We will repeat the injection in 4 weeks."]


@pytest.mark.parametrize("given", GIVEN)
@pytest.mark.parametrize("after", NEXT)
def test_a_treatment_given_is_asked_about_by_its_own_sentence(given, after):
    asked = [m for _, f, m in coverage.unfiled(scribe._mock(""), f"{given} {after}") if f == "procedures[intravitreal injection]"]
    assert len(asked) == 1 and given in asked[0]


def test_a_treatment_ordered_for_next_time_does_not_answer_for_the_one_given_today():
    d = scribe._mock("")
    d.orders = [scribe.Order(kind="procedure" if "procedure" in str(scribe.Order.model_fields["kind"].annotation) else "test", title="Repeat Avastin injection in 6 weeks", eye="OD")]
    asked = [m for _, f, m in coverage.unfiled(d, "Avastin injection given OD today. Repeat Avastin injection in 6 weeks.") if f.startswith("procedures")]
    assert asked and "given OD today" in asked[0]


def test_a_treatment_called_off_afterwards_is_not_asked_about():
    assert not [f for _, f, _ in coverage.unfiled(scribe._mock(""), "I recommend an Avastin injection in the right eye today. That's fine, we won't inject today.") if f.startswith("procedures")]


@pytest.mark.parametrize("text, n", [("Conjunctiva 3 plus injection in the right eye.", 0), ("The right eye is injected.", 0), ("Avastin injection performed in the right eye.", 1),
                                     ("I injected the right eye with Eylea today.", 1)])
def test_the_recorded_conversation_reads_it_the_same_way(text, n):
    out = rules.extract("physician", text)
    assert len([f for f in out.facts if f.category == "procedure"]) == n


def test_without_keeps_every_place_in_the_text():
    for t in [*RED, *NEEDLE]:
        assert len(redness.without(t)) == len(t)
    assert "Avastin given OS" in redness.without("Conjunctiva OD 3 plus injection, Avastin given OS")


def test_long_and_odd_input_is_quick():
    for t in ("injection " * 4000, "3 plus " * 5000 + "injection", "conjunctiva " * 3000 + "injected", "1+ " * 9000, "injection OD " * 3000):
        redness.without.cache_clear()
        t0 = time.perf_counter()
        redness.without(t), redness.needle(t)
        assert time.perf_counter() - t0 < 2


@pytest.mark.parametrize("text", [        # found by the first independent review: billed, or gone without a question
    "Subconjunctival hemorrhage OS with mild injection.", "Mild injection with subconjunctival scarring OS.", "Mild injection OS given recent contact lens abuse.", "Mild injection OS on steroid taper.",
    "2+ inj OS.", "Conj 2+ inj OS.", "OS: 2+ injections, no follicles.", "OS was injected and light sensitive.", "New injection OS since yesterday.", "Injection OS from 3+ to 1+.", "Injection OS for two weeks.",
    "Injection around the bleb OS.", "Injection OS without discharge.", "Red eye OS with injection.", "Lens OS clear, good red reflex. Trace injection OS.", "No discharge 2 plus injection left eye."])
def test_other_ways_to_say_a_red_eye(text):
    d = scribe.structure(text, {})
    assert procs(d) == []
    assert "inj" in (d.findings.conjunctiva_os or "") or any("inj" in i.message.lower() for i in blocking(d, text))
    assert [i for i in blocking(drafted("LT"), text) if (i.field or "").startswith("procedures[67028")]


@pytest.mark.parametrize("text", [
    "Consent signed, betadine. Injection OD, no reflux. Return in 4 weeks.", "Injection OD uneventful.", "Injection OD, IOP 22 after.", "Proceeded with injection OD.", "Underwent injection OD.", "Injection into the vitreous OD.",
    "Her fourth injection OD, next in 8 weeks.", "Routine injection OD.", "Conjunctiva OD 1+ injection. Month 3 injection OD today.", "Anti-VEGF given OD.", "Eylea was administered in the right eye. She refuses further injections.",
    "Eylea given right eye today. Left eye dry, no injection needed today.", "The Eylea injection was given in the right eye today.", "Avastin injection right eye given. Schedule Eylea injection right eye after approval."])
def test_other_ways_to_say_a_treatment(text):
    d = scribe.structure(text, {})
    assert ("67028", "RT") in procs(d) or [i for i in blocking(d, text) if (i.field or "").startswith("procedures[")]
    assert not [i for i in blocking(drafted(), text) if (i.field or "").startswith("procedures") and "redness" in i.message]


@pytest.mark.parametrize("text", [
    "Eylea was injected right eye last month.", "Dr. Patel injected Eylea in the right eye last month.", "Avastin injection was given right eye in October.", "Endophthalmitis right eye s/p intravitreal injection.",
    "Here for injection right eye.", "Injection site clean right eye.", "Dry macula right eye, hold injection.", "Return in 6 weeks for OCT and injection left eye."])
def test_talk_about_an_injection_is_not_asked_about(text):
    assert not [f for _, f, _ in coverage.unfiled(scribe._mock(""), text) if f.startswith("procedures")]


@pytest.mark.parametrize("text", ["He refused the Avastin injection OS.", "Kenalog injection upper lid OD.", "Retrobulbar injection OD.", "OD responded well to Avastin.", "Eylea OD on hold."])
def test_what_is_no_treatment_into_the_eye_today_is_not_billed_as_one(text):
    assert procs(scribe.structure(text, {})) == []


@pytest.mark.parametrize("text", ["The left eye looks red and injected today.", "The right eye is red, swollen and injected.", "The conjunctiva is a little injected in the right eye.", "The left eye has become injected."])
def test_a_red_eye_in_the_recorded_conversation_is_no_treatment(text):
    assert not [f for f in rules.extract("physician", text).facts if f.category in ("procedure", "ocular_history")]


def test_a_number_of_injections_is_no_grade():
    assert redness.without("Now flat after 4 injections OD.") == "Now flat after 4 injections OD."
    assert "inj" not in redness.without("OD: 2+ injections, no follicles.")
    text = "DME OD, now flat after 4 injections."
    assert procs(scribe.structure(text, {})) == [] and [i for i in blocking(drafted(), text) if i.code == "not_done_today"]


@pytest.mark.parametrize("text", ["Eylea OD given today with 1 plus injection OS.", "Both eyes have mild injection and Eylea was given in the right eye today.", "episcleritis os with sectoral injection eylea od given today next eylea 8 weeks",
                                  "eylea injected right eye today without complication conjunctiva left eye 2 plus injection viral conjunctivitis"])
def test_one_treated_eye_beside_a_red_one_is_never_filed_for_both(text):
    """In a recorded conversation (second review): the other eye was only red, and both were billed. A person says which eye."""
    d = process(TranscriptInput(schema_version="1.2", encounter_id="r", segments=[{"id": "s1", "speaker": "physician", "text": text, "start_ms": 0, "final": True}]))
    assert "50" not in [m for c in d.scribe_result.billing.procedures for m in c.modifiers]
    facts = [f for f in rules.extract("physician", text).facts if f.category == "procedure"]
    assert all(f.eye != "OU" for f in facts)
    assert d.scribe_result.billing.procedures or any("injection" in i.message.lower() for i in [*d.uncertainties, *d.contradictions, *d.omissions, *d.attribution, *d.scribe_result.review])


@pytest.mark.parametrize("text", [        # found by the second review: billed, or gone, without a question
    "Conjunctiva OD 2 plus injection with gas permeable contact lens in place.", "Conjunctiva OD 2 plus injection with topical brimonidine.", "Conjunctiva OD 2 plus injection with lesion nasally.", "Conjunctiva OD injected with bleb leak.",
    "Conjunctiva OD 2 plus injection with antibiotic ointment in the fornix.", "Injection OD, foreign body removed with a needle.", "Injection OD, chemical injury with betadine.", "Injection OD, abrasion 3 mm from the limbus.",
    "injection od dilation performed", "injection od tolerated the exam well", "Injection OD, no complications from surgery.", "Endophthalmitis OD post Lucentis, 4 plus injection, hypopyon.", "Injection OD 2 plus since yesterday.",
    "Injection OD 2 plus no discharge.", "Same injection OD as last visit.", "3 plus injection od she was given antibiotic drops", "Eylea injected OS today. Injection OD 1 plus on slit lamp."])
def test_a_red_eye_beside_other_work_is_neither_billed_nor_lost(text):
    d = scribe.structure(text, {})
    assert ("67028", "RT") not in procs(d)
    assert "inj" in (d.findings.conjunctiva_od or "") or any("inj" in i.message.lower() for i in blocking(d, text))


@pytest.mark.parametrize("text", [
    "Here for injection OD which was performed without complication.", "Comes in for injection OD. Done without complication.", "Injection OD as planned.", "she had her last injection 6 weeks ago eylea injected od today",
    "avastin given od today left eye does not need an injection", "Injection OD with small subconjunctival hemorrhage, patient sent home.", "She received Vabysmo in the right eye.", "Right eye treated with Eylea.", "Right eye: Eylea. Tolerated well.",
    "Patient received a shot in the right eye.", "Eylea injected OD every 8 weeks, given today, tolerated well.", "eylea injected od macula improved since last visit", "Put Ozurdex in the right eye.", "The usual injection OD was given.", "Eylea right eye. No reflux, no complications.", "No problems with the injection OD.", "Conjunctiva white OU, OD injected at 7 o'clock, tolerated well.", "Conjunctiva quiet OU, OD injected by me today with no reflux.", "Conjunctiva quiet, right eye injected with Eylea.",
    "bulbar conjunctiva od mildly injected cornea clear both eyes assessment wet amd od intravitreal aflibercept injection performed od no reflux follow up 12 weeks"])
def test_a_treatment_said_among_other_things_is_not_lost(text):
    d = scribe.structure(text, {})
    assert ("67028", "RT") in procs(d) or [i for i in blocking(d, text) if (i.field or "").startswith("procedures[")]
    assert [f for _, f, _ in coverage.unfiled(scribe._mock(""), text) if f.startswith("procedures[")]


@pytest.mark.parametrize("text", ["Return Thursday for Avastin OD.", "Avastin to be given OD tomorrow.", "Eylea was given OD on 11/3.", "Conjunctiva OD 3 plus injection, Eylea postponed.", "Red eye OD, 2 plus injection, got Eylea on Monday."])
def test_a_treatment_of_another_day_is_neither_billed_nor_accepted_on_a_bill(text):
    assert procs(scribe.structure(text, {})) == [] and [i for i in blocking(drafted(), text) if (i.field or "").startswith("procedures[67028")]


@pytest.mark.parametrize("text", ["Eylea right eye today deferred.", "Eylea today right eye was not needed.", "Eylea was given to the right eye before the holidays.", "I injected Eylea OD last week and today we are just checking the pressure.",
                                  "No Eylea today right eye, macula dry.", "No injection given today right eye.", "Prior auth for Vabysmo submitted today, right eye.", "We did not inject Eylea into the right eye today."])
def test_a_treatment_that_was_not_given_is_not_asked_about(text):
    assert not [f for _, f, _ in coverage.unfiled(scribe._mock(""), text) if f.startswith("procedures")]


@pytest.mark.parametrize("text", ["Intravitreal gas bubble OD 30 percent.", "Transfer to the hospital now for intravitreal antibiotics OD.", "Intravitreal hemorrhage OD.", "Vitreous OD with intravitreal steroid remnants.", "Macula OD dry on Beovu.",
                                  "Ozurdex implant in good position OD.", "Intravitreal silicone oil OD, retina flat."])
def test_what_already_lies_in_the_vitreous_is_no_injection(text):          # third review: billed without a question
    assert procs(scribe.structure(text, {})) == []


@pytest.mark.parametrize("text, eye", [("Conjunctiva: OD clear, OS injected.", "os"), ("Conjunctiva quiet OD, injected OS.", "os"), ("The conjunctiva is quiet on the right and injected on the left.", "os"),
                                       ("Conjunctiva OD pink and injected.", "od"), ("Conjunctiva OD boggy and injected.", "od")])
def test_one_quiet_and_one_red_eye(text, eye):
    """The commonest red-eye sentence: typed it raises no question about a treatment, spoken in a recorded conversation it reaches the exam."""
    d = scribe._mock("")
    d.findings = d.findings.model_copy(update={f"conjunctiva_{eye}": "injected", f"conjunctiva_{'od' if eye == 'os' else 'os'}": "quiet"})
    assert not [i for i in blocking(d, text) if "injection" in i.message.lower() or "redness" in i.message.lower()]
    r = process(TranscriptInput(schema_version="1.2", encounter_id="r", segments=[{"id": "s1", "speaker": "physician", "text": text, "start_ms": 0, "final": True}])).scribe_result
    assert "injected" in (getattr(r.findings, f"conjunctiva_{eye}") or "") and not r.billing.procedures


@pytest.mark.parametrize("text", ["Patient was scheduled for Vabysmo in the left eye but has an active stye. Injection deferred.", "Refer to retina for injection right eye.", "She gets Eylea in the right eye from Dr. Patel.",
                                  "Right eye is dry on OCT so we skipped the injection."])
def test_an_injection_that_is_someone_elses_or_off_is_not_asked_about(text):
    assert not [f for _, f, _ in coverage.unfiled(scribe._mock(""), text) if f.startswith("procedures")]


def test_a_procedure_note_with_the_eye_on_its_own_line_is_asked_about():
    assert [f for _, f, _ in coverage.unfiled(scribe._mock(""), "Procedure: intravitreal injection. Eye: right. Drug: Eylea.") if f.startswith("procedures")]
