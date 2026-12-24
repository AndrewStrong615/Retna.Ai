"""Dictated words that are in no note yet (migration 050, app/spoken_words.py): kept while they are spoken, encrypted, never overwritten by a window that has
older ones, gone once a note holds them, and never the words of a recorded conversation. Real PostgreSQL, synthetic patients only."""
import datetime as dt
import uuid

import psycopg
import pytest

from app import auth, config, spoken_words, worker
from tests.test_ambient_ehr import KEY, second_provider, start
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_physician_draft_races import parallel

SAID = "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 6 months."
SECRET = "Zebrafish the patient's cat scratched the left eye."


def url(eid):
    return f"/encounters/{eid}/spoken-words"


def empty_visit(c, h):
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Wanda", "last_name": "Synth" + uuid.uuid4().hex[:6], "dob": "1960-01-01",
                                                                           "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}).json()["patient_id"]
    return c.post("/encounters", headers=h["provider"], json={"patient_id": p}).json()["encounter_id"], p


def put(c, h, eid, words, rev=0, version=0, who="provider"):
    return c.put(url(eid), headers=h[who], json={"words": words, "expected_revision": rev, "draft_version": version})


def get(c, h, eid):
    r = c.get(url(eid), headers=h["provider"])
    assert r.status_code == 200, r.text
    return r.json()


def row(env, eid):
    return (owner_rows(env, "SELECT * FROM spoken_words WHERE encounter_id = %s", eid) or [None])[0]


def test_kept_while_spoken_and_there_again(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    assert get(c, h, eid) == {"words": "", "revision": 0, "draft_version": 0, "saved_at": None}
    a = put(c, h, eid, "Lens OS")
    b = put(c, h, eid, "Lens OS 2+ NS.\nCornea clear.", a.json()["revision"])
    assert a.status_code == b.status_code == 200 and b.json()["revision"] > a.json()["revision"] and b.json()["saved_at"]
    r = c.get(url(eid), headers=h["provider"])
    assert r.json()["words"] == "Lens OS 2+ NS.\nCornea clear." and r.json()["revision"] == b.json()["revision"] and "no-store" in r.headers["cache-control"]
    again = put(c, h, eid, "Lens OS 2+ NS.\nCornea clear.", b.json()["revision"]).json()      # nothing changed: nothing is written, the time stays
    assert again == b.json()
    cleared = put(c, h, eid, "  ", b.json()["revision"])
    assert cleared.status_code == 200 and cleared.json()["saved_at"] is None and get(c, h, eid)["words"] == "" and row(env, eid)["words"] is None


def test_stored_encrypted_without_a_patient_and_never_logged(env, h):
    c = env["client"]
    eid, pid = empty_visit(c, h)
    r1 = put(c, h, eid, SECRET).json()["revision"]
    put(c, h, eid, SECRET + " More.", r1)
    get(c, h, eid)
    put(c, h, eid, "older words", r1)                                       # refused: the answer holds the words, the logs do not
    put(c, h, eid, "", get(c, h, eid)["revision"])
    put(c, h, eid, SECRET, get(c, h, eid)["revision"])
    raw = row(env, eid)
    assert b"Zebrafish" not in bytes(raw["words"]) and not any("patient" in k for k in raw)
    with psycopg.connect(env["owner"]) as conn:
        with pytest.raises(psycopg.errors.ExternalRoutineInvocationException):
            conn.execute("SELECT pgp_sym_decrypt(%s, %s)", (raw["words"], config.JWT_SECRET))      # the key is not the sign-in secret itself
    logs = owner_rows(env, "SELECT action, detail::text AS d, record_id, a::text AS whole FROM audit_logs a WHERE table_name = 'spoken_words' AND record_id = %s ORDER BY log_id", eid)
    assert not any("Zebrafish" in x["whole"] for x in logs)
    # kept, read, read, erased, kept: not one line for every few seconds of speech
    acts = [x["action"] for x in logs]
    assert acts.count("CREATE") == 1 and acts.count("UPDATE") == 2 and "READ" in acts and "FAILED" not in [a for a in acts if a == "CREATE"]
    access = c.get(f"/patients/{pid}/access", headers=h["admin"])
    assert access.status_code == 200 and "Zebrafish" not in access.text


def test_a_window_with_older_words_never_overwrites_newer_ones(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    first = put(c, h, eid, "Lens clear.").json()["revision"]
    newer = put(c, h, eid, "Lens clear. Macula flat.", first).json()["revision"]
    for words, rev in (("Lens clear. Start timolol.", first), ("", first), ("Something else", 0)):      # speaking on, clearing, a window that never saw them
        r = put(c, h, eid, words, rev)
        d = r.json()["detail"]
        assert r.status_code == 409 and d["code"] == "newer_words" and d["kept"]["words"] == "Lens clear. Macula flat." and d["kept"]["revision"] == newer and d["kept"]["saved_at"]
    assert put(c, h, eid, "Lens clear. Macula flat.", first).json()["revision"] == newer                # the same words sent again: the first answer was lost
    assert put(c, h, eid, "Lens clear. Macula flat. Start timolol.", newer).status_code == 200


def test_a_revision_is_never_used_twice(env, h):
    """Cleared and said again: a window that still knows the old revision must not hit the new words by accident."""
    c = env["client"]
    eid, _ = empty_visit(c, h)
    old = put(c, h, eid, "one").json()["revision"]
    cleared = put(c, h, eid, "", old).json()["revision"]
    assert cleared > old and put(c, h, eid, "two", cleared).status_code == 200
    assert put(c, h, eid, "one and a half", old).status_code == 409 and get(c, h, eid)["words"] == "two"


def test_a_save_that_lands_after_its_words_were_left_out_is_refused(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    left = put(c, h, eid, "", 0).json()                                                 # typed and removed again before the first save (sent at revision 0) arrived
    late = put(c, h, eid, "Lens OD 2+ NS.", 0)
    assert late.status_code == 409 and late.json()["detail"]["kept"]["words"] == "" and get(c, h, eid)["words"] == ""
    again = put(c, h, eid, "Lens OS 2+ NS.", left["revision"])                          # words said since then are kept as ever
    assert again.status_code == 200 and get(c, h, eid)["words"] == "Lens OS 2+ NS."


def test_two_windows_at_once(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    a, b = parallel(h, lambda t: put(t, h, eid, "from the tablet"), lambda t: put(t, h, eid, "from the desk"))
    assert sorted((a.status_code, b.status_code)) == [200, 409]
    lost = a if a.status_code == 409 else b
    assert lost.json()["detail"]["kept"]["words"] == get(c, h, eid)["words"]


def test_gone_once_the_note_holds_them(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    rev = put(c, h, eid, "Lens OS 2+ NS. Assessment:").json()["revision"]      # the box was a few words further when the note was made
    assert c.post(f"/encounters/{eid}/process?provisional=true", headers=h["provider"], json={"transcript": SAID}).status_code == 200
    assert get(c, h, eid)["words"]                                              # a preview is no note
    n = c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": SAID}).json()
    assert row(env, eid)["words"] is None
    # the save that was on its way comes after the note: it is not kept, whatever part of the dictation it holds
    for late in (SAID, "Lens OS 2+ NS. Assessment: cataract"):
        refused = put(c, h, eid, late, rev)
        assert refused.status_code == 409 and refused.json()["detail"]["kept"]["words"] == "" and row(env, eid)["words"] is None
        # the page then sends it once more with the revision it was told
        rev2 = refused.json()["detail"]["kept"]["revision"]
        assert put(c, h, eid, late, rev2).status_code == 200 and row(env, eid)["words"] is None
    # words said after the note are kept, and belong to that note
    more = SAID + " Start timolol OS twice daily."
    assert put(c, h, eid, more, get(c, h, eid)["revision"], n["draft_version"]).status_code == 200
    assert get(c, h, eid) | {"revision": 0, "saved_at": 0} == {"words": more, "draft_version": 1, "revision": 0, "saved_at": 0}
    c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": more})
    assert row(env, eid)["words"] is None


def test_gone_once_they_were_added_to_the_note(env, h):
    c = env["client"]
    eid, _, note, body = new_visit(c, h, SAID)
    from tests.test_physician_drafts import save
    wr = save(c, h, eid, body).json()["working"]["revision"]
    more = SAID + " Start timolol OS twice daily."
    put(c, h, eid, more, 0, 1)
    r = c.post(f"/encounters/{eid}/add-words", headers=h["provider"], json={"transcript": more, "draft_version": 1, "working_revision": wr})
    assert r.status_code == 200, r.text
    assert row(env, eid)["words"] is None


def test_a_note_from_another_window_leaves_the_words_it_does_not_hold(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    put(c, h, eid, "Macula hole OD, said at the tablet.")
    c.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": SAID})
    assert get(c, h, eid)["words"] == "Macula hole OD, said at the tablet." and get(c, h, eid)["draft_version"] == 0


def test_never_signed_over_in_silence(env, h):
    c = env["client"]
    eid, _, _, body = new_visit(c, h, SAID)
    more = SAID + " Sorry, the right eye."
    rev = put(c, h, eid, more, 0, 1).json()["revision"]
    r = sign(c, h, eid, body)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "words_elsewhere"
    assert owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"] != "signed" and get(c, h, eid)["words"] == more
    put(c, h, eid, "", rev, 1)                                                  # left out by the physician
    assert sign(c, h, eid, body).status_code == 200
    assert row(env, eid)["words"] is None
    assert put(c, h, eid, more, 0, 1).status_code == 409 and row(env, eid)["words"] is None      # a late save after the signature


def test_cancelling_names_them_and_then_erases_them(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    put(c, h, eid, SECRET)
    r = c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "Wrong patient"})
    assert r.status_code == 409 and r.json()["detail"]["has"] == ["dictated words"]
    assert c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "Wrong patient", "seen": ["dictated words"]}).status_code == 200
    assert row(env, eid)["words"] is None and put(c, h, eid, "more").status_code == 409


def test_gone_after_a_day(env, h):
    c = env["client"]
    old, _ = empty_visit(c, h)
    fresh, _ = empty_visit(c, h)
    put(c, h, old, SECRET)
    put(c, h, fresh, "said just now")
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("UPDATE spoken_words SET saved_at = now() - interval '24 hours 1 minute' WHERE encounter_id = %s", (old,))
    assert get(c, h, old)["words"] == ""                                       # not shown any more, whether or not the worker runs
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(config.DATABASE_URL) as conn:
            conn.execute("SELECT spoken_words_purge()")                         # the API may not call it
    assert worker.purge_spoken_words() >= 1
    assert row(env, old)["words"] is None and get(c, h, fresh)["words"] == "said just now"
    assert put(c, h, old, "said the next day", get(c, h, old)["revision"]).status_code == 200 and get(c, h, old)["words"] == "said the next day"


def test_only_the_visits_own_physician(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    put(c, h, eid, SECRET)
    other = {"provider": second_provider(env, c)}
    for r in (c.get(url(eid), headers=other["provider"]), put(c, other, eid, "x"), *(c.get(url(eid), headers=h[w]) for w in ("technician", "frontdesk", "biller", "admin")),
              put(c, h, eid, "x", who="technician"), put(c, h, str(uuid.uuid4()), "x")):
        assert r.status_code in (403, 404) and "Zebrafish" not in r.text
    assert get(c, h, eid)["words"] == SECRET
    assert c.put(url(eid), json={"words": "x"}).status_code == 401
    assert put(c, h, eid, "x" * 100001).status_code == 422


def test_a_server_with_a_new_secret_forgets_them(env, h, monkeypatch):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    put(c, h, eid, SECRET)
    monkeypatch.setattr(spoken_words, "_key", lambda: "f" * 64)
    assert get(c, h, eid)["words"] == ""
    assert put(c, h, eid, "said again", get(c, h, eid)["revision"]).status_code == 200 and get(c, h, eid)["words"] == "said again"


def test_never_the_words_of_a_recorded_conversation(env, h, monkeypatch):
    c = env["client"]
    monkeypatch.setenv("AMBIENT_ENABLED", "1")
    monkeypatch.setenv("AMBIENT_SNAPSHOT_KEY", KEY)
    eid, _ = empty_visit(c, h)
    s = start(c, h["provider"], eid)
    assert s.status_code in (200, 201), s.text
    r = put(c, h, eid, SECRET)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "from_recording" and row(env, eid) is None
    assert put(c, h, eid, "").status_code == 200                                # clearing is always possible
    with psycopg.connect(env["owner"]) as conn:
        with pytest.raises(psycopg.errors.CheckViolation, match="recorded conversation"):
            conn.execute("INSERT INTO spoken_words (encounter_id, clinic_id, words) SELECT encounter_id, clinic_id, 'x' FROM encounters WHERE encounter_id = %s", (eid,))


def test_the_database_keeps_the_rules(env, h):
    c = env["client"]
    eid, _ = empty_visit(c, h)
    put(c, h, eid, "a")
    with psycopg.connect(env["owner"]) as conn:
        assert conn.execute("UPDATE spoken_words SET revision = 1 WHERE encounter_id = %s RETURNING revision", (eid,)).fetchone()[0] == 2      # never back
        assert not conn.execute("SELECT has_table_privilege('ehr_app', 'spoken_words', 'DELETE') OR has_table_privilege('ehr_worker', 'spoken_words', 'SELECT')").fetchone()[0]
    done, _, _, body = new_visit(c, h, SAID)
    assert sign(c, h, done, body).status_code == 200
    with psycopg.connect(env["owner"]) as conn:
        with pytest.raises(psycopg.errors.CheckViolation, match="closed"):
            conn.execute("INSERT INTO spoken_words (encounter_id, clinic_id, words) SELECT encounter_id, clinic_id, 'x' FROM encounters WHERE encounter_id = %s", (done,))


def test_a_save_racing_the_note_and_the_signature(env, h):
    """Whoever comes first: no deadlock, and afterwards nothing is kept that a note holds, nor anything for a signed visit."""
    c = env["client"]
    for _ in range(4):
        eid, _ = empty_visit(c, h)
        a, b = parallel(h, lambda t: put(t, h, eid, SAID), lambda t: t.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": SAID}))
        assert a.status_code == b.status_code == 200 and not (row(env, eid) or {}).get("words")
        body = {k: b.json()[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}
        s, w = parallel(h, lambda t: sign(t, h, eid, body), lambda t: put(t, h, eid, SAID + " One more word.", 0, 1))
        kept = (row(env, eid) or {}).get("words")
        assert (s.status_code, w.status_code) in ((200, 409), (409, 200)) and bool(kept) == (s.status_code == 409)


def test_a_patient_who_left_is_not_forgotten_while_words_are_kept(env, h):
    """'Left' at the front desk takes an untouched visit off every list. One that was dictated into stays with its physician, or the words would go after a day unseen."""
    c = env["client"]
    p = c.post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Lena", "last_name": "Synth" + uuid.uuid4().hex[:6], "dob": "1960-01-01"}).json()["patient_id"]
    me = c.get("/auth/me", headers=h["provider"]).json()["user_id"]
    a = c.post("/appointments", headers=h["frontdesk"], json={"patient_id": p, "provider_id": me, "starts_at": dt.datetime.now(dt.timezone.utc).isoformat()}).json()
    eid = c.post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()["encounter"]["encounter_id"]
    listed = lambda: eid in [e["encounter_id"] for e in c.get("/encounters", headers=h["provider"]).json()]
    rev = put(c, h, eid, "Macula hole OD, told her to see retina this week.").json()["revision"]
    assert c.post(f"/appointments/{a['appointment_id']}/status", headers=h["frontdesk"], json={"status": "left"}).status_code == 200
    assert listed()
    assert put(c, h, eid, "", rev).status_code == 200 and not listed()                  # the physician left them out: nothing here waits any more
