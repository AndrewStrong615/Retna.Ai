"""A save whose answer got lost is sent again with the same number (app/saves.py, migration 055): it is stored once, and answered as the first time."""
import re
import threading
import time
import uuid
from pathlib import Path

import psycopg
import pytest

from app import config, db, main, saves, worker
from tests.review_util import sign_confirming
from tests.test_chart_access import heads, owner, patient, visit
from tests.test_integrity import TEXT
from tests.test_join_charts import joined, two
from tests.test_phase1 import env, login, pytestmark  # noqa: F401  (env is a fixture)

API_TS = Path(__file__).parents[2] / "web" / "lib" / "api.ts"
ROLES = ("provider", "technician", "frontdesk", "biller", "admin")


@pytest.fixture(scope="module")
def h(env):  # noqa: F811
    return dict(zip(ROLES, heads(env, *ROLES)))


def new():
    return uuid.uuid4().hex


def save(env, who, path, body=None, number=None, method="POST"):  # noqa: F811
    return env["client"].request(method, path, headers={**who, saves.HEADER: number or new()}, json=body)


def everything(env):  # noqa: F811
    """How many rows every table has, the access log apart."""
    return {t: owner(env, f'SELECT count(*) FROM "{t}"')[0][0]
            for t, in owner(env, "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'audit_logs'")}


def twice(env, who, path, body=None, method="POST"):  # noqa: F811
    """Carried out once although it is sent twice: the second changes nothing at all and is told the same."""
    n = new()
    a = save(env, who, path, body, n, method)
    assert a.status_code in (200, 201), a.text
    before, logged = everything(env), owner(env, "SELECT count(*) FROM audit_logs")[0][0]
    b = save(env, who, path, body, n, method)
    assert (b.status_code, b.json()) == (a.status_code, a.json())
    assert everything(env) == before and owner(env, "SELECT count(*) FROM audit_logs")[0][0] == logged, path
    return a.json()


def test_every_entry_of_a_clinic_day_is_stored_once(env, h):  # noqa: F811
    c, pid = env["client"], patient(env, "Ada")
    count = lambda t, where="true": owner(env, f"SELECT count(*) FROM {t} WHERE patient_id = %s AND {where}", (pid,))[0][0]      # noqa: E731
    had = {t: count(t) for t in ("allergies", "medications", "problems", "encounters", "appointments")}
    twice(env, h["technician"], f"/patients/{pid}/allergies", {"substance": "Keflex"})
    med = twice(env, h["technician"], f"/patients/{pid}/medications", {"name": "timolol 0.5%", "eye": "OU", "sig": "twice a day"})
    twice(env, h["technician"], f"/patients/{pid}/problems", {"description": "asthma"})
    twice(env, h["technician"], f"/medications/{med['med_id']}/stop", {"reason": "no longer taken"})
    twice(env, h["frontdesk"], "/patients?confirm_new=true", {"first_name": "Nora", "last_name": "Quist", "dob": "1950-02-03"})
    doc = c.get("/providers", headers=h["frontdesk"]).json()[0]["user_id"]
    booked = twice(env, h["frontdesk"], "/appointments", {"patient_id": pid, "provider_id": doc, "starts_at": _soon(env), "reason": "yearly exam"})
    twice(env, h["frontdesk"], f"/appointments/{booked['appointment_id']}/check-in")      # before, the second press said "appointment is checked-in"
    eid = owner(env, "SELECT encounter_id FROM encounters WHERE patient_id = %s ORDER BY created_at DESC", (pid,))[0][0]
    twice(env, h["technician"], f"/encounters/{eid}/findings", {"iop_od": 15}, "PUT")
    twice(env, h["technician"], f"/encounters/{eid}/intake-done")
    twice(env, h["provider"], "/encounters", {"patient_id": patient(env, "Ben")})           # a visit the doctor opens
    assert {t: count(t) - n for t, n in had.items()} == {t: 1 for t in had}


def _soon(env):  # noqa: F811
    return owner(env, "SELECT now()")[0][0].isoformat()


def test_a_note_and_an_amendment_are_stored_once(env, h):  # noqa: F811
    eid = visit(env, patient(env, "Cleo"))
    first = twice(env, h["provider"], f"/encounters/{eid}/process", {"transcript": TEXT})
    assert owner(env, "SELECT count(*) FROM notes WHERE encounter_id = %s", (eid,))[0][0] == 1 == first["draft_version"]
    body = {k: first[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
    assert sign_confirming(env["client"], h["provider"], eid, body).status_code == 200
    twice(env, h["provider"], f"/encounters/{eid}/amend", {"text": "The cornea was clear in both eyes."})
    assert owner(env, "SELECT count(*) FROM notes WHERE encounter_id = %s AND kind = 'amendment'", (eid,))[0][0] == 1


def test_the_same_save_at_the_same_moment(env, h):  # noqa: F811
    """The first is still at work when the page sends it again: the second waits for it."""
    pid, n, got = patient(env, "Dev"), new(), []
    ts = [threading.Thread(target=lambda: got.append(save(env, h["technician"], f"/patients/{pid}/allergies", {"substance": "sulfa"}, n))) for _ in range(6)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert {r.status_code for r in got} == {got[0].status_code} and got[0].status_code in (200, 201)
    assert len({r.text for r in got}) == 1
    assert owner(env, "SELECT count(*) FROM allergies WHERE patient_id = %s AND substance = 'sulfa'", (pid,))[0][0] == 1


def test_what_was_refused_can_be_sent_again(env, h, monkeypatch):  # noqa: F811
    pid, n = patient(env, "Dev"), new()
    assert save(env, h["technician"], f"/patients/{pid}/allergies", {"substance": ""}, n).status_code == 422
    assert save(env, h["biller"], f"/patients/{pid}/allergies", {"substance": "latex"}, n).status_code == 403
    real, broken = main.audit.track, [True]

    def fails(conn, x):      # the last thing before the save is committed
        real(conn, x)
        if x is None and broken:
            broken.clear()
            raise RuntimeError("the connection to the database broke")
    monkeypatch.setattr(main.audit, "track", fails)
    with pytest.raises(RuntimeError):
        save(env, h["technician"], f"/patients/{pid}/allergies", {"substance": "latex"}, n)
    assert owner(env, "SELECT count(*) FROM allergies WHERE substance = 'latex'")[0][0] == 0 == owner(env, "SELECT count(*) FROM saves WHERE number = %s", (n,))[0][0]
    assert save(env, h["technician"], f"/patients/{pid}/allergies", {"substance": "latex"}, n).status_code in (200, 201)
    assert owner(env, "SELECT count(*) FROM allergies WHERE substance = 'latex'")[0][0] == 1


def test_a_number_belongs_to_one_save_of_one_person(env, h):  # noqa: F811
    pid, n = patient(env, "Ben"), new()
    path = f"/patients/{pid}/allergies"
    assert save(env, h["technician"], path, {"substance": "iodine"}, n).status_code in (200, 201)
    for path2, body in ((path, {"substance": "penicillin"}), (path + "?x=1", {"substance": "iodine"}), (f"/patients/{patient(env, 'Ada')}/allergies", {"substance": "iodine"})):
        r = save(env, h["technician"], path2, body, n)
        assert (r.status_code, r.json()["detail"]["code"]) == (409, "save_number_reused")
    # somebody else's number says nothing about their save: it is simply their own
    r = save(env, h["provider"], path, {"substance": "aspirin"}, n)
    assert r.status_code in (200, 201) and r.json()["substance"] == "aspirin"
    other = login(env["client"], "admin@other.example")
    assert save(env, other, path, {"substance": "iodine"}, n).status_code == 404      # not even with the same words
    assert env["client"].post(f"/saves/{n}/settle", headers=other).json() == {"saved": False}
    assert env["client"].post(f"/saves/{n}/settle", headers=h["technician"]).json() == {"saved": True}


def test_a_save_that_was_given_up_never_arrives_late(env, h):  # noqa: F811
    c, pid, n = env["client"], patient(env, "Ben"), new()
    for _ in range(2):
        assert c.post(f"/saves/{n}/settle", headers=h["technician"]).json() == {"saved": False}
    r = save(env, h["technician"], f"/patients/{pid}/allergies", {"substance": "neomycin"}, n)
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "save_given_up")
    assert owner(env, "SELECT count(*) FROM allergies WHERE substance = 'neomycin'")[0][0] == 0
    assert c.post("/saves/abc/settle", headers=h["technician"]).status_code == 422


def test_a_chart_joined_in_between(env, h):  # noqa: F811
    """The save arrived, its answer did not, and the chart was joined into another one before it was sent again: it is not stored on the other one too."""
    kept, other = two(env, h)
    n = new()
    a = save(env, h["technician"], f"/patients/{other}/allergies", {"substance": "Keflex"}, n)
    joined(env, h, kept, other)
    b = save(env, h["technician"], f"/patients/{other}/allergies", {"substance": "Keflex"}, n)
    assert (b.status_code, b.json()) == (a.status_code, a.json())
    assert owner(env, "SELECT count(*) FROM allergies WHERE patient_id = ANY(%s)", ([kept, other],))[0][0] == 1
    # one that had not arrived is sent on by the page, and the number is still free for it
    n = new()
    assert save(env, h["technician"], f"/patients/{other}/allergies", {"substance": "sulfa"}, n).json()["detail"]["code"] == "joined"
    assert owner(env, "SELECT count(*) FROM saves WHERE number = %s", (n,))[0][0] == 0


def test_the_answers_are_erased(env, h):  # noqa: F811
    pid, n = patient(env, "Ada"), new()
    body = {"substance": "bacitracin"}
    save(env, h["technician"], f"/patients/{pid}/allergies", body, n)
    worker.purge_saves(config.WORKER_DATABASE_URL)
    answer = lambda: owner(env, "SELECT answer FROM saves WHERE number = %s", (n,))      # noqa: E731
    assert "bacitracin" in answer()[0][0]                      # not yet
    owner(env, "UPDATE saves SET saved_at = now() - interval '11 minutes' WHERE number = %s", (n,))
    worker.purge_saves(config.WORKER_DATABASE_URL)
    assert answer() == [(None,)]
    r = save(env, h["technician"], f"/patients/{pid}/allergies", body, n)      # still not twice
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "already_saved")
    owner(env, "UPDATE saves SET saved_at = now() - interval '8 days' WHERE number = %s", (n,))
    worker.purge_saves(config.WORKER_DATABASE_URL)
    assert answer() == []


def test_the_api_cannot_change_what_was_written_down(env):  # noqa: F811
    uid, clinic = owner(env, "SELECT user_id, clinic_id FROM users WHERE email = 'technician@demo.example'")[0]
    someone = owner(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0][0]
    for sql in ("DELETE FROM saves", "UPDATE saves SET what = 'x'", "SELECT saves_purge()", f"INSERT INTO saves (number, what, user_id) VALUES ('{new()}', 'x', '{someone}')"):
        with psycopg.connect(config.DATABASE_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT set_config('app.clinic_id', %s, true), set_config('app.user_id', %s, true)", (str(clinic), str(uid)))
            conn.execute(sql)


def _deps(d):
    for x in d.dependencies:
        yield x.call
        yield from _deps(x)


def test_every_save_of_the_page_can_carry_a_number(env, h):  # noqa: F811
    """The page's rule and the server's are one, and every route the page numbers really stores the number with the save."""
    ts = API_TS.read_text()
    js = lambda name: re.search(rf"const {name} = /(.+)/;", ts)[1].replace("\\/", "/")      # noqa: E731
    assert js("NO_NUMBER") == saves.NO_NUMBER
    seen = 0
    for r in main.app.routes:
        for method in getattr(r, "methods", None) or ():
            path = re.sub(r"\{\w+\}", "x", r.path)
            if method in ("GET", "HEAD", "OPTIONS") or re.search(js("LOOKS_UP"), path) or re.search(saves.NO_NUMBER, path):
                continue
            seen += 1
            assert isinstance(r, saves.Route) and main._conn in set(_deps(r.dependant)), f"{method} {r.path}"
    assert seen > 60
    for path in ("/users", "/auth/logout-all", f"/imaging/instances/{uuid.uuid4()}/remove"):      # one-time codes, sessions, transactions of their own
        assert save(env, h["admin"], path, {}).status_code == 400
    assert save(env, h["technician"], f"/patients/{patient(env, 'Ada')}/allergies", {"substance": "x"}, "Ada Synthetic").status_code == 400


def test_a_refusal_that_was_written_down_is_no_save(env, h, monkeypatch):  # noqa: F811
    """Some refusals are stored (a claim put back to "review" with its reason). Asked afterwards whether it arrived, the page must not say "saved"."""
    from app import charges
    from tests.test_clean_claims import PRICES, price
    from tests.test_clean_claims import visit as injection
    monkeypatch.setattr(charges, "_new_here", lambda *a: False)
    for code, amount in PRICES.items():
        price(env, h, code, amount)
    claim = injection(env["client"], h, "Vabysmo 6 mg")[2]["claim"]["claim_id"]
    owner(env, "UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s", (claim,))
    owner(env, "UPDATE clinic_prices SET price = price + 11")
    n = new()
    a, b = (save(env, h["biller"], f"/claims/{claim}/approve", None, n) for _ in range(2))
    assert a.status_code == b.status_code == 409 and a.json() == b.json()
    assert owner(env, "SELECT status FROM saves WHERE number = %s", (n,)) == [(409,)]
    assert env["client"].post(f"/saves/{n}/settle", headers=h["biller"]).json() == {"saved": False}


def test_a_repeated_answer_leaves_nothing_on_the_connection(env, h):  # noqa: F811
    """The access log's helper for one request must not stay on a pooled connection for the next one, however the request ends."""
    pid, n = patient(env, "Ada"), new()
    uid, clinic = owner(env, "SELECT user_id, clinic_id FROM users WHERE email = 'provider@demo.example'")[0]
    for _ in range(8):      # more often than the pool has connections in use here
        assert save(env, h["technician"], f"/patients/{pid}/allergies", {"substance": "dust"}, n).status_code in (200, 201)
        with db.scoped(clinic, uid) as conn:
            assert getattr(conn, "_audit_request", None) is None


def test_a_repeat_does_not_hold_a_connection_while_the_first_is_at_work(env, h, monkeypatch):  # noqa: F811
    real, at_work, go_on = main.run_scribe, threading.Event(), threading.Event()

    def slow(*a, **k):
        at_work.set()
        assert go_on.wait(30)
        return real(*a, **k)
    monkeypatch.setattr(main, "run_scribe", slow)
    eid, n, first = visit(env, patient(env, "Cleo")), new(), []
    t = threading.Thread(target=lambda: first.append(save(env, h["provider"], f"/encounters/{eid}/process", {"transcript": TEXT}, n)))
    t.start()
    assert at_work.wait(30)
    t0 = time.monotonic()
    again = save(env, h["provider"], f"/encounters/{eid}/process", {"transcript": TEXT}, n)
    took = time.monotonic() - t0
    go_on.set()
    t.join()
    assert (again.status_code, again.json()["detail"]["code"]) == (503, "still_saving") and took < 4
    assert first[0].status_code == 200 and save(env, h["provider"], f"/encounters/{eid}/process", {"transcript": TEXT}, n).json() == first[0].json()
