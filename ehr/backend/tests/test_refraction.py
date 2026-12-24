"""Glasses measurements (app/refraction.py, audit C12.2). They used to vanish from the signed note without a question: now every dictated refraction is in the note
or is asked about, and only the technician or a person's press writes numbers. First the reader alone, then the visit on a real PostgreSQL. Synthetic patients only."""
import time

import pytest

from app import additions, refraction as R, scribe
from tests.test_additions import add
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_physician_drafts import save

REST = " Assessment: myopia both eyes. Plan: return 1 year."


def read(text):
    """(right, left, the question or None, the lines one press files)."""
    r = scribe.structure(text, {})
    ask = [i for i in scribe.review(r, text, {}) if i.code == R.CODE]
    assert len(ask) < 2
    return r.findings.refraction_od, r.findings.refraction_os, ask[0].message if ask else None, {x["eye"]: x["words"] for x in R.lines(text, r.findings)[0]}


# ---------- what one press files ----------

@pytest.mark.parametrize("said, od, os", [
    ("MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 DS 20/20, add +2.00.", "-2.25 -0.50 x 090 add +2.00 20/20", "-1.75 sphere add +2.00 20/20"),
    ("Manifest refraction right eye minus 2.25 minus 0.50 axis 90 20/20, left eye minus 1.75 sphere 20/20. Add plus 2.00.", "-2.25 -0.50 x 090 add +2.00 20/20", "-1.75 sphere add +2.00 20/20"),
    ("Refraction: OD -2.25 -0.50 x 090, OS plano -0.75 x 180.", "-2.25 -0.50 x 090", "plano -0.75 x 180"),
    ("Refraction -2.25 -0.50 x 090 OD, -1.75 sphere OS.", "-2.25 -0.50 x 090", "-1.75 sphere"),
    ("Refraction right eye minus two point two five minus point five zero axis ninety, left eye minus one seventy five sphere.", "-2.25 -0.50 x 090", "-1.75 sphere"),
    ("Refraction right eye minus two fifty minus fifty axis one eighty, left eye plano.", "-2.50 -0.50 x 180", "plano"),
    ("Manifest refraction right eye minus 225 minus 50 axis 90, left eye minus 175.", "-2.25 -0.50 x 090", "-1.75 sphere"),
    ("MRx: right -1.50 +0.75 x 95 20/20 left -1.25 +0.50 x 80 20/20 add +2.25 J1.", "-1.50 +0.75 x 095 add +2.25 20/20 J1", "-1.25 +0.50 x 080 add +2.25 20/20 J1"),
    ("Manifest refraction right eye minus 2.25 sphere with 2 prism diopters base out, left eye plano.", "-2.25 sphere prism 2 BO", "plano"),
    ("New glasses prescription: right eye -2.25 -0.50 x 090, left eye -1.75 sphere, add +2.50. New glasses prescription given.", "-2.25 -0.50 x 090 add +2.50", "-1.75 sphere add +2.50"),
    ("IOP 15 OD 16 OS, MRx OD +1.00 sph 20/20 OS +1.25 sph 20/20, slit lamp exam normal both eyes.", "+1.00 sphere 20/20", "+1.25 sphere 20/20"),
    ("MRx OD -2.25/-0.50x090, OS -1.75/-0.50x085.", "-2.25 -0.50 x 090", "-1.75 -0.50 x 085"),
    ("MRx right eye sphere minus 2.25, cylinder minus 0.50, axis one eight zero, left eye minus one and three quarters.", "-2.25 -0.50 x 180", "-1.75 sphere"),
    ("MRx OD minus 2 1/4, OS minus one half.", "-2.25 sphere", "-0.50 sphere"),
    ("MRx R -2.25 L -1.75.", "-2.25 sphere", "-1.75 sphere"),
    ("MRx -2.00 OD 20/20, -3.00 OS 20/25, +2.50 add.", "-2.00 sphere add +2.50 20/20", "-3.00 sphere add +2.50 20/25"),
    ("Blurry at distance for three months. Vision 20/40 both eyes. MRx OD -2.25 OS -1.75. No APD. SLE normal. DFE normal. Tonopen 15 and 16. PD 62. Continue current glasses.", "-2.25 sphere", "-1.75 sphere"),
    ("MRx OD -2.25 OS -1.75. Today vision is 20/40.", "-2.25 sphere", "-1.75 sphere"),                                                               # of the eye chart, not of the left eye
])
def test_one_press_files_what_was_said_and_answers_the_question(said, od, os):
    now_od, now_os, ask, offered = read(said + REST)
    assert (now_od, now_os) == (None, None) and ask and offered == {"OD": od, "OS": os}                # never into the note by itself
    note = scribe.Exam(refraction_od=od, refraction_os=os)
    assert not R.questions(said + REST, note)
    assert R.questions(said + REST, note, {"refraction_od": od, "refraction_os": "-9.00"}) == []       # the technician's own numbers were replaced


@pytest.mark.parametrize("said, lines", [
    ("Right eye minus 2.25 minus 0.50 axis 90. Left eye minus 1.75.", {"OD": "-2.25 -0.50 x 090", "OS": "-1.75 sphere"}),                      # whose numbers? nobody said "refraction"
    ("Refraction right eye minus 2.25 sphere, sorry, minus 2.75.", None),
    ("Refraction right eye minus 2.25 sphere, left eye plano. Sorry, left eye.", None),
    ("Manifest refraction right eye minus 2.25 sphere, left eye the same.", None),
    ("Manifest refraction right eye -2.25 sphere. That is her old glasses.", None),
    ("Refraction today right eye -2.25 -0.50 x 090. Axis should be 80.", None),
    ("Refraction right eye minus 2.25 minus 0.50 axis 190.", {}),
    ("Refraction right eye minus 2.25 minus 0.50, left eye plano.", {}),
    ("Autorefraction right eye -2.25 -0.50 x 90, left -1.75.", {}),
    ("Old glasses OD -2.00 sphere OS -1.50 sphere.", {}),
    ("Wearing OD -2.00 OS -1.75. MRx OD -2.25 OS -2.00.", {"OD": "-2.25 sphere", "OS": "-2.00 sphere"}),
    ("Contacts right eye -3.00 8.6 14.2, left -2.75.", {}),
    ("Cycloplegic refraction right eye plus 3.50 sphere, left eye plus 4.00. Manifest refraction right eye plus 2.00, left eye plus 2.50.", {}),
    ("Manifest refraction OD -2.25 +0.50 x 090, OS -1.75 -0.50 x 090.", None),                                                                    # one sign was probably misheard
    ("Manifest refraction right eye minus 12 sphere, left eye minus 2.", None),                                                                   # a decimal point may have been lost
    ("Did the refraction show right eye minus 2.25?", None),
    ("Her mother's refraction is OD -2.25 OS -1.75.", None),
    # another day, another purpose, somebody else, however many sentences away
    *((x, None) for x in (
        "Cataract surgery both eyes, target refraction OD plano OS -2.00.", "LASIK plan: refraction OD -3.25 -0.50 x 90 OS -3.50.", "Exam at age 6: refraction OD -2.25 OS -1.75.", "Glaucoma exam 2019: MRx OD -2.25 OS -1.75.",
        "Pre-cataract refraction OD -6.25 OS -5.75.", "Following myopia, initial MRx OD -2.25 OS -1.75.", "Vision blurry in new glasses OD -2.25 OS -1.75.", "High myopia runs in the family, refraction OD -12.25 OS -11.75.",
        "Previous exam:\nVA 20/20 OU\nMRx OD -2.25 OS -1.75.", "Records from Dr. Lee: Vision 20/20 OU. IOP 15 OU. MRx OD -2.25 OS -1.75.", "Seen last year. Pressure 15 both eyes. MRx OD -2.25 OS -1.75.", "Vision with glasses prescription OD -2.25 OS -1.75.",
        "Cycloplegic refraction OD +4.25 OS +4.75.", "Refraction 5-14-25 OD -2.25 OS -1.75.",
        # taken back, some sentences later too
        "MRx OD -2.25 OS -1.75. Cornea clear OU. Sorry, I had the eyes mixed up.", "MRx OD -2.25 OS -1.75. IOP 15 both eyes. Delete that.", "MRx OD -2.25 OS -1.75. Lens power in the right eye minus 2.75.", "MRx OD -2.25 OS -1.75. Cornea clear. The above is from her last visit.",
        "MRx OD -2.25 OS -1.75. Cornea clear. Plan: cut plus by one.", "MRx OD -2.25 OS -1.75. IOP 15 both eyes. Make the right eye 2.75.", "MRx OD -2.25 OS -1.75, bifocal 2.50.", "MRx OD -2.25 OS -1.75. Cornea clear. Add plus 2.50.")),
    # whose vision, whose add, whose prism
    ("MRx -2.00 OD, 20/25 -3.00 OS.", {}), ("Vision 20/20 with refraction -2.00 OD, 20/25 with -3.00 OS.", {}), ("MRx OD -2.25 OS -1.75 20/20 OU.", {"OD": "-2.25 sphere 20/20", "OS": "-1.75 sphere 20/20"}), ("MRx OD -2.25 OS -1.75 20/20 20/25.", {"OD": "-2.25 sphere", "OS": "-1.75 sphere"}),
    ("MRx OD -2.25 -0.50 x 90 OS -1.75, 20/20 OD 20/20 OS, add +2.50.", {"OD": "-2.25 -0.50 x 090 add +2.50", "OS": "-1.75 sphere add +2.50"}), ("MRx OD -2.25 OS -1.75, J1 add +2.00.", {"OD": "-2.25 sphere add +2.00 J1", "OS": "-1.75 sphere add +2.00 J1"}),
    # a number cut off at a word nobody knows is no number, and no name in front is contact lenses or a machine
    *((x, {}) for x in ("MRx OD -2.25 -0.50 axis one o five.", "MRx OD -2.25 -0.50 axis 9O.", "MRx OD minus 1 and 3/4.", "MRx OD minus one dot five.", "MRx OD -2.25 OS -1.75, cornea clear, left minus 2 on retry.", "MRx OD -2.25 or -2.50.",
                        "CTL OD -3.00 OS -2.75.", "Total30 OD -3.00 OS -2.75.", "MyDay OD -3.00 OS -2.75.", "ARx OD -2.00 OS -1.75.", "Ret OD +2.00 OS +1.75.", "Habitual OD -2.00 OS -1.75.", "Trial frame OD -2.00 OS -1.75.")),
    # no plus or minus, no name: still never silent
    *((x, {}) for x in ("OD: 2.25 0.50 090 20/20 OS: 1.75 0.50 085 20/20.", "Sphere 2.25 cylinder 0.50 axis 90 right eye.", "MRx axis OD 90 OS 85.", "MRx OD 20/20 OS 20/25.", "Needs minus 1.50 for driving.", "MRx OD 2.75 OS 2.00.")),
    ("She is a minus 3 OU.", {"OD": "-3.00 sphere", "OS": "-3.00 sphere"}), ("His refraction is minus 2.75 right, minus 2.25 left.", {"OD": "-2.75 sphere", "OS": "-2.25 sphere"}),
    ("Refraction OD -2.25 OS -1.75, add +2.50 left eye only.", {"OD": "-2.25 sphere", "OS": "-1.75 sphere add +2.50"}), ("MRx OD -2.25 OS -1.75 prism 4 base out split.", None), ("MRx OD -2.25 -0.50 x 90, OS balance lens.", {"OD": "-2.25 -0.50 x 090", "OS": "balance"}),
    # said without plus or minus, whole numbers, words between the name and the numbers, an add said first
    ("Refraction right eye 2.25, left eye 1.75.", {}), ("Refraction OD two twenty five OS one seventy five.", {}), ("Refraction revealed minus 2 OD and minus 3 OS.", {"OD": "-2.00 sphere", "OS": "-3.00 sphere"}), ("MRx OD minus 2 ¼, OS minus 1 ¾.", {}),
    ("Right eye minus 2, left eye minus 3.", {"OD": "-2.00 sphere", "OS": "-3.00 sphere"}), ("She needs minus 2 in the right and minus 3 in the left.", {"OD": "-2.00 sphere", "OS": "-3.00 sphere"}), ("Reading add two fifty.", {}),
    ("Refraction +2.50 add OD -2.25 OS -1.75.", {"OD": "-2.25 sphere add +2.50", "OS": "-1.75 sphere add +2.50"}), ("MRx add +2.50 J1 OD -1.00 OS -1.25.", None), ("Refraction. J1 with +1.00 right eye add +2.50 J1.", None),
    ("MRx OD -2.25 OS -1.75 add +2.00 J1 OU.", {"OD": "-2.25 sphere add +2.00 J1", "OS": "-1.75 sphere add +2.00 J1"}), ("Spherical equivalent OD -2.50 OS -1.75.", {}), ("Acuvue -3.00 right, -2.75 left.", {}),
])
def test_whatever_is_not_plain_is_asked_about_and_never_filed(said, lines):
    od, os, ask, offered = read(said + REST)
    assert not od and not os and ask
    assert lines is None or offered == lines


@pytest.mark.parametrize("said", [
    "Lens 2 plus NS both eyes. Vision 20/25 minus 2 right eye.", "Refraction deferred. Lens plus 2 NS OD.", "Trace cell OS.", "IOL OD SN60WF +21.5 D.", "Toric IOL axis 92 OD.",
    "Plan cataract surgery right eye with a plus 21.5 lens, target minus 0.25.", "Start timolol 0.5% twice a day OU. Add brimonidine.", "New glasses prescription given today.", "Pressure 15 right 16 left.",
    "Cup to disc 0.4 right, 0.5 left.", "Add dorzolamide twice a day both eyes.", "Vision with contacts at 20/25.", "New glasses by 1/15.", "Manifest, both eyes at 20/20.", "Cup to disc 0.4-0.5 both eyes.", "Seen 5-14-25 for a check.", "Next visit 2027-01-25.",
    "IOP OD - 15, OS - 16.", "IOP OD-15 OS-16.", "Mean deviation minus 4.50 right, minus 2.25 left.", "HVF 24-2 OD MD -4.50 dB.", "PCIOL OD +21.50 D in good position.", "Vivity +19.50 OS.", "Add 1 drop at bedtime.", "Add 2 more weeks of prednisolone.", "Lens 2+ NS, add 1+ PSC.",
    "MRx deferred, IOP 25 OD 26 OS.", "Refraction unchanged, IOP 25 right, 26 left.", "Refraction not needed today, pressure 25 right and 26 left.", "Declines refraction, cup to disc 0.5 OD, 0.25 OS.", "K's 43.25 44.00 090 OD.",
    "Myopia progressed by minus 0.50.", "Exotropia 25 prism diopters at distance.",
])
def test_what_is_no_refraction_raises_nothing(said):
    assert read(said + REST) == (None, None, None, {})


@pytest.mark.parametrize("after, shown", [
    ("Left eye 2.75.", "Left eye 2.75."), ("Right 1.75, left 2.25.", "Right 1.75, left 2.25."), ("Got the eyes crossed.", "Got the eyes crossed."), ("Hers is plus.", "Hers is plus."), ("Left only got to 20/40.", "Left only got to 20/40."), ("Different patient.", "Different patient."),
    ("The first one was the left eye.", "The first one was the left eye."), ("Left eye minus 2.", "two different numbers were said for one eye"), ("Bifocal at 2.", "Bifocal at 2."),
])
def test_what_may_change_the_numbers_stands_beside_them(after, shown):
    """No list of such sentences is complete: they are shown, and the numbers wait for a press either way."""
    _, _, ask, _ = read("MRx OD -2.25 OS -1.75. Cornea clear. " + after + REST)
    assert shown in ask.split("not in the note")[1]


@pytest.mark.parametrize("before", ["Costco numbers.", "Next is her aunt.", "Two visits back.", "Expected outcome after the operation."])
def test_the_sentence_before_is_quoted_with_the_numbers(before):
    assert f'"{before} MRx OD -2.25 OS -1.75."' in read(before + " MRx OD -2.25 OS -1.75." + REST)[2]


def test_the_numbers_are_never_the_models():
    r = scribe.structure("Cornea clear both eyes." + REST, {})
    r.findings.refraction_od = "-9.00 sphere"
    r.evidence.append(scribe.Evidence(field="refraction_od", quote="Cornea clear both eyes"))
    R.clear(r)
    assert r.findings.refraction_od is None and not [e for e in r.evidence if e.field == "refraction_od"]


@pytest.mark.parametrize("said", ["MRx OD 2.75 OS 2.00.", "Refracted to 20/20 with -2.75 OD, 20/25 with -2.25 OS.", "MRx right eye minus 2 75, left eye minus 2 25.", "MRx OD -2.75 20/20 minus one, OS -2.25 20/25 minus two.", "MRx OD -2.75,-0.75 axis 190, OS -2.25.",
                                  "MRx OD -2.25 OS -1.75, 20/20 right 20/30 left.", "MRx OD -2.25 20/20 OS -1.75 20/20.", "MRx OD -2.25 OS -1.75 add +2.00."])
def test_the_technicians_numbers_never_answer_for_the_doctors(said):
    """What the doctor said could not be read, or says more than the technician measured: the technician's numbers used to be signed in silence."""
    tech = {"refraction_od": "-2.25 sphere", "refraction_os": "-1.75 sphere"}
    r = scribe.structure(said + REST, tech)
    assert [i for i in scribe.review(r, said + REST, tech) if i.code == R.CODE]
    assert R.questions(said + REST, scribe.Exam(**tech), tech)                                          # and at signing, where the note holds them
    assert not R.questions("MRx OD -2.25 OS -1.75." + REST, scribe.Exam(**tech), tech)


def test_its_vision_and_add_are_not_compared_with_the_technicians_numbers():
    text = "MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20, add +2.00." + REST
    r = scribe.structure(text, {})
    asked = scribe.review(r, text, {"va_sc_od": "20/80", "va_sc_os": "20/60", "va_cc_od": "20/40", "va_cc_os": "20/40", "iop_od": 15, "iop_os": 16})
    assert not [i.message for i in asked if i.kind in scribe.BLOCKING and (i.field or "")[:3] in ("va_", "iop")]


@pytest.mark.parametrize("text", ["MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20. " * 800, "minus 2.25 " * 3600, "refraction right eye " * 2000, "OD -2.25, " * 4000, "MRx OD -2.25 foo " * 2400, "the refraction is old, " * 1800,
                                  "MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20. Sorry, OD -2.50. " * 600])
def test_long_dictations_take_no_time(text):
    t = time.perf_counter()
    R.questions(text[:40000], scribe.Exam())
    assert time.perf_counter() - t < 2


# ---------- what is typed ----------

@pytest.mark.parametrize("typed, form", [
    ("-2.25-0.50x90", "-2.25 -0.50 x 090"), ("−2.25 −0.50 ×90", "-2.25 -0.50 x 090"), ("-2.25 – 0.50 x 90", "-2.25 -0.50 x 090"), ("-2.25 -0.50 90", "-2.25 -0.50 x 090"), ("-225 -050 x 090", "-2.25 -0.50 x 090"),
    ("plano", "plano"), ("0", "plano"), ("pl -.5x180", "plano -0.50 x 180"), ("-2.25 DS", "-2.25 sphere"), ("+1.00 add 2.50", "+1.00 sphere add +2.50"), ("+1.00 -0.75 x 5 add 2.50 J1+", "+1.00 -0.75 x 005 add +2.50 J1+"),
    ("-2.25 -0.50 x 090 20/20-1", "-2.25 -0.50 x 090 20/20 -1"), ("-2.25 -0.50 x 90 2 bo", "-2.25 -0.50 x 090 prism 2 BO"),
])
def test_typed_numbers_get_one_form(typed, form):
    assert R.tidy(typed) == form == R.tidy(form)


@pytest.mark.parametrize("typed, says", [
    ("-2.25 -0.50 x 190", "axis 190"), ("-2.25 -0.50 x 0", "axis"), ("-2.25 -0.50", "a cylinder needs its axis"), ("-2.30", "steps of 0.25"), ("2.25", "plus or minus"), ("-40", "power"),
    ("20/20", "write it like"), ("same", "write it like"), ("-20", "with its decimals"), ("-2.25 20/00", "write it like"), ("-2.25 -0.50 x 90 left", "write it like"),
])
def test_impossible_numbers_are_refused_by_name(typed, says):
    with pytest.raises(ValueError, match=says):
        R.tidy(typed)


# ---------- words added later ----------

def test_added_words_are_asked_about_once_and_never_write_over_it():
    base = "Cornea OU clear. Assessment: myopia OU. Plan: return 1 year."
    ai, mine, came, asked = add("MRx OD -2.25 OS -1.75.", base=base)
    assert mine.findings.refraction_od is None and not came["choices"] and [a.field for a in asked if "MRx" in str(a)] == ["refraction"]
    whole = base + " MRx OD -2.25 OS -1.75."
    assert R.questions(whole, mine.findings)
    signed = scribe.Exam(refraction_od="-2.25 sphere", refraction_os="-1.75 sphere")
    (q,) = R.questions(whole + " Refraction right eye is minus 2.75.", signed)
    assert "two different numbers" in q[2] or "note says OD -2.25" in q[2]


# ---------- the visit ----------

def visit(c, h, **kw):
    eid, pid, note, body = new_visit(c, h, **kw)
    body["billing"]["icd10_codes"] = [{"code": "H52.13", "description": "Myopia, bilateral", "eye": "OU"}]
    return eid, pid, note, body


def findings(env, eid):
    return owner_rows(env, "SELECT refraction_od, refraction_os FROM clinical_findings WHERE encounter_id = %s", eid)


def press(body, item):
    """What the button does: every line into its eye's box, in the place of what stands there."""
    return {**body, "findings": {**body["findings"], **{R.FIELDS[x["eye"]]: x["words"] for x in item["lines"]}}}


def test_dictated_numbers_reach_the_signed_note_and_the_next_visit(env, h):
    c = env["client"]
    eid, pid, note, body = visit(c, h, text="MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20, add +2.00. Assessment: myopia both eyes. Plan: return 1 year.")
    (item,) = [i for i in sign(c, h, eid, body).json()["detail"]["review"]["items"] if i["field"] == "refraction"]
    r = sign(c, h, eid, press(body, item))
    assert r.status_code == 200, r.text
    assert findings(env, eid) == [{"refraction_od": "-2.25 -0.50 x 090 add +2.00 20/20", "refraction_os": "-1.75 sphere add +2.00 20/20"}]
    signed = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"][-1]["content"]
    assert signed["findings"]["refraction_od"] == "-2.25 -0.50 x 090 add +2.00 20/20" and signed["provenance"]["refraction_od"]["source"] == "physician"
    new = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    assert c.get(f"/encounters/{new}", headers=h["provider"]).json()["context"]["last_refraction"]["os"] == "-1.75 sphere add +2.00 20/20"


def test_an_open_question_holds_the_signature_until_the_numbers_stand_in_the_note(env, h):
    c = env["client"]
    eid, _, _, body = visit(c, h, text="Right eye minus 2.25 minus 0.50 axis 90. Left eye minus 1.75. Assessment: myopia both eyes. Plan: return 1 year.")
    r = sign(c, h, eid, body)
    (item,) = [i for i in r.json()["detail"]["review"]["items"] if i["field"] == "refraction"]
    assert r.status_code == 422 and {x["eye"]: x["words"] for x in item["lines"]} == {"OD": "-2.25 -0.50 x 090", "OS": "-1.75 sphere"}
    one = {**body, "findings": {**body["findings"], "refraction_od": "-2.25 -0.50 x 090"}}
    r = sign(c, h, eid, one)      # one eye alone does not answer it
    assert [x["eye"] for i in r.json()["detail"]["review"]["items"] if i["field"] == "refraction" for x in i["lines"]] == ["OS"]
    r = sign(c, h, eid, {**one, "findings": {**one["findings"], "refraction_os": "-1.75"}})
    assert r.status_code == 200, r.text
    assert findings(env, eid)[0]["refraction_os"] == "-1.75 sphere"


def test_impossible_numbers_cannot_be_signed_or_confirmed_away(env, h):
    c = env["client"]
    eid, _, _, body = visit(c, h, text="Cornea clear both eyes. Assessment: myopia both eyes. Plan: return 1 year.")
    body["findings"]["refraction_od"] = "-2.25 -0.50 x 190"
    d = save(c, h, eid, body).json()["review"]
    body["working_revision"] = 1                                          # a draft may hold them
    (item,) = [i for i in d["open_items"] if i["field"] == "refraction_od"]
    assert "axis 190" in item["message"] and "confirm" not in item["actions"] and not d["assessment_missing"]
    r = sign(c, h, eid, {**body, "acknowledgements": [{"item_id": item["item_id"], "fingerprint": item["fingerprint"]}]})
    assert r.status_code == 422 and "axis 190" in r.text
    body["findings"]["refraction_od"] = "-2.25 -0.50 x 19"
    assert sign(c, h, eid, body).status_code == 200


def test_the_technicians_numbers_are_read_kept_and_compared(env, h):
    c = env["client"]
    eid, _, _, body = visit(c, h, text="MRx OD -2.50 OS -1.75. Assessment: myopia both eyes. Plan: return 1 year.", tech={"refraction_od": "-2.25", "refraction_os": "-1.75 ds"})
    assert findings(env, eid) == [{"refraction_od": "-2.25 sphere", "refraction_os": "-1.75 sphere"}]
    bad = c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"refraction_od": "-2.25 -0.50"})
    assert bad.status_code == 422 and "needs its axis" in bad.text
    assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"refraction_od": "-3.00"}).status_code == 409      # never written over in silence
    (item,) = [i for i in sign(c, h, eid, body).json()["detail"]["review"]["items"] if (i["field"] or "").startswith("refraction")]
    assert "note says OD -2.25" in item["message"] and [(x["eye"], x["words"], x["instead"]) for x in item["lines"]] == [("OD", "-2.50 sphere", "-2.25 sphere")]
    r = sign(c, h, eid, press(body, item))                                # refined by the doctor: one press, no second question
    assert r.status_code == 200 and findings(env, eid)[0]["refraction_od"] == "-2.50 sphere"
    eid, _, _, body = visit(c, h, text="MRx OD -2.50 OS -1.75. Assessment: myopia both eyes. Plan: return 1 year.", tech={"refraction_od": "-2.25 add +2.00", "refraction_os": "-1.75"})
    (item,) = [i for i in sign(c, h, eid, body).json()["detail"]["review"]["items"] if (i["field"] or "").startswith("refraction")]
    (item,) = [i for i in sign(c, h, eid, press(body, item)).json()["detail"]["review"]["items"] if (i["field"] or "").startswith("refraction")]
    assert item["kind"] == "contradiction" and "add +2.00" in item["message"]                          # the add would be gone
    eid, _, _, body = visit(c, h, text="Cornea clear both eyes. Assessment: myopia both eyes. Plan: return 1 year.", tech={"refraction_od": "-2.25"})
    r = sign(c, h, eid, {**body, "findings": {**body["findings"], "refraction_od": "-2.75"}})             # typed over it, never dictated
    assert r.status_code == 422 and "technician recorded" in r.text


def test_the_technicians_numbers_alone_reach_the_signed_note(env, h):
    c = env["client"]
    eid, _, _, body = visit(c, h, text="Cornea clear both eyes. Assessment: myopia both eyes. Plan: return 1 year.", tech={"refraction_od": "-2.25", "refraction_os": "plano"})
    assert sign(c, h, eid, body).status_code == 200
    assert c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"][-1]["content"]["findings"]["refraction_od"] == "-2.25 sphere"


def test_a_reading_fault_becomes_a_question_never_a_lost_dictation(monkeypatch):
    monkeypatch.setattr(R, "_region", lambda *a: 1 / 0)
    od, os, ask, _ = read("MRx OD -2.25 OS -1.75." + REST)
    assert not od and not os and "MRx OD -2.25 OS -1.75." in ask


@pytest.mark.parametrize("name", ["Pressures are 25 and 26, {}, cornea clear", "Vision 20/80 right 20/60 left, IOP OD 25 OS 26, {}", "{}, vision 20/80 right 20/60 left, pressure 25 right 26 left", "IOP OD - 25, OS - 26, {}"])
def test_a_refraction_in_the_same_sentence_hides_no_contradiction(name):
    """The technician measured something else: comma-only speech lost that question for one in thirteen sentences."""
    base = {"va_sc_od": "20/20", "va_sc_os": "20/20", "iop_od": 15, "iop_os": 16}

    def asked(text):
        r = scribe.structure(text, base)
        return {i.field for i in scribe.review(r, text, base) if i.kind in ("contradiction", "uncertain") and (i.field or "")[:3] in ("va_", "iop")}
    for mrx in ("MRx OD -2.25 OS -1.75", "Refraction OD plano 20/40 OS plano 20/40"):
        assert asked(name.format(mrx) + "." + REST) >= asked(name.format("pupils equal") + "." + REST) != set()


@pytest.mark.parametrize("a, b, equal", [("-2.25 +0.50 x 090", "-1.75 -0.50 x 180", True), ("-2.25", "-2.25 add +2.00 20/20", True), ("-2.25", "+2.25", False), ("-2.25 -0.50 x 090", "-2.25 -0.50 x 080", False), ("-2.25 add +2.00", "-2.25 add +2.50", False), ("balance", "plano", False)])
def test_the_same_glasses_written_two_ways(a, b, equal):
    assert R.same(R.parse(a), R.parse(b)) is equal


def test_numbers_changed_by_hand_are_asked_about_once(env, h):
    """A sign or an eye flipped by hand is a wrong pair of glasses: it was signed without a word."""
    c = env["client"]
    eid, _, _, body = visit(c, h, text="MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20. Assessment: myopia both eyes. Plan: return 1 year.")
    body = {**body, "findings": {**body["findings"], "refraction_os": "-1.75 20/20"}}
    r = sign(c, h, eid, {**body, "findings": {**body["findings"], "refraction_od": "+2.25 -0.50 x 090 20/20"}})
    (item,) = [i for i in r.json()["detail"]["review"]["items"] if (i["field"] or "").startswith("refraction")]
    assert r.status_code == 422 and "but the note says OD +2.25 -0.50 x 090 20/20" in item["message"] and "confirm" in item["actions"]
    r = sign(c, h, eid, {**body, "findings": {**body["findings"], "refraction_od": "-2.75 +0.50 x 180 20/20"}})        # the same glasses with a plus cylinder
    assert r.status_code == 200, r.text


def test_the_same_numbers_from_the_technician_and_the_doctor_are_no_question(env, h):
    c = env["client"]
    tech = {"refraction_od": "-2.25", "refraction_os": "-1.75"}
    eid, _, _, body = visit(c, h, text="MRx OD -2.25 OS -1.75. Assessment: myopia both eyes. Plan: return 1 year.", tech=tech)
    assert sign(c, h, eid, body).status_code == 200
    eid, _, _, body = visit(c, h, text="Right eye minus 2.25, left eye minus 1.75. Assessment: myopia both eyes. Plan: return 1 year.", tech=tech)
    assert sign(c, h, eid, body).status_code == 200                                                    # said without its name, and on file
    eid, _, _, body = visit(c, h, text="MRx OD -2.25 OS -1.75. Assessment: myopia both eyes. Plan: return 1 year.", tech={**tech, "refraction_od": "-2.25 add +2.00"})
    assert sign(c, h, eid, body).status_code == 200                                                    # the technician's line says more, and it is the one in the note


M = "MRx OD -2.25 -0.50 x 90 20/20, OS -1.75 20/20."


@pytest.mark.parametrize("said", [
    f"{M} That refraction was her husband's.", f"{M} That was last year's refraction.", f"{M} Ignore that refraction.", f"{M} She did not tolerate the cylinder, sphere only.", f"{M} No cylinder in the final prescription.",
    f"Here is last year's refraction. {M}", f"I am reading her old prescription. {M}", f"Outside optometry exam from March. {M}", f"{M} Patient is happy with these. She would like that. Not a contact wearer. Swap the eyes.",
    "refraction right eye minus 2.25 left eye minus 1.75 cornea clear both eyes anterior chamber deep and quiet both eyes iris flat lens two plus nuclear sclerosis both eyes macula flat vessels normal periphery flat oh wait the glasses numbers are for the other eye."])
def test_whatever_may_take_the_numbers_back_stands_on_the_card(said):
    """The lines may be offered, but never without the words that speak against them (third review: "That was last year's refraction." was not shown)."""
    ask = read(said + REST)[2]
    odd = [x for x in ("husband", "last year", "Ignore", "tolerate", "No cylinder", "old prescription", "Outside", "Swap", "other eye") if x in said]
    assert ask and all(x in str(ask) for x in odd)


@pytest.mark.parametrize("said", [
    "MRx right eye minus 2.25 minus 0.50 axis 90, no, axis 80, left eye minus 1.75.", "MRx right eye minus 2.25 minus 0.50 axis 90, sorry, axis 80, left eye minus 1.75.", "MRx right eye minus 2.25 minus 0.50 axis 90, make that 80, left eye minus 1.75.",
    "MRx right eye minus 2.25 minus 0.50 axis 90, wait, 80, left eye minus 1.75.", "MRx OD -2.25 OS -1.75 add 2.50, no, 2.25.", "MRx OD -2.25 20/20, no, 20/30, OS -1.75 20/20.", "MRx right eye minus 2.25, left eye minus 2 no wait the other way around.",
    "MRx right eye minus 2.25, left eye minus 1.75, swap those.", "MRx right eye minus 2.25, left eye minus 1.75, and those are reversed.", f"{M} Add 2.50. Cornea clear. Make the add 2.25.", f"{M} Add 2.50. Cornea clear. The add should be 2.25.",
    f"{M} Eyes are backwards.", f"{M} Swap those, same for the pressures.", "Refraction shows a change of minus 0.50 in both eyes.", "Refraction shows an increase of minus 0.25 OU.", "Refraction more myopic by minus 0.75 in the right eye.",
    "MRx right eye minus 2.25 minus 0.50 axis 90, left eye minus 2.50 with the same cylinder at 85.", "MRx OD -2.25 -0.50 x 90, OS -2.25, same cylinder and axis.", "Prism glasses, 4 base out in each eye.", "Glasses check: right lens minus 3.00, left lens minus 2.75."])
def test_no_line_is_offered_beside_a_correction_or_a_change(said):
    od, os, ask, offered = read(said + REST)
    assert not od and not os and ask and not offered


@pytest.mark.parametrize("said", ["MRx OD -2.25 -0.50 x 90, OS same.", "Refraction right eye -2.25 -0.50 x 90. Left eye the same.", "MRx OD -2.25 -0.50 x 90, same on the left.", "MRx OD -2.25 (cataract), OS -0.25 (IOL)."])
def test_an_eye_that_was_named_is_not_lost_behind_the_other(said):
    """One press files the right eye; the question stays until the left eye is written or the physician says to leave it."""
    text = said + REST
    _, _, ask, offered = read(text)
    assert set(offered) == {"OD"} and "no line for OS" in str(ask)
    note = scribe.structure(text, {}).findings.model_copy(update={"refraction_od": offered["OD"]})
    assert "no line for OS" in str(R.questions(text, note)) and R.lines(text, note)[0] == []
    assert not R.questions(text, note.model_copy(update={"refraction_os": "-1.75 sphere"}))


@pytest.mark.parametrize("said", ["Motility minus 1 abduction right eye, minus 2 left eye.", "Lesion in the visual axis, 2 mm.", "Esotropia 10 prism diopters base out with glasses.", "MRx OD -2.25 20/20, OS prosthesis."])
def test_no_reason_to_doubt(said):
    ask, offered = read(said + REST)[2:]
    assert offered and "(" not in str(ask).split("not in the note")[-1] if "MRx" in said else not ask


@pytest.mark.parametrize("said, behind", [("MRx OD -2.25 OS -1.75. She should be seen in 1 year.", "She should be seen in 1 year."), ("MRx OD -2.25 20/20. Left eye NLP.", "Left eye NLP.")])
def test_the_sentence_right_behind_is_shown_and_the_line_still_offered(said, behind):
    """Whatever it says: a list of harmless ones was tried, and remarks with a number in them went missing."""
    ask, offered = read(said + REST)[2:]
    assert offered["OD"].startswith("-2.25 sphere") and f'(also said: "{behind}")' in str(ask)


@pytest.mark.parametrize("later", ["Refraction right eye minus 2.75 minus 0.50.", "Right eye 2.75 minus 0.75 axis 80.", "MRx OD 2.75 OS 2.00.", "Refraction minus 2.75.", "Autorefraction OD -2.75 OS -2.25.", "MRx OD -2.75.", "Add plus 2.50."])
def test_words_added_after_the_press_are_not_answered_by_it(later):
    """The numbers stand in the note by the physician's press; what is said afterwards was not on the screen then."""
    def pressed(m):
        m.findings.refraction_od, m.findings.refraction_os = "-2.25 -0.50 x 090 20/20", "-1.75 sphere 20/20"
    base = f"Cornea OU clear. {M} Assessment: myopia OU. Plan: return 1 year."
    def seen(words):                                                     # signing judges the glasses numbers on the note as it stands
        _, mine, _, asked = add(words, base=base, edit=pressed)
        assert mine.findings.refraction_od == "-2.25 -0.50 x 090 20/20"
        return str([i.message for i in asked if i.code != R.CODE] + R.questions(base + "\n" + words, mine.findings))
    assert later[:-1] in seen(later)
    assert "MRx" not in seen("MRx OD -2.25 -0.50 x 90 20/20.")               # what the note holds already is no question


@pytest.mark.parametrize("later", ["These are from 3 years ago.", "That was two years ago.", "The optician measured these 2 months ago.", "Those are not hers, they belong to patient 12.", "Those are her 12 year old daughter's numbers.", "That is 2.75, not 2.25.",
                                   "I said 90, it is 80.", "Make it 2.50.", "Change it to 2.50.", "That was before her cataract surgery.", "Cataract makes this unreliable.", "Vision with these numbers was poor.", "Vision better with 2.50 on the right.",
                                   "Lenscrafters.", "Sign error.", "Dropped the cylinder.", "Vision got worse with that.", "IOP 15 OU. On recheck right 2.50.", "Needs 2.50 for reading.", "No smoking. Lives alone. Her mother says hello. No allergies. That is from work. No pain. No flashes. Those are her husband's numbers."])
def test_a_remark_with_a_number_or_another_topic_in_it_is_shown_too(later):
    """Fourth review: "These are from 3 years ago." was left off the card because it holds a number."""
    ask = read(f"{M} {later}{REST}")[2]
    assert later.split(". ")[-1].rstrip(".") in str(ask).split("also said")[1]


@pytest.mark.parametrize("later", ["Left is right.", "I confused the eyes.", "Left and right need to trade places.", "Swap the eyes."])
def test_changed_eyes_offer_no_line(later):
    ask, offered = read(f"{M} {later}{REST}")[2:]
    assert ask and not offered


@pytest.mark.parametrize("later", ["Same on the left.", "The other eye is the same.", "Cornea clear. Left eye the same refraction.", "IOP 15 both eyes. Left refraction 1.75."])
def test_the_other_eye_said_in_a_sentence_of_its_own(later):
    ask, offered = read(f"Refraction right eye minus 2.25. {later}{REST}")[2:]
    assert "no line for OS" in str(ask) and set(offered) == {"OD"}


@pytest.mark.parametrize("said, ask", [("MRx 2.25/1.75.", True), ("With minus 2.25 the right eye sees 20/20, with minus 1.75 the left sees 20/20.", True), ("Pterygium 2 mm at axis 180.", False), ("Myopia progressed by minus 0.50 since last year.", False)])
def test_two_that_were_silent_and_two_that_stay_so(said, ask):
    assert bool(read(said + REST)[2]) == ask


def test_an_order_for_drops_is_no_swap_of_the_eyes():
    assert len(read(f"{M} Swap timolol for brimonidine both eyes.{REST}")[3]) == 2
