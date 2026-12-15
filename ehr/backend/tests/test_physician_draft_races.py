"""Races on one visit, with real concurrent requests and database connections (each thread has its own client, so
its own pooled connection and transaction). Every scenario is repeated on fresh synthetic visits: an intermittent
failure shows up as an assertion on the invariant, never as a flaky pass."""
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

from app import main
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_physician_drafts import content, rows, url

ROUNDS = 6


def parallel(h, *calls):
    """Run each call(client) at the same moment on its own client; return their responses in order."""
    out, gate = [None] * len(calls), threading.Barrier(len(calls))

    def go(i, fn):
        with TestClient(main.app) as tc:
            gate.wait(10)
            out[i] = fn(tc)
    ts = [threading.Thread(target=go, args=(i, f)) for i, f in enumerate(calls)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not any(t.is_alive() for t in ts), "a request hung (deadlock?)"
    return out


def put(h, eid, body, expected, edit=None, src=1, req=None):
    cont = content(body)
    if edit:
        cont = {**cont, "findings": {**cont["findings"], **edit}}
    return lambda tc: tc.put(url(eid), headers=h["provider"], json={
        "source_draft_version": src, "expected_revision": expected, "request_id": req or str(uuid.uuid4()),
        "content": cont})


def sign(h, eid, body, rev):
    return lambda tc: tc.post(f"/encounters/{eid}/sign", headers=h["provider"], json={**body, "working_revision": rev})


def status(env, eid):
    return owner_rows(env, "SELECT status FROM encounters WHERE encounter_id = %s", eid)[0]["status"]


def test_two_windows_save_at_once_exactly_one_wins(env, h):
    for _ in range(ROUNDS):
        eid, _, _, body = new_visit(env["client"], h)
        a, b = parallel(h, put(h, eid, body, 0, {"lens_os": "A"}), put(h, eid, body, 0, {"lens_os": "B"}))
        assert sorted([a.status_code, b.status_code]) == [200, 409], (a.text, b.text)
        loser = a if a.status_code == 409 else b
        assert loser.json()["detail"]["code"] == "revision_conflict" and loser.json()["detail"]["current_revision"] == 1
        stored = rows(env, eid)
        assert len(stored) == 1                                                  # the loser left nothing behind
        assert stored[0]["content"]["findings"]["lens_os"] == (a if a is not loser else b).json()["working"]["content"]["findings"]["lens_os"]


def test_many_saves_one_revision_chain(env, h):
    eid, _, _, body = new_visit(env["client"], h)
    res = parallel(h, *[put(h, eid, body, 0, {"lens_os": str(i)}) for i in range(8)])
    assert sorted(r.status_code for r in res) == [200] + [409] * 7
    assert [r["revision"] for r in rows(env, eid)] == [1]


def test_the_same_save_retried_at_once_is_stored_once(env, h):
    eid, _, _, body = new_visit(env["client"], h)
    req = str(uuid.uuid4())
    a, b = parallel(h, put(h, eid, body, 0, {"lens_os": "X"}, req=req), put(h, eid, body, 0, {"lens_os": "X"}, req=req))
    assert a.status_code == b.status_code == 200 and sorted([a.json()["replayed"], b.json()["replayed"]]) == [False, True]
    assert len(rows(env, eid)) == 1


def test_save_racing_the_signature(env, h):
    seen = set()
    for _ in range(ROUNDS):
        eid, _, _, body = new_visit(env["client"], h)
        assert put(h, eid, body, 0, {"lens_os": "mild NS"})(env["client"]).status_code == 200
        body = {**body, "findings": {**body["findings"], "lens_os": "mild NS"}}
        s, p = parallel(h, sign(h, eid, body, 1), put(h, eid, body, 1, {"lens_os": "moderate NS"}))
        n = len(rows(env, eid))
        if s.status_code == 200:                         # the signature won: the late save is refused, nothing stored
            assert p.status_code == 409 and p.json()["detail"]["code"] == "already_signed" and n == 1
            assert status(env, eid) == "signed"
            sig = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
            assert sig["working_revision"] == 1 and sig["findings"]["lens_os"] == "mild NS"   # exactly what was reviewed
            seen.add("sign first")
        else:                                            # the save won: the signature named a revision that is gone
            assert p.status_code == 200 and s.status_code == 409 and s.json()["detail"]["code"] == "working_revision_stale"
            assert status(env, eid) != "signed" and n == 2
            seen.add("save first")
    assert seen                                           # (both orders are valid; either may occur)


def test_two_signatures_at_once_one_signs(env, h):
    for _ in range(ROUNDS):
        eid, _, _, body = new_visit(env["client"], h)
        a, b = parallel(h, sign(h, eid, body, None), sign(h, eid, body, None))
        assert sorted([a.status_code, b.status_code]) == [200, 409], (a.text, b.text)
        assert owner_rows(env, "SELECT count(*) AS n FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["n"] == 1
        assert owner_rows(env, "SELECT count(*) AS n FROM billing_claims WHERE encounter_id = %s", eid)[0]["n"] == 1


def test_new_ai_draft_racing_a_save(env, h):
    for _ in range(ROUNDS):
        eid, _, _, body = new_visit(env["client"], h)
        proc = lambda tc: tc.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Lens OS 3+ NS."})
        p, s = parallel(h, proc, put(h, eid, body, 0, {"lens_os": "mine"}))
        assert p.status_code == 200 and p.json()["draft_version"] == 2
        stored = rows(env, eid)
        if s.status_code == 200:                          # saved first, on draft 1: now stale, never silently moved
            assert [r["source_draft_version"] for r in stored] == [1]
            assert env["client"].get(url(eid), headers=h["provider"]).json()["stale_source"] is True
        else:
            assert s.json()["detail"]["code"] == "source_draft_changed" and stored == []


def test_two_new_ai_drafts_at_once_get_distinct_versions(env, h):
    eid, _, _, _ = new_visit(env["client"], h)
    proc = lambda tc: tc.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Lens OS 3+ NS."})
    res = parallel(h, proc, proc, proc)
    assert sorted(r.json()["draft_version"] for r in res) == [2, 3, 4]


def test_signing_an_old_source_while_a_new_draft_arrives(env, h):
    for _ in range(ROUNDS):
        eid, _, _, body = new_visit(env["client"], h)
        proc = lambda tc: tc.post(f"/encounters/{eid}/process", headers=h["provider"], json={"transcript": "Lens OS 3+ NS."})
        p, s = parallel(h, proc, sign(h, eid, body, None))
        if s.status_code == 200:                          # signed draft 1 before the new draft existed
            assert owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0][
                       "content"]["draft_version"] == 1
            assert p.status_code == 409                   # the visit is signed: no new draft
        else:
            assert p.status_code == 200 and s.status_code == 409   # the physician must review the newer draft


def test_a_late_save_after_the_signature_changes_nothing(env, h):
    eid, _, _, body = new_visit(env["client"], h)
    assert put(h, eid, body, 0)(env["client"]).status_code == 200
    assert sign(h, eid, body, 1)(env["client"]).status_code == 200
    before = (rows(env, eid), owner_rows(env, "SELECT * FROM notes WHERE encounter_id = %s ORDER BY version", eid))
    late = put(h, eid, body, 1, {"lens_os": "late"})(env["client"])
    assert late.status_code == 409 and late.json()["detail"]["code"] == "already_signed"
    assert (rows(env, eid), owner_rows(env, "SELECT * FROM notes WHERE encounter_id = %s ORDER BY version", eid)) == before


def test_signing_a_confirmed_value_while_another_window_changes_it(env, h):
    """The confirmation signed is always for the value that was reviewed: either the signature wins with the
    reviewed value, or the other window's change wins and the signature is refused (stale revision)."""
    from tests.test_review_binding import HEDGED, LENS, confirm, item
    from tests.test_physician_drafts import save as save_rev
    for _ in range(ROUNDS):
        eid, _, _, body = new_visit(env["client"], h, text=HEDGED)
        save_rev(env["client"], h, eid, body)
        confirm(env["client"], h, eid, body, 1, [(LENS, "confirm")])
        s, p = parallel(h, sign(h, eid, body, 2), put(h, eid, body, 2, {"lens_os": "mild NS"}))
        if s.status_code == 200:
            assert p.status_code == 409 and p.json()["detail"]["code"] == "already_signed"
            sig = owner_rows(env, "SELECT content FROM notes WHERE encounter_id = %s AND kind = 'signed'", eid)[0]["content"]
            assert sig["findings"]["lens_os"] == body["findings"]["lens_os"] and sig["working_revision"] == 2
        else:
            assert s.status_code == 409 and p.status_code == 200 and status(env, eid) != "signed"
