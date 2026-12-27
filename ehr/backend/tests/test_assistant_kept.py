"""What the visit assistant keeps while a visit is open (migration 058, app/assistant_kept.py), and its questions where no visit is open (app/ask_chart.py).
Real PostgreSQL, synthetic patients only."""
import json
import uuid

import psycopg
import pytest

from app import assistant_kept, auth, config, worker
from tests.test_ambient_ehr import second_provider
from tests.test_asked_again import everything
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_draft_races import parallel
from tests.test_spoken_words import empty_visit

SECRET = "zebrafish: ask about the divorce"
A, B = "0123456789abcdef", "fedcba9876543210"


def url(eid):
    return f"/encounters/{eid}/assistant-kept"


def put(c, h, eid, who="provider", **b):  # noqa: F811
    return c.put(url(eid), headers=h[who], json=b)


def remind(c, h, eid, text="check the angle", item=None):  # noqa: F811
    item = item or str(uuid.uuid4())
    r = put(c, h, eid, kind="reminder", item=item, text=text)
    assert r.status_code == 200, r.text
    return item


def done(c, h, eid, item):  # noqa: F811
    return put(c, h, eid, kind="reminder", item=item, done=True)


def get(c, h, eid):  # noqa: F811
    r = c.get(url(eid), headers=h["provider"])
    assert r.status_code == 200, r.text
    return r.json()


def texts(c, h, eid):  # noqa: F811
    return [r["text"] for r in get(c, h, eid)["reminders"]]


def rows(env, eid):  # noqa: F811
    return owner_rows(env, "SELECT * FROM assistant_kept WHERE encounter_id = %s ORDER BY saved_at", eid)


def older(env, eid, hours):  # noqa: F811
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("ALTER TABLE assistant_kept DISABLE TRIGGER USER")
        conn.execute("UPDATE assistant_kept SET saved_at = saved_at - %s * interval '1 hour' WHERE encounter_id = %s", (hours, eid))
        conn.execute("ALTER TABLE assistant_kept ENABLE TRIGGER USER")


# ---------- reminders and "Seen" ----------

def test_there_again_until_done(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    assert get(c, h, eid) == {"reminders": [], "seen": []}
    a, b = remind(c, h, eid, "  check the angle  "), remind(c, h, eid, "ask about her son’s glaucoma")
    assert put(c, h, eid, kind="seen", item=A).json() == {"kept": True}
    assert get(c, h, eid) == {"reminders": [{"item": a, "text": "check the angle"}, {"item": b, "text": "ask about her son’s glaucoma"}], "seen": [A]}
    assert done(c, h, eid, a).json() == {"kept": False} and texts(c, h, eid) == ["ask about her son’s glaucoma"]
    assert rows(env, eid)[0]["words"] is None                      # the words are gone at once, not in a day


def test_a_save_can_come_twice_late_or_in_the_wrong_order(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    a = remind(c, h, eid)
    remind(c, h, eid, item=a)
    assert texts(c, h, eid) == ["check the angle"]
    assert done(c, h, eid, a).status_code == done(c, h, eid, a).status_code == 200
    assert put(c, h, eid, kind="reminder", item=a, text="check the angle").json() == {"kept": False} and texts(c, h, eid) == []      # an old save never brings it back
    b = str(uuid.uuid4())
    assert done(c, h, eid, b).status_code == 200                    # done before the reminder itself arrived
    put(c, h, eid, kind="reminder", item=b, text="late")
    assert texts(c, h, eid) == []
    assert [put(c, h, eid, kind="seen", item=A).status_code for _ in range(2)] == [200, 200] and get(c, h, eid)["seen"] == [A]
    assert put(c, h, eid, kind="reminder", item=A, text="x").status_code == 409 and get(c, h, eid)["seen"] == [A]


def test_two_windows_at_once_lose_nothing(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    got = parallel(h, lambda t: put(t, h, eid, kind="reminder", item=a, text="from the tablet"), lambda t: put(t, h, eid, kind="reminder", item=b, text="from the desk"))
    assert [r.status_code for r in got] == [200, 200] and sorted(texts(c, h, eid)) == ["from the desk", "from the tablet"]
    got = parallel(h, lambda t: put(t, h, eid, kind="reminder", item=B + "00", text="the same, sent twice"), lambda t: put(t, h, eid, kind="reminder", item=B + "00", text="the same, sent twice"))
    assert [r.status_code for r in got] == [200, 200] and texts(c, h, eid).count("the same, sent twice") == 1


def test_random_saves_against_a_second_account(env, h):  # noqa: F811
    """Adds, "Done" and repeats in any order, from two windows: what stands there is what was added and never done."""
    import random
    c, r = env["client"], random.Random(58)
    for _ in range(4):
        eid, _ = empty_visit(c, h)
        items, words, finished, added = [str(uuid.uuid4()) for _ in range(5)], {}, set(), []
        for _ in range(25):
            i = r.choice(items)
            if r.random() < .6:
                words.setdefault(i, f"thing {len(words)}")
                put(c, h, eid, kind="reminder", item=i, text=words[i])
                if i not in finished and i not in added:
                    added.append(i)
            else:
                done(c, h, eid, i)
                finished.add(i)
        assert [x["item"] for x in get(c, h, eid)["reminders"]] == [i for i in added if i not in finished]


def test_stored_encrypted_without_a_patient_and_never_logged(env, h, capfd, caplog):  # noqa: F811
    c = env["client"]
    eid, pid = empty_visit(c, h)
    a = remind(c, h, eid, SECRET)
    get(c, h, eid)
    raw = rows(env, eid)[0]
    assert b"zebrafish" not in bytes(raw["words"]) and not any("patient" in k for k in raw)
    with psycopg.connect(env["owner"]) as conn:
        for key in (config.JWT_SECRET, __import__("app.spoken_words").spoken_words._key()):
            with pytest.raises(psycopg.errors.ExternalRoutineInvocationException):
                conn.execute("SELECT pgp_sym_decrypt(%s, %s)", (raw["words"], key))
            conn.rollback()
    done(c, h, eid, a)
    put(c, h, eid, kind="reminder", item="nonsense", text=SECRET)
    logs = owner_rows(env, "SELECT action, a::text AS whole FROM audit_logs a WHERE record_id = %s ORDER BY log_id", eid)
    assert not any("zebrafish" in x["whole"] or a in x["whole"] for x in logs) and {"CREATE", "UPDATE", "READ"} <= {x["action"] for x in logs}
    access = c.get(f"/patients/{pid}/access", headers=h["admin"])
    assert access.status_code == 200 and "assistant_kept" in access.text and "zebrafish" not in access.text
    out = capfd.readouterr()
    assert "zebrafish" not in out.out + out.err + caplog.text


def test_only_the_doctor_of_the_visit(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    a = remind(c, h, eid, SECRET)
    other = second_provider(env, c)
    for who in (other, h["technician"], h["frontdesk"], h["admin"], h["biller"]):
        assert c.get(url(eid), headers=who).status_code == 403
        assert c.put(url(eid), headers=who, json={"kind": "reminder", "item": a, "done": True}).status_code == 403
        assert c.put(url(eid), headers=who, json={"kind": "seen", "item": A}).status_code == 403
    assert get(c, h, eid) == {"reminders": [{"item": a, "text": SECRET}], "seen": []}
    assert c.get(url(uuid.uuid4()), headers=h["provider"]).status_code == 404


def test_the_lists_say_how_many_to_its_own_doctor_only(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    a = remind(c, h, eid, SECRET)
    remind(c, h, eid, "second")
    put(c, h, eid, kind="seen", item=A)
    count = lambda who, path="/encounters": next(x["reminders"] for x in c.get(path, headers=who).json() if x["encounter_id"] == eid)      # noqa: E731
    assert count(h["provider"]) == 2 and count(h["technician"]) == 0 and count(second_provider(env, c)) == 0
    assert "zebrafish" not in c.get("/encounters", headers=h["provider"]).text
    done(c, h, eid, a)
    assert count(h["provider"]) == 1
    with psycopg.connect(env["owner"]) as conn:                    # the next morning
        conn.execute("UPDATE encounters SET date_of_service = date_of_service - 1 WHERE encounter_id = %s", (eid,))
    assert count(h["provider"], "/encounters/unsigned") == 1
    older(env, eid, 25)
    assert count(h["provider"], "/encounters/unsigned") == 0


def test_a_visit_with_a_reminder_stays_on_the_list_when_the_patient_left(env, h):  # noqa: F811
    """"Left" at the front desk takes an empty visit off every list; one that holds a reminder is still the doctor's."""
    from tests.test_arrivals import book
    c = env["client"]
    a = book(c, h, empty_visit(c, h)[1], confirm_second=True)["appointment_id"]
    eid = c.post(f"/appointments/{a}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    a_there = lambda: any(x["encounter_id"] == eid for x in c.get("/encounters", headers=h["provider"]).json())      # noqa: E731
    item = remind(c, h, eid)
    assert c.post(f"/appointments/{a}/status", headers=h["frontdesk"], json={"status": "left"}).status_code == 200
    assert a_there()
    done(c, h, eid, item)
    assert not a_there()


def test_signing_and_cancelling_end_it(env, h):  # noqa: F811
    c = env["client"]
    eid, _, _, body = new_visit(c, h)
    a = remind(c, h, eid, SECRET)
    put(c, h, eid, kind="seen", item=A)
    assert sign(c, h, eid, body).status_code == 200                 # a reminder never holds the signature
    assert rows(env, eid) == []
    assert c.get(url(eid), headers=h["provider"]).status_code == 409 and put(c, h, eid, kind="reminder", item=a, text="late").status_code == 409 and rows(env, eid) == []

    eid, _ = empty_visit(c, h)
    remind(c, h, eid, SECRET)
    cancel = lambda *seen: c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "Wrong patient", "seen": seen})      # noqa: E731
    r = cancel()
    assert r.status_code == 409 and r.json()["detail"]["has"] == ["a reminder"] and "zebrafish" not in r.text
    remind(c, h, eid, "one more")
    assert cancel("a reminder").json()["detail"]["has"] == ["2 reminders"]      # another one meanwhile: asked again
    assert cancel("2 reminders").status_code == 200 and rows(env, eid) == []
    assert put(c, h, eid, kind="seen", item=A).status_code == 409


def test_gone_after_a_day(env, h):  # noqa: F811
    c = env["client"]
    old, fresh = empty_visit(c, h)[0], empty_visit(c, h)[0]
    remind(c, h, old, SECRET), put(c, h, old, kind="seen", item=A), remind(c, h, fresh, "just now")
    older(env, old, 25)
    assert get(c, h, old) == {"reminders": [], "seen": []}          # whether or not the worker runs
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(config.DATABASE_URL) as conn:
            conn.execute("SELECT assistant_kept_purge()")
    assert worker.purge_assistant_kept() >= 2
    assert rows(env, old) == [] and texts(c, h, fresh) == ["just now"]


def test_a_key_that_changed_forgets_them_quietly(env, h, monkeypatch):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    remind(c, h, eid, SECRET)
    monkeypatch.setattr(assistant_kept, "_key", lambda: "another")
    assert get(c, h, eid)["reminders"] == []
    remind(c, h, eid, "after it")
    assert texts(c, h, eid) == ["after it"]


def test_what_is_refused(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    for b in ({"kind": "reminder", "item": A}, {"kind": "reminder", "item": A, "text": "   "}, {"kind": "reminder", "item": A, "text": "x" * 2001}, {"kind": "seen", "item": "right eye 26"}, {"kind": "seen", "item": A + "\n"},
              {"kind": "other", "item": A, "text": "x"}, {"kind": "seen", "item": A, "patient": "x"}, {"kind": "seen"}):
        assert put(c, h, eid, **b).status_code == 422, b
    assert rows(env, eid) == []
    assert put(c, h, eid, kind="reminder", item=A, text="Ωmega 😀 'quotes'; DROP TABLE x").status_code == 200 and texts(c, h, eid) == ["Ωmega 😀 'quotes'; DROP TABLE x"]


def test_the_database_keeps_its_own_rules(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    a = remind(c, h, eid)
    done(c, h, eid, a)
    clinic = str(rows(env, eid)[0]["clinic_id"])

    def as_app(q, *args):
        with psycopg.connect(config.DATABASE_URL) as conn:
            conn.execute("SELECT set_config('app.clinic_id', %s, true)", (clinic,))
            conn.execute(q, args)
    with pytest.raises(psycopg.Error):
        as_app("UPDATE assistant_kept SET done_at = NULL, words = 'x'::bytea WHERE item = %s", a)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_app("DELETE FROM assistant_kept")


# ---------- the questions beside a visit ----------

QUESTIONS = ["timolol?", "who is her primary care doctor?", "what changed since the last visit", "catch me up", "what is still open", "did she call?", "can she take Diamox?", "which pressure drops are left?", "what was the pressure before the laser?",
             "was the pressure ever above 20?", "summarize the last three visits", "why was brimonidine stopped?", "next appointment", "everything about the right eye", "is she diabetic", "how old is she?", "xyzzy"]


def test_the_chart_answers_like_the_visit(env, h):  # noqa: F811
    """Same patient, same question: the same answer in the open visit and on the chart, word for word, and the page's own answers have the same record to read from."""
    c = env["client"]
    pid = None
    for n, plan in enumerate(("Start latanoprost at bedtime both eyes, return in 3 months.", "Stop brimonidine because of allergy, continue latanoprost, return in 4 months.")):
        old, pid, _, body = new_visit(c, h, pid=pid)
        assert (r := sign(c, h, old, body)).status_code == 200, r.text
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("SET session_replication_role = replica")      # an old visit, written straight into the database
            conn.execute("UPDATE encounters SET date_of_service = current_date - %(d)s, signed_at = signed_at - %(d)s * interval '1 day', created_at = created_at - %(d)s * interval '1 day' WHERE encounter_id = %(e)s", {"d": 200 - n * 100, "e": old})
            conn.execute("UPDATE notes SET created_at = created_at - %s * interval '1 day', content = jsonb_set(content, '{findings}', content->'findings' || %s) WHERE encounter_id = %s AND kind = 'signed'",
                         (200 - n * 100, json.dumps({"iop_od": str(24 - 6 * n), "iop_os": "18", "plan_text": plan}), old))
    c.post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": "zolpidem 5 mg", "eye": "NA", "sig": "at bedtime"})
    c.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "sulfa", "reaction": "rash"})
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    doc = h["provider"]
    for q in QUESTIONS:
        a, b = (c.post(f"/{at}/look-up", headers=doc, json={"question": q}) for at in (f"encounters/{eid}", f"patients/{pid}"))
        assert a.status_code == b.status_code == 200 and a.json() == b.json(), q
    a, b = (c.get(f"/{at}/over-time", headers=doc) for at in (f"encounters/{eid}", f"patients/{pid}"))
    assert a.json() == b.json() and a.json()["OD"]["visits"]
    visit, chart = c.get(f"/encounters/{eid}", headers=doc).json(), c.get(f"/patients/{pid}/ask", headers=doc).json()
    assert chart["encounter_id"] is None and (chart["patient_id"], chart["first_name"], chart["dob"], chart["date_of_service"]) == (pid, visit["first_name"], visit["dob"], visit["date_of_service"])
    assert len(chart["context"]["previous"]) == 2
    assert {k: v for k, v in chart["context"].items() if k != "pressure"} == {k: v for k, v in visit["context"].items() if k != "pressure"} and chart["context"].get("pressure") == visit["context"].get("pressure")


def test_asking_beside_a_visit_writes_nothing_and_is_logged_each_time(env, h):  # noqa: F811
    c = env["client"]
    _, pid = empty_visit(c, h)
    before, looks = everything(env), lambda: owner_rows(env, "SELECT count(*) AS n FROM audit_logs WHERE action = 'READ' AND table_name = 'patients' AND record_id = %s AND detail->>'route' LIKE '/patients/%%'", pid)[0]["n"]
    for ask in (lambda: c.get(f"/patients/{pid}/ask", headers=h["provider"]), lambda: c.post(f"/patients/{pid}/look-up", headers=h["provider"], json={"question": "zebrafish?"}), lambda: c.get(f"/patients/{pid}/over-time", headers=h["provider"])):
        for _ in range(2):
            n = looks()
            assert ask().status_code == 200 and looks() == n + 1
    assert everything(env) == before
    assert not owner_rows(env, "SELECT 1 AS x FROM audit_logs a WHERE a::text ILIKE '%%zebrafish%%'")


def test_any_doctor_of_the_clinic_and_nobody_else(env, h):  # noqa: F811
    c = env["client"]
    _, pid = empty_visit(c, h)
    ask = lambda who, p=pid: [c.get(f"/patients/{p}/ask", headers=who).status_code, c.post(f"/patients/{p}/look-up", headers=who, json={"question": "timolol?"}).status_code, c.get(f"/patients/{p}/over-time", headers=who).status_code]      # noqa: E731
    assert ask(second_provider(env, c)) == [200] * 3                   # like the chart itself: a colleague's patient may be on the phone
    for who in ("technician", "frontdesk", "biller", "admin"):
        assert ask(h[who]) == [403] * 3
    assert ask(h["provider"], uuid.uuid4()) == [404] * 3


def test_a_joined_chart_leads_on_and_the_reminder_stays_with_its_visit(env, h):  # noqa: F811
    from tests.test_join_charts import press
    c = env["client"]
    eid, other = empty_visit(c, h)
    remind(c, h, eid, "check the angle")
    kept = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Wanda", "last_name": "Kept" + uuid.uuid4().hex, "dob": "1960-01-01"}).json()["patient_id"]
    r = press(env, h, kept, other)
    assert r.status_code in (200, 201), r.text
    for r in (c.get(f"/patients/{other}/ask", headers=h["provider"]), c.post(f"/patients/{other}/look-up", headers=h["provider"], json={"question": "timolol?"}), c.get(f"/patients/{other}/over-time", headers=h["provider"])):
        assert r.status_code == 409 and r.json()["detail"]["joined_into"] == kept
    assert c.get(f"/patients/{kept}/ask", headers=h["provider"]).json()["patient_id"] == kept
    assert texts(c, h, eid) == ["check the angle"]


def test_a_number_said_today_makes_the_line_a_new_one():
    """"Seen" is kept for the whole visit: the same line stays away in other words, and comes back with another number."""
    import datetime as dt
    from app import listen
    chart = listen.Chart(dt.date(2026, 12, 26), pressures={"OD": (15.0, dt.date(2026, 9, 1))})
    line = lambda s: [f["id"] for f in listen.last_pressure(s, chart)]      # noqa: E731
    a = line("Last pressure was 26 right eye.")
    assert len(a) == 1 and line("Last pressure 26 in the right eye.") == a and line("Last pressure was 28 right eye.") not in ([], a)


def test_another_grade_of_an_eye_makes_the_line_a_new_one():
    """"cup to disc 0.4" was seen, then 0.2 is dictated: another warning. More words around the same value, or a diagnosis said behind it, are not."""
    from app import listen
    import datetime as dt
    fact = lambda now, then="cup to disc 0.8", what="cup": listen._of_an_eye([{"eye": "Right eye", "what": what, "now": now, "then": then, "on": dt.date(2026, 9, 1)}])[0]["id"]      # noqa: E731
    a = fact('"cup to disc 0.4"')
    assert fact('"cup to disc 0.2"') != a != fact('"cup to disc 0.4"', "cup to disc 0.9")
    assert {fact(f'"cup to disc {x}"') for x in ("0.4, sharp", "0.4, notch at 7 o'clock", "0.4, disc hemorrhage at 5", "0.4, mild pallor", ".4")} == {a}
    lens = lambda x: fact(f'"{x} nuclear sclerosis"', '"3+ nuclear sclerosis"', "cataract")      # noqa: E731
    assert len({lens(x) for x in ("trace", "1+", "2+")}) == 3 and lens("2+, trace cortical,") == lens("2+")
    assert fact('"20/30"', '"NLP"', "vision") != fact('"20/200"', '"NLP"', "vision")
    assert fact('"cataract"', "an implant", "lens") == fact('"mature cataract"', "an implant", "lens")      # the warning is the implant on file


def test_a_drug_warning_is_seen_for_its_own_reason(env, h):  # noqa: F811
    """Timolol with bradycardia was put away. The heart block that is named a minute later is another warning, though both are one kind of trouble and one bottle."""
    c = env["client"]
    eid = empty_visit(c, h)[0]
    plan = " Assessment: glaucoma both eyes. Plan: start timolol 0.5% twice a day both eyes."
    def ids(said):
        r = c.post(f"/encounters/{eid}/listen", headers=h["provider"], json={"transcript": said + plan})
        assert r.status_code == 200, r.text
        return {f["id"] for f in r.json()["facts"] if f["about"] == "Drug check"}
    slow, block, asthma, copd = (ids(f"She has {x}.") for x in ("bradycardia", "heart block", "asthma", "COPD"))
    assert all(len(x) == 1 for x in (slow, block, asthma, copd)) and len(slow | block | asthma | copd) == 4
    assert not ids("She has bradycardia. She also has heart block.") & slow                          # more is known now
    for more in ("She comes with her son.", "No COPD.", "Denies COPD.", "No emphysema.", "Her mother has COPD.", "It is well controlled."):                 # what is said next, and is no news
        assert ids(f"Cornea clear both eyes. She has asthma. {more}") == asthma, more
    for more in ("No heart block.", "Denies heart failure.", "EKG showed no AV block.", "Her father had heart failure."):
        assert ids(f"She has bradycardia. {more}") == slow, more


def test_json_is_all_there_is(env, h):  # noqa: F811
    c = env["client"]
    eid, _ = empty_visit(c, h)
    remind(c, h, eid, "a\nb")
    assert json.loads(c.get(url(eid), headers=h["provider"]).text)["reminders"][0]["text"] == "a\nb" and "no-store" in c.get(url(eid), headers=h["provider"]).headers["cache-control"]
    assert auth is not None
