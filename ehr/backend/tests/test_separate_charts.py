"""Two charts that were joined by mistake come apart again (app/join_charts.py, migration 048): each person gets back what is theirs, also when it was changed meanwhile, the drug checks of both
lose nothing, and what nobody can decide is named. Then: whose second chart is mentioned at all. Every case here was found by a reviewer. Synthetic patients, real PostgreSQL."""
import datetime as dt
import uuid

import psycopg
import pytest

from app import join_charts
from tests.test_join_charts import add, chart, h, joined, look, press, register, separate, two, visit  # noqa: F401
from app import worker
from tests.test_imaging import PNG, store, study, up  # noqa: F401
from tests.test_integrity import CountingHouse, new_visit, owner_rows, queue  # noqa: F401
from tests.test_outside_reports import send as send_report
from tests.test_task_outcomes import PLAN
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.review_util import sign_confirming

CATARACT = "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."


def rows(env, table, pid):
    return owner_rows(env, f"SELECT * FROM {table} WHERE patient_id = %s", pid)


def signed(env, h, pid, text=CATARACT, **more):
    eid, _, _, body = new_visit(env["client"], h, text, pid=pid)
    r = sign_confirming(env["client"], h["provider"], eid, body | more)
    assert r.status_code == 200, r.text
    return eid


def pay(env, h, pid, amount, kind="payment", **k):
    return env["client"].post(f"/patients/{pid}/payments", headers=h["frontdesk"], json={"payment_id": str(uuid.uuid4()), "kind": kind, "amount": amount, "method": "cash", **k})


def book(env, h, recall, at="2031-01-05T15:00:00Z", **k):
    r = env["client"].post(f"/recalls/{recall['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": at, **k})
    assert r.status_code == 201, r.text
    return r.json()["appointment_id"]


def doctor(env):
    return str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"])


def alerts(env, h, eid, *drugs):
    r = env["client"].post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": [{"name": d, "eye": "OU", "sig": "twice a day"} for d in drugs]})
    return [(a["severity"], a["message"]) for a in r.json()]


def names(env, h, pid, what, key):
    return [x[key] for x in chart(env, h, pid)[what]]


# ---------- each gets back what is theirs ----------

def told(env, pid) -> str:
    """What the technician is told about this chart."""
    return "\n".join(t["detail"] for t in rows(env, "tasks", pid) if t["title"] == join_charts.MIXED)


def test_a_follow_up_goes_back_with_its_booking(env, h):
    a, b = two(env, h)
    signed(env, h, b)
    j = joined(env, h, a, b)
    book(env, h, rows(env, "recalls", a)[0])
    assert separate(env, h, j).status_code == 200
    assert not rows(env, "appointments", a) and not rows(env, "recalls", a)
    [r], [x] = rows(env, "recalls", b), rows(env, "appointments", b)
    assert r["status"] == "scheduled" and x["recall_id"] == r["recall_id"]


def test_a_follow_up_done_at_the_other_persons_visit_is_due_again(env, h):
    a, b = two(env, h)
    signed(env, h, b)
    j = joined(env, h, a, b)
    [r] = rows(env, "recalls", a)
    signed(env, h, a, "Lens OD 2+ NS. Assessment: cataract OD. Plan: observe.", fulfilled_recalls=[str(r["recall_id"])])
    assert separate(env, h, j).status_code == 200
    assert [x["due_on"] for x in rows(env, "recalls", b) if x["status"] == "due"] == [r["due_on"]]
    assert b in [x["patient_id"] for x in env["client"].get("/recalls", headers=h["frontdesk"]).json()]


def test_a_booking_checked_in_to_the_other_persons_visit_is_open_again(env, h):
    a, b = two(env, h)
    signed(env, h, a)
    x = book(env, h, rows(env, "recalls", a)[0], (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=1)).isoformat(), provider_id=doctor(env))
    theirs = visit(env, h, b)
    j = joined(env, h, a, b)
    r = env["client"].post(f"/appointments/{x}/check-in?confirm_second=true", headers=h["frontdesk"])
    assert r.status_code in (200, 201), r.text
    assert separate(env, h, j).status_code == 200
    [mine] = rows(env, "appointments", a)
    assert str(r.json()["encounter"]["encounter_id"]) == theirs
    assert (mine["status"], mine["encounter_id"]) == ("scheduled", None) and [z["status"] for z in rows(env, "recalls", a)] == ["scheduled"]
    assert not rows(env, "appointments", b) and [str(e["encounter_id"]) for e in rows(env, "encounters", b)] == [theirs]


def test_money_goes_back_and_the_next_payment_is_taken(env, h):
    """The refund of the other person's money left the kept chart below zero, and every later payment there was refused."""
    a, b = two(env, h)
    assert pay(env, h, b, 40).status_code == 201
    j = joined(env, h, a, b)
    assert pay(env, h, a, 40, "refund", note="paid too much").status_code == 201
    r = separate(env, h, j)
    assert any(t.startswith("Refund of $40") for t in r.json()["stayed"]), r.text
    assert pay(env, h, a, 20).status_code == 201


def test_the_report_of_a_referral_goes_back_with_it(env, h):
    a, b = two(env, h)
    signed(env, h, b, PLAN)
    j = joined(env, h, a, b)
    [ref] = [t for t in rows(env, "tasks", a) if t["kind"] == "referral"]
    assert send_report(env, h, ref).status_code == 201
    assert separate(env, h, j).status_code == 200
    assert [s["kind"] for s in rows(env, "imaging_studies", b)] == ["outside_report"] and not rows(env, "imaging_studies", a)
    assert [str(t["report_study_id"]) for t in rows(env, "tasks", b) if t["kind"] == "referral"] == [str(rows(env, "imaging_studies", b)[0]["study_id"])]


def test_an_address_or_insurance_that_came_over_goes_back_whole(env, h):
    """Corrected meanwhile, half of it stayed: the street of one person with the town of the other."""
    a, b = two(env, h, None, {"insurance_payer_id": "DEMO1", "insurance_member_id": "M77", "address_line": "1 Elm St", "city": "Austin", "state": "TX", "zip": "73301"})
    j = joined(env, h, a, b)
    assert env["client"].patch(f"/patients/{a}", headers=h["frontdesk"], json={"insurance_member_id": "M78", "address_line": "1 Elm Street, Apt 4"}).status_code == 200
    r, x = separate(env, h, j), chart(env, h, a)
    assert not any(x[k] for k in ("insurance_payer_id", "insurance_member_id", "address_line", "city", "state", "zip"))
    assert any("M77" in t and "M78" in t for t in r.json()["stayed"]) and chart(env, h, b)["city"] == "Austin"
    assert [t for t in rows(env, "tasks", a) if t["role"] == "frontdesk" and "Apt 4" in t["detail"]]


def test_a_birthday_corrected_meanwhile_is_named(env, h):
    a, b = two(env, h, None, {"dob": "1948-03-06"})
    j = joined(env, h, a, b)
    x = chart(env, h, a)
    was = {k: x[k] for k in ("first_name", "last_name", "dob", "sex")}
    r = env["client"].post(f"/patients/{a}/correct", headers=h["frontdesk"], json={**was, "dob": "1948-03-06", "reason": "the card says 6", "confirm": True, "was": was})
    assert r.status_code == 200, r.text
    assert any("Birthday" in t and "1948-03-05" in t for t in separate(env, h, j).json()["stayed"])


# ---------- the drug checks lose nothing ----------

def test_an_allergy_written_down_meanwhile_stands_on_both(env, h):
    a, b = two(env, h)
    eid = visit(env, h, b)
    j = joined(env, h, a, b)
    add(env, h, a, "allergies", substance="Keflex", reaction="anaphylaxis")
    add(env, h, a, "problems", description="Asthma", code="J45.909", eye="NA")
    separate(env, h, j)
    for pid, e in ((b, eid), (a, visit(env, h, a))):
        assert names(env, h, pid, "allergies", "substance") == ["Keflex"]
        got = alerts(env, h, e, "cephalexin 500 mg", "timolol 0.5%")
        assert len([m for s, m in got if s == "stop"]) >= 2, got
        assert "Keflex" in env["client"].get(f"/encounters/{e}", headers=h["provider"]).json()["context"]["mixed_up"]


def test_what_was_taken_off_meanwhile_is_back(env, h):
    a, b = two(env, h)
    s, p = add(env, h, b, "allergies", substance="sulfa", reaction="anaphylaxis"), add(env, h, b, "problems", description="Asthma", code="J45.909", eye="NA")
    j, c = joined(env, h, a, b), env["client"]
    assert c.post(f"/allergies/{s['allergy_id']}/remove", headers=h["technician"], json={"reason": "says never had it"}).status_code == 200
    assert c.post(f"/problems/{p['problem_id']}/end", headers=h["technician"], json={"outcome": "mistake", "reason": "no asthma"}).status_code == 200
    r = separate(env, h, j).json()["stayed"]
    assert names(env, h, b, "allergies", "substance") == ["sulfa"] and "Asthma" in [x["description"] for x in chart(env, h, b)["problems"] if x["status"] == "active"]
    assert not chart(env, h, a)["allergies"] and "sulfa" in told(env, a) and "Asthma" in told(env, b) and not any("sulfa" in t or "Asthma" in t for t in r)      # no diseases in the front desk's answer


def test_a_medicine_stopped_for_the_other_person_is_back_and_one_stopped_by_hand_is_asked_about(env, h):
    a, b = two(env, h)
    for pid in (a, b):
        add(env, h, pid, "medications", name="timolol 0.5%", eye="OU", sig="twice a day")
    m = add(env, h, a, "medications", name="latanoprost 0.005%", eye="OU", sig="at bedtime")
    eid = new_visit(env["client"], h, "Assessment: dry eye OU. Plan: stop timolol both eyes. Return 1 year.", pid=b)
    j = joined(env, h, a, b)
    [t] = [x for x in rows(env, "medications", a) if x["name"].startswith("timolol")]                       # exactly the same on both: one line
    assert sign_confirming(env["client"], h["provider"], eid[0], eid[3]).status_code == 200
    with psycopg.connect(env["owner"]) as o:
        o.execute("UPDATE medications SET status = 'stopped', stopped_at = now(), stopped_by = %s, stopped_reason = 'plan', stopped_encounter = %s WHERE med_id = %s", (doctor(env), eid[0], t["med_id"]))
    assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["provider"], json={"reason": "never took it"}).status_code == 200
    r = separate(env, h, j).json()["stayed"]
    assert [x["name"] for x in rows(env, "medications", a) if x["status"] == "active"] == ["timolol 0.5%"]
    assert any("timolol" in x and "again" in x for x in told(env, a).split("\n")) and any("latanoprost" in x and "ask both" in x for x in told(env, b).split("\n")) and not r


def test_a_disease_signed_at_the_other_persons_visit_stays_on_both(env, h):
    """The kept chart had it before; the other person's visit confirmed it, and separating took it away: timolol was then prescribed to an asthmatic."""
    a, b = two(env, h)
    for d, code, eye in (("Asthma", "J45.909", "NA"), ("Age-related nuclear cataract, left eye", "H25.12", "OS")):
        add(env, h, a, "problems", description=d, code=code, eye=eye)
    eid, _, _, body = new_visit(env["client"], h, CATARACT, pid=b)
    j = joined(env, h, a, b)
    body["billing"]["icd10_codes"].append({"code": "J45.909", "description": "Asthma", "eye": "NA"})
    assert sign_confirming(env["client"], h["provider"], eid, body).status_code == 200
    separate(env, h, j)
    for pid in (a, b):
        assert {"J45.909", "H25.12"} <= {p["code"] for p in rows(env, "problems", pid) if p["status"] == "active"}, pid
    assert [s for s, _ in alerts(env, h, visit(env, h, a), "timolol 0.5%")] == ["stop"]


def test_an_ended_stage_never_gives_back_nothing(env, h):
    """The stage that replaced another one is not left behind as "the same", or taking it off as a mistake would leave the patient without either."""
    a, b = two(env, h)
    add(env, h, a, "problems", code="H40.1132", description="POAG moderate", eye="OS")
    add(env, h, b, "problems", code="H40.1121", description="mild", eye="OS")
    with psycopg.connect(env["owner"]) as o:
        o.execute("""WITH n AS (INSERT INTO problems (clinic_id, patient_id, code, description, eye, source) SELECT clinic_id, patient_id, 'H40.1132', 'POAG moderate', 'OS', 'technician' FROM patients WHERE patient_id = %s
                     RETURNING problem_id) UPDATE problems SET status = 'replaced', ended_at = now(), ended_by = %s, ended_reason = 'a new stage', replaced_by = (SELECT problem_id FROM n)
                     WHERE patient_id = %s AND description = 'mild'""", (b, doctor(env), b))
    joined(env, h, a, b)
    [old] = [p for p in rows(env, "problems", a) if p["status"] == "replaced"]
    assert [p for p in rows(env, "problems", a) if p["problem_id"] == old["replaced_by"]]


def test_a_drug_or_allergy_off_one_list_and_on_the_other_is_asked_about(env, h):
    a, b = two(env, h)
    m, s = add(env, h, a, "medications", name="timolol 0.5%", eye="OU", sig="twice a day"), add(env, h, a, "allergies", substance="penicillin")
    assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["technician"], json={"reason": "short of breath on it"}).status_code == 200
    assert env["client"].post(f"/allergies/{s['allergy_id']}/remove", headers=h["technician"], json={"reason": "tested, not allergic"}).status_code == 200
    add(env, h, b, "medications", name="timolol 0.5%", eye="OU", sig="twice a day")
    add(env, h, b, "allergies", substance="penicillin")
    joined(env, h, a, b)
    [t] = [t for t in chart(env, h, a)["tasks"] if t["title"].startswith("Two charts were joined")]
    assert "timolol" in t["detail"] and "short of breath" in t["detail"] and "penicillin" in t["detail"]


def test_a_target_taken_away_on_one_chart_is_a_question(env, h):
    a, b = two(env, h)
    for pid, targets, was in ((a, {"OD": 15}, {}), (b, {"OD": 22}, {}), (b, {"OD": None}, {"OD": 22})):
        assert env["client"].post(f"/patients/{pid}/iop-target", headers=h["provider"], json={"targets": targets, "was": was}).status_code == 201
    joined(env, h, a, b)
    [t] = [t for t in rows(env, "tasks", a) if t["role"] == "provider"]
    assert "15" in t["detail"] and "taken away" in t["detail"]


def test_a_note_can_be_signed_after_its_chart_was_joined_and_the_other_one_too(env, h):
    """Made while K held B's visit, signed after K itself was joined into M: the name of a chart that is hidden now was not found (500)."""
    c = env["client"]
    k, b = two(env, h)
    m = register(env, h)["patient_id"]
    eid = visit(env, h, b)
    j = joined(env, h, k, b)
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": CATARACT})
    assert n.status_code == 200 and separate(env, h, j).status_code == 200
    joined(env, h, m, k)
    r = sign_confirming(c, h["provider"], eid, {x: n.json()[x] for x in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")})
    assert r.status_code == 200, r.text


# ---------- until a person has sorted it out, both say so ----------

def test_both_charts_say_that_two_people_were_mixed_up_until_somebody_has_asked(env, h):
    a, b = two(env, h)
    separate(env, h, joined(env, h, a, b))
    for pid in (a, b):
        assert "by mistake" in chart(env, h, pid)["mixed_up"]
        [t] = [t for t in chart(env, h, pid)["tasks"] if t["title"] == join_charts.MIXED]
        assert env["client"].post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"outcome": "done", "resolution": "asked about everything"}).status_code == 200
        assert not chart(env, h, pid)["mixed_up"]


# ---------- whose chart is mentioned, and what is asked ----------

def test_the_line_names_diseases_and_is_no_opening_of_the_chart(env, h):
    a, b = two(env, h)
    add(env, h, b, "problems", description="Asthma", code="J45.909", eye="NA")
    x = env["client"].get(f"/encounters/{visit(env, h, a)}", headers=h["provider"]).json()["context"]["other_charts"]
    assert [p["description"] for p in x[0]["problems"]] == ["Asthma"]
    who = [d for d in env["client"].get(f"/patients/{b}/access?days=30", headers=h["admin"]).json() if "Demo Provider" in d.values()]
    assert who and all(d["listed"] and not d["opened"] for d in who), who


def test_who_is_recognized(env, h):
    """The same person under a married name (birthday, first name and phone agree), a name corrected since, and a third chart of a chart that was joined already."""
    others = lambda pid: [o["patient_id"] for o in chart(env, h, pid)["other_charts"]]      # noqa: E731
    a, b = two(env, h, {"phone": "555-010-3131"}, {"last_name": "Vanderwerfgh", "phone": "555-010-3131"})
    assert others(a) == [b] and others(b) == [a]
    a, b = two(env, h)
    x = chart(env, h, b)
    was = {k: x[k] for k in ("first_name", "last_name", "dob", "sex")}
    assert env["client"].post(f"/patients/{b}/correct", headers=h["frontdesk"], json={**was, "last_name": "Vandersloot", "reason": "married", "confirm": True, "was": was}).status_code == 200
    assert others(a) == [b] and others(b) == [a]
    maiden = "Oldmaiden" + uuid.uuid4().hex[:16].translate(str.maketrans("0123456789", "ghijklmnop"))
    a, b = two(env, h, None, {"last_name": maiden})
    joined(env, h, a, b)
    third = register(env, h, last_name=maiden)["patient_id"]
    assert others(a) == [third] and others(third) == [a]
    assert [p for p in env["client"].get("/chart-doubles", headers=h["frontdesk"]).json() if {a, third} == {q["patient_id"] for q in p}]


def test_who_is_recognized_with_a_slip_a_nickname_or_a_short_phone_number(env, h):
    name = lambda: "Zq" + uuid.uuid4().hex[:16].translate(str.maketrans("0123456789", "ghijklmnop"))      # noqa: E731
    phone = "555-010-7711"

    def pair(first, second, n=None):
        n = n or name()
        a, b = (register(env, h, **{"last_name": n, "dob": "1948-03-05", **x})["patient_id"] for x in (first, second))
        seen = {[str(o["patient_id"]) for o in chart(env, h, x)["other_charts"]] == [str(y)] for x, y in ((a, b), (b, a))}
        listed = any({a, b} == {q["patient_id"] for q in p} for p in env["client"].get("/chart-doubles", headers=h["frontdesk"]).json())
        assert seen == {listed}, (first, second)         # the line on both charts and the list say the same
        return listed
    n = name()
    assert pair({"first_name": "Robert J"}, {"first_name": "Robert", "dob": "1948-05-03"})
    assert pair({"first_name": "Robert"}, {"first_name": n, "last_name": "Robert", "dob": "1948-03-06"}, n)
    assert pair({"first_name": "Mrs. Rosa"}, {"first_name": "Rosa", "dob": "1948-03-06"})
    assert pair({"first_name": "Jacob"}, {"first_name": "Jake"})
    assert pair({"first_name": "Robert", "phone": phone}, {"first_name": "Bob", "dob": "1948-05-03", "phone": phone})
    assert pair({"first_name": "Rosa", "phone": phone}, {"first_name": "Rosa", "last_name": name(), "phone": "010-7711"})
    assert not pair({"first_name": "Robert"}, {"first_name": "Bob", "dob": "1948-05-03"})             # nothing but a nickname and a birthday that is not the same
    assert not pair({"first_name": "Paul", "sex": "M"}, {"first_name": "Paula", "sex": "F"})
    assert not pair({"first_name": "Twin A"}, {"first_name": "Twin B"})


def test_a_chart_that_was_another_persons_by_mistake_is_not_that_person(env, h):
    a, b = two(env, h)
    x = chart(env, h, b)
    was = {k: x[k] for k in ("first_name", "last_name", "dob", "sex")}
    new = {"first_name": "Oluwaseun", "last_name": "Q" + uuid.uuid4().hex[:6], "dob": "1981-11-30", "sex": was["sex"]}
    assert env["client"].post(f"/patients/{b}/correct", headers=h["frontdesk"], json={**new, "reason": "registered under the wrong name", "confirm": True, "was": was}).status_code == 200
    assert chart(env, h, a)["other_charts"] == chart(env, h, b)["other_charts"] == []


def test_twins_are_asked_about(env, h):
    for x, y in (("Jayden", "Hayden"), ("Daniel", "Danielle")):
        a, b = two(env, h, {"first_name": x}, {"first_name": y})
        assert "name" in [q["code"] for q in look(env, h, a, b).json()["questions"]], (x, y)
        assert press(env, h, a, b, yes=False).status_code == 409


def test_two_people_stay_two_when_one_of_them_is_joined_with_a_third(env, h):
    a, b = two(env, h)
    d = register(env, h, last_name=chart(env, h, a)["last_name"])["patient_id"]
    assert env["client"].post(f"/patients/{b}/apart", headers=h["frontdesk"], json={"other": d}).status_code == 200
    joined(env, h, a, b)
    assert not chart(env, h, a)["other_charts"] and "apart" in [q["code"] for q in look(env, h, a, d).json()["questions"]]


def test_an_interpreter_that_is_needed_wins(env, h):
    for a, b in ((("English", False), ("Vietnamese", True)), (("Vietnamese", True), ("English", False))):
        a, b = two(env, h, *({"language": lang, "needs_interpreter": need} for lang, need in (a, b)))
        joined(env, h, a, b)
        assert (chart(env, h, a)["language"], chart(env, h, a)["needs_interpreter"]) == ("Vietnamese", True)


def test_two_charts_that_both_took_in_another_say_what_to_do(env, h):
    a, b = two(env, h)
    x, y = (register(env, h, last_name=chart(env, h, a)["last_name"])["patient_id"] for _ in range(2))
    joined(env, h, a, b), joined(env, h, x, y)
    r = press(env, h, a, x)
    assert r.status_code == 409 and "separate one of those first" in r.text


def test_an_old_number_in_a_form_leads_to_the_kept_chart(env, h):
    a, b = two(env, h)
    joined(env, h, a, b)
    c = env["client"]
    for r in (c.post("/appointments", headers=h["frontdesk"], json={"patient_id": b, "starts_at": "2031-01-05T15:00:00Z", "reason": "x", "provider_id": doctor(env)}),
              c.post("/encounters", headers=h["provider"], json={"patient_id": b}), pay(env, h, b, 10)):
        assert r.status_code == 409 and r.json()["detail"]["code"] == "joined" and r.json()["detail"]["joined_into"] == a, r.text


# ---------- notes signed while two people shared a chart (second review) ----------

def sign(env, h, eid, text, meds=None, codes=(), **more):
    """Dictate and sign a visit that is open; every question about the medication list is answered with "stopped"."""
    c = env["client"]
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": text}).json()
    body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    body["billing"]["icd10_codes"] += codes
    if meds:
        body["medications"] = meds
    ml = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": body["medications"], "plan_text": body["findings"].get("plan_text"), "orders": body["orders"], "follow_up": body["follow_up"]}).json()
    body["medication_list"] = {"shown": ml["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in ml["questions"]]}
    r = sign_confirming(c, h["provider"], eid, body | more)
    assert r.status_code == 200, r.text
    return body


def active(env, pid, table="medications", key="sig"):
    return [r[key] for r in rows(env, table, pid) if r["status"] == "active"]


TIMOLOL = {"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}
ASTHMA = {"code": "J45.909", "description": "Asthma", "eye": "NA"}


@pytest.mark.parametrize("own", ["a", "b"])
def test_a_diagnosis_the_other_person_had_already_is_written_down_for_the_one_it_was_signed_for(env, h, own):
    a, b = two(env, h)
    had, signs = (a, b) if own == "a" else (b, a)
    add(env, h, had, "problems", **ASTHMA)
    v = visit(env, h, signs)
    j = joined(env, h, a, b)
    sign(env, h, v, CATARACT, codes=[ASTHMA])
    assert separate(env, h, j).status_code == 200
    for pid in (a, b):
        assert active(env, pid, "problems", "code").count("J45.909") == 1 and any(s == "stop" for s, _ in alerts(env, h, visit(env, h, pid), "timolol 0.5%"))
    assert "Asthma, signed at the visit" in told(env, signs)


def test_a_stage_signed_for_one_is_the_stage_of_that_one_only(env, h):
    """Both had mild glaucoma; the visit of B says severe. A keeps mild, B's mild is history, and ending B's severe as a mistake gives B, not A, the old line back."""
    a, b = two(env, h)
    for pid in (a, b):
        add(env, h, pid, "problems", code="H40.1131", description="POAG mild", eye="OU")
    v = visit(env, h, b)
    j = joined(env, h, a, b)
    sign(env, h, v, CATARACT, codes=[{"code": "H40.1133", "description": "POAG severe", "eye": "OU"}])
    assert separate(env, h, j).status_code == 200
    glaucoma = lambda pid: [p["code"] for p in rows(env, "problems", pid) if p["status"] == "active" and p["code"].startswith("H40")]      # noqa: E731
    assert (glaucoma(a), glaucoma(b)) == (["H40.1131"], ["H40.1133"])
    [severe] = [p for p in rows(env, "problems", b) if p["code"] == "H40.1133"]
    assert env["client"].post(f"/problems/{severe['problem_id']}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "wrong stage"}).status_code == 200
    assert (glaucoma(a), glaucoma(b)) == (["H40.1131"], ["H40.1131"])


@pytest.mark.parametrize("text,meds,then", [
    ("Assessment: dry eye OU. Plan: stop timolol both eyes. Return 1 year.", None, []),
    ("Assessment: dry eye OU. Plan: Timolol 0.5% both eyes once a day. Return 1 year.", [TIMOLOL | {"sig": "once a day"}], ["once a day"])])
def test_a_medicine_both_had_follows_the_note_of_the_one_who_was_seen(env, h, text, meds, then):
    a, b = two(env, h)
    for pid in (a, b):
        add(env, h, pid, "medications", **TIMOLOL)
    v = visit(env, h, b)
    j = joined(env, h, a, b)
    sign(env, h, v, text, meds)
    assert separate(env, h, j).status_code == 200
    assert active(env, a) == ["twice a day"] and active(env, b) == then


def test_a_medicine_only_the_other_person_had_is_prescribed_for_the_one_who_was_seen(env, h):
    a, b = two(env, h)
    add(env, h, a, "medications", **TIMOLOL)
    v = visit(env, h, b)
    j = joined(env, h, a, b)
    sign(env, h, v, "Assessment: dry eye OU. Plan: Timolol 0.5% both eyes twice a day. Return 1 year.", [TIMOLOL])
    assert separate(env, h, j).status_code == 200
    assert active(env, a) == active(env, b) == ["twice a day"]
    assert [t["kind"] for t in rows(env, "tasks", b) if "timolol" in t["title"]] == ["rx"]         # it was never sent for this patient


def test_a_medicine_of_one_visit_that_the_other_visit_stopped_is_back(env, h):
    a, b = two(env, h)
    va, vb = visit(env, h, a), visit(env, h, b)
    j = joined(env, h, a, b)
    sign(env, h, va, "Assessment: dry eye OU. Plan: Timolol 0.5% both eyes twice a day. Return 1 year.", [TIMOLOL])
    sign(env, h, vb, "Assessment: dry eye OU. Plan: stop timolol both eyes. Return 1 year.")
    assert separate(env, h, j).status_code == 200
    assert active(env, a) == ["twice a day"] and active(env, b) == []


def test_what_was_written_down_and_taken_off_meanwhile_stands_on_both(env, h):
    a, b = two(env, h)
    j = joined(env, h, a, b)
    s, p = add(env, h, a, "allergies", substance="penicillin", reaction="anaphylaxis"), add(env, h, a, "problems", **ASTHMA)
    c = env["client"]
    assert c.post(f"/allergies/{s['allergy_id']}/remove", headers=h["technician"], json={"reason": "patient says never"}).status_code == 200
    assert c.post(f"/problems/{p['problem_id']}/end", headers=h["technician"], json={"outcome": "mistake", "reason": "no asthma"}).status_code == 200
    assert separate(env, h, j).status_code == 200
    for pid in (a, b):
        assert sum(x == "stop" for x, _ in alerts(env, h, visit(env, h, pid), "amoxicillin 500 mg", "timolol 0.5%")) == 2


def test_an_allergy_said_at_both_visits_and_the_same_orders_are_tasks_for_both(env, h):
    a, b = two(env, h)
    va, vb = visit(env, h, a), visit(env, h, b)
    j = joined(env, h, a, b)
    text = "Patient is allergic to sulfa. Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year. Order OCT macula OU. Refer to retina OD."
    sign(env, h, va, text)
    sign(env, h, vb, text)
    assert separate(env, h, j).status_code == 200
    for pid in (a, b):
        open_ = [t["title"] for t in rows(env, "tasks", pid) if t["status"] == "open"]
        assert [sum(w in t for t in open_) for w in ("sulfa", "OCT macula", "retina")] == [1, 1, 1], open_


def test_a_scan_of_one_person_does_not_close_the_order_of_the_other(env, h):
    c = env["client"]
    a, b = two(env, h)
    signed(env, h, a, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year. Order OCT macula OU.")
    with psycopg.connect(env["owner"]) as o:
        o.execute("SET session_replication_role = replica")
        o.execute("UPDATE tasks SET created_at = created_at - interval '20 days' WHERE patient_id = %s", (a,))
        o.execute("UPDATE encounters SET date_of_service = date_of_service - 20 WHERE patient_id = %s", (a,))
    v = visit(env, h, b)
    j = joined(env, h, a, b)
    s = study(c, h, a, encounter_id=v, kind="oct_macula", eye="OU")
    assert up(c, h, s["study_id"], PNG, "image/png", eye="OU").status_code == 201
    order = lambda: [t["status"] for t in rows(env, "tasks", a) if t["kind"] == "order"]      # noqa: E731
    assert order() == ["done"]
    assert separate(env, h, j).status_code == 200
    assert order() == ["open"]


def test_the_booking_of_a_new_follow_up_and_one_closed_by_hand_go_with_their_patient(env, h):
    a, b = two(env, h)
    signed(env, h, a)
    v = visit(env, h, b)
    j = joined(env, h, a, b)
    [old] = rows(env, "recalls", a)
    sign(env, h, v, CATARACT)
    [new] = [r for r in rows(env, "recalls", a) if r["recall_id"] != old["recall_id"]]
    book(env, h, new)
    assert env["client"].post(f"/recalls/{old['recall_id']}/close", headers=h["frontdesk"], json={"reason": "has another one"}).status_code == 200
    stayed = separate(env, h, j).json()["stayed"]
    assert [r["status"] for r in rows(env, "recalls", b)] == ["scheduled"] and len(rows(env, "appointments", b)) == 1
    assert sorted(r["status"] for r in rows(env, "recalls", a)) == ["closed", "due"] and any("has another one" in t and "due again" in t for t in stayed)


def test_a_follow_up_done_at_a_third_persons_visit_comes_back_once(env, h):
    a, b = two(env, h)
    third = register(env, h, last_name=chart(env, h, a)["last_name"])["patient_id"]
    signed(env, h, a)
    first = joined(env, h, a, b)
    v = visit(env, h, third)
    second = joined(env, h, a, third)
    [r] = rows(env, "recalls", a)
    sign(env, h, v, "Lens OD 2+ NS. Assessment: cataract OD. Plan: observe.", fulfilled_recalls=[str(r["recall_id"])])
    assert separate(env, h, second).status_code == separate(env, h, first).status_code == 200
    assert sorted(x["status"] for x in rows(env, "recalls", a)) == ["done", "due"]


def test_a_claim_and_a_letter_that_went_out_are_told_to_the_people_who_can_put_them_right(env, h, tmp_path, queue):
    c = env["client"]
    a, b = two(env, h, {"insurance_payer_id": "DEMO1", "insurance_member_id": "AAA1", "primary_care_name": "Dr. Ann Lee", "primary_care_contact": "1 Main"})
    gone, waits = visit(env, h, b), visit(env, h, b)
    j = joined(env, h, a, b)
    for v in (gone, waits):
        sign(env, h, v, "Lens OS 2+ NS. Assessment: cataract OS. Plan: Letter to primary care. Return 1 year.")
    worker.run_once(CountingHouse(tmp_path))
    [l] = [x for x in rows(env, "letters", a) if str(x["encounter_id"]) == gone]
    version = c.get(f"/letters/{l['letter_id']}", headers=h["frontdesk"]).json()["content"]["version"]
    assert c.post(f"/letters/{l['letter_id']}/sent", headers=h["frontdesk"], json={"how": "mailed", "to_name": "Dr. Ann Lee", "to_contact": "1 Main", "version": version}).status_code == 200
    assert c.post(f"/patients/{a}/prior-auths", headers=h["biller"], json={"cpt_code": "67028", "eye": "OD"}).status_code == 201
    stayed = "\n".join(separate(env, h, j).json()["stayed"])
    assert "DEMO1 AAA1" in stayed and "Dr. Ann Lee" in stayed and "Prior authorization for 67028 OD" in stayed
    tasks = {(t["role"], t["title"]) for t in rows(env, "tasks", b) if t["status"] == "open"}
    assert {("biller", "This claim went to another person's insurance"), ("admin", "A letter may have gone to another person's doctor"), ("frontdesk", "Letter to primary care")} <= tasks
    [l] = [x for x in rows(env, "letters", b) if str(x["encounter_id"]) == waits]
    assert l["to_name"] is None and l["to_contact"] is None


def test_the_warning_stands_until_somebody_has_gone_through_the_lists_and_ends_when_they_are_joined_again(env, h):
    c = env["client"]
    a, b = two(env, h)
    add(env, h, b, "problems", **ASTHMA)
    j = joined(env, h, a, b)
    add(env, h, a, "problems", description="Diabetes", code="E11.9", eye="NA")
    assert not any("Diabetes" in t for t in separate(env, h, j).json()["stayed"])                    # the front desk sees no diseases ...
    assert "Diabetes" not in chart(env, h, a, "frontdesk")["mixed_up"] and "Diabetes" in chart(env, h, a, "admin")["mixed_up"]
    [t] = [t for t in rows(env, "tasks", a) if t["title"] == join_charts.MIXED]
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"outcome": "not-done", "resolution": "no answer"}).status_code == 200
    assert "Diabetes" in chart(env, h, a)["mixed_up"]                                             # nobody has asked yet
    j = joined(env, h, a, b)
    assert chart(env, h, a)["mixed_up"] is None and not [t for t in rows(env, "tasks", a) if "mixed up" in t["title"] and t["status"] == "open"]
    assert separate(env, h, j).status_code == 200
    [t] = [t for t in rows(env, "tasks", a) if t["title"] == join_charts.MIXED and t["status"] == "open"]
    assert c.post(f"/tasks/{t['task_id']}/done", headers=h["technician"], json={"outcome": "done", "resolution": "asked both"}).status_code == 200
    assert chart(env, h, a)["mixed_up"] is None and chart(env, h, b)["mixed_up"]


def test_the_front_desk_sees_no_diseases_of_the_other_chart(env, h):
    a, b = two(env, h)
    add(env, h, b, "problems", **ASTHMA)
    add(env, h, b, "allergies", substance="sulfa")
    for role, sees in (("frontdesk", False), ("admin", True)):
        [o] = chart(env, h, a, role)["other_charts"]
        assert ("problems" in o) is sees and [x["substance"] for x in o["allergies"]] == ["sulfa"]
        x = look(env, h, a, b, role).json()
        assert ("problems" in x["kept"], "problems" in x["other"]) == (sees, sees)


def test_the_line_tells_what_was_mentioned_and_why_a_medicine_was_stopped(env, h):
    a, b = two(env, h)
    signed(env, h, b, "Patient is allergic to sulfa. " + CATARACT)
    m = add(env, h, b, "medications", **TIMOLOL)
    assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["provider"], json={"reason": "short of breath"}).status_code == 200
    [o] = chart(env, h, a)["other_charts"]
    assert o["mentioned"] == ["sulfa"] and [(x["name"], x["reason"]) for x in o["stopped"]] == [("timolol 0.5%", "short of breath")]


# ---------- third review ----------

def close(env, h, t, outcome="done", resolution="called in"):
    r = env["client"].post(f"/tasks/{t['task_id']}/done", headers=h[t["role"]], json={"outcome": outcome, "resolution": resolution})
    assert r.status_code == 200, r.text


def test_a_visit_that_came_from_ones_own_booking_goes_back(env, h):
    """Booked before the charts were joined, checked in and signed while they were; and one booked for the follow-up of such a visit."""
    c = env["client"]
    a, b = two(env, h)
    soon = lambda n: (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=n)).isoformat()      # noqa: E731
    booked = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": b, "starts_at": soon(2), "reason": "dry eye", "provider_id": doctor(env)}).json()["appointment_id"]
    j = joined(env, h, a, b)
    first = c.post(f"/appointments/{booked}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    sign(env, h, first, CATARACT)
    again = c.post(f"/appointments/{book(env, h, rows(env, 'recalls', a)[0], at=soon(1))}/check-in", headers=h["frontdesk"], params={"seen": False}).json()["encounter"]["encounter_id"]
    sign(env, h, again, "Assessment: dry eye OU. Plan: return 1 year.", [TIMOLOL], [ASTHMA])
    assert separate(env, h, j).status_code == 200
    assert {str(e["encounter_id"]) for e in rows(env, "encounters", b)} == {first, again} and not rows(env, "encounters", a)
    assert [s for s, _ in alerts(env, h, visit(env, h, b), "timolol 0.5%")] and active(env, b) == ["twice a day"] and not active(env, a)
    assert all("Asthma" in active(env, p, "problems", "description") for p in (a, b))      # the booking says whose it was, not who came


def test_of_a_visit_nobody_knows_whose_it_was_everything_is_named_and_diseases_stand_on_both(env, h):
    a, b = two(env, h)
    for p in (a, b):
        add(env, h, p, "medications", **TIMOLOL)
    j = joined(env, h, a, b)
    sign(env, h, visit(env, h, a), "Assessment: dry eye OU. Plan: stop timolol both eyes. Start latanoprost both eyes at bedtime. Return 1 year.", [{"name": "latanoprost 0.005%", "eye": "OU", "sig": "at bedtime"}], [ASTHMA])
    assert separate(env, h, j).status_code == 200
    for p in (a, b):
        assert "Asthma" in active(env, p, "problems", "description")
        assert "latanoprost 0.005% OU at bedtime: written at the visit of" in told(env, p) and "timolol 0.5% OU twice a day: stopped or changed at the visit of" in told(env, p) and "Asthma" in told(env, p)
    assert any(s == "stop" for s, _ in alerts(env, h, visit(env, h, b), "timolol 0.5%"))


def test_an_allergy_that_was_said_is_asked_about_again_when_only_the_other_person_had_it_on_the_list(env, h):
    a, b = two(env, h)
    sign(env, h, visit(env, h, b), "Patient is allergic to sulfa. " + CATARACT)
    add(env, h, a, "allergies", substance="sulfa")
    said = lambda p: [t["status"] for t in rows(env, "tasks", p) if "sulfa" in t["title"]]      # noqa: E731
    j = joined(env, h, a, b)
    add(env, h, a, "allergies", substance="latex")
    assert said(a) == ["done"]
    assert separate(env, h, j).status_code == 200
    assert said(b) == ["open"]
    add(env, h, b, "allergies", substance="sulfa")
    assert said(b) == ["done"]


STOPPED = "Assessment: dry eye OU. Plan: stop timolol both eyes. Return 1 year."


def test_a_prescription_goes_on_when_it_was_the_other_person_who_stopped_it(env, h):
    for called_in in (False, True):
        a, b = two(env, h)
        sign(env, h, visit(env, h, b), "Assessment: dry eye OU. Plan: Timolol 0.5% both eyes twice a day. Return 1 year.", [TIMOLOL])
        if called_in:
            close(env, h, next(t for t in rows(env, "tasks", b) if t["kind"] == "rx"))
        v = visit(env, h, a)
        j = joined(env, h, a, b)
        sign(env, h, v, STOPPED)
        assert separate(env, h, j).status_code == 200
        assert active(env, b) == ["twice a day"] and not active(env, a)
        [rx] = [t for t in rows(env, "tasks", b) if t["title"].startswith("Prescription not sent")]
        assert rx["status"] == ("done" if called_in else "open")
        assert ("If the pharmacy was told to stop it, tell them that it goes on." in told(env, b)) == called_in
        assert told(env, b).count("timolol") == 1      # said once


@pytest.mark.parametrize("own, then", [({"name": "Timolol 0.5%", "sig": "Twice a day"}, []), ({"name": "timolol 0.25%", "sig": "once a day"}, ["once a day"])])
def test_a_stop_reaches_the_own_line_in_other_letters_and_asks_about_a_similar_one(env, h, own, then):
    a, b = two(env, h)
    add(env, h, a, "medications", **TIMOLOL)
    add(env, h, b, "medications", eye="OU", **own)
    v = visit(env, h, b)
    j = joined(env, h, a, b)
    if then:       # only the line of the other person was stopped
        [m] = [m for m in rows(env, "medications", a) if m["name"] == "timolol 0.5%"]
        n = env["client"].post(f"/encounters/{v}/process", headers=h["provider"], json={"transcript": STOPPED}).json()
        body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
        ml = env["client"].post(f"/encounters/{v}/medication-list", headers=h["provider"], json={"medications": [], "plan_text": body["findings"]["plan_text"], "orders": body["orders"], "follow_up": body["follow_up"]}).json()
        body["medication_list"] = {"shown": ml["shown"], "answers": [{"med_id": q["med_id"], "stop": q["med_id"] == str(m["med_id"])} for q in ml["questions"]]}
        assert sign_confirming(env["client"], h["provider"], v, body).status_code == 200
    else:
        sign(env, h, v, STOPPED)
    assert separate(env, h, j).status_code == 200
    assert active(env, a) == ["twice a day"] and active(env, b) == then
    assert ("On this chart stands timolol 0.25% OU once a day: ask whether that is meant." in told(env, b)) == bool(then)


def stop_right(env, h, v):
    c = env["client"]
    n = c.post(f"/encounters/{v}/process", headers=h["provider"], json={"transcript": "Assessment: dry eye OU. Plan: stop timolol right eye. Return 1 year."}).json()
    body = {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    ml = c.post(f"/encounters/{v}/medication-list", headers=h["provider"], json={"medications": body["medications"], "plan_text": body["findings"]["plan_text"], "orders": body["orders"], "follow_up": body["follow_up"]}).json()
    body["medication_list"] = {"shown": ml["shown"], "answers": [{"med_id": q["med_id"], "stop": True, "eye": "OD"} for q in ml["questions"]]}
    assert sign_confirming(c, h["provider"], v, body).status_code == 200


def test_what_is_left_of_a_drop_stopped_for_one_eye_is_not_given_to_the_other_person(env, h):
    a, b = two(env, h)
    add(env, h, b, "medications", **TIMOLOL)
    v = visit(env, h, a)
    j = joined(env, h, a, b)
    stop_right(env, h, v)
    assert active(env, a, key="eye") == ["OS"]
    assert separate(env, h, j).status_code == 200
    assert active(env, b, key="eye") == ["OU"] and not active(env, a) and "timolol 0.5% OS" in told(env, a)


def test_a_claim_with_the_other_persons_authorization_waits_for_the_biller(env, h, queue):
    a, b = two(env, h, {"insurance_payer_id": "DEMO1", "insurance_member_id": "AAA1"}, {"insurance_payer_id": "DEMO1", "insurance_member_id": "BBB2"})
    number = env["client"].post(f"/patients/{b}/prior-auths", headers=h["biller"], json={"cpt_code": "67028", "eye": "OD", "drug": "faricimab"}).json()["auth_number"]
    v = visit(env, h, a)
    j = joined(env, h, a, b, insurer="kept")
    sign(env, h, v, "Macula OD subretinal fluid. Intravitreal injection of faricimab OD done today without complication. Assessment: wet AMD OD. Plan: return in 4 weeks.")
    claim = lambda: owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", v)[0]      # noqa: E731
    assert claim()["prior_auth_number"] == number
    assert separate(env, h, j).status_code == 200
    assert claim()["clearinghouse_status"] == "review" and f"{number} on this claim is another patient's" in claim()["status_detail"]
    assert [t["role"] for t in rows(env, "tasks", a) if t["title"] == "This claim has another person's prior authorization"] == ["biller"]


def test_a_closed_claim_that_went_to_the_wrong_insurer_is_named_and_one_that_went_to_the_right_one_is_not(env, h, queue, tmp_path):
    c = env["client"]
    a, b = two(env, h, {"insurance_payer_id": "DEMO1", "insurance_member_id": "AAA1"}, {"insurance_payer_id": "DEMO2", "insurance_member_id": "BBB2"})
    mine, others = visit(env, h, a), visit(env, h, b)
    j = joined(env, h, a, b, insurer="kept")
    for v in (mine, others):
        sign(env, h, v, CATARACT)
    worker.run_once(CountingHouse(tmp_path))
    [sent] = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", others)
    with psycopg.connect(env["owner"]) as own:
        own.execute("UPDATE billing_claims SET clearinghouse_status = 'rejected' WHERE claim_id = %s", (sent["claim_id"],))
    assert c.post(f"/claims/{sent['claim_id']}/close", headers=h["biller"], json={"reason": "given up"}).status_code == 200
    c.patch(f"/patients/{a}", headers=h["frontdesk"], json={"insurance_payer_id": "DEMO3", "insurance_member_id": "NEW1"})       # a new insurer since
    assert separate(env, h, j).status_code == 200
    wrong = lambda p: [t for t in rows(env, "tasks", p) if t["title"] == "This claim went to another person's insurance"]      # noqa: E731
    assert len(wrong(b)) == 1 and not wrong(a)


def test_what_a_visit_confirmed_or_closed_is_not_written_or_opened_again(env, h):
    a, b = two(env, h)
    add(env, h, a, "problems", code="H40.1131", description="POAG mild", eye="OU")
    v = visit(env, h, a)
    j = joined(env, h, a, b)
    sign(env, h, v, "Assessment: dry eye OU. Plan: return 1 year. Order OCT macula OU.", codes=[{"code": "H40.1130", "description": "POAG, stage unspecified", "eye": "OU"}])
    [order] = [t for t in rows(env, "tasks", a) if t["kind"] == "order"]
    close(env, h, order, "not-done", "patient declined")
    before = sorted(active(env, a, "problems", "description"))
    assert separate(env, h, j).status_code == 200
    assert sorted(active(env, a, "problems", "description")) == before
    assert [t["status"] for t in rows(env, "tasks", a) if t["kind"] == "order"] == ["cancelled"]


# ---------- fourth review ----------

def dry(env, h, encounter_id, *drugs):
    sign(env, h, encounter_id, "Assessment: dry eye OU. Plan: timolol 0.5% both eyes twice a day. Return 1 year.", list(drugs or [TIMOLOL]))


def test_who_came_to_the_other_persons_booking_is_asked_and_their_disease_counts_on_both(env, h, queue, tmp_path):
    """The technician opened a visit for the one, the desk checked in the booking of the other: the visit goes to whose booking it was, and nobody knows who came."""
    c = env["client"]
    a, b = two(env, h, {}, {"insurance_payer_id": "DEMO2", "insurance_member_id": "BBB2"})
    at = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=2)).isoformat()
    booked = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": b, "starts_at": at, "reason": "dry eye", "provider_id": doctor(env)}).json()["appointment_id"]
    j = joined(env, h, a, b)
    v = visit(env, h, a)
    assert c.post(f"/appointments/{booked}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"] == v
    sign(env, h, v, CATARACT, codes=[ASTHMA])
    assert separate(env, h, j).status_code == 200
    assert [str(e["encounter_id"]) for e in rows(env, "encounters", b)] == [v]
    for p in (a, b):
        assert "Asthma" in active(env, p, "problems", "description") and {t["role"] for t in rows(env, "tasks", p) if "Was it that patient who came?" in (t["detail"] or "")} == {"frontdesk", "technician"}
    worker.run_once(CountingHouse(tmp_path))
    assert [x["clearinghouse_status"] for x in owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", v)] == ["review"] and not list(tmp_path.glob("*.837"))
    assert [t["role"] for t in rows(env, "tasks", b) if t["title"] == "Whose visit is this claim for?"] == ["biller"]


def test_a_visit_from_a_missed_booking_that_was_booked_again_goes_back(env, h):
    c = env["client"]
    a, b = two(env, h)
    soon = lambda n: (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=n)).isoformat()      # noqa: E731
    booked = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": b, "starts_at": soon(2), "reason": "dry eye", "provider_id": doctor(env)}).json()["appointment_id"]
    j = joined(env, h, a, b)
    assert c.post(f"/appointments/{booked}/status", headers=h["frontdesk"], json={"status": "cancelled"}).status_code == 200
    v = c.post(f"/appointments/{book(env, h, rows(env, 'recalls', a)[0], at=soon(1))}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    dry(env, h, v)
    assert separate(env, h, j).status_code == 200
    assert [str(e["encounter_id"]) for e in rows(env, "encounters", b)] == [v] and not rows(env, "encounters", a)


@pytest.mark.parametrize("then", ["submitted", "rejected", "error"])
def test_a_claim_that_went_out_with_the_other_persons_authorization_is_named_and_not_sent_again(env, h, queue, tmp_path, then):
    c = env["client"]
    a, b = two(env, h, {"insurance_payer_id": "DEMO1", "insurance_member_id": "AAA1"}, {"insurance_payer_id": "DEMO1", "insurance_member_id": "BBB2"})
    assert c.post(f"/patients/{b}/prior-auths", headers=h["biller"], json={"cpt_code": "92012"}).status_code == 201
    with psycopg.connect(env["owner"]) as own:
        own.execute("UPDATE prior_auths SET auth_number = 'PA-7' WHERE patient_id = %s", (b,))
    v = visit(env, h, a)
    j = joined(env, h, a, b, insurer="kept")
    sign(env, h, v, CATARACT)
    worker.run_once(CountingHouse(tmp_path))
    with psycopg.connect(env["owner"]) as own:
        assert own.execute("UPDATE billing_claims SET clearinghouse_status = %s WHERE encounter_id = %s AND prior_auth_number = 'PA-7' RETURNING 1", (then, v)).fetchall()
    assert separate(env, h, j).status_code == 200
    assert [t["role"] for t in rows(env, "tasks", a) if t["title"] == "This claim has another person's prior authorization"] == ["biller"]
    [claim] = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", v)
    r = c.post(f"/claims/{claim['claim_id']}/resubmit", headers=h["biller"])
    assert r.status_code == 409 and (then == "submitted" or "is another patient's" in r.text)


@pytest.mark.parametrize("own, on_the_list, sentence", [
    ("prescribed", ["twice a day"], "has prescribed timolol 0.5% OU twice a day, so it is not put back"),
    ("stopped", ["twice a day"], "but their own later note speaks of it"),
    ("", ["twice a day"], "it is on the other chart again")])
def test_what_their_own_later_note_says_about_the_stopped_medicine_counts(env, h, own, on_the_list, sentence):
    a, b = two(env, h)
    dry(env, h, visit(env, h, b))
    [rx] = [t for t in rows(env, "tasks", b) if t["kind"] == "rx"]
    va, vb = visit(env, h, a), visit(env, h, b)
    j = joined(env, h, a, b)
    sign(env, h, va, STOPPED)
    if own == "prescribed":
        dry(env, h, vb)
    elif own:
        sign(env, h, vb, STOPPED)
    assert separate(env, h, j).status_code == 200
    assert active(env, b) == on_the_list and sentence in told(env, a)
    now = {str(t["task_id"]): t["status"] for t in rows(env, "tasks", b) if t["kind"] == "rx"}
    assert now.pop(str(rx["task_id"])) == ("cancelled" if own else "open") and [*now.values()] == (["open"] if own == "prescribed" else [])


def test_a_prescription_that_somebody_had_called_off_stays_called_off(env, h):
    a, b = two(env, h)
    dry(env, h, visit(env, h, b))
    v = visit(env, h, a)
    j = joined(env, h, a, b)
    [rx] = [t for t in rows(env, "tasks", a) if t["kind"] == "rx"]
    close(env, h, rx, "not-done", "patient will not take it: slow pulse")
    sign(env, h, v, STOPPED)
    assert separate(env, h, j).status_code == 200
    [rx] = [t for t in rows(env, "tasks", b) if t["kind"] == "rx"]
    assert rx["status"] == "cancelled" and "slow pulse" in rx["resolution"]


def test_what_is_left_after_one_eye_is_never_the_other_persons_also_when_it_was_stopped_later(env, h):
    a, b = two(env, h)
    add(env, h, b, "medications", **TIMOLOL)
    v = visit(env, h, a)
    j = joined(env, h, a, b)
    stop_right(env, h, v)
    [left] = [m for m in rows(env, "medications", a) if m["status"] == "active"]
    assert left["eye"] == "OS"
    sign(env, h, visit(env, h, a), "Assessment: dry eye OU. Plan: stop timolol left eye. Return 1 year.")
    assert separate(env, h, j).status_code == 200
    assert not active(env, a) and active(env, b, key="eye") == ["OU"]


def test_a_medicine_typed_in_again_after_the_note_that_stopped_it_stays(env, h):
    a, b = two(env, h)
    add(env, h, a, "medications", **TIMOLOL)
    v = visit(env, h, a)
    j = joined(env, h, a, b)
    sign(env, h, v, STOPPED)
    add(env, h, a, "medications", **TIMOLOL)
    assert separate(env, h, j).status_code == 200
    assert active(env, a) == ["twice a day"]


def test_the_corneal_thickness_follows_the_visit_it_was_measured_at(env, h):
    """Read from the signed visits of the chart (test_results.of_the_eye), beside the target pressure."""
    a, b = two(env, h)
    eid, _, _, body = new_visit(env["client"], h, "Cornea clear both eyes. Pachymetry 510 right, 515 left. Assessment: glaucoma both eyes. Plan: return in 6 months.", pid=b)
    body["billing"]["icd10_codes"] = [{"code": "H40.9", "description": "Unspecified glaucoma", "eye": "OU"}]
    body["findings"]["test_results"] = "Pachymetry 510 right, 515 left."
    r = sign_confirming(env["client"], h["provider"], eid, body)
    assert r.status_code == 200, r.text
    tests = lambda pid: [t["said"] for t in (chart(env, h, pid)["pressure"] or {}).get("tests", [])]  # noqa: E731
    assert (tests(a), tests(b)) == ([], ["Pachymetry 510 right, 515 left."])
    j = joined(env, h, a, b)
    assert tests(a) == ["Pachymetry 510 right, 515 left."]
    assert separate(env, h, j).status_code == 200
    assert (tests(a), tests(b)) == ([], ["Pachymetry 510 right, 515 left."])
