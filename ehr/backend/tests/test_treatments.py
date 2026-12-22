"""Treatments given: from the signed procedures only, the drug from plain words only, the history at the next visit (app/treatments.py, migration 038)."""
import datetime as dt

import psycopg
import pytest

from app import treatments as t
from app.scribe import Code
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

AMD = "Macula OD subretinal fluid. Injected faricimab OD today without complication. Assessment: wet AMD OD. Plan: return 6 weeks."


def P(code, *sides):
    return Code(code=code, description="", modifiers=list(sides))


RT, LT, BOTH = P("67028", "RT"), P("67028", "LT"), P("67028", "50")


def drugs(text, *procedures):
    return {r["eye"]: r["drug"] for r in t.suggest(procedures, text)}


# ---------- which drug: read only from words that say nothing else ----------

@pytest.mark.parametrize("text,procedures,want", [
    ("Injected faricimab OD today without complication.", [RT], {"OD": "faricimab"}),
    ("Eylea HD was given in the left eye.", [LT], {"OS": "aflibercept 8 mg (Eylea HD)"}),
    ("Eylea 8 mg injected OS.", [LT], {"OS": "aflibercept 8 mg (Eylea HD)"}),
    ("Intravitreal Vabysmo given today, patient tolerated well.", [RT], {"OD": "faricimab (Vabysmo)"}),
    ("Injected Eylea OD today. Injected Avastin OS today.", [RT, LT], {"OD": "aflibercept 2 mg (Eylea)", "OS": "bevacizumab (Avastin)"}),
    ("Injected Lucentis in both eyes.", [BOTH], {"OD": "ranibizumab (Lucentis)", "OS": "ranibizumab (Lucentis)"}),
    ("Here for injection OD. Macula subretinal fluid OD, RPE changes OS. Injected Eylea HD in the right eye today, tolerated well. Return in 6 weeks for injection OD.", [RT],
     {"OD": "aflibercept 8 mg (Eylea HD)"}),
    ("Eylea, 8 mg, injected OD today.", [RT], {"OD": "aflibercept 8 mg (Eylea HD)"}),
    ("Vabysmo was injected in the right eye. Continue Vabysmo OD every 8 weeks.", [RT], {"OD": "faricimab (Vabysmo)"}),
    ("Injected Eylea OD today. Return in 4 weeks, not sooner.", [RT], {"OD": "aflibercept 2 mg (Eylea)"})])
def test_a_plain_sentence_names_the_drug(text, procedures, want):
    assert drugs(text, *procedures) == want


@pytest.mark.parametrize("text", [
    "Last injected Eylea OD 6 weeks ago. Injected OD today.", "The patient received Eylea OD. Injected OD today.", "Eylea OD next visit. Injected OD today.",
    "Switched from Eylea to Vabysmo, injected OD.", "Injected Eylea OD today. Sorry, Vabysmo.", "Injected Eylea OD today. Actually that was Vabysmo.",
    "Injected Eylea OD today. We used Vabysmo.", "Injected Eylea OD today. The Eylea was not given.", "Plan to inject Eylea OD.", "Was Eylea injected OD?",
    "Injected Eylea or Vabysmo OD.", "Injected Eylea OS today.", "Eylea was not given OD.", "Eylea would be given OD.", "If fluid, Eylea injected OD.", "Injected OD today.",
    "Injected Eylea OD at the outside clinic.", "Injected Eylea OD today. Injected Vabysmo OD today.", "Previously on Eylea. Injected Vabysmo OD today.",
    # a strength that does not fit the name, wherever it stands
    "Injected 8 mg Eylea OD today.", "Injected Eylea OD today, 8 mg, without complication.", "Injected Eylea (8 mg) in the right eye.", "Injected Eylea OD today. It was the 8 mg.", "Injected Eylea OD today. The HD one.",
    # an earlier injection beside today's
    "She was given Avastin OD. Fluid is worse. Injected OD today.", "Avastin was given first. Injected OD today.", "Injected Avastin OD 11/10. Injected OD today.", "Injected Eylea OD in 2024.",
    "Last visit:\nInjected Avastin OD.\nToday:\nInjected OD.", "Interval history:\nEylea given OD.\nPlan:\nInjection OD today.", "Last visit: well.\nInjected Avastin OD.", "Received Eylea OD.",
    # taken back without a verb, or with a drug named the short way
    "Injected Eylea OD today. Vabysmo.", "Injected Eylea OD today. Make it Vabysmo.", "Injected Eylea OD today. Hold on, Vabysmo.", "Injected Eylea OD today. We used Pavblu.", "Injected Eylea OD today. Used the biosimilar.",
    "Injected Eylea OD today. Wrong eye, left.", "Injected Eylea OD today. OS.", "Injected Eylea OD today. Not done.", "Injected Eylea OD today. Injection was aborted.", "Injected Eylea OD today. Postponed.",
    "Injected Eylea OD today. Return in 6 weeks for Vabysmo OD."])
def test_anything_less_plain_is_left_for_the_physician(text):
    assert drugs(text, RT) == {"OD": None}


def test_one_drug_never_answers_for_two_injections():
    tenon = P("67515", "RT")
    assert [r["drug"] for r in t.suggest([RT, tenon], "Injected Eylea OD today. Sub-Tenon Kenalog OD.")] == [None, None]
    assert [r["drug"] for r in t.suggest([RT, tenon], "Injected Eylea OD today.")] == [None, None]
    assert drugs("Injected vancomycin OD. Ceftazidime OD.", RT) == {"OD": None}
    assert drugs("Injected Eylea OD, patient left.", RT, LT) == {"OD": None, "OS": None}
    assert drugs("Injected Eylea in both eyes. Only the right was given.", RT, LT) == {"OD": None, "OS": None}


def test_both_sides_on_one_line_are_two_treatments():
    assert [r["eye"] for r in t.done([P("66761", "LT", "RT"), P("68761", "E1"), P("0198T")])] == ["OD", "OS", "OS"]


def test_one_drug_without_an_eye_is_not_given_to_two_eyes():
    assert drugs("Injected Vabysmo.", RT, LT) == {"OD": None, "OS": None}


def test_only_surgery_codes_are_treatments_and_a_laser_has_no_drug():
    rows = t.suggest([P("67228", "RT"), P("92020"), P("67028", "RT"), P("67820", "E1")], "PRP OD. Injected Eylea OD today.")
    assert [(r["name"], r["eye"], r["drug"]) for r in rows] == [("Panretinal laser (PRP)", "OD", None), ("Intravitreal injection", "OD", "aflibercept 2 mg (Eylea)"), ("Procedure 67820", "OS", None)]


def test_the_drugs_that_were_named_are_the_offered_answers():
    assert t.heard("Was on Eylea, then aflibercept 8 mg; today Vabysmo, not Eylea") == ["aflibercept 2 mg (Eylea)", "aflibercept 8 mg (Eylea HD)", "faricimab (Vabysmo)"]


# ---------- a signed visit ----------

def signed(c, h, text=AMD, change=None, **detail):
    eid, pid, note, body = new_visit(c, h, text, tech={"va_sc_od": "20/60", "iop_od": 17})
    body["treatments"] = [{"code": r["code"], "eye": r["eye"], "drug": r["drug"], **detail} for r in note["treatments"]]
    if change:
        change(body)
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, pid


def rows(env, pid):
    return owner_rows(env, "SELECT * FROM treatments WHERE patient_id = %s ORDER BY eye", pid)


def ask(env, pid):
    return owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Which drug%%' ORDER BY title", pid)


def test_signing_records_the_injection_and_the_next_visit_shows_it(env, h):
    c = env["client"]
    eid, pid = signed(c, h, lot="AB123")
    (row,) = rows(env, pid)
    assert (row["name"], row["eye"], row["drug"], row["lot"], row["code"], str(row["encounter_id"])) == ("Intravitreal injection", "OD", "faricimab", "AB123", "67028", eid)
    assert row["done_on"] == dt.date.today() and not ask(env, pid)
    note = [n for n in c.get(f"/encounters/{eid}", headers=h["provider"]).json()["notes"] if n["kind"] == "signed"][0]
    assert note["content"]["treatments"] == [{"name": "Intravitreal injection", "eye": "OD", "drug": "faricimab", "lot": "AB123"}]
    nxt = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    (seen,) = c.get(f"/encounters/{nxt}", headers=h["provider"]).json()["context"]["treatments"]
    assert (seen["drug"], seen["va"], seen["iop"]) == ("faricimab", "20/60", 17)
    assert c.get(f"/patients/{pid}", headers=h["technician"]).json()["treatments"][0]["drug"] == "faricimab"
    for role in ("frontdesk", "biller"):
        assert "treatments" not in c.get(f"/patients/{pid}", headers=h[role]).json()


def test_history_and_todays_injection_are_one_injection(env, h):
    """The code was drafted twice, once for the sentence about the last one: two injections on the chart and on the claim."""
    c = env["client"]
    eid, pid, note, body = new_visit(c, h, "Last Eylea injection OD 6 weeks ago. Injected Vabysmo OD today. Assessment: wet AMD OD. Plan: return 6 weeks.")
    assert len(note["billing"]["procedures"]) == 1 and [x["drug"] for x in note["treatments"]] == [None]
    twice = {**body, "billing": {**body["billing"], "procedures": body["billing"]["procedures"] * 2}}
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=twice)
    assert r.status_code == 422 and "listed twice for the right eye" in r.text and rows(env, pid) == []


@pytest.mark.parametrize("said", ["Eylea injection OD discussed, patient declined.", "Eylea injection OD postponed to next week.", "She was given Eylea OD. No injection today."])
def test_an_injection_that_was_only_talked_about_is_asked_about(env, h, said):
    _, _, note, _ = new_visit(env["client"], h, f"Macula OD subretinal fluid. {said} Assessment: wet AMD OD. Plan: return 6 weeks.")
    assert not note["billing"]["procedures"] or any(i["code"] == "not_done_today" for i in note["review"]), note["review"]


def test_a_planned_injection_is_never_recorded_as_given(env, h):
    c = env["client"]
    _, pid = signed(c, h, "Macula OD dry. Assessment: wet AMD OD. Plan: Eylea injection OD next visit. Return 4 weeks.")
    assert rows(env, pid) == []


def test_the_eye_comes_from_the_signed_code(env, h):
    """The physician corrects the side: the drug follows only if it is sent for that eye, a detail for an eye that was not billed is no treatment."""
    c = env["client"]

    def left(body):
        body["billing"]["procedures"][0]["modifiers"] = ["LT"]
    _, pid = signed(c, h, change=left)
    assert [(r["eye"], r["drug"]) for r in rows(env, pid)] == [("OS", None)]
    assert "left eye" in ask(env, pid)[0]["title"]


def test_a_procedure_the_physician_removes_was_not_done(env, h):
    _, pid = signed(env["client"], h, change=lambda b: b["billing"].update(procedures=[]))
    assert rows(env, pid) == []


def test_both_eyes_are_two_rows_with_their_own_drugs(env, h):
    def both(body):
        body["billing"]["procedures"][0]["modifiers"] = ["50"]
        body["treatments"] = [{"code": "67028", "eye": "OD", "drug": " Vabysmo "}, {"code": "67028", "eye": "OS", "drug": "  "}]
    _, pid = signed(env["client"], h, change=both)
    assert [(r["eye"], r["drug"]) for r in rows(env, pid)] == [("OD", "Vabysmo"), ("OS", None)]
    assert len(ask(env, pid)) == 1


def test_a_screen_that_never_showed_the_drug_records_none_and_a_technician_fills_it_in(env, h):
    c = env["client"]
    _, pid = signed(c, h, change=lambda b: b.pop("treatments"))
    (row,), (task,) = rows(env, pid), ask(env, pid)
    assert row["drug"] is None and task["role"] == "technician" and task["status"] == "open"
    fill = f"/treatments/{row['treatment_id']}/fill"
    assert c.post(fill, headers=h["technician"], json={"drug": " "}).status_code == 422
    assert c.post(fill, headers=h["technician"], json={"lot": "L1"}).status_code == 200
    assert ask(env, pid)[0]["status"] == "open"                                     # the drug is still unknown
    told = c.post(f"/tasks/{task['task_id']}/done", headers=h["technician"], json={"resolution": "it was faricimab"})
    assert told.status_code == 409 and "under Treatments" in told.text and ask(env, pid)[0]["status"] == "open"       # an answer in the task alone is seen by nobody
    assert c.post(fill, headers=h["technician"], json={"drug": "faricimab"}).json()["lot"] == "L1"
    assert (ask(env, pid)[0]["status"], ask(env, pid)[0]["resolution"]) == ("done", "recorded on the chart: faricimab")
    assert c.post(fill, headers=h["provider"], json={"drug": "Eylea"}).status_code == 409   # on record: never overwritten
    assert c.post(fill, headers=h["provider"], json={"drug": "Eylea", "lot": "L2"}).status_code == 409
    assert rows(env, pid)[0]["drug"] == "faricimab"


def test_the_working_draft_keeps_the_drug(env, h):
    c = env["client"]
    eid, pid, note, body = new_visit(c, h, AMD)
    detail = [{"code": "67028", "eye": "OD", "drug": "Vabysmo 6 mg", "lot": "7"}]
    content = {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}
    put = c.put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json={"source_draft_version": note["draft_version"], "expected_revision": 0,
                "request_id": "00000000-0000-4000-8000-0000000000a1", "content": {**content, "treatments": detail}})
    assert put.status_code == 200, put.text
    assert c.get(f"/encounters/{eid}/physician-draft", headers=h["provider"]).json()["working"]["content"]["treatments"] == detail


# ---------- the chart ----------

def add(c, h, pid, role="technician", **body):
    return c.post(f"/patients/{pid}/treatments", headers=h[role], json={"name": "Intravitreal injection", "eye": "OD", "done_on": "2025-05-01", **body})


def test_earlier_treatments_are_typed_in_and_taken_off_with_a_reason(env, h):
    c = env["client"]
    _, pid = signed(c, h)
    made = add(c, h, pid, eye="OU", drug="aflibercept", note="elsewhere, 4th injection")
    assert made.status_code == 201 and [m["eye"] for m in made.json()] == ["OD", "OS"]
    assert add(c, h, pid, done_on=str(dt.date.today() + dt.timedelta(days=1))).status_code == 422
    assert add(c, h, pid, done_on="0026-12-01").status_code == 422                     # a half-typed year
    assert add(c, h, pid, drug="aflibercept").status_code == 409                      # Save pressed twice
    assert add(c, h, pid, name=" ").status_code == 422 and add(c, h, pid, eye="right").status_code == 422
    assert add(c, h, pid, role="frontdesk").status_code == 403
    mine = next(r for r in rows(env, pid) if r["source"] == "signed visit")
    off = lambda tid, role: c.post(f"/treatments/{tid}/remove", headers=h[role], json={"reason": "wrong patient"})  # noqa: E731
    assert off(mine["treatment_id"], "technician").status_code == 403                # a signed one: the physician's
    assert off(made.json()[1]["treatment_id"], "technician").status_code == 200
    assert off(made.json()[1]["treatment_id"], "technician").status_code == 409
    assert off(mine["treatment_id"], "provider").status_code == 200
    chart = c.get(f"/patients/{pid}", headers=h["provider"]).json()["treatments"]
    assert len(chart) == 3 and sum(r["removed_at"] is not None for r in chart) == 2  # taken off, still readable
    nxt = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    assert [r["drug"] for r in c.get(f"/encounters/{nxt}", headers=h["provider"]).json()["context"]["treatments"]] == ["aflibercept"]


def test_the_database_keeps_a_treatment_as_it_was_recorded(env, h):
    c = env["client"]
    eid, pid = signed(c, h)
    tid = rows(env, pid)[0]["treatment_id"]
    with psycopg.connect(env["owner"]) as conn:
        for change in ("drug = 'x'", "drug = NULL"):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(f"UPDATE treatments SET {change} WHERE treatment_id = %s", (tid,))
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():        # a signed visit gets no second injection
            conn.execute("INSERT INTO treatments (clinic_id, patient_id, encounter_id, code, name, eye, done_on, source, recorded_by) SELECT clinic_id, patient_id, encounter_id, "
                         "code, name, eye, done_on, source, recorded_by FROM treatments WHERE treatment_id = %s", (tid,))
        for col in ("eye", "done_on", "patient_id", "name", "encounter_id", "recorded_by"):
            assert not conn.execute("SELECT has_column_privilege('ehr_app', 'treatments', %s, 'UPDATE')", (col,)).fetchone()[0]
        assert not conn.execute("SELECT has_table_privilege('ehr_app', 'treatments', 'DELETE')").fetchone()[0]
