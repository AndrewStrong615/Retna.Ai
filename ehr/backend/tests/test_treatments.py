"""Treatments given: from the signed procedures only, the drug from the physician only, the history at the next visit (app/treatments.py, migration 038)."""
import datetime as dt
import json
from pathlib import Path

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


def eyes(*procedures):
    return [(r["name"], r["eye"]) for r in t.done(procedures)]


def test_the_drugs_that_were_named_are_the_offered_answers():
    assert t.heard("Was on Eylea, then aflibercept 8 mg; today Vabysmo, not Eylea") == ["aflibercept (Eylea)", "aflibercept 8 mg (Eylea HD)", "faricimab (Vabysmo)"]
    for said in ("Eylea HD", "Eylea-HD", "Eylea, 8 mg,", "Eylea eight milligrams", "high dose Eylea"):
        assert t.heard(f"Injected {said} OD today.") == ["aflibercept 8 mg (Eylea HD)"], said
    assert t.heard("Injected Eylea OD today, 8 milligrams.") == ["aflibercept (Eylea)"]      # a strength is written only when it was said with the name
    assert t.heard("Injected OD today.") == []


@pytest.mark.parametrize("text, want", [
    ("We switched the right eye from Avastin to Vabysmo and injected it today.", [("Avastin", ["OD"], True), ("Vabysmo", ["OD"], False)]),
    ("Switched Avastin OD to Vabysmo.", [("Avastin", ["OD"], True), ("Vabysmo", ["OD"], False)]),
    ("Changed to Vabysmo from Eylea OS.", [("Vabysmo", ["OS"], False), ("Eylea", ["OS"], True)]),
    ("Last Eylea left eye was six weeks ago.", [("Eylea", ["OS"], True)]),
    ("Injected Avastin right eye, Eylea left eye.", [("Avastin", ["OD"], False), ("Eylea", ["OS"], False)]),
    ("Stop Avastin, start Eylea.", [("Avastin", [], True), ("Eylea", [], False)]),
    ("Persistent fluid despite monthly Avastin OS, now Vabysmo.", [("Avastin", ["OS"], True), ("Vabysmo", ["OS"], False)]),
    ("Injected Avastin, sorry, Eylea, right eye.", [("Avastin", ["OD"], True), ("Eylea", ["OD"], False)]),
    ("Injected OD today.", None)])
def test_the_sentences_above_the_drug_buttons(text, want):
    """They are shown as they were said; eyes and past only sort the buttons, so a wrong one can hide nothing."""
    got = t.drug_quotes(text)
    assert [q["text"] for q in got] == ([text] if want else [])
    assert not want or [(d["drug"].split("(")[1][:-1], d["eyes"], d["past"]) for d in got[0]["drugs"]] == want
    assert {d["drug"] for q in got for d in q["drugs"]} == set(t.heard(text))


def test_every_drug_heard_stands_in_a_sentence():
    for v in json.loads((Path(__file__).parent / "whole_visits.json").read_text()):
        assert {d["drug"] for q in t.drug_quotes(v["say"]) for d in q["drugs"]} == set(t.heard(v["say"])), v["name"]


def test_both_sides_on_one_line_are_two_treatments():
    assert [r["eye"] for r in t.done([P("66761", "LT", "RT"), P("68761", "E1"), P("0198T")])] == ["OD", "OS", "OS"]


def test_only_surgery_codes_are_treatments():
    assert eyes(P("67228", "RT"), P("92020"), BOTH, P("67820", "E1")) == [
        ("Panretinal laser (PRP)", "OD"), ("Intravitreal injection", "OD"), ("Intravitreal injection", "OS"), ("Procedure 67820", "OS")]


def test_the_same_treatment_twice_is_refused_unless_a_modifier_says_why():
    assert t.billed_twice([RT, LT]) == t.billed_twice([RT, P("67028", "RT", "76")]) == t.billed_twice([P("67840", "RT", "E3"), P("67840", "RT", "E4", "59")]) == []
    assert t.billed_twice([RT, BOTH]) == ["procedure 67028 is listed twice for the right eye: remove one of the two"]


# ---------- a signed visit ----------

def signed(c, h, text=AMD, change=None, drug="faricimab", **detail):
    """The physician picks the drug for each treatment of the draft."""
    eid, pid, note, body = new_visit(c, h, text, tech={"va_sc_od": "20/60", "iop_od": 17})
    body["treatments"] = [{"code": r["code"], "eye": r["eye"], "drug": drug, **detail} for r in t.done([Code(**p) for p in note["billing"]["procedures"]])]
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
    assert note["content"]["treatments"] == [{"code": "67028", "name": "Intravitreal injection", "eye": "OD", "drug": "faricimab", "lot": "AB123"}]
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
    assert len(note["billing"]["procedures"]) == 1
    twice = {**body, "billing": {**body["billing"], "procedures": body["billing"]["procedures"] * 2}}
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=twice)
    assert r.status_code == 422 and "listed twice for the right eye" in r.text and rows(env, pid) == []


@pytest.mark.parametrize("typed", ["unknown.", "Not sure", "(unknown)", "n.a.", "N/A", "TBD", "don't know", "?", " "])
def test_not_knowing_is_no_drug(typed):
    assert t.Detail(code="67028", eye="OD", drug=typed).drug is None and t.Detail(code="67028", eye="OD", drug="Nacl 1%").drug == "Nacl 1%"


def test_a_drug_is_offered_and_never_filled_in(env, h):
    c = env["client"]
    _, _, note, _ = new_visit(c, h, "She was given Avastin OD. Fluid is worse. Injected Vabysmo OD today. Assessment: wet AMD OD. Plan: return 6 weeks.")
    assert note["drugs_heard"] == ["bevacizumab (Avastin)", "faricimab (Vabysmo)"] and not note.get("treatments")
    _, pid = signed(c, h, drug=" Unknown ")
    assert rows(env, pid)[0]["drug"] is None and len(ask(env, pid)) == 1              # "unknown" is no drug: the question stays open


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


def test_a_question_handed_to_the_physicians_is_closed_by_the_chart_too(env, h):
    c = env["client"]
    _, pid = signed(c, h, drug=None)
    c.post(f"/tasks/{ask(env, pid)[0]['task_id']}/done", headers=h["technician"], json={"resolution": "not in the log", "outcome": "not-done"})
    handed = lambda: owner_rows(env, "SELECT status, role FROM tasks WHERE patient_id = %s AND title LIKE 'Not done: Which drug%%'", pid)  # noqa: E731
    assert handed() == [{"status": "open", "role": "provider"}]
    assert c.post(f"/treatments/{rows(env, pid)[0]['treatment_id']}/fill", headers=h["provider"], json={"drug": "faricimab"}).status_code == 200
    assert handed()[0]["status"] == "done"


def test_a_treatment_corrected_by_hand_keeps_that_days_numbers(env, h):
    c = env["client"]
    _, pid = signed(c, h)
    c.post(f"/treatments/{rows(env, pid)[0]['treatment_id']}/remove", headers=h["provider"], json={"reason": "wrong drug"})
    assert add(c, h, pid, done_on=str(dt.date.today()), drug="aflibercept").status_code == 201
    nxt = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    (seen,) = c.get(f"/encounters/{nxt}", headers=h["provider"]).json()["context"]["treatments"]
    assert (seen["drug"], seen["va"], seen["iop"]) == ("aflibercept", "20/60", 17)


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
    left = add(c, h, pid, eye="OU", drug="aflibercept", name="Avastin injection", done_on="2025-05-02") and add(c, h, pid, eye="OS", name="Focal laser", done_on="2025-05-03")
    assert left.status_code == 201 and "already on the list for that day: the left eye" in add(c, h, pid, eye="OU", name="Focal laser", done_on="2025-05-03").text
    assert "add the drug there" in add(c, h, pid, eye="OS", name="Focal laser", done_on="2025-05-03", drug="x1").text
    for r in rows(env, pid):
        if str(r["done_on"]) in ("2025-05-02", "2025-05-03"):
            assert c.post(f"/treatments/{r['treatment_id']}/remove", headers=h["technician"], json={"reason": "test"}).status_code == 200
    assert add(c, h, pid, name=" ").status_code == 422 and add(c, h, pid, eye="right").status_code == 422
    assert add(c, h, pid, role="frontdesk").status_code == 403
    mine = next(r for r in rows(env, pid) if r["source"] == "signed visit")
    off = lambda tid, role: c.post(f"/treatments/{tid}/remove", headers=h[role], json={"reason": "wrong patient"})  # noqa: E731
    assert off(mine["treatment_id"], "technician").status_code == 403                # a signed one: the physician's
    assert off(made.json()[1]["treatment_id"], "technician").status_code == 200
    assert off(made.json()[1]["treatment_id"], "technician").status_code == 409
    assert off(mine["treatment_id"], "provider").status_code == 200
    chart = c.get(f"/patients/{pid}", headers=h["provider"]).json()["treatments"]
    assert len(chart) == 6 and sum(r["removed_at"] is not None for r in chart) == 5  # taken off, still readable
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


@pytest.mark.parametrize("said,drug", [("don\u2019t know", None), ("Can't recall.", None), ("not given", None), ("same", None), ("unclear?", None), ("Not Eylea", "Not Eylea"), ("\u30a2\u30a4\u30ea\u30fc\u30a2", "\u30a2\u30a4\u30ea\u30fc\u30a2")])
def test_what_is_no_answer_is_never_a_drug(said, drug):
    assert t._said(said) == drug
