"""Two eyes in one sentence, and an exam in one breath with something else. Before 2026-12-23 the offline note maker filed "Lens OD 3 plus nuclear
sclerosis, lens OS clear." whole into the right lens, and 38 of 316 findings of comma-only visits were in neither the note nor a question."""
import time

import pytest

from app import exam_details, review_protocol, said_findings, scribe, signing
from tests.test_integrity import h, new_visit  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def made(text):
    """What the note maker files, what one press files (structure, eye, words) and what is only quoted."""
    d = scribe.structure(text, {})
    r = review_protocol.evaluate(encounter_id="x", source_version=1, working_revision=1, ai=d, masked=text, on_file={}, findings=d.findings, billing=d.billing, orders=d.orders,
                                 medications=d.medications, follow_up=d.follow_up, stops=[], acks=[])
    exam = [i for i in r["items"] if i["field"] == said_findings.FIELD]
    filed = {k: v for k, v in d.findings.model_dump().items() if v and k not in ("assessment_text", "plan_text")}
    return filed, [(x["structure"], x["eye"], x["words"]) for i in exam for x in i["lines"]], " ".join(q for i in exam for q in i["rest"])


@pytest.mark.parametrize("text, want", [
    ("Lens OD 3 plus nuclear sclerosis, lens OS clear.", {"lens_od": "3 plus nuclear sclerosis", "lens_os": "clear"}),
    ("Macula OD intraretinal fluid, worse, macula OS dry, no fluid.", {"macula_od": "intraretinal fluid, worse", "macula_os": "dry, no fluid"}),
    ("Cornea clear OD, hazy OS.", {"cornea_od": "clear", "cornea_os": "hazy"}),
    ("C/D 0.3 OD, 0.6 OS.", {"optic_nerve_od": "C/D 0.3", "optic_nerve_os": "0.6"}),
    ("Macula: OD flat, OS drusen. Periphery: OD tear, OS attached.", {"macula_od": "flat", "macula_os": "drusen", "periphery_od": "tear", "periphery_os": "attached"}),
    ("Optic nerve OD .7.", {"optic_nerve_od": ".7"}),
])
def test_each_eye_gets_its_own_words(text, want):
    assert made(text) == (want, [], "")


@pytest.mark.parametrize("text", [
    "Yesterday, cornea clear OD.", "Goal, macula dry OS.", "Baseline, optic nerve 0.5 OD.", "In January, optic nerve 0.5 OD, and today 0.7.", "Before surgery, cornea clear OU.",
    "Per the resident, macula flat OU.", "Triage nurse wrote, conjunctiva injected OS.", "Macula flat OU, cannot exclude CNV OS.", "Cornea clear OU, was hazy OS before.",
    "Periphery flat 360 with scleral depression OU.",      # nothing of the conjunctiva
])
def test_what_is_no_plain_finding_of_today_is_not_filed_whole(text):
    filed, lines, _ = made(text)
    assert not [k for k in filed if not k.startswith("periphery")] and not lines


@pytest.mark.parametrize("text, quoted", [      # filed whole into the first eye before; nobody understands them, so they are shown
    ("Lens NS2 C1 P0 OD, NS3 C1 P1 OS.", ["NS2 C1 P0 OD", "NS3 C1 P1 OS"]),
    ("Pupils 5 mm OD, 3 mm OS, no RAPD.", ["3 mm OS"]),
    ("Retina attached 360 OD under oil, OS flat.", ["under oil"]),
    ("Diabetic for 10 years, lens NS2 C1 P0 OD.", ["NS2 C1 P0"]),
    ("Optic nerve OD, .7, OS, .8.", [".7, OS, .8"]),
    ("Macula OD after epiretinal membrane peel, flat, macula OS normal.", ["Macula OD after epiretinal membrane peel, flat"]),
])
def test_what_nobody_understood_is_never_silent(text, quoted):
    _, lines, rest = made(text)
    assert not lines and all(q in rest for q in quoted), rest


@pytest.mark.parametrize("text, want", [
    ("Last A1c 7.1, macula OD microaneurysms, macula OS flat.", {("macula", "OD", "microaneurysms"), ("macula", "OS", "flat")}),
    ("Diabetic for 10 years, macula OD microaneurysms, macula OS flat.", {("macula", "OD", "microaneurysms"), ("macula", "OS", "flat")}),
    ("Pressure 24 on the right, 16 on the left, cornea clear both eyes, lens OD 2 plus nuclear sclerosis.", {("cornea", "OU", "clear"), ("lens", "OD", "2 plus nuclear sclerosis")}),
    ("Cornea clear both eyes, visual fields full, macula OD drusen.", {("cornea", "OU", "clear"), ("visual_fields", "OU", "full"), ("macula", "OD", "drusen")}),
    ("Gonioscopy open both eyes, cornea clear both eyes, optic nerve 0.6 both eyes.", {("cornea", "OU", "clear"), ("optic_nerve", "OU", "0.6")}),
    ("Visual field today shows a superior arcuate defect OD, full OS.", {("visual_fields", "OD", "superior arcuate defect"), ("visual_fields", "OS", "full")}),
    ("Cornea clear both eyes, macula normal both eyes, assessment, healthy eyes, return in one year.", {("cornea", "OU", "clear"), ("macula", "OU", "normal")}),
    ("Lattice degeneration OD, macular edema left.", {("periphery", "OD", "Lattice degeneration"), ("macula", "OS", "macular edema")}),
    ("Right eye: IOP 14, cornea clear, lens 2+ NS. Left eye: IOP 15, cornea hazy, lens 1+ NS.",
     {("cornea", "OD", "clear"), ("lens", "OD", "2+ NS"), ("cornea", "OS", "hazy"), ("lens", "OS", "1+ NS")}),
    ("Stopped timolol last month, cornea clear both eyes, optic nerve OD 0.8.", {("cornea", "OU", "clear"), ("optic_nerve", "OD", "0.8")}),
])
def test_something_else_in_the_same_breath_does_not_hide_the_exam(text, want):
    filed, lines, _ = made(text)
    assert not filed and set(lines) == want


@pytest.mark.parametrize("text, never", [
    ("Last injection five weeks ago, macula OD had fluid, macula OS dry, today the macula is dry.", "macula"),
    ("Started Pred Forte last week, cornea OD ulcer 3 mm, today 1 mm.", "cornea"),
    ("Mother has glaucoma, optic nerve 0.8 both eyes.", "optic_nerve"),
    ("Her brother has retinitis pigmentosa, periphery bone spicules both eyes, hers is flat.", "periphery"),
    ("At urgent care last week moxifloxacin was started, cornea OD infiltrate, today cornea clear.", "cornea"),
    ("Visual field stable.", "visual_fields_both"),                      # one machine field, and nobody said of which eye
    ("Vision is down on the left, the center looks gray. Macula flat both eyes.", "macula"),
])
def test_another_day_a_relative_or_an_unnamed_eye_is_never_chosen(text, never):
    assert not [x for x in made(text)[1] if x[1] and never.startswith(x[0])]


@pytest.mark.parametrize("field, value, said, asked", [
    ("lens_od", "3 plus nuclear sclerosis, lens clear", "Lens OD 3 plus nuclear sclerosis, lens OS clear.", '"clear"'),
    ("macula_od", "intraretinal fluid, worse, macula dry, no fluid", "Macula OD intraretinal fluid, worse, macula OS dry, no fluid.", '"dry, no fluid"'),
    ("cornea_od", "clear, ulcer", "Cornea clear right eye, ulcer left eye.", '"ulcer"'),
    ("lens_od", "3 plus nuclear sclerosis", "Lens OD 3 plus nuclear sclerosis, lens OS clear.", None),
    ("lens_os", "clear", "Lens OD 3 plus nuclear sclerosis, lens OS clear.", None),
    ("macula_od", "Drusen", "Macula OD drusen, OS drusen.", None),
    ("cornea_od", "clear", "Cornea clear both eyes.", None),
])
def test_a_field_that_holds_the_other_eyes_words_is_asked_about(field, value, said, asked):
    """Whoever wrote the draft."""
    got = [m for _, _, m in exam_details.differences({field: value}, [scribe.Evidence(field=field, quote=said)], said)]
    assert len(got) == bool(asked) and (not asked or "holds what was said of the other eye" in got[0] and asked in got[0])


def test_long_and_odd_input_is_quick():
    t = time.perf_counter()
    for part in ("Last A1c 7.1, macula OD drusen, ", "Lens OD clear, lens OS 2+ NS, ", "gonioscopy open, cornea clear both eyes, ", "pressure 24 on the right, 16 on the left, "):
        said_findings.read((part * 2000)[:12000], True)
    said_findings.of_other_eye("lens_od", "clear, " * 5000, ["Lens OD clear, lens OS 2+ NS, " * 1500])
    assert time.perf_counter() - t < 6


def test_a_draft_that_mixes_the_eyes_is_asked_about_until_it_is_put_right():
    said = "Lens OD 3 plus nuclear sclerosis, lens OS clear. Assessment: cataract OD."
    ai = scribe.structure(said, {})
    ai.findings.lens_od = "3 plus nuclear sclerosis, lens clear"
    ai.review = scribe.review(ai, said, {})
    now = lambda value: [i["message"] for i in signing.review_final(ai, ai.findings.model_copy(update={"lens_od": value}), said, {}, [])["items"] if i["field"] == "lens_od"]      # noqa: E731
    assert any("said of the other eye" in m for m in now(ai.findings.lens_od)) and not now("3 plus nuclear sclerosis")


def test_in_the_running_ehr(env, h):  # noqa: F811
    c = env["client"]
    eid, _, note, body = new_visit(c, h, "Lens OD 3 plus nuclear sclerosis, lens OS clear. Assessment: cataract OD. Plan: observe. Return in one year.")
    assert (note["findings"]["lens_od"], note["findings"]["lens_os"]) == ("3 plus nuclear sclerosis", "clear")
    signed = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert signed.status_code == 200, signed.text
