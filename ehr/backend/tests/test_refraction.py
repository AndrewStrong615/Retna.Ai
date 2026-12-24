"""Glasses measurements (app/refraction.py, audit C12.2). They used to vanish from the signed note without a question: now every dictated refraction is in the note
or is asked about, and nothing is filed that was not said plainly. First the reader alone, then the visit on a real PostgreSQL. Synthetic patients only."""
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


# ---------- what is filed ----------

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
])
def test_a_plain_refraction_is_filed_for_each_eye(said, od, os):
    assert read(said + REST) == (od, os, None, {})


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
])
def test_whatever_is_not_plain_is_asked_about_and_never_filed(said, lines):
    od, os, ask, offered = read(said + REST)
    assert not od and not os and ask
    assert lines is None or offered == lines


@pytest.mark.parametrize("said", [
    "Lens 2 plus NS both eyes. Vision 20/25 minus 2 right eye.", "Refraction deferred. Lens plus 2 NS OD.", "Trace cell OS.", "IOL OD SN60WF +21.5 D.", "Toric IOL axis 92 OD.",
    "Plan cataract surgery right eye with a plus 21.5 lens, target minus 0.25.", "Start timolol 0.5% twice a day OU. Add brimonidine.", "New glasses prescription given today.", "Pressure 15 right 16 left.",
    "Cup to disc 0.4 right, 0.5 left.", "Add dorzolamide twice a day both eyes.",
])
def test_what_is_no_refraction_raises_nothing(said):
    assert read(said + REST) == (None, None, None, {})


def test_the_numbers_are_never_the_models():
    r = scribe.structure("Cornea clear both eyes." + REST, {})
    r.findings.refraction_od = "-9.00 sphere"
    r.evidence.append(scribe.Evidence(field="refraction_od", quote="Cornea clear both eyes"))
    R.fill(r, "MRx OD -2.25 OS -1.75.", scribe.Evidence)
    assert (r.findings.refraction_od, r.findings.refraction_os) == ("-2.25 sphere", "-1.75 sphere")
    assert [e.quote for e in r.evidence if e.field == "refraction_od"] == ["OD -2.25"]


def test_its_vision_and_add_are_not_compared_with_the_technicians_numbers():
    text = "MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20, add +2.00." + REST
    r = scribe.structure(text, {})
    asked = scribe.review(r, text, {"va_sc_od": "20/80", "va_sc_os": "20/60", "va_cc_od": "20/40", "va_cc_os": "20/40", "iop_od": 15, "iop_os": 16})
    assert not [i.message for i in asked if i.kind in scribe.BLOCKING and (i.field or "")[:3] in ("va_", "iop", "ref")]


@pytest.mark.parametrize("text", ["MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20. " * 800, "minus 2.25 " * 3600, "refraction right eye " * 2000, "OD -2.25, " * 4000])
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
    ("20/20", "write it like"), ("same", "write it like"), ("-2.25 -0.50 x 90 left", "write it like"),
])
def test_impossible_numbers_are_refused_by_name(typed, says):
    with pytest.raises(ValueError, match=says):
        R.tidy(typed)


# ---------- words added later ----------

def test_added_words_file_it_and_never_write_over_it():
    base = "Cornea OU clear. Assessment: myopia OU. Plan: return 1 year."
    _, mine, came, asked = add("MRx OD -2.25 OS -1.75.", base=base)
    assert (mine.findings.refraction_od, mine.findings.refraction_os) == ("-2.25 sphere", "-1.75 sphere") and not asked
    base = "Cornea OU clear. MRx OD +2.25 OS -1.75. Assessment: myopia OU. Plan: return 1 year."
    ai, mine, came, asked = add("MRx OD -2.25.", base=base)
    assert ai.findings.refraction_od == mine.findings.refraction_od == "+2.25 sphere"      # the sign alone is another lens
    assert asked and [c["new"] for c in came["choices"]] == ["-2.25 sphere"]


# ---------- the visit ----------

def visit(c, h, **kw):
    eid, pid, note, body = new_visit(c, h, **kw)
    body["billing"]["icd10_codes"] = [{"code": "H52.13", "description": "Myopia, bilateral", "eye": "OU"}]
    return eid, pid, note, body


def findings(env, eid):
    return owner_rows(env, "SELECT refraction_od, refraction_os FROM clinical_findings WHERE encounter_id = %s", eid)


def test_dictated_numbers_reach_the_signed_note_and_the_next_visit(env, h):
    c = env["client"]
    eid, pid, note, body = visit(c, h, text="MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 20/20, add +2.00. Assessment: myopia both eyes. Plan: return 1 year.")
    r = sign(c, h, eid, body)
    assert r.status_code == 200, r.text
    assert findings(env, eid) == [{"refraction_od": "-2.25 -0.50 x 090 add +2.00 20/20", "refraction_os": "-1.75 sphere add +2.00 20/20"}]
    signed = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"][-1]["content"]
    assert signed["findings"]["refraction_od"] == "-2.25 -0.50 x 090 add +2.00 20/20" and signed["provenance"]["refraction_od"]["source"] == "dictation"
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
    r = sign(c, h, eid, body)
    (item,) = [i for i in r.json()["detail"]["review"]["items"] if i["field"] == "refraction_od"]
    assert item["kind"] == "contradiction" and "-2.25" in item["message"] and "-2.50" in item["message"]


def test_the_technicians_numbers_alone_reach_the_signed_note(env, h):
    c = env["client"]
    eid, _, _, body = visit(c, h, text="Cornea clear both eyes. Assessment: myopia both eyes. Plan: return 1 year.", tech={"refraction_od": "-2.25", "refraction_os": "plano"})
    assert sign(c, h, eid, body).status_code == 200
    assert c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"][-1]["content"]["findings"]["refraction_od"] == "-2.25 sphere"
