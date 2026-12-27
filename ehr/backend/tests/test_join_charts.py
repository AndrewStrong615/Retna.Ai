"""Two charts of one person become one (app/join_charts.py, migration 048): everything moves, also what is locked, nothing is dropped, every check sees both lists,
what speaks against one person is asked about, and a wrong join is taken back. Synthetic patients, real PostgreSQL."""
import json
import threading
import uuid

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app import config, db, deid, join_charts, worker
from tests.test_claim_outbox import CountingHouse
from tests.test_imaging import PNG, store, study, up  # noqa: F401
from tests.test_integrity import new_visit, owner_rows, queue  # noqa: F401
from tests.test_letters import letter, of, send, sign
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.review_util import sign_confirming

INJECTION = ("Vision blurry OD. Macula OD subretinal fluid. Intravitreal injection of faricimab OD done today without complication. Assessment: wet AMD OD. "
             "Plan: start timolol 0.5% both eyes twice a day. Letter to primary care. OCT macula in 4 weeks. Return in 4 weeks.")


@pytest.fixture(scope="module")
def h(env, store):  # noqa: F811
    return {r: login(env["client"], f"{r}@demo.example") for r in ("provider", "technician", "frontdesk", "biller", "admin")}


def register(env, h, **b):
    # 16 random letters: with 6, two made-up names were now and then two typing slips apart, which is "maybe the same person"
    b = {"first_name": "Rosa", "last_name": "Marchetti" + uuid.uuid4().hex[:16].translate(str.maketrans("0123456789", "ghijklmnop")), "dob": "1948-03-05", **b}
    r = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json=b)
    assert r.status_code == 201, r.text
    return r.json()


def two(env, h, a=None, b=None):
    """Two charts of one person."""
    first = register(env, h, **(a or {}))
    second = register(env, h, **{"first_name": first["first_name"], "last_name": first["last_name"], "dob": first["dob"], **(b or {})})
    return first["patient_id"], second["patient_id"]


def look(env, h, kept, other, role="frontdesk"):
    return env["client"].get(f"/patients/{kept}/join/{other}", headers=h[role])


def press(env, h, kept, other, role="frontdesk", yes=True, **kw):
    x = look(env, h, kept, other, role).json()
    return env["client"].post(f"/patients/{kept}/join", headers=h[role],
                              json={"other": other, "reason": "registered twice", "shown": x["shown"], "confirmed": [q["code"] for q in x["questions"]] if yes else [], **kw})


def joined(env, h, kept, other, **kw):
    r = press(env, h, kept, other, **kw)
    assert r.status_code == 200, r.text
    return r.json()["join_id"]


def separate(env, h, join_id, role="frontdesk"):
    return env["client"].post(f"/chart-joins/{join_id}/separate", headers=h[role], json={"reason": "two different people"})


def add(env, h, pid, what, **b):
    r = env["client"].post(f"/patients/{pid}/{what}", headers=h["technician"], json=b)
    assert r.status_code == 201, r.text
    return r.json()


def chart(env, h, pid, role="provider"):
    r = env["client"].get(f"/patients/{pid}", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def visit(env, h, pid):
    return env["client"].post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]


def everything(env, *pids):
    """{table: {key: row}} of these charts, from every table that has a patient."""
    out = {}
    with psycopg.connect(env["owner"], row_factory=dict_row) as c:
        for t in c.execute("SELECT * FROM chart_tables()").fetchall():
            out[t["tab"]] = {str(r[t["key"]]): r for r in c.execute(f"SELECT * FROM {t['tab']} WHERE patient_id = ANY(%s)", (list(pids),)).fetchall()}
    return out


@pytest.fixture(scope="module")
def full(env, h):
    """A chart that has at least one row in EVERY table of a patient, most of them locked: a signed and paid visit with an injection, a read scan, a printed page, a letter that went ..."""
    c, mp = env["client"], pytest.MonkeyPatch()
    from tests.test_phase3 import FakeRedis
    mp.setattr(worker, "redis_client", lambda: FakeRedis())
    p = register(env, h, phone="555-010-2030", insurance_payer_id="DEMO1", insurance_member_id="M77", primary_care_name="Dr. Ann Lee")
    pid = p["patient_id"]
    add(env, h, pid, "allergies", substance="sulfa", reaction="rash")
    wrong = add(env, h, pid, "allergies", substance="latex")
    assert c.post(f"/allergies/{wrong['allergy_id']}/remove", headers=h["technician"], json={"reason": "typed by mistake"}).status_code == 200
    drops = add(env, h, pid, "medications", name="latanoprost", eye="OU", sig="at bedtime")
    assert c.post(f"/medications/{drops['med_id']}/stop", headers=h["technician"], json={"reason": "finished"}).status_code == 200
    assert c.post(f"/patients/{pid}/asked", headers=h["technician"], json={"list": "medications", "shown": []}).status_code in (200, 201)
    assert c.post(f"/patients/{pid}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "eye pain"}).status_code == 201
    problem = add(env, h, pid, "problems", description="Dry eye", eye="OU")
    assert c.post(f"/problems/{problem['problem_id']}/end", headers=h["provider"], json={"outcome": "resolved", "reason": "better"}).status_code == 200
    assert c.post(f"/patients/{pid}/iop-target", headers=h["provider"], json={"targets": {"OD": 15}, "was": {}}).status_code == 201
    assert c.post(f"/patients/{pid}/eligibility", headers=h["frontdesk"]).status_code == 200
    assert c.post(f"/patients/{pid}/prior-auths", headers=h["biller"], json={"cpt_code": "67028"}).status_code == 201
    assert c.post(f"/patients/{pid}/payments", headers=h["frontdesk"], json={"payment_id": str(uuid.uuid4()), "kind": "payment", "amount": 40, "method": "cash"}).status_code == 201
    a = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": pid, "starts_at": "2030-01-05T15:00:00Z", "reason": "recheck",
                                                              "provider_id": str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"])})
    assert a.status_code == 201, a.text
    eid, _, note, body = new_visit(c, h, f"{INJECTION} Work note for two days.", pid=pid)
    assert c.post(f"/encounters/{eid}/next-time", headers=h["provider"], json={"next_id": str(uuid.uuid4()), "words": "check the angle"}).status_code == 200
    s = study(c, h, pid, encounter_id=eid)
    assert up(c, h, s["study_id"], PNG, "image/png", eye="OD").status_code in (200, 201)
    r = c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "No new blood.", "image_revision": 1})
    assert r.status_code == 200, r.text
    assert c.put(f"/encounters/{eid}/physician-draft", headers=h["provider"], json={"request_id": str(uuid.uuid4()), "source_draft_version": note["draft_version"], "expected_revision": 0,
                 "content": {k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "review_decisions": []}).status_code in (200, 201)
    body["treatments"] = [{"code": "67028", "eye": "OD", "drug": "faricimab"}]
    sign(c, h, eid, {**body, "working_revision": 1})
    [mail] = of(c, h, eid)
    assert send(c, h, mail["letter_id"], letter(c, h, mail["letter_id"])["content"]["version"]).status_code in (200, 201)
    [paper] = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["papers"]
    sheet = c.get(f"/papers/{paper['paper_id']}", headers=h["frontdesk"]).json()["content"]
    assert c.post(f"/papers/{paper['paper_id']}/given", headers=h["frontdesk"], json={"how": "given to the patient", "version": sheet["version"]}).status_code == 200
    page = c.get(f"/encounters/{eid}/summary", headers=h["frontdesk"]).json()
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": page["content"]["version"]}).status_code == 201
    copy = c.post(f"/patients/{pid}/record-copies", headers=h["frontdesk"], json={"form": "paper"})
    assert c.post(f"/record-copies/{copy.text[-39:-3]}/given", headers=h["frontdesk"], json={"to": "the patient"}).status_code == 200      # locked from now on
    with psycopg.connect(env["owner"]) as o:                      # this patient has paid ahead, so no statement would be printed: test_statements.py
        o.execute("INSERT INTO patient_statements (clinic_id, patient_id, amount, content, printed_by) SELECT p.clinic_id, patient_id, 12, '{}', u.user_id FROM patients p JOIN users u USING (clinic_id) WHERE patient_id = %s AND u.role = 'biller' LIMIT 1", (pid,))
    done = owner_rows(env, "SELECT recall_id FROM recalls WHERE patient_id = %s", pid)[0]["recall_id"]
    assert c.post(f"/recalls/{done}/close", headers=h["frontdesk"], json={"reason": "moved away"}).status_code == 200
    with psycopg.connect(env["owner"]) as o:                      # what only the recording feature, which is switched off, would write
        o.execute("SET session_replication_role = replica")
        o.execute("INSERT INTO ambient_sessions (clinic_id, encounter_id, patient_id, provider_id, state, consent_given_by, consent_method, consent_recorded_by, provider_kind, expires_at, ended_at, end_reason, request_id) "
                  "SELECT clinic_id, encounter_id, patient_id, provider_id, 'closed', 'patient', 'verbal', provider_id, 'simulated', now() + interval '1 hour', now(), 'signed', gen_random_uuid() FROM encounters WHERE encounter_id = %s", (eid,))
    mp.undo()
    return {"patient": chart(env, h, pid), "pid": pid, "eid": eid}


# ---------- everything moves, and comes back ----------

def test_the_whole_chart_moves_also_what_is_locked_and_comes_back(env, h, full):
    c, other = env["client"], full["pid"]
    kept = register(env, h, first_name=full["patient"]["first_name"], last_name=full["patient"]["last_name"])["patient_id"]
    add(env, h, kept, "allergies", substance="penicillin")
    before, mine = everything(env, other), everything(env, kept)
    assert all(before.values()), [t for t, r in before.items() if not r]          # a table added later needs a row in `full`
    join_id = joined(env, h, kept, other)
    after = everything(env, kept)
    same = lambda r: {k: v for k, v in r.items() if k != "patient_id"}      # noqa: E731
    for t, rows in before.items():
        for key, row in rows.items():
            assert same(after[t][key]) == same(row), (t, key)
            assert str(after[t][key]["patient_id"]) == kept
        assert set(mine[t]) <= set(after[t])
    assert not any(everything(env, other).values())
    # the screens
    got = chart(env, h, kept)
    assert {a["substance"] for a in got["allergies"]} == {"sulfa", "penicillin"} and [e["encounter_id"] for e in got["encounters"]] == [full["eid"]]
    assert got["phone"] == "555-010-2030" and got["insurance_member_id"] == "M77" and got["primary_care_name"] == "Dr. Ann Lee"
    [j] = got["joins"]
    assert (j["reason"], j["joined_by_name"], j["last"]) == ("registered twice", "Demo Frontdesk", True) and j["other"] == other
    assert c.get(f"/encounters/{full['eid']}", headers=h["provider"]).json()["patient_id"] == kept
    assert c.get(f"/patients/{kept}/account", headers=h["frontdesk"]).json()["payments"][0]["amount"] in (40, "40.00")
    # a second one can be neither changed nor forged by the program's own database user
    clinic, user = (owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'frontdesk@demo.example'")[0][k] for k in ("clinic_id", "user_id"))
    for q in ("UPDATE treatments SET patient_id = %(o)s WHERE patient_id = %(k)s", "UPDATE patient_payments SET patient_id = %(o)s WHERE patient_id = %(k)s", "UPDATE encounters SET patient_id = %(o)s WHERE patient_id = %(k)s",
              "UPDATE patients SET joined_into = %(k)s WHERE patient_id <> %(k)s", "INSERT INTO chart_joins SELECT * FROM chart_joins", "UPDATE chart_joins SET reason = 'other'", "DELETE FROM charts_apart"):
        with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.InsufficientPrivilege)), db.scoped(clinic, user) as a:
            a.execute(q, {"k": kept, "o": other})
    # and back
    r = separate(env, h, join_id)
    assert r.status_code == 200 and r.json()["stayed"] == [], r.text
    was = {t: {k: r for k, r in rows.items() if t not in ("tasks", "eligibility_checks")} for t, rows in everything(env, other).items()}
    assert was == {t: rows if t not in ("tasks", "eligibility_checks") else {} for t, rows in before.items()}
    assert {t: set(rows) for t, rows in everything(env, kept).items() if t not in ("tasks", "eligibility_checks")} == {t: set(rows) for t, rows in mine.items() if t not in ("tasks", "eligibility_checks")}
    got = chart(env, h, kept)
    assert got["phone"] is None and got["insurance_payer_id"] is None and got["joins"] == [] and got["other_charts"] == []          # two people: not asked again
    assert chart(env, h, other)["phone"] == "555-010-2030"
    assert separate(env, h, join_id).status_code == 409
    for pid in (kept, other):
        assert [t["title"] for t in owner_rows(env, "SELECT title FROM tasks WHERE patient_id = %s AND role = 'technician' AND title = %s", pid, join_charts.MIXED)]


def test_every_locked_table_lets_only_the_join_pass(env):
    """A new BEFORE UPDATE trigger on a patient's table, or one written again by a later migration, needs the line of migration 048 or a join fails on that table."""
    rows = owner_rows(env, "SELECT DISTINCT p.proname, p.prosrc FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid JOIN pg_class c ON c.oid = t.tgrelid JOIN chart_tables() x ON x.tab = c.relname "
                           "WHERE NOT t.tgisinternal AND t.tgtype & 2 = 2 AND t.tgtype & 16 = 16 AND p.proname <> 'chart_joined'")
    assert len(rows) > 10 and not [r["proname"] for r in rows if "chart_moving(to_jsonb(OLD), to_jsonb(NEW))" not in r["prosrc"]]
    has = {r["relname"] for r in owner_rows(env, "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid WHERE t.tgname = '00_chart_joined'")}
    assert has == {r["tab"] for r in owner_rows(env, "SELECT tab FROM chart_tables()")}


def test_a_table_with_a_patient_number_is_moved(env):
    """Named patient_id or anything else: a table that refers to patients is known to the join, or named here."""
    refs = {r["t"] for r in owner_rows(env, "SELECT conrelid::regclass::text AS t FROM pg_constraint WHERE contype = 'f' AND confrelid = 'patients'::regclass")}
    assert refs - {r["tab"] for r in owner_rows(env, "SELECT tab FROM chart_tables()")} == {"patients", "patient_corrections", "chart_joins", "charts_apart"}
    cols = {r["table_name"] for r in owner_rows(env, "SELECT table_name FROM information_schema.columns JOIN information_schema.tables USING (table_schema, table_name) "
                                                     "WHERE table_schema = 'public' AND column_name = 'patient_id' AND table_type = 'BASE TABLE'")}
    assert cols <= refs


# ---------- the lists ----------

def test_every_check_sees_both_lists(env, h):
    """The audit's case: allergic to Keflex on the chart nobody opened, prescribed on the other."""
    c = env["client"]
    a, b = two(env, h)
    add(env, h, b, "allergies", substance="Keflex", reaction="hives")
    eid, _, _, body = new_visit(c, h, "Lids OD swollen. Assessment: preseptal cellulitis OD. Plan: cephalexin 500 mg four times a day for one week.", pid=a)
    meds = {"medications": [{"name": "cephalexin 500 mg", "eye": "NA", "sig": "four times a day for one week"}]}
    stops = lambda: [x for x in c.post(f"/encounters/{eid}/check-meds", headers=h["provider"], json=meds).json() if x["severity"] == "stop"]      # noqa: E731
    assert not stops()
    [line] = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["other_charts"]
    assert line["patient_id"] == b and line["same"] and line["allergies"] == [{"substance": "Keflex", "reaction": "hives"}]
    joined(env, h, a, b)
    assert stops() and c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["other_charts"] == []
    body |= meds
    body["billing"] = {**body["billing"], "icd10_codes": [{"code": "H00.031", "description": "Abscess of right upper eyelid", "eye": "OD"}]}
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider"], json=body)
    assert r.status_code == 422 and "Keflex" in r.text


def test_only_exactly_the_same_entry_is_shown_once(env, h):
    a, b = two(env, h)
    for pid, rows in ((a, [("sulfa", "rash"), ("latex", None)]), (b, [("Sulfa ", "Rash"), ("sulfa", "anaphylaxis"), ("latex", "hives"), ("iodine", None)])):
        for s, r in rows:
            add(env, h, pid, "allergies", substance=s, **({"reaction": r} if r else {}))
    for pid, rows in ((a, [("timolol 0.5%", "OU", "twice a day")]), (b, [("Timolol 0.5%", "OU", "Twice a day"), ("timolol 0.5%", "OD", "twice a day"), ("timolol 0.25%", "OU", "twice a day")])):
        for n, e, s in rows:
            add(env, h, pid, "medications", name=n, eye=e, sig=s)
    add(env, h, a, "problems", description="Glaucoma", eye="OD")
    add(env, h, b, "problems", description="glaucoma", eye="OD"), add(env, h, b, "problems", description="Glaucoma", eye="OS")
    j = joined(env, h, a, b)
    got = chart(env, h, a)
    assert sorted((x["substance"], x["reaction"] or "") for x in got["allergies"]) == [("iodine", ""), ("latex", ""), ("latex", "hives"), ("sulfa", "anaphylaxis"), ("sulfa", "rash")]
    assert sorted((x["name"], x["eye"]) for x in got["medications"]) == [("timolol 0.25%", "OU"), ("timolol 0.5%", "OD"), ("timolol 0.5%", "OU")]
    assert sorted(x["eye"] for x in got["problems"]) == ["OD", "OS"]
    assert separate(env, h, j).status_code == 200                                       # and each has all of its own again
    assert len(chart(env, h, b)["allergies"]) == 4 and len(chart(env, h, b)["medications"]) == 3 and len(chart(env, h, b)["problems"]) == 2
    assert len(chart(env, h, a)["allergies"]) == 2 and len(chart(env, h, a)["medications"]) == 1


def asked(env, h, pid, what="allergies"):
    return chart(env, h, pid)["asked"].get(what, {})


def none(env, h, pid, what="allergies"):
    assert env["client"].post(f"/patients/{pid}/asked", headers=h["technician"], json={"list": what, "shown": []}).status_code in (200, 201)


@pytest.mark.parametrize("kept_says_none", [True, False])
def test_none_on_one_chart_never_hides_an_entry_of_the_other(env, h, kept_says_none):
    a, b = two(env, h)
    none(env, h, a if kept_says_none else b)
    add(env, h, b if kept_says_none else a, "allergies", substance="sulfa")
    j = joined(env, h, a, b)
    assert [x["substance"] for x in chart(env, h, a)["allergies"]] == ["sulfa"] and not asked(env, h, a)["known_none"] and not asked(env, h, a)["holds"]
    shown = [x["allergy_id"] for x in chart(env, h, a)["allergies"]]
    env["client"].post(f"/patients/{a}/asked", headers=h["technician"], json={"list": "allergies", "shown": shown})
    assert asked(env, h, a)["holds"]                                                     # gone through with the patient since: that counts
    separate(env, h, j)
    assert not any(asked(env, h, x).get("holds") for x in (a, b))                        # ... but it was asked of one person about two charts


# ---------- what is asked, and refused ----------

def test_a_different_birthday_name_or_sex_needs_its_own_yes(env, h):
    a, b = two(env, h, {"sex": "F"}, {"dob": "1948-05-03", "first_name": "Hector", "sex": "M"})
    x = look(env, h, a, b).json()
    assert [q["code"] for q in x["questions"]] == ["birthday", "name", "sex"]
    r = press(env, h, a, b, yes=False)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "questions" and "Mar 5, 1948 and May 3, 1948" in r.text
    r = env["client"].post(f"/patients/{a}/join", headers=h["frontdesk"], json={"other": b, "reason": "twice", "shown": x["shown"], "confirmed": ["birthday", "name"]})
    assert r.status_code == 409 and "male" in r.text
    assert chart(env, h, b)["joins"] == [] and everything(env, b)["encounters"] == {}
    joined(env, h, a, b)


def test_two_insurers_somebody_chooses_and_unsent_claims_wait(env, h, tmp_path):
    c = env["client"]
    a = register(env, h, insurance_payer_id="AETNA", insurance_member_id="A1")
    eid, b, _, body = new_visit(c, h)                              # DEMO1 / M123
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    [claim] = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", eid)
    assert claim["clearinghouse_status"] in ("pending", "queued")
    assert look(env, h, a["patient_id"], b).json()["two_insurers"]
    r = press(env, h, a["patient_id"], b)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "insurer"
    j = joined(env, h, a["patient_id"], b, insurer="kept")
    [now] = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", eid)
    assert now["clearinghouse_status"] == "review" and "DEMO1 M123" in now["status_detail"] and "AETNA A1" in now["status_detail"]
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) is None
    assert [t["title"] for t in owner_rows(env, "SELECT title FROM tasks WHERE encounter_id = %s AND role = 'biller' AND status = 'open'", eid)] == ["Check the insurer of this claim"]
    separate(env, h, j)
    x, y = register(env, h, insurance_payer_id="AETNA", insurance_member_id="A1"), register(env, h, insurance_payer_id="demo1 ", insurance_member_id="M9")
    joined(env, h, x["patient_id"], y["patient_id"], insurer="other")
    got = chart(env, h, x["patient_id"])
    assert (got["insurance_payer_id"].strip(), got["insurance_member_id"]) == ("demo1", "M9")


def test_the_same_insurer_is_no_question_and_its_claim_goes_out(env, h, tmp_path):
    c = env["client"]
    a = register(env, h, insurance_payer_id="demo1", insurance_member_id="m123")
    eid, b, _, body = new_visit(c, h)
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    joined(env, h, a["patient_id"], b)
    [claim] = owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s", eid)
    assert claim["clearinghouse_status"] in ("pending", "queued") and worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"


def test_two_open_visits_are_asked_about_and_a_recording_refuses(env, h):
    a, b = two(env, h)
    eid = visit(env, h, a), visit(env, h, b)
    assert [q["code"] for q in look(env, h, a, b).json()["questions"]] == ["open_visits"]
    with psycopg.connect(env["owner"]) as o:
        o.execute("INSERT INTO ambient_sessions (clinic_id, encounter_id, patient_id, provider_id, state, consent_given_by, consent_method, consent_recorded_by, provider_kind, expires_at, request_id) "
                  "SELECT clinic_id, encounter_id, patient_id, provider_id, 'recording', 'patient', 'verbal', provider_id, 'simulated', now() + interval '1 hour', gen_random_uuid() FROM encounters WHERE encounter_id = %s", (eid[1],))
    r = press(env, h, a, b)
    assert r.status_code == 409 and "being recorded" in r.text
    assert chart(env, h, b)["encounters"]


def test_who_may_and_what_stands_in_the_way(env, h):
    c = env["client"]
    a, b = two(env, h)
    for role in ("provider", "technician", "biller"):
        assert look(env, h, a, b, role).status_code == 403
    assert look(env, h, a, a).status_code == 404 and look(env, h, a, str(uuid.uuid4())).status_code == 404
    shown = look(env, h, a, b).json()["shown"]
    assert c.post(f"/patients/{a}/join", headers=h["frontdesk"], json={"other": b, "reason": " x ", "shown": shown}).status_code == 422
    c.patch(f"/patients/{b}", headers=h["frontdesk"], json={"phone": "555-111-2222"})                       # changed since it was looked at
    r = c.post(f"/patients/{a}/join", headers=h["frontdesk"], json={"other": b, "reason": "twice", "shown": shown})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "changed"
    other_clinic = login(c, "admin@other.example")
    assert c.get(f"/patients/{a}/join/{b}", headers=other_clinic).status_code == 404
    first = joined(env, h, a, b, role="admin")
    assert c.post(f"/chart-joins/{first}/separate", headers=other_clinic, json={"reason": "not ours"}).status_code == 404
    third = register(env, h)["patient_id"]
    r = press(env, h, third, a)                                                                             # a has taken b in
    assert r.status_code == 409 and "keep that one" in r.text
    second = joined(env, h, a, third)
    r = separate(env, h, first)
    assert r.status_code == 409 and "separate that one first" in r.text
    assert [j["last"] for j in chart(env, h, a)["joins"]] == [True, False]
    assert separate(env, h, second).status_code == 200 == separate(env, h, first).status_code
    assert [q["code"] for q in look(env, h, a, b).json()["questions"]] == ["apart"]                         # somebody said two people
    joined(env, h, a, b)


# ---------- the old number ----------

def test_the_old_number_leads_to_the_kept_chart(env, h):
    c = env["client"]
    a, b = two(env, h)
    joined(env, h, a, b)
    for role in ("provider", "biller"):
        r = c.get(f"/patients/{b}", headers=h[role])
        assert r.status_code == 409 and r.json()["detail"]["joined_into"] == a
    for method, path, body in (("get", "imaging", None), ("post", "allergies", {"substance": "sulfa"}), ("post", "eligibility", None), ("patch", "", {"phone": "1"})):
        r = getattr(c, method)(f"/patients/{b}" + (path and "/" + path), headers=h["technician"], **({"json": body} if body else {}))
        assert r.status_code == 409 and r.json()["detail"]["code"] == "joined", path
    assert look(env, h, a, b).status_code == 409
    name = chart(env, h, a)["last_name"]
    assert [r["patient_id"] for r in c.post("/patients/search", headers=h["frontdesk"], json={"q": name}).json()] == [a]
    r = c.post("/patients", headers=h["frontdesk"], json={"first_name": "Rosa", "last_name": name, "dob": "1948-03-05"})
    shown = [d["patient_id"] for d in r.json()["detail"]["possible_duplicates"]]
    assert a in shown and b not in shown


def test_the_other_charts_name_still_finds_the_patient_and_is_masked(env, h):
    c = env["client"]
    a, b = two(env, h, None, {"last_name": "Zimmerfeld"})
    c.post(f"/patients/{b}/correct", headers=h["frontdesk"], json={"first_name": "Rosa", "last_name": "Zimmerfelt", "dob": "1948-03-05", "sex": "U", "reason": "misspelled", "confirm": True,
                                                                  "was": {"first_name": "Rosa", "last_name": "Zimmerfeld", "dob": "1948-03-05", "sex": "U"}})
    joined(env, h, a, b)
    for q in ("Zimmerfelt", "Zimmerfeld", "rosa zimmerfelt"):
        assert [r["patient_id"] for r in c.post("/patients/search", headers=h["frontdesk"], json={"q": q}).json()] == [a], q
    with psycopg.connect(env["owner"], row_factory=dict_row) as o:
        p = o.execute(f"SELECT {deid.NAMES}, dob FROM patients p WHERE patient_id = %s", (a,)).fetchone()
    assert "Zimmer" not in deid.mask("Mrs. Zimmerfelt, Rosa Zimmerfeld.", p["first_name"], p["last_name"], p["dob"])


@pytest.mark.parametrize("when", ["joined", "separated"])
def test_a_note_made_before_can_be_signed_after(env, h, when):
    """The stored dictation is masked with the names of the chart the visit was on when the draft was made, else signing raises false questions for ever."""
    c = env["client"]
    a, b = two(env, h, {"dob": "1948-03-05"}, {"last_name": "Fieldmoss-Karr", "dob": "1948-03-04"})
    if when == "separated":
        j = joined(env, h, a, b)
    text = "Mrs. Fieldmoss-Karr is here, born March 4, 1948. Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."
    visits = [new_visit(c, h, text, pid=x) for x in ((a, b) if when == "joined" else (a,))]
    if when == "joined":
        joined(env, h, a, b)
    else:
        assert separate(env, h, j).json()["stayed"]
    for eid, _, _, body in visits:
        with db.scoped(*owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'provider@demo.example'")[0].values()) as x:
            x.execute("SELECT 1")
            e = x.execute("SELECT * FROM encounters WHERE encounter_id = %s", (eid,)).fetchone()
            d = x.execute("SELECT transcript, created_at FROM notes WHERE encounter_id = %s AND kind = 'ai_draft'", (eid,)).fetchone()
            names = deid.names_then(x, e["patient_id"], d["created_at"], eid)
        assert ("Fieldmoss-Karr" in names[1]) == (when == "separated" or eid == visits[1][0]), names
        r = sign_confirming(c, h["provider"], eid, body)
        assert r.status_code == 200, r.text


# ---------- at the same moment ----------

def test_what_is_under_way_when_the_join_happens_arrives_on_the_kept_chart(env, h):
    a, b = two(env, h)
    who = owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'technician@demo.example'")[0]
    x = look(env, h, a, b).json()
    done = []
    with db.scoped(who["clinic_id"], who["user_id"]) as slow:                                         # an entry that is being saved: the join does not run over it
        slow.execute("INSERT INTO allergies (clinic_id, patient_id, substance, source) VALUES (current_clinic(), %s, 'sulfa', 'technician')", (b,))
        r = press(env, h, a, b)
        assert r.status_code == 409 and "try again" in r.text
    assert env["client"].get(f"/patients/{b}", headers=h["provider"]).status_code == 200
    joined(env, h, a, b)
    with db.scoped(who["clinic_id"], who["user_id"]) as late:                                          # and one that had checked the chart before
        late.execute("INSERT INTO allergies (clinic_id, patient_id, substance, source) VALUES (current_clinic(), %s, 'latex', 'technician')", (b,))
    assert {r["substance"] for r in chart(env, h, a)["allergies"]} == {"sulfa", "latex"} and not done and x


def test_two_people_press_at_once(env, h):
    for _ in range(4):
        a, b = two(env, h)
        x, y = look(env, h, a, b).json()["shown"], look(env, h, b, a).json()["shown"]
        out = []
        go = lambda k, o, s: out.append(env["client"].post(f"/patients/{k}/join", headers=h["frontdesk"], json={"other": o, "reason": "twice", "shown": s}).status_code)      # noqa: E731
        ts = [threading.Thread(target=go, args=args) for args in ((a, b, x), (b, a, y), (a, b, x))]
        [t.start() for t in ts], [t.join() for t in ts]
        assert sorted(out) == [200, 409, 409]


# ---------- until somebody joins them ----------

def test_the_line_is_for_the_same_person_only(env, h):
    c = env["client"]
    p = register(env, h, first_name="Marguerite", last_name="Oldenkamp", dob="1950-02-11")
    for name, dob, there in (("Margerite Oldenkamp", "1950-02-11", True), ("Marguerite Oldenkamp", "1950-11-02", True), ("Marguerite Oldenkamp", "1984-07-30", False), ("Willem Oldenkamp", "1950-02-11", False),
                             ("Marguerite Vandersloot", "1950-02-11", False)):
        q = register(env, h, first_name=name.split()[0], last_name=name.split()[1], dob=dob)
        assert ([o["patient_id"] for o in chart(env, h, p["patient_id"])["other_charts"]] == [q["patient_id"]]) == there, name
        if there:
            pairs = c.get("/chart-doubles", headers=h["frontdesk"]).json()
            assert [{p["patient_id"], q["patient_id"]}] == [{x["patient_id"] for x in pair} for pair in pairs if p["patient_id"] in (pair[0]["patient_id"], pair[1]["patient_id"])]
            assert c.post(f"/patients/{q['patient_id']}/apart", headers=h["frontdesk"], json={"other": p["patient_id"]}).status_code == 200
            assert chart(env, h, p["patient_id"])["other_charts"] == [] == chart(env, h, q["patient_id"])["other_charts"]
            assert p["patient_id"] not in c.get("/chart-doubles", headers=h["admin"]).text
    assert "other_charts" not in chart(env, h, p["patient_id"], "biller")


def test_two_targets_are_a_question_for_the_physician(env, h):
    a, b = two(env, h)
    for pid, mm in ((a, 15), (b, 18)):
        assert env["client"].post(f"/patients/{pid}/iop-target", headers=h["provider"], json={"targets": {"OD": mm, "OS": 16}, "was": {}}).status_code == 201
    joined(env, h, a, b)
    [t] = owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND role = 'provider'", a)
    assert "OD 15 and 18" in t["detail"] and "OS" not in t["detail"]


def test_a_wrong_join_is_taken_back_with_what_was_written_since(env, h):
    """The visit that came over goes back with its new note; a visit made since stays, and the technician hears of it."""
    c = env["client"]
    a, b = two(env, h)
    eid, _, _, body = new_visit(c, h, "Lens OS 2+ NS. Assessment: cataract OS. Plan: start timolol 0.5% both eyes twice a day. Return 1 year.", pid=b)
    j = joined(env, h, a, b)
    body["medications"] = [{"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"}]
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200
    since = visit(env, h, a)
    add(env, h, a, "allergies", substance="iodine")
    r = separate(env, h, j)
    assert r.status_code == 200 and any(t.startswith("The visit of ") and t.endswith("stands on this chart.") for t in r.json()["stayed"]), r.text
    back, stayed = chart(env, h, b), chart(env, h, a)
    assert [e["encounter_id"] for e in back["encounters"]] == [eid] and [m["name"] for m in back["medications"]] == ["timolol 0.5%"] and back["recalls"] and [p["code"] for p in back["problems"]]
    assert [e["encounter_id"] for e in stayed["encounters"]] == [since] and [x["substance"] for x in stayed["allergies"]] == ["iodine"] and not stayed["medications"] and not stayed["recalls"]
    assert [x["substance"] for x in back["allergies"]] == ["iodine"]          # nobody can say whose it is: the drug checks of both must know it
    for x in (back, stayed):
        assert "Allergy iodine, written down on" in (told := [t["detail"] for t in x["tasks"] if t["title"] == join_charts.MIXED][0]) and "now on both" in told


def test_who_opened_the_other_chart_stays_in_the_report(env, h):
    c = env["client"]
    a, b = two(env, h)
    chart(env, h, b, "biller")
    joined(env, h, a, b)
    got = {x["role"]: x for x in c.get(f"/patients/{a}/access?days=30", headers=h["admin"]).json()}
    assert got["biller"]["opened"] == 1 and "chart_joins" in got["frontdesk"]["changed"]


def test_both_charts_say_that_they_are_two_people_and_who_said_so(env, h):
    a, b = two(env, h)
    assert chart(env, h, a)["other_charts"] and chart(env, h, a)["said_apart"] == []
    assert env["client"].post(f"/patients/{a}/apart", headers=h["frontdesk"], json={"other": b}).status_code == 200
    for x, y in ((a, b), (b, a)):
        c = chart(env, h, x)
        assert c["other_charts"] == [] and [(o["patient_id"], bool(o["by"])) for o in c["said_apart"]] == [(y, True)]
    joined(env, h, a, b, yes=True)
    assert chart(env, h, a)["said_apart"] == []
