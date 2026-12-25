"""The visit assistant listens along (app/listen.py): what was said, against this patient's chart. It names clear differences, is silent about everything else, and writes nothing."""
import datetime as dt
import json
import re
import time

import psycopg
import pytest

from app import each_eye, listen, scribe, treatments
from app import scribe_review as sr
from app.listen import Chart, claims, stopped_before
from tests.test_asked_again import everything
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_needless_questions import VISITS, draft
from tests.test_phase1 import env, pytestmark  # noqa: F401

DAY = dt.date(2026, 12, 25)


def ago(days):
    return DAY - dt.timedelta(days=days)


CHART = Chart(DAY, [{"substance": "penicillin", "reaction": "rash"}, {"substance": "sulfa", "reaction": None}], {"OD": (24.0, ago(60)), "OS": (16.0, ago(60))},
              [{"code": "67028", "name": "Intravitreal injection", "eye": "OD", "on": ago(56), "drug": "faricimab (Vabysmo)"}, {"code": "66984", "name": "Cataract surgery", "eye": "OS", "on": ago(400), "drug": None},
               {"code": "66821", "name": "YAG capsulotomy", "eye": "OS", "on": ago(200), "drug": None}],
              [{"name": "Brimonidine 0.2%", "eye": "OU", "stopped_reason": "redness and itching", "on": ago(300)}, {"name": "Prednisolone", "eye": "OD", "stopped_reason": "course finished", "on": ago(90)}])


@pytest.mark.parametrize("said, about, file", [
    ("No known drug allergies.", "Allergies", "penicillin (rash), sulfa"), ("NKDA.", "Allergies", "sulfa"), ("She denies any allergies.", "Allergies", "sulfa"), ("No allergy to penicillin.", "Allergies", "penicillin (rash)"),
    ("Last pressure was 18 in the right eye.", "Right eye, last pressure", "24"), ("Pressure was 15 OD at the last visit.", "Right eye, last pressure", "24"), ("Last IOP 24 right and 22 left.", "Left eye, last pressure", "16"),
    ("Last pressure 12.", "Last pressure", "right eye 24, left eye 16"),
    ("Last injection 4 weeks ago.", "Last injection", "Vabysmo"), ("4 weeks since last Vabysmo right eye.", "Last injection", "Oct 30, 2026"), ("Last injection was Eylea, right eye.", "Last injection", "Vabysmo"),
    ("Last shot three months ago right eye.", "Last injection", "Vabysmo"),
    ("Never had an injection in the right eye.", "Earlier treatment", "Vabysmo"), ("No prior laser.", "Earlier treatment", "YAG capsulotomy, left eye"), ("No history of cataract surgery.", "Earlier treatment", "Cataract surgery"),
    ("Treatment naive, right eye.", "Earlier treatment", "Intravitreal"), ("She has never had surgery.", "Earlier treatment", "Cataract surgery, left eye"),
])
def test_what_does_not_fit_the_chart_is_named(said, about, file):
    found = claims(f"Here for a check. {said} Lids normal.", CHART)
    assert [x["about"] for x in found] == [about] and file in found[0]["file"]


@pytest.mark.parametrize("said", [
    "No known drug allergies except penicillin.", "No allergies to latex.", "No new allergies.", "Denies allergic symptoms.", "No known allergies? I will ask.",
    "Last pressure was 24 in the right eye.", "Last pressure was 23 in the right eye.", "Last pressure 16 left, today 22.", "Last pressure at Dr. Smith's office was 18.", "Last pressure 24 and 16, today 14 and 12.",
    "Highest pressure last visit was 30.", "Last pressure was 18, sorry, 24 right eye.", "Target pressure is 15.", "Last pressure was 18. Sorry, 24, right eye.",
    "Last injection 8 weeks ago.", "Last injection two months ago right eye.", "Last injection was Vabysmo.", "8 weeks since the last injection.", "Return in 4 weeks for the next injection.",
    "Patient reports the last injection was 6 months ago elsewhere.", "Last injection in the left eye was 3 weeks ago.",
    "No prior injection in the left eye.", "No prior laser in the right eye.", "Mother never had surgery.", "No history of surgical complications.", "No prior surgery right eye.",
])
def test_what_fits_or_is_not_about_this_chart_is_left_alone(said):
    assert claims(f"Here for a check. {said} Lids normal.", CHART) == []


def test_nothing_on_file_says_nothing():
    assert claims("No known allergies. Last pressure was 18. Last injection 4 weeks ago. Never had surgery.", Chart(DAY)) == []


@pytest.mark.parametrize("name, sig, want", [("Alphagan P", "twice a day", True), ("brimonidine", "three times a day", True), ("Combigan", "twice a day", True), ("prednisolone acetate", "four times a day", False), ("timolol", "twice a day", False),
                                             ("brimonidine", "stop", False)])
def test_a_drug_that_made_trouble_before(name, sig, want):
    found = stopped_before([scribe.MedDraft(name=name, eye="OU", sig=sig)], CHART)
    assert bool(found) == want and (not want or "redness and itching" in found[0]["file"] and found[0]["on"] == str(ago(300)))


def turned(t):
    return re.sub(r"\b(right|left|OD|OS)\b", lambda m: {"right": "left", "left": "right", "OD": "OS", "OS": "OD"}[m[1]], t)


@pytest.mark.parametrize("days, noticed", [(120, 7), (7, 12)])
def test_the_38_patients_come_back_and_the_words_arrive_one_by_one(days, noticed):
    """The same dictation again, looked at after every sentence: nothing is ever said. With right and left exchanged, some of it cannot be."""
    needless, found, slowest = set(), 0, 0
    for name, x in VISITS.items():
        d, on, base = draft(x), ago(days), x.get("base") or {}
        dx = [{"code": c.code, "description": c.description, "eye": c.eye, "on": on} for c in d.billing.icd10_codes]
        p = each_eye.Past(DAY, [each_eye.visit(on, d.findings.model_dump(), {"billing": d.billing.model_dump()}, [])], [{**t, "on": on} for t in treatments.done(d.billing.procedures)], dx)
        for text, tech in ((x["say"], base), (turned(x["say"]), {k[:-2] + each_eye.OTHER[k[-2:]] if k[-3:] in ("_od", "_os") else k: v for k, v in base.items()})):
            for _, end in sr.sentences(text) if text == x["say"] else [(0, len(text))]:
                t = time.perf_counter()
                heard = scribe.offline(text[:end])
                facts = each_eye.today({**tech, **heard.findings.model_dump()}, heard.billing, heard.orders, p)
                slowest = max(slowest, time.perf_counter() - t)
                if text == x["say"]:
                    needless |= {name} if facts else set()
            found += bool(facts) and text != x["say"]
    assert not needless and found >= noticed and slowest < 1, (needless, found, slowest)


def test_long_and_odd_input_is_quick():
    for text in ("No known allergies except that " * 2500, "last pressure 18 right eye " * 3000, "never had " * 9000, "last injection " * 6000, "a" * 100_000, "18 " * 30_000):
        t = time.perf_counter()
        claims(text, CHART)
        assert time.perf_counter() - t < 2, text[:30]


# ---------- through the server ----------

IOL = {"lens_od": "PCIOL centered", "lens_os": "2+ nuclear sclerosis", "iop_od": 24, "iop_os": 16}


def last_time(env, h, findings=IOL, pid=None, status="signed", day="2026-08-03", fixed=None):  # noqa: F811
    eid, pid, _, _ = new_visit(env["client"], h, pid=pid)
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("INSERT INTO clinical_findings (encounter_id, clinic_id) SELECT encounter_id, clinic_id FROM encounters WHERE encounter_id = %s ON CONFLICT DO NOTHING", (eid,))
        conn.execute(f"UPDATE clinical_findings SET {', '.join(f'{k} = %s' for k in findings)} WHERE encounter_id = %s", (*findings.values(), eid))
        note = lambda kind, content: conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content) SELECT clinic_id, encounter_id, %s, %s, '', %s FROM encounters WHERE encounter_id = %s",  # noqa: E731
                                                  (90 + (kind != "signed"), kind, json.dumps(content), eid))
        if status == "signed":
            note("signed", {"billing": {"icd10_codes": []}})
        conn.execute("UPDATE encounters SET date_of_service = %s" + (", status = 'signed', signed_at = now(), signed_by = provider_id" if status == "signed" else "") + " WHERE encounter_id = %s", (day, eid))
        if fixed:
            note("amendment", {"text": fixed})
    return pid, eid


def visit(env, h, pid):  # noqa: F811
    return env["client"].post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]


def heard(env, h, eid, text, who="provider", **note):  # noqa: F811
    r = env["client"].post(f"/encounters/{eid}/listen", headers=h[who], json={"transcript": text, **note})
    assert r.status_code == 200, r.text
    return r.json()["facts"]


def test_the_visit_hears_what_the_chart_knows_and_writes_nothing(env, h):  # noqa: F811
    c = env["client"]
    pid, _ = last_time(env, h)
    assert c.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "sulfa"}).status_code in (200, 201)
    eid, before = visit(env, h, pid), None
    before = everything(env)
    lens = heard(env, h, eid, "Lens OD 2+ nuclear sclerosis.")
    assert [(x["about"], x["on"]) for x in lens] == [("Right eye, lens", "2026-08-03")] and "PCIOL centered" in lens[0]["file"] and "nuclear sclerosis" in lens[0]["said"] and "wrong" not in json.dumps(lens)
    assert heard(env, h, eid, "Lens OD 2+ nuclear sclerosis.")[0]["id"] == lens[0]["id"]                    # the page knows it again
    assert heard(env, h, eid, "Lens OD PCIOL centered. Lens OS 2+ nuclear sclerosis.") == []
    drug = heard(env, h, eid, "No known drug allergies. Last pressure was 15 right eye. Assessment: glaucoma. Plan: start acetazolamide 250 mg twice a day.")
    assert {x["about"] for x in drug} == {"Drug check", "Allergies", "Right eye, last pressure"}
    assert everything(env) == before


def test_once_there_is_a_note_the_note_counts(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    eid, _, _, body = new_visit(env["client"], h, pid=pid, text="Last pressure was 15 right eye. Lens OD 2+ nuclear sclerosis. Assessment: cataract. Plan: observe. Return in 4 months.")
    note = {k: body[k] for k in ("findings", "billing", "orders", "medications")}
    about = lambda: {x["about"] for x in heard(env, h, eid, "", **note)}      # noqa: E731
    assert about() == {"Right eye, lens"}                                   # the dictation said something of the last pressure, but nobody could take that back any more; the note says nothing of it
    note["findings"] = {**note["findings"], "lens_od": "PCIOL centered", "assessment_text": "Cataract. Last pressure was 15 right eye."}
    assert about() == {"Right eye, last pressure"}
    note["findings"]["assessment_text"] = "Cataract. Last pressure was 24 right eye."
    assert about() == set()                                                 # put right on the screen


@pytest.mark.parametrize("what", ["another patient", "open", "cancelled", "later", "corrected"])
def test_what_is_not_this_eyes_signed_past_does_not_count(env, h, what):  # noqa: F811
    pid, old = last_time(env, h, status="signed" if what in ("another patient", "later", "corrected") else "open", day="2099-01-01" if what == "later" else "2026-08-03", fixed="Right and left were reversed." if what == "corrected" else None)
    if what == "cancelled":
        with psycopg.connect(env["owner"], autocommit=True) as conn:
            conn.execute("UPDATE encounters SET status = 'cancelled', cancelled_at = now(), cancelled_by = provider_id, cancel_reason = 'opened by mistake' WHERE encounter_id = %s", (old,))
    if what == "another patient":
        pid = new_visit(env["client"], h)[1]
    assert heard(env, h, visit(env, h, pid), "Lens OD 2+ nuclear sclerosis.") == []


def test_a_drug_taken_off_because_of_trouble_is_named_when_it_comes_back(env, h):  # noqa: F811
    c, pid = env["client"], last_time(env, h)[0]
    r = c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": "Brimonidine 0.2%", "eye": "OU", "sig": "twice a day"})
    assert r.status_code in (200, 201), r.text
    med = owner_rows(env, "SELECT med_id FROM medications WHERE patient_id = %s", pid)[0]["med_id"]
    r = c.post(f"/medications/{med}/stop", headers=h["technician"], json={"reason": "eyes red and burning"})
    assert r.status_code == 200, r.text
    x = heard(env, h, visit(env, h, pid), "Assessment: glaucoma. Plan: start brimonidine twice a day both eyes.")
    assert ["burning" in f["file"] for f in x] == [True]
    # the note's plan still says it while the prescription is only a question: that is when it matters; taken out of the plan, the line goes
    eid, _, _, body = new_visit(c, h, pid=pid, text="Assessment: glaucoma. Plan: observe.")
    note = {k: body[k] for k in ("findings", "billing", "orders")} | {"medications": []}
    note["findings"] = {**note["findings"], "plan_text": "start brimonidine twice a day both eyes"}
    assert [f["about"] for f in heard(env, h, eid, "", **note) if "burning" in f["file"]] == ["Stopped before"]
    for plan in ("No brimonidine, it burned.", "Start brimonidine twice a day both eyes. Never mind.", "Start brimonidine twice a day both eyes. Return in 3 months. She declined the drop.",
                 "Start brimonidine twice a day both eyes. Schedule SLT. Do not start the drop.", "Backup plan: start brimonidine twice a day both eyes.", "Start brimonidine twice a day both eyes. Start latanoprost instead at bedtime."):
        note["findings"]["plan_text"] = plan
        assert not [f for f in heard(env, h, eid, "", **note) if "burning" in f["file"]], plan


def test_only_the_visits_own_physician_and_only_while_it_is_open(env, h):  # noqa: F811
    pid, old = last_time(env, h)
    c, eid = env["client"], visit(env, h, pid)
    for who in ("technician", "biller", "frontdesk", "admin"):
        assert c.post(f"/encounters/{eid}/listen", headers=h[who], json={"transcript": "x"}).status_code == 403
    assert c.post(f"/encounters/{old}/listen", headers=h["provider"], json={"transcript": "x"}).status_code == 409


def test_a_fault_never_interrupts_the_dictation(env, h, monkeypatch):  # noqa: F811
    monkeypatch.setattr(listen, "claims", lambda *a: 1 / 0)
    assert heard(env, h, visit(env, h, last_time(env, h)[0]), "Lens OD 2+ nuclear sclerosis.") == []


def test_the_paid_model_is_never_asked(env, h, monkeypatch):  # noqa: F811
    eid = visit(env, h, last_time(env, h)[0])
    monkeypatch.setenv("SCRIBE_PROVIDER", "anthropic")
    monkeypatch.setattr(scribe, "_claude", lambda *a: pytest.fail("the paid model was asked"))
    assert heard(env, h, eid, "Lens OD 2+ nuclear sclerosis.")


def test_listening_does_not_fill_the_log(env, h):  # noqa: F811
    pid, old = last_time(env, h)
    eid = visit(env, h, pid)
    q = "SELECT count(*) AS n FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s AND detail->>'route' LIKE '%%listen%%'"
    for text in ("Lens OD clear.", "Lens OD clear. Lens OS clear.", "Lens OD clear. Lens OS clear. Cornea clear OU."):
        heard(env, h, eid, text)
    assert owner_rows(env, q, old)[0]["n"] == 1


def test_an_injection_too_soon():
    shot = "Intravitreal injection"
    of = lambda *mods: [scribe.Code(code="67028", description=shot, modifiers=list(mods))]      # noqa: E731
    chart = lambda given: listen.Chart(DAY, given=[{"code": "67028", "name": shot, "eye": e, "on": ago(n), "drug": d} | (more[0] if more else {}) for e, n, d, *more in given])      # noqa: E731
    lines = lambda mods, text, *given, pressed=(): [(f["about"], f["file"], f["on"]) for f in listen.too_soon(of(*mods), text, chart(given), [treatments.Detail(code="67028", eye=e, drug=d) for e, d in pressed])]      # noqa: E731
    left = ("OS", 13, "aflibercept (Eylea)")
    assert lines(["LT"], "Eylea left eye today.", left) == [("Left eye, injection", "aflibercept (Eylea), 13 days before this visit", str(ago(13)))]
    assert lines(["50"], "Avastin both eyes today.", left, ("OD", 40, "bevacizumab"))[0][0] == "Left eye, injection"
    assert lines(["LT"], "Injection left eye today.", left, pressed=[("OS", "faricimab (Vabysmo)")]) and lines(["LT"], "Eylea left eye today.", ("OS", 10, None, {"code": None, "name": "Avastin injection"}))
    # other drugs that are only spoken of
    for more in ("On methotrexate for rheumatoid arthritis.", "Had Ozurdex in 2023.", "Allergic to vancomycin.", "Dexamethasone ointment at night.", "Consider Ozurdex next time.", "Syfovre right eye."):
        assert lines(["LT"], f"{more} Eylea left eye today.", left), more
    assert lines(["LT"], "Eylea left eye today.", left, ("OS", 6, "triamcinolone (Triesence)"))
    # the eye whose turn it is, four weeks, a drug nobody recorded, another family, no eye
    assert not lines(["RT"], "Eylea right eye today.", left, ("OD", 42, "aflibercept (Eylea)"))
    assert not lines(["LT"], "Eylea left eye today.", ("OS", 27, "faricimab")) and not lines(["LT"], "Eylea left eye today.", ("OS", 5, None))
    assert not lines(["LT"], "Eylea left eye today.", ("OS", 7, "triamcinolone (Triesence)")) and not lines([], "Eylea today.", left)
    # what was given today is not one of these, or nobody said what it was
    for other in ("Ozurdex left eye today.", "Vancomycin and ceftazidime injected left eye.", "Injection left eye today.", "Intravitreal steroid injected left eye.", "Ilaris left eye.", "Eylea left eye 4 days ago. Endophthalmitis. Tap and inject done today.", "Eylea right eye was last month. Injection left eye."):
        assert not lines(["LT"], other, left), other
    assert not lines(["LT"], "Eylea left eye today.", left, pressed=[("OS", "triamcinolone (Triesence)")])
    # a later one on file of which the drug or the eye is not known: "the last one" cannot be said
    assert not lines(["LT"], "Eylea left eye today.", left, ("OS", 6, None)) and not lines(["LT"], "Eylea left eye today.", left, ("NA", 6, "faricimab"))
    for name in ("Subconjunctival injection", "Tube shunt"):
        assert not lines(["LT"], "Eylea left eye today.", ("OS", 10, "bevacizumab", {"code": None, "name": name})), name
