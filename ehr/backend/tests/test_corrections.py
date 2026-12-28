"""One correction of the finished note is one row, before and after (app/corrections.py), and a sentence that cancels something never adds it. First the sentences
alone, then the routes on a real PostgreSQL. The dangerous side is a row for something nobody meant: the wrong drug, eye or order. Synthetic patients only."""
import pytest

from app import main, scribe, scribe_review as sr  # noqa: F401   (main first: it imports the rest in the right order)
from app import corrections as co, physician_drafts as pd
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_drafts import content, save, url

# the dictation of the audit (2026-12-26): ten corrections said after its note changed nothing
WORDS = ("Cornea clear both eyes. Optic nerve right eye 0.7. Optic nerve left eye 0.6. Macula flat both eyes. Assessment: primary open angle glaucoma both eyes, mild, stable. "
         "Plan: start timolol twice a day both eyes. Order OCT optic nerve both eyes. Order visual field both eyes. Return in 4 months.")
PLAN = "start timolol twice a day both eyes. Order OCT optic nerve both eyes. Order visual field both eyes. Return in 4 months"
OCT, VF = {"kind": "imaging", "title": "OCT optic nerve both eyes", "eye": "OU"}, {"kind": "imaging", "title": "Visual field both eyes", "eye": "OU"}
TIMOLOL = {"name": "timolol", "eye": "OU", "sig": "twice a day"}
VISIT = {"code": "92012", "description": "x", "modifiers": []}


def note(findings=None, codes=(), **k):
    base = dict(orders=[OCT, VF], medications=[TIMOLOL], follow_up="Return in 4 months", billing={"visit_code": VISIT, "procedures": [], "diagnostics": [], "ncci_flags": [],
                "icd10_codes": [{"code": c, "description": d, "eye": e} for c, d, e in codes]})
    f = {"macula_od": "flat", "macula_os": "flat", "optic_nerve_od": "0.7", "optic_nerve_os": "0.6", "assessment_text": "primary open angle glaucoma both eyes, mild, stable", "plan_text": PLAN}
    return pd.DraftContent(findings={**f, **(findings or {})}, **{**base, **k})


def rows(words, n=None, active=()):
    return [r for f in co.look(co.Look(words=words, note=n or note()), active)["found"] for r in f["rows"]]


def only(words, n=None, active=()):
    out = rows(words, n, active)
    assert len(out) == 1, (words, out)
    return out[0]


@pytest.mark.parametrize("words, was, now, plan", [
    ("Return in 3 months instead.", "Return in 4 months", "Return in 3 months", ("Return in 4 months", "Return in 3 months")),
    ("Change the follow-up to 3 months.", "Return in 4 months", "Return in 3 months", ("Return in 4 months", "Return in 3 months")),
    ("The right optic nerve is 0.6, not 0.7.", "0.7", "0.6", None),
    ("Take out the timolol.", "timolol, both eyes: twice a day", None, ("start timolol twice a day both eyes", None)),
    ("No visual field, just the OCT.", "Visual field both eyes", None, ("Order visual field both eyes", None)),
    ("The timolol is for the left eye only.", "timolol, both eyes: twice a day", "timolol, left eye: twice a day", ("start timolol twice a day both eyes", "start timolol twice a day left eye")),
    ("Make it moderate, not mild.", "primary open angle glaucoma both eyes, mild, stable", "primary open angle glaucoma both eyes, moderate, stable", None),
    ("Macula left eye has drusen, sorry.", "flat", "drusen", None),
    ("Cancel the OCT.", "OCT optic nerve both eyes", None, ("Order OCT optic nerve both eyes", None)),
    ("Timolol once a day, not twice.", "timolol, both eyes: twice a day", "timolol, both eyes: once a day", ("start timolol twice a day both eyes", "start timolol once a day both eyes")),
])
def test_the_ten_corrections_of_the_audit(words, was, now, plan):
    r = only(words)
    assert (r["was"], r["now"]) == (was, now) and ((r["plan"]["was"], r["plan"]["now"]) if r["plan"] else None) == plan
    # the press changes exactly that: everything else in the note is what it was
    before, after = note().model_dump(), {**note().model_dump(), **{k: v for k, v in r["set"].items() if k != "findings"}}
    fields = r["set"].get("findings", {})
    assert set(fields) <= {"plan_text", "optic_nerve_od", "macula_os", "assessment_text"} and (("plan_text" in fields) == bool(plan))
    if plan:
        assert fields["plan_text"].count(".") <= PLAN.count(".") and (plan[0] not in fields["plan_text"]) and all(s in fields["plan_text"] for s in PLAN.split(". ") if s != plan[0])
    for k in ("orders", "medications"):
        kept = [x for x in before[k] if was not in (x.get("title"), co._of_med(pd.DraftContent(**before).medications[0]) if k == "medications" else None)]
        assert all(any(y == x for y in after[k]) for x in kept)


@pytest.mark.parametrize("words", [
    # an instruction for a drug the patient takes, not a correction of the note
    "Stop timolol.", "Hold the timolol.", "Discontinue timolol.", "Stop the timolol, it burns.", "No timolol.", "Taper the timolol.",
    # one word more says something else
    "Cancel the OCT, we did it last month.", "Cancel the OCT if the pressure is fine.", "Cancel the OCT. Actually keep it.", "Take out the timolol next week.", "Do we cancel the OCT?", "Take out the visual field in the left eye.",
    # what is not in the note, or not sure
    "Take out the latanoprost.", "Cancel the MRI.", "Take out the OCT macula.", "Remove the drops.", "Cancel everything.", "Take that out.", "The left optic nerve is 0.8, not 0.7.", "Timolol twice a day, not once.",
    "Timolol left eye, not right.", "Change the timolol to dorzolamide.", "The macula in the left eye is not flat.", "Macula right eye has drusen, not left.", "Remove the diagnosis H40.1131.", "Cancel the follow-up.",
    # an ordinary instruction and an ordinary finding stay what they were
    "Return in 3 months.", "Order OCT macula both eyes.", "Start latanoprost at bedtime both eyes.", "Lens 2+ NS right eye.",
])
def test_no_row_for_anything_else(words):
    assert rows(words) == []


def test_two_that_fit_are_two_rows():
    n = note(orders=[{"kind": "imaging", "title": "OCT macula", "eye": "OD"}, {"kind": "imaging", "title": "OCT optic nerve", "eye": "OS"}])
    assert [r["was"] for r in rows("Cancel the OCT.", n)] == ["OCT macula, right eye", "OCT optic nerve, left eye"]
    assert [r["was"] for r in rows("Cancel the OCT of the macula.", n)] == ["OCT macula, right eye"]
    n = note(medications=[{**TIMOLOL, "eye": "OD"}, {**TIMOLOL, "eye": "OS", "sig": "once a day"}])
    assert len(rows("Take out the timolol.", n)) == 2


def test_a_diagnosis_comes_off_by_its_code():
    n = note(codes=[("H40.1131", "Primary open-angle glaucoma, bilateral, mild stage", "OU"), ("H04.123", "Dry eye syndrome of bilateral lacrimal glands", "OU")])
    r = only("Remove the diagnosis H40.1131.", n)
    assert [c["code"] for c in r["set"]["icd10_codes"]] == ["H04.123"] and r["was"].startswith("H40.1131")
    # the stage said anew: the code of the old one may not stay without a word
    r = only("Make it moderate, not mild.", n)
    assert r["set"].get("icd10_codes") or r["notes"], r


def test_a_drug_on_the_list_says_what_the_note_can_do():
    """"Take out" is about the note: the chart's medication list is never touched, and the row says so."""
    r = only("Take out the timolol.", active=[{"name": "timolol 0.5%", "eye": "OU", "sig": "BID", "medication_id": "x"}])
    assert "medications" in r["set"] and any("list" in x for x in r["notes"]), r


# ---- for everybody, assistant on or off: words that cancel something add nothing
def test_cancelling_adds_no_code_and_offers_no_prescription(env, h):
    c = env["client"]
    for words, bad in [("Cancel the OCT.", "92133"), ("No visual field, just the OCT.", "92083"), ("Take out the timolol.", "timolol"), ("Skip the fundus photos.", "92250")]:
        eid, *_ = new_visit(c, h)
        first = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": WORDS}).json()
        assert save(c, h, eid, first).status_code == 200
        r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": WORDS + " " + words, "draft_version": first["draft_version"], "working_revision": 1})
        assert r.status_code == 200, r.text
        n = r.json()["draft"]
        codes = [x["code"] for x in n["billing"]["diagnostics"] + n["billing"]["procedures"]]
        assert bad not in codes and not any(m["name"].lower().startswith(bad) for m in n["medications"]), (words, codes, n["medications"])


@pytest.mark.parametrize("words", ["Cancel the OCT.", "No visual field.", "Take out the timolol.", "Skip the visual field today.", "Never mind the OCT."])
def test_what_takes_something_out(words):
    assert sr.TAKES_OUT.fullmatch(words)


@pytest.mark.parametrize("words", ["OCT done today both eyes.", "Order OCT macula.", "Cancel the OCT and start timolol.", "No drusen both eyes.", "Stop timolol.", "No fluid on OCT.", "Visual field no change.", "Cancel the injection but do the OCT today."])
def test_what_does_not(words):
    assert not sr.TAKES_OUT.fullmatch(words)


def test_the_route_answers_and_stores_nothing(env, h):
    c = env["client"]
    eid, *_ = new_visit(c, h)
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": WORDS}).json()
    body = {"words": "Cancel the OCT.", "note": content(n)}
    before = owner_rows(env, "SELECT (SELECT count(*) FROM notes), (SELECT count(*) FROM physician_drafts), (SELECT count(*) FROM audit_logs WHERE action <> 'READ')")
    r = c.post(f"/encounters/{eid}/correct", headers=h["provider"], json=body)
    assert r.status_code == 200 and r.json()["found"][0]["rows"][0]["now"] is None, r.text
    assert owner_rows(env, "SELECT (SELECT count(*) FROM notes), (SELECT count(*) FROM physician_drafts), (SELECT count(*) FROM audit_logs WHERE action <> 'READ')") == before
    assert c.post(f"/encounters/{eid}/correct", headers=h["technician"], json=body).status_code == 403


# ---- what the first reviewer got past (2026-12-27): each of these took out, changed or said something nobody meant
MRI, LABS, NEURO = {"kind": "imaging", "title": "MRI brain and orbits with contrast", "eye": "NA"}, {"kind": "test", "title": "ESR, CRP and CBC", "eye": "NA"}, {"kind": "referral", "title": "Refer to neurology and rheumatology", "eye": "NA"}
BOTH_OCT = {"kind": "imaging", "title": "OCT macula and optic nerve", "eye": "OU"}


@pytest.mark.parametrize("words", ["Cancel the CBC.", "No CBC.", "Cancel the MRI of the orbits.", "Cancel the MRI.", "Cancel the MRI contrast.", "Cancel the neurology referral.", "Cancel neurology.", "Cancel the OCT macula.", "OCT macula right eye only.", "Cancel the macula.",
                                   "Cancel the photos.", "No visual field, just the photos.", "Cancel the glaucoma."])
def test_an_order_for_two_things_is_never_taken_for_one_of_them(words):
    n = note(orders=[MRI, LABS, NEURO, BOTH_OCT, {"kind": "imaging", "title": "Visual field and fundus photos", "eye": "OU"}])
    assert rows(words, n) == []


def test_all_of_a_combined_order_named_is_that_order():
    assert only("Cancel the ESR, CRP and CBC.", note(orders=[MRI, LABS]))["was"] == LABS["title"]


def test_photos_of_the_outside_are_not_photos_of_the_back():
    n = note(orders=[{"kind": "imaging", "title": "External photos", "eye": "OD"}])
    assert rows("Cancel the fundus photos.", n) == [] and only("Cancel the external photos.", n)


@pytest.mark.parametrize("assessment, words, now", [
    ("Primary open angle glaucoma both eyes, stable. Mild dry eye syndrome both eyes", "Make the glaucoma moderate.", None),
    ("Primary open angle glaucoma both eyes, stable. Mild dry eye syndrome both eyes", "Make it moderate.", None),
    ("Primary open angle glaucoma both eyes, stable. Mild dry eye syndrome both eyes", "Make the dry eye moderate.", "Moderate dry eye syndrome both eyes"),
    ("Mild glaucoma and mild cataract both eyes", "Make the glaucoma moderate.", None),
])
def test_a_stage_goes_to_the_disease_that_was_named(assessment, words, now):
    out = rows(words, note({"assessment_text": assessment}))
    assert [r["now"].lower() for r in out] == ([now.lower()] if now else [])


def test_a_line_for_each_eye_is_never_made_into_two_for_one_eye():
    """Two lines of one drug: "timolol for the left eye" would leave two timolols for the left eye and none for the right."""
    n = note(medications=[{**TIMOLOL, "eye": "OD"}, {**TIMOLOL, "eye": "OS", "sig": "once a day"}])
    assert rows("The timolol is for the left eye.", n) == []
    n = note(orders=[{**VF, "title": "Visual field", "eye": "OD"}, {**VF, "title": "Visual field", "eye": "OS"}])
    assert rows("The visual field is for the left eye only.", n) == []
    # one of the two taken out: the question about the other one stays the physician's
    r = only("Take out the timolol right eye.", note(medications=[{**TIMOLOL, "eye": "OD"}, {**TIMOLOL, "eye": "OS"}]))
    assert r["settles"] == []


@pytest.mark.parametrize("words, meds", [
    ("Take out the pred.", [{"name": "prednisolone acetate 1%", "eye": "OD", "sig": "four times a day"}, {"name": "prednisone 20 mg", "eye": "NA", "sig": "daily"}]),       # which of the two?
    ("Latanoprost once a day instead.", [{"name": "latanoprost", "eye": "OU", "sig": "refill"}]),
])
def test_a_drug_is_not_guessed(words, meds):
    assert rows(words, note(medications=meds)) == []


def test_without_macular_edema_does_not_name_the_edema():
    n = note(codes=[("E11.3293", "Type 2 diabetes mellitus with mild nonproliferative diabetic retinopathy without macular edema, bilateral", "OU")])
    assert rows("Remove the macular edema diagnosis.", n) == []


@pytest.mark.parametrize("macula, words", [("drusen, 1 disc area of atrophy", "Macula left eye has drusen, sorry."), ("flat, small drusen", "The left macula has drusen, sorry."), ("subretinal fluid 300 microns", "Macula left eye is flat, sorry.")])
def test_a_finding_that_says_more_is_not_written_over(macula, words):
    assert rows(words, note({"macula_os": macula})) == []


def test_a_test_still_on_the_claim_is_told():
    n = note()
    n.billing.diagnostics = [scribe.BillingCode(code="92133", description="OCT of the optic nerve", modifiers=[])] if hasattr(scribe, "BillingCode") else [type(n.billing.visit_code)(code="92133", description="OCT of the optic nerve", modifiers=[])]
    assert any("claim" in x and "92133" in x for x in only("Cancel the OCT.", n)["notes"])


@pytest.mark.parametrize("words", ["We don't need to see him back for one year.", "No need for follow-up until 6 months.", "Do not order the OCT until next month.", "Do not get the MRI with contrast.", "No visual field, just the OCT."])
def test_a_time_or_a_condition_or_another_test_is_not_only_taking_out(words):
    assert not sr.TAKES_OUT.fullmatch(words)


@pytest.mark.parametrize("words, field", [("No visual field, just the OCT.", "orders[oct]"), ("Just the OCT, no photos.", "orders[oct]"), ("No OCT, only fundus photos right eye.", "orders[fundus photo]")])
def test_the_test_that_was_wanted_is_asked_about(words, field):
    text = f"Assessment: glaucoma both eyes. Plan: observe. {words}"
    d = scribe.structure(text, {})
    d = getattr(d, "result", d)
    assert not d.orders and not d.billing.diagnostics
    from app import coverage
    assert field in str(coverage.unfiled(d, text))


def test_take_out_in_the_plan_asks_about_the_list():
    from app import med_list
    row = {"med_id": "1", "medication_id": "1", "name": "dorzolamide 2%", "eye": "OU", "sig": "BID", "status": "active"}
    assert med_list.questions([row], [], "Take out the dorzolamide.", []) and med_list.questions([row], [], "Skip the dorzolamide.", [])
    assert not med_list.questions([row], [], "She may skip a dose of dorzolamide.", [])


# ---------- the second review (2026-12-27): unusual wordings ----------
POAG = {"OU": ("H40.1131", "Primary open-angle glaucoma, bilateral, mild stage", "OU"), "OD": ("H40.1111", "Primary open-angle glaucoma, right eye, mild stage", "OD"), "OS": ("H40.1121", "Primary open-angle glaucoma, left eye, mild stage", "OS")}


def test_a_stage_said_of_one_eye_leaves_the_code_of_the_other():
    two = {"assessment_text": "POAG right eye mild, left eye mild"}
    right, left = rows("Make it moderate, not mild.", note(two, codes=[POAG["OD"], POAG["OS"]]))
    assert [d["code"] for d in right["set"]["icd10_codes"]] == ["H40.1112", "H40.1121"] and [d["code"] for d in left["set"]["icd10_codes"]] == ["H40.1111", "H40.1122"]
    for r in rows("Make it moderate, not mild.", note(two, codes=[POAG["OU"]])):      # one code for both eyes: it is not changed, and the row says so
        assert "icd10_codes" not in r["set"] and any("H40.1131" in x and "still says mild" in x for x in r["notes"])
    both = only("Make it moderate, not mild.", note({"assessment_text": "POAG both eyes, mild"}, codes=[POAG["OU"]]))
    assert [d["code"] for d in both["set"]["icd10_codes"]] == ["H40.1132"]


@pytest.mark.parametrize("text", ["Primary open angle glaucoma both eyes, stable, mild discomfort with drops", "Mild vitreomacular traction right eye, glaucoma both eyes", "Mild macular pucker right eye, glaucoma both eyes",
                                  "Glaucoma both eyes with mild cup asymmetry", "Mild macular edema right eye, NPDR both eyes"])
def test_a_stage_word_of_something_else_is_not_the_stage(text):
    n = note({"assessment_text": text}, codes=[POAG["OU"]])
    assert not rows("Make it moderate, not mild.", n) and not rows("Make the glaucoma severe.", n)


@pytest.mark.parametrize("had", ["Return in 1.5 months", "Return in 3 1/2 months"])
def test_a_broken_number_is_not_half_replaced(had):
    assert not rows("Return in 3 months instead.", note({"plan_text": had}, follow_up=had))


@pytest.mark.parametrize("title, part, whole", [("Labs ESR CRP", "Cancel the CRP.", "Cancel the ESR CRP labs."), ("OCT macula RNFL", "Cancel the OCT macula.", "Cancel the OCT."), ("MRI brain orbits", "Cancel the MRI brain.", "Cancel the MRI brain orbits."),
                                                ("Anterior segment photos", "Cancel the fundus photos.", "Cancel the photos.")])
def test_a_part_of_an_order_is_not_the_order(title, part, whole):
    n = note({"plan_text": title}, orders=[{"kind": "test", "title": title, "eye": "NA"}])
    assert not rows(part, n) and only(whole, n)["was"].startswith(title)


def test_what_the_other_boxes_still_say_is_told():
    n = note({"assessment_text": "glaucoma both eyes, will start timolol both eyes. Cup 0.7 right eye"}, follow_up="Return in 4 months for visual field")
    assert any("assessment still says" in x and "timolol" in x for x in only("Take out the timolol.", n)["notes"])
    assert any("follow-up still says" in x for x in only("Cancel the visual field.", n)["notes"])
    assert any("assessment still says" in x and "0.7" in x for x in only("The right optic nerve is 0.6, not 0.7.", n)["notes"])
    assert not only("Cancel the visual field.", note())["notes"]


@pytest.mark.parametrize("words", ["Remove the other code.", "Remove the other diagnosis.", "Remove the risk code.", "Remove the open diagnosis.", "Remove the right eye code."])
def test_ordinary_words_name_no_diagnosis(words):
    n = note(codes=[("H26.491", "Other secondary cataract, right eye", "OD"), ("H40.011", "Open angle with borderline findings, low risk, right eye", "OD")])
    assert not rows(words, n) and only("Remove the cataract diagnosis.", n)


def test_directions_that_no_longer_fit_give_no_row():
    n = note(medications=[{"name": "moxifloxacin", "eye": "OD", "sig": "every two hours while awake"}])
    assert not rows("Change moxifloxacin to at bedtime.", n) and not rows("Moxifloxacin nightly instead.", n)


def test_taking_out_with_the_drug_in_the_middle_asks_about_the_list():
    from app import med_list
    row = {"med_id": "1", "medication_id": "1", "name": "dorzolamide 2%", "eye": "OU", "sig": "BID", "status": "active"}
    assert med_list.questions([row], [], "Take dorzolamide out.", []) and med_list.questions([row], [], "Leave the dorzolamide out.", [])
    assert not med_list.questions([row], [], "Take dorzolamide twice a day.", [])


@pytest.mark.parametrize("words, out", [("Do not get the eye wet.", False), ("Do not get makeup in the eye.", False), ("Do not get contact lenses.", False), ("Do not get the OCT.", True), ("We don't need the visual field.", True), ("Do not start timolol.", True)])
def test_advice_is_no_cancelled_test(words, out):
    assert bool(sr.TAKES_OUT.fullmatch(words)) is out


@pytest.mark.parametrize("first", ["additions", "physician_drafts", "corrections", "main"])
def test_whichever_module_is_loaded_first(first):
    """The public demo loads additions.py first; an import circle here took the whole demo down."""
    import subprocess
    import sys
    done = subprocess.run([sys.executable, "-c", f"import app.{first}, app.main as m; assert any(getattr(r, 'path', '').endswith('/correct') and 'encounters' in r.path for r in m.app.routes)"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-600:]


@pytest.mark.parametrize("words", ["Remind me next visit to cancel the OCT.", "Next visit, take out the timolol.", "Next time change the follow-up to 3 months.", "Remind me next visit. Cancel the OCT.", "Cancel the OCT at the next visit.", "Return in 3 months instead next time."])
def test_words_for_the_next_visit_change_nothing_today(words):
    """app/next_time.py keeps these on the patient; today's note stays as it is."""
    assert co.look(co.Look(words=words, note=note()))["found"] == []


def test_instead_of_nothing_is_the_plain_return_visit():
    """"Return in 6 months instead" in a note without one was stored with the word "instead" and asked about."""
    n = note()
    n.follow_up, n.findings.plan_text = None, "Observe."
    r = only("Return in 6 months instead.", n)
    assert (r["was"], r["now"], r["set"], r["settles"]) == ("", "Return in 6 months", {"follow_up": "Return in 6 months"}, ["follow_up"])
    assert not rows("Return in 6 months, not 4.", n)      # there is no "4"
    n.findings.plan_text = "Return in 4 months."
    assert not rows("Return in 6 months instead.", n)      # the plan names one: which of the two counts is no plain question
    for plan in ("Discharged to optometrist.", "Return as needed.", "No further visits.", "Come back tomorrow."):
        n.findings.plan_text = plan
        assert not rows("Return in 6 months instead.", n)


@pytest.mark.parametrize("title, eye, stays, settles", [("OCT of the macula", "OD", ["Visual field"], ["orders[oct]~oct macula~visual field"]), ("Refer to retina", "NA", ["Refer to cornea"], ["orders[referral]~retina~cornea"]), ("Order visual field both eyes", "OU", [], ["orders[visual field]~visual field~"])])
def test_taking_an_order_out_names_the_question_it_answers(title, eye, stays, settles):
    n = note()
    n.orders = [scribe.Order(kind="imaging", title=t, eye=e) for t, e in [(title, eye), *((x, "NA") for x in stays)]]
    n.findings.plan_text = None
    assert only("Cancel the " + {"OCT of the macula": "OCT", "Refer to retina": "referral to retina"}.get(title, "visual field") + ".", n)["settles"] == settles


# ---------- a note for work or school, an insurer's paper ----------

PAPERS = "Continue timolol twice a day both eyes. Work note for two days, no lifting. Prior auth for Eylea right eye. Return in 4 months."


@pytest.mark.parametrize("words, was, now, plan", [
    ("Cancel the work note.", "Note for work", None, "Continue timolol twice a day both eyes. Prior auth for Eylea right eye. Return in 4 months."),
    ("No work note.", "Note for work", None, "Continue timolol twice a day both eyes. Prior auth for Eylea right eye. Return in 4 months."),
    ("Take out the prior auth.", "Facts for the insurer: Eylea, right eye", None, "Continue timolol twice a day both eyes. Work note for two days, no lifting. Return in 4 months."),
    ("No prior authorization for Eylea.", "Facts for the insurer: Eylea, right eye", None, "Continue timolol twice a day both eyes. Work note for two days, no lifting. Return in 4 months."),
    ("Make it until Monday.", "Note for work", "Note for work until Monday", PAPERS.replace("for two days", "until Monday")),
    ("Make the work note three days.", "Note for work", "Note for work for three days", PAPERS.replace("two", "three")),
    ("Work note through Friday instead.", "Note for work", "Note for work through Friday", PAPERS.replace("for two days", "through Friday")),
])
def test_a_paper_is_taken_out_or_made_longer(words, was, now, plan):
    r = only(words, note({"plan_text": PAPERS}))
    assert (r["was"], r["now"]) == (was, now) and r["set"] == {"findings": {"plan_text": plan}}
    left = {p["said"] for p in co.paper_words.read(plan, co.paper_words.ANY_DAY)}
    assert len(left) == (1 if now is None else 2)


@pytest.mark.parametrize("words", ["Make it three days.", "Cancel it.", "Cancel the letter.", "Cancel the note.", "Cancel the school note.", "Cancel the prior auth for Avastin.", "Make the school note until Friday.", "Cancel the prior auth for Eylea left eye.",
                                   "Cancel the work note if she feels fine.", "Work note.", "Work note for three days."])
def test_no_row_for_a_paper_that_is_not_surely_meant(words):
    assert rows(words, note({"plan_text": PAPERS})) == []


def test_two_notes_and_nobody_says_which():
    n = note({"plan_text": "Work note for two days. School note for today. Return in 4 months."})
    assert rows("Make it until Friday.", n) == [] and rows("Make the note until Friday.", n) == []
    assert only("Cancel the school note.", n)["set"]["findings"]["plan_text"] == "Work note for two days. Return in 4 months."


@pytest.mark.parametrize("day", ["May 40", "13/45"])
def test_a_day_that_does_not_exist_is_no_correction(day):
    assert not rows(f"Make the work note until {day}.", note({"plan_text": PAPERS}))


def test_a_second_note_in_the_plan_is_told():
    row = only("Make the work note until Friday.", note({"plan_text": "Work note for two days. Work note for three days for the second job. Return in 4 weeks."}))
    assert any("second job" in x for x in row["notes"])


def test_a_paper_in_the_middle_of_a_sentence_leaves_the_rest_of_it():
    n = note({"plan_text": "Order OCT macula and write a work note for two days. Return in 4 weeks."})
    assert only("Cancel the work note.", n)["set"]["findings"]["plan_text"] == "Order OCT macula. Return in 4 weeks."


def test_a_last_day_that_is_not_clear_is_said_in_the_row():
    assert any("last one" in x for x in only("Make it until Monday.", note({"plan_text": PAPERS}))["notes"])
    assert only("Make the work note one week.", note({"plan_text": PAPERS}))["notes"] == []


def test_a_length_that_belongs_to_light_duty_is_not_touched():
    assert rows("Make it until Friday.", note({"plan_text": "Work note for today, light duty for one week. Return in 4 weeks."})) == []


@pytest.mark.parametrize("plan, words", [
    ("Work note for two days starting tomorrow. Return in 4 weeks.", "Make it until Friday."),               # the first day would be lost
    ("Work note from Thursday to Friday. Return in 4 weeks.", "Make the work note one week."),
    ("Patch the right eye until tomorrow. Work note for today.", "Make it until Friday."),                  # which of the two is "it"?
    ("Work note for two days. No contact lenses until Monday.", "Make it until Friday."),
    ("Work note for two days. Letter to her primary care doctor.", "The letter is until Friday."),
    ("Work note for two days. Letter to her primary care doctor.", "Cancel the doctor's letter."),
    ("Prior auth for Eylea right eye, continue Avastin left eye. Return in 4 weeks.", "Cancel the prior auth."),
    ("Prior auth for Humira 40 mg every two weeks. Return in 4 weeks.", "Cancel the prior auth."),          # "Every two weeks." is no sentence
    ("Prior auth for Eylea right eye. Return in 4 weeks.", "Cancel the appeal."),
    ("Excuse her from work and school for two days. Return in 4 weeks.", "Cancel the school note."),         # one paper for two places
    ("1. Work note for two days\n2. Return in 4 weeks", "Cancel the work note."),
])
def test_a_reviewer_got_a_wrong_change_of_a_paper_with_these(plan, words):
    assert not [r for r in rows(words, note({"plan_text": plan}, follow_up="Return in 4 weeks", orders=[], medications=[])) if "paper" in r["what"]]


@pytest.mark.parametrize("words", ["Cancel the work note.", "Make the work note three days."])
@pytest.mark.parametrize("beside", ["No driving for one week", "She should stay off work until Friday", "He can go back Friday"])
def test_what_else_is_said_of_being_away_stays_and_is_named(words, beside):
    r = only(words, note({"plan_text": f"Work note for two days. {beside}. Return in 4 weeks."}))
    assert beside in r["set"]["findings"]["plan_text"] and any(beside in x for x in r["notes"])


def test_what_stood_around_a_paper_keeps_its_comma():
    n = note({"plan_text": "OCT macula both eyes, work note for two days, visual field both eyes. Return in 4 weeks."})
    assert only("Cancel the work note.", n)["set"]["findings"]["plan_text"] == "OCT macula both eyes, visual field both eyes. Return in 4 weeks."
