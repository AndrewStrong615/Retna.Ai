"""The chart remembers each eye (app/each_eye.py, audit C19.1): right and left mixed up is asked about before signing, and only when an eye cannot have changed that way by itself."""
import copy
import datetime as dt
import json
import re
import time
import uuid

import psycopg
import pytest

from app import each_eye, scribe, treatments, unchanged
from tests.review_util import confirm_items
from tests.test_integrity import h, new_visit, sign  # noqa: F401
from tests.test_needless_questions import VISITS, draft
from tests.test_phase1 import env, pytestmark  # noqa: F401

DAY = dt.date(2026, 9, 1)
CODES = {"H25.11": "Age-related nuclear cataract, right eye", "H25.12": "Age-related nuclear cataract, left eye", "H35.3211": "Wet AMD, right eye", "H35.3221": "Wet AMD, left eye", "H35.3112": "Dry AMD, right eye", "H16.011": "Central corneal ulcer, right eye",
         "H16.012": "Central corneal ulcer, left eye", "E11.3311": "Moderate NPDR with macular edema, right eye", "H18.611": "Keratoconus, right eye", "H18.612": "Keratoconus, left eye", "H20.011": "Iridocyclitis, right eye", "H20.012": "Iridocyclitis, left eye",
         "H10.31": "Conjunctivitis, right eye", "H10.32": "Conjunctivitis, left eye", "H25.13": "Age-related nuclear cataract, bilateral"}


def ago(days):
    return DAY - dt.timedelta(days=days)


def bill(dx=(), done=()):
    return scribe.Billing(visit_code=scribe.Code(code="92014", description="", modifiers=[]), diagnostics=[], ncci_flags=[], procedures=[scribe.Code(code=c, description="", modifiers=[m]) for c, m in done],
                          icd10_codes=[scribe.Diagnosis(code=c, description=CODES.get(c, c), eye=e) for c, e in dx])


def past(*visits, given=(), problems=()):
    """visits: (days ago, exam, [(code, eye)], [corrections]), newest first; given: (code or name, eye, days ago)."""
    return each_eye.Past(DAY, [each_eye.visit(ago(d), exam, {"billing": bill(dx).model_dump()}, [{"text": t} for t in fixed]) for d, exam, dx, fixed in ((*v, (), ())[:4] if len(v) < 4 else v for v in visits)],
                         [{"code": c if c[0].isdigit() else None, "name": treatments.NAMES.get(c, c), "eye": e, "on": ago(d)} for c, e, d in given], [{"code": c, "description": t, "eye": e, "on": ago(d)} for c, t, e, d in problems])


def asked(p, exam, dx=(), done=(), orders=()):
    found = each_eye.today(scribe.Exam(**exam), bill(dx, done), [scribe.Order(kind="procedure", title=t, eye=e) for t, e in orders], p)
    return {(x["eye"].split()[0].lower(), x["what"]) for x in found}


IOL = {"lens_od": "PCIOL centered", "lens_os": "2+ nuclear sclerosis"}


# ---------- what an eye cannot do ----------

@pytest.mark.parametrize("p, exam, dx, done, orders, eye", [
    (past((100, IOL)), {"lens_od": "2+ nuclear sclerosis"}, (), (), (), "right"),
    (past((100, IOL)), {"lens_od": "2+ nuclear sclerosis", "lens_os": "PCIOL centered"}, (), (), (), "right"),
    (past((100, IOL)), {"lens_od": "clear", "lens_os": "PC-IOL in good position"}, (), (), (), "right"),
    (past((100, IOL)), {}, (("H25.11", "OD"),), (), (), "right"),
    (past((100, IOL)), {"lens_os": "3+ NS"}, (), (), (("Cataract surgery right eye", "OD"),), "right"),
    (past((100, {"cornea_od": "clear"}), given=[("66984", "OD", 300)]), {"lens_od": "dense cataract"}, (), (), (), "right"),
    (past(given=[("Cataract surgery", "OS", 900)]), {"lens_os": "1-2+ NS, 1+ cortical"}, (), (), (), "left"),
    (past(problems=[("Z96.1", "Pseudophakia", "OS", 30)]), {"lens_os": "early cataract"}, (), (), (), "left"),
    (past(problems=[(None, "Pseudophakia left eye", "NA", 30)]), {"lens_os": "posterior subcapsular cataract"}, (), (), (), "left"),
    (past((100, IOL)), {}, (), (("66821", "LT"),), (), "left"),
])
def test_an_implant_does_not_become_a_cataract_again(p, exam, dx, done, orders, eye):
    assert (eye, "lens") in asked(p, exam, dx, done, orders)


@pytest.mark.parametrize("p, exam, dx, done, orders", [
    (past((100, IOL)), IOL, (("H25.12", "OS"),), (), (("Cataract surgery left eye", "OS"),)),
    (past((100, IOL)), {"lens_od": "PCIOL centered", "lens_os": "PCIOL centered, clear"}, (), (), ()),            # the second eye, somewhere else
    (past((100, IOL)), {"lens_od": "clear", "lens_os": "clear"}, (), (), ()),                                       # "exam normal"
    (past((100, IOL)), {"lens_od": "IOL with 2+ posterior capsular opacity"}, (), (("66821", "RT"),), ()),
    (past((100, IOL)), {"lens_od": "after-cataract, 1+ PCO"}, (), (), ()),
    (past((100, IOL)), {"lens_od": "posterior chamber intraocular lens, no cataract"}, (), (), ()),
    (past((100, IOL)), {"lens_od": "PCIOL with residual cortical material"}, (), (), ()),
    (past((100, {"lens_od": "phakic IOL in place", "lens_os": "clear"})), {"lens_od": "ICL, 1+ NS"}, (), (), ()),
    (past((100, {"lens_od": "ICL in place", "lens_os": "clear"})), {"lens_od": "1+ NS"}, (), (), ()),
    (past((100, IOL)), {}, (), (), (("Records of cataract surgery right eye", "OD"), ("Post-op cataract surgery visit right eye", "OD"))),
    (past((100, {"lens_od": "3+ NS", "lens_os": "2+ NS"}), given=[("66984", "OD", 40)]), {"lens_od": "PCIOL", "lens_os": "2+ NS"}, (), (), ()),
    (past((100, {"lens_od": "2+ NS", "lens_os": "2+ NS"})), {"lens_od": "2+ NS"}, (("H25.13", "OU"),), (("66984", "RT"),), ()),
    (past((100, {"lens_od": "3+ NS", "lens_os": "1+ NS"})), {"lens_od": "2+ NS", "lens_os": "2+ NS"}, (), (), ()),       # graders differ
])
def test_what_a_lens_may_well_do_is_not_asked_about(p, exam, dx, done, orders):
    assert not asked(p, exam, dx, done, orders)


def test_the_newest_word_counts_so_a_confirmed_note_settles_it():
    assert asked(past((100, IOL)), {"lens_od": "2+ NS"})
    assert not asked(past((10, {"lens_od": "2+ NS"}), (100, IOL)), {"lens_od": "2+ NS"})
    assert asked(past((10, {"cornea_od": "clear"}), (100, IOL)), {"lens_od": "2+ NS"})                 # a visit that says nothing of the lens settles nothing


GONE = {"lids_od": "ocular prosthesis in good position", "cornea_os": "clear"}


@pytest.mark.parametrize("p", [past((90, GONE)), past(problems=[("Z90.01", "Acquired absence of right eye", "NA", 400)]), past(problems=[(None, "Artificial eye", "OD", 400)]), past(given=[("Enucleation", "OD", 700)])])
@pytest.mark.parametrize("exam, done", [({"iop_od": 14}, ()), ({"macula_od": "flat"}, ()), ({"va_cc_od": "20/40"}, ()), ({}, (("67028", "RT"),))])
def test_an_artificial_eye_has_no_pressure_and_no_macula(p, exam, done):
    assert ("right", "artificial eye") in asked(p, exam, done=done)


@pytest.mark.parametrize("p, exam", [
    (past((90, GONE)), {"lids_od": "prosthesis fits well", "cornea_od": "absent", "macula_od": "n/a", "macula_os": "flat", "iop_os": 14, "va_cc_od": "prosthesis"}),
    (past((90, {"cornea_od": "keratoprosthesis in place"})), {"macula_od": "flat", "iop_od": 14}),
    (past((90, {"cornea_od": "clear under the prosthetic contact lens"})), {"macula_od": "flat"}),
])
def test_what_an_artificial_eye_may_have_is_not_asked_about(p, exam):
    assert not asked(p, exam)


@pytest.mark.parametrize("then, now, given, want", [
    (("0.8 with inferior notch", "0.3"), ("0.3", "0.8 with inferior notch"), (), {"right", "left"}), (("0.8", "0.3"), ("cup to disc 0.4", None), (), {"right"}), (("0.7", "0.5"), ("0.5", "0.7"), (), {"right", "left"}),
    (("0.6", "0.5"), ("0.5", "0.5"), (), set()), (("0.8", "0.7"), ("0.6", "0.7"), (), set()), (("0.5", "0.5"), ("0.7", "0.5"), (), set()),
    (("0.9", "0.3"), ("0.5", "0.3"), [("66170", "OD", 60)], set()), (("0.9", "0.3"), ("0.9, was 0.3 years ago", "0.3"), (), set()), (("disc drusen, no cup", "0.3"), ("0.1", "0.3"), (), set()),
])
def test_a_cup_does_not_get_smaller(then, now, given, want):
    names = ("optic_nerve_od", "optic_nerve_os")
    assert {e for e, what in asked(past((200, dict(zip(names, then))), given=given), dict(zip(names, now))) if what == "cup"} == want


def test_an_eye_without_light_reads_no_letters():
    p = past((200, {"va_cc_od": "NLP", "va_cc_os": "20/20"}))
    assert asked(p, {"va_cc_od": "20/20", "va_cc_os": "NLP"}) == {("right", "vision")} and not asked(p, {"va_cc_od": "NLP"}) and not asked(p, {"va_cc_od": "LP"})


SHOTS = [("67028", "OS", 30), ("67028", "OS", 60)]


@pytest.mark.parametrize("p, done, want", [
    (past(given=SHOTS), (("67028", "RT"),), True), (past(given=SHOTS, problems=[("H35.3131", "Dry AMD, both eyes", "OU", 90)]), (("67028", "RT"),), True), (past(given=[("Intravitreal injection", "OS", 300)]), (("67028", "RT"),), True),
    (past(given=SHOTS), (("67028", "LT"),), False), (past(given=SHOTS), (("67028", "50"),), False), (past(given=[*SHOTS, ("67028", "OD", 400)]), (("67028", "RT"),), False), (past(), (("67028", "RT"),), False),
    (past(given=SHOTS, problems=[("H35.3211", "Wet AMD, right eye", "OD", 60)]), (("67028", "RT"),), False), (past((30, {}, [("E11.3311", "OD")]), given=SHOTS), (("67028", "RT"),), False),
    (past(given=[("65855", "OS", 30)]), (("65855", "RT"),), False), (past(given=[("66984", "OS", 30)]), (("66984", "RT"),), False),                                                    # one eye after the other is the rule there
])
def test_an_injection_in_the_eye_that_never_had_one(p, done, want):
    assert (("right", "injection") in asked(p, {}, done=done)) == want


@pytest.mark.parametrize("field, a, b", [("cornea", "inferior steepening with a faint scar", "clear"), ("macula", "epiretinal membrane, mild", "normal"), ("optic_nerve", "0.6 with inferior notch", "0.6, rim intact"), ("periphery", "lattice inferiorly", "flat"),
                                         ("iris", "patent iridotomy", "round"), ("vitreous", "PVD", "syneresis"), ("lids", "ptosis 2 mm", "normal"), ("conjunctiva", "elevated bleb", "quiet")])
def test_what_stays_in_its_eye_is_not_in_the_other_one_now(field, a, b):
    was, turned = {f"{field}_od": a, f"{field}_os": b}, {f"{field}_od": b, f"{field}_os": a}
    assert {e for e, _ in asked(past((300, was)), turned)} == {"right", "left"} and not asked(past((300, was)), was)
    assert not asked(past((300, was)), {f"{field}_od": a, f"{field}_os": a})                         # the other eye has it now, too
    assert not asked(past((300, was)), {f"{field}_os": a}) and not asked(past((300, was)), {f"{field}_od": "no " + a.split(",")[0], f"{field}_os": b})


def test_an_operation_since_then_explains_it():
    was = {"conjunctiva_od": "nasal pterygium", "conjunctiva_os": "quiet"}
    assert not asked(past((300, was), given=[("Pterygium excision", "OD", 200)]), {"conjunctiva_od": "quiet", "conjunctiva_os": "small pterygium"})


ULCER = {"cornea_od": "2 mm infiltrate with epithelial defect", "cornea_os": "clear"}


@pytest.mark.parametrize("p, exam, dx, want", [
    (past((2, ULCER, [("H16.011", "OD")])), {"cornea_os": "1 mm infiltrate, defect closing"}, (("H16.012", "OS"),), True), (past((2, {}, [("H16.011", "OD")])), {}, (("H16.012", "OS"),), True),
    (past((200, ULCER, [("H16.011", "OD")])), {"cornea_os": "1 mm infiltrate", "cornea_od": "clear"}, (("H16.012", "OS"),), False),                        # another one, months later
    (past((200, {"anterior_chamber_od": "2+ cell", "anterior_chamber_os": "quiet"}, [("H20.011", "OD")])), {"anterior_chamber_od": "quiet", "anterior_chamber_os": "2+ cell"}, (("H20.012", "OS"),), False),
    (past((5, {}, [("H10.31", "OD")])), {}, (("H10.32", "OS"),), False),                                                                                    # goes over to the other eye by itself
    (past((14, {"anterior_chamber_od": "1+ cell", "assessment_text": "Post op day one, right eye."})), {"anterior_chamber_os": "1+ cell", "anterior_chamber_od": "quiet", "assessment_text": "Post op day one, left eye."}, (), False),
    (past((2, ULCER, [("H16.011", "OD")])), {"cornea_od": "defect closing", "cornea_os": "clear"}, (("H16.011", "OD"),), False),
])
def test_what_heals_counts_for_three_weeks(p, exam, dx, want):
    assert bool(asked(p, exam, dx)) == want


@pytest.mark.parametrize("p, dx, want", [
    (past((300, {}, [("H18.611", "OD")])), (("H18.612", "OS"),), True), (past(problems=[("H35.3211", "Wet AMD", "OD", 300)]), (("H35.3221", "OS"),), True),
    (past(problems=[("H35.3211", "Wet AMD", "OD", 300)]), (("H35.3221", "OS"), ("H35.3211", "OD")), False), (past(problems=[("H35.3211", "Wet AMD", "OD", 300), ("H35.3222", "Wet AMD", "OS", 200)]), (("H35.3221", "OS"),), False),
    (past((60, {}, [("H25.11", "OD")])), (("H25.12", "OS"),), False),                                                                                       # the first eye was operated on
])
def test_a_disease_that_stays_in_its_eye(p, dx, want):
    assert bool(asked(p, {}, dx)) == want


def test_a_visit_whose_eyes_were_corrected_proves_nothing():
    turned = (100, IOL, (), ["The eyes were reversed: the implant is in the left eye."])
    assert not asked(past(turned), {"lens_od": "2+ NS", "lens_os": "PCIOL"}) and asked(past((100, IOL, (), ["Patient called: new phone number."])), {"lens_od": "2+ NS"})
    assert asked(past(turned, (200, {"lens_od": "2+ NS", "lens_os": "PCIOL"})), {"lens_od": "PCIOL", "lens_os": "2+ NS"})      # the visit before still does


def test_nothing_on_file_asks_nothing():
    assert not asked(past(), {"lens_od": "2+ NS", "iop_od": 30}, (("H25.11", "OD"),), (("67028", "RT"),)) and each_eye.today(scribe.Exam(), bill(), [], None) == []


# ---------- the 38 patients ----------

def turned_round(d):
    """The whole note with right and left exchanged."""
    d, f = copy.deepcopy(d), d.findings.model_dump()
    text = lambda t: re.sub(r"\b(right|left|OD|OS)\b", lambda m: {"right": "left", "left": "right", "OD": "OS", "OS": "OD"}[m[1]], t or "")  # noqa: E731
    other = {k: f[k[:-2] + each_eye.OTHER[k[-2:]]] if k[-3:] in ("_od", "_os") else v for k, v in f.items()}
    d.findings = scribe.Exam(**{**other, "assessment_text": text(f["assessment_text"]), "plan_text": text(f["plan_text"])})
    for x in (*d.billing.icd10_codes, *d.orders):
        x.eye = {"OD": "OS", "OS": "OD"}.get(x.eye, x.eye)
    for o in d.orders:
        o.title = text(o.title)
    for p in d.billing.procedures:
        p.modifiers = [{"RT": "LT", "LT": "RT"}.get(m, m) for m in p.modifiers]
    return d


@pytest.mark.parametrize("days, noticed", [(120, 14), (7, 21)])
def test_the_38_patients_come_back(days, noticed):
    """The same note again: no question (but a second laser capsulotomy of the same eye is one). The same note with the eyes exchanged: 29 of them differ at all, and the rest of those is what an eye may do by itself."""
    needless, differ, found = set(), 0, 0
    for name, x in VISITS.items():
        d, on = draft(x), ago(days)
        dx = [{"code": c.code, "description": c.description, "eye": c.eye, "on": on} for c in d.billing.icd10_codes]
        p = each_eye.Past(DAY, [each_eye.visit(on, d.findings.model_dump(), {"billing": d.billing.model_dump()}, [])], [{**t, "on": on} for t in treatments.done(d.billing.procedures)], dx)
        needless |= {name} if each_eye.today(d.findings, d.billing, d.orders, p) else set()
        s = turned_round(d)
        differ += s.model_dump() != d.model_dump()
        found += bool(each_eye.today(s.findings, s.billing, s.orders, p))
    assert needless == {"YAG done"} and differ == 29 and found >= noticed, (needless, differ, found)


def test_a_fault_asks_nothing_and_long_input_is_quick(monkeypatch):
    long = "no scar, " * 3000 + "2+ NS"
    t = time.perf_counter()
    each_eye.today(scribe.Exam(**{k: long for k in unchanged.FIELDS}), bill(), [], past((90, {k: long for k in unchanged.FIELDS})))
    assert time.perf_counter() - t < 4
    monkeypatch.setattr(each_eye, "today", lambda *a: 1 / 0)
    assert each_eye.ask(scribe.Exam(), bill(), [], past()) == []


# ---------- through the server ----------

END = " Assessment: cataract. Plan: observe. Return in 4 months."


def last_time(env, h, findings=IOL, pid=None, status="signed", day="2026-08-03", fixed=None, dx=()):  # noqa: F811
    eid, pid, _, _ = new_visit(env["client"], h, pid=pid)
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        conn.execute("INSERT INTO clinical_findings (encounter_id, clinic_id) SELECT encounter_id, clinic_id FROM encounters WHERE encounter_id = %s ON CONFLICT DO NOTHING", (eid,))
        conn.execute(f"UPDATE clinical_findings SET {', '.join(f'{k} = %s' for k in findings)} WHERE encounter_id = %s", (*findings.values(), eid))
        for kind, content in (("signed", {"billing": bill(dx).model_dump()}), *([("amendment", {"text": fixed})] if fixed else [])) if status == "signed" else ():
            conn.execute("INSERT INTO notes (clinic_id, encounter_id, version, kind, transcript, content) SELECT clinic_id, encounter_id, %s, %s, '', %s FROM encounters WHERE encounter_id = %s", (90 + (kind != "signed"), kind, json.dumps(content), eid))
        conn.execute("UPDATE encounters SET date_of_service = %s" + (", status = 'signed', signed_at = now(), signed_by = provider_id" if status == "signed" else "") + " WHERE encounter_id = %s", (day, eid))
    return pid, eid


def saved(body, at, decisions=()):
    return {"expected_revision": at, "source_draft_version": body["draft_version"], "content": {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "review_decisions": list(decisions), "request_id": str(uuid.uuid4())}


def save(env, h, eid, body, at, decisions=()):  # noqa: F811
    r = env["client"].put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json=saved(body, at, decisions))
    assert r.status_code == 200, r.text
    return r.json()["review"], next((i for i in r.json()["review"]["items"] if i["field"] == each_eye.FIELD), None)


def comes_back(env, h, pid, said="Lens OD 2+ nuclear sclerosis. Lens OS PCIOL centered."):  # noqa: F811
    eid, _, _, body = new_visit(env["client"], h, pid=pid, text=said + END)
    body["billing"] = {**body["billing"], "icd10_codes": [{"code": "H52.13", "description": "Myopia, bilateral", "eye": "OU"}]}
    return eid, body, save(env, h, eid, body, 0)[1]


def test_the_question_names_both_days_and_one_press_answers_it(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    eid, body, item = comes_back(env, h, pid)
    assert item["blocking"] and item["code"] == each_eye.CODE and [x["eye"] for x in item["eyes"]] == ["Right eye", "Left eye"]
    assert all(w in item["message"] for w in ("2026-08-03", "PCIOL centered", "2+ nuclear sclerosis")) and "wrong" not in item["message"]
    r = sign(env["client"], h, eid, {**body, "working_revision": 1})
    assert r.status_code == 422 and [i["field"] for i in r.json()["detail"]["review"]["items"]].count(each_eye.FIELD) == 1
    yes = [{**a, "decision": "confirm"} for a in confirm_items([item])]
    review, again = save(env, h, eid, body, 1, yes)
    assert not [i for i in review["open_items"] if i["field"] == each_eye.FIELD] and again["fingerprint"] == item["fingerprint"]
    other = {**body, "findings": {**body["findings"], "cornea_od": "clear"}}                          # another line of the note leaves the answer alone, this one does not
    assert not [i for i in save(env, h, eid, other, 2, yes)[0]["open_items"] if i["field"] == each_eye.FIELD]
    other["findings"]["lens_od"] = "4+ nuclear sclerosis"
    assert [i for i in save(env, h, eid, other, 3, yes)[0]["open_items"] if i["field"] == each_eye.FIELD]
    r = sign(env["client"], h, eid, {**other, "working_revision": 4})
    r = sign(env["client"], h, eid, {**other, "working_revision": 4, "acknowledgements": confirm_items(r.json()["detail"]["review"]["items"])})
    assert r.status_code == 200, r.text
    assert comes_back(env, h, pid)[2] is None                                                       # settled: the newest word counts


def test_putting_the_eyes_right_clears_it(env, h):  # noqa: F811
    pid, _ = last_time(env, h)
    eid, body, item = comes_back(env, h, pid)
    assert item and save(env, h, eid, {**body, "findings": {**body["findings"], "lens_od": "PCIOL centered", "lens_os": "2+ nuclear sclerosis"}}, 1)[1] is None


@pytest.mark.parametrize("what", ["another patient", "open", "cancelled", "later", "corrected"])
def test_what_is_not_this_eyes_signed_past_does_not_count(env, h, what):  # noqa: F811
    pid, old = last_time(env, h, status="signed" if what in ("another patient", "later", "corrected") else "open", day="2099-01-01" if what == "later" else "2026-08-03", fixed="Right and left were reversed." if what == "corrected" else None)
    if what == "cancelled":
        with psycopg.connect(env["owner"], autocommit=True) as conn:
            conn.execute("UPDATE encounters SET status = 'cancelled', cancelled_at = now(), cancelled_by = provider_id, cancel_reason = 'opened by mistake' WHERE encounter_id = %s", (old,))
    assert comes_back(env, h, None if what == "another patient" else pid)[2] is None


def test_treatments_and_problems_on_the_chart_count(env, h):  # noqa: F811
    _, pid, _, _ = new_visit(env["client"], h)
    r = env["client"].post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Cataract surgery", "eye": "OD", "done_on": "2024-09-10", "note": "elsewhere"})
    assert r.status_code == 201, r.text
    item = comes_back(env, h, pid)[2]
    assert "cataract surgery (2024-09-10)" in item["message"]
    t = r.json()[0]["treatment_id"] if isinstance(r.json(), list) else r.json()["treatment_id"]
    assert env["client"].post(f"/treatments/{t}/remove", headers=h["provider"], json={"reason": "other patient"}).status_code == 200
    assert comes_back(env, h, pid)[2] is None


def test_saving_again_does_not_fill_the_log(env, h):  # noqa: F811
    pid, old = last_time(env, h)
    q = "SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'encounters' AND record_id = %s AND detail->>'route' LIKE '%%physician-draft%%'"
    eid, body, _ = comes_back(env, h, pid)
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        n = conn.execute(q, (old,)).fetchone()[0]
        for at in range(1, 4):
            save(env, h, eid, body, at)
        assert n >= 1 and conn.execute(q, (old,)).fetchone()[0] == n
